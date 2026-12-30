"""Czytnik Windowsa z podstawionym PowerShellem: układ słów taki jak z macOS, obrazy w wielkości, którą Windows
przyjmie, i droga dalej, gdy nie ma czym czytać. Prawdziwy Windows sprawdza `tests/windows/`."""

import math
import subprocess

import pytest
from PIL import Image

from openkamil import tekst_skanu as ts
from openkamil import tekst_skanu_windows as tw

PRAWDZIWE_MOZNA = ts.mozna


@pytest.fixture
def windows(monkeypatch):
    zlecenia: list[list[str]] = []
    odpowiedz = {"jezyk": "pl-PL", "bok": 2600, "linie": [], "kat": 0.0}

    def wywolaj(obrazy):
        zlecenia.append([Image.open(o).size for o in obrazy])
        strona = {"kat": odpowiedz["kat"], "linie": odpowiedz["linie"]}
        return {"jezyk": odpowiedz["jezyk"], "bok": odpowiedz["bok"], "strony": [strona for _ in obrazy]}

    monkeypatch.setattr(tw, "jest", lambda: True)
    monkeypatch.setattr(tw, "_wywolaj", wywolaj)
    monkeypatch.setattr(tw, "_pamiec", None)
    monkeypatch.setattr(ts, "mozna", PRAWDZIWE_MOZNA)
    ts._pamiec.clear()
    return odpowiedz, zlecenia


def test_slowa_jak_z_macos():
    # „Faktura nr 7” i daleko w tej samej linii „Razem”: to druga kolumna
    surowe = [
        [["Faktura", 100, 100, 140, 30], ["nr", 250, 108, 40, 22], ["7", 300, 100, 15, 30], ["|", 320, 90, 2, 60]]
    ]
    surowe[0].append(["Razem", 700, 100, 100, 30])
    wynik = tw.linie(surowe, 0.0, 1000, 2000)
    assert [[s[0] for s in slowa] for _, slowa in wynik] == [["Faktura", "nr", "7"], ["Razem"]]
    pewnosc, slowa = wynik[0]
    t, ax, ay, bx, by, gx, gy = slowa[0]
    assert pewnosc == 1.0 and (ax, bx, gx) == (0.1, 0.24, 0.1)
    assert ay == by and gy > ay  # góra liter wyżej niż spód (liczymy od dołu kartki)
    assert ay == pytest.approx(1 - (130 + 0.2 * 37.5) / 2000)  # spód: miejsce na ogonki pod linią pisma
    assert {s[2] for s in slowa} == {ay}  # jedna linia pisma dla całego kawałka


def test_przechylona_kartka_obraca_slowa_wokol_srodka():
    ((_, [slowo]),) = tw.linie([[["a", 500, 500, 0, 0]]], 90.0, 1000, 1000)
    _, ax, ay, *_ = slowo
    assert math.isclose(ax, 0.5, abs_tol=0.01) and math.isclose(ay, 0.5, abs_tol=0.01)
    ((_, [slowo]),) = tw.linie([[["a", 900, 490, 0, 10]]], 90.0, 1000, 1000)
    assert slowo[1] == pytest.approx(0.5, abs=0.02) and slowo[2] == pytest.approx(0.1, abs=0.02)  # w prawo → w dół


def test_obrazy_w_wielkosci_dla_windowsa(windows, tmp_path):
    _, zlecenia = windows
    obrazy = []
    for i, rozmiar in enumerate([(5000, 3500), (5000, 3500), (800, 600), (800, 600)]):
        Image.new("L", rozmiar, 255).save(p := tmp_path / f"{i}.png")
        obrazy.append(p)
    strony, po_polsku = tw.czytaj(obrazy)
    assert po_polsku and len(strony) == 4
    assert zlecenia[-1] == [(2600, 1820), (2080, 1456), (800, 600), (800, 600)]  # drugi odczyt trochę mniejszy


def test_bez_polskiego_czyta_i_mowi(windows, tmp_path):
    odpowiedz, _ = windows
    odpowiedz.update(jezyk="en-US", linie=[[["Invoice", 10, 10, 90, 20], ["1234,50", 110, 10, 90, 20]]])
    Image.new("RGB", (400, 300), "white").save(p := tmp_path / "zdjecie.png")
    assert ts.mozna()
    s = ts.obraz(p)
    assert "1234,50" in s.tekst and not s.po_polsku
    assert ts.gdzie() == "na tym komputerze"


def test_bez_zadnego_jezyka_strony_oglada_model(windows):
    odpowiedz, _ = windows
    odpowiedz["jezyk"] = ""
    assert not ts.mozna()


def test_blad_powershella_to_blad_odczytu(windows, monkeypatch, tmp_path):
    def pada(obrazy):
        raise subprocess.CalledProcessError(1, "powershell", b"", b"Add-Type: odmowa")

    monkeypatch.setattr(tw, "_wywolaj", pada)
    assert not ts.mozna()
    Image.new("L", (400, 300), 255).save(p := tmp_path / "a.png")
    with pytest.raises(ts.BladOdczytu, match="Windows"):
        ts.obraz(p)
