"""Komputer nie zasypia z bezczynności, gdy Kamil pracuje.

Mac i Windows usypiają po kilku minutach bez klawiatury, także w środku zlecenia (nocna rutyna, długi raport z telefonu).
Na czas pracy trzymamy blokadę zasypiania; po ostatnim zleceniu znika. Ekran może się wygasić, a zamknięta klapa
laptopa nadal usypia: to wybór człowieka.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)

_lock = threading.Lock()
_ile = 0
_koniec_blokady = None  # funkcja zdejmująca blokadę, gdy jest założona
po_pracy: list[Callable[[], None]] = []  # co zrobić, gdy Kamil skończył ostatnie trwające zlecenie (szybkie)


def _zaloz():
    """Zakłada blokadę zasypiania; zwraca funkcję, która ją zdejmuje, albo None (serwer na Linuksie nie zasypia)."""
    if sys.platform == "darwin":
        # -i: bez usypiania z bezczynności; -w: blokada znika sama, gdy ten proces padnie albo zostanie zabity.
        p = subprocess.Popen(  # noqa: S603
            ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def zdejmij() -> None:
            p.terminate()
            p.wait(5)

        return zdejmij
    if sys.platform == "win32":
        dosc = threading.Event()

        def trzymaj() -> None:  # Windows pamięta blokadę przy wątku, który ją założył
            es_continuous, es_system_required = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)
            dosc.wait()
            ctypes.windll.kernel32.SetThreadExecutionState(es_continuous)

        threading.Thread(target=trzymaj, name="bez-usypiania", daemon=True).start()
        return dosc.set
    return None


def trwa() -> bool:
    """Czy Kamil teraz nad czymś pracuje (aplikacja czeka z aktualizacją na koniec pracy)."""
    return _ile > 0


@contextmanager
def praca() -> Iterator[None]:
    """`with praca():` (albo dekorator) wokół pracy Kamila; blokada trzyma się, póki trwa choć jedna."""
    global _ile, _koniec_blokady
    with _lock:
        _ile += 1
        if _ile == 1:
            try:
                _koniec_blokady = _zaloz()
            except Exception:
                log.warning("nie udało się zablokować zasypiania komputera", exc_info=True)
    try:
        yield
    finally:
        with _lock:
            _ile -= 1
            koniec = _ile == 0
            if koniec and _koniec_blokady is not None:
                zdejmij, _koniec_blokady = _koniec_blokady, None
                try:
                    zdejmij()
                except Exception:
                    log.warning("nie udało się zdjąć blokady zasypiania", exc_info=True)
        for zrob in po_pracy if koniec else ():
            try:
                zrob()
            except Exception:
                log.warning("sprzątanie po pracy", exc_info=True)
