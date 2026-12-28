"""Film z własnej sceny: czas liczony klatką, izolacja strony, części od których da się wznowić."""

from __future__ import annotations

import http.client
import os
import threading
from pathlib import Path

import pytest

from openkamil import film
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.sceny import nagranie, silnik
from openkamil.sceny import narzedzia_scen as ns
from openkamil.sceny.nagranie import Dzwiek, Scena
from openkamil.sceny.strona import Strona

SILNIK = os.environ.get("OPENKAMIL_TEST_ELECTRON", "")
KOD = Path(__file__).resolve().parents[1] / "desktop"
zywy = pytest.mark.skipif(not SILNIK, reason="bez OPENKAMIL_TEST_ELECTRON nie ma czym rysować")
KODER = any(__import__("av").codecs_available and k in __import__("av").codecs_available for k, _ in film.KODERY[:2])

# Cztery pola, każde rysowane inaczej, i każde ma pokazać tę samą klatkę. Sąsiednie klatki różnią się mocno (szarość
# n * 37), więc obraz spóźniony o jedną też wyjdzie na jaw; tylko animacja CSS idzie po jednym odcieniu na klatkę.
STRONA = """<!doctype html><style>body{margin:0;background:#000}
div,canvas{position:absolute;top:0;width:25%;height:100%}
#css{left:50%;animation:j 10s linear}@keyframes j{from{background:rgb(0,0,0)}to{background:rgb(250,250,250)}}</style>
<div id=dom style="left:0"></div><canvas id=gl style="left:25%"></canvas><div id=css></div><div id=zegar style="left:75%"></div>
<script>
const g = gl.getContext('webgl2');
let licz = 0;
const szary = (n) => { const v = n * 37 % 256; return `rgb(${v},${v},${v})`; };
setInterval(() => { licz++; zegar.style.background = szary(licz); }, 40);
function rysuj(t) {
  const n = Math.round(t * 25 / 1000), v = (n * 37 % 256) / 255;
  dom.style.background = szary(n);
  g.clearColor(v, v, v, 1); g.clear(g.COLOR_BUFFER_BIT);
  requestAnimationFrame(rysuj);
}
requestAnimationFrame(rysuj);
</script>"""


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "filmy/a").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def z_silnikiem(monkeypatch):
    monkeypatch.setattr(ustawienia(), "rysowanie_scen", Path(SILNIK))
    monkeypatch.setattr(ustawienia(), "rysowanie_scen_kod", KOD)
    monkeypatch.setattr(silnik, "START_S", 20)
    monkeypatch.setattr(silnik, "WCZYTANIE_S", 5)  # zawieszony test ma skończyć się w sekundach


def _pola(obraz):
    w, h = obraz.size
    return [obraz.getpixel((round(w * x), h // 2))[0] for x in (0.12, 0.37, 0.62, 0.87)]


def _scena(folder, sekundy=2.0, **k):
    return Scena(folder, "filmy/a/index.html", 640, 360, 25, sekundy, **k)


# --- pliki strony --------------------------------------------------------------------------------------------------------
def _pobierz(s, sciezka, host=None, **naglowki):
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
    c.request("GET", sciezka, headers={"Host": host or s.host, **naglowki})
    r = c.getresponse()
    return r.status, r.read(), dict(r.getheaders())


def test_strona_widzi_swoje_pliki_i_nic_poza_nimi(folder, tmp_path_factory):
    obok = tmp_path_factory.mktemp("obok")
    (obok / "tajne.txt").write_text("tajne")
    (obok / "zdjecie.png").write_bytes(b"0123456789")
    (folder / "filmy/a/index.html").write_text("ok")
    (folder / "filmy/a/dowiazanie").symlink_to(obok / "tajne.txt")
    with Strona(folder, (obok,)) as s:
        stan, dane, _ = _pobierz(s, "/filmy/a/index.html")
        assert stan == 200 and dane.endswith(b"ok")
        assert _pobierz(s, "/filmy/a/index.html", host="127.0.0.1")[0] == 404
        assert _pobierz(s, "/filmy/a/../../../tajne.txt")[0] == 404
        assert _pobierz(s, "/filmy/a/%2e%2e/%2e%2e/%2e%2e/tajne.txt")[0] == 404
        assert _pobierz(s, "/filmy/a/dowiazanie")[0] == 404
        assert "filmy/a/dowiazanie" in s.brak
        stan, dane, n = _pobierz(s, "/zalaczniki/zdjecie.png", Range="bytes=2-4")
        assert (stan, dane, n["Content-Range"]) == (206, b"234", "bytes 2-4/10")
        assert _pobierz(s, "/index.html", Referer=f"http://{s.host}/filmy/a/index.html")[0] == 200


def test_program_rysujacy_nie_dostaje_kluczy(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_KLUCZ_DANYCH", "tajne")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "tajne")
    assert "tajne" not in silnik._srodowisko(1, "k").values()


def test_bez_programu_rysujacego_wiadomo_co_dalej(monkeypatch):
    monkeypatch.setattr(ustawienia(), "rysowanie_scen", None)
    with pytest.raises(BladPamieci, match="film_zloz"):
        silnik.polecenie()


def test_klatki_po_kolei_liczb_a_nie_liter(folder):
    for n in (1, 2, 10):
        (folder / f"filmy/a/k{n}.png").write_bytes(b"x")
    assert [n.rpartition("/")[2] for n in ns._lista_klatek(folder, "filmy/a/*.png")] == ["k1.png", "k2.png", "k10.png"]
    with pytest.raises(BladPamieci, match="nie ma obrazów"):
        ns._lista_klatek(folder, "filmy/b")


# --- film z gotowych klatek ----------------------------------------------------------------------------------------------
def _obrazy(folder, ile):
    from PIL import Image

    for n in range(ile):
        Image.new("RGB", (640, 360), (n * 37 % 256,) * 3).save(folder / f"filmy/a/{n:03}.png")
    return ns._lista_klatek(folder, "filmy/a")


@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_przerwane_nagranie_wraca_do_gotowych_czesci(folder, tmp_path, monkeypatch):
    s = Scena(folder, "", 640, 360, 10, 6.0, klatki=_obrazy(folder, 60))
    stop = threading.Event()
    org = nagranie._z_plikow

    def przerwij(s_, numery):
        for k in org(s_, numery):
            if k.nr == 50:
                stop.set()
            yield k

    monkeypatch.setattr(nagranie, "_z_plikow", przerwij)
    with pytest.raises(film.Przerwany):
        nagranie.nagraj(s, "o", tmp_path / "f.mp4", tmp_path, film.Postep(stop.is_set))
    monkeypatch.setattr(nagranie, "_z_plikow", org)
    n = nagranie.nagraj(s, "o", tmp_path / "f.mp4", tmp_path, film.Postep())
    assert n.z_poprzednich == 40
    assert n.sekundy == pytest.approx(6, abs=0.05)
    for t, img in film.klatki_z_pliku(tmp_path / "f.mp4", [1.0, 3.9, 4.0, 5.5]):
        assert img.getpixel((320, 180))[0] == pytest.approx(round(t * 10) * 37 % 256, abs=8)


@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_dzwiek_trafia_w_swoj_czas(folder, tmp_path):
    import numpy as np

    from openkamil import film_dzwiek as fd

    wav = tmp_path / "b.wav"
    import wave

    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
        w.writeframes((np.sin(np.arange(24000) / 10) * 20000).astype("<i2").tobytes())
    s = Scena(folder, "", 640, 360, 10, 6.0, klatki=_obrazy(folder, 60), dzwieki=[Dzwiek(wav, start=4.5)])
    n = nagranie.nagraj(s, "o", tmp_path / "f.mp4", tmp_path, film.Postep())
    x = np.abs(fd.wczytaj(tmp_path / "f.mp4"))
    assert n.glosnosc
    assert np.flatnonzero(x > 0.1)[0] / fd.HZ == pytest.approx(4.5, abs=0.05)


# --- prawdziwe rysowanie -------------------------------------------------------------------------------------------------
@zywy
def test_kazda_klatka_pokazuje_swoj_czas(folder, z_silnikiem):
    (folder / "filmy/a/index.html").write_text(STRONA)
    k = nagranie.kadry(_scena(folder), list(range(50)), film.Postep())
    kadry, uwagi = k.obrazy, k.uwagi
    assert uwagi == []
    pola = [_pola(o) for _, o in kadry]
    zle = [(n, p) for n, p in enumerate(pola) if p != [n * 37 % 256, n * 37 % 256, n, n * 37 % 256]]
    assert zle == []


@zywy
def test_scena_z_funkcja_klatka_skacze_od_razu(folder, z_silnikiem):
    (folder / "filmy/a/index.html").write_text(
        "<body style='margin:0'><script>let ile = 0; window.klatka = async (t, n) => {"
        "document.body.style.background = `rgb(${n % 256},${++ile},0)`; await new Promise(r => queueMicrotask(r)) }</script>"
    )
    k = nagranie.kadry(_scena(folder, 9), [200, 210], film.Postep())
    kadry = k.obrazy
    assert [o.getpixel((9, 9))[:2] for _, o in kadry] == [(200, 2), (210, 3)]


@zywy
def test_jeden_kadr_nie_straszy_czasem_calego_filmu(folder, z_silnikiem):
    """Pierwsza klatka czeka na przygotowanie sceny. Tego czasu nie wolno mnożyć przez liczbę klatek filmu."""
    (folder / "filmy/a/index.html").write_text(
        "<script>let raz = 0; window.klatka = async (t, n) => { document.body.style.background = `rgb(${n},0,0)`;"
        " if (!raz++) await new Promise(r => { const m = new MessageChannel(); let i = 0; m.port1.onmessage = () => {"
        " for (let j = 0; j < 4e6; j++) Math.sqrt(j); ++i < 150 ? m.port2.postMessage(0) : r() }; m.port2.postMessage(0) }) }"
        "</script>"
    )
    for nr in (0, 30, 49):
        k = nagranie.kadry(_scena(folder), [nr], film.Postep())
        assert [round(t * 25) for t, _ in k.obrazy] == [nr]
        assert len(k.teksty) == 1
        assert k.s_na_klatke < 0.15


def test_podglad_fragmentu_nie_pyta_o_dlugosc_calosci():
    from openkamil.sceny.narzedzia_scen import _koniec_pytania

    assert _koniec_pytania({"od": 23, "do": 23.2}) == pytest.approx(23.3)
    assert _koniec_pytania({"chwile": [4, 1]}) == pytest.approx(4.1)
    assert _koniec_pytania({"chwile": 0}) == pytest.approx(0.1)
    assert _koniec_pytania({"od": 3}) is None


@zywy
def test_bledy_strony_i_zamknieta_siec(folder, z_silnikiem):
    (folder / "filmy/a/index.html").write_text(
        "<img src=brak.png><script>fetch('http://127.0.0.1:1/').then(() => { document.body.style.background = 'red' },"
        " () => {}); setTimeout(() => { nieMaTakiej() }, 500)</script>"
    )
    k = nagranie.kadry(_scena(folder), [30], film.Postep())
    uwagi = k.uwagi
    razem = "\n".join(uwagi)
    assert "brak.png" in razem
    assert "nieMaTakiej" in razem
    assert "127.0.0.1" in razem


@zywy
def test_zawieszona_scena_konczy_sie_bledem(folder, z_silnikiem, monkeypatch):
    monkeypatch.setattr(silnik, "KLATKA_S", 3)
    (folder / "filmy/a/index.html").write_text("<script>window.klatka = () => { for (;;) {} }</script>")
    with pytest.raises(BladPamieci, match="zawiesiła"):
        nagranie.kadry(_scena(folder), [5], film.Postep())


@zywy
@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_film_ze_sceny_ma_te_same_klatki(folder, tmp_path, z_silnikiem):
    (folder / "filmy/a/index.html").write_text(STRONA)
    n = nagranie.nagraj(_scena(folder, 5), "o", tmp_path / "f.mp4", tmp_path, film.Postep())
    assert n.sekundy == pytest.approx(5, abs=0.05)
    for t, img in film.klatki_z_pliku(tmp_path / "f.mp4", [0.4, 2.0, 4.0, 4.8]):
        assert _pola(img)[0] == pytest.approx(round(t * 25) * 37 % 256, abs=8)


@zywy
@pytest.mark.skipif(not KODER, reason="komputer bez kodera")
def test_klip_w_scenie_idzie_z_czasem_filmu(folder, tmp_path, z_silnikiem):
    klip = folder / "filmy/a/klip.mp4"
    nagranie.nagraj(
        Scena(folder, "", 640, 360, 25, 2.4, klatki=_obrazy(folder, 60)), "k", klip, tmp_path, film.Postep()
    )
    (folder / "filmy/a/index.html").write_text(
        "<body style='margin:0'><video id=v src=klip.mp4 muted style='width:100vw;height:100vh'></video>"
        "<script>setTimeout(() => v.play(), 400)</script>"
    )
    k = nagranie.kadry(_scena(folder), [5, 20, 33, 40], film.Postep())
    kadry, uwagi = k.obrazy, k.uwagi
    assert uwagi == []
    assert [o.getpixel((320, 180))[0] for _, o in kadry] == [
        pytest.approx(n * 37 % 256, abs=9) for n in (0, 10, 23, 30)
    ]


def test_kroj_z_paczki_nie_sklada_polskich_liter_z_kawalkow(folder):
    from urllib.request import Request, urlopen

    from openkamil.sceny.strona import Strona

    (folder / "filmy/a/k.css").write_text(
        "@font-face{unicode-range: U+20-7E, U+A0-FF, U+300-301, U+303-304, U+308, U+2013;}"
        "@font-face{src:url(a.woff2);unicode-range:U+100-17F,U+0323}a{color:red}"
    )
    with Strona(folder) as s:
        q = Request(f"http://127.0.0.1:{s.port}/filmy/a/k.css", headers={"Host": s.host})
        with urlopen(q) as o:  # noqa: S310
            tresc = o.read().decode()
    assert tresc == (
        "@font-face{unicode-range: U+20-7E, U+A0-FF, U+2013;}"
        "@font-face{src:url(a.woff2);unicode-range:U+100-17F}a{color:red}"
    )


@zywy
def test_blad_w_kodzie_sceny_mowi_gdzie(folder, z_silnikiem):
    (folder / "filmy/a/index.html").write_text("<script>window.klatka = (t) => {\n niczego.nie = t }</script>")
    with pytest.raises(BladPamieci, match=r"(?s)niczego is not defined.*index\.html:2"):
        nagranie.kadry(_scena(folder), [5], film.Postep())
