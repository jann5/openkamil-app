"""Porty, pod którymi działają adresy projektów (bramka.py).

Port jest częścią adresu: od niego zależą zakładki człowieka i to, co strona zapisała w przeglądarce. Dlatego raz wybrany
zostaje na zawsze. Gdy przy starcie zajmuje go inny program, adresy działają na zapasowym, też stałym, a my próbujemy
odzyskać właściwy. Po odzyskaniu działają oba, bo zapasowy ktoś mógł już dostać w rozmowie.
"""

from __future__ import annotations

import logging
import random
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from typing import Any

from openkamil import komputer
from openkamil.projekty import rejestr

log = logging.getLogger(__name__)

# Poza zakresem, z którego systemy na Macu i Windowsie same rozdają porty programom, więc po restarcie zwykle jest wolny.
ZAKRES = range(47700, 47800)
MAX_PORTOW = 3
ZWOLNI_S = 4.0  # po aktualizacji poprzednia wersja OpenKamil chwilę jeszcze trzyma swój port
CZESTO_S, RZADKO_S = 2.0, 30.0


class Serwer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 128
    allow_reuse_address = sys.platform != "win32"  # tam pozwoliłoby to dwóm programom słuchać na tym samym porcie

    def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: ANN401
        if not isinstance(sys.exc_info()[1], OSError):  # przeglądarka zamknęła połączenie: zwykła rzecz
            log.exception("bramka projektów")


_blokada = threading.Lock()
_serwery: dict[int, Serwer] = {}
_znane: list[int] = []  # w kolejności ważności; pierwszy to stały port adresów
_koniec = threading.Event()


def port(obsluga: type[BaseHTTPRequestHandler]) -> int:
    """Port, pod którym adresy teraz działają; pierwsze wołanie zaczyna nasłuch."""
    with _blokada:
        if not _serwery:
            _rusz(obsluga)
        return next(p for p in _znane if p in _serwery)


def nasz(port_: int | None) -> bool:
    return port_ in _serwery


def zajety() -> int | None:
    """Stały port adresów, gdy trzyma go inny program."""
    with _blokada:
        return _znane[0] if _serwery and _znane[0] not in _serwery else None


def zamknij() -> None:
    with _blokada:
        _koniec.set()
        zywe = list(_serwery.values())
        _serwery.clear()
        _znane.clear()
    for s in zywe:
        s.shutdown()
        s.server_close()


def _rusz(obsluga: type[BaseHTTPRequestHandler]) -> None:
    global _koniec
    znane = rejestr.porty_bramki()
    do = time.monotonic() + ZWOLNI_S
    while znane:
        for p in znane:
            _sluchaj(p, obsluga)
        if znane[0] in _serwery or time.monotonic() > do:
            break
        time.sleep(0.2)
    if not _serwery:
        nowy = next((p for p in random.sample(ZAKRES, len(ZAKRES)) if _sluchaj(p, obsluga)), None)
        znane = [*znane[: MAX_PORTOW - 1], nowy or _dowolny(obsluga)]
        rejestr.zapisz_porty(znane)
    _znane[:] = znane
    if znane[0] not in _serwery:
        log.warning("port adresów projektów %s jest zajęty, na razie działa zapasowy", znane[0])
        _koniec = threading.Event()
        threading.Thread(target=_odzyskaj, args=(obsluga, _koniec), name="projekty-port", daemon=True).start()


def _sluchaj(port_: int, obsluga: type[BaseHTTPRequestHandler]) -> int | None:
    if port_ and port_ in _serwery:
        return port_
    try:
        s = Serwer(("127.0.0.1", port_), obsluga)
    except OSError:
        return None
    port_ = s.server_address[1]
    threading.Thread(target=s.serve_forever, name=f"projekty-bramka-{port_}", daemon=True).start()
    # Programy z piaskownicy nie dostaną zgody na ten port: strona innego projektu nie jest dla nich.
    komputer.chron_port(f"http://127.0.0.1:{port_}")
    _serwery[port_] = s
    return port_


def _dowolny(obsluga: type[BaseHTTPRequestHandler]) -> int:
    if (p := _sluchaj(0, obsluga)) is None:
        raise OSError("nie ma wolnego portu na adresy projektów")
    return p


def _odzyskaj(obsluga: type[BaseHTTPRequestHandler], koniec: threading.Event) -> None:
    od = time.monotonic()
    while not koniec.wait(CZESTO_S if time.monotonic() - od < 60 else RZADKO_S):
        with _blokada:
            if koniec.is_set():
                return
            if _sluchaj(_znane[0], obsluga):
                log.info("adresy projektów wróciły na port %s", _znane[0])
                return
