"""`dysk` na Windowsie z podstawionym systemem: nazwy, foldery, pliki zajęte, Kosz, którego nie ma, i opisy z Kosza.

To, czego nie da się tu podstawić (prawdziwy Kosz, złącza, blokady plików), sprawdza `tests/windows/`.
"""

import json
import os
import struct
from pathlib import Path

import pytest

from openkamil import dysk, dysk_windows, szkice
from tests.test_dysk import call, mac  # noqa: F401 (fixture: udostępniony folder i zlecenie)


@pytest.fixture
def windows(mac, monkeypatch):  # noqa: F811
    zajete: set[str] = set()
    monkeypatch.setattr(dysk_windows, "jest", lambda: True)
    monkeypatch.setattr(dysk_windows, "zajety", lambda p: p.name in zajete)
    monkeypatch.setattr(dysk_windows, "ma_kosz", lambda p: False)
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda nazwa: None)
    monkeypatch.setattr(dysk_windows, "dyski", lambda: [("Z:\\", "dysk sieciowy \\\\serwer\\wspolny")])
    root, p, _ = mac
    return root, p, zajete


@pytest.mark.parametrize(
    "nazwa,propozycja",
    [
        ("CON", "CON_"),
        ("nul.txt", "nul_.txt"),
        ("Com3.csv", "Com3_.csv"),
        ("oferta: maj?.docx", "oferta- maj-.docx"),
        ("koniec.", "koniec"),
        ("Zażółć gęślą jaźń.xlsx", None),
        ("console.log", None),
    ],
)
def test_nazwy_zastrzezone(nazwa, propozycja):
    assert dysk_windows.zla_nazwa(nazwa) == propozycja


def test_opis_pliku_z_kosza():
    stara = "C:\\Users\\Użytkownik Żółć\\Pulpit\\raport.xlsx\0"
    naglowek = struct.pack("<QQQ", 2, 10, 0)
    assert dysk_windows._oryginalna(naglowek + struct.pack("<I", len(stara)) + stara.encode("utf-16-le")) == stara[:-1]
    dawny = struct.pack("<QQQ", 1, 10, 0) + stara.encode("utf-16-le").ljust(520, b"\0")
    assert dysk_windows._oryginalna(dawny) == stara[:-1]
    assert dysk_windows._oryginalna(b"\3" + b"\0" * 40) == ""


def test_kosz_zwraca_miejsce_do_cofniecia(tmp_path, monkeypatch):
    konto = tmp_path / "$Recycle.Bin" / "S-1-5-21"
    konto.mkdir(parents=True)
    f = tmp_path / "raport.txt"
    f.write_text("treść")

    def system(sciezka):
        stara = sciezka + "\0"
        opis = struct.pack("<QQQI", 2, 6, 0, len(stara)) + stara.encode("utf-16-le")
        (konto / "$IAB12.txt").write_bytes(opis)
        os.rename(sciezka, konto / "$RAB12.txt")

    monkeypatch.setattr(dysk_windows, "_do_kosza_systemowego", system)
    monkeypatch.setattr(dysk_windows, "_dysk_z_litera", lambda s: str(tmp_path))
    tresc = dysk_windows.do_kosza(f)
    assert tresc == konto / "$RAB12.txt" and tresc.read_text() == "treść"
    os.rename(tresc, f)
    dysk_windows.zapomnij_w_koszu(tresc)
    assert not (konto / "$IAB12.txt").exists()


def test_kosz_ktory_nie_przyjal_pliku(tmp_path, monkeypatch):
    f = tmp_path / "raport.txt"
    f.write_text("x")
    monkeypatch.setattr(dysk_windows, "_do_kosza_systemowego", lambda s: None)
    with pytest.raises(dysk_windows.BladKosza):
        dysk_windows.do_kosza(f)
    assert f.exists()


@pytest.mark.parametrize(
    "rodzaj,ustawienia,rozmiar,wynik",
    [
        (3, (False, None), 10, True),
        (3, (True, None), 10, False),  # człowiek wyłączył Kosz
        (3, (False, 5), 10, False),  # plik większy niż Kosz: system skasowałby go na stałe
        (3, (False, None), 10**12, False),
        (2, (False, None), 10, False),  # pendrive
        (4, (False, None), 10, False),  # dysk sieciowy
    ],
)
def test_kiedy_kosz_jest_cofalny(monkeypatch, rodzaj, ustawienia, rozmiar, wynik):
    monkeypatch.setattr(dysk_windows, "rodzaj_dysku", lambda k: rodzaj)
    monkeypatch.setattr(dysk_windows, "_ustawienia_kosza", lambda k: ustawienia)
    monkeypatch.setattr(dysk_windows, "_pojemnosc_dysku", lambda k: 10**11)
    monkeypatch.setattr(dysk_windows, "_rozmiar", lambda p: rozmiar)
    monkeypatch.setattr(dysk_windows, "_dysk_z_litera", lambda s: "C:\\")
    assert dysk_windows.ma_kosz(Path("/x/raport.txt")) == wynik


@pytest.mark.usefixtures("najpierw_karta")
def test_bez_kosza_plik_trafia_do_folderu_i_da_sie_cofnac(windows):
    root, p, _ = windows
    f = root / "Rok" / "Faktura.csv"
    wynik, blad = call(p, "zmien", akcja="usun", plik=str(f))
    assert not blad and "czeka" in wynik
    karta = szkice.szkic(p.szkice[0])
    assert dysk.ODLOZONE in karta.podglad
    odp = szkice.zatwierdz(karta.id, p.kto)
    assert odp.ok, odp.tekst
    assert "Kosz nie działa" in odp.tekst
    assert not f.exists()
    assert (root / dysk.ODLOZONE / "Faktura.csv").read_text() == "koszt;kwota\nTaxi;45"


@pytest.mark.usefixtures("najpierw_karta")
def test_plik_otwarty_w_innym_programie(windows):
    root, p, zajete = windows
    f, nowy = root / "Rok" / "Faktura.csv", root / "nowy.csv"
    nowy.write_text("nowa treść")
    zajete.add("Faktura.csv")
    wynik, blad = call(p, "zmien", akcja="usun", plik=str(f))
    if not blad:  # karta mogła powstać: wtedy odmawia dopiero wykonanie
        wynik = szkice.zatwierdz(p.szkice[-1], p.kto).tekst
    assert "otwarty w innym programie" in wynik and f.exists()
    ile = len(p.szkice)
    wynik, blad = call(p, "zmien", akcja="nadpisz", plik=str(nowy), cel=str(f))
    assert not blad and len(p.szkice) > ile, wynik
    odp = szkice.zatwierdz(p.szkice[-1], p.kto)
    assert odp.ok, odp.tekst
    assert f.read_text() == "koszt;kwota\nTaxi;45"  # otwarty plik nietknięty
    assert (root / "Rok" / "Faktura (nowa wersja).csv").read_text() == "nowa treść"


def test_nowa_nazwa_zastrzezona_dostaje_propozycje(windows):
    root, p, _ = windows
    wynik, blad = call(p, "zmien", akcja="kopiuj", plik=str(root / "Rok" / "Faktura.csv"), cel=str(root / "NUL.csv"))
    assert blad and "NUL_.csv" in wynik
    assert not (root / "NUL.csv").exists()


def test_co_widac_na_windowsie(windows):
    root, p, _ = windows
    for n in ("desktop.ini", "Thumbs.db", "~$Faktura.xlsx", "NTUSER.DAT", "klucz.PFX", "hasla.kdbx"):
        (root / n).write_text("x")
        assert call(p, "otworz", plik=str(root / n))[1], n
    (root / "AppData").mkdir()
    (root / "AppData" / "stan.txt").write_text("x")
    # sam folder roboczy testu na Windowsie leży w AppData, więc liczy się tylko to, co jest w środku
    wynik = call(p, "lista", folder=str(root))[0].replace(json.dumps(str(root))[1:-1], "")
    assert "Faktura" in wynik or "Rok" in wynik
    assert not any(n in wynik for n in ("desktop.ini", "Thumbs", "NTUSER", "AppData", "kdbx"))


def test_inne_dyski_i_brak_folderow(windows):
    root, p, _ = windows
    d = json.loads(call(p, "lista")[0])
    assert d["inne_dyski"] == ["Z:\\ (dysk sieciowy \\\\serwer\\wspolny)"]
    assert "w menu „Pliki na komputerze”" in d["co_dalej"]
    (dysk.ustawienia().katalog_danych / "foldery-mac.json").write_text("[]")
    wynik = call(p, "lista")[0]
    assert "na komputerze" in wynik and "Macu" not in wynik


def test_opisy_narzedzi_nie_mowia_o_macu(windows):
    opisy = " ".join(f"{n.opis} {n.wskazowka or ''}" for n in dysk.narzedzia())
    assert "Mac" not in opisy and "Biurk" not in opisy, opisy


def test_folderu_systemowego_nie_udostepnisz(windows, monkeypatch, tmp_path):
    programy = tmp_path / "Program Files"
    programy.mkdir()
    monkeypatch.setenv("ProgramFiles", str(programy))
    (dysk.ustawienia().katalog_danych / "foldery-mac.json").write_text(
        json.dumps([str(programy), str(Path.home().parent)])
    )
    assert dysk.foldery() == []
