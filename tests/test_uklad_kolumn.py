"""Układ kolumn wspólny dla arkuszy, dokumentów i slajdów: strona liczb, odstęp i szerokość do druku."""

import pytest
from openpyxl import load_workbook

from openkamil import pliki, porownanie
from openkamil import uklad_kolumn as uk


@pytest.mark.parametrize(
    ("pola", "liczby"),
    [
        (["ok. 242\u00a0tys.\u00a0zł", "1,2 mln zł", "–"], True),
        (["12 szt.", "", "brak"], True),
        (["+3,5 p.p.", "-2%"], True),
        (["120 zł/mies.", "99,00 zł"], True),
        (["", "–"], False),
        (["12 osób na zmianie", "5"], False),
        (["2026-12-01", "FV 12/2026"], False),
    ],
)
def test_kolumna_liczb_takze_z_jednostka(pola, liczby):
    assert uk.liczbowa(pola) is liczby


def test_numery_wierszy():
    assert uk.porzadkowa([1, 2, 3]) and uk.porzadkowa(["1.", "2."])
    assert not uk.porzadkowa([1]) and not uk.porzadkowa([1, 3]) and not uk.porzadkowa(["a", "b"])


def test_szeroka_tabela_zweza_zdania_a_nie_liczby():
    szer = [12.0, 60.0, 14.0, 90.0]
    nowe = uk.zmiesc(szer, {1: 10, 3: 14})
    assert sum(nowe) <= uk.SZER_CZYTELNA and nowe[0] == 12 and nowe[2] == 14
    assert nowe[1] == 60 and nowe[3] < 90  # najpierw ta najszersza
    assert uk.zmiesc([12.0, 60.0], {1: 10}) == [12.0, 60.0]
    assert uk.zmiesc([90.0, 90.0], {1: 70})[1] == 72  # słowo zostaje w całości


def test_tabela_do_excela_i_porownanie_zawijaja_dluga_kolumne(tmp_path):
    zdanie = "Klient prosi o dostawę rano i fakturę na oddział w Łodzi, kontakt przez recepcję."
    kolumny = ["Lp.", "Nazwa", "Kwota", "Uwagi", "Ustalenia"]
    p = tmp_path / "a.xlsx"
    pliki.xlsx(
        p, [{"nazwa": "A", "kolumny": kolumny, "wiersze": [[i, zdanie, i * 7.5, zdanie, zdanie] for i in (1, 2, 3)]}]
    )
    q = tmp_path / "b.xlsx"
    pisarz = porownanie._Pisarz(q)
    pisarz.arkusz("A", kolumny, [[(i, str(i), {}), *[(zdanie, zdanie, {})] * 4] for i in (1, 2, 3)])
    pisarz.wb.close()
    for plik in (p, q):
        ws = load_workbook(plik).active
        assert sum(ws.column_dimensions[k].width for k in "ABCDE") <= uk.SZER_CZYTELNA + 5
        assert ws["E2"].alignment.wrap_text
    ws = load_workbook(p).active
    assert (ws["A2"].alignment.horizontal, ws["C1"].alignment.horizontal) == ("center", "right")
    assert (ws["D2"].alignment.horizontal, ws["D2"].alignment.indent) == ("left", 1)
