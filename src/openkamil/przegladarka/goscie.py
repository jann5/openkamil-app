"""Osoba z zespołu pomaga Kamilowi na serwerze bez parowania urządzenia: jedno kliknięcie w Slacku otwiera jej okno.

Kamil odpowiada na kliknięcie wiadomością, którą widzi tylko ta osoba. Link z niej to jednorazowe wejście (gość):
- otwiera wyłącznie okno z jedną prośbą tej osoby, w jej osobnej przeglądarce (wybor.osobna). Rozmów, zgód, plików
  i kont właściciela gość nie ma jak dosięgnąć: telefon.py przyjmuje od niego tylko powitanie i wiadomości okna;
- żyje tylko w pamięci, do końca prośby (najwyżej WAZNOSC_S). Nowe kliknięcie unieważnia poprzedni link;
- klucz z linku służy raz: podpisuje wymianę kluczy (ECDH P-256), a obraz strony i wpisane hasło idą już kluczem,
  którego w linku nie ma. Kto zobaczy link później, nie odczyta podglądu, a drugi, kto go otworzy, dostaje „zajęte”.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from dataclasses import dataclass, field

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from openkamil import uwaga
from openkamil.pamiec import WLASCICIEL

WAZNOSC_S = 10 * 60
MAX_GOSCI = 200
KANALY = ("slack:",)  # komunikatory, w których Kamil umie odpowiedzieć tylko klikającemu


@dataclass
class Gosc:
    urz: str
    klucz: bytes  # z linku: tylko do powitania
    prosba: str
    bilet: str
    koniec: float
    sesja: bytes | None = None  # klucz po powitaniu
    przegladarka: bytes = b""  # klucz publiczny, który przywitał się pierwszy
    odpowiedz: bytes = b""  # nasz klucz publiczny dla niego
    zamek: threading.Lock = field(default_factory=threading.Lock, repr=False)


def wejdzie(p: uwaga.Prosba) -> bool:
    """Prośba osoby z zespołu, do której wchodzi się jednorazowym linkiem, a nie sparowanym urządzeniem właściciela."""
    return _z_zespolu(p) and p.kto.startswith(KANALY)


def bez_wejscia(p: uwaga.Prosba) -> bool:
    """Osoba z zespołu pisze z komunikatora, w którym nie umiemy dać linku tylko jej. Karta mówi wtedy, co zrobić
    (slowa_kart.BEZ_WEJSCIA): link na sparowane urządzenie właściciela by jej nie zadziałał."""
    return _z_zespolu(p) and not p.kto.startswith(KANALY)


def _z_zespolu(p: uwaga.Prosba) -> bool:
    from openkamil.przegladarka import zdalnie

    return p.z_przegladarki and p.osoba not in ("", WLASCICIEL) and zdalnie.bez_ekranu()


class Goscie:
    def __init__(self) -> None:
        self._goscie: dict[str, Gosc] = {}
        self._zamek = threading.Lock()

    def _sprzataj(self) -> None:
        teraz = time.time()
        for urz in [u for u, g in self._goscie.items() if g.koniec < teraz]:
            del self._goscie[urz]

    def nowy(self, prosba: str, bilet: str) -> Gosc:
        with self._zamek:
            self._sprzataj()
            for urz in [u for u, g in self._goscie.items() if g.prosba == prosba]:
                del self._goscie[urz]
            while len(self._goscie) >= MAX_GOSCI:
                del self._goscie[next(iter(self._goscie))]
            g = Gosc(secrets.token_hex(8), os.urandom(32), prosba, bilet, time.time() + WAZNOSC_S)
            self._goscie[g.urz] = g
            return g

    def daj(self, urz: str) -> Gosc | None:
        with self._zamek:
            self._sprzataj()
            return self._goscie.get(urz)

    def sa(self) -> bool:
        with self._zamek:
            self._sprzataj()
            return bool(self._goscie)


def przywitaj(g: Gosc, pokoj: str, publiczny: bytes) -> bytes | None:
    """Nasz klucz publiczny dla przeglądarki gościa. None: link otworzył już ktoś inny. ValueError: zły klucz."""
    with g.zamek:
        if g.sesja is not None:
            return g.odpowiedz if publiczny == g.przegladarka else None
        ich = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), publiczny)
        nasz = ec.generate_private_key(ec.SECP256R1())
        info = f"openkamil-gosc|{pokoj}|{g.urz}".encode()
        g.sesja = HKDF(SHA256(), 32, salt=g.klucz, info=info).derive(nasz.exchange(ec.ECDH(), ich))
        g.przegladarka = publiczny
        g.odpowiedz = nasz.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return g.odpowiedz
