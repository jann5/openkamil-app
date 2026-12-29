"""Szukanie w treści małych plików: arkusze wierszami, teksty akapitami."""

import json
import time

import pytest
from openpyxl import Workbook

from openkamil import config, dysk_tresc, o_kliencie

KLIENT = "Hotel Pod Lipą"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    root = tmp_path / "Firma"
    root.mkdir()
    dane = config.ustawienia().katalog_danych
    dane.mkdir(parents=True, exist_ok=True)
    (dane / "foldery-mac.json").write_text(json.dumps([str(root)]))
    w = Workbook()
    w.active.append(["Faktury 2026"])  # tytuł nad tabelą
    w.active.append(["Numer", "Klient", "Kwota"])
    for i in range(7):
        w.active.append([f"FV/{i}", KLIENT, 100 + i])
    w.active.append(["FV/9", "Piekarnia Rogalik", 200])
    w.save(root / "faktury.xlsx")
    (root / "klienci.csv").write_bytes(f"Firma;Telefon\n{KLIENT};600 100 040\nInna;1\n".encode("cp1250"))
    (root / "notatki.txt").write_text("10.12 Hotelu Pod Lipą dotyczy:\nchcą szyldów\n\nKupić kawę\n", encoding="utf-8")
    (root / "zdjecie.jpg").write_bytes(b"Hotel Pod Lip")
    (root / "zepsuty.xlsx").write_bytes(b"to nie arkusz")
    return root


def szukaj(folder, za=10.0):
    kogo = o_kliencie.szukany(None, KLIENT)
    pliki = sorted(f for f in folder.iterdir() if dysk_tresc.czytelny(f))
    return list(dysk_tresc.szukaj(pliki, kogo.nazwy, kogo.w, time.monotonic() + za))


def test_wiersze_z_nazwami_kolumn_i_akapity(folder):
    faktury, klienci, notatki = szukaj(folder)
    assert (faktury.razem, len(faktury.linie), faktury.tabela) == (7, 5, True)
    assert faktury.linie[-1] == f"Numer: FV/6, Klient: {KLIENT}, Kwota: 106"
    assert klienci.linie == [f"Firma: {KLIENT}, Telefon: 600 100 040"]
    assert notatki.linie == ["10.12 Hotelu Pod Lipą dotyczy: chcą szyldów"] and not notatki.tabela


def test_brak_czasu_mowi_o_sobie(folder):
    assert szukaj(folder, za=-1) == [None]


def test_co_czytamy(folder, monkeypatch):
    assert not dysk_tresc.czytelny(folder / "zdjecie.jpg")
    assert not dysk_tresc.czytelny(folder / "nie-ma.csv")
    monkeypatch.setattr(dysk_tresc, "MAX_ROZMIAR", 10)
    assert not dysk_tresc.czytelny(folder / "klienci.csv")
