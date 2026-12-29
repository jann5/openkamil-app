"""Nagranie okna do filmu: prawdziwy zapis i odczyt MP4, a zamiast ekranu obraz rysowany w teście.

Kodery H.264 są z systemu (Mac, Windows), więc na innych komputerach test zapisuje film koderem MPEG-4 z biblioteki.
"""

import gc
import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import av
import pytest
from PIL import Image, ImageDraw

from openkamil import narzedzia
from openkamil.ekran import cel
from openkamil.ekran import nagranie_filmu as nf
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import narzedzia_okien as no
from openkamil.pamiec import BladPamieci, Gdzie

RAMKA = (100.0, 50.0, 400.0, 300.0)


@pytest.fixture(autouse=True)
def koder(monkeypatch):
    monkeypatch.setattr(nf, "KODERY", (("mpeg4", {}),))
    nf._koder.cache_clear()
    yield
    nf._koder.cache_clear()


class Scena:
    """Okno 400×300 punktów w miejscu (100,50) z kwadratem, który można przesuwać, i polem hasła."""

    def __init__(self):
        self.x, self.ramka, self.pola, self.blad = 0, RAMKA, [], None

    def obraz(self):
        if self.blad:
            raise self.blad
        ob = Image.new("RGB", (800, 600), "white")
        ImageDraw.Draw(ob).rectangle((self.x, 400, self.x + 60, 460), fill="red")
        return ob, self.ramka

    def zrodlo(self):
        return nf.Zrodlo("okno próbne", self.obraz, lambda: list(self.pola), lambda: None)

    def ruszaj(self, sekundy):
        koniec = time.monotonic() + sekundy
        while time.monotonic() < koniec:
            self.x = (self.x + 40) % 700
            time.sleep(0.08)


def _film(plik):
    with av.open(str(plik)) as k:
        s = k.streams.video[0]
        return s, [f.to_image() for f in k.decode(s)]


def _czarny(piksel):
    return max(piksel) < 45


def test_film_ma_stale_klatki_kroki_w_pikselach_i_bez_dzwieku(tmp_path):
    sc = Scena()
    n = nf.Nagranie(sc.zrodlo())
    sc.ruszaj(0.4)
    n.krok("kliknięcie „Dodaj”", (150, 100, 40, 20))
    sc.ruszaj(0.4)
    n.krok("klawisz enter")
    n.krok("kliknięcie poza oknem", (3000, 100, 40, 20))
    sc.ruszaj(0.4)
    film, kroki = nf.zapisz(n, tmp_path, "Próba")
    assert film.name == "Próba.mp4" and json.loads((tmp_path / "Próba.kroki.json").read_text()) == kroki
    assert (kroki["wersja"], kroki["szer"], kroki["wys"]) == (1, 400, 300)
    assert [k["co"] for k in kroki["kroki"]] == ["kliknięcie „Dodaj”", "klawisz enter"]
    klik, klawisz = kroki["kroki"]
    assert (klik["x"], klik["y"], klik["szer"], klik["wys"]) == (50, 50, 40, 20) and 0.2 <= klik["czas_s"] <= 0.8
    assert klawisz["x"] is None and klawisz["czas_s"] >= klik["czas_s"]
    with av.open(str(film)) as k:
        assert not k.streams.audio
        s = k.streams.video[0]
        assert s.average_rate == 30 and (s.width, s.height, s.pix_fmt) == (400, 300, "yuv420p")
        assert (s.codec_context.color_range, s.codec_context.colorspace) == (1, 1)
    _, klatki = _film(film)
    assert 25 <= len(klatki) <= 60
    assert not n._katalog.exists() and not n.trwa
    assert nf.zapisz.__name__ and nf.podglad(film)[0].startswith(b"\x89PNG")


def test_przerwy_sie_skracaja_a_na_zyczenie_zostaja(tmp_path):
    dlugosci = {}
    nagrania = {}
    for przerwy in (False, True):
        sc = Scena()
        nagrania[przerwy] = (sc, nf.Nagranie(sc.zrodlo(), przerwy=przerwy))
    time.sleep(3.2)
    for przerwy, (sc, n) in nagrania.items():
        sc.x = 300
        time.sleep(0.4)
        dlugosci[przerwy] = nf.podglad(nf.zapisz(n, tmp_path, f"f{przerwy}")[0])[1]
    assert dlugosci[False] < 2.6 and dlugosci[True] > 3.0


def test_pole_hasla_zaslonicte_od_pierwszej_klatki_w_ktorej_sie_pokazalo(tmp_path):
    """Hasło pojawia się między sprawdzeniami: żadna klatka nie wychodzi z odsłoniętym polem."""
    sc = Scena()
    haslo = (120.0, 70.0, 100.0, 20.0)
    zwykly = sc.obraz

    def obraz():
        ob, ramka = zwykly()
        if sc.pola:
            ImageDraw.Draw(ob).rectangle((40, 40, 240, 80), fill="blue")
        return ob, ramka

    n = nf.Nagranie(replace(sc.zrodlo(), obraz=obraz))
    sc.ruszaj(0.5)
    sc.pola = [haslo]
    sc.ruszaj(0.9)
    film, _ = nf.zapisz(n, tmp_path, "h")
    _, klatki = _film(film)
    srodki = [k.getpixel((70, 30)) for k in klatki]
    assert any(_czarny(x) for x in srodki)
    assert not any(b > 150 and r < 100 for r, _g, b in srodki)


def test_blad_szukania_hasel_zostawia_ostatnie_znane(tmp_path):
    sc = Scena()
    sc.pola = [(120.0, 70.0, 100.0, 20.0)]
    n = nf.Nagranie(sc.zrodlo())
    sc.ruszaj(0.3)
    object.__setattr__(n.zrodlo, "hasla", lambda: (_ for _ in ()).throw(RuntimeError("zajęty")))
    sc.ruszaj(0.9)
    _, klatki = _film(nf.zapisz(n, tmp_path, "b")[0])
    assert all(_czarny(k.getpixel((70, 30))) for k in klatki)


@pytest.mark.parametrize("ile", [1, 2, 3])
def test_haslo_zaslonicte_gdy_zegar_stoi(ile):
    """Zegar Windowsa bywa taki sam przez kilkanaście milisekund: klatka i kilka sprawdzeń mają wtedy jedną godzinę."""
    pola = [(120.0, 70.0, 100.0, 20.0)]
    n = SimpleNamespace(_zamek=threading.Lock(), _hasla=[nf._Hasla(5.0, 5.0, pola) for _ in range(ile)])
    klatka = SimpleNamespace(kiedy=5.0)
    assert set(nf.Nagranie._do_zasloniecia(n, klatka)) == set(pola)
    assert set(nf.Nagranie._do_zasloniecia(n, klatka)) == set(pola)  # następna klatka z tej samej chwili


def test_okno_ktore_zmienia_rozmiar_i_znika(tmp_path, monkeypatch):
    monkeypatch.setattr(nf, "BRAK_OKNA_S", 0.3)
    sc = Scena()
    n = nf.Nagranie(sc.zrodlo())
    sc.ruszaj(0.3)
    sc.ramka = (0.0, 0.0, 800.0, 200.0)
    sc.ruszaj(0.3)
    sc.blad = RuntimeError("okna już nie ma")
    n._watki[0].join(5)
    assert not n.trwa and "okna już nie ma" in n.uwaga
    film, kroki = nf.zapisz(n, tmp_path, "z")
    s, klatki = _film(film)
    assert (s.width, s.height) == (400, 300) == (kroki["szer"], kroki["wys"]) and klatki


def test_bez_kodera_systemu_mowi_co_zamiast(monkeypatch):
    monkeypatch.setattr(nf, "KODERY", (("nie_ma_takiego", {}),))
    nf._koder.cache_clear()
    with pytest.raises(BladPamieci, match="ekran_zrzut"):
        nf.Nagranie(Scena().zrodlo())


def test_w_gotowym_programie_sa_tylko_kodery_systemu():
    import inspect

    assert "libx264" not in inspect.getsource(nf)


# --- narzędzie -------------------------------------------------------------------------------------------------------
@pytest.fixture
def p(monkeypatch, tmp_path):
    sc = Scena()
    monkeypatch.setattr(no, "_system", lambda: (None, None))
    monkeypatch.setattr(ne, "_brakuje", lambda _z: False)
    okno = SimpleNamespace(tytul="Klienci", program="CRM", pid=1)
    monkeypatch.setattr(cel, "wybrane_okno", lambda *_: okno)
    monkeypatch.setattr(no, "_system", lambda: (None, SimpleNamespace(odswiez=lambda o: o)))
    monkeypatch.setattr(nf, "okna", lambda _w, _o: sc.zrodlo())
    monkeypatch.setattr(narzedzia.Praca, "katalog_wynikow", lambda _s: tmp_path)
    p = narzedzia.Praca(Gdzie("wlasciciel"), kto="slack:T:U")
    p.scena = sc
    return p


def test_start_i_stop_oddaja_film_a_kroki_zostaja_w_folderze(p, tmp_path):
    assert "Nagrywam okno próbne" in no._nagraj(p, {"akcja": "start", "okno": "Klienci"})
    with pytest.raises(BladPamieci, match="już trwa"):
        no._nagraj(p, {"akcja": "start", "okno": "Klienci"})
    cel.slad(p, "kliknięcie „Nowy”", (150, 100, 40, 20))
    p.scena.ruszaj(0.5)
    tekst, obraz = no._nagraj(p, {"akcja": "stop", "nazwa": "Jak dodać: klienta/2.mp4"})
    assert "Film gotowy: Jak dodać klienta 2.mp4" in tekst and obraz.startswith(b"\x89PNG")
    oddane = [f.name if hasattr(f, "name") else str(f) for f in p.pliki]
    assert any(x.endswith(".mp4") for x in oddane) and not any("kroki.json" in x for x in oddane)
    assert (tmp_path / "Jak dodać klienta 2.kroki.json").exists()
    with pytest.raises(BladPamieci, match="akcja=start"):
        no._nagraj(p, {"akcja": "stop"})


def test_porzucone_i_zapomniane_nagranie_nie_zostaje_na_dysku(p, tmp_path):
    no._nagraj(p, {"akcja": "start", "okno": "Klienci"})
    n = cel.stan(p).nagranie
    no._nagraj(p, {"akcja": "porzuc"})
    assert not n._katalog.exists() and not list(tmp_path.glob("*.mp4"))
    inna = narzedzia.Praca(Gdzie("wlasciciel"), kto="slack:T:U")
    no._nagraj(inna, {"akcja": "start", "okno": "Klienci"})
    n = cel.stan(inna).nagranie
    del inna  # zlecenie się skończyło, a Kamil nie zawołał stop
    gc.collect()
    assert not n.trwa and not n._katalog.exists()
