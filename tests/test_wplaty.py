"""Wyciąg z banku i lista należności: rodzaje wyciągów, dowody zapłaty, stan w pliku człowieka, niepewne do sprawdzenia."""

from datetime import date, datetime
from decimal import Decimal as D

import openpyxl
import pytest
from openpyxl.styles import Font, PatternFill

from openkamil import seria, wplaty, wyciag
from openkamil.pamiec import BladPamieci
from openkamil.wyciag import Ruch
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

# Wszystkie firmy, osoby i rachunki wymyślone.
MBANK = """mBank S.A. Bankowość Detaliczna;
#Klient;
PRZYKŁADOWA FIRMA;

#Za okres:;
01.11.2026;30.11.2026;

#Waluta;#Wpływy;#Wydatki;
PLN;5 000,00;-300,00;

#Data księgowania;#Data operacji;#Opis operacji;#Tytuł;#Nadawca/Odbiorca;#Numer konta;#Kwota;#Saldo po operacji;
2026-11-05;2026-11-05;PRZELEW ZEWNĘTRZNY PRZYCHODZĄCY;"ZAPŁATA ZA FV/7/2026";"PIEKARNIA ZORZA SP. Z O.O.";'00111122223333444455556666';1 230,00;11 230,00;
2026-11-06;2026-11-07;PRZELEW ZEWNĘTRZNY WYCHODZĄCY;"czynsz 11/2026";"LOKALE WZORCOWE";'99111122223333444455556666';-300,00;10 930,00;
#Saldo końcowe;10 930,00;
"""
PKO = """"Data operacji","Data waluty","Typ transakcji","Kwota","Waluta","Saldo po transakcji","Opis transakcji","","",""
"2026-11-05","2026-11-05","Przelew na rachunek","+1230.00","PLN","+11230.00","Rachunek nadawcy: 00 1111 2222","Nazwa nadawcy: PIEKARNIA ZORZA","Tytuł: faktura 7/2026",""
"2026-11-06","2026-11-06","Przelew z rachunku","-300.00","PLN","+10930.00","Nazwa odbiorcy: LOKALE","Tytuł: czynsz","",""
"""
UZNANIA = (
    "Data;Kontrahent;Tytuł;Obciążenia;Uznania\n05.11.2026;Zorza;FV/7/2026;;1 230,00\n06.11.2026;Lokale;czynsz;300,00;\n"
)
SLOWEM = "Data transakcji;Rodzaj;Kwota;Opis\n05-11-2026;Uznanie;1230,00 PLN;FV/7/2026\n06-11-2026;Obciążenie;300,00 PLN;czynsz\n"
MT940 = """:20:1
:25:/PL00111122223333444455556666
:28C:11
:60F:C261101PLN10000,00
:61:2611051105CN1230,00S073NONREF
:86:073<00PRZELEW PRZYCHODZACY<20ZAPLATA ZA FAKTURE FV/7/20<2126 DZIEKUJEMY<32PIEKARNIA ZORZA SP<33. Z O.O.<3800111122223333
444455556666
:61:2611061106DN300,00S020NONREF
:86:020~00PRZELEW~20czynsz~32LOKALE
:62F:C261130PLN10930,00
-"""
CAMT = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>
<Ntry><Amt Ccy="PLN">1230.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-11-05</Dt></BookgDt><NtryDtls><TxDtls>
<RltdPties><Dbtr><Nm>PIEKARNIA ZORZA</Nm></Dbtr></RltdPties><RmtInf><Ustrd>FV/7/2026</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="PLN">300.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-11-06</Dt></BookgDt></Ntry>
</Stmt></BkToCstmrStmt></Document>"""


def _do_szukania(*numery):
    poz = [wplaty.Pozycja(seria.Wiersz(i, {}, {}), n, D(100)) for i, n in enumerate(numery, 1)]
    return [(p, w) for p in poz if (w := wplaty._wzor_numeru(p.numer))]


@pytest.mark.parametrize(
    ("nazwa", "tresc", "kod"),
    [
        ("mbank.csv", MBANK, "cp1250"),
        ("pko.csv", PKO, "cp1250"),
        ("uznania.csv", UZNANIA, "utf-8"),
        ("slowem.csv", SLOWEM, "utf-8"),
        ("mt940.sta", MT940, "cp852"),
        ("mt940.txt", MT940.replace("\n", "\r\n"), "utf-8"),
        ("camt.xml", CAMT, "utf-8"),
    ],
)
def test_wyciag_z_roznych_bankow(tmp_path, nazwa, tresc, kod):
    plik = tmp_path / nazwa
    plik.write_bytes(tresc.encode(kod))
    w = wyciag.wczytaj(plik)
    assert [(r.data, r.kwota) for r in w.ruchy] == [(date(2026, 11, 5), D(1230)), (date(2026, 11, 6), D(-300))]
    assert all(r.waluta in ("PLN", "") for r in w.ruchy)
    assert wplaty._numery_w(w.ruchy[0].tekst, _do_szukania("FV/7/2026"))[0]
    assert "10 930" not in w.ruchy[1].tekst and "10930" not in w.ruchy[1].tekst  # saldo to nie opis


def test_wyciag_excel_i_kolumny_podane(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    for w in [
        ["Historia"],
        [],
        ["Kiedy", "Ile", "Co"],
        [datetime(2026, 11, 5), 10.5, "a"],
        ["2026-11-06", "-3,00", "b"],
    ]:
        ws.append(w)
    wb.save(plik := tmp_path / "w.xlsx")
    with pytest.raises(BladPamieci, match="Kiedy, Ile, Co.*wyciag_kolumny"):
        wyciag.wczytaj(plik)
    w = wyciag.wczytaj(plik, "", {"data": "Kiedy", "kwota": "Ile"})
    assert [(r.nr, r.kwota, r.tekst) for r in w.ruchy] == [(4, D("10.5"), "a"), (5, D(-3), "b")]


@pytest.mark.parametrize(
    ("numer", "tytul", "wynik"),
    [
        ("FV/7/2026", "zaplata za fv 7/2026", 2),
        ("FV/7/2026", "FV/07/2026", 2),
        ("FV/7/2026", "FV7/2026 I FV8/2026", 2),
        ("FV/7/2026", "faktura nr 7/2026", 2),
        ("FV/7/2026", "faktury 6/2026, 7/2026", 2),
        ("FV/2026/11/0123", "FV/2026/1 1/0123", 2),
        ("FV/2026/11/0123", "zaplata 2026/11/123", 2),
        ("FV/7/2026", "faktura 17/2026", 0),
        ("FV/7/2026", "FV/7/20261", 0),
        ("FV/7/2026", "faktura KOR/7/2026", 1),
        ("FV/7/2026", "faktura za okres 7/2026", 1),
        ("FV/7/2026", "czynsz 7/2026", 1),
        ("7", "Lipowa 7", 1),
        ("7", "faktura 7", 2),
        ("7", "faktura 17", 0),
        ("A/55", "przelew A 55", 2),
        ("A/55", "przelew 55", 1),
        ("bez numeru", "cokolwiek 5", 0),
    ],
)
def test_numer_w_tytule(numer, tytul, wynik):
    pewne, moze = wplaty._numery_w(tytul, _do_szukania(numer))
    assert (2 if pewne else 1 if moze else 0) == wynik


def _lista(wiersze, kolumny=("Numer", "Klient", "Kwota", "Data")):
    lista = seria.z_danych({"kolumny": list(kolumny), "wiersze": wiersze})
    puste = {k: v for k, v in wplaty.KOLUMNY.items() if v in kolumny}
    data = "Data" if "Data" in kolumny else ""
    return wplaty.pozycje(lista, lista.wiersze, "Kwota", "Numer", data, "", "", puste)[0]


def _ruch(nr, kwota, tekst, dzien=10, waluta="PLN"):
    return Ruch(nr, date(2026, 11, dzien), D(str(kwota)), waluta, tekst)


def _stan(w):
    return {p.numer: (p.status, p.zostalo) for p in w.pozycje}


def test_dowody_zaplaty():
    p = _lista(
        [
            ["FV/1/2026", "Piekarnia Zorza Sp. z o.o.", 100, "2026-11-01"],
            ["FV/2/2026", "Piekarnia Zorza Sp. z o.o.", 200, "2026-11-02"],
            ["KOR/1/2026", "Piekarnia Zorza Sp. z o.o.", -30, "2026-11-03"],
            ["FV/3/2026", "Anna Wzorcowa", 300, "2026-11-01"],
            ["FV/4/2026", "Anna Wzorcowa", 300, "2026-10-01"],
            ["FV/5/2026", "Stal-Bud S.A.", 500, "2026-11-01"],
            ["FV/6/2026", "Studio Urody Ewa", 610, "2026-11-01"],
            ["FV/7/2026", "Studio Urody Iza", 620, "2026-11-01"],
            ["FV/8/2026", "Kwiaciarnia Malwa", 777, "2026-11-01"],
        ]
    )
    w = wplaty.dopasuj(
        p,
        [
            _ruch(1, 270, "faktury FV/1/2026 i FV/2/2026"),  # korekta odjęta przez klienta bez słowa
            _ruch(2, 300, "ANNA WZORCOWA ul. Prosta 3 | za usługę"),  # dwie takie same: najstarsza
            _ruch(3, 200, "STALBUD SA | rata do fv 5/2026", 11),
            _ruch(4, 350, "STALBUD SA | rata do fv 5/2026", 12),
            _ruch(5, 620, "STUDIO URODY MAJA | zakupy"),
            _ruch(6, 777, "przelew z telefonu"),
            _ruch(7, 45, "Ktoś Inny | zwrot za obiad"),
            _ruch(8, -99, "zakupy biurowe"),
        ],
        ["Klient"],
    )
    s = _stan(w)
    assert s["FV/1/2026"] == s["FV/2/2026"] == s["KOR/1/2026"] == (wplaty.ZAPLACONE, 0)
    assert s["FV/4/2026"] == (wplaty.ZAPLACONE, 0) and s["FV/3/2026"] == (wplaty.BRAK, 300)
    assert s["FV/5/2026"] == (wplaty.NADPLATA, -50)
    assert s["FV/6/2026"][0] == wplaty.BRAK
    assert s["FV/7/2026"] == (wplaty.SPRAWDZ, 620) and s["FV/8/2026"] == (wplaty.SPRAWDZ, 777)
    assert [r.nr for r, _, _ in w.sprawdz] == [5, 6] and [r.nr for r in w.bez_pary] == [7]
    # Każdy przelew w dobrą stronę jest dokładnie w jednym miejscu, a rozdzielone kwoty dają cały przelew.
    assert sorted([t.ruch.nr for t in w.trafione] + [5, 6, 7]) == [1, 2, 3, 4, 5, 6, 7]
    assert all(sum(k for _, k in t.pozycje) == t.ruch.kwota for t in w.trafione)


def test_jeden_przelew_za_kilka_bez_numeru_tylko_gdy_jeden_zestaw():
    wiersze = [
        ["A/1", "Zorza", 100, "2026-11-01"],
        ["A/2", "Zorza", 250, "2026-11-01"],
        ["A/3", "Zorza", 40, "2026-11-01"],
    ]
    w = wplaty.dopasuj(_lista(wiersze), [_ruch(1, 140, "ZORZA")], ["Klient"])
    assert _stan(w) == {"A/1": ("zapłacone", 0), "A/2": ("brak wpłaty", 250), "A/3": ("zapłacone", 0)}
    wiersze += [["A/4", "Zorza", 60, "2026-11-01"], ["A/5", "Zorza", 80, "2026-11-01"]]  # 100+40 albo 60+80
    w = wplaty.dopasuj(_lista(wiersze), [_ruch(1, 140, "ZORZA")], ["Klient"])
    assert not w.trafione and "nie pasuje" in w.sprawdz[0][1]


def test_te_same_cyfry_w_dwoch_numerach_i_przelew_sprzed_faktury():
    wiersze = [["FV/7/2026", "Zorza", 100, "2026-11-01"], ["PRO/7/2026", "Malwa", 55, "2026-11-20"]]
    w = wplaty.dopasuj(
        _lista(wiersze), [_ruch(1, 55, "MALWA faktura 7/2026"), _ruch(2, 20, "faktura 7/2026")], ["Klient"]
    )
    assert _stan(w)["PRO/7/2026"] == ("zapłacone", 0) and _stan(w)["FV/7/2026"] == ("brak wpłaty", 100)
    w = wplaty.dopasuj(_lista(wiersze), [_ruch(1, 55, "MALWA")], ["Klient"])
    assert "sprzed wystawienia" in w.sprawdz[0][1]


def test_nip_rachunek_waluta_wydatki_i_decyzje_czlowieka():
    kol = ("Numer", "NIP", "Konto", "Kwota", "Waluta")
    lista = seria.z_danych(
        {
            "kolumny": list(kol),
            "wiersze": [
                ["Z/1", "525-000-10-09", "", 123, "PLN"],
                ["Z/2", "", "PL 00 1111 2222 3333 4444 5555 6666", 50, "PLN"],
                ["Z/3", "", "", 70, "EUR"],
                ["Z/4", "", "", 90, "PLN"],
            ],
        }
    )
    poz = wplaty.pozycje(lista, lista.wiersze, "Kwota", "Numer", "", "", "Waluta", {})[0]
    ruchy = [
        _ruch(1, -123, "/VAT/23,00/IDC/5250001009/INV/bn/TXT/"),
        _ruch(2, -50, "00111122223333444455556666 | towar"),
        _ruch(3, -70, "Z/3"),
        _ruch(4, -80, "gotówka"),
        _ruch(5, 90, "Z/4"),
    ]
    w = wplaty.dopasuj(poz, ruchy, ["NIP", "Konto"], wydatki=True, reczne=[(4, [4])])
    s = _stan(w)
    assert s["Z/1"][0] == s["Z/2"][0] == "zapłacone"
    assert s["Z/3"] == ("do sprawdzenia", 70) and "PLN" in w.sprawdz[0][1]
    assert s["Z/4"] == ("do sprawdzenia", 10)  # zapłacone 80, ale jest też zwrot z tym numerem
    assert [r.nr for r, _, _ in w.sprawdz] == [5, 3] or [r.nr for r, _, _ in w.sprawdz] == [
        3,
        5,
    ]  # zwrot: do sprawdzenia
    with pytest.raises(BladPamieci, match="nie ma przelewu z wiersza 99"):
        wplaty.dopasuj(poz, ruchy, [], reczne=[(99, [1])])


# --- narzędzie ----------------------------------------------------------------------------------------------------------


def _faktury(plik):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Listopad"
    for w in [
        ["Faktury sprzedaży"],
        [],
        ["Nr faktury", "Nabywca", "Netto", "Brutto", "Termin"],
        ["FV/7/2026", "Piekarnia Zorza", 1000, "=ROUND(C4*1.23,2)", datetime(2026, 11, 14)],
        ["FV/8/2026", "Anna Wzorcowa", 200, "=ROUND(C5*1.23,2)", datetime(2026, 11, 20)],
        ["FV/9/2026", "Stal-Bud", 100, "=ROUND(C6*1.23,2)", datetime(2026, 12, 20)],
        ["Razem", None, "=SUM(C4:C6)", "=SUM(D4:D6)", None],
    ]:
        ws.append(w)
    for k in ws[3]:
        k.font, k.fill = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")
    ws["D4"].number_format = '#,##0.00 "zł"'
    ws.column_dimensions["B"].width = 31
    wb.save(plik)


ARG = {"lista": "faktury.xlsx", "kwota": "Brutto", "numer": "Nr faktury", "kto": ["Nabywca"], "termin": "Termin"}


def test_narzedzie_dopisuje_stan_w_pliku_czlowieka_i_liczy_dalej(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp()
    _faktury(wejscie / "faktury.xlsx")
    (wejscie / "wyciag.csv").write_bytes(MBANK.encode("cp1250"))
    tekst, blad = narzedzie("wplaty_rozlicz", wyciag="wyciag.csv", **ARG)
    assert not blad, tekst
    assert "zapłacone: 1 na 1 230,00 zł" in tekst.replace("\u00a0", " ")
    assert "FV/8/2026 Anna Wzorcowa 246,00" in tekst.replace("\u00a0", " ")
    wynik = praca.katalog_wynikow() / "faktury - wpłaty.xlsx"
    ws = openpyxl.load_workbook(wynik)["Listopad"]
    assert [k.value for k in ws[3]][5:] == ["Status wpłaty", "Wpłacono", "Data wpłaty", "Zostało"]
    assert ws["F4"].value == "zapłacone" and ws["F4"].fill.fgColor.rgb == "FFC6EFCE"
    assert ws["F5"].value == "brak wpłaty" and ws["F3"].font.bold and ws["D4"].value == "=ROUND(C4*1.23,2)"
    assert ws["H4"].value == datetime(2026, 11, 5) and ws["I4"].value == "=ROUND(D4-G4,2)"
    assert ws["G4"].number_format == '#,##0.00 "zł"' and ws["G5"].number_format == "#,##0.00"
    assert ws["G7"].value == "=SUM(G4:G6)" and ws.column_dimensions["B"].width == 31
    liczby = openpyxl.load_workbook(wynik, data_only=True)["Listopad"]
    assert [liczby[f"I{i}"].value for i in range(4, 8)] == [0, 246, 123, 369]
    wb = openpyxl.load_workbook(praca.katalog_wynikow() / "faktury - wpłaty (przelewy).xlsx")
    assert wb["Rozliczone"]["E2"].value.startswith("FV/7/2026: 1")
    # Drugi raz ten sam wyciąg i nowy: stare się nie dublują, nowe się dodają.
    dalej = {**ARG, "lista": wynik.name}
    tekst, blad = narzedzie("wplaty_rozlicz", wyciag="wyciag.csv", nazwa="drugi", **dalej)
    assert not blad and "nie doliczam drugi raz: 1" in tekst
    nowe = {"kolumny": ["Data", "Kwota", "Opis"], "wiersze": [["2026-12-02", "100,00", "Anna Wzorcowa rata fv 8/2026"]]}
    tekst, blad = narzedzie("wplaty_rozlicz", wyciag_dane=nowe, nazwa="trzeci", **dalej)
    assert not blad, tekst
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "trzeci.xlsx", data_only=True)["Listopad"]
    assert [ws[f"F{i}"].value for i in (4, 5, 6)] == ["zapłacone", "częściowo", "brak wpłaty"]
    assert ws["I5"].value == 146 and ws["G4"].value == 1230 and "termin minął" in tekst
    assert ws.max_column == 9


def test_narzedzie_lista_z_rozmowy_wlasne_kolumny_i_bledy(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp()
    dane = {"kolumny": ["Uczestnik", "Opłata"], "wiersze": [["Jan Przykładowy", 150], ["Ewa Próbna", 150]]}
    wyc = {"kolumny": ["Data", "Kwota", "Opis"], "wiersze": [["2026-12-02", 150, "EWA PRÓBNA kurs"]]}
    tekst, blad = narzedzie(
        "wplaty_rozlicz", dane=dane, wyciag_dane=wyc, kwota="Opłata", kto=["Uczestnik"], nazwa="kurs"
    )
    assert not blad, tekst
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "kurs.xlsx")["Lista"]
    assert [ws[f"C{i}"].value for i in (2, 3)] == ["brak wpłaty", "zapłacone"]
    _faktury(wejscie / "faktury.xlsx")
    for zmiana, komunikat in [
        ({"kwota": "Suma"}, "nie ma kolumny „Suma”; są: Nr faktury"),
        ({"wyciag_dane": {**wyc, "wiersze": [["2026-12-02", -5, "x"]]}}, "kierunek wydatki"),
        ({"kolumny": {"status": "Brutto"}}, "osobnych kolumn"),
        ({"wyciag": "a.csv"}, "jedno z dwóch"),
        ({"reczne": [{"przelew": 1, "wiersze": [99]}]}, "nie ma pozycji w wierszu 99"),
    ]:
        tekst, blad = narzedzie("wplaty_rozlicz", **{**ARG, "wyciag_dane": wyc, **zmiana})
        assert blad and komunikat in tekst, tekst


def test_kolumny_czlowieka_zostaja(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp()
    wb = openpyxl.Workbook()
    ws = wb.active
    for w in [
        ["Nr", "Kwota", "Zapłacone"],
        ["F/1/26", 10, "tak, gotówką"],
        ["F/2/26", 20, None],
        ["F/3/26", 30, "nie"],
    ]:
        ws.append(w)
    wb.save(wejscie / "f.xlsx")
    wyc = {"kolumny": ["Data", "Kwota", "Opis"], "wiersze": [["2026-12-02", 20, "F/2/26"]]}
    tekst, blad = narzedzie(
        "wplaty_rozlicz", lista="f.xlsx", wyciag_dane=wyc, kwota="Kwota", numer="Nr", kolumny={"status": "Zapłacone"}
    )
    assert not blad, tekst
    ws = openpyxl.load_workbook(praca.katalog_wynikow() / "f - wpłaty.xlsx", data_only=True).active
    assert [ws[f"C{i}"].value for i in (2, 3, 4)] == ["tak, gotówką", "zapłacone", "nie"]
    assert [ws[f"F{i}"].value for i in (2, 3, 4)] == [0, 0, 30]


@pytest.mark.parametrize(
    ("tytul", "numery", "pewny"),
    [
        ("faktura FV40112026", ["FV/4/11/2026", "FV/40/11/2026"], "FV/40/11/2026"),
        ("faktura FV40112026", ["FV/4/11/2026"], None),
        ("faktura FV04112026", ["FV/4/11/2026", "FV/40/11/2026"], "FV/4/11/2026"),
        ("FV1112026", ["FV/1/11/2026", "FV/11/1/2026"], None),
        ("FV 0040/11/2026", ["FV/4/11/2026", "FV/40/11/2026"], "FV/40/11/2026"),
    ],
)
def test_numer_sklejony_nie_trafia_w_podobna_fakture(tytul, numery, pewny):
    pewne, _ = wplaty._numery_w(tytul, _do_szukania(*numery))
    assert [p.numer for p in pewne] == ([pewny] if pewny else [])


@pytest.mark.parametrize(
    ("wpis", "zaplacone"),
    [
        ("Zapłacone", True),
        ("opłacił 5.12", True),
        ("tak", True),
        ("X", True),
        ("rozliczona", True),
        ("zapłacić do piątku", False),
        ("około 500", False),
        ("zapłacona w części", False),
        ("nie", False),
    ],
)
def test_wpis_czlowieka_w_kolumnie_stanu(wpis, zaplacone):
    lista = seria.z_danych({"kolumny": ["Nr", "Kwota", "Stan"], "wiersze": [["FV/1/2026", 100, wpis]]})
    (p,), _, _ = wplaty.pozycje(lista, lista.wiersze, "Kwota", "Nr", "", "", "", {**wplaty.KOLUMNY, "status": "Stan"})
    assert (p.status == wplaty.ZAPLACONE) is zaplacone


def test_wplata_uznana_za_dawna_jest_na_liscie(tmp_path):
    """Drugie konto z wcześniejszą wpłatą tej samej wysokości: nie doliczamy, ale człowiek widzi, który to przelew."""
    p = wplaty.Pozycja(seria.Wiersz(2, {}, {}), "FV/1/11/2026", D(1000), wczesniej=D(500))
    p.wczesniej_data = date(2026, 11, 20)
    r = Ruch(7, date(2026, 11, 15), D(500), "PLN", "FV/1/11/2026")
    w = wplaty.dopasuj([p], [r], [])
    assert w.znane == [r] and "podaj go w reczne" in wplaty.podsumuj(w, None)
    wplaty.zapisz_wplaty(tmp_path / "p.xlsx", w, None, wplaty.KOLUMNY)
    ws = openpyxl.load_workbook(tmp_path / "p.xlsx")["Rozliczone wcześniej"]
    assert ws["A2"].value == 7
    assert wplaty.dopasuj([p], [r], [], reczne=[(7, [2])]).pozycje[0].status == wplaty.ZAPLACONE


@pytest.mark.parametrize("tytul", ["FV/1/11/2026", "Studio Urody Ewa, przelew"])
def test_zaplacone_wpisane_przez_czlowieka_bez_daty_to_nie_nadplata(tytul):
    def pozycja(ile):
        w = seria.Wiersz(2, {"klient": "Studio Urody Ewa"}, {})
        return wplaty.Pozycja(w, "FV/1/11/2026", D(1000), wczesniej=D(ile))

    r = _ruch(1, D(1000), tytul)
    w = wplaty.dopasuj([pozycja(1000)], [r], ["klient"])
    assert w.znane == [r] and w.pozycje[0].status == wplaty.ZAPLACONE and w.pozycje[0].wplacono == 1000
    # Część bez daty: ten przelew może być resztą, więc się liczy.
    r = _ruch(1, D(500), "FV/1/11/2026")
    w = wplaty.dopasuj([pozycja(500)], [r], ["klient"])
    assert not w.znane and w.pozycje[0].status == wplaty.ZAPLACONE
