"""„Zapisz jako” pod odpowiedzią Kamila: Word, PDF i Excel z tej samej treści, bez pytania modelu."""

import threading
import zipfile

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from openkamil import odpowiedz_plik, pliki_zlecen
from openkamil.__main__ import migruj
from openkamil.ai.api import router
from openkamil.config import ustawienia

OFERTY = """## Porównanie ofert: drukarnie

Zebrałem ceny z **trzech** ofert.

| Dostawca | Cena | Termin |
|---|---:|---|
| Drukarnia Ala | 1 200,00 zł | piątek |
| Papier i Spółka | 980,50 zł | wtorek |
| Razem | 2 180,50 zł | |

Najtaniej wychodzi Papier i Spółka.

- Ala dowozi za darmo
- druga firma liczy 40 zł

Terminy dostaw:

| Dostawca | Dni |
|---|---|
| Drukarnia Ala | 3 |
"""


@pytest.fixture
def okno():
    migruj()
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


def zapisz(okno, tekst: str, rodzaj: str, tytul: str = "Rozmowa", **naglowki):
    return okno.post(
        "/ai/zlecenia/z1/odpowiedz-plik", json={"tekst": tekst, "rodzaj": rodzaj, "tytul": tytul}, headers=naglowki
    )


def plik(r):
    assert r.status_code == 200, r.text
    return ustawienia().katalog_danych / r.json()["klucz"]


def tekst_worda(p) -> str:
    d = Document(str(p))
    return "\n".join([*(a.text for a in d.paragraphs), *(c.text for t in d.tables for w in t.rows for c in w.cells)])


def tekst_pdf(p) -> str:
    return "\n".join(s.extract_text() for s in PdfReader(str(p)).pages).replace("\u00a0", " ")


def test_word_i_pdf_maja_cala_tresc_i_sa_w_plikach(okno):
    word, pdf = plik(zapisz(okno, OFERTY, "docx")), plik(zapisz(okno, OFERTY, "pdf"))
    assert (word.name, pdf.name) == ("Porównanie ofert drukarnie.docx", "Porównanie ofert drukarnie.pdf")
    for tresc in (tekst_worda(word).replace("\u00a0", " "), tekst_pdf(pdf)):
        for kawalek in ("Zebrałem ceny", "980,50 zł", "Ala dowozi za darmo", "Terminy dostaw"):
            assert kawalek in tresc
        assert "**" not in tresc and "|" not in tresc
    assert {(p["nazwa"], p["od"]) for p in okno.get("/ai/pliki").json()} == {(word.name, "kamil"), (pdf.name, "kamil")}
    assert sorted(x.name for x in word.parent.iterdir()) == sorted([word.name, pdf.name])


def test_excel_ma_karte_na_kazda_tabele_i_prawdziwe_liczby(okno):
    w = load_workbook(plik(zapisz(okno, OFERTY, "xlsx")))
    assert w.sheetnames == ["Zebrałem ceny z trzech ofert.", "Terminy dostaw"]
    a, b = w.worksheets
    assert [c.value for c in a[1]] == ["Dostawca", "Cena", "Termin"]
    assert (a["B2"].value, a["B3"].value, a["B4"].value) == (1200, 980.5, "=SUM(B2:B3)") and "zł" in a[
        "B2"
    ].number_format
    assert b["B2"].value == 3


def test_bez_tabeli_excel_mowi_co_zrobic(okno):
    r = zapisz(okno, "Najtańszy jest drugi.", "xlsx")
    assert (r.status_code, r.json()["detail"]) == (422, odpowiedz_plik.BEZ_TABELI)
    assert okno.get("/ai/pliki").json() == [] and not list((ustawienia().katalog_danych / "pliki").iterdir())


def test_drugie_klikniecie_daje_ten_sam_plik_takze_poprawiony_przez_czlowieka(okno):
    pierwszy = plik(zapisz(okno, OFERTY, "docx"))
    pierwszy.write_bytes(b"poprawione w Wordzie")
    assert plik(zapisz(okno, OFERTY, "docx")) == pierwszy and pierwszy.read_bytes() == b"poprawione w Wordzie"
    pierwszy.unlink()
    assert zipfile.is_zipfile(plik(zapisz(okno, OFERTY, "docx")))
    assert plik(zapisz(okno, OFERTY + "\nI jeszcze jedno.", "docx")) != pierwszy


def test_dwa_klikniecia_naraz_robia_jeden_plik(okno):
    wyniki: list = []
    watki = [
        threading.Thread(target=lambda: wyniki.append(odpowiedz_plik.zapisz("z1", OFERTY, "docx"))) for _ in range(4)
    ]
    [w.start() for w in watki]
    [w.join() for w in watki]
    assert len(set(wyniki)) == 1 and len(wyniki) == 4 and zipfile.is_zipfile(wyniki[0])
    assert [x.name for x in wyniki[0].parent.iterdir()] == [wyniki[0].name]


KRZYWE = {
    "za długi wiersz": ("| A | B |\n|---|---|\n| 1 | 2 | cena 77 |", ["cena 77"]),
    "za mało kresek": ("| A | B | C |\n|---|---|\n| 1 | 2 | pole 5 |", ["pole 5"]),
    "bez linii pod nagłówkiem": ("| Nazwa | Cena |\n| Klej | 12 zł |", ["Klej", "12 zł"]),
    "obraz": ("Wykres: ![sprzedaż w maju](wykres.png)\n\nKoniec.", ["sprzedaż w maju", "Koniec"]),
    "obraz w tabeli": ("| A |\n|---|\n| ![logo firmy](https://x.example/l.png) |", ["logo firmy"]),
    "zdanie tuż pod tabelą": ("| A | B |\n|---|---|\n| 1 | 2 |\nSuma wyszła dobra.", ["Suma wyszła dobra."]),
    "kreska w polu": ("| A | B |\n|---|---|\n| x \\| y | 2 |", ["x | y"]),
    "kod": ("```\n| a | b |\n|---|---|\n![x](y)\n```", ["| a | b |", "![x](y)"]),
    "niedomknięty kod": ("Uruchom:\n```\nls -la", ["ls -la"]),
}


@pytest.mark.parametrize("co", KRZYWE)
def test_krzywy_zapis_modelu_tez_da_sie_zapisac_i_nic_nie_ginie(okno, co):
    tekst, kawalki = KRZYWE[co]
    for rodzaj, czytaj in (("docx", tekst_worda), ("pdf", tekst_pdf)):
        tresc = czytaj(plik(zapisz(okno, tekst, rodzaj))).replace("\u00a0", " ")
        assert all(k in tresc for k in kawalki), (rodzaj, tresc)


def test_kolorowe_znaczki_w_pdf_nie_zostawiaja_pustych_miejsc(okno):
    tresc = tekst_pdf(plik(zapisz(okno, "🚀 Start\n\n| Punkt | Jest |\n|---|---|\n| VAT | ✅ |\n| NIP | ❌ |", "pdf")))
    assert "✓" in tresc and "✗" in tresc and "Start" in tresc
    assert "✅" in tekst_worda(plik(zapisz(okno, "| A |\n|---|\n| ✅ |", "docx")))


@pytest.mark.parametrize(
    ("tekst", "tytul", "ma_byc"),
    [
        ("Cześć", "Faktura 12/2026: co dalej?", "Faktura 12 2026 co dalej"),
        ("# **Plan** na [maj](https://x.example)\ntekst", "Rozmowa", "Plan na maj"),
        ("Cześć", "../../etc/passwd", "etc passwd"),
        ("Cześć", "🚀🚀", "Odpowiedź Kamila"),
        ("Cześć", "słowo " * 40, " ".join(["słowo"] * 10)),
    ],
)
def test_nazwa_pliku_po_ludzku(tekst, tytul, ma_byc):
    assert odpowiedz_plik.nazwa(tekst, tytul) == ma_byc


def test_tylko_okno_na_tym_komputerze_i_tylko_znane_rodzaje(okno):
    assert zapisz(okno, OFERTY, "exe").status_code == 422
    assert zapisz(okno, OFERTY, "docx", origin="https://obca.example").status_code == 403


def test_bardzo_dluga_odpowiedz_z_krzywa_tabela_nie_traci_konca():
    """`_cala_w_pliku` zapisuje całość, gdy odpowiedź nie mieści się w wiadomości; krzywa tabela to wywracała."""
    from openkamil import wykonawca

    class Praca:
        def katalog_wynikow(self):
            k = ustawienia().katalog_danych / pliki_zlecen.KORZEN_WYNIKOW / "zlecenie"
            k.mkdir(parents=True, exist_ok=True)
            return k

    (p,) = wykonawca._cala_w_pliku(Praca(), "Początek\n\n| A | B |\n|---|---|\n| 1 | 2 | 3 |\n\nSam koniec.")
    assert "Sam koniec." in tekst_worda(p)
