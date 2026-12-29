"""Pliki, które strona zapisuje po kliknięciu, w oknie Chrome i w przeglądarce na serwerze.

Zasady są te same co w oknie aplikacji (desktop/pobrania.js): plik trafia do Pobrane/Kamil pod bezpieczną, wolną nazwą,
a Kamil dostaje notatkę ze ścieżką albo z powodem. Przeglądarka zapisuje najpierw do ukrytego folderu obok, więc
niedokończonego pliku nikt nie weźmie za gotowy.

Pozwolenie na zapis działa tylko tak długo, jak żyje połączenie, które je dało. Dlatego jest osobne, stałe i słucha go
własny wątek. We własnym Chrome człowieka niczego nie ustawiamy: plik idzie tam, gdzie zawsze, a Kamil tylko się o nim
dowiaduje (`zdarzenie_karty`)."""

from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from openkamil.przegladarka.cdp import BladCDP, Polaczenie

log = logging.getLogger(__name__)

NARAZ = 4
NA_MINUTE = 30  # strona, która zapisuje plik za plikiem, nie zapcha dysku
NAJWIEKSZY = 2 * 1024**3
ZASTOJ_S = 300.0
NOTATEK = 20
W_TOKU = ".w-toku"  # tu przeglądarka pisze plik, zanim jest cały
ZAPISANO, ODRZUCONO, PRZERWANO, U_CZLOWIEKA = "zapisano", "odrzucono", "przerwano", "u_czlowieka"
_ZAKAZANE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_ZAJETE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)  # nazwy urządzeń w Windows


def katalog_pobranych() -> Path:
    """Folder, do którego przeglądarka Kamila zapisuje pliki pobrane kliknięciem (bez pytania człowieka)."""
    return Path.home() / "Downloads" / "Kamil"


def bezpieczna_nazwa(nazwa: str) -> str:
    n = _ZAKAZANE.sub("_", unicodedata.normalize("NFC", nazwa or "")).strip(" .\t")
    if _ZAJETE.fullmatch(n):
        n = f"_{n}"
    koncowka = Path(n).suffix[:16]
    return (n if len(n) <= 120 else n[: 120 - len(koncowka)] + koncowka) or "plik"


def wolna_sciezka(katalog: Path, nazwa: str) -> Path:
    plik, n = katalog / nazwa, 1
    while plik.exists():
        plik, n = katalog / f"{Path(nazwa).stem} ({n}){Path(nazwa).suffix}", n + 1
    return plik


def rozmiar(b: float) -> str:
    if b <= 0:
        return ""
    for ile, co in ((1024**3, "GB"), (1024**2, "MB")):
        if b >= ile:
            return f"{b / ile:.1f} {co}".replace(".", ",")
    return f"{max(1, round(b / 1024))} KB"


def _host(adres: str) -> str:
    try:
        return urlsplit(adres.removeprefix("blob:")).hostname or ""
    except ValueError:
        return ""


@dataclass
class _Pobranie:
    id: str
    karta: str
    nazwa: str
    strona: str
    nasze: bool  # zapisuje je przeglądarka Kamila, więc możemy je przerwać i wiemy, gdzie leży plik
    odebrano: float = 0
    postep: float = field(default_factory=time.monotonic)
    powod: str = ""

    def notatka(self, stan: str, **dodatki: str) -> dict:
        return {"karta": self.karta, "nazwa": self.nazwa, "strona": self.strona, "stan": stan, **dodatki}


class Pobrania:
    """Pobrania jednej przeglądarki. Notatki mają ten sam kształt co z okna aplikacji."""

    def __init__(self) -> None:
        self._zamek = threading.RLock()
        self._c: Polaczenie | None = None
        self._adres = ""
        self._katalog = Path()
        self._bez_folderu = ""
        self._w_toku: dict[str, _Pobranie] = {}
        self._notatki: deque[dict] = deque(maxlen=NOTATEK)
        self._starty: deque[float] = deque()

    # --- włączenie ----------------------------------------------------------------------------------------------------
    def wlacz(self, adres: str) -> None:
        """Pozwala tej przeglądarce zapisywać pliki. Drugi raz przy tym samym połączeniu nic nie robi."""
        with self._zamek:
            if self._c is not None and not self._c.urwane and self._adres == adres:
                return
            self.wylacz()
            self._katalog, self._bez_folderu = katalog_pobranych(), ""
            zachowanie: dict[str, Any] = {"behavior": "allowAndName", "eventsEnabled": True}
            try:
                (self._katalog / W_TOKU).mkdir(parents=True, exist_ok=True)
                zachowanie["downloadPath"] = str(self._katalog / W_TOKU)
            except OSError as e:
                self._bez_folderu = f"nie da się zapisać w folderze {self._katalog} ({e.strerror or e})"
                zachowanie["behavior"] = "deny"
            c = Polaczenie(adres)
            c.na_zdarzenie = self._zdarzenie
            try:
                c.wyslij("Browser.setDownloadBehavior", zachowanie)
            except BladCDP:
                c.zamknij()
                raise
            self._c, self._adres = c, adres
            threading.Thread(target=self._sluchaj, args=(c,), name="pobrania", daemon=True).start()

    def _sluchaj(self, c: Polaczenie) -> None:
        c.sluchaj()
        with self._zamek:
            if self._c is c:
                self._urwane()

    def wylacz(self) -> None:
        with self._zamek:
            c = self._c
            self._urwane()
        if c is not None:
            c.zamknij()

    def _urwane(self) -> None:
        self._c = None
        for d in [d for d in self._w_toku.values() if d.nasze]:
            self._koniec(d, PRZERWANO, powod="przeglądarka się zamknęła, zanim plik był cały")

    # --- zdarzenia ----------------------------------------------------------------------------------------------------
    def _zdarzenie(self, m: dict) -> None:
        co, d = m.get("method"), m.get("params") or {}
        try:
            if co == "Browser.downloadWillBegin":
                self._start(str(d.get("frameId") or ""), d, nasze=True)
            elif co == "Browser.downloadProgress":
                self._postep(d)
        except Exception:  # noqa: BLE001 - kłopot z jednym plikiem nie może zgubić następnych
            log.warning("pobieranie w przeglądarce Kamila", exc_info=True)

    def zdarzenie_karty(self, karta: str, m: dict) -> None:
        """To samo z karty Kamila we własnym Chrome człowieka."""
        co, d = m.get("method"), m.get("params") or {}
        if co == "Page.downloadWillBegin":
            self._start(karta, d, nasze=False)
        elif co == "Page.downloadProgress":
            self._postep(d)

    def _start(self, karta: str, d: dict, *, nasze: bool) -> None:
        with self._zamek:
            p = _Pobranie(
                str(d.get("guid")),
                karta,
                bezpieczna_nazwa(str(d.get("suggestedFilename") or "")),
                _host(str(d.get("url") or "")),
                nasze,
            )
            teraz = p.postep
            while self._starty and teraz - self._starty[0] > 60:
                self._starty.popleft()
            naraz = len(self._w_toku)
            self._w_toku[p.id] = p
            if not nasze:
                return
            if self._bez_folderu:
                p.powod = self._bez_folderu
            elif naraz >= NARAZ:
                self._przerwij(p, f"pobierają się już {NARAZ} pliki; poczekaj, aż któryś się skończy")
            elif len(self._starty) >= NA_MINUTE:
                self._przerwij(p, f"ta strona chciała zapisać ponad {NA_MINUTE} plików w minutę; poczekaj chwilę")
            else:
                self._starty.append(teraz)

    def _postep(self, d: dict) -> None:
        with self._zamek:
            p = self._w_toku.get(str(d.get("guid")))
            if p is None:
                return
            odebrano, calosc = float(d.get("receivedBytes") or 0), float(d.get("totalBytes") or 0)
            if odebrano > p.odebrano:
                p.odebrano, p.postep = odebrano, time.monotonic()
            stan = d.get("state")
            if stan == "completed":
                self._zapisz(p) if p.nasze else self._koniec(p, U_CZLOWIEKA, rozmiar=rozmiar(p.odebrano))
            elif stan == "canceled":
                powod = p.powod or "przeglądarka przerwała pobieranie (strona albo sieć)"
                self._koniec(p, ODRZUCONO if p.powod else PRZERWANO, powod=powod)
            elif p.nasze and max(odebrano, calosc) > NAJWIEKSZY:
                self._przerwij(p, f"plik jest większy niż {rozmiar(NAJWIEKSZY)}")

    def _przerwij(self, p: _Pobranie, powod: str) -> None:
        if p.powod or self._c is None:
            return
        p.powod = powod
        with contextlib.suppress(Exception):  # zerwane połączenie: powie o tym wątek, który go słucha
            self._c.nadaj("Browser.cancelDownload", {"guid": p.id})

    def _zapisz(self, p: _Pobranie) -> None:
        skad = self._katalog / W_TOKU / Path(p.id).name
        if p.powod:  # skończył się, zanim doszło przerwanie
            skad.unlink(missing_ok=True)
            self._koniec(p, ODRZUCONO, powod=p.powod)
            return
        try:
            cel = wolna_sciezka(self._katalog, p.nazwa)
            ile = skad.stat().st_size
            skad.replace(cel)
        except OSError as e:
            self._koniec(p, PRZERWANO, powod=f"nie udało się zapisać w {self._katalog} ({e.strerror or e})")
            return
        p.nazwa = cel.name
        self._koniec(p, ZAPISANO, plik=str(cel), rozmiar=rozmiar(ile))

    def _koniec(self, p: _Pobranie, stan: str, **dodatki: str) -> None:
        self._w_toku.pop(p.id, None)
        self._notatki.append(p.notatka(stan, **dodatki))

    # --- dla Kamila ---------------------------------------------------------------------------------------------------
    def uwagi(self, karta: str | None, otwarte: Callable[[], Iterable[str]]) -> dict:
        """Nowe notatki o pobraniach z tej karty (każda raz) i to, co się jeszcze pobiera. Plik z karty, której już nie ma
        (link otworzył ją tylko po to, żeby go oddać), należy do tego, kto pierwszy pyta."""
        with self._zamek:
            for p in list(self._w_toku.values()):
                if time.monotonic() - p.postep > ZASTOJ_S:
                    self._przerwij(p, "przez 5 minut nic nie przyszło") if p.nasze else self._w_toku.pop(p.id)
            obce = {x["karta"] for x in self._notatki} | {p.karta for p in self._w_toku.values()}
        obce.discard(karta or "")
        cudze = obce & set(otwarte()) if obce else obce  # poza zamkiem: pyta przeglądarkę
        with self._zamek:
            moje = [x for x in self._notatki if x["karta"] not in cudze]
            for x in moje:
                self._notatki.remove(x)
            trwa = [p for p in self._w_toku.values() if p.karta not in cudze and not p.powod]
        wynik: dict = {"pobrania": moje} if moje else {}
        if trwa:
            wynik["pobieraSie"] = [
                {"nazwa": p.nazwa, "strona": p.strona, "odebrano": rozmiar(p.odebrano)} for p in trwa
            ]
        return wynik


# --- notatki okna, które ktoś zabrał, zanim zobaczył je Kamil --------------------------------------------------------------
_LISTY = ("pobrania", "strona", "uprawnienia")
_odlozone: dict[tuple[int, str], dict] = {}


def zlacz(stare: dict, nowe: dict) -> dict:
    """Notatki przychodzą raz, więc listy się sumują; reszta to stan, więc liczy się ostatni."""
    listy = {k: [*(stare.get(k) or []), *(nowe.get(k) or [])] for k in _LISTY}
    return {**nowe, **{k: v for k, v in listy.items() if v}}


def odloz(okno: object, karta: str, uwagi: dict) -> None:
    """Oddaje notatki, które czekanie zabrało z okna: dostanie je najbliższy odczyt tej karty."""
    _odlozone[id(okno), karta] = zlacz(uwagi, _odlozone.get((id(okno), karta), {}))


def uwagi_okna(okno: Any, karta: str) -> dict:  # noqa: ANN401 - każde okno przeglądarki, także bez notatek
    odlozone = _odlozone.pop((id(okno), karta), {})
    pytaj = getattr(okno, "uwagi", None)
    try:
        return zlacz(odlozone, pytaj(karta) if pytaj is not None else {})
    except Exception:
        if odlozone:
            _odlozone[id(okno), karta] = odlozone
        raise
