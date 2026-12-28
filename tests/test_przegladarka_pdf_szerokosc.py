"""przegladarka_do_pdf: na kartce jest cała szerokość strony, także kwoty przy prawym brzegu szerokiej tabeli."""

import os
import re
import shutil

import pypdfium2
import pytest
from PIL import ImageChops

from openkamil.przegladarka import do_pdf
from tests import test_przegladarka_do_pdf as wspolne
from tests.test_przegladarka_do_pdf import adres, drukuj, js, okno, p, wywolaj, zapisz  # noqa: F401
from tests.test_przegladarka_na_zywo import pytestmark

__all__ = ["pytestmark"]


def _tabela(szer: int, wierszy: int = 60) -> str:
    """Kwoty przy samym prawym brzegu, a za nimi czerwona kreska: gdy jej nie widać, brzeg jest ucięty."""
    w = "".join(
        f"<tr><td>ZK-{i}</td><td>Papier ksero</td><td style='text-align:right'>{i} 123,4{i % 10} zł</td></tr>"
        for i in range(1, wierszy + 1)
    )
    return (
        f"<table style='width:{szer}px;border-collapse:collapse;border-right:8px solid #f00;font:14px Arial'>"
        f"<tr><th>Numer</th><th>Produkt</th><th style='text-align:right'>Kwota</th></tr>{w}</table>"
    )


def _strona(tresc: str, styl: str = "") -> str:
    return f"{wspolne.G}Zestawienie</title><style>body{{margin:0;padding:24px}}{styl}</style></head><body>{tresc}</body></html>"


KAFELKI = "<div style='display:flex;overflow-x:auto;scroll-snap-type:x mandatory'>" + "".join(
    f"<div style='flex:0 0 300px;height:80px'>Polecany {i}</div>" for i in range(30)
)
PRZYPADKI = {
    "/t760": _strona(_tabela(760)),
    "/t900": _strona(_tabela(900)),
    "/t1300": _strona(_tabela(1300)),
    "/t3000": _strona(_tabela(3000)),
    "/przewijana": _strona(f"<div style='overflow-x: auto;'>{_tabela(1700)}</div>"),
    # na ekranie mieści się w karcie, a na węższej kartce karta by ją ucięła
    "/karta": _strona(f"<div style='overflow: hidden; border-radius: 8px;'>{_tabela(850)}</div>"),
    # odstęp ma sama tabela, a pasek na dole i nagłówek są przyklejone; wierszy na kilkanaście kartek
    "/zamowienia": _strona(
        f"<header>Biuro</header><main>{_tabela(900, 500)}</main><div id='c'>Ciasteczka</div>",
        "body{padding:0;margin:0 0 90px}header{position:sticky;top:0;padding:14px 24px}"
        "#c{position:fixed;bottom:0;left:0;right:0;padding:16px 24px}table{margin:20px 24px}td,th{padding:6px}",
    ),
    "/ramka": _strona("<iframe src='/t900' style='width: 100%; height: 300px;'></iframe>"),
    "/a5": _strona(_tabela(700), "@page{size:A5}"),
    "/pion": _strona(_tabela(1300), "@page{size:A4 portrait;margin:2cm}"),
    "/szeroki-uklad": _strona(_tabela(800), "@media(min-width:820px){table{width:1250px!important}}"),
    "/schowana-szeroka": _strona(_tabela(1200), "@media print{body *{display:none}}"),
}
ZWYKLE = {
    "/zwykla": _strona("<p>Zwykły tekst 12 zł</p>" * 5),
    "/menu": _strona(
        "<p>Zwykły tekst 12 zł</p><div style='position:absolute;left:100%;width:600px;top:0'>Menu boczne</div>",
        "body{overflow-x:hidden}",
    ),
    "/kafelki": _strona(f"<p>Zwykły tekst 12 zł</p>{KAFELKI}</div>"),
}


@pytest.fixture(autouse=True)
def _strony(monkeypatch):
    for k, v in (PRZYPADKI | ZWYKLE).items():
        monkeypatch.setitem(wspolne.STRONY, k, v)


def _odstepy(plik) -> list[float]:
    """Jaka część szerokości kartki dzieli koniec każdej kwoty od prawego brzegu."""
    wynik = []
    for s in pypdfium2.PdfDocument(plik):
        t, szer = s.get_textpage(), s.get_width()
        calosc = t.get_text_range(errors="ignore")
        assert len(calosc) == t.count_chars()
        wynik += [1 - t.get_charbox(m.end() - 1)[2] / szer for m in re.finditer(r"123,4\d zł", calosc)]
    return wynik


def _kreska(plik, *, do_marginesu: bool) -> bool:
    """Czerwony prawy brzeg tabeli widać na każdej kartce, na której są kwoty, a za nim jest jeszcze odstęp."""
    for s in pypdfium2.PdfDocument(plik):
        if "123,4" not in s.get_textpage().get_text_range(errors="ignore"):
            continue
        o = s.render(scale=2).to_pil().convert("RGB")
        r, g, _ = o.split()
        czerwone = ImageChops.subtract(r, g).point(lambda x: 255 if x > 150 else 0).getbbox()
        if not czerwone or (do_marginesu and czerwone[2] > o.width - do_pdf.MARGINES * 72 * 2 - 1):
            return False
    return True


@pytest.mark.parametrize("strona", list(PRZYPADKI))
def test_prawy_brzeg_jest_na_kartce(okno, adres, p, strona):  # noqa: F811
    wywolaj(p, "przegladarka_otworz", adres=adres + strona)
    przed = js(okno, wspolne.STAN)
    w, kartki, plik = drukuj(p)
    if zapis := os.environ.get("OPENKAMIL_DOWOD_PDF"):
        shutil.copy(plik, f"{zapis}{strona.strip('/')}.pdf")
    ile = 500 if strona == "/zamowienia" else 60
    kwoty = re.findall(r"ksero (\d+ 123,4\d zł)", "\n".join(kartki))
    assert kwoty == [f"{i} 123,4{i % 10} zł" for i in range(1, ile + 1)]
    odstepy = _odstepy(plik)
    assert len(odstepy) == ile and min(odstepy) > 0.02 and _kreska(plik, do_marginesu="@page" not in PRZYPADKI[strona])
    assert "UCIĘTE" not in w and ("ZA DROBNE" in w) == (strona == "/t3000")
    if strona == "/t3000":
        assert "arkusz" in w and "przegladarka_odczyt" in w
    assert js(okno, wspolne.STAN) == przed and js(okno, "innerWidth") > 900


@pytest.mark.parametrize("strona", list(ZWYKLE))
def test_zwykla_strona_nie_maleje(okno, adres, p, strona):  # noqa: ARG001, F811
    w, _, plik = zapisz(p, adres, strona)
    s = pypdfium2.PdfDocument(plik)[0]
    t = s.get_textpage()
    od = t.get_text_range().index("Zwykły")
    assert s.get_width() < 600 and t.get_charbox(od)[3] - t.get_charbox(od)[1] > 7.5  # wielka litera z 16 px
    assert ("Rząd kafelków" in w) == (strona == "/kafelki") and "poziomie" not in w


def test_gdy_nie_da_sie_zmiescic_mowi_ze_uciete():
    zdania = " ".join(do_pdf._o_szerokosci(do_pdf.Uklad(0.1, 1.0, cala=False), False))
    assert "UCIĘTE" in zdania and "arkusz" in zdania and "przegladarka_odczyt" in zdania
    assert do_pdf._o_szerokosci(do_pdf.Uklad(), False) == []
