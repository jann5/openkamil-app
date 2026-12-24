"""Logowanie do aplikacji z panelu serwera: dostawca wraca na stronę panelu, a kod oddaje Kamilowi właściciel."""

import http.client
from urllib.parse import parse_qs, urlsplit

import pytest

from openkamil import polaczenia, powrot_logowania, telefon_api
from openkamil.aplikacje import rdzen
from openkamil.config import ustawienia
from tests.test_aplikacje import atrapa_oauth, czysto, klient_api  # noqa: F401

PANEL = "https://openkamil.com/start/"


@pytest.fixture
def serwer(monkeypatch):
    monkeypatch.setattr(ustawienia(), "tryb_dostawcow", "kamil_hosted")
    monkeypatch.setattr(ustawienia(), "kontener_dedykowany", True)


def _u_dostawcy(adres: str) -> dict:
    """Człowiek zgadza się u dostawcy: z czym wraca jego przeglądarka i dokąd."""
    u = urlsplit(adres)
    c = http.client.HTTPConnection("127.0.0.1", u.port, timeout=5)
    c.request("GET", f"{u.path}?{u.query}")
    powrot = c.getresponse().getheader("Location")
    c.close()
    assert powrot.startswith(PANEL + "?")
    return {k: v[0] for k, v in parse_qs(urlsplit(powrot).query).items() if k in ("state", "code", "iss")}


def test_na_komputerze_powrot_zostaje_na_tym_komputerze():
    assert powrot_logowania.adres(47615, rdzen.SCIEZKA_POWROTU) == f"http://127.0.0.1:47615{rdzen.SCIEZKA_POWROTU}"


def test_logowanie_z_panelu_serwera(serwer, atrapa_oauth):  # noqa: F811
    k = klient_api()
    r = k.post("/ai/aplikacje", json={"adres": f"{atrapa_oauth.baza}/mcp", "nazwa": "Zadania"})
    id_ = r.json()["aplikacja"]["id"]
    assert k.get("/ai/aplikacje").json()["powrot"] == PANEL

    dane = _u_dostawcy(k.post(f"/ai/aplikacje/{id_}/zaloguj").json()["adres"])
    assert k.post("/ai/aplikacje/powrot", json={**dane, "state": "cudzy"}).status_code == 409
    r = k.post("/ai/aplikacje/powrot", json=dane)
    assert r.status_code == 200 and r.json() == {"nazwa": "Zadania"}, r.text
    [w] = k.get("/ai/aplikacje").json()["aplikacje"]
    assert w["polaczona"] and w["test"]["ok"]
    # Ten sam powrót drugi raz (odświeżona karta) niczego nie zmienia.
    r = k.post("/ai/aplikacje/powrot", json=dane)
    assert r.status_code == 409 and "jeszcze raz" in r.json()["detail"]
    # Przycisk na karcie w rozmowie idzie tą samą drogą.
    adres = polaczenia.zacznij_logowanie(polaczenia.APLIKACJA + id_, 8000)
    assert parse_qs(urlsplit(adres).query)["redirect_uri"] == [PANEL]


def test_odmowa_u_dostawcy_daje_zdanie(serwer, atrapa_oauth):  # noqa: F811
    k = klient_api()
    id_ = k.post("/ai/aplikacje", json={"adres": f"{atrapa_oauth.baza}/mcp"}).json()["aplikacja"]["id"]
    stan = parse_qs(urlsplit(k.post(f"/ai/aplikacje/{id_}/zaloguj").json()["adres"]).query)["state"][0]
    r = k.post("/ai/aplikacje/powrot", json={"state": stan, "error": "access_denied"})
    assert r.status_code == 409 and "nie dał dostępu" in r.json()["detail"]


@pytest.mark.parametrize(
    "metoda, sciezka",
    [
        ("GET", "/aplikacje"),
        ("POST", "/aplikacje"),
        ("POST", "/aplikacje/powrot"),
        ("POST", "/aplikacje/crm_firmy_2/zaloguj"),
        ("PUT", "/aplikacje/crm/klucz"),
        ("DELETE", "/aplikacje/crm"),
        ("POST", "/wiedza/uslugi/notion/polacz"),
        ("DELETE", "/wiedza/uslugi/confluence"),
        ("POST", "/bazy/sprawdz"),
        ("PATCH", "/bazy/b0123456789ab"),
        ("POST", "/prosby/abc/polacz"),
        ("GET", "/listy"),
        ("GET", "/listy/7"),
        ("GET", "/listy/7/plik"),
        ("POST", "/listy/7/wiersz/usun"),
        ("GET", "/rutyny/7/odpowiedzi"),
        ("POST", "/rutyny/7/odpowiedzi/zakoncz"),
    ],
)
def test_podlacza_tylko_wlasciciel_serwera(metoda, sciezka):
    assert telefon_api.dozwolone(metoda, sciezka, wlasciciel_serwera=True)
    assert not telefon_api.dozwolone(metoda, sciezka)


@pytest.mark.parametrize(
    "metoda, sciezka",
    [
        ("GET", "/aplikacje/oauth/powrot"),
        ("GET", "/wiedza/oauth/powrot"),
        ("PUT", "/wiedza/obsidian"),
        ("GET", "/listy/7/excel"),
        ("POST", "/wiedza/uslugi/inna/polacz"),
        ("DELETE", "/bazy/../aplikacje/crm"),
    ],
)
def test_reszta_zostaje_zamknieta(metoda, sciezka):
    assert not telefon_api.dozwolone(metoda, sciezka, wlasciciel_serwera=True)
