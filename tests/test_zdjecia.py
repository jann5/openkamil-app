"""Wiele zdjęć naraz: wymiar, logo, format, waga, nazwy z datą. Zdjęcia są rysowane na miejscu."""

import io
import zipfile

import pytest
from PIL import Image, ImageCms, ImageDraw

from openkamil import zdjecia
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików
from tests.test_strony_pdf import _zdjecie

CZERWONY, NIEBIESKI, BIALY = (220, 20, 20), (20, 20, 220), (255, 255, 255)


def _exif(data="", obrot=1, gps=False):
    e = Image.Exif()
    e[0x0112] = obrot
    e[271] = "Aparat Wzorcowy"
    if data:
        e.get_ifd(0x8769)[36867] = data
    if gps:
        e.get_ifd(0x8825)[1] = "N"
        e.get_ifd(0x8825)[2] = (52.0, 13.0, 0.0)
    return e


def _pole(p, szer, wys, kolor=CZERWONY, **kw):
    Image.new("RGB", (szer, wys), kolor).save(p, **kw)
    return p


def _blisko(a, b, ile=12):
    return all(abs(x - y) <= ile for x, y in zip(a, b, strict=False))


def _otworz(praca, nazwa):
    img = Image.open(praca.katalog_wynikow() / nazwa)
    img.load()
    return img


def _logo(p, tlo=None):
    """Niebieskie koło z białym kwadratem w środku, na przezroczystym albo jednolitym tle."""
    img = Image.new("RGBA", (400, 400), (*(tlo or (0, 0, 0)), 255 if tlo else 0))
    r = ImageDraw.Draw(img)
    r.ellipse((100, 100, 300, 300), fill=(*NIEBIESKI, 255))
    r.rectangle((180, 180, 220, 220), fill=(255, 255, 255, 255))
    (img.convert("RGB") if tlo else img).save(p, quality=95)
    return p


def test_kwadrat_z_logo_dla_wielu_zdjec_w_paczce(mcp, wejscie):  # noqa: F811
    for i in range(1, 13):
        _pole(wejscie / f"BUT-{i}.jpg", 800, 400)
    _logo(wejscie / "logo.png")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "zdjecia_zmien",
        pliki=["*"],
        szerokosc=1000,
        wysokosc=1000,
        znak={"logo": "logo.png", "gdzie": "góra lewo", "szerokosc": 10},
        nazwa_paczki="Buty do sklepu",
    )
    assert not blad, tekst
    assert "Gotowe zdjęcia: 12 z 12" in tekst and "1000×1000" in tekst
    assert [p.name for p in praca.pliki] == ["Buty do sklepu.zip"]
    with zipfile.ZipFile(praca.pliki[0]) as z:
        # Logo nie jest zdjęciem do zrobienia, a w paczce zostają nazwy, po których sklep rozpoznaje towar.
        assert sorted(z.namelist()) == sorted(f"BUT-{i}.jpg" for i in range(1, 13))
        img = Image.open(io.BytesIO(z.read("BUT-3.jpg")))
    assert img.size == (1000, 1000)
    assert _blisko(img.getpixel((500, 500)), CZERWONY) and _blisko(img.getpixel((500, 950)), BIALY)
    assert _blisko(img.getpixel((45, 80)), NIEBIESKI) and _blisko(img.getpixel((80, 80)), BIALY)
    assert _blisko(img.getpixel((31, 31)), BIALY)  # przezroczysty róg logo
    assert Image.open(wejscie / "BUT-3.jpg").size == (800, 400)


def test_gotowe_zdjecie_nie_myli_sie_z_oryginalem_i_nie_dostaje_drugiego_logo(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "stół.jpg", 600, 600)
    narzedzie, _, praca = mcp()
    for _ in range(2):
        tekst, blad = narzedzie("zdjecia_zmien", pliki=["*.jpg"], szerokosc=300, wysokosc=300)
        assert not blad, tekst
        assert "Gotowe zdjęcia: 1 z 1" in tekst
    assert [p.name for p in praca.pliki] == ["stół - gotowe.jpg"]


@pytest.mark.parametrize(
    ("jak", "rozmiar", "srodek", "gora"),
    [
        ("całe z tłem", (300, 300), CZERWONY, (240, 240, 240)),
        ("przytnij", (300, 300), CZERWONY, CZERWONY),
        ("bez tła", (300, 150), CZERWONY, CZERWONY),
    ],
)
def test_sposoby_dopasowania(mcp, wejscie, jak, rozmiar, srodek, gora):  # noqa: F811
    _pole(wejscie / "a.png", 800, 400)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "zdjecia_zmien", pliki=["a.png"], szerokosc=300, wysokosc=300, jak=jak, tlo="jasnoszare", nazwy="b"
    )
    assert not blad, tekst
    img = _otworz(praca, praca.pliki[0].name).convert("RGB")
    assert img.size == rozmiar
    assert _blisko(img.getpixel((img.width // 2, img.height // 2)), srodek)
    assert _blisko(img.getpixel((img.width // 2, 3)), gora)


def test_kadr_wybiera_co_zostaje(mcp, wejscie):  # noqa: F811
    img = Image.new("RGB", (400, 800), NIEBIESKI)
    img.paste(CZERWONY, (0, 0, 400, 400))
    img.save(wejscie / "osoba.png")
    narzedzie, _, praca = mcp()
    for kadr, kolor in (("góra", CZERWONY), ("dół", NIEBIESKI)):
        tekst, blad = narzedzie(
            "zdjecia_zmien",
            pliki=["osoba.png"],
            szerokosc=200,
            wysokosc=200,
            jak="przytnij",
            kadr=kadr,
            nazwy=f"{kadr}",
        )
        assert not blad, tekst
        img = _otworz(praca, praca.pliki[-1].name)
        assert _blisko(img.getpixel((100, 5)), kolor) and _blisko(img.getpixel((100, 194)), kolor)


def test_telefon_heic_na_jpg_prosto_i_bez_miejsca(mcp, wejscie):  # noqa: F811
    import pillow_heif

    pillow_heif.register_heif_opener()
    _pole(wejscie / "IMG_1.heic", 640, 480, exif=_exif("2026:05:12 10:15:00", gps=True).tobytes())
    img = Image.new("RGB", (600, 400), CZERWONY)
    img.paste(NIEBIESKI, (0, 0, 300, 400))
    img.save(wejscie / "IMG_2.jpg", quality=95, exif=_exif("2026:05:11 09:00:00", obrot=6, gps=True).tobytes())
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["IMG*"], format="jpg", nazwy="Budowa {data} {nr}")
    assert not blad, tekst
    # Numery od najstarszego, choć na liście był drugi.
    assert [p.name for p in praca.pliki] == ["Budowa 2026-05-11 01.jpg", "Budowa 2026-05-12 02.jpg"]
    pion = _otworz(praca, "Budowa 2026-05-11 01.jpg")
    assert pion.size == (400, 600) and _blisko(pion.getpixel((200, 50)), NIEBIESKI)
    for p in praca.pliki:
        img = Image.open(p)
        assert img.format == "JPEG" and not dict(img.getexif()) and b"Aparat Wzorcowy" not in p.read_bytes()


def test_same_nazwy_nie_ruszaja_zdjecia(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "IMG_20260512_101500.jpg", 60, 40)
    _pole(wejscie / "widok.jpg", 60, 40)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["*.jpg"], nazwy="{data} {nr}", nr_od=7)
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == ["2026-05-12 07.jpg", "bez daty 08.jpg"]
    assert praca.pliki[0].read_bytes() == (wejscie / "IMG_20260512_101500.jpg").read_bytes()
    assert "Bez daty zrobienia (1): widok.jpg" in tekst and "Zmieniły się tylko nazwy" in tekst


@pytest.mark.parametrize("format_", ["jpg", "webp", "png"])
def test_waga_pliku(mcp, wejscie, format_):  # noqa: F811
    _zdjecie(1600, 1200).save(wejscie / "duze.jpg", quality=98)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["duze.jpg"], max_kb=150, format=format_, nazwy="lekkie")
    assert not blad, tekst
    assert praca.pliki[0].stat().st_size <= 150 * 1024
    assert min(Image.open(praca.pliki[0]).size) > 200
    assert "nie zeszły" not in tekst


def test_waga_ktorej_nie_da_sie_osiagnac_jest_powiedziana(mcp, wejscie):  # noqa: F811
    _zdjecie(1600, 1200).save(wejscie / "duze.jpg", quality=95)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["duze.jpg"], max_kb=5, szerokosc=1500, wysokosc=1500)
    assert not blad and "nie zeszły do podanej wagi: duze.jpg" in tekst
    assert Image.open(praca.pliki[0]).size == (1500, 1500)


def test_logo_na_jednolitym_tle(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "a.png", 1000, 1000)
    _logo(wejscie / "logo.jpg", tlo=BIALY)
    narzedzie, _, praca = mcp()
    znak = {"logo": "logo.jpg", "gdzie": "środek", "szerokosc": 40}
    tekst, _ = narzedzie("zdjecia_zmien", pliki=["a.png"], znak=znak, nazwy="prostokat")
    assert "Logo ma własne tło" in tekst
    assert _blisko(_otworz(praca, praca.pliki[-1].name).getpixel((310, 310)), BIALY)
    tekst, _ = narzedzie("zdjecia_zmien", pliki=["a.png"], znak={**znak, "bez_tla": True}, nazwy="samo")
    assert "Logo ma własne tło" not in tekst
    img = _otworz(praca, praca.pliki[-1].name)
    assert _blisko(img.getpixel((310, 310)), CZERWONY)  # tło zniknęło
    assert _blisko(img.getpixel((500, 400)), NIEBIESKI) and _blisko(img.getpixel((500, 500)), BIALY)  # środek został


def test_napis_i_krycie(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "a.png", 900, 600, (90, 90, 90))
    narzedzie, _, praca = mcp()
    for gdzie, nazwa in (("dół prawo", "rog"), ("wszędzie", "caly")):
        tekst, blad = narzedzie(
            "zdjecia_zmien", pliki=["a.png"], znak={"napis": "Żółta Łódź", "gdzie": gdzie}, nazwy=nazwa
        )
        assert not blad, tekst
    rog, caly = (_otworz(praca, p.name).convert("L") for p in praca.pliki)
    lewa_gora = (0, 0, 450, 300)
    assert rog.crop(lewa_gora).getextrema() == (90, 90) and rog.getextrema()[1] > 250
    najjasniejszy = caly.crop(lewa_gora).getextrema()[1]
    assert 130 < najjasniejszy < 200  # półprzezroczysty


def test_przezroczyste_tlo(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "a.jpg", 400, 200)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["a.jpg"], szerokosc=200, wysokosc=200, tlo="przezroczyste")
    assert not blad, tekst
    img = _otworz(praca, "a.png")
    assert img.mode == "RGBA" and img.getpixel((100, 5))[3] == 0 and img.getpixel((100, 100))[3] == 255
    tekst, blad = narzedzie(
        "zdjecia_zmien", pliki=["a.jpg"], szerokosc=200, wysokosc=200, tlo="przezroczyste", format="jpg"
    )
    assert blad and "png albo webp" in tekst


def test_przezroczysty_png_na_jpg_dostaje_podane_tlo(mcp, wejscie):  # noqa: F811
    _logo(wejscie / "znak.png")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["znak.png"], format="jpg")
    assert not blad, tekst
    assert _blisko(_otworz(praca, "znak.jpg").getpixel((5, 5)), BIALY)


def test_uszkodzone_nie_zatrzymuje_reszty(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "dobre.jpg", 500, 500)
    (wejscie / "zle.jpg").write_bytes(b"\xff\xd8\xff\xe0 to nie jest zdjecie")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["*.jpg"], szerokosc=100)
    assert not blad and "1 z 2" in tekst and "NIE ZROBIONE (1)" in tekst and "zle.jpg" in tekst
    assert len(praca.pliki) == 1
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["zle.jpg"], szerokosc=100)
    assert blad and "uszkodzony" in tekst
    assert not [p for p in praca.katalog_wynikow().iterdir() if p.name.startswith(".zdjecia")]


def test_male_zdjecie_jest_zgloszone_a_proporcje_go_nie_powiekszaja(mcp, wejscie):  # noqa: F811
    _pole(wejscie / "mini.jpg", 200, 100)
    narzedzie, _, praca = mcp()
    tekst, _ = narzedzie("zdjecia_zmien", pliki=["mini.jpg"], szerokosc=1000, wysokosc=1000, nazwy="duze")
    assert "nieostre: mini.jpg" in tekst
    tekst, _ = narzedzie("zdjecia_zmien", pliki=["mini.jpg"], szerokosc=1000, nazwy="takie samo")
    assert "nieostre" not in tekst and Image.open(praca.pliki[-1]).size == (200, 100)


def test_zdjecia_z_paczki_zip(mcp, wejscie):  # noqa: F811
    with zipfile.ZipFile(wejscie / "od klienta.zip", "w") as z:
        for i in (10, 2):
            b = io.BytesIO()
            _pole(b, 300, 200, format="JPEG")
            z.writestr(f"sala/foto {i}.jpg", b.getvalue())
        z.writestr("opis.txt", "notatka")
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", pliki=["od klienta.zip"], szerokosc=150, nazwy="Sala {nr} ({nazwa})")
    assert not blad, tekst
    assert [p.name for p in praca.pliki] == ["Sala 01 (foto 2).jpg", "Sala 02 (foto 10).jpg"]


def test_szerokie_kolory_telefonu_i_druk(wejscie):  # noqa: F811
    # Zdjęcie z profilem, który nie jest sRGB: kolor musi się przeliczyć, a obrót z aparatu nadal działać.
    profil = ImageCms.ImageCmsProfile(ImageCms.createProfile("XYZ")).tobytes()
    p = _pole(wejscie / "p3.jpg", 40, 20, (128, 128, 128), icc_profile=profil, exif=_exif(obrot=6).tobytes())
    img = zdjecia._otworz(p)
    assert img.size == (20, 40) and not img.info
    Image.new("CMYK", (30, 30), (0, 255, 255, 0)).save(wejscie / "druk.jpg")
    img = zdjecia._otworz(wejscie / "druk.jpg")
    assert img.mode == "RGB" and img.getpixel((5, 5))[0] > 200 and img.getpixel((5, 5))[2] < 60


@pytest.mark.parametrize(
    ("dane", "co"),
    [
        ({}, "podaj, co zrobić"),
        ({"szerokosc": 0}, "od 1 do"),
        ({"szerokosc": 100, "wysokosc": 100, "tlo": "burakowe"}, "biały"),
        ({"znak": {"logo": "logo.png", "napis": "x"}}, "jedno z dwojga"),
        ({"znak": {"logo": "nasze.png"}}, "nie ma pliku"),
        ({"nazwy": "{klient}"}, "nie znam {klient}"),
        ({"obroc": 45}, "90, 180"),
        ({"pliki": ["1_faktury_listopad.csv"], "szerokosc": 10}, "to nie zdjęcie"),
        ({"pliki": ["*.gif"], "szerokosc": 10}, "żadne zdjęcie nie pasuje"),
    ],
)
def test_bledy_mowia_co_dalej(mcp, wejscie, dane, co):  # noqa: F811
    _pole(wejscie / "a.jpg", 50, 50)
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie("zdjecia_zmien", **{"pliki": ["a.jpg"], **dane})
    assert blad and co in tekst
    assert praca.pliki == []


def test_miniatury_pokazuja_wszystkie(tmp_path):
    lista = [zdjecia.Zdjecie(_pole(tmp_path / f"{i}.jpg", 90, 60), "", 90, 60) for i in range(40)]
    img = Image.open(io.BytesIO(zdjecia.arkusz(lista)))
    assert img.width == 1560 and img.height < 1300


@pytest.mark.parametrize(
    ("nazwa", "rgb"),
    [
        ("białe", BIALY),
        ("Czarna", (0, 0, 0)),
        ("niebieskie", (30, 80, 180)),
        ("#102030", (16, 32, 48)),
        ("F0F0F0", (240, 240, 240)),
    ],
)
def test_kolory(nazwa, rgb):
    assert zdjecia.kolor(nazwa) == rgb
