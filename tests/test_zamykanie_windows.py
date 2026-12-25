"""zamykanie.py: serwer poproszony o koniec dokańcza zaczętą pracę, ale nie czeka bez końca. Prawdziwy proces."""

import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SERWER = """
import pathlib, subprocess, sys, time
from fastapi import FastAPI
from openkamil import zamykanie

zamykanie.wlacz()
# Program z wyjściem do potoku i bez podanego wejścia bierze wejście Kamila: ma dostać pustkę, a nie jego potok.
print(subprocess.run([sys.executable, "-c", "import sys; print(len(sys.stdin.read()))"], stdout=-1, text=True, timeout=20).stdout.strip())
api = FastAPI()

@api.get("/zapis")
def zapis(s: float):
    pathlib.Path("zaczety.txt").write_text("")
    time.sleep(s)
    pathlib.Path("zapis.txt").write_text("cały")
    return "gotowe"

@api.get("/blokada")
async def blokada(s: float):  # cały serwer stoi, nie tylko jedna odpowiedź
    return zapis(s)

print("start", flush=True)
zamykanie.uruchom(api, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
"""


@pytest.fixture
def serwer(tmp_path, unused_port):
    p = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", SERWER, str(unused_port)],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert [p.stdout.readline().strip() for _ in range(2)] == ["0", "start"]
    yield p, f"http://127.0.0.1:{unused_port}"
    p.kill()
    p.wait()
    p.stdout.close()


@pytest.fixture
def unused_port():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def popros(p, adres, sciezka):
    """Odpowiedź albo None, gdy serwer przerwał. Windows sprawdza zamknięty port po 2 s, więc po końcu serwera nie pytamy."""
    while p.poll() is None:
        try:
            return urllib.request.urlopen(adres + sciezka, timeout=30).read()  # noqa: S310
        except urllib.error.URLError:
            time.sleep(0.1)
        except OSError:
            return None


def zamknij_w_trakcie(serwer, tmp_path, trwa, adres_pracy="zapis"):
    p, adres = serwer
    with ThreadPoolExecutor(1) as w:
        odpowiedz = w.submit(popros, p, adres, f"/{adres_pracy}?s={trwa}")
        koniec = time.monotonic() + 20
        while not (tmp_path / "zaczety.txt").exists():
            assert time.monotonic() < koniec
            time.sleep(0.05)
        start = time.monotonic()
        p.stdin.close()
        kod = p.wait(20)
        return kod, time.monotonic() - start, odpowiedz


def test_zaczety_zapis_dobiega_konca(serwer, tmp_path):
    kod, trwalo, odpowiedz = zamknij_w_trakcie(serwer, tmp_path, 1)
    assert kod == 0 and trwalo < 3
    assert odpowiedz.result() == b'"gotowe"' and (tmp_path / "zapis.txt").read_text("utf-8") == "cały"


@pytest.mark.parametrize("praca", ["zapis", "blokada"])
def test_zawieszona_praca_nie_trzyma_kamila(serwer, tmp_path, praca):
    from openkamil import zamykanie

    kod, trwalo, _ = zamknij_w_trakcie(serwer, tmp_path, 9, praca)
    assert kod == 0 and trwalo < zamykanie.ZAPIS_S + 1.4 and not (tmp_path / "zapis.txt").exists()


def test_aplikacja_konczy_z_zewnatrz_tego_kto_nie_odpowiada():
    from openkamil import procesy

    p = procesy.uruchom([sys.executable, "-c", "import time; time.sleep(60)"])
    wejscie = Path(__file__).parents[1] / "desktop" / "kamil_wejscie.py"
    assert subprocess.run([sys.executable, str(wejscie), "zamknij", str(p.pid)], timeout=30).returncode == 0  # noqa: S603
    assert p.wait(10) != 0
