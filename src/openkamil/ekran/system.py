"""Jedno miejsce, które wybiera ekran dla systemu tego komputera: `ekran/mac.py` albo `ekran/windows.py`.

Oba moduły mają te same funkcje i te same typy, więc narzędzia nie pytają o system, tylko biorą `modul()`.
"""

from __future__ import annotations

import sys
from typing import Any


def windows() -> bool:
    return sys.platform == "win32"


def _u_czlowieka() -> bool:
    """Komputer człowieka (nie nasz hosting ani kontener) i ekran nie wyłączony ustawieniem."""
    from openkamil.config import ustawienia
    from openkamil.rozmowa.spoznienie import na_komputerze

    return bool(getattr(ustawienia(), "ekran", True)) and na_komputerze()


def na_macu() -> bool:
    return sys.platform == "darwin" and _u_czlowieka()


def na_windowsie() -> bool:
    return windows() and _u_czlowieka()


def modul() -> Any:  # noqa: ANN401 - moduł mac albo windows
    """Import dopiero tutaj: pyobjc jest tylko na Macu, a funkcje Windowsa tylko na Windowsie."""
    if windows():
        from openkamil.ekran import windows as ekran
    else:
        from openkamil.ekran import mac as ekran
    return ekran


def programy_komputera() -> Any:  # noqa: ANN401
    """Moduł z `programy`, `otworz_program`, `otworz_plik` i `bezczynnosc_s` tego systemu."""
    if windows():
        from openkamil.ekran import windows as programy
    else:
        from openkamil.ekran import zgody_mac as programy
    return programy
