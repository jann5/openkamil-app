"""Skan z biurowej kserokopiarki: pod obrazem leży niewidoczny tekst z jej programu, często z błędami w kwotach."""

import io

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import tabele_pliku as tp
from openkamil import tekst_skanu as ts
from openkamil import tresc_pdf, zrodla
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików
from tests.test_tabele_pliku import KRATKA, pdf, pismo, towary  # noqa: F401 - czcionka
from tests.test_tekst_skanu import SLOWA, linie_z, pismo_na, system  # noqa: F401 - podstawiony odczyt macOS

PISMO = [" ".join(SLOWA)] * 3 + ["Do zapłaty 1 230,00 zł do 15.12.2026", *[" ".join(SLOWA)] * 2]


def ksero(system, oryginal, cel, zmien=lambda t: t):  # noqa: F811
    """Skan `oryginal` z niewidocznym tekstem na swoich miejscach; `zmien` to pomyłki programu kserokopiarki."""
    pl._czcionki()
    skan = PdfWriter(PdfReader(system.skan(oryginal, cel)))
    for nr, strona in enumerate(skan.pages):
        szer, wys = map(float, strona.mediabox[2:])
        c = canvas.Canvas(bufor := io.BytesIO(), pagesize=(szer, wys))
        for _, slowa in linie_z(oryginal, nr):
            for t, x, y, *_ in slowa:
                napis = c.beginText(x * szer, y * wys)
                napis.setFont("Kamil", 9)
                napis.setTextRenderMode(3)
                napis.textOut(zmien(t))
                c.drawText(napis)
        c.save()
        strona.merge_page(PdfReader(bufor).pages[0])
    skan.write(cel)
    system.oryginal[cel.read_bytes()] = oryginal
    return cel


def _zla_kwota(t):
    return {"230,00": "280,00", "1230,00": "1280,00"}.get(t, t)


def test_kwota_jest_z_obrazu_a_nie_z_programu_skanera(tmp_path, system):  # noqa: F811
    skan = ksero(system, pismo_na(tmp_path / "o.pdf", [PISMO, PISMO]), tmp_path / "s.pdf", _zla_kwota)
    assert "280,00" in PdfReader(skan).pages[0].extract_text()  # dotąd Kamil podawał tę kwotę za pewną
    tekst = pl.czytaj(skan)
    assert tekst.count("1 230,00 zł") == 2 and "280,00" not in tekst
    assert "strony 1-2 to skan" in tekst and "na tym Macu" in tekst


@pytest.mark.parametrize("czemu", ["linux", "blad"])
def test_bez_wlasnego_odczytu_tekst_zostaje_z_ostrzezeniem(tmp_path, system, monkeypatch, czemu):  # noqa: F811
    skan = ksero(system, pismo_na(tmp_path / "o.pdf", [PISMO]), tmp_path / "s.pdf", _zla_kwota)

    def zepsuty(_, **_k):
        raise ts.BladOdczytu("nie zadziałało")

    if czemu == "linux":
        monkeypatch.setattr(ts, "mozna", lambda: False)
    else:
        monkeypatch.setattr(ts, "_rozpoznaj", zepsuty)
    tekst = pl.czytaj(skan)
    assert "280,00" in tekst and "dołożył program skanera" in tekst and "plik_podglad ze strony=[1]" in tekst
    assert "bez warstwy tekstu" not in tekst


def test_pismo_w_jezyku_ktorego_odczyt_nie_zna(tmp_path, system):  # noqa: F811
    niemieckie = ["Für die Übergabe der Räume müssen die Schlüssel zurückgegeben werden, spätestens am 15.12.2026."] * 4
    skan = ksero(system, pismo_na(tmp_path / "o.pdf", [niemieckie]), tmp_path / "s.pdf")
    tekst = pl.czytaj(skan)
    assert "Schlüssel zurückgegeben" in tekst and "dołożył program skanera" in tekst and system.razy == []


def test_strona_na_ktorej_nic_nie_widze_zostaje_z_tekstem_z_pliku(tmp_path, system):  # noqa: F811
    skan = ksero(system, pismo_na(tmp_path / "o.pdf", [PISMO]), tmp_path / "s.pdf")
    system.zmien = lambda _j, _nr, _t: None
    tekst = pl.czytaj(skan)
    assert "1 230,00 zł" in tekst and "plik_podglad" in tekst


def test_zwykly_pdf_i_kontrola_gotowego_pliku_bez_zmian(tmp_path, system):  # noqa: F811
    zwykly = pismo_na(tmp_path / "o.pdf", [PISMO])
    assert "UWAGA" not in pl.czytaj(zwykly)
    skan = ksero(system, zwykly, tmp_path / "s.pdf", _zla_kwota)
    pl.czytaj(skan, skany=False)
    assert system.razy == []
    assert tresc_pdf.strony_obrazu(zwykly, {1: "x" * 500}) == ([], [])
    assert tresc_pdf.strony_obrazu(skan, {1: "x" * 500}) == ([1], [1])


def test_tabela_ma_wartosci_z_obrazu(wejscie, mcp, tmp_path, pismo, system, monkeypatch):  # noqa: F811
    wiersze, dane, _ = towary(pismo, 40)
    dobra, zla = wiersze[4][4], wiersze[4][4][:-1] + "7"
    ksero(
        system,
        pdf(tmp_path / "o.pdf", dane, pismo, [KRATKA]),
        wejscie / "cennik.pdf",
        lambda t: zla.split()[-1] if t == dobra.split()[-1] else t,
    )
    o = tp.czytaj(wejscie / "cennik.pdf")
    assert o.ze_skanu == [1, 2] and not o.z_programu
    assert o.tabele[0].wiersze[:-1] == wiersze
    narzedzie, _, p = mcp()
    monkeypatch.setattr(ts, "mozna", lambda: False)
    tekst, blad = narzedzie("tabele_do_excela", pliki=["cennik.pdf"])
    assert not blad and "dołożył program skanera" in tekst and "bez tekstu" not in tekst
    assert load_workbook(next(p.katalog_wynikow().glob("*.xlsx"))).active.max_row > 30


def test_dlugi_skan_nie_oddaje_tabel_ze_stron_jeszcze_nie_przeczytanych(tmp_path, pismo, system, monkeypatch):  # noqa: F811
    skan = ksero(system, pdf(tmp_path / "o.pdf", towary(pismo, 260)[1], pismo, [KRATKA]), tmp_path / "s.pdf")
    monkeypatch.setattr(tp, "CZAS_SKANU_S", 0)
    o = tp.czytaj(skan)
    assert o.dalej and not o.z_programu
    assert {s for t in o.tabele for s in t.strony} <= set(o.ze_skanu)


def test_zrodlo_mowi_ze_liczby_sa_z_programu_skanera(tmp_path, system):  # noqa: F811
    skan = ksero(system, pismo_na(tmp_path / "o.pdf", [PISMO]), tmp_path / "s.pdf")
    z = zrodla._pdf(io.BytesIO(skan.read_bytes()), ts.time.monotonic() + 60)
    assert "1 230,00" in z.tekst and "z programu skanera" in z.uwaga
    zwykly = zrodla._pdf(tmp_path / "o.pdf", ts.time.monotonic() + 60)
    assert zwykly.uwaga == ""
