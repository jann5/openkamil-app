"""Specjalista z rozmowy prywatnej: o pokazaniu go zespołowi rozstrzyga kliknięcie, nie właściwe zdanie. Dane fikcyjne."""

import pytest
from sqlalchemy import delete

from openkamil import dla_zespolu, specjalisci, szkice
from openkamil.db import sesja
from openkamil.db.modele import Specjalista, Szkic
from openkamil.karta_listy import ZESPOL
from tests.test_specjalisci import DM, JAN, JAN_DM, OLA_DM, baza, nazwy, praca, uzyj  # noqa: F401

OSOBA = OLA_DM.osoba


@pytest.fixture(autouse=True)
def czysto(baza):  # noqa: F811
    with sesja() as s:
        s.execute(delete(Szkic))
        s.execute(delete(Specjalista))


def dm(*slowa, **k):
    return praca(OLA_DM, DM, *slowa, **k)


def zapisz(p, nazwa="Kadry", **k):
    return uzyj(p, "specjalista_zapisz", nazwa=nazwa, **k)


def zaloz(p, nazwa="Kadry", **k):
    return zapisz(p, nazwa, instrukcja="Pilnuj urlopów.", **k)


def karty():
    return szkice.czekajace(OSOBA)


@pytest.mark.parametrize(
    "prosba",
    [
        "załóż specjalistę Kadry dla zespołu",
        "zrób specjalistę Kadry dla całego zespołu",
        "create an HR specialist for the team",
        "załóż specjalistę od urlopów, nie tylko dla mnie, dla całego zespołu",
    ],
)
def test_zwykla_prosba_dziala_od_razu(prosba):
    zaloz(dm(prosba), zakres="zespol")
    assert nazwy(JAN) == ["Kadry"] and karty() == []


@pytest.mark.parametrize(
    "prosba",
    [
        "zrób mi kogoś od urlopów, żeby każdy z naszych mógł pytać",
        "załóż specjalistę od premii dla zespołu",
        "a specialist for bonuses for the team",
        "załóż specjalistę Kadry dla zespołu, tylko kierownicy mają go widzieć",
    ],
)
def test_nierozstrzygniete_slowa_daja_karte_a_klikniecie_udostepnia(prosba):
    assert "wystarczy kliknąć" in zaloz(dm(prosba), zakres="zespol")
    assert nazwy(JAN) == [] and nazwy(OLA_DM, DM) == ["Kadry"]
    (sz,) = karty()
    assert "Pilnuj urlopów." in sz.podglad
    wynik = szkice.zatwierdz(sz.id, OSOBA, ZESPOL)
    assert "Kadry" in str(wynik) and nazwy(JAN) == ["Kadry"]


@pytest.mark.parametrize(
    "prosba",
    ["załóż specjalistę od premii dla zespołu, tylko do mojego wglądu", "zrób specjalistę, nikomu nie pokazuj"],
)
def test_zastrzezenie_wygrywa_i_nie_ma_karty(prosba):
    t = zaloz(dm(prosba), zakres="zespol")
    assert "zastrzegła" in t and nazwy(JAN) == [] and karty() == []


def test_prywatny_bez_prosby_o_zespol_nie_pyta():
    zaloz(dm("zrób mi specjalistę od urlopów"))
    assert karty() == [] and nazwy(OLA_DM, DM) == ["Kadry"]


def test_istniejacy_pyta_raz_a_inne_zmiany_wchodza_od_razu():
    zaloz(dm("zrób mi specjalistę od urlopów"))
    p = dm("niech inni też z niego korzystają")
    assert "wystarczy kliknąć" in zapisz(p, zakres="zespol")
    t = zapisz(p, zakres="zespol", rola="kadry i urlopy")
    assert "rola" in t and "wystarczy kliknąć" in t and len(karty()) == 1
    assert nazwy(JAN) == [] and specjalisci.widoczni(OLA_DM, DM)[0].rola == "kadry i urlopy"


def test_po_odmowie_zostaje_prywatny():
    zaloz(dm("zrób kogoś dla wszystkich od urlopów"), zakres="zespol")
    szkice.odrzuc(karty()[0].id, OSOBA)
    assert nazwy(JAN) == [] and nazwy(OLA_DM, DM) == ["Kadry"] and karty() == []


def test_usuniety_albo_zajety_przed_kliknieciem():
    p = dm("zrób kogoś dla ekipy")
    zaloz(p, zakres="zespol")
    zaloz(p, "Oferty", zakres="zespol")
    kadry, oferty = sorted(karty(), key=lambda sz: sz.id)
    zaloz(praca(JAN, None, "załóż specjalistę"), zakres="zespol")
    assert "innego specjalistę" in szkice.zatwierdz(kadry.id, OSOBA, ZESPOL).tekst
    specjalisci.usun(OLA_DM, next(y for y in specjalisci.widoczni(OLA_DM, DM) if y.nazwa == "Oferty"))
    assert "już tu nie ma" in szkice.zatwierdz(oferty.id, OSOBA, ZESPOL).tekst
    assert nazwy(JAN) == ["Kadry"]


def test_klika_tylko_osoba_ktorej_to_specjalista():
    zaloz(dm("zrób kogoś dla ekipy"), zakres="zespol")
    assert not szkice.zatwierdz(karty()[0].id, JAN.osoba, ZESPOL).ok and nazwy(JAN) == []


def test_stale_zadanie_nie_ma_kogo_zapytac():
    t = zaloz(dm(rutyna=7), zakres="zespol")
    assert "nie ma kogo zapytać" in t and karty() == [] and nazwy(JAN_DM, DM) == []


def test_slowo_specjalista_nie_otwiera_listy():
    assert not dla_zespolu.wprost("specjalista od premii dla zespołu", dla_zespolu.SPECJALISTA)
    assert not dla_zespolu.wprost("lista premii dla zespołu", dla_zespolu.SPECJALISTA)
