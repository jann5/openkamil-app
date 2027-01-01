"""Gotowy Word, Excel i prezentacja jako PDF: łączenie, osobne pliki, druk na szerokość i śledzone zmiany."""

import re
import stat
import sys
import zipfile

import pytest
from docx import Document
from lxml import etree
from openpyxl import Workbook
from openpyxl.worksheet.pagebreak import Break, ColBreak
from pypdf import PdfReader

from openkamil import cudze_pliki, na_pdf, podglad_okna, podglad_plikow, strony_pdf
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401
from tests.test_strony_pdf import _pdf, _teksty

W = na_pdf._W
PRAWDZIWE = podglad_plikow._soffice()
z_libreoffice = pytest.mark.skipif(PRAWDZIWE is None, reason="bez LibreOffice")
na_macu = pytest.mark.skipif(sys.platform != "darwin", reason="tylko macOS")

# Zamiast LibreOffice: każdy plik daje PDF z tekstem „nazwa.końcówka”. „zly” się nie udaje, a „psuje” zatrzymuje resztę.
_UDAJE = """#!{python}
import sys, shutil
from pathlib import Path
from reportlab.pdfgen import canvas
a = sys.argv[1:]
format_, cel, pliki = a[a.index("--convert-to") + 1], Path(a[a.index("--outdir") + 1]), a[a.index("--outdir") + 2:]
with open({dziennik!r}, "a") as d: d.write(format_ + ": " + ", ".join(Path(p).name for p in pliki) + "\\n")
for p in map(Path, pliki):
    if "psuje" in p.name and len(pliki) > 1: sys.exit(1)
    if "zly" in p.name: continue
    if format_ == "xlsx": shutil.copy({arkusz!r}, cel / (p.stem + ".xlsx")); continue
    c = canvas.Canvas(str(cel / (p.stem + ".pdf"))); c.drawString(50, 700, p.name); c.showPage(); c.save()
"""


@pytest.fixture
def biuro(tmp_path, monkeypatch):
    """Udawany LibreOffice; oddaje dziennik uruchomień."""
    folder = tmp_path / "program"
    folder.mkdir()
    dziennik, arkusz, program = folder / "dziennik", folder / "a.xlsx", folder / "soffice"
    _arkusz(arkusz, 3)
    program.write_text(_UDAJE.format(python=sys.executable, dziennik=str(dziennik), arkusz=str(arkusz)))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: str(program))
    monkeypatch.setattr(cudze_pliki, "LINUX", False)  # piaskownica nie widzi programu z folderu testu
    return lambda: dziennik.read_text().splitlines()


def _arkusz(p, kolumn, wierszy=3, **ustaw):
    wb = Workbook()
    s = wb.active
    s.title = "Dane"
    for w in range(1, wierszy + 1):
        s.append([f"k{k}" if w == 1 else w * k for k in range(1, kolumn + 1)])
    for k, v in ustaw.items():
        setattr(s.page_setup, k, v)
    wb.save(p)
    return p


def _word(p, *akapity):
    d = Document()
    for a in akapity:
        d.add_paragraph(a)
    d.save(p)
    return p


def _karta(p, nr=1):
    with zipfile.ZipFile(p) as z:
        return etree.fromstring(z.read(f"xl/worksheets/sheet{nr}.xml"))


def _druk(p):
    k = _karta(p)
    u = k.find(f"{{{na_pdf._S}}}pageSetup")
    d = k.find(f"{{{na_pdf._S}}}sheetPr/{{{na_pdf._S}}}pageSetUpPr")
    return (None if d is None else d.get("fitToPage")), ({} if u is None else dict(u.attrib))


# --- narzędzie ---------------------------------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="udawany program jest skryptem uniksowym")
def test_word_excel_i_pdf_w_jednym_pliku(mcp, wejscie, biuro):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    _word(wejscie / "Umowa.docx", "treść")
    _arkusz(wejscie / "Cennik.xlsx", 3)
    _pdf(wejscie / "Skan.pdf", "skan")
    przed = (wejscie / "Cennik.xlsx").read_bytes()
    tekst, blad = narzedzie("pdf_strony", pliki=["Umowa.docx", "Skan.pdf", "Cennik.xlsx"], nazwa="Komplet")
    assert not blad, tekst
    [plik] = praca.pliki
    assert plik.name == "Komplet.pdf" and _teksty(plik) == ["Umowa.docx", "skan", "Cennik.xlsx"]
    assert "Kolejność: Umowa.docx (1 str.), Skan.pdf (1 str.), Cennik.xlsx" in tekst
    assert biuro() == ["pdf: Umowa.docx, Cennik.xlsx"]  # jedno uruchomienie na wszystkie
    assert (wejscie / "Cennik.xlsx").read_bytes() == przed
    assert not list(praca.katalog_wynikow().glob(".na-pdf-*"))


@pytest.mark.skipif(sys.platform == "win32", reason="udawany program jest skryptem uniksowym")
def test_kazdy_osobno_pod_swoja_nazwa(mcp, wejscie, biuro):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    for n in ("Nowak", "Kowal", "Lis"):
        _word(wejscie / f"{n}.docx", n)
    _arkusz(wejscie / "Lis.xlsx", 3)
    tekst, blad = narzedzie("pdf_strony", pliki=["*.docx", "Lis.xlsx"], osobno=True)
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == ["Kowal.pdf", "Lis.pdf", "Nowak.pdf", "Lis (2).pdf"]
    assert _teksty(praca.pliki[1]) == ["Lis.docx"] and _teksty(praca.pliki[3]) == ["Lis.xlsx"]
    tekst, blad = narzedzie("pdf_strony", pliki=["*.docx"], osobno=True, podziel_co=1)
    assert blad and "podziel_co" in tekst


@pytest.mark.skipif(sys.platform == "win32", reason="udawany program jest skryptem uniksowym")
def test_jeden_zly_plik_nie_zatrzymuje_reszty_ale_nie_ginie_po_cichu(tmp_path, biuro):
    dobre = [_word(tmp_path / f"{n}.docx", n) for n in ("a", "psuje", "b")]
    w = na_pdf.zamien(dobre, _tmp(tmp_path, "1"))
    assert [_teksty(w.pliki[p]) for p in dobre] == [["a.docx"], ["psuje.docx"], ["b.docx"]]
    with pytest.raises(BladPamieci, match="zly.docx.*uszkodzony.*Zapisz jako, PDF"):
        na_pdf.zamien([*dobre, _word(tmp_path / "zly.docx", "x")], _tmp(tmp_path, "2"))


@pytest.mark.skipif(sys.platform == "win32", reason="udawany program jest skryptem uniksowym")
def test_stary_excel_tez_na_szerokosc(tmp_path, biuro):
    (tmp_path / "stary.xls").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "Workbook".encode("utf-16-le"))
    na_pdf.zamien([tmp_path / "stary.xls"], _tmp(tmp_path, "1"))
    assert biuro() == ["xlsx: stary.xls", "pdf: stary.xlsx"]


def _tmp(folder, nazwa):
    (folder / nazwa).mkdir()
    return folder / nazwa


def test_bez_programu_mowi_co_dalej(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    monkeypatch.setattr(na_pdf.sys, "platform", "linux")
    with pytest.raises(BladPamieci, match="Umowa.docx.*Zapisz jako, PDF.*LibreOffice"):
        na_pdf.zamien([_word(tmp_path / "Umowa.docx", "x")], tmp_path)


def test_obcy_i_zaszyfrowany_plik(tmp_path):
    (tmp_path / "a.zip").write_bytes(b"nic")
    (tmp_path / "b.docx").write_bytes(
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le") + b"\0" * 600
    )
    with pytest.raises(BladPamieci, match="a.zip.*pdf_dokument"):
        strony_pdf.zrob([(tmp_path / "a.zip", "", 0)], tmp_path, "x")
    with pytest.raises(BladPamieci, match="b.docx.*hasł"):
        strony_pdf.zrob([(tmp_path / "b.docx", "", 0)], tmp_path, "x")


# --- druk na szerokość strony ------------------------------------------------------------------------------------------


def test_szeroki_arkusz_na_szerokosc_i_poziomo(tmp_path):
    p, uwagi = _arkusz(tmp_path / "a.xlsx", 14), []
    dane = etree.tostring(_karta(p).find(f"{{{na_pdf._S}}}sheetData"))
    na_pdf.na_szerokosc(p, "a.xlsx", uwagi)
    fit, u = _druk(p)
    assert fit == "1" and (u["fitToWidth"], u["fitToHeight"], u["orientation"]) == ("1", "0", "landscape")
    assert etree.tostring(_karta(p).find(f"{{{na_pdf._S}}}sheetData")) == dane and not uwagi


def test_waski_zostaje_w_pionie_a_bardzo_szeroki_ma_uwage(tmp_path):
    uwagi = []
    na_pdf.na_szerokosc(p := _arkusz(tmp_path / "a.xlsx", 4), "a.xlsx", uwagi)
    assert "orientation" not in _druk(p)[1] and not uwagi
    na_pdf.na_szerokosc(_arkusz(tmp_path / "b.xlsx", 60), "b.xlsx", uwagi)
    assert re.search(r"„b.xlsx”: karty „Dane” \(\d\d%\).*drobny", uwagi[0])


@pytest.mark.parametrize("co", ["skala", "podzial", "pion"])
def test_wlasne_ustawienia_druku_zostaja(tmp_path, co):
    p = tmp_path / "a.xlsx"
    _arkusz(p, 14, **({"scale": 60} if co == "skala" else {"orientation": "portrait"} if co == "pion" else {}))
    if co == "podzial":
        from openpyxl import load_workbook

        wb = load_workbook(p)
        wb.active.col_breaks = ColBreak(brk=[Break(id=5)])
        wb.save(p)
    przed = _druk(p)
    na_pdf.na_szerokosc(p, "a.xlsx", [])
    fit, u = _druk(p)
    if co == "pion":
        assert fit == "1" and u["orientation"] == "portrait"
    else:
        assert (fit, u) == przed


def test_arkusz_z_przedrostkiem_i_ustawieniem_we_wlasciwym_miejscu():
    s = na_pdf._S
    karta = (
        f'<x:worksheet xmlns:x="{s}"><x:cols><x:col min="1" max="1" width="200"/></x:cols><x:sheetData><x:row r="1">'
        '<x:c r="A1"><x:v>1</x:v></x:c><x:c r="ZZ1" s="1"/></x:row></x:sheetData><x:mergeCells><x:mergeCell ref="A1:B1"/>'
        '</x:mergeCells><x:headerFooter/><x:tableParts count="0"/></x:worksheet>'
    ).encode()
    nowa, skala = na_pdf._ustaw_druk(karta)
    k = etree.fromstring(nowa)
    assert [etree.QName(x).localname for x in k] == [
        "sheetPr", "cols", "sheetData", "mergeCells", "pageSetup", "headerFooter", "tableParts",
    ]  # fmt: skip
    assert 0.6 < skala < 0.75  # sama kolumna A; pusta komórka ZZ1 z wyglądem się nie drukuje


def test_zamrozony_naglowek_na_kazdej_kartce(tmp_path):
    from openpyxl import load_workbook

    p = tmp_path / "a.xlsx"
    wb = load_workbook(_arkusz(p, 3))
    wb.active.title = "Janek's"
    wb.active.freeze_panes = "B3"
    wb.create_sheet("Bez")
    wlasne = wb.create_sheet("Własne")
    wlasne.freeze_panes, wlasne.print_title_rows = "A2", "1:4"
    wb.save(p)
    na_pdf.na_szerokosc(p, "a.xlsx", [])
    wb = load_workbook(p)
    assert [s.print_title_rows for s in wb] == ["$1:$2", None, "$1:$4"]


# --- śledzone zmiany ---------------------------------------------------------------------------------------------------

_ZMIANY = f"""<w:document xmlns:w="{W}"><w:body>
<w:p><w:pPr><w:pPrChange w:id="1"><w:pPr/></w:pPrChange></w:pPr><w:r><w:t>Czynsz </w:t></w:r>
<w:del w:id="2"><w:r><w:delText>2000</w:delText></w:r></w:del><w:ins w:id="3"><w:r><w:t>2500</w:t></w:r></w:ins></w:p>
<w:p><w:pPr><w:rPr><w:del w:id="4"/></w:rPr></w:pPr><w:del w:id="5"><w:r><w:delText>Znika</w:delText></w:r></w:del></w:p>
<w:p><w:pPr><w:rPr><w:del w:id="6"/></w:rPr></w:pPr><w:r><w:t>Skle</w:t></w:r></w:p>
<w:p><w:pPr><w:rPr><w:ins w:id="7"/></w:rPr></w:pPr><w:r><w:t>jony</w:t></w:r></w:p>
<w:tbl><w:tr><w:trPr><w:del w:id="8"/></w:trPr><w:tc><w:p><w:r><w:t>stary</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:trPr><w:ins w:id="9"/></w:trPr><w:tc><w:p><w:pPr><w:rPr><w:del w:id="10"/></w:rPr></w:pPr></w:p></w:tc></w:tr></w:tbl>
<w:p><w:moveFrom w:id="11"><w:r><w:t>tam</w:t></w:r></w:moveFrom><w:moveTo w:id="12"><w:r><w:t>tu</w:t></w:r></w:moveTo></w:p>
<w:sectPr/></w:body></w:document>"""


def test_przyjete_zmiany_daja_czysty_tekst():
    k = etree.fromstring(_ZMIANY)
    na_pdf.przyjmij_zmiany(k)
    q = na_pdf._q
    assert ["".join(t.text for t in p.iter(q("t"))) for p in k[0].findall(q("p"))] == ["Czynsz 2500", "Sklejony", "tu"]
    assert len(list(k.iter(q("tr")))) == 1 and len(list(k.iter(q("tc")))[0].findall(q("p"))) == 1
    nazwy = {etree.QName(x).localname for x in k.iter()}
    assert not nazwy & {"ins", "del", "moveFrom", "moveTo", "delText", "pPrChange"}


@pytest.mark.skipif(sys.platform == "win32", reason="udawany program jest skryptem uniksowym")
def test_sledzone_zmiany_sa_nazwane(tmp_path, biuro):
    p = _word(tmp_path / "Aneks.docx", "x")
    with zipfile.ZipFile(p) as z:
        reszta = {n: z.read(n) for n in z.namelist() if n != "word/document.xml"}
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", _ZMIANY)
        for n, d in reszta.items():
            z.writestr(n, d)
    przed = p.read_bytes()
    w = na_pdf.zamien([p], _tmp(tmp_path, "1"))
    assert "skreślenia" in w.uwagi[0] and "przyjmij_zmiany" in w.uwagi[0]
    w = na_pdf.zamien([p], _tmp(tmp_path, "2"), przyjmij_zmiany=True)
    assert "przyjęte" in w.uwagi[0] and p.read_bytes() == przed


def test_inna_liczba_stron_niz_w_wordzie(tmp_path):
    p = tmp_path / "a.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("docProps/app.xml", "<Properties><Application>Microsoft Office Word</Application><Pages>3</Pages>")
    pdf, uwagi = _pdf(tmp_path / "a.pdf", "1", "2", "3", "4"), []
    na_pdf._policz_strony(p, pdf, "a.docx", uwagi)
    assert "3 str., a PDF ma 4" in uwagi[0]
    na_pdf._policz_strony(p, _pdf(tmp_path / "b.pdf", "1", "2", "3"), "a.docx", uwagi)
    assert len(uwagi) == 1


# --- prawdziwe programy ------------------------------------------------------------------------------------------------


def _komplet(folder):
    from pptx import Presentation

    word = _word(folder / "Umowa żółta.docx", "Zażółć gęślą jaźń", "§ 2. Czynsz")
    arkusz = _arkusz(folder / "Szeroki.xlsx", 14, 20)
    prez = Presentation()
    for i in range(7):
        prez.slides.add_slide(prez.slide_layouts[5]).shapes.title.text = f"Slajd {i + 1}"
    prez.save(folder / "Oferta.pptx")
    return word, arkusz, folder / "Oferta.pptx"


@z_libreoffice
def test_prawdziwy_libreoffice(tmp_path):
    word, arkusz, prez = _komplet(tmp_path)
    w = strony_pdf.zrob([(p, "", 0) for p in (word, arkusz, prez)], tmp_path, "x", osobno=True)
    assert [(c.plik.name, c.stron) for c in w.pliki] == [("Umowa żółta.pdf", 1), ("Szeroki.pdf", 1), ("Oferta.pdf", 7)]
    assert "Zażółć gęślą jaźń" in _teksty(w.pliki[0].plik)[0]
    [strona] = PdfReader(w.pliki[1].plik).pages
    assert "k14" in strona.extract_text() and strona.mediabox.width > strona.mediabox.height
    assert not w.uwagi


@z_libreoffice
def test_dluga_tabela_ma_naglowek_na_kazdej_stronie(tmp_path):
    from openpyxl import load_workbook

    wb = load_workbook(_arkusz(tmp_path / "a.xlsx", 14, 120))
    wb.active.freeze_panes = "A2"
    wb.save(tmp_path / "a.xlsx")
    w = strony_pdf.zrob([(tmp_path / "a.xlsx", "", 0)], tmp_path, "x")
    strony = _teksty(w.pliki[0].plik)
    assert len(strony) > 1 and all("k1 " in t.replace("\n", " ") and "k14" in t for t in strony)


@na_macu
@pytest.mark.naprawde_na_macu
def test_mac_bez_libreoffice(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    word, arkusz, prez = _komplet(tmp_path)
    w = strony_pdf.zrob([(p, "", 0) for p in (word, arkusz, prez)], tmp_path, "x", osobno=True)
    assert [(c.plik.name, c.stron) for c in w.pliki] == [("Umowa żółta.pdf", 1), ("Szeroki.pdf", 1), ("Oferta.pdf", 7)]
    assert "§ 2. Czynsz" in _teksty(w.pliki[0].plik)[0] and "k14" in _teksty(w.pliki[1].plik)[0]
    [uwaga] = w.uwagi
    assert (
        "treść „Umowa żółta.docx”, „Szeroki.xlsx” jest cała" in uwaga and "slajdy z „Oferta.pptx” są obrazami" in uwaga
    )


@na_macu
@pytest.mark.naprawde_na_macu
def test_mac_nie_oddaje_urwanego_arkusza(tmp_path, monkeypatch):
    """Szybki podgląd macOS kończy kartę na wierszu 4096 i nic o tym nie mówi."""
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    dlugi = _arkusz(tmp_path / "Rok.xlsx", 2, podglad_okna.MAX_WIERSZY + 50)
    with pytest.raises(BladPamieci, match="„Rok.xlsx”: karta „.*” ma ponad 4096 wierszy.*Zrób kopię.*Zapisz jako, PDF"):
        na_pdf.zamien([dlugi], _tmp(tmp_path, "1"))
    w = na_pdf.zamien([dlugi], _tmp(tmp_path, "2"), do_wgladu=True)
    assert len(w.urwane) == 1 and w.pliki[dlugi].is_file()


def test_urwany_druk_z_maca_to_jasny_blad(tmp_path, monkeypatch):
    """Na zajętym Macu druk bywa urwany w połowie pliku: zamiast niezrozumiałego błędu czytnika ma być nasze zdanie."""
    calosc = _pdf(tmp_path / "wzor.pdf", "Strona 1", "Strona 2").read_bytes()

    def urwany_druk(argv, **_):
        strony = argv[argv.index(na_pdf._JXA) + 1 :]
        for cel in strony[1::4]:
            (tmp_path / cel).write_bytes(calosc[: len(calosc) // 2])

    monkeypatch.setattr(podglad_okna, "karty_html", lambda *_: [podglad_okna.Karta("Dane", "<tr><td>1</td></tr>")])
    monkeypatch.setattr(na_pdf.subprocess, "run", urwany_druk)
    with pytest.raises(BladPamieci, match="„Rok.xlsx”: macOS nie zapisał go jako PDF. Spróbuj jeszcze raz"):
        na_pdf._przez_system(tmp_path / "kopia.xlsx", tmp_path / "Rok.xlsx")
