"""Kilka terminów w jednej wiadomości: każde przypomnienie dostaje swój dzień i godzinę, nigdy po cichu pierwszy.

Model wskazuje termin słowami osoby (pole `kiedy`), a porę liczy kod z tych słów."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil import pytania, rutyny
from openkamil.rutyny import terminy
from tests.test_rutyny import START, WARSZAWA, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# START: śr 16.12.2026, 8:00 w Warszawie

TRZY = "przypomnij mi 4.01 o 9 o przegladzie auta, 8.01 o 10 o dentyscie i 12.01 o 9 o czynszu"
PIEC = (
    "przypomnij mi jutro o 9 o mleku, o 12 o Ani, w piątek o 8:30 o praniu, 5 stycznia o 10 o banku "
    "i za 2 godziny o kawie"
)
EN_TRZY = (
    "remind me on January 4 at 9am about the car, January 8 at 10 about the dentist and on 12 January at 9 about rent"
)
EN_PIEC = (
    "remind me tomorrow at 9 about milk, at 12 about Ann, on Friday at 8:30 am about laundry, "
    "January 5 at 10 about the bank and in 2 hours about coffee"
)


def kiedy_wszystkie() -> list[str]:
    """Zapisane przypomnienia po kolei, w czasie warszawskim."""
    return [
        datetime.fromisoformat(r["nastepna"]).astimezone(ZoneInfo(WARSZAWA)).strftime("%d.%m %H:%M")
        for r in sorted(rutyny.lista(), key=lambda r: r["id"])
        if r["nastepna"]
    ]


@pytest.mark.parametrize(
    ("wiadomosc", "chwile"),
    [
        (TRZY, ["4.01 o 9", "8.01 o 10", "12.01 o 9"]),
        (PIEC, ["jutro o 9", "o 12", "w piątek o 8:30", "5 stycznia o 10", "za 2 godziny"]),
        (EN_TRZY, ["on January 4 at 9am", "January 8 at 10", "on 12 January at 9"]),
        (EN_PIEC, ["tomorrow at 9", "at 12", "on Friday at 8:30 am", "January 5 at 10", "in 2 hours"]),
        ("jutro o 9 mleko, o 12 Ania", ["jutro o 9", "jutro o 12"]),
    ],
    ids=["trzy", "piec", "three", "five", "wspolny-dzien"],
)
def test_kazde_przypomnienie_ma_swoj_termin(zegar, wiadomosc, chwile):  # noqa: F811
    wynik, blad = wywolaj(praca(wiadomosc), "przypomnienie_ustaw", tekst="coś")
    assert blad and "kilka terminów" in wynik and "Nic nie zapisano" in wynik
    assert rutyny.lista() == []
    p = praca(wiadomosc)
    for i, kiedy in enumerate(chwile):
        wynik, blad = wywolaj(p, "przypomnienie_ustaw", kiedy=kiedy, tekst=f"sprawa {i}")
        assert not blad, wynik
    dni = {
        TRZY: ["04.01 09:00", "08.01 10:00", "12.01 09:00"],
        PIEC: ["17.12 09:00", "17.12 12:00", "18.12 08:30", "05.01 10:00", "16.12 10:00"],
        EN_TRZY: ["04.01 09:00", "08.01 10:00", "12.01 09:00"],
        EN_PIEC: ["17.12 09:00", "17.12 12:00", "18.12 08:30", "05.01 10:00", "16.12 10:00"],
    }.get(wiadomosc, ["17.12 09:00", "17.12 12:00"])
    assert kiedy_wszystkie() == dni


@pytest.mark.parametrize("kiedy", ["9.01 o 10", "w sobotę", "o 11"])
def test_termin_ktorego_osoba_nie_powiedziala_nic_nie_zapisuje(zegar, kiedy):  # noqa: F811
    wynik, blad = wywolaj(praca(TRZY), "przypomnienie_ustaw", kiedy=kiedy, tekst="dentysta")
    assert blad and "kilka terminów" in wynik and "8.01 o 10" in wynik
    assert rutyny.lista() == []


@pytest.mark.parametrize(
    ("kiedy", "oczekiwane"),
    [("8.01 o 10", "08.01 10:00"), ("8.01 o 10:00", "08.01 10:00"), ("8.01", "08.01 10:00"), ("12.01", "12.01 09:00")],
)
def test_termin_zapisany_troche_inaczej(zegar, kiedy, oczekiwane):  # noqa: F811
    wynik, blad = wywolaj(praca(TRZY), "przypomnienie_ustaw", kiedy=kiedy, tekst="dentysta")
    assert not blad, wynik
    assert kiedy_wszystkie() == [oczekiwane]
    assert "od razu sam usuń" in wynik


def test_wynik_podaje_dzien_i_godzine_a_swoj_zly_zapis_kamil_usuwa_sam(zegar):  # noqa: F811
    p = praca(TRZY)
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", kiedy="4.01 o 9", tekst="dentysta")
    assert not blad and "4.01 o 9:00" in wynik
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="usun", numer=1)
    assert not blad, wynik
    assert rutyny.lista() == []


def test_cudzego_wczesniejszego_zadania_bez_prosby_nie_usuwa(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi jutro o 10"), "przypomnienie_ustaw", tekst="faktury")
    wynik, blad = wywolaj(praca(TRZY), "rutyna_zmien", akcja="usun", numer=1)
    assert blad and "nic nie zmieniono" in wynik
    assert len(rutyny.lista()) == 1


def test_jeden_termin_dziala_jak_dotad_takze_z_blednym_polem(zegar):  # noqa: F811
    wynik, blad = wywolaj(praca("przypomnij mi jutro o 10 o dentyscie"), "przypomnienie_ustaw", kiedy="rano", tekst="d")
    assert not blad, wynik
    assert kiedy_wszystkie() == ["17.12 10:00"]


def test_termin_kliknięty_na_karcie(zegar):  # noqa: F811
    p = praca("przypomnij mi jutro o 9 o mleku i o dentyscie")
    p.zadanie = f"{pytania.NAGLOWEK}\n- O której dentysta? → o 15{pytania.ZLECENIE}{p.slowa[0]}"
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", tekst="dentysta")
    assert blad and "kilka terminów" in wynik
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", kiedy="o 15", tekst="dentysta")
    assert not blad, wynik
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", kiedy="jutro o 9", tekst="mleko")
    assert not blad, wynik
    assert len(kiedy_wszystkie()) == 2


def test_zmiana_terminu_przy_kilku_datach_bierze_wskazana(zegar):  # noqa: F811
    wywolaj(praca("przypomnij mi 8.01 o 10 o dentyscie"), "przypomnienie_ustaw", tekst="dentysta")
    slowa = "przesuń dentystę z 8.01 o 10 na 9.01 o 11"
    wynik, blad = wywolaj(praca(slowa), "rutyna_zmien", akcja="zmien")
    assert blad and "w polu kiedy" in wynik  # bez pola kiedy termin się nie rusza
    assert kiedy_wszystkie() == ["08.01 10:00"]
    wynik, blad = wywolaj(praca(slowa), "rutyna_zmien", akcja="zmien", kiedy="9.01 o 11")
    assert not blad, wynik
    assert kiedy_wszystkie() == ["09.01 11:00"]


def test_stale_zadanie_przy_dwoch_porach_bierze_wskazana(zegar):  # noqa: F811
    slowa = "w poniedziałki o 9 wysyłaj mi raport sprzedaży, a w piątki o 15 listę zaległych faktur"
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="lista zaległych faktur", nazwa="faktury")
    assert blad and "kilka godzin" in wynik and rutyny.lista() == []
    wynik, blad = wywolaj(
        praca(slowa), "rutyna_zaloz", kiedy="w piątki o 15", tresc="lista zaległych faktur", nazwa="faktury"
    )
    assert not blad, wynik
    assert "w piątki o 15:00" in wynik


def test_czekanie_przy_dwoch_terminach_bierze_wskazany(zegar):  # noqa: F811
    slowa = "jutro o 10 mamy spotkanie, poczekaj na odpowiedź Oli do piątku"
    wynik, blad = wywolaj(praca(slowa, rozmowa="C1"), "czekaj_na_odpowiedz", zadanie="przygotuj umowę")
    assert blad and "kilka terminów" in wynik and rutyny.lista() == []
    wynik, blad = wywolaj(
        praca(slowa, rozmowa="C1"), "czekaj_na_odpowiedz", zadanie="przygotuj umowę", kiedy="do piątku"
    )
    assert not blad, wynik
    assert "pt 18.12 o 9:00" in wynik


@pytest.mark.parametrize(
    ("tekst", "terminy_"),
    [
        ("o 12 w piątek zadzwoń, o 10 jutro pisz", ["w piątek o 12", "jutro o 10"]),
        ("4.01 przegląd o 9, 8.01 dentysta o 10", ["4.01 o 9", "8.01 o 10"]),
        ("o 9 i o 12 jutro", ["o 9", "jutro o 12"]),
        ("przypomnij o 2 fakturach w poniedziałek", ["w poniedziałek"]),
        ("nie o 9, jutro o 10", ["jutro o 10"]),
        ("spotkanie 8.30 to za długo", []),
        ("jutro 8:30 kawa", ["jutro o 8:30"]),
    ],
)
def test_laczenie_dni_i_godzin(tekst, terminy_):
    assert [x.slowa for x in terminy.znajdz(tekst, START, WARSZAWA)] == terminy_
