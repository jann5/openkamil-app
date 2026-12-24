"""Podpisany skan albo zdjęcie umowy obok naszej wersji: prawdziwe zmiany osobno, pomyłki odczytu osobno."""

import re

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from openkamil import pliki as pl
from openkamil import porownanie_dokumentow as pd
from openkamil import porownanie_skanu as ps
from openkamil import tekst_skanu as ts
from openkamil import tresc_pdf
from openkamil.pamiec import BladPamieci
from tests.test_pliki import baza, mcp, wejscie  # noqa: F401 - baza i serwer narzędzi jak w testach plików
from tests.test_porownanie_dokumentow import UMOWA, _bez, _pdf, _word
from tests.test_tekst_skanu import linie_z, system  # noqa: F401 - podstawiony odczyt macOS

TO_SAMO, MOZE, ZMIANA = ps.TO_SAMO, ps.MOZE, ps.ZMIANA


@pytest.fixture
def porownaj(tmp_path, system):  # noqa: F811
    """Nasza wersja w Wordzie i skan tego, co wróciło; `zmien` psuje odczyt."""

    def zrob(nowe, zmien=None, nazwa="skan.pdf"):
        if zmien:
            system.zmien = zmien
        skan = system.skan(_pdf(tmp_path / "oryginal.pdf", nowe, stopka=""), tmp_path / nazwa)
        return pd.porownaj(pd.czytaj(_word(tmp_path / "nasza.docx", UMOWA)), pd.czytaj(skan))

    return zrob


def test_ten_sam_dokument_na_skanie_nie_ma_zmian(porownaj):
    w = porownaj(UMOWA)
    assert (w.roznice, w.odczyty, w.numeracja) == ([], [], [])
    tekst = pd.opis(w)
    assert "Nie widzę zmian w treści" in tekst and "słowo w słowo" not in tekst
    assert "cały dokument to skan" in tekst and "podpisów" in tekst and "plik_podglad" in tekst


def test_zmiany_na_skanie_wychodza_wszystkie(porownaj):
    w = porownaj(
        _bez(
            UMOWA,
            l3=UMOWA[3] + " Koszt zdjęć pokrywa Zamawiający.",
            l6=UMOWA[6].replace("12 500", "12 600"),
            l9=UMOWA[9].replace("0,5%", "0,6%"),
            l10=UMOWA[10].replace("nie może", "może"),
        )
    )
    tekst = pd.opis(w)
    assert len(w.roznice) == 4 and w.odczyty == []
    for x in ("**Koszt zdjęć pokrywa Zamawiający.**", "**12 600**", "**0,6%**", "**nie**"):
        assert x.replace("%**", "") in tekst


def test_pomylki_odczytu_sa_osobno_a_znaki_tylko_policzone(porownaj):
    zle = {"Wykonawca": "Wykonawea", "Słoneczna": "Sloneczna", "projektu": "projekfu", "pisemnej.": "pisemnej"}
    w = porownaj(_bez(UMOWA, l6=UMOWA[6].replace("14 dni", "44 dni")), lambda _j, _nr, t: zle.get(t, t))
    assert [r.strona("+", "*") for r in w.roznice if "*44*" in r.strona("+", "*")] and len(w.roznice) == 1
    assert {s for r in w.odczyty for s in re.findall(r"\*(\w+)\*", r.strona("+", "*"))} >= {"Wykonawea", "projekfu"}
    assert w.pominiete >= 2
    tekst = pd.opis(w)
    assert tekst.index("**44**") < tekst.index("Może tylko pomyłka odczytu") < tekst.index("**Wykonawea**")
    assert "Pominięte różnice samych znaków" in tekst and "Sloneczna" not in tekst
    dalej = pd.opis(w, 2)
    assert dalej.count("Może tylko pomyłka odczytu, sprawdź na obrazie:") == 1 and "**44**" not in dalej


def test_niepewna_liczba_jest_wypisana_takze_gdy_trafila_w_dawna(porownaj):
    # na papierze 12 600; pierwszy odczyt widzi dawne 12 500, drugi dobrze
    w = porownaj(
        _bez(UMOWA, l6=UMOWA[6].replace("12 500", "12 600")), lambda j, _nr, t: "500" if (j, t) == (0, "600") else t
    )
    uwagi = pd.opis(w)
    assert "NIEPEWNE liczby" in uwagi and "500" in uwagi and "600" in uwagi


@pytest.mark.parametrize(
    ("bylo", "jest", "watpliwe", "wynik"),
    [
        (["Łoś"], ["los"], [], TO_SAMO),
        (["§"], ["$"], [], TO_SAMO),
        (["płatnik", "."], ["platnik"], [], TO_SAMO),
        (["12.500", "zł"], ["12 500", "zl"], [], TO_SAMO),
        (["12,50"], ["1250"], [], MOZE),
        (["1.12.2026"], ["11.2.2026"], [], MOZE),
        (["1", "2"], ["12"], [], ZMIANA),
        (["12500"], ["12600"], [], ZMIANA),
        (["12500"], ["12600"], [("500", "600")], MOZE),
        (["12500"], ["12600"], [("500", "800")], ZMIANA),
        (["5"], ["S"], [], ZMIANA),
        (["€"], ["$"], [], ZMIANA),
        (["zł"], ["zt"], [], MOZE),
        (["Łodzi"], ["kodzi"], [], MOZE),
        (["do"], ["od"], [], ZMIANA),
        (["i"], ["lub"], [], ZMIANA),
        ([], ["nie"], [], ZMIANA),
        (["ważna"], ["nieważna"], [], ZMIANA),
        (["może"], ["nie", "może"], [], ZMIANA),
        (["netto"], ["brutto"], [], ZMIANA),
        (["wynagrodzenie"], ["wyna", "grodzenle"], [], TO_SAMO),
        (["wynagrodzenie"], ["wyna", "grodzenxe"], [], MOZE),
        (["Każda"], ["Każdy"], [], MOZE),
    ],
)
def test_ocena_roznicy(bylo, jest, watpliwe, wynik):
    assert ps.ocen(bylo, jest, watpliwe) == wynik
    assert ps.ocen(jest, bylo, watpliwe) == wynik


def test_zdjecie_i_przeniesiony_punkt(porownaj):
    krotka = UMOWA[:6]
    w = porownaj(krotka, nazwa="zdjecie.png")
    assert w.nowy.skany and all(r.rodzaj == "usunięte" for r in w.roznice)
    punkt = UMOWA[4].removeprefix("2. ")
    w = porownaj([*_bez(UMOWA, l4="")[:12], punkt, UMOWA[12]], lambda _j, _nr, t: {"językach:": "jezykach:"}.get(t, t))
    assert "przeniesione" in {r.rodzaj for r in w.roznice}


def test_raport_dla_czlowieka(porownaj):
    w = porownaj(
        _bez(UMOWA, l6=UMOWA[6].replace("14 dni", "44 dni")),
        lambda _j, _nr, t: {"Wykonawca": "Wykonawea"}.get(t, t),
    )
    _, pl_ = pd.raport(w)
    assert pl_.index("## Zmiany w treści") < pl_.index("## Do sprawdzenia na skanie") < pl_.index("Dopisków ręcznych")
    _, en = pd.raport(w, "en")
    assert "## To check on the scan" in en and "Handwritten notes" in en and "Dopisków" not in en
    _, bez = pd.raport(porownaj(UMOWA, lambda _j, _nr, t: t))
    assert "Nie znaleziono zmian w wydrukowanej treści." in bez


def _z_warstwa(oryginal, cel, zmien, widoczny=False):
    """Skan z biurowej kserokopiarki: obraz strony, a pod nim niewidoczny tekst z jej programu."""
    pl._czcionki()
    c = canvas.Canvas(str(cel), pagesize=(420, 595))
    with Image.new("L", (840, 1190), 240) as img:
        img.save(cel.with_suffix(".png"))
    nr = 0
    while True:
        try:
            linie = linie_z(oryginal, nr)
        except Exception:  # noqa: BLE001 - koniec stron
            break
        c.drawImage(str(cel.with_suffix(".png")), 0, 0, 420, 595)
        for i, (_, slowa) in enumerate(linie):
            t = c.beginText(40, 550 - 18 * i)
            t.setFont("Kamil", 11)
            t.setTextRenderMode(0 if widoczny else 3)
            t.textLine(" ".join(zmien(s[0]) for s in slowa))
            c.drawText(t)
        c.showPage()
        nr += 1
    c.save()
    return cel


def test_tekst_z_programu_skanera_tez_jest_odczytem(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "mozna", lambda: False)
    zmiana = _bez(UMOWA, l6=UMOWA[6].replace("14 dni", "44 dni"))
    skan = _z_warstwa(
        _pdf(tmp_path / "o.pdf", zmiana, stopka=""),
        tmp_path / "skan.pdf",
        lambda t: {"Wykonawca": "Wykonawea", "Słoneczna": "Sloneczna"}.get(t, t),
    )
    w = pd.porownaj(pd.czytaj(_word(tmp_path / "nasza.docx", UMOWA)), pd.czytaj(skan))
    assert len(w.roznice) == 1 and "44" in w.roznice[0].strona("+")
    assert w.odczyty and w.pominiete
    assert "wzięty z programu skanera" in pd.opis(w)


def test_tlo_na_cala_strone_to_nie_skan(tmp_path):
    p = _z_warstwa(_pdf(tmp_path / "o.pdf", UMOWA, stopka=""), tmp_path / "oferta.pdf", str, widoczny=True)
    assert tresc_pdf.strony_obrazu(p, {1: "x" * 500, 2: "x" * 500}) == ([], [])
    assert pd.czytaj(p).skany == {}


def test_dlugi_skan_mowi_ile_przeczytal(tmp_path, system, monkeypatch):  # noqa: F811
    skan = system.skan(_pdf(tmp_path / "o.pdf", UMOWA * 6, stopka=""), tmp_path / "skan.pdf")
    monkeypatch.setattr(ps, "CZAS_S", -1)
    with pytest.raises(BladPamieci, match=r"przeczytałem \d+ z \d+ stron.*jeszcze raz tak samo"):
        pd.czytaj(skan)
    for _ in range(20):  # powtórzenie idzie dalej i w końcu daje całość
        try:
            assert pd.czytaj(skan).skany
            break
        except BladPamieci:
            continue
    else:
        pytest.fail("powtarzanie nie doszło do końca")


def test_bez_odczytu_na_miejscu_jest_droga_dalej(tmp_path, system, monkeypatch):  # noqa: F811
    zdjecie = system.skan(_pdf(tmp_path / "o.pdf", UMOWA[:4]), tmp_path / "umowa.png")
    skan = system.skan(tmp_path / "o.pdf", tmp_path / "umowa.pdf")

    def nie_dziala(*_a, **_k):
        raise ts.BladOdczytu("rozpoznawanie tekstu macOS teraz nie zadziałało")

    monkeypatch.setattr(ts, "strony", nie_dziala)
    for p in (zdjecie, skan):
        with pytest.raises(BladPamieci, match="TXT i porównaj"):
            pd.czytaj(p)
    monkeypatch.setattr(ts, "mozna", lambda: False)
    for p in (zdjecie, skan):
        with pytest.raises(BladPamieci, match="TXT i porównaj"):
            pd.czytaj(p)


def test_narzedzie_ze_skanem(mcp, wejscie, system):  # noqa: F811
    narzedzie, _, praca = mcp()
    _word(wejscie / "umowa.docx", UMOWA)
    system.skan(
        _pdf(wejscie / "o.pdf", _bez(UMOWA, l6=UMOWA[6].replace("12 500", "15 200")), stopka=""),
        wejscie / "umowa podpisana.pdf",
    )
    tekst, blad = narzedzie("dokumenty_porownaj", stary="umowa.docx", nowy="umowa podpisana.pdf", nazwa="Zmiany")
    assert not blad and "**15 200**" in tekst and "to skan" in tekst
    assert "Dopisków ręcznych" in pl.czytaj(praca.pliki[0])
