"""Pliki, które biura naprawdę przysyłają: stary Excel i Word, XML, wyciągi, zapisane maile, OpenOffice, paczki ZIP."""

from __future__ import annotations

import io
import shutil
import sys
import zipfile
from email.message import EmailMessage
from pathlib import Path

import pytest

from openkamil import pliki as pl
from openkamil import rodzaje_plikow as rp
from openkamil.pamiec import BladPamieci

DANE = Path(__file__).parent / "probki"


def _zip(pliki: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in pliki.items():
            z.writestr(n, d)
    return b.getvalue()


def _kladz(k: Path):  # noqa: ANN202
    def poloz(nazwa: str, tresc: bytes) -> str:
        (k / nazwa).write_bytes(tresc)
        return nazwa

    return poloz


# --- tekst i kodowanie ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kod", ["utf-8", "utf-8-sig", "utf-16", "cp1250", "iso8859_2", "cp852"])
@pytest.mark.parametrize("nazwa", ["wyciąg.csv", "notatka.txt", "wyciag.sta", "bez_koncowki"])
def test_polskie_litery_z_kazdego_programu(tmp_path, kod, nazwa):
    p = tmp_path / nazwa
    p.write_bytes("data;opis;kwota\n2026-12-01;Żółć i śruby, Łódź ŹDŹBŁO;-120,50\n".encode(kod))
    assert "Żółć i śruby, Łódź ŹDŹBŁO" in pl.czytaj(p)


def test_plik_binarny_mowi_co_dalej(tmp_path, monkeypatch):
    p = tmp_path / "rysunek.dwg"
    p.write_bytes(bytes(range(256)) * 20)
    monkeypatch.setattr("openkamil.komputer.wlaczone", lambda: True)
    with pytest.raises(BladPamieci, match="kod_uruchom"):
        pl.czytaj(p)
    monkeypatch.setattr("openkamil.komputer.wlaczone", lambda: False)
    with pytest.raises(BladPamieci, match="Poproś o ten plik zapisany jako PDF"):
        pl.czytaj(p)


# --- treść zamiast końcówki -------------------------------------------------------------------------------------------
def test_tabela_html_pod_nazwa_xls(tmp_path):
    p = tmp_path / "zestawienie.xls"
    p.write_bytes(
        "<html><head><style>td{}</style></head><body><table><tr><th>Klient</th><th>Kwota</th></tr>"
        "<tr><td><p>Żak &amp; Syn</p></td><td>1&nbsp;200,00</td></tr></table></body></html>".encode("cp1250")
    )
    t = pl.czytaj(p)
    assert "Klient | Kwota\nŻak & Syn | 1 200,00" in t and "td{" not in t


def test_nowy_excel_i_csv_pod_nazwa_xls(tmp_path):
    pl.xlsx(tmp_path / "a.xlsx", [{"nazwa": "Dane", "kolumny": ["Klient", "Kwota"], "wiersze": [["Nowak", 10]]}])
    (tmp_path / "a.xlsx").rename(tmp_path / "a.xls")
    assert "Nowak | 10" in pl.czytaj(tmp_path / "a.xls")
    (tmp_path / "b.xls").write_text("Klient\tKwota\nNowak\t10\n")
    assert "Nowak | 10" in pl.czytaj(tmp_path / "b.xls")


def test_stary_excel(tmp_path):
    t = pl.czytaj(DANE / "stary.xls")
    assert "Arkusz „Faktury”, 3 wierszy:" in t
    assert "FV/12/2026 | Żółta Łódź sp. z o.o. | 2026-12-05 | 1230.5" in t
    from openkamil.pamiec_firma import _wiersze_pliku

    assert _wiersze_pliku(DANE / "stary.xls")[0][0][:2] == ["Numer", "Kontrahent"]


def test_plik_office_z_haslem_prosi_o_haslo(tmp_path):
    p = tmp_path / "płace.xlsx"
    p.write_bytes(rp._OLE + b"\0" * 600 + "EncryptedPackage".encode("utf-16-le") + b"\0" * 100)
    with pytest.raises(BladPamieci, match="zabezpieczony hasłem"):
        pl.czytaj(p)


def test_pdf_z_haslem_prosi_o_haslo(tmp_path):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.encrypt("tajne")
    w.write(tmp_path / "a.pdf")
    with pytest.raises(BladPamieci, match="Poproś o hasło"):
        pl.czytaj(tmp_path / "a.pdf")


# --- XML --------------------------------------------------------------------------------------------------------------
def test_xml_jako_pola(tmp_path):
    p = tmp_path / "faktura.xml"
    p.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><tns:Faktura xmlns:tns="http://przyklad.pl/wzor">'
        "<tns:Podmiot1><tns:NIP>1111111111</tns:NIP><tns:Nazwa>Przykład Łódź</tns:Nazwa></tns:Podmiot1>"
        '<tns:Wiersz lp="1"><tns:P_7>Usługa</tns:P_7><tns:P_11>100.00</tns:P_11></tns:Wiersz><tns:Uwagi/></tns:Faktura>'
    )
    t = pl.czytaj(p)
    assert "Faktura:\n  Podmiot1:\n    NIP: 1111111111\n    Nazwa: Przykład Łódź" in t
    assert "  Wiersz (lp=1):\n    P_7: Usługa" in t and "przyklad.pl" not in t


def test_uszkodzony_xml_wraca_w_calosci(tmp_path):
    (tmp_path / "a.xml").write_text("<a><b>treść</a>")
    t = pl.czytaj(tmp_path / "a.xml")
    assert "błąd w budowie" in t and "treść" in t


# --- dokumenty --------------------------------------------------------------------------------------------------------
def test_word_tabela_stoi_tam_gdzie_w_dokumencie(tmp_path):
    from docx import Document

    d = Document()
    d.add_paragraph("Przed tabelą")
    t = d.add_table(2, 2)
    t.cell(0, 0).merge(t.cell(0, 1)).text = "Scalony nagłówek"
    t.cell(1, 0).text, t.cell(1, 1).text = "Pole", "42"
    d.add_paragraph("Po tabeli")
    d.save(tmp_path / "a.docx")
    assert pl.czytaj(tmp_path / "a.docx") == "Przed tabelą\nScalony nagłówek\nPole | 42\nPo tabeli"


@pytest.mark.skipif(sys.platform != "darwin", reason="textutil jest tylko na Macu")
@pytest.mark.parametrize("format_", ["rtf", "doc"])
def test_stary_word_i_rtf(tmp_path, format_):
    import subprocess

    (tmp_path / "a.html").write_text(
        '<meta charset="utf-8"><p>Umowa najmu, Łódź</p><table><tr><td>Czynsz</td><td>2500 zł</td></tr></table>'
    )
    subprocess.run(["/usr/bin/textutil", "-convert", format_, str(tmp_path / "a.html")], check=True)  # noqa: S603
    t = pl.czytaj(tmp_path / f"a.{format_}")
    assert "Umowa najmu, Łódź" in t and "Czynsz" in t and "2500 zł" in t


def test_stary_word_bez_programu_mowi_o_co_poprosic(tmp_path, monkeypatch):
    p = tmp_path / "a.rtf"
    p.write_bytes(b"{\\rtf1 tekst}")
    monkeypatch.setattr(rp, "_polecenie", lambda argv: None)
    monkeypatch.setattr(rp.cudze_pliki, "soffice", lambda: None)
    with pytest.raises(BladPamieci, match="zapisany jako DOCX albo PDF"):
        pl.czytaj(p)


ODF = (
    '<office:document-content xmlns:office="o" xmlns:table="t" xmlns:text="x"><office:body>{}</office:body>'
    "</office:document-content>"
)


def test_openoffice(tmp_path):
    tabela = (
        '<table:table table:name="Stan"><table:table-row><table:table-cell><text:p>Śruba<text:s text:c="2"/>M8</text:p>'
        '</table:table-cell><table:table-cell table:number-columns-repeated="2"><text:p>5</text:p></table:table-cell>'
        '<table:table-cell table:number-columns-repeated="16000"/></table:table-row></table:table>'
    )
    (tmp_path / "a.ods").write_bytes(
        _zip(
            {"mimetype": b"application/vnd.oasis.opendocument.spreadsheet", "content.xml": ODF.format(tabela).encode()}
        )
    )
    assert pl.czytaj(tmp_path / "a.ods") == "Arkusz „Stan”, 1 wierszy:\nŚruba  M8 | 5 | 5"
    tresc = f"<text:h>Oferta</text:h><text:p>Dla <text:span>Anny</text:span></text:p>{tabela}<text:p>Koniec</text:p>"
    (tmp_path / "a.odt").write_bytes(
        _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": ODF.format(tresc).encode()})
    )
    assert pl.czytaj(tmp_path / "a.odt") == "Oferta\nDla Anny\nŚruba  M8 | 5 | 5\nKoniec"


# --- mail i ZIP -------------------------------------------------------------------------------------------------------
def test_zapisany_mail_z_zalacznikiem(tmp_path):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Anna <anna@przyklad.pl>", "biuro@przyklad.pl", "Zamówienie nr 7, Łódź"
    m.set_content("Proszę o 5 sztuk.")
    m.add_attachment(b"a;b\n1;2\n", maintype="text", subtype="csv", filename="zamówienie.csv")
    p = tmp_path / "mail.eml"
    p.write_bytes(m.as_bytes())
    k = tmp_path / "obok"
    k.mkdir()
    t = pl.czytaj(p, poloz=_kladz(k))
    assert "Temat: Zamówienie nr 7, Łódź" in t and "Proszę o 5 sztuk." in t and "zamówienie.csv" in t
    assert (k / "zamówienie.csv").read_bytes() == b"a;b\n1;2\n"
    assert "dysk_otworz" in pl.czytaj(p)  # bez miejsca obok: lista i droga dalej


def test_zip_z_polskimi_nazwami(tmp_path):
    k = tmp_path / "obok"
    k.mkdir()
    dane = _zip({"faktury/zolc.txt": b"abc", "__MACOSX/._x": b"x", ".DS_Store": b"x"})
    (tmp_path / "a.zip").write_bytes(dane.replace(b"zolc", "żółć".encode("cp852")))  # tak pakuje Windows
    t = pl.czytaj(tmp_path / "a.zip", poloz=_kladz(k))
    assert "plików: 1." in t and "żółć.txt (w paczce: faktury/żółć.txt)" in t
    assert [x.name for x in k.iterdir()] == ["żółć.txt"]


def test_zip_ponad_limit_mowi_czego_brakuje(tmp_path, monkeypatch):
    k = tmp_path / "obok"
    k.mkdir()
    (tmp_path / "a.zip").write_bytes(_zip({"a.txt": b"1", "duzy.bin": b"x" * 500, "b.txt": b"2"}))
    monkeypatch.setattr(rp, "MAX_PLIK_Z_PACZKI", 100)
    t = pl.czytaj(tmp_path / "a.zip", poloz=_kladz(k))
    assert "Nie rozpakowałem: duzy.bin" in t and {x.name for x in k.iterdir()} == {"a.txt", "b.txt"}


def test_paczka_w_zleceniu(tmp_path, monkeypatch):
    """Od załącznika do treści pliku ze środka, samymi narzędziami; ta sama nazwa w dwóch folderach to dwa pliki."""
    from openkamil import narzedzia
    from openkamil.pamiec import Gdzie

    wejscie, wyniki = tmp_path / "wejscie", tmp_path / "wyniki"
    wejscie.mkdir()
    wyniki.mkdir()
    (wejscie / "paczka.zip").write_bytes(
        _zip({"../../zly.txt": b"poza", "styczen/raport.txt": b"styczen", "luty/raport.txt": b"luty"})
    )
    p = narzedzia.Praca(Gdzie("t"), wejscie=wejscie)
    p._wyniki = wyniki
    for _ in range(2):  # drugi odczyt niczego nie dokłada
        t = narzedzia._plik_czytaj(p, {"nazwa": "paczka.zip"})
        assert "raport (2).txt (w paczce: luty/raport.txt)" in t
        assert pl.lista(p.katalogi()) == ["paczka.zip", "raport (2).txt", "raport.txt", "zly.txt"]
    assert narzedzia._plik_czytaj(p, {"nazwa": "raport (2).txt"}) == "luty"
    assert p.pliki == [] and not (tmp_path / "zly.txt").exists()


@pytest.mark.skipif(shutil.which("zip") is None, reason="brak programu zip")
def test_zip_z_haslem_prosi_o_haslo(tmp_path):
    import subprocess

    (tmp_path / "a.txt").write_text("x")
    subprocess.run(["zip", "-q", "-P", "tajne", "a.zip", "a.txt"], cwd=tmp_path, check=True)  # noqa: S607
    with pytest.raises(BladPamieci, match="zabezpieczony hasłem"):
        pl.czytaj(tmp_path / "a.zip")
