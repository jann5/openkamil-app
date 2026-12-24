"""Kamil pyta na karcie „Na którą godzinę?”, człowiek odpisuje krótko, Kamil przesuwa stałe przypomnienie.

Godzinę rozumie model (pole kiedy), program sprawdza ją ze słowami osoby albo z odpowiedzią na pytanie Kamila."""

import pytest

from openkamil import narzedzia, pytania, rutyny
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import ANIA, praca, wywolaj, zegar  # noqa: F401

MIEJSCE = Miejsce("slack", "T1", "D1", "1.1")
ALARM = "w dni robocze o 9 przypomnij mi o alarmie"
ALARM_EN = "every weekday at 9 remind me about the alarm"
PROSBA = "przesuń przypomnienie o alarmie"
PROSBA_EN = "move the alarm reminder"


def zaloz(slowa: str) -> None:
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="alarm", nazwa="alarm")
    assert not blad, wynik


def pora() -> str:
    [r] = rutyny.lista()
    return r["kiedy"]


def po_pytaniu(odpowiedz: str, prosba: str, jak: str) -> narzedzia.Praca:
    """Praca po karcie pytań: `jak` to wiadomość w wątku albo wpis we własne pole karty."""
    karta = [{"pytanie": "Na którą godzinę?", "opcje": ["8:00", "11:00"]}]
    a = pytania.zapisz(pytania.sprawdz(karta), ANIA, ANIA)
    pytania.przypisz(a.id, miejsce=MIEJSCE, zadanie=prosba, wznow=lambda _: None, odswiez=None)
    if jak == "watek":
        assert pytania.odpowiedz_wiadomoscia(MIEJSCE, ANIA, odpowiedz) is a
    else:
        assert pytania.odpowiedz(a.id, 0, odpowiedz, ANIA).ok
    _, p = narzedzia.otworz(
        Gdzie(ANIA, "slack:T1"),
        kto=ANIA,
        miejsce=MIEJSCE,
        slowa=(pytania.slowa_czlowieka(a, prosba), prosba),
        zadanie=pytania.polecenie_wznowienia(a),
    )
    return p


def przesun(p: narzedzia.Praca, kiedy: str) -> tuple[str, bool]:
    return wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, kiedy=kiedy)


ODPOWIEDZI = [
    (ALARM, PROSBA, "za pietnascie dziesiata", "9:45"),
    (ALARM, PROSBA, "tak, 9:45", "9:45"),
    (ALARM_EN, PROSBA_EN, "quarter past 10 works", "10:15"),
]


@pytest.mark.parametrize("jak", ["watek", "karta"])
@pytest.mark.parametrize("kiedy", ["w dni robocze o {}", "{}", "2026-12-17 {:0>5}"])
@pytest.mark.parametrize(("zalozenie", "prosba", "odpowiedz", "godzina"), ODPOWIEDZI)
def test_krotka_odpowiedz_na_pytanie_przesuwa(zegar, zalozenie, prosba, odpowiedz, godzina, kiedy, jak):  # noqa: F811
    zaloz(zalozenie)
    wynik, blad = przesun(po_pytaniu(odpowiedz, prosba, jak), kiedy.format(godzina))
    assert not blad and pora().endswith(f"o {godzina}"), wynik


@pytest.mark.parametrize("kiedy", ["w dni robocze o {}", "{}", "2026-12-17 {:0>5}"])
@pytest.mark.parametrize(("zalozenie", "prosba", "odpowiedz", "godzina"), ODPOWIEDZI)
def test_dopisana_potem_odpowiedz_przesuwa(zegar, zalozenie, prosba, odpowiedz, godzina, kiedy):  # noqa: F811
    """Druga runda: Kamil dopytał zwykłym zdaniem, a człowiek odpisał nową wiadomością."""
    zaloz(zalozenie)
    wynik, blad = przesun(praca((odpowiedz, prosba)), kiedy.format(godzina))
    assert not blad and pora().endswith(f"o {godzina}"), wynik


@pytest.mark.parametrize("jak", ["watek", "karta"])
@pytest.mark.parametrize(
    ("zalozenie", "prosba", "odpowiedz", "kiedy"),
    [
        (ALARM, PROSBA, "za pietnascie dziesiata", "w dni robocze o 11:45"),
        (ALARM, PROSBA, "tak, 9:45", "2026-12-17 10:45"),
        (ALARM_EN, PROSBA_EN, "quarter past 10 works", "11:15"),
    ],
)
def test_inna_godzina_niz_w_odpowiedzi_nie_przechodzi(zegar, zalozenie, prosba, odpowiedz, kiedy, jak):  # noqa: F811
    zaloz(zalozenie)
    przed = pora()
    wynik, _ = przesun(po_pytaniu(odpowiedz, prosba, jak), kiedy)
    assert pora() == przed, wynik


def test_po_dwoch_krotkich_odpowiedziach_dalej_wiadomo_o_co_chodzi(zegar):  # noqa: F811
    zaloz(ALARM)
    wynik, blad = przesun(praca(("tak, 9:45", "za pietnascie dziesiata", PROSBA)), "w dni robocze o 9:45")
    assert not blad and pora().endswith("o 9:45"), wynik


def test_sama_godzina_bez_prosby_i_bez_pytania_nie_rusza_przypomnienia(zegar):  # noqa: F811
    zaloz(ALARM)
    przed = pora()
    wynik, blad = przesun(praca(("za pietnascie dziesiata", "co dziś słychać u zespołu")), "w dni robocze o 9:45")
    assert blad and pora() == przed, wynik
