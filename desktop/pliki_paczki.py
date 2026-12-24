"""Czy spakowany Kamil zapisuje dokumenty, a zapisane da się otworzyć: Word, Excel, PDF i prezentacja z notatkami.

Samo wczytanie bibliotek (zawartosc_paczki.py) tego nie pokaże: szablonów szukają na dysku dopiero przy zapisie.
Uruchamia to buduj.sh: build/kamil/kamil skrypt pliki_paczki.py
Zmienna PLIKI_PACZKI=<folder> zostawia zapisane pliki do obejrzenia.
"""

import os
import tempfile
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from openkamil import dokument, pliki, prezentacje

TRESC = "Dzień dobry.\n\n## Ceny\n\n| Sala | Osoby |\n|---|--:|\n| Błękitna | 20 |\n"


def sprawdz(warunek: bool, brak: str) -> None:
    if not warunek:
        raise SystemExit(f"Spakowany Kamil źle zapisuje pliki: {brak}")


def zapisz(folder: Path) -> None:
    word, excel, pdf, slajdy = (folder / n for n in ("proba.docx", "proba.xlsx", "proba.pdf", "proba.pptx"))
    dokument.docx(word, "Oferta", TRESC)
    d = Document(str(word))
    sprawdz("PAGE" in d.sections[0].footer._element.xml, "Word bez numeru strony")
    # Nagłówek i komentarze mają osobne szablony; użyje ich kod, który Kamil pisze sam.
    d.sections[0].header.paragraphs[0].text = "Firma"
    d.add_comment(d.paragraphs[0].runs, "Uwaga", author="Kamil", initials="K")
    d.save(str(word))
    d = Document(str(word))
    sprawdz(d.tables[0].cell(1, 0).text == "Błękitna", "Word bez tabeli")
    sprawdz(d.sections[0].header.paragraphs[0].text == "Firma", "Word bez nagłówka")
    pliki.xlsx(
        excel, [{"nazwa": "Sale", "kolumny": ["Sala", "Osoby"], "wiersze": [["Błękitna", "20"]], "sumy": ["Osoby"]}]
    )
    sprawdz(load_workbook(excel)["Sale"]["A2"].value == "Błękitna", "Excel bez danych")
    dokument.pdf(pdf, "Oferta", TRESC)
    sprawdz("Błękitna" in PdfReader(str(pdf)).pages[0].extract_text(), "PDF bez treści")
    prezentacje.zrob(slajdy, [{"tytul": "Plan", "punkty": ["Hotele"], "notatki": "Zacznij od hoteli."}])
    notatki = Presentation(str(slajdy)).slides[0].notes_slide.notes_text_frame.text
    sprawdz(notatki == "Zacznij od hoteli.", "prezentacja bez notatek")


if os.environ.get("PLIKI_PACZKI"):
    zapisz(Path(os.environ["PLIKI_PACZKI"]))
else:
    with tempfile.TemporaryDirectory() as tymczasowy:
        zapisz(Path(tymczasowy))
print("Word, Excel, PDF i prezentacja z notatkami zapisują się i otwierają.")
