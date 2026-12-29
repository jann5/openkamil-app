"""Każdy moduł Kamila ma się wczytać na Windowsie: jeden `import fcntl` na górze pliku i aplikacja nie wstaje.

Sprawdzane bez Windowsa: osobny Python wczytuje najpierw biblioteki, potem traci to, czego Windows nie ma
(moduły, sygnały, funkcje `os`), i wczytuje kod Kamila od nowa jako `win32`.
"""

import json
import subprocess
import sys

import pytest

# Tylko te mają prawo się nie wczytać: rysują okna Maca albo pilnują serwera na Linuksie.
NIE_DLA_WINDOWSA = {
    "openkamil.ekran.mac",
    "openkamil.ekran.mac_okna",
    "openkamil.ekran.nagrywanie",
    "openkamil.ekran.status_okno",
    "openkamil.ekran.zgoda_okno",
    "openkamil.serwer_wlasny.instalator",  # własny serwer działa na Linuksie
    "openkamil.serwer_wlasny.maszyna",
    "openkamil.serwer_wlasny.polecenia",
}

SKRYPT = r"""
import ctypes, importlib, json, os, pkgutil, signal, socket, ssl, subprocess, sys, traceback, types
import openkamil

nazwy = [m.name for m in pkgutil.walk_packages(openkamil.__path__, "openkamil.") if not m.name.endswith("__main__")]
for n in nazwy:
    try:
        importlib.import_module(n)
    except Exception:
        pass
for n in [k for k in sys.modules if k == "openkamil" or k.startswith("openkamil.")]:
    del sys.modules[n]

for n in ("fcntl", "pwd", "grp", "resource", "termios", "pty", "tty", "objc", "AppKit", "Quartz", "Foundation",
          "ApplicationServices"):
    sys.modules[n] = None
BRAK = {
    os: "getuid geteuid getgid getegid fork forkpty killpg setsid uname getpgid getpgrp O_NOFOLLOW O_DIRECTORY "
        "O_CLOEXEC O_NONBLOCK sysconf mkfifo chown lchown getloadavg openpty posix_spawn wait3 WNOHANG RTLD_NOW "
        "statvfs nice fchown pread pwrite sched_getaffinity",
    signal: "SIGKILL SIGHUP SIGUSR1 SIGUSR2 SIGCHLD SIGALRM SIGPIPE SIGQUIT SIGSTOP SIGCONT alarm setitimer "
            "pthread_sigmask",
    socket: "AF_UNIX",
}
for modul, pola in BRAK.items():
    for pole in pola.split():
        if hasattr(modul, pole):
            delattr(modul, pole)
subprocess.STARTUPINFO = type("STARTUPINFO", (), {"dwFlags": 0})
for pole, ile in {"CREATE_NO_WINDOW": 0x08000000, "CREATE_NEW_PROCESS_GROUP": 0x200, "DETACHED_PROCESS": 8,
                  "CREATE_BREAKAWAY_FROM_JOB": 0x01000000}.items():
    setattr(subprocess, pole, ile)
ctypes.WinDLL = lambda *a, **k: types.SimpleNamespace()
ctypes.WINFUNCTYPE, ctypes.windll = ctypes.CFUNCTYPE, types.SimpleNamespace()
ssl.enum_certificates = ssl.enum_crls = lambda magazyn: []
sys.platform = "win32"

zle = {}
for n in nazwy:
    try:
        importlib.import_module(n)
    except Exception as e:
        skad = [f"{r.filename}:{r.lineno}" for r in traceback.extract_tb(e.__traceback__) if "openkamil" in r.filename]
        zle[n] = f"{type(e).__name__}: {e} ({skad[-1] if skad else 'biblioteka'})"
print("WYNIK " + json.dumps([len(nazwy), zle]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="na Windowsie to samo sprawdza start aplikacji")
def test_kod_wczytuje_sie_bez_rzeczy_ktorych_windows_nie_ma():
    r = subprocess.run(  # noqa: S603 - ten sam Python i stały skrypt z tego pliku
        [sys.executable, "-c", SKRYPT], capture_output=True, text=True, timeout=300, check=False
    )
    linie = [w for w in r.stdout.splitlines() if w.startswith("WYNIK ")]
    assert linie, r.stderr[-3000:]
    ile, zle = json.loads(linie[-1].removeprefix("WYNIK "))
    assert ile > 300
    assert {n: powod for n, powod in zle.items() if n not in NIE_DLA_WINDOWSA} == {}
