"""Pliki stałego zadania (rutyny/pliki_zadania.py): wzór, cennik albo lista dołączone do prośby trafiają do każdego
uruchomienia, także po posprzątaniu rozmowy i po restarcie."""

import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from openkamil import narzedzia, pliki_zlecen, rutyny
from openkamil.db import silnik
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pliki_zadania, warunki
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_aplikacja import api  # noqa: F401
from tests.test_rutyny_slowami import ANIA, BOB, PRZYKLAD, wywolaj, zegar  # noqa: F401
from tests.test_rutyny_wyzwalacze import strona  # noqa: F401


@pytest.fixture
def rozmowa(tmp_path):
    """Folder rozmowy z dwoma plikami dołączonymi do prośby."""
    k = tmp_path / "wejscie"
    k.mkdir()
    (k / "cennik.csv").write_text("usługa,cena\nstrona,1000\n")
    (k / "wzor.txt").write_text("Dzień dobry, oto oferta.")
    return k


def praca(slowa, wejscie=None, kto=ANIA):
    return narzedzia.otworz(
        Gdzie(kto, "slack:T1"), kto=kto, miejsce=Miejsce("slack", "T1", "D1", "1.1"), slowa=(slowa,), wejscie=wejscie
    )[1]


class Podglad:
    """Wykonawca, który czyta załączniki w chwili pracy (potem ich kopia może zniknąć)."""

    def __init__(self, psuj=False):
        self.widzial: list[dict[str, str]] = []
        self.noty: list[str] = []
        self.psuj = psuj

    def __call__(self, zl):
        pliki = sorted(zl.zalaczniki.iterdir()) if zl.zalaczniki else []
        self.widzial.append({p.name: p.read_text() for p in pliki})
        self.noty.append(zl.nota or "")
        if self.psuj:
            for p in pliki:
                p.write_text("zepsute przez Kamila")
        return "Gotowe."


def podgladaj(zegar, **kw) -> Podglad:  # noqa: F811
    zegar.wykonawca = p = Podglad(**kw)
    zegar.uruchom()
    return p


def zaloz_z(rozmowa, *pliki, slowa=PRZYKLAD, **kw):
    return wywolaj(praca(slowa, rozmowa), "rutyna_zaloz", tresc="Zrób ofertę.", nazwa="oferta", pliki=list(pliki), **kw)


ADRES = "https://sklep.example/cennik"


# --- każde uruchomienie ma swoje pliki -----------------------------------------------------------------------------------


def test_plik_jest_w_kazdym_uruchomieniu_choc_rozmowa_zniknela_a_kamil_psuje_kopie(zegar, rozmowa):  # noqa: F811
    p = podgladaj(zegar, psuj=True)
    wynik, blad = zaloz_z(rozmowa, "cennik.csv", "wzor.txt")
    assert not blad and "Pliki do każdego uruchomienia: cennik.csv, wzor.txt" in wynik
    shutil.rmtree(rozmowa)
    assert len(zegar.przewin(START + timedelta(days=2))) == 2
    zegar.uruchom()  # restart
    assert len(zegar.przewin(START + timedelta(days=3))) == 1
    assert p.widzial == [{"cennik.csv": "usługa,cena\nstrona,1000\n", "wzor.txt": "Dzień dobry, oto oferta."}] * 3
    assert all("cennik.csv, wzor.txt" in n for n in p.noty)


def test_bez_plikow_zadanie_dziala_jak_dotad(zegar):  # noqa: F811
    p = podgladaj(zegar)
    zaloz_z(None)
    zegar.przewin(START + timedelta(days=1))
    assert p.widzial == [{}] and "pliki" not in p.noty[0]


def test_brak_kopii_na_dysku_mowi_czego_nie_ma(zegar, rozmowa, monkeypatch):  # noqa: F811
    p = podgladaj(zegar)
    zaloz_z(rozmowa, "cennik.csv")

    def brak(*_a, **_k):
        raise OSError("dysk pełny")

    monkeypatch.setattr(pliki_zadania.pliki_rozmowy, "daj_do_zadania", brak)
    zegar.przewin(START + timedelta(days=1))
    assert p.widzial == [{}] and "nie udało się teraz wczytać: cennik.csv" in p.noty[0]


def test_przy_obserwowaniu_strony_sa_obie_wersje_i_pliki(zegar, strona, rozmowa):  # noqa: F811
    p = podgladaj(zegar)
    wynik, blad = zaloz_z(
        rozmowa, "cennik.csv", slowa=f"daj znać, gdy zmieni się {ADRES}", tylko_gdy_zmieni_sie_strona=ADRES
    )
    assert not blad, wynik
    zegar.przewin(START + timedelta(minutes=30))
    strona["tekst"] = "Cena: 12 zł"
    zegar.przewin(START + timedelta(hours=1))
    assert len(p.widzial) == 1
    assert {"cennik.csv", "strona_przed.txt", "strona_teraz.txt"} <= set(p.widzial[0])


# --- słowami: zakładanie i zmiana -----------------------------------------------------------------------------------------


def test_plik_dolaczony_a_niewskazany_mowi_co_dalej_i_da_sie_dodac_bez_nowej_prosby(zegar, rozmowa):  # noqa: F811
    from openkamil import pliki_rozmowy

    pliki_rozmowy.zacznij(rozmowa, "1.1")
    for n in ("cennik.csv", "wzor.txt"):
        pliki_rozmowy.dopisz(rozmowa / n, pliki_rozmowy.Pochodzenie(nazwa=n, wiadomosc="1.1"))
    p = praca(PRZYKLAD, rozmowa)
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="Zrób ofertę.", nazwa="oferta")
    assert not blad and "nie dostało plików z tej wiadomości" in wynik and "numer=1" in wynik
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, pliki=["cennik.csv"])
    assert not blad, wynik
    assert pliki_zadania.nazwy(1) == ["cennik.csv"] and rutyna(1).tresc == "Zrób ofertę."


def test_cudzego_i_dawnego_zadania_nie_zmienia_bez_prosby(zegar, rozmowa):  # noqa: F811
    zaloz_z(rozmowa, "cennik.csv")
    for p in (praca("co słychać", rozmowa), praca("zmień zadanie: dodaj wzór", rozmowa, kto=BOB)):
        assert wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, pliki=["wzor.txt"])[1]
    assert pliki_zadania.nazwy(1) == ["cennik.csv"]


def test_zmiana_zostawia_wymienione_a_pusta_lista_usuwa(zegar, rozmowa, tmp_path):  # noqa: F811
    zaloz_z(rozmowa, "cennik.csv")
    pozniej = tmp_path / "pozniej"
    pozniej.mkdir()
    (pozniej / "nowy.txt").write_text("nowy")
    p = praca("zmień to stałe zadanie, niech używa też tego pliku", pozniej)
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, pliki=["cennik.csv", "nowy.txt"])
    assert not blad and "cennik.csv, nowy.txt" in wynik
    assert "cennik.csv, nowy.txt" in wywolaj(p, "rutyny_lista")[0]
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, pliki=[])
    assert not blad and "nie ma już własnych plików" in wynik and pliki_zadania.nazwy(1) == []


def test_nieznany_plik_nic_nie_zaklada(zegar, rozmowa):  # noqa: F811
    wynik, blad = zaloz_z(rozmowa, "nie_ma.csv")
    assert blad and "cennik.csv" in wynik and rutyny.lista() == []


def test_to_samo_zadanie_drugi_raz_podmienia_pliki(zegar, rozmowa):  # noqa: F811
    zaloz_z(rozmowa, "cennik.csv")
    wynik, blad = zaloz_z(rozmowa, "wzor.txt")
    assert not blad and "już jest: nr 1" in wynik and pliki_zadania.nazwy(1) == ["wzor.txt"]


def test_brak_miejsca_zadanie_zostaje_i_mowi_co_dalej(zegar, rozmowa, monkeypatch):  # noqa: F811
    def brak(*_a, **_k):
        raise OSError("dysk pełny")

    monkeypatch.setattr(pliki_zadania.shutil, "copyfile", brak)
    wynik, blad = zaloz_z(rozmowa, "cennik.csv")
    assert not blad and "ale bez plików" in wynik and "numer=1" in wynik
    assert len(rutyny.lista()) == 1 and pliki_zadania.nazwy(1) == []


def test_limity(zegar, rozmowa, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pliki_zlecen, "MAX_PLIKOW", 1)
    wynik, blad = zaloz_z(rozmowa, "cennik.csv", "wzor.txt")
    assert blad and "najwyżej 1 plików" in wynik
    monkeypatch.setattr(pliki_zlecen, "MAX_PLIKOW", 9)
    monkeypatch.setattr(pliki_zlecen, "MAX_RAZEM", 5)
    wynik, blad = zaloz_z(rozmowa, "cennik.csv", "wzor.txt")
    assert blad and "pełną ścieżkę" in wynik and rutyny.lista() == []


# --- porządek po zadaniu ---------------------------------------------------------------------------------------------------


def test_pliki_znikaja_z_zadaniem_i_nie_przechodza_na_nowe(zegar, rozmowa):  # noqa: F811
    id_ = zaloz()
    pliki_zadania.zachowaj(id_, [rozmowa / "cennik.csv"])
    assert rutyny.jedna(id_)["pliki"] == ["cennik.csv"]
    rutyny.usun(id_)
    assert not pliki_zadania._katalog(id_).exists()  # noqa: SLF001
    pliki_zadania.zachowaj(id_, [rozmowa / "cennik.csv"])  # osierocone po awarii
    nowe = zaloz()  # SQLite oddaje numer usuniętego zadania następnemu, Postgres nie
    assert nowe == id_ or silnik().dialect.name != "sqlite"
    assert pliki_zadania.nazwy(nowe) == []


# --- okno aplikacji --------------------------------------------------------------------------------------------------------


def dodaj(api, id_, nazwa, tresc=b"abc"):  # noqa: F811
    return api.post(f"/ai/rutyny/{id_}/pliki", params={"nazwa": nazwa}, content=tresc)


def test_okno_dodaje_podmienia_i_usuwa(api):  # noqa: F811
    id_ = zaloz()
    assert dodaj(api, id_, "cennik.csv").json()["pliki"] == ["cennik.csv"]
    assert dodaj(api, id_, "Cennik.csv", b"nowy").json()["pliki"] in (["Cennik.csv"], ["cennik.csv"])
    assert [p.read_bytes() for p in pliki_zadania._pliki(id_)] == [b"nowy"]  # noqa: SLF001
    nazwa = pliki_zadania.nazwy(id_)[0]
    for _ in range(2):  # drugie kliknięcie nie jest błędem
        o = api.post(f"/ai/rutyny/{id_}/pliki/usun", params={"nazwa": nazwa})
        assert o.status_code == 200 and o.json()["pliki"] == []


def test_okno_dwa_pliki_naraz(api):  # noqa: F811
    id_ = zaloz()
    with ThreadPoolExecutor(4) as w:
        assert all(o.status_code == 200 for o in w.map(lambda i: dodaj(api, id_, f"p{i}.txt"), range(4)))
    assert pliki_zadania.nazwy(id_) == ["p0.txt", "p1.txt", "p2.txt", "p3.txt"]


def test_okno_bledy_mowia_co_zrobic(api, monkeypatch):  # noqa: F811
    from openkamil import pliki as pl

    id_ = zaloz()
    assert dodaj(api, 999, "a.txt").status_code == 404
    assert "jest pusty" in dodaj(api, id_, "a.txt", b"").json()["detail"]
    monkeypatch.setattr(pl, "MAX_Z_ROZMOWY", 2)
    o = dodaj(api, id_, "a.txt", b"abcdef")
    assert o.status_code == 422 and "pełną ścieżkę" in o.json()["detail"] and pliki_zadania.nazwy(id_) == []


def test_okno_nie_wychodzi_poza_folder_zadania(api):  # noqa: F811
    id_ = zaloz()
    assert dodaj(api, id_, "../../obcy.txt").status_code == 200
    assert [p.parent for p in pliki_zadania._pliki(id_)] == [pliki_zadania._katalog(id_)]  # noqa: SLF001
    (warunki._katalog() / "tajne.txt").write_text("x")  # noqa: SLF001
    for n in ("../../tajne.txt", "../tajne.txt"):
        o = api.post(f"/ai/rutyny/{id_}/pliki/do-zlecenia", params={"nazwa": n, "zlecenie": "z1"})
        assert o.status_code == 404
        api.post(f"/ai/rutyny/{id_}/pliki/usun", params={"nazwa": n})
    assert (warunki._katalog() / "tajne.txt").exists()  # noqa: SLF001


@pytest.mark.parametrize(
    "droga", ["pliki?nazwa=a.txt", "pliki/usun?nazwa=a.txt", "pliki/do-zlecenia?nazwa=a.txt&zlecenie=z1"]
)
def test_obca_strona_nie_rusza_plikow(api, droga):  # noqa: F811
    id_ = zaloz()
    pliki_zadania.dodaj(id_, "a.txt", b"abc")
    o = api.post(f"/ai/rutyny/{id_}/{droga}", content=b"zle", headers={"Origin": "https://zla.example"})
    assert o.status_code == 403 and [p.read_bytes() for p in pliki_zadania._pliki(id_)] == [b"abc"]  # noqa: SLF001


def test_uruchom_teraz_dostaje_kopie_pliku(api):  # noqa: F811
    id_ = zaloz()
    pliki_zadania.dodaj(id_, "cennik.csv", b"abc")
    o = api.post(f"/ai/rutyny/{id_}/pliki/do-zlecenia", params={"nazwa": "cennik.csv", "zlecenie": "z77"}).json()
    kopia = pliki_zlecen.sciezka(o["klucz"])
    assert (o["nazwa"], o["rozmiar"], kopia.read_bytes()) == ("cennik.csv", 3, b"abc")
    assert kopia.parent == pliki_zlecen.katalog_wejscia("z77")


def test_powtarzaj_z_okna_zabiera_pliki_wiadomosci(api, zegar):  # noqa: F811
    p = podgladaj(zegar)
    klucz = pliki_zlecen.klucz(pliki_zlecen.zapisz("z1", "cennik.csv", b"abc"))
    o = api.post("/ai/rutyny", json={"tresc": "Zrób ofertę.", "kiedy": "codziennie o 9", "pliki": [klucz]})
    assert o.status_code == 201 and o.json()["pliki"] == ["cennik.csv"], o.text
    zegar.przewin(START + timedelta(days=1))
    assert p.widzial == [{"cennik.csv": "abc"}]
    zly = api.post("/ai/rutyny", json={"tresc": "inne", "kiedy": "codziennie o 9", "pliki": ["../../etc/passwd"]})
    assert zly.status_code in (400, 404, 422) and len(rutyny.lista()) == 1


def test_gdy_plikow_nie_da_sie_zapisac_okno_nie_zostawia_pol_zadania(api, monkeypatch):  # noqa: F811
    klucz = pliki_zlecen.klucz(pliki_zlecen.zapisz("z1", "cennik.csv", b"abc"))

    def brak(*_a):
        raise BladPamieci(pliki_zadania.BRAK_MIEJSCA)

    monkeypatch.setattr(pliki_zadania, "zachowaj", brak)
    o = api.post("/ai/rutyny", json={"tresc": "Zrób ofertę.", "kiedy": "codziennie o 9", "pliki": [klucz]})
    assert o.status_code == 422 and "miejsce" in o.json()["detail"] and rutyny.lista() == []


def test_telefon_moze_tylko_dac_plik_do_rozmowy():
    from openkamil.telefon_api import dozwolone

    assert dozwolone("POST", "/rutyny/1/pliki/do-zlecenia?nazwa=a.txt&zlecenie=z1")
    assert not dozwolone("POST", "/rutyny/1/pliki/usun?nazwa=a.txt")
