"""Karta zgody w każdym komunikatorze: najpierw treść, `**słowo**` jako pogrubienie, zdanie programu przy przyciskach."""

import json

import pytest

from openkamil import szkice, zgody
from openkamil.ai.api import _szkic_api
from openkamil.kanaly import karty_tekstowe, slack, slowa_kart, teams
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import wpis_na_kanal
from tests.test_zgody import baza  # noqa: F401

TRESC = "**Raport:** 3 nowe zamówienia"
ZDANIE = "„Wyślij i dalej bez pytania”: następne wpisy tego zadania na kanał na Slacku."


@pytest.fixture
def sz(baza):  # noqa: F811
    kanal = Miejsce("slack", "T1", "C0123ABCD", "")
    d = zgody.Decyzja(False, zgody.PYTA, "powód")
    karta = wpis_na_kanal.karta(
        7, kanal, Miejsce("slack", "T1", "D0123ABCD", ""), "U_ANIA", TRESC, (), watek="", wzmianka=None, decyzja=d,
        skad=frozenset(), en=False,
    )  # fmt: skip
    return szkice.szkic(karta.id)


def po_kolei(napis: str, *czesci: str) -> bool:
    miejsca = [napis.find(x) for x in czesci]
    return -1 not in miejsca and miejsca == sorted(miejsca)


def test_slack(sz):
    bloki = slack.bloki_karty(sz)
    napis = json.dumps(bloki, ensure_ascii=False)
    assert po_kolei(
        napis, "Raport:", "3 nowe zamówienia", ZDANIE, "Wyślij i dalej bez pytania", '"actions"'
    ) or po_kolei(napis, "Raport:", ZDANIE, "actions")
    assert "**" not in napis and napis.count(ZDANIE) == 1
    (cytat,) = [e for b in bloki for e in b.get("elements", []) if e.get("type") == "rich_text_quote"]
    assert cytat["elements"][0] == {"type": "text", "text": "Raport:", "style": {"bold": True}}


def test_teams(sz):
    karta = teams.karta_zgody(sz)
    napis = json.dumps(karta, ensure_ascii=False)
    assert po_kolei(napis, "Raport:", "3 nowe zamówienia", ZDANIE) and "**Raport" not in napis


def test_telegram_i_discord(sz):
    tekst = karty_tekstowe.karta_zgody(sz).tekst
    assert po_kolei(tekst, "Raport: 3 nowe zamówienia", ZDANIE, "Czeka 7 dni")


def test_aplikacja(sz):
    x = _szkic_api(sz)
    assert x.pogrub and x.podglad == f"{TRESC}\n\n{ZDANIE}"


def test_gwiazdki_zostaja_tam_gdzie_wlasnie_one_wyjda(sz):
    from dataclasses import replace

    plik = replace(sz, narzedzie="plik_dopisz")
    assert not slowa_kart.pogrubia(plik) and not _szkic_api(plik).pogrub
    assert "**Raport:**" in karty_tekstowe.karta_zgody(plik).tekst


def test_podpis_bez_tlumaczenia_jak_dziala_karta(sz):
    assert slowa_kart.podpis(sz) == f"Czeka 7 dni · szkic nr {sz.id}"
