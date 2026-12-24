"""Arkusz zrobiony programem dostaje krój pisma i wydruk, których program nie ustawił. Arkusz człowieka zostaje swój."""

import zipfile
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.pagebreak import Break

from openkamil import arkusz_wyniki


def _arkusz(p, szer=20, wierszy=60, autor="openpyxl", zmien=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Godziny Oli i 'reszty'"
    ws.append([f"Kolumna {i}" for i in range(7)])
    for i in range(wierszy):
        ws.append([i, "tekst", 2, 3, 4, 5, f"=C{i + 2}*2"])
    for c in ws[1]:
        c.font = Font(bold=True)
        ws.column_dimensions[c.column_letter].width = szer
    ws["B2"].font = Font(name="Georgia", italic=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    if zmien:
        zmien(ws)
    wb.properties.creator = autor
    wb.save(p)
    return p


def test_kroj_i_wydruk_z_programu(tmp_path):
    p = _arkusz(tmp_path / "a.xlsx")
    assert arkusz_wyniki.przelicz(p) == ""
    wb = load_workbook(p)
    ws = wb.active
    assert (ws["A1"].font.name, ws["A1"].font.sz, ws["A1"].font.b) == ("Calibri", 11, True)
    assert (ws["B2"].font.name, ws["B2"].font.i, ws["B2"].font.sz) == ("Georgia", True, 11)
    assert ws.sheet_properties.pageSetUpPr.fitToPage
    s = ws.page_setup
    assert (s.orientation, s.paperSize, s.fitToWidth, s.fitToHeight) == ("landscape", 9, 1, 0)
    assert ws.print_title_rows == "$1:$1" and ws.auto_filter.ref == "A1:G61"
    assert load_workbook(p, data_only=True).active["G2"].value == 4
    przed = p.read_bytes()
    arkusz_wyniki.przelicz(p)
    assert p.read_bytes() == przed  # drugi raz nie ma czego uzupełniać


def test_waski_i_krotki_arkusz_bez_zmian_wydruku(tmp_path):
    ws = load_workbook(_przeliczony(_arkusz(tmp_path / "a.xlsx", szer=10, wierszy=5))).active
    assert not ws.sheet_properties.pageSetUpPr.fitToPage and not ws.print_title_rows
    assert ws["A1"].font.name == "Calibri"


def _przeliczony(p):
    arkusz_wyniki.przelicz(p)
    return p


def _skala(ws):
    ws.page_setup.scale = 60


def _podzial(ws):
    ws.row_breaks.append(Break(id=20))


def _pionowo(ws):
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "portrait", 1, 0


@pytest.mark.parametrize("zmien", [_skala, _podzial])
def test_ustawienia_programu_zostaja(tmp_path, zmien):
    ws = load_workbook(_przeliczony(_arkusz(tmp_path / "a.xlsx", zmien=zmien))).active
    assert not ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.orientation is None


def test_ustawiony_uklad_zaczyna_dzialac(tmp_path):
    """Samo fitToWidth nic nie robi, dopóki arkusz nie ma włączonego dopasowania: programy o tym zapominają."""
    ws = load_workbook(_przeliczony(_arkusz(tmp_path / "a.xlsx", zmien=_pionowo))).active
    assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.orientation == "portrait"


def test_arkusz_czlowieka_zostaje_jaki_byl(tmp_path):
    p = _arkusz(tmp_path / "a.xlsx", autor="Ola")
    with zipfile.ZipFile(p) as z:
        style, zeszyt = z.read("xl/styles.xml"), z.read("xl/workbook.xml")
    arkusz_wyniki.przelicz(p)
    with zipfile.ZipFile(p) as z:
        assert z.read("xl/styles.xml") == style and z.read("xl/workbook.xml") == zeszyt
        assert b"landscape" not in z.read("xl/worksheets/sheet1.xml")


def _strony(p):
    ws = load_workbook(p).active
    return {c.coordinate: c.alignment.horizontal for w in ws for c in w if c.alignment.horizontal}


def test_naglowek_stoi_nad_swoimi_liczbami_a_data_nie_dotyka_tekstu(tmp_path):
    def tabela(ws):
        for w in ws["A1:G61"]:
            for c in w:
                c.value = None
        gruby = Font(bold=True)
        ws["A1"], ws["A1"].font = "Raport za 2026", gruby  # tytuł nad liczbą to nie nagłówek kolumny
        for i, x in enumerate(("Data", "Klient", "Kwota", "Razem", "Stan", "Sztuk", "Wpisy"), 1):
            ws.cell(3, i, x).font = gruby
        ws["F3"].alignment = Alignment(horizontal="left")  # program wybrał sam
        for i, x in enumerate((date(2026, 12, 1), "Ola", 5.5, "=C4*2", "=IF(C4>1,1,2)", 3, "=COUNTIF(B4:B9,B4)"), 1):
            ws.cell(4, i, x)
        ws["A4"].number_format, ws["D4"].number_format = "dd.mm.yyyy", "0.00"
        ws["A5"], ws["A5"].font = "Razem", gruby
        ws["B5"] = 7

    p = _przeliczony(_arkusz(tmp_path / "a.xlsx", zmien=tabela))
    assert _strony(p) == {
        "A3": "center",
        "A4": "center",
        "C3": "right",
        "D3": "right",
        "E3": "right",
        "F3": "left",
        "G3": "right",
    }
    ws = load_workbook(p).active
    assert ws["C3"].font.b and ws["C3"].font.name == "Calibri" and ws["A4"].value.day == 1
    assert load_workbook(p, data_only=True).active["D4"].value == 11
    przed = p.read_bytes()
    assert arkusz_wyniki.przelicz(p) == "" and p.read_bytes() == przed


def _szerokosci(ws):
    return {k: ws.column_dimensions[k].width for k in "ABCDEFG"}


def test_szeroki_arkusz_zawija_uwagi_zamiast_drukowac_sie_drobno(tmp_path):
    zdanie = (
        "Kwota na fakturze jest inna niż w umowie, trzeba zapytać dostawcę o korektę i poczekać z przelewem do piątku."
    )

    def tabela(ws):
        for i, s in zip("ABCDEFG", (10, 24, 14, 14, 12, 40, 105), strict=True):
            ws.column_dimensions[i].width = s
        for w in range(2, 7):
            ws.cell(w, 7, zdanie)
        ws.row_dimensions[3].height = 15
        ws["A64"] = "To jest długa uwaga pod tabelą, która czyta się w poprzek pustych pól obok " * 2
        ws["A66"] = "Scalony opis całego zestawienia, który ma swoje miejsce w kilku kolumnach naraz " * 2
        ws.merge_cells("A66:G66")

    p = _przeliczony(_arkusz(tmp_path / "a.xlsx", zmien=tabela))
    ws = load_workbook(p).active
    s = _szerokosci(ws)
    assert sum(s.values()) <= 150 and s["G"] < 105 and (s["A"], s["B"], s["C"]) == (10, 24, 14)
    assert ws["G2"].value == zdanie and ws["G2"].alignment.wrap_text and not ws["A64"].alignment.wrap_text
    assert ws["A2"].alignment.vertical == "center" and ws["A10"].alignment.vertical is None
    assert ws.row_dimensions[3].height >= 30 and ws.row_dimensions[2].height is None
    przed = p.read_bytes()
    assert arkusz_wyniki.przelicz(p) == "" and p.read_bytes() == przed


def test_tekst_za_liczba_ma_odstep(tmp_path):
    def tabela(ws):
        for w in range(2, 62):
            ws.cell(w, 4, "do zapłaty")
        ws["D3"].alignment = Alignment(horizontal="left")  # program wybrał sam

    ws = load_workbook(_przeliczony(_arkusz(tmp_path / "a.xlsx", zmien=tabela))).active
    assert [(ws[x].alignment.horizontal, ws[x].alignment.indent) for x in ("D1", "D2", "D3")] == [
        ("left", 1),
        ("left", 1),
        ("left", 0),
    ]
    assert ws["C1"].alignment.horizontal == "right" and ws["D1"].font.b


def test_kolumna_dopisana_przez_czlowieka_nie_styka_sie_z_liczbami(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Opis", "Kwota", "Uwagi Basi"])
    ws.append(["Znaczki", 58])
    ws.append(["Zaliczka", 300, "oddał 23.12"])
    for k in ("A1", "B1"):
        ws[k].font = Font(bold=True)
    plik = tmp_path / "kasa.xlsx"
    wb.save(plik)
    arkusz_wyniki.przelicz(plik)
    w = load_workbook(plik).active
    assert w["B1"].alignment.horizontal == "right"
    assert [(w[k].alignment.horizontal, w[k].alignment.indent) for k in ("C1", "C3")] == [("left", 1.0)] * 2


def test_naglowek_nad_formula_stoi_tak_jak_jej_wynik(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Osoba", "Wymiar", "Zaległy", "Razem", "Stan"])
    ws.append(["Anna", 26, 4, "=B2+C2", '=IF(D2>20,"dużo","mało")'])
    for k in ws[1]:
        k.font = Font(bold=True)
    plik = tmp_path / "urlopy.xlsx"
    wb.save(plik)
    arkusz_wyniki.przelicz(plik)
    w = load_workbook(plik).active
    assert [w.cell(1, k).alignment.horizontal for k in (3, 4)] == ["right", "right"]
    assert w["E1"].alignment.horizontal != "right"
