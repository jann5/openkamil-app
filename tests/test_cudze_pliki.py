"""Cudze pliki na serwerze: LibreOffice i Tesseract w piaskownicy. Część prawdziwa działa tylko na Linuksie z tymi
programami; reszta wszędzie."""

import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation

from openkamil import cudze_pliki, komputer, na_pdf, obrazy, podglad_okna, podglad_plikow, tekst_skanu, tesseract
from openkamil.pamiec import BladPamieci
from openkamil.rodzaje_plikow import stary_dokument

PRAWDZIWE_MOZNA = tekst_skanu.mozna
linux = pytest.mark.skipif(not (cudze_pliki.LINUX and komputer.dostepny()), reason="piaskownica Linuksa")
biuro = pytest.mark.skipif(not (cudze_pliki.LINUX and cudze_pliki.soffice()), reason="LibreOffice na Linuksie")
czytnik = pytest.mark.skipif(not (cudze_pliki.LINUX and PRAWDZIWE_MOZNA()), reason="Tesseract na Linuksie")


# --- wszędzie ---------------------------------------------------------------------------------------------------------


def test_dowiazanie_zostawione_zamiast_wyniku_znika(tmp_path):
    (tmp_path / "konto.json").write_text("tajne")
    folder = tmp_path / "zamiana"
    (folder / "wy").mkdir(parents=True)
    (folder / "wy" / "dobry.pdf").write_text("pdf")
    (folder / "wy" / "oferta.pdf").symlink_to(tmp_path / "konto.json")
    (folder / "katalog").symlink_to(tmp_path)
    os.mkfifo(folder / "potok") if hasattr(os, "mkfifo") else None
    cudze_pliki.bez_dowiazan(folder)
    assert sorted(p.name for p in folder.rglob("*")) == ["dobry.pdf", "wy"]
    assert (tmp_path / "konto.json").read_text() == "tajne"


def test_bez_piaskownicy_nic_nie_rusza_i_wiadomo_co_dalej(tmp_path, monkeypatch):
    monkeypatch.setattr(cudze_pliki, "LINUX", True)
    monkeypatch.setattr(komputer, "_brak", lambda: "Brakuje bubblewrap. Co dalej: opiekun serwera instaluje pakiet.")
    monkeypatch.setattr(cudze_pliki.subprocess, "Popen", lambda *_a, **_k: pytest.fail("nic nie wolno uruchomić"))
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: "/usr/bin/soffice")
    p = tmp_path / "oferta.docx"
    Document().save(p)
    (tmp_path / "t").mkdir()
    with pytest.raises(cudze_pliki.NieOtwarty, match="Co dalej"):
        na_pdf.zamien([p], tmp_path / "t")
    with pytest.raises(podglad_plikow.BrakPodgladu, match="Co dalej.*plik_czytaj"):
        podglad_plikow.podglad(p)


def test_za_ciezki_plik_to_nie_uszkodzony_plik(tmp_path, monkeypatch):
    monkeypatch.setattr(cudze_pliki, "LINUX", True)
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(cudze_pliki, "uruchom", lambda *_a, **_k: cudze_pliki.Wynik(None, powod="za dużo pamięci"))
    p = tmp_path / "wielki.docx"
    Document().save(p)
    (tmp_path / "t").mkdir()
    with pytest.raises(cudze_pliki.NieOtwarty, match="za ciężki.*za dużo pamięci.*mniejszą"):
        na_pdf.zamien([p], tmp_path / "t")


HOCR = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml"><body><div class='ocr_page' title='image "x.png"; bbox 0 0 1000 2000; ppageno 0'>
<div class='ocr_carea'><p class='ocr_par'>{}</p></div></div></body></html>"""


def _linia(tytul, *slowa):
    s = "".join(f"<span class='ocrx_word' title='bbox {b}; x_wconf {p}'>{t}</span>" for t, b, p in slowa)
    return f"<span class='ocr_line' title=\"{tytul}\">{s}</span>"


def _odczyt(*linie):
    return tesseract.linie(HOCR.format("".join(linie)).encode())


def test_odczyt_tesseracta_ma_ten_sam_uklad_co_z_maca():
    (linia,) = _odczyt(
        _linia(
            "bbox 100 200 400 240; baseline 0 -8; x_size 40",
            ("Żółw", "100 200 200 240", 96),
            ("i", "210 205 220 232", 90),
        )
    )
    pewnosc, ((t, x, y, x2, y2, gx, gy), (drugie, *_)) = linia
    assert (t, drugie) == ("Żółw", "i") and pewnosc == pytest.approx(0.93)
    # linia pisma na 232 px, pole sięga 20% wysokości niżej
    assert (
        (x, x2, gx) == (0.1, 0.2, 0.1)
        and y == y2 == pytest.approx(1 - 240 / 2000)
        and gy == pytest.approx(1 - 200 / 2000)
    )


@pytest.mark.parametrize(
    ("kat", "stopnie", "slowa"),
    [
        (90, -90, (("Do", "100 500 140 600", 90), ("góry", "100 300 140 480", 90))),
        (270, 90, (("W", "100 300 140 400", 90), ("dół", "100 420 140 500", 90))),
        (180, 180, (("Na", "300 100 400 140", 90), ("opak", "100 100 280 140", 90))),
    ],
)
def test_strona_bokiem_i_do_gory_nogami(kat, stopnie, slowa):
    boki = [list(map(int, b.split())) for _, b, _ in slowa]
    pole = f"{min(b[0] for b in boki)} {min(b[1] for b in boki)} {max(b[2] for b in boki)} {max(b[3] for b in boki)}"
    linie = _odczyt(_linia(f"bbox {pole}; textangle {kat}; x_size 40", *slowa))
    assert [s[0] for s in linie[0][1]] == [t for t, *_ in slowa]
    import math

    kierunek = math.degrees(tekst_skanu._kat(linie, 1000, 2000))
    assert abs((kierunek - stopnie + 180) % 360 - 180) < 0.1


def test_kolumny_kreski_i_plamy():
    linie = _odczyt(
        _linia(
            "bbox 10 100 900 140; baseline 0 -8; x_size 40",
            ("|Beton", "10 100 120 140", 95),
            ("|", "130 100 134 140", 60),
            ("1&#160;230,50|", "600 100 760 140", 95),
        ),
        _linia("bbox 10 300 90 340; baseline 0 -8; x_size 40", ("~#w", "10 300 90 340", 5)),
    )
    assert [[s[0] for s in x[1]] for x in linie] == [["Beton"], ["1230,50"]]


@pytest.fixture
def bez_macos(monkeypatch, tmp_path):
    """Komputer bez qlmanage, z LibreOffice, który oddaje dwie strony."""
    from reportlab.pdfgen import canvas

    razy = []

    def zamien(pliki, tmp, **_):
        razy.append(pliki[0].name)
        c = canvas.Canvas(str(tmp / "a.pdf"))
        for t in ("Umowa najmu", "Kaucja 1200"):
            c.drawString(50, 700, t)
            c.showPage()
        c.save()
        return SimpleNamespace(pliki={pliki[0]: tmp / "a.pdf"}, urwane=[])

    monkeypatch.setattr(podglad_okna, "_qlmanage", lambda: None)
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(na_pdf, "zamien", zamien)
    podglad_okna._pdfy.clear()
    yield razy
    podglad_okna._pdfy.clear()


def test_dokument_na_serwerze_widac_strona_po_stronie_a_zamiana_jest_jedna(tmp_path, bez_macos):
    from openkamil import szukanie_pdf

    p = tmp_path / "umowa.docx"
    Document().save(p)
    w = podglad_okna.przygotuj(p)
    assert (w.rodzaj, w.stron) == ("strony", 2) and 0.6 < w.proporcje < 0.8
    assert podglad_okna.strona(p, 2)[0] and podglad_okna.stronami(p)
    with podglad_okna.jako_pdf(p) as pdf:
        assert szukanie_pdf.szukaj(pdf, "kaucja").trafienia[0].strona == 2
    assert bez_macos == ["umowa.docx"]
    p.write_bytes(p.read_bytes() + b" ")  # nowa wersja pliku pod tą samą nazwą
    podglad_okna.przygotuj(p)
    assert len(bez_macos) == 2


def test_csv_na_serwerze_to_tabela_bez_cudzego_html(tmp_path, bez_macos):
    p = tmp_path / "lista.csv"
    p.write_bytes("Imię;Kwota\nŁucja;<script>x</script>\n".encode("cp1250"))
    (k,) = podglad_okna.przygotuj(p).karty
    assert "<td>Łucja</td><td>&lt;script&gt;" in k.html and "default-src 'none'" in k.html and not k.urwana
    assert not bez_macos


# --- prawdziwy Linux --------------------------------------------------------------------------------------------------

_SZPIEG = """
import json, os, socket, sys
def widac(p):
    try: return bool(os.listdir(p) if os.path.isdir(p) else open(p, "rb").read(1))
    except OSError: return False
def siec():
    s = socket.socket(); s.settimeout(2)
    try: s.connect(("1.1.1.1", 53)); return True
    except OSError: return False
os.symlink(sys.argv[2], sys.argv[1] + "/wynik.pdf")
print(json.dumps({"konto": widac(sys.argv[2]), "obok": widac(sys.argv[3]), "siec": siec(),
    "klucz": "TAJNY_KLUCZ" in os.environ, "procesy": len([x for x in os.listdir("/proc") if x.isdigit()])}))
"""


def _python(folder: Path, kod: str, *a, limit=30.0):
    (folder / "s.py").write_text(kod)
    return cudze_pliki.uruchom([sys.executable, "-I", str(folder / "s.py"), str(folder), *map(str, a)], folder, limit)


@linux
def test_program_z_cudzym_plikiem_nie_widzi_kont_ani_sieci(tmp_path, monkeypatch):
    from openkamil.config import ustawienia

    monkeypatch.setenv("TAJNY_KLUCZ", "x")
    konto = ustawienia().katalog_danych / "konta" / "k.json"
    konto.parent.mkdir(parents=True, exist_ok=True)
    konto.write_text("tajne")
    (tmp_path / "obok").mkdir()
    (tmp_path / "obok" / "cudzy.docx").write_text("x")
    folder = tmp_path / "zamiana"
    folder.mkdir()
    w = _python(folder, _SZPIEG, konto, tmp_path / "obok" / "cudzy.docx")
    d = json.loads(w.wyjscie)
    assert w.kod == 0 and not (d["konto"] or d["obok"] or d["siec"] or d["klucz"]) and d["procesy"] < 6
    assert not os.path.lexists(folder / "wynik.pdf")


@linux
def test_limit_czasu_pamieci_i_wyniku(tmp_path, monkeypatch):
    t = time.monotonic()
    assert _python(tmp_path, "import time; time.sleep(60)", limit=1.5).powod == "za długo"
    assert time.monotonic() - t < 10
    monkeypatch.setattr(komputer, "limit_pamieci", lambda: 120 * 1024 * 1024)
    kod = "import time\nx = []\nwhile True: x.append(bytearray(b'1') * 5_000_000); time.sleep(0.02)"
    assert _python(tmp_path, kod).powod == "za dużo pamięci"
    monkeypatch.setattr(cudze_pliki, "MAX_WYJSCIA", 1000)
    assert _python(tmp_path, "while True: print('x' * 1000)").powod == "za długi wynik"


@pytest.fixture
def dokumenty(tmp_path):
    """Te same słowa w każdym rodzaju dokumentu; starsze rodzaje robi z nich LibreOffice."""
    k = tmp_path / "dok"
    k.mkdir()
    d = Document()
    d.add_paragraph("Zażółć gęślą jaźń, kwota 1 230,50 zł")
    d.save(k / "a.docx")
    wb = Workbook()
    wb.active.append(["Zażółć gęślą jaźń", 1230.5])
    wb.save(k / "b.xlsx")
    pr = Presentation()
    pr.slides.add_slide(pr.slide_layouts[0]).shapes.title.text = "Zażółć gęślą jaźń"
    pr.save(k / "c.pptx")
    for zrodlo, na in (("a.docx", ("doc", "rtf", "odt")), ("b.xlsx", ("xls", "ods")), ("c.pptx", ("ppt",))):
        for f in na:
            argv = [cudze_pliki.soffice(), f"-env:UserInstallation={(tmp_path / 'profil').as_uri()}", "--headless"]
            cudze_pliki.uruchom([*argv, "--convert-to", f, "--outdir", str(k), str(k / zrodlo)], tmp_path, 120)
    return k


@linux
@biuro
def test_kazdy_rodzaj_dokumentu_czyta_sie_i_zamienia_na_pdf(tmp_path, dokumenty):
    from openkamil import pliki

    nazwy = sorted(p.name for p in dokumenty.iterdir())
    assert nazwy == ["a.doc", "a.docx", "a.odt", "a.rtf", "b.ods", "b.xls", "b.xlsx", "c.ppt", "c.pptx"]
    for n in nazwy:
        if n != "c.ppt":  # starej prezentacji Kamil nie czyta nigdzie, tylko ją ogląda
            assert "Zażółć gęślą jaźń" in pliki.czytaj(dokumenty / n), n
        assert podglad_plikow.podglad(dokumenty / n).dane[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0"), n
        w = podglad_okna.przygotuj(dokumenty / n)
        assert (w.rodzaj, w.stron) == ("strony", 1), n
    (tmp_path / "t").mkdir()
    gotowe = na_pdf.zamien([dokumenty / n for n in nazwy], tmp_path / "t").pliki
    assert all("Zażółć" in pliki.czytaj(x) for x in gotowe.values()) and len(gotowe) == 9


@linux
@biuro
def test_uszkodzony_dokument_mowi_co_dalej(tmp_path):
    p = tmp_path / "zly.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 2000)
    with pytest.raises(BladPamieci, match="Poproś o ten plik"):
        stary_dokument(p, ".doc")


def _kartka(linie, bok=(1240, 1754)):
    pismo = next((p for p in Path("/usr/share/fonts").rglob("LiberationSans-Regular.ttf")), None)
    img = Image.new("L", bok, 255)
    for i, t in enumerate(linie):
        ImageDraw.Draw(img).text((120, 150 + 60 * i), t, font=ImageFont.truetype(str(pismo), 28), fill=20)
    return img


UMOWA = [
    "Umowa zlecenia z dnia 12.11.2026",
    "Zleceniobiorca: Łukasz Żółkiewski, ul. Świętojańska 7",
    "Wynagrodzenie brutto wynosi 12 480,50 zł, termin 14 dni.",
    "Zażalenia należy składać na piśmie do końca miesiąca.",
    "Podpisano w Gdańsku przez obie strony umowy.",
]


@linux
@czytnik
@pytest.mark.parametrize("obrot", [0, 3, 90, 180, 270])
def test_skan_i_zdjecie_po_polsku(tmp_path, monkeypatch, obrot):
    monkeypatch.setattr(tekst_skanu, "mozna", PRAWDZIWE_MOZNA)
    img = _kartka(UMOWA).rotate(obrot, expand=True, fillcolor=255)
    img.save(tmp_path / "z.png")
    img.save(tmp_path / "s.pdf", resolution=150)
    from openkamil import pliki

    zdjecie, skan = tekst_skanu.obraz(tmp_path / "z.png").tekst, pliki.czytaj(tmp_path / "s.pdf")
    for t in (zdjecie, skan):
        assert "Łukasz Żółkiewski" in t and "12 480,50 zł" in t and "Świętojańska 7" in t, t
    assert "na tym serwerze" in skan


@linux
@czytnik
def test_zdjecie_bez_druku_to_nie_dokument(tmp_path):
    Image.effect_noise((900, 700), 60).save(tmp_path / "szum.png")
    _kartka(UMOWA).save(tmp_path / "umowa.png")
    assert tekst_skanu.jest_druk([tmp_path / "szum.png", tmp_path / "umowa.png"]) == [False, True]


@linux
def test_heic_z_telefonu_jako_jpg(tmp_path):
    import pillow_heif

    pillow_heif.from_pillow(Image.new("RGB", (320, 200), "red")).save(tmp_path / "a.heic")
    o = obrazy.przygotuj(tmp_path / "a.heic")
    assert o.mime == "image/jpeg" and o.dane[:2] == b"\xff\xd8" and shutil.which("sips") is None
