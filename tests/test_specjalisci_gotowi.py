"""Gotowi specjaliści: włączenie z Biurka (Slack, Teams), aplikacji i zdaniem, pierwsze zlecenia, brak poczty, zmiany
firmy. Dane fikcyjne; Slacka i Teams udają atrapy."""

import re
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import (
    biurko,
    biurko_start,
    config,
    ikony_specjalistow,
    specjalisci,
    telefon_api,
    umiejetnosci,
    zespol,
)
from openkamil import specjalisci_gotowi as sg
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.kanaly import slowa_kart
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.specjalisci_gotowi_tresc import KADRY, KSIEGOWOSC, OFERTY, WZORY
from tests import test_slack_biurko as slack
from tests import test_teams_biurko as teams
from tests.test_slack_biurko import ANIA, BARTEK, ZESPOL, bot  # noqa: F401  (fixture)
from tests.test_specjalisci import DM, JAN, KANAL, OLA, OLA_DM, praca, uzyj
from tests.test_teams_biurko import b, t  # noqa: F401  (fixture)


def sg_j(en):
    return slowa_kart.w_jezyku(slowa_kart.Lista(en))


POLSKIE = re.compile(r"[ąćęłńóśźż]", re.I)
WLACZ = "kamil_biurko_wlacz_"
K_OLI = biurko.Kto("slack", "T1", "UOLA", "UOLA", True)


@pytest.fixture(autouse=True)
def swiezo(monkeypatch):
    monkeypatch.setattr(zespol, "_zespol", None)
    monkeypatch.setattr(slack.slack_wpis, "_klienci", {})
    monkeypatch.setattr(slack.slack_wpis, "_ostatni", None)
    for x in (slack.slack_biurko, teams.teams_biurko, biurko_start):
        x.zapomnij()


@pytest.fixture
def baza(monkeypatch):
    """Zespół bez komunikatora: Ola i Jan, jak w test_specjalisci."""
    config.ustawienia.cache_clear()
    migruj()
    atrapa = type("Z", (), {"osoby": lambda _s: [], "wlasciciel": lambda _s, *_a: None, "nazwa": lambda _s, *a: a[2]})()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: atrapa)


@pytest.fixture
def skrzynka(monkeypatch):
    monkeypatch.setattr(sg, "poczta", lambda: True)


# --- treść ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("w", WZORY.values(), ids=list(WZORY))
@pytest.mark.parametrize("en", [False, True])
def test_kazda_rola_miesci_sie_w_limitach_i_ma_trzy_zlecenia(w, en):
    t = w.tresc(en)  # noqa: F811
    assert specjalisci._nazwa(t.nazwa) == t.nazwa
    assert len(t.rola) <= specjalisci.MAX_ROLA and len(t.instrukcja) <= specjalisci.MAX_INSTRUKCJA
    assert w.ikona in ikony_specjalistow.IKONY
    assert len(t.proby) == 3 and len({p.nazwa for p in (*t.proby, t.poczta)}) == 4
    for p in (*t.proby, t.poczta):
        assert p.polecenie.startswith("{}: ") and p.polecenie.count("{}") == 1
        assert specjalisci.wolany(p.polecenie.format(t.nazwa), [specjalisci.Widok(1, "zespol", "T", t.nazwa)])
    if en:
        assert not POLSKIE.search(repr(t))
    gotowe = {p.nazwa for p in umiejetnosci.gotowe().values()}
    assert set(t.umiejetnosci) <= gotowe


# --- zdaniem ----------------------------------------------------------------------------------------------------------
def zapisz(p, nazwa="Księgowość", **a):
    return uzyj(p, "specjalista_zapisz", **{"nazwa": nazwa, "gotowy": nazwa} | a)


def test_zdaniem_na_kanale_wlacza_i_mowi_co_wyprobowac(baza, monkeypatch):
    monkeypatch.setattr(sg, "_przegladarka", lambda: True)
    w = zapisz(praca(OLA, KANAL, "daj nam kogoś od faktur"), zakres="zespol")
    x = next(x for x in specjalisci.widoczni(JAN) if x.nazwa == "Księgowość")
    assert x.instrukcja == KSIEGOWOSC.pl.instrukcja and x.ikona == "abacus" and x.zakres == "zespol"
    assert x.aplikacje is None and list(x.umiejetnosci) == list(KSIEGOWOSC.pl.umiejetnosci)
    for p in KSIEGOWOSC.pl.proby:
        assert p.polecenie.format("Księgowość") in w
    assert "zaloguje się do poczty w przeglądarce Kamila" in w and "Faktury z poczty" in w


def test_z_prywatnej_rozmowy_sama_gotowa_rola_moze_byc_dla_zespolu(baza):
    """Nie ma w niej niczego z rozmowy. Własne słowa osoby nadal potrzebują jej zgody na zespół."""
    p = praca(OLA_DM, DM, "przydałby się ktoś od faktur")
    assert "działa" in zapisz(p, zakres="zespol") and [x.nazwa for x in specjalisci.widoczni(JAN)] == ["Księgowość"]
    w = zapisz(p, "Kadry", zakres="zespol", wiedza_dodaj=["Zosia zarabia 9 tysięcy"])
    assert "wystarczy kliknąć" in w and "Kadry" in [x.nazwa for x in specjalisci.widoczni(OLA_DM)]
    assert [x.nazwa for x in specjalisci.widoczni(JAN)] == ["Księgowość"]


def test_po_angielsku_i_po_kluczu(baza):
    w = zapisz(
        praca(OLA, KANAL, "give us someone for invoices please"), "Bookkeeping", zakres="zespol", gotowy="ksiegowosc"
    )
    x = specjalisci.widoczni(OLA)[0]
    assert x.nazwa == "Bookkeeping" and x.instrukcja == KSIEGOWOSC.en.instrukcja and "Tax calendar" in w


def test_nieznana_rola_mowi_jakie_sa(baza):
    with pytest.raises(BladPamieci, match="Księgowość, Kadry, Oferty, Obsługa klienta"):
        zapisz(praca(OLA), "Kosmonauta")


def test_wlasne_pola_wygrywaja_ze_wzorem(baza):
    zapisz(praca(OLA), "Faktury", gotowy="Księgowość", instrukcja="Pracuj po naszemu.", ikona="kalkulator")
    x = specjalisci.widoczni(OLA, KANAL)[0]
    assert (x.nazwa, x.instrukcja) == ("Faktury", "Pracuj po naszemu.") and x.rola == KSIEGOWOSC.pl.rola


def test_zmiany_firmy_zostaja(baza):
    """Ponowne włączenie i nowsza treść w programie nie ruszają tego, co firma ustawiła po swojemu."""
    p = praca(OLA, KANAL, "dla całego zespołu")
    zapisz(p, zakres="zespol")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", nowa_nazwa="Finanse", instrukcja="Tylko Excel.")
    w = zapisz(p, zakres="zespol", instrukcja="coś innego")
    ludzie = specjalisci.widoczni(OLA)
    assert [(x.nazwa, x.instrukcja) for x in ludzie] == [("Finanse", "Tylko Excel.")]
    assert "już tu jest" in w and "bez pola gotowy" in w


def test_wlasna_ksiegowosc_firmy_nie_dostaje_naszej_instrukcji(baza):
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", rola="nasza", zakres="zespol")
    x, nowy = sg.wlacz(OLA, None, KSIEGOWOSC)
    assert not nowy and x.rola == "nasza" and x.instrukcja == ""
    assert not sg.na_biurku(K_OLI, False).nowi  # nie nasza rola, więc bez naszych zleceń na próbę


def test_dwa_klikniecia_naraz_to_jeden(baza):
    wyniki = []
    watki = [threading.Thread(target=lambda: wyniki.append(sg.wlacz(OLA, None, KADRY)[1])) for _ in range(4)]
    [w.start() for w in watki]
    [w.join() for w in watki]
    assert sorted(wyniki) == ["", "", "", sg.NOWY] and len(specjalisci.widoczni(OLA)) == 1


def test_wylaczona_umiejetnosc_nie_trafia_do_specjalisty(baza, monkeypatch):
    prawdziwe = umiejetnosci.wszystkie
    monkeypatch.setattr(
        umiejetnosci, "wszystkie", lambda *a, **k: [p for p in prawdziwe(*a, **k) if p.nazwa != "Zestawienie faktur"]
    )
    x, _ = sg.wlacz(OLA, None, KSIEGOWOSC)
    assert list(x.umiejetnosci) == ["Przypomnienie o płatności", "Sprawdzenie kontrahenta"]


def test_wylaczony_wraca_z_tym_co_zmienila_firma(baza):
    x, _ = sg.wlacz(OLA, None, OFERTY)
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Oferty", nowa_nazwa="Wyceny", wiedza_dodaj=["Marża to 20%."])
    w = uzyj(p, "specjalista_usun", nazwa="Wyceny")
    assert "„włącz Wyceny”" in w and "całego zespołu" in w
    assert OFERTY in sg.na_biurku(K_OLI, False).do_wlaczenia
    w = zapisz(p, "Oferty", zakres="zespol")
    wrocil = specjalisci.widoczni(OLA)[0]
    assert (wrocil.id, wrocil.nazwa, wrocil.wiedza) == (x.id, "Wyceny", ("Marża to 20%.",)) and "Wrócił taki" in w
    assert sg.na_biurku(K_OLI, False).nowi[0][0] == "Wyceny"
    assert sg.wlacz(OLA, None, OFERTY) == (wrocil, "")  # drugie kliknięcie niczego już nie cofa


def test_cudzego_wylaczonego_przywraca_autor_albo_wlasciciel(baza):
    x, _ = sg.wlacz(OLA, None, OFERTY)
    specjalisci.usun(OLA, x)
    nowy, stan = sg.wlacz(JAN, None, OFERTY)
    assert stan == sg.NOWY and nowy.id != x.id
    specjalisci.usun(JAN, nowy)
    assert sg.wlacz(JAN, None, OFERTY, wlasciciel=True)[1] == sg.WROCIL


def test_po_porzadkach_powstaje_nowy_a_slad_znika(baza):
    p = praca(OLA, KANAL, "dla całego zespołu")
    x, _ = sg.wlacz(OLA, None, OFERTY)
    uzyj(p, "specjalista_zapisz", nazwa="Oferty", nowa_nazwa="Wyceny")
    specjalisci.usun(OLA, x)
    with sesja() as s:
        specjalisci._usun_na_dobre(s, [x.id])
    with sesja() as s:
        assert not [m.klucz for m in s.query(Meta) if m.klucz.startswith("specjalista_")]
    assert sg.wlacz(OLA, None, OFERTY)[1] == sg.NOWY


def test_wlasny_o_tej_samej_nazwie_wraca_bez_naszej_tresci(baza):
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", rola="nasza", zakres="zespol")
    uzyj(p, "specjalista_usun", nazwa="Księgowość")
    x, stan = sg.wlacz(OLA, None, KSIEGOWOSC)
    assert (stan, x.rola, x.instrukcja) == (sg.WROCIL, "nasza", "") and not sg.na_biurku(K_OLI, False).nowi


def test_od_nowa_przywraca_poczatkowa_tresc_i_da_sie_cofnac(baza):
    p = praca(OLA, KANAL, "dla całego zespołu")
    zapisz(p, zakres="zespol")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", instrukcja="Tylko Excel.", wiedza_dodaj=["VAT to 23%."])
    w = zapisz(p, od_nowa=True)
    x = specjalisci.widoczni(OLA)[0]
    assert x.instrukcja == KSIEGOWOSC.pl.instrukcja and x.wiedza == ("VAT to 23%.",) and "zostało" in w
    assert "nic się nie zmieniło" in zapisz(p, od_nowa=True)
    uzyj(p, "specjalista_cofnij", nazwa="Księgowość")
    assert specjalisci.widoczni(OLA)[0].instrukcja == "Tylko Excel."
    with pytest.raises(BladPamieci, match="zapisz potem osobno"):
        zapisz(p, od_nowa=True, rola="inna")
    with pytest.raises(BladPamieci, match="jest wspólny"):
        zapisz(praca(JAN), od_nowa=True)


def test_biurko_pokazuje_dzialajacych_takze_po_okresie_proby(baza, monkeypatch):
    monkeypatch.setattr(sg, "DNI_PROB", 0)
    sg.wlacz(OLA, None, KADRY)
    uzyj(praca(OLA_DM, DM, "tylko dla mnie"), "specjalista_zapisz", nazwa="Podróże", rola="moje wyjazdy")
    d = sg.na_biurku(K_OLI, False).dzialaja
    assert [(x.nazwa, x.wspolny, x.zmieni) for x in d] == [("Kadry", True, True), ("Podróże", False, True)]
    (jana,) = sg.na_biurku(replace(K_OLI, osoba="UJAN", jest_wlascicielem=False), False).dzialaja
    assert jana.nazwa == "Kadry" and not jana.zmieni


def test_podpowiedz_na_biurku_mowi_tylko_co_ta_osoba_moze():
    j = sg_j(False)
    wspolny, moj = sg.Dziala("Kadry", "", True, False), sg.Dziala("Podróże", "", False, True)
    assert sg.jak_z_nimi([wspolny], j) == "Na kanale napisz „@Kamil Kadry: …”, a w rozmowie ze mną „Kadry: …”."
    assert "„wyłącz Podróże”" in sg.jak_z_nimi([wspolny, moj], j) and "kanale" not in sg.jak_z_nimi([wspolny, moj], j)
    assert not POLSKIE.search(sg.jak_z_nimi([sg.Dziala("HR", "", True, True)], sg_j(True)))


# --- pierwsze zlecenia ------------------------------------------------------------------------------------------------
def test_zlecenie_na_poczcie_tylko_dla_wlasciciela_ze_skrzynka(baza, skrzynka):
    sg.wlacz(OLA, None, KSIEGOWOSC)
    obca = replace(K_OLI, osoba="UJAN", jest_wlascicielem=False)
    ((nazwa, moje),) = sg.na_biurku(K_OLI, False).nowi
    ((_, jej),) = sg.na_biurku(obca, False).nowi
    assert nazwa == "Księgowość" and moje[2].nazwa == "Faktury z poczty w Excelu"
    assert [z.nazwa for z in jej] == [p.nazwa for p in KSIEGOWOSC.pl.proby]
    assert sg.zadanie(K_OLI, moje[2].id, False) == moje[2] and sg.zadanie(obca, moje[2].id, False) is None
    assert not sg.na_biurku(obca, False).do_wlaczenia  # włącza osoba, na której koncie pracuje Kamil


def test_zlecenia_maja_obecna_nazwe_i_znikaja_po_dwoch_tygodniach(baza, monkeypatch):
    p = praca(OLA, KANAL, "dla całego zespołu")
    zapisz(p, zakres="zespol")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", nowa_nazwa="Finanse")
    ((nazwa, proby),) = sg.na_biurku(K_OLI, False).nowi
    assert nazwa == "Finanse" and all(z.polecenie.startswith("Finanse: ") for z in proby)
    assert KSIEGOWOSC not in sg.na_biurku(K_OLI, False).do_wlaczenia
    monkeypatch.setattr(sg, "DNI_PROB", 0)
    assert not sg.na_biurku(K_OLI, False).nowi


def test_blad_bazy_nie_psuje_biurka(baza, monkeypatch):
    monkeypatch.setattr(sg, "_wspolni", lambda k: 1 / 0)
    assert sg.na_biurku(K_OLI, False) == sg.NaBiurku()


# --- Slack ------------------------------------------------------------------------------------------------------------
def test_slack_wlacza_jednym_kliknieciem_i_zleca_probe(bot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sg, "_przegladarka", lambda: True)
    bot.otworz()
    w = bot.widok()
    assert slack.naglowki(w)[-1] == "Gotowi specjaliści" and "Twoi specjaliści" not in slack.naglowki(w)
    assert [g[0] for g in slack.guziki(w) if g[0].startswith(WLACZ)] == [WLACZ + k for k in WZORY]
    bot.klik(WLACZ + "ksiegowosc", "ksiegowosc")
    bot.klik(WLACZ + "ksiegowosc", "ksiegowosc")
    w = bot.widok()
    n = slack.napis(w)
    assert "„Księgowość” już działa dla całego zespołu" in n and "Te zlecenia nie potrzebują poczty" in n
    assert slack.naglowki(w)[-2:] == ["Twoi specjaliści", "Gotowi specjaliści"] and "„wyłącz Księgowość”" in n
    assert bot.zlecenia == []
    przyciski = [e for x in w if x["type"] == "actions" for e in x["elements"]]
    reszta = [e for e in przyciski if e.get("action_id", "").startswith(WLACZ)]
    assert [x["text"]["text"] for x in reszta] == ["Włącz: Kadry", "Włącz: Oferty", "Włącz: Obsługa klienta"]
    assert len({x["action_id"] for x in reszta}) == 3 and len(w) <= slack.slack_biurko.MAX_BLOKOW
    proba = next(v for a, v in slack.guziki(w) if v.startswith(sg.PROBA))
    slack.slack_biurko.zapomnij()  # restart między włączeniem a zleceniem
    bot.klik(slack.slack_biurko.AKCJA_ZLEC, proba)
    assert len(bot.zlecenia) == 1 and "kalendarz terminów podatkowych" in bot.zlecenia[0].tekst


def test_slack_druga_osoba_widzi_proby_ale_nie_wlacza(bot):  # noqa: F811
    bot.otworz(kto=BARTEK)
    assert "Gotowi specjaliści" not in slack.naglowki(bot.widok(BARTEK))
    bot.klik(WLACZ + "kadry", "kadry", kto=BARTEK)  # stary widok albo podrobione kliknięcie
    assert "włącza tu osoba, na której koncie AI" in slack.napis(bot.widok(BARTEK))
    g = Gdzie(f"slack:{ZESPOL}:{ANIA}", f"slack:{ZESPOL}", autor=ANIA)
    assert specjalisci.widoczni(g) == []
    sg.wlacz(g, None, KADRY)
    bot.otworz(kto=BARTEK)
    assert "Nowy specjalista „Kadry”" in slack.napis(bot.widok(BARTEK))


def test_slack_po_angielsku_i_nieznana_rola(bot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slack.slack_biurko, "_po_angielsku", lambda *_a: True)
    bot.otworz()
    bot.klik(WLACZ + "oferty", "oferty")
    n = slack.napis(bot.widok())
    assert "“Quotes” is now working" in n and "Turn on: HR" in n and not POLSKIE.search(n)
    bot.klik(WLACZ + "x", "nie-ma-takiej")
    assert "couldn’t turn on" in slack.napis(bot.widok())


# --- Teams ------------------------------------------------------------------------------------------------------------
def test_teams_wlacza_i_zleca(b):  # noqa: F811
    k = teams.otworz(b)
    assert teams.tytuly(k).count("Włącz") == 4
    k = teams.kliknij(b, teams.guzik(k, "Włącz", 1))
    assert "„Kadry” już działa" in teams.napis(k) and teams.naglowki(k)[-2:] == [
        "Twoi specjaliści",
        "Gotowi specjaliści",
    ]
    assert "„wyłącz Kadry”" in teams.napis(k)
    assert [x for x in teams.tytuly(k) if x.startswith("Włącz")] == [
        "Włącz: Księgowość",
        "Włącz: Oferty",
        "Włącz: Obsługa klienta",
    ]
    assert teams.teams_biurko._rozmiar(k["body"]) < teams.teams_biurko.MAX_KARTA
    teams.kliknij(b, teams.guzik(k, "Zleć"))
    assert [z.tekst for z in b.zlecenia] == [KADRY.pl.proby[0].polecenie.format("Kadry")]


# --- aplikacja --------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(baza):
    from openkamil import specjalisci_gotowi_api

    a = FastAPI()
    a.include_router(specjalisci_gotowi_api.router)
    return TestClient(a, base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"})


def test_aplikacja_wlacza_dla_wszystkich_zespolow(api):
    o = api.get("/ai/specjalisci/gotowi").json()
    assert [x["nazwa"] for x in o["specjalisci"]] == ["Księgowość", "Kadry", "Oferty", "Obsługa klienta"]
    assert not any(x["wlaczony"] or x["proby"] for x in o["specjalisci"]) and o["poczta"] is False
    for _ in range(2):
        x = api.post("/ai/specjalisci/gotowi/kadry").json()
        assert x["wlaczony"] and len(x["proby"]) == 3 and x["proby"][0]["polecenie"].startswith("Kadry: ")
    assert [x.nazwa for x in specjalisci.widoczni(JAN)] == ["Kadry"]
    assert api.post("/ai/specjalisci/gotowi/nie-ma").status_code == 404
    del api.headers["X-OpenKamil"]  # obca strona w przeglądarce
    assert api.post("/ai/specjalisci/gotowi/kadry").status_code == 403


def test_aplikacja_po_angielsku_i_wspolny_ze_slackiem(api):
    sg.wlacz(OLA, None, OFERTY)  # włączony na Biurku w Slacku
    o = api.get("/ai/specjalisci/gotowi", headers={"Accept-Language": "en"}).json()["specjalisci"]
    assert [(x["nazwa"], x["wlaczony"]) for x in o][:3] == [("Bookkeeping", False), ("HR", False), ("Oferty", True)]
    api.post("/ai/specjalisci/gotowi/oferty")
    assert len(specjalisci.widoczni(Gdzie(WLASCICIEL, None))) == 1


def test_aplikacja_pokazuje_wylacza_i_przywraca(api):
    p = praca(OLA, KANAL, "dla całego zespołu")
    zapisz(p, zakres="zespol")
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", wiedza_dodaj=["VAT to 23%."])
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="reklamacje", instrukcja="Grzecznie.", zakres="zespol")

    def stan():
        return {x["nazwa"]: x for x in api.get("/ai/specjalisci/gotowi").json()["specjalisci"]}

    s = stan()
    assert len(s) == 5 and s["Reklamacje"]["instrukcja"] == "Grzecznie." and s["Reklamacje"]["proby"] == []
    assert s["Księgowość"]["wiedza"] == ["VAT to 23%."] and s["Kadry"]["instrukcja"] == ""
    for nazwa in ("Księgowość", "Reklamacje"):
        adres = f"/ai/specjalisci/gotowi/{s[nazwa]['klucz']}"
        x = api.delete(adres).json()
        assert (x["nazwa"], x["wlaczony"], x["proby"]) == (nazwa, False, [])
        assert nazwa not in [x.nazwa for x in specjalisci.widoczni(OLA)]
        for _ in range(2):
            assert api.post(adres).json()["wlaczony"]
    assert stan() == s
    assert api.delete("/ai/specjalisci/gotowi/kadry").json()["wlaczony"] is False  # już wyłączony
    assert api.delete("/ai/specjalisci/gotowi/wlasny-999").status_code == 404
    assert api.post("/ai/specjalisci/gotowi/wlasny-999").status_code == 404


def test_aplikacja_wie_kto_prowadzi_rozmowe(api):
    def kto(rozmowa="z1"):
        return api.get("/ai/specjalisci/prowadzi", params={"rozmowa": rozmowa}).json()["nazwa"]

    assert kto() is None
    api.post("/ai/specjalisci/gotowi/kadry")
    x = specjalisci.widoczni(Gdzie(WLASCICIEL, None))[0]
    specjalisci.ustaw_prowadzacego(specjalisci.klucz_watku(None, "z1"), x.id)
    assert (kto(), kto("z2")) == ("Kadry", None)
    api.delete("/ai/specjalisci/gotowi/kadry")  # wyłączony już nie prowadzi, jak przy pracy
    assert kto() is None
    api.post("/ai/specjalisci/gotowi/kadry")
    specjalisci.ustaw_prowadzacego(specjalisci.klucz_watku(None, "z1"), 0)
    assert kto() is None
    assert api.get("/ai/specjalisci/prowadzi").status_code == 422


def test_telefon_wie_kto_prowadzi_rozmowe_z_aplikacji_i_nic_wiecej(api):
    """Inaczej ekran rozmowy na telefonie i drugim komputerze pytał na próżno przy każdym otwarciu."""
    assert telefon_api.dozwolone("GET", "/specjalisci/prowadzi?rozmowa=z1")
    assert not telefon_api.dozwolone("POST", "/specjalisci/prowadzi?rozmowa=z1")
    api.post("/ai/specjalisci/gotowi/kadry")
    x = specjalisci.widoczni(Gdzie(WLASCICIEL, None))[0]
    specjalisci.ustaw_prowadzacego("slack:C1:123.4", x.id)  # rozmowa z kanału, nie z aplikacji
    for rozmowa in ("slack:C1:123.4", "C1:123.4"):
        assert api.get("/ai/specjalisci/prowadzi", params={"rozmowa": rozmowa}).json() == {"nazwa": None}


def jeden(nazwa):
    return next(x for x in specjalisci.widoczni(OLA_DM) if x.nazwa == nazwa)


def _lista(api, **naglowki):
    return api.get("/ai/specjalisci/gotowi", headers=naglowki).json()["specjalisci"]


def test_aplikacja_wylaczony_zostaje_na_liscie_i_wraca_w_calosci(api):
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="reklamacje", instrukcja="Grzecznie.", zakres="zespol")
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", wiedza_dodaj=["Zwrot do 14 dni."])
    uzyj(praca(OLA_DM, DM, "tylko dla mnie"), "specjalista_zapisz", nazwa="Prywatny Oli", rola="sprawy Oli")
    przed = next(x for x in _lista(api) if x["nazwa"] == "Reklamacje")
    api.delete(f"/ai/specjalisci/gotowi/{przed['klucz']}")
    specjalisci.usun(OLA_DM, jeden("Prywatny Oli"))

    lista = _lista(api)  # ekran otwarty od nowa
    x = lista[-1]
    assert (x["klucz"], x["nazwa"], x["wlaczony"], x["wiedza"]) == (
        przed["klucz"],
        "Reklamacje",
        False,
        ["Zwrot do 14 dni."],
    )
    zostalo = datetime.fromisoformat(x["wroci_do"]) - datetime.now(UTC)
    assert timedelta(days=29, hours=23) < zostalo <= timedelta(days=30)
    assert "Prywatny Oli" not in [x["nazwa"] for x in lista]  # cudzego prywatnego nie widać

    assert api.post(f"/ai/specjalisci/gotowi/{x['klucz']}").json() == przed
    assert next(x for x in _lista(api) if x["nazwa"] == "Reklamacje") == przed and len(_lista(api)) == len(lista)


def test_aplikacja_gdy_nazwe_zajal_ktos_inny_wraca_z_numerem(api):
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="stare", instrukcja="Po staremu.", zakres="zespol")
    klucz = next(x["klucz"] for x in _lista(api) if x["nazwa"] == "Reklamacje")
    api.delete(f"/ai/specjalisci/gotowi/{klucz}")
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="nowe", instrukcja="Po nowemu.", zakres="zespol")
    assert [x["wlaczony"] for x in _lista(api) if x["nazwa"] == "Reklamacje"] == [True, False]
    x = api.post(f"/ai/specjalisci/gotowi/{klucz}").json()
    assert (x["nazwa"], x["instrukcja"], x["wlaczony"]) == ("Reklamacje 2", "Po staremu.", True)
    assert {x["nazwa"]: x["instrukcja"] for x in _lista(api) if x["nazwa"].startswith("Rekl")} == {
        "Reklamacje": "Po nowemu.",
        "Reklamacje 2": "Po staremu.",
    }


def test_aplikacja_wylaczona_rola_pod_nazwa_firmy_i_zajete_miejsce(api):
    """Rola po zmianie nazwy: „Włącz” mówi, kto wróci. Gdy jej miejsce ma już inny, dawny wraca osobno."""
    p = praca(OLA, KANAL, "dla całego zespołu")
    zapisz(p, zakres="zespol")
    specjalisci.zapisz(OLA, None, jeden("Księgowość"), "Finanse", zakres="zespol", wiedza_dodaj=["VAT to 23%."])
    api.delete("/ai/specjalisci/gotowi/ksiegowosc")
    x = next(x for x in _lista(api) if x["klucz"] == "ksiegowosc")
    assert (x["nazwa"], x["wlaczony"], x["wiedza"]) == ("Finanse", False, ["VAT to 23%."]) and x["wroci_do"]
    assert len(_lista(api)) == 4  # nie ma go drugi raz pod spodem
    uzyj(p, "specjalista_zapisz", nazwa="Księgowość", rola="własna", instrukcja="Własna.", zakres="zespol")
    lista = _lista(api)
    assert [(x["nazwa"], x["wlaczony"]) for x in lista if x["klucz"] in ("ksiegowosc", lista[-1]["klucz"])] == [
        ("Księgowość", True),
        ("Finanse", False),
    ]
    x = api.post(f"/ai/specjalisci/gotowi/{lista[-1]['klucz']}").json()
    assert x["wlaczony"] and x["klucz"] in [y["klucz"] for y in _lista(api) if y["nazwa"] == "Finanse"]


def test_biurko_mowi_jak_wroci_wylaczony(baza):
    p = praca(OLA, KANAL, "dla całego zespołu")
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="reklamacje", instrukcja="Grzecznie.", zakres="zespol")
    specjalisci.usun(OLA, jeden("Reklamacje"))
    ola = replace(K_OLI, wlasciciel="UJAN", jest_wlascicielem=False)
    obcy = replace(ola, osoba="UEWA")
    assert sg.na_biurku(ola, False).wylaczeni == ("Reklamacje",)  # autorka
    assert sg.na_biurku(obcy, False).wylaczeni == ()  # nie może przywrócić
    for en, tekst in ((False, "włącz Reklamacje"), (True, "turn on Reklamacje")):
        n = sg.na_biurku(ola, en)
        assert tekst in repr(slack.slack_biurko._dzialaja(n, sg_j(en)))
        assert tekst in repr(
            teams.teams_biurko._dzialaja(n, teams.teams_biurko._Rysik(sg_j(en), en, "Europe/Warsaw", lambda x: x))
        )
    uzyj(p, "specjalista_zapisz", nazwa="Reklamacje", rola="nowe", instrukcja="Nowe.", zakres="zespol")
    assert sg.na_biurku(ola, False).wylaczeni == ()  # „włącz Reklamacje” trafiłoby do nowego


def test_telefon_moze_wlaczyc():
    assert telefon_api.dozwolone("DELETE", "/specjalisci/gotowi/wlasny-12")
    assert telefon_api.dozwolone("GET", "/specjalisci/gotowi")
    assert telefon_api.dozwolone("POST", "/specjalisci/gotowi/ksiegowosc")
    assert not telefon_api.dozwolone("POST", "/specjalisci/gotowi/../x")
