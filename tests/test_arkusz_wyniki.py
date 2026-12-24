"""Wyniki formuł w gotowym Excelu: sumy widać też tam, gdzie nikt nie liczy (podgląd na Macu, Slack, telefon)."""

import re
import tracemalloc
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest
import xlsxwriter
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font

from openkamil import arkusz_wyniki
from openkamil.arkusz_wyniki import przelicz


def _arkusz(tmp_path: Path, komorki: dict, inne: dict[str, list[list]] | None = None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Dane"
    for adres, v in komorki.items():
        ws[adres] = v
    for nazwa, wiersze in (inne or {}).items():
        nowy = wb.create_sheet(nazwa)
        for w in wiersze:
            nowy.append(w)
    plik = tmp_path / "plik.xlsx"
    wb.save(plik)
    return plik


def _wynik(plik: Path, adres: str, arkusz: str = "Dane"):
    return load_workbook(plik, data_only=True)[arkusz][adres].value


WYDATKI = [
    ["Data", "Dostawca", "Nr", "Kategoria", "Kwota"],
    [date(2026, 11, 3), "Papier i Spółka", "1/11", "Biuro", 120.10],
    [date(2026, 11, 9), "Stacja 24", "2/11", "Paliwo", 310.20],
    [date(2026, 11, 20), "Stacja 24", "3/11", "paliwo", 89.70],
    [date(2026, 12, 1), "Kawa", "4/12", "Biuro", 45],
]


def test_podsumowanie_wydatkow_ma_sumy_bez_excela(tmp_path):
    """Plik z testu na żywo: podgląd pokazywał 0,00 zł, choć w rozmowie suma była dobra."""
    plik = _arkusz(
        tmp_path,
        {
            "A2": "Biuro", "B2": "=COUNTIF(Wydatki!D:D,A2)", "C2": "=SUMIF(Wydatki!D:D,A2,Wydatki!E:E)", "D2": "=C2/$C$4",
            "A3": "Paliwo", "B3": "=COUNTIF(Wydatki!D:D,A3)", "C3": "=SUMIF(Wydatki!D:D,A3,Wydatki!E:E)", "D3": "=C3/$C$4",
            "B4": "=SUM(B2:B3)", "C4": "=SUM(C2:C3)", "B5": "=B4+COUNT(Powtórzenia!E:E)", "C5": "=C4+SUM(Powtórzenia!E:E)",
        },
        {"Wydatki": WYDATKI, "Powtórzenia": [["", "", "", "", "Kwota"], ["", "", "", "", 10.5]]},
    )  # fmt: skip
    assert _wynik(plik, "C4") is None
    assert przelicz(plik) == ""
    assert [_wynik(plik, a) for a in ("B2", "B3", "B4", "B5")] == [2, 2, 4, 5]
    assert _wynik(plik, "C4") == pytest.approx(565.0)
    assert _wynik(plik, "C5") == pytest.approx(575.5)
    assert _wynik(plik, "D2") == pytest.approx(165.1 / 565)
    assert load_workbook(plik)["Dane"]["C4"].value == "=SUM(C2:C3)"  # formuła zostaje


@pytest.mark.parametrize(
    ("formula", "wynik"),
    [
        ("=-2^2", 4),
        ("=2+3*4-6/2", 11),
        ("=50%*8", 4),
        ('="Razem: "&B1&" zł"', "Razem: 12,5 zł"),
        ("=ROUND(2.675,2)", 2.68),
        ("=ROUND(-1.5,0)", -2),
        ("=ROUND(B1*1.23,2)", 15.38),
        ('=IF(B1>10,"dużo","mało")', "dużo"),
        ("=IF(B1<10,1/0,7)", 7),
        ('=IFERROR(1/0,"brak")', "brak"),
        ("=AND(B1>1,B2>1)", True),
        ('=SUMIFS(Wydatki!E:E,Wydatki!D:D,"Paliwo",Wydatki!A:A,">="&DATE(2026,11,10))', 89.7),
        ('=COUNTIFS(Wydatki!B:B,"stacja*",Wydatki!E:E,">100")', 1),
        ('=COUNTIF(Wydatki!B2:B9,"")', 4),
        ('=AVERAGEIF(Wydatki!D:D,"Biuro",Wydatki!E:E)', 82.55),
        ('=_xlfn.MAXIFS(Wydatki!E:E,Wydatki!D:D,"Paliwo")', 310.2),
        ('=VLOOKUP("4/12",Wydatki!C:E,3,FALSE)', 45),
        ('=INDEX(Wydatki!B:B,MATCH("3/11",Wydatki!C:C,0))', "Stacja 24"),
        ('=_xlfn.XLOOKUP("nie ma",Wydatki!C:C,Wydatki!E:E,"brak")', "brak"),
        ('=_xlfn.XLOOKUP("1*",Wydatki!C:C,Wydatki!E:E,"brak")', "brak"),  # dosłownie, bez wzoru
        ('=_xlfn.XLOOKUP("1/11",Wydatki!C:C,Wydatki!E:E,NA())', 120.10),  # zapas liczy się tylko, gdy potrzebny
        ('=IFERROR(_xlfn.XLOOKUP(1/0,Wydatki!C:C,Wydatki!E:E,"brak"),"zła wartość")', "zła wartość"),
        ('=IF(ISNUMBER(SEARCH("kawa",Wydatki!B2)),"tak","nie")', "nie"),
        ('=IF(ISNUMBER(SEARCH("spółka",Wydatki!B2)),"tak","nie")', "tak"),
        ("=ISTEXT(1/0)", False),
        ("=ISBLANK(NA())", False),
        ("=ISBLANK(Z99)", True),
        ("=YEAR(Z99)*100+MONTH(Z99)", 190001),
        ("=INDEX(Wydatki!E:E,900)", 0),
        ('=SUMPRODUCT((Wydatki!D2:D5="Biuro")*Wydatki!E2:E5)', 165.1),
        ("=SUMPRODUCT(--(MONTH(B3)=11),B1)", 12.5),
        ("=B4-B3", 30),
        ("=EOMONTH(B3,1)-B3", 58),
        ('=TEXT(B3,"dd.mm.yyyy")', "03.11.2026"),
        ('=TEXT(12345.6,"#,##0.00 zł")', "12\u00a0345,60 zł"),
        ("=SUBTOTAL(9,Wydatki!E2:E5)", 565),
        ("=MAX(Wydatki!E2:E5)-SMALL(Wydatki!E2:E5,1)", 265.2),
        ("=0.3-0.1-0.2=0", True),
        ("=SUM(B1,B9,TRUE)", 13.5),
        ("=B9", 0),
        ("=SUM(Stawki)", 31),
        ("=ROUND(PMT(0.01,12,-1000),2)", 88.85),
        ("=NETWORKDAYS(B3,B4)", 23),
    ],
)
def test_liczy_jak_excel(tmp_path, formula, wynik):
    from openpyxl.workbook.defined_name import DefinedName

    plik = _arkusz(
        tmp_path,
        {"A1": formula, "B1": 12.5, "B2": 3, "B3": datetime(2026, 11, 3), "B4": date(2026, 12, 3)},
        {"Wydatki": WYDATKI, "Stawki VAT": [[23], [8]]},
    )
    wb = load_workbook(plik)
    wb.defined_names["Stawki"] = DefinedName("Stawki", attr_text="'Stawki VAT'!$A$1:$A$2")
    wb["Dane"]["A1"].number_format = "General"
    wb.save(plik)
    assert ("polski Excel" in przelicz(plik)) == formula.startswith("=TEXT(")
    w = _wynik(plik, "A1")
    assert w == (pytest.approx(wynik) if isinstance(wynik, float) else wynik)
    assert isinstance(w, bool) == isinstance(wynik, bool)


def test_formula_z_bledem_wraca_do_modelu_z_adresem(tmp_path):
    plik = _arkusz(tmp_path, {"A1": "=5/B1", "A2": "=SUM(A1:A1)", "A3": '=VLOOKUP("x",C1:D3,2,0)', "A4": "=1+1"})
    uwaga = przelicz(plik)
    assert "Dane!A1 #DIV/0!" in uwaga and "Dane!A2 #DIV/0!" in uwaga and "Dane!A3 #N/A" in uwaga
    assert "Popraw" in uwaga
    assert _wynik(plik, "A1") == "#DIV/0!"
    assert _wynik(plik, "A4") == 2


@pytest.mark.parametrize(
    ("formula", "co"),
    [
        ("=SUMA(B1:B3)", "po angielsku (SUM"),
        ("=SUM(B1;B2)", "przecinek"),
        ("=SUM(Nie_ma!A1:A3)", "nie ma arkusza"),
        ("=A1+1", "sama z siebie"),
        ("=SUM(Kwoty)", "nie ma nazwy"),
    ],
)
def test_formula_ktorej_excel_nie_policzy(tmp_path, formula, co):
    plik = _arkusz(tmp_path, {"A1": formula, "B1": 1})
    uwaga = przelicz(plik)
    assert "Dane!A1" in uwaga and co in uwaga and "Excel nie policzy" in uwaga


@pytest.mark.parametrize(
    "formula",
    ["=XIRR(B1:B3,C1:C3)", '=B4+1', "=B1:B3*2", "=SUM((B1:B3=1)*1)", '=TEXT(B1,"mmmm")', '=COUNTIF(B:B,"")'],
)  # fmt: skip
def test_czego_nie_wiemy_na_pewno_tego_nie_zgadujemy(tmp_path, formula):
    plik = _arkusz(tmp_path, {"A1": formula, "A2": "=A1", "A3": "=SUM(B1:B3)", "B1": 1, "B2": 2, "B4": "1,5"})
    uwaga = przelicz(plik)
    assert "Dane!A1" in uwaga and "Dane!A2" in uwaga and "zapisz je jako liczby" in uwaga
    assert _wynik(plik, "A1") is None and _wynik(plik, "A3") == 3


def test_nowsze_funkcje_dostaja_przedrostek_bez_ktorego_excel_pokazuje_name(tmp_path):
    plik = _arkusz(tmp_path, {"A1": '=XLOOKUP("a",B1:B2,C1:C2,"IFS(")', "B1": "a", "C1": 7})
    assert przelicz(plik) == ""
    assert load_workbook(plik)["Dane"]["A1"].value == '=_xlfn.XLOOKUP("a",B1:B2,C1:C2,"IFS(")'
    assert _wynik(plik, "A1") == 7
    przelicz(plik)
    assert "_xlfn._xlfn" not in load_workbook(plik)["Dane"]["A1"].value


def test_dlugie_saldo_w_obie_strony(tmp_path):
    n = 3000
    komorki = {f"A{i}": 1 for i in range(1, n + 1)}
    komorki |= {"B1": "=A1"} | {f"B{i}": f"=B{i - 1}+A{i}" for i in range(2, n + 1)}
    komorki |= {f"C{n}": f"=A{n}"} | {f"C{i}": f"=C{i + 1}+A{i}" for i in range(1, n)}
    plik = _arkusz(tmp_path, komorki)
    assert przelicz(plik) == ""
    assert _wynik(plik, f"B{n}") == n and _wynik(plik, "C1") == n


def test_petla_przez_wiele_komorek_nie_wiesza(tmp_path):
    n = 200
    plik = _arkusz(tmp_path, {f"A{i}": f"=A{i % n + 1}+1" for i in range(1, n + 1)} | {"B1": "=1+1"})
    assert "pętla" in przelicz(plik)
    assert _wynik(plik, "B1") == 2


def test_wyglad_wykres_i_tekst_zostaja(tmp_path):
    wb = Workbook()
    ws = wb.active
    for w in (["Mies.", "Kwota"], ['XI <&> "ą"', 10], ["XII", 20], ["Razem", "=SUM(B2:B3)"]):
        ws.append(w)
    ws["B4"].font = Font(bold=True)
    ws["B4"].number_format = '#,##0.00 "zł"'
    ws["C4"].font = Font(bold=True)  # pusta komórka ze stylem tuż za formułą
    ws["D4"] = "koniec"
    wykres = BarChart()
    wykres.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    ws.add_chart(wykres, "F2")
    plik = tmp_path / "a.xlsx"
    wb.save(plik)
    przed = {i.filename for i in zipfile.ZipFile(plik).infolist()}
    prawa = plik.stat().st_mode
    assert przelicz(plik) == ""
    assert {i.filename for i in zipfile.ZipFile(plik).infolist()} == przed
    assert plik.stat().st_mode == prawa
    po = load_workbook(plik).active
    assert po["B4"].font.bold and po["B4"].number_format == '#,##0.00 "zł"' and len(po._charts) == 1
    assert po["A2"].value == 'XI <&> "ą"' and po["D4"].value == "koniec"
    assert _wynik(plik, "B4", po.title) == 30
    assert list(tmp_path.iterdir()) == [plik]


def test_xlsxwriter_zero_i_wyniki_zapisane_przez_program(tmp_path):
    plik = tmp_path / "x.xlsx"
    with xlsxwriter.Workbook(plik) as wb:
        ws = wb.add_worksheet("Dane")
        ws.write_column("A1", [1, 2])
        ws.write_formula("B1", "=SUM(A1:A2)")  # xlsxwriter zapisuje tu 0
        ws.write_formula("B2", "=XIRR(A1:A2,A1:A2)", None, 0.12)
        ws.write_formula("B3", "=B2*2")
    assert przelicz(plik) == ""
    assert [_wynik(plik, a) for a in ("B1", "B2", "B3")] == [3, 0.12, 0.24]


def test_inne_pliki_i_uszkodzone(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text("=1+1")
    assert przelicz(csv) == "" and csv.read_text() == "=1+1"
    zly = tmp_path / "zly.xlsx"
    zly.write_bytes(b"to nie jest zip")
    assert "nie otwiera się" in przelicz(zly)
    bez = _arkusz(tmp_path, {"A1": 5})
    przed = bez.read_bytes()
    assert przelicz(bez) == "" and bez.read_bytes() == przed


def test_za_dlugo_albo_za_duzo_mowi_co_dalej(tmp_path, monkeypatch):
    plik = _arkusz(tmp_path, {"A1": "=1+1"})
    monkeypatch.setattr(arkusz_wyniki, "CZAS_S", -1)
    assert "za długo" in przelicz(plik)
    monkeypatch.setattr(arkusz_wyniki, "MAX_ROZPAKOWANE", 10)
    assert "za duży" in przelicz(plik)
    assert przelicz(_arkusz(tmp_path, {"A1": 5})) == ""  # duży, ale bez formuł: nie ma o czym mówić


def test_za_waska_kolumna_sama_sie_poszerza(tmp_path):
    """Excel pokazuje „####” zamiast kwoty albo daty, która się nie mieści; plik bez formuł też to ma."""
    from openpyxl.worksheet.dimensions import ColumnDimension

    wb = Workbook()
    ws = wb.active
    ws.title = "Dane"
    for w in ([123456.78, 5, 0.25, date(2026, 11, 3), 7], [1, 123456.78, 1.5, date(2026, 11, 3), "=E1*1000000"]):
        ws.append(w)
    ws["C1"].number_format = "0%"
    ws["A1"].number_format = '#,##0.00 "zł"'
    ws["B2"].number_format = "#,##0.00 [$zł-415]"
    ws["E2"].number_format = "#,##0.00"
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["D"] = ColumnDimension(ws, index="D", min=4, max=6, width=5, customWidth=True)
    plik = tmp_path / "a.xlsx"
    wb.save(plik)
    assert przelicz(plik) == ""
    xml = zipfile.ZipFile(plik).read("xl/worksheets/sheet1.xml").decode()
    kolumny = [dict(re.findall(r'(\w+)="([^"]*)"', k)) for k in re.findall("<col ([^>]*)>", xml)]
    szer = {int(k["min"]): float(k["width"]) for k in kolumny}
    assert szer == {1: 15, 2: 16, 4: 12, 5: 14, 6: 5}
    assert _wynik(plik, "E2") == 7_000_000
    przelicz(plik)  # drugi raz nic już nie zmienia
    assert zipfile.ZipFile(plik).read("xl/worksheets/sheet1.xml").decode() == xml


def test_uciety_tekst_poszerza_tylko_kolumne_bez_wlasnej_szerokosci(tmp_path):
    wb = Workbook()
    ws = wb.active
    for w in (["Kwiaciarnia Mak", "Faktura VAT 12/2026", 1], ["x" * 90, "a", 2], [None, None, "długi opis na końcu"]):
        ws.append(w)
    ws.column_dimensions["B"].width = 10  # tak chciał autor
    plik = tmp_path / "a.xlsx"
    wb.save(plik)
    assert przelicz(plik) == ""
    po = load_workbook(plik).active.column_dimensions
    assert po["A"].width == 52 and po["B"].width == 10 and "C" not in po


# --- pamięć i cudze pliki ---------------------------------------------------------------------------------------------
def _szczyt_mb(plik: Path) -> float:
    tracemalloc.start()
    try:
        assert przelicz(plik) == ""
        return tracemalloc.get_traced_memory()[1] / 1e6
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("zablakana", ["XFD2000", "XFD1048576", "A1048576"])
def test_zablakana_komorka_na_koncu_arkusza_nie_zjada_pamieci(tmp_path, zablakana):
    plik = _arkusz(tmp_path, {"A1": 1, "A2": 2, "B1": "=SUM(A1:A2)", zablakana: 1})
    assert _szczyt_mb(plik) < 30
    assert _wynik(plik, "B1") == 3


def test_suma_narastajaca_w_dlugim_arkuszu_ma_limit_pamieci(tmp_path, monkeypatch):
    monkeypatch.setattr(arkusz_wyniki, "MAX_PAMIEC", 50_000)
    komorki = {f"A{i}": i for i in range(1, 1001)} | {f"B{i}": f"=SUM(A$1:A{i})" for i in range(1, 1001)}
    plik = _arkusz(tmp_path, komorki)
    assert _szczyt_mb(plik) < 20  # bez limitu: pół miliona zapamiętanych komórek
    assert _wynik(plik, "B1000") == 500500


def _policzony_w_excelu(plik: Path, wyniki: dict[str, str]) -> None:
    """Plik taki, jaki zapisuje Excel: formuły z wynikami i bez polecenia przeliczenia po otwarciu."""
    with zipfile.ZipFile(plik) as z:
        czesci = {i.filename: z.read(i) for i in z.infolist()}
    czesci["xl/workbook.xml"] = re.sub(rb' fullCalcOnLoad="1"', b"", czesci["xl/workbook.xml"])
    arkusz = czesci["xl/worksheets/sheet1.xml"].decode()
    for adres, v in wyniki.items():
        arkusz, ile = re.subn(rf'(<c r="{adres}"[^>]*><f>[^<]*</f>)<v\s*/?>(?:</v>)?', rf"\g<1><v>{v}</v>", arkusz)
        assert ile == 1
    czesci["xl/worksheets/sheet1.xml"] = arkusz.encode()
    with zipfile.ZipFile(plik, "w") as z:
        for nazwa, dane in czesci.items():
            z.writestr(nazwa, dane)


def test_zero_policzone_przez_excel_zostaje(tmp_path):
    plik = _arkusz(tmp_path, {"A1": 5, "B1": "=A1*2", "C1": "=A1+1"})
    _policzony_w_excelu(plik, {"B1": "0", "C1": "6"})  # Excel wie coś, czego my nie wiemy
    przed = plik.read_bytes()
    assert przelicz(plik) == "" and plik.read_bytes() == przed

    plik = _arkusz(tmp_path, {"A1": 5, "B1": "=A1*2", "C1": "=A1+1"})
    _policzony_w_excelu(plik, {"B1": "0"})  # jedna formuła bez wyniku: dopisujemy tylko ją
    assert przelicz(plik) == ""
    assert [_wynik(plik, a) for a in ("B1", "C1")] == [0, 6]


def test_niezmieniona_kopia_zalacznika_zostaje_a_zmieniona_dostaje_wyniki(tmp_path):
    (zalaczniki := tmp_path / "zalaczniki").mkdir()
    plik = _arkusz(tmp_path, {"A1": 5, "B1": "=A1*2"})
    (zalaczniki / "od klienta.xlsx").write_bytes(plik.read_bytes())
    przed = plik.read_bytes()
    assert przelicz(plik, [None, tmp_path / "nie ma", zalaczniki]) == "" and plik.read_bytes() == przed
    wb = load_workbook(plik)
    wb["Dane"]["A1"] = 7
    wb.save(plik)
    assert przelicz(plik, [zalaczniki]) == "" and _wynik(plik, "B1") == 14


def test_text_ktory_polski_excel_pokaze_inaczej_wraca_z_adresem(tmp_path):
    plik = _arkusz(tmp_path, {"A1": date(2026, 12, 21), "B1": '=TEXT(A1,"yyyy-mm")', "C1": '=TEXT(A1,"dd-mm")'})
    uwaga = przelicz(plik)
    assert "Dane!B1" in uwaga and "Dane!C1" not in uwaga and "YEAR" in uwaga
    assert _wynik(plik, "B1") == "2026-12"


@pytest.mark.parametrize(
    ("wzor", "dobry"),
    [
        ("DD.MM.YYYY", "dd.mm.yyyy"),  # podgląd na Macu: 309.11.2026
        ("YYYY-MM-DD HH:MM:SS", "yyyy-mm-dd hh:mm:ss"),
        ('DD MMMM YYYY "R. DZIEŃ"', 'dd mmmm yyyy "R. DZIEŃ"'),
        ("dd.mm.rrrr gg:mm", "dd.mm.yyyy hh:mm"),  # polskie litery z okna Excela, w pliku nic nie znaczą
        ("[$-415]D MMM YYYY;@", "[$-415]d mmm yyyy;@"),
        ("[HH]:MM", "[hh]:mm"),
        ("[Red]H:MM AM/PM", "[Red]h:mm AM/PM"),
        ("yyyy\\R\\.", "yyyy\\R\\."),
        ('#,##0.00 "PLN HMS"', '#,##0.00 "PLN HMS"'),
        ("[Red]0.0%", "[Red]0.0%"),
        ("General", "General"),
    ],
)
def test_format_daty_czytelny_w_kazdym_podgladzie(wzor, dobry):
    assert arkusz_wyniki._format_daty(wzor) == dobry


def test_daty_z_wlasnego_kodu_maja_dobry_format(tmp_path):
    """Z formułami i bez, w komórkach, formatowaniu warunkowym i na osi wykresu; reszta pliku zostaje."""
    for z_formula in (False, True):
        plik = tmp_path / f"wydatki {z_formula}.xlsx"
        with xlsxwriter.Workbook(plik) as wb:
            ws = wb.add_worksheet("Dane")
            data = wb.add_format({"num_format": 'DD.MM.YYYY "r. & D"', "bold": True})
            for i, w in enumerate(WYDATKI[1:]):
                ws.write_datetime(i, 0, datetime.combine(w[0], datetime.min.time()), data)
                ws.write_number(i, 1, w[4], wb.add_format({"num_format": '#,##0.00 "ZŁ MD"'}))
            if z_formula:
                ws.write_formula("B6", "=SUM(B1:B4)")
            wykres = wb.add_chart({"type": "line"})
            wykres.add_series({"categories": "=Dane!$A$1:$A$4", "values": "=Dane!$B$1:$B$4"})
            wykres.set_x_axis({"date_axis": True, "num_format": "DD.MM"})
            ws.insert_chart("D2", wykres)
        assert przelicz(plik) == ""
        ws = load_workbook(plik)["Dane"]
        assert ws["A1"].number_format == 'dd.mm.yyyy "r. & D"' and ws["A1"].font.bold
        assert ws["A1"].value == datetime(2026, 11, 3) and ws["B1"].number_format == '#,##0.00 "ZŁ MD"'
        with zipfile.ZipFile(plik) as z:
            assert z.testzip() is None and b'formatCode="dd.mm"' in z.read("xl/charts/chart1.xml")
        if z_formula:
            assert _wynik(plik, "B6") == pytest.approx(565)
        przed = plik.read_bytes()
        assert przelicz(plik) == "" and plik.read_bytes() == przed
