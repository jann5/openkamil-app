"""PDF z Worda, Excela i prezentacji na prawdziwym Windowsie. Na serwerze testowym nie ma Office'a, więc sprawdzam
skrypt PowerShella (czy się parsuje i dochodzi do uruchomienia programu) i prostszy układ z bibliotek z paczki.
Błąd wypisuje, co jest na komputerze, i cały błąd PowerShella."""

import logging
import platform
import subprocess
import sys

import docx
import openpyxl
import pptx
import pytest
from pypdf import PdfReader

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import na_pdf, na_pdf_windows, podglad_plikow, tekst_skanu_windows  # noqa: E402

OFFICE = {n: na_pdf_windows._zarejestrowany(f"{n}.Application") for n in na_pdf_windows.PROGRAMY}


def opis():
    return f"Windows {platform.version()}, Office {OFFICE}, LibreOffice {podglad_plikow._soffice()}"


def test_skrypt_office_parsuje_sie(tmp_path):
    (skrypt := tmp_path / "office.ps1").write_text(na_pdf_windows._SKRYPT, encoding="utf-8-sig")
    sprawdz = (
        "$b = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{skrypt}', [ref]$null, [ref]$b); $b | ForEach-Object {{ $_.ToString() }}; exit @($b).Count"
    )
    r = subprocess.run(  # noqa: S603 - stały skrypt z paczki
        [tekst_skanu_windows.powershell(), "-NoProfile", "-NonInteractive", "-Command", sprawdz],
        capture_output=True,
        timeout=60,
    )
    assert r.returncode == 0, (opis(), r.stdout[-2000:], r.stderr[-2000:])


def test_bez_worda_skrypt_konczy_sie_bledem_a_nie_oknem(tmp_path, caplog):
    if OFFICE["Word"]:
        pytest.skip("Word jest zainstalowany")
    (plik := tmp_path / "Zażółć umowa.docx").write_bytes(b"x")
    caplog.set_level(logging.INFO, logger=na_pdf_windows.log.name)
    assert na_pdf_windows.zamien([("Word", plik, tmp_path / "Zażółć umowa.pdf")]) == set()
    # Doszedł do linii z New-Object: zlecenie z polskimi znakami przeczytał, a zabrakło dopiero programu.
    assert "New-Object" in caplog.text, (opis(), caplog.text)


def test_word_excel_i_prezentacja_daja_pdf(tmp_path):
    d = docx.Document()
    d.add_heading("Umowa najmu", 1)
    d.add_paragraph("Czynsz płatny z góry: żółć")
    d.save(word := tmp_path / "Umowa zażółć.docx")
    z = openpyxl.Workbook()
    z.active.append(["Miesiąc", "Netto"])
    z.active.append(["Styczeń", 1200])
    z.save(excel := tmp_path / "raport zażółć.xlsx")
    p = pptx.Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Wyniki kwartału"
    s.placeholders[1].text = "Więcej zamówień"
    p.save(slajdy := tmp_path / "kwartał zażółć.pptx")
    (cel := tmp_path / "pdf").mkdir()

    w = na_pdf.zamien([word, excel, slajdy], cel)

    for plik, slowo in ((word, "Czynsz"), (excel, "1200"), (slajdy, "Wyniki")):
        tekst = " ".join(s.extract_text() for s in PdfReader(str(w.pliki[plik])).pages)
        assert slowo in tekst.replace("\xa0", "").replace(" 200", "200"), (opis(), plik.name, tekst[:500], w.uwagi)
    assert podglad_plikow.ma_czym(".docx"), opis()
