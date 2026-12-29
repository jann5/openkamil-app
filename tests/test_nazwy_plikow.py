"""Zmiana samej wielkości liter albo zapisu polskich znaków w nazwie nie kasuje pliku człowieka.

Dysk Maca i Windowsa widzi pod obiema nazwami ten sam plik, Linux dwa różne. Testy sprawdzają stan końcowy, który ma
być taki sam wszędzie: plik jest jeden, ma nową nazwę i swoją treść."""

import os
import unicodedata
from pathlib import Path

import pytest

from openkamil import config, kamile, komputer, nazwy_plikow, stanowiska
from openkamil.drugi_komputer.laptop import Laptop
from openkamil.kanaly import email_kanal, slack, teams

NFC = unicodedata.normalize("NFC", "Żółta łódź.txt")
NFD = unicodedata.normalize("NFD", NFC)


@pytest.fixture
def praca(tmp_path, monkeypatch):
    monkeypatch.setattr(config.ustawienia(), "katalog_danych", tmp_path / "dane")
    p = tmp_path / "zespol"
    p.mkdir()
    return p.resolve()


@pytest.fixture
def jeden_plik(tmp_path):
    """Dysk, który nie rozróżnia wielkości liter (Mac, Windows)."""
    (tmp_path / "Próba").touch()
    if not (tmp_path / "PRÓBA").exists():
        pytest.skip("ten dysk rozróżnia wielkość liter")


def pliki(k: Path) -> dict[str, str]:
    """Ścieżka z „/” i pisownią taką, jaką zapisał dysk -> treść."""
    return {
        Path(os.path.relpath(os.path.join(w, n), k)).as_posix(): Path(w, n).read_text()
        for w, _, nazwy in os.walk(k)
        for n in nazwy
        if stanowiska.KATALOG not in os.path.relpath(w, k) and not Path(w, n).is_symlink()
    }


def z_plikami(praca: Path, **tresci: str) -> None:
    for sciezka, tresc in tresci.items():
        (praca / sciezka).parent.mkdir(parents=True, exist_ok=True)
        (praca / sciezka).write_text(tresc)


ZMIANY = [("Raport.txt", "raport.txt"), ("raport.txt", "RAPORT.TXT"), (NFC, NFD), (NFD, NFC), (NFC, NFD.upper())]


@pytest.mark.parametrize(("stara", "nowa"), ZMIANY)
@pytest.mark.parametrize("nowa_tresc", [None, "po zmianie"])
def test_zmiana_pisowni_pliku_wraca_do_folderu(praca, stara, nowa, nowa_tresc):
    z_plikami(praca, **{stara: "umowa", "obok.txt": "inny"})
    k = stanowiska.otworz(praca, "z1")
    os.rename(k / stara, k / nowa)
    if nowa_tresc:
        (k / nowa).write_text(nowa_tresc)
    assert stanowiska.zamknij(praca, "z1") == []
    assert pliki(praca) == {nowa: nowa_tresc or "umowa", "obok.txt": "inny"}


def test_zmiana_pisowni_przez_plik_posredni(praca):
    z_plikami(praca, **{"Raport.txt": "umowa"})
    k = stanowiska.otworz(praca, "z1")
    (k / "tmp").write_text("nowa umowa")
    (k / "Raport.txt").unlink()
    os.rename(k / "tmp", k / "raport.txt")
    assert stanowiska.zamknij(praca, "z1") == []
    assert pliki(praca) == {"raport.txt": "nowa umowa"}


def test_zmiana_pisowni_folderu_z_plikami(praca):
    z_plikami(
        praca, **{"Łąka/Maj/Faktura.txt": "maj", "Łąka/Maj/b.txt": "b", "Łąka/c.txt": "c", "Łąka/usun.txt": "zbędny"}
    )
    k = stanowiska.otworz(praca, "z1")
    nowy = unicodedata.normalize("NFD", "łąka")
    os.rename(k / "Łąka", k / nowy)
    os.rename(k / nowy / "Maj", k / nowy / "maj")
    os.rename(k / nowy / "maj" / "Faktura.txt", k / nowy / "maj" / "faktura.txt")
    (k / nowy / "c.txt").write_text("c2")
    (k / nowy / "usun.txt").unlink()
    (k / nowy / "d.txt").write_text("d")
    assert stanowiska.zamknij(praca, "z1") == []
    assert pliki(praca) == {
        f"{nowy}/maj/faktura.txt": "maj",
        f"{nowy}/maj/b.txt": "b",
        f"{nowy}/c.txt": "c2",
        f"{nowy}/d.txt": "d",
    }
    assert sorted(p.name for p in praca.iterdir()) == sorted([nowy, stanowiska.KATALOG])


@pytest.mark.parametrize(("stara", "nowa"), ZMIANY)
def test_zmiana_pisowni_u_pomocnika_i_w_zleceniu(praca, stara, nowa):
    z_plikami(praca, **{stara: "umowa"})
    zlecenie = stanowiska.otworz(praca, "z1")
    pomocnik = stanowiska.otworz(praca, "p1", "z1")
    os.rename(zlecenie / stara, zlecenie / nowa)
    stanowiska.otworz(praca, "p1", "z1")  # następne polecenie pomocnika dostaje zmianę ze zlecenia
    assert pliki(pomocnik) == {nowa: "umowa"}
    os.rename(pomocnik / nowa, pomocnik / stara)
    (pomocnik / stara).write_text("umowa 2")
    assert stanowiska.zamknij(praca, "p1") == []
    assert pliki(zlecenie) == {stara: "umowa 2"}
    assert stanowiska.zamknij(praca, "z1") == []
    assert pliki(praca) == {stara: "umowa 2"}


def test_dwie_osoby_zmieniaja_ten_sam_plik(praca):
    """Jedno zlecenie zmienia pisownię, drugie treść: zostaje nowa treść, nic nie znika."""
    z_plikami(praca, **{"Raport.txt": "umowa"})
    a, b = stanowiska.otworz(praca, "a"), stanowiska.otworz(praca, "b")
    os.rename(a / "Raport.txt", a / "raport.txt")
    (b / "Raport.txt").write_text("umowa po poprawkach")
    stanowiska.zamknij(praca, "b")
    stanowiska.zamknij(praca, "a")
    assert "umowa po poprawkach" in pliki(praca).values()
    assert "raport.txt" in pliki(praca)


def test_usuniecie_nie_kasuje_pliku_ktoremu_ktos_zmienil_nazwe(praca):
    z_plikami(praca, **{"Raport.txt": "umowa"})
    a, b = stanowiska.otworz(praca, "a"), stanowiska.otworz(praca, "b")
    os.rename(a / "Raport.txt", a / "raport.txt")
    (b / "Raport.txt").unlink()
    stanowiska.zamknij(praca, "a")
    stanowiska.zamknij(praca, "b")
    assert pliki(praca) == {"raport.txt": "umowa"}


def test_usuniety_plik_dalej_znika(praca):
    z_plikami(praca, **{"Stare/a.txt": "a", "b.txt": "b", NFC: "c"})
    k = stanowiska.otworz(praca, "z1")
    (k / "Stare" / "a.txt").unlink()
    (k / "Stare").rmdir()
    (k / NFC).unlink()
    assert stanowiska.zamknij(praca, "z1") == []
    assert pliki(praca) == {"b.txt": "b"} and not (praca / "Stare").exists()


def test_plik_z_folderu_nie_nadpisuje_wlasnego_w_innej_pisowni(praca, jeden_plik):
    k = stanowiska.otworz(praca, "z1")
    (k / "Raport.txt").write_text("moja praca")
    (praca / "raport.txt").write_text("od kogoś innego")
    stanowiska.otworz(praca, "z1")
    assert pliki(k) == {"Raport.txt": "moja praca"}
    assert stanowiska.zamknij(praca, "z1") == ["Raport (2).txt"]
    assert pliki(praca) == {"raport.txt": "od kogoś innego", "Raport (2).txt": "moja praca"}


# --- gotowe pliki zlecenia ---


@pytest.mark.parametrize(("stara", "nowa"), [*ZMIANY, ("Dane.log", "dane.log")])
def test_wynik_ze_zmieniona_pisownia_zostaje_wynikiem(tmp_path, stara, nowa):
    do_watku, wyniki = tmp_path / "do_watku", tmp_path / "wyniki"
    folder = wyniki / komputer.ROBOCZE if komputer.roboczy(stara) else wyniki
    do_watku.mkdir()
    folder.mkdir(parents=True)
    (folder / stara).write_text("zestawienie")
    wczesniej = komputer._przywroc(wyniki, do_watku)
    os.rename(do_watku / stara, do_watku / nowa)
    zostalo = komputer._nazwy(do_watku)
    oddane = komputer._oddaj(do_watku, wyniki, wczesniej)
    wycofane = komputer._wycofaj(zostalo, wyniki, wczesniej)
    assert (folder / nowa).read_text() == "zestawienie" and nowa in os.listdir(folder)
    assert oddane == ([] if komputer.roboczy(nowa) else [wyniki / nowa])
    assert wycofane == ([] if (folder / stara).exists() or komputer.roboczy(stara) else [stara])


def test_wynik_usuniety_przez_program_dalej_jest_wycofany(tmp_path):
    (tmp_path / "Raport.txt").write_text("x")
    assert komputer._wycofaj({"inny.txt"}, tmp_path, {"Raport.txt": (1, 1)}) == ["Raport.txt"]
    assert not (tmp_path / "Raport.txt").exists() and (tmp_path / komputer.ROBOCZE / "Raport.txt").exists()


# --- nazwy dla nowych plików ---


@pytest.mark.parametrize("modul", [slack, teams, email_kanal, kamile])
def test_dwa_zalaczniki_o_tej_samej_nazwie_na_dysku(tmp_path, modul):
    zajete: set[str] = set()
    nazwy = [modul._bezpieczna_nazwa(n, zajete) for n in (NFC, NFD, NFC.upper())]
    for i, n in enumerate(nazwy):
        (tmp_path / n).write_text(str(i))
    assert sorted(pliki(tmp_path).values()) == ["0", "1", "2"]
    assert "_" not in "".join(nazwy)  # „ż” z dwóch znaków to dalej litera


def test_pliki_na_drugi_komputer_maja_rozne_nazwy(tmp_path):
    zrodla = []
    for i, n in enumerate(("Raport.txt", "raport.txt", NFC, NFD)):
        (tmp_path / str(i)).mkdir()
        zrodla.append(tmp_path / str(i) / n)
        zrodla[-1].write_text("x")
    nazwy = Laptop._sprawdz_pliki(zrodla)
    assert len({nazwy_plikow.klucz(n) for n in nazwy}) == 4 and nazwy[0] == "Raport.txt"


def test_klucz_i_pisownia(tmp_path):
    assert nazwy_plikow.klucz(NFD.upper()) == nazwy_plikow.klucz(NFC)
    assert nazwy_plikow.klucz("Łódź.txt") != nazwy_plikow.klucz("Lodz.txt")
    (tmp_path / "Raport.txt").write_text("stary")
    (tmp_path / "nowy").write_text("nowy")
    os.replace(tmp_path / "nowy", tmp_path / "raport.txt")
    nazwy_plikow.nadaj_pisownie(tmp_path / "raport.txt")
    assert pliki(tmp_path)["raport.txt"] == "nowy"
