"""Porównywanie nazw plików tak, jak robi to dysk.

Dysk Maca i Windowsa nie rozróżnia wielkości liter: `Raport.txt` i `raport.txt` to jeden plik. Mac nie rozróżnia też
dwóch zapisów polskich znaków („ż” jako jeden znak albo „z” z dołożoną kropką), a oba przychodzą w nazwach plików.
Kto porównuje nazwy znak po znaku, ten bierze zmianę wielkości liter za nowy plik i zniknięcie starego, a potem
„sprząta stary”, czyli kasuje jedyny egzemplarz. Dlatego nazwy porównuje `klucz`, a o tym, czy to ten sam plik,
rozstrzyga dysk.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path


def nfc(nazwa: str) -> str:
    return unicodedata.normalize("NFC", nazwa)


def klucz(nazwa: str) -> str:
    """Ta sama nazwa mimo innej wielkości liter i innego zapisu polskich znaków."""
    return nfc(unicodedata.normalize("NFD", nazwa).casefold())


def ten_sam_plik(p: Path, nazwy: Iterable[str]) -> str | None:
    """Pod którą z `nazwy` (w tym samym folderze) leży ten sam plik co `p`. None: to osobny plik albo go nie ma."""
    k = klucz(p.name)
    for n in nazwy:
        if klucz(n) == k:
            with suppress(OSError):
                if os.path.samefile(p, p.with_name(n)):
                    return n
    return None


def nadaj_pisownie(p: Path) -> None:
    """Zapis na miejsce pliku o tej samej nazwie w innej pisowni zostawia na dysku starą pisownię. Tu dostaje nową."""
    with suppress(OSError):
        nazwy = os.listdir(p.parent)
        if p.name not in nazwy and (jest := ten_sam_plik(p, nazwy)) is not None:
            os.rename(p.with_name(jest), p)
