"""Nowe zobowiązanie pieniężne zawsze dostaje kartę, a sama wzmianka o cenie na kanale zespołu nigdy."""

import pytest

from openkamil import klasy_slowa, zgody
from openkamil.zgody import Dzialanie, Przycisk
from tests.test_zgody import baza  # noqa: F401

JAN = "slack:T1:U_JAN"
KANAL = "slack:T1:C1"

ZOBOWIAZUJE = [
    "Przyjmujemy ofertę na 4200 zł.",
    "Akceptuję warunki umowy, proszę o fakturę.",
    "Zamawiamy 10 krzeseł po 300 zł.",
    "Podpisujemy umowę z Nowakiem.",
    "Zapłacimy 500 zł do piątku.",
    "Dajemy dwuletnią gwarancję na sprzęt.",
    "Damy dwuletnią gwarancję.",
    "We accept your offer of $4,200.",
    "We'd like to order 10 chairs.",
    "We will pay the invoice on Friday.",
    "We offer a two-year guarantee.",
]
WZMIANKA = [
    "Oferta: 20 biletów po 35 zł za sztukę.",
    "Sprzedaż w grudniu: 49 915 zł, koszty 12 000 zł.",
    "Klient zaakceptował ofertę, umowa na 500 zł czeka na podpis.",
    "Faktura 12/2026 na 1200 zł jest opłacona.",
    "Nie przyjmujemy oferty na 4200 zł.",
    "Czy przyjmujemy ofertę na 4200 zł?",
    "The customer accepted the offer, $4,200 in total.",
    "Do we accept the offer of $4,200?",
    "Contract value: $500, signed yesterday.",
]


@pytest.mark.parametrize("tekst", ZOBOWIAZUJE)
def test_zobowiazuje(tekst):
    assert klasy_slowa.nowe_zobowiazanie(tekst)


@pytest.mark.parametrize("tekst", WZMIANKA)
def test_sama_wzmianka(tekst):
    assert not klasy_slowa.nowe_zobowiazanie(tekst)


def d(tresc: str, *, obcy: bool = False) -> Dzialanie:
    return Dzialanie(JAN, zgody.SLACK_WPIS, (KANAL,), tresc, obcy_czytaja=obcy)


def test_przycisk_dalej_bez_pytania_nie_obejmuje_nowego_zobowiazania(baza):  # noqa: F811
    zgody.udziel(d(ZOBOWIAZUJE[0]), Przycisk(JAN))  # nawet kliknięty na karcie z takim zobowiązaniem
    for tekst in WZMIANKA:
        assert zgody.ocen(d(tekst)).sam, tekst
    for tekst in ZOBOWIAZUJE:
        o = zgody.ocen(d(tekst))
        assert not o.sam and o.klasy == {zgody.NOWE_ZOBOWIAZANIE}, tekst
        assert "nowe zobowiązanie pieniężne" in o.powod


def test_gdy_czytaja_obcy_oferta_dalej_wymaga_zgody(baza):  # noqa: F811
    zgody.udziel(d("Raport: 3 zgłoszenia."), Przycisk(JAN))
    assert zgody.ocen(d(WZMIANKA[0])).sam and not zgody.ocen(d(WZMIANKA[0], obcy=True)).sam


def test_opis_modelu_moze_tylko_dolozyc_karte(baza):  # noqa: F811
    zgody.udziel(d("x"), Przycisk(JAN))
    from dataclasses import replace

    assert not zgody.ocen(replace(d("Wir nehmen das an."), opisane=frozenset({zgody.ZOBOWIAZANIE}))).sam
    assert not zgody.ocen(replace(d(ZOBOWIAZUJE[0]), opisane=frozenset())).sam
