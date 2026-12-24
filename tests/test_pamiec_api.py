"""P5: API ekranów „Pamięć” i „Firma” (człowiek w aplikacji): fakty, procedury, dane firmy i cennik. Dane fikcyjne."""

import base64
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, pamiec, pamiec_api, pamiec_firma, uczenie, umiejetnosci_api
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

DANE = Path(__file__).parent / "demo"
H = {"X-OpenKamil": "1"}
JA_W_SLACKU = Gdzie("slack:T1:UJA", "slack:T1", autor="Ja")
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
NIP = "123-456-32-18"
KONTO = "PL61 1090 1014 0000 0712 1981 2874"


class Zespol:
    def __init__(self, osoby):
        self._osoby = osoby

    def osoby(self):
        return self._osoby


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    # Właściciel tego Kamila pisał do niego w Slacku jako UJA (zespół T1).
    wl = [{"id": "UJA", "kanal": "slack", "zespol": "T1", "rola": "wlasciciel"}]
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: Zespol(wl))


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(pamiec_api.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)


def _fakt(api, tekst):
    return next(f for f in api.get("/ai/pamiec").json()["fakty"] if f["tekst"] == tekst)


def test_fakt_dodaj_popraw_zapomnij_cofnij(api):
    r = api.post("/ai/pamiec/fakty", json={"tekst": "Raporty wysyłam w piątki.", "zakres": "osoba"})
    assert r.status_code == 200, r.text
    id_ = r.json()["id"]
    assert _fakt(api, "Raporty wysyłam w piątki.")["zakres"] == "osoba"

    assert api.post(f"/ai/pamiec/fakty/{id_}", json={"tekst": "Raporty wysyłam w czwartki."}).status_code == 200
    h = api.get(f"/ai/pamiec/fakty/{id_}/historia").json()
    assert h["tekst"] == "Raporty wysyłam w czwartki."
    assert h["wersje"][0]["tekst"] == "Raporty wysyłam w piątki."
    assert h["zrodla"][0]["kanal"] == "aplikacja"

    assert api.post(f"/ai/pamiec/fakty/{id_}/zapomnij").status_code == 200
    assert all(f["id"] != id_ for f in api.get("/ai/pamiec").json()["fakty"])
    wszystkie = api.get("/ai/pamiec", params={"zapomniane": True}).json()["fakty"]
    assert next(f for f in wszystkie if f["id"] == id_)["stan"] == "zapomniany"

    assert api.post(f"/ai/pamiec/fakty/{id_}/cofnij").status_code == 200
    assert _fakt(api, "Raporty wysyłam w czwartki.")["stan"] == "aktualny"


def test_przeniesienie_do_zespolu_i_cofniecie(api):
    id_ = api.post("/ai/pamiec/fakty", json={"tekst": "Faktury z terminem 14 dni.", "zakres": "osoba"}).json()["id"]
    r = api.post(f"/ai/pamiec/fakty/{id_}/zakres", json={"zakres": "zespol"})
    assert r.status_code == 200 and "zespół" in r.json()["opis"]
    assert _fakt(api, "Faktury z terminem 14 dni.")["zakres"] == "zespol"
    # Ola z zespołu w Slacku widzi teraz ten fakt.
    assert any(f.id == id_ for f in pamiec.fakty(OLA))

    api.post(f"/ai/pamiec/fakty/{id_}/cofnij")
    assert _fakt(api, "Faktury z terminem 14 dni.")["zakres"] == "osoba"
    assert all(f.id != id_ for f in pamiec.fakty(OLA))


def test_prywatny_fakt_ze_slacka_widac_i_da_sie_zmienic(api):
    f = pamiec.zapisz_fakt(JA_W_SLACKU, "Do Hurtowni Demo piszę na Pan/Pani.", "osoba")
    assert _fakt(api, "Do Hurtowni Demo piszę na Pan/Pani.")["zakres"] == "osoba"
    assert api.post(f"/ai/pamiec/fakty/{f.id}", json={"tekst": "Do Hurtowni Demo piszę na Ty."}).status_code == 200
    assert [x.tekst for x in pamiec.fakty(JA_W_SLACKU) if x.id == f.id] == ["Do Hurtowni Demo piszę na Ty."]
    # Przeniesiony do zespołu zostaje w zespole Slacka, w którym powstał.
    api.post(f"/ai/pamiec/fakty/{f.id}/zakres", json={"zakres": "zespol"})
    assert any(x.id == f.id for x in pamiec.fakty(OLA))


def test_cudzy_prywatny_fakt_niewidoczny(api):
    f = pamiec.zapisz_fakt(OLA, "Ola woli spotkania rano.", "osoba")
    assert all(x["id"] != f.id for x in api.get("/ai/pamiec").json()["fakty"])
    assert api.post(f"/ai/pamiec/fakty/{f.id}/zapomnij").status_code == 404
    assert api.delete(f"/ai/pamiec/fakty/{f.id}").status_code == 404


def test_ustalenie_zrobione_i_lekcja_na_liscie(api):
    u = api.post("/ai/pamiec/fakty", json={"tekst": "Marek wyśle umowę Acme.", "rodzaj": "ustalenie"}).json()
    assert api.post(f"/ai/pamiec/fakty/{u['id']}/zrobione", json={"zrobione": True}).status_code == 200
    assert _fakt(api, "Marek wyśle umowę Acme.")["zrobione"] is True
    uczenie.zapisz_lekcje(Gdzie(), "podpisuj „Ola”, bez nazwy firmy", kiedy="maile do klientów")
    lekcje = [f for f in api.get("/ai/pamiec").json()["fakty"] if f["rodzaj"] == "lekcja"]
    assert len(lekcje) == 1 and "Ola" in lekcje[0]["tekst"]


def test_usun_na_zawsze(api):
    id_ = api.post("/ai/pamiec/fakty", json={"tekst": "Stary numer biura 22 000 00 00."}).json()["id"]
    assert api.delete(f"/ai/pamiec/fakty/{id_}").status_code == 204
    assert api.get(f"/ai/pamiec/fakty/{id_}/historia").status_code == 404


def test_sekret_nie_trafia_do_pamieci(api):
    r = api.post("/ai/pamiec/fakty", json={"tekst": "Hasło: tajne123"})
    assert r.status_code == 400 and "hasło" in r.json()["detail"]


def test_procedury_wersje_i_przywracanie(api):
    nowa = {"nazwa": "raport tygodniowy", "opis": "w piątek", "tresc": "1. Zbierz liczby.\n2. Wyślij do Marka."}
    assert api.post("/ai/pamiec/procedury", json=nowa).status_code == 200
    assert (
        api.post("/ai/pamiec/procedury", json={**nowa, "tresc": "1. Zbierz liczby.\n2. Wyślij do Ani."}).status_code
        == 200
    )
    stan = api.get("/ai/pamiec").json()["procedury"]
    assert [(p["nazwa"], p["wersja"]) for p in stan] == [("raport tygodniowy", 2)]
    h = api.get("/ai/pamiec/procedury/historia", params={"nazwa": "raport tygodniowy"}).json()
    assert h[0]["obecna"] and h[1]["wersja"] == 1 and "Marka" in h[1]["tresc"]
    assert (
        api.post("/ai/pamiec/procedury/przywroc", json={"nazwa": "raport tygodniowy", "wersja": 1}).status_code == 200
    )
    assert "Marka" in api.get("/ai/pamiec").json()["procedury"][0]["tresc"]


def test_historia_dokladnie_tej_umiejetnosci_przy_tej_samej_nazwie(api):
    for zakres, tresc in (
        ("osoba", "Moja: 1."),
        ("osoba", "Moja: 2."),
        ("zespol", "Nasza: 1."),
        ("zespol", "Nasza: 2."),
    ):
        r = api.post(
            "/ai/pamiec/procedury",
            json={"nazwa": "oferta", "opis": "gdy klient pyta o cenę", "tresc": tresc, "zakres": zakres},
        )
        assert r.status_code == 200, r.text
    ids = {u.zakres: u.id for u in umiejetnosci_api.lista().umiejetnosci}
    assert len(set(ids.values())) == 2
    for zakres, czyja in (("osoba", "Moja"), ("zespol", "Nasza")):
        h = api.get("/ai/pamiec/procedury/historia", params={"nazwa": "oferta", "id": ids[zakres]}).json()
        assert len(h) == 2 and h[1]["tresc"] == f"{czyja}: 1."
    r = api.post("/ai/pamiec/procedury/przywroc", json={"nazwa": "oferta", "wersja": 1, "id": ids["zespol"]})
    assert r.status_code == 200, r.text
    tresci = {u.id: u.tresc for u in umiejetnosci_api.lista().umiejetnosci}
    assert tresci == {ids["osoba"]: "Moja: 2.", ids["zespol"]: "Nasza: 1."}


def test_procedura_zespolu_ze_slacka_zmienia_sie_w_swoim_zespole(api):
    pamiec.zapisz_procedure(OLA, "oferta", "Cena z cennika.", opis="oferty")
    r = api.post(
        "/ai/pamiec/procedury", json={"nazwa": "oferta", "tresc": "Cena z cennika, rabat 5%.", "zakres": "zespol"}
    )
    assert r.status_code == 200, r.text
    widzi_ola = {p.nazwa: p for p in pamiec.procedury(OLA)}
    assert widzi_ola["oferta"].tresc == "Cena z cennika, rabat 5%." and widzi_ola["oferta"].klucz == "slack:T1"
    assert len(api.get("/ai/pamiec").json()["procedury"]) == 1


# --- firma ------------------------------------------------------------------------------------------------------------
def test_firma_konto_i_nip_z_aplikacji(api):
    r = api.post("/ai/firma", json={"zmiany": {"nazwa": "Studio Przykład", "nip": NIP, "konto": KONTO}})
    assert r.status_code == 200, r.text
    dane = {d["klucz"]: d for d in r.json()["dane"]}
    assert dane["konto"]["wartosc"] == KONTO and dane["konto"]["chroniona"] and dane["konto"]["uwagi"] == []
    # Zmiana konta w aplikacji działa, choć z czatu jest zablokowana.
    r = api.post("/ai/firma", json={"zmiany": {"nip": "123-456-32-19"}})
    assert {d["klucz"]: d for d in r.json()["dane"]}["nip"]["uwagi"]  # literówka: uwaga, ale zapisane
    r = api.post("/ai/firma/cofnij", json={"klucz": "nip"})
    assert {d["klucz"]: d for d in r.json()["dane"]}["nip"]["wartosc"] == NIP
    h = api.get("/ai/firma/historia", params={"klucz": "nip"}).json()
    assert [x["nowa"] for x in h][:3] == [NIP, "123-456-32-19", NIP]
    assert h[1]["autor"] == pamiec_api.AUTOR


def test_firma_zmiana_w_aplikacji_dziala_tez_w_slacku_i_cofa_sie_razem(api):
    pamiec_firma.ustaw(OLA, {"podpis": "Ola, Studio"}, autor="Ola", z_czatu=True)
    stan = api.get("/ai/firma").json()
    podpis = {d["klucz"]: d for d in stan["dane"]}["podpis"]
    assert podpis["wartosc"] == "Ola, Studio"

    api.post("/ai/firma", json={"zmiany": {"podpis": "Zespół Studio Przykład"}})
    assert pamiec_firma.profil(OLA)["podpis"] == "Zespół Studio Przykład"
    assert {d["klucz"]: d for d in api.get("/ai/firma").json()["dane"]}["podpis"]["w_zespolach"] == []

    api.post("/ai/firma/cofnij", json={"klucz": "podpis"})
    assert pamiec_firma.profil(OLA)["podpis"] == "Ola, Studio"


def test_firma_ta_sama_wartosc_zdejmuje_inna_w_zespole_i_da_sie_cofnac(api):
    api.post("/ai/firma", json={"zmiany": {"styl": "krótko"}})
    pamiec_firma.ustaw(OLA, {"styl": "długo"}, z_czatu=True)
    inne = {d["klucz"]: d for d in api.get("/ai/firma").json()["dane"]}["styl"]["w_zespolach"]
    assert inne == [{"zespol": "slack:T1", "wartosc": "długo"}]
    api.post("/ai/firma", json={"zmiany": {"styl": "krótko"}})
    assert pamiec_firma.profil(OLA)["styl"] == "krótko"
    api.post("/ai/firma/cofnij", json={"klucz": "styl"})
    assert pamiec_firma.profil(OLA)["styl"] == "długo"
    assert pamiec_firma.profil(Gdzie())["styl"] == "krótko"


def test_firma_nieznana_dana(api):
    r = api.post("/ai/firma", json={"zmiany": {"ulubiony_kolor": "zielony"}})
    assert r.status_code == 400 and "Nie znam" in r.json()["detail"]


def _plik(nazwa, tresc: bytes):
    return {"nazwa": nazwa, "dane": base64.b64encode(tresc).decode()}


def test_cennik_import_szukaj_cofnij_przywroc_usun(api):
    r = api.post("/ai/firma/cennik", json=_plik("cennik.csv", (DANE / "2_cennik.csv").read_bytes()))
    assert r.status_code == 200, r.text
    assert r.json()["cennik"]["ile"] >= 5
    pierwszy = r.json()["cennik"]["id"]
    r = api.post("/ai/firma/cennik", json=_plik("nowy.csv", b"nazwa;cena netto\nLogo;3000\n"))
    assert r.json()["cennik"]["ile"] == 1

    stan = api.get("/ai/firma", params={"szukaj": "logo"}).json()
    assert stan["cennik"]["plik"] == "nowy.csv" and stan["cennik"]["pozycje"][0]["cena"] == "3\xa0000,00 zł"
    assert [w["aktualny"] for w in stan["wersje_cennika"]] == [True, False]

    assert api.post("/ai/firma/cennik/cofnij").status_code == 200
    assert api.get("/ai/firma").json()["cennik"]["id"] == pierwszy
    drugi = api.get("/ai/firma").json()["wersje_cennika"][0]["id"]
    assert api.post(f"/ai/firma/cennik/{drugi}/przywroc").status_code == 200
    assert api.get("/ai/firma").json()["cennik"]["plik"] == "nowy.csv"
    assert api.delete(f"/ai/firma/cennik/{drugi}").status_code == 204
    assert api.get("/ai/firma").json()["cennik"]["id"] == pierwszy


def test_cennik_zly_plik(api):
    assert api.post("/ai/firma/cennik", json=_plik("cennik.pdf", b"%PDF")).status_code == 400
    r = api.post("/ai/firma/cennik", json=_plik("cennik.csv", b"tu nie ma tabeli"))
    assert r.status_code == 400 and "nagłówka" in r.json()["detail"]
    assert api.post("/ai/firma/cennik", json={"nazwa": "a.csv", "dane": "@@@"}).status_code == 400


def test_najnowszy_cennik_obowiazuje_tez_w_zespole(api, tmp_path):
    p = tmp_path / "zespol.csv"
    p.write_text("nazwa;cena\nLogo;2000\n", encoding="utf-8")
    pamiec_firma.importuj_cennik(OLA, p)
    api.post("/ai/firma/cennik", json=_plik("aplikacja.csv", b"nazwa;cena\nLogo;3000\n"))
    assert pamiec_firma.cennik(OLA).plik == "aplikacja.csv"
    api.post("/ai/firma/cennik/cofnij")
    assert pamiec_firma.cennik(OLA).plik == "zespol.csv"


# --- dostęp -----------------------------------------------------------------------------------------------------------
def test_tylko_z_okna_aplikacji(api):
    assert api.get("/ai/pamiec", headers={"Origin": "https://przyklad.pl"}).status_code == 403
    assert api.get("/ai/firma", headers={"Origin": "http://127.0.0.1:47615"}).status_code == 200
    z_sieci = TestClient(api.app, base_url="http://localhost", client=("10.0.0.5", 1), headers=H)
    assert z_sieci.get("/ai/pamiec").status_code == 403
    bez_naglowka = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert bez_naglowka.post("/ai/pamiec/fakty", json={"tekst": "x"}).status_code == 403
