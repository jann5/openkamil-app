"""„Dołóż środę, ale usuń wtorek”: dołożenie i zdjęcie dnia w jednym zdaniu, przez narzędzie rutyna_zmien."""

# ruff: noqa: F811
import unicodedata

import pytest

from openkamil.rutyny.pora import Pora, dni_pory, usuwane_dni, z_dni, zmieniona
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

WT_PT = "we wtorki i piątki o 9:00"
PROSBA = f"{WT_PT} wysyłaj mi raport"


def _zmien(slowa: str, kiedy: str) -> set[int]:
    tekst, blad = wywolaj(praca(PROSBA), "rutyna_zaloz", tresc="wyślij raport", nazwa="Raport", kiedy=WT_PT)
    assert not blad, tekst
    wywolaj(praca((slowa, PROSBA)), "rutyna_zmien", akcja="zmien", nazwa="Raport", kiedy=kiedy)
    pora = Pora.z_json(rutyna(1).pora)
    assert (pora.godzina, pora.minuta) == (9, 0)
    return dni_pory(pora)


@pytest.mark.parametrize("kiedy", ["w środy o 9:00", "w środy i czwartki o 9:00", "w środy i piątki o 9:00"])
@pytest.mark.parametrize(
    "slowa",
    [
        "dołóż środę, ale usuń wtorek",
        "dołóż środę ale usuń wtorek",
        "usuń wtorek i dodaj środę",
        "dodaj środę, a wtorek wywal",
        "add Wednesday and remove Tuesday",
        "add wednesday, but drop tuesday please",
    ],
)
def test_dolozenie_i_zdjecie_dnia(zegar, slowa, kiedy):
    assert _zmien(slowa, kiedy) == {2, 4}


@pytest.mark.parametrize("kiedy", ["w środy o 9:00", "we wtorki, środy i piątki o 9:00"])
@pytest.mark.parametrize(
    "slowa",
    [
        "dołóż środę, ale nie usuwaj wtorku",
        "dołóż środę i nie usuwaj wtorku",
        "nie usuwaj wtorku, tylko dodaj środę",
        "add Wednesday, don't remove Tuesday",
        "add wednesday but do not delete tuesday",
    ],
)
def test_nie_usuwaj_zostawia_dni(zegar, slowa, kiedy):
    assert _zmien(slowa, kiedy) == {1, 2, 4}


@pytest.mark.parametrize(
    ("slowa", "dni"),
    [
        ("usuń wtorek i środę dodaj", {1}),
        ("usuń piątek z raportu i dodaj środę", set()),
        ("dodaj środę i usuń sumę", set()),
        ("add Wednesday and remove Tuesday's numbers", set()),
        ("nie usuwaj wtorku", set()),
    ],
)
def test_usuwane_dni(slowa, dni):
    assert usuwane_dni(slowa) == dni


def test_nie_usuwaj_dziala_tez_przy_literach_z_osobnym_ogonkiem():
    """Tekst wklejony z pliku na Macu ma „ś” z dwóch znaków."""
    slowa = unicodedata.normalize("NFD", "Cześć, nie usuwaj wtorku, dodaj środę")
    assert dni_pory(zmieniona(z_dni({1}, (9, 0)), slowa)) == {1, 2}
