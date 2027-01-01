"""Jedna strona „dom” i jedna strona „laptop” na działającą aplikację. None, gdy funkcja jest wyłączona."""

from __future__ import annotations

import platform
import shutil
import subprocess
import threading

from openkamil.config import ustawienia

from . import wlaczone
from .dom import Dom
from .laptop import Laptop

_laptop: Laptop | None = None
_blokada = threading.Lock()


def nazwa_komputera() -> str:
    """Nazwa, którą człowiek zna z ustawień systemu; bez niej nazwa w sieci."""
    if (program := shutil.which("scutil")) is not None:
        try:
            w = subprocess.run(  # noqa: S603
                [program, "--get", "ComputerName"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if w.returncode == 0 and w.stdout.strip():
                return w.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.node().removesuffix(".local")


def dom() -> Dom | None:
    if not wlaczone():
        return None
    from openkamil.telefon import telefony

    return telefony().komputery


def laptop() -> Laptop | None:
    global _laptop
    if not wlaczone():
        return None
    from . import karta, powrot

    with _blokada:
        if _laptop is None:
            u = ustawienia()
            _laptop = Laptop(u.katalog_danych, u.przekaznik_url, nazwa_komputera())
            _laptop.przy_kartach = karta.odswiez
            powrot.po_starcie(_laptop)
        return _laptop
