"""Poczta i zgody na serwerze jednej osoby: właściciel ustawia je z panelu, a każdy widzi i cofa tylko swoje."""

import imaplib
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, czego_brakuje, jezyk_okna, uwaga, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import tozsamosc
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.poczta import imap, konta, odkryj, w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as np
from openkamil.przegladarka import wybor
from openkamil.przegladarka.serwer import OknoSerwera
from tests.test_serwer_eksport import _paczka, dane  # noqa: F401
from tests.test_zgody_ekran import KANAL, OLA, wyslij, zgoda_slowami

SZEF = "slack:T1:U0SZEF123"
HASLO = "tajne-haslo-aplikacji-77"
SKRZYNKA = {
    "adres": "biuro@firma.example",
    "haslo": HASLO,
    "imap_host": "imap.firma.example",
    "smtp_host": "smtp.firma.example",
}


@pytest.fixture
def serwer(tmp_path, monkeypatch):
    klucz = tmp_path / "poza-danymi" / "klucz"
    klucz.parent.mkdir()
    klucz.write_bytes(b"k" * 32)
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    monkeypatch.setenv("OPENKAMIL_KONTENER_DEDYKOWANY", "true")
    monkeypatch.setenv("OPENKAMIL_PLIK_KLUCZA_DANYCH", str(klucz))
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(tozsamosc, "klucze", lambda: {SZEF})
    monkeypatch.setattr(odkryj.socket, "getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    yield
    config.ustawienia.cache_clear()


@pytest.fixture
def api():
    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})


# --- zgody ------------------------------------------------------------------------------------------------------------
def test_panel_pokazuje_tylko_zgody_wlasciciela(serwer, api):
    moja, cudza = zgoda_slowami(SZEF), zgoda_slowami(OLA)
    wyslij(SZEF)
    wyslij(OLA)
    j = api.get("/ai/zgody").json()
    assert [z["id"] for z in j["zgody"]] == [moja.id]
    assert "(1)" in j["podsumowanie"] and str(cudza.id) not in j["podsumowanie"].split("zgód nr")[1]
    assert {w["kto"] for w in api.get("/ai/zgody/dziennik").json()} == {SZEF}
    api.post(f"/ai/zgody/{moja.id}/cofnij")
    zgody.cofnij(cudza.id, OLA)
    assert [z["id"] for z in api.get("/ai/zgody?cofniete=true").json()["zgody"]] == [moja.id]


def test_wlasciciel_nie_cofnie_cudzej_zgody(serwer, api):
    cudza = zgoda_slowami(OLA)
    r = api.post(f"/ai/zgody/{cudza.id}/cofnij")
    assert r.status_code == 404 and "Nie ma takiej zgody" in r.text and KANAL not in r.text
    assert wyslij(OLA).sam


def test_wlaczniki_wlasciciela_nie_obejmuja_innych(serwer, api):
    assert api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": True, "wpisy": True}).status_code == 200
    mail = zgody.Dzialanie(OLA, zgody.MAIL, ("klient@firma.example",), "Dzień dobry", narzedzie="poczta_wyslij")
    assert not zgody.ocen(mail).sam
    assert not wyslij(OLA).sam


# --- skrzynka adresem i hasłem ----------------------------------------------------------------------------------------
def test_haslo_skrzynki_tylko_zaszyfrowane(serwer, api, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda *_a: [])
    r = api.post("/ai/poczta", json=SKRZYNKA)
    assert r.status_code == 200 and HASLO not in r.text and HASLO not in api.get("/ai/poczta").text
    plik = konta._katalog() / "konta.json"
    assert HASLO.encode() not in plik.read_bytes() and plik.stat().st_mode & 0o77 == 0
    (k,) = konta.lista()
    assert konta.haslo(k) == HASLO and HASLO not in caplog.text
    assert konta.lista("slack:T1:U0OLA4567") == []  # inna osoba nie ma tej skrzynki
    # sam plik bez klucza z maszyny nic nie daje
    config.ustawienia().plik_klucza_danych.write_bytes(b"x" * 32)
    with pytest.raises(BladPamieci):
        konta.haslo(k)


def test_panel_nie_ruszy_skrzynki_innej_osoby(serwer, api, monkeypatch):
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda *_a: [])
    moja = api.post("/ai/poczta", json=SKRZYNKA).json()["id"]
    adres, host = "ola@firma.example", "imap.firma.example"
    cudza = konta.dodaj(
        konta.Konto(konta.nowe_id(adres), adres, "Ola", host, 993, "smtp.firma.example", 465, "ola", osoba=OLA), HASLO
    )
    assert [k["id"] for k in api.get("/ai/poczta").json()] == [moja]
    assert api.patch(f"/ai/poczta/{cudza.id}", json={"podpis": "x"}).status_code == 404
    assert api.get(f"/ai/poczta/{cudza.id}/stan").status_code == 404
    assert api.delete(f"/ai/poczta/{cudza.id}").status_code == 404
    assert konta.lista(OLA) == [cudza] and konta.haslo(cudza) == HASLO
    assert api.delete(f"/ai/poczta/{moja}").status_code == 200 and konta.lista() == []


def test_haslo_skrzynki_nie_trafia_do_paczki_z_danymi(serwer, dane, monkeypatch):  # noqa: F811
    monkeypatch.setattr(konta, "_katalog", lambda: dane / "poczta")
    (dane / "poczta").mkdir(exist_ok=True)
    konta.dodaj(
        konta.Konto(
            id=konta.nowe_id("biuro@firma.example"),
            adres="biuro@firma.example",
            nazwa="Biuro",
            imap_host="imap.firma.example",
            imap_port=993,
            smtp_host="smtp.firma.example",
            smtp_port=465,
            login="biuro@firma.example",
        ),
        HASLO,
    )
    szyfr = konta._wczytaj()["konta"][0]["haslo"]
    p = _paczka(dane)
    assert b"biuro@firma.example" in p["Ustawienia.json"]
    assert not [n for n, t in p.items() if HASLO.encode() in t or str(szyfr).encode() in t or "konta.json" in n]


def test_zle_haslo_prowadzi_do_panelu_a_na_macu_do_aplikacji(serwer, api, monkeypatch):
    """To samo zdanie idzie do rozmowy, stałego zadania i panelu, więc nazywa miejsce, które osoba naprawdę ma."""

    class Odmawia:
        capabilities = ()

        def login(self, *_a):
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

        def logout(self):
            pass

    monkeypatch.setattr(imaplib, "IMAP4_SSL", lambda *_a, **_k: Odmawia())
    r = api.post("/ai/poczta", json=SKRZYNKA)
    assert r.status_code == 400 and r.headers["X-Krok"] == "zaloguj"
    zdanie = r.json()["detail"]
    assert "w panelu Kamila: Ustawienia → Aplikacje i poczta" in zdanie and "w aplikacji:" not in zdanie
    assert "in Kamil’s panel: Settings › Apps and email" in jezyk_okna.po_angielsku(zdanie)
    monkeypatch.setattr(config.ustawienia(), "kontener_dedykowany", False)
    with pytest.raises(BladPamieci, match="w aplikacji: Ustawienia → Aplikacje i poczta"):
        konta.konto(None)


@pytest.mark.parametrize(
    "zmiana, ip, zdanie",
    [
        ({"smtp_port": 25, "smtp_tls": "starttls"}, "93.184.216.34", "Wpisz port 465 albo 587"),
        ({}, "192.168.1.20", "działa tylko w sieci Twojej firmy"),
    ],
)
def test_czego_z_serwera_sie_nie_da_mowi_od_razu(serwer, api, monkeypatch, zmiana, ip, zdanie):
    monkeypatch.setattr(odkryj.socket, "getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", (ip, 0))])
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda *_a: pytest.fail("nie ma po co łączyć"))
    r = api.post("/ai/poczta", json=SKRZYNKA | zmiana)
    assert r.status_code == 400 and zdanie in r.text
    assert konta.lista() == []


# --- logowanie na stronie poczty --------------------------------------------------------------------------------------
class Okno(OknoSerwera):
    """Przeglądarka serwera bez Chromium: jedna karta z ekranem logowania, a po nim ze skrzynką."""

    def __init__(self):
        self.k = {"id": "k1", "adres": "https://accounts.google.com/signin", "tytul": "Zaloguj się"}

    def nowa_karta(self, adres):  # noqa: ARG002
        return "k1"

    def czekaj(self, *_a):
        pass

    def karty(self):
        return [self.k]


@pytest.fixture
def okno(serwer, monkeypatch):
    b = Okno()
    monkeypatch.setattr(np, "na_serwerze", lambda: True)
    monkeypatch.setattr(np, "okno", lambda *_a: b)
    monkeypatch.setattr(wybor, "do_wlasnej_poczty", lambda _o: ({"id": w_przegladarce.GLOWNA}, False))
    monkeypatch.setattr(w_przegladarce, "_znana", lambda _u: w_przegladarce.GLOWNA)
    return b


def test_logowanie_do_gmaila_na_serwerze_idzie_przez_przejecie(okno, api):
    assert api.get("/ai/poczta/przegladarka").json() == {"dostepna": True, "zalogowane": []}
    r = api.post("/ai/poczta/przegladarka/gmail", json={})
    assert r.status_code == 200, r.text
    id_ = r.json()["prosba"]["id"]
    assert uwaga.prosba(id_).osoba == ""  # prośba właściciela: wejdzie do niej jego urządzenie
    okno.k = {
        "id": "k1",
        "adres": "https://mail.google.com/mail/u/0/",
        "tytul": "Odebrane - szef@firma.example - Gmail",
    }
    w = w_przegladarce.po_prosbie(id_, uwaga.ZROBIONE)
    assert w["adres"] == "szef@firma.example"
    assert [z["adres"] for z in api.get("/ai/poczta/przegladarka").json()["zalogowane"]] == ["szef@firma.example"]


def test_bez_przegladarki_serwer_mowi_co_dalej(okno, api, monkeypatch):
    monkeypatch.setattr(np, "wlaczone", lambda: False)
    assert api.get("/ai/poczta/przegladarka").json()["dostepna"] is False
    r = api.post("/ai/poczta/przegladarka/gmail", json={})
    assert r.status_code == 503 and "adresem i hasłem" in r.text and "komputerze" not in r.text


def test_brak_skrzynki_prowadzi_do_panelu(serwer, monkeypatch):
    b = czego_brakuje.POCZTA
    assert "w przeglądarce albo w telefonie" in b.dla_modelu and "w aplikacji" not in b.dla_czlowieka()
    assert b.dla_czlowieka().en.startswith("No mailbox is connected. Open OpenKamil in your browser")
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "client_runtime")
    config.ustawienia.cache_clear()
    assert "w aplikacji OpenKamil" in b.dla_modelu


def test_wlasciciel_to_ten_sam_czlowiek_w_slacku():
    assert WLASCICIEL == zgody.SWOBODA_KTO


# --- jeden adres, kilka osób ----------------------------------------------------------------------------------------
def _wspolna(osoba, nazwa, haslo, podpis=""):
    adres = SKRZYNKA["adres"]
    return konta.dodaj(
        konta.Konto(
            konta.nowe_id(adres), adres, nazwa, SKRZYNKA["imap_host"], 993, SKRZYNKA["smtp_host"], 465, adres,
            osoba=osoba, podpis=podpis,
        ),
        haslo,
    )  # fmt: skip


@pytest.mark.parametrize("pierwsza, druga", [(WLASCICIEL, OLA), (OLA, WLASCICIEL)])
def test_wspolna_skrzynka_kazdy_ma_wlasne_podlaczenie(serwer, pierwsza, druga):
    """biuro@ dodane przez drugą osobę: pierwsza nie traci skrzynki, hasła ani podpisu, a ponowne logowanie i usunięcie
    ruszają tylko własne podłączenie."""
    a = _wspolna(pierwsza, "Pierwsza", HASLO, "Pozdrawiam, Pierwsza")
    b = _wspolna(druga, "", "haslo-drugiej")
    assert konta.lista(pierwsza) == [a] and konta.haslo(a) == HASLO
    assert konta.lista(druga) == [b] and konta.haslo(b) == "haslo-drugiej"
    assert a.id != b.id and (b.podpis, b.nazwa) == ("", "")  # druga nie widzi podpisu ani nazwiska pierwszej
    assert konta.konto(a.adres, pierwsza) == a and konta.konto(a.adres, druga) == b
    konta.zmien(b.id, podpis="Druga")
    znowu = _wspolna(pierwsza, "", "nowe-haslo")
    assert (znowu.id, znowu.podpis, znowu.nazwa) == (a.id, a.podpis, a.nazwa) and konta.haslo(a) == "nowe-haslo"
    assert konta.konto(None, druga).podpis == "Druga" and konta.haslo(b) == "haslo-drugiej"
    assert not konta.usun(a.id, druga) and konta.usun(b.id, druga)
    assert konta.lista(druga) == [] and konta.lista(pierwsza) == [a]


def test_panel_doda_skrzynke_ktora_ma_juz_inna_osoba(serwer, api, monkeypatch):
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda *_a: [])
    cudza = _wspolna(OLA, "Ola", "haslo-oli", "Ola z biura")
    r = api.post("/ai/poczta", json=SKRZYNKA)
    assert r.status_code == 200 and r.json()["id"] != cudza.id and "Ola" not in r.text + api.get("/ai/poczta").text
    assert konta.lista(OLA) == [cudza] and konta.haslo(cudza) == "haslo-oli"


def test_skrzynka_kamila_nie_zostanie_skrzynka_wlasciciela(serwer, api, monkeypatch):
    """Na ten adres przychodzą zlecenia dla Kamila; kolejność podłączania nie zmienia odmowy."""
    monkeypatch.setattr(imap, "sprawdz_polaczenie", lambda *_a: [])
    kamila = _wspolna(konta.OSOBA_KAMILA, "Kamil", "haslo-kamila")
    r = api.post("/ai/poczta", json=SKRZYNKA)
    assert r.status_code == 400 and "skrzynka Kamila" in r.json()["detail"]
    assert konta.lista() == [] and konta.lista(konta.OSOBA_KAMILA) == [kamila]
