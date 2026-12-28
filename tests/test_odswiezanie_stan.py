"""Prawdziwy stan odświeżania w wynikach list i paneli: skąd, kiedy ostatnio, kiedy następnie albo jak to włączyć."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import listy, rutyny
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_listy import DM, JAN, KANAL, OLA, OLA_DM, baza, praca, uzyj  # noqa: F401
from tests.test_panele import FILTR, LICZBA, TABELA, ZAMOWIENIA, _uruchomione, sklep, sprzedaz, zapisz, zegar  # noqa: F401

NOWY = [{"Klient": "Zając", "Kwota": 5, "Data": "2026-12-10"}]


def zadanie(tresc="wpisz sprzedaż ze strony", kto="UOLA", prywatna=False):
    return rutyny.zaloz(
        wlasciciel=kto,
        gdzie=rutyny.Gdzie("slack", "T1", "C1", prywatna),
        tresc=tresc,
        pora=Pora(CODZIENNIE, 7),
        nazwa="Dane ze strony",
        strefa="Europe/Warsaw",
    )


def czytaj(p=None, **k):
    return uzyj(p or praca(OLA), "lista_czytaj", lista="Sprzedaż", **k)


def panel(p=None):
    return uzyj(p or praca(OLA), "panel_czytaj", panel="Sprzedaż")


def test_lista_bez_zadania_mowi_ze_sama_sie_nie_odswieza():
    nowa = sprzedaz()
    for t in (nowa, czytaj(), czytaj(zapytanie="SELECT count(*) FROM lista"), zapisz(filtry=[FILTR]), panel()):
        assert "NIE odświeża się sama" in t and "ostatnia zmiana" in t and "rutyna_zaloz" in t, t


def test_zadanie_ktore_zapisalo_na_liscie_jest_jej_zrodlem():
    nr = zadanie("sprawdź sklep")  # nazwy listy w treści nie ma
    sprzedaz()
    assert "uzyj" not in czytaj() and "Dane ze strony" not in czytaj()
    p = praca(OLA, rutyna=nr)
    assert "Odświeżanie" not in uzyj(p, "lista_zapisz", lista="Sprzedaż", wiersze=NOWY)
    _uruchomione(nr, datetime.now(UTC), "ok")
    t = czytaj()
    assert f"uzupełnia ją stałe zadanie „Dane ze strony” (nr {nr}): codziennie o 7:00; ostatnio udało się" in t
    assert "; następnie " in t and "NIE" not in t.split("Odświeżanie:")[1]
    t = zapisz(filtry=[FILTR])
    assert f"Wpisz {nr} w polu rutyna kafelka" in t
    assert "Wpisz" not in zapisz(kafelki=[LICZBA | {"rutyna": nr}])


@pytest.mark.parametrize(
    ("wynik", "pola", "czesc"),
    [
        ("blad", {}, "NIE wyszło"),
        ("ok", {"aktywna": False}, "jest wstrzymane, więc teraz NIE odświeża się; żeby je włączyć: rutyna_zmien, id "),
        ("bez_zmian", {}, "ostatnio udało się"),
    ],
)
def test_stan_zadania_wprost(wynik, pola, czesc):
    nr = zadanie()
    sprzedaz()
    assert "jeszcze ani razu nie ruszyło; następnie" in czytaj() and "wspomina o niej w treści" in czytaj()
    zapisz(kafelki=[LICZBA | {"rutyna": nr}], filtry=[FILTR])
    _uruchomione(nr, datetime.now(UTC) - timedelta(hours=1), wynik, **pola)
    assert czesc in panel() and "uzupełnia ją" in panel()


def test_podobne_slowo_to_nie_nazwa_listy():
    zadanie("wyślij odsprzedaż i sprzedażowe wyniki")
    sprzedaz()
    assert "NIE odświeża się sama" in czytaj()


def test_cudze_i_prywatne_zadanie_bez_nazwy_na_kanale():
    sprzedaz()
    nr = zadanie(prywatna=True)
    for p in (praca(JAN), praca(JAN, rutyna=nr)):
        assert "Dane ze strony" not in czytaj(p)
    uzyj(praca(OLA, rutyna=nr), "lista_zapisz", lista="Sprzedaż", wiersze=NOWY)
    t = czytaj(praca(JAN))
    assert "uzupełnia ją stałe zadanie innej osoby: codziennie o 7:00" in t and f"nr {nr}" not in t
    assert f"prywatne stałe zadanie nr {nr}" in czytaj() and "Dane ze strony" not in czytaj()
    assert "Dane ze strony" in czytaj(praca(OLA_DM, DM))


def test_baza_ma_ostatni_i_nastepny_odczyt(sklep):  # noqa: F811
    t = zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    stan = "baza „Sklep”: program czyta ją sam codziennie o 7:00; ostatnio 10.12.2026 o 10:00; następnie 11.12.2026 o 7:00."
    assert stan in t and stan in panel()


def test_zmiana_nazwy_listy_i_usuniecie():
    sprzedaz()
    zapisz(kafelki=[TABELA])
    uzyj(praca(OLA), "lista_zmien", lista="Sprzedaż", nazwa="Obrót")
    assert "lista „Obrót” NIE odświeża się" in panel()
    uzyj(praca(OLA), "lista_zmien", lista="Obrót", usun_liste=True)
    assert "odświeżają" not in panel() and listy.moje(OLA, KANAL) == []


def test_zadanie_czekajace_na_zmiane_pliku(tmp_path):
    (plik := tmp_path / "auta.csv").write_text("a")
    for prywatna in (False, True):
        nr = zadanie("przepisz na Sprzedaż", prywatna=prywatna)
        with sesja() as s:
            s.get(Rutyna, nr).warunek = json.dumps({"rodzaj": "plik", "sciezka": str(plik)})
            s.commit()
    sprzedaz()
    t = czytaj()
    assert "sprawdza codziennie o 7:00, uzupełnia tylko gdy zmieni się auta.csv; jeszcze ani razu" in t
    assert "uzupełnia tylko po zmianie, na którą czeka; jeszcze" in t and "; następne sprawdzenie " in t


@pytest.mark.parametrize("modul", ["listy", "panele", "dane", "karta_klienta"])
def test_modul_wstaje_sam(modul):
    """Program i test, które zaczynają od tego modułu, nie wpadają w pętlę importów."""
    subprocess.run([sys.executable, "-c", f"import openkamil.{modul}"], check=True)  # noqa: S603
