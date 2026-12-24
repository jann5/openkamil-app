"""Dwie wersje dokumentu: Word z Wordem, Word z PDF-em, zmiany w liczbach, przeniesienia i numeracja."""

import pytest
from docx import Document
from reportlab.lib.pagesizes import A5
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from openkamil import dokument
from openkamil import pliki as pl
from openkamil import porownanie_dokumentow as pd
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików

UMOWA = [
    "Umowa o wykonanie strony internetowej",
    "zawarta 5 grudnia 2026 r. w Krakowie między Firmą Słoneczna sp. z o.o. a Biurem Projektowym Lipa.",
    "§ 1. Przedmiot umowy",
    "1. Wykonawca zaprojektuje i uruchomi stronę internetową Zamawiającego zgodnie z opisem w załączniku nr 1.",
    "2. Strona będzie działać na komputerach i telefonach oraz w dwóch językach: polskim i angielskim.",
    "§ 2. Wynagrodzenie",
    "1. Za wykonanie umowy Zamawiający zapłaci 12 500 zł netto w terminie 14 dni od odbioru.",
    "2. Wynagrodzenie obejmuje przeniesienie praw autorskich do projektu graficznego i kodu strony.",
    "§ 3. Kary umowne",
    "1. Za każdy dzień opóźnienia Wykonawca zapłaci karę w wysokości 0,5% wynagrodzenia, najwyżej 20%.",
    "2. Zamawiający nie może żądać odszkodowania ponad wysokość kary umownej.",
    "§ 4. Postanowienia końcowe",
    "Zmiany umowy wymagają formy pisemnej. Spory rozstrzyga sąd właściwy dla siedziby Zamawiającego.",
]


def _word(p, linie):
    d = Document()
    for x in linie:
        d.add_paragraph(x)
    d.save(p)
    return p


def _pdf(p, linie, stopka="Umowa nr 7/2026"):
    """PDF jak z drukarki: wąska strona, linie łamane w środku zdań, nagłówek i numer na każdej stronie."""
    pl._czcionki()
    czcionka = next(n for n in pdfmetrics.getRegisteredFontNames() if isinstance(pdfmetrics.getFont(n), TTFont))
    c = canvas.Canvas(str(p), pagesize=A5)
    szer, wys = A5
    nr, y = 1, wys - 80

    def rogi():
        c.setFont(czcionka, 9)
        c.drawString(40, wys - 40, stopka)
        c.drawString(szer / 2, 30, f"Strona {nr} z 3")

    rogi()
    for x in linie:
        c.setFont(czcionka, 14)
        linia = ""
        for s in [*x.split(" "), None]:
            if s is not None and pdfmetrics.stringWidth(f"{linia} {s}", czcionka, 14) < szer - 80:
                linia = f"{linia} {s}".strip()
                continue
            c.drawString(40, y, linia)
            linia, y = s or "", y - 20
            if y < 70:
                c.showPage()
                nr, y = nr + 1, wys - 80
                rogi()
                c.setFont(czcionka, 14)
        y -= 8
    c.save()
    return p


def _bez(linie, **zamiany):
    return [zamiany.get(f"l{i}", x) for i, x in enumerate(linie)]


def _porownaj(a, b):
    return pd.porownaj(pd.czytaj(a), pd.czytaj(b))


def test_ta_sama_umowa_w_wordzie_i_pdf(tmp_path):
    w = _porownaj(_word(tmp_path / "a.docx", UMOWA), _pdf(tmp_path / "b.pdf", UMOWA))
    zostalo = [(r.rodzaj, r.strona("-"), r.strona("+")) for r in w.roznice]
    assert zostalo == [("dodane", "", "Umowa nr 7/2026")] and w.numeracja == []  # nagłówek strony jest tylko w PDF


def test_zmiany_w_pdf_wobec_worda(tmp_path):
    nowa = _bez(
        UMOWA,
        l6=UMOWA[6].replace("12 500", "15 200").replace("14 dni", "30 dni"),
        l10=UMOWA[10].replace("nie może", "może"),
    )
    w = _porownaj(_word(tmp_path / "a.docx", UMOWA), _pdf(tmp_path / "b.pdf", nowa, stopka=""))
    assert [(r.rodzaj, r.liczby, r.drobna) for r in w.roznice] == [
        ("zmienione", True, False),
        ("usunięte", False, False),
    ]
    kwota, nie = w.roznice
    assert "zapłaci **12 500** zł netto w terminie **14** dni" in kwota.strona("-", "**")
    assert "zapłaci **15 200** zł netto w terminie **30** dni" in kwota.strona("+", "**")
    assert kwota.miejsce.startswith("§ 2 Wynagrodzenie, punkt 1, strona ")
    assert nie.strona("-", "**").startswith("Zamawiający **nie** może żądać")


def test_tabela_i_lista_w_wordzie_i_pdf(tmp_path):
    tresc = (
        "## Zakres\n\nCena **5 000 zł**.\n\n| Usługa | Cena |\n|---|---|\n| Montaż | 200 zł |\n| Dojazd | 50 zł |\n\n"
    )
    tresc += "1. Pierwszy punkt\n2. Drugi punkt\n\n- kropka"
    dokument.docx(tmp_path / "a.docx", "Oferta", tresc)
    dokument.pdf(tmp_path / "b.pdf", "Oferta", tresc.replace("200 zł", "250 zł"))
    w = _porownaj(tmp_path / "a.docx", tmp_path / "b.pdf")
    assert [(r.strona("-"), r.strona("+")) for r in w.roznice] == [("Montaż 200 zł", "Montaż 250 zł")]


def test_nowy_paragraf_nie_robi_roznic_z_numerow(tmp_path):
    nowa = [
        *UMOWA[:5],
        "§ 2. Poufność",
        "Strony zachowają w tajemnicy treść umowy przez 3 lata.",
        *[x.replace("§ 4", "§ 5").replace("§ 3", "§ 4").replace("§ 2", "§ 3") for x in UMOWA[5:]],
    ]
    w = _porownaj(_word(tmp_path / "a.docx", UMOWA), _word(tmp_path / "b.docx", nowa))
    assert [r.rodzaj for r in w.roznice] == ["dodane"]
    assert w.roznice[0].strona("+") == "Poufność\nStrony zachowają w tajemnicy treść umowy przez 3 lata."
    assert [(a, b) for a, b, _ in w.numeracja] == [("§ 2", "§ 3"), ("§ 3", "§ 4"), ("§ 4", "§ 5")]
    tekst = pd.opis(w)
    assert "Różnic: 1 (dodane 1), w tym ze zmienioną liczbą" in tekst and "§ 2 → § 3 („Wynagrodzenie”)" in tekst


def test_numery_nadane_przez_worda_to_te_same_numery(tmp_path):
    reczne = ["Zakres", "1. Malowanie ścian", "2. Montaż lamp"]
    _word(tmp_path / "a.docx", reczne)
    d = Document()
    d.add_paragraph("Zakres")
    for x in ("Malowanie ścian", "Montaż lamp"):
        d.add_paragraph(x, style="List Number")
    d.save(tmp_path / "b.docx")
    w = _porownaj(tmp_path / "a.docx", tmp_path / "b.docx")
    assert w.roznice == [] and w.numeracja == []
    assert "taka sama, słowo w słowo" in pd.opis(w)


def test_przeniesiony_punkt_to_jedna_roznica(tmp_path):
    nowa = [*UMOWA[:4], *UMOWA[5:10], UMOWA[4], *UMOWA[10:]]
    w = _porownaj(_word(tmp_path / "a.docx", UMOWA), _word(tmp_path / "b.docx", nowa))
    assert [(r.rodzaj, r.skad, r.miejsce) for r in w.roznice] == [
        ("przeniesione", "§ 1 Przedmiot umowy, punkt 2", "§ 3 Kary umowne, punkt 2")
    ]


def test_drobne_osobno_a_inny_cudzyslow_wcale(tmp_path):
    a = _word(tmp_path / "a.docx", ["Dostawca „Lipa” odbiera towar, a kupujący płaci 1 000 zł."])
    b = _word(tmp_path / "b.docx", ['Dostawca "Lipa" odbiera towar a Kupujący płaci 1000 zł.'])
    w = _porownaj(a, b)
    assert w.roznice and all(r.drobna for r in w.roznice)
    assert "Różnic: 0, do tego drobnych: " in pd.opis(w)


@pytest.mark.parametrize(
    ("bylo", "jest"),
    [
        ("Cena wynosi 100 € netto.", "Cena wynosi 100 $ netto."),
        ("Rabat 5 % od ceny.", "Rabat 5 od ceny."),
        ("Saldo: -500 zł.", "Saldo: 500 zł."),
        ("☐ zgoda na podwykonawców", "☒ zgoda na podwykonawców"),
    ],
)
def test_waluta_procent_minus_i_pole_wyboru_to_nie_drobiazg(tmp_path, bylo, jest):
    w = _porownaj(_word(tmp_path / "a.docx", [bylo]), _word(tmp_path / "b.docx", [jest]))
    assert [r.drobna for r in w.roznice] == [False]


def test_dlugi_wynik_ma_dalszy_ciag(tmp_path):
    linie = [f"Pozycja numer {i} kosztuje {i * 7 + 100} zł i obejmuje usługę opisaną w załączniku." for i in range(200)]
    nowe = [x.replace(" zł", " euro") for x in linie]
    w = _porownaj(_word(tmp_path / "a.docx", linie), _word(tmp_path / "b.docx", nowe))
    tekst = pd.opis(w)
    assert len(w.roznice) == 200 and len(tekst) < pd.MAX_WYNIK + 1500
    dalej = int(tekst.split("od=")[1].split(".")[0])
    assert f"\n{dalej}. [zmienione]" in pd.opis(w, dalej)
    with pytest.raises(BladPamieci, match="od 1 do 200"):
        pd.opis(w, 900)


def test_rozne_dokumenty(tmp_path):
    a = _word(tmp_path / "a.docx", UMOWA)
    b = _word(tmp_path / "b.docx", ["Przepis na sernik: ser, jajka, cukier i wanilia. Piec godzinę w 160 stopniach."])
    assert "dwa różne dokumenty" in pd.opis(_porownaj(a, b))


def test_wielkie_dokumenty_szybko(tmp_path):
    import random
    import time

    los = random.Random(7)  # noqa: S311
    slownik = [f"słowo{i}" for i in range(3000)]
    linie = [" ".join(los.choices(slownik, k=30)) + "." for _ in range(2000)]
    nowe = [x.replace("słowo7 ", "inne ") for x in linie if los.random() > 0.02]
    a = pd.Dokument("a", [pd._linia(x) for x in linie])
    b = pd.Dokument("b", [pd._linia(x) for x in nowe])
    od = time.perf_counter()
    w = pd.porownaj(a, b)
    assert time.perf_counter() - od < 10
    assert w.wspolne > 0.95


def test_narzedzie_bez_pliku_i_z_plikiem(mcp, wejscie):  # noqa: F811
    narzedzie, _, praca = mcp()
    _word(wejscie / "umowa.docx", UMOWA)
    _word(wejscie / "umowa poprawiona.docx", _bez(UMOWA, l6=UMOWA[6].replace("12 500", "15 200")))
    tekst, blad = narzedzie("dokumenty_porownaj", stary="umowa.docx", nowy="umowa poprawiona.docx")
    assert not blad and "**15 200**" in tekst and praca.pliki == []
    tekst, blad = narzedzie("dokumenty_porownaj", stary="umowa.docx", nowy="umowa poprawiona.docx", nazwa="Zmiany")
    assert not blad, tekst
    assert [x.name for x in praca.pliki] == ["Zmiany.docx"]
    raport = pl.czytaj(praca.pliki[0]).replace("\u00a0", " ")
    assert "Porównanie dokumentów" in raport and "§ 2 Wynagrodzenie, punkt 1" in raport and "15 200" in raport
    tekst, blad = narzedzie("dokumenty_porownaj", stary="umowa.docx", nowy="umowa.docx")
    assert blad and "ten sam plik" in tekst


def test_tabela_i_obraz_mowia_co_dalej(tmp_path):
    (tmp_path / "ceny.csv").write_text("a;b\n1;2\n")
    with pytest.raises(BladPamieci, match="listy_porownaj"):
        pd.czytaj(tmp_path / "ceny.csv")
