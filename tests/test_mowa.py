"""Dyktowanie: nagranie z aplikacji zamienia się w tekst na tym komputerze (model zastąpiony atrapą)."""

import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, mowa, mowa_api

H = {"X-OpenKamil": "1", "Content-Type": "audio/webm"}


class Atrapa:
    def __init__(self, tekst="Przygotuj fakturę dla Kowalskiego."):
        self.tekst = tekst
        self.jezyki = []

    def przepisz(self, dane, jezyk):
        self.jezyki.append(jezyk)
        return f"  {self.tekst}  "


@pytest.fixture
def silnik(tmp_path, monkeypatch):
    atrapa = Atrapa()
    m = mowa.Mowa(tmp_path / "mowa", "large-v3-turbo", wczytaj=lambda nazwa, katalog: atrapa)
    monkeypatch.setattr(mowa_api, "mowa", lambda: m)
    return m, atrapa


def _api(client=("127.0.0.1", 50000), **naglowki):
    app = FastAPI()
    app.include_router(mowa_api.router)
    return TestClient(app, base_url="http://localhost", client=client, headers={**H, **naglowki})


def test_nagranie_staje_sie_tekstem(silnik):
    _, atrapa = silnik
    r = _api().post("/ai/mowa?jezyk=pl", content=b"\x1aE\xdf\xa3 nagranie")
    assert r.status_code == 200
    assert r.json() == {"tekst": "Przygotuj fakturę dla Kowalskiego."}
    assert atrapa.jezyki == ["pl"]
    assert _api().get("/ai/mowa").json()["gotowe"] is True


def test_cisza_i_zmyslone_podpisy_daja_pusty_tekst(silnik):
    _, atrapa = silnik
    atrapa.tekst = "Napisy stworzone przez społeczność Amara.org"
    assert _api().post("/ai/mowa", content=b"x").json() == {"tekst": ""}


def test_puste_za_duze_i_nie_dzwiek(silnik):
    api = _api()
    assert api.post("/ai/mowa", content=b"").status_code == 400
    assert api.post("/ai/mowa", content=b"x" * (mowa.MAX_NAGRANIE + 1)).status_code == 413
    r = api.post("/ai/mowa", content=b"{}", headers={"Content-Type": "application/json"})
    assert r.status_code == 415
    assert api.post("/ai/mowa?jezyk=polski", content=b"x").status_code == 422


def test_tylko_z_tego_komputera(silnik, monkeypatch):
    assert _api(client=("10.0.0.5", 1)).post("/ai/mowa", content=b"x").status_code == 403
    # Tunel do telefonu przychodzi z 127.0.0.1, ale z nagłówkiem pośrednika: tego nie przepuszczamy.
    assert _api(**{"X-Forwarded-For": "1.2.3.4"}).post("/ai/mowa", content=b"x").status_code == 403
    monkeypatch.setenv("OPENKAMIL_BRAMA_SEKRET", "s" * 32)
    config.ustawienia.cache_clear()
    r = _api(**{"X-OpenKamil-Brama": "s" * 32}).get("/ai/mowa")
    assert r.status_code == 404
    assert "na komputerze" in r.json()["detail"]


def test_pierwsze_pobranie_pokazuje_postep_i_czeka(tmp_path, monkeypatch):
    puszczaj = threading.Event()
    katalog = tmp_path / "mowa"

    def wczytaj(nazwa, k):
        k.mkdir(parents=True)
        (k / "model.bin.incomplete").write_bytes(b"0" * (mowa.ROZMIARY["tiny"] // 4))
        puszczaj.wait(5)
        return Atrapa("Gotowe.")

    m = mowa.Mowa(katalog, "tiny", wczytaj=wczytaj)
    monkeypatch.setattr(mowa_api, "mowa", lambda: m)
    api = _api()
    s = api.post("/ai/mowa/przygotuj").json()
    assert s["gotowe"] is False and s["pobieranie"] is not None
    for _ in range(100):
        if api.get("/ai/mowa").json()["pobieranie"] == 25:
            break
        threading.Event().wait(0.02)
    assert api.get("/ai/mowa").json()["pobieranie"] == 25
    puszczaj.set()
    assert api.post("/ai/mowa", content=b"x").json() == {"tekst": "Gotowe."}


def test_nieudane_pobranie_mowi_co_dalej_i_da_sie_ponowic(tmp_path, monkeypatch):
    proby = []

    def wczytaj(nazwa, k):
        proby.append(1)
        if len(proby) == 1:
            raise OSError("brak sieci")
        return Atrapa("Drugi raz się udało.")

    m = mowa.Mowa(tmp_path / "mowa", "tiny", wczytaj=wczytaj)
    monkeypatch.setattr(mowa_api, "mowa", lambda: m)
    api = _api()
    r = api.post("/ai/mowa", content=b"x")
    assert r.status_code == 503
    assert "Sprawdź internet" in r.json()["detail"]
    assert api.post("/ai/mowa", content=b"x").json() == {"tekst": "Drugi raz się udało."}


def test_model_zwalnia_pamiec_po_bezczynnosci(silnik, monkeypatch):
    m, _ = silnik
    m.przepisz(b"x")
    monkeypatch.setattr(mowa, "BEZCZYNNOSC_S", -1)
    monkeypatch.setattr(mowa.time, "sleep", lambda s: None)
    m._zwalniaj()
    assert m.stan().gotowe is False
    assert m.przepisz(b"x")  # następne nagranie wczytuje model od nowa
