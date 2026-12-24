"""Początek stałego zadania liczy się z całej daty, nie z jej kawałka.

Zegar testów: środa 16.12.2026, 8:00 w Warszawie."""

from datetime import date

import pytest

from openkamil.rutyny import koniec, poczatek
from openkamil.rutyny.pora import rozpoznaj
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

DZIS = date(2026, 12, 16)


@pytest.mark.parametrize(
    ("slowa", "pierwszy_dzien"),
    [
        # data obok dnia tygodnia rozstrzyga, także przez przełom roku
        ("od poniedziałku 4 stycznia codziennie o 9", "2027-01-04"),
        ("od poniedziałku, 4.01, codziennie o 9", "2027-01-04"),
        ("od pon. 4 stycznia codziennie o 9", "2027-01-04"),
        ("od poniedziałku 4 stycznia 2027 codziennie o 9", "2027-01-04"),
        ("od poniedziałku (2027-01-04) codziennie o 9", "2027-01-04"),
        ("od soboty 2 stycznia codziennie o 9", "2027-01-02"),
        ("od poniedziałku 4-go codziennie o 9", "2027-01-04"),
        ("od czwartku, 31 grudnia, codziennie o 9", "2026-12-31"),
        ("od 4 stycznia (poniedziałek) codziennie o 9", "2027-01-04"),
        ("od poniedziałku 4 do piątku 8 stycznia codziennie o 9", "2027-01-04"),
        ("od 4 do 8 stycznia codziennie o 9", "2027-01-04"),
        ("starting Monday January 4 every day at 9", "2027-01-04"),
        ("starting Mon, Jan 4th every day at 9", "2027-01-04"),
        ("from Monday the 4th of January every day at 9", "2027-01-04"),
        ("starting Thursday, 31 December, every day at 9", "2026-12-31"),
        ("from 4 to 31 January every day at 9", "2027-01-04"),
        # dzień z dopowiedzeniem, który to
        ("od poniedziałku po 10 stycznia codziennie o 9", "2027-01-11"),
        ("od poniedziałku po Nowym Roku codziennie o 9", "2027-01-04"),
        ("od pierwszego poniedziałku stycznia codziennie o 9", "2027-01-04"),
        ("od ostatniego piątku stycznia codziennie o 9", "2027-01-29"),
        ("od poniedziałku w styczniu codziennie o 9", "2027-01-04"),
        ("od piątku w przyszłym tygodniu codziennie o 9", "2026-12-25"),
        ("od najbliższego poniedziałku codziennie o 9", "2026-12-21"),
        ("starting on the first Monday of January every day at 9", "2027-01-04"),
        ("from Friday next week every day at 9", "2026-12-25"),
        # „do” bez dnia za nim to nie zakres dni
        ("od poniedziałku do końca stycznia codziennie o 9", "2026-12-21"),
        ("od poniedziałku do 31 stycznia codziennie o 9", "2026-12-21"),
        ("od pon. do 31.01 codziennie o 9", "2026-12-21"),
        ("od środy do odwołania codziennie o 9", "2026-12-23"),
        ("od śr. do końca roku codziennie o 9", "2026-12-23"),
        ("od poniedziałku do piątku 15 stycznia codziennie o 9", "2026-12-21"),
        ("from Monday until January 31 every day at 9", "2026-12-21"),
        ("from Wednesday until further notice every day at 9", "2026-12-23"),
    ],
)
def test_pierwszy_dzien_z_calej_daty(slowa, pierwszy_dzien):
    start = poczatek.znajdz(slowa)
    assert start is not None and start.pewny
    assert start.data(DZIS).isoformat() == pierwszy_dzien
    assert not start.niezgodny(DZIS)


@pytest.mark.parametrize(
    "slowa",
    [
        "od poniedziałku do piątku o 9",
        "od pon do pt o 9",
        "od pon. do pt. o 9",
        "od pn-pt o 9",
        "od poniedziałku do pt o 9",
        "from Monday to Friday at 9",
        "from mon to fri at 9",
    ],
)
def test_zakres_dni_zostaje_zakresem(slowa):
    assert poczatek.znajdz(slowa) is None and not koniec.znajdz(slowa)
    assert rozpoznaj(slowa).opis() == "w dni robocze o 9:00"


@pytest.mark.parametrize(
    ("slowa", "pora"),
    [
        ("od środy do odwołania codziennie o 9", "codziennie o 9:00"),
        ("od soboty 2 stycznia codziennie o 9", "codziennie o 9:00"),
        ("codziennie o 9 od środy", "codziennie o 9:00"),
        ("co tydzień od piątku o 9", "w piątki o 9:00"),
        ("co drugi tydzień od środy o 9", "co dwa tygodnie w środy o 9:00"),
        ("w soboty i środy o 9", "w środy i soboty o 9:00"),
        ("od poniedziałku do środy o 9", "w poniedziałki, wtorki i środy o 9:00"),
    ],
)
def test_od_srody_to_nie_w_srody(slowa, pora):
    assert rozpoznaj(slowa).opis() == pora


@pytest.mark.parametrize(
    "slowa",
    ["od wtorku 4 stycznia codziennie o 9", "od 4 stycznia (wtorek) codziennie o 9", "from Tue, Jan 4 every day at 9"],
)
def test_dzien_i_data_sie_nie_zgadzaja(slowa):
    start = poczatek.znajdz(slowa)
    assert start.data(DZIS).isoformat() == "2027-01-04" and start.niezgodny(DZIS)
    # pole z samą porą (okno, propozycja) nie ma jak o tym powiedzieć, więc pyta zamiast wybierać
    assert poczatek.z_poczatkiem(rozpoznaj(slowa), slowa, DZIS) is None


def test_za_dwa_tygodnie_nie_jest_najblizszym_poniedzialkiem():
    start = poczatek.znajdz("od poniedziałku za dwa tygodnie codziennie o 9")
    assert start.pewny and start.data(DZIS) is None


@pytest.mark.parametrize(
    "slowa",
    [
        "codziennie o 9 do 31 stycznia",
        "codziennie o 9 do końca stycznia",
        "codziennie o 9 do piątku",
        "every day at 9 until January 31",
        "every day at 9 until the end of the year",
    ],
)
def test_sam_koniec_tez_jest_zauwazony(slowa):
    assert koniec.znajdz(slowa)


@pytest.mark.parametrize(
    "slowa",
    [
        "codziennie o 9 sumę wpłat od 1 do 31 stycznia",
        "co godzinę od 8 do 16",
        "w każdy piątek o 9 raport od poniedziałku do piątku",
    ],
)
def test_to_nie_data_konca(slowa):
    assert not koniec.znajdz(slowa)


def _zaloz(slowa):
    return wywolaj(praca(slowa), "rutyna_zaloz", tresc="przypomnij o raporcie", nazwa="raport")


@pytest.mark.parametrize(
    ("slowa", "zapisane"),
    [
        (
            "od poniedziałku 4 stycznia codziennie o 9 przypomnij o raporcie",
            "początek 04.01.2027; koniec: brak (chodzi, aż ktoś je wstrzyma albo usunie); pierwszy termin: pon 04.01",
        ),
        (
            "od środy do odwołania codziennie o 9 przypomnij o raporcie",
            "początek 23.12.2026; koniec: brak (chodzi, aż ktoś je wstrzyma albo usunie); pierwszy termin: śr 23.12",
        ),
        (
            "codziennie o 9 przypomnij o raporcie",
            "początek od razu; koniec: brak (chodzi, aż ktoś je wstrzyma albo usunie); pierwszy termin: śr 16.12",
        ),
    ],
)
def test_wynik_podaje_poczatek_koniec_i_pierwszy_termin(swiat, zegar, slowa, zapisane):  # noqa: F811
    wynik, blad = _zaloz(slowa)
    assert not blad and f"Zapisane: {zapisane} o 9:00." in wynik
    assert "codziennie o 9:00" in wynik and "Uwaga" not in wynik and "Daty końca" not in wynik


@pytest.mark.parametrize("do_kiedy", ["do końca stycznia", "do 31 stycznia"])
def test_koniec_po_dniu_tygodnia(swiat, zegar, do_kiedy):  # noqa: F811
    wynik, blad = _zaloz(f"od poniedziałku {do_kiedy} codziennie o 9 przypomnij o raporcie")
    assert not blad and "początek 21.12.2026" in wynik and "pierwszy termin: pon 21.12" in wynik
    assert "koniec: 31.01.2027 włącznie" in wynik and "codziennie o 9:00, od 21.12, do 31.01.2027" in wynik


def test_niezgodny_dzien_jest_w_wyniku(swiat, zegar):  # noqa: F811
    wynik, blad = _zaloz("od wtorku 4 stycznia codziennie o 9 przypomnij o raporcie")
    assert not blad and "początek 04.01.2027" in wynik
    assert "04.01.2027 to poniedziałek, nie wtorek" in wynik and "od 05.01.2027 (wtorek)" in wynik
    assert "Powiedz to osobie" in wynik and "Odpowiedz osobie tylko tym zdaniem" not in wynik


def test_powtorka_i_zmiana_tez_mowia_co_stoi(swiat, zegar):  # noqa: F811
    _zaloz("codziennie o 9 przypomnij o raporcie")
    wynik, blad = _zaloz("codziennie o 9 przypomnij o raporcie")
    assert not blad and "Nic nowego nie założono" in wynik and "Zapisane: początek od razu" in wynik
    slowa = "zadanie 1 niech rusza od poniedziałku 4 stycznia do 31 stycznia"
    wynik, blad = wywolaj(praca(slowa), "rutyna_zmien", akcja="zmien", numer=1)
    assert not blad and "Zapisane: początek 04.01.2027" in wynik and "pierwszy termin: pon 04.01" in wynik
    assert "koniec: 31.01.2027 włącznie" in wynik
