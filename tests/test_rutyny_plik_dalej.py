"""Stałe zadanie, które prowadzi jeden plik („co piątek dopisz wiersz”), zaczyna od pliku z poprzedniego razu."""

from __future__ import annotations

from datetime import timedelta

import pytest

from openkamil import (
    narzedzia,
    pliki_oddane,
    pliki_rozmowy,
    pliki_usuniete,
    pliki_zachowane,
    pliki_zlecen,
    przechowywanie,
    rutyny,
    rutyny_api,
    zespol,
)
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.pamiec import Gdzie
from openkamil.rutyny import narzedzia_rutyn, pliki_zadania, przebieg
from openkamil.rutyny_api import RutynaApi
from tests.test_rutyny import KANAL_C, swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import RANO, dzien, kamil  # noqa: F401

NAZWA = "zestawienie.csv"


@pytest.fixture
def prowadzi(kamil):  # noqa: F811
    """Kamil dopisuje wiersz do pliku, który dostał od poprzedniego uruchomienia."""
    kamil.zastane = []

    def praca(p, _):
        dawne = {f.name: f.read_text() for f in p.dawne.iterdir()} if p.dawne else {}
        kamil.zastane.append(dawne)
        plik = p.katalog_wynikow() / NAZWA
        plik.write_text("".join(dawne.values()) + f"wiersz {len(kamil.zastane)}\n")
        p.pliki.append(plik)
        p.wybor.wskaz(plik, "zestawienie")
        return "Dopisane."

    kamil.praca = praca
    kamil.gra(praca)
    return kamil


def ostatni_klucz(id_: int) -> str:
    return pliki_zlecen.klucz(przebieg.ostatnie_pliki(id_)[0])


def test_plik_rosnie_z_kazdym_uruchomieniem(prowadzi):
    zaloz()
    for n in range(3):
        dzien(prowadzi, n)
    assert prowadzi.zastane == [{}, {NAZWA: "wiersz 1\n"}, {NAZWA: "wiersz 1\nwiersz 2\n"}]
    assert "Twoje pliki z" not in prowadzi.polecenia[0]
    assert (
        "Twoje pliki z" in prowadzi.polecenia[1]
        and NAZWA in prowadzi.polecenia[1]
        and "od Kamil" in prowadzi.polecenia[1]
    )


def test_praca_na_pliku_nie_zmienia_tego_ktory_osoba_juz_dostala(prowadzi):
    id_ = zaloz()
    dzien(prowadzi)
    wydany = przebieg.ostatnie_pliki(id_)[0]

    def psuje(p, _):
        (p.dawne / NAZWA).write_text("zepsute")
        return "Bez zmian."

    prowadzi.gra(psuje)
    dzien(prowadzi, 1)
    assert wydany.read_text() == "wiersz 1\n"
    prowadzi.gra(prowadzi.praca)  # raport bez pliku i cichy dzień nie gubią pliku
    dzien(prowadzi, 2)
    assert prowadzi.zastane[-1] == {NAZWA: "wiersz 1\n"}


def test_wlasny_plik_zadania_o_tej_samej_nazwie_nie_zaslania_nowszego(prowadzi):
    id_ = zaloz()
    pliki_zadania.dodaj(id_, NAZWA, b"wzor\n")
    dzien(prowadzi)
    wejscie, _nota_plikow = pliki_zadania.do_uruchomienia(id_, None)
    p = narzedzia.otworz(Gdzie("U_ANIA", "slack:T1"), kto="slack:T1:U_ANIA", wejscie=wejscie, rutyna=id_)[1]
    pliki_oddane.dolacz(p)
    (nowszy,) = p.dawne.iterdir()
    assert nowszy.read_text() == "wiersz 1\n" and (wejscie / NAZWA).read_text() == "wzor\n"
    assert p.dawne_nazwy == {nowszy.name: NAZWA}  # poprawiony wróci do osoby pod swoją nazwą
    spis = "\n".join(pliki_rozmowy.linie(wejscie, p.dawne))
    assert f"Pliki dane do tego zadania: {NAZWA}" in spis and f"{nowszy.name} (w rozmowie: {NAZWA}" in spis


def test_porzadki_nie_ruszaja_pliku_dopoki_zadanie_na_nim_pracuje(prowadzi):
    id_ = zaloz()
    dzien(prowadzi)
    stary = przebieg.ostatnie_pliki(id_)[0]
    za_rok = RANO + timedelta(days=3650)
    przechowywanie.porzadki(za_rok, przenies=lambda _m: True)
    assert stary.is_file()
    (opis,) = pliki_zachowane.terminy([{"klucz": pliki_zlecen.klucz(stary)}])
    assert opis["zniknie"] is None and opis["zachowany"] is False  # „Pliki” nie straszą, że zniknie
    dzien(prowadzi, 1)
    przechowywanie.porzadki(za_rok, przenies=lambda _m: True)
    assert not stary.exists() and przebieg.ostatnie_pliki(id_)[0].is_file()
    rutyny.usun(id_)
    przechowywanie.porzadki(za_rok, przenies=lambda _m: True)
    assert not any((ustawienia().katalog_danych / "pliki").iterdir())


def test_usuniety_plik_nie_wraca_a_kamil_wie_czego_nie_ma(prowadzi):
    id_ = zaloz()
    dzien(prowadzi)
    klucz = ostatni_klucz(id_)
    pliki_usuniete.usun(klucz)
    dzien(prowadzi, 1)
    assert prowadzi.zastane[-1] == {}
    assert "już nie ma na tym komputerze: zestawienie.csv" in prowadzi.polecenia[1]


def test_kanal_nie_dostaje_pliku_ktory_poszedl_tylko_do_osoby(prowadzi):
    id_ = zaloz(KANAL_C)
    przebieg.zapisz(id_, wynik="Prywatnie", wpis=False, pliki=[_plik("tajne.csv")])
    przebieg.zapisz(id_, wynik="Na kanale", wpis=True)  # późniejszy wpis bez pliku nie odsłania tamtego
    assert przebieg.ostatnie_pliki(id_) == [] and "tajne" not in _nota(id_)
    przebieg.zapisz(id_, wynik="Na kanale", wpis=True, pliki=[_plik("jawne.csv")])
    assert [p.name for p in przebieg.ostatnie_pliki(id_)] == ["jawne.csv"] and "jawne.csv" in _nota(id_)


def test_wynik_ktory_czekal_na_lacze_odslania_swoj_plik_dopiero_na_kanale(prowadzi):
    id_ = zaloz(KANAL_C)
    przebieg.zapisz(id_, wynik="Gotowe", wpis=False, pliki=[_plik("a.csv")])
    przebieg.doszlo(id_, True)
    assert [p.name for p in przebieg.ostatnie_pliki(id_)] == ["a.csv"]


def test_plik_spoza_zlecen_i_uszkodzony_zapis_nie_psuja_zadania(prowadzi, tmp_path):
    id_ = zaloz()
    (tmp_path / "obcy.csv").write_text("x")
    przebieg.zapisz(id_, wynik="Gotowe", pliki=[tmp_path / "obcy.csv"])
    assert przebieg.ostatnie_pliki(id_) == []
    przebieg._plik(id_).write_text("{zepsute")
    assert przebieg.klucze_plikow() == set() and pliki_zachowane.foldery() == set()
    dzien(prowadzi)
    assert prowadzi.zastane == [{}]


def test_na_liscie_widac_na_czym_zadanie_pracuje_dalej(prowadzi):
    id_ = zaloz()
    widok = lambda: next(w for w in rutyny.lista() if w["id"] == id_)  # noqa: E731
    assert widok()["ostatnie_pliki"] == [] and NAZWA not in narzedzia_rutyn._linia(widok())
    dzien(prowadzi)
    klucz = ostatni_klucz(id_)
    api = RutynaApi(**widok())
    assert [(p.nazwa, p.klucz) for p in api.ostatnie_pliki] == [(NAZWA, klucz)]
    assert f"pracuje dalej na pliku z poprzedniego razu: {NAZWA}" in narzedzia_rutyn._linia(widok())
    pliki_usuniete.usun(klucz)
    assert widok()["ostatnie_pliki"] == []


def test_lista_zadan_kanalu_nie_zdradza_pliku_ktory_poszedl_tylko_do_osoby(prowadzi):
    id_ = zaloz(KANAL_C)
    przebieg.zapisz(id_, wynik="Gotowe", pliki=[_plik("tajne.csv")])
    przebieg.doszlo(id_, False)
    assert next(w for w in rutyny.lista() if w["id"] == id_)["ostatnie_pliki"] == []


def test_okno_wlasciciela_nie_pokazuje_plikow_z_zadania_innej_osoby(prowadzi, monkeypatch):
    id_ = zaloz()
    dzien(prowadzi)
    assert [r.ostatnie_pliki for r in rutyny_api.lista() if r.id == id_] == [[]]
    assert rutyny_api._jedna(id_).ostatnie_pliki == []
    assert next(w for w in rutyny.lista("slack:T1:U_ANIA") if w["id"] == id_)["ostatnie_pliki"]  # ona swoje widzi
    monkeypatch.setattr(zespol.Zespol, "wlasciciel", lambda *_: "U_ANIA")
    assert [p.nazwa for p in rutyny_api._jedna(id_).ostatnie_pliki] == [NAZWA]


@pytest.fixture
def doszly(kamil, monkeypatch):  # noqa: F811
    """Nazwy plików, które stałe zadanie wysłało do rozmowy, po kolei z każdego uruchomienia."""
    wyslane: list[list[str]] = []
    monkeypatch.setattr(
        kamil.kanal, "wyslij_pliki", lambda m, pliki, *a, **k: wyslane.append([f.name for f in pliki]), raising=False
    )
    return wyslane


def _raport(wskazuje: bool):
    def praca(p, prompt):
        if "Powstały pliki, których jeszcze nie ma w odpowiedzi" in prompt:
            _, blad = narzedzia.wywolaj(p, "plik_wyslij", {"pliki": ["raport.csv"] if wskazuje else [], "powod": "x"})
            assert not blad
            return "<bez_zmian/>"
        for nazwa in ("raport.csv", "surowe.json"):
            f = p.katalog_wynikow() / nazwa
            f.write_text(f"te same dane w {nazwa}")
            narzedzia._oddaj(p, f)
        return "Raport gotowy."

    return praca


def test_plik_ktory_jest_wynikiem_zadania_przychodzi_za_kazdym_razem(kamil, doszly):  # noqa: F811
    zaloz()
    kamil.gra(_raport(True))
    for n in range(3):
        dzien(kamil, n)
    assert doszly == [["raport.csv"]] * 3  # także bez zmian: każde uruchomienie oddaje swój wynik
    assert kamil.kanal.w_rozmowie("D1") == ["Raport gotowy."] * 3


def test_roboczy_plik_zadania_nie_przychodzi_a_nastepne_uruchomienie_go_ma(kamil, doszly):  # noqa: F811
    id_ = zaloz()
    kamil.gra(_raport(False))
    dzien(kamil)
    assert doszly == [] and kamil.kanal.w_rozmowie("D1") == ["Raport gotowy."]
    assert sorted(f.name for f in przebieg.ostatnie_pliki(id_)) == ["raport.csv", "surowe.json"]
    zastane = []
    kamil.gra(lambda p, _: zastane.extend(sorted(f.name for f in p.dawne.iterdir())) or "Ok.")
    dzien(kamil, 1)
    assert zastane == ["raport.csv", "surowe.json"]


def _plik(nazwa: str):
    k = ustawienia().katalog_danych / "pliki" / nazwa.split(".")[0]
    k.mkdir(parents=True)
    (k / nazwa).write_text("x")
    return k / nazwa


def _nota(id_: int) -> str:
    with sesja() as s:
        return przebieg.nota(s.get(Rutyna, id_), RANO, zgoda=False)
