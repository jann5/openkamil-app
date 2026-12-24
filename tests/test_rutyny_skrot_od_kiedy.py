"""Początek zadania ze skrótem dnia („od pon”, “starting thu”): te same skróty co przy porze."""

from datetime import date

import pytest

from openkamil.rutyny import poczatek
from openkamil.rutyny.pora import rozpoznaj
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

DZIS = date(2026, 12, 16)  # środa


@pytest.mark.parametrize(
    ("slowa", "dzien"),
    [
        ("od pon codziennie o 9", 21),
        ("Od Pn. codziennie o 9", 21),
        ("od śr. codziennie o 9", 23),
        ("codziennie o 9 od pt", 18),
        ("od przyszłego czw codziennie o 9", 17),
        ("dopiero od sob. o 10", 19),
        ("nie wcześniej niż wt, codziennie", 22),
        ("from mon every day at 9", 21),
        ("starting thu daily at 9", 17),
        ("start it on tues", 22),
        ("from next fri", 18),
        ("not before wed", 23),
    ],
)
def test_skrot_po_slowach_o_poczatku(slowa, dzien):
    start = poczatek.znajdz(slowa)
    assert start.pewny and start.data(DZIS) == date(2026, 12, dzien)


@pytest.mark.parametrize(
    "slowa",
    [
        "od pon do pt o 9",
        "od pn-pt o 9",
        "od pon. do pt. o 9",
        "from mon to fri at 9",
        "from mon thru fri at 9",
    ],
)
def test_zakres_dni_to_dalej_dni_robocze(slowa):
    assert poczatek.znajdz(slowa) is None
    assert rozpoznaj(slowa).opis() == "w dni robocze o 9:00"


@pytest.mark.parametrize("slowa", ["raport od pt. „Sprzedaż” o 9", "send it from the sunny office", "w pon o 9"])
def test_to_nie_poczatek(slowa):
    assert poczatek.znajdz(slowa) is None


@pytest.mark.parametrize(
    "slowa", ["od pon codziennie o 9 wyślij mi raport", "from mon every day at 9 send me the report"]
)
def test_zakladanie_slowami_mowi_od_kiedy(zegar, slowa):  # noqa: F811
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="Raport", nazwa="raport")
    assert not blad, wynik
    assert "od 21.12" in wynik and "pierwszy raz pon 21.12 o 9:00" in wynik, wynik


@pytest.mark.parametrize("slowa", ["od świąt codziennie o 9", "dopiero w pon codziennie o 9"])
def test_poczatek_ktorego_nie_umie_policzyc_to_pytanie(zegar, slowa):  # noqa: F811
    wynik, blad = wywolaj(praca(f"{slowa} wyślij mi raport"), "rutyna_zaloz", tresc="Raport", nazwa="raport")
    assert blad and "od_kiedy" in wynik, wynik
