"""Zlecenie sprzed odwołania dalej pracuje. Jego dawne słowa nie dają już zgody, żadną drogą, a karta działa dalej."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import narzedzia, zakres, zgody
from openkamil.decyzje import PYTAJ, WSZYSTKO, WYSYLKA
from openkamil.kanaly import slack_wpis
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import OFERTY, _kanaly, d, praca, zapisz  # noqa: F401

pytestmark = pytest.mark.usefixtures("zespol", "poczta")


SKLEP = "C0SKLEP01"


@pytest.fixture
def wyslane(monkeypatch):
    """Wysyłki, które by wyszły."""
    monkeypatch.setitem(slack_wpis._nazwy, OFERTY, "oferty")
    monkeypatch.setitem(slack_wpis._nazwy, SKLEP, "sklep")
    lista: list[str] = []
    dawne = [(n, n.wykonaj) for n in (narzedzia._po_nazwie(x[0]) for x in RODZAJE.values())]
    for n, _ in dawne:
        object.__setattr__(n, "wykonaj", lambda _p, _a, nazwa=n.nazwa: lista.append(nazwa) or "Wysłane.")
    yield lista
    for n, f in dawne:
        object.__setattr__(n, "wykonaj", f)


RODZAJE = {
    "wpis": (
        "slack_napisz",
        {"kanal": OFERTY, "tekst": "Cześć"},
        f"Wpisy na <#{OFERTY}|oferty> wysyłaj bez pytania",
        f"<#{OFERTY}>",
    ),
    "mail": (
        "poczta_wyslij",
        {"do": "ala@firma.pl", "temat": "Oferta", "tresc": "Dzień dobry"},
        "Maile na ala@firma.pl wysyłaj bez pytania",
        "ala@firma.pl",
    ),
}


def wyslij(p, rodzaj: str, **a) -> str:
    nazwa, pola, *_ = RODZAJE[rodzaj]
    return narzedzia._uruchom(p, narzedzia._po_nazwie(nazwa, p=p), {**pola, **a})


def starsze(rodzaj: str):
    return praca(RODZAJE[rodzaj][2], napisano=datetime.now(UTC) - timedelta(minutes=5))


def odwolaj() -> None:
    zapisz(praca("Nie, zawsze mnie pytaj", "2000.1"), d(PYTAJ, "zawsze mnie pytaj", WSZYSTKO, slowa_na_stale="zawsze"))


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_dawne_slowa_jako_zlecenie_nie_przechodza(rodzaj, wyslane):
    p = starsze(rodzaj)
    odwolaj()
    for _ in range(2):  # za pierwszym razem Kamil najpierw zapisuje, o co ma pytać
        wyslij(p, rodzaj, **{narzedzia.ZGODA: RODZAJE[rodzaj][2]})
        zapisz(p, nic=True)
        if p.szkice:
            break
    assert wyslane == [] and len(p.szkice) == 1


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_zgoda_na_zadanie_z_dawnych_slow_nie_powstaje_ani_nie_dziala(rodzaj, wyslane):
    p = starsze(rodzaj)
    odwolaj()
    pola = {"cytat": RODZAJE[rodzaj][2], "dzialania": [RODZAJE[rodzaj][0]], "komu": [RODZAJE[rodzaj][3]]}
    t, blad = narzedzia.wywolaj(p, "zadanie_zgoda", {**pola, "zastepuje": []})
    assert blad and "cofnęła w międzyczasie" in t
    wyslij(p, rodzaj)
    assert wyslane == [] and len(p.szkice) == 1


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_zgoda_na_zadanie_sprzed_odwolania_konczy_sie_w_pracujacym_zleceniu(rodzaj, wyslane):
    p = starsze(rodzaj)
    pola = {"cytat": RODZAJE[rodzaj][2], "dzialania": [RODZAJE[rodzaj][0]], "komu": [RODZAJE[rodzaj][3]]}
    _, blad = narzedzia.wywolaj(p, "zadanie_zgoda", {**pola, "zastepuje": []})
    assert not blad
    wyslij(p, rodzaj)
    assert len(wyslane) == 1 and not p.szkice
    odwolaj()
    wyslij(p, rodzaj, **({"tekst": "Drugi"} if rodzaj == "wpis" else {"temat": "Druga"}))
    assert len(wyslane) == 1 and len(p.szkice) == 1


def zadanie(p, rodzaj: str, **a) -> tuple[str, bool]:
    pola = {"cytat": RODZAJE[rodzaj][2], "dzialania": [RODZAJE[rodzaj][0]], "komu": [RODZAJE[rodzaj][3]]}
    return narzedzia.wywolaj(p, "zadanie_zgoda", {**pola, "zastepuje": [], **a})


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_nowa_zgoda_po_odwolaniu_dziala(rodzaj, wyslane):
    odwolaj()
    p = praca(RODZAJE[rodzaj][2], "3000.1")
    assert not zadanie(p, rodzaj)[1]
    wyslij(p, rodzaj)
    assert len(wyslane) == 1 and not p.szkice


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_zgoda_zatrzymana_przyciskiem_nie_wraca_z_tych_samych_slow(rodzaj, wyslane):
    p = starsze(rodzaj)
    assert not zadanie(p, rodzaj)[1]
    [z] = zakres.lista(p)
    assert zgody.cofnij(z.id, z.zgoda.kto)
    assert zadanie(p, rodzaj)[1]
    wyslij(p, rodzaj)
    assert wyslane == [] and zakres.lista(p) == []


def test_pozniejsza_prosba_o_co_innego_nie_odbiera_zgody(wyslane):
    p = starsze("mail")
    q = praca("O wpisy na #oferty zawsze pytaj", "2000.1")
    zapisz(q, d(PYTAJ, "O wpisy na #oferty zawsze pytaj", WYSYLKA, gdzie=[{"rodzaj": "kanal", "nazwa": "#oferty"}]))
    assert not zadanie(p, "mail")[1]
    wyslij(p, "mail")
    assert len(wyslane) == 1 and not p.szkice


def test_w_miejscu_z_pozniejsza_prosba_dalej_pyta(wyslane):
    """Zgoda na kilka kanałów zostaje, a o ten jeden, nazwany później, Kamil pyta."""
    slowa = f"Wpisy na <#{OFERTY}|oferty> i <#{SKLEP}|sklep> wysyłaj bez pytania"
    p = praca(slowa, napisano=datetime.now(UTC) - timedelta(minutes=5))
    q = praca("O wpisy na #oferty zawsze pytaj", "2000.1")
    zapisz(q, d(PYTAJ, "O wpisy na #oferty zawsze pytaj", WYSYLKA, gdzie=[{"rodzaj": "kanal", "nazwa": "#oferty"}]))
    assert not zadanie(p, "wpis", cytat=slowa, komu=[f"<#{OFERTY}>", f"<#{SKLEP}>"])[1]
    wyslij(p, "wpis")
    assert wyslane == [] and len(p.szkice) == 1
    wyslij(p, "wpis", kanal=SKLEP)
    assert len(wyslane) == 1


@pytest.mark.parametrize("rodzaj", RODZAJE)
def test_slowa_z_watku_sprzed_odwolania_tez_nie_daja_zgody(rodzaj, wyslane):
    """Nowa wiadomość w tym samym wątku nie odświeża zgody, którą osoba odwołała po drodze."""
    odwolaj()
    stara, nowa = RODZAJE[rodzaj][2], "Dopisz jeszcze jedno zdanie"
    p = praca(nowa, "3000.1")
    p.slowa = (nowa, "Nie, zawsze mnie pytaj", stara)
    p.wczesniejsze, p.slowa_na_start = p.slowa[1:], p.slowa
    assert zadanie(p, rodzaj)[1]
    p.slowa = (nowa, stara, "Nie, zawsze mnie pytaj")  # odwrotna kolejność: zgoda padła później
    assert not zadanie(p, rodzaj)[1]
