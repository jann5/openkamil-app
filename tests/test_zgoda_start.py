"""Wiadomość o pytaniu na starcie: program raz odsyła model po zapis, a gdy model nic nie zapisze, tylko zawęża zgody.
Nigdy nie tworzy zgody ze słów według wzoru i nie zatrzymuje samego czytania."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from openkamil import narzedzia, zasada_pytania, zgoda_start, zgody
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WYSYLKA
from openkamil.kanaly import slack_wpis
from tests.test_decyzje import KTO, C, komputer, ustal  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import SOC, _kanaly, d, karta, praca, zapisz  # noqa: F401

WPIS = {"kanal": C, "tekst": "Kawa jest gotowa."}


@pytest.fixture(autouse=True)
def poszlo(monkeypatch) -> list:
    wpisy: list = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda *a, **_k: wpisy.append(a) or "https://x.slack.com/1")
    zgoda_start._cofane.clear()
    yield wpisy
    zgoda_start._cofane.clear()


def bez_karty(watek: str) -> bool:
    """Zwykła praca w innym wątku pisze na #social: idzie sama czy staje na karcie."""
    p = praca("Ogarnij kawę w biurze", watek=watek)
    _zapis(p)
    return not p.szkice


def _zapis(p):
    return narzedzia.wywolaj(p, "slack_napisz", dict(WPIS))


def _wszystkie() -> list:
    return [z for z in zgody.lista(KTO) if not z.klasy or zgody.PYTAJ not in str(z.klasy)]


@pytest.mark.parametrize(
    "tekst",
    ["Od teraz pisz na #social bez pytania", "From now on post to #social without asking", "Nie pytaj mnie o wpisy"],
)
def test_ze_slow_wedlug_wzoru_nie_powstaje_zgoda(tekst):
    p = praca(tekst)
    assert "zgoda_zapisz" in zgoda_start.zauwaz(p)
    assert "Nic jeszcze nie zrobiono" in _zapis(p)[0]
    _zapis(p)
    assert p.szkice and not _wszystkie() and not bez_karty("2000.1")


@pytest.mark.parametrize(
    "tekst", ["Od teraz zawsze pytaj mnie przed wpisem", "From now on always ask me before posting"]
)
def test_najpierw_odsyla_raz_a_potem_samo_zaweza(tekst):
    ustal(NIE_PYTAJ, WYSYLKA, f"slack:T1:{C}")
    assert bez_karty("2000.1")
    p = praca(tekst, napisano=datetime.now(UTC))
    zgoda_start.zauwaz(p)
    wynik, _ = _zapis(p)
    assert not p.szkice and "Nic jeszcze nie zrobiono" in wynik and "zgoda_zapisz" in wynik
    wynik, _ = _zapis(p)
    assert "Nic jeszcze nie zrobiono" not in wynik
    assert p.szkice and not bez_karty("2000.2")


def test_czytanie_nie_czeka_na_zapis():
    p = praca("Od teraz zawsze pytaj mnie przed wpisem. Co mam dziś w planach?")
    zgoda_start.zauwaz(p)
    wynik, _ = narzedzia.wywolaj(p, "zgody_lista", {})
    assert "Nic jeszcze nie zrobiono" not in wynik and p.o_pytaniu


def test_nic_true_konczy_odsylanie():
    p = praca("Zawsze pytam klientów o termin, więc dopisz to do planu")
    zgoda_start.zauwaz(p)
    narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [], "nic": True})
    assert not p.o_pytaniu and "Nic jeszcze nie zrobiono" not in _zapis(p)[0]


def test_niezapisane_cofniecie_zatrzymuje_inne_prace_tej_osoby():
    p = praca("Cofam zgodę na wpisy")
    zgoda_start.zauwaz(p)
    inna = praca("Napisz na #social, że kawa", watek="3000.1")
    assert zgoda_start.pytac(inna) and not zgoda_start.pytac(p)
    zgoda_start.koniec(p)
    assert not zgoda_start.pytac(inna)


@pytest.mark.parametrize("jak", ["koniec", "odpowiedz"])
def test_praca_przerwana_przed_zapisem_i_tak_zaweza(jak):
    ustal(NIE_PYTAJ, WYSYLKA, f"slack:T1:{C}")
    p = praca("Od teraz zawsze pytaj mnie przed wpisem", napisano=datetime.now(UTC))
    zgoda_start.zauwaz(p)
    if jak == "koniec":
        zgoda_start.koniec(p)
    else:
        assert "Od teraz najpierw o to pytam" in zgoda_start.po_odpowiedzi(p, "Dobrze.")
        assert not zgoda_start.po_odpowiedzi(p, "Dobrze.")
    assert zasada_pytania.lista(KTO) and not bez_karty("2000.1")


def test_wznowiona_praca_nie_zapisuje_tego_samego_drugi_raz():
    tekst = "Od teraz pisz na #social bez pytania"
    p = praca(tekst, napisano=datetime.now(UTC))
    assert zgoda_start.zauwaz(p)
    zapisz(p, d(NIE_PYTAJ, "pisz na #social bez pytania", WYSYLKA, SOC))
    dalej = praca(tekst)  # bez czasu: to ta sama wiadomość po karcie albo po restarcie
    assert not zgoda_start.zauwaz(dalej) and dalej.napisano == p.napisano
    assert zgoda_start.zauwaz(praca(tekst, napisano=datetime.now(UTC)))  # osoba napisała to jeszcze raz


def test_dopisek_w_trakcie_tez_czeka_na_zapis():
    p = praca("Napisz na #social, że kawa")
    assert not zgoda_start.zauwaz(p)
    assert "zgoda_zapisz" in zgoda_start.zauwaz(p, "Stop, najpierw mnie pytaj")
    assert "Nic jeszcze nie zrobiono" in _zapis(p)[0]


@pytest.mark.parametrize(
    "tekst", ["Napisz na #social, że kawa", "Post to #social that coffee is ready", "Wyślij Ali raport"]
)
def test_zwykle_zlecenie_nie_ma_dodatkowego_kroku(tekst):
    p = praca(tekst)
    assert not zgoda_start.zauwaz(p) and not p.o_pytaniu


def test_pomocnik_i_stale_zadanie_nie_zapisuja_zgody():
    p = praca("Od teraz pisz na #social bez pytania")
    p.pomocnik = True
    assert not zgoda_start.zauwaz(p) and not _wszystkie()


def test_pytaj_zapisane_przez_model_dziala_od_razu():
    ustal(NIE_PYTAJ, WYSYLKA, f"slack:T1:{C}")
    p = praca("Na #social jednak pytaj", napisano=datetime.now(UTC))
    zgoda_start.zauwaz(p)
    zapisz(p, d(PYTAJ, "Na #social jednak pytaj", WYSYLKA, SOC))
    assert karta("kawa na social") and not p.o_pytaniu
