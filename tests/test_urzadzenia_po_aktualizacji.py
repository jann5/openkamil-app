"""Obecny użytkownik dostaje wersję z włączonym kontem: zanim się zaloguje, nic mu nie znika i Kamil dalej pracuje."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from openkamil import config, telefon, wykonawca
from openkamil.__main__ import migruj
from openkamil.telefon import Telefony
from openkamil.urzadzenia import konto as konto_kamila
from openkamil.urzadzenia import poczekalnia
from tests.test_rozmowy_aplikacji import H, _watek
from tests.test_telefon import AtrapaPrzekaznika, od_telefonu, odpowiedzi, para, teraz_ms

# Rozmowy, rutyny, komunikatory, pamięć i konta AI: to, co człowiek otwiera codziennie.
EKRANY = ("/rozmowy", "/rutyny", "/slack", "/teams", "/telegram", "/discord", "/konta", "/pamiec", "/zgody", "/telefon")


@pytest.fixture
def program(monkeypatch):
    """Uruchamia aplikację na tych samych danych: przed aktualizacją (`False`) i po niej (`True`)."""
    from openkamil.app import utworz_api

    monkeypatch.setattr(Telefony, "start", lambda self: None)
    monkeypatch.setattr(poczekalnia.Poczekalnia, "start", lambda self: None)
    monkeypatch.setattr("openkamil.urzadzenia.sys.platform", "darwin")
    monkeypatch.setattr("openkamil.rozmowa.spoznienie.na_komputerze", lambda: True)
    monkeypatch.setenv("OPENKAMIL_URUCHOMIENIE", "a")
    pytania = []
    monkeypatch.setattr(konto_kamila.Konto, "zapytaj", lambda self, *a, **k: pytania.append(a) or {})
    pola = {"szkice": (), "pliki": (), "pamiec": (), "prosby": (), "polacz_ponownie": None, "przerwanie": None}
    pola |= {"model": None, "projekty": (), "pytania": (), "dostawca": "claude", "ok": True}
    praca = lambda tekst, *a, **k: SimpleNamespace(tekst=f"Zrobione: {tekst}", **pola)  # noqa: E731
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", praca)

    def uruchom(konto_wlaczone: bool):
        monkeypatch.setenv("OPENKAMIL_LACZENIE_URZADZEN", "1" if konto_wlaczone else "0")
        config.ustawienia.cache_clear()
        monkeypatch.setattr(telefon, "_telefony", None)
        migruj()
        return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers=H)

    yield uruchom, pytania
    monkeypatch.setattr(telefon, "_telefony", None)
    config.ustawienia.cache_clear()


def test_obecny_uzytkownik_po_aktualizacji_nic_nie_traci_przed_logowaniem(program):
    uruchom, pytania = program
    stary = uruchom(False)
    stary.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": _watek("z1", "Zestaw faktury", "Gotowe.")}]})
    dostep = para(stary.post("/ai/telefon", json={"nazwa": "Telefon Oli"}).json()["adres"])
    przed = {e: (r := stary.get(f"/ai{e}")).status_code and (r.status_code, r.json()) for e in EKRANY}
    assert {kod for kod, _ in przed.values()} == {200}, przed

    nowy = uruchom(True)
    t = telefon.telefony()
    assert t.urzadzenia is not None and nowy.get("/ai/urzadzenia").json()["konto"] is None  # włączone, niezalogowane
    assert {e: (r := nowy.get(f"/ai{e}")).status_code and (r.status_code, r.json()) for e in EKRANY} == przed

    # Kamil pracuje: zlecenie z okna i z telefonu połączonego jeszcze przed aktualizacją.
    assert nowy.post("/ai/zlecenie", json={"tekst": "raport", "zlecenie": "z2"}).json()["tekst"] == "Zrobione: raport"
    t._ws = AtrapaPrzekaznika()
    od_telefonu(t, *dostep, {"id": "a", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "urlopy"})
    odp = odpowiedzi(t, *dostep, 2)
    assert any("Zrobione: urlopy" in json.dumps(o, ensure_ascii=False) for o in odp), odp
    assert not pytania  # żadnego z tych kroków nie trzeba potwierdzać na koncie
