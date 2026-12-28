"""Skrzynka na kod jednorazowy: okno aplikacji widzi, co robi instalator, a przekaźnik tylko skrót kodu i szyfrogram.

Druga strona i wektor testowy: deploy/przekaznik/skrzynka.js i skrzynka.wektor.json. Kodu nie ma w adresie, w argumentach,
w środowisku ani w dzienniku."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

from openkamil.serwer_wspolny.centrala import BladSieci, Centrala, Odmowa

WZOR_KODU = re.compile(r"[A-Za-z0-9_-]{43}")
TRESC, NONCE = 1024, 16
CO_ILE_S, PO_CZASIE_CO_ILE_S = 20, 60  # skrzynka przyjmuje 300 wpisów, a wolne łącze pobiera obraz godzinami
CZESTE_WPISY, NAJWYZEJ_WPISOW = 120, 280


class ZlyKod(Exception):
    """`powod`: zly, zuzyty, wygasl albo nieznana."""

    def __init__(self, powod: str):
        super().__init__(powod)
        self.powod = powod


def _hkdf(ikm: bytes, sol: bytes, info: bytes, ile: int) -> bytes:
    prk = hmac.new(sol or bytes(32), ikm, hashlib.sha256).digest()
    wynik = blok = b""
    i = 1
    while len(wynik) < ile:
        blok = hmac.new(prk, blok + info + bytes([i]), hashlib.sha256).digest()
        wynik, i = wynik + blok, i + 1
    return wynik[:ile]


def z_kodu(kod: str) -> bytes:
    if not WZOR_KODU.fullmatch(kod):
        raise ZlyKod("zly")
    return base64.urlsafe_b64decode(kod + "=")


def id_skrzynki(kod: bytes) -> str:
    return _hkdf(kod, b"", b"openkamil/skrzynka/id/1", 32).hex()


def zaszyfruj(kod: bytes, tekst: str, nonce: bytes | None = None) -> str:
    jawne = tekst.encode()
    if len(jawne) > TRESC:
        raise ValueError("za długa treść")
    nonce = nonce or os.urandom(NONCE)
    k = _hkdf(kod, nonce, b"openkamil/skrzynka/tresc/1", TRESC + 32)
    szyfrogram = bytes(a ^ b for a, b in zip(jawne.ljust(TRESC), k))  # noqa: B905  (strict= dopiero od Pythona 3.10)
    znacznik = hmac.new(k[TRESC:], nonce + szyfrogram, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + szyfrogram + znacznik).rstrip(b"=").decode()


class Skrzynka:
    """Ostatni stan idzie jeszcze raz co CO_ILE_S, żeby okno odróżniło długie pobieranie od zerwanego połączenia."""

    def __init__(self, c: Centrala, kod: str):
        self._c, self._kod = c, z_kodu(kod)
        self._adres = f"/przekaznik/skrzynka/{id_skrzynki(self._kod)}/stan"
        self._proba, self._nr, self._stan = secrets.token_hex(16), 0, {}
        self._lock, self._koniec = threading.Lock(), threading.Event()

    def _wyslij(self) -> None:
        with self._lock:
            self._nr += 1
            tresc = {"v": 1, "nr": self._nr, **self._stan, "kiedy": int(time.time())}
            dane = zaszyfruj(self._kod, json.dumps(tresc, ensure_ascii=False, separators=(",", ":")))
            self._c.zapytaj("POST", self._adres, {"proba": self._proba, "nr": self._nr, "dane": dane})

    def zajmij(self) -> None:
        """Pierwszy wpis wiąże kod z tą próbą. Dopiero po nim instalator może czegokolwiek dotknąć."""
        self._stan = {"stan": "instaluje", "krok": "sprawdzam"}
        try:
            self._wyslij()
        except Odmowa as e:
            raise ZlyKod({409: "zuzyty", 410: "wygasl"}.get(e.status, "nieznana")) from None
        threading.Thread(target=self._powtarzaj, daemon=True, name="skrzynka").start()

    def _powtarzaj(self) -> None:
        while not self._koniec.wait(CO_ILE_S if self._nr < CZESTE_WPISY else PO_CZASIE_CO_ILE_S):
            if self._nr < NAJWYZEJ_WPISOW:
                with contextlib.suppress(BladSieci, Odmowa):
                    self._wyslij()

    def powiedz(self, stan: str, **pola: object) -> None:
        """Nowy krok idzie od razu; sam procent poczeka na następne powtórzenie."""
        nowy = {"stan": stan, **pola}
        ten_sam_krok = {**nowy, "procent": 0} == {**self._stan, "procent": 0}
        self._stan = nowy
        if not ten_sam_krok:
            with contextlib.suppress(BladSieci, Odmowa):  # okno dowie się przy następnym powtórzeniu
                self._wyslij()

    def zakoncz(self, stan: str, najdluzej_s: float = 120, **pola: object) -> bool:
        """Ostatnie słowo: ponawiane, aż dojdzie. False: okno się nie dowie."""
        self._koniec.set()
        self._stan = {"stan": stan, **pola}
        do = time.monotonic() + najdluzej_s
        while True:
            try:
                self._wyslij()
                return True
            except Odmowa:
                return False
            except BladSieci:
                if time.monotonic() > do:
                    return False
                time.sleep(3)
