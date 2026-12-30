"""Płatność i trwałe usunięcie zatwierdza kliknięcie; bez przycisków wystarcza odpowiedź, która nazywa rzecz z karty."""

from dataclasses import replace

import pytest

from openkamil import config, nazwij_rzecz, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

KTO = "wlasciciel"


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


def platnosc(razem="120,00 zł", adres="https://www.sklep.pl/kasa", co="Zapłacić za zamówienie", podglad="", **cel):
    d = zgody.Dzialanie(KTO, zgody.PLATNOSC, (), co, tytul="Kliknąć „Zapłać” na stronie sklep.pl")
    a = {"cel": {"adres": adres, "razem": razem, **cel}}
    return karta({**a, **nazwij_rzecz.znacznik(d, a, podglad)})


def usuniecie(*nazwy):
    k = zgody.Skutek(frozenset({zgody.R_USUWANIE}), tuple((x,) for x in nazwy))
    d = zgody.Dzialanie(KTO, zgody.USUN, (), "Usunąć na stałe", skutek=k)
    return karta(nazwij_rzecz.znacznik(d, {}, ""))


def karta(argumenty, tytul="Karta"):
    return szkice.zapisz(Gdzie(KTO, "aplikacja"), KTO, "plik_dopisz", argumenty, szkice.Podglad(tytul, "treść"), None)


@pytest.mark.parametrize(
    "t",
    ["zapłać 120 zł, sklep.pl", "Zapłać 120 zł na sklep.pl", "zatwierdzam 120,00 zł dla sklep.pl", "tak, zapłać sklep.pl 120",
     "pay 120 zł, sklep.pl", "Proszę zapłacić 120 PLN w sklep.pl"],
)  # fmt: skip
def test_nazwana_platnosc(t):
    assert nazwij_rzecz.nazwana(platnosc(), t)


@pytest.mark.parametrize(
    "t",
    ["tak", "ZATWIERDZAM", "zapłać", "zapłać 120 zł", "zapłać sklep.pl", "zapłać 12 zł, sklep.pl", "zapłać 1200 zł, sklep.pl",
     "zapłać 120 euro, sklep.pl", "zapłać 120 zł, inny.pl", "nie płać 120 zł, sklep.pl", "zapłać 120 zł, sklep.pl?",
     "zapłać 120 zł, sklep.pl, ale dopiero jutro", "zapłać 120 zł i 50 zł, sklep.pl", "120 zł sklep.pl to za drogo",
     "> zapłać 120 zł, sklep.pl"],
)  # fmt: skip
def test_to_nie_nazywa_tej_platnosci(t):
    assert not nazwij_rzecz.nazwana(platnosc(), t)


@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize(
    "sz",
    [platnosc, lambda: platnosc("$1,250.50"), lambda: platnosc("", podglad="Razem 45 zł"), lambda: platnosc(""),
     lambda: platnosc("76 zł", adres=""), lambda: usuniecie("raport.xlsx"), lambda: usuniecie("Oferty 2025", "Umowy")],
)  # fmt: skip
def test_zdanie_z_karty_zawsze_wystarcza(sz, en):
    sz = sz()
    wzor = nazwij_rzecz.wzor(sz, en)
    assert len(wzor.split()) >= 2
    for t in (wzor, f"„{wzor}”.", wzor.upper()):
        assert nazwij_rzecz.nazwana(sz, t), t
    assert not nazwij_rzecz.nazwana(sz, "tak")


def test_nazwane_usuniecie():
    sz = usuniecie("raport.xlsx")
    assert nazwij_rzecz.nazwana(sz, "usuń raport.xlsx") and nazwij_rzecz.nazwana(sz, "Skasuj ten raport.xlsx")
    for t in ("usuń", "usuń oferta.xlsx", "nie usuwaj raport.xlsx", "usuń raport.xlsx?"):
        assert not nazwij_rzecz.nazwana(sz, t), t


def test_karta_sprzed_tej_wersji_i_zwykla():
    stara = karta(
        {"cel": {"skutek": zgody.PLATNOSC, "razem": "76,00 zł", "adres": "https://kino.pl/x"}, "co": "Bilety"}
    )
    assert nazwij_rzecz.wzor(stara, False) == "zapłać 76,00 zł, kino.pl"
    assert nazwij_rzecz.nazwana(stara, "zapłać 76 zł kino.pl")
    zwykla = karta({"cel": {"adres": "https://kino.pl/x"}})
    assert nazwij_rzecz.wzor(zwykla, False) == "" and not nazwij_rzecz.nazwana(zwykla, "tak")


def test_kiedy_potrzebne_klikniecie():
    usun = zgody.Dzialanie(KTO, zgody.USUN, (), "x", skutek=zgody.Skutek(frozenset({zgody.R_USUWANIE}), (("a.txt",),)))
    assert zgody.tylko_klikniecie(usun)
    assert not zgody.tylko_klikniecie(replace(usun, zlecone="usuń a.txt"))  # osoba sama nazwała, co usunąć
    assert not zgody.tylko_klikniecie(replace(usun, odwracalne=True))
    wpis = zgody.Dzialanie(KTO, zgody.SLACK_WPIS, ("slack:T1:C1",), "Cena 120 zł")
    assert not zgody.tylko_klikniecie(wpis) and nazwij_rzecz.znacznik(wpis, {}, "120 zł") == {}
