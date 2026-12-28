"""Narzędzia filmu i lektora tak, jak woła je model: argumenty, czekanie, poprawka, błędy z następnym krokiem."""

import threading
import time

import pytest

from openkamil import film, film_obraz, lektor, nagrania, narzedzia, narzedzia_filmu
from openkamil import film_napisy as fn
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_film import CEL, CZERWONY, NIEBIESKI, klip, ton, zdjecie


@pytest.fixture(autouse=True)
def maly_film(monkeypatch):
    monkeypatch.setattr(film_obraz, "FORMATY", {"poziom": CEL, "pion": (180, 320), "kwadrat": (180, 180)})
    try:
        film.koder()
    except narzedzia.BladPamieci:
        monkeypatch.setattr(film, "KODERY", (("mpeg4", {}),))


@pytest.fixture
def p(tmp_path):
    (tmp_path / "we").mkdir()
    token, praca = narzedzia.otworz(Gdzie("slack:T1:U1", "slack:T1", autor="U1"), wejscie=tmp_path / "we")
    yield praca
    narzedzia.zamknij(token)


def wolaj(p, narzedzie, /, **a):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": narzedzie, "argumenty": a})


def test_film_z_plikow_zlecenia_i_klatki_do_obejrzenia(p):
    zdjecie(p.wejscie, "sklep.jpg", CZERWONY)
    klip(p.wejscie, "wnętrze.mov", [NIEBIESKI])
    ton(p.wejscie, "głos.m4a", 1.0)
    ujecia = [
        {"plik": "sklep.jpg", "sekundy": 1, "tekst": "Otwarte"},
        {"plik": "wnętrze.mov"},
        {
            "tekst": "Do zobaczenia",
            "tlo": "#0B7A4B",
            "sekundy": 1.5,
            "lektor": "głos.m4a",
            "lektor_tekst": "Zapraszamy.",
        },
    ]
    wynik, blad = wolaj(p, "film_zloz", nazwa="Reklama", ujecia=ujecia, format="pion")
    assert not blad and isinstance(wynik, tuple) and wynik[2] == "image/jpeg", wynik
    assert "Gotowe: Reklama.mp4" in wynik[0] and "180×320" in wynik[0] and "napisy" in wynik[0]
    assert [f.name for f in p.pliki] == ["Reklama.mp4"]
    # Poprawka pod tą samą nazwą podmienia plik i nie dokłada drugiego.
    stary = p.pliki[0].read_bytes()
    wynik, blad = wolaj(p, "film_zloz", nazwa="Reklama", ujecia=ujecia[:1], format="pion")
    assert not blad and "Ujęcia: 1. 0:00-0:01 sklep.jpg." in wynik[0]
    assert len(p.pliki) == 1 and p.pliki[0].read_bytes() != stary


def test_podglad_nie_oddaje_pliku(p):
    zdjecie(p.wejscie, "a.png", CZERWONY, (100, 60))
    wynik, blad = wolaj(p, "film_zloz", nazwa="F", ujecia=[{"plik": "a.png"}], tylko_podglad=True)
    assert not blad and "Podgląd" in wynik[0] and "nieostre" in wynik[0]
    assert not p.pliki and not (p.katalog_wynikow() / "F.mp4").exists()


def test_dluga_praca_melduje_postep_i_da_sie_na_nia_czekac(p, monkeypatch):
    zdjecie(p.wejscie, "a.png", CZERWONY)
    puszczaj, prawdziwe = threading.Event(), film.zloz

    def wolno(plan, cel, tmp, postep):
        postep.krok("składam obraz", 0.5)
        puszczaj.wait(10)
        return prawdziwe(plan, cel, tmp, postep)

    monkeypatch.setattr(film, "zloz", wolno)
    monkeypatch.setattr(nagrania, "CZEKA_NARZEDZIE_S", 0.4)
    a = {"nazwa": "F", "ujecia": [{"plik": "a.png", "sekundy": 1}]}
    wynik, blad = wolaj(p, "film_zloz", **a)
    assert not blad and "składam obraz. Gotowe 50%" in wynik and "samą nazwą" in wynik and not p.pliki
    puszczaj.set()
    monkeypatch.setattr(nagrania, "CZEKA_NARZEDZIE_S", 30)
    wynik, blad = wolaj(p, "film_zloz", nazwa="F")
    assert not blad and "Gotowe: F.mp4" in wynik[0] and len(p.pliki) == 1


def test_skonczony_film_dawnego_zlecenia_nie_zostaje_w_pamieci(tmp_path):
    for i in range(2):
        (tmp_path / f"we{i}").mkdir()
        token, p = narzedzia.otworz(Gdzie("a", "z", autor="a"), wejscie=tmp_path / f"we{i}")
        zdjecie(p.wejscie, "a.png", CZERWONY)
        assert not wolaj(p, "film_zloz", nazwa="F", ujecia=[{"plik": "a.png", "sekundy": 1}])[1]
        assert list(narzedzia_filmu._prace) == [(str(p.katalog_wynikow()), "F.mp4")]
        narzedzia.zamknij(token)


def test_koniec_zlecenia_zatrzymuje_film(tmp_path, monkeypatch):
    (tmp_path / "we").mkdir()
    token, p = narzedzia.otworz(Gdzie("a", "z", autor="a"), wejscie=tmp_path / "we")
    zdjecie(p.wejscie, "a.png", CZERWONY)
    monkeypatch.setattr(nagrania, "CZEKA_NARZEDZIE_S", 0.3)
    wolaj(p, "film_zloz", nazwa="F", ujecia=[{"plik": "a.png", "sekundy": 1000}])
    w = narzedzia_filmu._prace[(str(p.katalog_wynikow()), "F.mp4")]
    narzedzia.zamknij(token)
    assert w.koniec.wait(10) and w.blad == "praca zatrzymana"
    assert film.KOLEJ.acquire(timeout=5)
    film.KOLEJ.release()
    time.sleep(0.05)
    assert not (p.katalog_wynikow() / "F.mp4").exists()
    assert (str(p.katalog_wynikow()), "F.mp4") not in narzedzia_filmu._prace


@pytest.mark.parametrize(
    ("a", "slowa"),
    [
        ({}, "podaj listę ujęć"),
        ({"ujecia": [{"sekundy": 3}]}, "podaj plik"),
        ({"ujecia": [{"plik": "nie ma.jpg"}]}, "nie ma.jpg"),
        ({"ujecia": [{"plik": "głos.m4a"}]}, "lektor albo muzyka"),
        ({"ujecia": [{"tekst": "A" * 500}]}, "Skróć"),
        ({"ujecia": [{"plik": "a.png", "sekundy": -1}]}, "liczba od"),
        ({"ujecia": [{"plik": "a.png", "od": 5, "do": 2}]}, "później"),
        ({"ujecia": [{"tekst": "A", "tlo": "zielonkawy"}]}, "#0B7A4B"),
        ({"ujecia": [{"plik": "a.png"}], "lektor": "a.png"}, "nie ma dźwięku"),
        ({"ujecia": [{"tekst": "A", "lektor": "głos.m4a"}], "lektor": "głos.m4a"}, "nie oba"),
        ({"ujecia": [{"plik": "a.png"}], "nazwa": "../x/y"}, None),
    ],
)
def test_bledy_mowia_co_dalej(p, a, slowa):
    zdjecie(p.wejscie, "a.png", CZERWONY)
    ton(p.wejscie, "głos.m4a", 0.5)
    wynik, blad = wolaj(p, "film_zloz", **{"nazwa": "F", **a})
    if slowa is None:
        assert blad or p.katalog_wynikow() == p.pliki[0].parent
    else:
        assert blad and slowa in wynik, wynik


def test_strony_pdf_jako_ujecia(p):
    from openkamil import pliki as pl

    pl.pdf_dokument(p.wejscie / "Oferta.pdf", "Oferta", "Pierwsza strona\n\n" + "Zdanie w dokumencie. " * 900)
    a = {"nazwa": "F", "tylko_podglad": True}
    wynik, blad = wolaj(p, "film_zloz", ujecia=[{"plik": "Oferta.pdf", "strony": [2, 1], "sekundy": 1}], **a)
    assert not blad and "1. 0:00-0:01 Oferta.pdf, 2; 2. 0:01-0:02 Oferta.pdf, 1" in wynik[0]
    wynik, blad = wolaj(p, "film_zloz", ujecia=[{"plik": "Oferta.pdf", "strony": [99]}], **a)
    assert blad and "nie ma strony 99" in wynik


def test_limit_pliku_jest_z_miejsca_rozmowy(p):
    assert narzedzia_filmu._limit(p) == 1024**3
    for kanal, mb in (("telegram", 50), ("discord", 25), ("teams", 50), ("slack", 1024)):
        p.miejsce = Miejsce(kanal, "T", "C", "1")
        assert narzedzia_filmu._limit(p) == mb * 1024**2, kanal
    p.miejsce = None


# --- lektor --------------------------------------------------------------------------------------------------------------
LISTA = (
    lektor.Glos("Albert", "en", "US"),
    lektor.Glos("Samantha (Angielski (USA))", "en", "US"),
    lektor.Glos("Ava (Premium)", "en", "US", 2),
    lektor.Glos("Zosia", "pl", "PL"),
)


@pytest.fixture
def system(monkeypatch):
    """Głos systemu bez systemu: każde zdanie to ton długości zależnej od tekstu, z ciszą po bokach."""
    import wave

    import numpy as np

    czytane = []

    def nagraj(zdania, g, tempo, k, stop):
        pliki = []
        for i, z in enumerate(zdania):
            czytane.append((g.krotka, tempo, z))
            t = np.arange(round(22050 * len(z) * 0.03 / tempo)) / 22050
            x = np.concatenate([np.zeros(8000), np.sin(2 * np.pi * 220 * t) * 0.1, np.zeros(8000)])
            with wave.open(str(k / f"{i}.wav"), "wb") as w:
                w.setparams((1, 2, 22050, 0, "NONE", ""))
                w.writeframes((x * 32767).astype("<i2").tobytes())
            pliki.append(k / f"{i}.wav")
        return pliki

    monkeypatch.setattr(lektor.sys, "platform", "darwin")
    monkeypatch.setattr(lektor, "_lista", lambda: LISTA)
    monkeypatch.setattr(lektor, "odswiez", lambda: None)
    monkeypatch.setattr(lektor, "_nagraj_zdania", nagraj)
    return czytane


def test_lektor_do_pliku_ma_w_srodku_czasy_zdan(p, system):
    wynik, blad = wolaj(
        p, "lektor_nagraj", nazwa="Powitanie", tekst="Dzień dobry wszystkim.\n\nZapraszamy na **targi** [[rate 9]]."
    )
    assert not blad and "czyta Zosia po polsku" in wynik, wynik
    n = fn.z_nagrania(p.pliki[0])
    assert [x.tekst for x in n][0] == "Dzień dobry wszystkim." and n[1].od - n[0].do == pytest.approx(0.65, abs=0.1)
    assert "*" not in system[1][2] and "[[" not in system[1][2]
    assert f"\n0.00-{n[0].do:.2f} Dzień dobry wszystkim.\n{n[1].od:.2f}-" in wynik  # do zgrania sceny z głosem


def test_lektor_wybiera_jezyk_glos_i_tempo(p, system):
    wolaj(p, "lektor_nagraj", nazwa="A", tekst="Welcome to our store, we open at nine.")
    wolaj(p, "lektor_nagraj", nazwa="B", tekst="Welcome to our store.", glos="samantha", tempo=1.2)
    assert [x[:2] for x in system] == [("Ava", 1.0), ("Samantha", 1.2)]
    wynik, blad = wolaj(p, "lektor_nagraj", nazwa="C", tekst="Dzień dobry.", glos="Krystyna")
    assert blad and "Po polsku czytają: Zosia" in wynik


def test_bez_glosu_wiadomo_jak_go_dodac(p, system, monkeypatch):
    monkeypatch.setattr(lektor, "_lista", lambda: LISTA[:2])
    wynik, blad = wolaj(p, "lektor_nagraj", nazwa="A", tekst="Dzień dobry, zapraszamy na święta.")
    assert blad and "Zarządzaj głosami" in wynik
    monkeypatch.setattr(lektor.sys, "platform", "win32")
    assert "Dodaj głosy" in wolaj(p, "lektor_nagraj", nazwa="A", tekst="Dzień dobry, zapraszamy na święta.")[0]
    monkeypatch.setattr(lektor.sys, "platform", "linux")
    assert "Co dalej" in wolaj(p, "lektor_nagraj", nazwa="A", tekst="Dzień dobry.")[0]


def test_film_czyta_tekst_sam_i_robi_napisy(p, system):
    zdjecie(p.wejscie, "a.png", CZERWONY)
    ujecia = [
        {"plik": "a.png", "lektor_tekst": "Pierwsze zdanie lektora."},
        {"tekst": "Koniec", "lektor_tekst": "Bye."},
    ]
    wynik, blad = wolaj(p, "film_zloz", nazwa="F", ujecia=ujecia)
    assert not blad and "Ma: lektor, napisy" in wynik[0], wynik
    assert {g for g, *_ in system} == {"Zosia"}  # jeden lektor na cały film


def test_polecenia_windowsa_sa_calym_skryptem(monkeypatch, tmp_path):
    """Tekst człowieka idzie do Windowsa przez plik, nigdy w poleceniu."""
    import base64
    import json

    polecenia = []
    monkeypatch.setattr(lektor.sys, "platform", "win32")
    monkeypatch.setattr(lektor, "_program", lambda argv, limit: polecenia.append(argv) or b"")
    zle = 'Zażółć "; Remove-Item C:\\ -Recurse #'
    lektor._nagraj_zdania([zle, "Dwa."], lektor.Glos("Microsoft Paulina Desktop", "pl", "PL"), 1.0, tmp_path, bool)
    skrypt = base64.b64decode(polecenia[0][-1]).decode("utf-16-le")
    assert "Remove-Item" not in skrypt and "{{" not in skrypt and "zlecenie.txt" in skrypt
    dane = json.loads(base64.b64decode((tmp_path / "zlecenie.txt").read_text()))
    assert dane["zdania"][0] == zle and dane["tempo"] == 0
