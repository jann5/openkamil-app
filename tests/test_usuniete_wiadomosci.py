"""„Usuń” przy wiadomości: treść i załączniki nie idą do następnego zlecenia. „Rozgałęź stąd”: tylko to, co wyżej."""

import pytest
from fastapi.testclient import TestClient

from openkamil import config, pliki_usuniete, pliki_zlecen, slad_pracy, telefon, wykonawca
from openkamil.__main__ import migruj

HASLO = "Hasło do panelu: zmyslone-123"


@pytest.fixture
def api():
    from openkamil.app import utworz_api

    config.ustawienia.cache_clear()
    migruj()
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


@pytest.fixture
def dostal(monkeypatch):
    """Co naprawdę dostaje Kamil: historia, własne słowa i pliki."""
    co: dict = {}

    def wykonaj_tekst(tekst, historia, *a, **kw):
        k = kw.get("zalaczniki")
        co.update(
            historia=str(historia), slowa=str(kw.get("slowa")), pliki=sorted(p.name for p in k.iterdir()) if k else []
        )
        return wykonawca.Wynik("Gotowe", "claude")

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    return co


def _plik(zid: str, nazwa: str) -> dict:
    return {"nazwa": nazwa, "klucz": pliki_zlecen.klucz(pliki_zlecen.zapisz(zid, nazwa, nazwa.encode()))}


def _rozmowa(zid: str) -> dict:
    return {
        "id": zid,
        "tytul": "Panel",
        "status": "gotowe",
        "msgs": [
            {"id": 1, "kto": "ty", "tekst": HASLO, "pliki": [_plik(zid, "hasla.txt"), _plik(zid, "wspolny.txt")]},
            {"id": 2, "kto": "kamil", "tekst": "Mam."},
            {
                "id": 3,
                "kto": "ty",
                "tekst": "Policz faktury",
                "pliki": [_plik(zid, "wspolny.txt"), _plik(zid, "f.csv")],
            },
            {"id": 4, "kto": "kamil", "tekst": "Jest 12."},
        ],
    }


def _bez(dane: dict, *ids: int) -> dict:
    return {**dane, "msgs": [m for m in dane["msgs"] if m["id"] not in ids], "usuniete": list(ids)}


def _zapisz(api, dane: dict) -> None:
    w = api.post("/ai/rozmowy", json={"rozmowy": [{"id": dane["id"], "dane": dane}]}).json()
    assert w["zapisane"] == 1


def _historia(dane: dict) -> list[dict]:
    return [{k: m[k] for k in ("id", "kto", "tekst")} for m in dane["msgs"]]


def _zlec(api, dane: dict) -> None:
    r = api.post("/ai/zlecenie", json={"tekst": "Dalej", "zlecenie": dane["id"], "historia": _historia(dane)})
    assert r.status_code == 200


def test_skasowana_wiadomosc_i_jej_plik_nie_ida_do_ai_a_cofnij_je_przywraca(api, dostal):
    cala = _rozmowa("z1")
    _zapisz(api, cala)
    _zlec(api, cala)
    assert "zmyslone" in dostal["historia"] and "hasla.txt" in dostal["pliki"]

    _zapisz(api, _bez(cala, 1))
    assert "zmyslone" not in str(api.get("/ai/rozmowy").json())
    # Nawet gdy ktoś przyśle starą historię, w której ta wiadomość jeszcze jest.
    _zlec(api, cala)
    assert "zmyslone" not in dostal["historia"] + dostal["slowa"] and "Policz faktury" in dostal["historia"]
    assert dostal["pliki"] == ["f.csv", "wspolny.txt"]  # wspólny należy też do wiadomości, która została
    assert [p["nazwa"] for p in pliki_usuniete.lista()] == ["hasla.txt"]

    _zapisz(api, cala)  # „Cofnij”
    _zlec(api, cala)
    assert "zmyslone" in dostal["historia"] and dostal["pliki"] == ["f.csv", "hasla.txt", "wspolny.txt"]
    assert pliki_usuniete.lista() == []


def test_zlecenie_z_telefonu_ze_stara_historia_nie_niesie_skasowanej_tresci(api, dostal):
    cala = _rozmowa("z2")
    _zapisz(api, cala)
    _zapisz(api, _bez(cala, 1))
    t = telefon.telefony()
    praca = t._przyjmij("u1", "z2.9", "Dalej", {"zlecenie": "z2"})
    t._wyslij = lambda *a, **kw: None
    t._powiadom = lambda *a, **kw: None
    t._zlecenie("u1", "z2.9", "Dalej", _historia(cala), None, "z2", praca)
    assert "zmyslone" not in dostal["historia"] + dostal["slowa"] and "Policz faktury" in dostal["historia"]
    assert "hasla.txt" not in dostal["pliki"]


@pytest.mark.parametrize("skasowana,zostaje", [(3, False), (4, False), (1, True)])
def test_slad_zatrzymanej_pracy_znika_razem_z_jej_prosba(api, tmp_path, skasowana, zostaje):
    cala = _rozmowa("z3")
    cala["msgs"][3]["przebieg"] = {"zatrzymane": True}
    _zapisz(api, cala)
    kl = "aplikacja|z3"
    slad_pracy.zapisz(kl, tmp_path)
    slad_pracy.zapisano(kl, "tabela_zapisz", "odcisk", HASLO)
    slad_pracy.zatrzymana(kl, oddane=False)
    assert slad_pracy.zatrzymane(kl) is not None
    _zapisz(api, _bez(cala, skasowana))
    assert (slad_pracy.zatrzymane(kl) is not None) is zostaje


def test_rozgaleziona_rozmowa_ma_pliki_sprzed_miejsca_a_dalszych_nie(api, dostal):
    cala = _rozmowa("z4")
    _zapisz(api, cala)
    galaz = {**cala, "id": "z5", "msgs": [{**m, "id": m["id"] + 100} for m in cala["msgs"][:2]]}
    _zapisz(api, galaz)
    _zlec(api, galaz)
    assert "zmyslone" in dostal["historia"] and "Policz faktury" not in dostal["historia"]
    assert dostal["pliki"] == ["hasla.txt", "wspolny.txt"]
    # Usunięcie w gałęzi nie rusza pliku w pierwszej rozmowie.
    _zapisz(api, _bez(galaz, 101))
    _zlec(api, galaz)
    assert "zmyslone" not in dostal["historia"] and dostal["pliki"] == []
    assert (pliki_zlecen.katalog_wejscia("z4") / "hasla.txt").is_file()
