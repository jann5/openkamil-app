"""Kolumny, które wynikają z innych, mają w arkuszu wzór: rozpoznanie na liczbach, xlsx_utworz i kontrola gotowego pliku."""

import json
import re
import time
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from openkamil import wzory_kolumn as wk
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401


def _d(*wiersze):
    return [[Decimal(str(v)) if isinstance(v, int | float) else v for v in w] for w in wiersze]


def _wzory(dane, szer=None):
    return {
        w.kolumna: w.formula(max(w.od, 1), 2, len(dane) + 1)
        for w, zle in wk.rozpoznaj(dane, szer or len(dane[0]))
        if not zle
    }


@pytest.mark.parametrize(
    ("dane", "formuly"),
    [
        (_d(["Ola", 8, 35, 280], ["Jan", 6, 35, 210], ["Ewa", 7, 35, 245]), {3: "=B3*C3"}),
        (_d(["a", 3, 9.99, 29.97], ["b", 7, 4.5, 31.5]), {3: "=B3*C3"}),
        (_d(["a", 33.33, 1.23, 41.0], ["b", 19.99, 1.23, 24.59], ["c", 7.77, 1.08, 8.39]), {3: "=ROUND(B3*C3,2)"}),
        (_d(["a", 100, 23, 23], ["b", 250, 8, 20], ["c", 80, 5, 4]), {3: "=B3*C3/100"}),
        (
            _d(["a", 100, 23, 123], ["b", 250.5, 57.62, 308.12], ["c", 81.3, 18.7, 100], ["d", 12, 2.76, 14.76]),
            {2: "=ROUND(B3*0.23,2)", 3: "=B3+C3"},
        ),
        (_d(["I", 900, 340, 560], ["II", 1210, 815, 395], ["III", 777, 801, -24]), {3: "=B3-C3"}),
        (_d(["a", 5, 9, 4, 18], ["b", 7, 2, 11, 20], ["c", 6, 3, 8, 17]), {4: "=SUM(B3:D3)"}),
        (_d(["a", 1000, 50, 950], ["b", 870, 250, 1570], ["c", 0, 300, 1270], ["d", 410, 90, 1590]), {3: "=D2+B3-C3"}),
        (_d(["a", 200, 0.1, 180], ["b", 340, 0.25, 255], ["c", 99, 0.05, 94.05]), {3: "=B3*(1-C3)"}),
        (_d(["a", 300, 30], ["b", 520, 52], ["c", 180, 18]), {2: "=B3*0.1"}),
        (_d(["a", 310, 31], ["b", 525, 52.5], ["c", 165, 16.5]), {2: "=B3*0.1"}),
        (_d(["a", 1200, 6, 200], ["b", 910, 7, 130], ["c", 555, 5, 111]), {3: "=B3/C3"}),
    ],
)
def test_wzor_daje_te_same_liczby(dane, formuly):
    assert _wzory(dane) == formuly


@pytest.mark.parametrize(
    "dane",
    [
        _d([1, "Ola", 10], [2, "Jan", 20], [3, "Ewa", 30]),  # numer porządkowy niczego nie wylicza
        _d(["a", 12, 12], ["b", 7, 7], ["c", 31, 31]),
        _d(["a", 1, 0, 1], ["b", 0, 1, 1], ["c", 1, 0, 1]),
        _d(["a", 5, 3, 700], ["b", 8, 2, 650], ["c", 4, 9, 812]),
        _d(["a", 2026, 11, 2], ["b", 2026, 12, 9], ["c", 2027, 1, 5]),
        _d(["a", "x", 5, 5], ["b", 3, 5, 15], ["c", 4, 5, 20]),  # tekst wśród liczb
        _d(["a", 0, 0, 0], ["b", 0, 0, 0], ["c", 0, 0, 0]),
    ],
)
def test_bez_wymyslonych_zaleznosci(dane):
    assert _wzory(dane) == {}


def test_jeden_wiersz_niezgodny_to_uwaga_a_nie_wzor():
    dane = _d(*[[f"o{i}", 3 + i, 40 + i % 3, (3 + i) * (40 + i % 3)] for i in range(8)])
    dane[4][3] += 60
    [(w, zle)] = wk.rozpoznaj(dane, 4)
    assert w.formula(0, 2, 9) == "=B2*C2" and zle == [4]


GODZINY = [["Ola", "8", "35", "280"], ["Jan", "6", "35", "210"], ["Ewa", "7", "35", "245"]]
KOL = ["Osoba", "Godziny", "Stawka (zł)", "Do wypłaty (zł)"]


def test_kwoty_przy_osobach_licza_sie_same(mcp):  # noqa: F811
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "xlsx_utworz",
        nazwa="Wypłaty",
        arkusze=[{"nazwa": "Wypłaty", "kolumny": KOL, "wiersze": GODZINY, "sumy": KOL[1::2]}],
    )
    assert not blad and "„Do wypłaty (zł)” = „Godziny” × „Stawka (zł)”" in tekst and "735,00" in tekst
    assert "wpisane na stałe" not in tekst
    ws, wv = load_workbook(praca.pliki[-1])["Wypłaty"], load_workbook(praca.pliki[-1], data_only=True)["Wypłaty"]
    assert [ws[f"D{i}"].value for i in range(2, 6)] == ["=B2*C2", "=B3*C3", "=B4*C4", "=SUM(D2:D4)"]
    assert [wv[f"D{i}"].value for i in range(2, 6)] == [280, 210, 245, 735]


def test_wzor_od_modelu_liczy_program(mcp):  # noqa: F811
    narzedzie, _, praca = mcp()
    kolumny = ["Usługa", "Netto", "VAT", "Brutto", "Od", "Do", "Dni"]
    wiersze = [
        ["A", "33.33", "23%", "", "2026-11-02", "2026-11-12", ""],
        ["B", "10", "8%", "99", "2026-12-30", "2027-01-02", ""],
    ]
    tekst, blad = narzedzie(
        "xlsx_utworz",
        nazwa="Wycena",
        arkusze=[
            {
                "nazwa": "Wycena",
                "kolumny": kolumny,
                "wiersze": wiersze,
                "sumy": ["Netto", "Brutto"],
                "wzory": [
                    {"kolumna": "Brutto", "wzor": "ROUND([netto]*(1+[VAT]),2)"},
                    {"kolumna": "Dni", "wzor": "=[Do]-[Od]"},
                ],
            }
        ],
    )
    assert not blad, tekst
    assert "51,80" in tekst  # 41,00 + 10,80
    assert "D3: 10,8, podane 99" in tekst
    wv = load_workbook(praca.pliki[-1], data_only=True)["Wycena"]
    assert [wv["D2"].value, wv["D3"].value, wv["D4"].value] == [41, 10.8, 51.8]
    assert wv["C2"].value == 0.23 and wv["C2"].number_format == "0%"
    assert [wv["G2"].value, wv["G3"].value, wv["G2"].number_format] == [10, 3, "0"]


def test_termin_z_daty_zostaje_data(mcp):  # noqa: F811
    from datetime import datetime

    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "xlsx_utworz",
        nazwa="Terminy",
        arkusze=[
            {
                "nazwa": "T",
                "kolumny": ["Faktura", "Wystawiona", "Płatna do"],
                "wiersze": [["1", "2026-12-20", ""], ["2", "2026-12-22", ""]],
                "wzory": [{"kolumna": "Płatna do", "wzor": "[Wystawiona]+14"}],
            }
        ],
    )
    assert not blad, tekst
    assert load_workbook(praca.pliki[-1], data_only=True)["T"]["C2"].value == datetime(2027, 1, 3)


@pytest.mark.parametrize(
    ("kolumna", "wzor", "ma_byc"),
    [
        ("Do wypłaty (zł)", "[Godziny]*[Płaca]", "nie ma kolumny „Płaca”"),
        ("Wypłata", "[Godziny]*2", "nie ma kolumny „Wypłata”"),
        ("Do wypłaty (zł)", 'HYPERLINK("http://x",[Godziny])', "HYPERLINK"),
        ("Do wypłaty (zł)", 'WEBSERVICE("http://x"&[Osoba])', "WEBSERVICE"),
        ("Do wypłaty (zł)", "[Godziny]*1,23", "1.23"),
        ("Do wypłaty (zł)", "[Do wypłaty (zł)]*2", "sama z siebie"),
        ("Do wypłaty (zł)", "2*3", "nie ma żadnej kolumny"),
        ("Do wypłaty (zł)", "([Godziny]*2", "nawiasu"),
        ("Do wypłaty (zł)", "Inny!A1*[Godziny]", "nieznane"),
    ],
)
def test_zly_wzor_mowi_co_poprawic(kolumna, wzor, ma_byc):
    with pytest.raises(BladPamieci, match=re.escape(ma_byc)):
        wk.z_tekstu(kolumna, wzor, KOL)


def test_wzory_w_petli():
    with pytest.raises(BladPamieci, match="nawzajem"):
        wk.w_kolejnosci(
            [wk.z_tekstu("B", "[C]+1", ["A", "B", "C"]), wk.z_tekstu("C", "[B]+1", ["A", "B", "C"])], ["A", "B", "C"]
        )


def _plik(p, *wiersze, tytul="Wypłaty grudzień"):
    wb = Workbook()
    ws = wb.active
    ws.title = tytul
    for w in wiersze:
        ws.append(w)
    wb.save(p)
    return p


RECZNY = (["Wypłaty"], [], KOL, ["Ola", 8, 35, 280], ["Jan", 6, 35, 210], ["Ewa", 7, 35, 245], ["Razem", 21, None, 735])


def test_plik_z_programu_dostaje_gotowa_poprawke(mcp, wejscie):  # noqa: F811
    """Podpowiedziane zmiany wstawiają wzory, wartości zostają, a po poprawce uwagi już nie ma."""
    plik = _plik(wejscie / "wyplaty.xlsx", *RECZNY)
    [u] = wk.uwagi(plik, [])
    zmiany = json.loads(re.search(r"(\[\{.*\}\])", u)[1])
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie("plik_zmien", nazwa="wyplaty.xlsx", zmiany=zmiany)
    assert not blad, tekst
    ws, wv = (load_workbook(praca.pliki[-1], data_only=x).active for x in (False, True))
    assert [ws[f"D{i}"].value for i in range(4, 8)] == ["=B4*C4", "=B5*C5", "=B6*C6", "=SUM(D4:D6)"]
    assert ws["B7"].value == "=SUM(B4:B6)" and [wv[f"D{i}"].value for i in range(4, 8)] == [280, 210, 245, 735]
    assert wk.uwagi(praca.pliki[-1], []) == []


def test_kolumna_ktora_czlowiek_mial_juz_jako_liczby(tmp_path):
    czlowieka = _plik(tmp_path / "dane.xlsx", KOL, *RECZNY[3:6])
    (tmp_path / "dane.csv").write_text(";".join(KOL) + "\nOla;8;35;280\n")
    gotowy = _plik(tmp_path / "gotowe.xlsx", KOL, *RECZNY[3:6])
    assert wk.uwagi(gotowy, []) and wk.uwagi(gotowy, [czlowieka]) == [] == wk.uwagi(gotowy, [tmp_path / "dane.csv"])


def test_pomylka_w_jednym_wierszu(tmp_path):
    dane = [[f"os. {i}", 3 + i, 40 + i % 3, (3 + i) * (40 + i % 3)] for i in range(9)]
    dane[4][3] = 111
    [u] = wk.uwagi(_plik(tmp_path / "a.xlsx", KOL, *dane), [])
    assert "D6: jest 111" in u and "D5" not in u and "plik_zmien" not in u


def test_reczny_wiersz_razem_w_wierszach(mcp):  # noqa: F811
    narzedzie, _, praca = mcp()
    wiersze = [*GODZINY, ["Razem", "21", "", "735"]]
    tekst, blad = narzedzie("xlsx_utworz", nazwa="W", arkusze=[{"nazwa": "W", "kolumny": KOL, "wiersze": wiersze}])
    assert not blad, tekst
    ws = load_workbook(praca.pliki[-1])["W"]
    assert [ws["B5"].value, ws["C5"].value, ws["D5"].value, ws["D4"].value] == [
        "=SUM(B2:B4)",
        None,
        "=SUM(D2:D4)",
        "=B4*C4",
    ]


def test_szeroki_i_dlugi_arkusz_nie_zatrzymuje():
    import random

    r = random.Random(1)  # noqa: S311
    dane = _d(*[[f"w{i}", *(r.randint(10, 9999) / 7 for _ in range(14))] for i in range(3000)])
    start = time.monotonic()
    assert _wzory(dane) == {} and time.monotonic() - start < 8


def test_kwoty_przepisane_z_pliku_czlowieka_zostaja(mcp, wejscie):  # noqa: F811
    """Kolumna „do wypłaty (zł)” była już w pliku człowieka: to jego liczby, więc nie zamieniamy ich na wzór."""
    _plik(wejscie / "dane.xlsx", [x.lower() for x in KOL], *RECZNY[3:6])
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie("xlsx_utworz", nazwa="W", arkusze=[{"nazwa": "W", "kolumny": KOL, "wiersze": GODZINY}])
    assert not blad and "wzory" not in tekst and "wpisane na stałe" not in tekst
    assert load_workbook(praca.pliki[-1])["W"]["D2"].value == 280


# --- liczby z dokumentu obok policzonych ------------------------------------------------------------------------------
SKAN = ["Lp.", "Nazwa", "Ilość", "Cena zł", "Wartość ze skanu", "Ilość × cena", "Różnica"]
SPIS = [
    ["1", "Wkręty", "118", "14.20", "1675.60"],
    ["2", "Taśma", "36", "7.90", "284.40"],
    ["3", "Klej", "9", "21.35", "192.15"],
]


def test_wartosc_z_dokumentu_zostaje_liczba_gdy_obok_jest_policzona(mcp):  # noqa: F811
    """Wzór w obu kolumnach skasowałby liczbę z dokumentu, a „Różnica” byłaby zawsze zerem."""
    narzedzie, _, praca = mcp()
    wzory = [
        {"kolumna": "Ilość × cena", "wzor": "ROUND([Cena zł]*[Ilość],2)"},
        {"kolumna": "Różnica", "wzor": "[Wartość ze skanu]-[Ilość × cena]"},
    ]
    arkusz = {"nazwa": "Spis", "kolumny": SKAN, "wiersze": [[*w, "", ""] for w in SPIS], "wzory": wzory}
    tekst, blad = narzedzie("xlsx_utworz", nazwa="Spis", arkusze=[arkusz])
    assert not blad and "liczby dane do porównania z kolumną obok: Wartość ze skanu" in tekst, tekst
    ws = load_workbook(praca.pliki[-1]).active
    assert [ws[f"E{i}"].value for i in (2, 3, 4)] == [1675.6, 284.4, 192.15] and ws["F2"].value == "=ROUND(D2*C2,2)"
    assert wk.uwagi(praca.pliki[-1], []) == []


@pytest.mark.parametrize("obok", ["=C{0}*D{0}", None])
def test_gotowy_plik_nie_dostaje_rady_zeby_skasowac_dane(tmp_path, obok):
    wiersze = [[int(w[0]), w[1], *(float(x) for x in w[2:])] for w in SPIS]
    p = _plik(tmp_path / "a.xlsx", SKAN[:6], *([*w, w[2] * w[3]] for w in wiersze))
    if obok:
        wb = load_workbook(p)
        for i in (2, 3, 4):
            wb.active[f"F{i}"] = obok.format(i)
        wb.save(p)
        from openkamil import arkusz_wyniki

        arkusz_wyniki.przelicz(p)
    assert not any("Wartość ze skanu" in u for u in wk.uwagi(p, []))


def test_jedno_wyliczenie_obok_innego_dalej_ma_wzor():
    """Suma i iloczyn z tych samych kolumn to dwa różne wyliczenia, więc oba się liczą."""
    kol = ["Ilość", "Cena", "Suma", "Iloczyn", "Cena razy ilość"]
    suma, iloczyn, drugi = (
        wk.z_tekstu(k, x, kol)
        for k, x in (("Suma", "[Ilość]+[Cena]"), ("Iloczyn", "[Ilość]*[Cena]"), (kol[4], "ROUND([Cena]*[Ilość],2)"))
    )
    assert wk.porownane([suma, iloczyn]) == set() and wk.porownane([suma, iloczyn], [drugi]) == {3}
