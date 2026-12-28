"""Kopiowanie folderów projektu między wersją roboczą, kopią do prób i wersją ludzi.

Program projektu mógł w swoim folderze położyć dowiązanie, więc, jak w `pliki`, schodzimy folder po folderze i przez
dowiązania nie przechodzimy: w kopii dowiązanie zostaje dowiązaniem. Na Macu pliki się klonuje, więc kopia pakietów nie
zajmuje miejsca i trwa chwilę. Prawa i czas zmiany zostają te same, bo po nich poznajemy, co zmienił program.
"""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import stat
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path

from openkamil.projekty import pliki

PAKIETY = frozenset({"node_modules", ".venv", "venv"})
ZBEDNE = frozenset({"__pycache__", ".git", ".cache", ".DS_Store"})
MAX_WPISOW = 400_000
_ODCZYT = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_BEZ_DOWIAZAN = 1  # CLONE_NOFOLLOW

Wybor = Callable[[str, os.stat_result], bool]


@cache
def _libc() -> ctypes.CDLL | None:
    if sys.platform != "darwin":
        return None
    try:
        c = ctypes.CDLL(None, use_errno=True)
        c.fclonefileat.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        c.clonefileat.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        return c
    except (OSError, AttributeError):
        return None


def _sklonuj_folder(z: int, nazwa: str, do: int) -> bool:
    c = _libc()
    b = os.fsencode(nazwa)
    return c is not None and c.clonefileat(z, b, do, b, _BEZ_DOWIAZAN) == 0


def _usun_wpis(fd: int, nazwa: str) -> None:
    try:
        st = os.stat(nazwa, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(nazwa, dir_fd=fd)
    else:
        os.unlink(nazwa, dir_fd=fd)


def _plik_fd(z: int, nazwa: str, do: int, cel: str) -> None:
    """Jeden zwykły plik: klon, a gdy się nie da, zwykła kopia. Istniejący cel zastępuje."""
    f = os.open(nazwa, _ODCZYT, dir_fd=z)
    try:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode):
            return
        _usun_wpis(do, cel)
        c = _libc()
        if c is not None and c.fclonefileat(f, do, os.fsencode(cel), 0) == 0:
            return
        g = os.open(cel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=do)
        with os.fdopen(g, "wb") as wyj, os.fdopen(os.dup(f), "rb") as wej:
            shutil.copyfileobj(wej, wyj, 1 << 20)
            wyj.flush()
            os.fchmod(g, stat.S_IMODE(st.st_mode))
            os.utime(g, ns=(st.st_atime_ns, st.st_mtime_ns))
    finally:
        os.close(f)


def plik(z: Path, wzgledna: str, do: Path, cel: str | None = None) -> None:
    """Jeden plik z `z` do `do`, pod tą samą ścieżką albo pod `cel`."""
    skad, dokad = pliki.czesci(wzgledna), pliki.czesci(cel or wzgledna)
    if not pliki.KROKAMI:
        a, b = pliki._zwykla(z, skad), pliki._zwykla(do, dokad)
        b.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(a, b, follow_symlinks=False)
        return
    with pliki._folder(z, skad[:-1]) as fz, pliki._folder(do, dokad[:-1], zaloz=True) as fd:
        _plik_fd(fz, skad[-1], fd, dokad[-1])


def drzewo(
    z: Path,
    skad: str,
    do: Path,
    dokad: str,
    *,
    pomijaj: frozenset[str] = ZBEDNE,
    wybierz: Wybor | None = None,
) -> int:
    """Folder `z/skad` do `do/dokad` (dokłada się do tego, co tam jest). `pomijaj`: nazwy plików i folderów; `wybierz`:
    które pliki. Zwraca, ile plików skopiował."""
    ile = obejrzane = 0
    a, b = pliki.czesci(skad), pliki.czesci(dokad)
    stos: list[list[str]] = [[]]
    while stos:
        tu = stos.pop()
        if not pliki.KROKAMI:
            zrodlo = pliki._zwykla(z, [*a, *tu])
            cel = pliki._zwykla(do, [*b, *tu])
            if wybierz is None:
                cel.mkdir(parents=True, exist_ok=True)
            for e in os.scandir(zrodlo):
                obejrzane += 1
                _za_duzo(obejrzane)
                if e.name in pomijaj or e.is_symlink() or (sys.platform == "win32" and e.is_junction()):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stos.append([*tu, e.name])
                elif e.is_file(follow_symlinks=False) and (
                    wybierz is None or wybierz("/".join([*tu, e.name]), e.stat())
                ):
                    cel.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(e.path, cel / e.name)
                    ile += 1
            continue
        with pliki._folder(z, [*a, *tu]) as fz:
            wpisy = [(e.name, e.stat(follow_symlinks=False)) for e in os.scandir(fz)]
            obejrzane += len(wpisy)
            _za_duzo(obejrzane)
            do_kopii = []
            for nazwa, st in wpisy:
                if nazwa in pomijaj:
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if nazwa in PAKIETY and wybierz is None:
                        with pliki._folder(do, [*b, *tu], zaloz=True) as fd:
                            _usun_wpis(fd, nazwa)
                            if _sklonuj_folder(fz, nazwa, fd):
                                continue
                    stos.append([*tu, nazwa])
                elif stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
                    if wybierz is None or (stat.S_ISREG(st.st_mode) and wybierz("/".join([*tu, nazwa]), st)):
                        do_kopii.append((nazwa, st))
            if not do_kopii and wybierz is not None:
                continue
            with pliki._folder(do, [*b, *tu], zaloz=True) as fd:
                for nazwa, st in do_kopii:
                    if stat.S_ISLNK(st.st_mode):
                        _usun_wpis(fd, nazwa)
                        os.symlink(os.readlink(nazwa, dir_fd=fz), nazwa, dir_fd=fd)
                        continue
                    try:
                        _plik_fd(fz, nazwa, fd, nazwa)
                    except FileNotFoundError:
                        continue  # działający program właśnie go usunął
                    ile += 1
    return ile


def _za_duzo(n: int) -> None:
    if n > MAX_WPISOW:
        raise OSError(errno.EFBIG, "w folderze projektu jest za dużo plików")


def usun(korzen: Path, wzgledna: str) -> None:
    """Folder albo plik razem z zawartością; brak: nic się nie dzieje."""
    droga = pliki.czesci(wzgledna)
    if not droga:
        raise pliki.ZlaSciezka("nie usuwam całego folderu")
    if not korzen.is_dir():
        return
    if not pliki.KROKAMI:
        p = pliki._zwykla(korzen, droga)
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        return
    try:
        with pliki._folder(korzen, droga[:-1]) as fd:
            _usun_wpis(fd, droga[-1])
    except FileNotFoundError:
        return


def zamien_nazwe(korzen: Path, stara: str, nowa: str) -> None:
    a, b = pliki.czesci(stara), pliki.czesci(nowa)
    if not pliki.KROKAMI:
        os.replace(pliki._zwykla(korzen, a), pliki._zwykla(korzen, b))
        return
    with pliki._folder(korzen, a[:-1]) as fa, pliki._folder(korzen, b[:-1], zaloz=True) as fb:
        os.rename(a[-1], b[-1], src_dir_fd=fa, dst_dir_fd=fb)
