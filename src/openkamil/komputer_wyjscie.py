"""Wyjście programu na komputerze Kamila: czytane na bieżąco, w całości w pliku poza piaskownicą.

W pamięci serwera zostają tylko początek i koniec (program, który pisze bez końca, nie zje mu pamięci), a plik ma całość
do limitu. Z pliku da się czytać tylko to, co przybyło od ostatniego razu, szukać w nim i czekać, aż pojawi się tekst
albo program się skończy. Samo czekanie nie zużywa AI."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

BRZEG = 64 * 1024  # więcej niż limit znaków w wyniku, także gdy każdy zajmuje cztery bajty
LIMIT_PLIKU = 20 * 1024 * 1024
PRZESKOK = "\n… (środek wyjścia pominięty: było go więcej, niż się zapisuje) …\n".encode()
MAX_TRAFIEN = 50
MAX_LINIA = 400


class Wyjscie:
    BRZEG = BRZEG

    def __init__(self, plik: Path | None = None) -> None:
        self.plik = plik
        self.poczatek = self.koniec = b""
        self.pominiete = 0  # bajty, których nie ma ani w początku, ani w końcu
        self.razem = 0
        self.zamkniete = False
        self._zmiana = threading.Condition()

    def czytaj(self, strumien) -> None:
        """`strumien.read1(n)` oddaje najwyżej n bajtów; b"" (albo OSError z terminala) to koniec programu."""
        f = None
        try:
            if self.plik is not None:
                try:
                    self.plik.parent.mkdir(parents=True, exist_ok=True)
                    f = self.plik.open("wb")
                except OSError:
                    log.warning("nie zapiszę wyjścia programu do %s", self.plik, exc_info=True)
            while True:
                try:
                    kawalek = strumien.read1(BRZEG)
                except (OSError, ValueError):
                    break
                if not kawalek:
                    break
                with self._zmiana:
                    brak = BRZEG - len(self.poczatek)
                    self.poczatek += kawalek[:brak]
                    koniec = self.koniec + kawalek[brak:]
                    self.pominiete += max(0, len(koniec) - BRZEG)
                    self.koniec = koniec[-BRZEG:]
                    if f is not None and self.razem < LIMIT_PLIKU:
                        f.write(kawalek[: LIMIT_PLIKU - self.razem])
                        f.flush()
                    self.razem += len(kawalek)
                    self._zmiana.notify_all()
        finally:
            if f is not None:
                if self.razem > LIMIT_PLIKU:
                    f.write(PRZESKOK + self.koniec)
                f.close()
            with self._zmiana:
                self.zamkniete = True
                self._zmiana.notify_all()

    def calosc(self) -> bytes:
        """Początek i koniec (to, co idzie do wyniku)."""
        with self._zmiana:
            return self.poczatek + self.koniec

    def ostatnie(self, znakow: int) -> str:
        """Koniec wyjścia programu, który jeszcze działa (dziennik serwera z projektu)."""
        with self._zmiana:
            dane = self.koniec if self.pominiete else self.poczatek + self.koniec
        return dane.decode("utf-8", "replace")[-znakow:]

    def od(self, pozycja: int) -> tuple[bytes, int, int]:
        """(nowe bajty, nowa pozycja, ile z nowych pominięto). Długi przyrost: tylko jego początek i koniec."""
        with self._zmiana:
            razem, koniec = self.razem, self.koniec
        nowe = razem - pozycja
        if nowe <= 0:
            return b"", pozycja, 0
        if self.plik is not None and razem <= LIMIT_PLIKU:
            try:
                with self.plik.open("rb") as f:
                    f.seek(pozycja)
                    if nowe <= 2 * BRZEG:
                        return f.read(nowe), razem, 0
                    pierwsze = f.read(BRZEG)
                    f.seek(razem - BRZEG)
                    return pierwsze + f.read(BRZEG), razem, nowe - 2 * BRZEG
            except OSError:
                pass
        if pozycja == 0 and razem <= len(self.poczatek) + len(koniec):
            return self.poczatek + koniec, razem, 0
        ostatnie = koniec[-min(nowe, len(koniec)) :] if koniec else self.poczatek[pozycja:razem]
        return ostatnie, razem, nowe - len(ostatnie)

    def czekaj(self, pozycja: int, tekst: str, sekundy: float, przerwij: Callable[[], bool] = lambda: False) -> bool:
        """Czeka, aż od `pozycja` pojawi się `tekst` (pusty: tylko na koniec), program się skończy, minie czas albo
        `przerwij` powie, że dość. True: tekst się pojawił."""
        koniec_czasu = time.monotonic() + sekundy
        szukany = tekst.encode()
        sprawdzone = pozycja
        while True:
            if szukany:
                nowe, razem, _ = self.od(max(pozycja, sprawdzone - len(szukany)))
                if szukany in nowe:
                    return True
                sprawdzone = razem
            zostalo = koniec_czasu - time.monotonic()
            if self.zamkniete or zostalo <= 0 or przerwij():
                return False
            with self._zmiana:
                if self.razem <= sprawdzone or not szukany:
                    self._zmiana.wait(min(0.5, zostalo))

    def szukaj(self, wzor: str) -> tuple[list[str], int]:
        """Linie z `wzor` (bez rozróżniania wielkości liter) z numerami i ile ich było w sumie."""
        szukany = wzor.casefold()
        trafienia: list[str] = []
        ile = 0
        if self.plik is not None and self.plik.is_file():
            with self.plik.open("r", encoding="utf-8", errors="replace") as f:
                for nr, linia in enumerate(f, 1):
                    if szukany in linia.casefold():
                        ile += 1
                        if len(trafienia) < MAX_TRAFIEN:
                            trafienia.append(f"{nr}: {linia.rstrip()[:MAX_LINIA]}")
        else:
            for nr, linia in enumerate(self.calosc().decode("utf-8", "replace").splitlines(), 1):
                if szukany in linia.casefold():
                    ile += 1
                    if len(trafienia) < MAX_TRAFIEN:
                        trafienia.append(f"{nr}: {linia[:MAX_LINIA]}")
        return trafienia, ile
