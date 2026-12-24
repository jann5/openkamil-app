"""Dlaczego Kamil nie wystartował: przyczyna, z którą człowiek może coś zrobić, zamiast samego śladu w dzienniku.

Serwer kończy pracę z kodem z `KODY`, a aplikacja na komputer (desktop/przyczyna-startu.js) mówi człowiekowi, co zrobić.
Na serwerze zespołu to samo zdanie trafia do dziennika. Nieznany błąd idzie dalej bez zmian."""

import errno
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import traceback
from collections.abc import Callable, Iterator
from functools import wraps

from openkamil.config import ustawienia
from openkamil.klucz_serwera import BladKlucza

# Te same kody zna desktop/przyczyna-startu.js (pilnuje tego test).
KODY = {
    "nowsze_dane": 71,
    "brak_miejsca": 72,
    "uszkodzone_dane": 73,
    "zajety_port": 74,
    "brak_kopii": 75,
    "migracja": 76,
}
OPISY = {
    "nowsze_dane": "Dane zapisała nowsza wersja OpenKamil, a ta nie umie ich otworzyć. Zainstaluj najnowszą wersję.",
    "brak_miejsca": "Na dysku brakuje miejsca. Zwolnij około 1 GB i uruchom OpenKamil jeszcze raz.",
    "uszkodzone_dane": "Plik z danymi OpenKamil jest uszkodzony. Nie usuwaj go: przywróć go z kopii zapasowej.",
    "zajety_port": "Inny program zajmuje port, na którym działa OpenKamil. Być może OpenKamil jest już uruchomiony.",
    "brak_kopii": "Nie udało się zapisać kopii danych przed aktualizacją, więc nic w nich nie zmieniono. Uruchom "
    "ponownie komputer i otwórz OpenKamil jeszcze raz.",
    "migracja": "Ta wersja nie umie przenieść danych OpenKamil do nowego układu. Dane zostały w starym układzie, więc "
    "poprzednia wersja dalej je otworzy.",
}
# Przy prawie pełnym dysku SQLite zgłasza różne błędy (np. „unable to open database file”), nie tylko „disk is full”.
MALO_MIEJSCA = 20 * 1024 * 1024


class BrakKopii(Exception):
    """Nowa wersja nie rusza bazy bez kopii sprzed zmiany (kopia_danych.przed_migracja)."""


class NieudanaMigracja(Exception):
    """Zmiana układu bazy się nie udała, a baza na pewno została w starym układzie (kopia_danych.zmiana_ukladu)."""


def _lancuch(e: BaseException | None) -> Iterator[BaseException]:
    widziane: set[int] = set()
    while e is not None and id(e) not in widziane:
        widziane.add(id(e))
        yield e
        e = e.__cause__ or e.__context__


def _malo_miejsca() -> bool:
    """Pełny dysk APFS dalej podaje wolne miejsce (21 MB na dysku 1 GB), więc liczy się też próba zapisu."""
    katalog = ustawienia().katalog_danych
    try:
        if shutil.disk_usage(katalog).free < MALO_MIEJSCA:
            return True
        with tempfile.TemporaryFile(dir=katalog) as f:
            f.write(bytes(1024 * 1024))
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        return e.errno == errno.ENOSPC
    return False


def przyczyna(e: BaseException) -> str | None:
    """Klucz z `KODY` albo None, gdy przyczyny nie znamy."""
    from alembic.script.revision import ResolutionError

    bledy = list(_lancuch(e))
    if any(isinstance(b, ResolutionError) for b in bledy):
        return "nowsze_dane"
    if any(isinstance(b, OSError) and b.errno == errno.ENOSPC for b in bledy):
        return "brak_miejsca"
    sqlite = [b for b in bledy if isinstance(b, sqlite3.Error)]
    kody = {(getattr(b, "sqlite_errorcode", None) or 0) & 0xFF for b in sqlite}
    if sqlite3.SQLITE_FULL in kody:
        return "brak_miejsca"
    if (sqlite or any(isinstance(b, OSError) for b in bledy)) and _malo_miejsca():
        return "brak_miejsca"
    if kody & {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return "uszkodzone_dane"
    if any(isinstance(b, BrakKopii) for b in bledy):
        return "brak_kopii"
    if any(isinstance(b, NieudanaMigracja) for b in bledy):
        return "migracja"
    return None


def port_zajety(host: str, port: int) -> bool:
    try:
        socket.create_server((host, port)).close()
    except OSError as e:
        return e.errno == errno.EADDRINUSE
    return False


def _zakoncz(klucz: str) -> None:
    print(f"OpenKamil nie wystartował. {OPISY[klucz]}", file=sys.stderr, flush=True)
    raise SystemExit(KODY[klucz])


def z_przyczyna(serwer: Callable[[str, int], None]) -> Callable[[str, int], None]:
    """Dla `serwer(host, port)`: znany powód braku startu staje się zdaniem i kodem wyjścia."""

    @wraps(serwer)
    def start(host: str, port: int) -> None:
        # Przed migracją i wątkami: drugi serwer nie rusza danych i nie odbiera wiadomości równolegle z pierwszym.
        if port_zajety(host, port):
            _zakoncz("zajety_port")
        try:
            serwer(host, port)
        except BladKlucza as e:  # tylko na naszym serwerze: czyta to opiekun, nie okno aplikacji
            print(f"OpenKamil nie wystartował. {e}", file=sys.stderr, flush=True)
            raise SystemExit(e.kod) from None
        except Exception as e:
            klucz = przyczyna(e)
            if klucz is None:
                raise
            traceback.print_exc()
            _zakoncz(klucz)

    return start
