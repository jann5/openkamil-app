"""Zakres dni w treści zadania nie nadpisuje rytmu; dwa rytmy bez wskazówki w zdaniu to pytanie do modelu."""

# ruff: noqa: F811
import pytest

from openkamil import rutyny
from openkamil.rutyny import dwa_rytmy
from openkamil.rutyny.pora import Pora, rozpoznaj
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401


def _zaloz(slowa, **argumenty) -> tuple[str, bool]:
    return wywolaj(praca(slowa), "rutyna_zaloz", **{"nazwa": "zadanie", "tresc": slowa, **argumenty})


def _zmien(slowa, **argumenty) -> tuple[str, bool]:
    return wywolaj(praca(slowa), "rutyna_zmien", **{"akcja": "zmien", "numer": 1, **argumenty})


def _zapisana() -> Pora:
    return Pora.z_json(rutyna(1).pora)


@pytest.mark.parametrize(
    ("slowa", "opis"),
    [
        ("w każdy piątek o 15 podsumuj zamówienia od poniedziałku do piątku", "w piątki o 15:00"),
        ("every Friday at 3pm summarize orders from Monday to Friday", "w piątki o 15:00"),
        ("pierwszego dnia miesiąca o 9 wyślij mi grafik od poniedziałku do piątku", "1. dnia każdego miesiąca o 9:00"),
        (
            "on the first day of every month at 9 send me the schedule from Monday to Friday",
            "1. dnia każdego miesiąca o 9:00",
        ),
        ("co poniedziałek o 8 zrób listę spotkań od poniedziałku do piątku", "w poniedziałki o 8:00"),
        ("w każdy piątek o 15 podsumuj pracę w dni robocze", "w piątki o 15:00"),
        ("podsumuj zamówienia od poniedziałku do piątku w każdy piątek o 15", "w piątki o 15:00"),
        ("w piątki o 15 wyślij plan na każdy dzień", "w piątki o 15:00"),
    ],
)
def test_rytm_z_budowy_zdania(zegar, slowa, opis):
    wynik, blad = _zaloz(slowa)
    assert not blad, wynik
    assert _zapisana().opis() == opis


@pytest.mark.parametrize(
    ("slowa", "opis"),
    [
        ("od poniedziałku do piątku o 9 przypominaj mi o wodzie", "w dni robocze o 9:00"),
        (
            "w dni robocze i w soboty o 9 przypomnij mi",
            "w poniedziałki, wtorki, środy, czwartki, piątki i soboty o 9:00",
        ),
        ("codziennie w dni robocze o 9 raport", "w dni robocze o 9:00"),
        ("codziennie o 9 sprawdzaj sklep, ale tylko w dni robocze", "w dni robocze o 9:00"),
        ("on weekdays at 9 remind me about the Friday demo", "w dni robocze o 9:00"),
        ("every weekday at 8 send me Friday's plan", "w dni robocze o 8:00"),
        ("zamiast w dni robocze rób to w każdy piątek o 10", "w piątki o 10:00"),
        ("co tydzień w piątek o 9 raport", "w piątki o 9:00"),
        ("codziennie o 9 przypominaj tylko 3 dni przed końcem miesiąca", "3 dni przed końcem każdego miesiąca o 9:00"),
        ("w dni robocze raport za soboty o 9", "w dni robocze o 9:00"),
        ("w piątki o 9 przypomnij mi, że w soboty jest zamknięte", "w piątki o 9:00"),
        ("przypominaj mi w poniedziałki o siłowni i w czwartki o basenie o 18", "w poniedziałki i czwartki o 18:00"),
    ],
)
def test_jeden_rytm_bez_dodatkowego_kroku(zegar, slowa, opis):
    wynik, blad = _zaloz(slowa)
    assert not blad, wynik
    assert _zapisana().opis() == opis


@pytest.mark.parametrize(
    "slowa",
    [
        "codziennie o 9 sprawdzaj, czy sklep działa od poniedziałku do piątku",
        "every day at 9 check whether the shop works Monday to Friday",
    ],
)
def test_nierozstrzygalne_wraca_z_dwoma_odczytami(zegar, slowa):
    wynik, blad = _zaloz(slowa)
    assert blad and "codziennie o 9:00" in wynik and "w dni robocze o 9:00" in wynik and "kiedy" in wynik, wynik
    assert not rutyny.lista()
    wynik, blad = _zaloz(slowa, kiedy="codziennie o 9")
    assert not blad, wynik
    assert _zapisana().opis() == "codziennie o 9:00"


def test_model_wskazuje_drugi_odczyt_a_obca_pora_nie_przechodzi(zegar):
    slowa = "codziennie o 9 sprawdzaj, czy sklep działa od poniedziałku do piątku"
    assert _zaloz(slowa, kiedy="w soboty o 9")[1]
    assert not rutyny.lista()
    wynik, blad = _zaloz(slowa, kiedy="w dni robocze o 9:00")
    assert not blad, wynik
    assert _zapisana().opis() == "w dni robocze o 9:00"


def test_odpowiedz_na_pytanie_o_rytm_nie_gubi_godziny(zegar):
    wczesniej = "codziennie o 15 sprawdzaj, czy sklep działa od poniedziałku do piątku"
    wynik, blad = wywolaj(
        praca(("w dni robocze", wczesniej)), "rutyna_zaloz", nazwa="sklep", tresc="sprawdź, czy sklep działa"
    )
    assert not blad, wynik
    assert _zapisana().opis() == "w dni robocze o 15:00"


@pytest.mark.parametrize(
    "opis",
    [
        "codziennie o 9:00",
        "w dni robocze o 9:00",
        "w piątki o 15:00",
        "1. dnia każdego miesiąca o 9:00",
        "we wtorki i czwartki o 9:00",
    ],
)
def test_odczyt_z_komunikatu_da_sie_wpisac_w_kiedy(opis):
    assert rozpoznaj(opis).opis() == opis


PIATKI = "w każdy piątek o 15 podsumuj zamówienia"


@pytest.mark.parametrize(
    ("slowa", "tresc"),
    [
        ("zmień na 16, podsumuj zamówienia od poniedziałku do piątku", "podsumuj zamówienia od poniedziałku do piątku"),
        ("change it to 4pm and summarize orders from Monday to Friday", "summarize orders from Monday to Friday"),
    ],
)
def test_zmiana_godziny_i_tresci_z_zakresem(zegar, slowa, tresc):
    _zaloz(PIATKI, tresc="podsumuj zamówienia")
    wynik, blad = _zmien(slowa, kiedy="o 16", tresc=tresc)
    assert not blad, wynik
    assert _zapisana().opis() == "w piątki o 16:00"
    assert rutyny.lista()[0]["tresc"] == tresc


def test_zmiana_samej_tresci_nie_rusza_pory(zegar):
    _zaloz(PIATKI, tresc="podsumuj zamówienia")
    tresc = "podsumuj zamówienia od poniedziałku do piątku"
    wynik, blad = _zmien("teraz ma podsumowywać zamówienia od poniedziałku do piątku", tresc=tresc)
    assert not blad, wynik
    assert _zapisana().opis() == "w piątki o 15:00" and "inny czas" not in wynik


def test_zmiana_bez_tresci_oddaje_oba_odczyty(zegar):
    _zaloz(PIATKI, tresc="podsumuj zamówienia")
    slowa = "zmień na 16, podsumuj zamówienia od poniedziałku do piątku"
    wynik, blad = _zmien(slowa, kiedy="o 16")
    assert blad and "w piątki o 16:00" in wynik and "w dni robocze o 16:00" in wynik, wynik
    assert _zapisana().opis() == "w piątki o 15:00"
    wynik, blad = _zmien(slowa, kiedy="w piątki o 16")
    assert not blad, wynik
    assert _zapisana().opis() == "w piątki o 16:00"


@pytest.mark.parametrize(
    ("slowa", "kiedy"),
    [
        ("zmień na dni robocze o 9", "w dni robocze o 9"),
        ("przestaw na od poniedziałku do piątku", "od poniedziałku do piątku"),
        ("rób to od poniedziałku do piątku o 9", "od poniedziałku do piątku o 9"),
        ("zmień, żeby to działało od poniedziałku do piątku o 9", "od poniedziałku do piątku o 9"),
        ("change it to weekdays at 9", "w dni robocze o 9"),
    ],
)
def test_zmiana_pory_na_zakres(zegar, slowa, kiedy):
    _zaloz(PIATKI, tresc="podsumuj zamówienia")
    wynik, blad = _zmien(slowa, kiedy=kiedy)
    assert not blad, wynik
    assert _zapisana().opis().startswith("w dni robocze"), wynik


@pytest.mark.parametrize(
    "slowa",
    ["co godzinę w dni robocze sprawdzaj pocztę", "od poniedziałku do piątku przypominaj o wodzie", "podsumuj dzień"],
)
def test_bez_dwoch_rytmow_nic_sie_nie_zmienia(slowa):
    assert dwa_rytmy.odczyty(slowa) == ()
