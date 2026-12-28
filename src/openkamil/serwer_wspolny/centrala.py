"""Rozmowa maszyny z openkamil.com („centralą”). Maszyna zawsze pyta pierwsza, nikt nie łączy się do niej.

Token idzie tylko do centrali i nigdy za przekierowaniem. Kopie jadą na jednorazowe adresy magazynu, już bez tokenu."""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

MAX_ODPOWIEDZ = 256 * 1024
KAWALEK = 1024 * 1024


class BladSieci(Exception):
    """Nie doszło albo centrala ma kłopot: następna próba za chwilę."""


class Odmowa(Exception):
    """Centrala odpowiedziała „nie” (4xx): ponawianie nic nie da."""

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class _BezPrzekierowan(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def sprawdz_adres(adres: str) -> str:
    """Tylko https; zwykłe http wyłącznie do tej samej maszyny (próby)."""
    u = urlsplit(adres)
    if u.scheme == "https" and u.hostname or u.scheme == "http" and u.hostname == "127.0.0.1":
        return adres
    raise BladSieci("adres bez https")


class Centrala:
    def __init__(self, adres: str, token: str | None = None):
        self.adres, self.token = sprawdz_adres(adres.rstrip("/")), token
        self._otworz = urllib.request.build_opener(urllib.request.ProxyHandler({}), _BezPrzekierowan()).open

    def _wyslij(self, z: urllib.request.Request, czas: float):
        try:
            return self._otworz(z, timeout=czas)
        except urllib.error.HTTPError as e:
            e.close()
            if 400 <= e.code < 500 and e.code not in (408, 425, 429):
                raise Odmowa(e.code) from None
            raise BladSieci(f"HTTP {e.code}") from None
        except (OSError, ValueError) as e:
            raise BladSieci(type(e).__name__) from None

    def _zadanie(self, metoda: str, sciezka: str, cialo: object = None) -> urllib.request.Request:
        n = {"User-Agent": "openkamil-serwer", "Accept": "application/json"}
        if self.token:
            n["Authorization"] = f"Bearer {self.token}"
        if cialo is not None:
            n["Content-Type"] = "application/json"
        dane = None if cialo is None else json.dumps(cialo).encode()
        return urllib.request.Request(self.adres + sciezka, method=metoda, data=dane, headers=n)

    def zapytaj(self, metoda: str, sciezka: str, cialo: object = None) -> dict:
        with self._wyslij(self._zadanie(metoda, sciezka, cialo), 30) as r:
            try:
                d = json.loads(r.read(MAX_ODPOWIEDZ) or b"{}")
            except (OSError, ValueError):
                raise BladSieci("nieczytelna odpowiedź") from None
        if not isinstance(d, dict):
            raise BladSieci("nieczytelna odpowiedź")
        return d

    def maly_plik(self, sciezka: str, limit: int = 64 * 1024) -> bytes:
        with self._wyslij(self._zadanie("GET", sciezka), 30) as r:
            try:
                d = r.read(limit + 1)
            except OSError as e:
                raise BladSieci(type(e).__name__) from None
        if len(d) > limit:
            raise BladSieci("za duży plik")
        return d

    def pobierz(self, sciezka: str, cel: Path, rozmiar: int, sha256: str) -> None:
        """Duży plik z centrali. Na dysku zostaje tylko taki, który ma zapowiedziany rozmiar i skrót."""
        self._pobierz(self._zadanie("GET", sciezka), cel, rozmiar, sha256)

    def pobierz_z_magazynu(self, adres: str, cel: Path, rozmiar: int, sha256: str) -> None:
        self._pobierz(urllib.request.Request(sprawdz_adres(adres)), cel, rozmiar, sha256)

    def _pobierz(self, z: urllib.request.Request, cel: Path, rozmiar: int, sha256: str) -> None:
        h, ile = hashlib.sha256(), 0
        try:
            with self._wyslij(z, 60) as r, open(cel, "wb") as f:
                while kawalek := r.read(KAWALEK):
                    ile += len(kawalek)
                    if ile > rozmiar:
                        break
                    h.update(kawalek)
                    f.write(kawalek)
            if ile != rozmiar or h.hexdigest() != sha256:
                raise BladSieci("plik inny niż zapowiedziany")
        except BaseException as e:
            cel.unlink(missing_ok=True)
            if isinstance(e, OSError):
                raise BladSieci(type(e).__name__) from None
            raise

    def wyslij_do_magazynu(self, adres: str, naglowki: dict, plik: Path) -> None:
        n = {str(k): str(v) for k, v in naglowki.items()}
        n["Content-Length"] = str(plik.stat().st_size)
        with open(plik, "rb") as f:
            z = urllib.request.Request(sprawdz_adres(adres), method="PUT", data=f, headers=n)
            with self._wyslij(z, 120) as r:
                r.read(KAWALEK)
