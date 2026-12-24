"""Zmiany w gotowym pliku: zmienia się tylko to, o co ktoś prosi, a wygląd, formuły i reszta pliku zostają."""

import zipfile
from datetime import date

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.styles.numbers import is_date_format
from openpyxl.worksheet.table import Table, TableStyleInfo
from pptx import Presentation

from openkamil import arkusz_wyniki, zmiany_arkusza, zmiany_dokumentu
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików


# --- Excel ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def cennik(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Cennik"
    ws.append(["Usługa", "Ilość", "Cena", "Wartość"])
    for i, (n, ile, cena) in enumerate([("Montaż", 2, 100), ("Serwis", 1, 250.5), ("Dojazd", 3, 40)], 2):
        ws.append([n, ile, cena, f"=B{i}*C{i}"])
    ws.append(["Razem", None, None, "=SUM(D2:D4)"])
    for w in ws["C2:D5"]:
        for k in w:
            k.number_format = "#,##0.00"
    ws["A5"].font = Font(bold=True)
    ws["A2"].fill = PatternFill("solid", fgColor="FFEE00")
    wykres = BarChart()
    wykres.add_data(Reference(ws, min_col=4, min_row=1, max_row=4), titles_from_data=True)
    ws.add_chart(wykres, "F2")
    drugi = wb.create_sheet("Podsumowanie")
    drugi["A1"] = "=Cennik!D5*1.23"
    drugi["A2"] = "=SUM(Cennik!B:B)"
    plik = tmp_path / "Cennik.xlsx"
    wb.save(plik)
    return plik


def _zmien(plik, tmp_path, *zmiany):
    cel = tmp_path / "po.xlsx"
    # Skoroszyt ma dwa arkusze, więc zmiana mówi, w którym; adres „Podsumowanie!B1” mówi to sam.
    zmiany = [z if "!" in z.get("komorki", "") else {"arkusz": "Cennik", **z} for z in zmiany]
    opisy, uwagi = zmiany_arkusza.zmien(plik, cel, zmiany)
    uwaga = arkusz_wyniki.przelicz(cel, od_nowa=True)
    return load_workbook(cel), load_workbook(cel, data_only=True), opisy, [*uwagi, *([uwaga] if uwaga else [])]


def test_komorka_i_sumy_od_nowa(cennik, tmp_path):
    arkusz_wyniki.przelicz(cennik)  # plik ma już wyniki, jak po zapisie w Excelu
    f, w, opisy, uwagi = _zmien(cennik, tmp_path, {"komorki": "C2", "wartosc": 150})
    assert w["Cennik"]["D2"].value == 300 and w["Cennik"]["D5"].value == 670.5
    assert w["Podsumowanie"]["A1"].value == pytest.approx(824.715)
    assert f["Cennik"]["D5"].value == "=SUM(D2:D4)" and not uwagi
    assert "100" in opisy[0] and "150" in opisy[0]


def test_podwyzka_calej_kolumny_i_wyglad(cennik, tmp_path):
    f, w, _, _ = _zmien(cennik, tmp_path, {"komorki": "C2:C4", "przelicz": "ROUND(X*1.08,2)"})
    assert [w["Cennik"][f"C{i}"].value for i in (2, 3, 4)] == [108, 270.54, 43.2]
    assert f["Cennik"]["C3"].number_format == "#,##0.00"
    assert f["Cennik"]["A2"].fill.fgColor.rgb.endswith("FFEE00") and f["Cennik"]["A5"].font.bold


def test_nowa_kolumna_nalezy_do_listy(cennik, tmp_path):
    wb = load_workbook(cennik)
    a = wb["Cennik"]
    for k in a[1]:
        k.font = Font(bold=True)
    a.auto_filter.ref = "A1:D5"
    a["D5"].font = Font(bold=True)
    wb.save(cennik)
    f, w, _, uwagi = _zmien(
        cennik,
        tmp_path,
        {"komorki": "E2:E4", "wartosc": "=D2*1.23"},
        {"komorki": "E1", "wartosc": "Wartość z podatkiem"},
        {"komorki": "E5", "wartosc": "=SUM(E2:E4)"},
    )
    a = f["Cennik"]
    assert a["E1"].font.bold and a["E5"].font.bold and not a["E2"].font.bold
    assert {a[f"E{i}"].number_format for i in range(2, 6)} == {"#,##0.00"}
    assert a.column_dimensions["E"].width >= len("Wartość z podatkiem")
    assert a.auto_filter.ref == "A1:E5"
    assert w["Cennik"]["E2"].value == pytest.approx(246) and "kolumna E" in uwagi[0]


def test_nowa_kolumna_w_tabeli_excela(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Cennik"
    for r in (["Klient", "Rabat"], ["Alfa", 0.1], ["Beta", 0.2]):
        ws.append(r)
    ws["B2"].number_format = ws["B3"].number_format = "0%"
    ws.add_table(Table(displayName="Klienci", ref="A1:B3", tableStyleInfo=TableStyleInfo(name="TableStyleMedium2")))
    plik = tmp_path / "Klienci.xlsx"
    wb.save(plik)
    f, _, _, _ = _zmien(
        plik,
        tmp_path,
        {"komorki": "D1", "wartosc": "Uwagi"},
        {"komorki": "C1", "wartosc": "Zamówienia"},
        {"komorki": "C2:C3", "wartosc": 12},
    )
    t = f["Cennik"].tables["Klienci"]
    assert t.ref == "A1:D3" and [k.name for k in t.tableColumns] == ["Klient", "Rabat", "Zamówienia", "Uwagi"]
    assert t.autoFilter is None or t.autoFilter.ref == "A1:D3"
    assert f["Cennik"]["C2"].number_format == "General"  # 12 sztuk to nie 1200%


def test_osobna_notatka_i_stara_kolumna_zostaja_soba(cennik, tmp_path):
    wb = load_workbook(cennik)
    wb["Cennik"]["E1"] = "Uwagi"
    wb.save(cennik)
    f, _, _, uwagi = _zmien(cennik, tmp_path, {"komorki": "E3", "wartosc": 7}, {"komorki": "H3", "wartosc": "notatka"})
    assert f["Cennik"]["E3"].number_format == "General" and not uwagi
    assert f["Cennik"].column_dimensions["H"].width == 13


@pytest.mark.parametrize(
    ("formula", "czy_data"),
    [
        ("=A2+14", True),
        ("=A2-B2", False),
        ("=A2-7", True),
        ("=EDATE(A2,1)", True),
        ('=IF(A2="","",A2+B1)', True),
        ("=TODAY()-A2", False),
        ("=A2*2", False),
        ("=YEAR(A2)", False),
        ("=Podsumowanie!A3+1", True),
        ("=B1+14", False),
    ],
)
def test_formula_z_data_pokazuje_dzien(tmp_path, formula, czy_data):
    wb = Workbook()
    ws = wb.active
    ws.title = "Cennik"
    ws["A1"], ws["B1"], ws["A2"], ws["B2"] = "Wystawiona", 30, date(2026, 12, 1), date(2026, 11, 1)
    ws["A2"].number_format = ws["B2"].number_format = "dd.mm.yyyy"
    drugi = wb.create_sheet("Podsumowanie")
    drugi["A3"] = date(2026, 1, 1)
    plik = tmp_path / "Daty.xlsx"
    wb.save(plik)
    f, _, _, _ = _zmien(plik, tmp_path, {"komorki": "C2", "wartosc": formula})
    assert is_date_format(f["Cennik"]["C2"].number_format) == czy_data
    if formula == "=A2+14":
        assert f["Cennik"]["C2"].number_format == "dd.mm.yyyy"


def test_nowe_wiersze_nad_suma(cennik, tmp_path):
    f, w, opisy, _ = _zmien(
        cennik, tmp_path, {"wiersze": [["Projekt", "1", "500.00"], ["Odbiór", "2", "50"]], "arkusz": "Cennik"}
    )
    a = f["Cennik"]
    assert [a[f"A{i}"].value for i in range(1, 8)] == [
        "Usługa",
        "Montaż",
        "Serwis",
        "Dojazd",
        "Projekt",
        "Odbiór",
        "Razem",
    ]
    assert a["D5"].value == "=B5*C5" and a["D6"].value == "=B6*C6" and a["D7"].value == "=SUM(D2:D6)"
    assert a["C5"].number_format == "#,##0.00" and a["C5"].value == 500
    assert w["Cennik"]["D7"].value == 200 + 250.5 + 120 + 500 + 100
    assert f["Podsumowanie"]["A1"].value == "=Cennik!D7*1.23"
    assert "D" in opisy[0]
    assert "$D$2:$D$6" in _czesc(tmp_path / "po.xlsx", "chart")


def test_usuniety_wiersz(cennik, tmp_path):
    f, w, _, _ = _zmien(cennik, tmp_path, {"usun": "3"})
    a = f["Cennik"]
    assert [a[f"A{i}"].value for i in range(1, 5)] == ["Usługa", "Montaż", "Dojazd", "Razem"]
    assert a["D3"].value == "=B3*C3" and a["D4"].value == "=SUM(D2:D3)" and w["Cennik"]["D4"].value == 320


def test_formula_w_zakresie_data_i_puste(cennik, tmp_path):
    f, w, _, _ = _zmien(
        cennik,
        tmp_path,
        {"komorki": "E2:E4", "wartosc": "=D2*0.23"},
        {"komorki": "Podsumowanie!B1", "wartosc": "2026-12-22"},
        {"komorki": "B4", "wartosc": None},
        {"znajdz": "Serwis", "zamien": "Serwis roczny"},
    )
    assert [f["Cennik"][f"E{i}"].value for i in (2, 3, 4)] == ["=D2*0.23", "=D3*0.23", "=D4*0.23"]
    assert w["Podsumowanie"]["B1"].value.date() == date(2026, 12, 22) and w["Podsumowanie"]["B1"].is_date
    assert w["Cennik"]["B4"].value is None and w["Cennik"]["D4"].value == 0
    assert f["Cennik"]["A3"].value == "Serwis roczny"


@pytest.mark.parametrize(
    ("zmiana", "blad"),
    [
        ({"znajdz": "Nie ma takiego", "zamien": "x"}, "nie ma"),
        ({"komorki": "C2", "wartosc": 1, "arkusz": "Inny"}, "Cennik"),
        ({"komorki": "C2"}, "komorki i wartosc"),
        ({"komorki": "Cennik!blabla", "wartosc": 1}, "zmiana 2"),
        ({"komorki": "C2", "wartosc": 1}, "podaj arkusz; w pliku są: Cennik, Podsumowanie"),
        ({"komorki": "Podsumowanie!A1", "wartosc": 1, "arkusz": "Cennik"}, "Podaj jeden"),
    ],
)
def test_zla_zmiana_nie_zostawia_pliku(cennik, tmp_path, zmiana, blad):
    przed = cennik.read_bytes()
    cel = tmp_path / "po.xlsx"
    with pytest.raises(BladPamieci, match=blad):
        zmiany_arkusza.zmien(cennik, cel, [{"komorki": "Cennik!C2", "wartosc": 7}, zmiana])
    assert not cel.exists() and cennik.read_bytes() == przed
    assert [x.name for x in tmp_path.iterdir() if x.is_file()] == ["Cennik.xlsx"]


def test_reszta_pliku_bajt_w_bajt(cennik, tmp_path):
    cel = tmp_path / "po.xlsx"
    zmiany_arkusza.zmien(cennik, cel, [{"komorki": "'Cennik'!C2", "wartosc": 7}])
    with zipfile.ZipFile(cennik) as a, zipfile.ZipFile(cel) as b:
        for n in a.namelist():
            if "chart" in n or "styles" in n or "theme" in n or "sheet2" in n:
                assert a.read(n) == b.read(n), n


def _czesc(plik, kawalek):
    with zipfile.ZipFile(plik) as z:
        return "".join(z.read(n).decode() for n in z.namelist() if kawalek in n and n.endswith(".xml"))


# --- Word -------------------------------------------------------------------------------------------------------------
@pytest.fixture
def umowa(tmp_path):
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Umowa nr ......"
    d.add_heading("§ 1. Strony", 1)
    p = d.add_paragraph("Umowa zawarta z ")
    r = p.add_run("[Nazwa ")
    r.bold = True
    r.font.color.rgb = RGBColor(0xC0, 0, 0)
    r2 = p.add_run("firmy]")
    r2.bold = True
    p.add_run(" w dniu ................ r.")
    d.add_heading("§ 2. Termin", 1)
    p = d.add_paragraph("Termin płatności: ")
    p.add_run("7 dni").bold = True
    p.add_run(" od wystawienia faktury.").italic = True
    t = d.add_table(3, 2, style="Table Grid")
    for w, wiersz in zip(t.rows, [("Usługa", "Cena"), ("Montaż", "100,00 zł"), ("Serwis", "250,00 zł")], strict=True):
        for k, x in zip(w.cells, wiersz, strict=True):
            k.paragraphs[0].add_run(x).font.size = Pt(9)
    d.add_paragraph("Stara klauzula do usunięcia.")
    plik = tmp_path / "Umowa.docx"
    d.save(plik)
    return plik


def _word(plik, tmp_path, *zmiany, slad=None):
    cel = tmp_path / "po.docx"
    opisy, uwagi = zmiany_dokumentu.zmien(plik, cel, list(zmiany), slad)
    return Document(str(cel)), opisy, uwagi


def test_wzor_umowy_wypelniony(umowa, tmp_path):
    d, opisy, uwagi = _word(
        umowa,
        tmp_path,
        {"znajdz": "[Nazwa firmy]", "zamien": "Studio Przykład sp. z o.o."},
        {"znajdz": "w dniu ........ r.", "zamien": "w dniu 22.12.2026 r."},
        {"znajdz": "Termin płatności: 7 dni", "zamien": "Termin płatności: 14 dni"},
    )
    p = d.paragraphs[1]
    assert p.text == "Umowa zawarta z Studio Przykład sp. z o.o. w dniu 22.12.2026 r."
    nazwa = next(r for r in p.runs if "Studio" in r.text)
    assert nazwa.bold and nazwa.font.color.rgb == RGBColor(0xC0, 0, 0)
    assert not next(r for r in p.runs if "22.12" in r.text).bold
    termin = d.paragraphs[3]
    assert termin.text == "Termin płatności: 14 dni od wystawienia faktury."
    assert [r.text for r in termin.runs if r.bold] and "od wystawienia" in "".join(
        r.text for r in termin.runs if r.italic
    )
    assert len(opisy) == 3
    assert any("Umowa nr" in u for u in uwagi)  # w nagłówku strony zostały kropki


def test_pod_wlasnym_stylem_naglowka_staje_zwykly_tekst(tmp_path):
    d = Document()
    styl = d.styles.add_style("Paragraf firmy", 1)
    styl.base_style = d.styles["Heading 1"]
    d.add_paragraph("§ 2. Termin", style=styl)
    d.add_paragraph("Termin wynosi 7 dni.")
    d.save(plik := tmp_path / "wlasny.docx")
    d, _, _ = _word(plik, tmp_path, {"po": "§ 2. Termin", "wstaw": "Nowy ustęp."})
    assert [(p.text, p.style.name) for p in d.paragraphs][1] == ("Nowy ustęp.", "Normal")


def test_akapity_wiersze_i_usuwanie(umowa, tmp_path):
    d, _, _ = _word(
        umowa,
        tmp_path,
        {"po": "§ 2. Termin", "wstaw": "Nowy ustęp pierwszy.\nNowy ustęp drugi."},
        {"po": "Montaż", "wiersze": [["Projekt", "500,00 zł"]]},
        {"usun": "Serwis"},
        {"usun": "Stara klauzula"},
        {"znajdz": "Umowa nr ......", "zamien": "Umowa nr 7/2026"},
    )
    teksty = [p.text for p in d.paragraphs]
    i = teksty.index("§ 2. Termin")
    assert teksty[i + 1 : i + 3] == ["Nowy ustęp pierwszy.", "Nowy ustęp drugi."]
    assert d.paragraphs[i + 1].style.name == "Normal" and "Stara klauzula do usunięcia." not in teksty
    assert [[k.text for k in w.cells] for w in d.tables[0].rows] == [
        ["Usługa", "Cena"],
        ["Montaż", "100,00 zł"],
        ["Projekt", "500,00 zł"],
    ]
    assert d.tables[0].cell(2, 0).paragraphs[0].runs[0].font.size == Pt(9)
    assert d.sections[0].header.paragraphs[0].text == "Umowa nr 7/2026"


def test_zmiany_jako_recenzja(umowa, tmp_path):
    d, _, uwagi = _word(
        umowa,
        tmp_path,
        {"znajdz": "7 dni", "zamien": "14 dni"},
        {"usun": "Stara klauzula"},
        {"po": "Montaż", "wiersze": [["Projekt", "500,00 zł"]]},
        slad=True,
    )
    cialo = d.element.body
    dodane = ["".join(t.text or "" for t in x.iter(qn("w:t"))) for x in cialo.iter(qn("w:ins"))]
    usuniete = ["".join(t.text or "" for t in x.iter(qn("w:delText"))) for x in cialo.iter(qn("w:del"))]
    assert "14" in dodane and "7" in usuniete and "Stara klauzula do usunięcia." in usuniete
    assert "Projekt" in dodane
    numery = [x.get(qn("w:id")) for x in cialo.iter(qn("w:ins"), qn("w:del"))]
    assert len(numery) == len(set(numery)) and any("recenzja" in u for u in uwagi)


def test_ten_sam_tekst_w_kilku_miejscach(tmp_path):
    d = Document()
    for _ in range(3):
        d.add_paragraph("Podpis: brak")
    d.save(tmp_path / "a.docx")
    with pytest.raises(BladPamieci, match="3 miejscach"):
        _word(tmp_path / "a.docx", tmp_path, {"usun": "Podpis: brak"})
    d, _, _ = _word(tmp_path / "a.docx", tmp_path, {"znajdz": "brak", "zamien": "jest", "ktore": 2})
    assert [p.text for p in d.paragraphs] == ["Podpis: brak", "Podpis: jest", "Podpis: brak"]
    d, opisy, _ = _word(tmp_path / "a.docx", tmp_path, {"znajdz": "brak", "zamien": "jest"})
    assert [p.text for p in d.paragraphs] == ["Podpis: jest"] * 3 and "3" in opisy[0]


def test_podpowiada_najblizszy_tekst(umowa, tmp_path):
    with pytest.raises(BladPamieci, match="Termin płatności: 7 dni"):
        _word(umowa, tmp_path, {"znajdz": "Termin platnosci: 7 dni", "zamien": "x"})
    assert not (tmp_path / "po.docx").exists()


def test_prezentacja(tmp_path):
    pr = Presentation()
    s = pr.slides.add_slide(pr.slide_layouts[1])
    s.shapes.title.text = "Wyniki 2025"
    s.placeholders[1].text = "Sprzedaż: 100 tys.\nKlienci: 12"
    t = s.shapes.add_table(2, 2, 0, 0, 3000000, 800000).table
    for i, x in enumerate(("Miasto", "Kwota", "Łódź", "10")):
        t.cell(i // 2, i % 2).text = x
    pr.save(tmp_path / "a.pptx")
    cel = tmp_path / "po.pptx"
    zmiany_dokumentu.zmien(
        tmp_path / "a.pptx",
        cel,
        [
            {"znajdz": "Wyniki 2025", "zamien": "Wyniki 2026"},
            {"po": "Klienci: 12", "wstaw": "Zespół: 4"},
            {"po": "Łódź", "wiersze": [["Gdynia", "20"]]},
        ],
    )
    s = Presentation(str(cel)).slides[0]
    assert s.shapes.title.text == "Wyniki 2026"
    assert s.placeholders[1].text == "Sprzedaż: 100 tys.\nKlienci: 12\nZespół: 4"
    tabela = next(x for x in s.shapes if x.has_table).table
    assert [[k.text for k in w.cells] for w in tabela.rows] == [["Miasto", "Kwota"], ["Łódź", "10"], ["Gdynia", "20"]]


# --- przez narzędzie --------------------------------------------------------------------------------------------------
def test_plik_zmien_przez_kamila(mcp, wejscie, cennik, umowa, tmp_path):  # noqa: F811
    for p in (cennik, umowa):
        p.rename(wejscie / p.name)
    przed = (wejscie / "Cennik.xlsx").read_bytes()
    narzedzie, lista, praca = mcp(wejscie=wejscie)
    assert "plik_zmien" in lista()
    tekst, blad = narzedzie("plik_czytaj", nazwa="Cennik.xlsx")
    assert not blad and "2: Montaż | 2 | 100" in tekst and "D2:D4 =B2*C2; D5 =SUM(D2:D4)" in tekst
    tekst, blad = narzedzie("plik_zmien", nazwa="Cennik.xlsx", zmiany=[{"komorki": "Cennik!C2", "wartosc": "150.00"}])
    assert not blad, tekst
    assert (wejscie / "Cennik.xlsx").read_bytes() == przed  # plik od człowieka nietknięty
    assert [p.name for p in praca.pliki] == ["Cennik.xlsx"]
    # Druga poprawka idzie na poprawionym pliku, a w wątku jest jeden plik.
    tekst, blad = narzedzie("plik_zmien", nazwa="Cennik.xlsx", zmiany=[{"znajdz": "Montaż", "zamien": "Montaż bramy"}])
    assert not blad, tekst
    assert len(praca.pliki) == 1
    ws = load_workbook(praca.pliki[0], data_only=True)["Cennik"]
    assert (ws["A2"].value, ws["C2"].value, ws["D5"].value) == ("Montaż bramy", 150, 670.5)
    assert "Montaż bramy" in narzedzie("plik_czytaj", nazwa="Cennik.xlsx")[0]
    tekst, blad = narzedzie(
        "plik_zmien",
        nazwa="Umowa.docx",
        nowa_nazwa="Umowa v1.2 Studio.docx",
        zmiany=[{"znajdz": "[Nazwa firmy]", "zamien": "Studio Przykład"}],
    )
    assert not blad and praca.pliki[-1].name == "Umowa v1.2 Studio.docx" and "niewypełnione" in tekst


def test_plik_zmien_mowi_co_dalej(mcp, wejscie, tmp_path):  # noqa: F811
    pl.pdf_dokument(wejscie / "Pismo.pdf", "Pismo", "Treść")
    (wejscie / "dane.txt").write_text("a;b\n1;2\n")
    narzedzie, _, praca = mcp(wejscie=wejscie)
    for nazwa, rada in (("Pismo.pdf", "docx_dokument"), ("dane.txt", "kod_uruchom")):
        tekst, blad = narzedzie("plik_zmien", nazwa=nazwa, zmiany=[{"znajdz": "a", "zamien": "b"}])
        assert blad and rada in tekst
    assert praca.pliki == []
