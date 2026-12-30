"""Uruchamia próbę na zwykłym koncie Windowsa z polskimi znakami i spacją w nazwie, bez praw administratora.

Tylko na jednorazowej maszynie próbnej (wymaga --jednorazowa-maszyna i administratora): zakłada konto „Józef Żółć”
z losowym hasłem, którego nigdzie nie wypisuje, i odpala na nim program na tym samym pulpicie. Jeśli Windows konta nie
założy albo nie wpuści, próba idzie na obecnym koncie i dziennik mówi o tym wprost.

  python sprawdz_konto_windows.py --jednorazowa-maszyna --folder C:\\proba --dziennik C:\\proba\\wyniki\\przebieg.log -- program argumenty…
"""

from __future__ import annotations

import argparse
import ctypes
import secrets
import string
import subprocess
import sys
import time
from pathlib import Path

KONTO = "Józef Żółć"
Z_PROFILEM = 1  # LOGON_WITH_PROFILE: własny rejestr (HKCU) i foldery, jak po zwykłym zalogowaniu
SRODOWISKO_UNICODE = 0x400
CZEKA = 0x102


class StartInfo(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        *[(n, ctypes.c_uint32) for n in ("dwX", "dwY", "dwXSize", "dwYSize", "xChars", "yChars", "fill", "dwFlags")],
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p),
        *[(n, ctypes.c_void_p) for n in ("hStdInput", "hStdOutput", "hStdError")],
    ]


class ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("hProcess", ctypes.c_void_p),
        ("hThread", ctypes.c_void_p),
        ("pid", ctypes.c_uint32),
        ("tid", ctypes.c_uint32),
    ]


def haslo() -> str:
    """14 znaków (dłuższe każą `net user` pytać) z każdej grupy, której wymaga polityka haseł."""
    grupy = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_+=")
    return "".join(secrets.choice(grupy[i % 4]) for i in range(14))


def przegladarka_jak_uzywana() -> None:
    """Edge bez ekranu pierwszego uruchomienia, jak u człowieka, który już go używa. Zasada komputera (HKLM), bo swoich
    zasad zwykłe konto zapisać nie może."""
    import winreg

    prawa = winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", 0, prawa) as k:
        winreg.SetValueEx(k, "HideFirstRunExperience", 0, winreg.REG_DWORD, 1)


def zaloz_konto(tajne: str) -> None:
    w = subprocess.run(["net", "user", KONTO, tajne, "/add"], capture_output=True, timeout=60)  # noqa: S603, S607
    if w.returncode:
        raise OSError(f"net user: kod {w.returncode}")


def udostepnij(folder: Path) -> None:
    """Zapis w folderze próby dla wszystkich kont tej maszyny (S-1-5-32-545: grupa Użytkownicy, w każdym języku)."""
    subprocess.run(  # noqa: S603
        ["icacls", str(folder), "/grant", "*S-1-5-32-545:(OI)(CI)M", "/T", "/Q"],  # noqa: S607
        check=True,
        capture_output=True,
        timeout=120,
    )


def na_koncie(tajne: str, argv: list[str], folder: Path) -> int:
    """Uchwyt procesu na koncie próbnym. Bez podanego pulpitu Windows sam wpuszcza to konto na obecny."""
    start, proces = StartInfo(), ProcessInfo()
    start.cb = ctypes.sizeof(start)
    f = ctypes.WinDLL("advapi32", use_last_error=True).CreateProcessWithLogonW
    f.argtypes = [
        *[ctypes.c_wchar_p] * 3,
        ctypes.c_uint32,
        *[ctypes.c_wchar_p] * 2,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(StartInfo),
        ctypes.POINTER(ProcessInfo),
    ]
    linia = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    if not f(
        KONTO,
        ".",
        tajne,
        Z_PROFILEM,
        None,
        linia,
        SRODOWISKO_UNICODE,
        None,
        str(folder),
        ctypes.byref(start),
        ctypes.byref(proces),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return proces.hProcess


def _dopisz(dziennik: Path, od: int) -> int:
    """Nowe wiersze dziennika na konsolę."""
    if not dziennik.exists():
        return od
    with dziennik.open("rb") as f:
        f.seek(od)
        nowe = f.read()
    nowe = nowe[: nowe.rfind(b"\n") + 1]
    print(nowe.decode("utf-8", "replace"), end="", flush=True)
    return od + len(nowe)


def pilnuj(proces: int, dziennik: Path, limit_s: float) -> int:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    od, koniec = 0, time.monotonic() + limit_s
    while k.WaitForSingleObject(proces, 1000) == CZEKA:
        od = _dopisz(dziennik, od)
        if time.monotonic() > koniec:
            k.TerminateProcess(proces, 1)
            print(f"BŁĄD  próba trwa dłużej niż {limit_s:.0f} s, przerywam")
            return 1
    _dopisz(dziennik, od)
    kod = ctypes.c_uint32(1)
    k.GetExitCodeProcess(proces, ctypes.byref(kod))
    return int(kod.value)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--jednorazowa-maszyna", action="store_true", required=True)
    p.add_argument("--folder", type=Path, required=True)
    p.add_argument("--dziennik", type=Path, required=True)
    p.add_argument("--limit", type=float, default=2400)
    p.add_argument("polecenie", nargs=argparse.REMAINDER)
    a = p.parse_args()
    argv = a.polecenie[1:] if a.polecenie[:1] == ["--"] else a.polecenie
    try:
        przegladarka_jak_uzywana()
    except OSError as e:
        print(f"::warning::Edge pokaże ekran pierwszego uruchomienia ({e})")
    tajne = haslo()
    try:
        zaloz_konto(tajne)
        udostepnij(a.folder)
        proces = na_koncie(tajne, argv, a.folder)
    except (OSError, subprocess.SubprocessError) as e:
        # Sam typ i kod: wyjątek z subprocess ma w sobie całe polecenie, więc i hasło.
        print(
            f"::warning::Próba na obecnym koncie, bez polskich znaków ({type(e).__name__} {getattr(e, 'winerror', '')})"
        )
        proces = subprocess.Popen(argv, cwd=a.folder)._handle  # noqa: S603
        return pilnuj(int(proces), a.dziennik, a.limit)
    print(f"Próba na koncie „{KONTO}” (zwykły użytkownik).", flush=True)
    return pilnuj(proces, a.dziennik, a.limit)


if __name__ == "__main__":
    sys.exit(main())
