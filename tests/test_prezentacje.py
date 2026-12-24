"""Wykres, prezentacja PPTX i podgląd pliku: treść trafia do pliku, układ się mieści, a błąd mówi, co poprawić."""

import io
import sys
from pathlib import Path

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt

from openkamil import narzedzia, narzedzia_prezentacji, podglad_plikow, prezentacje, wykresy
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci, Gdzie

MIES = ["sty", "lut", "mar", "kwi"]
SPRZEDAZ = {
    "typ": "slupki",
    "kategorie": MIES,
    "serie": [{"nazwa": "Sprzedaż", "wartosci": [120500, 98000, 143200.5, 171000]}],
    "jednostka": "zł",
}
SLAJDY = [
    {"rodzaj": "tytulowy", "tytul": "Wyniki 2026", "podtytul": "Piekarnia Złoty Kłos"},
    {
        "tytul": "Sprzedaż rośnie",
        "liczby": [{"wartosc": "+18%", "opis": "rok do roku"}],
        "punkty": ["**Hotele** zamawiają stale"],
        "notatki": "Zacznij od hoteli.",
    },
    {
        "tytul": "Kwiecień najlepszy",
        "wykres": {**SPRZEDAZ, "wyroznij": "kwi"},
        "punkty": ["Luty słabszy"],
        "wniosek": "Pilnować hoteli",
        "zrodlo": "faktury",
    },
    {
        "tytul": "Kto zalega",
        "tabela": {"naglowki": ["Klient", "Kwota"], "wiersze": [["Hotel", "15 250,20 zł"], ["Razem", "15 250,20 zł"]]},
    },
    {
        "tytul": "Trzy drogi",
        "kolumny": [{"tytul": "Hotele", "punkty": ["umowy roczne"]}, {"tytul": "Sklep", "punkty": ["odbiór rano"]}],
    },
    {"rodzaj": "rozdzial", "tytul": "Plan"},
]


@pytest.fixture
def praca(tmp_path):
    k = tmp_path / "wejscie"
    k.mkdir()
    Image.new("RGB", (300, 120), "#0B7A4B").save(k / "logo.png")
    token, p = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1", autor="UANIA"), kto="slack:T1:UANIA", wejscie=k)
    yield p
    narzedzia.zamknij(token)


def zrob(tmp_path, slajdy=SLAJDY, **kw) -> Path:
    f = tmp_path / "p.pptx"
    prezentacje.zrob(f, slajdy, **kw)
    return f


# --- wykres ---
@pytest.mark.parametrize("typ", wykresy.TYPY)
def test_kazdy_rodzaj_wykresu_na_obrazie_i_na_slajdzie(typ, tmp_path):
    a = {**SPRZEDAZ, "typ": typ, "kategorie": ["1", "2", "3.5", "4"]}
    wykresy.png(wykresy.dane(a), tmp_path / "w.png", tytul="Tytuł")
    assert Image.open(tmp_path / "w.png").width > 1000
    f = zrob(tmp_path, [{"tytul": "T", "wykres": a}])
    assert [k for k in Presentation(str(f)).slides[0].shapes if k.has_chart]


def test_wykres_oddaje_obraz_i_policzone_fakty(praca):
    tekst, dane, mime = narzedzia_prezentacji._wykres(
        praca, {"tytul": "Kwiecień najlepszy", "dane": SPRZEDAZ, "cel": 130000}
    )
    assert mime.startswith("image/") and Image.open(io.BytesIO(dane)).width > 500
    tekst = tekst.replace("\u00a0", " ")
    assert "532 700,50 zł" in tekst and "171 000 zł" in tekst  # suma i największa liczy kod
    assert [f.name for f in praca.pliki] == ["Kwiecień najlepszy.png"]


def test_znak_dolara_i_cudzyslow_w_jednostce_nie_psuja_wykresu(tmp_path):
    d = {**SPRZEDAZ, "jednostka": 'szt. "A"', "kategorie": ["od $5 do $10", "$_{x", "c", "d"]}
    wykresy.png(wykresy.dane(d), tmp_path / "w.png", tytul="Ceny od $5_{ do $10")
    f = zrob(tmp_path, [{"tytul": "T", "wykres": d}])
    (w,) = [k.chart for k in Presentation(str(f)).slides[0].shapes if k.has_chart]
    xml = w._chartSpace.xml
    assert "&quot; szt. A&quot;" in xml and "szt. &quot;" not in xml  # cudzysłów w środku zepsułby plik


def test_nietypowa_prezentacja_nie_zabiera_podgladu(monkeypatch, tmp_path):
    def padnij(plik):
        raise ValueError("nietypowy kształt")

    monkeypatch.setattr(prezentacje, "sprawdz", padnij)
    assert "oceń go z obrazu" in narzedzia_prezentacji._uwagi(tmp_path / "x.pptx")


@pytest.mark.parametrize(
    ("zmiana", "slowo"),
    [
        ({"typ": "radar"}, "slupki_poziome"),
        ({"serie": [{"nazwa": "A", "wartosci": [1, 2]}]}, "kategorii jest 4"),
        ({"wyroznij": "maj"}, "sty, lut"),
        ({"typ": "kolo", "serie": [{"nazwa": "A", "wartosci": [1, -2, 3, 4]}]}, "nieujemnych"),
    ],
)
def test_zle_dane_wykresu_mowia_co_poprawic(zmiana, slowo):
    with pytest.raises(BladPamieci, match=slowo):
        wykresy.dane({**SPRZEDAZ, **zmiana})


# --- prezentacja ---
def test_prezentacja_ma_tresc_i_dobry_uklad(tmp_path):
    f = zrob(tmp_path, kolor="#0B7A4B")
    p = Presentation(str(f))
    assert len(p.slides) == 6 and p.slide_width / p.slide_height == pytest.approx(16 / 9, abs=0.01)
    assert [s.shapes.title.text.replace("\u00a0", " ") for s in p.slides][:3] == [
        "Wyniki 2026",
        "Sprzedaż rośnie",
        "Kwiecień najlepszy",
    ]
    assert p.slides[1].notes_slide.notes_text_frame.text == "Zacznij od hoteli."
    wykres = next(k.chart for k in p.slides[2].shapes if k.has_chart)
    assert list(wykres.plots[0].categories) == MIES and list(wykres.plots[0].series[0].values)[2] == 143200.5
    assert prezentacje.sprawdz(f) == []


def test_notatki_maja_wzorzec_w_pliku(tmp_path):
    """Bez wpisu o wzorcu notatek systemowy podgląd na Macu wisi bez końca."""
    xml = Presentation(str(zrob(tmp_path))).part._element.xml
    assert xml.count("<p:notesMasterId ") == 1 and xml.index("sldMasterIdLst") < xml.index(
        "notesMasterIdLst"
    ) < xml.index("<p:sldIdLst")


def test_szablon_firmy_zostawia_wyglad_a_nie_slajdy(tmp_path):
    stary = Presentation()  # układ 4:3 z własnymi polami
    stary.slides.add_slide(stary.slide_layouts[1]).shapes.title.text = "Stary slajd"
    stary.save(str(tmp_path / "firma.pptx"))
    f = zrob(tmp_path, szablon=tmp_path / "firma.pptx")
    p = Presentation(str(f))
    assert p.slide_width == stary.slide_width and "Stary slajd" not in pl.czytaj(f)
    assert prezentacje.sprawdz(f) == []


@pytest.mark.parametrize(
    ("slajdy", "slowo"),
    [
        ([], "od 1 do 40"),
        ([{"punkty": ["a"]}], "slajd 1: brakuje tytułu"),
        (
            [{"tytul": "T", "wykres": SPRZEDAZ, "tabela": {"naglowki": ["a"], "wiersze": [["1"]]}, "punkty": ["x"]}],
            "za dużo naraz",
        ),
        ([{"tytul": "T", "tabela": {"naglowki": ["a", "b"], "wiersze": [["1"]]}}], "tyle pól"),
        ([{"tytul": "T", "tabela": {"naglowki": ["a"], "wiersze": [["1"]] * 30}}], "XLSX"),
        ([{"tytul": "T", "wykres": {**SPRZEDAZ, "typ": "x"}}], "slajd 1: typ wykresu"),
    ],
)
def test_zly_opis_slajdu_mowi_co_poprawic(slajdy, slowo, tmp_path):
    with pytest.raises(BladPamieci, match=slowo):
        zrob(tmp_path, slajdy)


def test_za_dlugi_tekst_i_cudze_bledy_ukladu_sa_zgloszone(tmp_path):
    f = zrob(tmp_path, [{"tytul": "T", "punkty": ["Bardzo długi punkt, który opisuje wszystko naraz. " * 10] * 7}])
    assert any("nie mieści się" in u for u in prezentacje.sprawdz(f))
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Cudza"
    k = s.shapes.add_textbox(Inches(9), Inches(1), Inches(4), Inches(0.3))
    k.text_frame.text = "drobny druk"
    k.text_frame.paragraphs[0].runs[0].font.size = Pt(7)
    p.save(str(f))
    uwagi = " ".join(prezentacje.sprawdz(f))
    assert "wystaje poza slajd" in uwagi and "7 pt" in uwagi and "puste pole" in uwagi


def test_liczba_nie_rozstaje_sie_z_jednostka():
    assert (
        prezentacje._ladnie("koszt  12 tys. zł i 1 500 zł w maju")
        == "koszt 12\u00a0tys.\u00a0zł i\u00a01\u00a0500\u00a0zł w\u00a0maju"
    )


def test_zakres_liczb_zostaje_w_jednej_linii(tmp_path):
    """Program łamie wiersz także przy kresce w „1–3”. Zakres z końca linii przechodzi cały do następnej."""
    slajdy = [
        {
            "tytul": "Plan",
            "punkty": [
                "a" * n + " bbb cccc ddd eeee fff gggg hhh iiii jjj kkkk lll w tygodniach 11–13 stycznia"
                for n in range(1, 40, 4)
            ][i : i + 5],
        }
        for i in (0, 5)
    ]
    p = Presentation(zrob(tmp_path, slajdy))
    akapity = [a.text for s in p.slides for k in s.shapes if k.has_text_frame for a in k.text_frame.paragraphs]
    dlugie = [a for a in akapity if "11–13" in a]
    assert len(dlugie) == 10  # nic niewidocznego w środku: wyszukiwarka dalej znajduje zakres
    zlamane = [a for a in dlugie if "\v" in a]
    assert zlamane and len(zlamane) < 10 and all("\v11–13" in a for a in zlamane)


def test_liczby_z_ok_stoja_z_prawej_a_os_ma_pelne_liczby(tmp_path):
    from pptx.enum.text import PP_ALIGN

    slajdy = [
        {
            "tytul": "Kwoty",
            "tabela": {"naglowki": ["Co", "Ile"], "wiersze": [["A", "ok. 242 tys. zł"], ["B", "1,5 mln zł"]]},
        },
        {
            "tytul": "Wykres",
            "wykres": {
                "typ": "slupki",
                "kategorie": ["a", "b"],
                "jednostka": "tys. zł",
                "serie": [{"nazwa": "S", "wartosci": [61.5, 98.2]}],
            },
        },
        {
            "tytul": "Mały",
            "wykres": {
                "typ": "slupki",
                "kategorie": ["a", "b"],
                "jednostka": "%",
                "serie": [{"nazwa": "S", "wartosci": [1.5, 2.2]}],
            },
        },
    ]
    p = Presentation(zrob(tmp_path, slajdy))
    tab = next(k.table for k in p.slides[0].shapes if k.has_table)
    assert {tab.cell(i, 1).text_frame.paragraphs[0].alignment for i in range(3)} == {PP_ALIGN.RIGHT}
    osie = [
        next(k.chart for k in p.slides[i].shapes if k.has_chart).value_axis.tick_labels.number_format for i in (1, 2)
    ]
    assert "0.0" not in osie[0] and osie[0].startswith("#,##0") and "0.0" in osie[1]


def test_narzedzie_prezentacji_oddaje_plik_takze_bez_podgladu(praca, monkeypatch):
    monkeypatch.setattr(
        podglad_plikow,
        "podglad",
        lambda *a: (_ for _ in ()).throw(podglad_plikow.BrakPodgladu("nie ma czym narysować")),
    )
    tekst = narzedzia_prezentacji._prezentacja(praca, {"nazwa": "Wyniki", "slajdy": SLAJDY, "logo": "logo.png"})
    assert isinstance(tekst, str) and "Gotowe: Wyniki.pptx, slajdów: 6" in tekst and "nie ma czym narysować" in tekst
    assert [f.name for f in praca.pliki] == ["Wyniki.pptx"]
    with pytest.raises(BladPamieci, match="nie ma pliku"):
        narzedzia_prezentacji._prezentacja(praca, {"nazwa": "x", "slajdy": [{"tytul": "T", "obraz": "brak.png"}]})


# --- czytanie i podgląd ---
def test_plik_czytaj_czyta_prezentacje(tmp_path):
    t = pl.czytaj(zrob(tmp_path)).replace("\u00a0", " ")
    assert (
        "[slajd 3]" in t
        and "Sprzedaż | 120500" in t
        and "Hotel | 15 250,20 zł" in t
        and "Notatki: Zacznij od hoteli." in t
    )


def _pdf(sciezka: Path, stron: int) -> Path:
    from reportlab.pdfgen.canvas import Canvas

    c = Canvas(str(sciezka))
    for i in range(stron):
        c.drawString(100, 700, f"Strona {i + 1}")
        c.showPage()
    c.save()
    return sciezka


def test_podglad_pdf_pokazuje_strony_i_nic_nie_wysyla(praca):
    _pdf(praca.wejscie / "u.pdf", 8)
    tekst, dane, _ = narzedzia_prezentacji._podglad(praca, {"nazwa": "u.pdf"})
    assert "1, 2, 3, 4, 5, 6 z 8" in tekst and praca.pliki == []
    jedna = narzedzia_prezentacji._podglad(praca, {"nazwa": "u.pdf", "strony": [8]})
    assert "8 z 8" in jedna[0] and Image.open(io.BytesIO(jedna[1])).height > 1500
    with pytest.raises(BladPamieci, match="plik ma 8"):
        narzedzia_prezentacji._podglad(praca, {"nazwa": "u.pdf", "strony": [9]})
    (praca.wejscie / "zly.pdf").write_bytes(b"to nie pdf")
    with pytest.raises(BladPamieci, match="uszkodzony"):
        narzedzia_prezentacji._podglad(praca, {"nazwa": "zly.pdf"})


def test_bez_programu_do_rysowania_mowi_co_dalej(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    monkeypatch.setattr(podglad_plikow.sys, "platform", "linux")
    with pytest.raises(podglad_plikow.BrakPodgladu, match="plik_czytaj"):
        podglad_plikow.podglad(zrob(tmp_path))


def test_wykres_z_pliku_wraca_do_danych(tmp_path):
    """Podgląd na Macu bez LibreOffice rysuje wykres z danych zapisanych w pliku."""
    slajdy = [
        {"tytul": "T", "wykres": {**SPRZEDAZ, "typ": t, "wyroznij": w}}
        for t, w in (("slupki", "kwi"), ("linia", ""), ("kolo", ""))
    ]
    slajdy.append({"tytul": "T", "wykres": {**SPRZEDAZ, "typ": "punkty", "kategorie": ["1", "2", "3.5", "4"]}})
    for s, opis in zip(Presentation(str(zrob(tmp_path, slajdy))).slides, slajdy, strict=True):
        assert podglad_plikow._dane_wykresu(next(k.chart for k in s.shapes if k.has_chart)) == wykresy.dane(
            opis["wykres"]
        )


@pytest.mark.skipif(sys.platform != "darwin", reason="systemowy podgląd jest tylko na Macu")
def test_podglad_prezentacji_na_macu(tmp_path, monkeypatch):
    monkeypatch.setattr(podglad_plikow, "_soffice", lambda: None)
    g = podglad_plikow.podglad(zrob(tmp_path, kolor="#0B7A4B"))
    assert g.pokazane == (1, 2, 3, 4, 5, 6) and g.wszystkich == 6
    r, z, b = Image.open(io.BytesIO(g.dane)).convert("RGB").getpixel((400, 60))
    assert z > r and z > b  # pierwszy slajd ma zielone tło
