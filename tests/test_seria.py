"""Seria dokumentów: jeden wzór i lista, z której każdy wiersz daje osobny plik."""

import time
import zipfile
from datetime import date, datetime

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from openkamil import seria
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

OSOBY = [
    ("Ewa Żółć", "02210112345", 2800, date(2026, 12, 1)),
    ("Jan Łoś", "85010112345", 3150.5, date(2026, 12, 15)),
    ("Zofia Wiśniewska-Brzęczyszczykiewicz", "90020212345", 12000, date(2027, 1, 4)),
]


@pytest.fixture
def lista(wejscie):  # noqa: F811
    wb = Workbook()
    ws = wb.active
    ws.title = "Zleceniobiorcy"
    ws["A1"] = "Lista osób na grudzień"
    ws["A2"] = datetime(2026, 12, 22)
    ws.append([])
    ws.append(["Imię i nazwisko", "PESEL", "Kwota", "Data od"])
    for w in OSOBY:
        ws.append(w)
    ws.append(["Razem", None, "=SUM(C5:C7)", None])
    for w in ws["C5:C8"]:
        w[0].number_format = '#,##0.00\\ "zł"'
    wb.create_sheet("Notatki").append(["to nie jest lista"])
    wb.save(wejscie / "Lista.xlsx")
    return wejscie / "Lista.xlsx"


@pytest.fixture
def umowa(wejscie):  # noqa: F811
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Umowa dla {{Imię i nazwisko}}"
    a = d.add_paragraph("Zawarta z ")
    for kawalek in ("{{Imię ", "i nazwisko}}"):  # Word tnie tekst, gdy ktoś poprawia go w trakcie
        r = a.add_run(kawalek)
        r.bold = True
        r.font.color.rgb = RGBColor(0x11, 0x22, 0x33)
    a.add_run(", PESEL ............")
    t = d.add_table(1, 2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Wynagrodzenie", "{{KWOTA}} od [data_od]"
    d.save(wejscie / "Wzór umowy.docx")
    return wejscie / "Wzór umowy.docx"


def _docx(p):
    d = Document(p)
    return "\n".join(
        [d.sections[0].header.paragraphs[0].text, *(a.text for a in d.paragraphs), d.tables[0].cell(0, 1).text]
    )


def test_umowy_z_listy(mcp, wejscie, lista, umowa):  # noqa: F811
    narzedzie, lista_narzedzi, praca = mcp(wejscie=wejscie)
    assert "seria_dokumentow" in lista_narzedzi()
    tekst, blad = narzedzie(
        "seria_dokumentow",
        wzor="Wzór umowy.docx",
        lista="Lista.xlsx",
        zmiany=[{"znajdz": "PESEL ............", "zamien": "PESEL {PESEL}, umowa nr {lp}/2026"}],
        nazwy="Umowa {Imię i nazwisko}",
        lp_od="007",
    )
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == [f"Umowa {o[0]}.docx" for o in OSOBY]
    assert _docx(praca.pliki[1]) == (
        "Umowa dla Jan Łoś\nZawarta z Jan Łoś, PESEL 85010112345, umowa nr 008/2026\n3\u00a0150,50\u00a0zł od 15.12.2026"
    )
    pogrubione = [r.text for r in Document(praca.pliki[1]).paragraphs[0].runs if r.bold and r.text]
    assert "".join(pogrubione) == "Jan Łoś"
    assert "Wiersz z sumą (8) pominięty" in tekst and "Obraz pokazuje Umowa Zofia" in tekst
    assert sorted(p.name for p in wejscie.iterdir() if p.suffix in (".docx", ".xlsx")) == [
        "Lista.xlsx",
        "Wzór umowy.docx",
    ]


def test_braki_ukryte_i_zgubione_zera(mcp, wejscie, lista, umowa):  # noqa: F811
    wb = load_workbook(lista)
    ws = wb["Zleceniobiorcy"]
    ws["B5"], ws["B6"] = 2210112345, 85010112345
    ws["B7"] = None
    ws.insert_rows(8)
    for k, v in enumerate(("Adam Ukryty", "70010112345", 1, date(2026, 1, 1)), 1):
        ws.cell(8, k, v)
    ws.row_dimensions[8].hidden = True
    wb.save(lista)
    narzedzie, _, praca = mcp(wejscie=wejscie)
    arg = {
        "wzor": umowa.name,
        "lista": lista.name,
        "zmiany": [{"znajdz": "............", "zamien": "{PESEL}"}],
        "nazwy": "{Imię i nazwisko}",
    }
    tekst, blad = narzedzie("seria_dokumentow", **arg)
    assert not blad and [p.stem for p in praca.pliki] == ["Ewa Żółć", "Jan Łoś"]
    assert "wiersz 7 (brak: PESEL)" in tekst
    assert "w wierszach 5 brakuje jednej cyfry" in tekst
    assert "1 ukrytych wierszy" in tekst
    # Człowiek mówi, że może zostać puste: plik powstaje.
    tekst, blad = narzedzie("seria_dokumentow", **arg, moze_byc_puste=["pesel"], wiersze="7")
    assert not blad and praca.pliki[-1].stem == OSOBY[2][0]


def test_duza_seria_w_paczce_i_te_same_nazwiska(mcp, wejscie, umowa):  # noqa: F811
    wiersze = ["Imię i nazwisko;Kwota;Data od"] + [f"Jan Kowalski;{i},50;2026-12-01" for i in range(12)]
    (wejscie / "lista.csv").write_bytes("\r\n".join(wiersze).encode("cp1250"))
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie(
        "seria_dokumentow", wzor=umowa.name, lista="lista.csv", nazwy="Umowa {Imię i nazwisko}", nazwa_paczki="Umowy"
    )
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == ["Umowy.zip"]
    with zipfile.ZipFile(praca.pliki[0]) as z:
        assert len(z.namelist()) == 12 and "Umowa Jan Kowalski (12).docx" in z.namelist()
    assert "niewypełnione" in tekst and "wszystkie pliki" in tekst  # PESEL został wykropkowany
    # Pojedynczy plik z serii da się obejrzeć i dołączyć do maila.
    assert "Kowalski" in narzedzie("plik_czytaj", nazwa="Umowa Jan Kowalski (3).docx")[0]


def test_wzor_excel_dostaje_liczby_i_liczy(mcp, wejscie):  # noqa: F811
    wb = Workbook()
    ws = wb.active
    ws.append(["Mieszkanie", "{{Lokal}}"])
    ws.append(["Zużycie", "{{Zużycie}}"])
    ws.append(["Do zapłaty", "=B2*2"])
    ws.append(["Uwaga", "Rozliczenie lokalu {{Lokal}} do {{Termin}}"])
    wb.save(wejscie / "Wzór.xlsx")
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie(
        "seria_dokumentow",
        wzor="Wzór.xlsx",
        dane={"kolumny": ["Lokal", "Zużycie", "Termin"], "wiersze": [["1A", 10.5, "31 stycznia"], ["2", 20, "1/2"]]},
        nazwy="Lokal {Lokal} {Termin}",
    )
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == ["Lokal 1A 31 stycznia.xlsx", "Lokal 2 1-2.xlsx"]
    ws = load_workbook(praca.pliki[0], data_only=True).active
    assert [ws[f"B{i}"].value for i in range(1, 5)] == ["1A", 10.5, 21, "Rozliczenie lokalu 1A do 31 stycznia"]


def test_formularz_pdf_z_listy(mcp, wejscie, lista):  # noqa: F811
    c = canvas.Canvas(str(wejscie / "Certyfikat.pdf"))
    c.drawString(60, 760, "CERTYFIKAT")
    c.acroForm.textfield(name="imie_i_nazwisko", x=60, y=700, width=400, height=22)
    c.drawString(60, 640, "Data szkolenia ........................")
    c.save()
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie(
        "seria_dokumentow",
        wzor="Certyfikat.pdf",
        lista="Lista.xlsx",
        zmiany=[{"po": "Data szkolenia", "wstaw": "{Data od}"}],
        nazwy="Certyfikat {Imię i nazwisko}",
    )
    assert not blad, tekst
    r = PdfReader(praca.pliki[0])
    assert r.get_fields()["imie_i_nazwisko"]["/V"] == "Ewa Żółć"
    assert "01.12.2026" in r.pages[0].extract_text()


def _pole_worda(akapit, nazwa, pokazane):
    for typ, tekst in (
        ("begin", ""),
        ("", f' MERGEFIELD "{nazwa}" \\* MERGEFORMAT '),
        ("separate", ""),
        ("t", pokazane),
        ("end", ""),
    ):
        r = akapit.add_run()
        if typ == "t":
            r.text, r.italic = tekst, True
        elif typ:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), typ)
            r._r.append(el)
        else:
            el = OxmlElement("w:instrText")
            el.text = tekst
            r._r.append(el)


def test_wzor_korespondencji_seryjnej_worda(mcp, wejscie, lista):  # noqa: F811
    d = Document()
    a = d.add_paragraph("Szanowna Pani ")
    _pole_worda(a, "Imię_i_nazwisko", "Barbara Przykład")  # Word pokazuje podgląd z poprzedniej listy
    a.add_run(", kwota ")
    _pole_worda(a, "Kwota", "«Kwota»")
    a.add_run(".")
    prosty = OxmlElement("w:fldSimple")
    prosty.set(qn("w:instr"), " MERGEFIELD PESEL ")
    d.add_paragraph("PESEL: ")._p.append(prosty)
    d.settings.element.insert(0, OxmlElement("w:mailMerge"))
    d.save(wejscie / "Pismo.docx")
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie("seria_dokumentow", wzor="Pismo.docx", lista="Lista.xlsx", nazwy="Pismo {PESEL}")
    assert not blad, tekst
    gotowy = Document(praca.pliki[0])
    assert [x.text for x in gotowy.paragraphs] == [
        "Szanowna Pani Ewa Żółć, kwota 2\u00a0800,00\u00a0zł.",
        "PESEL: 02210112345",
    ]
    assert next(r for r in gotowy.paragraphs[0].runs if "Ewa" in r.text).italic
    with zipfile.ZipFile(praca.pliki[0]) as z:
        assert b"mailMerge" not in z.read("word/settings.xml") and b"MERGEFIELD" not in z.read("word/document.xml")


def test_bledy_mowia_co_dalej(mcp, wejscie, lista, umowa):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    podstawa = {"wzor": umowa.name, "lista": lista.name}
    for arg, rada in (
        ({"zmiany": [{"znajdz": "............", "zamien": "{Pesl}"}]}, "są: Imię i nazwisko, PESEL, Kwota, Data od"),
        ({"zmiany": [{"znajdz": "nie ma tego", "zamien": "{PESEL}"}]}, "nie daje się wypełnić"),
        ({"arkusz": "Luty"}, "są: Zleceniobiorcy, Notatki"),
        ({"wiersze": "50:60"}, "dane są w wierszach 5:8"),
        ({"lista": umowa.name}, "podaj w polu dane"),
        ({"dane": {"kolumny": ["A"], "wiersze": [["1"]]}}, "podaj lista"),
        ({"lp_od": "pierwszy"}, "lp_od"),
    ):
        tekst, blad = narzedzie("seria_dokumentow", **podstawa | arg)
        assert blad and rada in tekst, tekst
    assert praca.pliki == [] and not [p for p in praca.katalog_wynikow().iterdir()]
    Document().save(wejscie / "Pusty.docx")
    tekst, blad = narzedzie("seria_dokumentow", wzor="Pusty.docx", lista=lista.name)
    assert blad and "nie wiem, gdzie wpisać dane" in tekst


@pytest.mark.parametrize(
    ("v", "format_", "widac"),
    [
        (2800, "General", "2800"),
        (0.1 + 0.2, "General", "0,3"),
        (1234567.5, "#,##0.00", "1\u00a0234\u00a0567,50"),
        (0.235, "0.0%", "23,5%"),
        (123, "00000", "00123"),
        (-12.5, "#,##0.00 [$zł-415];[Red]-#,##0.00 [$zł-415]", "-12,50\u00a0zł"),
        (5, "0.0#", "5,0"),
        (datetime(2026, 1, 2, 9, 30), "", "02.01.2026 09:30"),
        (True, "", "tak"),
        (None, "", ""),
    ],
)
def test_wartosc_jak_w_arkuszu(v, format_, widac):
    assert seria.tekst(v, format_) == widac


def test_setki_plikow_w_rozsadnym_czasie(tmp_path, umowa, wejscie):  # noqa: F811
    lista = seria.z_danych(
        {"kolumny": ["Imię i nazwisko", "Kwota", "Data od"], "wiersze": [[f"Osoba {i}", i, "dziś"] for i in range(200)]}
    )
    start = time.monotonic()
    w = seria.zrob(umowa, lambda _: lista, [], "{lp} {Imię i nazwisko}", tmp_path, lp_od="001")
    assert len(w.pliki) == 200 and time.monotonic() - start < 30
    assert w.pliki[199].name == "200 Osoba 199.docx"
    with pytest.raises(BladPamieci, match="częściami"):
        duza = seria.z_danych({"kolumny": ["Kwota"], "wiersze": [[i] for i in range(400)]})
        seria.zrob(umowa, lambda _: duza, [], "", tmp_path)
