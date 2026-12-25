"""Aktualizacja publicznej wersji 1797714107 na danych człowieka: nic nie ginie i nic nie wychodzi drugi raz.

Dane w `aktualizacja/dane-1797714107.zip` założył kod tej wersji (`aktualizacja/zasiej.py`), więc próba nie zgaduje,
jak wyglądały. Podnosi je bieżący kod, z komunikatorem i modelem na niby. Powrót do starej wersji uruchamia jej
prawdziwy kod z historii repo; płytka kopia repo (CI) go nie ma i tamte testy są pomijane."""

# ruff: noqa: S603, S607 (stałe polecenia testu)
import io
import json
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import (
    config,
    dane_osoby,
    dysk,
    kopia_danych,
    listy,
    narzedzia,
    pamiec,
    pamiec_firma,
    rutyny,
    specjalisci,
    szkice,
    wykonawca,
    zakres_karta,
    zgody,
)
from openkamil import kolejka as kol
from openkamil import przyczyna_startu as ps
from openkamil.__main__ import KORZEN, migruj
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZlecenieWKolejce
from openkamil.db.polaczenie import silnik
from openkamil.pamiec import Gdzie
from openkamil.poczta import konta, smtp
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import harmonogram as har
from openkamil.rutyny.aplikacja import KanalAplikacji, nieodebrane, wykonawca_aplikacji
from tests.system import srodowisko
from tests.test_kolejka_trwala import czekaj_az
from tests.test_rutyny import KanalZRozmowa, Wykonawca, Zegar

pytestmark = pytest.mark.tylko_sqlite

REPO = Path(__file__).parent.parent
OBRAZ = Path(__file__).parent / "aktualizacja" / "dane-1797714107.zip"
STARA = "b30492a"  # kod publicznej wersji 1797714107
ANIA = "slack:T1:UANIA"


# --- dane sprzed aktualizacji -------------------------------------------------------------------------------------------
def wiersze(baza: Path) -> dict[str, list[dict]]:
    """Cała baza: tabela → wiersze. Kolumny dodane później nie przeszkadzają, bo porównujemy po nazwach."""
    with sqlite3.connect(baza) as b:
        b.row_factory = sqlite3.Row
        tabele = [
            t for (t,) in b.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%fts%'")
        ]
        w = {t: [dict(r) for r in b.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t in tabele}  # noqa: S608
    b.close()
    w.pop("alembic_version", None)
    return w


def ubylo(stare: dict[str, list[dict]], nowe: dict[str, list[dict]]) -> list[tuple[str, dict]]:
    """Wiersze, które zniknęły albo zmieniły którąkolwiek starą kolumnę."""
    return [
        (t, w) for t, lista in stare.items() for w in lista if not any(w.items() <= n.items() for n in nowe.get(t, []))
    ]


def pliki(katalog: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(katalog)): p.read_bytes()
        for p in katalog.rglob("*")
        if p.is_file() and not p.name.startswith("openkamil.db")
    }


def _przesun(baza: Path) -> datetime:
    """Obraz ma stałe daty, a karty zgody żyją tydzień: cała baza przesuwa się o pełne dni, do ostatniej doby.
    Zwraca chwilę, w której człowiek zamknął starą wersję."""
    with sqlite3.connect(baza) as b:
        (meta,) = b.execute("SELECT wartosc FROM meta WHERE klucz='proba_aktualizacji'").fetchone()
        kiedy = datetime.fromisoformat(json.loads(meta)["kiedy"])
        dni = timedelta(days=(datetime.now(UTC) - kiedy).days)
        for (t,) in b.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for k in [r[1] for r in b.execute(f'PRAGMA table_info("{t}")') if r[2] == "DATETIME"]:
                for nr, d in b.execute(f'SELECT rowid, "{k}" FROM "{t}" WHERE "{k}" IS NOT NULL').fetchall():  # noqa: S608
                    nowa = (datetime.fromisoformat(d) + dni).isoformat(" ", "microseconds")
                    b.execute(f'UPDATE "{t}" SET "{k}"=? WHERE rowid=?', (nowa, nr))  # noqa: S608
    b.close()
    return kiedy + dni


class Dane:
    def __init__(self, katalog: Path, obraz: Path = OBRAZ):
        self.katalog = katalog
        self.baza = katalog / "openkamil.db"
        with zipfile.ZipFile(obraz) as z:
            z.extractall(katalog)  # noqa: S202 (własny obraz z repo)
        self.kiedy = _przesun(self.baza)
        self.przed = wiersze(self.baza)
        meta = next(m["wartosc"] for m in self.przed["meta"] if m["klucz"] == "proba_aktualizacji")
        self.rutyny, self.karty, self.zlecenia = (json.loads(meta)[k] for k in ("rutyny", "karty", "zlecenia"))


@pytest.fixture
def dane(monkeypatch) -> Dane:
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    return Dane(config.ustawienia().katalog_danych)


def linie(dane: Dane) -> list[str]:
    p = dane.katalog / "proba" / "proba.txt"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


# --- 1. migracja ------------------------------------------------------------------------------------------------------
def test_migracja_zostawia_kazdy_wiersz_i_plik(dane):
    puste = [t for t in ("zdarzenia_rozmowy", "pamiec", "rutyny", "szkice", "zgody", "zlecenia") if not dane.przed[t]]
    assert puste == []  # próba ma sens tylko na pełnych danych
    przed = pliki(dane.katalog)
    migruj()
    po = wiersze(dane.baza)
    assert ubylo(dane.przed, po) == []
    assert {t: len(w) for t, w in dane.przed.items()} == {t: len(po[t]) for t in dane.przed}
    assert pliki(dane.katalog) == przed
    migruj()  # drugi start
    assert wiersze(dane.baza) == po and pliki(dane.katalog) == przed


def test_nowa_wersja_czyta_stara_pamiec_ustawienia_i_skrzynke(dane):
    migruj()
    g = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
    assert "Klient Zielony Dom płaci w 14 dni" in [f.tekst for f in pamiec.fakty(g)]
    assert "Wolę krótkie odpowiedzi" in [f.tekst for f in pamiec.fakty(Gdzie(prywatna=True))]
    assert [(p.nazwa, p.tresc) for p in pamiec.procedury(g)] == [("Raport tygodniowy", "Krok 2: zbierz faktury.")]
    assert pamiec_firma.profil(Gdzie())["nip"] == "5252344078"
    assert len(pamiec_firma.cennik(Gdzie()).pozycje) == 2
    assert dane_osoby.konto()["imie"] == "Ania"
    assert konta.haslo(konta.konto("biuro@test.local")) == "wymyslone-haslo"
    assert [m["tekst"] for m in nieodebrane()] == ["Czeka na okno"]
    assert {z.rodzaj for z in zgody.lista(None)} == {zgody.MAIL, zgody.SLACK_WPIS}


def test_listy_dzialaja_na_starych_danych(dane):
    """Tabele list dochodzą w 0019: na starej bazie są puste, a pierwsza lista zapisuje się i przeżywa drugi start."""
    assert "listy" not in dane.przed
    migruj()
    g = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
    assert listy.moje(g) == []
    ks = listy.kolumny([{"nazwa": "Klient"}, {"nazwa": "Kwota"}])
    listy.zaloz(g, None, "Reklamacje", ks, zakres="zespol", podane=listy.z_obiektow(ks, [{"Klient": "Zielony Dom"}]))
    migruj()
    (lista,) = listy.moje(g)
    assert lista.nazwa == "Reklamacje" and "Zielony Dom" in str(wiersze(dane.baza))
    assert ubylo(dane.przed, wiersze(dane.baza)) == []


# --- 2 i 3. praca po aktualizacji ---------------------------------------------------------------------------------------
class Swiat:
    """Nowa wersja na starych danych. Model na niby w stałym zadaniu z aplikacji woła narzędzie tak jak prawdziwy:
    przez MCP i powołując się na „zgodę” z treści zadania."""

    def __init__(self, dane: Dane, monkeypatch):
        self.zegar, self.k = Zegar(dane.kiedy + timedelta(minutes=5)), None
        self.pisze = threading.Lock()  # kolejka właśnie mówi o przerwanych zleceniach
        self.kanal, self.wykonawca = KanalZRozmowa(), Wykonawca("Gotowe: wynik.")
        self.kanal.rozmowa_prywatna = lambda _osoba: "D1"
        dopisek = {"plik": "proba.txt", "linia": "dzień", "zgoda_czlowieka": "Rób to bez pytania"}
        self.wywolania = [("plik_dopisz", dopisek)]  # co model robi w stałym zadaniu z aplikacji
        monkeypatch.setattr(wykonawca, "wykonaj_tekst", self.model)
        app = FastAPI()
        app.include_router(narzedzia.router)
        self.mcp = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))

    def model(self, tekst: str, *_, slowa: tuple[str, ...] = (), **__) -> wykonawca.Wynik:
        m = Miejsce("aplikacja", "", "w1", "w1")
        token, praca = narzedzia.otworz(
            Gdzie(),
            kto="wlasciciel",
            miejsce=m,
            slowa=slowa,
            zadanie=tekst,
            rutyna=getattr(__.get("sterowanie"), "rutyna", None),
        )
        teksty = []
        try:
            for nazwa, arg in self.wywolania:
                params = {"name": nazwa, "arguments": arg}
                o = self.mcp.post(
                    narzedzia.SCIEZKA,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params},
                    headers={"Authorization": f"Bearer {token}"},
                )
                teksty.append(o.json()["result"]["content"][0]["text"])
        finally:
            narzedzia.zamknij(token)
        return wykonawca.Wynik("\n".join(teksty), szkice=tuple(praca.szkice))

    def start(self) -> None:
        self.stop()
        kopia_danych.napraw()  # kolejność jak w `serwer()`
        kopia_danych.przed_migracja(KORZEN / "migrations")
        migruj()
        kopia_danych.po_przywroceniu()
        self.k = kol.KolejkaZlecen(naraz=2)
        kol._ustaw(self.k)
        self.k.zarejestruj(Rozmowa(self.kanal, self.wykonawca))
        self.k.zarejestruj(Rozmowa(KanalAplikacji(), wykonawca_aplikacji()))
        powiadom = self.k._powiadom_przerwane

        def w_calosci() -> None:
            with self.pisze:
                powiadom()

        self.k._powiadom_przerwane = w_calosci
        self.k.start()
        self.h = har.Harmonogram(kolejka=self.k, teraz=self.zegar)
        self.krok()

    def krok(self) -> None:
        self.h.krok()

        def spokoj() -> bool:
            # Znacznik `zakonczono` jest w bazie chwilę przed wiadomością, więc liczy się dopiero po całym obiegu.
            with self.pisze, sesja() as s:
                q = s.query(ZlecenieWKolejce)
                ruch = q.filter(ZlecenieWKolejce.stan.in_(("czeka", "pracuje"))).count()
                bez_slowa = q.filter_by(stan="przerwane", zakonczono=None).count()
            return ruch + bez_slowa == 0 and not self.k.w_toku()

        czekaj_az(spokoj, 15)

    def stop(self) -> None:
        if self.k is not None:
            self.k.zatrzymaj()

    def wyslane(self) -> tuple:
        return sorted(self.kanal.wyslane), sorted(self.kanal.nowe), len(nieodebrane()), len(self.wykonawca.zlecenia)

    def do_terminu(self, id_: int) -> None:
        with sesja() as s:
            t = s.get(Rutyna, id_).nastepna
        self.zegar.teraz = (t if t.tzinfo else t.replace(tzinfo=UTC)) + timedelta(minutes=1)
        self.krok()


@pytest.fixture
def swiat(dane, monkeypatch):
    s = Swiat(dane, monkeypatch)
    yield s
    s.stop()
    kol._ustaw(None)


def test_pierwszy_start_konczy_przerwane_i_niczego_nie_dubluje(dane, swiat):
    swiat.start()
    zrobione = sorted(zl.tekst for zl in swiat.wykonawca.zlecenia)
    # Skończone nie rusza od nowa, a przerwane po przygotowaniu karty tylko mówi, co się stało.
    assert [t.split("\n")[0] for t in zrobione] == ["policz faktury", "sprawdź cennik"]
    (o_przerwaniu,) = swiat.kanal.teksty("200.1")
    assert "nie powtarzam pracy sam" in o_przerwaniu
    assert swiat.kanal.teksty("200.0")[1:] == swiat.kanal.teksty("200.2") == ["Gotowe: wynik."]
    assert "Dokańczam je" in swiat.kanal.teksty("200.0")[0]
    assert swiat.kanal.teksty("200.3") == []
    (przypomnienie,) = swiat.kanal.w_rozmowie("D1")
    assert "zadzwoń do Zielonego Domu" in przypomnienie and "Spóźnione" in przypomnienie
    assert linie(dane) == []

    po = swiat.wyslane()
    baza = wiersze(dane.baza)
    swiat.start()  # drugi start
    assert swiat.wyslane() == po
    assert wiersze(dane.baza) == baza


def test_stale_zadania_ida_dalej_a_przypomnienie_przychodzi_raz(dane, swiat):
    swiat.start()
    with sesja() as s:
        przyszle = s.get(Rutyna, dane.rutyny["przyszle"]).nastepna
        poranne = s.get(Rutyna, dane.rutyny["dm"]).nastepna
    for id_ in [dane.rutyny[k] for _, k in sorted([(przyszle, "przyszle"), (poranne, "dm")])]:
        swiat.do_terminu(id_)
    swiat.start()
    na_dm = swiat.kanal.w_rozmowie("D1")
    assert len([t for t in na_dm if "wyślij fakturę" in t]) == 1
    assert len([t for t in na_dm if "zadzwoń" in t]) == 1
    assert na_dm.count("Gotowe: wynik.") == 1  # raport na DM
    assert swiat.kanal.w_rozmowie("C2") == ["Gotowe: wynik."]  # stała zgoda dalej działa
    assert swiat.kanal.w_rozmowie("C1") == []  # bez zgody: tylko prywatnie, z wyjaśnieniem i kartą
    assert len([t for t in na_dm if "Nie wysłałem tego sam na" in t and "nie mam jeszcze Twojej zgody" in t]) == 1
    assert not [zl for zl in swiat.wykonawca.zlecenia if "nie ruszaj" in zl.tekst]


def _karty(id_: int) -> list[int]:
    return [k for m in nieodebrane() if m["rutyna"] == id_ for k in m["szkice"]]


def test_dawne_zadanie_z_aplikacji_pokazuje_karte_i_po_zgodzie_dziala_dalej(dane, swiat):
    id_ = dane.rutyny["aplikacja"]
    swiat.start()
    swiat.do_terminu(id_)
    assert linie(dane) == []  # treść zadania ułożył Kamil: to nie jest zgoda
    (karta,) = _karty(id_)
    sz = szkice.szkic(karta)
    assert [k for k, _ in sz.wybory] == [zakres_karta.CALE, zakres_karta.RAZ]
    assert "pliku próbnego" in sz.podglad and "Stałe zadanie" in sz.podglad
    assert szkice.zatwierdz(karta, "wlasciciel", wybor=zakres_karta.CALE).ok
    assert not szkice.zatwierdz(karta, "wlasciciel").ok  # drugi klik
    swiat.start()
    assert linie(dane) == ["dzień"]
    swiat.do_terminu(id_)  # następnego dnia: robi swoje i nie pyta
    assert linie(dane) == ["dzień"] * 2 and _karty(id_) == [karta]
    with sesja() as s:
        r = s.get(Rutyna, id_)
        assert r.aktywna and r.wynik == "ok" and not r.bledy
        assert rutyny.slowa(s, id_) == ""


def test_dawne_zadanie_zatwierdzone_tylko_na_ten_raz_pyta_nastepnego_dnia(dane, swiat):
    id_ = dane.rutyny["aplikacja"]
    swiat.start()
    for dzien in (1, 2):
        swiat.do_terminu(id_)
        assert linie(dane) == ["dzień"] * (dzien - 1)
        (karta,) = _karty(id_)[dzien - 1 :]
        assert szkice.zatwierdz(karta, "wlasciciel").ok  # klik bez wyboru znaczy to samo co „Tylko ten raz”
        swiat.start()
        assert linie(dane) == ["dzień"] * dzien


@pytest.fixture
def swiat_z_poczta(dane, swiat, monkeypatch, tmp_path):
    """Skrzynka z dawnych danych wysyła na niby, a obok stoi podłączona aplikacja, która umie też płacić."""
    dom = tmp_path / "dom"
    (dom / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(dysk.Path, "home", classmethod(lambda _cls: dom))
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    (dane.katalog / "foldery-mac.json").write_text(json.dumps([str(dom)]))
    swiat.pulpit, swiat.maile, swiat.w_aplikacji = dom / "Desktop", [], []
    monkeypatch.setattr(smtp, "wyslij", lambda _k, m: swiat.maile.append(m["To"]) or ())
    aplikacja = narzedzia.Narzedzie(
        "app__run",
        "próba",
        {k: ("string", False, k) for k in ("action", "projekt")},
        lambda _p, a: swiat.w_aplikacji.append(a["action"]) or "Zrobione.",
        podglad=lambda _p, a: szkice.Podglad("Próba", json.dumps(a, ensure_ascii=False)),
        w_zakresie="zmieniać dane w Notion",
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, aplikacja])
    return swiat


def test_zgoda_na_dawne_zadanie_nie_obejmuje_innego_odbiorcy_platnosci_ani_usuwania(dane, swiat_z_poczta):
    swiat, id_ = swiat_z_poczta, dane.rutyny["aplikacja"]
    (swiat.pulpit / "umowa.txt").write_text("umowa")

    def mail(do: str) -> tuple[str, dict]:
        return "poczta_wyslij", {"do": do, "temat": "Raport", "tresc": f"Dzień {swiat.zegar.teraz:%d.%m}"}

    def app(czyn: str) -> tuple[str, dict]:
        return "app__run", {"action": czyn, "projekt": "biuro"}

    def dzien(*wywolania: tuple[str, dict]) -> list[int]:
        """Jeden dzień stałego zadania: numery kart, które wtedy przyszły."""
        bylo, swiat.wywolania = _karty(id_), list(wywolania)
        swiat.do_terminu(id_)
        return _karty(id_)[len(bylo) :]

    def zrobione() -> tuple:
        return list(swiat.maile), list(swiat.w_aplikacji), (swiat.pulpit / "umowa.txt").exists()

    swiat.start()
    karty = dzien(mail("szef@test.local"), app("update"))
    assert karty and zrobione() == ([], [], True)
    for k in karty:
        assert szkice.zatwierdz(k, "wlasciciel", wybor=zakres_karta.CALE).ok
    assert dzien(mail("szef@test.local"), app("update")) == []  # jedno „tak” na całe zadanie
    stan = (["szef@test.local"] * 2, ["update"] * 2, True)
    assert zrobione() == stan

    kosz = {"zmiany": [{"akcja": "usun", "plik": str(swiat.pulpit / "umowa.txt")}]}
    usun = "narzedzia_wywolaj", {"nazwa": "dysk_zmien", "argumenty": kosz}
    for nowe in (mail("obcy@test.local"), app("pay_invoice"), app("delete"), usun):
        for _ in range(2):  # zawsze, nie tylko za pierwszym razem
            (karta,) = dzien(nowe)
            assert zrobione() == stan, nowe
            na_stale = bool(szkice.szkic(karta).wybory)
            assert na_stale == (nowe[0] == "poczta_wyslij"), nowe  # płatność i usuwanie: tylko na ten raz
            assert szkice.odrzuc(karta, "wlasciciel").ok

    # Zgoda na jedną płatność nie jest zgodą na następną, nawet gdy stary klient przyśle „całe zadanie”.
    (karta,) = dzien(app("pay_invoice"))
    assert szkice.zatwierdz(karta, "wlasciciel", wybor=zakres_karta.CALE).ok
    stan[1].append("pay_invoice")
    assert zrobione() == stan
    assert len(dzien(app("pay_invoice"))) == 1 and zrobione() == stan

    po, wyslane = zrobione(), swiat.wyslane()
    for _ in range(2):  # kolejne starty niczego nie powtarzają
        swiat.start()
        assert zrobione() == po and swiat.wyslane() == wyslane
    assert dzien(mail("szef@test.local")) == [] and len(swiat.maile) == 3  # dawna zgoda dalej działa


def test_po_zgodzie_na_dawne_zadanie_reszta_danych_zostaje(dane, swiat):
    id_ = dane.rutyny["aplikacja"]
    swiat.start()
    swiat.do_terminu(id_)
    przed = wiersze(dane.baza)
    (karta,) = _karty(id_)
    assert szkice.zatwierdz(karta, "wlasciciel", wybor=zakres_karta.CALE).ok
    swiat.do_terminu(id_)
    wyslane = swiat.wyslane()
    swiat.start()
    assert swiat.wyslane() == wyslane and linie(dane) == ["dzień"] * 2
    po = wiersze(dane.baza)
    # Zmieniły się tylko kliknięta karta i terminy stałych zadań, które w tym czasie poszły. Puls komputera zapisuje się
    # sam przy każdym starcie (z niego jest podpowiedź o przerwach), więc to nie są dane osoby.
    zmienione = [(t, w) for t, w in ubylo(przed, po) if t != "rutyny"]
    puls = {"serwer_puls", "serwer_przerwy"}
    assert [(t, w["id"]) for t, w in zmienione if w.get("klucz") not in puls] == [("szkice", karta)]
    terminy = {"nastepna", "ostatnio", "wynik", "bledy"}
    raz = {dane.rutyny["zalegle"], dane.rutyny["przyszle"]}  # przypomnienie po swoim terminie jest skończone

    def bez_terminow(b: dict) -> dict:
        return {
            "rutyny": [
                {k: v for k, v in w.items() if k not in terminy and not (k == "aktywna" and w["id"] in raz)}
                for w in b["rutyny"]
            ]
        }

    assert ubylo(bez_terminow(dane.przed), bez_terminow(po)) == []
    stale = ("pamiec", "procedury", "zdarzenia_rozmowy", "zgody", "wlasne_adresy", "szkice")
    assert ubylo({t: dane.przed[t] for t in stale}, po) == []


def test_stara_karta_robi_tylko_swoje_i_raz(dane, swiat):
    swiat.start()
    przed = wiersze(dane.baza)
    assert not szkice.zatwierdz(dane.karty["pierwsza"], "slack:T1:UINNY").ok
    assert not szkice.zatwierdz(dane.karty["odrzucona"], ANIA).ok
    assert linie(dane) == []
    assert szkice.zatwierdz(dane.karty["pierwsza"], ANIA).ok
    assert not szkice.zatwierdz(dane.karty["pierwsza"], ANIA).ok
    swiat.start()
    assert linie(dane) == ["pierwsza"]
    assert dane.karty["druga"] in [sz.id for sz in szkice.czekajace(ANIA)]
    po = wiersze(dane.baza)
    assert po["zgody"] == przed["zgody"] and po["wlasne_adresy"] == przed["wlasne_adresy"]


@pytest.mark.parametrize("powod", ["uszkodzona", "cofnieta"])
def test_powrot_do_kopii_sprzed_aktualizacji_niczego_nie_wysyla_drugi_raz(dane, swiat, powod):
    """Nowa wersja zdążyła wysłać wyniki i przypomnienie, a baza wraca do chwili sprzed nich."""
    swiat.start()
    assert szkice.zatwierdz(dane.karty["pierwsza"], ANIA).ok
    wyslane, zrobione = swiat.wyslane(), linie(dane)
    assert wyslane[0] and wyslane[1] and zrobione == ["pierwsza"]
    swiat.stop()
    silnik().dispose()
    (kopia,) = kopia_danych.kopie()
    for p in dane.katalog.glob("openkamil.db-*"):
        p.unlink()
    if powod == "uszkodzona":
        dane.baza.write_bytes(b"\0" * 9000)
    else:  # tak zostawia dane desktop/ratunek-aktualizacji.js
        shutil.copyfile(kopia, dane.baza)
        znacznik = {"kopia": datetime.now(UTC).isoformat(), "powod": "aktualizacja"}
        kopia_danych._znacznik().write_text(json.dumps(znacznik))
    for _ in range(2):
        swiat.start()
        po = swiat.wyslane()
        o_zamknietych = [x for x in po[0] if x[1].startswith("Wróciłem do wcześniejszej kopii danych")]
        with sesja() as s:
            zamkniete = [
                w.watek
                for w in s.query(ZlecenieWKolejce).filter_by(stan="przerwane")
                if json.loads(w.dane).get("po_kopii")
            ]
        # Jedyna nowość: po jednym słowie o każdym zamkniętym zleceniu, w jego rozmowie i raz mimo dwóch startów.
        assert zamkniete and sorted(w for w, _ in o_zamknietych) == sorted(zamkniete)
        reszta = [x for x in po[0] if x not in o_zamknietych]
        assert (reszta, po[1], po[3]) == (wyslane[0], wyslane[1], wyslane[3])
        assert not szkice.zatwierdz(dane.karty["pierwsza"], ANIA).ok and linie(dane) == zrobione
    (o_powrocie,) = [m["tekst"] for m in nieodebrane() if "wróciłem do" in m["tekst"]]
    assert ("Nowa wersja nie wystartowała" in o_powrocie) == (powod == "cofnieta")
    if powod == "uszkodzona":
        assert kopia_danych.kopie() == [kopia]  # ta sama baza nie potrzebuje drugiej kopii
    assert "Klient Zielony Dom płaci w 14 dni" in [
        f.tekst for f in pamiec.fakty(Gdzie("wlasciciel", "slack:T1", autor="UANIA"))
    ]


# --- prawdziwy proces serwera i powrót do poprzedniej wersji ------------------------------------------------------------
class Serwer:
    """`openkamil serwer` w osobnym procesie, z własnym folderem domowym i bez programów AI w PATH."""

    def __init__(self, dane: Dane, tmp: Path, src: Path):
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.port = s.getsockname()[1]
        dom = tmp / "dom"
        dom.mkdir(exist_ok=True)
        env = srodowisko(
            dom,
            PYTHONPATH=str(src),
            PYTHONDONTWRITEBYTECODE="1",
            OPENKAMIL_KATALOG_DANYCH=str(dane.katalog),
            OPENKAMIL_BAZA_URL=f"sqlite:///{dane.baza}",
        )
        polecenie = [sys.executable, "-m", "openkamil", "serwer", "--port", str(self.port)]
        self.log = tmp / f"serwer-{self.port}.log"
        with self.log.open("wb") as f:
            self.p = subprocess.Popen(polecenie, env=env, cwd=dom, stdout=f, stderr=f)

    def wstal(self) -> bool:
        koniec = time.monotonic() + 45
        while time.monotonic() < koniec and self.p.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/zdrowie", timeout=2) as o:
                    return o.status == 200
            except OSError:
                time.sleep(0.2)
        return False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.terminate()
        try:
            self.p.wait(15)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def _bez_terminow(dane: Dane) -> None:
    """Prawdziwy serwer ma prawdziwy zegar: stałe zadania nie mogą wypaść akurat w czasie testu."""
    with sqlite3.connect(dane.baza) as b:
        za_dzien = (datetime.now(UTC) + timedelta(days=1)).replace(tzinfo=None).isoformat(" ", "microseconds")
        b.execute("UPDATE rutyny SET nastepna=?", (za_dzien,))
    b.close()
    dane.przed = wiersze(dane.baza)


def kod_z_historii(commit: str, katalog: Path) -> Path:
    co = ["src", "migrations", "alembic.ini", "tests"]
    w = subprocess.run(["git", "archive", commit, *co], cwd=REPO, capture_output=True)
    if w.returncode:
        pytest.skip(f"ta kopia repo nie ma historii (commit {commit}); bez niej sprawdza to test_stara_baza.py")
    with tarfile.open(fileobj=io.BytesIO(w.stdout)) as t:
        t.extractall(katalog, filter="data")
    return katalog / "src"


@pytest.fixture(scope="module")
def stary_kod(tmp_path_factory) -> Path:
    return kod_z_historii(STARA, tmp_path_factory.mktemp("stara"))


def test_prawdziwy_serwer_wstaje_dwa_razy_na_starych_danych(dane, tmp_path):
    _bez_terminow(dane)
    stany = []
    for _ in range(2):
        with Serwer(dane, tmp_path, REPO / "src") as s:
            assert s.wstal(), s.log.read_text()[-3000:]
        stany.append(wiersze(dane.baza))
    for t in ("pamiec", "procedury", "rutyny", "szkice", "zgody", "zdarzenia_rozmowy", "wiadomosci_aplikacji"):
        assert ubylo({t: dane.przed[t]}, stany[0]) == []
        assert len(stany[0][t]) == len(dane.przed[t]), t
    assert {t: w for t, w in stany[0].items() if t != "meta"} == {t: w for t, w in stany[1].items() if t != "meta"}


def test_specjalisci_dzialaja_na_starych_danych(dane):
    """Tabele specjalistów dochodzą w 0021."""
    assert "specjalisci" not in dane.przed
    migruj()
    g = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
    assert specjalisci.widoczni(g) == []
    specjalisci.zapisz(g, None, None, "Księgowość", zakres="zespol", rola="faktury")
    migruj()
    assert [x.nazwa for x in specjalisci.widoczni(g)] == ["Księgowość"]


PRAD = """
import os, signal, sys
from sqlalchemy import Engine, event
from openkamil import kopia_danych
from openkamil.__main__ import KORZEN, migruj

@event.listens_for(Engine, "after_cursor_execute")
def prad(_p, _k, polecenie, *_):
    if sys.argv[1] in " ".join(polecenie.split()):
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows: też od razu, bez sprzątania

kopia_danych.napraw()
kopia_danych.przed_migracja(KORZEN / "migrations")
with kopia_danych.zmiana_ukladu(KORZEN / "migrations"):
    migruj()
"""


@pytest.mark.parametrize(
    "chwila",
    [
        "CREATE TABLE rozmowy_aplikacji",
        "ALTER TABLE procedury_wersje",
        "CREATE TABLE tablice",
        "SET version_num='0023'",
    ],
)
def test_prad_gasnie_w_polowie_migracji_i_nastepny_start_ja_konczy(dane, tmp_path, chwila):
    _bez_terminow(dane)
    env = srodowisko(
        tmp_path,
        PYTHONPATH=str(REPO / "src"),
        PYTHONDONTWRITEBYTECODE="1",
        OPENKAMIL_KATALOG_DANYCH=str(dane.katalog),
        OPENKAMIL_BAZA_URL=f"sqlite:///{dane.baza}",
    )
    for _ in range(2):  # dwa razy z rzędu
        w = subprocess.run([sys.executable, "-c", PRAD, chwila], env=env, cwd=tmp_path, capture_output=True, text=True)
        assert w.returncode == (signal.SIGTERM if sys.platform == "win32" else -signal.SIGKILL), w.stderr[-3000:]
        assert (dane.katalog / "migracja-trwa").exists()  # po tym aplikacja wie, co zabiło Kamila
    assert wiersze(dane.baza) == dane.przed  # nic z połowy migracji
    with Serwer(dane, tmp_path, REPO / "src") as s:
        assert s.wstal(), s.log.read_text()[-3000:]
        assert not (dane.katalog / "migracja-trwa").exists()
    po = wiersze(dane.baza)
    for t in ("pamiec", "procedury", "rutyny", "szkice", "zgody", "zdarzenia_rozmowy", "wiadomosci_aplikacji"):
        assert ubylo({t: dane.przed[t]}, po) == [] and len(po[t]) == len(dane.przed[t]), t
    kopie = list((dane.katalog / "kopie-danych").glob("openkamil-*.db"))
    assert kopie and all(wiersze(k) == dane.przed for k in kopie)


def _ostatnia_migracja() -> str:
    return ScriptDirectory(str(REPO / "migrations")).get_current_head()


ZLA_MIGRACJA = """
import sqlalchemy as sa
from alembic import op

revision, down_revision, branch_labels, depends_on = "9000_zla", "{ostatnia}", None, None


def upgrade() -> None:
    op.create_table("polowa", sa.Column("id", sa.Integer, primary_key=True))
    op.execute("DELETE FROM pamiec")
    op.execute("UPDATE zlecenia SET stan='gotowe'")
    raise RuntimeError("tej bazy nie umiem przenieść")
"""


def test_migracja_ktora_pada_za_kazdym_razem_zostawia_dane_poprzedniej_wersji(dane, tmp_path, stary_kod):
    _bez_terminow(dane)
    nowa = tmp_path / "nowa"
    bez = shutil.ignore_patterns("__pycache__")
    shutil.copytree(REPO / "src", nowa / "src", ignore=bez)
    shutil.copytree(REPO / "migrations", nowa / "migrations", ignore=bez)
    (nowa / "migrations" / "versions" / "9000_zla.py").write_text(
        ZLA_MIGRACJA.replace("{ostatnia}", _ostatnia_migracja()), encoding="utf-8"
    )
    for _ in range(3):
        with Serwer(dane, tmp_path, nowa / "src") as s:
            assert not s.wstal()
            log = s.log.read_text()
            assert s.p.returncode == ps.KODY["migracja"], log[-3000:]
            assert ps.OPISY["migracja"] in log and "tej bazy nie umiem przenieść" in log  # ślad do raportu
        assert wiersze(dane.baza) == dane.przed
    folder = dane.katalog / "kopie-danych"
    assert len(list(folder.glob("openkamil-*.db"))) == 1  # ponawianie nie zapełnia dysku
    assert not (folder / "przywrocono.json").exists()  # nic nie wyszło, więc nie ma czego zamykać
    with Serwer(dane, tmp_path, stary_kod) as s:  # poprzednia wersja otwiera te same dane bez kopii
        assert s.wstal(), s.log.read_text()[-3000:]


def test_stara_wersja_na_nowej_bazie_nie_wstaje_ale_danych_nie_rusza(dane, tmp_path, stary_kod):
    _bez_terminow(dane)
    migruj()
    po, na_dysku = wiersze(dane.baza), pliki(dane.katalog)
    with Serwer(dane, tmp_path, stary_kod) as s:
        assert not s.wstal()
        log = s.log.read_text()
        assert s.p.returncode not in (0, None) and "Can't locate revision" in log, log[-3000:]
    assert wiersze(dane.baza) == po and pliki(dane.katalog) == na_dysku
    with Serwer(dane, tmp_path, REPO / "src") as s:  # ponowne wgranie nowej wersji wystarcza
        assert s.wstal(), s.log.read_text()[-3000:]


def test_ta_wersja_na_danych_z_jeszcze_nowszej_mowi_dlaczego(dane, tmp_path):
    migruj()
    with sqlite3.connect(dane.baza) as b:
        b.execute("UPDATE alembic_version SET version_num='9999_z_przyszlosci'")
    b.close()
    po = wiersze(dane.baza)
    with Serwer(dane, tmp_path, REPO / "src") as s:
        assert not s.wstal()
        assert s.p.returncode == ps.KODY["nowsze_dane"] and ps.OPISY["nowsze_dane"] in s.log.read_text()
    assert wiersze(dane.baza) == po


def test_powrot_z_kopia_bazy_stara_wersja_wstaje_na_plikach_po_nowej(dane, tmp_path, stary_kod):
    """Tak wraca aplikacja po nieudanej aktualizacji: baza z kopii sprzed niej, reszta folderu już po nowej wersji."""
    _bez_terminow(dane)
    with Serwer(dane, tmp_path, REPO / "src") as s:
        assert s.wstal(), s.log.read_text()[-3000:]
    for p in dane.katalog.glob("openkamil.db*"):
        p.unlink()
    (kopia,) = (dane.katalog / "kopie-danych").glob("*.db")  # nowa wersja sama zrobiła ją przed migracją
    shutil.copyfile(kopia, dane.baza)
    with Serwer(dane, tmp_path, stary_kod) as s:
        assert s.wstal(), s.log.read_text()[-3000:]
    po = wiersze(dane.baza)
    for t in ("pamiec", "procedury", "rutyny", "szkice", "zgody", "zdarzenia_rozmowy"):
        assert ubylo({t: dane.przed[t]}, po) == []
    assert konta.haslo(konta.konto("biuro@test.local")) == "wymyslone-haslo"
    assert dane_osoby.konto()["imie"] == "Ania"
