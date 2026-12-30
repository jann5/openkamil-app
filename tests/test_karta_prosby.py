"""Karta z prośby osoby: mówi, z której, i jednym kliknięciem ją kończy albo przywraca odwołaną zgodę."""

from __future__ import annotations

import pytest

from openkamil import decyzje, karta_prosby, narzedzia, szkice, zasada_pytania
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WSZYSTKO, WYSYLKA, ZMIANA
from openkamil.jezyk_okna import wersja
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_decyzje import KROKI, KTO, SOCIAL, C, komputer, ustal  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401


@pytest.fixture(autouse=True)
def poszlo(monkeypatch) -> list[str]:
    wyslane: list[str] = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda *a, **k: wyslane.append(str(a)) or "Wysłane.")
    return wyslane


def zrob(nazwa: str = "kawa na social", slowa: str = "wrzuć na #social, że kawa jest gotowa", watek: str = "1900.1"):
    n, a = KROKI[nazwa]()
    g = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA", prywatna=nazwa == "terminal")
    p = narzedzia.otworz(g, kto=KTO, miejsce=Miejsce("slack", "T1", C, watek), slowa=(slowa,), zlecenie=watek)[1]
    wynik = narzedzia.wywolaj(p, n, a)
    return p, wynik


def karta(*a, **k) -> szkice.WidokSzkicu | None:
    p, _ = zrob(*a, **k)
    return szkice.szkic(p.szkice[-1]) if p.szkice else None


def test_karta_mowi_z_ktorej_prosby_pyta_i_ja_konczy():
    ustal(NIE_PYTAJ, WYSYLKA, "slack:", cytat="wpisy bez pytania")
    ustal(PYTAJ, WYSYLKA, SOCIAL, cytat="na #social zawsze mnie pytaj")
    sz = karta()
    assert "Pytam, bo prosisz, żeby o to pytać: „na #social zawsze mnie pytaj”." in sz.dopisek
    assert not sz.podglad.startswith("Pytam")
    assert [k for k, _ in sz.wybory] == [karta_prosby.KONIEC, karta_prosby.TERAZ]
    r = szkice.zatwierdz(sz.id, KTO, wroc=False, wybor=karta_prosby.KONIEC)
    assert r.ok and "nie obowiązuje" in r.tekst
    assert karta(watek="1900.2") is None  # działa szersza zgoda, której osoba nie odwołała


def test_zwykle_zatwierdz_zostawia_prosbe():
    ustal(PYTAJ, WYSYLKA, SOCIAL, cytat="na #social zawsze mnie pytaj")
    assert szkice.zatwierdz(karta().id, KTO, wroc=False).ok
    assert karta(watek="1900.2") is not None


def test_jedno_klikniecie_przywraca_odwolana_zgode():
    zgoda = ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, cytat="na #social pisz bez pytania")
    decyzje.cofnij(zgoda.id, KTO, decyzje.ODWOLANIE, "jednak pytaj")
    sz = karta()
    assert "zgoda dla tego miejsca jest odwołana" in sz.podglad and "jednak pytaj" in sz.podglad
    assert sz.wybory[0][0] == karta_prosby.PRZYWROC
    r = szkice.zatwierdz(sz.id, KTO, wroc=False, wybor=karta_prosby.PRZYWROC)
    assert r.ok and "Zgoda wróciła" in r.tekst
    assert karta(watek="1900.2") is None


def test_koniec_prosby_nie_wlacza_po_cichu_starszej_zgody():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL, cytat="na #social pisz bez pytania")
    ustal(PYTAJ, WYSYLKA, SOCIAL, cytat="na #social zawsze mnie pytaj")
    szkice.zatwierdz(karta().id, KTO, wroc=False, wybor=karta_prosby.KONIEC)
    assert decyzje.czynne() == []


def test_prosby_zespolu_osoba_nie_konczy_kliknieciem():
    ustal(PYTAJ, WYSYLKA, SOCIAL, kto="slack:T1", udzielil="slack:T1:U_SZEF", cytat="przed wpisem pytajcie")
    sz = karta()
    assert sz is not None and karta_prosby.KONIEC not in [k for k, _ in sz.wybory]


def test_dawna_prosbe_tez_konczy_jedno_klikniecie():
    x = zasada_pytania.zasady("Zawsze pytaj mnie przed wpisem na #social")[0]
    assert zasada_pytania.zapisz(KTO, x, "w") is not None
    sz = karta()
    assert "Zawsze pytaj mnie przed wpisem na #social" in sz.podglad
    szkice.zatwierdz(sz.id, KTO, wroc=False, wybor=karta_prosby.KONIEC)
    assert zasada_pytania.jej(KTO) == []


@pytest.mark.parametrize("nazwa", ["mail do Ali", "terminal"])
def test_dziala_tak_samo_w_innych_narzedziach(nazwa):
    ustal(PYTAJ, WYSYLKA if nazwa == "mail do Ali" else ZMIANA, cytat="najpierw mnie pytaj")
    p, w = zrob(nazwa, "zajmij się tym")
    assert p.szkice, w
    sz = szkice.szkic(p.szkice[-1])
    assert "najpierw mnie pytaj" in sz.podglad and sz.wybory[0][0] == karta_prosby.KONIEC


def test_wspolna_karta_mowi_o_prosbie_raz():
    ustal(PYTAJ, WSZYSTKO, cytat="o wszystko pytaj")
    g = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    p = narzedzia.otworz(
        g, kto=KTO, miejsce=Miejsce("slack", "T1", C, "1.1"), slowa=("napisz do Ali i Oli",), zlecenie="1.1"
    )[1]
    for x in ("mail do Ali", "mail do Oli"):
        n, a = KROKI[x]()
        narzedzia.wywolaj(p, n, a)
    assert len(p.szkice) == 1
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.count("Pytam, bo") == 1 and sz.wybory[0][0] == karta_prosby.KONIEC


def test_przyciski_po_angielsku():
    znak = karta_prosby._pola(
        "d1", decyzje.powod_pytania(decyzje.Wpis(KTO, WYSYLKA, SOCIAL, PYTAJ, cytat="ask me"), KTO), False
    )
    x = karta_prosby.z_wyborem(szkice.Podglad("t", "tekst"), [{"argumenty": {karta_prosby.KLUCZ: znak}}])
    assert wersja(x.wybory[0][1], True) == "Approve and end this request"
    assert wersja(x.dopisek, True).startswith("I’m asking because you asked me to check with you about this: “ask me”")
