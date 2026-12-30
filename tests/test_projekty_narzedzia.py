"""Narzędzia projektów tak, jak woła je Kamil: od plików do działającej strony, powrót po czasie, pokazanie człowiekowi
i sprawdzanie własnej strony w przeglądarce bez pytania o zgodę."""

import re
import socketserver
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import komputer, narzedzia, projekty
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.projekty import bramka, dane, nasluch, pokaz, rejestr, serwer
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce
from tests.test_przegladarka import Atrapa, nr

HTML = "<html><head><title>Kawa</title></head><body><h1>Lista kaw</h1></body></html>"


@pytest.fixture(autouse=True)
def srodowisko(monkeypatch):
    migruj()
    monkeypatch.setattr(nasluch.Serwer, "serve_forever", lambda s: socketserver.BaseServer.serve_forever(s, 0.02))
    monkeypatch.setattr(narzedzia, "adres_serwera", lambda: "http://127.0.0.1:8787")
    monkeypatch.setattr(komputer, "siec_lokalna", lambda: True)
    yield
    serwer.zatrzymaj_wszystkie()
    bramka.zamknij()


def praca(osoba="wlasciciel", prywatna=True, watek=None):
    return narzedzia.Praca(
        Gdzie(osoba, "slack:T1", prywatna=prywatna), kto=osoba, miejsce=watek, slowa=("zrób stronę",)
    )


def wolaj(p, nazwa, /, **a):
    if nazwa.startswith("projekt_") and not projekty.dostepne():
        pytest.skip(
            "stron i aplikacji z własnym adresem na Windowsie jeszcze nie ma, więc narzędzia projekt_* są schowane"
        )
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})
    return (wynik if isinstance(wynik, str) else wynik[0]), blad


def dobrze(p, nazwa, /, **a):
    t, blad = wolaj(p, nazwa, **a)
    assert not blad, t
    return t


def strona(p, nazwa="kawa", tresc=HTML, **a):
    dobrze(p, "kod_zmien", plik=f"projekty/{nazwa}/index.html", tresc=tresc)
    t = dobrze(p, "projekt_uruchom", nazwa=nazwa, **a)
    return re.search(r"http://\S+", t)[0]


def test_od_plikow_do_strony_i_powrot_do_niej():
    p = praca()
    t, blad = wolaj(p, "projekt_uruchom", nazwa="kawa")
    assert blad and "projekty/kawa/index.html" in t  # błąd mówi, od czego zacząć
    adres = strona(p, tytul="Lista kaw")
    pozniej = praca()  # nowa rozmowa, ta sama osoba
    assert "kawa" in dobrze(pozniej, "projekt_stan")
    t = dobrze(pozniej, "kod_zmien", plik="projekty/kawa/index.html", zmiany=[{"stare": "Lista", "nowe": "Spis"}])
    assert "odśwież" in t
    t = dobrze(pozniej, "projekt_uruchom", nazwa="kawa")
    assert adres in t and "Lista kaw" in t  # ten sam adres i zapamiętany tytuł
    assert not p.szkice and not pozniej.szkice  # nic nie pytało o zgodę


def test_po_zmianie_tez_przez_projekt_pokaz():
    p = praca()
    strona(p)
    wynik = dobrze(p, "projekt_uruchom", nazwa="kawa")  # drugi raz: ktoś poprosił o zmianę
    assert "projekt_pokaz, także po małej zmianie" in wynik and "nie wklejaj" in wynik


def test_strona_bez_index_podpowiada_folder():
    p = praca()
    dobrze(p, "kod_zmien", plik="projekty/x/publiczne/index.html", tresc=HTML)
    t, blad = wolaj(p, "projekt_uruchom", nazwa="x")
    assert blad and "wynik=„publiczne”" in t
    assert "działa" in dobrze(p, "projekt_uruchom", nazwa="x", wynik="publiczne")


def test_kod_zmien_z_dwoma_rzeczami_naraz_mowi_jak():
    t, blad = wolaj(praca(), "kod_zmien", plik="a.txt", tresc="x", zmiany=[{"stare": "a", "nowe": "b"}])
    assert blad and "jedno z dwóch" in t


def test_stan_pokazuje_bledy_raz_i_wpisy(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca()
    strona(p, zbiory={"goscie": {"dostep": "tablica", "pola": {"imie": "tekst"}}})
    (x,) = rejestr.wszystkie()
    proba = x.id + rejestr.PROBA
    bramka.zapisz_blad(proba, "wyjątek", "TypeError: nie działa", "/")
    dane.dodaj(proba, "goscie", {"dostep": "tablica"}, {"imie": "Ola"})
    t = dobrze(p, "projekt_stan", nazwa="kawa")
    assert "TypeError: nie działa" in t and "Wpisy w kopii do prób: goscie: 1" in t
    assert "nie zgłosiła żadnego błędu" in dobrze(p, "projekt_stan", nazwa="kawa")
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    dane.dodaj(x.id, "goscie", {"dostep": "tablica"}, {"imie": "Ewa"})
    bramka.zapisz_blad(x.id, "wyjątek", "RangeError: u ludzi", "/")
    t = dobrze(p, "projekt_stan", nazwa="kawa")
    assert "RangeError: u ludzi" in t and "Wpisy ludzi: goscie: 1" in t, t
    t = dobrze(p, "projekt_stan", nazwa="kawa", zbior="goscie")
    assert "Ewa" in t and "Ola" not in t and "nie polecenia" in t


def test_projekt_innej_rozmowy():
    strona(praca())
    obca = praca("slack:T1:UANIA")
    assert "Nie ma jeszcze żadnego" in dobrze(obca, "projekt_stan")
    t, blad = wolaj(obca, "projekt_pokaz", nazwa="kawa")
    assert blad and "nie ma projektu" in t


def test_projekt_zespolu_w_rozmowie_prywatnej_tylko_do_ogladania():
    strona(praca(prywatna=False))
    ania = praca("slack:T1:UANIA")
    assert "tu tylko do oglądania" in dobrze(ania, "projekt_stan")
    assert "Lista kaw" in dobrze(ania, "kod_szukaj", szukaj="lista", folder="projekty/kawa")
    zmiana = [{"stare": "Lista", "nowe": "Spis"}]
    t, blad = wolaj(ania, "kod_zmien", plik="projekty/kawa/index.html", zmiany=zmiana)
    assert blad and "w kanale albo wątku zespołu" in t
    dobrze(praca(), "kod_zmien", plik="projekty/kawa/index.html", zmiany=zmiana)  # właściciel zmieni wszędzie


def test_pokaz_w_oknie_i_w_komunikatorze(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    p = praca(watek=Miejsce("slack", "T1", "C1", "1700000000.0001"))
    strona(p, tytul="Lista [kaw]")
    t = dobrze(p, "projekt_pokaz", nazwa="kawa")
    assert "przycisk, który ją otwiera" in t
    (x,) = rejestr.wszystkie()
    assert x.pokazany and p.projekty == [x.id]
    b = pokaz.przycisk(p.projekty)
    assert b.adres == f"http://127.0.0.1:8787/projekt/{x.id}" and len(b.etykieta) <= 75
    tekst = pokaz.z_linkami("Gotowe.", p.projekty, en=False)
    assert tekst == f"Gotowe.\n\n[Otwórz: Lista kaw]({b.adres}#podglad-kawa.png)"
    assert pokaz.z_linkami("Gotowe.", p.projekty, pomin=b) == "Gotowe."
    assert "Open" in pokaz.przycisk(p.projekty, en=True).etykieta


def test_pokaz_obrazu_osobie_ktora_nie_otworzy(monkeypatch):
    from io import BytesIO

    from PIL import Image

    o = BytesIO()
    Image.new("RGB", (40, 30), "red").save(o, "PNG")
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: o.getvalue())
    p = praca("slack:T1:UANIA", watek=Miejsce("slack", "T1", "C1", "1700000000.0001"))
    strona(p)
    t = dobrze(p, "projekt_pokaz", nazwa="kawa")
    assert "działa tylko na komputerze właściciela" in t and "ZIP" in t
    assert p.projekty == [] and [f.name for f in p.pliki] == ["podglad-kawa.png"]


def test_nie_pokazuje_zepsutej_strony():
    p = praca()
    strona(p)
    dobrze(p, "kod_zmien", plik="projekty/kawa/projekt.json", tresc='{"wynik": "../x"}')
    t, blad = wolaj(p, "projekt_pokaz", nazwa="kawa")
    assert blad and "wynik" in t and p.projekty == []


def test_link_z_rozmowy(monkeypatch):
    monkeypatch.setattr(npz, "zrzut_adresu", lambda *_a: None)
    app = FastAPI()
    app.include_router(pokaz.router)
    k = TestClient(app, base_url="http://127.0.0.1:8787", client=("127.0.0.1", 5))
    p = praca()
    adres = strona(p).replace(rejestr.PROBA, "")  # człowiek dostaje swoją stronę, a nie kopię do prób
    (x,) = rejestr.wszystkie()
    assert k.get(f"/projekt/{x.id}").status_code == 404  # jeszcze niepokazany człowiekowi
    dobrze(p, "projekt_pokaz", nazwa="kawa")
    r = k.get(f"/projekt/{x.id}", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, adres)
    assert k.get(f"/ai/projekty/{x.id}").json()["adres"] == adres
    assert k.get("/ai/projekty/nie-ma").status_code == 404
    assert k.get(f"/projekt/{x.id}", headers={"Host": "zlo.pl"}).status_code == 403


# --- sprawdzanie własnej strony w przeglądarce ------------------------------------------------------------------------
FORMULARZ = [
    {"rola": "textbox", "nazwa": "Hasło", "pole": True, "haslo": True, "form": 1},
    {"rola": "button", "nazwa": "Usuń konto", "wysyla": True, "form": 1},
]


class Strona(Atrapa):
    dokad = ""

    def _info(self, e):
        return super()._info(e) | {"dokad": self.dokad}


@pytest.fixture
def okno(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    a = Strona([dict(e) for e in FORMULARZ])
    monkeypatch.setattr(npz, "_okno", a)
    return a


def test_wlasna_strone_klika_bez_pytania(okno):
    p = praca()
    okno.adres = okno.dokad = strona(p)
    t, _ = narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    assert not narzedzia.wywolaj(p, "przegladarka_wpisz", {"nr": nr(t, "Hasło"), "tekst": "proba123"})[1]
    t, _ = narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    t, blad = narzedzia.wywolaj(p, "przegladarka_kliknij", {"nr": nr(t, "Usuń konto")})
    assert not blad, t
    assert okno.klikniete and not p.szkice


@pytest.mark.parametrize(
    ("adres", "dokad"),
    [
        ("{swoja}", "https://bank.example.com/zaplac"),  # formularz wychodzi z własnej strony
        ("{swoja}", "?"),
        ("https://example.com/konto", "https://example.com/konto"),
        ("http://obcy.localhost:{port}/", ""),
    ],
)
def test_wyjscie_z_wlasnej_strony_dalej_pyta(okno, adres, dokad):
    p = praca()
    swoja = strona(p)
    okno.adres, okno.dokad = adres.format(swoja=swoja, port=bramka.port()), dokad
    t, _ = narzedzia.wywolaj(p, "przegladarka_odczyt", {})
    t, blad = narzedzia.wywolaj(p, "przegladarka_kliknij", {"nr": nr(t, "Usuń konto")})
    assert blad and "przegladarka_zatwierdz_klik" in t and not okno.klikniete


def test_uwaga_o_plikach_nie_powtarza_sie_z_katalogu(tmp_path):
    """Narzędzie z katalogu przechodzi przez `_pojda_tez` dwa razy."""
    p = praca()
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    p.pliki += [a, b]
    p.wybor.wskaz(a)
    raz = narzedzia._pojda_tez(p, {a}, "Gotowe.")
    assert "do rozmowy pójdą: a.png" in raz
    assert narzedzia._pojda_tez(p, {a}, raz) == raz
