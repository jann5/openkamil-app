"""Program oddany jako plik: rusza u człowieka tym samym poleceniem, którym go sprawdziliśmy, i na wolnym adresie."""

import io
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile

import pytest

from openkamil import komputer
from openkamil.pamiec import BladPamieci
from openkamil.projekty import oddaj_program, rejestr
from tests.test_projekty_narzedzia import dobrze, praca, srodowisko, strona, wolaj  # noqa: F401

PIASKOWNICA = pytest.mark.skipif(
    sys.platform != "darwin" or not os.path.exists("/usr/bin/sandbox-exec"), reason="prawdziwa piaskownica Maca"
)
SALKA = """
import os, sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
os.makedirs("dane", exist_ok=True)
baza = sqlite3.connect("dane/salka.sqlite")
baza.execute("create table if not exists r (kto text)")
baza.commit()

class S(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write("Rezerwacja salki".encode())

HTTPServer(("0.0.0.0", 8000), S).serve_forever()
"""
SALKA_JS = """
import http from 'node:http';
http.createServer((_, r) => r.end('Rezerwacja salki')).listen(3000);
"""


def program(p, plik="salka.py", tresc=SALKA, start="python3 salka.py", nazwa="salka"):
    dobrze(p, "kod_zmien", plik=f"projekty/{nazwa}/{plik}", tresc=tresc)
    dobrze(p, "projekt_uruchom", nazwa=nazwa, start=start)
    return next(x for x in rejestr.wszystkie() if x.nazwa == nazwa)


def u_czlowieka(paczka, folder, polecenie, zajety):
    """Rozpakowana paczka poza OpenKamilem, z zajętym portem wpisanym w kodzie. Zwraca adres, który się otworzył."""
    with zipfile.ZipFile(io.BytesIO(paczka)) as z:
        z.extractall(folder)
    notatka, przegladarka = folder / "adres.txt", folder / "przegladarka"
    przegladarka.write_text(f'#!/bin/sh\nprintf %s "$1" > "{notatka}"\n')
    przegladarka.chmod(0o755)
    g = socket.socket()
    try:
        g.bind(("127.0.0.1", zajety))
        g.listen()
    except OSError:
        pass  # już zajęty przez kogoś innego: o to chodzi
    env = {"PATH": os.environ["PATH"], "HOME": str(folder), "BROWSER": str(przegladarka)}
    proc = subprocess.Popen(polecenie, cwd=folder, env=env, start_new_session=True)  # noqa: S603
    try:
        koniec = time.monotonic() + 40
        while time.monotonic() < koniec and proc.poll() is None and not (notatka.exists() and notatka.read_text()):
            time.sleep(0.05)
        adres = notatka.read_text()
        assert f":{zajety}" not in adres
        with urllib.request.urlopen(adres, timeout=10) as r:  # noqa: S310
            assert "Rezerwacja salki" in r.read().decode()
        return adres
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        g.close()


@PIASKOWNICA
def test_python_z_portem_na_stale(tmp_path):
    p = praca()
    x = program(p)
    (x.sciezka / "dane").mkdir(exist_ok=True)
    (x.sciezka / "dane" / "stare.sqlite").write_bytes(b"SQLite format 3\0" + b"Ola Nowak")
    (x.sciezka / ".env").write_text("HASLO=tajne")
    t = dobrze(p, "projekt_spakuj", nazwa="salka")
    assert "python3 uruchom.py" in t and "wolny" in t and "Windowsie nie sprawdziłem" in t and "stare.sqlite" in t
    assert not p.szkice
    plik = next(f for f in p.pliki if f.name == "salka.zip")
    assert plik in p.wybor.pliki
    paczka = plik.read_bytes()
    with zipfile.ZipFile(io.BytesIO(paczka)) as z:
        assert not [n for n in z.namelist() if n.endswith((".sqlite", ".env", "projekt.json"))]
        assert "salka/Uruchom.bat" in z.namelist() and "salka/CZYTAJ.txt" in z.namelist()
    assert not list(x.praca.glob(".spakowane*"))
    u_czlowieka(paczka, tmp_path, [sys.executable, "-S", str(tmp_path / "salka" / "uruchom.py")], 8000)


@PIASKOWNICA
@pytest.mark.skipif(shutil.which("node") is None, reason="brak Node")
def test_node_z_portem_na_stale(tmp_path):
    if komputer._node() is None:
        pytest.skip("Node na tym komputerze jest za stary")
    p = praca()
    program(p, "serwer.mjs", SALKA_JS, "node serwer.mjs")
    assert "node uruchom.mjs" in dobrze(p, "projekt_spakuj", nazwa="salka")
    paczka = next(f for f in p.pliki if f.name == "salka.zip").read_bytes()
    u_czlowieka(paczka, tmp_path, ["node", str(tmp_path / "salka" / "uruchom.mjs")], 3000)


@PIASKOWNICA
def test_program_ktory_nie_rusza_nie_idzie_do_czlowieka():
    p = praca()
    x = program(p)
    (x.sciezka / "salka.py").write_text("import sys\nsys.exit('zabrakło pliku cennik')\n")
    t, blad = wolaj(p, "projekt_spakuj", nazwa="salka")
    assert blad and "nie oddałem" in t and "zabrakło pliku cennik" in t
    assert not [f for f in p.pliki if f.suffix == ".zip"]


def test_strona_bez_programu_i_ze_zbiorami():
    p = praca()
    strona(p)
    t, blad = wolaj(p, "projekt_spakuj", nazwa="kawa")
    assert blad and "index.html" in t and "plik_wyslij" in t
    strona(p, "zapisy", zbiory={"zapisy": {"dostep": "tablica", "pola": {"imie": {"typ": "tekst"}}}})
    t, blad = wolaj(p, "projekt_spakuj", nazwa="zapisy")
    assert blad and "własny program" in t


@pytest.mark.parametrize(
    ("start", "rodzaj", "ostatni", "ile"),
    [
        ("python3 -u app.py --port $PORT", "python", ["app.py", "--port", "$PORT"], 1),
        ("pip install -r requirements.txt && python app.py", "python", ["app.py"], 1),
        ("python3 baza.py && TRYB=pelny uvicorn app:app --port ${PORT:-8000}", "python", None, 2),
        ("npm install && node server.js", "node", ["node", "server.js"], 1),
        ("npm start", "node", ["npm", "start"], 1),
    ],
)
def test_polecenie_startu(start, rodzaj, ostatni, ile):
    r, k = oddaj_program.kroki(start)
    assert r == rodzaj and len(k) == ile
    if ostatni:
        assert k[-1]["argumenty"] == ostatni
    else:
        assert k[-1] == {
            "argumenty": ["-m", "uvicorn", "app:app", "--port", "${PORT:-8000}"],
            "zmienne": {"TRYB": "pelny"},
        }


@pytest.mark.parametrize(
    "start", ["", "./serwer", "cd app; python3 a.py", "python3 a.py > log", "python3", "a.py | tee x"]
)
def test_polecenie_nie_do_przeniesienia(start):
    with pytest.raises(BladPamieci, match="python3 app.py"):
        oddaj_program.kroki(start)


def test_brakujace_pakiety_trafiaja_do_requirements(monkeypatch):
    monkeypatch.setattr(
        oddaj_program,
        "_wydania",
        lambda _x: {"flask": ("Flask", "3.1.0"), "PIL": ("pillow", "11.0"), "yaml": ("PyYAML", "6")},
    )
    zebrane = {
        "app.py": b"import os\nfrom flask import Flask\nimport baza\nfrom PIL import Image\ntry:\n    import yaml\nexcept ImportError:\n    yaml = None\n",
        "baza.py": b"import sqlite3\n",
        "requirements.txt": b"Pillow>=10\n",
    }
    assert oddaj_program._dopisz_wymagania(None, zebrane, [{"argumenty": ["app.py"], "zmienne": {}}]) == ["Flask"]
    assert zebrane["requirements.txt"] == b"Pillow>=10\nFlask==3.1.0\n"


def test_zwykle_wyslanie_programu_podpowiada_paczke(tmp_path):
    f = tmp_path / "salka.py"
    f.write_text(SALKA)
    assert "projekt_spakuj" in oddaj_program.uwaga(f)
    f.write_text("print(sum([1, 2]))")
    assert oddaj_program.uwaga(f) == ""
    z = tmp_path / "salka.zip"
    with zipfile.ZipFile(z, "w") as w:
        w.writestr("salka/server.js", "app.listen(3000)")
    assert "projekt_spakuj" in oddaj_program.uwaga(z)
    with zipfile.ZipFile(z, "a") as w:
        w.writestr("salka/uruchamianie/program.json", "{}")
    assert oddaj_program.uwaga(z) == ""
