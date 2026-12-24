"""Zaznaczanie kolorem, komentarze i recenzja w gotowych plikach: widać je w Wordzie, Excelu, PDF i na slajdach, a treść zostaje."""

import re
import zipfile
from copy import deepcopy

import pypdfium2 as pdfium
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from PIL import ImageChops
from pptx import Presentation
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from openkamil import narzedzia, oznaczenia, zmiany_arkusza, zmiany_dokumentu, zmiany_pdf
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci


@pytest.mark.parametrize(
    ("tekst", "rgb"),
    [
        ("żółty", "FFFF00"),
        ("na zielono", "92D050"),
        ("jasnoniebieski", "9DC3E6"),
        ("#ffcc00", "FFCC00"),
        ("brak", None),
    ],
)
def test_kolor_jak_mowi_czlowiek(tekst, rgb):
    assert oznaczenia.kolor(tekst) == rgb


def test_nieznany_kolor_mowi_jakie_sa():
    with pytest.raises(BladPamieci, match="żółty, zielony"):
        oznaczenia.kolor("koperkowy")


def test_kazde_pole_zmiany_przechodzi_kontrole(tmp_path):
    zmiana = {"znajdz": "a", "kolor": "żółty", "komentarz": "b"}
    assert narzedzia._sprawdz_zmiany([zmiana], ".docx", tmp_path / "a.docx") == [zmiana]
    pola = set(narzedzia.ZMIANY["items"]["properties"])
    assert {"kolor", "komentarz", "wiersze_gdzie", "recenzje", "autor"} <= pola


# --- Word ----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def umowa(tmp_path):
    d = Document()
    p = d.add_paragraph("Czynsz wynosi ")
    p.add_run("3 200").bold = True
    p.add_run(" zł miesięcznie.")
    d.add_paragraph("Kaucja: dwukrotność czynszu. Czynsz płatny do 10. dnia miesiąca.")
    d.save(tmp_path / "umowa.docx")
    return tmp_path / "umowa.docx"


def _word(plik, *zmiany, **kw):
    cel = plik.with_name("po.docx")
    opisy, uwagi = zmiany_dokumentu.zmien(plik, cel, list(zmiany), **kw)
    return cel, opisy, uwagi


def test_word_kolor_przez_granice_pogrubienia(umowa):
    cel, opisy, uwagi = _word(umowa, {"znajdz": "wynosi 3 200 zł", "kolor": "żółty"})
    d = Document(cel)
    zolte = [r for r in d.paragraphs[0].runs if r.font.highlight_color]
    assert "".join(r.text for r in zolte) == "wynosi 3 200 zł" and [r.bold for r in zolte] == [None, True, None]
    assert d.paragraphs[0].text == "Czynsz wynosi 3 200 zł miesięcznie." and not uwagi
    assert "żółty" in opisy[0]
    assert "[żółty] wynosi 3 200 zł" in pl.czytaj(cel)  # Kamil i człowiek widzą to samo
    bez = cel.with_name("bez.docx")
    zmiany_dokumentu.zmien(cel, bez, [{"znajdz": "wynosi 3 200 zł", "kolor": "brak"}])
    assert "Zaznaczone kolorem" not in pl.czytaj(bez)


def test_word_komentarz_stoi_przy_tekscie_i_ma_autora(umowa):
    cel, opisy, _ = _word(
        umowa,
        {"znajdz": "dwukrotność czynszu", "komentarz": "Rynkowo to jeden czynsz.\nProponuję zmienić."},
        {"znajdz": "Czynsz", "komentarz": "Netto czy brutto?"},
    )
    tekst = pl.czytaj(cel)
    assert "Kamil, do „dwukrotność czynszu”] Rynkowo to jeden czynsz. Proponuję zmienić." in tekst
    assert "do „Czynsz”] Netto czy brutto?" in tekst and "pierwsze z 2 miejsc" in opisy[1]
    assert len(list(Document(cel).comments)) == 2


def _recenzja(umowa, tmp_path):
    d = Document(umowa)
    p = d.paragraphs[0]._p
    r = p.findall(qn("w:r"))[1]
    nowy = deepcopy(r)
    nowy.find(qn("w:t")).text = "3 900"
    skr = parse_xml(f'<w:del {nsdecls("w")} w:id="90" w:author="Jerzy Sowa"/>')
    dop = parse_xml(f'<w:ins {nsdecls("w")} w:id="91" w:author="Jerzy Sowa"/>')
    r.addprevious(skr)
    skr.append(r)
    r.find(qn("w:t")).tag = qn("w:delText")
    skr.addnext(dop)
    dop.append(nowy)
    q = d.paragraphs[1]._p
    q.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="92" w:author="Anna Lis"><w:r><w:t xml:space="preserve"> Odsetki 2%.</w:t></w:r></w:ins>'
        )
    )
    d.save(tmp_path / "recenzja.docx")
    return tmp_path / "recenzja.docx"


@pytest.mark.parametrize(
    ("zmiana", "czynsz", "odsetki"),
    [
        ({"recenzje": "przyjmij"}, "3 900", True),
        ({"recenzje": "odrzuc"}, "3 200", False),
        ({"recenzje": "odrzuc", "autor": "Sowa"}, "3 200", None),
        ({"recenzje": "przyjmij", "znajdz": "3 900"}, "3 900", None),
    ],
)
def test_word_przyjecie_i_odrzucenie(umowa, tmp_path, zmiana, czynsz, odsetki):
    cel, _, _ = _word(_recenzja(umowa, tmp_path), zmiana)
    tekst = pl.czytaj(cel)
    assert f"Czynsz wynosi {czynsz} zł miesięcznie." in tekst
    assert ("[dopisane:  Odsetki 2%.]" in tekst) == (odsetki is None)
    assert ("Odsetki" in tekst) == (odsetki is not False)


def test_word_nieznany_autor_mowi_kto_jest(umowa, tmp_path):
    with pytest.raises(BladPamieci, match="Jerzy Sowa, Anna Lis"):
        _word(_recenzja(umowa, tmp_path), {"recenzje": "przyjmij", "autor": "Nowak"})


def test_word_usuniecie_komentarzy(umowa):
    cel, _, _ = _word(umowa, {"znajdz": "Kaucja", "komentarz": "za dużo"})
    bez = cel.with_name("bez.docx")
    zmiany_dokumentu.zmien(cel, bez, [{"recenzje": "usun_komentarze"}])
    assert "omentarz" not in pl.czytaj(bez) and "Kaucja: dwukrotność" in pl.czytaj(bez)


# --- PowerPoint ------------------------------------------------------------------------------------------------------------
def test_slajd_kolor_i_komentarz(tmp_path):
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[5])
    s.shapes.title.text = "Sprzedaż wzrosła o 40%"
    p.save(tmp_path / "a.pptx")
    cel = tmp_path / "b.pptx"
    zmiany_dokumentu.zmien(
        tmp_path / "a.pptx", cel, [{"znajdz": "40%", "kolor": "żółty", "komentarz": "Skąd ta liczba?"}]
    )
    assert Presentation(cel).slides[0].shapes.title.text == "Sprzedaż wzrosła o 40%"
    assert "Skąd ta liczba?" in pl.czytaj(cel)
    with zipfile.ZipFile(cel) as z:
        assert b"highlight" in z.read("ppt/slides/slide1.xml")


# --- Excel ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def zamowienia(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Grudzień"
    ws.append(["Klient", "Kwota", "Status"])
    for w in [("Ala", 100, "zapłacone"), ("Bis", 250, "czeka"), ("Cis", 900, "czeka"), ("Dom", 40, "zapłacone")]:
        ws.append(w)
    ws.append(["Razem", "=SUM(B2:B5)", None])
    ws["B2"].comment = Comment("rabat uzgodniony", "Kasia")
    wb.save(tmp_path / "zam.xlsx")
    return tmp_path / "zam.xlsx"


def _excel(plik, *zmiany, nazwa="po.xlsx"):
    cel = plik.with_name(nazwa)
    opisy, uwagi = zmiany_arkusza.zmien(plik, cel, list(zmiany))
    return load_workbook(cel)["Grudzień"], opisy, uwagi


def _kolorowe(ws):
    return {k.coordinate for w in ws for k in w if k.fill.fill_type and k.fill.fgColor.rgb.endswith("FFFF00")}


def test_excel_wiersze_z_warunkiem(zamowienia):
    czeka = [{"kolumna": "Status", "jest": ["czeka"]}, {"kolumna": "Kwota", "od": 500}]
    ws, opisy, _ = _excel(zamowienia, {"wiersze_gdzie": czeka, "kolor": "żółty", "komentarz": "Zadzwonić"})
    assert _kolorowe(ws) == {"A4", "B4", "C4"} and ws["A4"].comment.text.strip() == "Zadzwonić"
    assert ws["B2"].comment.text == "rabat uzgodniony" and ws["B6"].value == "=SUM(B2:B5)"
    assert "1 z 4 wierszy" in opisy[0]


def test_excel_zmiana_i_usuniecie_tylko_pasujacych(zamowienia):
    czeka = [{"kolumna": "Status", "jest": ["czeka"]}]
    ws, _, _ = _excel(zamowienia, {"wiersze_gdzie": czeka, "komorki": "B:B", "przelicz": "X*2"})
    assert [ws[f"B{i}"].value for i in range(2, 6)] == [100, 500, 1800, 40]
    ws, _, _ = _excel(zamowienia, {"wiersze_gdzie": czeka, "usun": "wiersze"}, nazwa="u.xlsx")
    assert [ws[f"A{i}"].value for i in range(1, 5)] == ["Klient", "Ala", "Dom", "Razem"]


def test_excel_wybor_po_kolorze_od_czlowieka(zamowienia):
    ws, _, _ = _excel(zamowienia, {"znajdz": "Bis", "kolor": "żółty"})
    assert _kolorowe(ws) == {"A3"}
    z_kolorem = [{"kolumna": "kolor w arkuszu", "zawiera": ["żółty"]}]
    ws, _, _ = _excel(
        zamowienia.with_name("po.xlsx"),
        {"wiersze_gdzie": z_kolorem, "komorki": "C:C", "wartosc": "zapłacone"},
        nazwa="k.xlsx",
    )
    assert [ws[f"C{i}"].value for i in range(2, 6)] == ["zapłacone", "zapłacone", "czeka", "zapłacone"]


def test_excel_warunek_bez_trafien_i_usuniecie_komentarzy(zamowienia):
    with pytest.raises(BladPamieci, match="żaden z 4 wierszy"):
        _excel(zamowienia, {"wiersze_gdzie": [{"kolumna": "Klient", "jest": ["Zed"]}], "kolor": "żółty"})
    ws, _, _ = _excel(zamowienia, {"recenzje": "usun_komentarze"})
    assert ws["B2"].comment is None


# --- PDF -----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def pdf(tmp_path):
    c = canvas.Canvas(str(tmp_path / "u.pdf"))
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "Cena montazu wynosi 1200 zl")
    c.drawString(72, 684, "netto, platne w 14 dni. Imie: ............")
    c.showPage()
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "Kara 1200 zl za dzien")
    c.save()
    return tmp_path / "u.pdf"


def _pdf(plik, *zmiany, nazwa="po.pdf"):
    cel = plik.with_name(nazwa)
    return cel, *zmiany_pdf.zmien(plik, cel, list(zmiany))


def _piksel(plik, nr, x, y):
    dok = pdfium.PdfDocument(plik)
    try:
        obraz = dok[nr].render(scale=1).to_pil().convert("RGB")
        return obraz.getpixel((x, obraz.height - y))
    finally:
        dok.close()


def test_pdf_kolor_na_dwoch_liniach_widac_i_czyta_sie(pdf):
    cel, opisy, uwagi, strony = _pdf(pdf, {"znajdz": "wynosi 1200 zl netto", "kolor": "żółty"})
    [a] = [x.get_object() for x in PdfReader(cel).pages[0]["/Annots"]]
    assert a["/Subtype"] == "/Highlight" and a["/T"] == "Kamil" and len(a["/QuadPoints"]) == 16
    assert strony == [1] and not uwagi  # samo zaznaczenie nie pyta o puste miejsca druku
    r, g, b = _piksel(cel, 0, 222, 710)
    assert r > 200 and g > 200 and b < 90
    assert _piksel(pdf, 0, 222, 710) == (255, 255, 255)
    assert "zaznaczone na kolor żółty (Kamil) przy „wynosi 1200 zl netto”" in pl.czytaj(cel)
    assert "żółty" in opisy[0]


def test_pdf_komentarz_w_pierwszym_miejscu_a_kolor_we_wszystkich(pdf):
    cel, opisy, _, strony = _pdf(pdf, {"znajdz": "1200 zl", "komentarz": "Netto czy brutto? Sprawdź żółć"})
    assert strony == [1] and "pierwsze z 2 miejsc" in opisy[0]
    assert "Sprawdź żółć" in pl.czytaj(cel)
    cel, _, _, strony = _pdf(pdf, {"znajdz": "1200 zl", "kolor": "zielony", "komentarz": "x"}, nazwa="b.pdf")
    assert strony == [1, 2]


def test_pdf_zdjecie_koloru_i_usuniecie_komentarzy(pdf):
    cel, *_ = _pdf(
        pdf, {"znajdz": "Kara", "kolor": "żółty"}, {"znajdz": "1200 zl", "ktore": 1, "komentarz": "za drogo"}
    )
    bez, *_ = _pdf(cel, {"znajdz": "Kara", "kolor": "brak"}, nazwa="b.pdf")
    assert "za drogo" in pl.czytaj(bez) and "„Kara”" not in pl.czytaj(bez)
    bez, opisy, _, _ = _pdf(cel, {"recenzje": "usun_komentarze"}, nazwa="c.pdf")
    assert "za drogo" not in pl.czytaj(bez) and "„Kara" in pl.czytaj(bez) and opisy == ["usunięte komentarze: 1"]
    with pytest.raises(BladPamieci, match="nie ma komentarzy"):
        _pdf(pdf, {"recenzje": "usun_komentarze"}, nazwa="d.pdf")
    with pytest.raises(BladPamieci, match="nie jest w tym pliku zaznaczone"):
        _pdf(pdf, {"znajdz": "Kara", "kolor": "brak"}, nazwa="e.pdf")


def test_pdf_skan_dostaje_komentarz_w_miejscu(tmp_path):
    c = canvas.Canvas(str(tmp_path / "skan.pdf"))
    c.rect(100, 100, 50, 50)
    c.save()
    with pytest.raises(BladPamieci, match="skan"):
        _pdf(tmp_path / "skan.pdf", {"znajdz": "Kwota", "kolor": "żółty"})
    cel, opisy, _, _ = _pdf(tmp_path / "skan.pdf", {"strona": 1, "x": 50, "y": 50, "komentarz": "Brak podpisu"})
    [a] = [x.get_object() for x in PdfReader(cel).pages[0]["/Annots"]]
    assert a["/Subtype"] == "/Text" and a["/Contents"] == "Brak podpisu" and "stronie 1" in opisy[0]
    assert _piksel(cel, 0, 300, 420 - 15) != (255, 255, 255)
    with pytest.raises(BladPamieci, match="podaj też znajdz"):
        _pdf(tmp_path / "skan.pdf", {"strona": 1, "x": 50, "y": 50, "kolor": "żółty"})


def test_pdf_obrocona_strona(pdf):
    w = PdfWriter(clone_from=PdfReader(pdf))
    w.pages[0].rotate(90)
    w.write(pdf.with_name("obr.pdf"))
    cel, *_ = _pdf(pdf.with_name("obr.pdf"), {"znajdz": "1200 zl", "ktore": 1, "kolor": "żółty"})
    assert "przy „1200 zl”" in pl.czytaj(cel)


# --- PDF: zaznaczenia osoby zostają ---------------------------------------------------------------------------------------
@pytest.fixture
def najem(tmp_path):
    c = canvas.Canvas(str(tmp_path / "um.pdf"))
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "Najemca placi czynsz do dziesiatego dnia kazdego miesiaca")
    c.drawString(72, 684, "kwota 3 200 zl przelewem na konto Wynajmujacego.")
    c.save()
    return tmp_path / "um.pdf"


AKAPIT = "Najemca placi czynsz do dziesiatego dnia kazdego miesiaca kwota 3 200 zl przelewem na konto Wynajmujacego."


def _kolory(plik):
    """(kolor, tekst, komentarz) każdego zaznaczenia, tak jak czyta je Kamil."""
    return re.findall(r"zaznaczone na kolor (\S+) \(Kamil\) przy „([^”]*)”(?:: (.*))?", pl.czytaj(plik))


def _obraz(plik):
    dok = pdfium.PdfDocument(plik)
    try:
        return dok[0].render(scale=1).to_pil().convert("RGB")
    finally:
        dok.close()


def test_pdf_komentarz_nie_rusza_kolorow_osoby(najem):
    zielony, *_ = _pdf(najem, {"znajdz": AKAPIT, "kolor": "zielony"})
    cel, *_ = _pdf(zielony, {"znajdz": "czynsz", "komentarz": "sprawdz"}, nazwa="b.pdf")
    assert _kolory(cel) == [("zielony", AKAPIT, ""), ("zielony", "czynsz", "sprawdz")]
    lewo, gora, prawo, dol = ImageChops.difference(_obraz(cel), _obraz(zielony)).getbbox()
    assert 140 < lewo and prawo < 190 and dol - gora <= 3  # tylko cienka linia pod słowem
    cel, *_ = _pdf(cel, {"znajdz": "czynsz", "komentarz": "i termin"}, nazwa="c.pdf")
    assert len(_kolory(cel)) == 3
    zolty, *_ = _pdf(najem, {"znajdz": "czynsz", "komentarz": "x"}, nazwa="d.pdf")  # bez koloru pod spodem: żółty
    assert _kolory(zolty) == [("żółty", "czynsz", "x")]


def test_pdf_dwa_zaznaczenia_w_jednym_wywolaniu_zostaja_oba(najem):
    cel, opisy, *_ = _pdf(
        najem, {"znajdz": "miesiaca kwota", "kolor": "zielony"}, {"znajdz": "Najemca", "kolor": "różowy"}
    )
    assert [k[:2] for k in _kolory(cel)] == [("zielony", "miesiaca kwota"), ("jasnoróżowy", "Najemca")]
    assert len(opisy) == 2 and "zostało" not in " ".join(opisy)


def test_pdf_zmiana_koloru_tego_samego_fragmentu_a_szersze_zostaje(najem):
    zielony, *_ = _pdf(najem, {"znajdz": "miesiaca kwota", "kolor": "zielony"})
    cel, opisy, *_ = _pdf(zielony, {"znajdz": "miesiaca kwota", "kolor": "różowy"}, nazwa="b.pdf")
    assert [k[:2] for k in _kolory(cel)] == [("jasnoróżowy", "miesiaca kwota")] and "zostało" not in opisy[0]
    for znajdz in ("kwota", "miesiaca kwota 3 200 zl"):  # węższe i szersze od zielonego
        cel, opisy, *_ = _pdf(zielony, {"znajdz": znajdz, "kolor": "różowy"}, nazwa="c.pdf")
        assert [k[:2] for k in _kolory(cel)] == [("zielony", "miesiaca kwota"), ("jasnoróżowy", znajdz)]
        assert "zostało tu też wcześniejsze zaznaczenie (zielony)" in opisy[0]


def test_pdf_zdjecie_koloru_mowi_co_zniknelo_razem_z_nim(najem):
    cel, *_ = _pdf(najem, {"znajdz": AKAPIT, "kolor": "zielony"}, {"znajdz": "konto", "komentarz": "które?"})
    bez, opisy, *_ = _pdf(cel, {"znajdz": "czynsz", "kolor": "brak"}, nazwa="b.pdf")
    assert [k[1:] for k in _kolory(bez)] == [("konto", "które?")]
    assert "obejmowało więcej tekstu: „Najemca placi czynsz" in opisy[0] and "komentarz" not in opisy[0]
    _, opisy, *_ = _pdf(cel, {"znajdz": "konto", "kolor": "brak"}, nazwa="c.pdf")
    assert "zniknął komentarz: „które?”" in opisy[0]
    sam, *_ = _pdf(najem, {"znajdz": "czynsz", "kolor": "zielony"}, nazwa="d.pdf")
    _, opisy, *_ = _pdf(sam, {"znajdz": "czynsz", "kolor": "brak"}, nazwa="e.pdf")
    assert opisy == ["„czynsz” bez koloru"]


def test_pdf_zaznaczenie_bez_linii_albo_z_innego_programu(najem):
    """Sam /Rect zamiast linii i linie wyższe niż nasze: to dalej ten sam fragment."""
    from pypdf.generic import ArrayObject, FloatObject, NameObject

    zielony, *_ = _pdf(najem, {"znajdz": "zl", "kolor": "zielony"})
    for zmiana in ("bez linii", "wyższe"):
        w = PdfWriter(clone_from=PdfReader(zielony))
        a = w.pages[0]["/Annots"][0].get_object()
        if zmiana == "bez linii":
            del a["/QuadPoints"]
        else:
            q = [float(x) for x in a["/QuadPoints"]]
            q = [v + (0 if i % 2 == 0 else 2 if i in (1, 3) else -2) for i, v in enumerate(q)]
            a[NameObject("/QuadPoints")] = ArrayObject([FloatObject(x) for x in q])
        w.write(najem.with_name("obcy.pdf"))
        cel, *_ = _pdf(najem.with_name("obcy.pdf"), {"znajdz": "zl", "kolor": "różowy"}, nazwa="f.pdf")
        assert [k[0] for k in _kolory(cel)] == ["jasnoróżowy"], zmiana
