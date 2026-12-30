"""Komputer, który jest tylko oknem innego: nic nie robi sam, a powrót przywraca Kamila tutaj."""

import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import __main__ as wejscie
from openkamil import bez_usypiania, telefon, telefon_api
from openkamil.ai.api import _tylko_okno_aplikacji
from openkamil.config import ustawienia
from openkamil.urzadzenia import api, okno, okno_api
from openkamil.urzadzenia.konto import BladKonta
from tests.test_urzadzenia_komputer import sw  # noqa: F401  (fixture)

MINI = {"id": "urz_mini", "nazwa": "Mac Studio"}


@pytest.fixture
def dysk(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path / "dane"))
    (tmp_path / "dane").mkdir()
    ustawienia.cache_clear()
    monkeypatch.setattr(okno, "wlaczone", lambda: True)
    monkeypatch.setattr(okno, "_tryb", okno._JESZCZE_NIE)
    yield tmp_path / "dane"
    ustawienia.cache_clear()


def od_nowa(monkeypatch):
    monkeypatch.setattr(okno, "_tryb", okno._JESZCZE_NIE)


@pytest.fixture
def klient(dysk, sw, monkeypatch):  # noqa: F811
    starty = []
    monkeypatch.setattr(okno, "od_nowa", lambda: starty.append(1))
    monkeypatch.setattr(okno_api, "wlaczone", lambda: True)
    monkeypatch.setattr(api, "wlaczone", lambda: True)
    monkeypatch.setattr(telefon, "telefony", lambda: sw.t)
    app = FastAPI()
    app.include_router(okno_api.router)
    app.dependency_overrides[_tylko_okno_aplikacji] = lambda: None
    k = TestClient(app)
    k.starty = starty
    return k


def test_wybor_dziala_od_nastepnego_startu_i_wraca(klient, dysk, monkeypatch):
    assert klient.get("/ai/okno").json()["gdzie"] is None
    assert klient.post("/ai/okno/inny", json=MINI).status_code == 204
    assert okno.tryb() is None and klient.starty == [1]  # ten sam program nie zmienia trybu w połowie pracy
    od_nowa(monkeypatch)
    assert klient.get("/ai/okno").json()["gdzie"] == MINI
    assert klient.post("/ai/okno/ten").status_code == 204
    od_nowa(monkeypatch)
    assert okno.tryb() is None and klient.starty == [1, 1] and not (dysk / "okno.json").exists()


def test_nie_przelacza_w_polowie_zadania(klient, dysk):
    with bez_usypiania.praca():
        assert klient.post("/ai/okno/inny", json=MINI).status_code == 409
    assert not (dysk / "okno.json").exists() and not klient.starty


def test_zepsuty_plik_nie_rusza_drugiego_kamila(dysk):
    (dysk / "okno.json").write_text("{", "utf-8")
    assert okno.tryb() == {"id": "", "nazwa": ""}


def test_wylacznik_konta_konczy_tryb(dysk, monkeypatch):
    okno.zapisz(MINI)
    monkeypatch.setattr(okno, "wlaczone", lambda: False)
    assert okno.tryb() is None


@pytest.mark.parametrize("gdzie, ruszyl", [(None, True), (MINI, False)])
def test_start_programu(dysk, monkeypatch, gdzie, ruszyl):
    """`serwer()` rusza pracę w tle jednym wywołaniem. W trybie okna nie rusza jej wcale."""
    okno.zapisz(gdzie)
    slad = []
    for co in ("migruj", "_pilnuj_rodzica"):
        monkeypatch.setattr(wejscie, co, lambda: None)
    monkeypatch.setattr(wejscie, "_rusz_prace", lambda u: slad.append("praca"))
    monkeypatch.setattr(okno, "pilnuj_konta", lambda: slad.append("konto"))
    monkeypatch.setattr("openkamil.projekty.bramka.przy_starcie", lambda: slad.append("projekty"))
    monkeypatch.setattr("openkamil.epoka_rozmow.przy_starcie", lambda: None)
    monkeypatch.setattr("openkamil.narzedzia.ustaw_adres", lambda a: None)
    monkeypatch.setattr("openkamil.pamiec_md.wlacz_kopie", lambda: None)
    # Sieć Windowsa ma własny wątek bez końca, więc tu by nie wrócił. Pilnuje go test_windows_system.py.
    monkeypatch.setattr("openkamil.windows.wlacz", lambda katalog: None)
    monkeypatch.setattr(wejscie.uvicorn.Server, "run", lambda self: setattr(self, "started", True))
    # Wszystko, co rusza w tle poza `_rusz_prace`, ma tu wyjść na jaw.
    monkeypatch.setattr(wejscie.threading.Thread, "start", lambda self: self.run())
    wejscie.serwer("127.0.0.1", 1)
    assert slad == (["praca", "projekty"] if ruszyl else ["konto"])


def test_w_trybie_okna_przechodza_tylko_ekrany_konto_i_powrot(dysk, tmp_path, monkeypatch):
    from openkamil.app import api as cale

    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("ekran", "utf-8")
    monkeypatch.setattr(ustawienia(), "katalog_ui", ui)
    okno.zapisz(MINI)
    k = TestClient(cale, base_url="http://127.0.0.1")
    trasy = [t for r in cale.routes for t in (r.effective_route_contexts() if hasattr(r, "original_router") else [r])]
    wszystkie = {(m, t.path) for t in trasy for m in getattr(t, "methods", None) or ()}
    assert len(wszystkie) > 200  # naprawdę widzimy całe API
    przeszly = {
        (m, s) for m, s in wszystkie if okno._wolno({"type": "http", "path": re.sub(r"[{}]|:path", "", s), "method": m})
    }
    assert przeszly == {
        ("GET", "/zdrowie"),
        ("GET", "/ai/obecnosc"),
        ("GET", "/ai/okno"),
        ("POST", "/ai/okno/konto"),
        ("POST", "/ai/okno/inny"),
        ("POST", "/ai/okno/ten"),
        ("POST", "/ai/urzadzenia/konto/kod"),
        ("POST", "/ai/urzadzenia/konto/wejscie"),
        # Tych próśb nie może wysłać tamten komputer: podpisuje je klucz tego, przy którym siedzi człowiek.
        ("POST", "/ai/urzadzenia/konto/mail"),
        ("POST", "/ai/urzadzenia/konto/mail/kod"),
        ("POST", "/ai/urzadzenia/konto/usun"),
        ("POST", "/ai/urzadzenia/konto/odwolaj"),
        ("POST", "/ai/urzadzenia/konto/decyzja"),
    }
    r = k.post("/ai/claude/zlecenie", json={"tresc": "Zrób raport"})
    assert (r.status_code, r.headers["X-Krok"]) == (409, "okno") and "innym komputerze" in r.json()["detail"]
    assert k.get("/..%2fokno.json").status_code == 409 and k.get("/index.html").status_code != 409


def test_konto_wie_ze_to_tylko_okno_a_po_powrocie_znowu_kamil(sw, dysk, monkeypatch):  # noqa: F811
    sw.k._podaj_adres()
    assert sw.konto.wywolania[-1][1]["kamil"] is True
    assert sw.k.zglos_okno() and sw.konto.wywolania[-1] == ("to-urzadzenie", {"kamil": False})
    ile = len(sw.konto.wywolania)
    sw.k._podaj_adres()
    assert len(sw.konto.wywolania) == ile + 1 and sw.konto.wywolania[-1][1]["kamil"] is True
    sw.konto.awaria = True
    assert not sw.k.zglos_okno()  # bez sieci próbuje dalej


def test_logowanie_w_trybie_okna_nie_zaprasza_do_tego_komputera(sw, dysk, monkeypatch):  # noqa: F811
    okno.zapisz(MINI)
    od_nowa(monkeypatch)
    monkeypatch.setattr(
        sw.konto,
        "zapytaj",
        lambda m, s, c=None, **k: (
            sw.konto.wywolania.append((s, c)) or {"sesja": "n", "urzadzenie": "urz_mac", "mail": "ja@example.com"}
        ),
    )
    monkeypatch.setattr(sw.k, "start", lambda: pytest.fail("komputer nie może tu przyjmować urządzeń"))
    sw.k.zaloguj_na_konto("123456")
    assert next(c for s, c in sw.konto.wywolania if s == "wejscie")["urzadzenie"]["kamil"] is False


def test_na_koncie_tylko_to_co_potrzebne(klient, sw, monkeypatch):  # noqa: F811
    def pytaj(m, s, c=None):
        return klient.post("/ai/okno/konto", json={"metoda": m, "sciezka": s, "cialo": c})

    assert pytaj("GET", "moje").status_code == 200
    assert pytaj("POST", "prosba", {"komputer": "urz_mini"}).status_code == 200
    assert pytaj("POST", "urzadzenia/urz_tel/odlacz", {"podpis": None}).status_code == 200
    for m, s in [("POST", "wpust"), ("GET", "stan"), ("POST", "to-urzadzenie"), ("GET", "../moje"), ("GET", "prosba")]:
        assert pytaj(m, s).status_code == 404, s
    assert not any("sesja" in json.dumps(c) for _, c in sw.konto.wywolania)
    monkeypatch.setattr(
        sw.konto, "zapytaj", lambda *a, **k: (_ for _ in ()).throw(BladKonta(401, "zaloguj", "Zaloguj się."))
    )
    assert pytaj("GET", "moje").status_code == 401
    assert klient.get("/ai/okno").json()["mail"] is None


def test_tylko_z_okna_na_tym_komputerze():
    app = FastAPI()
    app.include_router(okno_api.router)
    for metoda, droga in [("GET", ""), ("POST", "/konto"), ("POST", "/inny"), ("POST", "/ten")]:
        r = TestClient(app).request(metoda, f"/ai/okno{droga}", json=MINI, headers={"origin": "https://obca.test"})
        assert r.status_code == 403
        assert not telefon_api.dozwolone(metoda, f"/ai/okno{droga}", wlasciciel_serwera=True)
