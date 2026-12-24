"""Tabele z PDF-a i Worda: nic nie ginie, liczby dają się liczyć, a sumy zgadzają się z dokumentem."""

from datetime import datetime
from decimal import Decimal

import pytest
from docx import Document
from openpyxl import load_workbook
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from openkamil import pliki as pl
from openkamil import tabela, wyciag
from openkamil import tabele_pliku as tp
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401

NAGLOWEK = ["Lp.", "Nazwa towaru", "Ilość", "Cena netto", "Wartość netto"]
KRATKA = ("GRID", (0, 0), (-1, -1), 0.5, colors.black)
WYGLADY = {
    "kratka": [KRATKA],
    "bez linii": [],
    "linie poziome": [("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.grey)],
    "zebra": [("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.whitesmoke])],
    "ramka i piony": [
        ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
        ("LINEBEFORE", (0, 0), (-1, -1), 0.5, colors.black),
    ],
}


@pytest.fixture
def pismo():
    from reportlab.lib.styles import ParagraphStyle

    pl._czcionki()
    return ParagraphStyle("p", fontName="Kamil", fontSize=8, leading=10)


def zl(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def pdf(plik, dane, pismo, styl=(), **k):
    baza_ = [
        ("FONT", (0, 0), (-1, -1), "Kamil", 8),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    k.setdefault("repeatRows", 1)
    opis = "Dokument przykładowy, dane wymyślone do próby. " * 4
    SimpleDocTemplate(str(plik)).build(
        [
            Paragraph(opis, pismo),
            Spacer(1, 12),
            Table(dane, style=[*baza_, *styl], **k),
            Spacer(1, 12),
            Paragraph(opis, pismo),
        ]
    )
    return plik


def towary(pismo, ile=70):
    nazwy = ("Śruba M8", "Deska sosnowa heblowana czterostronnie 2,5 m klasa A sucha", "Farba biała 10 l")
    wiersze, suma = [], Decimal(0)
    for i in range(ile):
        n, cena = i % 9 + 1, Decimal(1050 + 777 * i) / 100
        suma += n * cena
        wiersze.append([str(i + 1), nazwy[i % 3], str(n), zl(cena), zl(n * cena)])
    pokaz = [[a, Paragraph(b, pismo), *c] for a, b, *c in wiersze]
    return wiersze, [NAGLOWEK, *pokaz, ["", "Razem", "", "", zl(suma)]], suma


@pytest.mark.parametrize("wyglad", WYGLADY)
def test_tabela_przez_strony_jest_cala(tmp_path, pismo, wyglad):
    wiersze, dane, suma = towary(pismo)
    o = tp.czytaj(pdf(tmp_path / "a.pdf", dane, pismo, WYGLADY[wyglad], colWidths=[30, 200, 50, 80, 90]))
    assert len(o.tabele) == 1
    t = o.tabele[0]
    assert t.kolumny == NAGLOWEK and t.strony == [1, 2, 3]
    assert t.wiersze == [*wiersze, ["", "Razem", "", "", zl(suma)]]
    dobrze, zle = tp.sprawdz(t)
    assert not zle and "Wartość netto" in dobrze[0]


def test_grupy_w_naglowku_i_scalone_komorki(tmp_path, pismo):
    g = [
        ["Oddział", "Listopad", "", "Grudzień", ""],
        ["", "netto", "brutto", "netto", "brutto"],
        ["Kraków", "100,00", "123,00", "200,00", "246,00"],
        ["Łódź", "50,00", "61,50", "10,00", "12,30"],
    ]
    spany = [("SPAN", (1, 0), (2, 0)), ("SPAN", (3, 0), (4, 0)), ("SPAN", (0, 0), (0, 1))]
    t = tp.czytaj(pdf(tmp_path / "a.pdf", g, pismo, [KRATKA, *spany])).tabele[0]
    assert t.kolumny == ["Oddział", "Listopad netto", "Listopad brutto", "Grudzień netto", "Grudzień brutto"]
    assert t.wiersze == g[2:]
    g = [
        ["Dział", "Osoba", "Godziny"],
        ["Magazyn", "Ewa Lis", "160"],
        ["", "Jan Kot", "152"],
        ["Biuro", "Ola Maj", "40"],
    ]
    t = tp.czytaj(pdf(tmp_path / "b.pdf", g, pismo, [KRATKA, ("SPAN", (0, 1), (0, 2))])).tabele[0]
    assert [w[0] for w in t.wiersze] == ["Magazyn", "Magazyn", "Biuro"]


def wyciag_pdf(plik, ile=40, zgubiony=None):
    """Wyciąg bez linii: dwie daty pod sobą, opis w kilku liniach, minus przy wydatkach, saldo po operacji."""
    pl._czcionki()
    c, saldo, y, strona = canvas.Canvas(str(plik)), Decimal(10000), 0, 0
    kwoty = []
    for i in range(ile):
        if y < 80:
            if strona:
                c.showPage()
            strona, y = strona + 1, 720
            c.setFont("Kamil", 7)
            c.drawString(40, 800, "Bank Przykładowy, wyciąg 11/2026")
            c.drawString(280, 30, f"Strona {strona}")
            for x, a, b in ((40, "Data operacji", "Data waluty"), (110, "Opis operacji", "")):
                c.drawString(x, 750, a), c.drawString(x, 741, b)
            (
                c.drawRightString(440, 750, "Kwota"),
                c.drawRightString(540, 750, "Saldo po"),
                c.drawRightString(540, 741, "operacji"),
            )
        kwota = Decimal((-1) ** i * (12345 + 137 * i)) / 100
        saldo += kwota
        if i == zgubiony:
            continue
        kwoty.append(kwota)
        c.drawString(40, y, f"{i % 28 + 1:02d}.11.2026"), c.drawString(110, y, "PRZELEW")
        c.drawRightString(440, y, zl(kwota)), c.drawRightString(540, y, zl(saldo))
        c.drawString(40, y - 9, f"{i % 28 + 1:02d}.11.2026"), c.drawString(110, y - 9, f"Klient {i} sp. z o.o.")
        for n in range(i % 3):
            c.drawString(110, y - 18 - 9 * n, f"faktura FV/{i}/11/2026")
        y -= 18 + 9 * (i % 3)
    c.save()
    return kwoty


def test_wyciag_z_banku_z_saldem(tmp_path):
    kwoty = wyciag_pdf(tmp_path / "w.pdf")
    t = tp.czytaj(tmp_path / "w.pdf").tabele[0]
    assert t.kolumny == ["Data operacji", "Data waluty", "Opis operacji", "Kwota", "Saldo po operacji"]
    assert [tp.liczba(w[3]) for w in t.wiersze] == kwoty
    assert t.wiersze[2][2] == "PRZELEW Klient 2 sp. z o.o. faktura FV/2/11/2026 faktura FV/2/11/2026"
    assert tp.sprawdz(t) == (["saldo po każdym wierszu"], [])
    # program do wpłat czyta ten sam plik wprost
    w = wyciag.wczytaj(tmp_path / "w.pdf")
    assert [r.kwota for r in w.ruchy] == kwoty and "Klient 0" in w.ruchy[0].tekst and not w.uwagi
    wyciag_pdf(tmp_path / "x.pdf", zgubiony=20)
    assert "saldo nie wynika" in tp.sprawdz(tp.czytaj(tmp_path / "x.pdf").tabele[0])[1][0]
    assert "nie zgadza się" in wyciag.wczytaj(tmp_path / "x.pdf").uwagi[0]


def test_cennik_z_dzialami_luzne_wiersze_i_obca_waluta(tmp_path):
    pl._czcionki()
    c = canvas.Canvas(str(tmp_path / "c.pdf"))
    c.setFont("Kamil", 20), c.drawString(200, 790, "Cennik"), c.setFont("Kamil", 10)
    y = 740
    for dzial, pozycje in (
        ("Strzyżenie", (("Małe", "$45"), ("Średnie", "$60"), ("Duże", "$80"))),
        ("Dodatki", (("Mycie", "$15"),)),
    ):
        c.drawString(60, y, dzial)
        for a, b in pozycje:
            y -= 38
            c.drawString(60, y, a), c.drawRightString(480, y, b)
        y -= 60
    c.save()
    t = tp.czytaj(tmp_path / "c.pdf").tabele[0]
    assert t.bez_naglowka and [w[0] for w in t.wiersze] == ["Strzyżenie", "Małe", "Średnie", "Duże", "Dodatki", "Mycie"]
    assert tp.liczba("$45") == 45 and tp._format(["$45", "$60"]) == '"$"#,##0' and tp._format(["45 zł"]) == '#,##0 "zł"'


def test_nazwa_dzialu_pod_naglowkiem_zostaje_wierszem(tmp_path):
    c = canvas.Canvas(str(tmp_path / "d.pdf"))
    wiersze = [
        ["Item", "Qty", "Amount"],
        ["Materials"],
        ["Planks", "3", "$1,016.40"],
        ["Glue", "2", "$20.00"],
        ["Work"],
    ]
    for i, w in enumerate([*wiersze, ["Fitting", "8", "$400.00"], ["Total", "", "$1,436.40"]]):
        c.drawString(60, 700 - 22 * i, w[0])
        for x, t in zip((300, 450), w[1:], strict=False):
            c.drawRightString(x, 700 - 22 * i, t)
    c.save()
    t = tp.czytaj(tmp_path / "d.pdf").tabele[0]
    assert t.kolumny == ["Item", "Qty", "Amount"] and [w[0] for w in t.wiersze][:2] == ["Materials", "Planks"]
    assert len(t.wiersze) == 6 and tp.sprawdz(t) == (["„Amount” (Total: $1,436.40)"], [])


def test_tabela_polozona_bokiem(tmp_path):
    c = canvas.Canvas(str(tmp_path / "b.pdf"))
    c.rotate(90)
    for i in range(12):
        a, b, d = ("Miasto", "Sztuk", "Kwota") if not i else (f"Miasto {i}", str(i * 3), zl(i * 1000.5))
        y = -60 - 14 * i
        c.drawString(60, y, a), c.drawRightString(300, y, b), c.drawRightString(420, y, d)
    c.save()
    t = tp.czytaj(tmp_path / "b.pdf").tabele[0]
    assert t.kolumny == ["Miasto", "Sztuk", "Kwota"] and t.wiersze[-1] == ["Miasto 11", "33", "11 005,50"]


def test_zwykly_tekst_to_nie_tabela_a_skan_mowi_co_zrobic(tmp_path, pismo):
    tekst = "Umowa zawarta w dniu 1.12.2026 pomiędzy stronami, na kwotę 1 200,00 zł, płatną do 10 dnia miesiąca. " * 8
    SimpleDocTemplate(str(tmp_path / "t.pdf")).build([Paragraph(tekst, pismo) for _ in range(8)])
    with pytest.raises(BladPamieci, match="nie widzę tabeli.*plik_czytaj"):
        tp.czytaj(tmp_path / "t.pdf")
    c = canvas.Canvas(str(tmp_path / "s.pdf"))
    c.rect(100, 100, 300, 300, fill=1)
    c.save()
    with pytest.raises(BladPamieci, match="skan.*plik_podglad"):
        tp.czytaj(tmp_path / "s.pdf")


def _word(plik, wiersze):
    d = Document()
    d.add_paragraph("Zamówienia")
    t = d.add_table(0, len(wiersze[0]))
    for w in wiersze:
        for k, x in zip(t.add_row().cells, w, strict=True):
            k.text = x
    d.save(plik)


def test_narzedzie_robi_excela_z_kilku_plikow(wejscie, mcp, pismo):  # noqa: F811
    narzedzie, p, *_ = mcp()
    for n, kwoty in (("FV 1.pdf", ("10,50", "20,00")), ("FV 2.pdf", ("1 000,00", "5,00"))):
        suma = sum(tp.liczba(x) for x in kwoty)
        dane = [
            ["Kod", "Data", "Kwota"],
            ["0012", "01.12.2026", kwoty[0]],
            ["0450", "02.12.2026", kwoty[1]],
            ["Razem", "", zl(suma)],
        ]
        pdf(wejscie / n, dane, pismo, [KRATKA])
    (wejscie / "pusty.pdf").write_bytes(b"")
    tekst, blad = narzedzie("tabele_do_excela", pliki=["FV*.pdf"], nazwa="Faktury")
    assert not blad and "Karta 1 „Razem z plików”: 6 wierszy, kolumny: Plik | Kod | Data | Kwota" in tekst
    assert "FV 2.pdf: „Kwota” (Razem: 1 005,00)" in tekst and "UWAGA" not in tekst
    ws = load_workbook(next(wejscie.parent.rglob("Faktury.xlsx"))).active
    assert [k.value for k in ws[2]] == ["FV 1.pdf", "0012", datetime(2026, 12, 1), 10.5]
    tekst, blad = narzedzie("tabele_do_excela", pliki=["FV 1.pdf"], kolumny=["Symbol", "Dzień", "Netto"])
    ws = load_workbook(next(wejscie.parent.rglob("FV 1.xlsx"))).active
    assert not blad and [k.value for k in ws[1]] == ["Symbol", "Dzień", "Netto"] and ws["C4"].value == "=SUM(C2:C3)"
    tekst, blad = narzedzie("tabele_do_excela", pliki=["FV 1.pdf"], tabele=[4])
    assert blad and "są od 1 do 1" in tekst


def test_liczenie_i_porownanie_prosto_z_dokumentu(wejscie, mcp, pismo):  # noqa: F811
    narzedzie, *_ = mcp()
    pdf(wejscie / "stary.pdf", [["Symbol", "Cena"], ["A1", "10,00"], ["A2", "20,00"], ["A3", "5,00"]], pismo, [KRATKA])
    _word(wejscie / "nowy.docx", [["Symbol", "Cena"], ["A1", "11,00"], ["A2", "20,00"], ["A4", "7,00"]])
    tekst, blad = narzedzie("tabela_policz", plik="stary.pdf", suma=["Cena"])
    assert not blad and "Suma „Cena”: 35" in tekst
    tekst, blad = narzedzie("listy_porownaj", stara="stary.pdf", nowa="nowy.docx", klucz=["Symbol"], nazwa="Zmiany")
    assert not blad and "zmienione 1, doszło 1, znikło 1" in tekst


def test_przeczytany_pdf_z_tabela_podpowiada_program(tmp_path):
    wiersze = "\n".join(f"{i} Śruba M8 {i} 10,50 {i * 10},50 zł" for i in range(1, 12))
    assert "tabele_do_excela" in tabela.podpowiedz(tmp_path / "a.pdf", wiersze)
    assert not tabela.podpowiedz(tmp_path / "a.pdf", "Umowa zawarta w dniu 1.12.2026.\n" * 20)


def test_kazda_kwota_ma_swoja_walute_a_dlugi_numer_wszystkie_cyfry(tmp_path):
    """Kolumna z dwiema walutami nie gubi waluty, a Excel nie zeruje końca numeru rachunku."""
    nr = "61109010140000071219812874"
    t = tp.Tabela(["Usługa", "Cena", "Rachunek"], [["A", "100 zł", nr], ["B", "50,50 EUR", nr], ["C", "7", "123"]])
    tp.zapisz(tmp_path / "w.xlsx", tp.zloz_karty([("cennik.pdf", [t])]))
    ws = load_workbook(tmp_path / "w.xlsx").active
    assert [ws.cell(i, 2).value for i in (2, 3, 4)] == [100, 50.5, 7]
    assert '"zł"' in ws["B2"].number_format and '"EUR"' in ws["B3"].number_format
    assert '"' not in ws["B4"].number_format
    assert ws["C2"].value == nr and ws["C4"].value == "123"


def test_numer_wiersza_nie_dotyka_nazwy(tmp_path):
    w = [["1", "Mąka", "szt.", "12", "dostawa"], ["2", "Cukier", "kg", "7", "pilne"], ["3", "Sól", "kg", "1", ""]]
    t = tp.Tabela(["Lp.", "Nazwa", "J.m.", "Ilość", "Uwagi"], w)
    tp.zapisz(tmp_path / "w.xlsx", tp.zloz_karty([("skan.pdf", [t])]))
    ws = load_workbook(tmp_path / "w.xlsx").active
    assert [ws.cell(i, k).alignment.horizontal for k in (1, 4) for i in (1, 2)] == ["center"] * 2 + ["right"] * 2
    assert [(ws.cell(i, 5).alignment.horizontal, ws.cell(i, 5).alignment.indent) for i in (1, 2)] == [("left", 1)] * 2


def test_nazwy_dopisane_przez_program_sa_w_jezyku_osoby():
    def karty(en):
        t = [tp.Tabela(["Item", "Price"], [["A", "1"]], pod_spodem=[("VAT", "1")]) for _ in range(2)]
        bez = tp.Tabela(["Kolumna 1", "Kolumna 2"], [["A", "1"]], bez_naglowka=True)
        return tp.zloz_karty([("a.pdf", [t[0]]), ("b.pdf", [t[1], bez])], en)

    assert [k.nazwa for k in karty(False)] == ["Razem z plików", "Podsumowanie", "b"]
    a, b, c = karty(True)
    assert [a.nazwa, b.nazwa] == ["All files", "Summary"]
    assert a.tabela.kolumny[0] == b.tabela.kolumny[0] == "File" and c.tabela.kolumny == ["Column 1", "Column 2"]
