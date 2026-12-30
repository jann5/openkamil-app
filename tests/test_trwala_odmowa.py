"""„Nie wysyłaj już na ten kanał” kończy zgodę na to miejsce, dopóki ta sama osoba nie pozwoli od nowa."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import decyzje, narzedzia, trwala_odmowa
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WYSYLKA
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import wpis_na_kanal
from tests.test_decyzje import KTO, OFERTY, SOCIAL, C, komputer, postanowione, ustal  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import karta, kliknij, zadanie, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import SOC, d, zapisz


@pytest.fixture(autouse=True)
def _kanaly(monkeypatch):
    kanaly = [{"id": C, "name": "social"}, {"id": OFERTY, "name": "oferty"}]
    monkeypatch.setattr(slack_wpis, "kanaly_kamila", lambda _z: kanaly)


def napisz(slowa: str, rozmowa: str = C, kto: str = KTO, watek: str = "1900.1", **a) -> narzedzia.Praca:
    prywatna = rozmowa.startswith("D")
    g = Gdzie(WLASCICIEL, "slack:T1", autor=kto.rsplit(":", 1)[-1], prywatna=prywatna)
    m = Miejsce("slack", "T1", rozmowa, watek)
    return narzedzia.otworz(g, kto=kto, miejsce=m, slowa=(slowa,), zlecenie=watek, **a)[1]


def zapisane(kto: str = KTO) -> list[tuple[str, str, str]]:
    return [(w.decyzja, w.skutek, w.miejsce) for w in decyzje.czynne({kto})]


def sam(krok: str) -> bool:
    x = postanowione(krok)
    return x is not None and x.sam


@pytest.mark.parametrize(
    ("slowa", "rozmowa"),
    [
        ("nie wysyłaj już na ten kanał", C),
        ("Nigdy więcej tu nie pisz!", C),
        ("stop posting here", C),
        ("nie wysyłaj już nic na #social", "D1"),
        ("przestań pisać na #social", "D1"),
        ("don't post to #social anymore", "D1"),
        (f"nie wrzucaj już nic na <#{C}|social>", OFERTY),
    ],
)
def test_konczy_zgode_na_ten_kanal_i_tylko_na_ten(slowa, rozmowa):
    ustal(NIE_PYTAJ, WYSYLKA)
    assert sam("kawa na social") and sam("kawa na oferty")
    p = napisz(slowa, rozmowa)
    assert (PYTAJ, WYSYLKA, SOCIAL) in zapisane()
    assert "#social" in p.nota_zgod and "zapisane" in p.nota_zgod
    assert not sam("kawa na social") and sam("kawa na oferty") and sam("mail do Ali")


@pytest.mark.parametrize(
    "slowa",
    [
        "nie wysyłaj",
        "nie wysyłaj tego na #social",
        "nie wysyłaj już dziś na #social",
        "nie wrzucaj tu więcej niż 3 wpisy",
        "nie pisz już na #social po angielsku",
        "Napisz na #oferty: „nie wysyłaj już na #social”",
        "Napisz na #oferty, że na #social już nie wysyłamy paczek",
        "Czy mam już nie wysyłać na #social?",
        "we never post here again",
    ],
)
def test_jednorazowe_slowa_i_cudza_tresc_niczego_nie_zapisuja(slowa):
    assert not trwala_odmowa.jest(slowa)
    napisz(slowa)
    assert zapisane() == []


def test_wpis_stalego_zadania_czeka_na_karcie_a_klikniecie_pozwala_od_nowa(zespol):  # noqa: F811
    zadanie()
    zespol.gra(lambda *_: "Raport 1")
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == ["Raport 1"]
    napisz("nie wysyłaj już na ten kanał")
    for n in (1, 2):
        zespol.gra(lambda *_, n=n: f"Raport {n + 1}")
        dzien(zespol, n)
    assert zespol.kanal.w_rozmowie(C) == ["Raport 1"]
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    zespol.gra(lambda *_: "Raport 4")
    dzien(zespol, 3)
    assert zespol.kanal.w_rozmowie(C) == ["Raport 1", "Raport 3", "Raport 4"]


def test_nowe_stale_zadanie_na_ten_kanal_to_nowa_zgoda(zespol):  # noqa: F811
    napisz("nie wysyłaj już na #social", "D1")
    zadanie()
    zespol.gra(lambda *_: "Raport")
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == ["Raport"]


def test_slowa_dopisane_w_trakcie_stalego_zadania_tez_sa_na_stale(zespol):  # noqa: F811
    zadanie()

    def praca(p, _):
        assert "zapisane" in narzedzia.nowe_slowa(p, ["nie wysyłaj już na #social"])
        return "Raport"

    zespol.gra(praca)
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [] and (PYTAJ, WYSYLKA, SOCIAL) in zapisane()


def test_ta_sama_osoba_pozwala_od_nowa_slowami():
    napisz("nie wysyłaj już na #social", "D1")
    assert not sam("kawa na social")
    slowa = "Od teraz na #social pisz znów bez pytania"
    p = napisz(slowa, "D1", watek="1900.2")
    zapisz(p, d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Od teraz"))
    assert sam("kawa na social")


def test_starsze_slowa_nie_cofaja_nowszej_zgody():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    p = napisz("nie wysyłaj już na #social", "D1", napisano=datetime.now(UTC) - timedelta(hours=1))
    assert p.cofniete_zgody == [] and sam("kawa na social")


def test_inna_osoba_i_gosc_nie_ruszaja_cudzej_zgody():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    napisz("nie wysyłaj już na ten kanał", kto="slack:T1:U_OBCY")
    assert sam("kawa na social")


@pytest.mark.parametrize("slowa", ["nie wysyłaj już na ten kanał", "nie wysyłaj już na #nieznany"])
def test_gdy_miejsca_nie_widac_zapisuje_model(slowa):
    p = napisz(slowa, "D1")
    assert zapisane() == [] and "zgoda_zapisz" in p.nota_zgod


def test_odmowa_z_dopowiedzeniem_model_a_gdy_nie_zapisze_program():
    from openkamil import zgoda_start

    p = napisz("nie wrzucaj tu więcej raportów")
    assert zapisane() == [] and "zgoda_zapisz" in p.nota_zgod
    assert "#social" in zgoda_start.po_odpowiedzi(p, "Jasne.")
    assert (PYTAJ, WYSYLKA, SOCIAL) in zapisane()


def test_mail_do_nazwanego_adresu():
    ustal(NIE_PYTAJ, WYSYLKA)
    napisz("nie wysyłaj już maili do ala@firma.pl", "D1")
    assert not sam("mail do Ali") and sam("mail do Oli")


def test_reszta_wiadomosci_dalej_idzie_do_modelu():
    p = napisz("Nie wysyłaj już na #social. Na #oferty pisz bez pytania.", "D1")
    assert (PYTAJ, WYSYLKA, SOCIAL) in zapisane() and "zgoda_zapisz" in p.nota_zgod


def test_przywroc_zgody_oddaje_to_co_bylo():
    ustal(NIE_PYTAJ, WYSYLKA, SOCIAL)
    napisz("nie wysyłaj już na #social", "D1")
    assert not sam("kawa na social")
    napisz("przywróć zgody", "D1", watek="1900.3")
    assert sam("kawa na social")
