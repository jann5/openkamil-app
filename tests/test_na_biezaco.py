"""Ekran, który ma być aktualny, pilnuje pliku bez pytania o godzinę."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

from __future__ import annotations

import pytest

from openkamil import rutyny
from openkamil.rutyny import na_biezaco
from openkamil.rutyny.pora import CO_MINUT, Pora
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401


@pytest.fixture
def grafik(tmp_path):
    f = tmp_path / "grafik.csv"
    f.write_text("a\n")
    return str(f)


def zaloz(slowa, **a):
    return wywolaj(praca(slowa), "rutyna_zaloz", tresc="uzupełnij listę z pliku", nazwa="grafik", **a)


@pytest.mark.parametrize(
    "slowa",
    [
        "chcę na bieżąco widzieć, ile kto ma godzin w tym miesiącu",
        "I want a live view of our support tickets",
        "chcę widzieć w aplikacji, czego mi brakuje w magazynie",
        "zrób mi ekran ze stanem magazynu",
        "Let me know when the support tickets file changes",
    ],
)
def test_swieze_dane_z_pliku_bez_pytania_o_godzine(zegar, grafik, slowa):
    wynik, blad = zaloz(slowa, tylko_gdy_zmieni_sie=grafik)
    assert not blad, wynik
    [r] = rutyny.lista()
    assert r["kiedy"] == Pora(CO_MINUT, co=15).opis()


def test_bez_pliku_albo_bez_takiej_prosby_dalej_pyta_kiedy(zegar, grafik):
    for slowa, a in (
        ("chcę na bieżąco wiedzieć, co piszą o nas w sieci", {}),
        ("policz mi godziny z grafiku", {"tylko_gdy_zmieni_sie": grafik}),
    ):
        wynik, blad = zaloz(slowa, **a)
        assert blad and "kiedy ma to robić" in wynik
    assert rutyny.lista() == []


def test_podana_pora_wygrywa(zegar, grafik):
    wynik, blad = zaloz("chcę to widzieć na bieżąco, aktualizuj codziennie o 8", tylko_gdy_zmieni_sie=grafik)
    assert not blad, wynik
    assert "codziennie o 8:00" in rutyny.lista()[0]["kiedy"]


def test_slowa():
    assert na_biezaco.prosi("tablica, ktora sama sie odswieza")
    assert not na_biezaco.prosi("ile faktur wystawilem w grudniu")
