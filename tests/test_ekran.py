"""Części „Pokaż Kamilowi raz”, które nie potrzebują ekranu (działają na każdym systemie)."""

import sys
import zipfile

import pytest

from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran.arkusz import wiersze
from openkamil.ekran.obszar import obszar
from openkamil.pamiec import BladPamieci

TRESC = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
<office:body><office:spreadsheet><table:table table:name="zamowienia">
<table:table-row><table:table-cell office:value-type="string"><text:p>Data</text:p></table:table-cell>
<table:table-cell office:value-type="string"><text:p>Klient</text:p></table:table-cell>
<table:table-cell table:number-columns-repeated="1048570"/></table:table-row>
{wiersze}
<table:table-row table:number-rows-repeated="1048000"><table:table-cell table:number-columns-repeated="1024"/></table:table-row>
</table:table></office:spreadsheet></office:body></office:document-content>"""


def _komorka(typ, v):
    if typ == "string":
        return f'<table:table-cell office:value-type="string"><text:p>{v}</text:p></table:table-cell>'
    atr = "office:date-value" if typ == "date" else "office:value"
    return f'<table:table-cell office:value-type="{typ}" {atr}="{v}"><text:p>{v}</text:p></table:table-cell>'


def _wiersz(data, klient, produkt, ilosc, cena, wartosc):
    typy = ("date", "string", "string", "float", "float", "float")
    tresc = "".join(_komorka(t, v) for t, v in zip(typy, (data, klient, produkt, ilosc, cena, wartosc), strict=True))
    return f"<table:table-row>{tresc}</table:table-row>"


def _ods(tmp_path, *rows):
    p = tmp_path / "zamowienia.ods"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("content.xml", TRESC.format(wiersze="".join(_wiersz(*r) for r in rows)))
    return p


def test_arkusz_czyta_wiersze_i_obcina_powtorzenia(tmp_path):
    p = _ods(tmp_path, ("2026-12-01", "Nowak sp. z o.o.", "Krzesło", 4, 349, 1396))
    w = wiersze(p)
    assert w[0] == ["Data", "Klient"]
    assert w[1] == ["2026-12-01", "Nowak sp. z o.o.", "Krzesło", 4.0, 349.0, 1396.0]
    assert len(w) == 2  # milion pustych wierszy na końcu nie trafia do wyniku


def test_plik_zapisany_w_innym_programie_czyta_sie_tak_samo(tmp_path, monkeypatch):
    from openpyxl import Workbook

    monkeypatch.setattr(ne, "_katalogi", lambda: [tmp_path.resolve()])
    wb = Workbook()
    wb.active.append(["trener", "stawka"])
    wb.active.append(["Ola", 120])
    wb.save(tmp_path / "stawki.xlsx")
    (tmp_path / "notatka.txt").write_text("Ola od lutego 130 zł", encoding="utf-8")
    _ods(tmp_path, ("2026-12-01", "Nowak", "Krzesło", 4, 349, 1396))
    (tmp_path / "folder").mkdir()
    assert "Ola" in ne._arkusz(None, {"sciezka": str(tmp_path / "stawki.xlsx")})
    assert "130 zł" in ne._arkusz(None, {"sciezka": "notatka.txt"})
    assert "Krzesło | 4 | 349" in ne._arkusz(None, {"sciezka": "zamowienia.ods"})
    with pytest.raises(BladPamieci, match="folder"):
        ne._arkusz(None, {"sciezka": "folder"})


def test_sprawdzenie_bierze_nowy_wiersz_klienta(tmp_path):
    from openkamil.ekran.pokaz import sprawdz_wiersz

    p = _ods(
        tmp_path,
        ("2026-12-01", "Nowak sp. z o.o.", "Krzesło", 4, 349, 1396),
        ("2026-12-12", "Nowak sp. z o.o.", "Lampa", 15, 129, 1935),
    )
    r = sprawdz_wiersz(p, "nowak", 15)
    assert r["ok"] and r["wiersz"] == 3
    zly = _ods(tmp_path, ("2026-12-12", "Kowalski", "Krzesło", 20, 349, 6900))
    assert not sprawdz_wiersz(zly, "Kowalski", 20)["ok"]  # wartość ≠ ilość × cena


@pytest.mark.parametrize("skrot", ["cmd+s", "CMD+S", "command+s", "cmd+shift+s", "cmd+p", "cmd+q", "cmd+w"])
def test_skroty_zapisu_tylko_przez_zgode(monkeypatch, skrot):
    monkeypatch.setattr(ne, "_mac", lambda: pytest.fail("nie wolno nacisnąć"))
    with pytest.raises(BladPamieci, match="ekran_zatwierdz_(i_zapisz|krok)"):
        ne._klawisz(None, {"skrot": skrot})


@pytest.mark.parametrize("nazwa", ["Save", "Save As…", "Zapisz", "Wyślij", "Export Directly as PDF", "Print", "Drukuj"])
def test_przyciski_zapisu_tylko_przez_zgode(nazwa):
    with pytest.raises(BladPamieci):
        ne._sprawdz_cel(False, nazwa)


@pytest.mark.parametrize("nazwa", ["A6", "Sort Ascending", "Name Box", "Zapisywanie automatyczne", ""])
def test_zwykle_elementy_mozna_klikac(nazwa):
    ne._sprawdz_cel(False, nazwa)


def test_pola_hasla_nie_klikamy():
    with pytest.raises(BladPamieci, match="haseł"):
        ne._sprawdz_cel(True, "Hasło")


def test_pliki_tylko_z_udostepnionych_katalogow(tmp_path, monkeypatch):
    dozwolony = tmp_path / "Magazyn"
    dozwolony.mkdir()
    (dozwolony / "a.ods").write_bytes(b"x")
    (tmp_path / "b.ods").write_bytes(b"x")
    monkeypatch.setattr(ne, "_katalogi", lambda: [dozwolony.resolve()])
    assert ne._sciezka({"sciezka": str(dozwolony / "a.ods")}).name == "a.ods"
    assert ne._sciezka({"sciezka": "a.ods"}) == (dozwolony / "a.ods").resolve()  # sama nazwa z tytułu okna
    for zla in (tmp_path / "b.ods", dozwolony / ".." / "b.ods", "../b.ods"):
        with pytest.raises(BladPamieci, match="poza katalogami"):
            ne._sciezka({"sciezka": str(zla)})


def test_obszar(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_EKRAN_OBSZAR", raising=False)
    assert obszar(1920, 1080) == (0, 0, 1920, 1080)
    monkeypatch.setenv("OPENKAMIL_EKRAN_OBSZAR", "0,0,720,1080")
    assert obszar(1920, 1080) == (0, 0, 720, 1080)
    monkeypatch.setenv("OPENKAMIL_EKRAN_OBSZAR", "zle")
    assert obszar(1920, 1080) == (0, 0, 1920, 1080)


def test_procedura_nie_widzi_hasel():
    from openkamil.ekran.pokaz import _kroki_tekstem

    n = {
        "kroki": [
            {"typ": "wpisano", "tekst": None, "haslo": True, "pole": {"rola": "TextField", "haslo": True}},
            {"typ": "wpisano", "tekst": "Kowalski", "haslo": False},
        ]
    }
    t = _kroki_tekstem(n)
    assert "treść pominięta" in t and "Kowalski" in t


def test_blad_programu_na_ekranie_mowi_co_dalej():
    def _kliknij(_p, _a):
        raise RuntimeError("element zniknął")

    with pytest.raises(BladPamieci) as e:
        ne._co_dalej(_kliknij)(None, {})
    tekst = str(e.value)
    assert "element zniknął" in tekst and "ekran_drzewo" in tekst and "bez zgadywania" in tekst


@pytest.mark.skipif(sys.platform == "win32", reason="zgoda macOS na nagrywanie ekranu; na Windowsie jej nie ma")
def test_zrzut_bez_zgody_nagrywania_kieruje_do_drzewa(monkeypatch):
    monkeypatch.setattr(ne.zm, "stan", lambda z: z != "nagrywanie")
    monkeypatch.setattr(ne, "_mac", lambda: pytest.fail("bez zgody nie robimy zrzutu"))
    with pytest.raises(BladPamieci) as e:
        ne._zrzut(None, {})
    assert "ekran_drzewo" in str(e.value) and "Nagrywanie ekranu" in str(e.value)


def test_arkusz_czytaj_otwiera_kazdy_plik_nie_tylko_ods(tmp_path, monkeypatch):
    import zipfile

    from openpyxl import Workbook

    from openkamil import dysk
    from openkamil.ekran import narzedzia_ekranu as ne

    monkeypatch.setattr(ne, "_katalogi", lambda: [tmp_path])
    monkeypatch.setattr(dysk, "foldery", lambda: [tmp_path])
    w = Workbook()
    w.active.append(["Towar", "Sztuk"])
    w.active.append(["Rękawice", 40])
    w.save(tmp_path / "stan.xlsx")
    (tmp_path / "stan.csv").write_text("Towar;Sztuk\nKaski;7\n")
    with zipfile.ZipFile(tmp_path / "stan.ods", "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr(
            "content.xml",
            '<o:document-content xmlns:o="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><o:body><o:spreadsheet><table:table>'
            '<table:table-row><table:table-cell o:value-type="string"><text:p>Taczki</text:p></table:table-cell>'
            "</table:table-row></table:table></o:spreadsheet></o:body></o:document-content>",
        )
    for nazwa, slowo in (("stan.xlsx", "Rękawice"), ("stan.csv", "Kaski"), ("stan.ods", "Taczki")):
        assert slowo in ne._arkusz(None, {"sciezka": nazwa}), nazwa


PROGRAMY = "AppData/Roaming/Poczta/list.txt" if sys.platform == "win32" else "Library/Mail/list.txt"


@pytest.mark.parametrize("gdzie", ["klucz.pem", PROGRAMY, "dane-kamila/baza.txt"])
def test_arkusz_czytaj_nie_otwiera_kluczy_ani_ustawien_programow(tmp_path, monkeypatch, gdzie):
    """Kopia albo cudza treść może podać ścieżkę: zamknięte jest to samo, co w dysk_lista, z drogą dalej."""
    from types import SimpleNamespace

    from openkamil.ekran import narzedzia_ekranu as ne
    from openkamil.pamiec import BladPamieci

    monkeypatch.setattr(ne, "_katalogi", lambda: [tmp_path])
    monkeypatch.setattr(ne, "ustawienia", lambda: SimpleNamespace(katalog_danych=tmp_path / "dane-kamila"))
    plik = tmp_path / gdzie
    plik.parent.mkdir(parents=True, exist_ok=True)
    plik.write_text("tajne")
    with pytest.raises(BladPamieci, match="zapisz go w programie w Dokumentach"):
        ne._arkusz(None, {"sciezka": str(plik)})
