"""Prawdziwe procesy Windowsa: całe drzewo znika, limit pamięci działa, a skończony program nic nie zamyka."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import procesy  # noqa: E402

DZIECKO = "import time;time.sleep(60)"
Z_DZIECKIEM = (
    f"import subprocess,sys,time;d=subprocess.Popen([sys.executable,'-c','{DZIECKO}']);print(d.pid,flush=True);"
)


def dziala(pid: int) -> bool:
    lista = [r"C:\Windows\System32\tasklist.exe", "/FI", f"PID eq {pid}", "/NH"]
    wynik = subprocess.run(lista, capture_output=True, check=True).stdout  # noqa: S603
    return str(pid).encode() in wynik


def zniknal(pid: int) -> bool:
    koniec = time.monotonic() + 10
    while dziala(pid):
        if time.monotonic() > koniec:
            return False
        time.sleep(0.2)
    return True


def start(kod: str, **kw) -> tuple[subprocess.Popen, int]:
    p = procesy.uruchom([sys.executable, "-c", kod], stdout=subprocess.PIPE, text=True, **kw)
    return p, int(p.stdout.readline())


def test_konczy_cale_drzewo(tmp_path):
    folder = tmp_path / "Zażółć gęślą jaźń"
    folder.mkdir()
    p, dziecko = start(Z_DZIECKIEM + "time.sleep(60)", cwd=folder)
    assert {p.pid, dziecko} <= set(procesy.pidy(p.pid)) and procesy.pamiec(p.pid) > 1_000_000
    procesy.zakoncz(p)
    assert p.wait(10) != 0 and zniknal(dziecko)


def test_taskkill_bez_zadania():
    p, dziecko = start(Z_DZIECKIEM + "time.sleep(60)")
    with procesy._blokada:
        wpis = procesy._zadania.pop(p.pid)
    procesy.zakoncz(p)
    assert p.wait(10) != 0 and zniknal(dziecko)
    procesy._windows().zamknij(wpis[0])


def test_skonczony_program_zostawia_to_co_otworzyl():
    p, dziecko = start(Z_DZIECKIEM)
    assert p.wait(20) == 0
    procesy.zwolnij(p)
    time.sleep(1)
    assert dziala(dziecko)
    procesy.zakoncz(dziecko)
    assert zniknal(dziecko)


def test_anulowanie_logowania_zostawia_okno_czlowieka():
    """Program z konsoli uruchamia drugi z konsoli i jeden okienkowy (jak przeglądarka): kończą się tylko dwa pierwsze."""
    okienkowy = Path(sys.executable).with_name("pythonw.exe")
    if not okienkowy.exists():
        okienkowy = Path(sys._base_executable).with_name("pythonw.exe")
    assert procesy._okienkowy(str(okienkowy)) and not procesy._okienkowy(sys._base_executable)
    czekaj = "import time; time.sleep(60)"
    kod = (
        "import subprocess, sys, time\n"
        f"for p in ({sys.executable!r}, {str(okienkowy)!r}):\n"
        f"    print(subprocess.Popen([p, '-c', {czekaj!r}]).pid, flush=True)\n"
        "time.sleep(60)"
    )
    p = subprocess.Popen([sys.executable, "-c", kod], stdout=subprocess.PIPE, text=True, creationflags=0x08000000)  # noqa: S603
    konsola, okno = int(p.stdout.readline()), int(p.stdout.readline())
    try:
        procesy.zakoncz_bez_okien(p.pid)
        p.wait(10)
        koniec = time.monotonic() + 10
        while dziala(konsola) and time.monotonic() < koniec:
            time.sleep(0.1)
        assert not dziala(konsola) and dziala(okno)
    finally:
        procesy.zakoncz(okno)


def test_koniec_kamila_konczy_prace_w_toku():
    kod = f"from openkamil import procesy;import subprocess,sys,os;p=procesy.uruchom([sys.executable,'-c','{DZIECKO}']);print(p.pid,flush=True);os._exit(1)"
    w = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, timeout=60)  # noqa: S603
    assert w.stdout.strip(), w.stderr
    assert zniknal(int(w.stdout))


def test_limit_pamieci_grupy():
    p = procesy.uruchom(
        [sys.executable, "-c", "a=bytearray(900*1024*1024);print('ma')"],
        pamiec=300 * 1024 * 1024,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    wyjscie, bledy = p.communicate(timeout=60)
    assert "ma" not in wyjscie and "MemoryError" in bledy, (p.returncode, wyjscie, bledy)


def test_wykonaj_powershell_po_polsku():
    w = procesy.wykonaj(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;Write-Output 'zażółć'",
        ],
        60,
    )
    assert w.returncode == 0, (w.returncode, w.stdout, w.stderr)
    assert "zażółć" in w.stdout.decode("utf-8-sig")


def test_wykonaj_po_czasie():
    start_ = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        procesy.wykonaj([sys.executable, "-c", Z_DZIECKIEM + "time.sleep(60)"], 3)
    assert time.monotonic() - start_ < 20
