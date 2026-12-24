"""Tabela w dokumencie Word ma ramki, tło i odstępy zapisane wprost: podgląd na Macu nie czyta stylów tabel."""

import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt, RGBColor

from openkamil import dokument, tabele_word

DANE = (("Sala", "Godziny", "Osoby"), ("Błękitna", "8-12", "20"), ("Zielona", "12-16", "35"), ("Razem", "8", "55"))


def _dokument(plik: Path, styl: str | None = "Light Grid Accent 1", dane: tuple[tuple[str, ...], ...] = DANE) -> Any:
    d = Document()
    t = d.add_table(rows=0, cols=len(dane[0]), style=styl)
    for w in dane:
        for pole, tekst in zip(t.add_row().cells, w, strict=True):
            pole.text = tekst
    d.save(plik)
    return d


def _pole(plik: Path, w: int, k: int) -> Any:
    return Document(plik).tables[0].rows[w]._tr.findall(qn("w:tc"))[k]


def _ramki(tc: Any) -> dict[str, tuple[str, str]]:
    el = tc.tcPr.find(qn("w:tcBorders"))
    return {x.tag.split("}")[1]: (x.get(qn("w:val")), x.get(qn("w:color"))) for x in (el if el is not None else ())}


def _tlo(tc: Any) -> str | None:
    el = tc.tcPr.find(qn("w:shd"))
    return el.get(qn("w:fill")) if el is not None else None


def test_dokument_od_nas_ma_ramki_i_odstepy_w_kazdym_polu(tmp_path):
    plik = tmp_path / "grafik.docx"
    dokument.docx(plik, "Grafik", "| Sala | Osoby |\n|---|--:|\n| Błękitna | 20 |\n| Zielona | 35 |\n")
    for w in range(3):
        for k in range(2):
            pole = _pole(plik, w, k)
            assert set(_ramki(pole)) == {"top", "left", "bottom", "right"}
            assert pole.tcPr.find(qn("w:tcMar")).find(qn("w:left")) is not None
    assert _tlo(_pole(plik, 0, 0))


def test_styl_z_paskami_i_ciemnym_naglowkiem_jest_w_polach(tmp_path):
    plik = tmp_path / "raport.docx"
    _dokument(plik, "Medium Shading 1 Accent 2")
    assert tabele_word.wprost(plik)
    naglowek, pasek, bez = _pole(plik, 0, 1), _pole(plik, 1, 1), _pole(plik, 2, 1)
    assert _tlo(naglowek) == "C0504D"
    assert _tlo(pasek) == "EFD3D2" and _tlo(bez) is None
    # Biały napis nagłówka też wprost: inaczej na ciemnym tle byłby czarny.
    litery = Document(plik).tables[0].cell(0, 1).paragraphs[0].runs[0].font
    assert litery.color.rgb == RGBColor(0xFF, 0xFF, 0xFF) and litery.bold


def test_naglowek_i_wiersz_pod_nim_nie_kloca_sie_o_linie(tmp_path):
    """Grubą linię pod nagłówkiem ma nagłówek; wiersz niżej nie dopisuje w to miejsce cienkiej."""
    plik = tmp_path / "raport.docx"
    _dokument(plik)
    tabele_word.wprost(plik)
    assert "bottom" in _ramki(_pole(plik, 0, 1))
    assert "left" in _ramki(_pole(plik, 1, 0))


def test_styl_bez_linii_pionowych_ich_nie_dostaje(tmp_path):
    plik = tmp_path / "raport.docx"
    _dokument(plik, "Light Shading Accent 1")
    tabele_word.wprost(plik)
    for w in range(4):
        for k in range(3):
            assert not {"left", "right"} & set(_ramki(_pole(plik, w, k)))


def test_drugi_raz_nic_nie_zmienia_a_reszta_pliku_zostaje(tmp_path):
    plik, przed = tmp_path / "raport.docx", tmp_path / "przed.docx"
    _dokument(plik)
    shutil.copy(plik, przed)
    assert tabele_word.wprost(plik) and not tabele_word.wprost(plik)
    with zipfile.ZipFile(przed) as a, zipfile.ZipFile(plik) as b:
        assert a.namelist() == b.namelist()
        assert [n for n in a.namelist() if a.read(n) != b.read(n)] == ["docProps/core.xml", "word/document.xml"]
    assert [[c.text for c in w.cells] for w in Document(plik).tables[0].rows] == [list(w) for w in DANE]


def test_wyglad_ustawiony_w_dokumencie_ma_pierwszenstwo(tmp_path):
    plik = tmp_path / "raport.docx"
    d = _dokument(plik)
    t = d.tables[0]
    t.cell(1, 1)._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="FFFF00"/>'))
    t.cell(0, 0).paragraphs[0].runs[0].font.bold = False
    d.save(plik)
    tabele_word.wprost(plik)
    assert _tlo(_pole(plik, 1, 1)) == "FFFF00"
    assert Document(plik).tables[0].cell(0, 0).paragraphs[0].runs[0].font.bold is False


def test_tabela_z_wlasnymi_ramkami_zachowuje_je(tmp_path):
    plik = tmp_path / "raport.docx"
    d = _dokument(plik)
    d.tables[0]._tbl.tblPr.append(
        parse_xml(f'<w:tblBorders {nsdecls("w")}><w:top w:val="single" w:sz="8" w:color="00FF00"/></w:tblBorders>')
    )
    d.save(plik)
    tabele_word.wprost(plik)
    assert not _ramki(_pole(plik, 1, 1))


def test_pola_scalone_nie_dostaja_linii_w_srodku(tmp_path):
    plik = tmp_path / "raport.docx"
    d = _dokument(plik, "Table Grid")
    d.tables[0].cell(1, 0).merge(d.tables[0].cell(2, 0))
    d.tables[0].cell(3, 0).merge(d.tables[0].cell(3, 1))
    d.save(plik)
    tabele_word.wprost(plik)
    assert "bottom" not in _ramki(_pole(plik, 1, 0)) and "top" not in _ramki(_pole(plik, 2, 0))
    assert set(_ramki(_pole(plik, 3, 0))) == {"top", "left", "bottom", "right"}


def test_kolejnosc_czesci_pola_zgodna_z_formatem(tmp_path):
    """Inna kolejność i Word mówi, że plik jest uszkodzony."""
    plik = tmp_path / "raport.docx"
    d = _dokument(plik, "Medium Grid 3 Accent 1")
    d.tables[0].cell(1, 1).vertical_alignment = 1
    d.tables[0].cell(0, 0).merge(d.tables[0].cell(0, 1))
    d.save(plik)
    tabele_word.wprost(plik)
    for tc in Document(plik).element.body.iter(qn("w:tcPr")):
        nr = [tabele_word._TCPR.index(x.tag.split("}")[1]) for x in tc]
        assert nr == sorted(nr)


@pytest.mark.parametrize("styl", [None, "Normal Table"])
def test_tabela_bez_stylu_nie_dostaje_ramek(tmp_path, styl):
    """Układ strony z niewidocznej tabeli zostaje niewidoczny."""
    plik = tmp_path / "uklad.docx"
    _dokument(plik, styl)
    tabele_word.wprost(plik)
    assert not _ramki(_pole(plik, 1, 1)) and _tlo(_pole(plik, 1, 1)) is None


def test_kopia_zalacznika_i_dokument_bez_tabel_zostaja(tmp_path):
    zalaczniki = tmp_path / "wejscie"
    zalaczniki.mkdir()
    _dokument(zalaczniki / "klienta.docx")
    plik = Path(shutil.copy(zalaczniki / "klienta.docx", tmp_path / "klienta.docx"))
    przed = plik.read_bytes()
    assert not tabele_word.wprost(plik, [zalaczniki]) and plik.read_bytes() == przed
    bez = tmp_path / "list.docx"
    d = Document()
    d.add_paragraph("Dzień dobry")
    d.core_properties.author = "Anna Lis"
    d.save(bez)
    assert not tabele_word.wprost(bez)
    zepsuty = tmp_path / "zepsuty.docx"
    zepsuty.write_text("to nie jest Word")
    assert not tabele_word.wprost(zepsuty) and zepsuty.read_text() == "to nie jest Word"


def _szerokosci(plik: Path) -> tuple[list[int], list[int]]:
    t = Document(plik).tables[0]
    return [round(k.width.pt) for k in t.columns], [round(c.width.pt) for c in t.rows[-1].cells]


def test_rowne_kolumny_dostaja_szerokosc_z_tresci(tmp_path):
    plik = tmp_path / "braki.docx"
    opis = "Faktura jest w folderze Do uporządkowania, trzeba ją dołożyć do paczki przed wysłaniem."
    d = _dokument(plik, dane=(("Lp.", "Czego brakuje", "Jest"), ("1", opis, "☐"), ("2", "Wyciąg bankowy", "☐")))
    razem = sum(k.width.pt for k in d.tables[0].columns)
    assert tabele_word.wprost(plik)
    siatka, pola = _szerokosci(plik)
    assert siatka == pola and siatka[1] > 3 * siatka[0] and siatka[1] > 3 * siatka[2]
    assert abs(sum(siatka) - razem) < 3 and min(siatka) >= 24
    assert not tabele_word.wprost(plik)


def test_szerokosc_pol_ustalona_przez_program_trafia_do_siatki(tmp_path):
    plik = tmp_path / "zmiany.docx"
    d = _dokument(plik)
    for w in d.tables[0].rows:
        for pole, ile in zip(w.cells, (90, 200, 60), strict=True):
            pole.width = Pt(ile)
    d.save(plik)
    assert tabele_word.wprost(plik)
    assert _szerokosci(plik) == ([90, 200, 60], [90, 200, 60])


def test_podpisy_obok_siebie_i_dokument_czlowieka_zostaja_przy_swoich_kolumnach(tmp_path):
    plik = tmp_path / "umowa.docx"
    _dokument(plik, dane=(("........", "........"), ("Pracodawca", "Pracownik"), ("", "")))
    tabele_word.wprost(plik)
    a, b = _szerokosci(plik)[0]
    assert a == b
    d = _dokument(plik)
    d.core_properties.comments, d.core_properties.author = "", "Anna Lis"
    d.save(plik)
    tabele_word.wprost(plik)
    assert len(set(_szerokosci(plik)[0])) == 1
    assert Document(plik).core_properties.author == "Anna Lis"


def test_plik_z_programu_nie_ma_autora_z_biblioteki_ani_daty_szablonu(tmp_path):
    plik = tmp_path / "pismo.docx"
    d = Document()
    d.add_paragraph("Dzień dobry")
    d.save(plik)
    assert tabele_word.wprost(plik) and not tabele_word.wprost(plik)
    w = Document(plik).core_properties
    assert w.author == "" and w.created.year > 2013 and w.modified.year > 2013
