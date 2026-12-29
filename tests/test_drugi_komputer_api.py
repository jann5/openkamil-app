"""Ustawienia › Urządzenia: łączenie po obu stronach, odłączanie i „Zatrzymaj” przez adresy okna aplikacji."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from openkamil.app import utworz_api
from openkamil.config import ustawienia
from openkamil.drugi_komputer import uslugi
from tests import test_drugi_komputer as proba
from tests.test_drugi_komputer import czekaj_na

para = proba.para
H = {"Host": "localhost"}
A = "/ai/drugi-komputer"


@pytest.fixture
def okno(para, monkeypatch):
    """Jedno okno, w którym widać obie strony (dom i laptop z próby)."""
    monkeypatch.setenv("OPENKAMIL_DRUGI_KOMPUTER", "1")
    ustawienia.cache_clear()
    monkeypatch.setattr(uslugi, "dom", lambda: para.dom)
    monkeypatch.setattr(uslugi, "laptop", lambda: para.laptop)
    app = utworz_api()  # cała aplikacja: ogólne adresy kont AI (/ai/{dostawca}/…) nie mogą zasłonić tych
    yield TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)
    ustawienia.cache_clear()


def sparuj(okno) -> str:
    kod = okno.post(f"{A}/kod").json()["kod"]
    assert okno.post(f"{A}/polacz", json={"kod": kod}).json()["stan"] in ("laczy", "cyfry")
    s = czekaj_na(lambda: (x := okno.get(A).json())["zleca"]["parowanie"]["cyfry"] and x)
    cyfry = s["zleca"]["parowanie"]["cyfry"]
    assert s["przyjmuje"]["parowanie"]["cyfry"] == cyfry
    assert okno.post(f"{A}/polacz/cyfry", json={"cyfry": cyfry, "tak": True}).json()["stan"] == "czeka_na_dom"
    assert okno.post(f"{A}/cyfry", json={"cyfry": cyfry, "tak": True}).status_code == 204
    czekaj_na(lambda: okno.get(A).json()["zleca"]["parowanie"]["stan"] == "gotowe")
    return okno.get(A).json()["przyjmuje"]["komputery"][0]["id"]


def test_wylaczona_funkcja_nic_nie_robi(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_DRUGI_KOMPUTER", raising=False)
    ustawienia.cache_clear()
    app = utworz_api()
    t = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)
    assert t.get(A).json() == {"wlaczone": False, "nazwa": "", "przyjmuje": None, "zleca": None}
    assert t.get(f"{A}/pasek").json() == {"wlaczone": False, "zadania": []}
    assert t.post(f"{A}/kod").status_code == 404
    assert t.post(f"{A}/polacz", json={"kod": "OK2-x"}).status_code == 404


def test_strona_w_internecie_niczego_nie_dostanie(okno):
    strona = {**H, "Origin": "https://openkamil.com"}
    for metoda, sciezka in (
        ("GET", A),
        ("GET", f"{A}/pasek"),
        ("POST", f"{A}/kod"),
        ("POST", f"{A}/zadania/zatrzymaj"),
    ):
        assert okno.request(metoda, sciezka, headers=strona, json={}).status_code == 403


def test_laczenie_i_odlaczenie_w_domu(okno, para):
    urz = sparuj(okno)
    s = okno.get(A).json()
    assert (s["wlaczone"], s["nazwa"]) == (True, "MacBook")
    assert [k["nazwa"] for k in s["przyjmuje"]["komputery"]] == ["MacBook"]
    assert [k["nazwa"] for k in s["zleca"]["komputery"]] == ["Mac w domu"]
    assert okno.post(f"{A}/przyjmuje/{urz}/potwierdz").status_code == 204
    assert okno.delete(f"{A}/przyjmuje/{urz}").status_code == 204
    assert okno.delete(f"{A}/przyjmuje/{urz}").status_code == 404
    assert not okno.get(A).json()["przyjmuje"]["komputery"]


def test_odlaczenie_na_laptopie(okno):
    urz = sparuj(okno)
    assert okno.delete(f"{A}/zleca/{urz}").status_code == 204
    assert not okno.get(A).json()["zleca"]["komputery"]


def test_cudze_cyfry_nie_lacza(okno):
    kod = okno.post(f"{A}/kod").json()["kod"]
    okno.post(f"{A}/polacz", json={"kod": kod})
    czekaj_na(lambda: okno.get(A).json()["przyjmuje"]["parowanie"]["cyfry"])
    prawdziwe = okno.get(A).json()["przyjmuje"]["parowanie"]["cyfry"]
    inne = "000000" if prawdziwe != "000000" else "111111"
    assert okno.post(f"{A}/cyfry", json={"cyfry": inne, "tak": True}).status_code == 409
    assert okno.post(f"{A}/cyfry", json={"tak": False}).status_code == 204  # „To nie ja” działa zawsze
    assert okno.get(A).json()["przyjmuje"]["parowanie"]["stan"] == "brak"


def test_zly_kod_mowi_co_zrobic(okno):
    r = okno.post(f"{A}/polacz", json={"kod": "hej"})
    assert r.status_code == 409 and "OK2-" in r.json()["detail"]


def test_pasek_bez_tresci_prosby_i_zatrzymaj(okno, para):
    urz = sparuj(okno)
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(urz, "Popraw tajną umowę", ["popraw umowę"])
    czekaj_na(lambda: any(z["stan"] == "trwa" for z in okno.get(f"{A}/pasek").json()["zadania"]))
    r = okno.get(f"{A}/pasek")
    assert [z["laptop"] for z in r.json()["zadania"]] == ["MacBook"] and "umow" not in r.text
    # Prośbę widać dopiero po kliknięciu, osobnym zapytaniem.
    assert "umow" not in str(okno.get(A).json()["przyjmuje"])
    assert okno.get(f"{A}/zadania/{numer}").json()["slowa"] == ["popraw umowę"]
    assert okno.post(f"{A}/zadania/zatrzymaj", json={}).status_code == 204
    para.praca.trzymaj.set()
    czekaj_na(lambda: not okno.get(f"{A}/pasek").json()["zadania"])
    czekaj_na(lambda: okno.get(A).json()["zleca"]["zadania"][0]["stan"] == "zatrzymane")


def test_zatrzymanie_z_laptopa(okno, para):
    urz = sparuj(okno)
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(urz, "Popraw umowę", ["popraw"])
    czekaj_na(lambda: any(z["stan"] == "trwa" for z in okno.get(f"{A}/pasek").json()["zadania"]))
    assert okno.post(f"{A}/zlecone/{numer}/zatrzymaj").status_code == 204
    para.praca.trzymaj.set()
    czekaj_na(lambda: not okno.get(f"{A}/pasek").json()["zadania"])
    assert okno.post(f"{A}/zlecone/{'0' * 16}/zatrzymaj").status_code == 404


def test_pytaj_przy_kazdym_zadaniu(okno, para):
    urz = sparuj(okno)
    assert okno.put(f"{A}/pytaj", json={"tak": True}).status_code == 204
    assert okno.get(A).json()["przyjmuje"]["pytaj_zawsze"] is True
    numer = para.laptop.zlec(urz, "Popraw umowę", ["popraw"])
    czekaj_na(lambda: any(z["stan"] == "pytanie" for z in okno.get(A).json()["przyjmuje"]["zadania"]))
    assert not para.praca.zlecone
    assert okno.post(f"{A}/zadania/{numer}/zacznij").status_code == 204
    czekaj_na(lambda: okno.get(A).json()["zleca"]["zadania"][0]["stan"] == "gotowe")
    assert okno.post(f"{A}/zadania/{numer}/zacznij").status_code == 409
