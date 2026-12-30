"""„Nie wysyłaj” napisane w trakcie stałego zadania albo przed porą wysyłki: sprawdza to program tuż przed skutkiem."""

from __future__ import annotations

import itertools

import pytest

from openkamil import kolejka, oddawanie, pozniejsza_odmowa, szkice, wysylka_pozniej, zgody
from openkamil.db import sesja
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Rodzaj, Zdarzenie
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401
from tests.test_seria_maili import JA, WATEK, baza, wyslane  # noqa: F401
from tests.test_wpis_na_kanal import C, karta, kliknij, zadanie, zespol  # noqa: F401
from tests.test_wysylka_pozniej import JUTRO_8, biuro, jedno, umow  # noqa: F401

_nr = itertools.count(1)
DM = "D1"


def napisz(
    tekst: str, rozmowa: str = DM, watek: str = "", autor: str = "U_ANIA", rodzaj=Rodzaj.WIADOMOSC, nr=""
) -> str:
    nr = nr or f"m{next(_nr)}"
    with sesja() as s:
        dziennik.dopisz(s, Zdarzenie("slack", "T1", rozmowa, watek or nr, rodzaj, nr, autor, tekst), watek or nr)
    return nr


def przebieg(zespol, *wiadomosci, wynik="Raport: 3 zamówienia."):  # noqa: F811
    """Jeden przebieg zadania „ustalenia” na #social, w którym osoba pisze te wiadomości, zanim powstanie wynik."""

    def praca(p, _):
        for w in wiadomosci:
            w() if callable(w) else napisz(w)
        return wynik

    zespol.gra(praca)
    dzien(zespol)


@pytest.mark.parametrize(
    "slowa",
    [
        "nie wysyłaj",
        "Nie wysyłaj dziś tego raportu",
        "stop, nie publikuj tego jeszcze",
        "<@U0KAMIL> nie wysyłaj nic na #social",
        "Zrób mi listę zakupów i nie wrzucaj nic na #social",
        "ustaleń dzisiaj nie wysyłaj",
        "don't post it",
    ],
)
def test_odmowa_w_trakcie_zatrzymuje_wpis_na_karcie(zespol, slowa):  # noqa: F811
    zadanie()
    przebieg(zespol, slowa)
    assert zespol.kanal.w_rozmowie(C) == []
    sz = karta(zespol)
    assert sz.podglad.startswith("Raport: 3 zamówienia.") and [w for w, _ in sz.wybory or ()] in ([], ["teraz"])
    assert "później padło od Ciebie: „" in zespol.kanal.w_rozmowie("U_ANIA")[0]
    assert kliknij(sz).stan == szkice.WYKONANY
    assert zespol.kanal.w_rozmowie(C) == ["Raport: 3 zamówienia."]


@pytest.mark.parametrize(
    "slowa",
    [
        "Nie wysyłaj maila do Pawła",
        "Przygotuj ofertę dla drukarni i nie wysyłaj jej jeszcze",
        "nie wysyłaj nic na #biuro",
        "czemu nie wysyłasz?",
        "Ola pisała: „nie wysyłaj”",
        "Ile mamy dziś zamówień?",
    ],
)
def test_inna_sprawa_nie_zatrzymuje_wpisu(zespol, slowa):  # noqa: F811
    zadanie()
    przebieg(zespol, slowa)
    assert zespol.kanal.w_rozmowie(C) == ["Raport: 3 zamówienia."] and zespol.karty == []


def test_odmowa_innej_osoby_ani_w_cudzym_watku_sie_nie_liczy(zespol):  # noqa: F811
    zadanie()
    przebieg(
        zespol, lambda: napisz("nie wysyłaj", C, autor="U_OLA"), lambda: napisz("nie wysyłaj", watek="m-inny-watek")
    )
    assert zespol.kanal.w_rozmowie(C) == ["Raport: 3 zamówienia."]


def test_odmowa_sprzed_przebiegu_dotyczy_poprzedniego(zespol):  # noqa: F811
    zadanie()
    przebieg(zespol, "nie wysyłaj")
    przebieg_drugi = lambda p, _: "Raport: 5 zamówień."  # noqa: E731
    zespol.gra(przebieg_drugi)
    dzien(zespol, 1)
    assert zespol.kanal.w_rozmowie(C) == ["Raport: 5 zamówień."]


@pytest.mark.parametrize(
    ("slowa", "idzie"),
    [
        (("nie wysyłaj", "dobra, jednak wyślij"), True),
        (("nie wysyłaj tego raportu", "wyślij jednak ten raport na #social"), True),
        (("nie wysyłaj", "Wyślij na #social życzenia świąteczne"), False),
        (("nie wysyłaj", "wyślij Pawłowi ofertę"), False),
        (("wyślij", "nie wysyłaj"), False),
    ],
)
def test_wygrywaja_ostatnie_slowa_o_tym_wpisie(zespol, slowa, idzie):  # noqa: F811
    zadanie()
    przebieg(zespol, *slowa)
    assert bool(zespol.kanal.w_rozmowie(C)) is idzie and bool(zespol.karty) is not idzie


def test_poprawiona_i_usunieta_wiadomosc(zespol):  # noqa: F811
    zadanie()
    nr = []
    przebieg(
        zespol,
        lambda: nr.append(napisz("nie wysyłaj")),
        lambda: napisz("", rodzaj=Rodzaj.USUNIECIE, nr=nr[0], watek=nr[0]),
    )
    assert zespol.kanal.w_rozmowie(C) == ["Raport: 3 zamówienia."]


def test_odmowa_w_czasie_czekania_na_lacze_dziala_przy_oddaniu(zespol, monkeypatch):  # noqa: F811
    """Wynik jest gotowy, a wpis nie wyszedł. Oddanie idzie z zapisu, tak samo jak po restarcie."""
    monkeypatch.setattr(oddawanie, "ODSTEPY_S", (0,))
    monkeypatch.setattr(kolejka, "TIK", 0.02)
    zadanie()
    dobry, proby = zespol.kanal.napisz, []

    def zrywa(rozmowa, tekst):
        proby.append(rozmowa)
        if len(proby) == 1:
            napisz("nie wysyłaj")
            return bez_sieci()
        return dobry(rozmowa, tekst)

    zespol.kanal.napisz = zrywa
    przebieg(zespol)
    czekaj_az(lambda: len(zespol.karty) == 1)
    assert proby[0] == C and zespol.kanal.w_rozmowie(C) == []


def test_narzedzie_w_przebiegu_tez_widzi_odmowe_z_innej_rozmowy(zespol):  # noqa: F811
    id_ = zadanie()
    widzial = []

    def praca(p, _):
        d = zgody.Dzialanie(p.zlecajacy, zgody.SLACK_WPIS, (f"slack:T1:{C}",), "Raport", tytul="wpis na #social")
        widzial.append(pozniejsza_odmowa.odmowa(p, d))
        napisz("nie wysyłaj nic na #social")
        widzial.append(pozniejsza_odmowa.odmowa(p, d))
        return ""

    zespol.gra(praca)
    dzien(zespol)
    assert id_ and widzial == [None, "nie wysyłaj nic na #social"]


# --- wysyłka o porze --------------------------------------------------------------------------------------------------
def _obok(tekst: str) -> None:
    kanal, zespol_, osoba = JA.split(":", 2)
    with sesja() as s:
        nr = f"m{next(_nr)}"
        dziennik.dopisz(s, Zdarzenie(kanal, zespol_, WATEK.rozmowa, nr, Rodzaj.WIADOMOSC, nr, osoba, tekst), nr)


@pytest.mark.parametrize("slowa", ["nie wysyłaj tego maila do ali@test.local", "jednak nie wysyłaj"])
def test_odmowa_przed_pora_zostawia_karte(biuro, wyslane, slowa):  # noqa: F811
    umow()
    _obok(slowa)
    biuro.o(JUTRO_8)
    assert wyslane == [] and len(biuro.karty) == 1
    assert f"Później padło od Ciebie: „{slowa}”" in biuro.napisal()[-1]
    assert szkice.zatwierdz(biuro.karty[0], JA).ok and len(wyslane) == 1


def test_inna_odmowa_nie_rusza_wysylki(biuro, wyslane):  # noqa: F811
    umow()
    _obok("nie wysyłaj nic do ola@test.local")
    biuro.o(JUTRO_8)
    assert len(wyslane) == 1 and biuro.karty == [] and jedno().ostatnio


def test_wyslij_teraz_po_odmowie_wysyla(biuro, wyslane):  # noqa: F811
    id_ = umow()
    _obok("nie wysyłaj")
    assert wysylka_pozniej.wyslij_teraz(id_)
    biuro.krok()
    assert len(wyslane) == 1 and biuro.karty == []
