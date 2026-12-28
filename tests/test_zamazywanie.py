"""Trwałe zamazanie danych: po nim nie da się ich znaleźć nigdzie w pliku."""

import io
import re

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    TextStringObject,
)
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import podglad_plikow, zamazywanie
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

PESEL = "02210112348"  # wymyślony, z poprawną cyfrą kontrolną
KONTO = "61 1090 1014 0000 0712 1981 2874"  # przykładowy numer z dokumentacji IBAN


def _umowa(p, obrot=0):
    pl._czcionki()
    c = canvas.Canvas(str(p), pagesize=(595, 842))
    c.setAuthor("Anna Wzorcowa")
    for strona in (
        [
            "Umowa z Anną Wzorcową",
            f"PESEL {PESEL}, konto {KONTO}",
            "Joanna Wzorcowa-Nowak zostaje",
            "Kwota 2 800,00 zł",
        ],
        ["Strona bez danych osoby"],
        ["Podpis: Anny Wzor-", "cowej, tel. 600 700 800, anna@przyklad.pl"],
    ):
        c.setPageRotation(obrot)
        c.setFont("Kamil", 12)
        for i, linia in enumerate(strona):
            c.drawString(80, 500 - i * 20, linia)
        c.showPage()
    c.save()
    w = PdfWriter(clone_from=str(p))
    w.add_attachment("dane.txt", b"Anna Wzorcowa")
    w.add_outline_item("Anna Wzorcowa", 0)
    w.pages[1][NameObject("/Annots")] = ArrayObject(
        [
            w._add_object(
                DictionaryObject(
                    {
                        NameObject("/Type"): NameObject("/Annot"),
                        NameObject("/Subtype"): NameObject("/Text"),
                        NameObject("/Rect"): ArrayObject([FloatObject(x) for x in (10, 10, 30, 30)]),
                        NameObject("/T"): TextStringObject("Jan Recenzent"),
                        NameObject("/Contents"): TextStringObject("do sprawdzenia"),
                    }
                )
            )
        ]
    )
    w.write(p)
    return p


def _wszystko(p):
    """Cały tekst, także z rozpakowanych obiektów pliku."""
    r = PdfReader(p)
    czesci = [s.extract_text() for s in r.pages] + [str(r.metadata), str(r.outline), str(r.attachments)]
    for i in range(1, len(r.xref.get(0, {})) + 1):
        try:
            o = r.get_object(i)
        except Exception:  # noqa: BLE001, S112 - dziury w spisie obiektów
            continue
        czesci.append(str(o))
    # pypdf dopisuje do odwołań adres czytnika w pamięci, a w takiej losowej liczbie może się trafić szukany numer.
    return re.sub(r"(IndirectObject\(\d+, \d+), \d+\)", r"\1)", "\n".join(czesci))


@pytest.mark.parametrize("obrot", [0, 90, 180, 270])
def test_zamazane_znika_z_pliku(tmp_path, obrot):
    p = _umowa(tmp_path / "a.pdf", obrot)
    w = zamazywanie.zamaz(p, tmp_path / "b.pdf", ["Ann*", "Wzorcow*"], ["PESEL", "numer konta"], [])
    assert w.strony == [1, 3]
    calosc = _wszystko(tmp_path / "b.pdf")
    for x in ("Wzorc", PESEL, "2874", "Recenzent", "dane.txt", "Anna"):
        assert x not in calosc
    r = PdfReader(tmp_path / "b.pdf")
    assert "Strona bez danych osoby" in r.pages[1].extract_text()  # ta strona dalej ma zwykły tekst
    assert not r.pages[0].extract_text().strip()
    o = podglad_plikow.podglad(tmp_path / "b.pdf", [1])
    img = Image.open(io.BytesIO(o.dane)).convert("L")
    assert sum(img.histogram()[:30]) > 8000  # czarne paski naprawdę są na stronie


def test_paski_zakrywaja_te_slowa_a_reszta_zostaje(tmp_path):
    p = _umowa(tmp_path / "a.pdf")
    zamazywanie.zamaz(p, tmp_path / "b.pdf", ["2 800,00"], [], [])
    a, b = (
        Image.open(io.BytesIO(podglad_plikow.podglad(tmp_path / x, [1]).dane)).convert("L") for x in ("a.pdf", "b.pdf")
    )
    sk = a.height / 842

    def ciemne(img, x0, y0, x1, y1):
        k = img.crop(tuple(round(v * sk) for v in (x0, 842 - y1, x1, 842 - y0)))
        return sum(k.histogram()[:128]) / (k.width * k.height)

    assert ciemne(b, 126, 441, 172, 448) > 0.95  # kwota
    assert ciemne(b, 80, 441, 118, 450) == pytest.approx(ciemne(a, 80, 441, 118, 450), abs=0.05)  # „Kwota”
    assert ciemne(b, 80, 476, 300, 492) == pytest.approx(ciemne(a, 80, 476, 300, 492), abs=0.05)


@pytest.mark.parametrize(
    ("tekst", "fraza", "ile"),
    [
        ("Joanna Nowak i Anna Nowak", "Anna", 1),
        ("Kowal-\nski", "Kowalski", 1),
        ("tel. 600-700-800", "600 700 800", 1),
        ("Nowakowi, Nowaka, Nowak", "Nowak*", 3),
        ("Nowakowi, Nowaka, Nowak", "Nowak", 1),
        ("ŁUKASZ Żak", "łukasz żak", 1),
    ],
)
def test_szukanie_tekstu(tekst, fraza, ile):
    gladka = zamazywanie._POMIJANE.sub("", fraza.rstrip("*").casefold())
    assert len(zamazywanie._znajdz(tekst, {fraza: gladka}, [])) == ile


@pytest.mark.parametrize(
    ("rodzaj", "sa", "nie_ma"),
    [
        ("PESEL", f"nr {PESEL}.", "nr 12345678901, 022101123400"),
        ("numer konta", f"{KONTO} albo PL{KONTO.replace(' ', '')}", "61 1090 1014 0000 0712 1981 2875"),
        ("e-mail", "pisz: jan.nowak@firma.com.pl.", "jan@ firma"),
        ("telefon", "+48 600 700 800, 601702803, 22 1", "faktura 2 600 700,00, NIP 5260250274, 100 200 300 400"),
    ],
)
def test_rodzaje_danych(rodzaj, sa, nie_ma):
    assert zamazywanie._znajdz(sa, {}, [rodzaj])
    assert not zamazywanie._znajdz(nie_ma, {}, [rodzaj])


def test_pole_formularza(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    for i, v in enumerate(("Jan Wzorcowy", "Lublin")):
        c.drawString(50, 720, "Dane:")
        c.acroForm.textfield(name=f"pole{i}", x=100, y=700, width=200, height=20, value=v)
        c.showPage()
    c.save()
    w = zamazywanie.zamaz(tmp_path / "a.pdf", tmp_path / "b.pdf", ["Jan Wzorcowy"], [], [])
    assert w.strony == [1]
    assert "Wzorcowy" not in _wszystko(tmp_path / "b.pdf")
    assert [f["/V"] for f in PdfReader(tmp_path / "b.pdf").get_fields().values()] == ["Lublin"]


def test_skan_mowi_co_dalej_i_przyjmuje_obszar(mcp, wejscie):  # noqa: F811
    narzedzie, lista, praca = mcp(wejscie=wejscie)
    assert "pdf_zamaz" in lista()
    c = canvas.Canvas(str(wejscie / "Skan.pdf"), pagesize=(595, 842))
    skan = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(skan).text((200, 200), "Anna Wzorcowa", fill="black", font_size=40)
    for _ in range(2):
        c.drawImage(ImageReader(skan), 0, 0, 595, 842)
        c.showPage()
    c.save()
    tekst, blad = narzedzie("pdf_zamaz", nazwa="Skan.pdf", teksty=["Anna Wzorcowa"])
    assert blad and "Strony 1-2 to obraz" in tekst and "obszary" in tekst
    tekst, blad = narzedzie(
        "pdf_zamaz",
        nazwa="Skan.pdf",
        obszary=[{"strona": 1, "lewo": 14, "gora": 10, "szerokosc": "40%", "wysokosc": 5}],
    )
    assert not blad, tekst
    assert "Strony 2 to obraz" in tekst
    [plik] = praca.pliki
    assert plik.name == "Skan - zamazany.pdf"
    img = Image.open(io.BytesIO(podglad_plikow.podglad(plik, [1]).dane)).convert("L")
    assert (
        img.getpixel((img.width // 5, img.height // 8)) < 20 and img.getpixel((img.width // 2, img.height // 2)) > 240
    )


def test_zdjecie_bez_ukrytych_danych(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    e = Image.Exif()
    e[0x0110], e[0x0112] = "Telefon Anny", 6
    Image.new("RGB", (400, 200), "white").save(wejscie / "Dowód.jpg", exif=e)
    tekst, blad = narzedzie("pdf_zamaz", nazwa="Dowód.jpg", teksty=["Anna"])
    assert blad and "obszary" in tekst
    tekst, blad = narzedzie(
        "pdf_zamaz", nazwa="Dowód.jpg", obszary=[{"lewo": 0, "gora": 50, "szerokosc": 100, "wysokosc": 50}]
    )
    assert not blad, tekst
    img = Image.open(praca.pliki[0])
    assert img.size == (200, 400) and not img.getexif()
    assert img.getpixel((100, 300))[0] < 10 and img.getpixel((100, 100))[0] > 245


def test_gdy_cos_zostaje_pliku_nie_ma(tmp_path, monkeypatch):
    p = _umowa(tmp_path / "a.pdf")
    monkeypatch.setattr(zamazywanie, "_zostalo", lambda *_: ["Wzorcowa"])
    with pytest.raises(BladPamieci, match="nadal da się znaleźć"):
        zamazywanie.zamaz(p, tmp_path / "b.pdf", ["Wzorcow*"], [], [])
    assert sorted(x.name for x in tmp_path.glob("*.pdf")) == ["a.pdf"]
    assert not list(tmp_path.glob(".zamazany*"))


def test_bledy_mowia_co_dalej(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp(wejscie=wejscie)
    _umowa(wejscie / "Umowa.pdf")
    (wejscie / "Umowa.docx").write_bytes(b"PK")
    for arg, czego in [
        ({"nazwa": "Umowa.pdf"}, "podaj, co zamazać"),
        ({"nazwa": "Umowa.pdf", "teksty": ["x"]}, "za krótki"),
        ({"nazwa": "Umowa.pdf", "teksty": ["Kowalski"]}, "nic nie znalazłem"),
        ({"nazwa": "Umowa.docx", "teksty": ["Anna"]}, "plik_zmien"),
        (
            {"nazwa": "Umowa.pdf", "obszary": [{"strona": 9, "lewo": 1, "gora": 1, "szerokosc": 1, "wysokosc": 1}]},
            "1 do 3",
        ),
        ({"nazwa": "Umowa.pdf", "obszary": [{"lewo": 1}]}, "procentach"),
    ]:
        tekst, blad = narzedzie("pdf_zamaz", **arg)
        assert blad and czego in tekst, tekst
    assert praca.pliki == []


def test_skan_wielostronicowy_nie_gubi_stron(tmp_path):
    p = tmp_path / "umowa.tif"
    Image.new("RGB", (60, 80)).save(p, "TIFF", save_all=True, append_images=[Image.new("RGB", (60, 80))])
    obszar = {"strona": 1, "lewo": 10, "gora": 10, "szerokosc": 20, "wysokosc": 20}
    with pytest.raises(BladPamieci, match="ma 2 stron.*pdf_strony"):
        zamazywanie.zamaz_zdjecie(p, tmp_path / "wynik.jpg", [obszar])
    assert not (tmp_path / "wynik.jpg").exists()
