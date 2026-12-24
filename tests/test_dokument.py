"""Pisma z Markdownu: tabele, listy i obrazy w PDF i w Wordzie, bez gubienia treści."""

import re

import pytest
from docx import Document
from docx.oxml.ns import qn
from PIL import Image
from pypdf import PdfReader

from openkamil import dokument
from openkamil.pamiec import BladPamieci

UMOWA = """## § 1. Przedmiot
1. Wykonawca maluje biuro.
2. Zakres:
   - ściany
   - sufity
3. Termin: 15.01.2027.

Tekst między listami.

1. Druga lista od początku.

| Usługa | Ilość | Cena |
|---|---|---|
| Malowanie **ścian** | 120 | 2 400,00 zł |
| Gruntowanie<br>sufitów | 45,5 | 1 200,00 zł |

- [ ] klucze
- [x] zaliczka

| | |
|---|---|
| ______________ | ______________ |
| Zamawiający | Wykonawca |
"""


def _pdf(p):
    return "\n".join(s.extract_text() for s in PdfReader(p).pages).replace("\xa0", " ")


def _numery(d):
    """(numer listy, tekst) dla każdego punktu."""
    return [
        (a._p.pPr.numPr.numId.val, a.text) for a in d.paragraphs if a._p.pPr is not None and a._p.pPr.numPr is not None
    ]


def test_umowa_w_pdf(tmp_path):
    assert dokument.pdf(tmp_path / "u.pdf", "Umowa", UMOWA) == ""
    tekst = _pdf(tmp_path / "u.pdf")
    for x in (
        "Umowa",
        "§ 1. Przedmiot",
        "Malowanie ścian",
        "2 400,00 zł",
        "45,5",
        "☐ klucze",
        "☑ zaliczka",
        "Wykonawca",
    ):
        assert x in tekst, tekst
    assert "|" not in tekst and "**" not in tekst and "<br" not in tekst
    assert len(re.findall(r"^1\.", tekst, re.M)) == 2  # druga lista znów od 1
    assert "______________" in tekst


def test_umowa_w_wordzie(tmp_path):
    dokument.docx(tmp_path / "u.docx", "Umowa", UMOWA)
    d = Document(str(tmp_path / "u.docx"))
    cennik, podpisy = d.tables
    assert [[p.text for p in r.cells] for r in cennik.rows] == [
        ["Usługa", "Ilość", "Cena"],
        ["Malowanie ścian", "120", "2\xa0400,00\xa0zł"],
        ["Gruntowanie\nsufitów", "45,5", "1\xa0200,00\xa0zł"],
    ]
    assert [r.text for r in cennik.cell(1, 0).paragraphs[0].runs if r.bold] == ["ścian"]
    assert cennik.rows[0]._tr.trPr.find(qn("w:tblHeader")) is not None  # nagłówek na każdej stronie
    assert cennik.cell(1, 2).paragraphs[0].alignment == 2 and cennik.cell(1, 0).paragraphs[0].alignment is None
    assert podpisy.cell(1, 1).text == "Wykonawca" and len(podpisy.rows) == 2
    numery = _numery(d)
    glowne = [n for n, t in numery if t.startswith(("Wykonawca", "Zakres", "Termin"))]
    assert len(set(glowne)) == 1
    assert dict((t, n) for n, t in numery)["Druga lista od początku."] != glowne[0]
    assert (d.sections[0].page_width.mm, d.sections[0].page_height.mm) == pytest.approx((210, 297), abs=0.1)


@pytest.mark.parametrize("rodzaj", ["pdf", "docx"])
def test_za_dlugi_wiersz_tabeli_nie_gubi_ceny(tmp_path, rodzaj):
    with pytest.raises(BladPamieci, match="ma 3 pól, a nagłówek 2"):
        getattr(dokument, rodzaj)(tmp_path / "x", "", "| Usługa | Cena |\n|---|---|\n| Okna | mycie | 300 |")
    getattr(dokument, rodzaj)(tmp_path / "x", "", "| Usługa | Cena |\n|---|---|\n| Okna \\| mycie | 300 |")


def test_tabela_bez_linii_pod_naglowkiem_mowi_co_dopisac(tmp_path):
    with pytest.raises(BladPamieci, match="nie ma pod nagłówkiem linii"):
        dokument.pdf(tmp_path / "x.pdf", "", "| Usługa | Cena |\n| Okna | 300 |")


def test_dluga_tabela_powtarza_naglowek_i_ma_numery_stron(tmp_path):
    wiersze = "\n".join(f"| Pozycja {i} | {i},00 zł |" for i in range(1, 121))
    dokument.pdf(tmp_path / "x.pdf", "Cennik", f"| Usługa | Cena |\n|---|---|\n{wiersze}")
    strony = [s.extract_text() for s in PdfReader(tmp_path / "x.pdf").pages]
    assert len(strony) > 1 and all("Usługa" in s for s in strony)
    assert not re.search(r"^1$", strony[0], re.M) and re.search(r"^2$", strony[1], re.M)
    assert "Pozycja 120" in strony[-1]


def test_szeroka_tabela_kladzie_kartke_poziomo(tmp_path):
    n = 14
    tresc = "\n".join(["|" + "Wynagrodzenie|" * n, "|" + "---|" * n, "|" + "1 234,00|" * n])
    dokument.pdf(tmp_path / "x.pdf", "", tresc)
    dokument.docx(tmp_path / "x.docx", "", tresc)
    kartka = PdfReader(tmp_path / "x.pdf").pages[0].mediabox
    s = Document(str(tmp_path / "x.docx")).sections[0]
    assert kartka.width > kartka.height and s.page_width > s.page_height
    dokument.pdf(tmp_path / "y.pdf", "", "| A | B |\n|---|---|\n| " + "długi opis " * 80 + " | 1 |")
    kartka = PdfReader(tmp_path / "y.pdf").pages[0].mediabox
    assert kartka.width < kartka.height


def test_bardzo_wysokie_pole_i_dlugie_slowo_mieszcza_sie(tmp_path):
    tresc = "| A | B |\n|---|---|\n| " + "opis<br>" * 200 + " | " + "x" * 400 + " |"
    dokument.pdf(tmp_path / "x.pdf", "", tresc)
    assert _pdf(tmp_path / "x.pdf").count("opis") == 200


def test_obraz_tylko_z_plikow_zlecenia(tmp_path):
    Image.new("RGB", (3000, 1500), "navy").save(tmp_path / "wykres sprzedaży.png")
    pliki = {"wykres sprzedaży.png": tmp_path / "wykres sprzedaży.png"}
    tresc = "Przed.\n\n![Sprzedaż w grudniu](<wykres sprzedaży.png>)\n\nPo."
    dokument.pdf(tmp_path / "x.pdf", "", tresc, pliki.__getitem__)
    dokument.docx(tmp_path / "x.docx", "", tresc, pliki.__getitem__)
    assert len(PdfReader(tmp_path / "x.pdf").pages[0].images) == 1
    d = Document(str(tmp_path / "x.docx"))
    assert len(d.inline_shapes) == 1 and d.inline_shapes[0].width.mm <= 170.1
    assert "Sprzedaż w grudniu" in _pdf(tmp_path / "x.pdf") and "Sprzedaż w grudniu" in [a.text for a in d.paragraphs]
    with pytest.raises(BladPamieci, match="najpierw pobierz"):
        dokument.pdf(tmp_path / "y.pdf", "", "![x](https://example.com/a.png)", pliki.__getitem__)


def test_zwykly_tekst_zostaje_jak_byl(tmp_path):
    tresc = (
        "Linia 1\nLinia 2\n\n    wcięty akapit\n\n• punkt\n\n5 < 6 & 7 > 2, plik_z_nazwa_x, <b>nie html</b>\n"
        "[1]: przypis\n\nTekst\n---\nDalej [strona](https://example.com/?a=1&b=2) i [zły](javascript:alert(1))"
    )
    dokument.pdf(tmp_path / "x.pdf", "", tresc)
    dokument.docx(tmp_path / "x.docx", "", tresc)
    word = "\n".join("".join(a._p.itertext()) for a in Document(str(tmp_path / "x.docx")).paragraphs)
    for tekst in (_pdf(tmp_path / "x.pdf"), word):
        for x in (
            "Linia 2",
            "wcięty akapit",
            "punkt",
            "5 < 6 & 7 > 2",
            "plik_z_nazwa_x",
            "<b>nie html</b>",
            "[1]: przypis",
        ):
            assert x in tekst, (x, tekst)
    linki = [a["/A"]["/URI"] for a in PdfReader(tmp_path / "x.pdf").pages[0]["/Annots"]]
    assert linki == ["https://example.com/?a=1&b=2"]


def test_pdf_mowi_o_znakach_bez_ksztaltu(tmp_path):
    assert "🚀" in dokument.pdf(tmp_path / "x.pdf", "", "Start 🚀 ✓ ☑ Київ")
    assert dokument.pdf(tmp_path / "x.pdf", "", "Start ✓ ☑ Київ") == ""


def test_tytul_powtorzony_w_tresci_jest_raz(tmp_path):
    dokument.pdf(tmp_path / "x.pdf", "Raport", "# Raport\n\nTreść")
    assert _pdf(tmp_path / "x.pdf").count("Raport") == 1
