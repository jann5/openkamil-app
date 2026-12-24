"""Przesunięcie własnego zadania („o godzinę później”, „na 10”): godzinę liczy model, program nie wymaga jej w słowach,
gdy osoba żadnej nie podała, a podaną w dowolnym zapisie przyjmuje. Bez list czasowników i zwrotów."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil import rutyny
from openkamil.rutyny.pora import termin
from tests.test_kilka_terminow import kiedy_wszystkie
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401
from tests.test_termin_od_modelu import ustaw, zmien

P = "przypomnij mi 2.01 o 17 o kwiatach"
RAPORT = "w dni robocze o 8:30 przypomnij mi o raporcie"


def zaloz(slowa: str = RAPORT) -> None:
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="raport", nazwa="raport")
    assert not blad, wynik


def pora() -> str:
    [r] = rutyny.lista()
    return r["kiedy"]


@pytest.mark.parametrize(
    ("druga", "nowy", "chwila"),
    [
        ("przesun o godzine pozniej", "2027-01-02 18:00", "02.01 18:00"),
        ("przesuń to o godzinę", "2027-01-02 18:00", "02.01 18:00"),
        ("move it one hour later", "2027-01-02 18:00", "02.01 18:00"),
        ("make it an hour earlier", "2027-01-02 16:00", "02.01 16:00"),
        ("pół godziny później", "2027-01-02 17:30", "02.01 17:30"),
        ("move it back 30 minutes", "2027-01-02 17:30", "02.01 17:30"),
        ("push it 15 minutes", "2027-01-02 17:15", "02.01 17:15"),
        ("przesuń o dwie godziny wcześniej", "2027-01-02 15:00", "02.01 15:00"),
        ("przesuń o dwa dni", "2027-01-04 17:00", "04.01 17:00"),
        ("push it by two days", "2027-01-04 17:00", "04.01 17:00"),
        ("dzień wcześniej", "2027-01-01 17:00", "01.01 17:00"),
        ("jednak wieczorem", "2027-01-02 19:00", "02.01 19:00"),
        ("o siedem godzin później", "2027-01-03 00:00", "03.01 00:00"),
    ],
)
def test_przypomnienie_o_czas(zegar, druga, nowy, chwila):  # noqa: F811
    assert not ustaw(praca(P), "2027-01-02 17:00")[1]
    wynik, blad = zmien(praca((druga, P)), kiedy=nowy, prosba=druga)
    assert not blad and kiedy_wszystkie() == [chwila], wynik


def test_zgoda_na_propozycje_po_prosbie_o_przesuniecie(zegar):  # noqa: F811
    assert not ustaw(praca(P), "2027-01-02 17:00")[1]
    wynik, blad = zmien(praca(("tak", "przesuń to o godzinę", P)), kiedy="2027-01-02 18:00", prosba="tak")
    assert not blad and kiedy_wszystkie() == ["02.01 18:00"], wynik


@pytest.mark.parametrize(
    "slowa",
    [("przesuń na o 15", P), ("tak", "przesuń to na 15", P)],
)
def test_podana_godzina_dalej_zatrzymuje_pomylke(zegar, slowa):  # noqa: F811
    assert not ustaw(praca(P), "2027-01-02 17:00")[1]
    wynik, blad = zmien(praca(slowa), kiedy="2027-01-02 18:00", prosba=slowa[0])
    assert kiedy_wszystkie() == ["02.01 17:00"], wynik


def test_sama_zmiana_tresci_nie_rusza_terminu(zegar):  # noqa: F811
    assert not ustaw(praca(P), "2027-01-02 17:00")[1]
    druga = "dopisz, że też o nawozie"
    wynik, blad = zmien(praca((druga, P)), kiedy="2027-01-02 18:00", prosba=druga, tresc="kwiaty i nawóz")
    assert kiedy_wszystkie() == ["02.01 17:00"], wynik


@pytest.mark.parametrize(
    ("druga", "nowy", "oczekiwane"),
    [
        ("przesun to na 10", "w dni robocze o 10:00", "o 10:00"),
        ("przesuń na 9", "o 9:00", "o 9:00"),
        ("move it to 10", "w dni robocze o 10:00", "o 10:00"),
        ("raport godzinę później", "w dni robocze o 9:30", "o 9:30"),
    ],
)
def test_stale_zadanie_przyjmuje_godzine(zegar, druga, nowy, oczekiwane):  # noqa: F811
    zaloz()
    wynik, blad = zmien(praca((druga, RAPORT)), kiedy=nowy, prosba=druga)
    assert not blad and oczekiwane in pora() and "Zmienione" in wynik, wynik


def test_po_wczesniejszej_zmianie_nowa_godzina_wygrywa(zegar):  # noqa: F811
    zaloz()
    assert not zmien(praca(("zmień na 8:45", RAPORT)), kiedy="o 8:45")[1]
    wynik, blad = zmien(praca(("przesuń na 9", "zmień na 8:45", RAPORT)), kiedy="o 9:00")
    assert not blad and "o 9:00" in pora(), wynik


@pytest.mark.parametrize("nowy", ["o 11:00", "o 8:30"])
def test_bez_zmiany_nie_mowi_zmienione(zegar, nowy):  # noqa: F811
    zaloz()
    wynik, _ = zmien(praca(("przesun to na 10", RAPORT)), kiedy=nowy, prosba="przesun to na 10")
    assert "o 8:30" in pora() and "Zmienione" not in wynik, wynik


def test_stale_zadanie_przez_polnoc_przenosi_dzien(zegar):  # noqa: F811
    zaloz("w poniedziałki o 23:30 przypomnij mi o kopii")
    druga = "godzinę później"
    wynik, blad = zmien(praca((druga, "w poniedziałki o 23:30")), kiedy="we wtorki o 0:30", prosba=druga)
    assert not blad and "wtor" in pora() and "0:30" in pora(), wynik


def test_czekanie_o_dzien_dluzej(zegar):  # noqa: F811
    pierwsza = "daj Oli w ciągu 2 dni odpisać"
    wynik, blad = wywolaj(praca(pierwsza, rozmowa="C1"), "czekaj_na_odpowiedz", zadanie="policz")
    assert not blad and kiedy_wszystkie() == ["18.12 09:00"], wynik
    druga = "daj jej jeszcze jeden dzień"
    wynik, blad = wywolaj(
        praca((druga, pierwsza), rozmowa="C1"), "czekaj_na_odpowiedz", zadanie="policz", kiedy="2026-12-19 09:00"
    )
    assert not blad and kiedy_wszystkie() == ["19.12 09:00"], wynik


@pytest.mark.parametrize(
    "slowa",
    [
        "2026-12-23 o 12:30",
        "2026-12-23 12:30",
        "2026-12-23, 12:30",
        "2026-12-23T12:30",
        "2026-12-23 o godz. 12:30",
        "23.12 12:30",
        "o 12:30 2026-12-23",
        "2026-12-23 at 12:30",
        "2026-12-23 12:30 pm",
        "by 2026-12-23 12:30",
        "at 12:30 pm, 23.12.2026",
        "23.12.2026 at 12:30",
        "23.12 at 12:30",
    ],
)
def test_data_i_godzina_nie_gina(slowa):
    teraz = datetime(2026, 12, 16, 8, 0, tzinfo=ZoneInfo("Europe/Warsaw"))
    p = termin(slowa, teraz, "Europe/Warsaw")
    assert p is not None and (p.data, p.godzina, p.minuta) == ("2026-12-23", 12, 30)
