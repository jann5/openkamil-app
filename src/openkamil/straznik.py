"""Programy Kamila kończą się razem z Kamilem, także po `kill -9` i po awarii.

Program dostawcy AI i program na komputerze Kamila mają własną grupę procesów (żeby zatrzymać je razem z dziećmi), więc
śmierć serwera ich nie dotyka: liczyłyby dalej, zużywały limit konta, a po restarcie to samo zlecenie szłoby drugi raz
obok nich. Zabity serwer nie wykona już żadnego kodu, dlatego pilnuje go ktoś z zewnątrz:

- macOS i Linux: mały proces powłoki we własnej sesji. Dostaje na wejściu numery grup („+ 123” po starcie, „- 123” po
  końcu), a gdy wejście się zamknie, czyli serwer zniknął w dowolny sposób, kończy grupy, które zostały.
- Windows: obiekt „job” z zamykaniem przy zamknięciu uchwytu; system robi to sam, gdy proces serwera znika.
"""

from __future__ import annotations

import logging
import os
import subprocess  # noqa: S404 - stałe argv
import sys
import threading

log = logging.getLogger(__name__)

NA_WINDOWS = sys.platform == "win32"
# Najpierw prośba o koniec (program AI zdąży dopisać sesję, z której zlecenie się wznowi), po chwili na siłę.
_SKRYPT = """
p=" "
while read -r znak numer; do
  case "$znak" in
    +) p="$p$numer " ;;
    -) case "$p" in *" $numer "*) p="${p%% $numer *} ${p#* $numer }" ;; esac ;;
  esac
done
[ "$p" = " " ] && exit 0
for n in $p; do kill -s TERM -- -$n 2>/dev/null; done
sleep 2
for n in $p; do kill -s KILL -- -$n 2>/dev/null; done
exit 0
"""

_blokada = threading.Lock()
_pilnowane: set[int] = set()
_proces: subprocess.Popen | None = None
_job: int | None = None


def pilnuj(proc: subprocess.Popen) -> None:
    """Wołane zaraz po starcie programu z własną grupą procesów. Błąd nie zatrzymuje pracy, tylko trafia do logu."""
    try:
        if NA_WINDOWS:
            _do_joba(proc)
            return
        # Numer musi być liczbą naszej grupy: cudzej (ani atrapy z testów) nigdy potem nie kończymy.
        if not isinstance(proc.pid, int) or proc.pid <= 1 or os.getpgid(proc.pid) != proc.pid:
            return
        with _blokada:
            _pilnowane.add(proc.pid)
            _napisz(f"+ {proc.pid}\n")
    except ProcessLookupError:
        pass  # program już się skończył
    except Exception:  # noqa: BLE001  (pilnowanie nie może zepsuć zlecenia)
        log.warning("nie udało się objąć programu pilnowaniem", exc_info=True)


def zwolnij(proc: subprocess.Popen) -> None:
    """Program się skończył: jego numer może dostać ktoś inny, więc przestajemy go pilnować."""
    with _blokada:
        if proc.pid not in _pilnowane:
            return
        _pilnowane.discard(proc.pid)
        try:
            _napisz(f"- {proc.pid}\n")
        except OSError:
            log.warning("strażnik programów nie odpowiada", exc_info=True)


def _napisz(linia: str) -> None:
    """Pod `_blokada`. Nowy strażnik (pierwszy albo po padnięciu poprzedniego) dostaje całą listę."""
    global _proces
    if _proces is None or _proces.poll() is not None:
        _proces = subprocess.Popen(  # noqa: S603  (stały skrypt, na wejściu tylko liczby)
            ["/bin/sh", "-c", _SKRYPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # nie ginie razem z grupą serwera
            env={"PATH": "/usr/bin:/bin"},
            cwd="/",
            text=True,
        )
        linia = "".join(f"+ {n}\n" for n in sorted(_pilnowane))
    _proces.stdin.write(linia)
    _proces.stdin.flush()


def _do_joba(proc: subprocess.Popen) -> None:
    """Windows: proces i jego przyszłe dzieci w jobie, który system zamyka razem z serwerem."""
    import ctypes
    from ctypes import wintypes

    class Podstawowe(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Rozszerzone(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Podstawowe),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    global _job
    jadro = ctypes.WinDLL("kernel32", use_last_error=True)
    jadro.CreateJobObjectW.restype = wintypes.HANDLE
    jadro.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    jadro.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    jadro.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    with _blokada:
        if _job is None:
            job = jadro.CreateJobObjectW(None, None)
            info = Rozszerzone()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not job or not jadro.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            _job = job
    if not jadro.AssignProcessToJobObject(_job, int(proc._handle)):  # noqa: SLF001  (uchwyt z Popen)
        raise ctypes.WinError(ctypes.get_last_error())
