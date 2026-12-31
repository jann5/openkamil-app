"""Ścieżki plików na Windowsie i na Macu: ta sama prośba ma znaczyć to samo. Windows jest tu podstawiony (ntpath)."""

import ntpath
from types import SimpleNamespace

import pytest

from openkamil import (
    czynnosci,
    decyzje,
    dysk_windows,
    narzedzia,
    sciezki,
    umiejetnosci,
    zakres_gdzie,
    zakres_miejsca,
)
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import obca_tresc, pliki_zadania, zrodla_zalozenia
from openkamil.rutyny.pochodzenie import OBCA
from openkamil.rutyny.zrodla_zgody import Nazwane, nienazwane

DOM = r"C:\Users\Żaneta Łoś"
FAKTURY = DOM + r"\Documents\Moje faktury"


@pytest.fixture
def win(monkeypatch):
    monkeypatch.setattr(sciezki, "_modul", ntpath)
    monkeypatch.setenv("USERPROFILE", DOM)


@pytest.fixture
def mac(monkeypatch):
    import posixpath

    monkeypatch.setattr(sciezki, "_modul", posixpath)


@pytest.mark.parametrize(
    "s", [r"C:\Users\a\b.txt", "c:/Users/a/b.txt", r"\\serwer\dokumenty\b.txt", r"~\Desktop\b.txt", "~/Desktop/b.txt"]
)
def test_pelna_sciezka_windowsa(win, s):
    assert sciezki.pelna(s) and sciezki.z_folderem(s) and sciezki.nazwa(s) == "b.txt"


@pytest.mark.parametrize(
    "s", ["umowa.txt", r"raporty\umowa.txt", "raporty/umowa.txt", "C: ustalenia.txt", "", "~$umowa.docx"]
)
def test_sama_nazwa_to_nie_pelna_sciezka(win, s):
    assert not sciezki.pelna(s)


def test_na_macu_ukosnik_wsteczny_to_zwykly_znak(mac):
    assert not sciezki.pelna(r"C:\Users\a.txt") and not sciezki.pelna("C:/Users/a.txt")
    assert sciezki.nazwa(r"/praca/a\b.txt") == r"a\b.txt" and sciezki.folder(r"/praca/a\b.txt") == "/praca"
    assert sciezki.pelna("/praca/a") and sciezki.pelna("~/a") and not sciezki.pelna("~a")


def _kopia(skad: str, dokad: str) -> frozenset[str]:
    return zakres_miejsca.wzory("dysk_zmien", "dysk", {"akcja": "kopiuj", "plik": skad, "cel": dokad}, False)


def test_zgoda_na_kopiowanie_nie_siega_innego_folderu(win):
    zgoda = _kopia(rf"{FAKTURY}\maj.pdf", r"D:\Archiwum\maj.pdf")
    assert zgoda == _kopia(rf"{FAKTURY}\czerwiec.pdf", r"D:\Archiwum\czerwiec.pdf")
    assert zgoda == _kopia(rf"{FAKTURY}\czerwiec.pdf", "d:/archiwum/czerwiec.pdf")
    assert zgoda != _kopia(rf"{FAKTURY}\czerwiec.pdf", r"D:\Publiczne\czerwiec.pdf")
    assert zgoda != _kopia(rf"{DOM}\Desktop\hasla.pdf", r"D:\Archiwum\hasla.pdf")


def test_plik_z_komputera_po_sciezce_windowsa(win, tmp_path):
    wzieto = []

    def z_dysku(s):
        wzieto.append(s)
        return tmp_path / "umowa.txt"

    pl.znajdz(rf" {FAKTURY}\umowa.txt", pl.Katalogi([tmp_path], z_dysku))
    assert wzieto == [rf"{FAKTURY}\umowa.txt"]


def test_zrodlo_zadania_z_pliku_i_folderu(win):
    jedno = zrodla_zalozenia._jedno
    assert jedno(rf"komputer:{FAKTURY}\maj.xlsx") == rf"komputer:{FAKTURY}\maj.xlsx"
    assert jedno("komputer:" + FAKTURY.replace("\\", "/") + "/maj.xlsx") == rf"komputer:{FAKTURY}\maj.xlsx"
    assert jedno(r"komputer:~\Documents\Moje faktury\maj.xlsx") == rf"komputer:{FAKTURY}\maj.xlsx"
    assert jedno("komputer:" + FAKTURY + "\\") == f"komputer:{FAKTURY}/"
    assert jedno("komputer:C:\\") == jedno(r"komputer:~") == jedno(f"komputer:{DOM}") == "komputer"
    with pytest.raises(BladPamieci, match=r"C:\\Users"):
        jedno("komputer:maj.xlsx")
    assert zrodla_zalozenia._nazwane(rf"komputer:{FAKTURY}\maj.xlsx", False) == "z pliku „maj.xlsx” na komputerze"


def test_zgoda_na_folder_obejmuje_to_co_w_nim_i_nic_obok(win):
    zgoda = f"komputer:{FAKTURY}/"
    obejmuje = zrodla_zalozenia._obejmuje
    assert obejmuje(zgoda, rf"komputer:{FAKTURY}\2026\maj.xlsx")
    assert obejmuje(zgoda, "komputer:" + FAKTURY.upper().replace("\\", "/") + "/maj.xlsx")
    assert not obejmuje(zgoda, rf"komputer:{FAKTURY} stare\maj.xlsx")
    assert not obejmuje(zgoda, rf"komputer:{FAKTURY}\..\hasla.xlsx")
    assert not obejmuje(rf"komputer:{FAKTURY}\maj.xlsx", rf"komputer:{FAKTURY}\czerwiec.xlsx")


@pytest.mark.parametrize(
    "podana",
    [
        rf"{FAKTURY}\Lista klientów.xlsx",
        FAKTURY.replace("\\", "/") + "/Lista klientów.xlsx",
    ],
)
def test_osoba_wskazala_plik_pelna_sciezka(win, podana):
    slowa = f"codziennie o 9 wyślij streszczenie z {podana}"
    pelna = sciezki.prawdziwa(podana)
    assert Nazwane(slowa).szuka_pliku()
    ten = f"komputer:{pelna}"
    assert nienazwane({ten}, slowa, praca={ten, "strona"}) == frozenset()
    # Plik o tej samej nazwie z innego folderu to inny plik: mogła go podsunąć przeczytana strona.
    inny = rf"C:\Inne\{sciezki.nazwa(podana)}"
    assert nienazwane({f"komputer:{inny}"}, slowa, praca={f"komputer:{inny}", "strona"}) == {"komputer"}


def test_osoba_wskazala_plik_na_serwerze_firmy(win):
    assert Nazwane(r"wyślij raport z \\firma\wspólne\Lista cen.xlsx").szuka_pliku()


def test_sam_folder_w_prosbie_nie_jest_zgoda_na_plik(win):
    assert not Nazwane(rf"wyślij raport z {DOM}\Documents\faktury").szuka_pliku()


def test_plik_z_dysku_nie_udaje_zalacznika_osoby(win, monkeypatch, tmp_path):
    monkeypatch.setattr(pliki_zadania.warunki, "_katalog", lambda: tmp_path)
    monkeypatch.setattr(pliki_zadania, "nazwy", lambda _id: ["cennik.xlsx", rf"{FAKTURY}\cennik.xlsx"])
    monkeypatch.setattr(pliki_zadania, "_zrodla", lambda _id: {})
    assert pliki_zadania.od_osoby(1, "komputer:cennik.xlsx")
    assert not pliki_zadania.od_osoby(1, rf"komputer:{FAKTURY}\cennik.xlsx")


def test_w_oknie_i_w_umiejetnosci_zostaje_sama_nazwa(win):
    assert czynnosci._wartosc("plik", rf"{FAKTURY}\maj.xlsx") == "maj.xlsx"
    assert umiejetnosci.sciezka_z_folderu(rf"{FAKTURY}\skrypt.py") == "skrypt.py"
    assert umiejetnosci.sciezka_z_folderu(r"dane\wzor.csv") == "dane/wzor.csv"


# --- zgoda na folder ---------------------------------------------------------------------------------------------------
@pytest.fixture
def win_zgody(win, monkeypatch):
    monkeypatch.setattr(dysk_windows, "jest", lambda: True)


def test_folder_windowsa_obejmuje_to_co_w_nim_lezy(win_zgody):
    plik = decyzje.nadrzedne(rf"plik:{FAKTURY}\2026\maj.pdf")
    for folder in (FAKTURY, FAKTURY.upper(), FAKTURY.replace("\\", "/"), rf"{DOM}\Documents", "C:\\"):
        assert decyzje.klucz_miejsca(f"plik:{folder}") in plik, folder
    for obcy in (rf"{DOM}\Documents\Moje", rf"{DOM}\Desktop", "D:\\"):
        assert decyzje.klucz_miejsca(f"plik:{obcy}") not in plik, obcy


def test_zgoda_na_zadanie_w_folderze_windowsa(win_zgody):
    dysk_zmien = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "dysk_zmien")
    assert zakres_gdzie._na_dysku(FAKTURY) and not zakres_gdzie._na_dysku("Firma/Sklep")
    assert zakres_gdzie._jest_w(dysk_zmien, rf"{FAKTURY}\2026\maj.pdf", FAKTURY)
    assert not zakres_gdzie._jest_w(dysk_zmien, rf"{DOM}\Documents\Moje faktury stare\maj.pdf", FAKTURY)
    assert not zakres_gdzie._jest_w(dysk_zmien, rf"{DOM}\Desktop\maj.pdf", FAKTURY)


def test_miejsce_zgody_zalezy_od_dysku_a_nie_od_podstawionego_systemu(win):
    """Test, który na Windowsie udaje Maca, dalej pracuje na ścieżkach Windowsa: folder obejmuje to, co w nim leży."""
    assert decyzje.klucz_miejsca(f"plik:{FAKTURY}") in decyzje.nadrzedne(rf"plik:{FAKTURY}\2026\maj.pdf")


@pytest.mark.parametrize("klasa", ["plik:", "notatka:"])
def test_decyzja_o_wszystkich_plikach_obejmuje_kazdy_plik(win_zgody, klasa):
    """„O pliki pytaj” i „plików nie ruszaj” nie mają ścieżki. Pusta zmieniała się w „.”, czyli w żaden prawdziwy plik."""
    assert decyzje.klucz_miejsca(klasa) == klasa
    for plik in (rf"{FAKTURY}\2026\maj.pdf", r"\\serwer\faktury\maj.pdf", "Klienci/Nowak"):
        assert klasa in decyzje.nadrzedne(klasa + plik), plik


@pytest.mark.parametrize("opis", [rf"pliki w {FAKTURY}", rf"pliki w „{FAKTURY}”", r"pliki w \\serwer\faktury"])
def test_dawna_zgoda_z_folderem_w_opisie(win_zgody, opis):
    assert zakres_gdzie._sciezka_w(opis) == (FAKTURY if "serwer" not in opis else r"\\serwer\faktury")


@pytest.mark.parametrize("folder", [r"\\serwer\faktury", "\\\\serwer\\faktury\\"])
def test_folder_na_serwerze_obejmuje_pliki_takze_z_ukosnikiem_na_koncu(win_zgody, folder):
    dysk_zmien = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "dysk_zmien")
    plik, obcy = r"\\serwer\faktury\2026\maj.pdf", r"\\serwer\faktury stare\maj.pdf"
    assert zakres_gdzie._jest_w(dysk_zmien, plik, folder) and not zakres_gdzie._jest_w(dysk_zmien, obcy, folder)
    miejsce = decyzje.klucz_miejsca(f"plik:{folder}")
    assert miejsce in decyzje.nadrzedne(f"plik:{plik}") and miejsce not in decyzje.nadrzedne(f"plik:{obcy}")


def test_na_macu_sciezka_windowsa_to_zwykly_tekst(mac):
    assert zakres_gdzie._sciezka_w(rf"pliki w {FAKTURY}") == "" and not zakres_gdzie._na_dysku(FAKTURY)


def test_ten_sam_plik_w_sladach_pracy_mimo_innego_zapisu(win):
    """Plik czytany drugi raz nie może wyglądać na drugi plik, który podsunęła treść pierwszego."""
    a, b = rf"komputer:{FAKTURY}\maj.pdf", f"komputer:{FAKTURY}/MAJ.pdf".replace("\\", "/")
    p = SimpleNamespace(pochodzenie={a}, wczesniej_z_dysku=frozenset({a}))
    assert not obca_tresc.po_pliku(p, [b])
    assert obca_tresc.po_pliku(p, [rf"komputer:{FAKTURY}\lipiec.pdf"]) == {OBCA}


def test_cudzy_plik_z_dysku_dla_kogos_z_zewnatrz_na_windowsie(win):
    skad = {rf"komputer:{FAKTURY}\maj.pdf"}
    assert nienazwane(skad, "wysyłaj raport") == frozenset()
    assert nienazwane(skad, "wysyłaj raport", obcym={"maj.pdf"}) == skad
