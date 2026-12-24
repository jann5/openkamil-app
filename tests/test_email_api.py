"""E-mail jako kanał Kamila: ekran ustawień w aplikacji (API). Logowanie do skrzynki jest zastąpione atrapą."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil.__main__ import migruj
from openkamil.kanaly import email_kanal as ek
from openkamil.pamiec import BladPamieci
from openkamil.poczta import imap, konta

SKRZYNKA = {
    "adres": "kamil@test.local", "nazwa": "Kamil", "imap_host": "127.0.0.1", "imap_port": 3143,
    "smtp_host": "127.0.0.1", "smtp_port": 3025, "login": "kamil", "tls": "brak", "smtp_tls": "brak", "haslo": "tajne",
}  # fmt: skip


@pytest.fixture
def api(monkeypatch):
    from openkamil.ai import api as modul

    migruj()
    monkeypatch.setattr(ek, "_kanal", None)  # jeden kanał na proces: każdy test ma swój katalog danych
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda k, h: None)
    app = FastAPI()
    app.include_router(modul.router)
    yield TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})
    monkeypatch.setattr(ek, "_kanal", None)


def test_na_poczatku_wylaczone_i_bez_skrzynki(api):
    s = api.get("/ai/email").json()
    assert s["wlaczony"] is False and s["adres_kamila"] is None and s["dziala"] is False
    assert s["pominiete"] == {"obcy": 0, "niepotwierdzony": 0, "automat": 0, "za_duzo": 0, "za_duzy": 0}


def test_podlaczenie_skrzynki_i_wlaczenie_kanalu(api):
    r = api.post("/ai/email/skrzynka", json=SKRZYNKA)
    assert r.status_code == 200 and r.json()["adres_kamila"] == "kamil@test.local"
    assert "tajne" not in r.text  # hasła nie ma w odpowiedzi
    r = api.put("/ai/email", json={"wlasciciel": "Szef@Test.Local", "dozwoleni": ["ania@test.local", "@firma.pl"]})
    s = r.json()
    assert r.status_code == 200 and s["wlaczony"] is True and s["wlasciciel"] == "szef@test.local"
    assert s["dozwoleni"] == ["ania@test.local", "@firma.pl"]
    assert [k.adres for k in konta.lista("kamil")] == ["kamil@test.local"]
    assert konta.lista() == []  # nie jest to skrzynka właściciela


def test_wlaczenie_bez_skrzynki_daje_prosty_komunikat(api):
    r = api.put("/ai/email", json={"wlasciciel": "szef@test.local", "dozwoleni": []})
    assert r.status_code == 400 and "podłącz skrzynkę Kamila" in r.json()["detail"]


def test_zly_adres_na_liscie_daje_komunikat(api):
    api.post("/ai/email/skrzynka", json=SKRZYNKA)
    r = api.put("/ai/email", json={"wlasciciel": "szef@test.local", "dozwoleni": ["to nie adres"]})
    assert r.status_code == 400 and "ania@firma.pl" in r.json()["detail"]


def test_zle_haslo_do_skrzynki_nie_zapisuje_nic(api, monkeypatch):
    def zle(k, h):
        raise BladPamieci("Skrzynka odrzuciła login albo hasło.")

    monkeypatch.setattr(imap, "sprawdz_polaczenie", zle)
    r = api.post("/ai/email/skrzynka", json=SKRZYNKA)
    assert r.status_code == 400 and "hasło" in r.json()["detail"]
    assert konta.lista("kamil") == []


def test_wylaczenie_i_usuniecie_skrzynki(api):
    api.post("/ai/email/skrzynka", json=SKRZYNKA)
    api.put("/ai/email", json={"wlasciciel": "szef@test.local", "dozwoleni": []})
    r = api.post("/ai/email/wylacz")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["wlaczony"] is False and s["adres_kamila"] == "kamil@test.local"  # skrzynka zostaje, kanał stoi
    s = api.delete("/ai/email/skrzynka").json()
    assert s["adres_kamila"] is None and konta.lista("kamil") == []


def test_tylko_okno_aplikacji_ma_dostep(api):
    assert api.get("/ai/email", headers={"Origin": "https://zla.example"}).status_code == 403
    r = api.post("/ai/email/skrzynka", json=SKRZYNKA, headers={"Origin": "https://zla.example"})
    assert r.status_code == 403
    assert konta.lista("kamil") == []
