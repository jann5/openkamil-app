"""Pliki z folderu komputera Kamila otwierane przez serwer Kamila, czyli spoza piaskownicy.

Program w piaskownicy może w każdej chwili podmienić swój plik albo folder na dowiązanie do czegoś, czego sam nie
przeczyta (hasła, dane OpenKamil). Dlatego schodzimy folder po folderze i żadnego kroku nie robimy przez dowiązanie:
między sprawdzeniem a otwarciem nie ma chwili na podmianę. Windows nie umie tak otwierać, ale tam nie ma też programów
z piaskownicy, więc wystarczy sprawdzenie prawdziwej ścieżki.
"""

from __future__ import annotations

import os
import secrets
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import BinaryIO

KROKAMI = sys.platform != "win32"
_BEZ_DOWIAZAN = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_FOLDER = _BEZ_DOWIAZAN | getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
_BINARNY = getattr(os, "O_BINARY", 0)


class ZlaSciezka(OSError):
    """Ścieżka wychodzi poza folder albo prowadzi przez dowiązanie."""


def czesci(wzgledna: str) -> list[str]:
    """Kolejne części ścieżki wewnątrz folderu; ZlaSciezka, gdy mogłaby z niego wyjść."""
    t = str(wzgledna).replace("\\", "/")
    if "\0" in t or t.startswith("/") or (len(t) > 1 and t[1] == ":"):
        raise ZlaSciezka(f"„{wzgledna}” nie jest ścieżką wewnątrz folderu")
    wynik = [c for c in t.split("/") if c not in ("", ".")]
    if ".." in wynik:
        raise ZlaSciezka(f"„{wzgledna}” wychodzi poza folder")
    return wynik


@contextmanager
def _folder(korzen: Path, droga: list[str], *, zaloz: bool = False) -> Iterator[int]:
    fd = os.open(korzen, _FOLDER & ~getattr(os, "O_NOFOLLOW", 0))
    try:
        for c in droga:
            if zaloz:
                try:
                    os.mkdir(c, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            nastepny = os.open(c, _FOLDER, dir_fd=fd)
            os.close(fd)
            fd = nastepny
        yield fd
    finally:
        os.close(fd)


def _zwykla(korzen: Path, droga: list[str]) -> Path:
    p = korzen.joinpath(*droga)
    if not p.resolve().is_relative_to(korzen.resolve()):
        raise ZlaSciezka(f"„{'/'.join(droga)}” prowadzi poza folder")
    return p


def otworz(korzen: Path, wzgledna: str) -> BinaryIO:
    """Zwykły plik do odczytu. OSError: nie ma go, to folder albo dowiązanie."""
    droga = czesci(wzgledna)
    if not droga:
        raise IsADirectoryError(wzgledna)
    if not KROKAMI:
        return _zwykla(korzen, droga).open("rb")
    with _folder(korzen, droga[:-1]) as fd:
        # Bez czekania: kolejka (mkfifo) zamiast pliku zatrzymałaby serwer Kamila.
        plik = os.open(droga[-1], os.O_RDONLY | os.O_NONBLOCK | _BEZ_DOWIAZAN, dir_fd=fd)
    try:
        if not stat.S_ISREG(os.fstat(plik).st_mode):
            raise IsADirectoryError(wzgledna)
        return os.fdopen(plik, "rb")
    except BaseException:
        os.close(plik)
        raise


def czytaj(korzen: Path, wzgledna: str, limit: int) -> bytes:
    """Cały plik do `limit` bajtów; ValueError, gdy jest większy."""
    with otworz(korzen, wzgledna) as f:
        dane = f.read(limit + 1)
    if len(dane) > limit:
        raise ValueError(f"plik „{wzgledna}” jest większy niż {limit // 1024} KB")
    return dane


def zapisz(korzen: Path, wzgledna: str, dane: bytes) -> bool:
    """Zapis w całości (nowy plik obok i podmiana), z zachowaniem praw starego. True: pliku przedtem nie było."""
    droga = czesci(wzgledna)
    if not droga:
        raise IsADirectoryError(wzgledna)
    if not KROKAMI:
        p = _zwykla(korzen, droga)
        p.parent.mkdir(parents=True, exist_ok=True)
        nowy = not p.exists()
        tymczasowy = p.with_name(f".{secrets.token_hex(6)}")
        tymczasowy.write_bytes(dane)
        tymczasowy.replace(p)
        return nowy
    with _folder(korzen, droga[:-1], zaloz=True) as fd:
        prawa, nowy = 0o644, True
        try:
            st = os.stat(droga[-1], dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode):
                raise ZlaSciezka(f"„{wzgledna}” to nie jest zwykły plik")
            prawa, nowy = stat.S_IMODE(st.st_mode), False
        except FileNotFoundError:
            pass
        tymczasowy = f".{secrets.token_hex(6)}"
        plik = os.open(tymczasowy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BEZ_DOWIAZAN | _BINARNY, prawa, dir_fd=fd)
        try:
            with os.fdopen(plik, "wb") as f:
                os.fchmod(plik, prawa)
                f.write(dane)
            os.replace(tymczasowy, droga[-1], src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            try:
                os.unlink(tymczasowy, dir_fd=fd)
            except OSError:
                pass
            raise
        return nowy


def jest_folder(korzen: Path, wzgledna: str) -> bool:
    try:
        droga = czesci(wzgledna)
        if not KROKAMI:
            return _zwykla(korzen, droga).is_dir()
        with _folder(korzen, droga):
            return True
    except OSError:
        return False


def jest_plik(korzen: Path, wzgledna: str) -> bool:
    try:
        with otworz(korzen, wzgledna):
            return True
    except OSError:
        return False


def przejdz(
    korzen: Path,
    wzgledna: str = "",
    *,
    pomijaj: frozenset[str] = frozenset(),
    ukryte: bool = False,
    limit: int = 20_000,
) -> Iterator[tuple[str, os.stat_result]]:
    """Zwykłe pliki pod folderem (ścieżki względem niego), bez dowiązań, po kolei według nazw. `pomijaj`: nazwy
    folderów, do których nie wchodzimy; `limit`: tyle wpisów najwyżej oglądamy."""
    poczatek = czesci(wzgledna)
    stos: list[list[str]] = [[]]
    obejrzane = 0
    while stos:
        tu = stos.pop()
        wpisy: list[tuple[str, os.stat_result]] = []
        try:
            if KROKAMI:
                with _folder(korzen, [*poczatek, *tu]) as fd, os.scandir(fd) as it:
                    wpisy = [(e.name, e.stat(follow_symlinks=False)) for e in it]
            else:
                with os.scandir(_zwykla(korzen, [*poczatek, *tu])) as it:
                    wpisy = [(e.name, e.stat(follow_symlinks=False)) for e in it]
        except OSError:
            continue
        foldery = []
        for nazwa, st in sorted(wpisy):
            obejrzane += 1
            if obejrzane > limit:
                return
            if nazwa.startswith(".") and not ukryte:
                continue
            if stat.S_ISDIR(st.st_mode):
                if nazwa not in pomijaj:
                    foldery.append([*tu, nazwa])
            elif stat.S_ISREG(st.st_mode):
                yield str(PurePosixPath(*tu, nazwa)), st
        stos.extend(reversed(foldery))
