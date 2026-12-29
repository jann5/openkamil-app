"""Kamil wysyła osobie, która zleciła, każdy rodzaj pliku do jej rozmowy: z tego zlecenia, pobrany przez jego
przeglądarkę, z folderu jego komputera albo (właścicielowi) z Maca. Bez karty zgody; za duży plik: błąd, który mówi,
co dalej. Zrzut przeglądarki może pójść do rozmowy jako obraz."""

import json
import os
import sys

import pytest

from openkamil import config, narzedzia
from openkamil.kanaly import slack, teams
from openkamil.kanaly.slack import SlackKanal
from openkamil.pamiec import Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa.model import Miejsce

from .test_przegladarka import ANIA, FORMULARZ, Atrapa, baza  # noqa: F401  (fikstura autouse)

OSOBA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
SYSTEM = sys.platform  # prawdziwy: `baza` podstawia Maca
WATEK = Miejsce("slack", "T1", "D1", "1700000000.0001")


@pytest.fixture
def pobrane(tmp_path, monkeypatch):
    k = tmp_path / "Pobrane" / "Kamil"
    k.mkdir(parents=True)
    monkeypatch.setattr(npz, "pobrane_kamila", lambda: k)
    return k


@pytest.fixture
def praca(pobrane):  # noqa: ARG001
    return narzedzia.Praca(OSOBA, kto="slack:T1:UOLA", miejsce=WATEK)


def wyslij(p, plik):
    return narzedzia.wywolaj(p, "plik_wyslij", {"plik": plik})


def test_plik_pobrany_przez_przegladarke_idzie_do_rozmowy_bez_karty(praca, pobrane):
    (pobrane / "cennik.pdf").write_bytes(b"%PDF-1.4 cennik")
    wynik, blad = wyslij(praca, "cennik.pdf")
    assert not blad and "pójdzie do tej rozmowy" in wynik and "bez karty zgody" in wynik
    assert [f.name for f in praca.pliki] == ["cennik.pdf"]
    kopia = praca.pliki[0]
    # Kopia leży w wynikach zlecenia: aplikacja pokaże ją pod odpowiedzią, a pobrany oryginał zostaje na miejscu.
    assert kopia.parent == praca.katalog_wynikow() and kopia.read_bytes() == b"%PDF-1.4 cennik"
    assert (pobrane / "cennik.pdf").exists() and praca.szkice == []

    # Drugi raz ten sam plik: bez drugiej kopii.
    assert not wyslij(praca, "cennik.pdf")[1] and len(praca.pliki) == 1


def test_film_z_folderu_komputera_po_sciezce_wzglednej(praca, monkeypatch):
    monkeypatch.setattr(narzedzia.komputer, "wlaczone", lambda: True)
    k = narzedzia.komputer.katalog(OSOBA.zespol)
    (k / "filmy").mkdir()
    (k / "filmy" / "klip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (k / ".pakiety").mkdir(exist_ok=True)
    (k / ".pakiety" / "ukryty.bin").write_bytes(b"x")
    os.symlink("/etc/hosts", k / "dowiazanie.txt")

    wynik, blad = wyslij(praca, "filmy/klip.mp4")
    assert not blad and "„klip.mp4”" in wynik and praca.pliki[0].name == "klip.mp4"
    for zle in ("../../../etc/hosts", ".pakiety/ukryty.bin", "dowiazanie.txt", "filmy"):
        wynik, blad = wyslij(praca, zle)
        assert blad and "nie ma pliku" in wynik and "Gdy pliku jeszcze nie ma" in wynik, zle


def test_brak_pliku_mowi_co_jest_i_co_dalej(praca, pobrane):
    (pobrane / "faktura.pdf").write_bytes(b"x")
    wynik, blad = wyslij(praca, "raport.pdf")
    assert blad and "„faktura.pdf”" in wynik and "przegladarka_zrzut" in wynik
    (pobrane / "pusty.txt").write_bytes(b"")
    wynik, blad = wyslij(praca, "pusty.txt")
    assert blad and "pusty" in wynik and not praca.pliki


@pytest.mark.parametrize(("kanal", "modul", "gdzie"), [("slack", slack, "Slack"), ("teams", teams, "Teams")])
def test_za_duzy_plik_mowi_co_dalej(praca, pobrane, monkeypatch, kanal, modul, gdzie):
    monkeypatch.setattr(modul, "MAX_WYSYLKA", 10 * 1024**2)
    praca.miejsce = Miejsce(kanal, "T1", "D1", "1")
    (pobrane / "nagranie.mov").write_bytes(b"\x00" * (11 * 1024**2))
    wynik, blad = wyslij(praca, "nagranie.mov")
    assert blad and f"{gdzie} przyjmuje od Kamila pliki do 10,0 MB" in wynik
    assert "ffmpeg" in wynik and "zip -s 9m" in wynik and "link" in wynik and not praca.pliki


def test_teams_mowi_o_karcie_zezwol(praca, pobrane):
    praca.miejsce = Miejsce("teams", "T1", "a:1", "1")
    (pobrane / "zdjecie.jpg").write_bytes(b"\xff\xd8\xff")
    wynik, blad = wyslij(praca, "zdjecie.jpg")
    assert not blad and "Zezwól" in wynik


def test_plik_z_maca_tylko_dla_wlasciciela(praca, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", SYSTEM)  # plik kopiuje funkcja systemu, więc każdy sprawdza swoją
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    root = tmp_path / "Dokumenty"
    root.mkdir()
    (root / "umowa.pdf").write_bytes(b"%PDF umowa")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(root)]))

    # Osoba z zespołu nie dostanie pliku z Maca właściciela.
    wynik, blad = wyslij(praca, str(root / "umowa.pdf"))
    assert blad and "poproś właściciela" in wynik.lower() and "ścieżka względna" in wynik and not praca.pliki

    wlasciciel = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="U"), kto="slack:T1:U", miejsce=WATEK, slowa=("wyślij umowę",)
    )
    wynik, blad = wyslij(wlasciciel, str(root / "umowa.pdf"))
    assert not blad and wlasciciel.pliki[0].read_bytes() == b"%PDF umowa"
    assert wlasciciel.pliki[0].parent == wlasciciel.katalog_wynikow()
    wynik, blad = wyslij(wlasciciel, str(tmp_path / "poza.pdf"))
    assert blad and len(wlasciciel.pliki) == 1


def test_narzedzie_nie_dziala_w_przegladzie_po_zleceniu(pobrane):  # noqa: ARG001
    p = narzedzia.Praca(OSOBA, przeglad=True, kto="slack:T1:UOLA", miejsce=WATEK)
    assert narzedzia._po_nazwie("plik_wyslij", p=p) is None


def test_zrzut_przegladarki_do_rozmowy_jako_obraz(praca, monkeypatch):
    monkeypatch.setattr(npz, "_okno", Atrapa(FORMULARZ))
    wynik, blad = narzedzia.wywolaj(praca, "przegladarka_zrzut", {})
    assert not blad and not praca.pliki  # sam podgląd dla Kamila
    wynik, blad = narzedzia.wywolaj(praca, "przegladarka_zrzut", {"do_rozmowy": True})
    assert not blad and "pójdzie do tej rozmowy" in wynik[0]
    png = praca.pliki[0]
    assert png.suffix == ".png" and png.name.startswith("Zrzut example.com") and png.read_bytes() == b"\x89PNG atrapa"
    narzedzia.wywolaj(praca, "przegladarka_zrzut", {"do_rozmowy": True})
    assert len({f.name for f in praca.pliki}) == 2


def test_pobranie_w_przegladarce_podpowiada_wysylke():
    class Okno(npz.OknoAplikacji):
        def __init__(self):
            pass

        def uwagi(self, karta):  # noqa: ARG002
            return {"pobrania": [{"nazwa": "f.pdf", "strona": "x.pl", "stan": "zapisano", "plik": "/a/f.pdf"}]}

        def komunikaty(self, karta):  # noqa: ARG002
            return []

    assert "plik_wyslij z plik=„f.pdf”" in npz._uwagi(Okno(), "k")


class Klient:
    def __init__(self):
        self.wyslane = []

    def files_upload_v2(self, **a):
        self.wyslane.append(a)


def test_slack_nie_wysyla_pliku_ponad_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(slack, "MAX_WYSYLKA", 5)
    k = Klient()
    duzy, maly = tmp_path / "duzy.mp4", tmp_path / "maly.png"
    duzy.write_bytes(b"0123456789")
    maly.write_bytes(b"png")
    powod = SlackKanal(k).wyslij_pliki(WATEK, (maly, duzy))
    assert powod and "duzy.mp4" in powod and "1 GB" in powod and k.wyslane == []
    assert SlackKanal(k).wyslij_pliki(WATEK, (maly,)) is None and k.wyslane[0]["thread_ts"] == WATEK.watek


def test_arkusz_kamila_dostaje_wyniki_formul_a_cudzy_idzie_bez_zmian(praca, pobrane, monkeypatch):
    """Podgląd w Slacku i na Macu nie liczy formuł: bez zapisanych wyników człowiek widzi 0,00 zł."""
    from openpyxl import Workbook, load_workbook

    monkeypatch.setattr(narzedzia.komputer, "wlaczone", lambda: True)
    k = narzedzia.komputer.katalog(OSOBA.zespol)
    wb = Workbook()
    wb.active.append([2, 3, "=A1+B1", "=A1/D9"])
    wb.save(k / "wydatki.xlsx")
    wb.save(pobrane / "wyciag.xlsx")
    pobrany = (pobrane / "wyciag.xlsx").read_bytes()

    wynik, blad = wyslij(praca, "wydatki.xlsx")
    assert not blad and "D1 #DIV/0!" in wynik and "do poprawy" in wynik
    assert load_workbook(praca.pliki[0], data_only=True).active["C1"].value == 5
    assert not wyslij(praca, "wydatki.xlsx")[1] and len(praca.pliki) == 1  # drugi raz bez drugiej kopii

    wynik, blad = wyslij(praca, "wyciag.xlsx")
    assert not blad and "do poprawy" not in wynik and praca.pliki[1].read_bytes() == pobrany


def test_plik_html_podpowiada_projekt(praca, pobrane, monkeypatch):
    monkeypatch.setattr(narzedzia.komputer, "widoczne", lambda: True)
    (pobrane / "Kalkulator.HTML").write_text("<!doctype html><button>Licz</button>")
    (pobrane / "cennik.pdf").write_bytes(b"%PDF-1.4 cennik")
    wynik, blad = wyslij(praca, "Kalkulator.HTML")
    # Plik i tak idzie (ktoś mógł prosić o plik), a Kamil widzi lepszą drogę i jak cofnąć załącznik.
    assert not blad and [f.name for f in praca.pliki] == ["Kalkulator.HTML"]
    assert "projekt_uruchom" in wynik and "pliki=[]" in wynik

    zwykly = narzedzia.Praca(OSOBA, kto="slack:T1:UOLA", miejsce=WATEK)
    assert "projekt_uruchom" not in wyslij(zwykly, "cennik.pdf")[0]
