"""Zmiany w rozmowach od razu: okno aplikacji i sparowany telefon widzą je chwilę po zapisie, bez pytania co kilka sekund.

`rozmowy_aplikacji.py` zapisuje rozmowy tylko przez `_zapisujac`, a ta funkcja oddaje tutaj każdą zapisaną zmianę
(`oglos`). Stąd idą dwie drogi:
- okno na tym samym komputerze czeka na `czekaj` (GET /ai/rozmowy/czekaj) i po odpowiedzi pyta o zwykły spis;
- telefon dostaje przez przekaźnik same zmienione wiadomości (`opisz`), zebrane przez `ODSTEP_S`. Pasuje mu wersja
  „przed”, więc je dopisuje; nie pasuje, więc pobiera rozmowę jak dotąd.

Nic tu nie jest zapisem: po restarcie, zerwanym połączeniu i zgubionej wiadomości urządzenie wraca do spisu wersji.
Bez słuchających telefonów moduł tylko podbija licznik."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

log = logging.getLogger(__name__)

ODSTEP_S = 0.2  # tyle zbieramy zmiany, zanim pójdą razem
PISZE_CO_S = 1.0  # najwyżej tak często idzie to, co Kamil robi w trwającej pracy
CZEKAJ_S = 25.0  # tyle okno czeka jednym pytaniem; potem pyta znowu
MAKS_NARAZ = 30  # więcej rozmów naraz (import, przywrócenie): urządzenie pobiera spis zamiast wielu zmian


@dataclass(frozen=True)
class Zmiana:
    """Rozmowa przed zapisem i po nim. `przed` None: nowa, `po` None: usunięta. Treść jak w bazie (JSON)."""

    rozmowa: str
    przed: str | None
    po: str | None
    stare: str | None = None
    nowe: str | None = None


@dataclass(frozen=True)
class Pisze:
    """Co Kamil robi teraz w rozmowie. Nie jest wiadomością i nigdzie się nie zapisuje."""

    rozmowa: str
    wiadomosc: int | None
    tekst: str
    teraz: dict[str, str] | None


class Sluchacz(Protocol):
    def slucha(self) -> bool:
        """Czy jest po co zbierać zmiany."""

    def zmiany(self, zmiany: list[Zmiana] | None, epoka: str) -> None:
        """None: zmieniło się wszystko albo za dużo naraz, niech urządzenie samo zapyta o spis."""

    def pisze(self, p: Pisze) -> None: ...


class Zmiany:
    def __init__(self, *, odstep_s: float = ODSTEP_S, pisze_co_s: float = PISZE_CO_S):
        self._odstep, self._pisze_co = odstep_s, pisze_co_s
        self._lock = threading.Lock()
        self._nr = time.time_ns() // 1000  # po restarcie inny niż przed nim, więc czekające okno od razu pyta o spis
        self._czekaja: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()
        self._koniec = False
        self._sluchacze: list[Sluchacz] = []
        self._zebrane: dict[str, Zmiana] = {}
        self._epoka: str | None = None  # epoka zebranych zmian; None: nic nie czeka
        self._wszystko = False
        self._pisze: dict[str, Pisze] = {}
        self._pisane: dict[str, tuple[float, Pisze]] = {}  # rozmowa -> kiedy i co ostatnio poszło
        self._jest_praca = threading.Event()
        self._watek: threading.Thread | None = None

    # --- okno na tym komputerze -------------------------------------------------------------------
    @property
    def nr(self) -> str:
        return str(self._nr)

    async def czekaj(self, od: str, najdluzej_s: float = CZEKAJ_S) -> str:
        """Numer ostatniej zmiany: od razu, gdy jest inny niż `od`, inaczej po zmianie albo po `najdluzej_s`."""
        wpis = (asyncio.get_running_loop(), asyncio.Event())
        with self._lock:
            self._czekaja.add(wpis)
        try:
            if not self._koniec and self.nr == od:
                await asyncio.wait_for(wpis[1].wait(), najdluzej_s)
        except TimeoutError:
            pass
        finally:
            with self._lock:
                self._czekaja.discard(wpis)
        return self.nr

    def zamknij(self) -> None:
        """Kamil się wyłącza: czekające pytania kończą się od razu i nie wstrzymują zamknięcia.
        Woła to też obsługa sygnału, która mogła przerwać ten sam wątek w środku `_lock`, więc bez niego."""
        self._koniec = True
        self._obudz(tuple(self._czekaja))

    @staticmethod
    def _obudz(czekaja) -> None:
        for petla, zdarzenie in czekaja:
            try:
                petla.call_soon_threadsafe(zdarzenie.set)
            except RuntimeError:  # pętla już zamknięta
                pass

    # --- zmiany -----------------------------------------------------------------------------------
    def podlacz(self, s: Sluchacz) -> None:
        with self._lock:
            if s not in self._sluchacze:
                self._sluchacze.append(s)

    def oglos(self, zmiany: list[Zmiana] | None, epoka: str) -> None:
        """Po zapisie w bazie, w kolejności zapisów. None: zmieniło się wszystko („Usuń moje dane”)."""
        if zmiany is not None and not zmiany:
            return
        with self._lock:
            self._nr += 1
            czekaja = tuple(self._czekaja)
        self._obudz(czekaja)
        if not self._ktos_slucha():
            return
        with self._lock:
            if zmiany is None or (self._epoka is not None and self._epoka != epoka):
                self._wszystko = True
            for z in zmiany or ():
                byla = self._zebrane.get(z.rozmowa)
                self._zebrane[z.rozmowa] = replace(z, przed=byla.przed, stare=byla.stare) if byla is not None else z
            if len(self._zebrane) > MAKS_NARAZ:
                self._wszystko = True
            if self._wszystko:
                self._zebrane.clear()
            self._epoka = epoka
            self._pobudka()

    def pisze(self, p: Pisze) -> None:
        if not self._ktos_slucha():
            return
        with self._lock:
            self._pisze[p.rozmowa] = p
            self._pobudka()

    def koniec_pisania(self, rozmowa: str) -> None:
        with self._lock:
            self._pisze.pop(rozmowa, None)
            self._pisane.pop(rozmowa, None)

    def _ktos_slucha(self) -> bool:
        with self._lock:
            sluchacze = tuple(self._sluchacze)
        return any(s.slucha() for s in sluchacze)

    def _pobudka(self) -> None:
        self._jest_praca.set()
        if self._watek is None or not self._watek.is_alive():
            self._watek = threading.Thread(target=self._petla, name="rozmowy-na-zywo", daemon=True)
            self._watek.start()

    def _petla(self) -> None:
        while self._jest_praca.wait():
            time.sleep(self._odstep)
            self._jest_praca.clear()
            try:
                self._wyslij()
            except Exception:  # noqa: BLE001  (urządzenie i tak wróci do spisu; ten wątek musi działać dalej)
                log.exception("rozmowy na żywo: nie wysłano zmian")

    def _wyslij(self) -> None:
        with self._lock:
            zmiany = None if self._wszystko else [z for z in self._zebrane.values() if (z.przed, z.po) != (None, None)]
            epoka, sluchacze = self._epoka, tuple(self._sluchacze)
            self._zebrane, self._wszystko, self._epoka = {}, False, None
            teraz, pisze = time.monotonic(), []
            for rozmowa, p in list(self._pisze.items()):
                kiedy, co = self._pisane.get(rozmowa, (0.0, None))
                if co == p:
                    del self._pisze[rozmowa]
                elif teraz - kiedy >= self._pisze_co or co is None:
                    del self._pisze[rozmowa]
                    self._pisane[rozmowa] = (teraz, p)
                    pisze.append(p)
            if self._pisze:
                self._jest_praca.set()  # reszta w następnym obiegu, gdy minie PISZE_CO_S
        for s in sluchacze:
            if not s.slucha():
                continue
            if epoka is not None and (zmiany is None or zmiany):
                s.zmiany(zmiany, epoka)
            for p in pisze:
                s.pisze(p)


# ---------- co się zmieniło w jednej rozmowie ----------


def _rozbierz(tekst: str | None) -> tuple[dict[str, Any], dict[int, dict[str, Any]]] | None:
    """Pola rozmowy i jej wiadomości według numeru. None: czegoś takiego nie da się opisać różnicą."""
    try:
        d = json.loads(tekst or "")
    except ValueError:
        return None
    msgs = d.pop("msgs", None) if isinstance(d, dict) else None
    if not isinstance(msgs, list):
        return None
    wg_id = {m["id"]: m for m in msgs if isinstance(m, dict) and type(m.get("id")) is int}
    return (d, wg_id) if len(wg_id) == len(msgs) else None


def opisz(z: Zmiana, epoka: str, dla_czlowieka: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    """Zmiana dla urządzenia: same zmienione wiadomości i pola (null: pole znikło). Bez `wiadomosci`: rozmowa jest nowa,
    usunięta albo nie da się jej tak opisać, więc urządzenie ją pobiera."""
    wynik: dict[str, Any] = {"typ": "zmiana", "rozmowa": z.rozmowa, "przed": z.przed, "po": z.po, "epoka": epoka}
    if z.przed is None or z.po is None:
        return wynik
    stare, nowe = _rozbierz(z.stare), _rozbierz(z.nowe)
    if stare is None or nowe is None:
        return wynik
    (pola0, msgs0), (pola1, msgs1) = stare, nowe
    zmienione = [m for id_, m in msgs1.items() if msgs0.get(id_) != m]
    usuniete = [id_ for id_ in msgs0 if id_ not in msgs1]
    pola = {k: pola1.get(k) for k in {**pola0, **pola1} if k != "id" and pola0.get(k) != pola1.get(k)}
    gotowe = dla_czlowieka({**pola, "msgs": zmienione})
    wynik["wiadomosci"] = gotowe.pop("msgs")
    if gotowe:
        wynik["pola"] = gotowe
    if usuniete:
        wynik["usuniete"] = usuniete
    # Zmienione stoją tam, gdzie stały, a nowe na końcu. Inny układ (wiadomość wstawiona w środek) podajemy wprost.
    po_kolei = [id_ for id_ in msgs0 if id_ in msgs1] + [id_ for id_ in msgs1 if id_ not in msgs0]
    if po_kolei != list(msgs1):
        wynik["kolejnosc"] = list(msgs1)
    wynik["ile"] = len(msgs1)
    return wynik


zmiany = Zmiany()
