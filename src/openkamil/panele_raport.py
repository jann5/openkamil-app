"""Raport z panelu (panele.py) do pokazania innym: PDF do wysłania albo jeden obraz do wklejenia w rozmowę.

Oba rysuje ten sam układ: PDF łamie się na strony A4, a obraz to jedna strona tak wysoka, jak trzeba. Raport pokazuje to
samo co ekran: ten sam okres i filtry, godzinę odczytu i znak przy danych, których nie udało się odświeżyć.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import panele_licz
from openkamil.pliki import _czcionki
from openkamil.rutyny.pora import strefa_tz

if TYPE_CHECKING:
    from reportlab.pdfgen.canvas import Canvas

    from openkamil.panele import Kafelek, Obraz
    from openkamil.panele_licz import Okres

A4 = (595.28, 841.89)
SZER_OBRAZU = 760.0  # punktów; przy skali 2 obraz ma 1520 pikseli i na telefonie dalej da się go przeczytać
SKALA = 2
MARGINES = 40.0
ODSTEP = 28.0  # między rzędami i kolumnami
W_OBOK = 14  # dłuższa tabela w PDF dostaje całą szerokość, bo tylko wtedy może przejść na następną stronę
W_OBRAZIE = 20  # wierszy tabeli na obrazie; reszta w PDF i w aplikacji
WYSOKI = 5000.0  # punktów; wyższy obraz robimy w mniejszej skali
KOLORY = ("#2340e8", "#d97a06", "#0e9f6e", "#c2369a")
TLO_SERII = "#8c8c8c"  # druga z dwóch serii to zwykle poprzedni okres, więc zostaje w tle
TEKST, DRUGI, TRZECI, KRESKA, UWAGA = "#0d0d0d", "#5d5d5d", "#6e6e6e", "#ececec", "#d97a06"
ZWYKLA, GRUBA = "Kamil", "Kamil-B"
_MIES = {
    False: "sty lut mar kwi maj cze lip sie wrz paź lis gru".split(),
    True: "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
}
_MIESIACE = {
    False: "styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień".split(),
    True: "January February March April May June July August September October November December".split(),
}
_DZIEN = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?.*")
_MIESIAC = re.compile(r"(\d{4})-(\d{2})")
_PIERWSZY = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])-01(?:[ T]00:00.*)?")


# --- słowa i liczby ---------------------------------------------------------------------------------------------------


def _miejsc(liczby: Iterable[object], jednostka: str = "", typ: str = "") -> int:
    """Ile miejsc po przecinku ma cała kolumna. Kwota ma grosze zawsze: 1 650,00 obok 1 240,50."""
    if typ == "kwota" or jednostka in panele_licz.WALUTY:
        return 2
    ulamki = [v for v in liczby if isinstance(v, float) and not v.is_integer()]
    if not ulamki:
        return 0
    return 1 if all(round(v, 1) == v for v in ulamki) else 2


def liczba(v: object, en: bool, miejsc: int = 0, jednostka: str = "") -> str:
    if v is None:
        return "no data" if en else "brak danych"
    t = f"{v:,.{miejsc}f}"
    if not en:
        t = t.replace(",", "\xa0").replace(".", ",")
    return t + (f"{'' if jednostka == '%' else chr(160)}{jednostka}" if jednostka else "")


def _os(osie: list[float], en: bool) -> list[str]:
    """Podpisy osi w jednej skali: 0, 40 tys., 80 tys., 120 tys."""
    gora = max(map(abs, osie))
    dziel, dopisek = 1.0, ""
    if gora >= 1e6:
        dziel, dopisek = 1e6, "M" if en else "\xa0mln"
    elif gora >= 1e4:
        dziel, dopisek = 1e3, "k" if en else "\xa0tys."
    male = [v / dziel for v in osie]
    miejsc = next(m for m in range(7) if m == 6 or all(abs(round(v, m) - v) < 1e-9 for v in male))
    return [liczba(v, en, miejsc) + dopisek if v else "0" for v in male]


def _data(d: date, en: bool, rok: bool = True) -> str:
    m = _MIES[en][d.month - 1]
    t = f"{m} {d.day}" if en else f"{d.day} {m}"
    return f"{t}{',' if en else ''} {d.year}" if rok else t


def _pole(v: object, en: bool, rok: bool = True) -> str:
    """Data i miesiąc z danych tak, jak pisze człowiek, reszta bez zmian."""
    t = "" if v is None else str(v)
    try:
        if m := _DZIEN.fullmatch(t):
            godzina = f", {m[4]}" if m[4] and m[4] != "00:00" else ""
            return _data(date(int(m[1]), int(m[2]), int(m[3])), en, rok) + godzina
        if m := _MIESIAC.fullmatch(t):
            return f"{_MIES[en][int(m[2]) - 1]} {m[1]}"
    except (ValueError, IndexError):
        pass
    return t


def _podpisy(x: list[str], en: bool) -> list[str]:
    """Podpisy wykresu: rok tylko, gdy dane przechodzą przez jego koniec, a dzień tylko, gdy coś mówi."""
    rok = len({t[:4] for t in x if _DZIEN.fullmatch(t)}) > 1
    # Same pierwsze dni miesięcy to zestawienie miesiąc po miesiącu, a nie dane z tych dni.
    if len(set(x)) > 1 and all(_PIERWSZY.fullmatch(t) for t in x):
        return [_MIES[en][int(t[5:7]) - 1] + (f" {t[:4]}" if rok else "") for t in x]
    return [_pole(t, en, rok) for t in x]


def okres_slowem(o: Okres, en: bool) -> str:
    ostatni = o.do - timedelta(days=1)
    if o.rodzaj == "miesiac":
        return f"{_MIESIACE[en][o.od.month - 1]} {o.od.year}"
    if o.rodzaj == "rok":
        return str(o.od.year)
    if o.rodzaj == "kwartal":
        nr = (o.od.month + 2) // 3
        return f"Q{nr} {o.od.year}" if en else f"{('I', 'II', 'III', 'IV')[nr - 1]} kwartał {o.od.year}"
    if o.rodzaj == "dzien":
        return _data(o.od, en)
    return f"{_data(o.od, en, rok=o.od.year != ostatni.year)} – {_data(ostatni, en)}"


def _kiedy(t: datetime | None, strefa: str, en: bool) -> str:
    if t is None:
        return ""
    t = t.astimezone(strefa_tz(strefa))
    return f"{_data(t.date(), en)}{' at' if en else ' o'} {t.hour}:{t:%M}"


def porownanie(k: Mapping[str, Any], d: Mapping[str, Any], en: bool) -> tuple[str, str]:
    """„O 12% więcej” i „niż w listopadzie do tego dnia (55 900 zł)”."""
    v, przedtem, j = d.get("wartosc"), d.get("porownanie"), k.get("jednostka", "")
    z_czym = k.get("porownanie") or ("before" if en else "poprzednio")
    ile = liczba(przedtem, en, _miejsc([przedtem], j), j)
    if v is None or v < 0 or not przedtem or przedtem < 0:  # procent od zera albo od straty nic nie mówi
        return "", f"{z_czym[:1].upper()}{z_czym[1:]}: {ile}"
    if v == przedtem:
        return ("The same" if en else "Tyle samo"), f"{'as' if en else 'co'} {z_czym} ({ile})"
    if j == "%":
        o = liczba(abs(v - przedtem), en, _miejsc([round(abs(v - przedtem), 1)])) + (" pp" if en else " pkt proc.")
    else:
        procent = abs(v - przedtem) / przedtem * 100
        o = "<1%" if procent < 1 else f"{liczba(round(procent), en)}%"
    if en:
        return f"{o} {'more' if v > przedtem else 'less'}", f"than {z_czym} ({ile})"
    return f"O {o} {'więcej' if v > przedtem else 'mniej'}", f"niż {z_czym} ({ile})"


def _czemu(k: Kafelek, strefa: str, en: bool) -> str:
    b = k.blad or {}
    co = b.get("co") or ""
    zdania = {
        "baza": (f"Baza „{co}” nie odpowiedziała.", f"The database “{co}” did not respond."),
        "lista": (f"Nie ma już listy „{co}”.", f"The list “{co}” is gone."),
        "zadanie": (f"Ostatni odczyt („{co}”) się nie udał.", f"The last read (“{co}”) failed."),
        "zadanie_stoi": (f"Zadanie „{co}”, które to odczytuje, jest wstrzymane.", f"The task “{co}” is paused."),
        "odczyt": (str(b.get("tekst") or ""),) * 2,
        "zapytanie": ("Nie udało się tego policzyć.", "This could not be calculated."),
    }
    zdanie = zdania.get(b.get("rodzaj", ""), zdania["zapytanie"])[en].rstrip(".") + "."
    if k.kiedy is None or k.dane is None:
        return f"{zdanie} {'No data.' if en else 'Brak danych.'}" if k.dane is None else zdanie
    return f"{zdanie} {'Latest data:' if en else 'Ostatnie dane:'} {_kiedy(k.kiedy, strefa, en)}."


# --- klocki: wysokość i rysunek ---------------------------------------------------------------------------------------


@dataclass
class Klocek:
    """Kawałek strony, którego nie dzielimy. `rysuj(c, x, y)`: od lewego górnego rogu, w dół."""

    wysokosc: float
    rysuj: Callable[[Any, float, float], None] = lambda *_a: None
    z_nastepnym: bool = False  # tytuł nie zostaje sam na dole strony
    naglowek: Klocek | None = None  # wiersz tabeli: po przejściu na nową stronę nagłówek stoi nad nim jeszcze raz


@dataclass
class _Ustawienia:
    en: bool
    strefa: str
    max_wierszy: int


def _czysty(t: str, czcionka: str) -> str:
    """Bez znaków, których czcionka nie ma (obrazki, rzadkie pisma): w PDF byłyby pustymi prostokątami."""
    from reportlab.pdfbase import pdfmetrics

    znane = pdfmetrics.getFont(czcionka).face.charToGlyph
    return "".join(z for z in t if ord(z) in znane or z == "\n")


def _szer(t: str, czcionka: str, rozmiar: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(t, czcionka, rozmiar)


def _utnij(t: str, czcionka: str, rozmiar: float, w: float) -> str:
    if _szer(t, czcionka, rozmiar) <= w:
        return t
    while t and _szer(t + "…", czcionka, rozmiar) > w:
        t = t[:-1]
    return t.rstrip() + "…"


def _zlam(t: str, czcionka: str, rozmiar: float, w: float, linii: int = 99) -> list[str]:
    """Wiersze nie szersze niż `w`; za długie słowo (adres, numer) łamie się w środku."""
    wynik: list[str] = []
    for akapit in _czysty(t, czcionka).split("\n"):
        wiersz = ""
        for slowo in akapit.split(" "):
            proba = f"{wiersz} {slowo}" if wiersz else slowo
            if _szer(proba, czcionka, rozmiar) <= w:
                wiersz = proba
                continue
            if wiersz:
                wynik.append(wiersz)
            wiersz = slowo
            while _szer(wiersz, czcionka, rozmiar) > w and len(wiersz) > 1:
                n = len(wiersz) - 1
                while n > 1 and _szer(wiersz[:n], czcionka, rozmiar) > w:
                    n -= 1
                wynik.append(wiersz[:n])
                wiersz = wiersz[n:]
        wynik.append(wiersz)
    if len(wynik) > linii:
        wynik = [*wynik[: linii - 1], _utnij(f"{wynik[linii - 1]} …", czcionka, rozmiar, w)]
    return wynik


def _pisz(
    c: Canvas, x: float, y: float, t: str, czcionka: str, rozmiar: float, kolor: str, wyrownaj: str = "l"
) -> None:
    from reportlab.lib.colors import HexColor

    c.setFillColor(HexColor(kolor))
    c.setFont(czcionka, rozmiar)
    if wyrownaj == "p":
        c.drawRightString(x, y, t)
    elif wyrownaj == "s":
        c.drawCentredString(x, y, t)
    else:
        c.drawString(x, y, t)


def _akapit(
    t: str,
    w: float,
    *,
    czcionka: str = ZWYKLA,
    rozmiar: float = 9.5,
    kolor: str = TEKST,
    po: float = 0,
    linii: int = 99,
    z_nastepnym: bool = False,
) -> Klocek:
    linie, skok = _zlam(t, czcionka, rozmiar, w, linii), rozmiar * 1.42

    def rysuj(c: Canvas, x: float, y: float) -> None:
        for i, linia in enumerate(linie):
            _pisz(c, x, y - rozmiar - i * skok, linia, czcionka, rozmiar, kolor)

    return Klocek(len(linie) * skok + po, rysuj, z_nastepnym)


def _kreska(c: Canvas, x1: float, x2: float, y: float, kolor: str = KRESKA) -> None:
    from reportlab.lib.colors import HexColor

    c.setStrokeColor(HexColor(kolor))
    c.setLineWidth(0.6)
    c.line(x1, y, x2, y)


def _pasek(c: Canvas, x: float, y: float, w: float, h: float, kolor: str) -> None:
    """Pasek poziomy: przy osi prosty, na końcu zaokrąglony."""
    from reportlab.lib.colors import HexColor

    c.setFillColor(HexColor(kolor))
    r = min(h / 2, 2.5, w)
    if w <= 0:
        return
    p = c.beginPath()
    p.moveTo(x, y)
    p.lineTo(x + w - r, y)
    p.arcTo(x + w - 2 * r, y, x + w, y + 2 * r, 270, 90)
    p.arcTo(x + w - 2 * r, y + h - 2 * r, x + w, y + h, 0, 90)
    p.lineTo(x, y + h)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def _uwaga(t: str, w: float) -> Klocek:
    """Trójkąt z wykrzyknikiem i zdanie: znak widać też bez koloru."""
    from reportlab.lib.colors import HexColor

    zdanie = _akapit(t, w - 16, rozmiar=8.5, kolor=DRUGI)

    def rysuj(c: Canvas, x: float, y: float) -> None:
        c.setStrokeColor(HexColor(UWAGA))
        c.setLineWidth(1)
        c.setLineJoin(1)
        p = c.beginPath()
        p.moveTo(x + 5, y - 5)
        p.lineTo(x + 10, y - 14)
        p.lineTo(x, y - 14)
        p.close()
        c.drawPath(p, stroke=1, fill=0)
        c.line(x + 5, y - 8, x + 5, y - 10.6)
        c.circle(x + 5, y - 12.3, 0.35, stroke=0, fill=1)
        zdanie.rysuj(c, x + 16, y - 4)

    return Klocek(zdanie.wysokosc + 6, rysuj)


# --- kafelki ----------------------------------------------------------------------------------------------------------


def _wielka(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    d, j = k.dane, k.tresc.get("jednostka", "")
    v = d["wartosc"]
    kolor = TRZECI if k.blad else TEKST
    t, jedn = _czysty(liczba(v, u.en, _miejsc([v], j)), GRUBA), _czysty(j if v is not None else "", ZWYKLA)
    rozmiar = 28.0
    while rozmiar > 12 and _szer(t, GRUBA, rozmiar) + _szer(f" {jedn}", ZWYKLA, rozmiar / 2) > w:
        rozmiar -= 1

    def rysuj(c: Canvas, x: float, y: float) -> None:
        _pisz(c, x, y - 28, t, GRUBA, rozmiar, kolor)
        if jedn:
            _pisz(
                c,
                x + _szer(t, GRUBA, rozmiar) + (1 if jedn == "%" else rozmiar / 6),
                y - 28,
                jedn,
                ZWYKLA,
                rozmiar / 2,
                DRUGI,
            )

    klocki = [Klocek(40, rysuj)]
    if "porownanie" in d:
        klocki.append(_dwa_kroje(*porownanie(k.tresc, d, u.en), w))
    return klocki


def _dwa_kroje(gruby: str, zwykly: str, w: float) -> Klocek:
    """Zdanie z pogrubionym początkiem, łamane do szerokości."""
    gruby, zwykly, r = _czysty(gruby, GRUBA), _czysty(zwykly, ZWYKLA), 9.5
    x0 = _szer(f"{gruby} ", GRUBA, r) if gruby else 0
    pierwsza, reszta = "", zwykly.split(" ")
    while reszta and x0 + _szer(f"{pierwsza} {reszta[0]}".strip(), ZWYKLA, r) <= w:
        pierwsza = f"{pierwsza} {reszta.pop(0)}".strip()
    dalej = _zlam(" ".join(reszta), ZWYKLA, r, w) if reszta else []

    def rysuj(c: Canvas, x: float, y: float) -> None:
        if gruby:
            _pisz(c, x, y - r, gruby, GRUBA, r, TEKST)
        for i, linia in enumerate([pierwsza, *dalej]):
            _pisz(c, x + (0 if i else x0), y - r - i * 13.5, linia, ZWYKLA, r, DRUGI)

    return Klocek((1 + len(dalej)) * 13.5, rysuj)


def _postep(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    from reportlab.lib.colors import HexColor

    v, cel, j = k.dane["wartosc"], k.dane.get("cel"), k.tresc.get("jednostka", "")
    miejsc = _miejsc([v, cel], j)
    klocki = _wielka(k, w, u)
    czesc = min(1.0, max(0.0, (v or 0) / cel)) if cel else 0.0
    opis = f"{'of' if u.en else 'z'} {liczba(cel, u.en, miejsc, j)}"
    if cel and v is not None:
        opis += f" ({liczba(math.floor(v / cel * 100), u.en)}%)"

    def rysuj(c: Canvas, x: float, y: float) -> None:
        c.setFillColor(HexColor(KRESKA))
        c.roundRect(x, y - 7, w, 6, 2.5, stroke=0, fill=1)
        _pasek(c, x, y - 7, w * czesc, 6, KOLORY[0])

    return [*klocki, Klocek(14, rysuj), _akapit(opis, w, kolor=DRUGI)]


def _kolory(n: int) -> tuple[str, ...]:
    return (KOLORY[0], TLO_SERII) if n == 2 else KOLORY


def _legenda(nazwy: list[str], w: float) -> Klocek:
    from reportlab.lib.colors import HexColor

    miejsca, x, y = [], 0.0, 0
    for i, nazwa in enumerate(nazwy):
        t = _utnij(_czysty(nazwa, ZWYKLA), ZWYKLA, 8.5, w - 14)
        szer = _szer(t, ZWYKLA, 8.5) + 14
        if x and x + szer > w:
            x, y = 0.0, y + 1
        miejsca.append((x, y, t, _kolory(len(nazwy))[i]))
        x += szer + 12

    def rysuj(c: Canvas, x0: float, y0: float) -> None:
        for dx, wiersz, t, kolor in miejsca:
            c.setFillColor(HexColor(kolor))
            c.circle(x0 + dx + 3.5, y0 - 6.5 - wiersz * 13, 3, stroke=0, fill=1)
            _pisz(c, x0 + dx + 11, y0 - 9.5 - wiersz * 13, t, ZWYKLA, 8.5, DRUGI)

    return Klocek(13 * (y + 1) + 6, rysuj, True)


def podzialka(dol: float, gora: float, *, calkowite: bool = False, ile: int = 4) -> list[float]:
    """Okrągłe wartości osi, zawsze z zerem albo pod najmniejszą liczbą."""
    dol, gora = min(0.0, dol), max(0.0, gora)
    if dol == gora:
        gora = 1.0
    krok = (gora - dol) / ile
    rzad = 10 ** math.floor(math.log10(krok))
    krok = next(m * rzad for m in (1, 2, 2.5, 3, 4, 5, 10) if m * rzad >= krok * 0.999)
    if calkowite:  # „2,5 zlecenia” na osi nic nie znaczy
        krok = math.ceil(krok)
    od, do = math.floor(dol / krok + 1e-9), math.ceil(gora / krok - 1e-9)
    return [round(i * krok, 10) for i in range(od, do + 1)]


def _wykres(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    d, serie = k.dane, k.dane["serie"]
    if not d["x"]:
        return [_akapit("No data for this period." if u.en else "W tym okresie nie ma danych.", w, kolor=TRZECI)]
    klocki = [_legenda([s["nazwa"] for s in serie], w)] if len(serie) > 1 else []
    rodzaj = k.tresc.get("wykres", "linia")
    if rodzaj == "paski":
        return klocki + _paski(k, w, u)
    wys = 170.0
    wartosci = [v for s in serie for v in s["y"] if v is not None]
    osie = podzialka(
        min(wartosci, default=0),
        max(wartosci, default=0),
        calkowite=all(float(v).is_integer() for v in wartosci),
    )
    podpisy = _os(osie, u.en)
    lewy = max(_szer(p, ZWYKLA, 7.5) for p in podpisy) + 8
    n, pole = len(d["x"]), w - lewy - 6
    dol, gora = osie[0], osie[-1]
    krok = pole / n if rodzaj == "slupki" else pole / max(1, n - 1)
    pod = [_utnij(_czysty(x, ZWYKLA), ZWYKLA, 7.5, 90) for x in _podpisy(d["x"], u.en)]
    najszerszy = max(_szer(p, ZWYKLA, 7.5) for p in pod) + 10
    co = max(1, math.ceil(najszerszy / krok)) if krok else 1

    def rysuj(c: Canvas, x: float, y: float) -> None:
        y0, h, x0 = y - wys + 18, wys - 26, x + lewy

        def py(v: float) -> float:
            return y0 + (v - dol) / (gora - dol) * h

        def px(i: int) -> float:
            return x0 + (krok * (i + 0.5) if rodzaj == "slupki" else (krok * i if n > 1 else pole / 2))

        for v, p in zip(osie, podpisy, strict=True):
            _kreska(c, x0, x + w, py(v), "#d6d6d6" if v == 0 else KRESKA)
            _pisz(c, x0 - 6, py(v) - 2.6, p, ZWYKLA, 7.5, TRZECI, "p")
        for i in range(0, n, co):
            pol = _szer(pod[i], ZWYKLA, 7.5) / 2
            _pisz(c, min(max(px(i), x0 + pol), x + w - pol), y0 - 13, pod[i], ZWYKLA, 7.5, TRZECI, "s")
        (_slupki if rodzaj == "slupki" else _linie)(c, serie, px, py, krok)

    return [*klocki, Klocek(wys, rysuj)]


def _linie(c: Canvas, serie: list[dict], px: Callable, py: Callable, _krok: float) -> None:
    from reportlab.lib.colors import HexColor

    kolory = _kolory(len(serie))
    for nr in reversed(range(len(serie))):  # pierwsza seria na wierzchu
        y, kolor = serie[nr]["y"], HexColor(kolory[nr])
        kawalki: list[list[tuple[float, float]]] = [[]]
        for i, v in enumerate(y):
            if v is None:
                kawalki.append([])
            else:
                kawalki[-1].append((px(i), py(v)))
        kawalki = [k for k in kawalki if k]
        c.setLineJoin(1)
        c.setLineCap(1)
        for k in kawalki:
            if nr == 0 and len(serie) <= 2 and len(k) > 1:
                p = c.beginPath()
                p.moveTo(k[0][0], py(0))
                for a, b in k:
                    p.lineTo(a, b)
                p.lineTo(k[-1][0], py(0))
                p.close()
                c.setFillColor(kolor, alpha=0.08)
                c.drawPath(p, stroke=0, fill=1)
                c.setFillAlpha(1)
            c.setStrokeColor(kolor)
            c.setLineWidth(1.6)
            p = c.beginPath()
            p.moveTo(*k[0])
            for a, b in k[1:]:
                p.lineTo(a, b)
            c.drawPath(p, stroke=1, fill=0)
            if len(k) == 1:
                c.setFillColor(kolor)
                c.circle(*k[0], 2.4, stroke=0, fill=1)
        if kawalki:
            c.setFillColor(kolor)
            c.setStrokeColor(HexColor("#ffffff"))
            c.setLineWidth(1.4)
            c.circle(*kawalki[-1][-1], 3.4, stroke=1, fill=1)


def _slupki(c: Canvas, serie: list[dict], px: Callable, py: Callable, krok: float) -> None:
    from reportlab.lib.colors import HexColor

    m, kolory = len(serie), _kolory(len(serie))
    szer = min(26.0, max(0.8, (krok * 0.72 - 1.4 * (m - 1)) / m))
    for nr, s in enumerate(serie):
        c.setFillColor(HexColor(kolory[nr]))
        for i, v in enumerate(s["y"]):
            if v:
                x = px(i) - (m * szer + (m - 1) * 1.4) / 2 + nr * (szer + 1.4)
                _slupek(c, x, szer, py(0), py(v))


def _slupek(c: Canvas, x: float, w: float, y0: float, y1: float) -> None:
    """Słupek przy osi prosty, a na końcu zaokrąglony, w górę albo w dół."""
    r = min(2.5, w / 2, abs(y1 - y0))
    k = r if y1 > y0 else -r
    p = c.beginPath()
    p.moveTo(x, y0)
    p.lineTo(x, y1 - k)
    p.curveTo(x, y1 - k * 0.45, x + r * 0.45, y1, x + r, y1)
    p.lineTo(x + w - r, y1)
    p.curveTo(x + w - r * 0.45, y1, x + w, y1 - k * 0.45, x + w, y1 - k)
    p.lineTo(x + w, y0)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def _paski(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    d, j = k.dane, k.tresc.get("jednostka", "")
    serie, kolory = d["serie"], _kolory(len(d["serie"]))
    wszystkie = [v for s in serie for v in s["y"] if v is not None]
    gora, miejsc = max([abs(v) for v in wszystkie], default=0) or 1, _miejsc(wszystkie, j)

    podpisy = _podpisy(d["x"], u.en)

    def jeden(i: int) -> Klocek:
        wartosci = [liczba(s["y"][i], u.en, miejsc, j) for s in serie]
        liczby = _czysty("  ".join(wartosci) if len(serie) == 1 else "", GRUBA)
        nazwa = _utnij(_czysty(podpisy[i], ZWYKLA), ZWYKLA, 9.5, w - _szer(liczby, GRUBA, 9) - 10)
        skok = 8 if len(serie) == 1 else 13

        def rysuj(c: Canvas, x: float, y: float) -> None:
            _pisz(c, x, y - 9.5, nazwa, ZWYKLA, 9.5, TEKST)
            _pisz(c, x + w, y - 9.5, liczby, GRUBA, 9, TEKST, "p")
            obok = max(_szer(t, ZWYKLA, 8) for t in wartosci) + 6 if len(serie) > 1 else 0
            for nr, s in enumerate(serie):
                szer = max(0.0, (s["y"][i] or 0) / gora) * (w - obok)
                _pasek(c, x, y - 20 - nr * skok, szer, 5.5, kolory[nr])
                if obok:
                    _pisz(c, x + szer + 5, y - 20 - nr * skok, _czysty(wartosci[nr], ZWYKLA), ZWYKLA, 8, DRUGI)

        return Klocek(20 + skok * len(serie), rysuj)

    pokazane = min(len(d["x"]), u.max_wierszy)
    return [jeden(i) for i in range(pokazane)] + _reszta(len(d["x"]) - pokazane, False, w, u)


def _reszta(ile: int, wiecej: bool, w: float, u: _Ustawienia) -> list[Klocek]:
    if ile <= 0 and not wiecej:
        return []
    if u.en:
        t = f"… and {ile}{' or more' if wiecej else ' more'}" if ile > 0 else "… and more"
    else:
        t = f"… i jeszcze {ile}{' albo więcej' if wiecej else ''}" if ile > 0 else "… i więcej"
    return [Klocek(4), _akapit(t, w, rozmiar=8.5, kolor=TRZECI)]


def _szerokosci(tresc: list[list[str]], w: float, rozmiar: float) -> list[float]:
    """Kolumny według najdłuższej treści; gdy się nie mieszczą, węższe zostają, a szerokie dzielą resztę."""
    n = len(tresc[0])
    chce = [max(_szer(x[j], GRUBA, rozmiar) for x in tresc) + 14 for j in range(n)]
    if (razem := sum(chce)) <= w:
        return [x + (w - razem) / n for x in chce]
    szer, wolne, zostalo = [0.0] * n, w, list(range(n))
    while zostalo:
        po = wolne / len(zostalo)
        waskie = [j for j in zostalo if chce[j] <= po]
        if not waskie:
            for j in zostalo:
                szer[j] = po
            break
        for j in waskie:
            szer[j] = chce[j]
            wolne -= chce[j]
        zostalo = [j for j in zostalo if j not in waskie]
    return szer


def _tabela(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    d, r = k.dane, 8.5
    kolumny = [x if isinstance(x, dict) else {"nazwa": x, "typ": "tekst"} for x in d["kolumny"]]
    wiersze, razem = d["wiersze"], d.get("razem", len(d["wiersze"]))
    if not wiersze:
        return [_akapit("Nothing here." if u.en else "Nic tu nie ma.", w, kolor=TRZECI)]
    suma, j = d.get("suma") or {}, k.tresc.get("jednostka", "")
    liczbowe, miejsc = [], []
    for nr, x in enumerate(kolumny):
        pola = [v for wiersz in wiersze if (v := wiersz[nr]) is not None]
        liczby = [v for v in pola if isinstance(v, (int, float)) and not isinstance(v, bool)]
        jest = len(liczby) == len(pola) > 0 or x["typ"] == "kwota"
        liczbowe.append(jest and x["typ"] in ("liczba", "kwota"))
        miejsc.append(_miejsc([*liczby, suma.get(x["nazwa"])], typ=x["typ"]) if jest else 0)

    def pole(v: object, nr: int) -> str:
        if v is None:
            return liczba(None, u.en) if kolumny[nr]["typ"] == "kwota" else ""
        if liczbowe[nr] and isinstance(v, (int, float)) and not isinstance(v, bool):
            x = kolumny[nr]
            z_waluta = x["typ"] == "kwota" and j in panele_licz.WALUTY and j not in x["nazwa"]
            return liczba(v, u.en, miejsc[nr], j if z_waluta else "")
        if isinstance(v, bool):
            return ("yes" if v else "no") if u.en else ("tak" if v else "nie")
        return _pole(v, u.en)

    pokazane = [[_czysty(pole(v, nr), ZWYKLA) for nr, v in enumerate(x)] for x in wiersze[: u.max_wierszy]]
    nazwy = [_czysty(x["nazwa"], ZWYKLA) for x in kolumny]
    stopka = [_czysty(pole(suma[x["nazwa"]], nr), GRUBA) if x["nazwa"] in suma else "" for nr, x in enumerate(kolumny)]
    if suma and not stopka[0]:
        stopka[0] = "Total" if u.en else "Razem"
    szer = _szerokosci([nazwy, *pokazane, *([stopka] if suma else [])], w, r)

    def wiersz(pola: list[str], czcionka: str, kolor: str, linii: int, kreska: str = KRESKA) -> Klocek:
        zlamane = [_zlam(t, czcionka, r, szer[nr] - 12, linii) for nr, t in enumerate(pola)]
        wys = max(map(len, zlamane)) * 12 + 11

        def rysuj(c: Canvas, x: float, y: float) -> None:
            dx = x
            for nr, linie in enumerate(zlamane):
                for i, t in enumerate(linie):
                    if liczbowe[nr]:
                        _pisz(
                            c,
                            dx + szer[nr] - (0 if nr == len(szer) - 1 else 12),
                            y - 14 - i * 12,
                            t,
                            czcionka,
                            r,
                            kolor,
                            "p",
                        )
                    else:
                        _pisz(c, dx, y - 14 - i * 12, t, czcionka, r, kolor)
                dx += szer[nr]
            _kreska(c, x, x + w, y - wys, kreska)

        return Klocek(wys, rysuj)

    naglowek = wiersz(nazwy, ZWYKLA, TRZECI, 2, "#d6d6d6")
    naglowek.z_nastepnym = True
    klocki = [naglowek]
    for x in pokazane:
        klocki.append(wiersz(x, ZWYKLA, TEKST, 3))
        klocki[-1].naglowek = naglowek
    klocki += _reszta(razem - len(pokazane), bool(d.get("wiecej")), w, u)
    if suma:
        klocki[-1].z_nastepnym = True
        klocki.append(wiersz(stopka, GRUBA, TEKST, 1, "#ffffff"))
    return klocki


BEZ_KWOTY = {
    False: "Są tu wpisy bez podanej kwoty. Nie weszły do sum ani średnich.",
    True: "Some entries have no amount. They are not in the totals or averages.",
}


def _klocki(k: Kafelek, w: float, u: _Ustawienia) -> list[Klocek]:
    t, rodzaj = k.tresc, k.tresc["rodzaj"]
    if rodzaj == "tekst":
        return [_akapit(t["nazwa"], w, czcionka=GRUBA, rozmiar=11, po=3, z_nastepnym=True), _akapit(t["tekst"], w)]
    if rodzaj in panele_licz.LICZBOWE:
        klocki = [_akapit(t["nazwa"], w, kolor=DRUGI, po=2, z_nastepnym=True)]
    else:
        klocki = [_akapit(t["nazwa"], w, czcionka=GRUBA, rozmiar=11, po=6, z_nastepnym=True)]
    if k.dane is not None:
        rysuj = {"liczba": _wielka, "postep": _postep, "wykres": _wykres}.get(rodzaj, _tabela)
        klocki += rysuj(k, w, u)
        if k.dane.get("bez_kwoty"):
            klocki.append(_akapit(BEZ_KWOTY[u.en], w, rozmiar=9, kolor=DRUGI))
    if k.blad:
        klocki.append(_uwaga(_czemu(k, u.strefa, u.en), w))
    elif k.dane is None:
        klocki.append(_akapit("No data yet." if u.en else "Nie ma jeszcze danych.", w, kolor=TRZECI))
    return klocki


# --- strony -----------------------------------------------------------------------------------------------------------

Rzad = list[tuple[float, list[Klocek]]]  # (przesunięcie w prawo, klocki pod sobą)


def _naglowek(o: Obraz, w: float, u: _Ustawienia) -> list[Klocek]:
    tresc = o.widok.tresc
    klocki = [_akapit(o.widok.nazwa, w, czcionka=GRUBA, rozmiar=20, po=2)]
    if tresc.get("opis"):
        klocki.append(_akapit(tresc["opis"], w, kolor=DRUGI, po=2))
    co = [okres_slowem(o.okres, u.en)] if o.okres else []
    co += [f"{f['nazwa']}: {f['wybrane']}" for f in o.filtry if f["wybrane"] is not None]
    co.append(f"{'read' if u.en else 'odczytano'} {_kiedy(o.odczytano, u.strefa, u.en)}")
    t = ", ".join(co)
    return [*klocki, _akapit(t[:1].upper() + t[1:], w, rozmiar=9, kolor=TRZECI)]


def _rzedy(o: Obraz, w: float, u: _Ustawienia, *, strony: bool) -> list[Rzad]:
    rzedy: list[Rzad] = [[(0.0, _naglowek(o, w, u))]]
    for rzad in panele_licz.uklad([(k.tresc, k.dane) for k in o.kafelki]):
        dlugi = strony and any(
            o.kafelki[i].tresc["rodzaj"] in ("tabela", "widok")
            and len((o.kafelki[i].dane or {}).get("wiersze", ())) > W_OBOK
            for _, numery in rzad
            for i in numery
        )
        if dlugi:
            rzedy += [[(0.0, _klocki(o.kafelki[i], w, u))] for _, numery in rzad for i in numery]
            continue
        czesci, x = sum(s for s, _ in rzad), 0.0
        pole = w - ODSTEP * (len(rzad) - 1)
        kolumny: Rzad = []
        for s, numery in rzad:
            szer, klocki = pole * s / czesci, []
            for i in numery:
                klocki += [Klocek(ODSTEP * 0.8)] if klocki else []
                klocki += _klocki(o.kafelki[i], szer, u)
            kolumny.append((x, klocki))
            x += szer + ODSTEP
        rzedy.append(kolumny)
    return rzedy


def _wysokosc(rzad: Rzad) -> float:
    return max(sum(k.wysokosc for k in klocki) for _, klocki in rzad)


def _na_strony(rzedy: list[Rzad], wys: float) -> list[list[tuple[float, float, Klocek]]]:
    """Każda strona: (x, odległość od góry, klocek)."""
    strony: list[list[tuple[float, float, Klocek]]] = [[]]
    y = 0.0

    def nowa() -> None:
        nonlocal y
        strony.append([])
        y = 0.0

    for rzad in rzedy:
        calosc = _wysokosc(rzad)
        if len(rzad) > 1 and calosc <= wys:
            if y + calosc > wys:
                nowa()
            for x, klocki in rzad:
                dy = y
                for k in klocki:
                    strony[-1].append((x, dy, k))
                    dy += k.wysokosc
            y += calosc + ODSTEP
            continue
        for _, klocki in rzad:  # jedna kolumna przechodzi na następną stronę między klockami
            i = 0
            while i < len(klocki):
                j = i  # klocki, które idą razem: tytuł, nagłówek i pierwszy wiersz
                while klocki[j].z_nastepnym and j + 1 < len(klocki):
                    j += 1
                razem = klocki[i : j + 1]
                if y and y + sum(k.wysokosc for k in razem) > wys:
                    nowa()
                    if razem[0].naglowek:
                        razem = [razem[0].naglowek, *razem]
                for k in razem:
                    strony[-1].append((0.0, y, k))
                    y += k.wysokosc
                i = j + 1
            y += ODSTEP
    return strony


def _pdf(o: Obraz, gdzie: str | io.BytesIO, *, en: bool, strony: bool) -> None:
    from reportlab.pdfgen.canvas import Canvas

    _czcionki()
    u = _Ustawienia(en, o.widok.tresc["strefa"], 10**6 if strony else W_OBRAZIE)
    szer, wys = A4 if strony else (SZER_OBRAZU, 0.0)
    rzedy = _rzedy(o, szer - 2 * MARGINES, u, strony=strony)
    if strony:
        kartki = _na_strony(rzedy, wys - 2 * MARGINES - 14)
    else:
        wys = sum(map(_wysokosc, rzedy)) + ODSTEP * (len(rzedy) - 1) + 2 * MARGINES
        kartki = _na_strony(rzedy, math.inf)
    c = Canvas(gdzie, pagesize=(szer, wys))
    c.setTitle(o.widok.nazwa)
    for nr, kartka in enumerate(kartki, 1):
        for x, y, k in kartka:
            k.rysuj(c, MARGINES + x, wys - MARGINES - y)
        if len(kartki) > 1:
            _pisz(c, szer - MARGINES, MARGINES - 8, f"{nr} / {len(kartki)}", ZWYKLA, 8, TRZECI, "p")
        c.showPage()
    c.save()


def zapisz(cel: Path, o: Obraz, *, en: bool = False) -> None:
    """Zapisuje raport: `.pdf` albo `.png`."""
    if cel.suffix == ".pdf":
        _pdf(o, str(cel), en=en, strony=True)
        return
    import pypdfium2

    b = io.BytesIO()
    _pdf(o, b, en=en, strony=False)
    dokument = pypdfium2.PdfDocument(b.getvalue())
    try:
        skala = SKALA if dokument[0].get_height() <= WYSOKI else 1
        dokument[0].render(scale=skala).to_pil().save(cel, optimize=True)
    finally:
        dokument.close()
