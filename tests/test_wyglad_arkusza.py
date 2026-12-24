"""To, co widać w Excelu poza wartościami: kolory, komentarze, ukryte wiersze, filtr, scalenia, pola tekstowe."""

import zipfile

import pytest
import xlsxwriter
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Color, Font, PatternFill

from openkamil import pliki as pl
from openkamil import seria, tabela, wyglad_arkusza
from openkamil.pamiec import BladPamieci


def _faktury(p, **kolory):
    wb = Workbook()
    ark = wb.active
    ark.title = "Faktury"
    for w in [("Firma", "Kwota", "Status"), ("Alfa", 100, ""), ("Beta", 250, ""), ("Gama", 400, ""), ("Suma", 750, "")]:
        ark.append(w)
    for adres, kolor in kolory.items():
        ark[adres].fill = PatternFill("solid", fgColor=kolor)
    return wb, ark


@pytest.mark.parametrize(
    ("rgb", "nazwa"),
    [
        ("FFFF00", "żółty"),
        ("FFF2CC", "jasnożółty"),
        ("FFC000", "pomarańczowy"),
        ("92D050", "zielony"),
        ("C6EFCE", "jasnozielony"),
        ("FF0000", "czerwony"),
        ("FFC7CE", "jasnoczerwony"),
        ("DDEBF7", "jasnoniebieski"),
        ("7030A0", "fioletowy"),
        ("D9D9D9", "jasnoszary"),
        ("FFFFFF", ""),
        ("zle", ""),
    ],
)
def test_nazwy_kolorow_jak_mowi_czlowiek(rgb, nazwa):
    assert wyglad_arkusza.nazwa_koloru(rgb) == nazwa


def test_kolory_w_tresci_i_w_liczeniu(tmp_path):
    p = tmp_path / "faktury.xlsx"
    wb, ark = _faktury(p, A2="FFFF00", B2="FFFF00", C2="FFFF00", A4="FFFF00", A3="92D050")
    ark["B3"].font = Font(color="FF0000", strike=True)
    ark["A1"].fill = PatternFill("solid", fgColor=Color(theme=4, tint=0.6))
    wb.save(p)

    tekst = pl.czytaj(p)
    assert "żółty A2:C2, A4" in tekst and "zielony A3" in tekst and "jasnoniebieski A1" in tekst
    assert "Kolor liter: czerwony B3" in tekst and "Przekreślone: B3" in tekst
    assert tekst.index("Kolor tła") < tekst.index("Arkusz „Faktury”")

    def policz(**k):
        return tabela.policz(seria.wczytaj(p, "", set(), z_ukrytymi=True), suma=["Kwota"], **k)

    assert "Suma „Kwota”: 500" in policz(gdzie=[{"kolumna": "kolor w arkuszu", "zawiera": ["żółty"]}])
    assert "Suma „Kwota”: 250" in policz(gdzie=[{"kolumna": "Kolor w arkuszu", "zawiera": "zielony"}])
    podzial = policz(grupuj=["kolor w arkuszu"])
    assert "żółty | 2 | 500" in podzial and "grup: 2" in podzial  # wiersz „Suma” dalej jest rozpoznany


def test_ukryte_wiersze_filtr_i_kolumny(tmp_path):
    p = tmp_path / "faktury.xlsx"
    wb, ark = _faktury(p)
    ark.auto_filter.ref = "A1:C4"
    ark.auto_filter.add_filter_column(0, ["Alfa", "Gama"])
    ark.row_dimensions[3].hidden = True
    ark.column_dimensions["C"].hidden = True
    ark["C4"] = "opłacona"
    stare = wb.create_sheet("Stare")
    stare.append(["x"])
    stare.sheet_state = "hidden"
    wb.save(p)

    tekst = pl.czytaj(p)
    assert "Ukryte wiersze (człowiek ich nie widzi, razem 1): 3" in tekst
    assert "Włączony filtr: kolumna A: „Alfa”, „Gama”" in tekst and "Ukryte kolumny: C" in tekst
    assert "Arkusz „Stare” (ukryty, człowiek go nie widzi)" in tekst
    lista = seria.wczytaj(p, "", set(), z_ukrytymi=True)
    wynik = tabela.policz(lista, suma=["Kwota"], gdzie=[{"kolumna": "ukryty w arkuszu", "jest": ["nie"]}])
    assert "Suma „Kwota”: 500" in wynik and "ukryte wiersze (1" in wynik


def test_komentarze_scalenia_waluty_listy_i_reguly(tmp_path):
    p = tmp_path / "a.xlsx"
    with xlsxwriter.Workbook(p) as wb:
        ark = wb.add_worksheet("Budżet")
        ark.write_row(0, 0, ["Dział", "Koszt", "Udział", "Stan"])
        ark.merge_range("A2:A4", "Biuro")
        for i, (kwota, kod) in enumerate(
            [(100, "#,##0.00 [$€-407]"), (200, '#,##0.00 "zł"'), (300, '#,##0.00 "zł"')], 1
        ):
            ark.write(i, 1, kwota, wb.add_format({"num_format": kod}))
            ark.write(i, 2, 0.25, wb.add_format({"num_format": "0%"}))
        ark.write_comment("B3", "Tu ma być 250", {"author": "Ewa"})
        ark.data_validation("D2:D4", {"validate": "list", "source": ["nowe", "gotowe"]})
        czerwony = wb.add_format({"bg_color": "#FFC7CE"})
        ark.conditional_format("B2:B4", {"type": "cell", "criteria": ">", "value": 150, "format": czerwony})
        ark.insert_textbox("F2", "Budżet zatwierdzony do marca")
        ark.write_url("D2", "https://example.com/budzet", string="szczegóły")
        wykres = wb.add_chart({"type": "column"})
        wykres.add_series({"values": "=Budżet!$B$2:$B$4"})
        ark.insert_chart("F10", wykres)
    tekst = pl.czytaj(p)
    assert "- B3 (Ewa): Tu ma być 250" in tekst
    assert "tych wierszy): A2:A4" in tekst
    assert "€ B2" in tekst and "zł B3:B4" in tekst and "C2:C4" in tekst
    assert "D2:D4: nowe,gotowe" in tekst
    assert "B2:B4 większe niż 150 → jasnoczerwony" in tekst
    assert "przy F2: Budżet zatwierdzony do marca" in tekst
    assert "D2 https://example.com/budzet" in tekst and "wykresy: 1" in tekst

    lista = seria.wczytaj(p, "", set(), z_ukrytymi=True)
    with pytest.raises(BladPamieci, match="nie różnią się kolorem.*większe niż 150"):
        tabela.policz(lista, gdzie=[{"kolumna": "kolor w arkuszu", "zawiera": "czerwony"}])


def test_zwykly_arkusz_bez_dopiskow(tmp_path):
    p = tmp_path / "a.xlsx"
    wb, _ = _faktury(p)
    wb.save(p)
    assert pl.czytaj(p).startswith("Arkusz „Faktury”, 5 wierszy")
    wynik = tabela.policz(seria.wczytaj(p, "", set(), z_ukrytymi=True))
    assert "kolor w arkuszu" not in wynik and "ukryty w arkuszu" not in wynik
    widoczne = [{"kolumna": "ukryty w arkuszu", "jest": ["nie"]}]  # „tylko to, co widać”, a widać wszystko
    wynik = tabela.policz(seria.wczytaj(p, "", set(), z_ukrytymi=True), suma=["Kwota"], gdzie=widoczne)
    assert "Suma „Kwota”:" in wynik


def test_pokolorowane_puste_pola_poza_danymi_nie_licza_sie(tmp_path):
    p = tmp_path / "grafik.xlsx"
    wb, ark = _faktury(p, C2="FFFF00", C3="FFFF00", H40="FF0000")
    ark["C1"] = "Urlop"
    wb.save(p)
    w = wyglad_arkusza.czytaj(p)["Faktury"]
    assert w.kolory(2) == "żółty" and not w.kolory(40)
    assert "czerwony" not in "\n".join(w.opis())


def test_dziwny_plik_nie_zabiera_tresci(tmp_path):
    p, q = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    wb, ark = _faktury(p, A2="FFFF00")
    ark["A2"].comment = Comment("uwaga", "Ewa")
    wb.save(p)
    with zipfile.ZipFile(p) as z, zipfile.ZipFile(q, "w") as n:
        for i in z.namelist():
            n.writestr(i, b"<zle" if "comment" in i and i.endswith(".xml") else z.read(i))
    assert "Beta | 250" in pl.czytaj(q) and "żółty A2" in pl.czytaj(q)
    assert wyglad_arkusza.czytaj(tmp_path / "nie_ma.xlsx") == {}


def test_duzy_arkusz_szybko(tmp_path):
    import time

    p = tmp_path / "duzy.xlsx"
    with xlsxwriter.Workbook(p, {"constant_memory": True}) as wb:
        ark, zolty = wb.add_worksheet("A"), wb.add_format({"bg_color": "yellow"})
        for i in range(20_000):
            for k in range(8):
                ark.write(i, k, i * k, zolty if i % 7 == 0 else None)
    start = time.perf_counter()
    w = wyglad_arkusza.czytaj(p)["A"]
    assert time.perf_counter() - start < 5
    assert w.ostatnia == (20_000, 8) and w.kolory(1) == "żółty" and not w.kolory(2)
    assert len("\n".join(w.opis())) < 500
    assert load_workbook(p, read_only=True).sheetnames == ["A"]
