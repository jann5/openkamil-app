"""Uwagi człowieka naniesione na PDF, slajdy i pliki LibreOffice: Kamil dostaje je razem z treścią."""

import zipfile

import pytest
from pptx import Presentation
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Cm
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import FreeText, Highlight, Text
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import porownanie_dokumentow

OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# --- PDF ---
def _q(x0, y0, x1, y1):
    return ArrayObject([FloatObject(v) for v in (x0, y1, x1, y1, x0, y0, x1, y0)])


def _pdf(tmp_path, uwagi):
    c = canvas.Canvas(str(tmp_path / "czysty.pdf"))
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "Cena montazu wynosi 1200 zl netto")
    c.drawString(72, 680, "Termin platnosci: 14 dni")
    c.showPage()
    c.setFont("Helvetica", 12)
    c.drawString(72, 700, "Druga strona umowy")
    c.save()
    w = PdfWriter(clone_from=PdfReader(tmp_path / "czysty.pdf"))
    for strona, a, dodatki in uwagi:
        for k, v in dodatki.items():
            a[NameObject(k)] = v if not isinstance(v, str) else TextStringObject(v)
        w.add_annotation(strona, a)
    w.write(tmp_path / "umowa.pdf")
    return tmp_path / "umowa.pdf"


def _zaznacz(y, **kw):
    return Highlight(rect=(72, y - 3, 130, y + 11), quad_points=_q(72, y - 3, 130, y + 11), **kw)


def test_uwagi_z_pdf_maja_strone_autora_tresc_i_miejsce(tmp_path):
    skreslenie = _zaznacz(680)
    p = _pdf(
        tmp_path,
        [
            (0, _zaznacz(700), {"/T": "Anna Lis", "/Contents": "za drogo, max 1000"}),
            (0, skreslenie, {"/Subtype": NameObject("/StrikeOut")}),
            (0, FreeText(text="podpis do piatku", rect=(300, 500, 420, 530)), {}),
            (1, Text(text="dopisac kare umowna", rect=(500, 694, 520, 714)), {"/T": "Anna Lis"}),
        ],
    )
    tekst = pl.czytaj(p)
    uwagi, _, reszta = tekst.partition("[strona 1]")
    linie = uwagi.strip().splitlines()
    assert linie[0] == "Uwagi naniesione na PDF: 4"
    assert (
        linie[1].startswith("- strona 1, zaznaczone na kolor czerwony (Anna Lis) przy „Cena mont")
        and "za drogo, max 1000" in linie[1]
    )
    assert linie[2].startswith("- strona 1, skreślone przy „Termin") and "Cena" not in linie[2]
    assert linie[3] == "- strona 1, dopisany tekst: podpis do piatku"
    assert linie[4] == "- strona 2, notatka (Anna Lis) przy „Druga strona umowy”: dopisac kare umowna"
    assert "Cena montazu wynosi 1200 zl netto" in reszta


def test_odreczne_znaki_wskazuja_strone_a_linki_i_okienka_to_nie_uwagi(tmp_path):
    rect = ArrayObject([FloatObject(v) for v in (10, 10, 50, 50)])
    obce = [
        DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject(s), NameObject("/Rect"): rect})
        for s in ("/Ink", "/Link", "/Popup")
    ]  # fmt: skip
    tekst = pl.czytaj(_pdf(tmp_path, [(1, a, {}) for a in obce]))
    assert tekst.startswith("Odręczne znaki na stronach: 2 (zobaczysz je przez plik_podglad)")
    assert "Uwagi naniesione" not in tekst


def test_pdf_bez_uwag_i_z_dziwna_uwaga_dalej_sie_czyta(tmp_path):
    assert pl.czytaj(_pdf(tmp_path, [])).startswith("[strona 1]")
    zla = DictionaryObject(
        {NameObject("/Subtype"): NameObject("/Highlight"), NameObject("/QuadPoints"): NameObject("/X")}
    )
    assert "Cena montazu" in pl.czytaj(_pdf(tmp_path, [(0, zla, {})]))


# --- PowerPoint ---
def _czesc(rodzic, pakiet, nazwa, rodzaj, xml):
    return rodzic.relate_to(Part(PackURI(nazwa), "application/xml", pakiet, xml.encode()), rodzaj)


def _slajdy(tmp_path, *teksty):
    p = Presentation()
    for t in teksty:
        s = p.slides.add_slide(p.slide_layouts[6])
        s.shapes.add_textbox(Cm(1), Cm(1), Cm(10), Cm(2)).text_frame.text = t
    return p


P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
P188 = (
    'xmlns:p188="http://schemas.microsoft.com/office/powerpoint/2018/8/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:ac="http://schemas.microsoft.com/office/drawing/2013/main/command"'
)


def test_komentarze_na_slajdach_starsze_i_nowsze(tmp_path):
    p = _slajdy(tmp_path, "Sprzedaż rośnie o 12%", "Plan na 2027")
    pakiet, (a, b) = p.part.package, p.slides
    _czesc(p.part, pakiet, "/ppt/commentAuthors.xml", f"{OFFICE}/commentAuthors",
           f'<p:cmAuthorLst {P}><p:cmAuthor id="0" name="Marek Bąk"/></p:cmAuthorLst>')  # fmt: skip
    _czesc(a.part, pakiet, "/ppt/comments/comment1.xml", f"{OFFICE}/comments",
           f'<p:cmLst {P}><p:cm authorId="0" idx="1"><p:pos x="1" y="1"/><p:text>Skąd te 12%?</p:text></p:cm></p:cmLst>')  # fmt: skip
    _czesc(p.part, pakiet, "/ppt/authors.xml", "http://schemas.microsoft.com/office/2018/10/relationships/authors",
           f'<p188:authorLst {P188}><p188:author id="{{A}}" name="Ola Maj"/></p188:authorLst>')  # fmt: skip
    nr = b.shapes[0].shape_id
    _czesc(b.part, pakiet, "/ppt/comments/modernComment_1.xml",
           "http://schemas.microsoft.com/office/2018/10/relationships/comments",
           f'<p188:cmLst {P188}><p188:cm id="1" authorId="{{A}}" status="resolved"><ac:deMkLst><ac:spMk id="{nr}"/>'
           '</ac:deMkLst><p188:replyLst><p188:reply id="2" authorId="{A}"><p188:txBody><a:p><a:r><a:t>Już zmieniam</a:t>'
           "</a:r></a:p></p188:txBody></p188:reply></p188:replyLst><p188:txBody><a:p><a:r><a:t>Dodaj </a:t></a:r><a:r>"
           "<a:t>budżet</a:t></a:r></a:p></p188:txBody></p188:cm></p188:cmLst>")  # fmt: skip
    p.save(tmp_path / "p.pptx")
    tekst = pl.czytaj(tmp_path / "p.pptx")
    assert "Komentarzy: 3" in tekst.splitlines()[0]
    pierwszy, drugi = tekst.split("[slajd 2]")
    assert "Komentarz (Marek Bąk): Skąd te 12%?" in pierwszy
    assert "Komentarz (Ola Maj, załatwione) przy „Plan na 2027”: Dodaj budżet" in drugi
    assert "Komentarz (odpowiedź, Ola Maj): Już zmieniam" in drugi
    # Dwie wersje różniące się tylko komentarzem mają tę samą treść.
    assert "Komentarz" not in pl.slajdy_tekstem(tmp_path / "p.pptx", uwagi=False)


def test_ukryty_slajd_schemat_i_obraz(tmp_path):
    p = _slajdy(tmp_path, "Widoczny", "Tylko dla zarządu")
    p.slides[1]._element.set("show", "0")
    s = p.slides[0]
    dgm = "http://schemas.openxmlformats.org/drawingml/2006/diagram"

    def pole(nr, t="", typ="node"):
        tresc = f"<dgm:t><a:p><a:r><a:t>{t}</a:t></a:r></a:p></dgm:t>" if t else ""
        return f'<dgm:pt modelId="{nr}" type="{typ}">{tresc}</dgm:pt>'

    laczenia = "".join(
        f'<dgm:cxn modelId="c{a}{b}" srcId="{a}" destId="{b}" srcOrd="{o}"/>'
        for a, b, o in [("0", "2", 1), ("0", "1", 0), ("1", "3", 0)]
    )
    rel = _czesc(s.part, p.part.package, "/ppt/diagrams/data1.xml", f"{OFFICE}/diagramData",
        f'<dgm:dataModel xmlns:dgm="{dgm}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><dgm:ptLst>'
        + pole("0", typ="doc") + pole("2", "Wdrożenie") + pole("1", "Analiza") + pole("3", "Rozmowy z klientem")
        + pole("9", "ozdoba", "pres") + f"</dgm:ptLst><dgm:cxnLst>{laczenia}</dgm:cxnLst></dgm:dataModel>")  # fmt: skip
    ramka = s.shapes.add_table(1, 1, Cm(1), Cm(5), Cm(5), Cm(1))._element
    dane = ramka.graphic.graphicData
    dane.set("uri", dgm)
    for x in list(dane):
        dane.remove(x)
    dane.append(dane.makeelement(f"{{{dgm}}}relIds", {f"{{{OFFICE}}}dm": rel}))
    from PIL import Image

    Image.new("RGB", (20, 20), "red").save(tmp_path / "o.png")
    s.shapes.add_picture(str(tmp_path / "o.png"), Cm(1), Cm(9))._element.nvPicPr.cNvPr.set("descr", "Mapa oddziałów")
    p.save(tmp_path / "p.pptx")
    tekst = pl.czytaj(tmp_path / "p.pptx")
    assert "Ukryte slajdy: 2." in tekst and "[slajd 2, ukryty: nie pojawia się w pokazie]\nTylko dla zarządu" in tekst
    assert "Schemat:\n- Analiza\n  - Rozmowy z klientem\n- Wdrożenie\n" in tekst and "ozdoba" not in tekst
    assert "Obrazy na slajdzie: 1 („Mapa oddziałów”)" in tekst


# --- LibreOffice ---
ODF = (
    'xmlns:office="o" xmlns:text="t" xmlns:table="b" xmlns:dc="d"'
)  # fmt: skip
UWAGA = "<office:annotation><dc:creator>Ewa</dc:creator><text:p>{}</text:p></office:annotation>"


@pytest.mark.parametrize(
    ("nazwa", "tresc", "oczekiwane"),
    [
        (
            "a.odt",
            "<office:text><text:p>Cena " + UWAGA.format("ile dokładnie?") + "do ustalenia</text:p></office:text>",
            "Komentarze w pliku:\n- Ewa przy „Cena do ustalenia”: ile dokładnie?\n\nCena do ustalenia",
        ),
        (
            "a.ods",
            '<table:table table:name="Stan"><table:table-row><table:table-cell><text:p>Śruba</text:p></table:table-cell>'
            "<table:table-cell>" + UWAGA.format("policzyć jeszcze raz") + "<text:p>5</text:p></table:table-cell>"
            "</table:table-row></table:table>",
            "Komentarze w pliku:\n- Ewa przy „Śruba | 5”: policzyć jeszcze raz\n\nArkusz „Stan”, 1 wierszy:\nŚruba | 5",
        ),
    ],
)
def test_komentarze_z_libreoffice(tmp_path, nazwa, tresc, oczekiwane):
    with zipfile.ZipFile(tmp_path / nazwa, "w") as z:
        z.writestr(
            "content.xml",
            f"<office:document-content {ODF}><office:body>{tresc}</office:body></office:document-content>",
        )
    assert pl.czytaj(tmp_path / nazwa) == oczekiwane
    if nazwa.endswith("odt"):
        assert [x.tekst for x in porownanie_dokumentow.czytaj(tmp_path / nazwa).linie] == ["Cena do ustalenia"]
