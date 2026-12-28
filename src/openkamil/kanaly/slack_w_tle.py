"""Resztę rozmowy, na którą Slack nie wpuścił od razu, Kamil dociąga w tle: bez pośpiechu i w granicach limitu Slacka.

Człowiek nie czeka: dostaje odpowiedź z tego, co już jest, razem ze zdaniem, czego brakuje i ile to potrwa. Tu idzie
najwyżej tyle pytań, na ile Slack pozwala (Retry-After pilnuje `slack_odebrane.Klient`), a strony trafiają do odebranych
wiadomości. Następne czytanie bierze je stamtąd od razu. Kto może je zobaczyć, sprawdza jak zawsze samo narzędzie.

Jeden wątek programu na zespół. Najpierw to, o co ktoś pytał ostatnio."""

from __future__ import annotations

import logging
import threading
from typing import Any, Protocol

from slack_sdk.errors import SlackApiError

from openkamil.kanaly import slack_odebrane

log = logging.getLogger(__name__)

NARAZ = 40  # tyle rozmów czeka w kolejce; starsze prośby wypadają
ODSTEP_S = 5.0  # tyle po przerwie: kto czeka na odpowiedź, pyta pierwszy
USTAP_S = 25.0  # a gdy ktoś przed chwilą odszedł z niczym, zostawiamy mu więcej miejsca


class Czytanie(Protocol):
    koniec: bool
    w_tle: bool

    def czytaj(self, czekaj: float) -> None: ...
    def czeka(self) -> int: ...


_lock = threading.Lock()
_stop = threading.Event()
_kolejki: dict[str, dict[tuple, Czytanie]] = {}  # zespół → rozmowa → czytanie, najnowsze na końcu
_pracuje: set[str] = set()


def mozna(client: Any) -> bool:
    """Czy to, co przyjdzie, zostanie zapisane. Gdy nie (Slack bez limitu, odłączony), w tle nie ma po co czytać."""
    return isinstance(client, slack_odebrane.Klient) and client.zapisuje()


def dociagaj(client: Any, klucz: tuple, czytanie: Czytanie) -> bool:
    """Dokłada rozmowę do kolejki. `czytanie` jest od teraz tylko nasze. False: tu się nie da, czyta samo narzędzie."""
    if not mozna(client):
        return False
    zespol = client.zespol
    czytanie.w_tle = True
    with _lock:
        kolejka = _kolejki.setdefault(zespol, {})
        kolejka.pop(klucz, None)
        kolejka[klucz] = czytanie
        while len(kolejka) > NARAZ:
            del kolejka[next(iter(kolejka))]
        if zespol in _pracuje:
            return True
        _pracuje.add(zespol)
    _uruchom(client)
    return True


def _uruchom(client: Any) -> None:
    threading.Thread(target=_pracuj, args=(client,), name="slack-w-tle", daemon=True).start()


def _pracuj(client: Any) -> None:
    ile: float | None = 0.0
    while ile is not None and not _stop.wait(ile):
        ile = krok(client)


def krok(client: Any) -> float | None:
    """Czyta, ile Slack teraz da. Zwraca, za ile sekund następny raz. None: nie ma już nic do zrobienia."""
    zespol = client.zespol
    with _lock:
        kolejka = _kolejki.get(zespol) or {}
        if not kolejka or not mozna(client):
            _kolejki.pop(zespol, None)
            _pracuje.discard(zespol)
            return None
        klucz, c = next(reversed(kolejka.items()))
    if slack_odebrane.trzeba_uzgodnic(zespol):  # do tego czasu nic by się nie zapisało
        return USTAP_S
    try:
        with slack_odebrane.bez_pierwszenstwa():
            c.czytaj(0)
        gotowe = c.koniec
    except SlackApiError as e:
        gotowe = slack_odebrane._kod(e) != "ratelimited"
    except Exception:  # noqa: BLE001  (jedna rozmowa nie zatrzymuje pozostałych)
        log.warning("reszta rozmowy ze Slacka w tle", exc_info=True)
        gotowe = True
    if gotowe:
        with _lock:
            if kolejka.get(klucz) is c:
                del kolejka[klucz]
        return 0.0
    return c.czeka() + (USTAP_S if slack_odebrane.ktos_czeka(zespol) else ODSTEP_S)


def zapomnij() -> None:
    """Slack odłączony: nie ma czego ani za kogo czytać."""
    with _lock:
        _kolejki.clear()
