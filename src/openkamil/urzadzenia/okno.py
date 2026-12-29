"""Ten komputer jest tylko oknem: Kamil pracuje na innym komputerze z tego samego konta (`okno.json` w folderze danych).

Rozmowę z tamtym komputerem prowadzi samo okno aplikacji, tą samą szyfrowaną drogą co telefon. Program na tym komputerze
nie robi wtedy nic: `serwer()` nie rusza kolejki, rutyn ani komunikatorów, a `TylkoOkno` odmawia każdej prośbie spoza
krótkiej listy. Baza, pliki i ustawienia zostają nietknięte i czekają na powrót.

Tryb czytamy raz, przy starcie. Każda zmiana to zapis pliku i nowy start programu, więc nigdy nie działa pół na pół."""

from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import threading
from pathlib import Path

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from openkamil.config import ustawienia
from openkamil.zdania_serwera import tu

from . import wlaczone

log = logging.getLogger(__name__)

URUCHOMIENIE = secrets.token_hex(8)  # nowy po każdym starcie: po nim okno poznaje, że program już wstał od nowa
TYLKO_OKNO = "Kamil pracuje teraz na innym komputerze, więc tutaj nic nie robi."
_JESZCZE_NIE = object()
_tryb: object = _JESZCZE_NIE

_KONTO = "/ai/urzadzenia/konto/"
# Zgodę na zmianę maila i usunięcie konta podpisuje program na tym komputerze, także gdy Kamil pracuje na innym.
_NA_KONCIE = ("kod", "wejscie", "mail", "mail/kod", "usun", "odwolaj", "decyzja")
WOLNO = frozenset({"/zdrowie", "/ai/obecnosc", "/ai/okno", *(_KONTO + x for x in _NA_KONCIE)})
WOLNO_POD = "/ai/okno/"


def _plik() -> Path:
    return ustawienia().katalog_danych / "okno.json"


def _czytaj() -> dict | None:
    try:
        d = json.loads(_plik().read_text("utf-8"))
        return {"id": str(d["id"]), "nazwa": str(d["nazwa"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        # Plik jest, ale zepsuty. Druga praca tego samego zlecenia byłaby gorsza niż okno, które pyta, gdzie pracować.
        log.warning("okno: nie da się przeczytać %s, ten komputer zostaje samym oknem", _plik().name)
        return {"id": "", "nazwa": ""}


def tryb() -> dict | None:
    """Komputer, na którym pracuje Kamil (`id`, `nazwa`), albo None, gdy pracuje tutaj."""
    global _tryb
    if _tryb is _JESZCZE_NIE:
        _tryb = _czytaj() if wlaczone() else None
    return _tryb  # type: ignore[return-value]


def zapisz(komputer: dict | None) -> None:
    """Od następnego startu: okno podanego komputera albo znowu Kamil tutaj."""
    plik = _plik()
    if komputer is None:
        plik.unlink(missing_ok=True)
        return
    nowy = plik.with_suffix(".nowy")
    nowy.write_text(json.dumps({"id": komputer["id"], "nazwa": komputer["nazwa"]}, ensure_ascii=False), "utf-8")
    os.replace(nowy, plik)


def od_nowa(za_s: float = 0.3) -> None:
    """Zwykłe zamknięcie programu po oddaniu odpowiedzi. Aplikacja OpenKamil sama uruchamia go znowu."""
    t = threading.Timer(za_s, os.kill, (os.getpid(), signal.SIGTERM))
    t.daemon = True
    t.start()


def pilnuj_konta() -> None:
    """Start programu w trybie okna: konto ma wiedzieć, że nie ma tu Kamila, którego można prosić o dostęp."""
    from openkamil.telefon import telefony

    if (k := telefony().urzadzenia) is not None:
        k.pilnuj_okna()


class TylkoOkno:
    """W trybie okna przechodzą tylko ekrany aplikacji, konto i powrót. Reszta dostaje odmowę, zanim cokolwiek ruszy."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or tryb() is None or _wolno(scope):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        await JSONResponse({"detail": tu(TYLKO_OKNO)}, 409, headers={"X-Krok": "okno"})(scope, receive, send)


def _wolno(scope: Scope) -> bool:
    if scope["type"] != "http":
        return False
    sciezka = scope["path"]
    if sciezka in WOLNO or sciezka.startswith(WOLNO_POD) or scope["method"] == "OPTIONS":
        return True
    if scope["method"] not in ("GET", "HEAD") or (ui := ustawienia().katalog_ui) is None:
        return False
    # Pliki ekranów. Pytamy dysk, a nie listę tras, żeby nowa trasa API nie przeszła tu przypadkiem.
    plik = (ui / sciezka.lstrip("/")).resolve()
    return sciezka == "/" or (plik.is_relative_to(ui.resolve()) and plik.is_file())
