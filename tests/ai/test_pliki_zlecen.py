"""Pliki dołączone do zlecenia w oknie aplikacji docierają do Kamila (ta sama droga co pliki z wątku w Slacku)."""

import json
import tempfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import fake_adapter, new_store
from test_wykonawca import zaloguj

from openkamil import pliki_zlecen
from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import LogowanieAi
from openkamil.config import ustawienia

H = {"X-OpenKamil": "1"}
CSV = b"numer,brutto\nF1,10.00\nF2,24.60\n"


@pytest.fixture
def srodowisko():
    store = new_store()
    u = LogowanieAi(store, {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    with tempfile.TemporaryDirectory(prefix="kamil-praca-") as d:
        yield c, u, Path(d)
    u.zamknij()


def wgraj(c, zid, nazwa, tresc, naglowki=H):
    return c.post(
        f"/ai/zlecenia/{zid}/pliki",
        params={"nazwa": nazwa},
        content=tresc,
        headers={**naglowki, "Content-Type": "application/octet-stream"},
    )


def test_plik_z_aplikacji_laduje_w_katalogu_zlecenia(srodowisko):
    c, _, _ = srodowisko
    r = wgraj(c, "z-1", "faktury listopad.csv", CSV)
    assert r.status_code == 200, r.text
    w = r.json()
    assert (w["nazwa"], w["rozmiar"]) == ("faktury listopad.csv", len(CSV))
    # Z rozmowy da się otworzyć własny plik: klucz prowadzi do tej samej treści.
    assert c.get("/ai/pliki/pobierz", params={"klucz": w["klucz"]}).content == CSV
    p = ustawienia().katalog_danych / "zlecenia-aplikacji" / "z-1" / "wejscie" / "faktury listopad.csv"
    assert p.read_bytes() == CSV
    assert pliki_zlecen.wejscie("z-1") == p.parent
    assert pliki_zlecen.wejscie("z-2") is None and pliki_zlecen.wejscie(None) is None


def test_ta_sama_nazwa_drugi_raz_nie_nadpisuje(srodowisko):
    c, _, _ = srodowisko
    assert wgraj(c, "z-1", "a.csv", CSV).json()["nazwa"] == "a.csv"
    druga = wgraj(c, "z-1", "a.csv", b"x\n1\n").json()["nazwa"]
    assert druga != "a.csv" and druga.endswith(".csv")
    assert len(list(pliki_zlecen.katalog_wejscia("z-1").iterdir())) == 2


def test_ten_sam_plik_drugi_raz_nie_robi_kopii_i_nie_zajmuje_limitu(srodowisko, monkeypatch):
    c, _, _ = srodowisko
    monkeypatch.setattr(pliki_zlecen, "MAX_PLIKOW", 2)
    inna = b"x\n1\n"
    assert wgraj(c, "z-1", "a.csv", CSV).json()["nazwa"] == "a.csv"
    druga = wgraj(c, "z-1", "a.csv", inna).json()["nazwa"]
    # Katalog jest pełny, a oba pliki dają się dołączyć jeszcze raz: pod nazwą od człowieka i pod nazwą z „Plików”.
    for nazwa, tresc, zapisany in [("a.csv", CSV, "a.csv"), ("a.csv", inna, druga), (druga, inna, druga)]:
        r = wgraj(c, "z-1", nazwa, tresc)
        assert r.status_code == 200 and r.json()["nazwa"] == zapisany
    assert {p.name for p in pliki_zlecen.katalog_wejscia("z-1").iterdir()} == {"a.csv", druga}


def test_nazwa_nie_wychodzi_poza_katalog_zlecenia(srodowisko):
    c, _, _ = srodowisko
    r = wgraj(c, "z-1", "../../../etc/zly.csv", CSV)
    assert r.status_code == 200
    k = pliki_zlecen.katalog_wejscia("z-1")
    assert [p.name for p in k.iterdir()] == [r.json()["nazwa"]]
    assert not (ustawienia().katalog_danych / "zly.csv").exists()


def test_aplikacja_przyjmuje_kazdy_rodzaj_pliku_jak_slack(srodowisko):
    c, _, _ = srodowisko
    for nazwa in ("faktura.xml", "paczka.zip", "stary.xls", "rysunek.dwg", "bez końcówki"):
        assert wgraj(c, "z-1", nazwa, b"MZ").status_code == 200, nazwa
    assert len(list(pliki_zlecen.wejscie("z-1").iterdir())) == 5


def test_zdjecie_z_aplikacji_kamil_przyjmuje(srodowisko):
    c, _, _ = srodowisko
    for nazwa in ("zrzut ekranu.png", "IMG_0001.HEIC", "paragon.jpg"):
        assert wgraj(c, "z-1", nazwa, b"\xff\xd8\xff").status_code == 200, nazwa
    assert len(list(pliki_zlecen.wejscie("z-1").iterdir())) == 3


def test_za_duzy_i_pusty_plik(srodowisko, monkeypatch):
    from openkamil import pliki as pl

    c, _, _ = srodowisko
    monkeypatch.setattr(pl, "MAX_Z_ROZMOWY", 10)
    r = wgraj(c, "z-1", "duzy.csv", b"x" * 11)
    assert r.status_code == 413 and "Zostaw go na komputerze" in r.json()["detail"]
    assert wgraj(c, "z-1", "pusty.csv", b"").status_code == 400


def test_limit_plikow_w_zleceniu(srodowisko, monkeypatch):
    c, _, _ = srodowisko
    monkeypatch.setattr(pliki_zlecen, "MAX_PLIKOW", 2)
    assert wgraj(c, "z-1", "a.csv", CSV).status_code == 200
    assert wgraj(c, "z-1", "b.csv", CSV).status_code == 200
    r = wgraj(c, "z-1", "c.csv", CSV)
    assert r.status_code == 413 and "c.csv" in r.json()["detail"]


def test_zly_identyfikator_zlecenia(srodowisko):
    c, _, _ = srodowisko
    assert wgraj(c, "..%2F..", "a.csv", CSV).status_code in (404, 422)
    assert wgraj(c, "a" * 65, "a.csv", CSV).status_code == 422
    assert c.post("/ai/zlecenie", json={"tekst": "x", "zlecenie": "../x"}, headers=H).status_code == 422


def test_bez_naglowka_aplikacji_nie_przyjmuje_pliku(srodowisko):
    c, _, _ = srodowisko
    assert wgraj(c, "z-1", "a.csv", CSV, naglowki={}).status_code == 403
    r = wgraj(c, "z-1", "a.csv", CSV, naglowki={**H, "Origin": "https://zla.example"})
    assert r.status_code == 403
    assert pliki_zlecen.wejscie("z-1") is None


def test_kamil_widzi_plik_dolaczony_w_aplikacji(srodowisko, monkeypatch):
    """Cała droga z aplikacji: plik na serwer, potem zlecenie z jego id; model dostaje załącznik w kontekście,
    a narzędzia Kamila (czytaj) dostają katalog wejścia zlecenia."""
    from openkamil import narzedzia
    from openkamil.__main__ import migruj

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    assert wgraj(c, "z-9", "faktury.csv", CSV).status_code == 200
    otworz = narzedzia.otworz
    sesje = []

    def otworz_i_zapamietaj(*a, **kw):
        token, praca = otworz(*a, **kw)
        sesje.append(praca)
        return token, praca

    monkeypatch.setattr(narzedzia, "otworz", otworz_i_zapamietaj)
    zrzut = d / "zrzut.json"
    r = c.post("/ai/zlecenie", json={"tekst": f"DUMPENV:{zrzut}", "zlecenie": "z-9"}, headers=H)
    assert r.status_code == 200 and r.json()["ok"], r.text
    # Okno aplikacji przyjmuje dopiski w trakcie, więc polecenie idzie na wejście programu, nie w argumentach.
    assert "Pliki z tej wiadomości: faktury.csv" in json.loads(zrzut.read_text())["prompt"]
    assert sesje[0].wejscie == pliki_zlecen.katalog_wejscia("z-9")
    assert (sesje[0].wejscie / "faktury.csv").read_bytes() == CSV


def test_zlecenie_bez_plikow_nie_ma_zalacznikow(srodowisko, monkeypatch):
    from openkamil.wykonawca import Wynik

    c, _, _ = srodowisko
    dostal = {}

    def atrapa(*a, **kw):
        dostal.update(kw)
        return Wynik("Gotowe.")

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", atrapa)
    assert c.post("/ai/zlecenie", json={"tekst": "x", "zlecenie": "z-pusty"}, headers=H).status_code == 200
    assert dostal["zalaczniki"] is None


def test_gotowa_odpowiedz_dochodzi_gdy_baza_nie_odda_zgod(srodowisko, monkeypatch):
    """Praca już się skończyła, więc kłopot z odczytem przycisków pod odpowiedzią nie może zabrać samej odpowiedzi."""
    from sqlalchemy.exc import OperationalError

    from openkamil import zakres
    from openkamil.wykonawca import Wynik

    def zajeta(*_a):
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(zakres, "w_rozmowie", zajeta)
    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", lambda *a, **kw: Wynik("Faktura gotowa."))
    r = srodowisko[0].post("/ai/zlecenie", json={"tekst": "x", "zlecenie": "z-zajeta"}, headers=H)
    assert r.status_code == 200 and (r.json()["tekst"], r.json()["zadania"]) == ("Faktura gotowa.", [])


# ---------- Pliki od Kamila: kafelek pod odpowiedzią i ekran „Pliki” ----------


def _plik_kamila(nazwa="Zestawienie.xlsx", tresc=b"PK\x03\x04xlsx"):
    k = ustawienia().katalog_danych / "pliki" / "20261216-101500-abcd1234"
    k.mkdir(parents=True, exist_ok=True)
    (k / nazwa).write_bytes(tresc)
    return k / nazwa


def test_odpowiedz_kamila_podaje_gotowe_pliki(srodowisko, monkeypatch):
    from openkamil.wykonawca import Wynik

    c, _, _ = srodowisko
    p = _plik_kamila()
    obcy = ustawienia().katalog_danych.parent / "poza.txt"
    obcy.write_text("x")
    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", lambda *a, **kw: Wynik("Gotowe.", pliki=(p, obcy)))
    r = c.post("/ai/zlecenie", json={"tekst": "zrób zestawienie"}, headers=H)
    assert r.status_code == 200, r.text
    [pl] = r.json()["pliki"]
    assert pl["klucz"] == "pliki/20261216-101500-abcd1234/Zestawienie.xlsx"
    assert pl["nazwa"] == "Zestawienie.xlsx" and pl["rozmiar"] == p.stat().st_size and pl["od"] == "kamil"


def test_ekran_pliki_pokazuje_tylko_prawdziwe_pliki(srodowisko):
    c, _, _ = srodowisko
    assert c.get("/ai/pliki").json() == []  # pusto: bez przykładowych plików
    _plik_kamila()
    assert wgraj(c, "z-7", "faktury.csv", CSV).status_code == 200
    (ustawienia().katalog_danych / "pliki" / ".ukryty").mkdir(parents=True, exist_ok=True)
    lista = {p["nazwa"]: p for p in c.get("/ai/pliki").json()}
    assert set(lista) == {"Zestawienie.xlsx", "faktury.csv"}
    assert lista["faktury.csv"]["od"] == "ty" and lista["faktury.csv"]["zlecenie"] == "z-7"
    assert lista["Zestawienie.xlsx"]["od"] == "kamil" and lista["Zestawienie.xlsx"]["zlecenie"] is None


def test_pobierz_oddaje_plik_jako_zalacznik(srodowisko):
    c, _, _ = srodowisko
    _plik_kamila(tresc=b"tresc pliku")
    r = c.get("/ai/pliki/pobierz", params={"klucz": "pliki/20261216-101500-abcd1234/Zestawienie.xlsx"})
    assert r.status_code == 200 and r.content == b"tresc pliku"
    assert (
        r.headers["content-disposition"].startswith("attachment")
        and "Zestawienie.xlsx" in r.headers["content-disposition"]
    )


@pytest.mark.parametrize(
    "klucz",
    [
        "pliki/../openkamil.db",
        "../poza.txt",
        "/etc/passwd",
        "openkamil.db",
        "pliki/20261216-101500-abcd1234/nie-ma.xlsx",
        "pliki/20261216-101500-abcd1234",
        "pliki\\..\\openkamil.db",
    ],
)
def test_pobierz_nie_wychodzi_poza_pliki_zlecen(srodowisko, klucz):
    c, _, _ = srodowisko
    _plik_kamila()
    d = ustawienia().katalog_danych
    (d / "openkamil.db").write_text("baza")
    (d.parent / "poza.txt").write_text("x")
    assert c.get("/ai/pliki/pobierz", params={"klucz": klucz}).status_code == 404
    assert c.post("/ai/pliki/pokaz", json={"klucz": klucz}, headers=H).status_code == 404


@pytest.mark.parametrize(
    "notatka", [".przepis/kroki.json", ".PRZEPIS/kroki.json", ".oddane/rozmowa.json", ".robocze/a/x.py"]
)
def test_notatki_obok_wynikow_nie_wychodza_nawet_po_dokladnym_kluczu(srodowisko, notatka):
    """W `.przepis` są argumenty narzędzi, więc treść maili i umów, z których Kamil zrobił plik."""
    c, _, _ = srodowisko
    k = _plik_kamila().parent
    (k / notatka).parent.mkdir(parents=True)
    (k / notatka).write_text("{}")
    klucz = f"pliki/{k.name}/{notatka}"
    assert c.get("/ai/pliki/pobierz", params={"klucz": klucz}).status_code == 404
    assert c.post("/ai/pliki/pokaz", json={"klucz": klucz}, headers=H).status_code == 404
    assert pliki_zlecen.opis(k / notatka) is None
    assert [p["nazwa"] for p in c.get("/ai/pliki").json()] == ["Zestawienie.xlsx"]


def test_dowiazanie_na_zewnatrz_nie_jest_plikiem_zlecenia(srodowisko):
    c, _, _ = srodowisko
    k = _plik_kamila().parent
    (ustawienia().katalog_danych / "openkamil.db").write_text("baza")
    (k / "baza.xlsx").symlink_to(ustawienia().katalog_danych / "openkamil.db")
    assert c.get("/ai/pliki/pobierz", params={"klucz": f"pliki/{k.name}/baza.xlsx"}).status_code == 404
    assert "baza.xlsx" not in {p["nazwa"] for p in c.get("/ai/pliki").json()}


def test_pokaz_w_folderze_otwiera_finder_z_zaznaczonym_plikiem(srodowisko, monkeypatch):
    c, _, _ = srodowisko
    p = _plik_kamila()
    wolano = []
    monkeypatch.setattr(pliki_zlecen.subprocess, "Popen", lambda argv, **kw: wolano.append(argv))
    monkeypatch.setattr(pliki_zlecen.sys, "platform", "darwin")
    r = c.post("/ai/pliki/pokaz", json={"klucz": "pliki/20261216-101500-abcd1234/Zestawienie.xlsx"}, headers=H)
    assert r.status_code == 204, r.text
    assert wolano == [["/usr/bin/open", "-R", str(p)]]


def test_pliki_tylko_z_okna_aplikacji(srodowisko):
    c, _, _ = srodowisko
    _plik_kamila()
    obca = {**H, "Origin": "https://openkamil.com"}
    assert c.get("/ai/pliki", headers=obca).status_code == 403
    assert c.get("/ai/pliki/pobierz", params={"klucz": "pliki/x/y"}, headers=obca).status_code == 403
    assert (
        c.post("/ai/pliki/pokaz", json={"klucz": "pliki/x/y"}, headers={"Origin": "http://127.0.0.1:47615"}).status_code
        == 403
    )
