"""Kontrola gotowego pliku: zgubiony fragment, święto jak dzień pracy, wykres jako obrazek."""

import io
from datetime import date, timedelta
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ObrazArkusza
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pptx import Presentation
from pptx.util import Inches

from openkamil import kontrola_plikow as kp
from openkamil import narzedzia
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401

REGULAMIN = [
    "Wypożyczalnia udostępnia rowery klientom od poniedziałku do soboty.",
    "Klient odbiera rower po okazaniu dokumentu i wpłacie kaucji [KWOTA].",
    "Zwrot następuje najpóźniej godzinę przed zamknięciem wypożyczalni.",
    "Uszkodzenia zgłoszone przy zwrocie wycenia serwis w ciągu trzech dni.",
    "Kask oraz zapięcie są wliczone w cenę wypożyczenia.",
    "Dzieci jeżdżą wyłącznie pod opieką osoby dorosłej.",
]


def _word(plik: Path, akapity: list[str]) -> Path:
    d = Document()
    for a in akapity:
        d.add_paragraph(a)
    d.save(plik)
    return plik


def _wykres(podpis: str = "Matplotlib version3.10, https://matplotlib.org/") -> io.BytesIO:
    info = PngInfo()
    info.add_text("Software", podpis)
    b = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(b, "PNG", pnginfo=info)
    b.seek(0)
    return b


def _slajd(plik: Path, *obrazy: io.BytesIO) -> Path:
    pr = Presentation()
    s = pr.slides.add_slide(pr.slide_layouts[6])
    for o in obrazy:
        s.shapes.add_picture(o, Inches(1), Inches(1))
    pr.save(plik)
    return plik


def _grafik(plik: Path, od: date, dni: int, *, weekendy: str | None = None, wolne: tuple[date, ...] = ()) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Recepcja"
    ws.append(["Data", "Osoba"])
    for i in range(dni):
        d = od + timedelta(i)
        if d in wolne:
            ws.append([d, "wolne"])
        elif d.weekday() < 5:
            ws.append([d, ("Iga", "Olek")[i % 2]])
        elif weekendy:
            ws.append([d, weekendy])
    wb.save(plik)
    return plik


# --- zgubiony fragment ------------------------------------------------------------------------------------------------
def test_zgubiony_punkt_regulaminu_jest_wskazany(tmp_path):
    wzor = _word(tmp_path / "regulamin.docx", REGULAMIN)
    nowy = [a.replace("[KWOTA]", "200 zł") for a in REGULAMIN if not a.startswith("Uszkodzenia")]
    (uwaga,) = kp.uwagi([_word(tmp_path / "Regulamin 2027.docx", nowy)], [wzor])
    assert "Uszkodzenia zgłoszone" in uwaga and "regulamin.docx" in uwaga and "plik_zmien" in uwaga
    assert "Kask" not in uwaga and "kaucji" not in uwaga


def test_komplet_i_przestawione_punkty_bez_uwag(tmp_path):
    wzor = _word(tmp_path / "regulamin.docx", REGULAMIN)
    nowy = [a.replace("[KWOTA]", "200 zł") for a in reversed(REGULAMIN)]
    assert kp.uwagi([_word(tmp_path / "nowy.docx", nowy)], [wzor]) == []


@pytest.mark.parametrize(
    "tresc",
    [
        REGULAMIN[:1] + ["Oferta dla szkół obejmuje przejazd nad jezioro oraz obiad."],  # wyciąg do innego dokumentu
        ["The rental shop lends bicycles from Monday to Saturday.", "Helmet and lock are included."],  # tłumaczenie
    ],
)
def test_inny_dokument_nie_jest_porownywany(tmp_path, tresc):
    wzor = _word(tmp_path / "regulamin.docx", REGULAMIN)
    assert kp.uwagi([_word(tmp_path / "inny.docx", tresc)], [wzor]) == []


def test_narzedzie_ktore_samo_mowi_co_usunelo_nie_jest_poprawiane(tmp_path):
    wzor = _word(tmp_path / "regulamin.docx", REGULAMIN)
    krotszy = _word(tmp_path / "krotszy.docx", REGULAMIN[:-1])
    assert kp.uwagi([krotszy], [wzor]) and kp.uwagi([krotszy], [wzor], zgubione=False) == []


# --- święta -----------------------------------------------------------------------------------------------------------
def test_swieto_wpisane_jak_dzien_pracy(tmp_path):
    (uwaga,) = kp.uwagi([_grafik(tmp_path / "maj.xlsx", date(2027, 4, 26), 35)], [])
    assert "3.05.2027" in uwaga and "Boże Ciało" in uwaga and "Recepcja" in uwaga
    assert "1.05" not in uwaga  # sobota, nie było w niej wpisu


def test_swieto_wolne_albo_sklep_czynny_caly_tydzien_bez_uwag(tmp_path):
    wolne = (date(2027, 5, 3), date(2027, 5, 27))
    assert kp.uwagi([_grafik(tmp_path / "a.xlsx", date(2027, 4, 26), 35, wolne=wolne)], []) == []
    assert kp.uwagi([_grafik(tmp_path / "b.xlsx", date(2027, 4, 26), 35, weekendy="Iga")], []) == []


def test_lista_faktur_to_nie_grafik(tmp_path):
    wb = Workbook()
    wb.active.append(["Data", "Klient"])
    for d in (date(2027, 1, 6), date(2027, 2, 2), date(2027, 3, 9), date(2027, 4, 1), date(2027, 5, 3)) * 3:
        wb.active.append([d, "Zefir"])
    wb.save(tmp_path / "faktury.xlsx")
    assert kp.uwagi([tmp_path / "faktury.xlsx"], []) == []


# --- wykresy ----------------------------------------------------------------------------------------------------------
def test_wykres_jako_obrazek_w_prezentacji_i_arkuszu(tmp_path):
    (uwaga,) = kp.uwagi([_slajd(tmp_path / "wyniki.pptx", _wykres())], [])
    assert "add_chart" in uwaga and "prezentacja_utworz" in uwaga
    wb = Workbook()
    wb.active.add_image(ObrazArkusza(_wykres()), "A1")
    wb.save(tmp_path / "wyniki.xlsx")
    (uwaga,) = kp.uwagi([tmp_path / "wyniki.xlsx"], [])
    assert "openpyxl.chart" in uwaga


def test_zdjecie_i_obrazek_z_pliku_czlowieka_bez_uwag(tmp_path):
    assert kp.uwagi([_slajd(tmp_path / "a.pptx", _wykres("Aparat"))], []) == []
    jego = _slajd(tmp_path / "jego.pptx", _wykres())
    assert kp.uwagi([_slajd(tmp_path / "poprawiony.pptx", _wykres())], [jego]) == []


def test_zepsuty_plik_nie_przerywa_pracy(tmp_path):
    zly = tmp_path / "zly.xlsx"
    zly.write_bytes(b"PK\x03\x04 to nie arkusz")
    assert kp.uwagi([zly], [zly]) == []


# --- w zleceniu -------------------------------------------------------------------------------------------------------
def test_uwaga_dochodzi_do_wyniku_narzedzia(mcp, wejscie):  # noqa: F811
    _, _, p = mcp()
    _word(wejscie / "regulamin.docx", REGULAMIN)
    tresc = "\n\n".join(REGULAMIN[:3] + REGULAMIN[4:])
    tekst, blad = narzedzia.wywolaj(
        p,
        "narzedzia_wywolaj",
        {"nazwa": "docx_dokument", "argumenty": {"nazwa": "Regulamin 2027", "tytul": "Regulamin", "tresc": tresc}},
    )
    tekst = tekst[0]  # dalej idzie obraz podglądu
    assert not blad and "Sprawdź, zanim oddasz" in tekst and "Uszkodzenia zgłoszone" in tekst


def test_wzor_z_folderu_na_komputerze_tez_jest_porownany(mcp, wejscie):  # noqa: F811
    """Kopia pliku z komputera leży przy gotowych plikach, ale to nadal plik człowieka."""
    _, _, p = mcp()
    _word(p.katalog_wynikow() / "regulamin z dysku.docx", REGULAMIN)
    p.z_dysku[("/Users/ktos/regulamin z dysku.docx", 1)] = "regulamin z dysku.docx"
    tresc = "\n\n".join(REGULAMIN[:3] + REGULAMIN[4:])
    argumenty = {"nazwa": "Nowy regulamin", "tytul": "Regulamin", "tresc": tresc}
    tekst, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "docx_dokument", "argumenty": argumenty})
    assert not blad and "z pliku „regulamin z dysku.docx” nie ma tu" in tekst[0]
