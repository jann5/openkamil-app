"""Zapis dat, liczb, znak rozdzielający i kodowanie poprawionego pliku: tak jak w pliku człowieka."""

from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from openkamil import zapis_danych as zd
from openkamil import zmiany_arkusza, zmiany_csv
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401

PL, US = zd.Zalozenie(), zd.Zalozenie(False, ".")


def _csv(p: Path, tekst: str, kod: str = "utf-8") -> Path:
    p.write_bytes(tekst.encode(kod))
    return p


def _pary(tmp_path: Path, wzor: str, wynik: str, kod: str = "utf-8", kod2: str = "utf-8") -> tuple[Path, Path]:
    (tmp_path / "od").mkdir(exist_ok=True)
    return _csv(tmp_path / "od" / "wizyty.csv", wzor, kod), _csv(tmp_path / "wizyty.csv", wynik, kod2)


# --- jedna wartość


@pytest.mark.parametrize(
    ("tekst", "z", "klucz"),
    [
        ("2026-11-02", PL, ("d", date(2026, 11, 2), time(), "")),
        ("02.11.2026", PL, ("d", date(2026, 11, 2), time(), "")),
        ("2.11.26", PL, ("d", date(2026, 11, 2), time(), "")),
        ("11/02/2026", US, ("d", date(2026, 11, 2), time(), "")),
        ("2 listopada 2026", PL, ("d", date(2026, 11, 2), time(), "")),
        ("2 lis 2026 r.", PL, ("d", date(2026, 11, 2), time(), "")),
        ("Nov 2, 2026", US, ("d", date(2026, 11, 2), time(), "")),
        ("02-Nov-2026", US, ("d", date(2026, 11, 2), time(), "")),
        ("2026-11-02T08:30:00Z", PL, ("d", date(2026, 11, 2), time(8, 30), "Z")),
        ("11/2/2026 1:05 PM", US, ("d", date(2026, 11, 2), time(13, 5), "")),
        ("8:30", PL, ("t", time(8, 30), "")),
        ("1 200,50", PL, ("n", Decimal("1200.5"), "")),
        ("1.200,50 zł", PL, ("n", Decimal("1200.5"), "")),
        ("$1,200.50", US, ("n", Decimal("1200.5"), "")),
        ("(1,200.50)", US, ("n", Decimal("-1200.5"), "")),
        ("120,00-", PL, ("n", Decimal(-120), "")),
        ("23%", PL, ("n", Decimal(23), "%")),
        ("1.2E+3", US, ("n", Decimal(1200), "")),
        ("31.02.2026", PL, ("s",)),
        ("192.168.1.1", PL, ("s",)),
        ("PL61 1090", PL, ("s",)),
        ("", PL, ("",)),
    ],
)
def test_wartosc_nie_zalezy_od_zapisu(tekst, z, klucz):
    k = zd.odczytaj(tekst, z).klucz
    assert k == (("n", klucz[1].normalize(), klucz[2]) if klucz[0] == "n" else klucz)


@pytest.mark.parametrize(
    ("dane", "nowa", "ma_byc"),
    [
        (["2026-11-02", "2026-11-13"], date(2026, 12, 1), "2026-12-01"),
        (["02.11.2026", "13.11.2026"], date(2026, 12, 1), "01.12.2026"),
        (["2.11.2026", "13.11.2026"], date(2026, 12, 1), "1.12.2026"),
        (["11/02/2026", "11/13/2026"], date(2026, 12, 1), "12/01/2026"),
        (["2 listopada 2026", "13 listopada 2026"], date(2026, 12, 1), "1 grudnia 2026"),
        (["Nov 2, 2026", "Nov 13, 2026"], date(2026, 12, 1), "Dec 1, 2026"),
        (["11/2/2026 1:05 PM", "11/13/2026 9:00 AM"], datetime(2026, 12, 1, 0, 30), "12/1/2026 12:30 AM"),
        (["1 200,50", "80,00"], Decimal("1234567.8"), "1 234 567,80"),
        (["1,200.50", "80.00"], Decimal("1234567.8"), "1,234,567.80"),
        (["1200.5", "80.25"], Decimal("3000.75"), "3000.75"),
        (["$1,200.50", "$80.00"], Decimal("-3000"), "-$3,000.00"),
        (["1.200,50 zł", "80,00 zł"], Decimal("3000"), "3.000,00 zł"),
        (["(80.00)", "1,200.00"], Decimal("-3000"), "(3,000.00)"),
        (["80,00-", "1200,00"], Decimal("-3000"), "3000,00-"),
        (["007", "012"], Decimal(5), "005"),
    ],
)
def test_nowa_wartosc_ma_zapis_kolumny(dane, nowa, ma_byc):
    k = zd.kolumna(dane)
    assert k.pewna and k.zapisz(zd.Pole(nowa, "").klucz) == ma_byc


# --- CSV

WIZYTY = "id;data;klient;kwota\n" + "".join(f"{n};2026-11-{n:02};Klient {n};{n}00,50\n" for n in range(1, 21))


def test_daty_zmienione_przy_okazji(tmp_path):
    """Poprawione jedno pole, a wszystkie daty w innym zapisie i ze znacznikiem na początku pliku."""
    wynik = WIZYTY.replace("Klient 3", "Klient Nowy")
    for n in range(1, 21):
        wynik = wynik.replace(f"2026-11-{n:02}", f"{n:02}.11.2026")
    wzor, plik = _pary(tmp_path, WIZYTY, wynik, "utf-8", "utf-8-sig")
    [u] = zd.uwagi(plik, [wzor])
    assert "„2026-11-01” → „01.11.2026” (miejsc: 20)" in u and '[{"zapis_z": "wizyty.csv"}]' in u and "BOM" in u
    zd.przywroc(plik, wzor, plik)
    assert plik.read_text() == WIZYTY.replace("Klient 3", "Klient Nowy")
    assert zd.uwagi(plik, [wzor]) == []


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("02.11.2026", "2026-11-02"),
        ("11/02/2026", "2026-11-02"),
        ("2 listopada 2026", "02.11.2026"),
        ("Nov 2, 2026", "2026-11-02"),
        ("2026-11-02", "2026-11-02 00:00:00"),
        ("1 200,50", "1200.5"),
        ("1,200.50", "1200.5"),
        ("1200.50", "1200,5"),
        ("$1,200.50", "1200.5"),
        ("00123", "123"),
        ("600 700 800", "600700800"),
        ("08:30", "08:30:00"),
    ],
)
def test_powrot_do_zapisu_czlowieka(tmp_path, a, b):
    glowa = "nazwa\tco\topis\n"
    wzor, plik = _pary(tmp_path, f"{glowa}Ala\t{a}\tx\nOla\t\ty\n", f"{glowa}Ola\t\ty\nAla\t{b}\tx\nEla\t{b}\tz\n")
    assert zd.uwagi(plik, [wzor])
    zd.przywroc(plik, wzor, plik)
    assert plik.read_text() == f"{glowa}Ola\t\ty\nAla\t{a}\tx\nEla\t{a}\tz\n"


def test_znak_cudzyslowy_kodowanie_i_puste(tmp_path):
    a = '"nazwa";"ile";"uwagi"\r\n"Śruba";"1,50";""\r\n"Łata";"2,00";"ąę"\r\n'
    b = "nazwa,ile,uwagi\nŚruba,1.5,NaN\nŁata,2.0,ąę\nŻerdź,3.25,\n"
    wzor, plik = _pary(tmp_path, a, b, "cp1250")
    [u] = zd.uwagi(plik, [wzor])
    assert "średnik → przecinek" in u and "Windows-1250 → UTF-8" in u and "puste pole → „NaN”" in u
    zd.przywroc(plik, wzor, plik)
    assert plik.read_bytes().decode("cp1250") == a + '"Żerdź";"3,25";""\r\n'


def test_znak_spoza_kodowania_czlowieka(tmp_path):
    wzor, plik = _pary(tmp_path, "imię;x\nŁucja;1\nŻaneta;2\n", "imię;x\nŁucja;1\nŻaneta;2\nДарья;3\n", "cp1250")
    _, uwagi = zd.przywroc(plik, wzor, plik)
    assert "UTF-8" in uwagi[0] and "Дарья" in plik.read_text("utf-8-sig")


def test_wycinek_tytul_i_zmieniona_nazwa_kolumny(tmp_path):
    a = "Wyciąg za listopad\n\nData;Kwota;Opis\n" + "".join(f"2026-11-{n:02};{n},00;zakup {n}\n" for n in range(1, 21))
    b = "Data operacji;Kwota;Opis\n03.11.2026;3.0;zakup 3\n04.11.2026;4.0;zakup 4\n"
    wzor, plik = _pary(tmp_path, a, b)
    zd.przywroc(plik, wzor, plik)
    assert plik.read_text() == "Data operacji;Kwota;Opis\n2026-11-03;3,00;zakup 3\n2026-11-04;4,00;zakup 4\n"


def test_bez_falszywych_alarmow(tmp_path):
    wzor, plik = _pary(tmp_path, WIZYTY, WIZYTY)
    assert zd.uwagi(plik, [wzor]) == []
    # nowe wartości w tym samym zapisie, inna kolejność, dodatkowa kolumna
    linie = WIZYTY.splitlines()
    nowe = [linie[0] + ";status", *(x + ";ok" for x in reversed(linie[1:])), "21;2026-12-01;Klient 21;75,00;ok"]
    plik.write_text("\n".join(nowe) + "\n")
    assert zd.uwagi(plik, [wzor]) == []
    # inna tabela z takimi samymi nazwami kolumn
    plik.write_text("id;data;klient;kwota\n" + "".join(f"9{n};0{n}.01.2025;Firma {n};{n}.25\n" for n in range(1, 9)))
    assert zd.uwagi(plik, [wzor]) == []
    with pytest.raises(BladPamieci, match="nie ta sama tabela"):
        zd.przywroc(plik, wzor, plik)
    # czysty tekst bez polskich liter: znacznik kodowania niczego nie zmienia, inna waluta to inna treść
    wzor, plik = _pary(tmp_path, "a;b\nx;10 zł\ny;20 zł\n", "a;b\nx;10 zł\ny;20 zł\nz;5 EUR\n")
    assert zd.uwagi(plik, [wzor]) == []


def test_utracona_godzina_zostaje_i_jest_powiedziana(tmp_path):
    a = "k;kiedy\n" + "".join(f"{n};2026-11-0{n} 08:30\n" for n in range(1, 6))
    b = "k;kiedy\n" + "".join(f"{n};2026-11-0{n}\n" for n in range(1, 6))
    wzor, plik = _pary(tmp_path, a, b)
    try:
        _, uwagi = zd.przywroc(plik, wzor, plik)
    except BladPamieci:
        return
    assert "5 miejscach" in uwagi[0] and plik.read_text() == b


# --- Excel


def _excel(p: Path, kolumny: list[str], wiersze: list[list], formaty: list[str]) -> Path:
    p.parent.mkdir(exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.append(kolumny)
    for w in wiersze:
        ws.append(w)
        for k, f in enumerate(formaty, 1):
            ws.cell(ws.max_row, k).number_format = f
    wb.save(p)
    return p


def test_excel_format_i_typ(tmp_path):
    dni = [datetime(2026, 11, n) for n in range(1, 11)]
    wzor = _excel(
        tmp_path / "od" / "a.xlsx",
        ["Data", "Kwota", "Kod"],
        [[d, d.day + 0.5, f"0{d.day}"] for d in dni],
        ["yyyy-mm-dd", "#,##0.00", "@"],
    )
    plik = _excel(
        tmp_path / "a.xlsx",
        ["Data", "Kwota", "Kod"],
        [[f"{d:%d.%m.%Y}" if d.day % 2 else d, d.day + 0.5, d.day] for d in dni],
        ["dd/mm/yyyy", "General", "General"],
    )
    [u] = zd.uwagi(plik, [wzor])
    assert "kolumna „Data” w arkuszu „Sheet”" in u and "(miejsc: 10)" in u and "„Kwota”" in u and "„Kod”" in u
    zd.przywroc(plik, wzor, plik)
    ws = load_workbook(plik).active
    assert [c.value for c in ws["A"][1:]] == dni and {c.number_format for c in ws["A"][1:]} == {"yyyy-mm-dd"}
    assert {c.number_format for c in ws["B"][1:]} == {"#,##0.00"} and ws["C2"].value == "01"
    assert zd.uwagi(plik, [wzor]) == []


def test_excel_nowy_raport_to_nie_ten_sam_plik(tmp_path):
    wzor = _excel(tmp_path / "od" / "a.xlsx", ["Data", "Ile"], [[date(2026, 11, n), n] for n in range(1, 29)], ["@"])
    plik = _excel(tmp_path / "r.xlsx", ["Data", "Ile"], [["01.11.2026", 1], ["02.11.2026", 2]], ["General"])
    assert zd.uwagi(plik, [wzor]) == []


def test_excel_wartosc_w_kolumnie_z_tekstem(tmp_path):
    p = _excel(
        tmp_path / "a.xlsx",
        ["Data", "Kwota"],
        [["02.11.2026", "1 200,50"], ["13.11.2026", "80,00"]],
        ["General", "General"],
    )
    zmiany_arkusza.zmien(
        p,
        p,
        [
            {"komorki": "A2", "wartosc": "2026-12-01"},
            {"wiersze": [["2026-12-24", 1300]]},
            {"komorki": "B3", "wartosc": 80},  # ta sama wartość: człowiek chce liczby
        ],
    )
    ws = load_workbook(p).active
    assert [[c.value for c in w] for w in ws.iter_rows(min_row=2)] == [
        ["01.12.2026", "1 200,50"], ["13.11.2026", 80], ["24.12.2026", "1 300,00"],
    ]  # fmt: skip


# --- zmiany w CSV


def test_csv_zmiany_zostawiaja_zapis(tmp_path):
    a = (
        "Cennik 2026\r\n\r\nData;Nazwa;Cena;Kod\r\n"
        '02.11.2026;"Śruba; duża";1 200,50;007\r\n03.11.2026;Łata;80,00;012\r\n04.11.2026;=1+1;100,00;013\r\n'
    )
    p = _csv(tmp_path / "c.csv", a, "cp1250")
    opisy, _ = zmiany_csv.zmien(
        p,
        p,
        [
            {"znajdz": "Łata", "zamien": "Łata nowa"},
            {"komorki": "C4:C6", "przelicz": "ROUND(X*1.1,2)"},
            {"komorki": "A5", "wartosc": "2026-12-01"},
            {"usun": "4"},
            {"wiersze": [["2026-12-24", "Żerdź", "1500", "014"]]},
        ],
    )
    assert len(opisy) == 5 and p.read_bytes().decode("cp1250") == (
        "Cennik 2026\r\n\r\nData;Nazwa;Cena;Kod\r\n"
        "01.12.2026;Łata nowa;88,00;012\r\n04.11.2026;=1+1;110,00;013\r\n24.12.2026;Żerdź;1 500,00;014\r\n"
    )


def test_csv_warunek_formula_i_nowa_kolumna(tmp_path):
    p = _csv(tmp_path / "c.csv", "date,item,price\n11/02/2026,A,10.00\n11/15/2026,B,20.50\n")
    _, uwagi = zmiany_csv.zmien(
        p,
        p,
        [
            {"wiersze_gdzie": [{"kolumna": "item", "jest": ["B"]}], "komorki": "C2:C3", "wartosc": 25},
            {"komorki": "D1", "wartosc": "gross"},
            {"komorki": "D2:D3", "wartosc": "=C2*1.23"},
        ],
    )
    assert p.read_text() == "date,item,price,gross\n11/02/2026,A,10.00,12.3\n11/15/2026,B,25.00,30.75\n"
    assert "policzonymi" in " ".join(uwagi)


def test_csv_bledy_pokazuja_droge(tmp_path):
    p = _csv(tmp_path / "c.csv", "a;b\nx;1\n")
    with pytest.raises(BladPamieci, match="xlsx_utworz"):
        zmiany_csv.zmien(p, p, [{"komorki": "A2", "kolor": "żółty"}])
    with pytest.raises(BladPamieci, match="zmiana 2"):
        zmiany_csv.zmien(p, p, [{"znajdz": "x", "zamien": "y"}, {"komorki": "A2", "przelicz": "X*2"}])
    assert p.read_text() == "a;b\nx;1\n"


def test_przez_kamila(mcp, wejscie):  # noqa: F811
    narzedzie, *_ = mcp()
    _csv(wejscie / "wizyty.csv", WIZYTY)
    tekst, blad = narzedzie("plik_zmien", nazwa="wizyty.csv", zmiany=[{"znajdz": "Klient 3", "zamien": "Firma 3"}])
    assert not blad and "Gotowe: wizyty.csv" in tekst and "Sprawdź, zanim oddasz" not in tekst
    zmiany = [{"komorki": f"B{n + 1}", "wartosc": f"{n:02}.11.2026"} for n in range(1, 21)]
    tekst, blad = narzedzie("plik_zmien", nazwa="wizyty.csv", zmiany=zmiany)
    assert not blad and "„2026-11-01” → „01.11.2026”" in tekst and "zapis_z" in tekst
    tekst, blad = narzedzie("plik_zmien", nazwa="wizyty.csv", zmiany=[{"zapis_z": "wizyty.csv"}])
    assert not blad and "„01.11.2026” → „2026-11-01”" in tekst and "Sprawdź, zanim oddasz" not in tekst
    assert (wejscie / "wizyty.csv").read_text() == WIZYTY


def test_dwa_pliki_czlowieka_w_roznych_zapisach(tmp_path):
    """Wynik zapisany tak jak jeden z plików człowieka nie jest „zmieniony” względem drugiego."""
    iso = "".join(f"{i};2026-11-{i:02}\n" for i in range(1, 13))
    pl_ = "".join(f"{i};{i:02}.11.2026\n" for i in range(1, 13))
    a, b = (_csv(tmp_path / n, "nr;data\n" + t) for n, t in (("system.csv", iso), ("biuro.csv", pl_)))
    (tmp_path / "wynik").mkdir()
    gotowy = _csv(tmp_path / "wynik" / "gotowe.csv", "nr;data\n" + iso)
    assert zd.sprawdz(gotowy, [b, a]) is None
    assert zd.sprawdz(gotowy, [b]) is not None
