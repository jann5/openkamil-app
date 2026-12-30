"""Okno „Urządzenia”: tylko na tym komputerze i tylko, gdy łączenie jest włączone."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import telefon, telefon_api, urzadzenia
from openkamil.ai.api import _tylko_okno_aplikacji
from openkamil.urzadzenia import api
from tests.test_urzadzenia_komputer import Urzadzenie, sw, z_cyfr, z_kodu  # noqa: F401  (fixture)

DROGI = [
    ("GET", ""),
    ("POST", "/kod"),
    ("DELETE", "/kod"),
    ("POST", f"/prosby/{'a' * 32}/wpusc"),
    ("POST", f"/prosby/{'a' * 32}/to-nie-ja"),
    ("POST", f"/{'a' * 16}/wstrzymaj"),
    ("POST", f"/{'a' * 16}/wznow"),
    ("POST", f"/{'a' * 16}/zaufaj"),
    ("DELETE", f"/{'a' * 16}"),
    ("GET", "/konto"),
    ("POST", "/konto/kod"),
    ("POST", "/konto/wejscie"),
    ("POST", "/konto/wyloguj"),
    ("POST", "/konto/wyloguj-wszedzie"),
    ("POST", "/konto/urz_abc/odlacz"),
    ("POST", "/konto/mail"),
    ("POST", "/konto/mail/kod"),
    ("POST", "/konto/usun"),
    ("POST", "/konto/odwolaj"),
    ("POST", "/konto/decyzja"),
]


@pytest.fixture
def okno():
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[_tylko_okno_aplikacji] = lambda: None
    return TestClient(app)


def test_tylko_okno_na_tym_komputerze():
    app = FastAPI()
    app.include_router(api.router)
    assert {(m, r.path.removeprefix("/ai/urzadzenia")) for r in api.router.routes for m in r.methods} == {
        (m, d.replace("a" * 32, "{nr}").replace("a" * 16, "{urz}").replace("urz_abc", "{id_konta}")) for m, d in DROGI
    }
    for metoda, droga in DROGI:
        assert (
            TestClient(app)
            .request(metoda, f"/ai/urzadzenia{droga}", json={}, headers={"origin": "https://obca.test"})
            .status_code
            == 403
        )
        # Telefon ma okno przez szyfrowany kanał, ale nie to: swoje decyzje podpisuje.
        assert not telefon_api.dozwolone(metoda, f"/ai/urzadzenia{droga}", wlasciciel_serwera=True)


def test_wylaczone(okno):
    assert okno.get("/ai/urzadzenia").json()["wlaczone"] is False
    assert okno.post("/ai/urzadzenia/kod").status_code == 404


@pytest.mark.parametrize(
    "zmienna, wartosc, ma",
    [(None, "", True), ("OPENKAMIL_URUCHOMIENIE", "", False), ("OPENKAMIL_LACZENIE_URZADZEN", "0", False)],
)
def test_serwer_bez_ekranu_nie_ma_tej_drogi(monkeypatch, zmienna, wartosc, ma):
    from openkamil.config import ustawienia

    monkeypatch.delenv("OPENKAMIL_LACZENIE_URZADZEN", raising=False)  # w wydanej aplikacji nikt jej nie ustawia
    monkeypatch.setenv("OPENKAMIL_URUCHOMIENIE", "a")
    monkeypatch.setattr("openkamil.urzadzenia.sys.platform", "darwin")
    monkeypatch.setattr("openkamil.rozmowa.spoznienie.na_komputerze", lambda: True)
    if zmienna:
        monkeypatch.setenv(zmienna, wartosc)
    ustawienia.cache_clear()
    try:
        assert urzadzenia.wlaczone() is ma
        monkeypatch.setattr("openkamil.urzadzenia.sys.platform", "linux")
        assert not urzadzenia.wlaczone()
    finally:
        monkeypatch.undo()
        ustawienia.cache_clear()


def test_droga_w_oknie(okno, sw, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "wlaczone", lambda: True)
    monkeypatch.setattr(telefon, "telefony", lambda: sw.t)
    k = okno.post("/ai/urzadzenia/kod").json()
    assert k["qr_svg"].startswith("<svg") and k["wazny_s"] == 300 and "#kod=" in k["adres"]
    _, d = z_kodu(sw)
    u = Urzadzenie("nowy")
    cyfry = u.do_cyfr(sw)
    s = okno.get("/ai/urzadzenia").json()
    assert (
        s["konto"] == "ja@example.com"
        and s["prosby"][0]["nazwa"] == "nowy"
        and cyfry not in str(s["prosby"][0]["nazwa"])
    )
    wpusc = f"/ai/urzadzenia/prosby/{u.nr}/wpusc"
    zle = f"{(int(cyfry) + 1) % 10_000:04d}"
    assert okno.post(wpusc, json={"cyfry": zle}).json() == {"ok": False, "kod": "zle_cyfry", "zostalo": 2, "urz": ""}
    assert okno.post(wpusc, json={"cyfry": f" {cyfry[:2]} {cyfry[2:]} "}).json()["ok"]
    assert okno.post(f"/ai/urzadzenia/prosby/{u.nr}/to-nie-ja").status_code == 409
    for metoda, co, ma in (
        ("POST", "wstrzymaj", 204),
        ("POST", "wznow", 204),
        ("DELETE", "", 204),
        ("DELETE", "", 404),
    ):
        assert okno.request(metoda, f"/ai/urzadzenia/{d['urz']}/{co}".rstrip("/")).status_code == ma
    sw.konto.awaria = True
    r = okno.post("/ai/urzadzenia/konto/kod", json={"mail": "a@b.pl"})
    assert r.status_code == 503 and "działają dalej" in r.json()["detail"]
    assert r.headers["x-krok"] == "siec"


def test_konto_w_oknie(okno, sw, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "wlaczone", lambda: True)
    monkeypatch.setattr(telefon, "telefony", lambda: sw.t)
    zapytaj, lista = sw.konto.zapytaj, {"mail": "ja@example.com", "komputery": [], "urzadzenia": []}
    lista["urzadzenia"] = [{"id": "urz_tel", "nazwa": "iPhone", "rodzaj": "telefon", "ostatnio": None, "nowe_pole": 1}]
    monkeypatch.setattr(
        sw.konto, "zapytaj", lambda m, s, *a, **k: zapytaj(m, s, *a, **k) | (lista if s == "moje" else {})
    )
    k = okno.get("/ai/urzadzenia/konto").json()
    assert k["mail"] == "ja@example.com" and k["urzadzenia"][0]["nazwa"] == "iPhone"
    _, d = z_cyfr(sw)
    assert okno.delete(f"/ai/urzadzenia/{d['urz']}").status_code == 204  # stąd i z konta
    assert not sw.t.lista() and ("urzadzenia/urz_tel/odlacz", {}) in sw.konto.wywolania
    assert okno.post("/ai/urzadzenia/konto/urz_inne/odlacz").status_code == 204
    _, d = z_cyfr(sw)
    sw.konto.awaria = True  # odłączenie na tym komputerze nie zależy od konta
    assert okno.delete(f"/ai/urzadzenia/{d['urz']}").status_code == 204 and not sw.t.lista()
    assert okno.post("/ai/urzadzenia/konto/wyloguj-wszedzie").status_code == 503
    sw.konto.awaria = False
    assert okno.post("/ai/urzadzenia/konto/wyloguj-wszedzie").status_code == 204
    assert okno.get("/ai/urzadzenia/konto").status_code == 200
