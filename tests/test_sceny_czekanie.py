"""film_kadry i film_scena tak, jak woła je model: czekanie na pracę w tle, dopisek osoby w trakcie i gotowy wynik.

Samo rysowanie jest podstawione, więc te testy działają też tam, gdzie nie ma programu rysującego sceny."""

import threading
import time

import pytest
from PIL import Image

from openkamil import config, nagrania, narzedzia, narzedzia_filmu, sterowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.projekty import narzedzia_projektow
from openkamil.sceny import fakty, nagranie
from openkamil.sterowanie import Sterowanie

STRONA = "filmy/a/index.html"
KADRY = ("film_kadry", {"strona": STRONA, "sekundy": 2, "chwile": [1]}, "Kadr z 1.00 s")
SCENA = ("film_scena", {"nazwa": "Reklama", "strona": STRONA, "sekundy": 2}, "Gotowe: Reklama.mp4")
oba = pytest.mark.parametrize(("narzedzie", "a", "gotowe"), [KADRY, SCENA], ids=["film_kadry", "film_scena"])


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def st():
    return Sterowanie(1)


@pytest.fixture
def p(tmp_path, st):
    (tmp_path / "we").mkdir()
    gdzie = Gdzie("slack:T1:U1", "slack:T1", autor="U1")
    token, praca = narzedzia.otworz(gdzie, wejscie=tmp_path / "we", bramka=st, dopiski=st.odbierz)
    strona = narzedzia_projektow._folder(praca) / STRONA  # noqa: SLF001
    strona.parent.mkdir(parents=True, exist_ok=True)
    strona.write_text("<p>Scena</p>", encoding="utf-8")
    yield praca
    narzedzia.zamknij(token)


@pytest.fixture
def rysowanie(monkeypatch):
    """Podstawione rysowanie: `rusza` mówi, że praca trwa, a kończy się ona dopiero po `puszczaj`."""

    class Rysowanie:
        rusza, puszczaj, ile = threading.Event(), threading.Event(), 0

    r = Rysowanie()

    def licz(postep):
        r.ile += 1
        postep.krok("rysuję film", 0.5)
        r.rusza.set()
        assert r.puszczaj.wait(20)

    def kadry(s, numery, postep, skala=1.0):
        licz(postep)
        return nagranie.Kadry([(n / s.fps, Image.new("RGB", (64, 36), "#2f6f9f")) for n in numery], [], [], 0.01)

    def nagraj(s, odcisk, cel, tmp, postep):
        licz(postep)
        cel.write_bytes(b"film")
        return nagranie.Nagrane(s.sekundy, b"arkusz", "klatki co 1 s", fakty.Fakty(), [], 0, 1.0, None)

    monkeypatch.setattr(nagranie, "kadry", kadry)
    monkeypatch.setattr(nagranie, "nagraj", nagraj)
    monkeypatch.setattr(narzedzia_filmu, "drogi_glosu", lambda p: "")  # pyta system o głosy
    yield r
    r.puszczaj.set()
    for w in list(narzedzia_filmu._prace.values()):  # noqa: SLF001
        assert w.koniec.wait(10)


def wolaj(p, narzedzie, a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": narzedzie, "argumenty": a})


@oba
def test_gotowy_wynik_wraca_z_obrazem(p, rysowanie, narzedzie, a, gotowe):
    rysowanie.puszczaj.set()
    wynik, blad = wolaj(p, narzedzie, a)
    assert not blad and isinstance(wynik, tuple) and gotowe in wynik[0] and wynik[2] == "image/jpeg", wynik
    assert [f.name for f in p.pliki] == (["Reklama.mp4"] if narzedzie == "film_scena" else [])


@oba
def test_dluga_praca_mowi_jak_poczekac_dalej(p, rysowanie, monkeypatch, narzedzie, a, gotowe):
    monkeypatch.setattr(nagrania, "CZEKA_NARZEDZIE_S", 0.3)
    wynik, blad = wolaj(p, narzedzie, a)
    assert not blad and f"wywołaj {narzedzie}" in wynik and not p.pliki, wynik


@oba
def test_dopisek_osoby_przerywa_czekanie_a_praca_liczy_sie_dalej(p, st, rysowanie, monkeypatch, narzedzie, a, gotowe):
    def dopisz():
        assert rysowanie.rusza.wait(10)
        assert st.dopisz("Tło ma być zielone")

    osoba = threading.Thread(target=dopisz)
    osoba.start()
    od = time.monotonic()
    wynik, blad = wolaj(p, narzedzie, a)
    osoba.join()
    assert time.monotonic() - od < 10  # bez dopisku czekałoby CZEKA_NARZEDZIE_S
    assert not blad and "rysuję film. Gotowe 50%" in wynik and f"wywołaj {narzedzie}" in wynik, wynik
    assert "Tło ma być zielone" in narzedzia.dopiski_do_modelu(p)  # serwer narzędzi dokłada to do tego wyniku
    assert not p.pliki
    # Drugie wywołanie, tak jak mówi wynik: ta sama praca, a ten sam dopisek już go nie przerywa.
    monkeypatch.setattr(sterowanie, "OKNO_SERII_S", 0)  # model przeczytał dopisek i dopiero potem woła dalej
    dalej = {"nazwa": a["nazwa"]} if narzedzie == "film_scena" else a
    threading.Timer(1.5, rysowanie.puszczaj.set).start()
    wynik, blad = wolaj(p, narzedzie, dalej)
    assert not blad and isinstance(wynik, tuple) and gotowe in wynik[0], wynik
    assert rysowanie.ile == 1
