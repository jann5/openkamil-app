"""Koniec prawdziwego serwera Kamila na Windowsie: jego programy znikają i nie trzymają plików, a otwarte przez niego
okna człowieka zostają. „Excelem” jest tu pythonw.exe: dla Windowsa to taki sam program z oknami."""

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

REPO = Path(__file__).parents[2]
SERWER = r"""
import json, os, subprocess, sys
from pathlib import Path
from openkamil import procesy, zamykanie
from openkamil.__main__ import main

folder = Path(sys.argv.pop(1))
konsola = sys.executable
okna = str(Path(konsola).with_name("pythonw.exe"))
SPI = "import time; time.sleep(120)"
CICHO = dict(stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=folder)
serwer = zamykanie.uruchom

def z_programami(*a, **k):
    # Program AI w trakcie pracy, który otworzył człowiekowi Excela: obaj są w tym samym zadaniu Windowsa.
    ai = procesy.uruchom([konsola, "-c", f"import subprocess; print(subprocess.Popen([{okna!r}, '-c', {SPI!r}]).pid, flush=True); {SPI}"], stdout=subprocess.PIPE, text=True, **CICHO)
    sam = procesy.uruchom([konsola, "-c", SPI], stdout=subprocess.DEVNULL, **CICHO)
    wprost = [subprocess.Popen(p, stdout=subprocess.DEVNULL, **CICHO) for p in ([konsola, "-c", SPI], [okna, "-c", SPI, "--user-data-dir=x"], [okna, "-c", SPI])]
    pidy = {
        "serwer": os.getpid(),
        "wlasne": {"program AI": ai.pid, "sam w zadaniu": sam.pid, "poza zadaniem": wprost[0].pid, "przegladarka Kamila": wprost[1].pid},
        "czlowieka": {"z programu AI": int(ai.stdout.readline()), "wprost od Kamila": wprost[2].pid},
    }
    (folder / "pidy.tmp").write_text(json.dumps(pidy))
    os.replace(folder / "pidy.tmp", folder / "pidy.json")
    serwer(*a, **k)

zamykanie.uruchom = z_programami
main()
"""


def dziala(pid: int) -> bool:
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    p = k.OpenProcess(0x00100000, 0, pid)  # SYNCHRONIZE
    if not p:
        return False
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(p), 0) == 0x102  # WAIT_TIMEOUT: jeszcze się nie skończył
    finally:
        k.CloseHandle(ctypes.c_void_p(p))


def czekaj(warunek, sekund: float) -> bool:
    koniec = time.monotonic() + sekund
    while not (wynik := warunek()) and time.monotonic() < koniec:
        time.sleep(0.1)
    return bool(wynik)


def odpowiada(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture
def kamil(tmp_path):
    """start(przez=None) → (proces, pidy). `przez`: kod programu, który stoi na miejscu aplikacji i uruchamia Kamila."""
    procesy, zapisane = [], []

    def start(przez: str = ""):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        (tmp_path / "serwer.py").write_text(SERWER, "utf-8")
        dane = tmp_path / "dane żółw"
        dane.mkdir()
        # Bez pośrednika z venv: numer procesu, który znamy, ma być numerem Kamila.
        polecenie = [sys._base_executable, str(tmp_path / "serwer.py"), str(tmp_path)]
        polecenie += ["serwer", "--host", "127.0.0.1", "--port", str(port)]
        env = {k: w for k, w in os.environ.items() if not k.upper().startswith(("OPENKAMIL", "PYTEST"))} | {
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *(p for p in sys.path if p)]),
            "PYTHONIOENCODING": "utf-8",
            "OPENKAMIL_KATALOG_DANYCH": str(dane),
            "OPENKAMIL_KATALOG_CLI": str(tmp_path / "programy"),
            "OPENKAMIL_TRYB_DOSTAWCOW": "client_runtime",
            "OPENKAMIL_PILNUJ_RODZICA": "1",
        }
        if przez:
            polecenie = [sys._base_executable, "-c", przez, *polecenie]
        with (tmp_path / "log.txt").open("wb") as log:
            p = subprocess.Popen(  # noqa: S603
                polecenie, cwd=dane, env=env, stdin=subprocess.PIPE, stdout=log, stderr=log
            )
        procesy.append(p)
        plik = tmp_path / "pidy.json"
        wstal = czekaj(lambda: p.poll() is not None or (plik.exists() and odpowiada(port)), 90)
        log = (tmp_path / "log.txt").read_text("utf-8", "replace")[-4000:]
        assert wstal and p.poll() is None, f"Kamil nie wstał, kod {p.poll()}\n{log}"
        pidy = json.loads(plik.read_text())
        zapisane.extend([pidy["serwer"], *pidy["wlasne"].values(), *pidy["czlowieka"].values()])
        assert all(map(dziala, zapisane)), pidy
        return p, pidy

    yield start
    for pid in zapisane:
        if dziala(pid):
            os.kill(pid, 9)
    for p in procesy:
        p.kill()
        p.wait(10)
        p.stdin.close()


def sprawdz(pidy: dict, tmp_path: Path, czlowieka: set[str]) -> None:
    koniec = lambda: not any(map(dziala, [pidy["serwer"], *pidy["wlasne"].values()]))  # noqa: E731
    czekaj(koniec, 5)
    assert not dziala(pidy["serwer"])
    assert [n for n, pid in pidy["wlasne"].items() if dziala(pid)] == []
    time.sleep(1)  # Windows zamyka zadania razem z Kamilem: okna mają to przetrwać
    assert {n for n, pid in pidy["czlowieka"].items() if dziala(pid)} >= czlowieka

    def usuniety() -> bool:
        shutil.rmtree(tmp_path / "dane żółw", ignore_errors=True)
        return not (tmp_path / "dane żółw").exists()

    assert czekaj(usuniety, 10), "coś dalej trzyma pliki Kamila"


WSZYSTKIE = {"z programu AI", "wprost od Kamila"}


def zamknij_wejscie(p: subprocess.Popen, _pid: int) -> None:
    p.stdin.close()


def koniec_sesji(_p: subprocess.Popen, pid: int) -> None:
    """To samo, co Windows wysyła przy wylogowaniu i wyłączaniu."""
    user = ctypes.WinDLL("user32")
    user.FindWindowExW.restype = ctypes.c_void_p
    user.FindWindowExW.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p)
    okno, czyje = None, ctypes.c_uint32()
    while okno := user.FindWindowExW(None, okno, "OpenKamilSerwer", None):
        user.GetWindowThreadProcessId(ctypes.c_void_p(okno), ctypes.byref(czyje))
        if czyje.value == pid:
            assert user.PostMessageW(ctypes.c_void_p(okno), 0x0016, ctypes.c_size_t(1), ctypes.c_ssize_t(0))
            return
    pytest.fail("Kamil nie ma okna, które słyszy wyłączanie Windowsa")


@pytest.mark.parametrize("popros", [zamknij_wejscie, koniec_sesji])
def test_koniec_na_prosbe(kamil, tmp_path, popros):
    p, pidy = kamil()
    start = time.monotonic()
    popros(p, pidy["serwer"])
    assert p.wait(10) == 0
    assert time.monotonic() - start < 4.5  # ZAPIS_MS w desktop/windows.js: potem aplikacja kończy go siłą
    sprawdz(pidy, tmp_path, WSZYSTKIE)


def test_koniec_po_awarii_aplikacji(kamil, tmp_path):
    aplikacja, pidy = kamil("import subprocess, sys; subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE).wait()")
    aplikacja.kill()
    sprawdz(pidy, tmp_path, WSZYSTKIE)


def test_koniec_sila_gdy_kamil_nie_odpowiada(kamil, tmp_path):
    p, pidy = kamil()
    env = os.environ | {"PYTHONPATH": str(REPO / "src")}
    polecenie = [sys._base_executable, str(REPO / "desktop" / "kamil_wejscie.py"), "zamknij", str(pidy["serwer"])]
    assert subprocess.run(polecenie, env=env, timeout=20).returncode == 0  # noqa: S603
    p.wait(10)
    # Okno z programu AI jest w zadaniu, które zamyka się razem z zabitym Kamilem: tu nic go nie uratuje.
    sprawdz(pidy, tmp_path, {"wprost od Kamila"})
