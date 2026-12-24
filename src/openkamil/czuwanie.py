"""Czuwanie nad połączeniem komputera z przekaźnikiem (telefon oraz Slack i Teams dodane przyciskiem).

Po uśpieniu komputera albo zmianie sieci (inne Wi-Fi, hotspot w telefonie) stare połączenie TCP często nie zamyka się
samo: nic już nie przychodzi, a wysyłanie jeszcze długo „się udaje”. Kamil uważał się wtedy za połączonego, a telefon
i Slack widziały go jako wyłączonego, aż do ponownego uruchomienia aplikacji.

Czuwanie co PING_S wysyła „ping” (przekaźnik odpowiada „pong” bez budzenia pokoju) i zrywa połączenie, gdy przez
CISZA_S nie przyszło nic. Pętla połączenia łączy się wtedy od nowa. Czas liczy zegarem ściennym: zegar monotoniczny na
Macu stoi w czasie uśpienia, a ścienny nie, więc po obudzeniu cisza od razu jest długa i połączenie wraca w kilka sekund.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)

PING_S = 15.0
CISZA_S = 40.0  # przekaźnik odpowiada na każdy „ping”, więc tyle ciszy to dwa zgubione „pong” z zapasem
SPRAWDZ_S = 5.0  # jak często patrzymy na zegar (po obudzeniu komputera najpóźniej po tylu sekundach)
NAJDLUZSZA_PRZERWA_S = 30.0  # między próbami połączenia


def przerwa_po(przerwa: float) -> float:
    """Następna przerwa między próbami połączenia: dwa razy dłuższa, najwyżej NAJDLUZSZA_PRZERWA_S."""
    return min(przerwa * 2, NAJDLUZSZA_PRZERWA_S)


def czekaj(
    stop: threading.Event, sekundy: float, *, sprawdz_s: float = SPRAWDZ_S, zegar: Callable[[], float] = time.time
) -> bool:
    """Czeka `sekundy` według zegara ściennego (True, gdy w tym czasie przyszło `stop`). Zwykłe Event.wait liczy zegarem,
    który stoi w czasie uśpienia, więc po obudzeniu komputera czekałoby jeszcze całą resztę przerwy."""
    koniec = zegar() + sekundy
    while (zostalo := koniec - zegar()) > 0:
        if stop.wait(min(zostalo, sprawdz_s)):
            return True
    return stop.is_set()


class Czuwanie:
    def __init__(
        self,
        ws,
        nazwa: str,
        *,
        ping_s: float = PING_S,
        cisza_s: float = CISZA_S,
        sprawdz_s: float = SPRAWDZ_S,
        zegar: Callable[[], float] = time.time,
    ):
        self.ws, self.nazwa = ws, nazwa
        self.ping_s, self.cisza_s, self.sprawdz_s, self._zegar = ping_s, cisza_s, sprawdz_s, zegar
        self.ostatnio = zegar()
        self.zerwane = False
        self._zajete = 0
        self._koniec = threading.Event()
        self._watek = threading.Thread(target=self._petla, daemon=True, name=f"{nazwa}-czuwanie")

    def __enter__(self) -> Czuwanie:
        self._watek.start()
        return self

    def __exit__(self, *_) -> None:
        self._koniec.set()

    def odebrano(self) -> None:
        """Coś przyszło od przekaźnika (także „pong”): połączenie żyje."""
        self.ostatnio = self._zegar()

    @contextmanager
    def praca(self) -> Iterator[None]:
        """Obsługa wiadomości, która przyszła: póki trwa, cisza się nie liczy (wiadomości czekają w buforze)."""
        self._zajete += 1
        self.odebrano()
        try:
            yield
        finally:
            self._zajete -= 1
            self.odebrano()

    def _petla(self) -> None:
        ostatni_ping: float | None = None
        while not self._koniec.is_set():
            teraz = self._zegar()
            if not self._zajete and teraz - self.ostatnio > self.cisza_s:
                log.info("%s: przekaźnik nie odpowiada od %d s, łączę od nowa", self.nazwa, teraz - self.ostatnio)
                self._zerwij()
                return
            if ostatni_ping is None or teraz - ostatni_ping >= self.ping_s or teraz < ostatni_ping:
                try:
                    self.ws.send("ping")
                except Exception:  # noqa: BLE001  (połączenie już padło: pętla połączenia sama to zauważy)
                    self._zerwij()
                    return
                ostatni_ping = teraz
            self._koniec.wait(self.sprawdz_s)

    def _zerwij(self) -> None:
        """Zamyka gniazdo od razu (bez czekania na pożegnanie, które i tak nie dojdzie), żeby odbiór się skończył."""
        self.zerwane = True
        sock = getattr(self.ws, "socket", None)
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
            else:
                self.ws.close()
        except Exception:  # noqa: BLE001  (gniazdo już zamknięte)
            log.debug("%s: zamknięcie martwego połączenia", self.nazwa, exc_info=True)
