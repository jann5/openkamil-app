"""Etykiety z listy: kody, które da się zeskanować, miejsce na arkuszu, kopie, pomyłki w kodach."""

import openpyxl
import pypdfium2 as pdfium
import pytest

from openkamil import etykiety as et
from openkamil import seria
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

DOBRY = "5901234123457"


def _lista(kolumny, *wiersze):
    return seria.z_danych({"kolumny": kolumny, "wiersze": [list(w) for w in wiersze]})


def _bity(k):
    b = ["0"] * k.modulow
    for od, dl in k.kreski:
        b[od : od + dl] = "1" * dl
    return "".join(b)


def _strony(plik):
    d = pdfium.PdfDocument(plik)
    try:
        return [s.get_textpage().get_text_bounded() for s in d]
    finally:
        d.close()


def _miejsca(plik, slowo):
    """Środki napisu na pierwszej stronie w mm od lewego górnego rogu."""
    d = pdfium.PdfDocument(plik)
    try:
        t, wys = d[0].get_textpage(), d[0].get_height()
        s, wynik = t.search(slowo), []
        while m := s.get_next():
            lewo, dol, prawo, gora = t.get_rect(t.count_rects(*m) - 1)
            wynik.append(((lewo + prawo) / 2 / et.MM, (wys - (dol + gora) / 2) / et.MM))
        return wynik
    finally:
        d.close()


# --- kody ---


def test_ean13_ma_dokladnie_taki_wzor_jak_w_normie():
    wzor = "10100010110100111011001100100110111101001110101010110011011011001000010101110010011101000100101"
    assert _bity(et._kod(DOBRY, et.EAN13)) == wzor


def test_ean8_ma_67_modulow_i_straznikow():
    b = _bity(et._kod("96385074", et.EAN8))
    assert len(b) == 67 and b.startswith("1010001011") and b[31:36] == "01010" and b.endswith("101")


def test_code128_kreski_sa_ciemne_a_przerwy_jasne():
    b = _bity(et._kod("Ab-1", et.CODE128))
    assert b.startswith("11010010000")  # start zestawu B
    assert b.endswith("1100011101011")  # stop
    assert b[11:22] == "10100011000"  # litera A
    assert len(b) == 11 * 6 + 13


def test_qr_ma_trzy_narozniki():
    s = et._kod("Zażółć gęślą jaźń", et.QR).siatka
    n = len(s)
    for r, k in ((0, 0), (0, n - 7), (n - 7, 0)):
        assert all(s[r][k : k + 7]) and s[r + 1][k : k + 7] == (True, *[False] * 5, True)


@pytest.mark.parametrize(
    ("kod", "wynik"),
    [
        (DOBRY, DOBRY),
        ("5 901234 123457", DOBRY),
        ("96385074", "96385074"),
        ("12345678905", "0012345678905"),  # zera zgubione przez Excela
        ("036000291452", "0036000291452"),  # kod z USA
        ("5901234123456", ""),
        ("5901243123457", ""),  # zamienione cyfry
        ("590123412345", ""),
    ],
)
def test_ean_poprawny_zostaje_a_pomylka_nie(kod, wynik):
    assert et._ean(kod) == wynik


@pytest.mark.parametrize(
    ("kody", "rodzaj"),
    [
        ([DOBRY, "5901234123456"], et.EAN13),
        (["96385074", "73513537"], et.EAN8),
        (["MAG-001", "MAG-002"], et.CODE128),
        (["https://przyklad.pl/towar/1234567890"], et.QR),
        (["ŁM-1"], et.QR),
    ],
)
def test_rodzaj_kodu_dobiera_sie_sam(kody, rodzaj):
    assert et._rodzaj(kody, "auto") == rodzaj


# --- arkusz ---


@pytest.mark.parametrize(
    ("rozmiar", "na_kartce"),
    [("70x37", 24), ("63,5 x 38,1 mm", 21), ("38.1×21.2", 65), ("105 na 148", 4), ("50x30", 36)],
)
def test_rozmiar_z_opakowania(rozmiar, na_kartce):
    assert et.arkusz(rozmiar).na_stronie == na_kartce


def test_siatka_stoi_na_srodku_kartki():
    a = et.arkusz("63.5x38.1")
    lewo, gora = a.miejsce(0)
    prawo, dol = a.miejsce(20)
    assert lewo == pytest.approx(210 - prawo - 63.5) and gora == pytest.approx(297 - dol - 38.1)


def test_nietypowy_arkusz_i_za_duzo_naklejek():
    assert et.arkusz("60x40", kolumn=3, rzedow=7, odstep=5).miejsce(1)[0] == pytest.approx(10 + 65)
    with pytest.raises(BladPamieci, match="nie mieści się na A4"):
        et.arkusz("70x37", kolumn=4)
    with pytest.raises(BladPamieci, match="70x37"):
        et.arkusz("średnie")


def test_etykiety_ida_kolejno_od_wolnej_naklejki(tmp_path):
    a = et.arkusz("70x37")
    w = et.zrob(tmp_path / "e.pdf", _lista(["N"], ["AAA"], ["BBB"]), a, [et.Linia("{N}")], od_naklejki=6, srodek=True)
    assert (w.etykiet, w.stron) == (2, 1)
    for slowo, i in (("AAA", 5), ("BBB", 6)):
        [(x, y)] = _miejsca(tmp_path / "e.pdf", slowo)
        lewo, gora = a.miejsce(i)
        assert x == pytest.approx(lewo + 35, abs=1) and y == pytest.approx(gora + 18.5, abs=2)


def test_nic_nie_wychodzi_na_brzeg_kartki_ktorego_drukarka_nie_drukuje(tmp_path):
    a = et.arkusz("70x37")
    long = "Bardzo długa nazwa towaru, która zajmuje całą szerokość naklejki i jeszcze trochę"
    et.zrob(tmp_path / "e.pdf", _lista(["N", "E"], *[[long, DOBRY]] * 24), a, [et.Linia("{N}")], kod="{E}")
    d = pdfium.PdfDocument(tmp_path / "e.pdf")
    obraz = d[0].render(scale=2).to_pil().convert("L")
    d.close()
    ramka = obraz.point(lambda v: 255 if v < 128 else 0).getbbox()
    assert ramka[0] >= 3.9 * et.MM * 2 and ramka[2] <= obraz.width - 3.9 * et.MM * 2


def test_rolka_ma_strone_wielkosci_etykiety(tmp_path):
    w = et.zrob(
        tmp_path / "e.pdf", _lista(["S"], ["A-1"], ["A-2"]), et.arkusz("50x30", rolka=True), [], kod="{S}", kopie="2"
    )
    d = pdfium.PdfDocument(tmp_path / "e.pdf")
    assert (w.etykiet, w.stron, len(d)) == (4, 4, 4)
    assert d[0].get_size() == pytest.approx((50 * et.MM, 30 * et.MM), abs=0.1)
    d.close()


# --- tekst i dane ---


def test_linia_bez_danych_znika_a_kopie_sa_z_kolumny(tmp_path):
    lista = _lista(["N", "U", "Ile"], ["Anna", "Długa 1", "2"], ["Bartek", "", "1"], ["Celina", "Krótka 2", "0"])
    w = et.zrob(tmp_path / "e.pdf", lista, et.arkusz("70x37"), [et.Linia("{N}"), et.Linia("ul. {U}")], kopie="{Ile}")
    tekst = _strony(tmp_path / "e.pdf")[0]
    assert w.etykiet == 3 and tekst.count("Anna") == 2 and tekst.count("ul.") == 2 and "Celina" not in tekst


def test_zla_liczba_kopii_wraca_do_poprawy(tmp_path):
    lista = _lista(["N", "Ile"], ["Anna", "dużo"], ["Bartek", "3 szt."], ["Celina", ""])
    w = et.zrob(tmp_path / "e.pdf", lista, et.arkusz("70x37"), [et.Linia("{N}")], kopie="{Ile}")
    assert w.etykiet == 3 and len(w.pominiete) == 2 and "Anna" in w.pominiete[0]


def test_za_mala_naklejka_mowi_co_zrobic(tmp_path):
    with pytest.raises(BladPamieci, match="większą naklejkę albo rodzaj_kodu QR"):
        et.zrob(tmp_path / "e.pdf", _lista(["S"], ["DLUGI-SYMBOL-1234/ABC"]), et.arkusz("30x15"), [], kod="{S}")
    with pytest.raises(BladPamieci, match="mniej linii"):
        et.zrob(tmp_path / "e.pdf", _lista(["S"], ["bardzo długi opis " * 30]), et.arkusz("38x21"), [et.Linia("{S}")])


# --- narzędzie ---


@pytest.fixture
def towary(wejscie):  # noqa: F811
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Nazwa", "EAN", "Cena", "Ilość"])
    ws.append(["Śruba M8", int(DOBRY), 4.5, 2])
    ws.append(["Żel Łąka", 12345678905, 12, 1])
    ws.append(["Kubek", 5901234123456, 20, 1])
    ws["C2"].number_format = ws["C3"].number_format = '#,##0.00 "zł"'
    wb.save(wejscie / "towary.xlsx")


def test_etykiety_z_excela(mcp, towary):  # noqa: F811
    narzedzie, _, praca = mcp()
    tekst, blad = narzedzie(
        "etykiety_utworz",
        nazwa="etykiety",
        lista="towary.xlsx",
        linie=["{Nazwa}", {"tekst": "{Cena}", "wielkosc": "duża"}],
        kod="{EAN}",
        kopie="{Ilość}",
    )
    assert not blad, tekst
    assert "etykiet: 3" in tekst and "EAN-13" in tekst and "100%" in tekst
    assert "BEZ ETYKIETY (1)" in tekst and "Kubek" in tekst and "cyfra kontrolna" in tekst
    strona = _strony(praca.katalog_wynikow() / "etykiety.pdf")[0]
    assert strona.count("Śruba M8") == 2 and "4,50 zł" in strona and "0012345678905" in strona and "Kubek" not in strona


@pytest.mark.parametrize(
    ("dane", "slowo"),
    [
        ({"linie": ["{Nazwa}"]}, "lista"),
        ({"lista": "towary.xlsx"}, "linie"),
        ({"lista": "towary.xlsx", "linie": ["{Kolor}"]}, "Kolor"),
        ({"lista": "towary.xlsx", "linie": ["{Nazwa}"], "od_naklejki": 30}, "od 1 do 24"),
        ({"lista": "towary.xlsx", "kod": "{EAN}", "rodzaj_kodu": "PDF417"}, "qr"),
        ({"lista": "towary.xlsx", "linie": [{"tekst": "{Nazwa}", "wielkosc": "ogromna"}]}, "duża"),
    ],
)
def test_bledy_mowia_co_poprawic(mcp, towary, dane, slowo):  # noqa: F811
    narzedzie, _, _ = mcp()
    tekst, blad = narzedzie("etykiety_utworz", nazwa="e", **dane)
    assert blad and slowo in tekst, tekst
