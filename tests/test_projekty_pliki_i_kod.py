"""Pliki projektów i zmiana fragmentu kodu: ścieżki bez wyjścia poza folder, zmiana wszystko albo nic, szukanie."""

import os
import sys

import pytest

from openkamil.pamiec import BladPamieci
from openkamil.projekty import kod, pliki, rejestr

dowiazania = pytest.mark.skipif(sys.platform == "win32", reason="dowiązania na Windowsie wymagają uprawnień")


@pytest.fixture
def korzen(tmp_path):
    k = tmp_path / "praca"
    k.mkdir()
    return k


# --- ścieżki ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("zla", ["../x", "a/../../x", "/etc/passwd", "C:\\x", "a\\..\\..\\x", "a\0b"])
def test_sciezka_nie_wychodzi_poza_folder(korzen, zla):
    with pytest.raises(pliki.ZlaSciezka):
        pliki.zapisz(korzen, zla, b"x")
    with pytest.raises(OSError):
        pliki.otworz(korzen, zla)


@dowiazania
def test_dowiazanie_nie_prowadzi_do_cudzego_pliku(korzen, tmp_path):
    (tmp_path / "sekret").mkdir()
    (tmp_path / "sekret" / "haslo.txt").write_text("tajne")
    os.symlink(tmp_path / "sekret", korzen / "folder")
    os.symlink(tmp_path / "sekret" / "haslo.txt", korzen / "plik.txt")
    for x in ("folder/haslo.txt", "plik.txt"):
        with pytest.raises(OSError):
            pliki.czytaj(korzen, x, 1000)
    with pytest.raises(OSError):
        pliki.zapisz(korzen, "folder/nowy.txt", b"x")
    assert not pliki.jest_plik(korzen, "plik.txt") and not pliki.jest_folder(korzen, "folder")
    assert list(pliki.przejdz(korzen)) == []
    assert (tmp_path / "sekret" / "haslo.txt").read_text() == "tajne"
    assert sorted(x.name for x in (tmp_path / "sekret").iterdir()) == ["haslo.txt"]


@dowiazania
def test_zapis_na_dowiazanie_zastepuje_je_a_nie_cel(korzen, tmp_path):
    (tmp_path / "cel.txt").write_text("stare")
    os.symlink(tmp_path / "cel.txt", korzen / "a.txt")
    try:
        pliki.zapisz(korzen, "a.txt", b"nowe")
    except OSError:
        pass
    assert (tmp_path / "cel.txt").read_text() == "stare"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="bez kolejek")
def test_kolejka_zamiast_pliku_nie_wiesza(korzen):
    os.mkfifo(korzen / "f")
    with pytest.raises(OSError):
        pliki.otworz(korzen, "f")


def test_czytanie_z_limitem(korzen):
    assert pliki.zapisz(korzen, "a/b/c.txt", b"12345") is True
    assert pliki.zapisz(korzen, "a/b/c.txt", b"123456") is False
    assert pliki.czytaj(korzen, "a/b/c.txt", 6) == b"123456"
    with pytest.raises(ValueError):
        pliki.czytaj(korzen, "a/b/c.txt", 5)


# --- zmiana fragmentu -------------------------------------------------------------------------------------------------
def test_zmiana_fragmentu_zostawia_reszte(korzen):
    pliki.zapisz(korzen, "s.css", b"a { color: red }\nb { color: blue }\nc { top: 0 }\n")
    z = kod.zmien(korzen, "s.css", [{"stare": "color: blue", "nowe": "color: green;\n  margin: 0"}])
    assert (korzen / "s.css").read_text() == "a { color: red }\nb { color: green;\n  margin: 0 }\nc { top: 0 }\n"
    assert z.miejsca == (2,) and not z.nowy


def test_wszystkie_zmiany_albo_zadna(korzen):
    pliki.zapisz(korzen, "a.js", b"let cena = 5;\nlet ile = 2;\n")
    with pytest.raises(BladPamieci, match="zmiana 2: tego fragmentu nie ma.*Niczego nie zapisałem"):
        kod.zmien(korzen, "a.js", [{"stare": "cena = 5", "nowe": "cena = 6"}, {"stare": "nie ma", "nowe": "x"}])
    assert (korzen / "a.js").read_text() == "let cena = 5;\nlet ile = 2;\n"


def test_niejednoznaczny_fragment_podaje_linie_i_droge(korzen):
    pliki.zapisz(korzen, "a.js", b"x();\ny();\nx();\n")
    with pytest.raises(BladPamieci, match=r"2 razy \(linie 1, 3\).*wszystkie=true"):
        kod.zmien(korzen, "a.js", [{"stare": "x();", "nowe": "z();"}])
    assert kod.zmien(korzen, "a.js", [{"stare": "x();", "nowe": "z();", "wszystkie": True}]).miejsca == (1, 3)


def test_zle_wciecie_pokazuje_jak_jest_naprawde(korzen):
    pliki.zapisz(korzen, "a.py", b"def f():\n\treturn  policz(1)\n")
    with pytest.raises(BladPamieci) as e:
        kod.zmien(korzen, "a.py", [{"stare": "    return policz(1)", "nowe": "    return 2"}])
    assert "2: \treturn  policz(1)" in str(e.value)


def test_konce_linii_z_windowsa_zostaja(korzen):
    pliki.zapisz(korzen, "a.txt", b"raz\r\ndwa\r\ntrzy\r\n")
    kod.zmien(korzen, "a.txt", [{"stare": "raz\ndwa", "nowe": "raz\n2"}])
    assert (korzen / "a.txt").read_bytes() == b"raz\r\n2\r\ntrzy\r\n"


def test_plik_nietekstowy_i_brak_pliku_mowia_co_dalej(korzen):
    pliki.zapisz(korzen, "o.png", b"\x89PNG\0\0")
    pliki.zapisz(korzen, "l.txt", "zażółć".encode("cp1250"))
    pliki.zapisz(korzen, "projekty/sklep/app.js", b"x")
    with pytest.raises(BladPamieci, match="nie jest plik tekstowy"):
        kod.przeczytaj(korzen, "o.png")
    with pytest.raises(BladPamieci, match="cp1250"):
        kod.przeczytaj(korzen, "l.txt")
    with pytest.raises(BladPamieci, match="projekty/sklep/app.js"):
        kod.przeczytaj(korzen, "app.js")


# --- szukanie ---------------------------------------------------------------------------------------------------------
def test_szukanie_omija_pakiety_i_podaje_linie(korzen):
    pliki.zapisz(korzen, "projekty/a/app.js", b"const x = 1;\nconst Cena = 2;\n")
    pliki.zapisz(korzen, "projekty/a/s.css", b".price{}\n")
    pliki.zapisz(korzen, "projekty/a/node_modules/m/i.js", b"cena\n")
    t = kod.szukaj(korzen, "cena|price", "projekty/a")
    assert t.linie == [("projekty/a/app.js", 2, "const Cena = 2;"), ("projekty/a/s.css", 1, ".price{}")]
    assert (t.razem, t.plikow) == (2, 2)
    assert kod.szukaj(korzen, "cena|price", "projekty/a", "*.css").plikow == 1
    assert [x for x, _ in kod.lista(korzen, "projekty/a")[0]] == ["projekty/a/app.js", "projekty/a/s.css"]


def test_szukany_tekst_nie_jest_wzorem(korzen):
    pliki.zapisz(korzen, "a.js", b"f(a.b)\nfXaYb\n")
    assert [n for _, n, _ in kod.szukaj(korzen, "f(a.b)").linie] == [1]


def test_czytanie_po_kawalku(korzen):
    pliki.zapisz(korzen, "d.txt", "\n".join(f"w{i}" for i in range(1, 1001)).encode())
    assert "od_linii=401" in kod.fragment(korzen, "d.txt")
    assert kod.fragment(korzen, "d.txt", 5, 6) == "d.txt, linie 5-6 z 1000:\n5: w5\n6: w6"
    assert "nic już nie ma" in kod.fragment(korzen, "d.txt", 2000)


# --- spis projektów ---------------------------------------------------------------------------------------------------
def test_ten_sam_projekt_ma_ten_sam_adres(korzen):
    a = rejestr.zaloz(korzen, "Żółta Łódź!")
    assert a.nazwa == "zolta-lodz" and rejestr.zaloz(korzen, "zolta-lodz") == a
    inny = korzen.parent / "inna"
    inny.mkdir()
    assert rejestr.zaloz(inny, "zolta-lodz").id != a.id


def test_ustawienia_dopisuja_i_pamietaja(korzen):
    p = rejestr.zaloz(korzen, "x")
    p.sciezka.mkdir(parents=True)
    u = rejestr.zmien_ustawienia(p, {"tytul": "Mój  sklep", "start": "node s.js"})
    assert (u.tytul, u.rodzaj) == ("Mój sklep", "aplikacja")
    u = rejestr.zmien_ustawienia(p, {"spa": True, "tytul": None})
    assert (u.tytul, u.start, u.spa) == ("Mój sklep", "node s.js", True)
    assert rejestr.zmien_ustawienia(p, {"start": ""}).rodzaj == "strona"


@pytest.mark.parametrize(
    ("zmiana", "slowo"),
    [
        ({"wynik": "../../"}, "wewnątrz projektu"),
        ({"zbiory": {"Złe": {}}}, "małych liter"),
        ({"zbiory": {"a": {"dostep": "wszyscy"}}}, "skrzynka"),
        ({"zbiory": {"a": {"pola": {"x": {"typ": "data"}}}}}, "tak_nie"),
        ({"laczy_z": ["http://127.0.0.1:8787"]}, "https"),
        ({"tytul": 5}, "tekstem"),
    ],
)
def test_zle_ustawienia_mowia_co_poprawic(korzen, zmiana, slowo):
    p = rejestr.zaloz(korzen, "x")
    p.sciezka.mkdir(parents=True)
    with pytest.raises(rejestr.BladUstawien, match=slowo):
        rejestr.zmien_ustawienia(p, zmiana)
    assert not (p.sciezka / "projekt.json").exists()


def test_projekt_zalozony_przez_program_jest_na_liscie(korzen):
    pliki.zapisz(korzen, "projekty/sam/projekt.json", b"{}")
    pliki.zapisz(korzen, "projekty/zwykly-folder/a.txt", b"x")
    assert [x.nazwa for x in rejestr.w_folderze(korzen)] == ["sam"]
