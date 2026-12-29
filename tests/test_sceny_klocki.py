"""Klocki pod ręką w każdej scenie (3D, kroje) i to, co program mierzy w gotowym filmie."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import numpy as np
import pytest

from openkamil import film, lektor
from openkamil import narzedzia_filmu as nf
from openkamil.config import ustawienia
from openkamil.sceny import fakty, nagranie, silnik
from openkamil.sceny import narzedzia_scen as ns
from openkamil.sceny.nagranie import Scena
from openkamil.sceny.strona import BIBLIOTEKI, Strona, z_klockami

SILNIK = os.environ.get("OPENKAMIL_TEST_ELECTRON", "")
zywy = pytest.mark.skipif(not SILNIK, reason="bez OPENKAMIL_TEST_ELECTRON nie ma czym rysować")
KODER = any(__import__("av").codecs_available and k in __import__("av").codecs_available for k, _ in film.KODERY[:2])


@pytest.fixture
def folder(tmp_path, monkeypatch):
    (tmp_path / "filmy/a").mkdir(parents=True)
    monkeypatch.setattr(ustawienia(), "rysowanie_scen", Path(SILNIK) if SILNIK else None)
    monkeypatch.setattr(ustawienia(), "rysowanie_scen_kod", Path(__file__).resolve().parents[1] / "desktop")
    monkeypatch.setattr(ustawienia(), "komputer_internet", False)
    monkeypatch.setattr(silnik, "START_S", 20)
    monkeypatch.setattr(silnik, "WCZYTANIE_S", 6)
    return tmp_path


def _scena(folder, html, sekundy=4.0, szer=640, wys=360):
    (folder / "filmy/a/index.html").write_text(html, encoding="utf-8")
    return Scena(folder, "filmy/a/index.html", szer, wys, 25, sekundy)


# --- klocki w stronie -----------------------------------------------------------------------------------------------------
def test_mapa_bibliotek_nie_psuje_strony():
    s = z_klockami(b"<!DOCTYPE html><html lang=pl><head><title>a</title></head>")
    assert s.startswith(b"<!DOCTYPE html><html lang=pl><head><link")
    assert z_klockami(b"<p>a</p>").endswith(b"<p>a</p>")
    wlasna = z_klockami(b'<!doctype html><script type="importmap">{"imports":{"three":"./moje.js"}}</script>')
    mapa = json.loads(re.search(rb"importmap\">(.*?)</script>", wlasna)[1])["imports"]
    assert mapa["three"] == "./moje.js" and mapa["studio"].endswith("/studio.js") and wlasna.count(b"importmap") == 1
    zepsuta = b'<!doctype html><script type="importmap">{zle</script>'
    assert z_klockami(zepsuta) == zepsuta


def test_klocki_sa_kompletne_i_na_licencji():
    for plik in re.findall(r"url\(([^)]+)\)", (BIBLIOTEKI / "kroje.css").read_text()):
        assert (BIBLIOTEKI / plik).is_file()
    licencje = (BIBLIOTEKI / "LICENCJE.txt").read_text().lower()
    for f in (BIBLIOTEKI / "kroje").glob("*.ttf"):
        assert f"krój: {f.stem.split('-')[0].lower()} " in licencje
    for f in (BIBLIOTEKI / "three/addons").rglob("*.js"):
        for m in re.findall(r"(?m)^(?:import|export|\}) ?.*?from '(\.[^']+)'", f.read_text()):
            assert (f.parent / m).resolve().is_file(), f"{f.name} chce {m}"


def test_strona_nie_wychodzi_z_folderu_klockow(folder):
    with Strona(folder) as s, pytest.raises(OSError):
        s.otworz("__kamil/../strona.py", "")


def test_opis_studia_bierze_sie_z_modulu():
    opis = ns._opis_studia()
    for co in ("przyslona", "fizyka", "napis(", "toczona", "sprezyna", "obraz:"):
        assert co in opis
    assert len(opis) < 9000


@zywy
def test_scena_3d_z_polskimi_literami_bez_sieci(folder):
    s = _scena(
        folder,
        """<!doctype html><body><script type="module">
import { studio, material, rzecz, kostka, napis, fizyka, ruch } from 'studio';
const s = studio({ tlo: '#204060', kamera: { z: [0, 1, 9], na: [0, .8, 0] } });
const n = s.dodaj(await napis('Żółć ąęśńź', { wysokosc: .8, material: material('#ffffff') }));
if (n.litery.length !== 9) throw new Error('liter: ' + n.litery.length);
const k = s.dodaj(rzecz(kostka(.5, .5, .5), material('#ff0000'), { z: [3, 4, 0] })), f = fizyka();
f.dodaj(k); f.policz(4);
s.film((t) => { f.ustaw(t); n.visible = t < 2; if (t > 3 && Math.abs(k.position.y - .25) > .03) throw new Error('kostka: ' + k.position.y); });
</script>""",
    )
    start = time.monotonic()
    k = nagranie.kadry(s, [25, 80], film.Postep(), 0.5)
    assert time.monotonic() - start < 15
    assert not k.uwagi
    assert k.obrazy[0][1].size == (320, 180)
    assert [x["t"] for _, w in k.teksty for x in w] == ["Żółć ąęśńź"]
    napis = np.asarray(k.obrazy[0][1].convert("L")).max()
    assert napis > 150


@zywy
def test_litery_3d_maja_pole_swojego_ksztaltu_w_kazdym_kroju(folder):
    kroje = sorted(f.stem for f in (BIBLIOTEKI / "kroje").glob("*.ttf"))
    s = _scena(
        folder,
        """<!doctype html><body><script type="module">
import * as THREE from 'three'; import { napis } from 'studio';
const zle = [], pole = (p) => THREE.ShapeUtils.area(p), dziel = THREE.ShapeUtils.triangulateShape; let teraz = '', ile = 0;
THREE.ShapeUtils.triangulateShape = (o, d) => {
  const t = dziel(o, d), p = [o, ...d].flat(), chce = Math.abs(pole(o)) - d.reduce((a, x) => a + Math.abs(pole(x)), 0);
  const jest = t.reduce((a, x) => a + pole(x.map((i) => p[i])), 0); ile++;
  if (Math.abs(jest - chce) > .005 * chce) zle.push(teraz + ' ' + (jest / chce).toFixed(2));
  return t;
};
for (const k of KROJE) for (const z of 'ĄĆĘŁŃÓŚŹŻąćęłńóśźżQRk8%&@') { teraz = k + ' ' + z; await napis(z, { kroj: k }); }
document.body.textContent = zle.length ? 'ZLE ' + zle.join(', ') : 'razem ' + (ile > 400 ? 'dobrze' : ile);
window.klatka = () => {};
</script>""".replace("KROJE", json.dumps(kroje)),
    )
    k = nagranie.kadry(s, [0], film.Postep(), 0.5)
    assert " ".join(x["t"] for _, w in k.teksty for x in w) == "razem dobrze"


@zywy
def test_napisy_ze_strony_i_canvasu_sa_zmierzone(folder):
    s = _scena(
        folder,
        """<!doctype html><style>body{margin:0;background:#fff;font-family:Inter}p{position:absolute;margin:0;white-space:nowrap}
#maska{position:absolute;overflow:hidden;height:0}</style>
<p style="left:100px;top:40px;font-size:30px"><span>D</span><span>o</span><span>m</span></p>
<p style="left:100px;top:100px;font-size:6px">drobny druk</p><p style="left:100px;top:150px;opacity:0">niewidoczny</p>
<div id=maska><p>za maską</p></div>
<p style="left:100px;top:200px;font-size:30px">zasłonięte</p><div style="position:absolute;left:50px;top:190px;width:400px;height:60px;background:#abc"></div>
<canvas id=c width=1280 height=720 style="position:absolute;left:0;top:0;width:640px;height:360px"></canvas>
<script>const g = c.getContext('2d');
window.klatka = (t) => { g.clearRect(0, 0, 1280, 720); g.font = '80px "Bebas Neue"'; g.fillText('ŁĄCZNIE', 700, 640); };</script>""",
    )
    k = nagranie.kadry(s, [0, 50], film.Postep())
    w = {x["t"]: x for x in fakty._wiersze([x for x in k.teksty[1][1] if x["k"] >= 0.5])}
    assert set(w) == {"Dom", "drobny druk", "zasłonięte", "ŁĄCZNIE"}
    assert 340 < w["ŁĄCZNIE"]["x"] < 360 and abs(w["ŁĄCZNIE"]["r"] - 40) < 1
    zdania = " ".join(fakty.napisy(k.teksty, 640, 360, czas=False))
    assert "drobny druk" in zdania and "zasłania napis: „zasłonięte”" in zdania and "Dom" not in zdania


# --- pomiary napisów ------------------------------------------------------------------------------------------------------
def _n(t, x, y, r=40, **k):
    return {"t": t, "x": x, "y": y, "s": len(t) * r * 0.5, "w": r * 1.2, "r": r, "k": 1, "c": 0, **k}


def _co(ile, *napisy):
    return [(i / 5, [n for n, od, do in napisy if od <= i / 5 < do]) for i in range(ile)]


def test_napis_ktory_mignal_i_taki_ktory_zdazy():
    dlugi = "Umów bezpłatny przegląd jeszcze dziś"
    z = fakty.napisy(_co(40, (_n(dlugi, 300, 500), 1, 1.8), (_n("Cześć", 300, 200), 3, 5)), 1920, 1080)
    assert len(z) == 1 and "za krótko" in z[0] and dlugi in z[0]


def test_napis_ktory_sie_pisze_i_licznik_to_jeden_napis():
    pisany = [(i / 5, [_n("Dzień dobry"[: i + 1], 300, 500)]) for i in range(20)]
    licznik = [(4 + i / 5, [_n(f"{i * 7} zł", 300, 500)]) for i in range(20)]
    assert fakty.napisy(pisany + licznik, 1920, 1080) == []


def test_krawedz_i_nachodzenie_tylko_gdy_to_trwa():
    stoi = fakty.napisy(_co(20, (_n("Telefon", 5, 500), 0, 4)), 1920, 1080)
    assert "krawędzi" in stoi[0]
    jedzie = [(i / 5, [_n("Telefon", -300 + i * 60, 500)]) for i in range(20)]
    assert fakty.napisy(jedzie, 1920, 1080) == []
    dwa = fakty.napisy(_co(20, (_n("Pierwszy", 300, 500), 0, 4), (_n("Drugi", 340, 505, 60), 0, 4)), 1920, 1080)
    assert "nachodzą" in dwa[0]


# --- pomiary filmu --------------------------------------------------------------------------------------------------------
@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_postoj_pusty_obraz_i_przejscie_wychodza_z_pliku(tmp_path):
    from PIL import Image, ImageDraw

    (tmp_path / "k").mkdir()
    for n in range(80):  # 10 kl./s: 0-2 ruch, 2-5 postój, 5-6 pusto, 6-8 ruch
        img = Image.new("RGB", (640, 360), "#203040" if n < 60 else "#e0d0a0")
        if not 50 <= n < 60:
            x = 40 + 20 * min(n, 20) if n < 50 else 500 - 20 * (n - 60)
            ImageDraw.Draw(img).rectangle((x, 100, x + 90, 260), fill="#d05030")
        img.save(tmp_path / f"k/{n:03}.png")
    s = Scena(tmp_path, "", 640, 360, 10, 8.0, klatki=ns._lista_klatek(tmp_path, "k"))
    n = nagranie.nagraj(s, "o", tmp_path / "f.mp4", tmp_path, film.Postep())
    t = n.fakty.tekst()
    assert re.search(r"prawie bez ruchu: (1,9|2,\d)-(4,\d|5,0) s", t), t
    assert re.search(r"pusty obraz bez treści (4,9|5,\d)-(5,\d|6,0) s", t), t
    assert "film nie ma dźwięku" in t
    assert any(abs(x - 6) < 0.5 for x in n.fakty.przejscia)
    assert "największych zmian" in n.na_arkuszu


# --- skąd głos -------------------------------------------------------------------------------------------------------------
def test_drogi_do_glosu_mowia_co_jest_i_czego_brakuje(monkeypatch):
    from openkamil.przegladarka import wybor

    monkeypatch.setattr(nf.sys, "platform", "darwin")
    monkeypatch.setattr(lektor, "_lista", lambda _m=0: (lektor.Glos("Zosia", "pl", "PL"),))
    monkeypatch.setattr(wybor, "zalogowane_strony", lambda p, poza: [{"strona": "glos.example"}])
    t = nf.drogi_glosu(None)
    assert "Zosia" in t and "po angielsku ten komputer nie czyta" in t and "glos.example" in t
    monkeypatch.setattr(wybor, "zalogowane_strony", lambda p, poza: [])
    assert "nie ma zalogowanego konta" in nf.drogi_glosu(None)


@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_szybki_ruch_to_nie_ciecia_a_ciecie_jest_jedno(tmp_path):
    from PIL import Image, ImageDraw

    (tmp_path / "k").mkdir()
    for n in range(60):
        img = Image.new("RGB", (640, 360), "#101010" if n < 40 else "#d8d8d8")
        if n < 40:
            ImageDraw.Draw(img).rectangle(((n * 170) % 640, 0, (n * 170) % 640 + 160, 360), fill="#ffffff")
        img.save(tmp_path / f"k/{n:03}.png")
    s = Scena(tmp_path, "", 640, 360, 10, 6.0, klatki=ns._lista_klatek(tmp_path, "k"))
    t = nagranie.nagraj(s, "o", tmp_path / "f.mp4", tmp_path, film.Postep()).fakty.tekst()
    assert "twarde cięcia" not in t or re.search(r"twarde cięcia: (3,9|4,\d) s", t), t


def test_gasniecie_miedzy_ujeciami_to_nie_poczatek_ani_koniec():
    k = np.full(80, 40.0)
    k[:4] = k[-4:] = 1  # wejście i wyjście z czerni
    t = [i / fakty.NA_S for i in range(80)]
    assert fakty._gasniecia(t, k) == []
    k[30:34] = [8, 2, 3, 9]
    assert fakty._gasniecia(t, k) == [31 / fakty.NA_S]
    k[50:] = 5  # film kończy się spokojną planszą, a nie nowym ujęciem
    assert fakty._gasniecia(t, k) == [31 / fakty.NA_S]


def test_pas_bez_tresci_przez_wiekszosc_filmu():
    x = np.tile(np.linspace(20, 60, 160)[:, None], (30, 1, 90)).astype(np.int16)  # łagodne tło to nie treść
    assert fakty.puste_pasy(x) == []
    x[:, 40:100, 10:80:4] = 200
    assert fakty.puste_pasy(x) == ["przez większość filmu puste: na górze 25%, na dole 37% kadru"]
    x[:20, 5:155, 10:80:4] = 200  # przez dwie trzecie filmu treść sięga brzegów
    assert fakty.puste_pasy(x) == []
