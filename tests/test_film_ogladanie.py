"""Obejrzenie filmu: klatki tam, gdzie coś się dzieje, mowa przy właściwej klatce, plik z adresu i odmowy z dalszą drogą."""

import contextlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image, ImageDraw

from openkamil import film, komputer_siec, nagrania, narzedzia
from openkamil import film_ogladanie as fg
from openkamil import mowa as silnik
from openkamil.pamiec import BladPamieci, Gdzie
from tests.test_film import CZERWONY, NIEBIESKI, klip

ZIELONY = (20, 160, 60)


@pytest.fixture
def p(tmp_path):
    (tmp_path / "we").mkdir()
    token, praca = narzedzia.otworz(Gdzie("slack:T1:U1", "slack:T1", autor="U1"), wejscie=tmp_path / "we")
    yield praca
    narzedzia.zamknij(token)


def wolaj(p, /, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "film_obejrzyj", "argumenty": a})


@pytest.fixture
def mowi(monkeypatch):
    """Rozpoznawanie mowy oddaje podane zdania; samego modelu tu nie sprawdzamy."""
    slyszane = []

    def ustaw(*zdania):
        def przepisz(plik, czekaj_s=None, stop=None):
            slyszane.append(plik.name)
            return nagrania.Zapis(tuple(silnik.Odcinek(*z) for z in zdania), 10.0)

        monkeypatch.setattr(nagrania, "przepisz", przepisz)
        return slyszane

    return ustaw


def obejrzyj(plik, tmp_path, **a):
    return fg.obejrzyj(plik, tmp_path, film.Postep(), kolej=contextlib.nullcontext, **a)


def slajd(wiersz):
    i = Image.new("RGB", (320, 180), "white")
    r = ImageDraw.Draw(i)
    for n in range(4):
        r.rectangle((20, 20 + n * 36, 240, 34 + n * 36), fill="#C02020" if n == wiersz else "#D0D4DA")
    return i


def test_krotkie_ujecie_ma_klatke_a_dlugie_nie_zajmuje_wszystkiego(tmp_path):
    plik = klip(tmp_path, "a.mp4", [CZERWONY] * 6 + [ZIELONY] + [NIEBIESKI] * 6, sekundy=0.7)
    chwile = fg.wybierz(fg.przejrzyj(plik, 0, 9.1, film.Postep()))
    assert len([t for t in chwile if 4.2 <= t < 4.9]) == 1, chwile
    assert len(chwile) <= 5


def test_mala_zmiana_na_slajdzie_to_nowa_klatka(tmp_path):
    plik = klip(tmp_path, "a.mp4", [slajd(n) for n in range(4)], sekundy=1)
    chwile = fg.wybierz(fg.przejrzyj(plik, 0, 4, film.Postep()))
    assert {int(t) for t in chwile} == {0, 1, 2, 3}


def test_mowa_trafia_do_klatki_przy_ktorej_padla(p, mowi):
    klip(p.wejscie, "a.mp4", [CZERWONY, NIEBIESKI, ZIELONY], sekundy=2, z_dzwiekiem=True)
    mowi((0.2, "Dzień dobry."), (2.5, "To nowy model."), (4.6, "Dziękuję."))
    wynik, blad = wolaj(p, film="a.mp4")
    assert not blad and isinstance(wynik, tuple) and wynik[2] == "image/jpeg", wynik
    wiersze = wynik[0].splitlines()[1:]
    assert len(wiersze) == 3
    for w, slowa in zip(wiersze, ["Dzień dobry.", "To nowy model.", "Dziękuję."], strict=True):
        assert w.endswith(slowa)
    assert not p.pliki  # oglądanie niczego nie oddaje człowiekowi


def test_fragment_ma_czas_calego_filmu(tmp_path, mowi):
    plik = klip(tmp_path, "a.mp4", [CZERWONY, NIEBIESKI, ZIELONY], sekundy=2, z_dzwiekiem=True)
    mowi((0.5, "To nowy model."))
    o = obejrzyj(plik, tmp_path, od=2.0, do=4.0)
    assert "fragment 0:02-0:04" in o.tekst and "[0:02] To nowy model." in o.tekst


def test_sam_dzwiek_fragmentu_zaczyna_sie_tam_gdzie_trzeba(tmp_path):
    plik = klip(tmp_path, "a.mp4", [CZERWONY] * 3, sekundy=2, z_dzwiekiem=True)
    start = fg.sciezka_dzwieku(plik, tmp_path / "a.mka", 2.0, 4.0)
    assert 2.0 <= start < 2.05
    assert nagrania.dlugosc(tmp_path / "a.mka") == pytest.approx(2.0, abs=0.1)
    # Ten sam film drugi raz to ten sam plik dźwięku, więc zapis mowy bierze się z tego, co już policzone.
    fg.sciezka_dzwieku(plik, tmp_path / "b.mka", 2.0, 4.0)
    assert (tmp_path / "a.mka").read_bytes() == (tmp_path / "b.mka").read_bytes()


def test_klopoty_filmu_sa_nazwane(tmp_path, mowi):
    plik = klip(tmp_path, "a.mp4", [CZERWONY, (0, 0, 0), NIEBIESKI], sekundy=2)
    o = obejrzyj(plik, tmp_path)
    assert "czarny obraz 0:02-0:03" in o.tekst and "nie ma dźwięku" in o.tekst


def test_brak_rozpoznawania_mowy_nie_zabiera_klatek(tmp_path, monkeypatch):
    def przepisz(*_a):
        raise nagrania.BladNagrania("model mowy jeszcze się pobiera")

    monkeypatch.setattr(nagrania, "przepisz", przepisz)
    o = obejrzyj(klip(tmp_path, "a.mp4", [CZERWONY], z_dzwiekiem=True), tmp_path)
    assert o.arkusz and "model mowy jeszcze się pobiera" in o.tekst


def test_dluga_mowa_miesci_sie_i_mowi_gdzie_reszta():
    zdania = [fg.Zdanie(0.0, "krótko"), *(fg.Zdanie(5.0, "słowo " * 50) for _ in range(100))]
    t = fg._tekst("a.mp4", fg.Opis(9, 320, 180, True), (None, None), 0, 9, [0.0, 4.0], zdania, "", [])
    assert "krótko" in t and "plik_czytaj" in t and len(t) < fg.MAX_ZNAKOW + 1500


def test_zly_film_mowi_co_dalej(p):
    (p.wejscie / "zepsuty.mp4").write_bytes(b"to nie film" * 50)
    for a, slowo in (({"film": "zepsuty.mp4"}, "MP4"), ({"film": "nie-ma.mp4"}, "nie-ma"), ({"film": ""}, "https")):
        wynik, blad = wolaj(p, **a)
        assert blad and slowo in str(wynik), wynik


def test_gotowy_film_oglada_bez_zatrzymywania_skladania(p):
    # Ta sama nazwa co składany film: to dwie osobne prace.
    from openkamil import narzedzia_filmu

    klip(p.katalog_wynikow(), "a.mp4", [CZERWONY])
    trwa = narzedzia_filmu._zlec(p, "a.mp4", "k", threading.Lock(), lambda *_: "gotowe")
    wynik, blad = wolaj(p, film="a.mp4")
    assert not blad and isinstance(wynik, tuple) and not trwa.zatrzymaj.is_set()


# --- z adresu ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def serwer(tmp_path, monkeypatch):
    film_ = klip(tmp_path, "zrodlo.mp4", [CZERWONY, NIEBIESKI]).read_bytes()
    odpowiedzi = {
        "/f/Nowa%20reklama.mp4": (200, {"Content-Type": "video/mp4"}, film_),
        "/pobierz?id=7": (
            200,
            {"Content-Type": "application/octet-stream", "Content-Disposition": 'attachment; filename="../klip.mov"'},
            film_,
        ),
        "/skrot": (302, {"Location": "/f/Nowa%20reklama.mp4"}, b""),
        "/ogladaj": (200, {"Content-Type": "text/html"}, b"<!doctype html><video src=x.mp4>"),
        "/strumien": (200, {"Content-Type": "application/octet-stream"}, b"#EXTM3U\n#EXT-X-VERSION:3"),
        "/urwany": (200, {"Content-Type": "video/mp4", "Content-Length": str(len(film_) + 999)}, film_),
        "/petla": (302, {"Location": "/petla"}, b""),
    }

    class Http(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            kod, naglowki, tresc = odpowiedzi.get(self.path, (404, {}, b""))
            self.send_response(kod)
            for k, w in {"Content-Length": str(len(tresc)), **naglowki}.items():
                self.send_header(k, w)
            self.end_headers()
            self.wfile.write(tresc)

        def log_message(self, *_a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Http)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(komputer_siec, "PORTY", {s.server_port})
    monkeypatch.setattr(komputer_siec, "publiczny", lambda _ip: True)
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


@pytest.mark.parametrize(
    ("sciezka", "nazwa"),
    [("/f/Nowa%20reklama.mp4", "Nowa reklama.mp4"), ("/pobierz?id=7", "klip.mov"), ("/skrot", "Nowa reklama.mp4")],
)
def test_film_z_adresu_zostaje_w_plikach_zlecenia(p, serwer, sciezka, nazwa):
    wynik, blad = wolaj(p, film=serwer + sciezka)
    assert not blad and nazwa in wynik[0], wynik
    assert (p.katalog_wynikow() / nazwa).is_file() and not p.pliki
    assert not list(p.katalog_wynikow().glob(".film-*"))


@pytest.mark.parametrize(
    ("sciezka", "slowo"),
    [
        ("/ogladaj", "strona z odtwarzaczem"),
        ("/strumien", "strona z odtwarzaczem"),
        ("/urwany", "przerwała"),
        ("/petla", "przekierowuje"),
        ("/nic", "nic nie ma"),
    ],
)
def test_adres_bez_filmu_mowi_co_dalej(p, serwer, sciezka, slowo):
    wynik, blad = wolaj(p, film=serwer + sciezka)
    assert blad and slowo in wynik and "poproś człowieka" in wynik
    assert not list(p.katalog_wynikow().iterdir())


def test_za_duzy_film_nie_zapelnia_dysku(tmp_path, serwer, monkeypatch):
    monkeypatch.setattr(fg, "MAX_POBRANIE", 1000)
    with pytest.raises(BladPamieci, match="fragment"):
        fg.pobierz(f"{serwer}/f/Nowa%20reklama.mp4", tmp_path, film.Postep())
    assert not list(tmp_path.glob(".film-*"))


@pytest.mark.parametrize("adres", ["http://127.0.0.1/a.mp4", "http://169.254.169.254/a.mp4", "http://[::1]/a.mp4"])
def test_siec_lokalna_zamknieta(tmp_path, adres):
    with pytest.raises(BladPamieci, match="lokalnej"):
        fg.pobierz(adres, tmp_path, film.Postep())


def test_wybor_z_jednej_klatki_i_z_niczego():
    assert fg.wybierz(fg.Przeglad()) == []
    assert fg.wybierz(fg.Przeglad([1.0], [np.zeros((48, 48, 3), np.float32)])) == [1.0]
