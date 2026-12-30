"""Kopie robocze na Windowsie (`katalogi_windows`). Na Macu i Linuksie z podstawionymi uchwytami, na Windowsie naprawdę."""

import os
import sys
from pathlib import Path

import pytest

from openkamil import config, katalogi_windows, stanowiska
from openkamil.projekty import pliki

WINDOWS = sys.platform == "win32"


@pytest.fixture(autouse=True)
def windows(monkeypatch, tmp_path):
    config.ustawienia.cache_clear()
    if WINDOWS:
        yield
        return
    otwarte: list[str] = []

    def uchwyt(sciezka, katalog):
        if os.path.islink(sciezka) or os.path.isdir(sciezka) != katalog:
            if not os.path.lexists(sciezka):
                raise FileNotFoundError(sciezka)
            raise OSError(sciezka)
        otwarte.append(sciezka)
        return sciezka

    monkeypatch.setattr(katalogi_windows, "_uchwyt", uchwyt)
    monkeypatch.setattr(katalogi_windows, "_prawdziwa", lambda u, _: os.path.realpath(u))
    monkeypatch.setattr(katalogi_windows, "_zamknij", otwarte.remove)
    monkeypatch.setattr(katalogi_windows, "_plik", lambda u: (otwarte.remove(u), os.open(u, os.O_RDONLY))[1])
    monkeypatch.setattr(katalogi_windows, "utime", os.utime)
    monkeypatch.setattr(stanowiska, "os", katalogi_windows)
    monkeypatch.setattr(stanowiska, "WINDOWS", True)
    monkeypatch.setattr(pliki, "os", katalogi_windows)
    monkeypatch.setattr(pliki, "_FOLDER", katalogi_windows.O_RDONLY | katalogi_windows.O_DIRECTORY)
    monkeypatch.setattr(pliki, "_BEZ_DOWIAZAN", 0)
    monkeypatch.setattr(stanowiska, "_KLON", None)
    monkeypatch.setattr(stanowiska, "_KATALOG_BEZ_DOWIAZAN", katalogi_windows.O_RDONLY | katalogi_windows.O_DIRECTORY)
    monkeypatch.setattr(stanowiska, "_PLIK_BEZ_DOWIAZAN", katalogi_windows.O_RDONLY)
    yield
    assert otwarte == []


@pytest.fixture
def folder(tmp_path) -> Path:
    k = (tmp_path / "zespol").resolve()
    (k / "dane" / "maj").mkdir(parents=True)
    (k / "dane" / "maj" / "faktury.csv").write_text("a;b\n")
    (k / "notatka.txt").write_text("stara")
    return k


def test_kopia_tam_i_z_powrotem(folder):
    kopia = stanowiska.otworz(folder, "z1")
    assert (kopia / "dane" / "maj" / "faktury.csv").read_text() == "a;b\n"
    (kopia / "dane" / "nowy.txt").write_text("nowy")
    (kopia / "notatka.txt").unlink()
    assert not (folder / "dane" / "nowy.txt").exists()
    assert stanowiska.otworz(folder, "z1") == kopia
    assert not (kopia / "notatka.txt").exists()
    assert stanowiska.zamknij(folder, "z1") == []
    assert (folder / "dane" / "nowy.txt").read_text() == "nowy"
    assert not (folder / "notatka.txt").exists() and not kopia.exists()


def test_dwa_zlecenia_zmieniaja_ten_sam_plik(folder):
    a, b = stanowiska.otworz(folder, "a"), stanowiska.otworz(folder, "b")
    (a / "notatka.txt").write_text("wersja A, dłuższa")
    (b / "notatka.txt").write_text("wersja B")
    assert stanowiska.zamknij(folder, "a") == []
    assert stanowiska.zamknij(folder, "b") == ["notatka (2).txt"]
    assert (folder / "notatka.txt").read_text() == "wersja A, dłuższa"
    assert (folder / "notatka (2).txt").read_text() == "wersja B"


def test_program_w_tle_oddaje_do_kopii_zlecenia(folder):
    zlecenie = stanowiska.otworz(folder, "z")
    tlo = stanowiska.otworz(folder, "tlo-1", "z")
    (tlo / "wynik.txt").write_text("gotowe")
    stanowiska.zamknij(folder, "tlo-1")
    assert (zlecenie / "wynik.txt").read_text() == "gotowe" and not (folder / "wynik.txt").exists()
    stanowiska.zamknij(folder, "z")
    assert (folder / "wynik.txt").read_text() == "gotowe"


def test_plik_tylko_do_odczytu(folder):
    kopia = stanowiska.otworz(folder, "z")
    p = kopia / ".git" / "obiekt"
    p.parent.mkdir()
    p.write_text("x")
    p.chmod(0o444)
    stanowiska.zamknij(folder, "z")
    assert (folder / ".git" / "obiekt").read_text() == "x" and not kopia.exists()


def test_zmiana_wielkosci_liter_nie_kasuje_pliku(folder):
    if not (folder / "NOTATKA.TXT").exists():
        pytest.skip("system plików rozróżnia wielkość liter")
    kopia = stanowiska.otworz(folder, "z")
    (kopia / "notatka.txt").rename(kopia / "Notatka.txt")
    (kopia / "dane").rename(kopia / "Dane")
    (kopia / "Dane" / "maj" / "faktury.csv").rename(kopia / "Dane" / "maj" / "Faktury.csv")
    assert stanowiska.zamknij(folder, "z") == []
    assert (folder / "Notatka.txt").read_text() == "stara"
    assert (folder / "Dane" / "maj" / "Faktury.csv").read_text() == "a;b\n"
    assert {"Notatka.txt", "Dane"} <= set(os.listdir(folder)) and not {"notatka.txt", "dane"} & set(os.listdir(folder))
    assert os.listdir(folder / "Dane" / "maj") == ["Faktury.csv"]


def _dowiazanie(gdzie: Path, cel: Path) -> None:
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(cel), str(gdzie))
    else:
        gdzie.symlink_to(cel, target_is_directory=True)


def test_dowiazanie_nie_wyprowadza_poza_folder(folder, tmp_path):
    obce = tmp_path / "obce"
    obce.mkdir()
    (obce / "tajne.txt").write_text("tajne")
    kopia = stanowiska.otworz(folder, "z")
    _dowiazanie(kopia / "skrot", obce)
    (kopia / "zwykly.txt").write_text("ok")
    assert stanowiska.zamknij(folder, "z") == []
    assert (folder / "zwykly.txt").read_text() == "ok" and not (folder / "skrot").exists()
    assert (obce / "tajne.txt").read_text() == "tajne"
    _dowiazanie(folder / "dane" / "skrot", obce)
    assert not (stanowiska.otworz(folder, "z2") / "dane" / "skrot").exists()


def test_dowiazanie_w_folderze_zajmuje_nazwe_a_wynik_programu_nie_ginie(folder, tmp_path):
    """Człowiek ma w folderze skrót o nazwie, której użył też program: wyniki stają obok, a nie czekają w kopii."""
    obce = tmp_path / "obce"
    obce.mkdir()
    kopia = stanowiska.otworz(folder, "z")
    (kopia / "raport").mkdir()
    (kopia / "raport" / "suma.txt").write_text("7")
    (kopia / "skrot").write_text("8")
    _dowiazanie(folder / "raport", obce)
    _dowiazanie(folder / "skrot", obce)
    assert stanowiska.zamknij(folder, "z") == ["skrot (2)"]
    assert (folder / "raport (2)" / "suma.txt").read_text() == "7" and (folder / "skrot (2)").read_text() == "8"
    assert os.path.realpath(folder / "skrot") == os.path.realpath(obce)
    assert not list(obce.iterdir()) and not kopia.exists()


@pytest.mark.parametrize("nazwa", ["", ".", "..", "a\\b", "a/b", "plik:strumien"])
def test_nazwa_nie_wychodzi_z_katalogu(tmp_path, nazwa):
    with pytest.raises(OSError):
        katalogi_windows.Katalog(str(tmp_path), None) / nazwa


def test_pliki_projektu_i_kodu_bez_przechodzenia_przez_dowiazanie(folder, tmp_path):
    """kod_zmien i kod_szukaj pracują poza piaskownicą, a program z piaskownicy może podłożyć im połączenie katalogów."""
    assert pliki.zapisz(folder, "strona/css/styl.css", b"a{}") and not pliki.zapisz(folder, "notatka.txt", b"nowa")
    assert pliki.czytaj(folder, "notatka.txt", 100) == b"nowa" and pliki.jest_folder(folder, "strona/css")
    assert {n for n, _ in pliki.przejdz(folder)} == {"notatka.txt", "strona/css/styl.css", "dane/maj/faktury.csv"}
    if WINDOWS:
        return
    cudze = tmp_path / "cudze"
    cudze.mkdir()
    (cudze / "haslo.txt").write_text("tajne")
    (folder / "obok").symlink_to(cudze)
    with pytest.raises(OSError):
        pliki.czytaj(folder, "obok/haslo.txt", 100)
    with pytest.raises(OSError):
        pliki.zapisz(folder, "obok/nowy.txt", b"x")
    assert not pliki.jest_folder(folder, "obok") and not (cudze / "nowy.txt").exists()
    assert "obok/haslo.txt" not in {n for n, _ in pliki.przejdz(folder)}
