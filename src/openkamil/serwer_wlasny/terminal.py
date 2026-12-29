"""Słowa w terminalu: po polsku albo po angielsku."""

from __future__ import annotations

import contextlib
import os
import sys

_jezyk = "pl" if (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").startswith("pl") else "en"


def ustaw_jezyk(j: str | None) -> None:
    global _jezyk
    _jezyk = j if j in ("pl", "en") else _jezyk


def jezyk() -> str:
    return _jezyk


def m(pl: str, en: str) -> str:
    return pl if _jezyk == "pl" else en


def mow(pl: str, en: str, blad: bool = False) -> None:
    with contextlib.suppress(OSError, ValueError):  # zerwane SSH nie przerywa sprzątania
        print(m(pl, en), file=sys.stderr if blad else sys.stdout, flush=True)
