"""Strony PDF: łączenie, dzielenie, kolejność, numery, znak wodny, puste strony i mniejszy plik."""

import io
import random
import zipfile

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from openkamil import strony_pdf
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików


def _pdf(p, *strony, obrot=0, pole=""):
    c = canvas.Canvas(str(p), pagesize=(595, 842))
    for tekst in strony:
        c.setPageRotation(obrot)
        c.drawString(100, 500, tekst)
        if pole:
            c.acroForm.textfield(name=pole, x=100, y=400, width=200, height=20, value=tekst)
        c.showPage()
    c.save()
    return p


def _teksty(p):
    return [" ".join(s.extract_text().split()) for s in PdfReader(p).pages]


def _zdjecie(szer, wys, ziarno=1):
    """Obraz z szumem jak prawdziwe zdjęcie: sam z siebie waży dużo."""
    los = random.Random(ziarno)  # noqa: S311 - dane testowe
    maly = Image.frombytes("RGB", (szer // 8, wys // 8), los.randbytes(szer // 8 * (wys // 8) * 3))
    img = maly.resize((szer, wys), Image.Resampling.BICUBIC)
    ImageDraw.Draw(img).text((szer // 10, wys // 10), "FAKTURA", fill=(0, 0, 0))
    return img


@pytest.mark.parametrize(
    ("opis", "wynik"),
    [
        ("", [0, 1, 2, 3, 4]),
        ("1-3, 5", [0, 1, 2, 4]),
        ("strony 4–", [3, 4]),
        ("-2", [0, 1]),
        ("3 do 1", [2, 1, 0]),
        ("bez 2 i 4", [0, 2, 4]),
        ("ostatnia, 1", [4, 0]),
        ("oprócz 3-ostatniej", [0, 1]),
    ],
)
def test_numery_stron(opis, wynik):
    assert strony_pdf.numery(opis, 5, "a.pdf") == wynik


@pytest.mark.parametrize(("opis", "czego"), [("7", "od 1 do 5"), ("trzy", "numery i zakresy"), ("bez 1-5", "żadna")])
def test_zle_strony(opis, czego):
    with pytest.raises(BladPamieci, match=czego):
        strony_pdf.numery(opis, 5, "a.pdf")


def test_laczy_w_kolejnosci_ze_zdjeciem(mcp, wejscie):  # noqa: F811
    narzedzie, lista, praca = mcp(wejscie=wejscie)
    assert "pdf_strony" in lista()
    for i in (10, 2, 1):
        _pdf(wejscie / f"skan {i}.pdf", f"dokument {i}")
    _pdf(wejscie / "Umowa.pdf", "u1", "u2", "u3")
    _zdjecie(3000, 2000).save(wejscie / "Paragon.jpg", exif=_exif(6))
    tekst, blad = narzedzie(
        "pdf_strony",
        pliki=[{"nazwa": "Umowa.pdf", "strony": "3, 1"}, {"nazwa": "skan*.pdf"}, {"nazwa": "Paragon.jpg"}],
        nazwa="Komplet",
    )
    assert not blad, tekst
    [plik] = praca.pliki
    assert plik.name == "Komplet.pdf"
    assert _teksty(plik)[:5] == ["u3", "u1", "dokument 1", "dokument 2", "dokument 10"]
    r = PdfReader(plik)
    zdjecie = r.pages[5]
    assert zdjecie.mediabox.height > zdjecie.mediabox.width  # aparat zapisał obrót w EXIF
    assert max(zdjecie.images[0].image.size) <= 2340
    assert [x["/Title"] for x in r.outline if not isinstance(x, list)][:2] == ["Umowa", "skan 1"]
    assert "Kolejność: Umowa.pdf (2 str.), skan 1.pdf" in tekst
    assert _teksty(wejscie / "Umowa.pdf") == ["u1", "u2", "u3"]


def _exif(obrot):
    e = Image.Exif()
    e[0x0112] = obrot
    return e


def test_obraca_jedna_strone_i_ta_sama_dwa_razy(tmp_path):
    p = _pdf(tmp_path / "a.pdf", "1", "2", "3")
    w = strony_pdf.zrob([(p, "1", 0), (p, "2", 90), (p, "3", 0), (p, "2", 0)], tmp_path, "b")
    strony = PdfReader(w.pliki[0].plik).pages
    assert [s.rotation for s in strony] == [0, 90, 0, 0]
    assert _teksty(w.pliki[0].plik) == ["1", "2", "3", "2"]


def test_pola_o_tej_samej_nazwie_zostaja_osobne(tmp_path):
    a, b = _pdf(tmp_path / "a.pdf", "Ala", pole="imie"), _pdf(tmp_path / "b.pdf", "Ola", pole="imie")
    w = strony_pdf.zrob([(a, "", 0), (b, "", 0)], tmp_path, "c")
    pola = PdfReader(w.pliki[0].plik).get_fields()
    assert {k: v["/V"] for k, v in pola.items()} == {"imie": "Ala", "imie (2)": "Ola"}


def test_dzieli_na_nazwane_i_mowi_co_zostalo(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    _pdf(wejscie / "Skany.pdf", *[f"s{i}" for i in range(1, 7)])
    tekst, blad = narzedzie(
        "pdf_strony",
        pliki=["Skany.pdf"],
        podziel_na=[{"nazwa": "FV 1", "strony": "1-2"}, {"nazwa": "FV 2", "strony": "3"}, {"strony": "5"}],
    )
    assert not blad, tekst
    assert {p.name: _teksty(p) for p in praca.pliki} == {
        "FV 1.pdf": ["s1", "s2"],
        "FV 2.pdf": ["s3"],
        "Skany 3.pdf": ["s5"],
    }
    assert "Strony w żadnej części: 4, 6" in tekst


def test_kazda_strona_osobno_idzie_w_paczce(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    _pdf(wejscie / "Skany.pdf", *[f"s{i}" for i in range(1, 13)])
    tekst, blad = narzedzie("pdf_strony", pliki=[{"nazwa": "Skany.pdf"}], podziel_co=1)
    assert not blad, tekst
    [paczka] = praca.pliki
    with zipfile.ZipFile(paczka) as z:
        assert z.namelist()[:2] == ["Skany strona 01.pdf", "Skany strona 02.pdf"]
        assert len(z.namelist()) == 12


@pytest.mark.parametrize("obrot", [0, 90, 180, 270])
def test_numer_i_znak_wodny_tam_gdzie_widzi_je_czlowiek(tmp_path, obrot):
    from openkamil import podglad_plikow

    p = _pdf(tmp_path / "a.pdf", "a", "b", "c", obrot=obrot)
    w = strony_pdf.zrob(
        [(p, "", 0)],
        tmp_path,
        "b",
        numeracja={"tekst": "Strona {n} z {z}", "gdzie": "dół środek", "od_strony": 2},
        znak="KOPIA ŻÓŁTA",
    )
    plik = w.pliki[0].plik
    t = _teksty(plik)
    assert "Strona" not in t[0] and "Strona 1 z 2" in t[1] and "Strona 2 z 2" in t[2]
    assert all("KOPIA ŻÓŁTA" in x for x in t)
    o = podglad_plikow.podglad(plik, [2])
    img = Image.open(io.BytesIO(o.dane)).convert("L")
    dol = img.crop((img.width * 2 // 5, img.height * 95 // 100, img.width * 3 // 5, img.height))
    assert sum(dol.histogram()[:100]) > 50  # napis na dole widocznej strony


def test_puste_strony_znikaja(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    c.drawString(100, 500, "treść")
    c.showPage()
    c.showPage()
    skan = Image.new("L", (1240, 1754), 235)
    ImageDraw.Draw(skan).rectangle((0, 0, 12, 1754), fill=20)  # cień na brzegu
    c.drawImage(ImageReader(skan), 0, 0, 595, 842)
    c.showPage()
    ImageDraw.Draw(skan).line((300, 900, 700, 860), fill=30, width=5)  # odręczny podpis to już treść
    c.drawImage(ImageReader(skan), 0, 0, 595, 842)
    c.showPage()
    c.save()
    w = strony_pdf.zrob([(tmp_path / "a.pdf", "", 0)], tmp_path, "b", bez_pustych=True)
    assert w.pliki[0].stron == 2
    assert "a.pdf: 2, 3" in w.uwagi[0]


def test_zmniejsza_do_limitu_i_zostawia_wyglad(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    w = PdfWriter()
    for i in range(3):
        strony_pdf.strona_z_obrazem(w, _zdjecie(2480, 3508, i), (595, 842), (0, 0, 595, 842), 95)
    podpisy = PdfReader(_pdf(wejscie / "podpisy.pdf", "tekst 0", "tekst 1", "tekst 2"))
    for strona, podpis in zip(w.pages, podpisy.pages, strict=True):
        strona.merge_page(podpis)
    w.write(wejscie / "Skany.pdf")
    przed = (wejscie / "Skany.pdf").stat().st_size
    assert przed > 4 * 1024 * 1024
    tekst, blad = narzedzie("pdf_strony", pliki=[{"nazwa": "Skany.pdf"}], max_mb="2,0", nazwa="Lekki")
    assert not blad, tekst
    [plik] = praca.pliki
    assert plik.stat().st_size <= 2 * 1024 * 1024
    assert "zmniejszony z" in tekst
    assert _teksty(plik) == ["tekst 0", "tekst 1", "tekst 2"]
    assert (wejscie / "Skany.pdf").stat().st_size == przed


def test_przezroczysty_obraz_zostaje_przezroczysty(tmp_path):
    img = _zdjecie(1200, 1200).convert("RGBA")
    img.putalpha(Image.linear_gradient("L").resize((1200, 1200)))
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    c.drawImage(ImageReader(img), 0, 0, 595, 595, mask="auto")
    c.save()
    w = strony_pdf.zrob([(tmp_path / "a.pdf", "", 0)], tmp_path, "b", limit=250_000)
    x = PdfReader(w.pliki[0].plik).pages[0]["/Resources"]["/XObject"]
    [o] = [x[k] for k in x]
    assert o["/Filter"] == "/DCTDecode" and "/SMask" in o


def test_limitu_nie_da_sie_osiagnac_wiec_jest_rada(tmp_path):
    p = _pdf(tmp_path / "a.pdf", *["tekst"] * 5)
    w = strony_pdf.zrob([(p, "", 0)], tmp_path, "b", limit=500)
    assert "podziel plik na" in w.pliki[0].opis
    assert len(PdfReader(w.pliki[0].plik).pages) == 5


def test_skan_tiff_wielostronicowy(tmp_path):
    strony = [Image.new("1", (1654, 2339), 1) for _ in range(3)]
    for i, s in enumerate(strony):
        ImageDraw.Draw(s).rectangle((100, 100, 300 + i * 100, 300), fill=0)
    strony[0].save(tmp_path / "s.tif", save_all=True, append_images=strony[1:], compression="group4")
    w = strony_pdf.zrob([(tmp_path / "s.tif", "2-3", 0)], tmp_path, "b")
    [_, druga] = PdfReader(w.pliki[0].plik).pages
    img = druga.images[0].image.convert("L")
    assert img.getpixel((450, 200)) == 0 and img.getpixel((800, 800)) == 255


def test_bledy_mowia_co_dalej(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    (wejscie / "Umowa.docx").write_bytes(b"PK")
    (wejscie / "zly.pdf").write_bytes(b"%PDF-1.4 nic")
    _pdf(wejscie / "a.pdf", "a")
    w = PdfWriter(clone_from=str(wejscie / "a.pdf"))
    w.encrypt("tajne")
    w.write(wejscie / "haslo.pdf")
    for arg, czego in [
        ({"pliki": []}, "co najmniej jeden"),
        ({"pliki": [{"nazwa": "Umowa.docx"}]}, "Zapisz jako, PDF"),
        ({"pliki": [{"nazwa": "zly.pdf"}]}, "jeszcze raz"),
        ({"pliki": [{"nazwa": "haslo.pdf"}]}, "bez hasła"),
        ({"pliki": [{"nazwa": "b*.pdf"}]}, "żaden plik nie pasuje"),
        ({"pliki": [{"nazwa": "a.pdf", "obroc": 45}]}, "90, 180"),
        ({"pliki": [{"nazwa": "a.pdf"}], "numeracja": {"tekst": "Strona"}}, "{n}"),
        ({"pliki": [{"nazwa": "a.pdf"}], "numeracja": {"od_strony": 3}}, "plik ma 1"),
    ]:
        tekst, blad = narzedzie("pdf_strony", **arg)
        assert blad and czego in tekst, tekst
    assert praca.pliki == []
    assert not list(praca.katalog_wynikow().glob(".strony-*"))
