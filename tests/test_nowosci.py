"""Przełączniki nowych funkcji (nowosci.py): wartość początkowa, zachowany wybór, każda funkcja wyłączona i włączona oraz
przełączenie w trakcie pracy. Slack jest na niby, ale to, co widzi człowiek, idzie prawdziwą ścieżką."""

import re
import threading
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia, nastepny_krok, nowosci, pierwsze_zadanie, rutyny, szkice
from openkamil import przypomnienia_narzedzia as pn
from openkamil import tablica_narzedzia as tn
from openkamil import zbieranie_narzedzia as zn
from openkamil.__main__ import migruj
from openkamil.ai import api
from openkamil.db import sesja
from openkamil.db.modele import Meta, Zbieranie, ZlecenieWKolejce
from openkamil.jezyk_okna import JezykOkna, po_angielsku, wersja
from openkamil.kanaly import slack_biurko, slack_krok, slack_oddaj, slowa_kart, teams_biurko
from tests import test_nastepny_krok as kroki
from tests import test_nieobecnosc as nieob
from tests import test_oddaj_kamilowi as oddaj
from tests import test_przypomnienia_listy as przyp
from tests import test_slack_biurko as biurka
from tests import test_tablica as tabl
from tests import test_zbieranie as zbier
from tests.test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from tests.test_nastepny_krok import biuro as biuro_krokow  # noqa: F401
from tests.test_nieobecnosc import biuro as biuro_nieobecnej  # noqa: F401
from tests.test_nowa_osoba import biuro as biuro_nowej  # noqa: F401
from tests.test_oddaj_kamilowi import biuro as biuro_oddaj  # noqa: F401
from tests.test_rozmowa import slack  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_slack_biurko import bot  # noqa: F401
from tests.test_tablica import b  # noqa: F401
from tests.test_zbieranie import biuro  # noqa: F401

NA_START = nowosci.NOWOSCI  # zanim conftest włączy wszystko pozostałym testom
WSZYSTKIE = set("zbieranie przypomnienia tablica ominelo przekazanie nowa_osoba menu wazny_mail".split())
OD_RAZU = {"krok", "pierwsze_zadanie", "biurko"}  # włączone na start
NARZEDZIA = {
    zn.ZBIERZ: "zbieranie",
    pn.PRZYPOMINAJ: "przypomnienia",
    tn.WYSTAW: "tablica",
    "nieobecnosc_sprawdz": "ominelo",
    "zastepstwo_sprawy": "przekazanie",
    "zastepstwo_przekaz": "przekazanie",
    "nowa_osoba_sprawdz": "nowa_osoba",
    "nowa_osoba_wyslij": "nowa_osoba",
    "poczta_pokaz_wazny": "wazny_mail",
}
POLSKIE = re.compile(r"[ąćęłńóśźż„]", re.I)


@pytest.fixture(autouse=True)
def na_start(nowosci_wlaczone, monkeypatch):  # noqa: ARG001
    monkeypatch.setattr(nowosci, "NOWOSCI", NA_START)


@pytest.fixture
def baza():
    migruj()


def zmien(id_: str, wl: bool = True) -> None:
    nowosci.ustaw(id_, wl)


# --- wartości początkowe i zapisany wybór -----------------------------------------------------------------------------
def test_na_start_wylaczone_poza_wyprobowanymi_na_zywo(baza):
    assert {n.id for n in nowosci.NOWOSCI} == WSZYSTKIE | OD_RAZU and nowosci.wylaczone() == WSZYSTKIE
    assert pierwsze_zadanie.wlaczone()
    zmien("pierwsze_zadanie", False)
    assert not pierwsze_zadanie.wlaczone() and nowosci.wylaczone() == WSZYSTKIE | {"pierwsze_zadanie"}


@pytest.mark.parametrize("id_", sorted(WSZYSTKIE))
def test_kazda_ma_swoj_przelacznik(baza, id_):
    zmien(id_)
    assert nowosci.wylaczone() == WSZYSTKIE - {id_} and nowosci.wlaczona(id_)
    zmien(id_, False)
    assert nowosci.wylaczone() == WSZYSTKIE


def test_wlaczenie_na_start_to_jedna_wartosc_a_czyjs_wybor_zostaje(baza, monkeypatch):
    zmien("tablica", False)
    zmien("menu", True)
    monkeypatch.setattr(nowosci, "NOWOSCI", tuple(replace(n, domyslnie=n.id != "menu") for n in NA_START))
    assert nowosci.wylaczone() == {"tablica"}


@pytest.mark.parametrize("zapisane", ["0", "1"])
def test_wczesniejszy_wybor_przyciskow_z_krokiem_zostaje(baza, zapisane):
    with sesja() as s:
        s.merge(Meta(klucz="kroki:slack", wartosc=zapisane))  # tak zapisywała to poprzednia wersja
    assert nastepny_krok.wlaczone("slack") is (zapisane == "1")
    assert not nastepny_krok.wlaczone("teams")


# --- okno aplikacji ---------------------------------------------------------------------------------------------------
def okno(**k) -> TestClient:
    app = FastAPI()
    app.include_router(api.router)
    app.add_middleware(JezykOkna)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), **k)


def adres(koniec: str) -> str:
    return next(r.path for r in api.router.routes if r.path.endswith(koniec)).replace("{id_}", "menu")


def test_okno_pokazuje_i_przelacza(baza):
    k = okno(headers={"X-OpenKamil": "1"})
    lista = k.get(adres("/nowosci")).json()
    assert [n["id"] for n in lista] == [n.id for n in NA_START] and {n["id"] for n in lista if n["wlaczona"]} == OD_RAZU
    assert all(n["etykieta"] and n["opis"].endswith(".") for n in lista)
    assert k.put(adres("/nowosci/{id_}"), json={"wlaczona": True}).json() == {"wlaczona": True}
    assert [n["id"] for n in k.get(adres("/nowosci")).json() if n["wlaczona"]] == [
        "biurko",
        "menu",
        "krok",
        "pierwsze_zadanie",
    ]
    assert k.put(adres("/nowosci/{id_}").replace("menu", "nieznane"), json={"wlaczona": True}).status_code == 404


def test_okno_po_angielsku(baza):
    lista = okno(headers={"X-OpenKamil": "1", "Accept-Language": "en"}).get(adres("/nowosci")).json()
    for n in lista:
        assert not POLSKIE.search(n["etykieta"] + n["opis"]), n
        po_pl = next(x for x in NA_START if x.id == n["id"])
        assert n["opis"] != po_pl.opis and n["etykieta"] != po_pl.nazwa


def test_przelacza_tylko_okno_aplikacji(baza):
    for proba in (okno(), TestClient(okno().app)):
        assert proba.put(adres("/nowosci/{id_}"), json={"wlaczona": True}).status_code in (401, 403)
    assert nowosci.wylaczone() == WSZYSTKIE


def test_zdania_na_karcie_i_w_slacku_maja_angielski():
    for zdanie in (slack_biurko.WYLACZONE, slack_oddaj.WYLACZONE, teams_biurko.WYLACZONE):
        en = slowa_kart.w_jezyku(slowa_kart.Lista(True))(zdanie)
        assert en != zdanie and "New features to try" in en, en


# --- narzędzia: zwykła droga zamiast odmowy ---------------------------------------------------------------------------
def test_kazde_narzedzie_zna_swoj_przelacznik():
    assert {n.nazwa: n.nowosc for n in narzedzia.NARZEDZIA if n.nowosc} == NARZEDZIA


@pytest.mark.parametrize("nazwa", sorted(NARZEDZIA))
def test_opis_wylaczonego_narzedzia_prowadzi_zwykla_droga(baza, nazwa):
    def opis() -> str:
        n = next(x for x in narzedzia._wszystkie() if x.nazwa == nazwa)
        return narzedzia.opis_dla_modelu(n)

    wylaczone = opis()
    droga = nowosci._PO_ID[NARZEDZIA[nazwa]].droga
    assert droga in wylaczone and "nie mogę" not in wylaczone.lower()
    # Droga prowadzi tylko przez narzędzia, które naprawdę są i same nie są wyłączone.
    wymienione = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", droga))
    zwykle = {n.nazwa for n in narzedzia.NARZEDZIA if not n.nowosc}
    assert wymienione and wymienione <= zwykle, wymienione - zwykle
    zmien(NARZEDZIA[nazwa])
    assert droga not in opis()


@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize("nazwa", sorted(NARZEDZIA))
def test_wylaczone_narzedzie_mowi_co_zrobic_i_gdzie_wlaczyc(b, monkeypatch, nazwa, en):  # noqa: F811
    monkeypatch.setattr(narzedzia.Praca, "en", en)
    a = {"osoby": ["@Ania Nowak"], "pytanie": "Jak idzie?"} if nazwa == zn.ZBIERZ else {}
    a |= {"lista": "Targi"} if nazwa in (pn.PRZYPOMINAJ, tn.WYSTAW) else {}
    argumenty = {
        "zastepstwo_przekaz": {"zastepca": "Ania Nowak", "sprawy": "Umowa"},
        "nowa_osoba_wyslij": {"kto": "Ania Nowak", "strona": "Zasady"},
    }.get(nazwa, a)
    tabl.lista()
    p = zbier.praca()
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == nazwa)
    wynik = narzedzia._uruchom(p, n, argumenty)
    assert "zwykłą drogą" in wynik and "Nie odmawiaj" in wynik
    assert ("Settings › Messengers › New features to try" if en else nowosci.GDZIE) in wynik, wynik
    assert szkice.czekajace(zbier.SZEF) == [] and b.slack.wiadomosci == []


# --- zbierz od ludzi --------------------------------------------------------------------------------------------------
def test_zbieranie_karta_sprzed_wylaczenia_czeka_i_dziala_po_wlaczeniu(biuro):  # noqa: F811
    zmien("zbieranie")
    sz = zbier.karta()
    zmien("zbieranie", False)
    r = szkice.zatwierdz(sz.id, zbier.SZEF)
    assert not r.ok and "„Zbierz od ludzi” jest teraz wyłączone" in r.tekst, r.tekst
    assert "Nowości do wypróbowania" in r.tekst or "właściciel" in r.tekst, r.tekst
    with sesja() as s:
        assert s.query(Zbieranie).count() == 0
    assert [x.id for x in szkice.czekajace(zbier.SZEF)] == [sz.id]  # nie przepada
    zmien("zbieranie")
    szkice.zatwierdz(sz.id, zbier.SZEF)
    biuro.h.krok()
    assert len(biuro.slack.pytania("U_ANIA")) == 1


def test_zbieranie_wylaczone_w_trakcie_nie_przypomina_ale_oddaje_zebrane(biuro):  # noqa: F811
    zmien("zbieranie")
    zbier.zbierz(biuro, do_kiedy="do 14", przypomnienia=2)
    zmien("zbieranie", False)
    zbier.pisze(biuro, "U_ANIA", "Faktury", watek=biuro.slack.pytania("U_ANIA")[0]["ts"])
    zbier.idz(biuro, 6 * 60 + 5)
    assert biuro.slack.przypomnienia("U_BOB") == []
    (p,) = biuro.slack.podsumowania()
    assert "Faktury" in zbier.tresc(p) and "Odpowiedzi: 1 z 2" in zbier.tresc(p)


def test_zbieranie_zaplanowane_czeka_na_wlaczenie(biuro):  # noqa: F811
    zmien("zbieranie")
    zbier.zbierz(biuro, kiedy="dziś o 10", do_kiedy="do 15")
    zmien("zbieranie", False)
    zbier.idz(biuro, 150)
    assert biuro.slack.wiadomosci == []
    zmien("zbieranie")
    zbier.idz(biuro, 40)
    assert len(biuro.slack.pytania("U_ANIA")) == len(biuro.slack.pytania("U_BOB")) == 1


def test_zbieranie_co_dzien_opuszcza_dni_gdy_wylaczone(biuro):  # noqa: F811
    zmien("zbieranie")
    zbier.zbierz(biuro, kiedy="codziennie o 9", do_kiedy="do 11", przypomnienia=0)
    zmien("zbieranie", False)
    zbier.idz(biuro, 26 * 60, co=15)
    assert biuro.slack.wiadomosci == [] and rutyny.lista()[0]["aktywna"]
    zmien("zbieranie")
    zbier.idz(biuro, 24 * 60, co=15)
    assert len(biuro.slack.pytania("U_ANIA")) == 1


def test_wylaczone_zbieranie_da_sie_zakonczyc(biuro):  # noqa: F811
    zmien("zbieranie")
    id_ = zbier.zbierz(biuro, do_kiedy="do 14")
    zmien("zbieranie", False)
    p = zbier.praca()
    wynik, zle = narzedzia.wywolaj(p, "rutyny_lista", {})
    assert not zle and "Teraz stoi" in wynik, wynik
    assert rutyny.jedna(id_)["wylaczone"] == "zbieranie"
    rutyny.usun(id_)
    zbier.idz(biuro, 60)
    assert biuro.slack.przypomnienia("U_BOB") == []


# --- przypomnienia z listy --------------------------------------------------------------------------------------------
def test_przypomnienia_stoja_cicho_i_wracaja(b):  # noqa: F811
    zmien("przypomnienia")
    tabl.lista(przyp.DNI)
    id_ = przyp.pilnuj(b)
    zmien("przypomnienia", False)
    przyp.do(b, 16, 12)
    assert b.slack.wiadomosci == [] and przyp.rutyna(id_).aktywna
    assert rutyny.jedna(id_)["wylaczone"] == "przypomnienia"
    zmien("przypomnienia")
    assert rutyny.jedna(id_)["wylaczone"] is None
    przyp.do(b, 17, 12)
    assert len(b.slack.u("U_ANIA")) == 1


def test_wyslane_przypomnienie_dziala_po_wylaczeniu(b):  # noqa: F811
    zmien("przypomnienia")
    x = tabl.lista(przyp.DNI)
    przyp.pilnuj(b)
    przyp.do(b, 16, 12)
    (ania,) = b.slack.u("U_ANIA")
    zmien("przypomnienia", False)
    przyp.odhacz(b, ania, 1)
    assert 1 in tabl.zrobione(x)


# --- żywa tablica -----------------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("najpierw_karta")
def test_tablica_stoi_ale_odhacza_i_konczy_sie(b):  # noqa: F811
    zmien("tablica")
    x = tabl.lista()
    t = tabl.wystaw()
    zmien("tablica", False)
    ile = b.slack.zmian
    assert "odświeży się sama" not in tabl.zapisz(x, [{"Zadanie": "Kupić kawę"}])
    tabl.idz(b, days=1)
    assert b.slack.zmian == ile
    tabl.odhacz(b, 1)  # człowiek klika to, co widzi: zapis i prawdziwy stan listy
    assert 1 in tabl.zrobione(x) and b.slack.zmian > ile
    ile = b.slack.zmian
    wynik, zle = tabl.wolaj(tabl.praca(), "tablica_stan", {})
    assert not zle and "Teraz stoi" in wynik, wynik
    wynik, zle = tabl.wolaj(tabl.praca(), "tablica_zamknij", {"numer": t.id})
    assert not zle, wynik
    assert b.slack.zmian > ile and tabl.pola(b.slack.na()[0]) == []


@pytest.mark.usefixtures("najpierw_karta")
def test_tablica_po_wlaczeniu_dogania_liste(b):  # noqa: F811
    zmien("tablica")
    x = tabl.lista()
    tabl.wystaw()
    zmien("tablica", False)
    tabl.zapisz(x, [{"Zadanie": "Kupić kawę"}])
    assert "Kupić kawę" not in tabl.napisy(b.slack.na()[0])
    zmien("tablica")
    tabl.idz(b, minutes=5)
    assert "Kupić kawę" in tabl.napisy(b.slack.na()[0])


# --- co mnie ominęło, przekazanie, nowa osoba -------------------------------------------------------------------------
@pytest.mark.parametrize(
    "id_, nazwa, a",
    [
        ("ominelo", "nieobecnosc_sprawdz", {}),
        ("przekazanie", "zastepstwo_sprawy", {}),
        ("nowa_osoba", "nowa_osoba_sprawdz", {"kto": "Ola Zych"}),
    ],
)
def test_spis_dopiero_po_wlaczeniu(request, id_, nazwa, a):
    request.getfixturevalue("biuro_nowej" if id_ == "nowa_osoba" else "biuro_nieobecnej")
    wynik, _ = nieob.wolaj(nieob.praca(), nazwa, **a)
    assert "zwykłą drogą" in wynik
    zmien(id_)
    wynik, zle = nieob.wolaj(nieob.praca(), nazwa, **a)
    assert not zle and "zwykłą drogą" not in wynik, wynik


# --- Biurko -----------------------------------------------------------------------------------------------------------
def test_biurko_wylaczone_to_jedno_zdanie_i_nic_w_tle(bot):  # noqa: F811
    zmien("biurko", False)
    bot.otworz()
    (w,) = bot.widoki()
    assert [x["text"]["text"] for x in w] == [slack_biurko.WYLACZONE]
    biurka.nowy_szkic()
    biurka.pusc_czas()
    assert slack_biurko.tik() == 0 and len(bot.widoki()) == 1
    assert bot.wywolania("chat.postMessage") == []


def test_biurko_przelaczone_przy_otwartej_zakladce(bot):  # noqa: F811
    bot.otworz()
    assert biurka.naglowki(bot.widok())
    zmien("biurko", False)
    biurka.pusc_czas()
    assert slack_biurko.tik() == 1 and [x["text"]["text"] for x in bot.widok()] == [slack_biurko.WYLACZONE]
    biurka.pusc_czas()
    assert slack_biurko.tik() == 0
    zmien("biurko")
    biurka.pusc_czas()
    assert slack_biurko.tik() == 1 and biurka.naglowki(bot.widok())


# --- „Oddaj Kamilowi” w menu ------------------------------------------------------------------------------------------
def _z_menu(s) -> None:
    m = {**oddaj.FAKTURA, "thread_ts": "50.0"}
    akcja = {"type": "message_action", "callback_id": slack_oddaj.SKROT, "trigger_id": "TR1", "channel": {"id": "C1"}}
    oddaj.kliknij(s, akcja | {"message": m})


def test_menu_wylaczone_mowi_gdzie_wlaczyc(biuro_oddaj):  # noqa: F811
    _z_menu(biuro_oddaj)
    assert not [m for m, _ in biuro_oddaj.klient.wywolania if m == "views.open"]
    assert biuro_oddaj.zlecenia == [] and oddaj.dla_osoby(biuro_oddaj) == [slack_oddaj.WYLACZONE]
    biuro_oddaj.wyslij(oddaj.emotka())  # emotka działała wcześniej i nie zależy od menu
    assert len(biuro_oddaj.zlecenia) == 1


def test_menu_okno_otwarte_przed_wylaczeniem_da_sie_wyslac(biuro_oddaj):  # noqa: F811
    zmien("menu")
    v = oddaj.menu(biuro_oddaj)
    zmien("menu", False)
    oddaj.wyslij_okno(biuro_oddaj, v, "przygotuj odpowiedź", "watek")
    assert len(biuro_oddaj.zlecenia) == 1


# --- następny krok i kolejka ------------------------------------------------------------------------------------------
def test_bez_przyciskow_pod_odpowiedzia_i_w_kolejce(biuro_krokow):  # noqa: F811
    zmien("krok", False)
    s = biuro_krokow
    s.trzymaj = threading.Event()
    s.pisz("1.1", "policz faktury")
    czekaj_az(lambda: len(s.zlecenia) == 1)
    s.pisz("2.1", "zrób ofertę")
    with sesja() as x:
        assert x.query(ZlecenieWKolejce).count() == 2
    s.trzymaj.set()
    kroki.gotowe(2)
    kroki.spokoj(s)
    assert s.rzedy(slack_krok.BLOK_KOLEJKA) == [] == s.rzedy(slack_krok.BLOK_KROKI)


def test_klikniecie_kroku_sprzed_wylaczenia_dziala(biuro_krokow):  # noqa: F811
    s = biuro_krokow
    s.pisz("1.1", "policz faktury")
    wiad, guziki = s.pokazane()
    zmien("krok", False)
    s.klik(wiad, guziki[1])
    kroki.gotowe(2)
    kroki.spokoj(s)
    assert len(s.zlecenia) == 2 and s.pytania == 1


def test_nazwy_i_opisy_po_angielsku():
    for n in NA_START:
        assert wersja(nowosci.dwa(n.nazwa), True) != n.nazwa, n.nazwa
        assert not POLSKIE.search(po_angielsku(n.opis)), n.opis
