"""„Dziś też” przy stałym zadaniu bez pytania: godzina i zgoda są już ustalone, więc nie ma drugiej karty."""

from __future__ import annotations

from datetime import timedelta

import pytest

from openkamil import rutyny, szkice, wysylka_pozniej
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rutyny import narzedzia_rutyn
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import RANO, bez_sieci, kamil, zrob  # noqa: F401
from tests.test_wpis_na_kanal import C, zadanie, zespol  # noqa: F401
from tests.test_zakres_wpis import ZWYKLY, rozmowa, zgodz

ZGODA = "wrzucaj to codziennie o 9 sam, bez pytania mnie"


@pytest.fixture
def umowione(zespol, monkeypatch):  # noqa: F811
    """Siódma rano, a zadanie na 8:52 ma zgodę z tej rozmowy."""
    teraz = RANO - timedelta(hours=2)
    monkeypatch.setattr(wysylka_pozniej, "_teraz", lambda: teraz)
    monkeypatch.setattr(narzedzia_rutyn, "strefa_osoby", lambda _p: "Europe/Warsaw")
    id_ = zadanie(zgoda=False)
    with sesja() as s:  # godzina, której nie da się zgadnąć ze słów „dziś też”
        s.get(Rutyna, id_).pora = Pora(CODZIENNIE, 8, 52).json()
    zgodz(rozmowa(ZGODA), ZGODA, id_)
    zespol.id_, zespol.dzis = id_, teraz.astimezone(narzedzia_rutyn.strefa_tz("Europe/Warsaw")).date()
    return zespol


def napisz(slowa: str, dzien, godzina: str = "08:52", kanal: str = f"<#{C}>") -> tuple[str, list[str]]:
    p = rozmowa(slowa, wczesniejsze=("dobrze",))
    wynik, blad = zrob(p, "slack_napisz", kanal=kanal, tekst=ZWYKLY, wyslij_o=f"{dzien.isoformat()} {godzina}")
    assert not blad, wynik
    return wynik, [szkice.szkic(x).stan for x in p.szkice if szkice.szkic(x).stan == szkice.CZEKA]


@pytest.mark.parametrize("slowa", ["Dziś też", "tak, dzisiaj również", "today too", "wrzuć"])
def test_godzina_zadania_ze_zgoda_nie_daje_karty(umowione, slowa):
    wynik, karty = napisz(slowa, umowione.dzis)
    assert karty == [] and "wyjdzie" in wynik


def test_inny_dzien_ze_slow_tez(umowione):
    assert napisz("jutro też", umowione.dzis + timedelta(days=1))[1] == []


@pytest.mark.parametrize(
    ("slowa", "dni", "godzina"),
    [("Dziś też", 0, "11:20"), ("Dziś też", 1, "08:52"), ("wrzuć", 2, "08:52")],
    ids=["godzina modelu", "nie ten dzien", "dzien modelu"],
)
def test_czego_osoba_nie_ustalila_to_widzi_na_karcie(umowione, slowa, dni, godzina):
    assert napisz(slowa, umowione.dzis + timedelta(days=dni), godzina)[1] == [szkice.CZEKA]


def test_bez_zgody_albo_na_inny_kanal_dalej_karta(umowione):
    assert napisz("Dziś też", umowione.dzis, kanal="<#C0INNY0001>")[1] == [szkice.CZEKA]
    rutyny.wstrzymaj(umowione.id_)
    assert napisz("Dziś też", umowione.dzis)[1] == [szkice.CZEKA]
