"""Windowsowy odpowiednik tych funkcji `os`, których używają kopie robocze (`stanowiska`).

Tam każda operacja idzie na otwartym katalogu, żeby program nie podmienił go w trakcie na dowiązanie. Windows nie ma
operacji względem otwartego katalogu, ale ma coś równie dobrego: katalogu otwartego bez zgody na usuwanie nikt nie
przeniesie ani nie skasuje, razem z całą drogą nad nim. Katalog to więc jego prawdziwa ścieżka i uchwyt, który ją
blokuje. Dowiązań i połączeń katalogów (junction) nie przenosimy i nigdy w nie nie wchodzimy.
"""

from __future__ import annotations

import ctypes
import errno
import os
import stat as _stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

O_RDONLY, O_WRONLY, O_CREAT, O_EXCL = os.O_RDONLY, os.O_WRONLY, os.O_CREAT, os.O_EXCL
O_DIRECTORY = 1 << 28  # tylko dla `open` w tym pliku
_ZAWSZE = getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
_DOWIAZANIE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
_KATALOG = 0x10

fdopen, fstat, fsencode = os.fdopen, os.fstat, os.fsencode
path = os.path
stat_result = os.stat_result


class Katalog:
    """Otwarty katalog: prawdziwa ścieżka i uchwyt."""

    def __init__(self, sciezka: str, uchwyt: Any) -> None:
        self.sciezka, self.uchwyt = sciezka, uchwyt

    def __truediv__(self, nazwa: str) -> str:
        if not nazwa or nazwa in (".", "..") or any(z in nazwa for z in "\\/:"):
            raise OSError(f"zła nazwa: {nazwa!r}")
        return os.path.join(self.sciezka, nazwa)


def _kernel() -> Any:
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    k.CreateFileW.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
    k.GetFinalPathNameByHandleW.restype = w.DWORD
    k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.SetFileTime.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    return k


def _blad(gdzie: str) -> OSError:
    kod = ctypes.get_last_error()  # type: ignore[attr-defined]
    return OSError(None, ctypes.FormatError(kod), gdzie, kod)  # type: ignore[attr-defined]  # wybiera FileNotFoundError itd.


def _uchwyt(sciezka: str, katalog: bool) -> Any:
    """Uchwyt tego, co leży pod ścieżką, bez wchodzenia w dowiązanie. Zły rodzaj wpisu: OSError."""
    k = _kernel()
    prawa, dzielenie, flagi = 0x80000000, 0x3 if katalog else 0x7, 0x00200000 | 0x02000000  # OPEN_REPARSE | BACKUP
    u = k.CreateFileW(sciezka, prawa, dzielenie, None, 3, flagi, None)
    if u in (None, ctypes.c_void_p(-1).value):
        raise _blad(sciezka)
    info = (ctypes.c_uint32 * 2)()  # FILE_ATTRIBUTE_TAG_INFO: atrybuty i rodzaj dowiązania
    if not k.GetFileInformationByHandleEx(u, 9, info, 8):
        e = _blad(sciezka)
        k.CloseHandle(u)
        raise e
    if info[0] & _DOWIAZANIE or bool(info[0] & _KATALOG) != katalog:
        k.CloseHandle(u)
        raise OSError(f"dowiązanie albo inny rodzaj wpisu: {sciezka}")
    return u


def _prawdziwa(uchwyt: Any, sciezka: str) -> str:
    bufor = ctypes.create_unicode_buffer(32768)
    if not 0 < _kernel().GetFinalPathNameByHandleW(uchwyt, bufor, len(bufor), 0) < len(bufor):
        raise _blad(sciezka)
    return bufor.value


def _zamknij(uchwyt: Any) -> None:
    _kernel().CloseHandle(uchwyt)


def _otworz_katalog(sciezka: str, w: Katalog | None) -> Katalog:
    u = _uchwyt(sciezka, True)
    try:
        prawdziwa = _prawdziwa(u, sciezka)
        # Droga nad katalogiem jest zablokowana dopiero odtąd, więc sprawdzamy, dokąd naprawdę doprowadziła.
        if w is not None and os.path.dirname(prawdziwa).casefold() != w.sciezka.rstrip("\\/").casefold():
            raise OSError(f"katalog prowadzi gdzie indziej: {sciezka}")
    except BaseException:
        _zamknij(u)
        raise
    return Katalog(prawdziwa, u)


def open(gdzie: str | Path, flagi: int, mode: int = 0o777, *, dir_fd: Katalog | None = None) -> Any:  # noqa: A001
    """Katalog (z `O_DIRECTORY`) albo deskryptor pliku."""
    sciezka = str(gdzie) if dir_fd is None else dir_fd / str(gdzie)
    if flagi & O_DIRECTORY:
        return _otworz_katalog(sciezka, dir_fd)
    if flagi & (O_WRONLY | O_CREAT):  # zawsze z O_EXCL, więc nie otworzy niczego, co ktoś tu podłożył
        return os.open(sciezka, flagi | O_EXCL | _ZAWSZE, mode)
    return _plik(_uchwyt(sciezka, False))


def _plik(uchwyt: Any) -> int:
    import msvcrt

    try:
        return msvcrt.open_osfhandle(uchwyt, os.O_RDONLY | _ZAWSZE)  # type: ignore[attr-defined]
    except OSError:
        _zamknij(uchwyt)
        raise


def dup(k: Katalog) -> Katalog:
    return _otworz_katalog(k.sciezka, None)


def close(k: Katalog) -> None:
    _zamknij(k.uchwyt)


def stat(nazwa: str, *, dir_fd: Katalog, follow_symlinks: bool = False) -> os.stat_result:  # noqa: ARG001
    s = os.lstat(dir_fd / nazwa)
    if _stat.S_ISLNK(s.st_mode) or getattr(s, "st_reparse_tag", 0) == 0xA0000003:  # junction udaje zwykły katalog
        raise OSError(errno.ELOOP, f"dowiązanie: {nazwa}")
    return s


def scandir(k: Katalog) -> Any:
    return os.scandir(k.sciezka)


def mkdir(nazwa: str, mode: int = 0o777, *, dir_fd: Katalog) -> None:  # noqa: ARG001
    os.mkdir(dir_fd / nazwa)


def rmdir(nazwa: str, *, dir_fd: Katalog) -> None:
    os.rmdir(dir_fd / nazwa)


def unlink(nazwa: str, *, dir_fd: Katalog) -> None:
    p = dir_fd / nazwa
    try:
        os.unlink(p)
    except PermissionError:  # plik tylko do odczytu (np. w folderze .git)
        stat(nazwa, dir_fd=dir_fd)
        os.chmod(p, _stat.S_IWRITE | _stat.S_IREAD)
        os.unlink(p)


def replace(z: str, na: str, *, src_dir_fd: Katalog, dst_dir_fd: Katalog) -> None:
    skad, dokad = src_dir_fd / z, dst_dir_fd / na
    try:
        os.replace(skad, dokad)
    except PermissionError:
        stat(na, dir_fd=dst_dir_fd)
        os.chmod(dokad, _stat.S_IWRITE | _stat.S_IREAD)
        os.replace(skad, dokad)


def rename(z: str, na: str, *, src_dir_fd: Katalog, dst_dir_fd: Katalog) -> None:
    os.rename(src_dir_fd / z, dst_dir_fd / na)


def readlink(nazwa: str, *, dir_fd: Katalog) -> str:
    raise OSError(f"dowiązanie: {nazwa}")


def symlink(cel: str, nazwa: str, *, dir_fd: Katalog) -> None:
    """Zwykły program nie zakłada na Windowsie dowiązań. Pakiety i tak mają pełną ścieżkę w PIP_TARGET i PYTHONPATH."""


def fchmod(fd: int, prawa: int) -> None:
    """Prawa pliku na Windowsie dziedziczą się z katalogu."""


def utime(fd: int, *, ns: tuple[int, int]) -> None:
    import msvcrt

    czasy = [ctypes.c_uint64(n // 100 + 116444736000000000) for n in ns]  # setki nanosekund od 1601 roku
    u = msvcrt.get_osfhandle(fd)  # type: ignore[attr-defined]
    if not _kernel().SetFileTime(u, None, ctypes.byref(czasy[0]), ctypes.byref(czasy[1])):
        raise _blad(str(fd))


def fstatvfs(k: Katalog) -> SimpleNamespace:
    import shutil

    return SimpleNamespace(f_bavail=shutil.disk_usage(k.sciezka).free, f_frsize=1)


def usun_drzewo(k: Path) -> None:
    """Także pliki tylko do odczytu i ścieżki dłuższe niż 260 znaków."""
    from openkamil import komputer_windows

    komputer_windows.usun(Path("\\\\?\\" + str(k)) if os.name == "nt" else k)
