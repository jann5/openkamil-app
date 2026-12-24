"""Druki PDF: Kamil wypełnia pola i wykropkowane miejsca, widzi, co wpisał człowiek, i nie psuje reszty strony."""

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, RectangleObject, TextStringObject
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import podglad_plikow, zmiany_pdf
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików


def _pop(plik, zmien):
    w = PdfWriter(clone_from=str(plik))
    zmien(w, {a.get_object().get("/T"): a.get_object() for s in w.pages for a in s.get("/Annots", [])})
    w.write(str(plik))
    return plik


@pytest.fixture
def druk(tmp_path):
    plik = tmp_path / "Wniosek.pdf"
    pl._czcionki()
    c = canvas.Canvas(str(plik))
    c.setFont("Kamil", 10)
    f = c.acroForm
    c.drawString(50, 752, "Imię i nazwisko:")
    f.textfield(name="Text1", x=150, y=745, width=200, height=20)
    c.drawString(370, 752, "Dział:")
    f.choice(name="dzial", options=[("A", "S"), ("B", "K")], value="S", x=410, y=745, width=120, height=20)
    c.drawString(50, 712, "PESEL:")
    f.textfield(name="pesel", x=150, y=705, width=220, height=20, maxlen=11, fieldFlags="comb")
    for i, (v, t) in enumerate([("w", "wypoczynkowy"), ("b", "bezpłatny")]):
        f.radio(name="rodzaj", value=v, x=150 + i * 120, y=668, size=14, selected=False)
        c.drawString(170 + i * 120, 672, t)
    f.checkbox(name="zgoda", x=150, y=630, size=14)
    c.drawString(170, 634, "Znam regulamin")
    f.textfield(name="opis", x=150, y=560, width=200, height=40, fieldFlags="multiline", maxlen=2000)
    f.textfield(name="stale", x=150, y=493, width=60, height=20, fieldFlags="readOnly", value="7")
    c.save()

    def popraw(_, pola):
        pary = [("S", "Sprzedaż"), ("K", "Księgowość")]
        pola["dzial"][NameObject("/Opt")] = ArrayObject([ArrayObject(map(TextStringObject, x)) for x in pary])

    return _pop(plik, popraw)


@pytest.fixture
def wydruk(tmp_path):
    plik = tmp_path / "Protokół.pdf"
    pl._czcionki()
    c = canvas.Canvas(str(plik))
    c.setFont("Kamil", 10)
    c.drawString(50, 750, "Data odbioru: ..............................  Miejsce: ..............................")
    c.drawString(50, 725, "Odbierający")
    c.line(130, 722, 350, 722)
    c.rect(50, 618, 10, 10)
    c.drawString(66, 620, "z kluczami")
    c.rect(200, 618, 10, 10)
    c.drawString(216, 620, "bez kluczy")
    for x in (50, 250, 450):
        c.line(x, 520, x, 580)
    for y in (520, 560, 580):
        c.line(50, y, 450, y)
    c.drawString(55, 566, "Nazwa")
    c.drawString(255, 566, "Ilość")
    c.save()
    return plik


def _zmien(plik, *zmiany):
    cel = plik.with_name("po.pdf")
    opisy, uwagi, strony = zmiany_pdf.zmien(plik, cel, list(zmiany))
    return cel, opisy, " ".join(uwagi), strony


def _slowa(plik, strona=0):
    """Słowo -> (x, y) na stronie, tak jak widzi je czytnik PDF."""
    z = zmiany_pdf._rozloz(plik, {strona})[strona]
    return lambda t: (z.boki[(i := z.tekst.index(t))][0], z.baza[i], z.boki[i + len(t) - 1][2])


# --- pola -------------------------------------------------------------------------------------------------------------
def test_pola_wypelnione_i_widoczne(druk):
    puste = podglad_plikow.podglad(druk).dane
    cel, _, uwagi, _ = _zmien(
        druk,
        {"pole": "Imię i nazwisko", "wartosc": "Zażółć Gęślą-Jaźń"},  # po opisie z kartki, nie po „Text1”
        {"pole": "dzial", "wartosc": "księgowość"},
        {"pole": "pesel", "wartosc": "90010112345"},
        {"pole": "rodzaj", "wartosc": "bezpłatny"},
        {"pole": "zgoda", "wartosc": True},
    )
    tekst = pl.czytaj(cel)
    for t in ("„Zażółć Gęślą-Jaźń”", "„Księgowość”", "„90010112345”", ": „bezpłatny”", ": zaznaczona"):
        assert t in tekst
    pola = PdfReader(cel).get_fields()
    assert pola["dzial"]["/V"] == "K" and pola["rodzaj"]["/V"] == "/b" and pola["zgoda"]["/V"] == "/Yes"
    assert "„opis”" in uwagi and "stale" not in uwagi
    assert podglad_plikow.podglad(cel).dane != puste
    # Wygląd pola ma własną czcionkę z polskimi literami, a nie Helveticę z formularza.
    w = next(a.get_object() for a in PdfReader(cel).pages[0]["/Annots"] if a.get_object().get("/T") == "Text1")
    czcionki = w["/AP"]["/N"]["/Resources"]["/Font"]
    assert any("DejaVu" in str(f.get_object()["/BaseFont"]) for f in czcionki.values())


def test_czyszczenie_i_odznaczenie(druk):
    a, *_ = _zmien(druk, {"pole": "Text1", "wartosc": "Jan"}, {"pole": "zgoda", "wartosc": "tak"})
    b = a.with_name("drugi.pdf")
    zmiany_pdf.zmien(a, b, [{"pole": "Text1", "wartosc": None}, {"pole": "zgoda", "wartosc": "nie"}])
    tekst = pl.czytaj(b)
    assert "strona 1): niezaznaczona" in tekst and "„Jan”" not in tekst


@pytest.mark.parametrize(
    ("zmiana", "rada"),
    [
        ({"pole": "pesel", "wartosc": "900101-12345"}, "najwyżej 11"),
        ({"pole": "dzial", "wartosc": "Kadry"}, "„Księgowość”"),
        ({"pole": "rodzaj", "wartosc": "macierzyński"}, "„wypoczynkowy”"),
        ({"pole": "zgoda", "wartosc": "może"}, "tak albo nie"),
        ({"pole": "stale", "wartosc": "9"}, "zablokował"),
        ({"pole": "opis", "wartosc": "długi tekst " * 60}, "Skróć"),
        ({"pole": "Nazwisko panieńskie", "wartosc": "x"}, "Najbliżej"),
        ({"pole": "Text1", "wartosc": "漢字"}, "Zapisz je inaczej"),
        ({"pole": "Text1", "znajdz": "a"}, "bez: znajdz"),
    ],
)
def test_blad_mowi_co_dalej_i_nic_nie_zapisuje(druk, zmiana, rada):
    with pytest.raises(BladPamieci, match="zmiana 2: ") as e:
        _zmien(druk, {"pole": "Text1", "wartosc": "Jan"}, zmiana)
    assert rada in str(e.value) and not druk.with_name("po.pdf").exists()


def test_podpis_zostaje_dla_czlowieka(druk):
    def na_podpis(_, pola):
        pola["stale"].update({NameObject("/FT"): NameObject("/Sig"), NameObject("/Ff"): NumberObject(0)})
        pola["stale"].pop("/V", None)

    _pop(druk, na_podpis)
    assert "dla człowieka" in pl.czytaj(druk)
    with pytest.raises(BladPamieci, match="zostaw je puste"):
        _zmien(druk, {"pole": "stale", "wartosc": "Jan"})
    assert "Podpis zostaje dla człowieka" in _zmien(druk, {"pole": "Text1", "wartosc": "Jan"})[2]
    _pop(druk, lambda _, pola: pola["stale"].update({NameObject("/V"): DictionaryObject()}))
    with pytest.raises(BladPamieci, match="unieważnia podpis"):
        _zmien(druk, {"pole": "Text1", "wartosc": "Jan"})


def test_xfa(druk, wydruk):
    """Mieszany formularz działa dalej bez starej warstwy XFA; sam XFA dostaje radę, co zrobić z plikiem."""

    def xfa(w, _):
        af = w.root_object.setdefault(NameObject("/AcroForm"), DictionaryObject()).get_object()
        af[NameObject("/XFA")] = TextStringObject("<xdp/>")

    cel, *_ = _zmien(_pop(druk, xfa), {"pole": "Text1", "wartosc": "Jan"})
    assert "/XFA" not in PdfReader(cel).trailer["/Root"]["/AcroForm"]
    _pop(wydruk, xfa)
    assert "Adobe Reader" in pl.czytaj(wydruk)
    with pytest.raises(BladPamieci, match="Zapisz jako PDF"):
        _zmien(wydruk, {"po": "Miejsce", "wstaw": "Łódź"})


def test_hasla_i_blokada(druk):
    def zaszyfruj(nazwa, haslo, prawa):
        w = PdfWriter(clone_from=str(druk))
        w.encrypt(haslo, "wlasciciel", permissions_flag=prawa, algorithm="RC4-128")
        w.write(str(p := druk.with_name(nazwa)))
        return p

    with pytest.raises(BladPamieci, match="hasł"):
        _zmien(zaszyfruj("a.pdf", "tajne", -1), {"pole": "Text1", "wartosc": "Jan"})
    with pytest.raises(BladPamieci, match="zablokował zmiany"):
        _zmien(zaszyfruj("b.pdf", "", 4), {"pole": "Text1", "wartosc": "Jan"})
    cel, _, uwagi, _ = _zmien(zaszyfruj("c.pdf", "", 4 | 256), {"pole": "Text1", "wartosc": "Jan"})
    assert "„Jan”" in pl.czytaj(cel) and "blokadę" in uwagi


def test_jedno_pole_w_kilku_miejscach_i_obrot(druk):
    def drugie(w, pola):
        kopia = DictionaryObject({k: v for k, v in pola["Text1"].items() if k != "/AP"})
        kopia[NameObject("/Rect")] = ArrayObject(map(NumberObject, (50, 100, 70, 300)))
        kopia[NameObject("/MK")] = DictionaryObject({NameObject("/R"): NumberObject(90)})
        del kopia["/T"]
        kopia[NameObject("/Parent")] = pola["Text1"].indirect_reference
        w.pages[0]["/Annots"].append(w._add_object(kopia))

    cel, *_ = _zmien(_pop(druk, drugie), {"pole": "Text1", "wartosc": "Anna Wzorcowa"})
    wygl = [a.get_object()["/AP"]["/N"] for a in PdfReader(cel).pages[0]["/Annots"] if "/MK" in a.get_object()]
    obrocony = next(x for x in wygl if "/Matrix" in x and x["/Matrix"][0] == 0)
    assert [float(x) for x in obrocony["/BBox"]] == [0, 0, 200, 20]
    assert pl.czytaj(cel).count("„Anna Wzorcowa”") == 1


# --- tekst na stronie --------------------------------------------------------------------------------------------------
def test_kropki_linie_tabela_i_kratka(wydruk):
    cel, _, uwagi, _ = _zmien(
        wydruk,
        {"po": "Data odbioru", "wstaw": "5 grudnia 2026"},
        {"po": "Odbierający", "wstaw": "Józef Źdźbło"},
        {"po": "Nazwa", "gdzie": "pod", "wstaw": "Drzwi"},
        {"po": "bez kluczy", "gdzie": "kratka"},
    )
    gdzie = _slowa(cel)
    x, y, _ = gdzie("5 grudnia 2026")
    assert 115 < x < 130 and 750 < y < 755  # od początku kropek, tuż nad nimi
    x, y, _ = gdzie("Józef Źdźbło")
    assert 130 < x < 134 and 722 < y < 727
    x, y, _ = gdzie("Drzwi")
    assert 50 < x < 60 and 540 < y < 553  # w komórce pod nagłówkiem, nie na ramce
    x, y, _ = gdzie("X")
    assert 200 < x < 210 and 616 < y < 625
    assert "„Data odbioru:" not in uwagi and "Miejsce:” (strona 1)" in uwagi
    assert "Data odbioru" in pl.czytaj(cel)


def test_miejsce_na_skanie_i_druga_strona(tmp_path):
    plik = tmp_path / "skan.pdf"
    c = canvas.Canvas(str(plik))
    for _ in range(2):
        c.rect(100, 100, 300, 300)
        c.showPage()
    c.save()
    with pytest.raises(BladPamieci, match="skan"):
        _zmien(plik, {"po": "Imię", "wstaw": "Jan"})
    cel, _, _, strony = _zmien(plik, {"strona": 2, "x": 20, "y": 50, "wstaw": "Jan\nWzorcowy"})
    x, y, _ = _slowa(cel, 1)("Jan")
    assert strony == [2] and abs(x - 0.2 * 595) < 3 and abs(y - 0.5 * 842) < 2
    assert _slowa(cel, 1)("Wzorcowy")[1] < y - 8


def test_strona_obrocona_i_przesunieta(tmp_path):
    """Tekst staje tak, jak się czyta, także gdy strona jest obrócona w ustawieniach albo nie zaczyna się od zera."""
    plik = tmp_path / "obrot.pdf"
    c = canvas.Canvas(str(plik), pagesize=(400, 600))
    c.rotate(90)
    c.drawString(50, -100, "Nazwisko: ....................")
    c.save()
    w = PdfWriter(clone_from=str(plik))
    w.pages[0].rotate(90)
    w.write(str(plik))
    cel, *_ = _zmien(plik, {"po": "Nazwisko", "wstaw": "Wzorcowa"})
    (x, y, _), (x2, y2, _) = _slowa(cel)("Nazwisko"), _slowa(cel)("Wzorcowa")
    assert PdfReader(cel).pages[0].rotation == 0 and x2 > x + 30 and abs(y - y2) < 5

    c = canvas.Canvas(str(plik))
    c.drawString(-100, 300, "Miasto: ....................")
    c.save()
    w = PdfWriter(clone_from=str(plik))
    for ramka in ("mediabox", "cropbox"):
        setattr(w.pages[0], ramka, RectangleObject((-200, 0, 300, 700)))
    w.write(str(plik))
    cel, *_ = _zmien(plik, {"po": "Miasto", "wstaw": "Radom"})
    assert -70 < _slowa(cel)("Radom")[0] < -50


@pytest.mark.parametrize(
    ("zmiana", "rada"),
    [
        ({"po": "kluczy", "gdzie": "obok", "wstaw": "x"}, None),
        ({"po": "klucz", "wstaw": "x"}, "Podaj ktore"),
        ({"po": "Data odbioru", "wstaw": "bardzo długi tekst " * 8}, "nie mieści się"),
        ({"po": "Miejsce zamieszkania", "wstaw": "x"}, "Najbliżej"),
        ({"po": "Odbierający", "gdzie": "kratka"}, "nie widać kratki"),
        ({"x": 5, "y": 5, "wstaw": "x"}, "razem: strona, x i y"),
        ({"strona": 9, "x": 5, "y": 5, "wstaw": "x"}, "strony od 1 do 1"),
        ({"pole": "nazwisko", "wartosc": "x"}, "nie ma pól"),
        ({"znajdz": "Nazwa", "zamien": "Towar"}, "poproś o plik Word"),
    ],
)
def test_bledy_na_stronie(wydruk, zmiana, rada):
    if rada is None:
        assert _zmien(wydruk, zmiana)[1]
        return
    with pytest.raises(BladPamieci) as e:
        _zmien(wydruk, zmiana)
    assert rada in str(e.value)


# --- przez narzędzie --------------------------------------------------------------------------------------------------
def test_druk_przez_kamila(mcp, wejscie, druk, wydruk):  # noqa: F811
    for p in (druk, wydruk):
        p.rename(wejscie / p.name)
    przed = (wejscie / druk.name).read_bytes()
    narzedzie, _, praca = mcp(wejscie=wejscie)
    tekst, blad = narzedzie("plik_czytaj", nazwa="Wniosek.pdf")
    assert not blad and "„Text1”, przy „Imię i nazwisko:”" in tekst
    tekst, blad = narzedzie("plik_zmien", nazwa="Wniosek.pdf", zmiany=[{"pole": "Text1", "wartosc": "Anna Wzorcowa"}])
    assert not blad and "Puste pola" in tekst and "Podgląd Wniosek.pdf" in tekst
    assert (wejscie / druk.name).read_bytes() == przed and [p.name for p in praca.pliki] == ["Wniosek.pdf"]
    # Druga poprawka idzie na wypełnionym druku, a pierwsza zostaje.
    narzedzie("plik_zmien", nazwa="Wniosek.pdf", zmiany=[{"pole": "zgoda", "wartosc": True}])
    tekst, _ = narzedzie("plik_czytaj", nazwa="Wniosek.pdf")
    assert "„Anna Wzorcowa”" in tekst and ": zaznaczona" in tekst
    tekst, blad = narzedzie(
        "plik_zmien",
        nazwa="Protokół.pdf",
        nowa_nazwa="Protokół Radom.pdf",
        zmiany=[{"po": "Miejsce", "wstaw": "Radom", "strona": "1"}],
    )
    assert not blad and praca.pliki[-1].name == "Protokół Radom.pdf" and "Data odbioru" in tekst
