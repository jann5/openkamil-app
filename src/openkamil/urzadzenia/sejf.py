"""Tajne dane tego komputera do łączenia urządzeń: `urzadzenia.json`, tylko dla konta, na którym działa Kamil.

Stały klucz i numer komputera, dwa osobne pokoje w przekaźniku, wejście na konto OpenKamil i numery decyzji, które już
zadziałały. Numery są na dysku, więc nagrana decyzja nie zadziała drugi raz także po ponownym uruchomieniu Kamila."""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec

from openkamil import klucz_serwera

from . import protokol as p

log = logging.getLogger(__name__)

PLIK = "urzadzenia.json"
NAJWIECEJ_NUMEROW = 2000


class Zegar:
    """Sekundy, których nie da się cofnąć. Zegar monotoniczny na Macu stoi w czasie uśpienia, a ścienny człowiek może
    przestawić, więc liczy się większy z dwóch przyrostów. Najwyżej coś wygaśnie za wcześnie."""

    def __init__(self, scienny: Callable[[], float] = time.time, rowny: Callable[[], float] = time.monotonic):
        self._scienny, self._rowny = scienny, rowny
        self._ostatnio = (scienny(), rowny())
        self._minelo = 0.0
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            teraz = (self._scienny(), self._rowny())
            self._minelo += max(teraz[0] - self._ostatnio[0], teraz[1] - self._ostatnio[1], 0.0)
            self._ostatnio = teraz
            return self._minelo


def _pokoj() -> dict:
    return {"pokoj": secrets.token_hex(16), "token": secrets.token_hex(32)}


class Sejf:
    def __init__(self, katalog: Path):
        self.plik = Path(katalog) / PLIK
        self.lock = threading.RLock()
        self.dane = self._wczytaj()
        self.klucz = p.z_prywatnego(self.dane["klucz"])
        self.publiczny = p.publiczny(self.klucz)
        self.komputer: str = self.dane["komputer"]

    def _wczytaj(self) -> dict:
        try:
            d = json.loads(klucz_serwera.czytaj(self.plik))
            p.z_prywatnego(d["klucz"])
            if d["komputer"] and d["pokoje"]["kod"]["token"] and d["pokoje"]["prosby"]["token"]:
                return d
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            # Nowy numer komputera, więc żadna decyzja podpisana dla poprzedniego już tu nie zadziała.
            log.warning("urządzenia: nieczytelny plik %s, zaczynam od nowa", self.plik.name)
        nowe = {
            "komputer": secrets.token_hex(16),
            "klucz": p.zapisz_prywatny(p.nowy_klucz()),
            "znak": secrets.token_hex(32),  # po nim konto poznaje ten komputer po ponownym zalogowaniu
            "pokoje": {"kod": _pokoj(), "prosby": _pokoj()},
            "konto": None,
            "zuzyte": {},
            "prog": 0,
            "obsluzone": {},
        }
        klucz_serwera.zapisz(
            self.plik, json.dumps(nowe).encode()
        )  # numer i klucz komputera nie zmieniają się po starcie
        return nowe

    def klucz_zgody(self) -> ec.EllipticCurvePrivateKey:
        """Osobny klucz tylko do zgód na usunięcie konta i zmianę maila. Powstaje przy pierwszym logowaniu."""
        with self.lock:
            if not self.dane.get("klucz_zgody"):
                self.ustaw(klucz_zgody=p.zapisz_prywatny(p.nowy_klucz()))
            return p.z_prywatnego(self.dane["klucz_zgody"])

    def zapisz(self) -> None:
        with self.lock:
            klucz_serwera.zapisz(self.plik, json.dumps(self.dane).encode())

    def ustaw(self, **pola: object) -> None:
        with self.lock:
            self.dane.update(pola)
            self.zapisz()

    def nowy_pokoj_prosb(self) -> None:
        """Stary adres przestaje działać: kto go poznał, nie ma już dokąd pukać."""
        with self.lock:
            self.dane["pokoje"]["prosby"] = _pokoj()
            self.zapisz()

    def zuzyj(self, numer: str, czas_ms: int) -> bool:
        """Zapisuje numer decyzji, zanim ona zadziała. False: ten numer już był albo jest starszy niż najstarszy pamiętany."""
        with self.lock:
            zuzyte = self.dane["zuzyte"]
            if numer in zuzyte or czas_ms <= self.dane["prog"]:
                return False
            zuzyte[numer] = czas_ms
            for stary in sorted(zuzyte, key=zuzyte.get)[:-NAJWIECEJ_NUMEROW]:
                self.dane["prog"] = max(self.dane["prog"], zuzyte.pop(stary))
            self.zapisz()
            return True
