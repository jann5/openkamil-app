"""Porównanie dwóch list: zmiany, nowe i brakujące pozycje, różny zapis numerów, nowe ceny w starym pliku."""

import csv
from datetime import date

import openpyxl
import pytest

from openkamil import porownanie as por
from openkamil import seria
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików


def _xlsx(plik, wiersze, formaty=None, nazwa="Cennik", ukryj=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = nazwa
    for w in wiersze:
        ws.append(w)
    for kolumna, f in (formaty or {}).items():
        for k in ws[kolumna]:
            k.number_format = f
    for w in ukryj:
        ws.row_dimensions[w].hidden = True
    wb.save(plik)


def _arkusze(plik):
    wb = openpyxl.load_workbook(plik, data_only=True)
    return {ws.title: [list(w) for w in ws.iter_rows(values_only=True)] for ws in wb}


@pytest.fixture
def cenniki(wejscie):  # noqa: F811
    _xlsx(
        wejscie / "nasz cennik.xlsx",
        [
            ["Cennik hurtowni, ważny od 01.01.2026"],
            [],
            ["Kod", "Nazwa towaru", "Cena netto", "VAT", "Cena brutto"],
            ["ŚRUBY"],
            ["SR-001", "Śruba M8", 1.2, 0.23, "=ROUND(C5*(1+D5),2)"],
            ["SR-002", "Śruba M10", 2, 0.23, "=ROUND(C6*(1+D6),2)"],
            ["NARZĘDZIA"],
            [123, "Młotek", 40, 0.23, "=ROUND(C8*(1+D8),2)"],
            ["KL-9", "Klucz płaski", 15.5, 0.23, "=ROUND(C9*(1+D9),2)"],
            ["ST-1", "Stary towar", 9, 0.23, "=ROUND(C10*(1+D10),2)"],
        ],
        {"C": '#,##0.00 "zł"', "D": "0%"},
    )
    with (wejscie / "dostawca 2026.csv").open("w", newline="", encoding="cp1250") as f:
        csv.writer(f, delimiter=";").writerows(
            [
                ["Symbol", "Nazwa", "Cena"],
                ["SR 001", "Śruba M8", "1,32 zł"],
                ["SR-002", "Śruba M10", "2,00"],
                ["00123", "Młotek", "36,00"],
                ["KL-9", "Klucz płaski", "1 550,00"],
                ["NW-1", "Nowość", "7,00"],
            ]
        )


KLUCZ = [{"stara": "Kod", "nowa": "Symbol"}]
CENA = [{"stara": "Cena netto", "nowa": "Cena"}]


def test_nowy_cennik_dostawcy(mcp, cenniki):  # noqa: F811
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "listy_porownaj",
        stara="nasz cennik.xlsx",
        nowa="dostawca 2026.csv",
        klucz=KLUCZ,
        porownaj=CENA,
        nazwa="co podrożało",
    )
    assert not blad, tekst
    assert "na obu listach 4, zmienione 3, doszło 1, znikło 1" in tekst
    assert "w górę 2, w dół 1" in tekst and "-10,0%" in tekst and "ta sama jednostka" in tekst
    a = _arkusze(praca.katalog_wynikow() / "co podrożało.xlsx")
    assert list(a) == ["Zmiany", "Doszły", "Zniknęły", "Do sprawdzenia"]
    assert a["Zmiany"][0] == ["Symbol", "Nazwa", "Cena: było", "Cena: jest", "Cena: różnica", "Cena: zmiana %"]
    assert [w[0] for w in a["Zmiany"][1:]] == ["KL-9", "SR 001", "00123"]
    assert a["Zmiany"][2][2:] == [1.2, 1.32, pytest.approx(0.12), pytest.approx(0.1)]
    assert a["Doszły"][1] == ["NW-1", "Nowość", 7]
    assert a["Zniknęły"][1][0] == "ST-1"
    assert {w[0] for w in a["Do sprawdzenia"][1:]} == {"SR 001", "00123"}


def test_nowe_ceny_w_starym_pliku_z_policzonymi_formulami(mcp, cenniki, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp()
    przed = (wejscie / "nasz cennik.xlsx").read_bytes()
    tekst, blad = narzedzie(
        "listy_porownaj",
        stara="nasz cennik.xlsx",
        nowa="dostawca 2026.csv",
        klucz=KLUCZ,
        wpisz_do_starej=CENA,
        nazwa="zmiany",
    )
    assert not blad, tekst
    assert "(3 komórek)" in tekst and "Nowych pozycji (1) nie dopisałem" in tekst
    plik = praca.katalog_wynikow() / "nasz cennik.xlsx"
    w = _arkusze(plik)["Cennik"]
    assert [x[2] for x in w[4:6] + w[7:10]] == [1.32, 2, 36, 1550, 9]
    assert w[4][4] == 1.62 and w[7][4] == 44.28
    f = openpyxl.load_workbook(plik)["Cennik"]
    assert f["E5"].value.startswith("=ROUND") and f["C5"].number_format == '#,##0.00 "zł"'
    assert (wejscie / "nasz cennik.xlsx").read_bytes() == przed


def test_kolumny_z_formulami_nie_nadpisuje(mcp, cenniki):  # noqa: F811
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "listy_porownaj",
        stara="nasz cennik.xlsx",
        nowa="dostawca 2026.csv",
        klucz=KLUCZ,
        wpisz_do_starej=[{"stara": "Cena brutto", "nowa": "Cena"}],
        nazwa="zmiany",
    )
    assert not blad and "są formuły" in tekst and "drugiego pliku nie ma" in tekst
    assert [x.name for x in praca.pliki] == ["zmiany.xlsx"]


def test_lista_osob_po_dwoch_kolumnach_i_datach(mcp, wejscie):  # noqa: F811
    k = ["Imię", "Nazwisko", "Stanowisko", "Telefon", "Umowa do"]
    _xlsx(
        wejscie / "listopad.xlsx",
        [k, ["Ewa", "Wzorcowa", "kasjer", 600100200, date(2026, 12, 31)], ["Jan", "Próbny", "magazynier", 1, None],
         ["Ewa", "Przykładowa", "kierownik", 600100300, date(2027, 1, 31)]],
    )  # fmt: skip
    _xlsx(
        wejscie / "grudzień.xlsx",
        [k, ["Ewa", "Przykładowa", "Kierownik", 600100300, "2027-01-31"],
         ["ewa", "wzorcowa", "starszy kasjer", 600100299, "30.06.2027"], ["Ola", "Nowa", "kasjer", 2, None]],
    )  # fmt: skip
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "listy_porownaj", stara="listopad.xlsx", nowa="grudzień.xlsx", klucz=["Imię", "Nazwisko"], nazwa="kadry"
    )
    assert not blad, tekst
    assert "na obu listach 2, zmienione 1, doszło 1, znikło 1" in tekst
    zmiany = _arkusze(praca.katalog_wynikow() / "kadry.xlsx")["Zmiany"]
    assert not any("%" in str(x) for x in zmiany[0]), "telefon to nie kwota"
    assert zmiany[1][2:4] == ["kasjer", "starszy kasjer"]


def test_bez_zmian_i_wiersze_ukryte_filtrem(mcp, wejscie):  # noqa: F811
    dane = [["Symbol", "Stan"], ["A", 1], ["B", 2], ["Razem", 3]]
    _xlsx(wejscie / "a.xlsx", dane, ukryj=[3])
    _xlsx(wejscie / "b.xlsx", [["Symbol", "Stan"], ["B", 2.0], ["A", "1"], ["Razem", 4]])
    narzedzie, _, _ = mcp()
    tekst, blad = narzedzie("listy_porownaj", stara="a.xlsx", nowa="b.xlsx", klucz=["Symbol"], nazwa="c")
    assert not blad and "na obu listach 2, zmienione 0, doszło 0, znikło 0" in tekst


def test_powtorzona_pozycja_wraca_do_sprawdzenia(mcp, wejscie):  # noqa: F811
    _xlsx(wejscie / "a.xlsx", [["Symbol", "Cena"], ["A", 1], ["B", 2], ["C", 3]])
    _xlsx(wejscie / "b.xlsx", [["Symbol", "Cena"], ["A", 5], ["A", 6], ["B", 3], ["B", 3], ["C", 3]])
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("listy_porownaj", stara="a.xlsx", nowa="b.xlsx", klucz="Symbol".split(), nazwa="c")
    if blad:
        assert "drugą kolumnę" in tekst
    _xlsx(wejscie / "b.xlsx", [["Symbol", "Cena"], ["A", 5], ["A", 6], ["B", 3], ["C", 3], ["D", 1]])
    tekst, blad = narzedzie("listy_porownaj", stara="a.xlsx", nowa="b.xlsx", klucz=["Symbol"], nazwa="c")
    assert not blad and "Do sprawdzenia: 1" in tekst
    a = _arkusze(praca.katalog_wynikow() / "c.xlsx")
    assert a["Do sprawdzenia"][1][0].casefold() == "a" and [w[0] for w in a["Zmiany"][1:]] == ["B"]


@pytest.mark.parametrize(
    ("a", "b", "to_samo"),
    [
        ("AB-12", "ab 12", True),
        ("00123", "123", True),
        ("590 1234", "5901234", True),
        ("M8-10", "M810", False),
        ("M8x1.5", "M8x15", False),
        ("AB-1", "AB-11", False),
    ],
)
def test_ten_sam_numer_w_innym_zapisie(a, b, to_samo):
    assert (por._luzny((a.casefold(),)) == por._luzny((b.casefold(),))) is to_samo


def test_tekst_z_listy_nie_staje_sie_formula(mcp, wejscie):  # noqa: F811
    _xlsx(wejscie / "a.xlsx", [["Symbol", "Opis"], ["A", "stary"]])
    with (wejscie / "b.csv").open("w", newline="") as f:
        csv.writer(f).writerows([["Symbol", "Opis"], ["A", '=HYPERLINK("https://zly.example","kliknij")']])
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "listy_porownaj", stara="a.xlsx", nowa="b.csv", klucz=["Symbol"], wpisz_do_starej=["Opis"], nazwa="c"
    )
    assert not blad, tekst
    for plik in praca.pliki:
        wb = openpyxl.load_workbook(plik)
        assert not any(k.data_type == "f" for ws in wb for w in ws.iter_rows() for k in w)


@pytest.mark.parametrize(
    ("dane", "slowo"),
    [
        ({"klucz": ["Indeks"]}, "są: Kod, Nazwa towaru"),
        ({"klucz": [{"stara": "Kod", "nowa": "Nazwa"}], "porownaj": CENA}, "żadna pozycja"),
        ({"klucz": KLUCZ}, "wspólnych kolumn"),
        ({"klucz": KLUCZ, "porownaj": CENA, "nowa": "nasz cennik.xlsx"}, "dwa arkusze"),
        ({"klucz": KLUCZ, "porownaj": [{"nowa": "Cena"}]}, "stara"),
    ],
)
def test_bledy_mowia_co_poprawic(mcp, cenniki, dane, slowo):  # noqa: F811
    narzedzie, _, praca = mcp()
    arg = {"stara": "nasz cennik.xlsx", "nowa": "dostawca 2026.csv", "nazwa": "c", **dane}
    tekst, blad = narzedzie("listy_porownaj", **arg)
    assert blad and slowo in tekst, tekst
    assert not praca.pliki


def test_duze_listy_licza_sie_szybko(tmp_path):
    import time

    k = ["Symbol", "Nazwa", "Cena"]
    a = seria.z_danych({"kolumny": k, "wiersze": [[f"T-{i}", f"Towar {i}", i / 7] for i in range(1, 20001)]})
    b = seria.z_danych({"kolumny": k, "wiersze": [[f"T {i}", f"Towar {i}", i / 6] for i in range(1, 20001)]})
    t = time.monotonic()
    w = por.porownaj(a, b, por.pary("Symbol", "klucz"), [], [])
    por.zapisz(tmp_path / "x.xlsx", w, a, b)
    assert len(w.zmiany) == 20000 and time.monotonic() - t < 20


def test_arkusz_nie_ucina_tekstu_i_nie_styka_liczb_z_tekstem(tmp_path):
    from datetime import date

    from openpyxl import load_workbook

    from openkamil.porownanie import _Pisarz

    dlugi = "zgadza się tylko kwota; w przelewie nie ma numeru faktury ani znanej nazwy firmy"
    pis = _Pisarz(tmp_path / "a.xlsx")
    pis.arkusz(
        "Do sprawdzenia",
        ["Data", "Kwota", "Przelew", "Dlaczego"],
        [
            [(date(2026, 12, 16), "", {}), (1230.5, "1 230,50", {}), ("Jan", "Jan", {}), (dlugi, dlugi, {})],
            [(None, "", {}), (None, "", {}), ("5", "5", {}), ("krótko", "krótko", {"bg_color": "#FFEB9C"})],
        ],
    )
    pis.wb.close()
    ws = load_workbook(tmp_path / "a.xlsx").active
    assert [c.alignment.horizontal for c in ws[1]][:2] == ["right", "right"]
    assert ws["C1"].alignment.indent == ws["C2"].alignment.indent == 1
    assert ws["C1"].alignment.horizontal == ws["C2"].alignment.horizontal == "left"  # bez tego Excel pomija odstęp
    assert ws.column_dimensions["A"].width >= 12  # data bez tekstu nie zamienia się w „###”
    assert ws["D2"].alignment.wrap_text and ws["D2"].value == dlugi
    assert not ws["D3"].alignment.wrap_text
    assert ws["D3"].fill.fgColor.rgb == "FFFFEB9C"
    assert ws["C3"].value == "5" and ws["B2"].value == 1230.5
