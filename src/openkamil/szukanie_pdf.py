"""Tekst w podglądzie PDF-a: „Znajdź” i zaznaczanie myszą.

Okno pokazuje strony PDF-a jako obrazy, więc szukać musi serwer: oddaje numer strony i ramki do zaznaczenia w ułamkach
strony. Wielkość liter, polskie znaki i podział na wiersze nie mają znaczenia. Strona bez tekstu to zwykle skan: okno mówi
wtedy, że przeczyta ją Kamil. Do zaznaczania i kopiowania okno dostaje kawałki wierszy z miejscem na stronie i kładzie je
niewidoczne na obrazie.
"""

from __future__ import annotations

import ctypes
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from typing import Any, NamedTuple

from openkamil import podglad_plikow
from openkamil.pamiec import BladPamieci
from openkamil.pamiec_tekst import bez_ogonkow
from openkamil.zamazywanie import _tekst_strony, _wiersze

MAX_TRAFIEN = 1000  # więcej nikt nie obejrzy po kolei; okno mówi wtedy „ponad 1000”
MIN_TEKSTU = 5  # znaków; tyle samo co przy zamazywaniu: mniej ma strona, która jest zdjęciem
_DZIELENIE = "\u00ad\ufffe"  # kreska, która na końcu wiersza dzieli słowo
_BEZ_ZNACZENIA = _DZIELENIE + "\u200b\ufeff"  # niewidoczne znaki, też z podziału słowa na końcu wiersza
MAX_KAWALKOW = 5000  # na stronę; tyle nie ma nawet gęsta tabela
_PRZERWA = 1.5  # odstęp większy niż tyle wysokości litery to następna kolumna, a nie następne słowo
_LUZ = 0.12  # tyle wysokości litery ponad zwykłą spację może już dzielić dwie kolumny, jeśli pasuje do innych wierszy
_ROWNO = 0.15  # z taką dokładnością (w wysokościach litery) kolumny stoją równo jedna pod drugą
_ZASIEG = 15  # wierszy tej samej tabeli szukamy najwyżej tyle wysokości litery wyżej i niżej
_NUMER = re.compile(
    r"(?:§ ?)?(?:\d{1,3}[a-z]?|[ivxIVX]+|[^\W\d_])[.)]+(?:\d+\))?|[^\w\s]"
)  # „1)”, „a.”, „§ 2.”, „•”: za numerem punktu nie ma kolumny
_SKOS = 10  # stopni; tekst na ukos to zwykle znak wodny, a jego ramka zasłoniłaby prawdziwą treść
_BOK = 10_000  # siatka, na której pdfium podaje miejsce na stronie; dokładność 0,01%

Ramka = tuple[float, float, float, float]  # lewo, góra, szerokość, wysokość w ułamkach strony
Boki = tuple[float, float, float, float]  # lewo, dół, prawo, góra w punktach PDF


@dataclass(frozen=True)
class Trafienie:
    strona: int
    ramki: list[Ramka]


@dataclass(frozen=True)
class Kawalek:
    """Kawałek jednego wiersza. `po`: co stoi za nim, żeby skopiowany tekst miał wiersze i kolumny."""

    tekst: str
    ramka: Ramka
    obrot: int = 0  # w którą stronę biegnie na ekranie: 0 w prawo, 90 w dół, 180 w lewo, 270 w górę
    po: str = "\n"


class _Odstep(NamedTuple):
    """Miejsce w wierszu, w którym może zaczynać się następna kolumna."""

    znak: int  # pierwszy znak za odstępem
    od: float
    do: float
    pewny: bool  # tak szeroki, że to kolumna bez pytania innych wierszy
    przed: str  # tekst od poprzedniej pewnej kolumny

    @property
    def tabela(self) -> bool:
        return self.pewny and not _NUMER.fullmatch(self.przed)


class _Wiersz(NamedTuple):
    kierunek: tuple[int, int]
    poprzek: float
    litera: float
    odstepy: list[_Odstep]


@dataclass(frozen=True)
class TekstStrony:
    kawalki: list[Kawalek] = field(default_factory=list)
    skan: bool = False  # na stronie coś jest, ale nie tekst


@dataclass(frozen=True)
class Znalezione:
    trafienia: list[Trafienie] = field(default_factory=list)
    wiecej: bool = False
    bez_tekstu: int = 0  # na ilu stronach jest coś, co nie jest tekstem


def _gladki(tekst: str) -> tuple[str, list[int]]:
    """Tekst do porównania i miejsce każdego jego znaku w oryginale. Kilka odstępów albo nowy wiersz to jedna spacja."""
    znaki: list[str] = []
    skad: list[int] = []
    for i, z in enumerate(tekst):
        if z in _BEZ_ZNACZENIA:
            continue
        if z.isspace():
            if znaki and znaki[-1] != " ":
                znaki.append(" ")
                skad.append(i)
            continue
        for x in bez_ogonkow(z):
            znaki.append(x)
            skad.append(i)
    return "".join(znaki), skad


def _miejsca(tekst: str, szukane: str) -> list[tuple[int, int]]:
    """[(od, do)] w oryginalnym tekście, po kolei i bez nakładania."""
    gladki, skad = _gladki(tekst)
    out, od = [], 0
    while (k := gladki.find(szukane, od)) >= 0:
        od = k + len(szukane)
        out.append((skad[k], skad[od - 1] + 1))
    return out


def _na_stronie(strona: Any, boki: Boki) -> Ramka:
    """Punkty PDF na ułamki obrazu strony, także gdy strona jest obrócona albo przycięta."""
    import pypdfium2.raw as raw

    def punkt(x: float, y: float) -> tuple[float, float]:
        a, b = ctypes.c_int(), ctypes.c_int()
        raw.FPDF_PageToDevice(strona, 0, 0, _BOK, _BOK, 0, x, y, a, b)
        return a.value / _BOK, b.value / _BOK

    (ax, ay), (bx, by) = punkt(boki[0], boki[1]), punkt(boki[2], boki[3])
    lewo, gora = min(ax, bx), min(ay, by)
    return lewo, gora, max(ax, bx) - lewo, max(ay, by) - gora


def _to_skan(strona: Any, tekst: str) -> bool:
    """Na stronie coś jest, ale nie tekst. Pusta kartka to nie skan."""
    import pypdfium2.raw as raw

    return len(tekst.strip()) < MIN_TEKSTU and raw.FPDFPage_CountObjects(strona) > 0


@lru_cache(maxsize=2)
def _teksty(plik: Path, zmieniono: int, rozmiar: int) -> tuple[tuple[str, ...], int]:  # noqa: ARG001 - zmieniony plik czytamy od nowa
    """Tekst każdej strony i liczba stron, na których coś jest, ale nie tekst. Zostaje w pamięci, bo człowiek dopisuje kolejne litery w tym samym pliku."""
    import pypdfium2 as pdfium

    teksty, bez_tekstu = [], 0
    with podglad_plikow._PDFIUM:
        pdf = podglad_plikow._otworz_pdf(plik)
        try:
            for nr in range(len(pdf)):
                try:
                    strona = pdf[nr]
                    teksty.append(_tekst_strony(strona.get_textpage()))
                    bez_tekstu += _to_skan(strona, teksty[-1])
                    strona.close()
                except pdfium.PdfiumError:
                    teksty.append("")  # uszkodzonej strony okno też nie pokaże
        finally:
            pdf.close()
    return tuple(teksty), bez_tekstu


def szukaj(plik: Path, fraza: str) -> Znalezione:
    """Każde miejsce w PDF-ie z szukanym tekstem. BladPamieci, gdy pliku nie da się otworzyć."""
    stan = plik.stat()
    teksty, bez_tekstu = _teksty(plik, stan.st_mtime_ns, stan.st_size)
    szukane = _gladki(fraza)[0].strip()
    miejsca = [(nr, od, do) for nr, t in enumerate(teksty) for od, do in _miejsca(t, szukane)] if szukane else []
    trafienia: list[Trafienie] = []
    if not miejsca:
        return Znalezione(bez_tekstu=bez_tekstu)
    with podglad_plikow._PDFIUM:
        pdf = podglad_plikow._otworz_pdf(plik)
        try:
            for nr, grupa in groupby(miejsca[:MAX_TRAFIEN], key=lambda m: m[0]):
                strona = pdf[nr]
                tp = strona.get_textpage()
                for _, od, do in grupa:
                    paski = _wiersze([tp.get_charbox(i, loose=True) for i in range(od, do)])
                    trafienia.append(Trafienie(nr + 1, [_na_stronie(strona, p) for p in paski]))
                strona.close()
        finally:
            pdf.close()
    return Znalezione(trafienia, len(miejsca) > MAX_TRAFIEN, bez_tekstu)


def tekst_strony(plik: Path, nr: int) -> TekstStrony:
    """Tekst jednej strony w kawałkach, do położenia na jej obrazie. BladPamieci, gdy strony nie da się otworzyć."""
    import pypdfium2 as pdfium

    with podglad_plikow._PDFIUM:
        pdf = podglad_plikow._otworz_pdf(plik)
        try:
            strona = pdf[nr - 1]
            tp = strona.get_textpage()
            tekst = _tekst_strony(tp)
            kawalki = [k for k in _kawalki(strona, tp, tekst) if k]
            wynik = TekstStrony(kawalki[:MAX_KAWALKOW], _to_skan(strona, tekst))
            strona.close()
            return wynik
        except (pdfium.PdfiumError, IndexError):
            raise BladPamieci(f"„{plik.name}”: strony {nr} nie da się otworzyć") from None
        finally:
            pdf.close()


def _kawalki(strona: Any, tp: Any, tekst: str) -> Iterator[Kawalek | None]:
    """Dzieli tekst na końcu wiersza i tam, gdzie zaczyna się następna kolumna."""
    kolumny = _kolumny(tp, tekst)
    znaki: list[str] = []
    boki: list[Boki] = []
    for i, z in enumerate(tekst):
        if z == "\n":
            if znaki:
                yield _kawalek(strona, znaki, boki, "\n")
                znaki, boki = [], []
            continue
        if z in _DZIELENIE:
            z = "-"
        elif z in _BEZ_ZNACZENIA:
            continue
        if z.isspace():
            if znaki and znaki[-1] != " ":
                znaki.append(" ")
            continue
        b = tp.get_charbox(i, loose=True)
        if boki:
            p = boki[-1]
            obok = max(b[0] - p[2], p[0] - b[2])
            nad = max(b[1] - p[3], p[1] - b[3])
            if max(obok, nad) > _PRZERWA * max(p[2] - p[0], p[3] - p[1]):
                yield _kawalek(strona, znaki, boki, "\t" if (obok > nad) == _w_poziomie(boki) else "\n")
                znaki, boki = [], []
            elif i in kolumny:
                yield _kawalek(strona, znaki, boki, "\t")
                znaki, boki = [], []
        znaki.append(z)
        boki.append(b)
    if znaki:
        yield _kawalek(strona, znaki, boki, "\n")


def _kolumny(tp: Any, tekst: str) -> set[int]:
    """Znaki, od których zaczyna się kolumna, choć odstęp przed nimi jest mały.

    Kwota dosunięta do prawej i data dosunięta do lewej stoją prawie obok siebie. Sam wiersz wygląda wtedy
    jak zdanie, a że to dwie kolumny, widać dopiero po wierszach wyżej i niżej.
    """
    wiersze, spacje = _uklad(tp, tekst)
    kolumny = set()
    for w in wiersze:
        blisko = [
            x
            for x in wiersze
            if x is not w
            and x.kierunek == w.kierunek
            and abs(x.poprzek - w.poprzek) <= _ZASIEG * w.litera
            and any(o.tabela for o in x.odstepy)
        ]
        tabela = any(o.tabela for o in w.odstepy)
        for o in w.odstepy:
            if o.pewny:
                continue
            zgodne = sum(any(_ta_sama_kolumna(o, p, w.litera, spacje and tabela) for p in x.odstepy) for x in blisko)
            # Wiersz bez ani jednego szerokiego odstępu to raczej zwykły tekst, więc musi pasować mocniej.
            if zgodne >= (2 if tabela else 4):
                kolumny.add(o.znak)
    return kolumny


def _ta_sama_kolumna(o: _Odstep, p: _Odstep, litera: float, spacje: bool) -> bool:
    if spacje and min(o.do, p.do) - max(o.od, p.od) >= _LUZ * litera:
        return True  # wspólny pusty pas
    # Gdy PDF nie zapisuje spacji, ten sam początek („Farba biała”, „Farba szara”) też stoi równo.
    rowno = min(abs(o.od - p.od), abs(o.do - p.do)) <= _ROWNO * litera
    return rowno and (spacje or o.przed != p.przed)


def _uklad(tp: Any, tekst: str) -> tuple[list[_Wiersz], bool]:
    """Wiersze z odstępami większymi niż spacja i to, czy PDF w ogóle zapisuje spacje."""
    import pypdfium2.raw as raw

    wiersze: list[_Wiersz] = []
    znaki: list[tuple[int, str, Boki]] = []
    spacje, pion = False, 0

    def zamknij() -> None:
        if w := _wiersz(znaki, pion):
            wiersze.append(w)
        znaki.clear()

    for i, z in enumerate(tekst):
        if z == "\n":
            zamknij()
        elif z in _BEZ_ZNACZENIA or (z.isspace() and raw.FPDFText_IsGenerated(tp, i) == 1):
            continue  # tę spację dopisał czytnik, w pliku jest tam puste miejsce
        else:
            b = tp.get_charbox(i, loose=True)
            if z.isspace():
                spacje = True
            else:
                os = round(raw.FPDFText_GetCharAngle(tp, i) / (math.pi / 2)) % 2  # 1: tekst biegnie w górę albo w dół
                p = znaki[-1][2] if znaki else b
                if os != pion or max(b[1 - os] - p[3 - os], p[1 - os] - b[3 - os]) > 0:
                    zamknij()  # komórka w kilku wierszach: następny znak stoi wyżej albo niżej
                pion = os
            znaki.append((i, z, b))
    zamknij()
    return wiersze, spacje


def _wiersz(znaki: list[tuple[int, str, Boki]], os: int) -> _Wiersz | None:
    boki = [b for _, z, b in znaki if not z.isspace()]
    if len(boki) < 2:
        return None
    znak = 1 if boki[-1][os] >= boki[0][os] else -1
    litera = max(b[3 - os] - b[1 - os] for b in boki)
    pewny = _PRZERWA * litera
    odstepy: list[_Odstep] = []
    przed = ""
    koniec: float | None = None
    litera_do = 0.0  # gdzie kończy się ostatnia litera, bez spacji za nią
    for i, z, b in znaki:
        od, do = sorted((znak * b[os], znak * b[os + 2]))
        if z.isspace():
            if koniec is not None:
                koniec = max(koniec, do)
                przed += " "
            continue
        if koniec is not None and od - koniec > _LUZ * litera:
            szeroki = od - litera_do > pewny
            odstepy.append(_Odstep(i, litera_do, od, szeroki, przed.strip()))
            if szeroki:
                przed = ""
        przed += z
        koniec = litera_do = do
    return _Wiersz((os, znak), (boki[0][1 - os] + boki[0][3 - os]) / 2, litera, odstepy)


def _w_poziomie(boki: list[Boki]) -> bool:
    return abs(boki[-1][0] - boki[0][0]) >= abs(boki[-1][1] - boki[0][1])


def _kawalek(strona: Any, znaki: list[str], boki: list[Boki], po: str) -> Kawalek | None:
    """None: tekst na ukos."""
    import pypdfium2.raw as raw

    # Znaki jednego napisu stoją na wspólnej linii, więc kierunek widać po ich lewych dolnych rogach.
    dx, dy = boki[-1][0] - boki[0][0], boki[0][1] - boki[-1][1]
    kat = math.degrees(math.atan2(dy, dx))
    obrot = round(kat / 90) * 90
    # Sam indeks („m²”) też podnosi ostatni znak, ale nie o całą literę.
    if abs(kat - obrot) > _SKOS and min(abs(dx), abs(dy)) > boki[0][3] - boki[0][1]:
        return None
    obrot += 90 * raw.FPDFPage_GetRotation(strona)
    calosc = (min(b[0] for b in boki), min(b[1] for b in boki), max(b[2] for b in boki), max(b[3] for b in boki))
    return Kawalek("".join(znaki).strip(), _na_stronie(strona, calosc), obrot % 360, po)
