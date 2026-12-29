"""Zapis na dysku obu stron: klucze par zaszyfrowane tak jak dane logowania, zlecenia każde w swoim pliku."""

from __future__ import annotations

import base64
import json
import logging
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil import klucz_serwera
from openkamil.bazy.polaczenia import _klucz

from . import protokol

log = logging.getLogger(__name__)

KATALOG = "drugi-komputer"


def _aad(urz: str) -> bytes:
    return f"openkamil-drugi-komputer:{urz}".encode()


def ukryj(urz: str, klucz: bytes) -> str:
    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(_klucz()).encrypt(nonce, klucz, _aad(urz))).decode()


def odkryj(urz: str, zapis: object) -> bytes | None:
    """None: klucz danych jest inny niż przy parowaniu (np. dane przeniesione na inny komputer), parę trzeba zrobić
    od nowa."""
    try:
        b = base64.b64decode(str(zapis), validate=True)
        return AESGCM(_klucz()).decrypt(b[:12], b[12:], _aad(urz))
    except (InvalidTag, ValueError):
        return None


class Plik:
    """Jeden plik JSON. Uszkodzony albo brakujący to pusty słownik."""

    def __init__(self, sciezka: Path):
        self.sciezka = sciezka

    def czytaj(self) -> dict:
        try:
            d = json.loads(klucz_serwera.czytaj(self.sciezka))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def zapisz(self, d: dict) -> None:
        klucz_serwera.zapisz(self.sciezka, json.dumps(d, ensure_ascii=False).encode())


class Zlecenia:
    """Stan zleceń na dysku: ten sam numer po restarcie to wciąż to samo zlecenie, więc nie ruszy drugi raz."""

    def __init__(self, katalog: Path):
        self.katalog = katalog

    def _plik(self, numer: str) -> Path:
        if not protokol.to_numer(numer):
            raise ValueError("zły numer zlecenia")
        return self.katalog / f"{numer}.json"

    def wczytaj(self) -> dict[str, dict]:
        wynik = {}
        for p in sorted(self.katalog.glob("*.json")) if self.katalog.is_dir() else ():
            d = Plik(p).czytaj()
            if protokol.to_numer(p.stem) and d:
                wynik[p.stem] = d
        return wynik

    def zapisz(self, numer: str, d: dict) -> None:
        klucz_serwera.zapisz(self._plik(numer), json.dumps(d, ensure_ascii=False).encode())

    def usun(self, numer: str) -> None:
        self._plik(numer).unlink(missing_ok=True)
