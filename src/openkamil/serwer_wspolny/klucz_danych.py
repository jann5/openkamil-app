"""Klucz do haseł Kamila (skrzynki, Slack, sparowane urządzenia): 32 losowe bajty na maszynie, poza wolumenem z danymi,
więc sam wyciek danych haseł nie odsłania.

Powstaje tylko razem z nowym, pustym wolumenem. Są dane, a klucza nie ma: Kamil nie wstaje, bo nowy klucz starych haseł
nie otworzy. Do folderu z kluczem wchodzi tylko root (0700). Sam plik jest 0444: Kamil w kontenerze (10001) dostaje go
podłączony tylko do odczytu, a program na maszynie nie ma uprawnień, żeby oddać mu plik na własność."""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path

ILE = 32
W_KONTENERZE = "/run/openkamil/klucz-danych"
# Sama ścieżka, nigdy klucz. Gdy zmienna jest, Kamil bez tego pliku nie wstaje.
ZMIENNA = "OPENKAMIL_PLIK_KLUCZA_DANYCH"
KOD_ZLEGO_KLUCZA = 77  # tak kończy Kamil, gdy klucza brakuje albo nie pasuje do danych (openkamil/klucz_serwera.py)


def odczytaj(p: Path) -> bytes | None:
    """`None`, gdy klucza nie ma albo ma zły rozmiar."""
    try:
        k = p.read_bytes()
    except OSError:
        return None
    return k if len(k) == ILE else None


def zapisz(p: Path, klucz: bytes) -> None:
    if len(klucz) != ILE:
        raise ValueError("zły rozmiar klucza")
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".zapis-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(klucz)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o444)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def zaloz(p: Path) -> None:
    if odczytaj(p) is None:
        zapisz(p, secrets.token_bytes(ILE))
