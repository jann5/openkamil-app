"""Najprostszy klient protokołu DevTools: JSON przez WebSocket, odpowiedź po numerze polecenia.

Zdarzenia dostaje `na_zdarzenie` (kto go nie ustawi, ten ich nie widzi). Gdy zwróci okienko strony, trwające polecenie
kończy się od razu: strona z otwartym okienkiem i tak na nie nie odpowie."""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from typing import Any

from websockets.sync.client import connect

MIEDZY_STRONAMI = "Not attached to an active page"


class BladCDP(Exception):
    """Przeglądarka odpowiedziała błędem albo połączenie się urwało."""


class OkienkoStrony(BladCDP):
    """Strona pyta w okienku (confirm, prompt, „opuścić stronę?”) i nic nie zrobi, dopóki nie dostanie odpowiedzi.

    `okienko`: {"id", "typ": pytanie | pole | wyjscie, "tekst", "domyslny", "strona"}."""

    def __init__(self, okienko: dict) -> None:
        super().__init__("strona czeka na odpowiedź w okienku")
        self.okienko = okienko


class Polaczenie:
    def __init__(self, adres: str, czas: float = 20.0, otwarcie: float = 5.0) -> None:
        self._czas = czas
        self.urwane = False  # połączenie padło (nie: przeglądarka odpowiedziała błędem albo za późno)
        self._numery = itertools.count(1)
        self.na_zdarzenie: Callable[[dict], dict | None] | None = None
        try:
            # proxy=None: połączenie tylko z przeglądarką na tym komputerze, nigdy przez serwer pośredniczący.
            # __enter__: tak websockets chce otwartego połączenia bez bloku with (zamyka je zamknij()).
            # max_queue=None: stałe połączenie dostaje zdarzenia także wtedy, gdy nikt ich akurat nie czyta.
            self._ws = connect(
                adres, open_timeout=otwarcie, max_size=64 * 2**20, max_queue=None, proxy=None
            ).__enter__()
        except Exception as e:  # noqa: BLE001 - każdy błąd połączenia ma ten sam skutek dla wołającego
            raise BladCDP(f"brak połączenia z przeglądarką: {e}") from e

    def __enter__(self) -> Polaczenie:
        return self

    def __exit__(self, *_: object) -> None:
        self.zamknij()

    def zamknij(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001, S110 - zamykanie po błędzie
            pass

    def _zdarzenie(self, m: dict) -> dict | None:
        return self.na_zdarzenie(m) if self.na_zdarzenie and "method" in m else None

    def odbierz(self) -> None:
        """Zdarzenia, które przyszły między poleceniami. Na nic nie czeka."""
        try:
            while True:
                self._zdarzenie(json.loads(self._ws.recv(timeout=0)))
        except TimeoutError:
            return
        except Exception as e:  # noqa: BLE001 - zerwane połączenie, zły JSON
            self.urwane = True
            raise BladCDP(f"połączenie z przeglądarką się urwało: {e}") from e

    def sluchaj(self) -> None:
        """Zdarzenia aż do końca połączenia. Dla osobnego wątku: nikt inny nie może wtedy czekać tu na odpowiedź."""
        try:
            while True:
                self._zdarzenie(json.loads(self._ws.recv()))
        except Exception:  # noqa: BLE001 - zamknięte albo zerwane połączenie
            self.urwane = True

    def nadaj(self, metoda: str, parametry: dict | None = None, sesja: str = "") -> int:
        """Wysyła polecenie i nie czeka na odpowiedź. Zwraca jego numer."""
        nr = next(self._numery)
        polecenie = {"id": nr, "method": metoda, "params": parametry or {}}
        self._ws.send(json.dumps({**polecenie, "sessionId": sesja} if sesja else polecenie))
        return nr

    def wyslij(self, metoda: str, parametry: dict | None = None, czas: float | None = None, sesja: str = "") -> dict:
        """`sesja`: karta podpięta do tego połączenia (Target.attachToTarget); bez niej polecenie idzie do jego celu."""
        start = time.monotonic()
        koniec = start + (czas or self._czas)
        try:
            nr = self.nadaj(metoda, parametry, sesja)
            while True:
                zostalo = koniec - time.monotonic()
                if zostalo <= 0:
                    raise BladCDP(f"przeglądarka nie odpowiedziała na {metoda}")
                m: Any = json.loads(self._ws.recv(timeout=zostalo))
                if m.get("id") != nr:
                    # Zdarzenie albo odpowiedź na coś innego. Okienko innej karty nie przerywa tego polecenia.
                    if (okienko := self._zdarzenie(m)) and m.get("sessionId", "") == sesja:
                        raise OkienkoStrony(okienko)
                    continue
                if "error" in m:
                    # Między starą a nową stroną: polecenie odrzucone, nic nie zrobiło, więc idzie jeszcze raz.
                    if MIEDZY_STRONAMI in str(m["error"]) and time.monotonic() < min(start + 5, koniec - 0.5):
                        time.sleep(0.05)
                        nr = self.nadaj(metoda, parametry, sesja)
                        continue
                    raise BladCDP(str(m["error"].get("message") or m["error"]))
                return m.get("result") or {}
        except BladCDP:
            raise
        except TimeoutError as e:
            raise BladCDP(f"przeglądarka nie odpowiedziała na {metoda}") from e
        except Exception as e:  # noqa: BLE001 - zerwane połączenie, zły JSON
            self.urwane = True
            raise BladCDP(f"połączenie z przeglądarką się urwało: {e}") from e
