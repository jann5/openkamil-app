"""Urządzenie właściciela na serwerze jednej osoby: parowanie przez konto na stronie i osobna zamknięta lista czynności."""

import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import telefon, telefon_api
from openkamil.ai.logowanie import LogowanieAi
from openkamil.config import ustawienia
from openkamil.telefon import Telefony, odszyfruj
from tests.test_telefon import AtrapaPrzekaznika, H, od_telefonu, odpowiedzi, para, teraz_ms


@pytest.fixture
def serwer(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    monkeypatch.setenv("OPENKAMIL_KONTENER_DEDYKOWANY", "true")
    ustawienia.cache_clear()
    yield
    ustawienia.cache_clear()


@pytest.fixture
def kamil(tmp_path, monkeypatch):
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    pytania = []

    def api(metoda, sciezka, cialo, jezyk):
        pytania.append((metoda, sciezka))
        return telefon_api.Odpowiedz(200, b"{}")

    t = Telefony(tmp_path, "wss://p.test/p", "https://s.test/", lambda *a: ("", None, True), lambda: [], api=api)
    t._ws = AtrapaPrzekaznika()
    return t, pytania


def zapytaj(t, adres, metoda, sciezka, nr="a"):
    pokoj, urz, klucz = para(adres)
    ile = len(t._ws.wyslane)
    od_telefonu(
        t, pokoj, urz, klucz, {"id": nr, "czas": teraz_ms(), "typ": "api", "metoda": metoda, "sciezka": sciezka}
    )
    odpowiedzi(t, pokoj, urz, klucz, ile + 1) if ile == 0 else _czekaj(t, ile + 1)
    return odszyfruj(klucz, pokoj, urz, "k2t", t._ws.wyslane[-1]["dane"])


def _czekaj(t, ile):
    koniec = time.time() + 5
    while len(t._ws.wyslane) < ile and time.time() < koniec:
        time.sleep(0.02)


WLASCICIELA = [
    ("GET", ""),
    ("GET", "/konta"),
    ("GET", "/claude/status?konto=firmowe"),
    ("POST", "/claude/logowanie"),
    ("DELETE", "/claude/logowanie"),
    ("POST", "/claude/kod"),
    ("GET", "/slack"),
    ("GET", "/slack/uprawnienia"),
    ("POST", "/slack/dodaj"),
    ("POST", "/teams/dodaj"),
    ("GET", "/telegram"),
    ("POST", "/telegram"),
    ("DELETE", "/telegram"),
    ("GET", "/discord"),
    ("POST", "/discord"),
    ("POST", "/discord/ponow"),
    ("DELETE", "/discord"),
    ("GET", "/komunikatory/discord"),
    ("PUT", "/komunikatory/telegram"),
    ("GET", "/oddaj/slack"),
    ("PUT", "/oddaj/slack"),
    ("GET", "/zespol"),
    ("POST", "/zespol/wlasciciel"),
    ("GET", "/telefon"),
    ("DELETE", "/telefon/" + "a" * 16),
    ("GET", "/poczta"),
    ("POST", "/poczta"),
    ("GET", "/poczta/biuro-firma-pl-a1b2c3/stan"),
    ("GET", "/poczta/biuro-firma-pl-a1b2c3/podpis"),
    ("PATCH", "/poczta/biuro-firma-pl-a1b2c3"),
    ("DELETE", "/poczta/biuro-firma-pl-a1b2c3"),
    ("GET", "/poczta/przegladarka"),
    ("POST", "/poczta/przegladarka/gmail"),
    ("DELETE", "/poczta/przegladarka/outlook"),
    ("GET", "/email"),
    ("PUT", "/email"),
    ("POST", "/email/skrzynka"),
    ("DELETE", "/email/skrzynka"),
    ("POST", "/email/wylacz"),
    ("GET", "/naprawy"),
    ("POST", "/naprawy"),
    ("PUT", "/zgody/swoboda"),
    ("GET", "/pamiec"),
]


@pytest.mark.parametrize("metoda, sciezka", WLASCICIELA)
def test_wlasciciel_serwera_laczy_konta(serwer, kamil, metoda, sciezka):
    t, pytania = kamil
    assert zapytaj(t, t.paruj("Chrome", True)["adres"], metoda, sciezka)["status"] == 200
    assert pytania == [(metoda, sciezka)]


@pytest.mark.parametrize(
    "metoda, sciezka",
    [
        ("POST", "/telefon"),
        ("POST", "/slack"),
        ("DELETE", "/claude"),
        ("POST", "/claude/komputer"),
        ("GET", "/poczta/status"),
        ("POST", "/telegram/ponow"),
        ("PUT", "/komunikatory/poczta"),
        ("PUT", "/wybor"),
        ("GET", "/poczta/oauth/powrot"),
        ("POST", "/poczta/oauth/google"),
        ("DELETE", "/poczta/oauth"),
        ("DELETE", "/poczta/przegladarka"),
        ("POST", "/poczta/przegladarka/onet"),
        ("PATCH", "/poczta/../telefon"),
        ("PUT", "/zgody/12"),
        ("POST", "/dane/usun-moje"),
        ("GET", "/claude/../telefon"),
        ("GET", "/"),
    ],
)
def test_wlasciciel_serwera_tez_ma_zamknieta_liste(serwer, kamil, metoda, sciezka):
    t, pytania = kamil
    odp = zapytaj(t, t.paruj("Chrome", True)["adres"], metoda, sciezka)
    assert odp["status"] == 403 and json.loads(odp["tresc"])["detail"] == telefon_api.NIE_NA_SERWERZE
    assert not pytania


@pytest.mark.parametrize("metoda, sciezka", [p for p in WLASCICIELA if p[1] != "/pamiec"])
def test_telefon_sparowany_z_komputerem_nie_dostaje_listy_serwera(kamil, metoda, sciezka):
    t, pytania = kamil
    for i, wlasciciel in enumerate((False, True)):  # sam zapis w pliku nic nie daje poza serwerem
        assert zapytaj(t, t.paruj("T", wlasciciel)["adres"], metoda, sciezka, f"n{i}")["status"] == 403
    assert not pytania


def test_zwykly_telefon_na_serwerze_ma_zwykla_liste(serwer, kamil):
    t, pytania = kamil
    assert zapytaj(t, t.paruj("T")["adres"], "GET", "/konta")["status"] == 403
    assert not pytania


def test_nieodebrane_parowanie_traci_waznosc(serwer, kamil):
    t, pytania = kamil
    p = t.paruj("Chrome", True)
    uzyte = t.paruj("Safari", True)
    zapytaj(t, uzyte["adres"], "GET", "/konta")
    dawno = (datetime.now(UTC) - timedelta(seconds=telefon.WAZNOSC_PAROWANIA_S + 5)).isoformat(timespec="seconds")
    for wpis in t._dane["urzadzenia"].values():
        wpis["dodano"] = dawno
    pokoj, urz, klucz = para(p["adres"])
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "x", "czas": teraz_ms(), "typ": "api", "metoda": "GET", "sciezka": "/konta"}
    )
    assert len(pytania) == 1
    nowe = t.paruj("Firefox", True)
    assert {u["id"] for u in t.lista()} == {uzyte["id"], nowe["id"]}


def test_o_nowym_urzadzeniu_wiedza_wczesniejsze(serwer, kamil, monkeypatch):
    t, _ = kamil
    stare = t.paruj("Safari", True)["id"]
    t._dane["urzadzenia"][stare]["push"] = {"endpoint": "https://push.test/1", "jezyk": "en"}
    wyslane = []
    monkeypatch.setattr(t.push, "wyslij", lambda sub, tresc, pilne=False: wyslane.append(tresc))
    t.paruj("Chrome", True)
    t._powiadomienia.shutdown(wait=True)
    assert [w["tekst"] for w in wyslane] == [telefon.NOWE_URZADZENIE["en"]]


def test_api_parowania_wlasciciela_tylko_na_serwerze(tmp_path, monkeypatch):
    from openkamil.ai.api import router

    monkeypatch.setattr(Telefony, "start", lambda self: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    app = FastAPI()
    app.include_router(router)
    k = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))
    assert k.post("/ai/telefon", json={"nazwa": "x", "wlasciciel": True}, headers=H).status_code == 403
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    monkeypatch.setenv("OPENKAMIL_KONTENER_DEDYKOWANY", "true")
    ustawienia.cache_clear()
    try:
        r = k.post("/ai/telefon", json={"nazwa": "x", "wlasciciel": True}, headers=H)
        assert r.status_code == 200 and len(para(r.json()["adres"])[2]) == 32
    finally:
        ustawienia.cache_clear()
        monkeypatch.setattr(telefon, "_telefony", None)


def test_na_serwerze_widac_tylko_claude(serwer):
    assert LogowanieAi._widoczni(("claude", "chatgpt")) == ("claude",)


def test_na_komputerze_widac_wszystkich():
    assert LogowanieAi._widoczni(("claude", "chatgpt")) == ("claude", "chatgpt")


def test_kamil_mowi_ze_pracuje_na_serwerze(serwer):
    from openkamil.kanaly.zapis_lokalny import polaczone

    assert "na Twoim serwerze" in polaczone()


@pytest.mark.parametrize("kanal", ["telegram", "discord"])
def test_wlasciciel_serwera_laczy_bota_przez_przekaznik(serwer, tmp_path, monkeypatch, kanal):
    """Cała droga: przeglądarka, zaszyfrowana ramka, prawdziwy serwer Kamila. Zły kod wraca zdaniem i krokiem naprawy."""
    import importlib

    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    m = importlib.import_module(f"openkamil.kanaly.{kanal}_lokalny")
    dostal = []

    class Menedzer:
        def polacz(self, token):
            dostal.append(token)
            raise m.BladPolaczenia("To nie wygląda na token bota.", "wyglad")

    monkeypatch.setattr(m, "menedzer", Menedzer)
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    klient = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)

    def api(metoda, sciezka, cialo, jezyk):
        r = klient.request(metoda, "/ai" + sciezka, json=cialo)
        return telefon_api.Odpowiedz(r.status_code, r.content, r.headers.get("X-Krok"))

    t = Telefony(tmp_path, "wss://p.test/p", "https://s.test/", lambda *a: ("", None, True), lambda: [], api=api)
    t._ws = AtrapaPrzekaznika()
    pokoj, urz, klucz = para(t.paruj("Chrome", True)["adres"])
    kod = "1" * 60
    zadanie = {
        "id": "a",
        "czas": teraz_ms(),
        "typ": "api",
        "metoda": "POST",
        "sciezka": f"/{kanal}",
        "cialo": {"token": kod},
    }
    od_telefonu(t, pokoj, urz, klucz, zadanie)
    (odp,) = odpowiedzi(t, pokoj, urz, klucz, 1)
    assert dostal == [kod] and (odp["status"], odp["krok"]) == (400, "wyglad")
    assert kod not in odp["tresc"]


def test_panel_wie_ze_to_serwer_wlasciciela(serwer, kamil):
    """Po tym ekrany pocztowe i przełączniki zgód wiedzą, że zmienia się je tutaj, a nie „w aplikacji na komputerze”."""
    t, _ = kamil
    for wlasciciel in (True, False):
        pokoj, urz, klucz = para(t.paruj("Chrome", wlasciciel)["adres"])
        ile = len(t._ws.wyslane)
        od_telefonu(t, pokoj, urz, klucz, {"id": "p", "czas": teraz_ms(), "typ": "ping"})
        _czekaj(t, ile + 1)
        pong = odszyfruj(klucz, pokoj, urz, "k2t", t._ws.wyslane[-1]["dane"])
        assert ("serwer" in pong["umie"]) is wlasciciel
        assert "wlasny" not in pong["umie"], "to nasz hosting"


def test_panel_wie_ze_maszyna_nalezy_do_czlowieka(serwer, kamil, monkeypatch):
    monkeypatch.setattr(ustawienia(), "wlasny_serwer", True)
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj("Chrome", True)["adres"])
    ile = len(t._ws.wyslane)
    od_telefonu(t, pokoj, urz, klucz, {"id": "p", "czas": teraz_ms(), "typ": "ping"})
    _czekaj(t, ile + 1)
    pong = odszyfruj(klucz, pokoj, urz, "k2t", t._ws.wyslane[-1]["dane"])
    assert {"serwer", "wlasny"} <= set(pong["umie"])
