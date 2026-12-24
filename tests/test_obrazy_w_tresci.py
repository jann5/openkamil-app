"""Treść na obrazach wstawionych do dokumentu: Kamil ją czyta albo mówi, że jest. Nigdy nie znika po cichu."""

import io
import re
import zipfile

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from openkamil import obrazy_w_tresci as ow
from openkamil import pliki as pl
from openkamil import porownanie_dokumentow, rodzaje_plikow, tresc_pdf
from openkamil import tekst_skanu as ts
from openkamil.pamiec import BladPamieci

FAKTURA = "Faktura FV 12/2026\nMontaż okien | 2 450,00\nDo zapłaty | 3 013,50 zł do 15.12.2026"
PARAGON = "Paragon 77\nKawa | 14,00\nRazem | 14,00 zł"
NAPIS = "Zakład Szklarski Nowak"
ZDANIE = "Zwykły tekst strony z opisem oferty i warunków umowy dla klienta, linia "


class Mac:
    """Podstawiony odczyt macOS: odcień szarości na środku obrazu mówi, co na nim „napisano”."""

    def __init__(self, monkeypatch):
        self.teksty = {60: FAKTURA, 100: PARAGON, 140: NAPIS, 200: "", 0: "", 255: ""}  # 200: zdjęcie
        self.czytane, self.watpliwe, self.zepsuty_po = [], [], None
        monkeypatch.setattr(ts, "mozna", lambda: True)
        monkeypatch.setattr(ts, "jest_druk", lambda pliki: [bool(self.teksty[self.odcien(p)]) for p in pliki])
        monkeypatch.setattr(ts, "obraz", self.obraz)
        self.zapomnij()

    def zapomnij(self):
        ts._pamiec.clear()
        ow._znane.clear()

    def odcien(self, plik):
        with Image.open(plik) as img:
            o = img.convert("L").getpixel((img.width // 2, img.height // 2))
        return min(self.teksty, key=lambda x: abs(x - o))

    def obraz(self, plik):
        if self.zepsuty_po is not None and len(self.czytane) >= self.zepsuty_po:
            raise ts.BladOdczytu("nie zadziałało")
        o = self.odcien(plik)
        self.czytane.append(o)
        linie = [
            [ts.Slowo(60 + 200 * i, 150 + 200 * i, 100 + 20 * nr, 11, x) for i, x in enumerate(linia.split(" | "))]
            for nr, linia in enumerate(self.teksty[o].splitlines())
        ]
        s = ts.Strona(1, 842, linie, list(self.watpliwe))
        ts._do_pamieci((ts.odcisk(plik), 0), s)
        return s


@pytest.fixture
def mac(monkeypatch):
    return Mac(monkeypatch)


def png(odcien, rozmiar=(600, 300), prawa=None):
    img = Image.new("L", rozmiar, odcien)
    if prawa is not None:
        img.paste(prawa, (rozmiar[0] // 2, 0, *rozmiar))
    img.save(b := io.BytesIO(), "PNG")
    b.seek(0)
    return b


def word(cel, *obrazy, naglowek=None):
    from docx import Document

    d = Document()
    for i, o in enumerate(obrazy, 1):
        d.add_paragraph(f"Akapit {i}.")
        d.add_picture(o)
    d.add_paragraph("Koniec pisma.")
    if naglowek:
        d.sections[0].header.paragraphs[0].add_run().add_picture(naglowek)
    d.save(cel)
    return cel


def slajdy(cel, *obrazy):
    from pptx import Presentation

    p = Presentation()
    for o in obrazy:
        p.slides.add_slide(p.slide_layouts[5]).shapes.add_picture(o, 0, 0)
    p.save(cel)
    return cel


def arkusz(cel, *obrazy):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as Obraz

    w = Workbook()
    w.active["A1"] = "Dane"
    for i, o in enumerate(obrazy):
        w.active.add_image(Obraz(o), f"C{4 + 20 * i}")
    w.save(cel)
    return cel


def odt(cel, *obrazy):
    ns = (
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"'
    )
    ramki = [f'<draw:frame><draw:image xlink:href="Pictures/{i}.png"/></draw:frame>' for i in range(len(obrazy))]
    tresc = "".join(f"<text:p>Akapit. {r}</text:p>" if i % 2 == 0 else r for i, r in enumerate(ramki))
    with zipfile.ZipFile(cel, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr(
            "content.xml", f"<office:c {ns}><office:body><office:text>{tresc}</office:text></office:body></office:c>"
        )
        for i, o in enumerate(obrazy):
            z.writestr(f"Pictures/{i}.png", o.getvalue())
    return cel


def strona(c, linii=8):
    pl._czcionki()
    c.setFont("Kamil", 10)
    for i in range(linii):
        c.drawString(50, 780 - 14 * i, f"{ZDANIE}{i}.")


def pdf(cel, *obrazy):
    c = canvas.Canvas(str(cel), pagesize=(595, 842))
    for o in obrazy:
        strona(c)
        c.drawImage(ImageReader(o), 50, 300, 400, 200)
        c.showPage()
    c.save()
    return cel


PLIKI = [(word, "a.docx"), (slajdy, "a.pptx"), (arkusz, "a.xlsx"), (odt, "a.odt"), (pdf, "a.pdf")]


@pytest.mark.parametrize(("zrob", "nazwa"), PLIKI)
def test_tresc_z_obrazu_jest_w_tekscie_pliku(tmp_path, mac, zrob, nazwa):
    plik = zrob(tmp_path / nazwa, png(60), png(200), png(100))
    tekst = pl.czytaj(plik)
    assert FAKTURA in tekst and PARAGON in tekst and tekst.index("Faktura FV") < tekst.index("Paragon 77")
    assert "część treści jest na obrazach" in tekst and "treści tu nie ma" not in tekst
    assert sorted(mac.czytane) == [60, 100]  # zdjęcie bez druku odpadło po jednym spojrzeniu
    assert pl.czytaj(plik) == tekst and len(mac.czytane) == 2


@pytest.mark.parametrize("czemu", ["linux", "blad"])
@pytest.mark.parametrize(("zrob", "nazwa"), PLIKI)
def test_nieodczytany_obraz_jest_nazwany(tmp_path, mac, monkeypatch, zrob, nazwa, czemu):
    if czemu == "linux":
        monkeypatch.setattr(ts, "mozna", lambda: False)
    else:
        mac.zepsuty_po = 1
    tekst = pl.czytaj(zrob(tmp_path / nazwa, png(60), png(100)))
    ktore = {"linux": "1-2", "blad": "2"}[czemu]
    assert (f"na stronach {ktore} obok tekstu są obrazy" if nazwa == "a.pdf" else f"(obraz {ktore})") in tekst
    assert "plik_podglad" in tekst and "Paragon" not in tekst and (FAKTURA in tekst) == (czemu == "blad")


@pytest.mark.parametrize(("zrob", "nazwa"), PLIKI)
def test_po_kawalku_wychodzi_to_samo_co_naraz(tmp_path, mac, monkeypatch, zrob, nazwa):
    monkeypatch.setattr(ow, "NARAZ", 1)
    plik = zrob(tmp_path / nazwa, png(60), png(100), png(140), png(60, (500, 200)))
    calosc = re.sub(r"\AUWAGA.*\n", "", pl.czytaj(plik))
    mac.zapomnij()
    monkeypatch.setattr(tresc_pdf, "CZAS_S", -1)  # w jednym wywołaniu najwyżej jedna porcja
    od, zebrane, razy = 0, "", 0
    while razy < 40:
        razy += 1
        t = re.sub(r"\AUWAGA.*\n", "", pl.czytaj(plik, od))
        dalej = re.search(r"\n?\((?:…znaki|do tego miejsca).*od_znaku=(\d+).*", t, re.S)
        zebrane += t[: dalej.start()] if dalej else t.removesuffix("\n(koniec pliku)")
        if not dalej:
            break
        assert int(dalej[1]) >= od
        od = int(dalej[1])
        zebrane = calosc[:od] if calosc[:od].startswith(zebrane) else zebrane
    assert zebrane == calosc and razy > 2


def test_miejsce_w_wordzie_tabela_i_papier_firmowy(tmp_path, mac):
    from docx import Document

    word(plik := tmp_path / "a.docx", png(60), png(60), png(200, (40, 40)), naglowek=png(140))
    d = Document(plik)
    w = d.add_table(2, 2)
    w.cell(0, 0).text, w.cell(1, 0).text = "Paragon z podróży", "Drugi wiersz"
    w.cell(0, 1).paragraphs[0].add_run().add_picture(png(100))
    d.save(plik)
    tekst = pl.czytaj(plik)
    assert "Akapit 1.\n[obraz 1]\n[tekst z obrazu 1]\nFaktura" in tekst
    assert (
        "[koniec obrazu 1]\nAkapit 2.\n[obraz 1]\nAkapit 3.\nKoniec pisma." in tekst
    )  # ten sam obraz raz, ikona wcale
    assert "Paragon z podróży | [obraz 2]\n[tekst z obrazu 2]\nParagon 77" in tekst  # pod wierszem, nie w nim
    assert "[koniec obrazu 2]\nDrugi wiersz | " in tekst
    assert f"[nagłówek strony] [obraz 3: „{NAPIS}”]" in tekst


def test_papier_firmowy_bez_odczytu_nie_straszy(tmp_path, mac, monkeypatch):
    monkeypatch.setattr(ts, "mozna", lambda: False)
    tekst = pl.czytaj(word(tmp_path / "a.docx", naglowek=png(140)))
    assert "UWAGA" not in tekst and "[nagłówek strony] [obraz 1]" in tekst


def test_wyciete_i_skreslone_zostaje_ukryte(tmp_path, mac):
    """Tego człowiek w dokumencie nie widzi, więc Kamil nie może tego wyjawić."""
    from docx import Document
    from docx.oxml import OxmlElement

    word(plik := tmp_path / "a.docx", png(60, prawa=100), png(140))
    d = Document(plik)
    wyciecie = OxmlElement("a:srcRect")
    wyciecie.set("l", "50000")
    blipy = list(d.element.body.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip"))
    blipy[0].addnext(wyciecie)
    ciag = next(blipy[1].iterancestors("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}r"))
    ciag.addprevious(skreslone := OxmlElement("w:del"))
    skreslone.append(ciag)
    d.save(plik)
    tekst = pl.czytaj(plik)
    assert "Paragon 77" in tekst and "Faktura" not in tekst and NAPIS not in tekst


def test_niepewne_miejsca_i_nieznany_format(tmp_path, mac):
    mac.watpliwe = [("3 013,50", "3 018,50")]
    plik = word(tmp_path / "a.docx", png(60), png(100))
    nowy = tmp_path / "b.docx"
    with zipfile.ZipFile(plik) as z, zipfile.ZipFile(nowy, "w") as n:
        for i in z.infolist():
            n.writestr(i, b"\x01\x00\x00\x00 rysunek EMF" if i.filename.endswith("image2.png") else z.read(i))
    tekst = pl.czytaj(nowy)
    assert "obraz 1: „3 013,50” albo „3 018,50”" in tekst and "Nie wybieraj cyfry po cichu" in tekst
    assert "treści tu nie ma (obraz 2)" in tekst and "Akapit 2.\n[obraz 2]" in tekst


def test_pdf_paski_zaslona_tlo_i_obrot(tmp_path, mac):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    strona(c)
    for i in range(10):  # skan pocięty na paski
        c.drawImage(ImageReader(png(60, (600 + i, 30))), 50, 300 + 20 * i, 400, 20)
    c.showPage()
    strona(c)
    c.drawImage(ImageReader(png(100)), 50, 300, 400, 200)
    c.rect(40, 290, 420, 220, fill=1)  # zamazane
    c.showPage()
    c.setPageRotation(90)
    strona(c)
    c.drawImage(ImageReader(png(140)), 50, 300, 400, 200)
    c.showPage()
    for _ in range(3):  # to samo tło na każdej stronie, a na nim tekst
        c.drawImage(ImageReader(png(60, (800, 1100))), 0, 0, 595, 842)
        strona(c)
        c.showPage()
    c.save()
    tekst = pl.czytaj(tmp_path / "a.pdf")
    assert tekst.count("Faktura FV 12/2026") == 2 and mac.czytane == [60, 140, 60]
    assert "Paragon" not in tekst and "treści tu nie ma" not in tekst
    assert f"[obraz 3 na stronie 3: „{NAPIS}”]" in tekst
    assert tekst.count(f"{ZDANIE}7.") == 6  # tekst strony nie wraca z obrazu


def test_dlugi_pdf_bez_obrazow_dalej_zna_swoja_dlugosc(tmp_path, mac):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    for _ in range(20):
        strona(c, 50)
        c.showPage()
    c.save()
    assert "nieznanej liczby" not in pl.czytaj(tmp_path / "a.pdf") and not mac.czytane


def test_porownanie_i_sam_tekst_bez_obrazow(tmp_path, mac):
    plik = word(tmp_path / "a.docx", png(60))
    assert pl.docx_tekst(plik) == pl.czytaj(plik, skany=False) == "Akapit 1.\nKoniec pisma."
    assert "obraz" not in pl.docx_tekst(plik, do_porownania=True) and porownanie_dokumentow and not mac.czytane


@pytest.mark.parametrize(
    ("roz", "dane", "jest"),
    [
        (".rtf", rb"{\rtf1 Pismo {\pict\pngblip 8950}}", True),
        (".rtf", rb"{\rtf1 Pismo}", False),
        (".doc", b"\xd0\xcf" + b"a" * 99 + b"\xff\xd8\xff\xe0", True),
        (".doc", b"\xd0\xcf" + b"a" * 99, False),
    ],
)
def test_stary_word_mowi_o_obrazach(tmp_path, monkeypatch, roz, dane, jest):
    monkeypatch.setattr(rodzaje_plikow, "stary_dokument", lambda *_: "Pismo")
    (p := tmp_path / f"a{roz}").write_bytes(dane)
    tekst = rodzaje_plikow.tekst(p, roz, None)
    assert tekst.endswith("Pismo") and ("są obrazy, których treści tu nie ma" in tekst) == jest


@pytest.mark.parametrize("roz", ["docx", "xlsx", "pptx", "odt"])
def test_uszkodzony_plik_mowi_co_zrobic(tmp_path, roz):
    (plik := tmp_path / f"umowa.{roz}").write_bytes(b"PK\x03\x04" + b"x" * 200)
    with pytest.raises(BladPamieci, match="uszkodzony. Poproś"):
        pl.czytaj(plik)
