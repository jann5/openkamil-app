"""PDF i podgląd z Worda, Excela i prezentacji na udawanym Windowsie: kolejność Office, LibreOffice, prostszy sposób,
i sam prostszy sposób."""

import io
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from docx import Document
from openpyxl.styles import Font
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
from pypdf import PdfReader

from openkamil import na_pdf, na_pdf_prosty, na_pdf_windows, pdf_pliku, pliki_zlecen, podglad_plikow, procesy
from openkamil.pamiec import BladPamieci


@pytest.fixture(autouse=True)
def windows(monkeypatch):
    """Windows bez Office i bez LibreOffice; test dokłada, co potrzebuje."""
    # Tylko te dwa moduły myślą, że to Windows: biblioteki (pdfium) wybierają swoje pliki po prawdziwym systemie.
    for modul in (na_pdf, podglad_plikow):
        monkeypatch.setattr(modul, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    monkeypatch.setattr(na_pdf_windows, "_zarejestrowany", lambda _p: False)


def obrazek(kolor="red", rozmiar=(400, 200)) -> io.BytesIO:
    b = io.BytesIO()
    Image.new("RGB", rozmiar, kolor).save(b, "PNG")
    b.seek(0)
    return b


def word(cel: Path) -> Path:
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Firma Żółw sp. z o.o."
    d.add_heading("Umowa najmu", 0)
    d.add_paragraph("Przedmiot najmu", style="List Number")
    d.add_paragraph("Czynsz płatny z góry", style="List Number")
    t = d.add_table(rows=2, cols=2)
    for r, para in enumerate((("Pozycja", "Kwota"), ("Kaucja", "3 000 zł"))):
        for k, x in enumerate(para):
            t.cell(r, k).text = x
    d.add_picture(obrazek(), width=Inches(2))
    d.save(cel)
    return cel


def excel(cel: Path) -> Path:
    z = openpyxl.Workbook()
    k = z.active
    k.title = "Sprzedaż"
    k.append(["Miesiąc", "Netto", "Marża"])
    k["A1"].font = Font(bold=True)
    k.append(["Styczeń", 12345.5, 0.25])
    k["B2"].number_format = '#,##0.00 "zł"'
    k["C2"].number_format = "0%"
    k.append(["Razem", "=SUM(B2:B2)", None])
    z.create_sheet("Koszty").append(["Prąd", 1200])
    z.create_sheet("Tajne").append(["niewidoczne"])
    z["Tajne"].sheet_state = "hidden"
    z.save(cel)
    return cel


def prezentacja(cel: Path) -> Path:
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Wyniki kwartału"
    s.placeholders[1].text = "Więcej zamówień\nMniej zwrotów"
    s2 = p.slides.add_slide(p.slide_layouts[6])
    s2.shapes.add_picture(obrazek("blue"), 0, 0, Inches(2))
    t = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(5), Inches(1)).table
    t.cell(0, 0).text, t.cell(1, 1).text = "Kanał", "Sklep"
    dane = CategoryChartData()
    dane.categories = ["I", "II"]
    dane.add_series("Zamówienia", (10, 14))
    s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(4), Inches(5), Inches(3), dane)
    p.save(cel)
    return cel


def odf(cel: Path, rodzaj: str, cialo: str) -> Path:
    xml = (
        '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
        f"<office:body><office:{rodzaj}>{cialo}</office:{rodzaj}></office:body></office:document-content>"
    )
    mime = "spreadsheet" if rodzaj == "spreadsheet" else "text"
    with zipfile.ZipFile(cel, "w") as z:
        z.writestr("mimetype", f"application/vnd.oasis.opendocument.{mime}")
        z.writestr("content.xml", xml)
    return cel


def tekst(pdf: Path) -> str:
    return " ".join(" ".join(s.extract_text() for s in PdfReader(str(pdf)).pages).split())


def zrob(tmp_path: Path, *pliki: Path, **inne) -> na_pdf.Wynik:
    (cel := tmp_path / "t").mkdir()
    return na_pdf.zamien(list(pliki), cel, **inne)


def test_word_bez_programow_ma_cala_tresc_i_uwage(tmp_path):
    p = word(tmp_path / "Umowa.docx")
    w = zrob(tmp_path, p)
    t = tekst(w.pliki[p])
    for x in ("Firma Żółw", "Umowa najmu", "1. Przedmiot", "2. Czynsz płatny", "Kaucja", "3 000 zł"):
        assert x.split(". ")[-1] in t, (x, t)
    assert any(s.images for s in PdfReader(str(w.pliki[p])).pages)
    assert w.prosty and "Umowa.docx" in w.uwagi[0] and "prostszym sposobem" in w.uwagi[0]
    assert w.pliki[p].name == "Umowa.pdf"


def test_excel_liczby_wzory_karty_i_ukryta_karta(tmp_path):
    p = excel(tmp_path / "raport.xlsx")
    w = zrob(tmp_path, p)
    t = tekst(w.pliki[p])
    assert "Styczeń" in t and "12 345,50 zł" in t.replace("\xa0", " ") and "25%" in t, t
    assert "=SUM(B2:B2)" in t.replace(" ", "") and "niewidoczne" not in t
    assert [z.title for z in PdfReader(str(w.pliki[p])).outline] == ["Sprzedaż", "Koszty"]
    assert "sam wzór" in w.uwagi[-1]


def test_szeroka_karta_idzie_porcjami_a_za_dluga_nie_udaje_calej(tmp_path):
    z = openpyxl.Workbook()
    z.active.append([f"Kolumna numer {i}" for i in range(60)])
    z.save(szeroki := tmp_path / "szeroki.xlsx")
    w = zrob(tmp_path, szeroki)
    t = tekst(w.pliki[szeroki])
    assert "numer 0" in t and "numer 59" in t

    z = openpyxl.Workbook()
    for i in range(na_pdf_prosty.MAX_WIERSZY + 5):
        z.active.append([i])
    z.save(dlugi := tmp_path / "dlugi.xlsx")
    (tmp_path / "t1").mkdir()
    with pytest.raises(BladPamieci, match="nie byłby cały"):
        na_pdf.zamien([dlugi], tmp_path / "t1")
    (tmp_path / "t2").mkdir()
    assert na_pdf.zamien([dlugi], tmp_path / "t2", do_wgladu=True).urwane == ["„Sheet”"]


def test_prezentacja_ma_slajd_na_strone(tmp_path):
    p = prezentacja(tmp_path / "kwartał.pptx")
    w = zrob(tmp_path, p)
    strony = PdfReader(str(w.pliki[p])).pages
    t = tekst(w.pliki[p])
    assert len(strony) == 2 and len(strony[1].images) >= 2  # obraz i wykres
    for x in ("Wyniki kwartału", "Mniej zwrotów", "Kanał", "Sklep"):
        assert x in t, (x, t)
    assert "bez:" not in w.uwagi[0], w.uwagi


def test_opendocument_i_tabela_html_jako_xls(tmp_path):
    akapity = "<text:h>Protokół</text:h><text:list><text:list-item><text:p>punkt</text:p></text:list-item></text:list>"
    odt = odf(tmp_path / "a.odt", "text", akapity)
    komorka = "<table:table-cell><text:p>{}</text:p></table:table-cell>"
    wiersz = f"<table:table-row>{komorka.format('Śruba')}{komorka.format('12')}</table:table-row>"
    pusty = '<table:table-row table:number-rows-repeated="1048000"><table:table-cell/></table:table-row>'
    ods = odf(tmp_path / "b.ods", "spreadsheet", f'<table:table table:name="Stan">{wiersz}{pusty}</table:table>')
    bank = tmp_path / "wyciag.xls"
    bank.write_text("<html><body><table><tr><td>Przelew</td><td>-50,00</td></tr></table></body></html>", "utf-8")
    w = zrob(tmp_path, odt, ods, bank)
    assert "Protokół" in tekst(w.pliki[odt]) and "• punkt" in tekst(w.pliki[odt])
    assert "Śruba 12" in tekst(w.pliki[ods]) and len(PdfReader(str(w.pliki[ods])).pages) == 1
    assert "Przelew -50,00" in tekst(w.pliki[bank])


def test_stary_doc_bez_programu_mowi_co_dalej(tmp_path):
    (p := tmp_path / "stare.doc").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    with pytest.raises(BladPamieci, match="stare.doc.*Zapisz jako, PDF.*LibreOffice"):
        zrob(tmp_path, p)
    assert not podglad_plikow.umie(p)
    with pytest.raises(podglad_plikow.BrakPodgladu, match="Office albo LibreOffice"):
        podglad_plikow.podglad(p)


def test_uszkodzony_plik_to_uszkodzony_plik(tmp_path):
    (p := tmp_path / "zly.docx").write_bytes(b"PK\x03\x04 to nie jest dokument")
    with pytest.raises(BladPamieci, match="zly.docx.*uszkodzony"):
        zrob(tmp_path, p)


def test_podglad_dziala_bez_zadnego_programu(tmp_path):
    p = word(tmp_path / "Umowa.docx")
    assert podglad_plikow.umie(p)
    g = podglad_plikow.podglad(p)
    assert g.inny_podzial and g.wszystkich >= 1 and g.dane[:2] == b"\xff\xd8"


def test_office_ma_pierwszenstwo_a_czego_nie_otworzy_idzie_dalej(tmp_path, monkeypatch):
    monkeypatch.setattr(na_pdf_windows, "_zarejestrowany", lambda p: p in ("Word.Application", "Excel.Application"))
    wolane = []

    def office(zadania):
        wolane.extend((n, z.name) for n, z, _ in zadania)
        gotowe = set()
        for nazwa, _, cel in zadania:
            if nazwa == "Word":  # Excel „nie dał rady”
                Image.new("RGB", (100, 100), "white").save(cel, "PDF")
                gotowe.add(cel)
        return gotowe

    monkeypatch.setattr(na_pdf_windows, "zamien", office)
    a, b, c = word(tmp_path / "a.docx"), excel(tmp_path / "b.xlsx"), prezentacja(tmp_path / "c.pptx")
    w = zrob(tmp_path, a, b, c)
    assert wolane == [("Word", "a.docx"), ("Excel", "b.xlsx")]
    assert set(w.pliki) == {a, b, c} and w.pliki[a].name == "a.pdf"
    assert "a.docx" not in w.uwagi[-1] and "b.xlsx" in w.uwagi[-1] and "c.pptx" in w.uwagi[-1]
    assert podglad_plikow.wierny(".docx") and not podglad_plikow.wierny(".pptx")
    assert podglad_plikow.umie(tmp_path / "x.doc")


def test_libreoffice_po_office(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: "soffice")

    def biuro(_program, pliki, tmp, _format):
        wynik = {}
        for p in pliki:
            Image.new("RGB", (100, 100), "white").save(cel := tmp / f"{p.stem}.pdf", "PDF")
            wynik[p] = cel
        return wynik

    monkeypatch.setattr(na_pdf, "_libreoffice", biuro)
    monkeypatch.setattr(na_pdf_prosty, "zrob", lambda *_a: pytest.fail("LibreOffice dał radę"))
    p = word(tmp_path / "a.docx")
    w = zrob(tmp_path, p)
    assert w.pliki[p].name == "a.pdf" and not w.prosty


def test_office_gotowe_tylko_to_co_skonczone(tmp_path, monkeypatch):
    skrypty = []

    def wykonaj(argv, _czas):
        import json

        skrypty.append(Path(argv[-2]).read_text("utf-8-sig"))
        zlecenie = json.loads(Path(argv[-1]).read_text("utf-8"))
        cel = Path(zlecenie["pliki"][0]["na"])
        cel.write_bytes(b"%PDF")
        Path(f"{cel}.ok").write_text("ok")
        Path(zlecenie["pliki"][1]["na"]).write_bytes(b"%PD")  # urwany: bez znacznika
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(procesy, "wykonaj", wykonaj)
    pary = [("Word", tmp_path / f"{i}.docx", tmp_path / f"{i}.pdf") for i in (1, 2)]
    assert na_pdf_windows.zamien(pary) == {tmp_path / "1.pdf"}
    assert "AutomationSecurity = 3" in skrypty[0] and "ReleaseComObject" in skrypty[0]


def test_office_po_czasie_zamyka_tylko_swoj_program(tmp_path, monkeypatch):
    zamkniete = []

    def wykonaj(argv, czas):
        import json

        Path(json.loads(Path(argv[-1]).read_text("utf-8"))["pid"]).write_text("4321\r\n")
        raise subprocess.TimeoutExpired(argv, czas)

    monkeypatch.setattr(procesy, "wykonaj", wykonaj)
    monkeypatch.setattr(procesy, "zakoncz", zamkniete.append)
    assert na_pdf_windows.zamien([("Word", tmp_path / "a.docx", tmp_path / "a.pdf")]) == set()
    assert zamkniete == [4321]


# --- szerokie tabele, prawdziwy powód błędu, nic nie znika po cichu ---------------------------------------------------


@pytest.mark.parametrize("roz", [".csv", ".xlsx"])
def test_bardzo_szeroka_tabela_idzie_na_kolejne_strony(tmp_path, roz):
    naglowki = [f"kol{i}" for i in range(200)]
    p = tmp_path / f"szeroka{roz}"
    if roz == ".csv":
        p.write_text(",".join(naglowki) + "\n" + ",".join("1" for _ in naglowki), "utf-8")
    else:
        z = openpyxl.Workbook()
        z.active.append(naglowki)
        z.save(p)
    slowa = tekst(zrob(tmp_path, p).pliki[p]).split()
    assert "kol0" in slowa and "kol199" in slowa  # całe słowa, nie po literze w wierszu


def test_szeroka_tabela_w_wordzie_nie_sciska_kolumn_do_zera(tmp_path):
    d = Document()
    t = d.add_table(rows=1, cols=140)
    for i, c in enumerate(t.rows[0].cells):
        c.text = f"k{i}"
    d.save(p := tmp_path / "plan.docx")
    slowa = tekst(zrob(tmp_path, p).pliki[p]).split()
    assert "k0" in slowa and "k139" in slowa


def test_dlugi_wiersz_ze_srednikami_to_dalej_kolumny(tmp_path):
    (p := tmp_path / "eksport.csv").write_text(
        "\n".join(";".join(f"pole numer {i}" for i in range(400)) for _ in range(3)), "utf-8"
    )
    t = tekst(zrob(tmp_path, p).pliki[p])
    assert ";" not in t and "399" in t


def test_powod_bledu_jest_prawdziwy(tmp_path, monkeypatch):
    haslo = tmp_path / "tajne.docx"
    haslo.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600 + "EncryptedPackage".encode("utf-16-le"))
    with pytest.raises(BladPamieci, match="tajne.docx” ma hasło") as e:
        zrob(tmp_path, haslo)
    assert e.value.dla_czlowieka == na_pdf.HASLO
    with pytest.raises(pliki_zlecen.BladPliku, match="ma hasło"):
        pdf_pliku.zrob(haslo)
    with pytest.raises(podglad_plikow.BrakPodgladu, match="ma hasło"):
        podglad_plikow.podglad(haslo)

    (csv := tmp_path / "dobry.csv").write_text("a,b\n1,2\n", "utf-8")
    (tmp_path / "u").mkdir()
    from reportlab.platypus import BaseDocTemplate

    def nie_miesci(*_a, **_k):
        raise ValueError("flowable given negative availWidth")

    monkeypatch.setattr(BaseDocTemplate, "build", nie_miesci)
    with pytest.raises(BladPamieci, match="otwiera, ale .* rozłożyć go na strony") as e:
        na_pdf.zamien([csv], tmp_path / "u")
    assert "hasło" not in str(e.value) and "uszkodz" not in str(e.value)

    def cos_innego(*_a):
        raise ValueError("coś")

    monkeypatch.setattr(na_pdf_prosty, "_csv", cos_innego)
    (tmp_path / "v").mkdir()
    with pytest.raises(BladPamieci, match="błąd ValueError.*nie musi znaczyć") as e:
        na_pdf.zamien([csv], tmp_path / "v")
    assert "hasło" not in str(e.value)


def test_zamrozony_naglowek_wyzszy_niz_strona_nie_blokuje_pdf(tmp_path):
    z = openpyxl.Workbook()
    for i in range(12):
        z.active.append(["bardzo długi opis " * 400, f"poz{i}"])
    z.active.freeze_panes = "A8"
    z.save(p := tmp_path / "opisy.xlsx")
    assert "poz11" in tekst(zrob(tmp_path, p).pliki[p]).replace(" ", "")


def test_dlugi_tekst_nie_konczy_sie_po_cichu(tmp_path):
    (p := tmp_path / "log.txt").write_text("wiersz\n" * 20_050 + "KONIEC", "utf-8")
    assert "KONIEC" in PdfReader(str(zrob(tmp_path, p).pliki[p])).pages[-1].extract_text()


def test_szerszy_niz_200_kolumn_wchodzi_caly_a_ponad_limit_mowi_ile(tmp_path):
    z = openpyxl.Workbook()
    z.active.append([f"d{i}" for i in range(366)])  # rok, dzień w kolumnie
    z.save(rok := tmp_path / "rok.xlsx")
    w = zrob(tmp_path, rok)
    assert "d365" in tekst(w.pliki[rok]).split() and not w.urwane

    z = openpyxl.Workbook()
    z.active.title = "ogromny"
    z.active.append([f"d{i}" for i in range(1200)])
    z.save(p := tmp_path / "ogromny.xlsx")
    (tmp_path / "a").mkdir()
    with pytest.raises(BladPamieci, match="weszło 1000 z 1200 kolumn"):
        na_pdf.zamien([p], tmp_path / "a")
    (tmp_path / "b").mkdir()
    w = na_pdf.zamien([p], tmp_path / "b", do_wgladu=True)
    assert w.ciecia == ["„ogromny”: weszło 1000 z 1200 kolumn"]
    assert "weszło 1000 z 1200 kolumn" in podglad_plikow.opis(p, podglad_plikow.podglad(p))


def test_samo_formatowanie_do_konca_arkusza_nie_jest_za_dlugim_arkuszem(tmp_path):
    z = openpyxl.Workbook()
    z.active.append(["razem", 5])
    z.active.cell(row=50_000, column=3000).font = Font(bold=True)
    z.save(p := tmp_path / "format.xlsx")
    w = zrob(tmp_path, p)
    assert "razem 5" in tekst(w.pliki[p]) and not w.urwane


def test_opendocument_ponad_limit_mowi_ile_a_lista_w_komorce_zostaje(tmp_path):
    w_komorce = "<table:table-cell><text:list><text:list-item><text:p>z listy</text:p></text:list-item></text:list></table:table-cell>"
    tabela = f'<table:table table:name="T"><table:table-row>{w_komorce}</table:table-row></table:table>'
    odt = odf(tmp_path / "a.odt", "text", tabela)
    assert "z listy" in tekst(zrob(tmp_path, odt).pliki[odt])

    wiersz = '<table:table-row table:number-rows-repeated="5000"><table:table-cell><text:p>x</text:p></table:table-cell></table:table-row>'
    ods = odf(tmp_path / "b.ods", "spreadsheet", f'<table:table table:name="Stan">{wiersz}</table:table>')
    (tmp_path / "a").mkdir()
    with pytest.raises(BladPamieci, match="weszło 4096 z 5000 wierszy"):
        na_pdf.zamien([ods], tmp_path / "a")


def test_tabela_html_nie_gubi_tekstu_obok_ani_komorek_z_tabela_w_srodku(tmp_path):
    (p := tmp_path / "wyciag.xls").write_text(
        "<html><head><title>x</title></head><body><p>Konto 12 3456</p><table><tr><td>Saldo początkowe</td>"
        "<td><table><tr><td>Przelew</td></tr></table></td></tr></table></body></html>",
        "utf-8",
    )
    t = tekst(zrob(tmp_path, p).pliki[p])
    for x in ("Konto 12 3456", "Saldo początkowe", "Przelew"):
        assert t.count(x) == 1, t


def test_dlugi_naglowek_worda_jest_caly_a_wykresy_sa_wymienione(tmp_path):
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Umowa ramowa numer " * 12 + "KONIEC"
    d.add_paragraph("treść")
    d.save(p := tmp_path / "n.docx")
    with zipfile.ZipFile(p, "a") as z:
        z.writestr("word/charts/chart1.xml", "<c/>")
    w = zrob(tmp_path, p)
    assert "KONIEC" in tekst(w.pliki[p])
    assert "wykresów i diagramów" in w.uwagi[0]


def test_tekst_ktory_nie_miesci_sie_na_slajdzie_jest_zgloszony(tmp_path):
    pr = Presentation()
    s = pr.slides.add_slide(pr.slide_layouts[6])
    s.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1)).text_frame.text = "linia\x0b" * 200
    pr.save(p := tmp_path / "s.pptx")
    assert "długiego tekstu" in zrob(tmp_path, p).uwagi[0]
