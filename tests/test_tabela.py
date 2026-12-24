"""Wybór wierszy, liczba i sumy policzone przez program, a nie z pamięci modelu."""

from datetime import date, time

import pytest
from openpyxl import Workbook

from openkamil import dysk
from openkamil import pliki as pl
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401


@pytest.fixture
def policz(baza, wejscie, mcp):  # noqa: F811
    narzedzie, *_ = mcp()

    def f(**a):
        tekst, blad = narzedzie("tabela_policz", **a)
        return tekst, blad

    f.wejscie, f.narzedzie = wejscie, narzedzie
    return f


def _xlsx(sciezka, wiersze, ukryte=()):
    wb = Workbook()
    for w in wiersze:
        wb.active.append(w)
    for n in ukryte:
        wb.active.row_dimensions[n].hidden = True
    wb.save(sciezka)


ZAMOWIENIA = "nr;data;towar;szt;kwota;stan\n" + "".join(
    f"Z{i};{i % 28 + 1:02d}.{11 + i % 2}.2026;{('Kubek', 'Talerz', 'Miska')[i % 3]};{i % 4 + 1};"
    f"{(i % 4 + 1) * 10},50;{'nowe' if i % 5 == 0 else 'wysłane'}\n"
    for i in range(1, 47)
)


def test_wybor_podzial_i_druga_lista(policz):
    (policz.wejscie / "zamówienia.csv").write_bytes(ZAMOWIENIA.encode("cp1250"))
    _xlsx(policz.wejscie / "półka.xlsx", [["Produkt", "Na stanie"], ["kubek", 100], ["Talerze", 5], ["Miska", 1]])
    nowe = [i for i in range(1, 47) if i % 5 == 0]
    tekst, blad = policz(
        plik="zamówienia.csv",
        gdzie=[{"kolumna": "Stan", "jest": ["NOWE"]}],
        suma=["szt"],
        grupuj=["towar"],
        zestaw={"plik": "półka.xlsx", "nazwa": "Produkt", "wartosc": "Na stanie"},
    )
    assert not blad
    assert f"pasuje {len(nowe)} z 46 wierszy danych" in tekst
    assert f"Suma „szt”: {sum(i % 4 + 1 for i in nowe)}" in tekst
    kubki, miski = ([i % 4 + 1 for i in nowe if i % 3 == r] for r in (0, 2))
    assert f"Kubek | {len(kubki)} | {sum(kubki)} | 100 | {100 - sum(kubki)}" in tekst
    assert f"brakuje: Miska ({sum(miski) - 1})" in tekst
    assert "Talerz (podobne: „Talerze”)" in tekst  # inna nazwa na drugiej liście to nie zero


def test_wartosci_ktorej_nie_ma_nie_udaje_zera(policz):
    (policz.wejscie / "z.csv").write_text(ZAMOWIENIA)
    tekst, blad = policz(plik="z.csv", gdzie=[{"kolumna": "stan", "jest": ["niewysłane"]}])
    assert not blad and "pasuje 0 z 46" in tekst
    assert "nigdzie nie ma „niewysłane”" in tekst and "„wysłane” (37), „nowe” (9)" in tekst
    tekst, blad = policz(plik="z.csv", suma=["cena"])
    assert blad and "nie ma kolumny „cena”" in tekst and "kwota" in tekst


def test_daty_zakres_i_miesiace(policz):
    (policz.wejscie / "z.csv").write_text(ZAMOWIENIA)
    tekst, _ = policz(plik="z.csv", grupuj=["data"], okres="miesiac", suma=["kwota"])
    assert "11.2026 | 23 |" in tekst and "12.2026 | 23 |" in tekst
    tekst, _ = policz(plik="z.csv", gdzie=[{"kolumna": "data", "od": "2026-12-01", "do": "2026-12-10"}], ile=2)
    ile = sum(i % 2 == 1 and i % 28 + 1 <= 10 for i in range(1, 47))
    assert f"pasuje {ile} z 46" in tekst and f"Pokazano 2 z {ile} wierszy" in tekst


def test_grafik_godziny_w_wierszu(policz):
    """Inne zadanie tej samej klasy: liczby jednej osoby stoją obok siebie, są w różnym zapisie i nie wszystkie są."""
    _xlsx(
        policz.wejscie / "grafik.xlsx",
        [
            ["Grafik kuchni"],
            ["Osoba", "pon", "wt", "śr"],
            ["Ala", 8, time(7, 30), "urlop"],
            ["Olek", 6, "4:15", None],
            ["Razem", 14, 11.75, 0],
        ],
        ukryte=[4],
    )
    tekst, blad = policz(
        plik="grafik.xlsx", razem_z=["pon", "wt", "śr"], sortuj="razem w wierszu", malejaco=True, kolumny=["Osoba"]
    )
    assert not blad and "pasuje 2 z 2" in tekst
    assert tekst.index("3 | Ala") < tekst.index("4 | Olek")
    assert "25,75" in tekst  # 15,5 + 10,25, bez wiersza „Razem”
    assert "wiersz 3, śr: „urlop”" in tekst and "Wiersze z sumą (5)" in tekst and "ukryte wiersze (1" in tekst


def test_nie_liczy_po_cichu_zle(policz):
    _xlsx(
        policz.wejscie / "faktury.xlsx",
        [
            ["Firma", "Termin", "Do zapłaty"],
            ["Suma Sp. z o.o.", date(2026, 12, 1), "1 200,50 zł"],
            ["Beta", "jutro", 300],
            ["Gama", date(2026, 12, 20), "do ustalenia"],
            [None, None, 1500.5],
        ],
    )
    tekst, _ = policz(plik="faktury.xlsx", suma=["Do zapłaty"])
    assert "pasuje 3 z 3" in tekst and "Suma „Do zapłaty”: 1\u00a0500,50" in tekst
    assert "w wierszach 4 nie jest liczbą („do ustalenia”)" in tekst and "Wiersze z sumą (5)" in tekst
    tekst, _ = policz(plik="faktury.xlsx", gdzie=[{"kolumna": "Termin", "do": "10.12.2026"}])
    assert "pasuje 1 z 3" in tekst and "„Termin” w wierszach 3 nie jest datą" in tekst


def test_dane_z_rozmowy_i_bledy_z_droga_dalej(policz):
    dane = {"kolumny": ["Kto", "Ile"], "wiersze": [["A", 1], ["B", "2,5"], ["a", 3]]}
    tekst, blad = policz(dane=dane, grupuj=["Kto"], suma=["Ile"], sortuj="Ile", malejaco=True)
    assert not blad and tekst.index("A | 2 | 4") < tekst.index("B | 1 | 2,50")
    for a, slowo in (
        ({}, "podaj plik"),
        ({"dane": dane, "gdzie": [{"kolumna": "Kto"}]}, "w każdym warunku"),
        ({"dane": dane, "gdzie": [{"kolumna": "Ile", "od": "dużo"}]}, "liczba albo data"),
        ({"dane": dane, "grupuj": ["Kto"], "okres": "tydzien"}, "okres"),
        ({"plik": "/Users/x/a.xlsx"}, "Dysk"),
    ):
        tekst, blad = policz(**a)
        assert blad and slowo in tekst


def test_przeczytana_tabela_mowi_czym_liczyc(policz):
    (policz.wejscie / "z.csv").write_text(ZAMOWIENIA)
    (policz.wejscie / "krótka.csv").write_text("a;b\n1;2\n")
    tekst, _ = policz.narzedzie("plik_czytaj", nazwa="z.csv")
    assert tekst.startswith("CSV: nagłówek i 46 wierszy danych") and "tabela_policz" in tekst
    tekst, _ = policz.narzedzie("plik_czytaj", nazwa="krótka.csv")
    assert "tabela_policz" not in tekst


def test_plik_prosto_z_dysku(policz, monkeypatch, tmp_path):
    (tmp_path / "z.csv").write_text(ZAMOWIENIA)
    monkeypatch.setattr(dysk, "dostep", lambda p: True)
    monkeypatch.setattr(dysk, "foldery", lambda: [tmp_path])
    tekst, blad = policz(plik=str(tmp_path / "z.csv"), gdzie=[{"kolumna": "stan", "nie_jest": ["wysłane"]}])
    assert not blad and "pasuje 9 z 46" in tekst
    assert "z.csv" not in pl.lista([policz.wejscie])
    tekst, blad = policz(plik=str(tmp_path / "brak.csv"))
    assert blad and "dysk_lista" in tekst
