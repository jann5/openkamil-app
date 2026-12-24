"""Pora liczona od końca miesiąca. Czego nie umiemy, tego nie ustawiamy po cichu na 1. dzień."""

from datetime import UTC, datetime

import pytest

from openkamil.rutyny import pora_en
from openkamil.rutyny.pora import JEDNORAZOWO, MIESIECZNIE, OSTATNI, Pora, rozpoznaj, termin

WARSZAWA = "Europe/Warsaw"
TERAZ = datetime(2026, 12, 22, 8, 0, tzinfo=UTC)


def kolejne(p: Pora, ile: int, od: datetime = TERAZ) -> list[str]:
    wynik = []
    for _ in range(ile):
        od = p.nastepna(od, WARSZAWA)
        wynik.append(od.date().isoformat())
    return wynik


@pytest.mark.parametrize(
    "slowa,dzien",
    [
        ("przypominaj mi 3 dni przed koncem kazdego miesiaca ze trzeba zebrac godziny od ludzi", -4),
        ("Usuń nr 7; codziennie o 9 przypominaj tylko 3 dni przed końcem miesiąca", -4),
        ("co miesiąc dzień przed końcem miesiąca o 10", -2),
        ("każdego miesiąca trzy dni przed ostatnim dniem miesiąca", -4),
        ("przedostatniego dnia każdego miesiąca", -2),
        ("ostatni dzień miesiąca o 8", OSTATNI),
        ("ostatniego dnia miesiąca", OSTATNI),
        ("remind me 3 days before the end of every month", -4),
        ("on the penultimate day of each month send the report", -2),
    ],
)
def test_od_konca_miesiaca(slowa, dzien):
    p = rozpoznaj(slowa)
    assert p is not None and (p.rodzaj, p.dzien) == (MIESIECZNIE, dzien), p


def test_trzy_dni_przed_koncem_takze_w_lutym():
    p = rozpoznaj("co miesiąc 3 dni przed końcem miesiąca")
    assert kolejne(p, 3) == ["2026-12-28", "2027-01-28", "2027-02-25"]
    assert p.opis() == "3 dni przed końcem każdego miesiąca o 9:00"
    assert pora_en.opis(p) == "3 days before the end of every month at 9:00"


@pytest.mark.parametrize(
    "slowa,data",
    [
        ("przypomnij mi 3 dni przed końcem miesiąca o fakturach", "2026-12-28"),
        ("przypomnij o 15 przedostatniego dnia miesiąca", "2026-12-30"),
        ("przypomnij mi 10 dni przed końcem miesiąca", "2027-01-21"),  # w grudniu to już minęło
        ("remind me 2 days before the end of the month", "2026-12-29"),
    ],
)
def test_jednorazowo(slowa, data):
    assert rozpoznaj(slowa) is None
    p = termin(slowa, TERAZ, WARSZAWA)
    assert p is not None and (p.rodzaj, p.data) == (JEDNORAZOWO, data), p


@pytest.mark.parametrize(
    "slowa",
    [
        "przypominaj mi w połowie każdego miesiąca",
        "pod koniec miesiąca o 9",
        "co miesiąc w drugi wtorek miesiąca",
        "w drugi wtorek miesiąca przypomnij mi",
        "przez ostatnie dni każdego miesiąca",
        "in the middle of every month",
    ],
)
def test_czego_nie_umiemy_tego_nie_ustawiamy(slowa):
    assert rozpoznaj(slowa) is None and termin(slowa, TERAZ, WARSZAWA) is None


@pytest.mark.parametrize(
    "slowa,dzien",
    [
        ("co miesiąc wyślij raport z końca miesiąca", 1),
        ("każdego miesiąca zestawienie za ostatni tydzień miesiąca", 1),
        ("5 dzień każdego miesiąca", 5),
        ("na początku każdego miesiąca", 1),
        ("na koniec miesiąca", OSTATNI),
    ],
)
def test_bez_zmian(slowa, dzien):
    assert rozpoznaj(slowa).dzien == dzien
