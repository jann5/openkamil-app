"""Kwota nie rozchodzi się na dwie linie: w dokumencie, w PDF z programu i w tekście z pogrubieniem."""

import pytest
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate

from openkamil import dokument, kontrola_plikow, tabele_word
from openkamil.lamanie import nie_rozdzielaj, rozdzielone

T = "\u00a0"


@pytest.mark.parametrize(
    ("jest", "ma_byc"),
    [
        ("razem 14 053,12 zł brutto", f"razem 14{T}053,12{T}zł brutto"),
        ("18 tys. zł i 5 %", f"18{T}tys.{T}zł i{T}5{T}%"),
        ("faktura 12 z 2026 roku", f"faktura 12 z{T}2026 roku"),
        ("12 1234 i 7 złotych", f"12 1234 i{T}7 złotych"),
        ("koniec z ", "koniec z "),
    ],
)
def test_twarde_spacje(jest, ma_byc):
    assert nie_rozdzielaj(jest) == ma_byc and len(ma_byc) == len(jest)


def test_dokument_word_i_pogrubiona_kwota(tmp_path):
    dokument.docx(
        tmp_path / "a.docx", "Pismo", "Do zapłaty **4 975** zł do piątku.\n\n- rabat 1 322 zł\n\nKod: `1 000 zł`"
    )
    d = Document(tmp_path / "a.docx")
    teksty = [a.text for a in d.paragraphs]
    assert f"Do zapłaty 4{T}975{T}zł do piątku." in teksty and f"rabat 1{T}322{T}zł" in teksty
    assert "Kod: 1 000 zł" in teksty  # kod zostaje co do znaku
    assert d.styles["Normal"].font.name == "Calibri"


def test_rozdzielone_tylko_w_zdaniu():
    assert rozdzielone("Koszt najmu w skali miesiąca to 4 975\nzł, czyli mniej") == ["to 4 975 / zł, czyli"]
    assert rozdzielone("Różnica wynosi w skali roku około 1\n322 zł netto") == ["roku około 1 / 322 zł"]
    assert not rozdzielone("Razem 12\n345 sztuk")  # pola tabeli
    assert not rozdzielone("Spotkanie z całym zespołem projektu w dniu 7\ngrudnia 2026")


def _pdf(p, tekst):
    from openkamil.pliki import _czcionki

    styl = getSampleStyleSheet()["Normal"]
    styl.fontName = _czcionki()[0] if isinstance(_czcionki(), tuple) else styl.fontName
    SimpleDocTemplate(str(p), pagesize=A4).build([Paragraph(tekst, styl)])
    return p


def test_uwaga_do_pdf_z_programu(tmp_path):
    zdanie = "Oferta jest wazna do konca roku i obejmuje caly sprzet razem z serwisem. "
    for ile in range(1, 40):  # szukamy długości, przy której łamie się akurat kwota
        tekst = "Ala " * ile + zdanie + "Koszt to 4 975 zl czyli 4 975 PLN miesiecznie netto."
        p = _pdf(tmp_path / "a.pdf", tekst)
        if uwagi := kontrola_plikow.uwagi([p], []):
            break
    assert "a.pdf: linia kończy się w środku kwoty" in uwagi[0] and "pdf_dokument" in uwagi[0]
    assert not kontrola_plikow.uwagi([p], [p])  # tak samo złamane u człowieka: nie nasza sprawa
    assert not kontrola_plikow.uwagi([_pdf(p, nie_rozdzielaj(tekst))], [])


def _tabela(p, zmien=None, opis=True):
    d = Document()
    t = d.add_table(rows=2, cols=2, style="Table Grid")
    t.cell(0, 0).text = "Nazwa"
    if zmien:
        zmien(t)
    if not opis:
        d.core_properties.comments = ""
    d.save(p)
    tabele_word.wprost(p)
    return Document(p).tables[0].cell(0, 0)._tc.tcPr.xml


def test_tabela_od_zera_ma_odstep(tmp_path):
    from docx.shared import Pt

    def swoj(t):
        t.cell(1, 1).paragraphs[0].paragraph_format.space_before = Pt(3)

    assert '<w:top w:w="40"' in (x := _tabela(tmp_path / "a.docx")) and '<w:bottom w:w="40"' in x
    assert 'w:w="40"' not in _tabela(tmp_path / "b.docx", swoj)  # program ustawił odstęp sam
    assert 'w:w="40"' not in _tabela(tmp_path / "c.docx", opis=False)  # plik zaczęty od dokumentu człowieka
