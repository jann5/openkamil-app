"""Discord: wiadomości napisane, gdy komputer z Kamilem był wyłączony.

Discord nie trzyma ich dla bota (Gateway wznawia tylko krótką przerwę), ale zostają na kanale. Po nowym połączeniu
Kamil doczytuje więc z każdego miejsca to, co przyszło po ostatniej wiadomości, którą widział, i obsługuje tak, jakby
przyszła teraz. Numery wiadomości Discorda rosną z czasem, więc wystarcza jeden zapamiętany numer dla wszystkich miejsc.

Miejsca do doczytania zapisujemy na dysku, zanim zaczniemy: gdy zabraknie internetu albo komputer znowu zgaśnie, Kamil
dokończy przy następnym połączeniu. Powtórka jest bezpieczna: przyjętą wiadomość poznaje dziennik rozmowy."""

from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING

from openkamil.kanaly.discord import WATKI
from openkamil.kanaly.discord_api import BladDiscorda

if TYPE_CHECKING:
    from openkamil.kanaly.discord import DiscordKanal

log = logging.getLogger(__name__)
EPOKA_MS = 1420070400000  # początek numeracji Discorda (1.01.2015)
WAZNOSC_S = 3 * 24 * 3600  # starsze zostają bez odpowiedzi; tyle samo czekają wiadomości ze Slacka i Teams
Z_ROZMOWA = {0, 2, 5, 13, *WATKI}  # kanały, w których się pisze (nie kategorie ani fora: te mają wątki)
STRONA = 100  # najwięcej, ile Discord oddaje naraz
STRON_NA_RAZ = 5  # potem inne miejsca i nowe wiadomości, a reszta w następnej kolejce
MAX_PRYWATNYCH = 100  # rozmowy prywatne sprawdzane po połączeniu (od ostatnio używanych)
OTWORZ_NA_RAZ = 10  # osoby z zespołu, których rozmowy prywatnej jeszcze nie znamy: tyle na jedno połączenie
ZAPIS_CO_S = 5.0
PONOW_PO_S = (5.0, 30.0, 120.0)
NIEDOSTEPNE = (400, 403, 404)  # kanał usunięty albo bez prawa do historii: ponawianie nic nie da


def czas_numeru(numer: object) -> float | None:
    """Kiedy powstała wiadomość o tym numerze (sekundy epoki)."""
    try:
        return ((int(str(numer)) >> 22) + EPOKA_MS) / 1000
    except ValueError:
        return None


def numer_z_czasu(czas: float) -> int:
    return max(0, int(czas * 1000) - EPOKA_MS) << 22


def _liczba(x: object) -> int:
    return int(str(x)) if str(x or "").isdigit() else 0


def _od_dolaczenia(g: dict) -> int:
    """Wiadomości sprzed dodania Kamila na serwer nie są do niego."""
    try:
        return numer_z_czasu(datetime.fromisoformat(str(g.get("joined_at"))).timestamp())
    except ValueError:
        return 0


class Zaleglosci:
    """Część `DiscordNaKomputerze`. W zapisanych danych: „widziane” (numer ostatniej obsłużonej wiadomości), „zalegle”
    (miejsce → [numer, po którym czytać dalej, serwer]) i „prywatne” (osoba → jej rozmowa z Kamilem)."""

    _dane: dict
    _lock: threading.RLock
    _stop: threading.Event
    _kolejka: queue.Queue
    _od = 0  # od której wiadomości nadrabiać w tym połączeniu
    _zapisano = 0.0
    _niezapisane = False

    # --- co Kamil już widział --------------------------------------------------------------------------------
    def _polaczono(self) -> None:
        """Nowe połączenie: granica zostaje na czas całego nadrabiania, choć nowe wiadomości już przychodzą. Pierwsze
        połączenie w ogóle: od teraz, bez grzebania w dawnych rozmowach."""
        with self._lock:
            if not self._dane.get("widziane"):
                self._dane["widziane"] = str(numer_z_czasu(time.time()))
                self._zachowaj()
            self._od = _liczba(self._dane["widziane"])

    def _obsluzona(self, m: dict) -> None:
        osoba, miejsce = str((m.get("author") or {}).get("id") or ""), str(m.get("channel_id") or "")
        with self._lock:
            if _liczba(m.get("id")) > _liczba(self._dane.get("widziane")):
                self._dane["widziane"] = str(m["id"])
            if not m.get("guild_id") and miejsce and self._zna_osobe(osoba):
                prywatne = self._dane.setdefault("prywatne", {})
                prywatne.pop(osoba, None)  # na koniec: ostatnio używana
                prywatne[osoba] = miejsce
            self._niezapisane = True
            if time.monotonic() - self._zapisano >= ZAPIS_CO_S:
                self._zapisz_widziane()

    def _zapisz_widziane(self) -> None:
        with self._lock:
            if self._niezapisane:
                self._niezapisane, self._zapisano = False, time.monotonic()
                self._zachowaj()

    # --- gdzie doczytać --------------------------------------------------------------------------------------
    def _zalegle_na_serwerze(self, g: dict) -> None:
        """Serwer po połączeniu: Discord podaje przy każdym kanale i aktywnym wątku numer ostatniej wiadomości."""
        od = max(self._od, _od_dolaczenia(g))
        nowe = [
            str(c["id"])
            for c in [*(g.get("channels") or []), *(g.get("threads") or [])]
            if c.get("type") in Z_ROZMOWA and _liczba(c.get("last_message_id")) > od
        ]
        self._zanotuj(nowe, od, str(g["id"]))

    def _zalegle_prywatne(self) -> None:
        """Rozmów prywatnych Discord po połączeniu nie podaje: sprawdzamy te, które Kamil zna."""
        with self._lock:
            znane = self._dane.get("prywatne") or {}
            nowe = [r for o, r in list(znane.items())[-MAX_PRYWATNYCH:] if r and self._zna_osobe(o)]
        self._zanotuj(nowe, self._od, "")

    def _zanotuj(self, miejsca: list[str], od: int, serwer: str) -> None:
        with self._lock:
            zalegle = self._dane.setdefault("zalegle", {})
            for m in miejsca:
                zalegle.setdefault(m, [str(od), serwer])  # niedokończone z poprzedniego razu ma wcześniejszą granicę
            if miejsca:
                self._zachowaj()
            czeka = [m for m, z in zalegle.items() if z[1] == serwer]
        if czeka:
            self._kolejka.put(("ZALEGLE", {"miejsca": czeka, "proba": 0}))

    def _otworz_prywatne(self, kanal: DiscordKanal) -> None:
        """Ktoś z zespołu mógł napisać prywatnie pierwszy raz właśnie wtedy. Otwarcia rozmowy druga osoba nie widzi."""
        with self._lock:
            znane = self._dane.setdefault("prywatne", {})
            nieznane = [o for o in self.osoby() if o not in znane][:OTWORZ_NA_RAZ]
        for osoba in nieznane:
            try:
                d = kanal.api.wywolaj("POST", "/users/@me/channels", recipient_id=osoba) or {}
            except BladDiscorda as e:
                if e.kod not in NIEDOSTEPNE:
                    return  # sieć albo za dużo naraz: przy następnym połączeniu
                d = {}
            rozmowa = str(d.get("id") or "")
            with self._lock:
                znane.setdefault(osoba, rozmowa)
                self._niezapisane = True
            if rozmowa and _liczba(d.get("last_message_id")) > self._od:
                self._zanotuj([rozmowa], self._od, "")
        if nieznane:
            self._zapisz_widziane()

    # --- doczytanie ------------------------------------------------------------------------------------------
    def _nadrob(self, miejsca: list[str], proba: int, kanal: DiscordKanal) -> int:
        """Doczytuje miejsca po kolei. Zwraca, ile wiadomości obsłużono."""
        ile, dalej, nieudane = 0, [], []
        for miejsce in miejsca:
            if self._stop.is_set():
                return ile
            try:
                n, koniec = self._doczytaj(miejsce, kanal)
            except BladDiscorda as e:
                if e.kod in NIEDOSTEPNE:
                    self._nadrobione(miejsce)
                else:
                    log.info("discord: zaległe wiadomości: %s", e.kod)
                    nieudane.append(miejsce)
                continue
            ile += n
            if not koniec:
                dalej.append(miejsce)
        if ile:
            log.info("discord: nadrobione wiadomości: %s", ile)
        q, stop = self._kolejka, self._stop
        if dalej:
            q.put(("ZALEGLE", {"miejsca": dalej, "proba": 0}))
        if nieudane and proba < len(PONOW_PO_S):  # potem: przy następnym połączeniu

            def ponow() -> None:
                if not stop.wait(PONOW_PO_S[proba]):
                    q.put(("ZALEGLE", {"miejsca": nieudane, "proba": proba + 1}))

            threading.Thread(target=ponow, name="discord-zalegle", daemon=True).start()
        return ile

    def _doczytaj(self, miejsce: str, kanal: DiscordKanal) -> tuple[int, bool]:
        """(ile obsłużono, czy to już wszystko) dla jednego kanału, wątku albo rozmowy prywatnej."""
        ile = 0
        for _ in range(STRON_NA_RAZ):
            with self._lock:
                z = (self._dane.get("zalegle") or {}).get(miejsce)
            if z is None:
                return ile, True
            od, serwer = max(_liczba(z[0]), numer_z_czasu(time.time() - WAZNOSC_S)), str(z[1] or "")
            strona = kanal.api.wywolaj("GET", f"/channels/{miejsce}/messages?after={od}&limit={STRONA}")
            strona = sorted((m for m in strona or [] if _liczba(m.get("id")) > od), key=lambda m: int(m["id"]))
            for m in strona:
                if self._stop.is_set():
                    return ile, True  # reszta czeka zapisana
                if serwer:
                    m["guild_id"] = serwer  # Discord podaje go tylko przy wiadomościach na żywo
                try:
                    self.obsluz("MESSAGE_CREATE", m)
                except Exception:
                    log.exception("discord: zaległa wiadomość")
                ile += 1
                with self._lock:
                    z[0] = str(m["id"])
                self._obsluzona(m)
            if len(strona) < STRONA:
                self._nadrobione(miejsce)
                return ile, True
        return ile, False

    def _nadrobione(self, miejsce: str) -> None:
        with self._lock:
            if (self._dane.get("zalegle") or {}).pop(miejsce, None) is not None:
                self._niezapisane = True
                self._zapisz_widziane()
