"""Kwoty w walutach po kursie NBP: właściwy dzień, waluta z listy, kolumny w pliku człowieka, brak kursu."""

import csv
import io
import json
import urllib.error
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest
from openpyxl.styles import Font, PatternFill

from openkamil import kursy
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

# Kursy wymyślone. 5 i 6 grudnia 2026 to weekend.
A = {
    "eur": {"2026-11-30": 4.25, "2026-12-01": 4.4522, "2026-12-03": 4.3, "2026-12-04": 4.4, "2026-12-07": 4.5},
    "usd": {"2026-11-30": 3.8, "2026-12-03": 3.9, "2026-12-04": 4.0, "2026-12-07": 4.1},
    "huf": {"2026-12-04": 0.010985},
}
B = {"mdl": {"2026-12-02": 0.2101}}


@pytest.fixture
def nbp(monkeypatch):
    pytania = []

    def urlopen(url, timeout=0):
        pytania.append(url)
        tabela, kod, od, do = url.removeprefix(kursy.ADRES + "/").split("/")[:4]
        assert (date.fromisoformat(do) - date.fromisoformat(od)).days <= 367
        rates = [
            {"no": f"{d}/{tabela.upper()}", "effectiveDate": d, "mid": x}
            for d, x in {"a": A, "b": B}[tabela].get(kod, {}).items()
            if od <= d <= do
        ]
        if not rates:
            raise urllib.error.HTTPError(url, 404, "NotFound", {}, None)
        return io.BytesIO(json.dumps({"rates": rates}).encode())

    monkeypatch.setattr(kursy.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(kursy, "dzis", lambda: date(2026, 12, 21))
    monkeypatch.setattr(kursy.time, "sleep", lambda s: None)
    return pytania


def _faktury(plik, formaty=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Koszty"
    for w in [
        ["Koszty zagraniczne, grudzień"],
        [],
        ["Nr", "Data", "Netto", "VAT", "Waluta"],
        ["F/1", datetime(2026, 12, 2), 100, 23, "EUR"],
        ["F/2", datetime(2026, 12, 7), 250.55, 0, "usd"],
        ["F/3", "08.12.2026", -10, -2.3, "€"],
        ["F/4", datetime(2026, 12, 8), 50, 0, "PLN"],
        ["F/5", None, 70, 0, "EUR"],
        ["F/6", datetime(2026, 12, 8), 70, 0, "kr"],
        ["Razem", None, "=SUM(C4:C9)", "=SUM(D4:D9)"],
    ]:
        ws.append(w)
    for k in ws[3]:
        k.font, k.fill = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")
    for k in ws[10]:
        k.fill = PatternFill("solid", fgColor="EEEEEE")
    wb.save(plik)


def _komorki(plik, *, wartosci=True):
    ws = openpyxl.load_workbook(plik, data_only=wartosci).worksheets[0]
    return [[k.value for k in w] for w in ws.iter_rows()]


def test_kurs_z_dnia_roboczego_przed_data_w_pliku_czlowieka(mcp, wejscie, nbp):  # noqa: F811
    _faktury(wejscie / "koszty.xlsx")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "waluty_przelicz", lista="koszty.xlsx", kwoty=["Netto", "VAT"], data="Data", waluta="Waluta"
    )
    assert not blad, tekst
    cel = praca.katalog_wynikow() / "koszty - PLN.xlsx"
    w = _komorki(cel)
    assert w[2] == [
        "Nr",
        "Data",
        "Netto",
        "VAT",
        "Waluta",
        "Kurs NBP",
        "Data kursu",
        "Tabela NBP",
        "Netto PLN",
        "VAT PLN",
    ]
    assert w[3][5:] == [4.4522, datetime(2026, 12, 1), "2026-12-01/A", 445.22, 102.4]
    assert w[4][5:9] == [4, datetime(2026, 12, 4), "2026-12-04/A", 1002.2]  # poniedziałek: kurs z piątku
    assert w[5][5:] == [4.5, datetime(2026, 12, 7), "2026-12-07/A", -45, -10.35]
    assert w[6][5:] == [1, None, None, 50, 0]
    assert w[7][5:] == [None, None, "do sprawdzenia: brak daty", None, None]
    assert "kr" in w[8][7]
    assert w[9][8:] == [1452.42, pytest.approx(92.05)]  # suma przepisana z kolumny człowieka
    wzory = _komorki(cel, wartosci=False)
    assert wzory[3][8] == "=ROUND(C4*F4,2)" and wzory[9][8] == "=SUM(I4:I9)"
    ws = openpyxl.load_workbook(cel).worksheets[0]
    assert ws["I3"].font.b and ws["I3"].fill.fgColor.rgb == ws["C3"].fill.fgColor.rgb
    assert {ws.cell(10, k).fill.fgColor.rgb for k in range(1, 11)} == {"00EEEEEE"}
    assert ws["F4"].number_format == "0.0000##" and ws.column_dimensions["H"].width >= 16
    assert "NIEPRZELICZONE" in tekst and "wiersz 8: brak daty" in tekst and "razem 1 452,42 zł" in tekst
    assert len(_komorki(wejscie / "koszty.xlsx")[3]) == 5
    assert not any("F/1" in u or "100" in u for u in nbp)


def test_kolumny_czlowieka_wypelniane_a_formuly_zostaja(mcp, wejscie, nbp):  # noqa: F811
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Data zakupu", "Kwota EUR", "Kurs", "Wartość zł", "Uwagi"])
    ws.append([date(2026, 12, 2), 10, None, "=B2*C2", "a"])
    ws.append([date(2026, 12, 4), 20, 4.99, "=B3*C3", "b"])
    wb.save(wejscie / "delegacja.xlsx")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "waluty_przelicz", lista="delegacja.xlsx", kwoty=[{"kolumna": "Kwota EUR", "do": "Wartość zł"}],
        data="Data zakupu", kolumny_kursu={"kurs": "Kurs"}, nazwa="delegacja gotowa",
    )  # fmt: skip
    assert not blad, tekst
    w = _komorki(praca.katalog_wynikow() / "delegacja gotowa.xlsx")
    assert w[0] == ["Data zakupu", "Kwota EUR", "Kurs", "Wartość zł", "Uwagi"]
    assert [x[2:4] for x in w[1:]] == [[4.4522, pytest.approx(44.522)], [4.3, 86]]
    assert "D2, D3" in tekst and "C3" in tekst


def test_csv_i_kwoty_ze_znakiem_waluty(mcp, wejscie, nbp):  # noqa: F811
    with (wejscie / "wydatki.csv").open("w", newline="", encoding="cp1250") as f:
        csv.writer(f, delimiter=";").writerows(
            [["Dzień", "Opis", "Suma"], ["2026-12-05", "Hotel", "1 200,50 €"], ["05.12.2026", "Taxi", "USD 30"]]
        )
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("waluty_przelicz", lista="wydatki.csv", kwoty=["Suma"], data="Dzień", ktory_kurs="z_dnia")
    assert not blad, tekst
    w = _komorki(praca.katalog_wynikow() / "wydatki - PLN.xlsx")
    assert [x[-1] for x in w[1:]] == [5282.2, 120]
    assert w[1][2] == 1200.5


def test_szybkie_pytanie_bez_pliku(mcp, wejscie, nbp):  # noqa: F811
    narzedzie, _, praca = mcp()
    dane = {"kolumny": ["Kwota", "Waluta"], "wiersze": [[250, "EUR"], [1000, "HUF"], [100, "MDL"]]}
    tekst, blad = narzedzie(
        "waluty_przelicz", dane=dane, kwoty=["Kwota"], data="2026-12-04", waluta="Waluta", ktory_kurs="z_dnia"
    )
    assert not blad, tekst
    assert "1 100,00 zł" in tekst and "10,99 zł" in tekst and "21,01 zł" in tekst and "2026-12-02/B" in tekst
    assert not list(praca.katalog_wynikow().iterdir())


def test_ze_zlotych_na_walute_i_miedzy_walutami(nbp):
    lista = kursy.seria.z_danych({"kolumny": ["Cena", "W"], "wiersze": [[440, "PLN"], [100, "USD"], [5, "EUR"]]})
    p = kursy.policz(lista, lista.wiersze, ["Cena"], "2026-12-04", "W", na="EUR", ktory=kursy.Z_DNIA)
    assert [x.wyniki[0] for x in p] == [Decimal("100.00"), Decimal("90.91"), Decimal("5.00")]


def test_ze_zlotych_w_pliku_dzieli_przez_kurs(mcp, wejscie, nbp):  # noqa: F811
    wb = openpyxl.Workbook()
    wb.active.append(["Towar", "Cena zł"])
    wb.active.append(["Stół", 880])
    wb.save(wejscie / "cennik.xlsx")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "waluty_przelicz", lista="cennik.xlsx", kwoty=[{"kolumna": "Cena zł", "do": "Cena EUR"}], data="2026-12-04",
        na="EUR", ktory_kurs="z_dnia",
    )  # fmt: skip
    assert not blad, tekst
    w = _komorki(praca.katalog_wynikow() / "cennik - EUR.xlsx", wartosci=False)
    assert w[1][-1] == "=ROUND(B2/C2,2)"
    assert _komorki(praca.katalog_wynikow() / "cennik - EUR.xlsx")[1][-1] == 200


@pytest.mark.parametrize(
    ("teraz", "dzien", "jest"),
    [
        (date(2026, 12, 8), date(2026, 12, 9), False),  # dzisiejszej tabeli jeszcze nie ma
        (date(2026, 12, 6), date(2026, 12, 7), True),  # w niedzielę wiadomo, że obowiązuje piątek
        (date(2026, 12, 6), date(2026, 12, 8), False),  # poniedziałek dopiero będzie
        (date(2026, 12, 21), date(2027, 3, 1), False),
        (date(2026, 12, 21), date(1999, 3, 1), False),
    ],
)
def test_kurs_ktorego_jeszcze_nie_ma(nbp, monkeypatch, teraz, dzien, jest):
    monkeypatch.setattr(kursy, "dzis", lambda: teraz)
    monkeypatch.setitem(A, "eur", {d: x for d, x in A["eur"].items() if d < teraz.isoformat()})
    lista = kursy.seria.z_danych({"kolumny": ["D", "K"], "wiersze": [[dzien.isoformat(), 1], ["2026-12-02", 1]]})
    p = kursy.policz(lista, lista.wiersze, ["K"], "D", "EUR")
    assert (p[0].kurs is not None) is jest and bool(p[0].problem) is not jest
    assert p[1].kurs.wartosc == Decimal("4.4522")


def test_stara_data_nie_ciagnie_wszystkich_lat(nbp):
    okna = kursy._okna([date(2005, 1, 3), date(2026, 12, 1), date(2026, 1, 5), date(2024, 5, 5)])
    assert len(okna) == 3 and all((b - a).days <= 367 for a, b in okna)


@pytest.mark.parametrize(
    ("zmiana", "fragment"),
    [
        ({"waluta": ""}, "w jakiej walucie"),
        ({"waluta": "Kolor czerwony"}, "ani kod"),
        ({"waluta": "XYZ"}, "nie ogłasza kursu XYZ"),
        ({"data": "Termin"}, "nie ma kolumny „Termin”"),
        ({"kwoty": ["Brutto"]}, "nie ma kolumny Brutto"),
        ({"kwoty": [{"kolumna": "Kwota", "do": "Kwota"}]}, "osobnych kolumn"),
        ({"na": "korony"}, "kod waluty"),
        ({"dane": None}, "jedno z dwóch"),
    ],
)
def test_bledy_mowia_co_dalej(mcp, wejscie, nbp, zmiana, fragment):  # noqa: F811
    narzedzie, _, _ = mcp()
    dane = {"kolumny": ["Data", "Kwota"], "wiersze": [["2026-12-02", 5]]}
    arg = {"dane": dane, "kwoty": ["Kwota"], "data": "Data", "waluta": "EUR"} | zmiana
    tekst, blad = narzedzie("waluty_przelicz", **{k: v for k, v in arg.items() if v is not None})
    assert blad and fragment in tekst


def test_dwie_waluty_przy_jednej_kwocie_nie_sa_zgadywane(nbp):
    lista = kursy.seria.z_danych({"kolumny": ["K", "W"], "wiersze": [["10 €", "USD"], ["abc", "EUR"], [1, "EUR"]]})
    p = kursy.policz(lista, lista.wiersze, ["K"], "2026-12-04", "W")
    assert "EUR, USD" in p[0].problem and "nie kwota" in p[1].problem and not p[2].problem


def test_nbp_nie_odpowiada(monkeypatch):
    def urlopen(url, timeout=0):
        raise urllib.error.URLError("brak sieci")

    monkeypatch.setattr(kursy.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(kursy.time, "sleep", lambda s: None)
    with pytest.raises(BladPamieci, match="nie łączę się z NBP"):
        kursy.pobierz("EUR", [date(2026, 12, 1)])


def test_nowe_kolumny_omijaja_to_co_stoi_obok(mcp, wejscie, nbp):  # noqa: F811
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Data", "Kwota EUR"])
    ws.append([date(2026, 12, 2), 10])
    ws["E2"] = "notatka"
    ws.column_dimensions.group("C", "H", hidden=False)
    wb.save(wejscie / "x.xlsx")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("waluty_przelicz", lista="x.xlsx", kwoty=["Kwota EUR"], data="Data")
    assert not blad, tekst
    w = _komorki(praca.katalog_wynikow() / "x - PLN.xlsx")
    assert w[1][4] == "notatka" and w[0][5:] == ["Kurs NBP", "Data kursu", "Tabela NBP", "Kwota EUR PLN"]
