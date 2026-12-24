"""Sygnał z innego programu (webhook): formularz, sklep czy GitHub wysyła POST pod tajny adres stałego zadania.

Adres to https://…/przekaznik/<pokój>/zaczep/<klucz>. Komputer ma na to własny pokój w przekaźniku i łączy się z nim
wychodząco, więc w domu niczego nie trzeba otwierać. Klucz wskazuje zadanie (`rutyny.sygnal`). Gdy komputer śpi, sygnały
czekają w przekaźniku do 3 dni. Połączenie istnieje tylko wtedy, gdy jest choć jedno takie zadanie."""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
from pathlib import Path

from openkamil import klucz_serwera, rutyny
from openkamil.config import ustawienia
from openkamil.czuwanie import Czuwanie, czekaj, przerwa_po

log = logging.getLogger(__name__)

PLIK = "zaczep.json"


class Zaczep:
    def __init__(self, katalog: Path, przekaznik: str, polacz_ws=None, czuwanie: dict | None = None):
        self.plik = Path(katalog) / PLIK
        self.przekaznik = przekaznik.rstrip("/")
        self._polacz_ws = polacz_ws  # do testów: zamiast websockets.sync.client.connect
        self._czuwanie = czuwanie or {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None

    def _dane(self) -> dict:
        """Pokój i token tego komputera (zakładane raz, plik tylko dla właściciela)."""
        with self._lock:
            try:
                d = json.loads(klucz_serwera.czytaj(self.plik))
                if isinstance(d, dict) and "pokoj" in d and "token" in d:
                    return d
            except (OSError, ValueError):
                pass
            d = {"pokoj": secrets.token_hex(16), "token": secrets.token_hex(32)}
            klucz_serwera.zapisz(self.plik, json.dumps(d).encode())
            return d

    def adres(self, klucz: str) -> str:
        return f"{re.sub('^ws', 'http', self.przekaznik)}/{self._dane()['pokoj']}/zaczep/{klucz}"

    def start(self) -> None:
        with self._lock:
            if self._watek is not None or not rutyny.sa_sygnaly():
                return
            self._stop.clear()
            self._watek = threading.Thread(target=self._petla, daemon=True, name="zaczep")
            self._watek.start()

    def zatrzymaj(self) -> None:
        self._stop.set()

    def odbierz(self, surowa: str) -> bool:
        """Wiadomość z przekaźnika. True: sygnał trafił do zadania."""
        try:
            m = json.loads(surowa)
            if m.get("od") != "zaczep":
                return False
            d = json.loads(m["dane"])
            klucz, tresc = str(d["klucz"]), str(d.get("tresc") or "")
        except (ValueError, KeyError, TypeError, AttributeError):
            return False
        return rutyny.sygnal(klucz, tresc)

    def _petla(self) -> None:
        if self._polacz_ws is not None:
            connect = self._polacz_ws
        else:
            from websockets.sync.client import connect
        przerwa = 1.0
        while not self._stop.is_set():
            d = self._dane()
            adres = f"{self.przekaznik}/{d['pokoj']}?rola=komputer&token={d['token']}"
            try:
                with connect(adres, open_timeout=15, ping_interval=None, max_size=512 * 1024) as ws:
                    przerwa = 1.0
                    with Czuwanie(ws, "zaczep", **self._czuwanie) as czuwanie:
                        for wiadomosc in ws:
                            with czuwanie.praca():
                                if isinstance(wiadomosc, str) and wiadomosc != "pong":
                                    self.odbierz(wiadomosc)
            except Exception as e:  # noqa: BLE001  (sieć, uśpienie komputera: próbujemy dalej)
                log.info("zaczep: brak połączenia z przekaźnikiem (%s)", type(e).__name__)
            if czekaj(self._stop, przerwa):
                break
            przerwa = przerwa_po(przerwa)
            with self._lock:
                if not rutyny.sa_sygnaly():
                    break  # ostatnie takie zadanie usunięte
        with self._lock:
            self._watek = None


_ZACZEP: Zaczep | None = None


def zaczep() -> Zaczep:
    global _ZACZEP
    u = ustawienia()
    if _ZACZEP is None or _ZACZEP.plik.parent != Path(u.katalog_danych):
        _ZACZEP = Zaczep(u.katalog_danych, u.przekaznik_url)
    return _ZACZEP
