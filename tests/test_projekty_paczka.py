"""Paczka pod link: tylko gotowa strona, nigdy pliki warsztatu, dane ani klucze, a odmowa mówi, co dalej."""

import os
import sys

import pytest

from openkamil.projekty import paczka as modul
from openkamil.projekty import pliki, rejestr
from openkamil.projekty.paczka import Limity, paczka


@pytest.fixture
def korzen(tmp_path):
    k = tmp_path / "praca"
    k.mkdir()
    return k.resolve()


def projekt(korzen, tresci, **u):
    p = rejestr.zaloz(korzen, "moja")
    for k, v in tresci.items():
        pliki.zapisz(korzen, f"{p.folder}/{k}", v.encode())
    rejestr.zmien_ustawienia(p, u)
    return p


def test_tylko_to_co_ma_zobaczyc_odwiedzajacy(korzen):
    p = projekt(
        korzen,
        {
            "index.html": "Hej",
            "img/a.SVG": "<svg/>",
            "dane/opis.json": "{}",
            "package.json": "{}",
            "README.md": "x",
            "app.js.map": "x",
            "serwer.log": "x",
            ".env": "HASLO=1",
            ".git/config": "x",
            "node_modules/a/i.js": "x",
            "baza.sqlite": "x",
        },
        tytul="Moja strona",
    )
    w = paczka(p)
    assert (w.tytul, w.powod_odmowy, w.spa) == ("Moja strona", "", False)
    assert set(w.pliki) == {"index.html", "img/a.SVG", "dane/opis.json"}
    assert w.razem == 3 + 6 + 2 and w.czytaj("index.html") == b"Hej"
    assert w.uwagi == ("Tych plików nie będzie pod linkiem: baza.sqlite.",)


def test_folder_z_danymi_zostaje_na_komputerze(korzen):
    w = paczka(projekt(korzen, {"index.html": "x", "zapisy/a.json": "{}", "zapisy2.json": "{}"}, dane="zapisy"))
    assert set(w.pliki) == {"index.html", "zapisy2.json"} and not w.uwagi


def test_zbudowana_strona_i_ustawienia_dla_linku(korzen):
    zbiory = {"zapisy": {"dostep": "skrzynka", "pola": {"email": {"typ": "tekst", "wymagane": True}}}}
    p = projekt(
        korzen,
        {"index.html": "źródło", "src/a.ts": "x", "dist/index.html": "gotowe", "dist/assets/a.js": "1"},
        budowanie="npm run build",
        wynik="dist",
        spa=True,
        zbiory=zbiory,
        laczy_z=["https://api.nbp.pl"],
    )
    w = paczka(p)
    assert set(w.pliki) == {"index.html", "assets/a.js"} and w.czytaj("index.html") == b"gotowe"
    assert w.spa and w.laczy_z == ("https://api.nbp.pl",) and w.zbiory["zapisy"]["dostep"] == "skrzynka"
    assert not w.uwagi
    pozniej = (p.sciezka / "dist/index.html").stat().st_mtime + 60
    os.utime(p.sciezka / "src/a.ts", (pozniej, pozniej))
    assert "src/a.ts zmienił się po ostatnim budowaniu" in paczka(p).uwagi[0]


def test_wlasny_program_ma_droge_dalej(korzen):
    w = paczka(projekt(korzen, {"index.html": "x", "app.py": "x"}, start="python app.py"))
    assert not w.pliki and "„python app.py”" in w.powod_odmowy and "„zbiory”" in w.powod_odmowy


@pytest.mark.parametrize(
    "tresci,u,limity,powod",
    [
        ({"a.html": "x"}, {}, Limity(), "nie ma index.html"),
        ({"a.ts": "x"}, {"budowanie": "npm run build", "wynik": "dist"}, Limity(), "projekt_uruchom"),
        ({"index.html": "x", "api/a.json": "1"}, {}, Limity(), "zajęte przez serwer"),
        ({"index.html": "x", "_kamil/a.js": "1"}, {}, Limity(), "zajęte przez serwer"),
        ({"index.html": "x", "a.js": "", "b.js": ""}, {}, Limity(plikow=2), "strona ma 3 plików"),
        ({"index.html": "x", "a" * 50 + ".js": ""}, {}, Limity(sciezka=40), "dłuższa niż 40"),
        ({"index.html": "x", "film.mp4": "x" * 30}, {}, Limity(plik=20), "film.mp4 ma"),
        ({"index.html": "x", "a.png": "x" * 15, "b.png": "x" * 15}, {}, Limity(razem=20), "Najwięcej zajmują"),
    ],
)
def test_powody_odmowy(korzen, tresci, u, limity, powod):
    assert powod in paczka(projekt(korzen, tresci, **u), limity).powod_odmowy


@pytest.mark.parametrize(
    "klucz",
    ["sk_" + "live_" + "a1" * 12, "sk-ant-" + "b2" * 15, "xoxb-" + "1" * 20, "-----BEGIN RSA " + "PRIVATE KEY-----"],
)
def test_tajny_klucz_nie_wyjdzie(korzen, klucz):
    w = paczka(projekt(korzen, {"index.html": "x", "ust.json": f'{{"k":"{klucz}"}}'}))
    assert "ust.json jest tajny klucz" in w.powod_odmowy and klucz not in w.powod_odmowy


def test_uwagi_o_tym_co_nie_zadziala_pod_linkiem(korzen):
    kod = "fetch('/api/dane/zapisy'); fetch('/api/login'); fetch('http://localhost:3000/x'); 'sk-przyklad'"
    w = paczka(projekt(korzen, {"index.html": "x", "a.js": kod}))
    assert not w.powod_odmowy
    zapis, api, adres = w.uwagi
    assert "zapisy" in zapis and "/api/login" in api and "http://localhost:3000" in adres


@pytest.mark.skipif(sys.platform == "win32", reason="dowiązania wymagają na Windowsie uprawnień")
def test_dowiazanie_nie_wynosi_cudzego_pliku(korzen, tmp_path):
    (tmp_path / "sekret.txt").write_text("haslo")
    p = projekt(korzen, {"index.html": "x", "a.txt": "dobry"})
    (p.sciezka / "link.txt").symlink_to(tmp_path / "sekret.txt")
    w = paczka(p)
    assert set(w.pliki) == {"index.html", "a.txt"}
    (p.sciezka / "a.txt").unlink()
    (p.sciezka / "a.txt").symlink_to(tmp_path / "sekret.txt")  # podmiana po zrobieniu listy
    with pytest.raises((OSError, ValueError)):
        w.czytaj("a.txt")


def test_zepsute_ustawienia_to_odmowa_nie_wyjatek(korzen):
    p = projekt(korzen, {"index.html": "x"})
    (p.sciezka / rejestr.USTAWIENIA).write_text("{zle")
    assert paczka(p).powod_odmowy


def test_rozszerzenia_paczki_umie_podac_podglad():
    from openkamil.projekty import bramka

    assert {f".{r}" for r in modul.ROZSZERZENIA} <= set(bramka.TYPY) or modul.ROZSZERZENIA <= set(bramka.TYPY)
