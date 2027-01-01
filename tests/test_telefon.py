"""Telefon jako pilot: parowanie, szyfrowanie end-to-end i zlecenia przez przekaźnik (bez sieci: atrapa połączenia)."""

import json
import re
import time
from urllib.parse import urlsplit

import pytest
from cryptography.exceptions import InvalidTag
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import slowa_rozmow, szkice, telefon, telefon_api
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.czynnosci import Czynnosc
from openkamil.sterowanie import Sterowanie
from openkamil.telefon import (
    KIERUNEK_ODLACZENIA,
    Telefony,
    _z_b64,
    klucz_odlaczenia,
    odszyfruj,
    szyfruj,
    zapisz_wybor,
)
from tests.system import tylko_wlasciciel

H = {"X-OpenKamil": "1"}


class AtrapaPrzekaznika:
    """Zamiast WebSocketu: zbiera to, co komputer wysyła do telefonów."""

    def __init__(self):
        self.wyslane: list[dict] = []

    def send(self, tekst):
        self.wyslane.append(json.loads(tekst))


def para(adres: str) -> tuple[str, str, bytes]:
    pokoj, urz, klucz = urlsplit(adres).fragment.removeprefix("para=").split(".")
    return pokoj, urz, _z_b64(klucz)


@pytest.fixture
def kamil(tmp_path, monkeypatch):
    monkeypatch.setattr(Telefony, "start", lambda self: None)  # bez prawdziwego przekaźnika
    zlecenia = []

    def wykonaj(tekst, historia, wybor=None, praca=None):
        zlecenia.append((tekst, historia, wybor) if wybor else (tekst, historia))
        return f"Zrobione: {tekst}", "claude", True

    t = Telefony(tmp_path, "wss://przekaznik.test/przekaznik", "https://strona.test/start/", wykonaj, lambda: [])
    t._ws = AtrapaPrzekaznika()
    return t, zlecenia


def od_telefonu(t: Telefony, pokoj, urz, klucz, tresc: dict) -> None:
    t._odbierz(json.dumps({"typ": "wiadomosc", "od": urz, "dane": szyfruj(klucz, pokoj, urz, "t2k", tresc)}))


def odpowiedzi(t: Telefony, pokoj, urz, klucz, ile: int, limit=5.0) -> list[dict]:
    koniec = time.time() + limit
    while len(t._ws.wyslane) < ile and time.time() < koniec:
        time.sleep(0.02)
    return [odszyfruj(klucz, pokoj, urz, "k2t", w["dane"]) for w in t._ws.wyslane]


def teraz_ms() -> int:
    return int(time.time() * 1000)


def test_szyfrogram_tylko_dla_tego_pokoju_urzadzenia_i_kierunku():
    klucz = bytes(32)
    dane = szyfruj(klucz, "p" * 32, "u" * 16, "t2k", {"a": 1})
    assert odszyfruj(klucz, "p" * 32, "u" * 16, "t2k", dane) == {"a": 1}
    for pokoj, urz, kier in (("q" * 32, "u" * 16, "t2k"), ("p" * 32, "v" * 16, "t2k"), ("p" * 32, "u" * 16, "k2t")):
        with pytest.raises(InvalidTag):
            odszyfruj(klucz, pokoj, urz, kier, dane)


def test_parowanie_daje_klucz_tylko_po_znaku_hash_i_zapisuje_plik_prywatnie(kamil, tmp_path):
    t, _ = kamil
    p = t.paruj("iPhone Ani")
    u = urlsplit(p["adres"])
    assert u.scheme == "https" and u.path == "/start/" and not u.query  # klucz nie idzie do serwera
    pokoj, urz, klucz = para(p["adres"])
    assert len(pokoj) == 32 and urz == p["id"] and len(klucz) == 32
    plik = tmp_path / "telefon.json"
    tylko_wlasciciel(plik)
    assert t.lista()[0]["nazwa"] == "iPhone Ani"
    # Po ponownym uruchomieniu ten sam pokój i ten sam telefon.
    t2 = Telefony(tmp_path, "wss://x", "https://strona.test/start/", lambda a, b, c, d: ("", None, True), lambda: [])
    assert t2._dane["pokoj"] == pokoj and [d["id"] for d in t2.lista()] == [urz]


def test_zlecenie_z_telefonu_wraca_z_wynikiem(kamil):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {
            "id": "z1",
            "czas": teraz_ms(),
            "typ": "zlecenie",
            "tekst": "Napisz maila",
            "historia": [{"kto": "ty", "tekst": "hej"}],
        },
    )
    odp = odpowiedzi(t, pokoj, urz, klucz, 2)
    assert [o["typ"] for o in odp] == ["przyjete", "wynik"]
    assert odp[1] == {"id": "z1", "typ": "wynik", "tekst": "Zrobione: Napisz maila", "dostawca": "claude", "ok": True}
    assert zlecenia == [("Napisz maila", "[Ty] hej")]
    assert t._ws.wyslane[0]["do"] == urz
    assert t.lista()[0]["ostatnio"] is not None


def test_powtorzona_stara_obca_i_odlaczona_wiadomosc_nic_nie_robi(kamil):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    z = {"id": "z1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "raz"}
    od_telefonu(t, pokoj, urz, klucz, z)
    odpowiedzi(t, pokoj, urz, klucz, 2)
    od_telefonu(t, pokoj, urz, klucz, z)  # ktoś odtworzył zapisany szyfrogram
    od_telefonu(t, pokoj, urz, klucz, {**z, "id": "z2", "czas": teraz_ms() - 10 * 24 * 3600 * 1000})  # za stara
    od_telefonu(t, pokoj, urz, bytes(32), {**z, "id": "z3"})  # zły klucz
    t.odlacz(urz)
    od_telefonu(t, pokoj, urz, klucz, {**z, "id": "z4"})  # telefon odłączony
    time.sleep(0.2)
    # Odłączony telefon dostaje tylko jedno „odłączono” (zaraz po odłączeniu), zlecenia już nie.
    assert len(zlecenia) == 1 and len(t._ws.wyslane) == 3
    assert odlaczony(pokoj, urz, klucz, t._ws.wyslane[2])["typ"] == "odlaczony"


def odlaczony(pokoj, urz, klucz, wyslana: dict) -> dict:
    """Wiadomość „odłączono” odczytana tak jak na telefonie: kluczem odłączenia wyliczonym z klucza pary."""
    assert wyslana["do"] == urz
    return odszyfruj(klucz_odlaczenia(klucz, pokoj, urz), pokoj, urz, KIERUNEK_ODLACZENIA, wyslana["dane"])


def test_klucz_odlaczenia_taki_sam_jak_na_telefonie():
    # Ten sam wektor jest w web/aplikacja/testy/telefonProtokol.test.ts.
    pokoj, urz = "0123456789abcdef" * 2, "fedcba9876543210"
    k = klucz_odlaczenia(bytes(range(32)), pokoj, urz)
    assert k.hex() == "bec29d8b6fda3ed813d4d35a5c2ba7ebb59001f578551eb5175b70e46eb0f55c"
    assert k != klucz_odlaczenia(bytes(range(32)), pokoj, "0" * 16) != klucz_odlaczenia(bytes(32), pokoj, urz)


def test_odlaczony_telefon_dowiaduje_sie_o_tym_podpisana_wiadomoscia(kamil, tmp_path, monkeypatch):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    assert t.odlacz(urz) is True and t.odlacz(urz) is False
    sygnal = t._ws.wyslane[0]
    assert odlaczony(pokoj, urz, klucz, sygnal)["typ"] == "odlaczony"
    # Zwykłym kluczem pary (jak wiadomość od komputera) się nie odczyta, a w pliku komputera klucza pary już nie ma.
    with pytest.raises(InvalidTag):
        odszyfruj(klucz, pokoj, urz, "k2t", sygnal["dane"])
    zapis = (tmp_path / "telefon.json").read_text()
    assert telefon._b64(klucz) not in zapis and urz in json.loads(zapis)["odlaczone"]

    # Telefon był zamknięty i pisze później: dostaje „odłączono” jeszcze raz (najwyżej co ODLACZONY_CO_S), bez pracy.
    monkeypatch.setattr(telefon, "ODLACZONY_CO_S", 0)
    od_telefonu(t, pokoj, urz, klucz, {"id": "z1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "hej"})
    od_telefonu(t, pokoj, urz, klucz, {"id": "p1", "czas": teraz_ms(), "typ": "ping"})
    time.sleep(0.2)
    assert [odlaczony(pokoj, urz, klucz, w)["typ"] for w in t._ws.wyslane] == ["odlaczony"] * 3
    assert zlecenia == []

    # Nieznane urządzenie (nigdy nie sparowane) nie dostaje nic.
    t._odbierz(json.dumps({"typ": "wiadomosc", "od": "0" * 16, "dane": "x"}))
    assert len(t._ws.wyslane) == 3


def test_odlaczony_najwyzej_raz_na_chwile_i_po_ponownym_starcie(kamil, tmp_path):
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    t.odlacz(urz)
    for i in range(5):  # ktoś zasypuje komputer wiadomościami z identyfikatorem odłączonego telefonu
        t._odbierz(json.dumps({"typ": "wiadomosc", "od": urz, "dane": f"x{i}"}))
    assert len(t._ws.wyslane) == 1
    # Po ponownym uruchomieniu komputer nadal zna odłączony telefon.
    t2 = Telefony(tmp_path, "wss://x", "https://strona.test/start/", lambda a, b, c, d: ("", None, True), lambda: [])
    t2._ws = AtrapaPrzekaznika()
    t2._odbierz(json.dumps({"typ": "wiadomosc", "od": urz, "dane": "x"}))
    assert odlaczony(pokoj, urz, klucz, t2._ws.wyslane[0])["typ"] == "odlaczony"


def test_bez_polaczenia_odlaczenie_dziala_a_sygnal_idzie_pozniej(kamil):
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    ws, t._ws = t._ws, None
    assert t.odlacz(urz) is True and t.lista() == []
    t._ws = ws
    t._odbierz(json.dumps({"typ": "wiadomosc", "od": urz, "dane": "x"}))
    assert odlaczony(pokoj, urz, klucz, ws.wyslane[0])["typ"] == "odlaczony"


def test_polaczenie_zostaje_po_odlaczeniu_ostatniego_telefonu_ale_nie_na_zawsze(kamil, monkeypatch):
    t, _ = kamil
    assert t._potrzebne_polaczenie() is False
    pokoj, urz, klucz = para(t.paruj()["adres"])
    t.odlacz(urz)
    assert t.lista() == [] and t._potrzebne_polaczenie() is True
    teraz = time.time()
    monkeypatch.setattr(telefon.time, "time", lambda: teraz + telefon.CZUWANIE_PO_ODLACZENIU_S + 1)
    assert t._potrzebne_polaczenie() is False


def test_komputer_pamieta_ograniczona_liczbe_odlaczonych(kamil, monkeypatch):
    t, _ = kamil
    monkeypatch.setattr(telefon, "MAX_ODLACZONYCH", 3)
    ids = []
    for _ in range(5):
        ids.append(t.paruj()["id"])
        t.odlacz(ids[-1])
    assert list(t._dane["odlaczone"]) == ids[-3:]


def test_ping_mowi_o_kontach_bez_szczegolow(kamil):
    t, _ = kamil
    t.konta = lambda: [
        {"dostawca": "claude", "nazwa": "Claude", "zalogowany": True, "tozsamosc": "a@b.c", "metoda": "x"}
    ]
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(t, pokoj, urz, klucz, {"id": "p1", "czas": teraz_ms(), "typ": "ping"})
    odp = odpowiedzi(t, pokoj, urz, klucz, 1)
    assert odp == [
        {
            "id": "p1",
            "typ": "pong",
            "konta": [{"dostawca": "claude", "konto": None, "nazwa": "Claude", "zalogowany": True}],
            "wybor": None,
            "umie": [],
            "slack": False,
        }
    ]


@pytest.fixture
def api(monkeypatch):
    from openkamil.ai.api import router

    monkeypatch.setattr(Telefony, "start", lambda self: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    monkeypatch.setattr(telefon, "_telefony", None)


def test_api_parowania_tylko_z_okna_aplikacji(api):
    r = api.post("/ai/telefon", json={"nazwa": "Telefon Jędrzeja"}, headers=H)
    assert r.status_code == 200
    assert r.json()["qr_svg"].startswith("<svg") and "#para=" in r.json()["adres"]
    assert [d["nazwa"] for d in api.get("/ai/telefon").json()["urzadzenia"]] == ["Telefon Jędrzeja"]
    # Strona w internecie (nawet zaufana) nie sparuje telefonu ani nie zobaczy listy.
    strona = {**H, "Origin": "https://openkamil.com"}
    assert api.post("/ai/telefon", json={}, headers=strona).status_code == 403
    assert api.get("/ai/telefon", headers=strona).status_code == 403
    # Okno aplikacji (127.0.0.1) może; odłączenie usuwa telefon.
    okno = {**H, "Origin": "http://127.0.0.1:47615"}
    assert api.delete(f"/ai/telefon/{r.json()['id']}", headers=okno).status_code == 204
    assert api.get("/ai/telefon").json()["urzadzenia"] == []


def test_zlecenie_z_wyborem_z_telefonu_albo_z_komputera(kamil):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    z = {"czas": teraz_ms(), "typ": "zlecenie", "tekst": "raport"}
    # Telefon wybrał sam: idzie jego wybór, a pola spoza wzoru odpadają.
    wybor = {"dostawca": "chatgpt", "konto": "jan", "model": "gpt-5.5", "wysilek": "high", "token": "x"}
    od_telefonu(t, pokoj, urz, klucz, {**z, "id": "w1", "wybor": wybor})
    odpowiedzi(t, pokoj, urz, klucz, 2)
    assert zlecenia[-1][2] == {"dostawca": "chatgpt", "konto": "jan", "model": "gpt-5.5", "wysilek": "high"}
    # Telefon nie wybrał: ostatni wybór z okna aplikacji na komputerze.
    zapisz_wybor(t.katalog, {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": "max"})
    od_telefonu(t, pokoj, urz, klucz, {**z, "id": "w2"})
    odpowiedzi(t, pokoj, urz, klucz, 4)
    assert zlecenia[-1][2] == {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": "max"}
    # Zły kształt z telefonu: model z poleceniem w środku nie przechodzi.
    od_telefonu(t, pokoj, urz, klucz, {**z, "id": "w3", "wybor": {"dostawca": "chatgpt", "model": "x; rm -rf /"}})
    odpowiedzi(t, pokoj, urz, klucz, 6)
    assert zlecenia[-1][2] == {"dostawca": "chatgpt", "konto": None, "model": None, "wysilek": None}


def test_telefon_dostaje_katalog_modeli_i_wybor_komputera(kamil):
    t, _ = kamil
    katalog = [{"slug": "opus", "nazwa": "Opus", "opis": None, "domyslny_wysilek": "high", "wysilki": []}]
    t.modele = lambda d, k: katalog if (d, k) == ("claude", "jan") else []
    zapisz_wybor(t.katalog, {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": None})
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "m1", "czas": teraz_ms(), "typ": "modele", "dostawca": "claude", "konto": "jan"}
    )
    od_telefonu(t, pokoj, urz, klucz, {"id": "p1", "czas": teraz_ms(), "typ": "ping"})
    odp = {o["id"]: o for o in odpowiedzi(t, pokoj, urz, klucz, 2)}
    assert odp["m1"] == {"id": "m1", "typ": "modele", "dostawca": "claude", "konto": "jan", "modele": katalog}
    assert odp["p1"]["wybor"] == {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": None}


def test_nowe_okno_czyta_wybor_z_komputera_i_go_nie_zmienia(api):
    """Świeża przeglądarka dostaje konto wybrane przez człowieka. Sam odczyt niczego nie zapisuje."""
    katalog = ustawienia().katalog_danych
    assert api.get("/ai/wybor", headers=H).json() == {"wybor": None}  # po instalacji: człowiek jeszcze nic nie wybrał
    assert telefon.wczytaj_wybor(katalog) is None
    w = {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": "high"}
    assert api.put("/ai/wybor", json=w, headers=H).status_code == 200
    przed = (katalog / telefon.PLIK_WYBORU).read_bytes()
    assert api.get("/ai/wybor", headers=H).json() == {"wybor": w}
    assert (katalog / telefon.PLIK_WYBORU).read_bytes() == przed
    assert api.get("/ai/wybor", headers={**H, "Origin": "https://openkamil.com"}).status_code == 403


def test_zlecenie_z_okna_bez_konta_idzie_na_konto_wybrane_na_komputerze(api, monkeypatch):
    """Okno, które jeszcze nie wczytało kont, nie wysyła treści do innej firmy AI, niż człowiek wybrał."""
    from openkamil import wykonawca

    proby = []

    def praca(*a, **k):
        proby.append((k["dostawca"], k["konto_ai"], k["model"], k["wysilek"]))
        return wykonawca.Wynik("Gotowe.", None, ok=True)

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", praca)
    assert api.post("/ai/zlecenie", json={"tekst": "raport"}, headers=H).status_code == 200
    zapisz_wybor(
        ustawienia().katalog_danych, {"dostawca": "chatgpt", "konto": "jan", "model": "gpt-5.5", "wysilek": "low"}
    )
    assert api.post("/ai/zlecenie", json={"tekst": "raport"}, headers=H).status_code == 200
    z = {"tekst": "raport", "dostawca": "claude", "konto": "ola"}
    assert api.post("/ai/zlecenie", json=z, headers=H).status_code == 200
    assert proby == [
        (None, None, None, None),
        ("chatgpt", "jan", "gpt-5.5", "low"),
        ("claude", "ola", None, None),
    ]


def test_api_wyboru_tylko_z_okna_aplikacji(api):
    w = {"dostawca": "claude", "konto": "jan", "model": "opus", "wysilek": "high"}
    strona = {**H, "Origin": "https://openkamil.com"}
    assert api.put("/ai/wybor", json=w, headers=strona).status_code == 403
    r = api.put("/ai/wybor", json=w, headers={**H, "Origin": "http://127.0.0.1:47615"})
    assert r.status_code == 200 and r.json() == w
    assert api.put("/ai/wybor", json={**w, "model": "a b"}, headers=H).status_code == 422


class AtrapaZgod(telefon.Zgody):
    """Szkice bez bazy: zapisuje, o co telefon poprosił."""

    def __init__(self):
        self.decyzje: list[tuple] = []

    def lista(self):
        return [{"id": 7, "tytul": "Odpowiedź do Ani", "podglad": "x" * 10, "stan": "czeka"}]

    def jeden(self, sid):
        return {"id": sid, "stan": "czeka"} if sid == 7 else None

    def zatwierdz(self, sid):
        self.decyzje.append(("zatwierdz", sid))
        return {"ok": True, "stan": "wykonany", "tekst": "Zrobione", "szkic": {"id": sid, "stan": "wykonany"}}

    def odrzuc(self, sid, uwaga=None):
        self.decyzje.append(("odrzuc", sid, uwaga))
        return {"ok": True, "stan": "odrzucony", "tekst": "Odrzucone", "szkic": None}, (
            f"Popraw: {uwaga}" if uwaga else None
        )


def test_szkice_z_telefonu_lista_decyzje_i_poprawka(kamil):
    t, _ = kamil
    t.zgody = AtrapaZgod()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    teraz = teraz_ms()
    for tresc in (
        {"id": "s1", "typ": "szkice"},
        {"id": "s2", "typ": "szkic", "szkic": 8},
        {"id": "s3", "typ": "zatwierdz", "szkic": 7},
        {"id": "s4", "typ": "popraw", "szkic": 7, "uwaga": "  krócej  "},
        {"id": "s5", "typ": "popraw", "szkic": 7, "uwaga": " "},
        {"id": "s6", "typ": "odrzuc", "szkic": "7; DROP"},
    ):
        od_telefonu(t, pokoj, urz, klucz, {**tresc, "czas": teraz})
    odp = {o["id"]: o for o in odpowiedzi(t, pokoj, urz, klucz, 6)}
    assert all(o["typ"] == "odpowiedz" for o in odp.values())
    assert odp["s1"]["szkice"][0]["id"] == 7
    assert odp["s2"]["blad"] == szkice.NIE_MA
    assert odp["s3"]["rozstrzygniecie"]["stan"] == "wykonany"
    assert odp["s4"]["polecenie"] == "Popraw: krócej"
    assert "Napisz, co poprawić" in odp["s5"]["blad"] and "blad" in odp["s6"]
    assert t.zgody.decyzje == [("zatwierdz", 7), ("odrzuc", 7, "krócej")]


def test_decyzja_ktora_przelezala_w_przekazniku_nie_wykonuje_sie(kamil):
    t, _ = kamil
    t.zgody = AtrapaZgod()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    stara = teraz_ms() - telefon.WAZNOSC_DECYZJI_MS - 1000
    od_telefonu(t, pokoj, urz, klucz, {"id": "d1", "czas": stara, "typ": "zatwierdz", "szkic": 7})
    od_telefonu(t, pokoj, urz, klucz, {"id": "d2", "czas": stara, "typ": "szkice"})  # samo czytanie: wolno
    odp = {o["id"]: o for o in odpowiedzi(t, pokoj, urz, klucz, 2)}
    assert "za długo czekała" in odp["d1"]["blad"] and t.zgody.decyzje == []
    assert odp["d2"]["szkice"]


def test_bez_zgod_na_komputerze_telefon_dostaje_wyjasnienie(kamil):
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(t, pokoj, urz, klucz, {"id": "b1", "czas": teraz_ms(), "typ": "zatwierdz", "szkic": 7})
    assert "w aplikacji OpenKamil na komputerze" in odpowiedzi(t, pokoj, urz, klucz, 1)[0]["blad"]


def test_postep_kolejka_slowa_i_zatrzymaj_z_telefonu(kamil):
    t, _ = kamil
    start, koniec = __import__("threading").Event(), __import__("threading").Event()
    dostal = {}

    def wykonaj(tekst, historia, wybor, praca):
        dostal.update(slowa=praca.slowa, poprzednia=praca.sterowanie.poprzednia)
        praca.w_kolejce(1)
        praca.zaczynam()
        praca.postep("Czytam pocztę")
        for _ in range(2):  # to samo dwa razy z rzędu idzie raz
            praca.sterowanie.czynnosc(Czynnosc("Szukam w poczcie", "Searching mail", "faktura"))
        start.set()
        koniec.wait(5)
        zatrzymane = praca.sterowanie.czy_zatrzymane
        return {
            "tekst": "Zatrzymane" if zatrzymane else "Gotowe",
            "dostawca": "claude",
            "ok": True,
            "szkice": [{"id": 3}],
        }

    t.wykonaj = wykonaj
    pokoj, urz, klucz = para(t.paruj()["adres"])
    historia = [{"kto": "ty", "tekst": "pierwsze"}, {"kto": "ty", "tekst": "drugie"}, {"kto": "kamil", "tekst": "ok?"}]
    migruj()
    for dawne in ("pierwsze", "drugie"):  # telefon sprzed tej wersji nie podaje numerów wiadomości
        slowa_rozmow.przyjmij(f"telefon-{urz}-w1", None, dawne)
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": "z1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "wyślij", "zlecenie": "w1", "historia": historia},
    )
    assert start.wait(5)
    od_telefonu(t, pokoj, urz, klucz, {"id": "x1", "czas": teraz_ms(), "typ": "zatrzymaj", "zlecenie": "z1"})
    od_telefonu(t, pokoj, urz, klucz, {"id": "x2", "czas": teraz_ms(), "typ": "zatrzymaj", "zlecenie": "inne"})
    odpowiedzi(t, pokoj, urz, klucz, 7)
    koniec.set()
    odp = odpowiedzi(t, pokoj, urz, klucz, 8)
    po_typie = [(o["id"], o["typ"]) for o in odp]
    assert po_typie[:5] == [("z1", x) for x in ("przyjete", "kolejka", "zaczynam", "postep", "teraz")]
    assert odp[4] == {
        "id": "z1",
        "typ": "teraz",
        "pl": "Szukam w poczcie",
        "en": "Searching mail",
        "szczegol": "faktura",
    }
    assert {o["id"]: o.get("ok") for o in odp if o["typ"] == "odpowiedz"} == {"x1": True, "x2": False}
    wynik = odp[-1]
    assert wynik["typ"] == "wynik" and wynik["tekst"] == "Zatrzymane" and wynik["szkice"] == [{"id": 3}]
    assert "pliki" not in wynik  # puste listy nie idą do telefonu
    assert dostal == {"slowa": ("wyślij", "drugie", "pierwsze"), "poprzednia": "ok?"}
    assert t._sterowanie == {}


def test_duza_odpowiedz_miesci_sie_w_limicie_przekaznika():
    tekst = "zażółć gęślą jaźń " * 40_000
    szkic = {"id": 1, "podglad": "ą" * 50_000}
    t = telefon.przytnij({"id": "z", "typ": "wynik", "tekst": tekst, "ok": True, "szkice": [szkic]})
    assert len(json.dumps(t)) <= telefon.MAX_TRESC
    assert t["tekst"].endswith("na komputerze.)") and t["szkice"][0]["podglad"].endswith("na komputerze.)")
    assert t["tekst"].startswith("zażółć") and len(t["tekst"]) > 10_000
    male = {"id": "z", "typ": "wynik", "tekst": "krótko", "ok": True}
    assert telefon.przytnij(male) is male


def test_telefon_na_komputerze_przekazuje_postep_slowa_i_zatrzymaj_do_kamila(api, monkeypatch):
    from types import SimpleNamespace

    from openkamil import wykonawca

    dostal = {}

    def wykonaj_tekst(tekst, historia, *a, **kw):
        dostal.update(kw, tekst=tekst, historia=historia)
        return SimpleNamespace(tekst="Gotowe", dostawca="claude", ok=True, szkice=(), pliki=())

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    t = telefon.telefony()
    assert isinstance(t.zgody, telefon.ZgodyKomputera)
    praca = telefon.Praca(postep=print, w_kolejce=print, zaczynam=print, slowa=("zrób",), sterowanie=Sterowanie())
    w = t.wykonaj("zrób", "[Ty] hej", {"dostawca": "claude", "konto": "jan"}, praca)
    assert w == {
        "tekst": "Gotowe",
        "dostawca": "claude",
        "ok": True,
        "szkice": [],
        "pliki": [],
        "formularze": [],
        "prosby": [],
    }
    assert dostal["postep"] is print and dostal["zaczynam"] is print and dostal["w_kolejce"] is print
    assert dostal["slowa"] == ("zrób",) and dostal["sterowanie"] is praca.sterowanie
    assert dostal["dostawca"] == "claude" and dostal["konto_ai"] == "jan"


def wyslij_plik(t: Telefony, pokoj, urz, klucz, zlecenie: str, nazwa: str, dane: bytes, wysylka="w1") -> list[dict]:
    """Plik z telefonu kawałek po kawałku, każdy dopiero po potwierdzeniu poprzedniego (jak robi telefon)."""
    odp = []
    for nr, od in enumerate(range(0, max(len(dane), 1), telefon.MAX_KAWALEK)):
        tresc = {
            "id": f"{wysylka}-{nr}",
            "czas": teraz_ms(),
            "typ": "plik",
            "zlecenie": zlecenie,
            "wysylka": wysylka,
            "nazwa": nazwa,
            "rozmiar": len(dane),
            "od": od,
            "kawalek": telefon._b64(dane[od : od + telefon.MAX_KAWALEK]),
        }
        przed = len(t._ws.wyslane)
        od_telefonu(t, pokoj, urz, klucz, tresc)
        odp.append(odpowiedzi(t, pokoj, urz, klucz, przed + 1)[przed])
        if "blad" in odp[-1]:
            break
    return odp


def test_plik_z_telefonu_trafia_do_tej_samej_rozmowy_i_kamil_go_czyta(api, monkeypatch):
    from types import SimpleNamespace

    from openkamil import wykonawca

    dostal = {}

    def wykonaj_tekst(tekst, historia, *a, **kw):
        dostal.update(kw)
        return SimpleNamespace(tekst="Policzone", dostawca="claude", ok=True, szkice=(), pliki=())

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    t = telefon.telefony()
    assert isinstance(t.pliki, telefon.PlikiKomputera)
    t._ws = AtrapaPrzekaznika()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    dane = ("data;kwota\n" + "2026-12-01;100\n" * 16_000).encode()  # ok. 250 KB: trzy kawałki
    odp = wyslij_plik(t, pokoj, urz, klucz, "z17", "../../faktury.csv", dane)
    assert len(odp) == 3 and all(o["ok"] for o in odp)
    plik = odp[-1]["plik"]
    assert plik["nazwa"] == "faktury.csv" and plik["rozmiar"] == len(dane) and plik["od"] == "ty"
    na_dysku = ustawienia().katalog_danych / plik["klucz"]
    assert na_dysku.read_bytes() == dane and na_dysku.parent.parent.name == "z17"  # ta sama rozmowa co w oknie

    przed = len(t._ws.wyslane)
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": "z17.2", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "Zsumuj", "zlecenie": "z17"},
    )
    wynik = odpowiedzi(t, pokoj, urz, klucz, przed + 2)[-1]
    assert wynik["typ"] == "wynik" and wynik["tekst"] == "Policzone"
    assert dostal["zalaczniki"] == na_dysku.parent
    # Zlecenie bez plików (albo z obcym identyfikatorem) idzie bez załączników.
    przed = len(t._ws.wyslane)
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": "z18.2", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "Hej", "zlecenie": "../z17"},
    )
    odpowiedzi(t, pokoj, urz, klucz, przed + 2)
    assert dostal["zalaczniki"] is None


def test_za_duzy_albo_przerwany_plik_odrzucony_od_razu(api, monkeypatch):
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    # Za duży: odmowa już przy pierwszym kawałku, z drogą dalej.
    with monkeypatch.context() as m:
        m.setattr("openkamil.pliki.MAX_ROZMIAR_WEJSCIA", 100_000)
        odp = wyslij_plik(t, pokoj, urz, klucz, "z1", "film.mov", b"MZ" * 100_000)
    assert len(odp) == 1 and "aplikacji na komputerze" in odp[0]["blad"]
    # Kawałek nie po kolei: wysyłka przerwana, a następne kawałki tej wysyłki też odrzucone.
    dane = b"a;b\n" * 60_000
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {
            "id": "p0",
            "czas": teraz_ms(),
            "typ": "plik",
            "zlecenie": "z1",
            "wysylka": "w2",
            "nazwa": "a.csv",
            "rozmiar": len(dane),
            "od": 0,
            "kawalek": telefon._b64(dane[:1000]),
        },
    )
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {
            "id": "p1",
            "czas": teraz_ms(),
            "typ": "plik",
            "zlecenie": "z1",
            "wysylka": "w2",
            "nazwa": "a.csv",
            "rozmiar": len(dane),
            "od": 5000,
            "kawalek": telefon._b64(dane[5000:6000]),
        },
    )
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {
            "id": "p2",
            "czas": teraz_ms(),
            "typ": "plik",
            "zlecenie": "z1",
            "wysylka": "w2",
            "nazwa": "a.csv",
            "rozmiar": len(dane),
            "od": 1000,
            "kawalek": telefon._b64(dane[1000:2000]),
        },
    )
    o = {x["id"]: x for x in odpowiedzi(t, pokoj, urz, klucz, 4)}
    assert o["p0"]["ok"] and "przerwała" in o["p1"]["blad"] and "przerwała" in o["p2"]["blad"]
    assert t._wysylki == {}


def test_telefon_pobiera_gotowy_plik_kamila_kawalkami_tylko_z_katalogow_zlecen(api):

    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    d = ustawienia().katalog_danych
    (d / "pliki" / "20261219-raport").mkdir(parents=True)
    tresc = bytes(range(256)) * 800  # 200 KB
    (d / "pliki" / "20261219-raport" / "raport.xlsx").write_bytes(tresc)
    (d / "sekret.txt").write_text("nie dla telefonu")
    (d / "pliki" / "20261219-raport" / ".przepis").mkdir()
    (d / "pliki" / "20261219-raport" / ".przepis" / "kroki.json").write_text("{}")
    zebrane, od, n = b"", 0, 0
    while True:
        przed = len(t._ws.wyslane)
        od_telefonu(
            t,
            pokoj,
            urz,
            klucz,
            {
                "id": f"g{n}",
                "czas": teraz_ms(),
                "typ": "pobierz",
                "klucz": "pliki/20261219-raport/raport.xlsx",
                "od": od,
            },
        )
        o = odpowiedzi(t, pokoj, urz, klucz, przed + 1)[przed]
        assert o["nazwa"] == "raport.xlsx" and o["rozmiar"] == len(tresc) and o["od"] == od
        kawalek = _z_b64(o["kawalek"])
        zebrane, od, n = zebrane + kawalek, od + len(kawalek), n + 1
        if od >= o["rozmiar"]:
            break
    assert zebrane == tresc and n == 3
    for i, kl in enumerate(
        ("sekret.txt", "pliki/../sekret.txt", "/etc/passwd", "pliki/20261219-raport/.przepis/kroki.json")
    ):
        przed = len(t._ws.wyslane)
        od_telefonu(t, pokoj, urz, klucz, {"id": f"x{i}", "czas": teraz_ms(), "typ": "pobierz", "klucz": kl, "od": 0})
        o = odpowiedzi(t, pokoj, urz, klucz, przed + 1)[przed]
        assert "Nie ma takiego pliku" in o["blad"] and "kawalek" not in o


def test_bez_plikow_na_komputerze_telefon_dostaje_wyjasnienie(kamil):
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "f1", "czas": teraz_ms(), "typ": "pobierz", "klucz": "pliki/a/b.csv", "od": 0}
    )
    assert "w aplikacji OpenKamil na komputerze" in odpowiedzi(t, pokoj, urz, klucz, 1)[0]["blad"]


def test_kawalek_pliku_w_szyfrogramie_miesci_sie_w_limicie_przekaznika():
    klucz = bytes(32)
    kawalek = telefon._b64(b"\xff" * telefon.MAX_KAWALEK)
    tresc = {
        "id": "x" * 12,
        "czas": teraz_ms(),
        "typ": "plik",
        "zlecenie": "z" * 40,
        "wysylka": "w" * 12,
        "nazwa": "ż" * 200,
        "rozmiar": 20 * 1024 * 1024,
        "od": 20 * 1024 * 1024,
        "kawalek": kawalek,
    }
    koperta = json.dumps({"do": "a" * 16, "dane": szyfruj(klucz, "p" * 32, "a" * 16, "t2k", tresc)})
    assert len(koperta) < 256 * 1024
    assert (
        len(json.dumps({"id": "x", "typ": "odpowiedz", "nazwa": "ż" * 200, "rozmiar": 1, "od": 1, "kawalek": kawalek}))
        <= telefon.MAX_TRESC
    )


# --- powiadomienia (Web Push) -----------------------------------------------------------------------------------------
class AtrapaPush:
    """Zamiast prawdziwej usługi push: zbiera, co komputer chciał wysłać."""

    def __init__(self, wynik="ok"):
        self.wynik, self.wyslane = wynik, []

    def klucz_publiczny(self):
        return "BKLUCZ"

    def wyslij(self, sub, tresc, pilne=False):
        self.wyslane.append((sub, tresc, pilne))
        return self.wynik


def subskrypcja():
    from tests.test_webpush import poprawna_subskrypcja

    return poprawna_subskrypcja()[0]


def czekaj_na(warunek, limit=5.0):
    koniec = time.time() + limit
    while not warunek() and time.time() < koniec:
        time.sleep(0.02)
    return warunek()


def zlecenie_z_telefonu(t, pokoj, urz, klucz, nr="z1", ile=2):
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": nr, "czas": teraz_ms(), "typ": "zlecenie", "tekst": "Napisz oferty dla Kowalskiego"},
    )
    odpowiedzi(t, pokoj, urz, klucz, ile)


def wlacz_powiadomienia(t, pokoj, urz, klucz, nr="p1", **dodatki):
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": nr, "czas": teraz_ms(), "typ": "push_wlacz", "subskrypcja": subskrypcja(), **dodatki},
    )
    return odpowiedzi(t, pokoj, urz, klucz, len(t._ws.wyslane) + 1)[-1]


def test_telefon_dostaje_klucz_wlacza_i_wylacza_powiadomienia(kamil, tmp_path):
    t, _ = kamil
    t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    assert t.lista()[0]["powiadomienia"] is False
    od_telefonu(t, pokoj, urz, klucz, {"id": "k1", "czas": teraz_ms(), "typ": "push_klucz"})
    assert odpowiedzi(t, pokoj, urz, klucz, 1)[-1] == {"id": "k1", "typ": "odpowiedz", "klucz": "BKLUCZ"}
    assert wlacz_powiadomienia(t, pokoj, urz, klucz) == {"id": "p1", "typ": "odpowiedz", "ok": True}
    assert t.lista()[0]["powiadomienia"] is True
    zapisane = json.loads((tmp_path / "telefon.json").read_text())["urzadzenia"][urz]["push"]
    assert set(zapisane) == {"endpoint", "p256dh", "auth", "jezyk"}
    tylko_wlasciciel(tmp_path / "telefon.json")
    od_telefonu(t, pokoj, urz, klucz, {"id": "w1", "czas": teraz_ms(), "typ": "push_wylacz"})
    assert odpowiedzi(t, pokoj, urz, klucz, 3)[-1] == {"id": "w1", "typ": "odpowiedz", "ok": True}
    assert t.lista()[0]["powiadomienia"] is False
    assert "push" not in json.loads((tmp_path / "telefon.json").read_text())["urzadzenia"][urz]


def test_zla_subskrypcja_z_telefonu_jest_odrzucana_z_komunikatem(kamil):
    t, _ = kamil
    t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    zla = {"endpoint": "https://127.0.0.1/x", "keys": subskrypcja()["keys"]}
    od_telefonu(t, pokoj, urz, klucz, {"id": "p1", "czas": teraz_ms(), "typ": "push_wlacz", "subskrypcja": zla})
    odp = odpowiedzi(t, pokoj, urz, klucz, 1)[-1]
    assert odp["typ"] == "odpowiedz" and "blad" in odp and "ok" not in odp
    assert t.lista()[0]["powiadomienia"] is False


def test_po_skonczonym_zleceniu_idzie_powiadomienie_bez_tresci_zlecenia(kamil):
    t, _ = kamil
    push = t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    zlecenie_z_telefonu(t, pokoj, urz, klucz, ile=4)
    assert czekaj_na(lambda: push.wyslane)
    ((sub, tresc, pilne),) = push.wyslane
    assert sub["endpoint"].startswith("https://fcm.googleapis.com/")
    assert tresc == {"tytul": "OpenKamil", "tekst": "Kamil skończył", "rodzaj": "gotowe", "tag": "z1"}
    assert pilne is False
    tekst = json.dumps(tresc, ensure_ascii=False)
    assert "Kowalsk" not in tekst and "oferty" not in tekst and "Zrobione" not in tekst


def test_wyciszona_rozmowa_nie_wysyla_powiadomienia_na_telefon(kamil):
    class Ciche(telefon.Rozmowy):
        def wyciszona(self, zlecenie):
            return zlecenie == "z7"

    t, _ = kamil
    push = t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    t.rozmowy = Ciche()
    t._powiadom(urz, "z7.12", False)
    assert push.wyslane == []
    t._powiadom(urz, "z8.12", False)
    assert len(push.wyslane) == 1


def test_powiadomienie_idzie_w_jezyku_telefonu(kamil):
    t, _ = kamil
    push = t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz, jezyk="en")
    zlecenie_z_telefonu(t, pokoj, urz, klucz, ile=4)
    assert czekaj_na(lambda: push.wyslane)
    assert push.wyslane[0][1]["tekst"] == "Kamil is done"


def test_gdy_kamil_czeka_na_zgode_powiadomienie_tak_mowi(tmp_path, monkeypatch):
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    push = AtrapaPush()

    def wykonaj(tekst, historia, wybor=None, praca=None):
        return {
            "tekst": "Szkic gotowy",
            "dostawca": "claude",
            "ok": True,
            "szkice": [{"id": 7, "tresc": "Szanowny Panie Kowalski"}],
        }

    t = Telefony(tmp_path, "wss://p.test/p", "https://s.test/", wykonaj, lambda: [], push=push)
    t._ws = AtrapaPrzekaznika()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    zlecenie_z_telefonu(t, pokoj, urz, klucz, ile=4)
    assert czekaj_na(lambda: push.wyslane)
    ((_, tresc, pilne),) = push.wyslane
    assert tresc["tekst"] == "Kamil czeka na Twoją zgodę" and tresc["rodzaj"] == "zgoda" and pilne is True
    assert "Kowalsk" not in json.dumps(tresc, ensure_ascii=False)


def test_bez_wlaczonych_powiadomien_nic_nie_wychodzi(kamil):
    t, _ = kamil
    push = t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    zlecenie_z_telefonu(t, pokoj, urz, klucz)
    time.sleep(0.3)
    assert push.wyslane == []


def test_wygasla_subskrypcja_jest_usuwana_a_chwilowy_blad_ja_zostawia(kamil):
    t, _ = kamil
    push = t.push = AtrapaPush("blad")
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    zlecenie_z_telefonu(t, pokoj, urz, klucz, "z1", ile=4)
    assert czekaj_na(lambda: len(push.wyslane) == 1)
    time.sleep(0.2)
    assert t.lista()[0]["powiadomienia"] is True
    push.wynik = "wygasla"
    zlecenie_z_telefonu(t, pokoj, urz, klucz, "z2", ile=6)
    assert czekaj_na(lambda: t.lista()[0]["powiadomienia"] is False)
    zlecenie_z_telefonu(t, pokoj, urz, klucz, "z3", ile=8)
    time.sleep(0.3)
    assert len(push.wyslane) == 2  # po wygaśnięciu komputer już nie pyta usługi push


def test_awaria_wysylki_nie_psuje_zlecenia(kamil):
    t, _ = kamil

    class Zepsuty(AtrapaPush):
        def wyslij(self, *a, **k):
            raise RuntimeError("awaria")

    t.push = Zepsuty()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    zlecenie_z_telefonu(t, pokoj, urz, klucz, ile=4)
    time.sleep(0.2)
    assert t.lista()[0]["powiadomienia"] is True


def test_odlaczenie_telefonu_usuwa_jego_subskrypcje(kamil, tmp_path):
    t, _ = kamil
    t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    assert "endpoint" in (tmp_path / "telefon.json").read_text()
    assert t.odlacz(urz) is True
    assert "endpoint" not in (tmp_path / "telefon.json").read_text()


def test_usun_push_zostawia_parowanie(kamil, tmp_path):
    t, _ = kamil
    t.push = AtrapaPush()
    pokoj, urz, klucz = para(t.paruj()["adres"])
    wlacz_powiadomienia(t, pokoj, urz, klucz)
    assert t.usun_push() == 1 and t.usun_push() == 0
    assert [d["id"] for d in t.lista()] == [urz] and t.lista()[0]["powiadomienia"] is False
    assert "endpoint" not in (tmp_path / "telefon.json").read_text()


def test_kod_qr_skaluje_sie_do_okna(api):
    """Okno pokazuje kod w ramce o stałym rozmiarze: SVG ze stałym width/height było przycinane i nie dało się go odczytać."""
    svg = api.post("/ai/telefon", json={"nazwa": "Telefon"}, headers=H).json()["qr_svg"]
    znacznik = svg[: svg.index(">")]
    assert "viewBox=" in znacznik and "width=" not in znacznik and "height=" not in znacznik


def test_kolejna_wiadomosc_z_telefonu_w_trakcie_to_dopisek_do_tego_zlecenia(kamil):
    t, _ = kamil
    threading = __import__("threading")
    start, koniec = threading.Event(), threading.Event()
    dostal = {}

    def wykonaj(tekst, historia, wybor, praca):
        start.set()
        koniec.wait(5)
        dostal["dopiski"] = praca.sterowanie.odbierz()
        praca.sterowanie.do_tury(domknij=True)
        return {"tekst": "Gotowe", "dostawca": "claude", "ok": True}

    t.wykonaj = wykonaj
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(t, pokoj, urz, klucz, {"id": "z1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "zrób listę A"})
    assert start.wait(5)
    for id_, zlec, tekst in [("d1", "z1", "jednak listę B"), ("d2", "inne", "x"), ("d3", "z1", "  ")]:
        od_telefonu(
            t, pokoj, urz, klucz, {"id": id_, "czas": teraz_ms(), "typ": "dopisek", "zlecenie": zlec, "tekst": tekst}
        )
    odpowiedzi(t, pokoj, urz, klucz, 4)
    koniec.set()
    odp = odpowiedzi(t, pokoj, urz, klucz, 5)
    assert {o["id"]: o.get("ok") for o in odp if o["typ"] == "odpowiedz"} == {"d1": True, "d2": False, "d3": False}
    assert dostal["dopiski"] == ["jednak listę B"] and odp[-1]["typ"] == "wynik"
    # Po wyniku zlecenia już nie ma: telefon wysyła kolejną wiadomość jako nowe zlecenie.
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "d4", "czas": teraz_ms(), "typ": "dopisek", "zlecenie": "z1", "tekst": "x"}
    )
    assert odpowiedzi(t, pokoj, urz, klucz, 6)[-1] == {"id": "d4", "typ": "odpowiedz", "ok": False}


# --- ekrany aplikacji na telefonie (telefon_api.py) -------------------------------------------------------------------
def _ekrany(kamil, odpowiedz=None):
    """Komputer z atrapą własnego serwera: zapamiętuje, o co telefon naprawdę mógł zapytać."""
    t, _ = kamil
    pytania = []

    def api(metoda, sciezka, cialo, jezyk):
        pytania.append((metoda, sciezka, cialo, jezyk))
        return odpowiedz or telefon_api.Odpowiedz(200, b'[{"id": 1}]')

    t.api = api
    return t, para(t.paruj()["adres"]), pytania


def test_ekran_na_telefonie_dostaje_to_samo_co_okno_aplikacji(kamil):
    t, (pokoj, urz, klucz), pytania = _ekrany(kamil)
    czas = teraz_ms()
    od_telefonu(t, pokoj, urz, klucz, {"id": "p", "czas": czas, "typ": "ping"})
    assert odpowiedzi(t, pokoj, urz, klucz, 1)[0]["umie"] == ["api"]
    od_telefonu(
        t,
        pokoj,
        urz,
        klucz,
        {"id": "a", "czas": czas, "typ": "api", "metoda": "GET", "sciezka": "/rutyny", "jezyk": "en"},
    )
    assert odpowiedzi(t, pokoj, urz, klucz, 2)[1] == {
        "id": "a",
        "typ": "odpowiedz",
        "status": 200,
        "tresc": '[{"id": 1}]',
    }
    cialo = {"kiedy": "codziennie o 9"}
    zmiana = {"id": "b", "czas": czas, "typ": "api", "metoda": "POST", "sciezka": "/rutyny/7/zmien", "cialo": cialo}
    od_telefonu(t, pokoj, urz, klucz, zmiana)
    odpowiedzi(t, pokoj, urz, klucz, 3)
    assert pytania == [("GET", "/rutyny", None, "en"), ("POST", "/rutyny/7/zmien", cialo, "pl")]


@pytest.mark.parametrize(
    "metoda, sciezka",
    [
        ("GET", "/telefon"),
        ("POST", "/telefon"),
        ("DELETE", "/telefon/abc"),
        ("GET", "/poczta"),
        ("POST", "/email/skrzynka"),
        ("POST", "/telegram"),
        ("POST", "/claude/logowanie"),
        ("DELETE", "/claude"),
        ("GET", "/konta"),
        ("PUT", "/zgody/swoboda"),
        ("POST", "/dane/usun-moje"),
        ("POST", "/dane/wyloguj"),
        ("PUT", "/wspolne"),
        ("POST", "/bazy"),
        ("POST", "/drugi-komputer/kod"),
        ("POST", "/drugi-komputer/cyfry"),
        ("POST", "/drugi-komputer/polacz"),
        ("PUT", "/drugi-komputer/pytaj"),
        ("POST", "/drugi-komputer/zadania/" + "a" * 16 + "/zacznij"),
        ("GET", "/aplikacje"),
        ("GET", "/rutyny/wiadomosci"),
        ("POST", "/pliki/pokaz"),
        ("GET", "/pliki/pobierz?klucz=x"),
        ("GET", "/pamiec/../telefon"),
        ("GET", "/pamiec/%2e%2e/telefon"),
        ("GET", "/pamiec#x"),
        ("GET", "/pamiec\n"),
        ("GET", "//zly.pl/pamiec"),
        ("GET", "/pamiec?a=\r\nX: 1"),
        ("get", "/pamiec"),
        ("DELETE", "/pamiec/fakty/1/historia"),
        (None, "/pamiec"),
        ("GET", None),
    ],
)
def test_telefon_nie_dostaje_niczego_spoza_listy(kamil, metoda, sciezka):
    t, (pokoj, urz, klucz), pytania = _ekrany(kamil)
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "a", "czas": teraz_ms(), "typ": "api", "metoda": metoda, "sciezka": sciezka}
    )
    (odp,) = odpowiedzi(t, pokoj, urz, klucz, 1)
    assert odp["status"] == 403 and json.loads(odp["tresc"])["detail"] == telefon_api.TYLKO_NA_KOMPUTERZE
    assert odp["krok"] == "na_komputerze"  # okno na innym komputerze powie, na którym to zrobić
    assert not pytania


def test_zwykly_telefon_ma_panele_i_karte_klienta_ale_nie_listy():
    """Krok na karcie klienta odhacza się wierszem listy, choć samego ekranu list telefon bez serwera nie ma."""
    for metoda, sciezka in [
        ("GET", "/panele"),
        ("GET", "/panele/3?okres=2026-11&filtr=miasto%3AWroc%C5%82aw"),
        ("GET", "/panele/3/raport?rodzaj=pdf"),
        ("GET", "/klienci?dzis=2026-12-25"),
        ("GET", "/klienci/karta?nazwa=Nowak&dzis=2026-12-25"),
        ("POST", "/panele/3/odswiez"),
        ("POST", "/panele/3/usun"),
        ("POST", "/panele/3/przywroc"),
        ("POST", "/panele/3/cofnij"),
        ("POST", "/listy/3/wiersz"),
        ("POST", "/listy/3/cofnij"),
    ]:
        assert telefon_api.dozwolone(metoda, sciezka), (metoda, sciezka)
    for metoda, sciezka in [("GET", "/listy"), ("GET", "/listy/3"), ("POST", "/listy/3/usun"), ("POST", "/panele")]:
        assert not telefon_api.dozwolone(metoda, sciezka), (metoda, sciezka)


def test_kazde_zadanie_z_listy_ma_swoj_adres_na_serwerze():
    """Lista telefonu nie może się rozjechać z serwerem: każdy wzór pasuje do prawdziwego adresu tej samej metody."""
    from openkamil.app import api

    adresy = {(m, s) for s, metody in api.openapi()["paths"].items() for m in map(str.upper, metody)}
    podstaw = {
        "{id_}": "7",
        "{kanal}": "slack",
        "{klucz}": "abc",
        "{zid}": "z1",
        "{dostawca}": "claude",
        "{urzadzenie}": "a" * 16,
        "{urz}": "a" * 16,
        "{usluga}": "gmail",
        "{kalendarz}": "a" * 12,
        "{serwer}": "ollama",
    }
    # Te same nazwy parametrów, ale id w innym kształcie.
    osobne = {"/bazy/7": "/bazy/b" + "a" * 12, "/wiedza/uslugi/7": "/wiedza/uslugi/notion"}
    for metoda, wzory in [*telefon_api.DOZWOLONE.items(), *telefon_api.DOZWOLONE_NA_SERWERZE.items()]:
        jest = []
        for m, s in adresy:
            if m == metoda:
                s = s.removeprefix("/ai")
                for k, v in podstaw.items():
                    s = s.replace(k, v)
                for k, v in osobne.items():
                    s = s.replace(k, v)
                jest.append(s)
        for wzor in wzory:
            assert any(re.fullmatch(wzor, s) for s in jest), (metoda, wzor)


@pytest.fixture
def komputer(monkeypatch):
    """Cały serwer aplikacji (z zapisanymi rozmowami), do którego telefon dzwoni przez przekaźnik."""
    from openkamil.__main__ import migruj
    from openkamil.app import utworz_api

    migruj()
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    app = utworz_api()
    yield TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers=H)
    monkeypatch.setattr(telefon, "_telefony", None)


def _wynik(**kw):
    from types import SimpleNamespace

    pola = {
        "tekst": "Gotowe: 3 faktury.",
        "dostawca": "claude",
        "model": None,
        "ok": True,
        "szkice": (),
        "pliki": (),
        "projekty": (),
        "pamiec": (),
    }
    return SimpleNamespace(**{**pola, "prosby": (), "polacz_ponownie": None, "przerwanie": None, **kw})


def _watek_z_telefonu(id_: str, tekst: str, nr: int = 10) -> dict:
    msgs = [{"id": nr, "kto": "ty", "tekst": tekst}, {"id": nr + 1, "kto": "pracuje", "tekst": "Czytam…"}]
    return {"id": id_, "tytul": tekst, "status": "w-toku", "kanal": "aplikacja", "pilot": "x", "msgs": msgs}


def _zlec(t, para_, id_: str, tekst: str, nr: int = 10, **kw) -> None:
    tresc = {"id": f"{id_}.{nr + 1}", "czas": teraz_ms(), "typ": "zlecenie", "tekst": tekst, "zlecenie": id_}
    od_telefonu(t, *para_, {**tresc, "watek": _watek_z_telefonu(id_, tekst, nr), **kw})


def test_zlecenie_z_telefonu_jest_od_razu_w_rozmowach_na_komputerze_a_wynik_trafia_tam_sam(komputer, monkeypatch):
    import threading

    from openkamil import wykonawca

    pracuje, dalej, dostal = threading.Event(), threading.Event(), {}

    def wykonaj_tekst(tekst, historia, *a, **kw):
        dostal.update(kw)
        kw["postep"]("Czytam faktury")
        pracuje.set()
        assert dalej.wait(5)
        return _wynik()

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    para_ = para(t.paruj()["adres"])
    _zlec(t, para_, "z5", "Zestaw faktury", uwagi="Uwaga: skan.pdf nie doszedł.")
    assert pracuje.wait(5)
    # Okno na komputerze widzi rozmowę w trakcie pracy: treść, krok i to, że Kamil pracuje.
    (wpis,) = komputer.get("/ai/rozmowy/spis").json()["rozmowy"]
    assert wpis["id"] == "z5" and wpis["pracuje"] is True
    (r,) = komputer.get("/ai/rozmowy").json()
    assert [m["kto"] for m in r["dane"]["msgs"]] == ["ty", "pracuje"] and "pilot" not in r["dane"]
    assert komputer.get("/ai/zlecenie/z5/postep").json()["kroki"] == ["Czytam faktury"]
    assert komputer.post("/ai/zlecenia/z5/dopisek", json={"tekst": "Tylko grudzień"}).json() == {"ok": True}
    dalej.set()
    odpowiedzi(t, *para_, 3)
    (wpis,) = komputer.get("/ai/rozmowy/spis").json()["rozmowy"]
    dane = komputer.get("/ai/rozmowy").json()[0]["dane"]
    assert dane["status"] == "gotowe" and dane["msgs"][1]["kto"] == "kamil" and dane["msgs"][1]["id"] == 11
    assert dane["msgs"][1]["tekst"] == "Gotowe: 3 faktury.\n\nUwaga: skan.pdf nie doszedł."
    assert dane["msgs"][1]["przebieg"]["kroki"] == ["Czytam faktury"] and "dokoncz" not in dane["msgs"][1]
    assert dostal["aplikacja"] == "z5"


def test_nieudane_zlecenie_z_telefonu_nie_zostawia_wiecznego_pracuje(komputer, monkeypatch):
    from openkamil import wykonawca

    def wykonaj_tekst(*a, **kw):
        raise RuntimeError("padło")

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    para_ = para(t.paruj()["adres"])
    _zlec(t, para_, "z6", "Zestaw faktury")
    odpowiedzi(t, *para_, 2)
    dane = komputer.get("/ai/rozmowy").json()[0]["dane"]
    assert dane["status"] == "czeka" and dane["msgs"][1]["dokoncz"] is True
    assert dane["msgs"][1]["tekst"] == telefon.NIE_UDALO_SIE


def test_starszy_telefon_bez_rozmowy_dostaje_wynik_jak_dotad(komputer, monkeypatch):
    from openkamil import wykonawca

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", lambda *a, **kw: _wynik())
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    para_ = para(t.paruj()["adres"])
    _zlec(t, para_, "z7", "Zestaw faktury", watek=None)
    assert odpowiedzi(t, *para_, 2)[-1]["tekst"] == "Gotowe: 3 faktury."
    assert komputer.get("/ai/rozmowy").json() == []


@pytest.mark.parametrize("w_rozmowie", [True, False])
def test_bez_konta_ai_kamil_obiecuje_powrot_tylko_gdy_okno_do_tego_wroci(komputer, monkeypatch, w_rozmowie):
    from openkamil import wykonawca
    from openkamil.przerwanie import LOGOWANIE, Przerwanie

    def bez_konta(*a, **kw):
        p = Przerwanie(LOGOWANIE, "Claude")
        return _wynik(tekst=p.tekst_bez_kolejki(), ok=False, przerwanie=p, polacz_ponownie="claude/jan")

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", bez_konta)
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    para_ = para(t.paruj()["adres"])
    _zlec(t, para_, "z8", "Zestaw faktury", **({} if w_rozmowie else {"watek": None}))
    tekst = odpowiedzi(t, *para_, 2)[-1]["tekst"]
    assert ("wrócę do tego sam" in tekst) is w_rozmowie and ("napisz „dokończ”" in tekst) is not w_rozmowie
    if w_rozmowie:  # po tym okno na komputerze poznaje, do czego wrócić po połączeniu konta
        m = komputer.get("/ai/rozmowy").json()[0]["dane"]["msgs"][1]
        assert m["tekst"] == tekst and m["polacz"] == "claude/jan" and m["czekaNaKonto"] and m["dokoncz"]


def test_pliki_rozmowy_z_telefonu_sprzed_wspolnych_rozmow_zostaja_przy_niej():
    from openkamil import pliki_zlecen

    dawny = ustawienia().katalog_danych / pliki_zlecen.KATALOG / "telefon-ab12-z99" / "wejscie"
    dawny.mkdir(parents=True)
    assert pliki_zlecen.katalog_zlecenia("z99") == dawny.parent
    assert pliki_zlecen.katalog_zlecenia("z98").name == "z98"


def test_stara_zmiana_z_telefonu_nie_jest_wykonywana_a_odczyt_tak(kamil):
    t, (pokoj, urz, klucz), pytania = _ekrany(kamil)
    dawno = teraz_ms() - 11 * 60 * 1000
    zmiana = {"id": "a", "czas": dawno, "typ": "api", "metoda": "DELETE", "sciezka": "/rutyny/3", "jezyk": "en"}
    od_telefonu(t, pokoj, urz, klucz, zmiana)
    (odp,) = odpowiedzi(t, pokoj, urz, klucz, 1)
    assert odp["status"] == 409 and "took too long" in json.loads(odp["tresc"])["detail"]
    od_telefonu(t, pokoj, urz, klucz, {**zmiana, "id": "b", "metoda": "GET", "sciezka": "/rutyny"})
    assert odpowiedzi(t, pokoj, urz, klucz, 2)[1]["status"] == 200
    assert [p[:2] for p in pytania] == [("GET", "/rutyny")]


def test_duza_odpowiedz_ekranu_dociera_w_calosci_kawalkami(kamil):
    calosc = json.dumps([{"nazwa": f"Umowa żółta {i}.pdf"} for i in range(12_000)], ensure_ascii=False).encode()
    t, (pokoj, urz, klucz), _ = _ekrany(kamil, telefon_api.Odpowiedz(200, calosc))
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "a", "czas": teraz_ms(), "typ": "api", "metoda": "GET", "sciezka": "/pliki"}
    )
    odp = odpowiedzi(t, pokoj, urz, klucz, 1)[0]
    assert odp["status"] == 200 and odp["rozmiar"] == len(calosc) and "tresc" not in odp
    zebrane, nr = _z_b64(odp["kawalek"]), 1
    while len(zebrane) < odp["rozmiar"]:
        nr += 1
        dalej = {"id": f"d{nr}", "czas": teraz_ms(), "typ": "api_dalej", "czesc": "a", "od": len(zebrane)}
        od_telefonu(t, pokoj, urz, klucz, dalej)
        zebrane += _z_b64(odpowiedzi(t, pokoj, urz, klucz, nr)[nr - 1]["kawalek"])
    assert zebrane == calosc and nr > 2
    assert not t._odpowiedzi  # po ostatniej części pamięć jest wolna
    od_telefonu(t, pokoj, urz, klucz, {"id": "x", "czas": teraz_ms(), "typ": "api_dalej", "czesc": "a", "od": 0})
    assert "jeszcze raz" in odpowiedzi(t, pokoj, urz, klucz, nr + 1)[nr]["blad"]
    assert all(len(w["dane"]) < 256 * 1024 for w in t._ws.wyslane)  # limit przekaźnika


def test_odlaczony_telefon_zostawia_po_sobie_wolna_pamiec(kamil):
    t, (pokoj, urz, klucz), _ = _ekrany(kamil, telefon_api.Odpowiedz(200, b'"' + b"a" * 400_000 + b'"'))
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "a", "czas": teraz_ms(), "typ": "api", "metoda": "GET", "sciezka": "/pliki"}
    )
    odpowiedzi(t, pokoj, urz, klucz, 1)
    assert t._odpowiedzi
    t.odlacz(urz)
    assert not t._odpowiedzi


def test_serwer_zespolu_nie_daje_telefonowi_ekranow(kamil):
    t, _ = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    od_telefonu(t, pokoj, urz, klucz, {"id": "p", "czas": teraz_ms(), "typ": "ping"})
    assert odpowiedzi(t, pokoj, urz, klucz, 1)[0]["umie"] == []
    od_telefonu(
        t, pokoj, urz, klucz, {"id": "a", "czas": teraz_ms(), "typ": "api", "metoda": "GET", "sciezka": "/pamiec"}
    )
    assert odpowiedzi(t, pokoj, urz, klucz, 2)[1]["status"] == 403


def test_komputer_bez_wlasnego_adresu_mowi_o_tym_zamiast_ciszy(monkeypatch):
    from openkamil import narzedzia

    monkeypatch.setattr(narzedzia, "_adres", None)
    assert telefon_api.zapytaj_siebie("GET", "/pamiec", None, "pl").status == 503
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:9")  # nikt tam nie słucha
    odp = telefon_api.zapytaj_siebie("GET", "/pamiec", None, "en")
    assert odp.status == 503 and "didn’t respond" in json.loads(odp.tresc)["detail"]


def test_dluga_wiadomosc_z_telefonu_nie_jest_ucinana(kamil):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    umowa = "Paragraf. " * 2000 + "Koniec umowy."
    zlec = {"typ": "zlecenie", "tekst": umowa, "historia": [{"kto": "ty", "tekst": umowa}]}
    od_telefonu(t, pokoj, urz, klucz, {"id": "z1", "czas": teraz_ms(), **zlec})
    odpowiedzi(t, pokoj, urz, klucz, 2)
    assert zlecenia == [(umowa, f"[Ty] {umowa}")]


def test_zlecenie_sprzed_usuniecia_danych_dostaje_odpowiedz_zamiast_pracy(kamil, monkeypatch):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])

    class R(telefon.Rozmowy):
        def po_usunieciu_danych(self, tekst, t):
            return None if tekst == "stare" else {**t, "historia": []}

        def przyjmij(self, *a):
            return None

    monkeypatch.setattr(t, "rozmowy", R())
    historia = [{"kto": "ty", "tekst": "usunięte"}]
    zlecenie = {"czas": teraz_ms(), "typ": "zlecenie", "historia": historia}
    od_telefonu(t, pokoj, urz, klucz, {**zlecenie, "id": "a", "tekst": "stare", "jezyk": "en"})
    (odp,) = odpowiedzi(t, pokoj, urz, klucz, 1)
    assert (odp["typ"], odp["id"], odp["ok"]) == ("wynik", "a", False) and "send it again" in odp["tekst"]
    od_telefonu(t, pokoj, urz, klucz, {**zlecenie, "id": "b", "tekst": "nowe"})
    odpowiedzi(t, pokoj, urz, klucz, 3)
    assert zlecenia == [("nowe", "")]
