"""„Przygotuj mnie przed każdym spotkaniem” włączane przyciskiem w aplikacji."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

import pytest
from fastapi.testclient import TestClient

from openkamil import rutyny, rutyny_api, spotkania_okno
from openkamil.app import utworz_api
from openkamil.ekran import zgody_mac as zm
from openkamil.jezyk_okna import po_angielsku
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rutyny import aplikacja
from tests.test_mac_apki import mac  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_przed_spotkaniem import kalendarz, po  # noqa: F401
from tests.test_rutyny_slowami import zegar  # noqa: F401

NOWA = {"tresc": "Przygotuj mnie na najbliższe spotkanie", "nazwa": "Spotkania", "minut_przed": 30}


@pytest.fixture
def api(kalendarz, zegar, monkeypatch):
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    kalendarz["klikniete"] = []
    monkeypatch.setattr(zm, "stan_jxa", lambda z: kalendarz[z])
    monkeypatch.setattr(zm, "popros_systemowo", lambda z: kalendarz["klikniete"].append(("pyta", z)))
    monkeypatch.setattr(zm, "otworz_ustawienia", lambda z: kalendarz["klikniete"].append(("ustawienia", z)))
    return TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"}
    )  # fmt: skip


def test_jeden_klik_i_kartka_przed_spotkaniem(api, kalendarz, zegar):
    assert api.get("/ai/rutyny/mozliwosci").json() == {"przed_spotkaniem": True}
    r = api.post("/ai/rutyny", json=NOWA)
    assert r.status_code in (200, 201), r.text
    w = r.json()
    assert (w["minut_przed"], w["kiedy"], w["nastepna"]) == (30, "30 min przed każdym spotkaniem z kalendarza", None)
    assert api.post("/ai/rutyny", json=NOWA).json()["id"] == w["id"] and len(rutyny.lista()) == 1  # dwa kliknięcia
    zegar.k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), zegar.wykonawca))  # wynik idzie do okna, bez Slacka
    kalendarz["dodaj"]("A", 60, "Demo oferta")
    assert po(zegar, 25) == 0 and po(zegar, 35) == 1
    assert "Demo oferta" in zegar.wykonawca.zlecenia[-1].nota


def test_ile_wczesniej_zmienia_sie_jednym_wyborem(api):
    id_ = api.post("/ai/rutyny", json=NOWA).json()["id"]
    r = api.patch(f"/ai/rutyny/{id_}", json={"kiedy": "60 minut przed"})
    assert r.status_code == 200, r.text
    assert r.json()["minut_przed"] == 60
    assert [x["minut_przed"] for x in api.get("/ai/rutyny").json()] == [60]


def test_podana_pora_nie_zamienia_go_w_codzienne(api):
    assert api.post("/ai/rutyny", json={**NOWA, "kiedy": "codziennie o 9"}).json()["minut_przed"] == 30


def test_zwykle_zadanie_nie_ma_minut(api):
    w = api.post("/ai/rutyny", json={"tresc": "Podsumuj dzień", "kiedy": "codziennie o 9"}).json()
    assert w["minut_przed"] is None


@pytest.mark.parametrize(
    ("stan", "zdanie", "klikniete"),
    [
        (0, spotkania_okno.MAC_PYTA, ["pyta"]),
        (2, spotkania_okno.W_USTAWIENIACH, ["pyta", "ustawienia"]),
        (4, spotkania_okno.W_USTAWIENIACH, ["pyta", "ustawienia"]),
        (1, spotkania_okno.BLOKUJE_FIRMA, []),
    ],
)
def test_bez_zgody_na_kalendarz_mowi_co_kliknac(api, kalendarz, stan, zdanie, klikniete):
    kalendarz["kalendarz"] = stan
    r = api.post("/ai/rutyny", json=NOWA)
    assert (r.status_code, r.json()["detail"]) == (409, zdanie)
    assert kalendarz["klikniete"] == [(k, zm.KALENDARZ) for k in klikniete]
    assert rutyny.lista() == []  # nic na niby: zadanie powstaje dopiero, gdy ma z czego ruszać
    assert "ekran_" not in zdanie and po_angielsku(zdanie) != zdanie


def test_kalendarz_nie_odpowiada(api, monkeypatch):
    def pada(_):
        raise RuntimeError("osascript")

    monkeypatch.setattr(zm, "stan_jxa", pada)
    r = api.post("/ai/rutyny", json=NOWA)
    assert (r.status_code, r.json()["detail"]) == (409, spotkania_okno.NIE_ODCZYTAL)


def test_bez_maca_przycisku_nie_ma_a_api_pokazuje_droge(api, monkeypatch):
    monkeypatch.setattr(spotkania_okno, "dostepne", lambda: False)
    assert api.get("/ai/rutyny/mozliwosci").json() == {"przed_spotkaniem": False}
    r = api.post("/ai/rutyny", json=NOWA)
    assert r.status_code == 409 and "codziennie o 7:30" in r.json()["detail"]


def test_tylko_do_wlasciciela_i_bez_obserwowania(api, monkeypatch):
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: ("T1", "U1"))
    monkeypatch.setattr(rutyny_api, "_nazwa_kanalu", lambda *_: "zespol")
    r = api.post("/ai/rutyny", json={**NOWA, "gdzie": "kanal", "kanal": "C1ABC"})
    assert (r.status_code, r.json()["detail"]) == (422, spotkania_okno.TYLKO_DLA_CIEBIE)
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    r = api.post("/ai/rutyny", json={**NOWA, "obserwuj": {"rodzaj": "strona", "adres": "https://example.com"}})
    assert (r.status_code, r.json()["detail"]) == (422, spotkania_okno.JEDNO_NARAZ)
    assert api.post("/ai/rutyny", json={**NOWA, "minut_przed": 2}).status_code == 422
