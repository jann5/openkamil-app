"""Gdzie na skanie albo zdjęciu dokumentu są dane do zamazania.

Odczyt z obrazu się myli, a przeoczone nazwisko to wyciek. Dlatego szukam w obu odczytach strony naraz, litery i cyfry
podobne do siebie („0” i „O”, „1” i „l”) uznaję za te same, a numerów nie skreślam za złą cyfrę kontrolną, bo to może być
błąd odczytu. Słowo podobne do szukanego zakrywam, gdy odczyty się o nie spierają. Gdy oba widzą to samo, na przykład
„Kowalska” zamiast „Kowalski”, to pewnie inna osoba: zostaje i mówię o niej.
"""

from __future__ import annotations

import functools
import math
import re
import statistics
import time
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import podglad_plikow, tekst_skanu
from openkamil.pamiec import BladPamieci
from openkamil.tekst_skanu import BladOdczytu, Odczyty

Punkt = tuple[float, float]
Rogi = tuple[Punkt, Punkt, Punkt, Punkt]  # w ułamkach obrazu, od lewego górnego rogu

CZAS_S = 120  # czytania na jedno wywołanie; przeczytane strony zostają w pamięci, więc następne idzie dalej
MALY_OBRAZEK = 0.01  # część strony; mniejsze to ikony i kropki

_PODOBNE = str.maketrans({"0": "o", "1": "l", "5": "s", "2": "z", "8": "b", "i": "l", "ł": "l", "ß": "b"})
_MYLONE = {"m": "(?:m|rn)", "w": "(?:w|vv)", "d": "(?:d|cl)", "u": "[uv]", "v": "[uv]", "g": "[gq9]", "j": "[jl]"}
_ODSTEPY = re.compile(r"[\s\u00ad\u200b\ufeff\ufffe\u2010-\u2015\-]")
_CYFRY = str.maketrans("OoQDlIi|!SsBZz", "00001111155822")
_LICZBOWE = re.compile(r"[\dOoQDlIi|!SsBZz.,()/+-]+")


@dataclass
class _Slowo:
    tekst: str
    rogi: Rogi
    lewo: float
    prawo: float
    y: float
    pismo: float

    @property
    def srodek(self) -> Punkt:
        return sum(x for x, _ in self.rogi) / 4, sum(y for _, y in self.rogi) / 4


@dataclass
class Miejsce:
    co: str
    slowa: list[_Slowo]


@dataclass
class NaStronie:
    nr: int
    miejsca: list[Miejsce] = field(default_factory=list)
    podobne: list[tuple[str, str]] = field(default_factory=list)  # czego szukano, co tam jest
    pusta: bool = False  # nic czytelnego: pismo ręczne, zdjęcie

    @property
    def ramki(self) -> list[Rogi]:
        return [s.rogi for m in self.miejsca for s in m.slowa]


# --- tekst z odczytu ----------------------------------------------------------------------------------------------------


def gladki(t: str) -> str:
    """Znak w znak: bez wielkich liter, ogonków i różnic, które myli odczyt („Łoś 10” i „los lO”)."""
    t = re.sub(r"(?<=\w)[|!](?=\w)", "l", t)  # na brzegu słowa to raczej kreska tabeli
    return "".join(unicodedata.normalize("NFD", z.lower())[:1] or z for z in t).translate(_PODOBNE)


def _z_cyframi(t: str) -> str:
    """Znak w znak: w tym, co wygląda na liczbę, „O” i „l” to też cyfry."""
    if _LICZBOWE.fullmatch(t) and any(z.isdigit() for z in t):
        return t.translate(_CYFRY)
    return t


def _linie(odczyt: list, szer: float, wys: float) -> list[list[_Slowo]]:
    """Kawałki linii z miejscem na prostej kartce: krzywy skan i zdjęcie bokiem też mają swoje „obok” i „pod spodem”."""
    kat = tekst_skanu._kat(odczyt, szer, wys)
    c, s = math.cos(-kat), math.sin(-kat)

    def prosto(p: Punkt) -> Punkt:
        x, y = p[0] * szer, p[1] * wys
        return x * c - y * s, x * s + y * c

    linie = []
    for _, slowa in odczyt:
        linia = []
        for t, *q in slowa:
            ld, pd, lg = (q[0], 1 - q[1]), (q[2], 1 - q[3]), (q[4], 1 - q[5])
            rogi = (lg, (pd[0] + lg[0] - ld[0], pd[1] + lg[1] - ld[1]), pd, ld)
            a, b, g = prosto(ld), prosto(pd), prosto(lg)
            wysokosc = math.hypot(a[0] - g[0], a[1] - g[1])
            linia.append(_Slowo(t, rogi, min(a[0], b[0]), max(a[0], b[0]), (a[1] + b[1]) / 2, max(wysokosc, 1.0)))
        if linia:
            linie.append(linia)
    return linie


def _ciagi(linie: list[list[_Slowo]]) -> Iterator[list[list[_Slowo]]]:
    """W czym szukać: cały wiersz kartki i linia z tą pod nią. Imię w jednej kratce, a nazwisko w drugiej, i numer
    złamany na dwa wiersze to dalej jedno miejsce."""
    wiersze: list[list[list[_Slowo]]] = []
    for x in sorted(linie, key=lambda x: x[0].lewo):
        for w in wiersze:
            o = w[-1][-1]
            if abs(o.y - x[0].y) < 0.5 * min(o.pismo, x[0].pismo) and x[0].lewo > o.prawo - 0.5 * o.pismo:
                w.append(x)
                break
        else:
            wiersze.append([x])
    for w in wiersze:
        yield [[s for x in w for s in x]]
    for x in linie:
        y, pismo = x[-1].y, statistics.median(s.pismo for s in x)
        nizej = [
            z
            for z in linie
            if 0.6 * pismo < z[0].y - y < 2.5 * pismo and z[0].lewo < x[-1].prawo and z[-1].prawo > x[0].lewo
        ]
        if nizej:
            yield [x, min(nizej, key=lambda z: z[0].y - y)]


def _sklej(ciag: list[list[_Slowo]]) -> tuple[str, list[_Slowo | None]]:
    """Tekst ciągu i słowo, z którego jest każdy znak."""
    tekst, czyje = [], []
    for i, linia in enumerate(ciag):
        for j, s in enumerate(linia):
            if i or j:
                tekst.append("\n" if not j else " ")
                czyje.append(None)
            tekst.append(s.tekst)
            czyje += [s] * len(s.tekst)
    return "".join(tekst), czyje


# --- czego szukam -------------------------------------------------------------------------------------------------------


@functools.lru_cache(256)
def _wzor(fraza: str) -> re.Pattern[str]:
    """Szukana fraza z literami, które odczyt myli z innymi: „Ł” bywa „t”, a „m” to „rn”. Trafienia mogą zachodzić."""
    znaki = _ODSTEPY.sub("", fraza.rstrip("*"))
    czesci = ("[ltfk]" if z in "łŁ" else _MYLONE.get(g := gladki(z), re.escape(g)) for z in znaki)
    return re.compile(f"(?=({''.join(czesci)}))")


def _frazy(tekst: str, frazy: dict[str, str]) -> Iterator[tuple[str, int, int]]:
    """Jak w tekście PDF-a, tylko w `gladki`. Odczyt skleja słowa („AnnaWzorcowa”), więc wielka litera po małej i cyfra
    obok litery też zaczynają nowe słowo."""

    def w_srodku(i: int) -> bool:
        a, b = tekst[i - 1 : i], tekst[i : i + 1]
        return a.isalpha() and b.isalpha() and not (a.islower() and b.isupper()) or a.isdigit() and b.isdigit()

    skad = [i for i, z in enumerate(tekst) if not _ODSTEPY.match(z)]
    ciag = gladki(tekst)
    ciag = "".join(ciag[i] for i in skad)
    for fraza in frazy:
        for m in _wzor(fraza).finditer(ciag):
            a, b = skad[m.start(1)], skad[m.end(1) - 1] + 1
            if w_srodku(a) or not fraza.endswith("*") and w_srodku(b):
                continue
            yield fraza, a, b


def _ile_cyfr(t: str) -> int:
    return sum(z.isdigit() for z in t)


def _pesele(t: str) -> Iterator[tuple[int, int]]:
    from openkamil.zamazywanie import _pesel

    for m in re.finditer(r"(?<!\d)\d(?: ?\d){10}(?!\d)", t):
        if " " not in m[0] or _pesel(m[0].replace(" ", "")):
            yield m.span()
    for m in re.finditer(r"(?i)\bpesel\b\W{0,4}(\d[\d ]*\d)", t):  # odczyt zgubił albo dodał cyfrę
        if 8 <= _ile_cyfr(m[1]) <= 13:
            yield m.span(1)


def _konta(t: str) -> Iterator[tuple[int, int]]:
    for m in re.finditer(r"(?<!\d)(?:PL\s?)?\d{2}(?:[ \-\n]{0,2}\d{3,5}){5,7}(?!\d)", t):
        if 24 <= _ile_cyfr(m[0]) <= 28:
            yield m.span()


def _maile(t: str) -> Iterator[tuple[int, int]]:
    yield from (m.span() for m in re.finditer(r"\S+[@©®]\S*[^\W\d_]\S*", t))


def _telefony(t: str) -> Iterator[tuple[int, int]]:
    from openkamil.zamazywanie import RODZAJE

    yield from (m.span() for m in RODZAJE["telefon"][0].finditer(t))
    for m in re.finditer(r"(?i)\b(?:tel|telefon|kom|mobile|phone)\b\W{0,4}(\+?\d[\d \-]*\d)", t):
        if 7 <= _ile_cyfr(m[1]) <= 13:
            yield m.span(1)


_RODZAJE = {"PESEL": _pesele, "numer konta": _konta, "e-mail": _maile, "telefon": _telefony}


def _roznica(a: str, b: str, najwiecej: int) -> int:
    """Ile liter trzeba zmienić, dodać albo usunąć; powyżej `najwiecej` nie liczę dalej."""
    if abs(len(a) - len(b)) > najwiecej:
        return najwiecej + 1
    poprzedni = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nowy = [i]
        for j, y in enumerate(b, 1):
            nowy.append(min(poprzedni[j] + 1, nowy[-1] + 1, poprzedni[j - 1] + (x != y)))
        if min(nowy) > najwiecej:
            return najwiecej + 1
        poprzedni = nowy
    return poprzedni[-1]


def _zblizone(wiersz: list[_Slowo], fraza: str, szukana: str) -> Iterator[list[_Slowo]]:
    """Słowa różne od szukanych o jedną literę, a przy długich o dwie."""
    luz = 0 if len(szukana) < 5 else 1 if len(szukana) < 10 else 2
    if not luz:
        return
    ile = len(fraza.split())
    czyste = [re.sub(r"^\W+|\W+$", "", _ODSTEPY.sub("", gladki(s.tekst))) for s in wiersz]
    for i in range(len(wiersz)):
        for n in range(max(1, ile - 1), ile + 2):
            t = "".join(czyste[i : i + n])
            if i + n > len(wiersz) or not czyste[i] or not czyste[i + n - 1]:
                continue
            if fraza.endswith("*"):
                t = t[: len(szukana)]
            if 0 < _roznica(t, szukana, luz) <= luz:
                yield wiersz[i : i + n]
                break


def _w_odczycie(
    linie: list[list[_Slowo]], frazy: dict[str, str], rodzaje: list[str]
) -> tuple[list[Miejsce], list[Miejsce]]:
    miejsca, podobne = [], []
    for ciag in _ciagi(linie):
        tekst, czyje = _sklej(ciag)
        trafienia = list(_frazy(tekst, frazy))
        liczbowo = re.sub(r"\S+", lambda m: _z_cyframi(m[0]), tekst)
        trafienia += [(r, a, b) for r in rodzaje for a, b in _RODZAJE[r](liczbowo)]
        for co, a, b in trafienia:
            slowa = list({id(s): s for s in czyje[a:b] if s is not None}.values())
            _dodaj(miejsca, Miejsce(co, slowa))
        wiersz = [s for linia in ciag for s in linia]
        for fraza, szukana in frazy.items():
            for slowa in _zblizone(wiersz, fraza, szukana):
                _dodaj(podobne, Miejsce(fraza, slowa))
    return miejsca, podobne


def _w_srodku(p: Punkt, r: Rogi) -> bool:
    """Czy punkt leży w czworokącie, także obróconym."""
    znaki = []
    for (x0, y0), (x1, y1) in zip(r, (*r[1:], r[0]), strict=True):
        znaki.append((x1 - x0) * (p[1] - y0) - (y1 - y0) * (p[0] - x0))
    return all(z >= 0 for z in znaki) or all(z <= 0 for z in znaki)


def _to_samo_miejsce(a: Iterable[_Slowo], b: Iterable[_Slowo]) -> bool:
    b = list(b)
    return any(_w_srodku(x.srodek, y.rogi) or _w_srodku(y.srodek, x.rogi) for x in a for y in b)


def _dodaj(miejsca: list[Miejsce], m: Miejsce) -> None:
    """To samo miejsce z drugiego odczytu dokłada swoje ramki, ale liczy się raz."""
    for x in miejsca:
        if x.co == m.co and _to_samo_miejsce(x.slowa, m.slowa):
            x.slowa += [s for s in m.slowa if all(s is not o for o in x.slowa)]
            return
    miejsca.append(Miejsce(m.co, list(m.slowa)))


def znajdz(o: Odczyty, frazy: dict[str, str], rodzaje: list[str]) -> NaStronie:
    """`frazy`: {jak podał człowiek: bez odstępów i łączników}, tak jak w zamazywanie.zamaz."""
    frazy = {f: gladki(s) for f, s in frazy.items()}
    wynik = NaStronie(o.nr)
    linie = [_linie(x, o.szer, o.wys) for x in o.odczyty]
    wynik.pusta = not any(len(s.tekst) > 1 for x in linie for y in x for s in y)
    podobne: list[tuple[int, Miejsce]] = []
    for i, x in enumerate(linie):
        pewne, bliskie = _w_odczycie(x, frazy, rodzaje)
        for m in pewne:
            _dodaj(wynik.miejsca, m)
        podobne += [(i, m) for m in bliskie]
    for i, m in podobne:
        if any(_to_samo_miejsce(x.slowa, m.slowa) for x in wynik.miejsca if x.co == m.co):
            continue
        tekst = " ".join(s.tekst for s in m.slowa)
        inne = [
            " ".join(s.tekst for linia in x for s in linia if _to_samo_miejsce([s], m.slowa))
            for j, x in enumerate(linie)
            if j != i
        ]
        if all(gladki(t) == gladki(tekst) for t in inne):  # inna liczba to po prostu inna liczba
            if (m.co, tekst) not in wynik.podobne and _ile_cyfr(m.co) * 2 < len(m.co):
                wynik.podobne.append((m.co, tekst))
        else:
            _dodaj(wynik.miejsca, m)
    return wynik


# --- strony i rysowanie -------------------------------------------------------------------------------------------------


def strony_z_obrazem(plik: Path) -> list[int]:
    """Strony PDF-a (od 1), na których coś jest obrazem: cały skan albo zdjęcie wstawione obok tekstu. Też strony bez
    tekstu i bez zdjęć: litery bywają tam narysowane."""
    import pypdfium2.raw as raw

    wynik = []
    with podglad_plikow._PDFIUM:
        dok = podglad_plikow._otworz_pdf(plik)
        try:
            for nr in range(len(dok)):
                strona = dok[nr]
                if strona.get_textpage().count_chars() < 5:
                    wynik.append(nr + 1)
                    continue
                szer, wys = strona.get_size()
                for o in strona.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=5):
                    x0, y0, x1, y1 = o.get_bounds()
                    if (x1 - x0) * (y1 - y0) > MALY_OBRAZEK * szer * wys:
                        wynik.append(nr + 1)
                        break
        finally:
            dok.close()
    return wynik


def zakryj(rys: Any, rogi: Iterable[Rogi], szer: int, wys: int) -> None:
    """Czarny czworokąt z zapasem: rogi z odczytu bywają o włos za ciasne, a wystający ogonek „y” zdradza literę."""
    for lg, pg, pd, ld in ([(x * szer, y * wys) for x, y in r] for r in rogi):
        wzdluz, wgore = _wektor(ld, pd), _wektor(ld, lg)
        h = math.dist(ld, lg)
        a, b = 0.1 * h + 1, 0.2 * h + 2

        def punkt(p: Punkt, w: int, g: int, wz: Punkt = wzdluz, gr: Punkt = wgore, a: float = a, b: float = b) -> Punkt:
            return p[0] + w * a * wz[0] + g * b * gr[0], p[1] + w * a * wz[1] + g * b * gr[1]

        rys.polygon([punkt(lg, -1, 1), punkt(pg, 1, 1), punkt(pd, 1, -1), punkt(ld, -1, -1)], fill=(0, 0, 0))


def _wektor(a: Punkt, b: Punkt) -> Punkt:
    d = math.dist(a, b) or 1.0
    return (b[0] - a[0]) / d, (b[1] - a[1]) / d


def dokoncz(img: Any, frazy: dict[str, str], rodzaje: list[str], koniec: float) -> list[str] | None:
    """Czyta gotową, już zamazaną stronę i zakrywa to, co jeszcze widać. Zwraca to, czego nie udało się zakryć, a None,
    gdy skończył się czas."""
    from PIL import ImageDraw

    zostalo: list[str] = []
    for _ in range(3):
        if (o := tekst_skanu.gdzie_slowa_na(img, koniec)) is None:
            return None
        s = znajdz(o, frazy, rodzaje)
        if not s.miejsca:
            return []
        zostalo = sorted({m.co for m in s.miejsca})
        zakryj(ImageDraw.Draw(img), s.ramki, img.width, img.height)
    return zostalo


@dataclass
class Skany:
    """Co widać na obrazach w pliku: {strona od 1: co na niej jest}."""

    strony: dict[int, NaStronie] = field(default_factory=dict)
    nieczytane: list[int] = field(default_factory=list)  # jest tam obraz, a tekstu z niego nie znam
    uwagi: list[str] = field(default_factory=list)
    koniec: float = 0.0

    def zapisz(self, licznik: Counter[str], gdzie: dict[str, set[int]], nr: int, w_tekscie: Counter[str]) -> list[Rogi]:
        """Dolicza miejsca ze strony; te, które ma też warstwa tekstu (skan z tekstem pod spodem), tylko raz."""
        if (s := self.strony.get(nr)) is None:
            return []
        for co, ile in Counter(m.co for m in s.miejsca).items():
            licznik[co] += max(0, ile - w_tekscie[co])
            gdzie.setdefault(co, set()).add(nr)
        return s.ramki

    @property
    def puste(self) -> list[int]:
        return [nr for nr, s in self.strony.items() if s.pusta]

    def czego_nie_widze(self, bez_tekstu: list[int], reczne: Iterable[int]) -> list[str]:
        """Co człowiek albo Kamil ma jeszcze obejrzeć sam; stron z podanymi obszarami już nie wymieniam."""
        z = zakresy
        reczne = set(reczne)
        skan = [n for n in self.nieczytane if n in bez_tekstu and n not in reczne]
        obrazki = [n for n in self.nieczytane if n not in bez_tekstu and n not in reczne]
        puste = [n for n in self.puste if n not in reczne]
        czytane = [n for n in self.strony if n in bez_tekstu and n not in puste and n not in reczne]
        zdania = []
        if skan:
            zdania.append(
                f"Strony {z(skan)} to obraz (skan): tekstu tam nie widzę. Obejrzyj je (plik_podglad) i to, co trzeba "
                "ukryć, podaj w obszary."
            )
        if obrazki:
            zdania.append(
                f"Na stronach {z(obrazki)} są też obrazki, a tekstu na nich nie widzę. Obejrzyj je (plik_podglad); to, co "
                "trzeba ukryć, podaj w obszary."
            )
        if puste:
            zdania.append(
                f"Na stronach {z(puste)} nic nie dało się odczytać (puste, nieostre albo pismo ręczne). Obejrzyj je."
            )
        if czytane:
            zdania.append(
                f"Strony {z(czytane)} czytałem z obrazu: pisma ręcznego, podpisów, pieczątek i bladych miejsc mogłem nie "
                "rozpoznać. Obejrzyj je i to, co zostało, podaj w obszary."
            )
        return zdania

    @property
    def podobne(self) -> list[str]:
        """Zdanie o słowach, których nie zakryłem, bo są inne niż szukane."""
        slowa: dict[str, list[int]] = {}
        for nr, s in self.strony.items():
            for _, jest in s.podobne:
                if nr not in (n := slowa.setdefault(jest.strip(" .,:;()"), [])):
                    n.append(nr)
        if not slowa:
            return []
        lista = ", ".join(f"„{t[:60]}” (str. {zakresy(nr)})" for t, nr in list(slowa.items())[:15])
        return [f"Podobne słowa, których nie zakryłem: {lista}. Jeśli to też te dane, dodaj je do teksty."]


def przeczytaj(plik: Path, frazy: dict[str, str], rodzaje: list[str], *, zdjecie: bool = False) -> Skany:
    """Szuka danych na obrazach w pliku. Gdy ten komputer nie czyta skanów albo odczyt zawiódł, mówi, co obejrzeć."""
    wynik = Skany(koniec=time.monotonic() + CZAS_S)
    if not (frazy or rodzaje):
        return wynik
    numery = [1] if zdjecie else strony_z_obrazem(plik)
    if not numery:
        return wynik
    if tekst_skanu.mozna():
        try:
            for o in tekst_skanu.gdzie_slowa(plik, None if zdjecie else numery, wynik.koniec):
                wynik.strony[o.nr] = znajdz(o, frazy, rodzaje)
        except BladOdczytu as e:
            wynik.strony, wynik.nieczytane = {}, numery
            wynik.uwagi.append(f"Tekstu z obrazu nie odczytałem ({e}).")
        else:
            if len(wynik.strony) < len(numery):
                raise za_malo_czasu(f"przeczytałem {len(wynik.strony)} z {len(numery)} stron z obrazami")
    else:
        wynik.nieczytane = numery
    return wynik


def za_malo_czasu(zrobione: str) -> BladPamieci:
    return BladPamieci(
        f"to długi skan: {zrobione} i jeszcze nic nie oddałem. Wywołaj pdf_zamaz jeszcze raz tak samo, pójdę dalej od "
        "tego miejsca"
    )


def zakresy(numery: list[int]) -> str:
    grupy: list[list[int]] = []
    for n in numery:
        if grupy and n == grupy[-1][1] + 1:
            grupy[-1][1] = n
        else:
            grupy.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in grupy)
