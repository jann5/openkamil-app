"""E2: pliki zlecenia. Kwoty z demo (demo-dane/OCZEKIWANE.md) liczy kod, a pliki są poprawne i czytelne."""

import csv
import shutil
import time
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from openkamil import config, narzedzia, zachowanie
from openkamil import pliki as pl
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie

DANE = Path(__file__).parent / "demo"  # kopia demo-dane (dane fikcyjne)
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
SPRZEDAWCA = "Studio Przykład sp. z o.o.\nul. Testowa 1, 00-000 Warszawa\nNIP: 000-000-00-00"
KLIENT = "Piekarnia Złoty Kłos\nul. Chlebowa 5, 00-001 Łódź"
WARUNKI = "Oferta ważna 14 dni.\nPłatność: 50% zaliczki i 50% po odbiorze, przelew 7 dni."
POZYCJE = [
    {"nazwa": "Strona wizytówka (do 5 podstron)", "ilosc": 1, "jednostka": "szt.", "cena_netto": 4500.00},
    {"nazwa": "Logo i księga znaku", "ilosc": 1, "jednostka": "szt.", "cena_netto": 2800.00},
    {"nazwa": "Prowadzenie Facebook i Instagram", "ilosc": 3, "jednostka": "mies.", "cena_netto": 1900.00},
]


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def wejscie(tmp_path):
    k = tmp_path / "zalaczniki"
    k.mkdir()
    shutil.copy(DANE / "1_faktury_listopad.csv", k)
    shutil.copy(DANE / "2_cennik.csv", k)
    return k


@pytest.fixture
def mcp(wejscie):
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    otwarte = []

    def sesja(**kw):
        kw.setdefault("wejscie", wejscie)
        token, praca = narzedzia.otworz(GDZIE, kto="slack:T1:UANIA", **kw)
        otwarte.append(token)

        def narzedzie(_narzedzie, /, **arg):
            w = c.post(
                narzedzia.SCIEZKA,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": _narzedzie, "arguments": arg},
                },
                headers={"Authorization": f"Bearer {token}"},
            ).json()["result"]
            return w["content"][0]["text"], w["isError"]

        def lista():
            w = c.post(
                narzedzia.SCIEZKA,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={"Authorization": f"Bearer {token}"},
            ).json()
            return {t["name"] for t in w["result"]["tools"]}

        return narzedzie, lista, praca

    yield sesja
    for t in otwarte:
        narzedzia.zamknij(t)


def _tekst(s: str) -> str:
    return s.replace(" ", " ")


def _faktury() -> list[list[str]]:
    """Wiersze tak, jak poda je model: tekst z CSV, kwoty z kropką."""
    with (DANE / "1_faktury_listopad.csv").open(encoding="utf-8") as f:
        return list(csv.reader(f))


# --- scenariusz 1: faktury z CSV do XLSX ------------------------------------------------------------------------------
def test_scenariusz_1_zestawienie_faktur(mcp):
    narzedzie, _, praca = mcp()
    lista, blad = narzedzie("plik_czytaj")
    assert not blad and "1_faktury_listopad.csv" in lista and "2_cennik.csv" in lista
    tresc, blad = narzedzie("plik_czytaj", nazwa="1_faktury_listopad.csv")
    assert not blad and "8 wierszy danych" in tresc and "FA 2026/11/88" in tresc and "Księgowość Wzorcowa" in tresc

    naglowek, *wiersze = _faktury()
    do_zaplaty = [w for w in wiersze if w[-1] == "nieopłacona"]
    sumy = ["netto", "vat", "brutto"]
    wynik, blad = narzedzie(
        "xlsx_utworz",
        nazwa="Zestawienie faktur listopad 2026",
        arkusze=[
            {"nazwa": "Faktury listopad", "kolumny": naglowek, "wiersze": wiersze, "sumy": sumy},
            {"nazwa": "Do zapłaty", "kolumny": naglowek, "wiersze": do_zaplaty, "sumy": ["brutto"]},
        ],
    )
    assert not blad, wynik
    w = _tekst(wynik)
    # OCZEKIWANE.md: netto 9470.99, VAT 1924.53, brutto 11395.52; do zapłaty 4 faktury, 8154.89
    assert "netto 9 470,99" in w and "vat 1 924,53" in w and "brutto 11 395,52" in w
    assert "„Do zapłaty”: 4 wierszy" in w and "brutto 8 154,89" in w

    assert len(praca.pliki) == 1
    plik = praca.pliki[0]
    assert plik.name == "Zestawienie faktur listopad 2026.xlsx" and plik.parent == praca.katalog_wynikow()
    wb = load_workbook(plik)
    ws = wb["Faktury listopad"]
    assert ws["A1"].value == "numer" and ws["A1"].font.bold and ws.freeze_panes == "A2"
    assert ws["E2"].value == 1240.0 and ws["E2"].number_format == "#,##0.00"  # liczba, nie tekst
    assert ws["C2"].value.year == 2026  # data, nie tekst
    assert ws["A3"].value == "12/11/2026"  # numer faktury zostaje tekstem
    assert ws["A10"].value == "Razem" and ws["E10"].value == "=SUM(E2:E9)" and ws["H10"].value == "=SUM(H2:H9)"
    assert sum(Decimal(str(ws[f"H{i}"].value)) for i in range(2, 10)) == Decimal("11395.52")
    assert wb["Do zapłaty"]["H6"].value == "=SUM(H2:H5)"

    # gotowy plik da się przeczytać tym samym narzędziem (np. do poprawki)
    tresc, blad = narzedzie("plik_czytaj", nazwa=plik.name)
    assert not blad and "Arkusz „Do zapłaty”" in tresc


def test_xlsx_zle_dane_nie_tworza_pliku(mcp):
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "xlsx_utworz", nazwa="zle", arkusze=[{"nazwa": "A", "kolumny": ["a", "b"], "wiersze": [["1"]]}]
    )
    assert blad and "2 wartości" in tekst
    tekst, blad = narzedzie(
        "xlsx_utworz",
        nazwa="zle",
        arkusze=[{"nazwa": "A", "kolumny": ["kwota"], "wiersze": [["dużo"]], "sumy": ["kwota"]}],
    )
    assert blad and "to nie liczba" in tekst
    tekst, blad = narzedzie("xlsx_utworz", nazwa="a/b\\..", arkusze=[])
    assert blad
    assert praca.pliki == []


# --- scenariusz 2: oferta w PDF ---------------------------------------------------------------------------------------
def test_scenariusz_2_oferta_pdf(mcp):
    narzedzie, _, praca = mcp()
    wynik, blad = narzedzie(
        "pdf_oferta",
        nazwa="Oferta Piekarnia Złoty Kłos",
        sprzedawca=SPRZEDAWCA,
        klient=KLIENT,
        pozycje=POZYCJE,
        rabat_procent=10,
        warunki=WARUNKI,
    )
    assert not blad, wynik
    w = _tekst(wynik)
    # OCZEKIWANE.md: netto 13000.00, rabat 10% 1300.00, po rabacie 11700.00, VAT 23% 2691.00, brutto 14391.00
    for oczekiwane in (
        "razem netto 13 000,00 zł",
        "rabat 10% 1 300,00 zł",
        "po rabacie 11 700,00 zł",
        "VAT 23% 2 691,00 zł",
        "brutto 14 391,00 zł",
        "Prowadzenie Facebook i Instagram: 3,00 × 1 900,00 zł = 5 700,00 zł",
    ):
        assert oczekiwane in w

    plik = praca.pliki[0]
    assert plik.name == "Oferta Piekarnia Złoty Kłos.pdf"
    pdf = _tekst("\n".join(s.extract_text() for s in PdfReader(plik).pages))
    for oczekiwane in (
        "Piekarnia Złoty Kłos",
        "Łódź",
        "Logo i księga znaku",
        "13 000,00 zł",
        "Rabat 10%",
        "-1 300,00 zł",
        "11 700,00 zł",
        "2 691,00 zł",
        "Do zapłaty brutto",
        "14 391,00 zł",
        "zaliczki",
    ):
        assert oczekiwane in pdf, oczekiwane


def test_oferta_z_logo(mcp, wejscie):
    from PIL import Image

    Image.new("RGB", (400, 120), (20, 80, 160)).save(wejscie / "logo.png")
    narzedzie, _, praca = mcp()
    wynik, blad = narzedzie(
        "pdf_oferta", sprzedawca=SPRZEDAWCA, klient=KLIENT, pozycje=POZYCJE[:1], logo="logo.png", vat_procent="8"
    )
    assert not blad, wynik
    assert "VAT 8% 360,00 zł" in _tekst(wynik) and "brutto 4 860,00 zł" in _tekst(wynik)
    strona = PdfReader(praca.pliki[0]).pages[0]
    assert strona.images, "logo powinno być w PDF"
    tekst, blad = narzedzie("pdf_oferta", sprzedawca="A", klient="B", pozycje=POZYCJE, logo="nie-ma.png")
    assert blad and "nie ma pliku" in tekst


def test_oferta_z_roznymi_stawkami_vat(mcp):
    """Remont mieszkania 8%, materiał 23%, szkolenie zwolnione: VAT osobno od każdej stawki, po rabacie."""
    narzedzie, _, praca = mcp()
    wynik, blad = narzedzie(
        "pdf_oferta",
        tytul="Kosztorys",
        sprzedawca=SPRZEDAWCA,
        klient=KLIENT,
        rabat_procent=10,
        vat_procent=8,
        pozycje=[
            {"nazwa": "Układanie płytek", "ilosc": 20, "jednostka": "m²", "cena_netto": 150},
            {"nazwa": "Płytki", "ilosc": 20, "jednostka": "m²", "cena_netto": 100, "vat": 23, "rabat_procent": 5},
            {"nazwa": "Instruktaż", "ilosc": 1, "cena_netto": 200, "vat": "zw."},
        ],
    )
    assert not blad, wynik
    w = _tekst(wynik)
    # netto 3000 + 1900 + 200 = 5100; po 10%: 2700, 1710, 180; VAT 216,00 i 393,30
    for x in (
        "razem netto 5 100,00 zł",
        "po rabacie 4 590,00 zł",
        "VAT 23% od 1 710,00 zł = 393,30 zł",
        "VAT 8% od 2 700,00 zł = 216,00 zł",
        "Zwolnione z VAT od 180,00 zł = 0,00 zł",
        "Razem VAT 609,30 zł",
        "brutto 5 199,30 zł",
        "rabat 5% = 1 900,00 zł (VAT 23%)",
    ):
        assert x in w, x
    assert praca.pliki[0].name == "Kosztorys.pdf"
    pdf = _tekst("\n".join(s.extract_text() for s in PdfReader(praca.pliki[0]).pages))
    for x in ("Kosztorys", "zw.", "8%", "VAT 23% od 1 710,00 zł", "rabat 5%", "5 199,30 zł"):
        assert x in pdf, x


def test_oferta_firmy_zwolnionej_z_vat_i_zla_stawka(mcp):
    narzedzie, _, praca = mcp()
    wynik, blad = narzedzie("pdf_oferta", sprzedawca="A", klient="B", pozycje=POZYCJE, vat_procent="zw")
    assert not blad and "Zwolnione z VAT 0,00 zł; brutto 13 000,00 zł" in _tekst(wynik)
    zla = [{"nazwa": "X", "ilosc": 1, "cena_netto": 10, "vat": "duża"}]
    wynik, blad = narzedzie("pdf_oferta", sprzedawca="A", klient="B", pozycje=zla)
    assert blad and "pozycja 1" in wynik and "zw" in wynik


def test_oferta_zle_pozycje(mcp):
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("pdf_oferta", sprzedawca="A", klient="B", pozycje=[])
    assert blad
    tekst, blad = narzedzie(
        "pdf_oferta", sprzedawca="A", klient="B", pozycje=[{"nazwa": "X", "ilosc": 0, "cena_netto": 10}]
    )
    assert blad and "ilość" in tekst
    tekst, blad = narzedzie("pdf_oferta", sprzedawca="A", klient="B", pozycje=POZYCJE, rabat_procent="sporo")
    assert blad
    assert praca.pliki == []


def test_zaokraglenie_polowkowe_w_gore():
    """Grosze jak w księgowości: 0,005 w górę (nie do parzystej, jak domyślnie w Pythonie)."""
    poz = pl.pozycje([{"nazwa": "A", "ilosc": 1, "cena_netto": "0.50"}])
    s = pl.policz(poz, 0, 23)
    assert s.vat == Decimal("0.12") and s.brutto == Decimal("0.62")
    s = pl.policz(pl.pozycje([{"nazwa": "A", "ilosc": 3, "cena_netto": "33.335"}]), 0, 0)
    assert s.netto == Decimal("100.01")


@pytest.mark.parametrize(
    ("tekst", "liczba"),
    [("1 900,00", "1900.00"), ("1900.00", "1900.00"), ("1.900,50", "1900.50"), ("12 000 zł", "12000"), (7, "7")],
)
def test_kwota(tekst, liczba):
    assert pl.kwota(tekst) == Decimal(liczba)


# --- pisma ------------------------------------------------------------------------------------------------------------
TRESC = (
    "Szanowny Panie,\n\nprzesyłam **podsumowanie** spotkania.\n\n## Ustalenia\n- start 15.12.2026\n- korekta faktury"
)


def test_pdf_i_docx_dokument_przez_katalog(mcp):
    from docx import Document

    narzedzie, _, praca = mcp()
    for rodzaj in ("pdf", "docx"):
        wynik, blad = narzedzie(
            "narzedzia_wywolaj",
            nazwa=f"{rodzaj}_dokument",
            argumenty={"nazwa": "Notatka", "tytul": "Notatka ze spotkania", "tresc": TRESC},
        )
        assert not blad and "Gotowe: Notatka." + rodzaj in wynik
    pdf, docx = praca.pliki
    tekst = "\n".join(s.extract_text() for s in PdfReader(pdf).pages)
    assert "Notatka ze spotkania" in tekst and "Ustalenia" in tekst and "korekta faktury" in tekst
    d = Document(str(docx))
    akapity = [a.text for a in d.paragraphs]
    assert "Notatka ze spotkania" in akapity and "start 15.12.2026" in akapity
    pogrubione = [r.text for a in d.paragraphs for r in a.runs if r.bold]
    assert "podsumowanie" in pogrubione


# --- granice ----------------------------------------------------------------------------------------------------------
def test_czyta_tylko_pliki_zlecenia(mcp, tmp_path):
    (tmp_path / "tajne.txt").write_text("hasło")
    narzedzie, _, _ = mcp()
    for nazwa in ("../tajne.txt", str(tmp_path / "tajne.txt"), "/etc/passwd", "tajne.txt"):
        tekst, blad = narzedzie("plik_czytaj", nazwa=nazwa)
        assert blad and "nie ma pliku" in tekst and "hasło" not in tekst


def test_nazwa_wyniku_nie_wychodzi_z_katalogu(mcp):
    narzedzie, _, praca = mcp()
    wynik, blad = narzedzie("pdf_oferta", nazwa="../../oferta", sprzedawca="A", klient="B", pozycje=POZYCJE)
    assert not blad
    assert praca.pliki[0].parent == praca.katalog_wynikow()


def test_bez_zalacznikow_lista_pusta(mcp):
    narzedzie, _, _ = mcp(wejscie=None)
    tekst, blad = narzedzie("plik_czytaj")
    assert not blad and "nie dołączono plików" in tekst
    # Bez wewnętrznych pojęć: Kamil nie ma tłumaczyć osobie, gdzie leżał poprzedni plik.
    assert "zleceniu" not in tekst and "nie tłumacz osobie" in tekst


def test_przeglad_nie_widzi_narzedzi_plikow(mcp):
    _, lista, _ = mcp(przeglad=True)
    assert not {"plik_czytaj", "xlsx_utworz", "pdf_oferta"} & lista()
    _, lista, _ = mcp()
    assert {"plik_czytaj", "xlsx_utworz", "pdf_oferta"} <= lista()


def test_bez_zapisu_pliki_zostaja():
    """Pliki zlecenia nie wymagają zgody: Gemini (bez narzędzi zapisujących) też robi XLSX i PDF."""
    assert {"plik_czytaj", "xlsx_utworz", "pdf_oferta"} <= set(narzedzia.bezposrednie(zapis=False))


def test_schematy_tablic_maja_elementy():
    """Codex i Gemini odrzucają albo psują tablice bez opisu elementów."""
    for n in narzedzia.NARZEDZIA:
        for pole in n.schemat()["properties"].values():
            if pole.get("type") == "array":
                assert "items" in pole, n.nazwa


def test_kontekst_mowi_o_plikach_i_zalacznikach():
    k = zachowanie.kontekst(narzedzia=True, zalaczniki=["1_faktury_listopad.csv"])
    assert zachowanie.PLIKI_TAK in k and "Załączniki w tym zleceniu: 1_faktury_listopad.csv" in k
    assert zachowanie.PLIKI_NIE in zachowanie.kontekst(narzedzia=False)


def test_nazwa_pliku():
    assert pl.nazwa_pliku("Oferta Złoty Kłos", ".pdf") == "Oferta Złoty Kłos.pdf"
    assert pl.nazwa_pliku("raport.xlsx", ".xlsx") == "raport.xlsx"
    with pytest.raises(BladPamieci):
        pl.nazwa_pliku("..", ".pdf")
    with pytest.raises(BladPamieci):
        pl.nazwa_pliku("", ".pdf")


def test_xlsx_tekst_z_rownasie_nie_jest_formula(tmp_path):
    """Komórka z załącznika „=HYPERLINK(…)” zostaje tekstem; formuły robi tylko kod (wiersz Razem)."""
    plik = tmp_path / "a.xlsx"
    pl.xlsx(
        plik,
        [{"nazwa": "A", "kolumny": ["=1+1", "k"], "wiersze": [['=HYPERLINK("http://x","y")', "2"]], "sumy": ["k"]}],
    )
    ws = load_workbook(plik)["A"]
    assert ws["A1"].data_type == "s" and ws["A2"].data_type == "s"
    assert ws["B3"].data_type == "f" and ws["B3"].value == "=SUM(B2:B2)"
    tekst = pl.czytaj(plik)
    assert "HYPERLINK" in tekst


def test_zablakana_komorka_na_koncu_arkusza_nie_zawiesza_czytania(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Klient", None, "Kwota"])
    ws.append(["Kowalski", None, 100])
    ws["XFD1048576"] = "x"
    wb.save(tmp_path / "a.xlsx")
    start = time.monotonic()
    tekst = pl.czytaj(tmp_path / "a.xlsx")
    assert time.monotonic() - start < 10
    assert (
        "1: Klient |  | Kwota\n2: Kowalski |  | 100\n1048576: [16383 pustych pól] | x" in tekst and "3 wierszy" in tekst
    )


def test_arkusz_wyglada_jak_dokument_a_nie_surowe_dane(tmp_path):
    """Nagłówek stoi nad swoimi liczbami i ma tło, sztuki nie mają groszy, a wiersz „Razem” się wyróżnia."""
    kolumny = ["Lp.", "Nazwa towaru", "Ilość", "Cena", "Dostawa"]
    wiersze = [["1", "Wkręty", "1118", "14.20", "2026-12-01"], ["2", "Taśma", "36", "7.90", "2026-12-02"]]
    pl.xlsx(tmp_path / "a.xlsx", [{"nazwa": "A", "kolumny": kolumny, "wiersze": wiersze, "sumy": ["Ilość", "Cena"]}])
    ws = load_workbook(tmp_path / "a.xlsx").active
    assert [c.alignment.horizontal for c in ws[1]] == ["center", None, "right", "right", "center"]
    assert [c.alignment.horizontal for c in ws[2]] == ["center", None, "right", "right", "center"]
    assert [ws[x].number_format for x in ("A2", "C2", "C4", "D2", "D4")] == [
        "#,##0",
        "#,##0",
        "#,##0",
        "#,##0.00",
        "#,##0.00",
    ]
    assert ws["A1"].fill.fgColor.rgb == ws["E4"].fill.fgColor.rgb == "FFEEF1F5" and ws["B2"].fill.fill_type is None
    assert ws["C4"].value == "=SUM(C2:C3)" and ws["C4"].font.b and ws["B1"].alignment.wrap_text
