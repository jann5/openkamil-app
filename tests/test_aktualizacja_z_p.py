"""Droga człowieka przez dwie aktualizacje: 1797714107 → p (22-12-p) → r. I co się stanie, gdy r trzeba wycofać.

Dane w `aktualizacja/dane-p.zip` podniósł do p i przepracował na nich dwa dni prawdziwy kod p (`aktualizacja/podnies.py`).
Powrót do p uruchamia jej kod z historii repo; płytka kopia repo (CI) go nie ma i tamte testy są pomijane."""

# ruff: noqa: S603 (stałe polecenia testu)
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.script import ScriptDirectory

from openkamil import config, dane_osoby, listy, pamiec, rutyny, specjalisci, szkice, zbieranie, zgody
from openkamil import kolejka as kol
from openkamil import przyczyna_startu as ps
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Tablica
from openkamil.pamiec import Gdzie
from openkamil.poczta import konta
from openkamil.przypomnienia_listy import Osoba, Zgoda
from openkamil.rutyny.pora import CODZIENNIE, POLSKA, Pora
from openkamil.tablica import Uklad
from tests.system import srodowisko
from tests.test_aktualizacja_danych import (
    REPO,
    Dane,
    Serwer,
    Swiat,
    _bez_terminow,
    _karty,
    kod_z_historii,
    linie,
    pliki,
    ubylo,
    wiersze,
)

pytestmark = pytest.mark.tylko_sqlite

OBRAZ = Path(__file__).parent / "aktualizacja" / "dane-p.zip"
P = "1e05a85"  # paczka 22-12-p, baza 0019
G = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
CZLOWIEKA = ("pamiec", "procedury", "rutyny", "szkice", "zgody", "zdarzenia_rozmowy", "wiadomosci_aplikacji", "listy")


@pytest.fixture
def dane(monkeypatch) -> Dane:
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    return Dane(config.ustawienia().katalog_danych, OBRAZ)


@pytest.fixture
def swiat(dane, monkeypatch):
    s = Swiat(dane, monkeypatch)
    yield s
    s.stop()
    kol._ustaw(None)


@pytest.fixture(scope="module")
def kod_p(tmp_path_factory) -> Path:
    return kod_z_historii(P, tmp_path_factory.mktemp("p"))


def _wersja(baza: Path) -> str:
    with sqlite3.connect(baza) as b:
        (w,) = b.execute("SELECT version_num FROM alembic_version").fetchone()
    b.close()
    return w


def _dopisek(dzien: int) -> list:
    """Zegar próby biegnie, dziennik działań ma prawdziwy: ta sama linia drugi raz „dziś” byłaby pominięta jako powtórka."""
    return [("plik_dopisz", {"plik": "proba.txt", "linia": f"dzień {dzien}", "zgoda_czlowieka": "Rób to bez pytania"})]


def test_migracje_maja_jeden_koniec():
    assert len(ScriptDirectory(str(REPO / "migrations")).get_heads()) == 1


# --- p → r ------------------------------------------------------------------------------------------------------------
def test_z_p_do_r_zostaje_kazdy_wiersz_plik_i_ustawienie(dane):
    assert _wersja(dane.baza) == "0019"
    assert [t for t in CZLOWIEKA if not dane.przed[t]] == []  # próba ma sens tylko na pełnych danych
    na_dysku = pliki(dane.katalog)
    migruj()
    po = wiersze(dane.baza)
    assert ubylo(dane.przed, po) == []
    assert {t: len(w) for t, w in dane.przed.items()} == {t: len(po[t]) for t in dane.przed}
    assert pliki(dane.katalog) == na_dysku
    for _ in range(2):  # drugi i trzeci start
        migruj()
        assert wiersze(dane.baza) == po and pliki(dane.katalog) == na_dysku

    fakty = [f.tekst for f in pamiec.fakty(G)]
    assert "Klient Zielony Dom płaci w 14 dni" in fakty and "Zielony Dom woli kontakt mailem" in fakty
    assert [p.nazwa for p in pamiec.procedury(G)] == ["Raport tygodniowy"]
    assert [x.nazwa for x in listy.moje(G)] == ["Reklamacje"]
    assert {z.rodzaj for z in zgody.lista(None)} >= {zgody.MAIL, zgody.SLACK_WPIS}
    assert dane_osoby.konto()["imie"] == "Ania"
    assert konta.haslo(konta.konto("biuro@test.local")) == "wymyslone-haslo"


def test_trzy_starty_r_niczego_nie_wysylaja_drugi_raz(dane, swiat):
    """p skończyła wszystko, co zaległe, więc r po starcie nie ma nic do powiedzenia."""
    assert linie(dane) == ["dzień"] * 2
    cisza = ([], [], len([w for w in dane.przed["wiadomosci_aplikacji"] if not w["odebrana"]]), 0)
    for _ in range(3):
        swiat.start()
        assert swiat.wyslane() == cisza
        assert linie(dane) == ["dzień"] * 2
    po = wiersze(dane.baza)
    assert ubylo({t: dane.przed[t] for t in CZLOWIEKA}, po) == []


def test_zadanie_zatwierdzone_w_p_dziala_w_r_bez_nowej_karty(dane, swiat):
    id_, karta = dane.rutyny["aplikacja"], dane.karty["zadanie"]
    swiat.start()
    zrobione = ["dzień"] * 2
    for dzien in (3, 4):
        swiat.wywolania = _dopisek(dzien)
        swiat.do_terminu(id_)
        zrobione.append(f"dzień {dzien}")
        assert linie(dane) == zrobione and _karty(id_) == [karta]
        swiat.start()
        assert linie(dane) == zrobione
    assert not szkice.zatwierdz(karta, "wlasciciel").ok  # dawna karta już swoje zrobiła
    with sesja() as s:
        r = s.get(Rutyna, id_)
        assert r.aktywna and r.wynik == "ok" and not r.bledy


def test_prawdziwy_serwer_r_wstaje_trzy_razy_na_danych_z_p(dane, tmp_path):
    _bez_terminow(dane)
    stany = []
    for _ in range(3):
        with Serwer(dane, tmp_path, REPO / "src") as s:
            assert s.wstal(), s.log.read_text()[-3000:]
        stany.append({t: w for t, w in wiersze(dane.baza).items() if t != "meta"})
    assert ubylo({t: dane.przed[t] for t in CZLOWIEKA}, stany[0]) == []
    assert {t: len(stany[0][t]) for t in CZLOWIEKA} == {t: len(dane.przed[t]) for t in CZLOWIEKA}
    assert stany[0] == stany[1] == stany[2]


def test_r_od_pustego_folderu(tmp_path):
    katalog = tmp_path / "nowe"
    pusty = SimpleNamespace(katalog=katalog, baza=katalog / "openkamil.db")
    stany = []
    for _ in range(2):
        with Serwer(pusty, tmp_path, REPO / "src") as s:
            assert s.wstal(), s.log.read_text()[-3000:]
        stany.append({t: w for t, w in wiersze(pusty.baza).items() if t != "meta"})
    assert _wersja(pusty.baza) == ScriptDirectory(str(REPO / "migrations")).get_current_head()
    assert stany[0] == stany[1]
    assert [
        t for t in ("rutyny", "zlecenia", "szkice", "zdarzenia_rozmowy", "wiadomosci_aplikacji") if stany[0][t]
    ] == []


# --- wycofanie r --------------------------------------------------------------------------------------------------------
def _praca_w_r(dane: Dane) -> dict[str, int]:
    """To, czego p nie zna: specjalista, pytanie do osób, przypomnienia z listy i żywa tablica."""
    migruj()
    specjalisci.zapisz(G, None, None, "Księgowość", zakres="zespol", rola="faktury", ikona="🧾")
    dokad = rutyny.Gdzie("slack", "T1", "D1", True)
    teraz, (lista,) = dane.kiedy, listy.moje(G)
    pytanie = zbieranie.zaloz(
        kto=G.autor and "slack:T1:UANIA",
        pyta="slack:T1:UANIA",
        gdzie=dokad,
        pytanie="Kto bierze dyżur?",
        opcje=[],
        osoby=[{"id": "UOLA", "imie": "Ola"}],
        pora=Pora(CODZIENNIE),
        strefa=POLSKA,
        start=teraz + timedelta(days=1),
        minuty=60,
        przypomnien=1,
        cel={},
        en=False,
    )
    uklad = Uklad(("Klient", "Kto"), osoba="Kto")
    zgoda = Zgoda(lista.id, uklad, (Osoba("UOLA", "Ola", ("ola",)),), 3, "UANIA")
    przypominanie = rutyny.zaloz(
        wlasciciel="UANIA",
        gdzie=dokad,
        tresc="Przypomnienia o reklamacjach",
        pora=Pora(CODZIENNIE),
        strefa=POLSKA,
        teraz=teraz,
        warunek=zgoda.json(),
    )
    with sesja() as s:
        s.add(
            Tablica(
                kanal="slack", zespol="T1", rozmowa="C1", wiadomosc="900.1", kto="slack:T1:UANIA", lista=lista.id,
                tytul="Reklamacje", widok=uklad.json(), strefa=POLSKA, stan="zywa",
            )
        )  # fmt: skip
    return {"pytanie": pytanie, "przypominanie": przypominanie}


def test_sama_p_na_danych_z_r_mowi_co_zrobic_i_niczego_nie_rusza(dane, tmp_path, kod_p):
    """Człowiek wgrał z powrotem p, albo wydaliśmy ją jako wycofanie bez migracji z r."""
    _praca_w_r(dane)
    _bez_terminow(dane)
    na_dysku = pliki(dane.katalog)
    for _ in range(2):
        with Serwer(dane, tmp_path, kod_p) as s:
            assert not s.wstal()
            assert s.p.returncode == ps.KODY["nowsze_dane"], s.log.read_text()[-3000:]
            assert ps.OPISY["nowsze_dane"] in s.log.read_text()
        assert wiersze(dane.baza) == dane.przed and pliki(dane.katalog) == na_dysku
    with Serwer(dane, tmp_path, REPO / "src") as s:  # wystarczy wgrać r z powrotem
        assert s.wstal(), s.log.read_text()[-3000:]
    assert ubylo({t: dane.przed[t] for t in CZLOWIEKA}, wiersze(dane.baza)) == []


# Kod p z jej własnymi pomocnikami prób: cztery dni pracy na danych z r. Na wyjściu to, co zobaczył człowiek.
DNI_W_P = """
import json, sys
from pathlib import Path
import pytest
from openkamil import config
from tests import conftest
from tests import test_aktualizacja_danych as t

meta = json.loads(sys.argv[1])
class Dane:
    katalog = config.ustawienia().katalog_danych
    baza = katalog / "openkamil.db"
    kiedy = t.datetime.fromisoformat(meta["kiedy"])
with pytest.MonkeyPatch.context() as m:
    s = t.Swiat(Dane, m)
    s.start()
    po_starcie = s.wyslane()
    s.start()
    drugi = s.wyslane()
    for wywolania in meta["dni"]:
        s.wywolania = wywolania
        for id_ in meta["ida"]:
            s.do_terminu(id_)
    s.stop()
print(json.dumps({"start": po_starcie, "drugi": drugi, "nowe": s.kanal.nowe, "wyslane": s.kanal.wyslane,
    "zlecenia": [z.tekst for z in s.wykonawca.zlecenia], "karty": t._karty(meta["ida"][0])}))
"""


def test_wycofanie_r_czyli_kod_p_z_migracjami_z_r_otwiera_dane_i_pracuje(dane, tmp_path, kod_p):
    """Jedyna droga wycofania, która działa u ludzi z r (WYDANIA.md): kod p, dołożone migracje z r, wyższy numer."""
    nowe = _praca_w_r(dane)
    przed = wiersze(dane.baza)
    wycofanie = tmp_path / "wycofanie"
    shutil.copytree(kod_p.parent, wycofanie, ignore=shutil.ignore_patterns("__pycache__"))
    for m in (REPO / "migrations" / "versions").glob("*.py"):
        cel = wycofanie / "migrations" / "versions" / m.name
        assert not cel.exists() or cel.read_text() == m.read_text(), m.name  # wydana migracja się nie zmienia
        shutil.copyfile(m, cel)
    ida = [dane.rutyny["aplikacja"], nowe["pytanie"], nowe["przypominanie"]]
    env = srodowisko(
        tmp_path,
        PYTHONPATH=os.pathsep.join((str(wycofanie / "src"), str(wycofanie))),
        PYTHONDONTWRITEBYTECODE="1",
        OPENKAMIL_NARZEDZIE_PROBNE="1",
        OPENKAMIL_KATALOG_DANYCH=str(dane.katalog),
        OPENKAMIL_BAZA_URL=f"sqlite:///{dane.baza}",
    )
    meta = json.dumps({"kiedy": dane.kiedy.isoformat(), "ida": ida, "dni": [_dopisek(d) for d in (3, 4, 5, 6)]})
    w = subprocess.run(
        [sys.executable, "-c", DNI_W_P, meta], env=env, cwd=wycofanie, capture_output=True, text=True, timeout=120
    )
    assert w.returncode == 0, w.stderr[-3000:]
    wynik = json.loads(w.stdout.splitlines()[-1])
    assert wynik["start"] == wynik["drugi"] and not wynik["start"][0] and not wynik["start"][1]
    assert wynik["karty"] == [dane.karty["zadanie"]]  # jedno „tak” z p dalej działa
    assert linie(dane) == ["dzień", "dzień", "dzień 3", "dzień 4", "dzień 5", "dzień 6"]
    assert not [z for z in wynik["zlecenia"] if "dyżur" in z or "reklamacjach" in z]  # zegar r to nie polecenie
    slowa = [t for _, t in wynik["nowe"] if "Nie znam tego warunku" in t]
    assert len(slowa) == 2 and all(
        "możesz wstrzymać" in t for t in slowa
    )  # po jednym zdaniu na zadanie, nie codziennie

    po = wiersze(dane.baza)
    stale = [t for t in przed if t not in ("rutyny", "meta")]
    assert ubylo({t: przed[t] for t in stale}, po) == []
    dawne = {dane.rutyny["zalegle"], dane.rutyny["przyszle"]}  # przypomnienia, które już przyszły, Kamil sprząta sam
    assert {w["id"] for w in przed["rutyny"]} - {w["id"] for w in po["rutyny"]} <= dawne
    migruj()  # a potem naprawione r widzi swoje rzeczy
    assert [x.nazwa for x in specjalisci.widoczni(G)] == ["Księgowość"]
    with sesja() as s:
        assert zbieranie.z_rutyny(s.get(Rutyna, nowe["pytanie"]))
