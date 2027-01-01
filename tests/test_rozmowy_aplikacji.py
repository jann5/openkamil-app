"""Rozmowy z listy w aplikacji przeżywają zamknięcie okna, restart i aktualizację: zapis w bazie Kamila."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from openkamil import config, rozmowy_aplikacji
from openkamil.__main__ import migruj

H = {"X-OpenKamil": "1"}


@pytest.fixture
def api():
    from openkamil.app import utworz_api

    config.ustawienia.cache_clear()
    migruj()
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers=H)


def _watek(id_: str, *teksty: str) -> dict:
    return {
        "id": id_,
        "tytul": teksty[0] if teksty else "Nowe zlecenie",
        "status": "gotowe",
        "msgs": [{"id": i, "kto": "ty" if i % 2 else "kamil", "tekst": t} for i, t in enumerate(teksty, 1)],
    }


def test_rozmowy_wracaja_po_ponownym_uruchomieniu_najnowsze_na_gorze(api):
    assert api.get("/ai/rozmowy").json() == []
    stara = _watek("z1", "Zestaw faktury z grudnia", "Gotowe: 12 faktur.")
    assert api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": stara}]}).json()["zapisane"] == 1
    nowa = _watek("z2", "Policz urlopy zespołu")
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z2", "dane": nowa}]})
    # Kamil odpowiada w starszym wątku: treść się zmienia, miejsce na liście nie.
    stara["msgs"].append({"id": 3, "kto": "ty", "tekst": "Dzięki, wyślij je do Oli."})
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": stara}]})

    # Nowe okno (restart, aktualizacja): ten sam stan z bazy, polskie znaki bez zmian.
    ponownie = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1), headers=H)
    odczyt = ponownie.get("/ai/rozmowy").json()
    assert [r["id"] for r in odczyt] == ["z2", "z1"]
    assert odczyt[1]["dane"] == stara and odczyt[1]["dane"]["msgs"][2]["tekst"] == "Dzięki, wyślij je do Oli."


def test_usuniety_watek_nie_wraca(api):
    api.post(
        "/ai/rozmowy",
        json={"rozmowy": [{"id": "z1", "dane": _watek("z1", "a")}, {"id": "z2", "dane": _watek("z2", "b")}]},
    )
    assert api.delete("/ai/rozmowy/z1").json() == {"ok": True}
    assert api.delete("/ai/rozmowy/z1").json() == {"ok": False}
    assert [r["id"] for r in api.get("/ai/rozmowy").json()] == ["z2"]


def test_za_dlugi_watek_nie_blokuje_zapisu_pozostalych(api, monkeypatch):
    monkeypatch.setattr(rozmowy_aplikacji, "MAKS_ROZMOWA", 200)
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": _watek("z1", "krótko")}]})
    dlugi = _watek("z1", "krótko", "x" * 500)
    w = api.post(
        "/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": dlugi}, {"id": "z2", "dane": _watek("z2", "b")}]}
    )
    assert w.json()["zapisane"] == 1 and w.json()["pominiete"] == ["z1"]
    assert "nowym zleceniu" in w.json()["komunikat"]
    odczyt = {r["id"]: r["dane"] for r in api.get("/ai/rozmowy").json()}
    assert odczyt["z1"] == _watek("z1", "krótko") and "z2" in odczyt  # zostaje wcześniejsza wersja


def test_limit_liczby_rozmow_mowi_co_zrobic(api, monkeypatch):
    monkeypatch.setattr(rozmowy_aplikacji, "MAKS_ROZMOW", 1)
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z1", "dane": _watek("z1", "a")}]})
    w = api.post(
        "/ai/rozmowy",
        json={"rozmowy": [{"id": "z1", "dane": _watek("z1", "a", "b")}, {"id": "z2", "dane": _watek("z2", "c")}]},
    ).json()
    assert (w["zapisane"], w["pominiete"]) == (1, ["z2"]) and "Usuń starsze rozmowy" in w["komunikat"]


def test_rozmowy_tylko_z_tego_komputera_i_z_okna_aplikacji(api):
    cialo = {"rozmowy": [{"id": "z1", "dane": _watek("z1", "tajne")}]}
    assert api.post("/ai/rozmowy", json=cialo, headers={"Origin": "https://zla.example"}).status_code == 403
    bez_naglowka = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert bez_naglowka.post("/ai/rozmowy", json=cialo).status_code == 403
    z_sieci = TestClient(api.app, base_url="http://localhost", client=("10.0.0.5", 1), headers=H)
    assert z_sieci.get("/ai/rozmowy").status_code == 403
    assert api.get("/ai/rozmowy", headers={"Origin": "https://zla.example"}).status_code == 403
    assert api.get("/ai/rozmowy").json() == []


# ---------- te same rozmowy w oknie i na telefonie ----------


def _zapisz(api, id_: str, dane: dict, **kw) -> dict:
    return api.post("/ai/rozmowy", json={"rozmowy": [{"id": id_, "dane": dane, **kw}]}).json()


def _spis(api, **kw) -> dict:
    return api.get("/ai/rozmowy/spis", params=kw).json()


def test_spis_mowi_co_sie_zmienilo_a_bez_zmian_nic_nie_wysyla(api):
    pusty = _spis(api)
    assert pusty["rozmowy"] == [] and _spis(api, stan=pusty["stan"])["bez_zmian"] is True
    _zapisz(api, "z1", _watek("z1", "a"))
    v = _zapisz(api, "z2", _watek("z2", "b"))["wersje"]["z2"]
    spis = _spis(api, stan=pusty["stan"])
    assert [r["id"] for r in spis["rozmowy"]] == ["z2", "z1"] and spis["rozmowy"][0]["wersja"] == v
    znowu = _spis(api, stan=spis["stan"])
    assert (znowu["stan"], znowu["bez_zmian"], znowu["razem"], znowu["rozmowy"]) == (spis["stan"], True, 2, [])
    assert znowu["epoka"] == spis["epoka"] and not znowu["inna_epoka"] and znowu["wyczyszczono"] is None
    # Telefon bierze tylko najnowsze, ale wie, ile jest wszystkich.
    assert [r["id"] for r in _spis(api, ile=1)["rozmowy"]] == ["z2"] and _spis(api, ile=1)["razem"] == 2
    api.delete("/ai/rozmowy/z1")
    assert [r["id"] for r in _spis(api, stan=spis["stan"])["rozmowy"]] == ["z2"]


def test_rozmowa_z_data_z_przyszlosci_nie_zaslania_zmian_w_pozostalych(api, monkeypatch):
    """Zły zegar Maca zapisał jedną rozmowę za rok; po poprawieniu zegara pozostałe dalej odświeżają się od razu."""
    _zapisz(api, "z1", _watek("z1", "a"))
    monkeypatch.setattr(rozmowy_aplikacji, "_ostatnia", datetime.now(UTC) + timedelta(days=365))
    _zapisz(api, "z2", _watek("z2", "b"))
    monkeypatch.setattr(rozmowy_aplikacji, "_ostatnia", datetime.fromtimestamp(0, UTC))  # Kamil wstał od nowa
    przed = _spis(api)
    _zapisz(api, "z1", _watek("z1", "a", "odpowiedź"))
    po = _spis(api, stan=przed["stan"])
    assert not po["bez_zmian"] and po["rozmowy"] != przed["rozmowy"]


def test_zapis_starszej_wersji_nie_nadpisuje_zmian_z_drugiego_urzadzenia(api):
    v1 = _zapisz(api, "z1", _watek("z1", "a"), wersja=None)["wersje"]["z1"]
    v2 = _zapisz(api, "z1", _watek("z1", "a", "odpowiedź"), wersja=v1)["wersje"]["z1"]
    assert int(v2) > int(v1)
    for wersja in (v1, None):
        w = _zapisz(api, "z1", _watek("z1", "a", "inna"), wersja=wersja)
        assert w["nowsze"] == ["z1"] and w["zapisane"] == 0 and w["wersje"] == {}
    (r,) = api.get("/ai/rozmowy/tresc", params={"id": ["z1", "nie-ma"]}).json()["rozmowy"]
    assert r["wersja"] == v2 and r["dane"]["msgs"][1]["tekst"] == "odpowiedź"


def test_sama_zmiana_tytulu_i_przypiecia_nie_rusza_wiadomosci(api):
    v = _zapisz(api, "z1", {**_watek("z1", "a", "b"), "projekt": "p1"})["wersje"]["z1"]
    _zapisz(api, "z1", {"tytul": "Faktury", "przypiete": True, "projekt": None}, wersja=v)
    dane = api.get("/ai/rozmowy").json()[0]["dane"]
    assert dane["tytul"] == "Faktury" and dane["przypiete"] is True and "projekt" not in dane
    assert [m["tekst"] for m in dane["msgs"]] == ["a", "b"]
    # Zmiana wątku, który usunięto gdzie indziej, nie tworzy go na nowo bez wiadomości.
    assert _zapisz(api, "z9", {"tytul": "x"}, wersja=v)["nowsze"] == ["z9"] and len(api.get("/ai/rozmowy").json()) == 1


def test_duze_rozmowy_wracaja_w_kilku_odpowiedziach(api, monkeypatch):
    for i in range(3):
        _zapisz(api, f"z{i}", _watek(f"z{i}", "x" * 400))
    monkeypatch.setattr(rozmowy_aplikacji, "MAKS_TRESCI", 1000)
    t = api.get("/ai/rozmowy/tresc", params={"id": ["z0", "z1", "z2"]}).json()
    assert [r["id"] for r in t["rozmowy"]] == ["z0"] or len(t["rozmowy"]) + len(t["dalej"]) == 3
    assert t["dalej"]


def test_rozmowa_z_telefonu_bez_polaczenia_staje_na_liscie_wedlug_czasu_powstania(api):
    _zapisz(api, "nowa", _watek("nowa", "dziś"))
    _zapisz(api, "stara", {**_watek("stara", "tydzień temu"), "powstalo": 1_700_000_000_000})
    assert [r["id"] for r in api.get("/ai/rozmowy").json()] == ["nowa", "stara"]


def test_wynik_zlecenia_z_okna_zapisuje_sie_w_rozmowie_takze_gdy_okno_zamknieto(api, monkeypatch):
    from types import SimpleNamespace

    from openkamil import wykonawca
    from openkamil.czynnosci import Czynnosc

    w_trakcie = {}

    def wykonaj_tekst(*a, **kw):
        assert kw["sterowanie"].poprzednia == "Policzyć?"
        kw["postep"]("Liczę")
        kw["sterowanie"].czynnosc(Czynnosc("Czytam arkusz", "Reading a spreadsheet", "koszty.xlsx"))
        w_trakcie.update(_spis(api)["rozmowy"][0], teraz=api.get("/ai/zlecenie/z1/postep").json()["teraz"])
        pola = {"szkice": (), "pliki": (), "pamiec": (), "prosby": (), "polacz_ponownie": None, "przerwanie": None}
        pola |= {"model": None, "projekty": ()}
        return SimpleNamespace(tekst="Suma: 12 zł", dostawca="claude", ok=True, **pola)

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    watek = {**_watek("z1", "Policz"), "status": "w-toku"}
    watek["msgs"].append({"id": 7, "kto": "pracuje", "tekst": "Czytam…"})
    v = _zapisz(api, "z1", watek)["wersje"]["z1"]
    historia = [{"kto": "ty", "tekst": "Mam arkusz"}, {"kto": "kamil", "tekst": "Policzyć?"}]
    o = api.post("/ai/zlecenie", json={"tekst": "Policz", "zlecenie": "z1", "odpowiedz": 7, "historia": historia})
    assert o.status_code == 200 and w_trakcie["pracuje"] is True
    dane = api.get("/ai/rozmowy").json()[0]["dane"]
    assert dane["status"] == "gotowe" and dane["msgs"][-1]["tekst"] == "Suma: 12 zł" and dane["msgs"][-1]["id"] == 7
    assert dane["msgs"][-1]["przebieg"]["kroki"] == ["Liczę"]
    arkusz = {"pl": "Czytam arkusz", "en": "Reading a spreadsheet", "szczegol": "koszty.xlsx"}
    assert w_trakcie["teraz"] == arkusz and dane["msgs"][-1]["przebieg"]["czynnosci"] == [arkusz]
    (wpis,) = _spis(api)["rozmowy"]
    assert wpis["pracuje"] is False and int(wpis["wersja"]) > int(v)


def test_wynik_nie_nadpisuje_wiadomosci_ktora_juz_nie_pracuje(api):
    from openkamil.ai.api import WynikZlecenia

    _zapisz(api, "z1", _watek("z1", "a", "b"))
    w = WynikZlecenia(tekst="spóźniony", dostawca="claude", ok=True)
    assert rozmowy_aplikacji.wpisz_wynik("z1", 2, w, "a") is False
    assert rozmowy_aplikacji.wpisz_wynik("nie-ma", 2, w, "a") is False
    assert api.get("/ai/rozmowy").json()[0]["dane"]["msgs"][1]["tekst"] == "b"


def test_zlecenie_z_telefonu_dochodzi_do_rozmowy_z_komputera_i_nie_dubluje_wiadomosci(api):
    _zapisz(api, "z1", _watek("z1", "a", "b"))
    nowe = [{"id": 2, "kto": "kamil", "tekst": "stare"}, {"id": 8, "kto": "ty", "tekst": "c"}]
    nowe.append({"id": 9, "kto": "pracuje", "tekst": "…"})
    rozmowy_aplikacji.dopisz_zlecenie("z1", {"tytul": "inny", "msgs": nowe})
    dane = api.get("/ai/rozmowy").json()[0]["dane"]
    assert [m["id"] for m in dane["msgs"]] == [1, 2, 8, 9] and dane["msgs"][1]["tekst"] == "b"
    assert dane["tytul"] == "a" and dane["status"] == "w-toku"


def test_wycisz_zapisuje_sie_w_rozmowie(api):
    from openkamil import rozmowy_aplikacji

    _zapisz(api, "z1", {**_watek("z1", "Cześć"), "wyciszone": True})
    _zapisz(api, "z2", _watek("z2", "Cześć"))
    assert [rozmowy_aplikacji.wyciszona(x) for x in ("z1", "z2", "nie-ma", "")] == [True, False, False, False]


def test_pokaz_w_trakcie_pracy_kladzie_plik_w_rozmowie_nad_pracuje(api):
    from openkamil import narzedzia
    from openkamil.ai import api as ai

    dane = _watek("zpokaz", "Zrób zestawienie", "Zaczynam.", "pokaż")
    dane["msgs"].append({"id": 9, "kto": "pracuje", "tekst": ""})
    api.post("/ai/rozmowy", json={"rozmowy": [{"id": "zpokaz", "dane": dane}]})
    praca = ai.zacznij_prace("zpokaz")
    try:
        p = narzedzia.Praca(narzedzia.Gdzie("wlasciciel", "aplikacja:zpokaz"), bramka=praca.sterowanie)
        plik = p.katalog_wynikow() / "szkic.csv"
        plik.write_text("a;b\n", encoding="utf-8")
        narzedzia._postep(p, {"tekst": "Mam 2 z 6, reszta w drodze.", "odpowiedz": True, "pliki": ["szkic.csv"]})
        msgs = api.get("/ai/rozmowy").json()[0]["dane"]["msgs"]
        assert [m["kto"] for m in msgs][-2:] == ["kamil", "pracuje"]
        assert msgs[-2]["tekst"] == "Mam 2 z 6, reszta w drodze."
        assert [f["nazwa"] for f in msgs[-2]["pliki"]] == ["szkic.csv"]

        # Plik, którego okno nie otworzy: zdanie dochodzi, a Kamil dowiaduje się prawdy.
        assert praca.sterowanie.odpisz_pod("Tyle mam.", (plik.parent / "nie-ma.csv",)) is not None
    finally:
        ai.koniec_pracy("zpokaz", praca)
