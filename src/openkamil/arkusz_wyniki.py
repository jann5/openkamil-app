"""Wyniki formuł w gotowym pliku Excela.

Program (openpyxl) zapisuje samą formułę, bez wyniku. Excel policzy ją po otwarciu, ale podgląd na Macu, w Slacku i w
telefonie nie liczy nic: człowiek widzi tam 0,00 zł zamiast sumy. `przelicz` liczy formuły tak jak Excel i dopisuje
wyniki do pliku. Kolumny, w których kwota albo data się nie mieści (Excel pokazuje „####”) albo tekst jest ucięty,
dostają potrzebną szerokość, a formaty dat zapis, który każdy podgląd czyta tak samo. Formuły, reszta wyglądu, wykresy
i makra zostają bez zmian.

Czego nie umiemy policzyć na pewno, tego nie zgadujemy: formuła zostaje bez wyniku, a model dostaje jej adres i drogę
dalej. To samo z formułami, które w Excelu pokażą błąd.
"""

from __future__ import annotations

import filecmp
import logging
import math
import os
import re
import shutil
import statistics
import tempfile
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as godzina
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation
from html import escape, unescape
from pathlib import Path
from typing import Any

from openkamil import arkusz_wyglad

log = logging.getLogger(__name__)

ROZSZERZENIA = (".xlsx", ".xlsm")
MAX_PLIK = 8 * 1024 * 1024
MAX_ROZPAKOWANE = 20 * 1024 * 1024  # więcej openpyxl czyta już kilkanaście sekund
MAX_BEZ_FORMUL = 5 * 1024 * 1024
MAX_FORMUL = 50_000
MAX_ZAKRES = 300_000
MAX_PAMIEC = 500_000  # komórek we wszystkich zapamiętanych zakresach razem
CZAS_S = 8.0
MAX_ADRESOW = 6
MAX_SZEROKOSC = 50  # dłuższy tekst i tak lepiej zawinąć niż rozciągać arkusz
_GLEBOKO = 40

# Funkcje nowsze niż format pliku: bez tego przedrostka Excel pokazuje #NAME?.
_NOWSZE = {
    "CONCAT", "DAYS", "IFNA", "IFS", "ISOWEEKNUM", "MAXIFS", "MINIFS", "SWITCH", "TEXTJOIN", "XLOOKUP",
}  # fmt: skip
_POLSKIE = {
    "SUMA": "SUM", "ŚREDNIA": "AVERAGE", "JEŻELI": "IF", "LICZ.JEŻELI": "COUNTIF", "SUMA.JEŻELI": "SUMIF",
    "SUMA.WARUNKÓW": "SUMIFS", "LICZ.WARUNKI": "COUNTIFS", "WYSZUKAJ.PIONOWO": "VLOOKUP", "ZAOKR": "ROUND",
    "ILE.LICZB": "COUNT", "ILE.NIEPUSTYCH": "COUNTA", "JEŻELI.BŁĄD": "IFERROR", "DZIŚ": "TODAY", "ORAZ": "AND",
    "LUB": "OR", "PODAJ.POZYCJĘ": "MATCH", "INDEKS": "INDEX", "SUMA.ILOCZYNÓW": "SUMPRODUCT",
}  # fmt: skip


class Nieznane(Exception):
    """Tej formuły nie policzymy na pewno; tekst mówi dlaczego."""


class ZlaFormula(Nieznane):
    """Tej formuły Excel też nie policzy."""


class BladExcela(Exception):
    def __init__(self, kod: str):
        super().__init__(kod)
        self.kod = kod


class _NieZnaleziono(BladExcela):
    """Szukanej wartości nie ma na liście (inne błędy, np. w samej szukanej wartości, to nie to samo)."""

    def __init__(self) -> None:
        super().__init__("#N/A")


class _ZaGleboko(Exception):
    def __init__(self, klucz: tuple[str, int, int]):
        self.klucz = klucz


class _KoniecCzasu(Exception):
    pass


@dataclass(frozen=True)
class Blad:
    kod: str


@dataclass(frozen=True)
class Zakres:
    arkusz: str
    w1: int
    k1: int
    w2: int
    k2: int
    obciety: bool = False


class Tablica(list):
    """Wynik działania na całych zakresach (tylko w SUMPRODUCT): lista wierszy."""


# --- czytanie formuły ------------------------------------------------------------------------------------------------

_ZNAKI = re.compile(
    r"""(?P<odstep>\s+)
    |(?P<tekst>"(?:[^"]|"")*")
    |(?P<blad>\#(?:N/A|DIV/0!|VALUE!|REF!|NAME\?|NUM!|NULL!))
    |(?P<adres>(?:(?:'(?:[^']|'')+'|[^\W\d][\w.]*)!)?
        (?:\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?|\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}|\$?\d+:\$?\d+)
        (?![\w(.!]))
    |(?P<liczba>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
    |(?P<nazwa>[^\W\d][\w.]*)
    |(?P<znak><=|>=|<>|[-+*/^&=<>%(),;{}])""",
    re.VERBOSE,
)
_ADRES = re.compile(r"\$?([A-Za-z]{0,3})\$?(\d*)")


def _kolumna(litery: str) -> int:
    n = 0
    for z in litery.upper():
        n = n * 26 + ord(z) - 64
    return n


class _Czytnik:
    """Formuła -> drzewo z krotek. Kolejność działań jak w Excelu: minus przed liczbą wiąże mocniej niż ^."""

    def __init__(self, formula: str):
        self.t: list[tuple[str, str]] = []
        i, klamry = 0, 0
        while i < len(formula):
            m = _ZNAKI.match(formula, i)
            if m is None:
                raise Nieznane(f"zapis „{formula[i : i + 12]}”")
            i = m.end()
            rodzaj, tekst = m.lastgroup or "", m.group()
            if rodzaj == "odstep":
                continue
            klamry += {"{": 1, "}": -1}.get(tekst, 0)
            if tekst == ";" and not klamry:
                raise ZlaFormula("argumenty w pliku oddziela przecinek, nie średnik")
            self.t.append((rodzaj, tekst))
        self.i = 0

    def _znak(self, *znaki: str) -> str | None:
        if self.i < len(self.t) and self.t[self.i][0] == "znak" and self.t[self.i][1] in znaki:
            self.i += 1
            return self.t[self.i - 1][1]
        return None

    def calosc(self) -> tuple:
        w = self._poziom(0)
        if self.i != len(self.t):
            raise Nieznane("zapis formuły")
        return w

    _POZIOMY = (("=", "<>", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def _poziom(self, n: int) -> tuple:
        if n == len(self._POZIOMY):
            return self._jeden()
        lewa = self._poziom(n + 1)
        while z := self._znak(*self._POZIOMY[n]):
            lewa = ("dz", z, lewa, self._poziom(n + 1))
        return lewa

    def _jeden(self) -> tuple:
        if z := self._znak("-", "+"):
            return ("minus" if z == "-" else "plus", self._jeden())
        w = self._atom()
        while self._znak("%"):
            w = ("dz", "/", w, ("st", 100))
        return w

    def _atom(self) -> tuple:
        if self._znak("("):
            w = self._poziom(0)
            if not self._znak(")"):
                raise Nieznane("zapis formuły")
            return w
        if self.i >= len(self.t):
            raise Nieznane("zapis formuły")
        rodzaj, tekst = self.t[self.i]
        self.i += 1
        if rodzaj == "tekst":
            return ("st", tekst[1:-1].replace('""', '"'))
        if rodzaj == "liczba":
            return ("st", float(tekst) if re.search(r"[.eE]", tekst) else int(tekst))
        if rodzaj == "blad":
            return ("st", Blad(tekst))
        if rodzaj == "adres":
            return ("adres", tekst)
        if rodzaj == "nazwa":
            if self._znak("("):
                return ("fn", tekst.upper().replace("_XLFN.", "").replace("_XLWS.", ""), self._argumenty())
            if tekst.upper() in ("TRUE", "FALSE"):
                return ("st", tekst.upper() == "TRUE")
            return ("nazwa", tekst)
        raise Nieznane("tablica w formule" if tekst in "{}" else "zapis formuły")

    def _argumenty(self) -> list[tuple]:
        if self._znak(")"):
            return []
        a: list[tuple] = []
        while True:
            pusty = self.i < len(self.t) and self.t[self.i] in (("znak", ","), ("znak", ")"))
            a.append(("st", None) if pusty else self._poziom(0))
            if self._znak(")"):
                return a
            if not self._znak(","):
                raise Nieznane("zapis formuły")


# --- wartości --------------------------------------------------------------------------------------------------------


def _czy_liczba(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _z_tekstu(t: str) -> float | int:
    """Tekst użyty jako liczba. Zapis zależny od ustawień Excela (1,5 albo 01.02.2026) to nie nasza zgadywanka."""
    s = t.strip()
    if re.fullmatch(r"[+-]?\d{1,15}", s):
        return int(s)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        try:
            return _seryjna(date.fromisoformat(s))
        except ValueError:
            raise BladExcela("#VALUE!") from None
    if s and re.search(r"\d", s) and re.fullmatch(r"[\d\s.,:/%+eE-]+(?:zł)?", s):
        raise Nieznane(f"tekst „{s[:20]}” użyty jako liczba; zapisz go w komórce jako liczbę albo datę")
    raise BladExcela("#VALUE!")


def _liczba(v: Any) -> float | int:
    if v is None:
        return 0
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, Blad):
        raise BladExcela(v.kod)
    return _z_tekstu(v) if isinstance(v, str) else v


def _liczba_na_tekst(v: float | int) -> str:
    return f"{v:.15g}".replace(".", ",")


def _tekst(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, Blad):
        raise BladExcela(v.kod)
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return v if isinstance(v, str) else _liczba_na_tekst(v)


def _prawda(v: Any) -> bool:
    if isinstance(v, str):
        if v.upper() in ("TRUE", "FALSE"):
            return v.upper() == "TRUE"
        raise BladExcela("#VALUE!")
    return bool(_liczba(v))


def _zwykla(x: float | int) -> float | int:
    return float(f"{x:.15g}") if isinstance(x, float) else x


def _porownaj(a: Any, b: Any) -> int:
    """-1, 0, 1 w porządku Excela: liczby, teksty (bez wielkości liter), prawda i fałsz."""
    for v in (a, b):
        if isinstance(v, Blad):
            raise BladExcela(v.kod)
    if a is None:
        a = "" if isinstance(b, str) else False if isinstance(b, bool) else 0
    if b is None:
        b = "" if isinstance(a, str) else False if isinstance(a, bool) else 0

    def klucz(v: Any) -> tuple:
        if isinstance(v, bool):
            return (2, v)
        return (1, v.casefold()) if isinstance(v, str) else (0, _zwykla(v))

    x, y = klucz(a), klucz(b)
    return (x > y) - (x < y)


def _dzialanie(z: str, a: Any, b: Any) -> Any:
    if z == "&":
        return _tekst(a) + _tekst(b)
    if z in ("=", "<>", "<", ">", "<=", ">="):
        p = _porownaj(a, b)
        return {"=": p == 0, "<>": p != 0, "<": p < 0, ">": p > 0, "<=": p <= 0, ">=": p >= 0}[z]
    x, y = _liczba(a), _liczba(b)
    if z in "+-":
        w = x + y if z == "+" else x - y
        return 0 if w and abs(w) < 1e-15 * max(abs(x), abs(y)) else w  # 0,3-0,1-0,2 to w Excelu równe 0
    if z == "*":
        return x * y
    if z == "/":
        if y == 0:
            raise BladExcela("#DIV/0!")
        return x / y
    return _potega(x, y)


def _potega(x: float | int, y: float | int) -> float | int:
    if x == 0 and y <= 0:
        raise BladExcela("#NUM!" if y == 0 else "#DIV/0!")
    try:
        w = float(x) ** y
    except (OverflowError, ValueError):
        raise BladExcela("#NUM!") from None
    if isinstance(w, complex):
        raise BladExcela("#NUM!")
    return w


def _zaokraglij(x: float | int, miejsca: int, jak: str = ROUND_HALF_UP) -> float | int:
    try:
        w = Decimal(repr(_zwykla(x))).quantize(Decimal(1).scaleb(-miejsca), rounding=jak)
    except InvalidOperation:
        return x
    return int(w) if miejsca <= 0 else float(w)


_ZERO = date(1899, 12, 30)


def _seryjna(d: date) -> int:
    return (d - _ZERO).days


def _data(v: Any) -> date:
    n = _liczba(v)
    if not 0 < n < 2_958_466:
        raise BladExcela("#NUM!")
    return _ZERO + timedelta(days=int(n))


def _z_daty(v: Any) -> tuple[int, int, int]:
    """Rok, miesiąc, dzień. Pusta komórka to w Excelu dzień 0 stycznia 1900."""
    if 0 <= _liczba(v) < 1:
        return 1900, 1, 0
    d = _data(v)
    return d.year, d.month, d.day


def _miesiac(d: date, o: int) -> tuple[int, int]:
    m = d.year * 12 + d.month - 1 + o
    return m // 12, m % 12 + 1


def _ostatni(rok: int, mies: int) -> int:
    return (date(rok + mies // 12, mies % 12 + 1, 1) - timedelta(days=1)).day


# --- warunki (COUNTIF, SUMIFS, ...) ----------------------------------------------------------------------------------


def _wzor(t: str) -> re.Pattern[str]:
    czesci, i = [], 0
    while i < len(t):
        if t[i] == "~" and i + 1 < len(t) and t[i + 1] in "*?~":
            czesci.append(re.escape(t[i + 1]))
            i += 1
        else:
            czesci.append({"*": ".*", "?": "."}.get(t[i]) or re.escape(t[i]))
        i += 1
    return re.compile("".join(czesci), re.IGNORECASE | re.DOTALL)


def _jako_liczba(t: str) -> float | int | None:
    try:
        return _z_tekstu(t)
    except BladExcela:
        return None


def _warunek(w: Any) -> Callable[[Any], bool]:
    if isinstance(w, Blad):
        return lambda v: v == w
    if w is None:
        w = 0
    if isinstance(w, bool):
        return lambda v: v is w
    if not isinstance(w, str):
        return _rowne_liczbie(w)
    m = re.match(r"<=|>=|<>|=|<|>", w)
    znak, reszta = (m.group(), w[m.end() :]) if m else ("", w)
    if reszta.upper() in ("TRUE", "FALSE"):
        raise Nieznane("prawda albo fałsz wpisane w tekst warunku; daj TRUE bez cudzysłowu")
    if reszta == "":
        if znak == "":
            return lambda v: v is None or v == ""
        if znak == "=":
            return lambda v: v is None
        if znak == "<>":
            return lambda v: v is not None
        return lambda v: False
    if re.fullmatch(r"\d+\.\d+", reszta):  # ">0.5": w pliku kropka, a Excel czyta wg ustawień komputera
        raise Nieznane("ułamek wpisany w tekst warunku; daj go w osobnej komórce")
    n = _jako_liczba(reszta)
    if znak in ("", "=", "<>"):
        wzor = _wzor(reszta)
        rowna = _rowne_liczbie(n) if n is not None else (lambda v: False)

        def pasuje(v: Any) -> bool:
            return rowna(v) or (isinstance(v, str) and wzor.fullmatch(v) is not None)

        return (lambda v: not pasuje(v)) if znak == "<>" else pasuje
    cel: Any = n if n is not None else reszta
    zgodne = {"<": (-1,), ">": (1,), "<=": (-1, 0), ">=": (0, 1)}[znak]

    def w_porzadku(v: Any) -> bool:
        if v is None or isinstance(v, bool | Blad) or isinstance(v, str) != isinstance(cel, str):
            return False
        return _porownaj(v, cel) in zgodne

    return w_porzadku


def _rowne_liczbie(n: float | int) -> Callable[[Any], bool]:
    cel = _zwykla(n)

    def rowne(v: Any) -> bool:
        if _czy_liczba(v):
            return _zwykla(v) == cel
        return isinstance(v, str) and re.fullmatch(r"[+-]?\d{1,15}", v.strip()) is not None and int(v) == cel

    return rowne


def _komorki(ws: Any) -> list[Any]:
    """Tylko komórki, które są w pliku, wierszami. `iter_rows` tworzy cały prostokąt: jedna zabłąkana komórka na końcu
    arkusza to miliony pustych i gigabajty pamięci."""
    return [ws._cells[k] for k in sorted(ws._cells)]


# --- liczenie --------------------------------------------------------------------------------------------------------


class Liczydlo:
    def __init__(self, wb: Any, zapisane: dict[tuple[str, int, int], Any], koniec: float):
        from openpyxl.utils.datetime import to_excel

        self.koniec = koniec
        self.wartosci: dict[tuple[str, int, int], Any] = {}
        self.formuly: dict[tuple[str, int, int], Any] = {}
        self.zapisane = zapisane
        self.nieznane: dict[tuple[str, int, int], Nieznane] = {}
        self.w_toku: list[tuple[str, int, int]] = []
        self.arkusze = {ws.title.casefold(): ws.title for ws in wb.worksheets}
        self.ukryte = {ws.title for ws in wb.worksheets if any(r.hidden for r in ws.row_dimensions.values())}
        self.nazwy = {n.casefold(): d.attr_text for n, d in wb.defined_names.items()}
        self.wierszy = self.kolumn = 1
        self._zakresy: dict[Zakres, list[list[Any]]] = {}
        self._w_pamieci = 0
        self.z_pliku: list[tuple[str, int, int]] = []  # nie umiemy policzyć, więc został wynik zapisany w pliku
        self.po_polsku: dict[tuple[str, int, int], None] = {}  # TEXT, który polski Excel pokaże inaczej
        for ws in wb.worksheets:
            for k in _komorki(ws):
                v = k.value
                if v is None:
                    continue
                klucz = (ws.title, k.row, k.column)
                self.wierszy, self.kolumn = max(self.wierszy, k.row), max(self.kolumn, k.column)
                if k.data_type == "f":
                    self.formuly[klucz] = v
                elif k.data_type == "e":
                    self.wartosci[klucz] = Blad(str(v))
                elif isinstance(v, datetime | date | godzina | timedelta):
                    self.wartosci[klucz] = to_excel(v, wb.epoch)
                else:
                    self.wartosci[klucz] = v

    # komórki

    def policz(self, klucz: tuple[str, int, int]) -> Any:
        """Wynik formuły. Długi łańcuch zależności (saldo liczone od dołu) idzie ze stosu, nie z rekurencji."""
        stos = [klucz]
        while stos:
            try:
                self.komorka(stos[-1])
                stos.pop()
            except _ZaGleboko as g:
                self.w_toku.clear()
                if g.klucz in stos:
                    self.nieznane[g.klucz] = ZlaFormula("formuła liczy sama z siebie (pętla)")
                    stos.pop()
                else:
                    stos.append(g.klucz)
            except Nieznane:
                stos.pop()
        return self.komorka(klucz)

    def komorka(self, klucz: tuple[str, int, int]) -> Any:
        if klucz in self.wartosci:
            return self.wartosci[klucz]
        if klucz not in self.formuly:
            return None
        if klucz in self.nieznane:
            raise self.nieznane[klucz]
        if klucz in self.w_toku:
            raise ZlaFormula("formuła liczy sama z siebie (pętla)")
        if len(self.w_toku) >= _GLEBOKO:
            raise _ZaGleboko(klucz)
        if time.monotonic() > self.koniec:
            raise _KoniecCzasu
        self.w_toku.append(klucz)
        try:
            w = self._formula(klucz)
        except BladExcela as b:
            w = Blad(b.kod)
        except Nieznane as n:
            zapisana = self.zapisane.get(klucz)
            if zapisana is None or zapisana == "" or isinstance(n, ZlaFormula):
                self.nieznane[klucz] = n
                raise
            w = zapisana  # policzył to już program, który zapisał plik
            self.z_pliku.append(klucz)
        finally:
            if self.w_toku and self.w_toku[-1] == klucz:
                self.w_toku.pop()
        self.wartosci[klucz] = w
        return w

    def _formula(self, klucz: tuple[str, int, int]) -> Any:
        f = self.formuly[klucz]
        if not isinstance(f, str):
            raise Nieznane("formuła tablicowa")
        w = self.skalar(self.licz(_Czytnik(f.removeprefix("=")).calosc(), klucz))
        if isinstance(w, float) and not math.isfinite(w):
            raise BladExcela("#NUM!")
        return 0 if w is None else w

    def komorki(self, z: Zakres) -> list[list[Any]]:
        if (gotowe := self._zakresy.get(z)) is not None:
            return gotowe
        if (z.w2 - z.w1 + 1) * (z.k2 - z.k1 + 1) > MAX_ZAKRES:
            raise Nieznane("bardzo duży zakres")
        if time.monotonic() > self.koniec:
            raise _KoniecCzasu
        w = []
        for r in range(z.w1, z.w2 + 1):
            if not r % 1000 and time.monotonic() > self.koniec:
                raise _KoniecCzasu
            w.append([self.komorka((z.arkusz, r, k)) for k in range(z.k1, z.k2 + 1)])
        ile = len(w) * len(w[0])
        if self._w_pamieci + ile > MAX_PAMIEC:  # suma narastająca: każdy wiersz ma własny, coraz dłuższy zakres
            self._zakresy.clear()
            self._w_pamieci = 0
        self._zakresy[z] = w
        self._w_pamieci += ile
        return w

    def _adres(self, tekst: str, tu: tuple[str, int, int]) -> Zakres:
        arkusz, kawalek = tu[0], tekst
        if "!" in tekst:
            nazwa, _, kawalek = tekst.rpartition("!")
            nazwa = nazwa[1:-1].replace("''", "'") if nazwa.startswith("'") else nazwa
            if nazwa.casefold() not in self.arkusze:
                raise ZlaFormula(f"nie ma arkusza „{nazwa}”")
            arkusz = self.arkusze[nazwa.casefold()]
        a, _, b = kawalek.partition(":")
        (ka, wa), (kb, wb) = (_ADRES.fullmatch(x).groups() for x in (a, b or a))  # type: ignore[union-attr]
        k1, k2 = (_kolumna(ka), _kolumna(kb)) if ka else (1, self.kolumn)
        w1, w2 = (int(wa), int(wb)) if wa else (1, self.wierszy)
        if not w1 or not w2 or max(k1, k2) > 16_384 or max(w1, w2) > 1_048_576:
            raise BladExcela("#REF!")
        return Zakres(arkusz, min(w1, w2), min(k1, k2), max(w1, w2), max(k1, k2), not (ka and wa))

    # drzewo

    def licz(self, d: tuple, tu: tuple[str, int, int], tablice: bool = False) -> Any:
        rodzaj = d[0]
        if rodzaj == "st":
            return d[1]
        if rodzaj == "adres":
            return self._adres(d[1], tu)
        if rodzaj == "nazwa":
            if (cel := self.nazwy.get(d[1].casefold())) is None:
                raise ZlaFormula(f"nie ma nazwy „{d[1]}”; tekst w formule bierz w cudzysłów")
            return self.licz(_Czytnik(cel).calosc(), tu)
        if rodzaj == "fn":
            return self._funkcja(d[1], d[2], tu)
        argumenty = [self.licz(x, tu, tablice) for x in d[2:]] if rodzaj == "dz" else [self.licz(d[1], tu, tablice)]

        def jedno(*v: Any) -> Any:
            if rodzaj == "dz":
                return _dzialanie(d[1], *v)
            return -_liczba(v[0]) if rodzaj == "minus" else v[0]

        if tablice and any(self._wiele(a) for a in argumenty):
            return self._po_kolei(jedno, argumenty)
        return jedno(*(self.skalar(a) for a in argumenty))

    @staticmethod
    def _wiele(v: Any) -> bool:
        return isinstance(v, Tablica) or (isinstance(v, Zakres) and (v.w1, v.k1) != (v.w2, v.k2))

    def _po_kolei(self, jedno: Callable[..., Any], argumenty: list[Any]) -> Tablica:
        macierze = [
            (v if isinstance(v, Tablica) else self.komorki(v)) if self._wiele(v) else [[self.skalar(v)]]
            for v in argumenty
        ]
        w, k = max(len(m) for m in macierze), max(len(m[0]) for m in macierze)
        if any(len(m) not in (1, w) or len(m[0]) not in (1, k) for m in macierze):
            raise BladExcela("#N/A")
        return Tablica(
            [jedno(*(m[r if len(m) > 1 else 0][c if len(m[0]) > 1 else 0] for m in macierze)) for c in range(k)]
            for r in range(w)
        )

    def skalar(self, v: Any) -> Any:
        if isinstance(v, Zakres):
            if self._wiele(v):
                raise Nieznane("cały zakres tam, gdzie Excel chce jednej komórki")
            v = self.komorka((v.arkusz, v.w1, v.k1))
        if isinstance(v, Tablica):
            raise Nieznane("działanie na całych zakresach; policz to przez SUMPRODUCT")
        if isinstance(v, Blad):
            raise BladExcela(v.kod)
        return v

    # funkcje

    def _funkcja(self, nazwa: str, a: list[tuple], tu: tuple[str, int, int]) -> Any:
        def s(i: int, domyslnie: Any = None) -> Any:
            return self.skalar(self.licz(a[i], tu)) if i < len(a) else domyslnie

        if nazwa in _POLSKIE:
            raise ZlaFormula(f"nazwa funkcji w pliku musi być po angielsku ({_POLSKIE[nazwa]}, nie {nazwa})")
        # Te funkcje liczą tylko tę gałąź, której trzeba.
        if nazwa == "IF":
            if not 2 <= len(a) <= 3:
                raise Nieznane("zapis formuły")
            if _prawda(s(0)):
                return self.licz(a[1], tu)
            return self.licz(a[2], tu) if len(a) > 2 else False
        if nazwa in ("IFERROR", "IFNA"):
            try:
                return s(0)
            except BladExcela as b:
                if nazwa == "IFNA" and b.kod != "#N/A":
                    raise
                return s(1)
        if nazwa == "IFS":
            for i in range(0, len(a) - 1, 2):
                if _prawda(s(i)):
                    return s(i + 1)
            raise BladExcela("#N/A")
        if nazwa == "SWITCH":
            wartosc = s(0)
            for i in range(1, len(a) - 1, 2):
                if _porownaj(wartosc, s(i)) == 0:
                    return s(i + 1)
            if len(a) % 2 == 0:
                return s(len(a) - 1)
            raise BladExcela("#N/A")
        if nazwa == "CHOOSE":
            n = int(_liczba(s(0)))
            if not 1 <= n < len(a):
                raise BladExcela("#VALUE!")
            return self.licz(a[n], tu)
        if nazwa in ("ISERROR", "ISERR", "ISNA"):
            try:
                s(0)
            except BladExcela as b:
                return nazwa == "ISERROR" or (b.kod == "#N/A") == (nazwa == "ISNA")
            return False
        if nazwa in ("ISNUMBER", "ISTEXT", "ISBLANK") and len(a) == 1:
            try:
                v = s(0)
            except BladExcela:
                return False
            return v is None if nazwa == "ISBLANK" else _czy_liczba(v) if nazwa == "ISNUMBER" else isinstance(v, str)
        if nazwa == "XLOOKUP" and 3 <= len(a) <= 4:
            podane = [self.licz(x, tu) for x in a[:3]]
            try:
                return self._f_xlookup(podane)
            except _NieZnaleziono:
                if len(a) == 3 or a[3] == ("st", None):
                    raise
                return self.licz(a[3], tu)
        if nazwa == "TEXT" and len(a) == 2 and re.search(r"y|[0#][.,]", _tekst(s(1)), re.IGNORECASE):
            if self.w_toku and not isinstance(s(0), str):
                self.po_polsku[self.w_toku[-1]] = None
        if nazwa == "ROW" and not a:
            return tu[1]
        if (f := getattr(self, "_f_" + nazwa.replace(".", "_").lower(), None)) is not None:
            return f([self.licz(x, tu, nazwa == "SUMPRODUCT") for x in a])
        if (prosta := _PROSTE.get(nazwa)) is not None:
            ile_min, ile_max, funkcja = prosta
            if not ile_min <= len(a) <= ile_max:
                raise Nieznane("zapis formuły")
            return funkcja(*(s(i) for i in range(len(a))))
        raise Nieznane(f"funkcja {nazwa}")

    def _liczby(self, argumenty: list[Any], bledy: bool = True) -> list[float | int]:
        """Liczby tak, jak bierze je SUM: z komórek tylko prawdziwe liczby, wpisane wprost także tekst i prawdę."""
        w: list[float | int] = []
        for v in argumenty:
            if isinstance(v, Zakres | Tablica):
                for wiersz in v if isinstance(v, Tablica) else self.komorki(v):
                    for x in wiersz:
                        if isinstance(x, Blad) and bledy:
                            raise BladExcela(x.kod)
                        if _czy_liczba(x):
                            w.append(x)
            else:
                w.append(_liczba(v))
        return w

    def _wszystkie(self, argumenty: list[Any]) -> list[Any]:
        w: list[Any] = []
        for v in argumenty:
            if isinstance(v, Zakres):
                w += [x for wiersz in self.komorki(v) for x in wiersz]
            else:
                w.append(v)
        return w

    def _f_sum(self, a: list[Any]) -> float | int:
        return _suma(self._liczby(a))

    def _f_average(self, a: list[Any]) -> float:
        return _srednia(self._liczby(a))

    def _f_min(self, a: list[Any]) -> float | int:
        return min(self._liczby(a), default=0)

    def _f_max(self, a: list[Any]) -> float | int:
        return max(self._liczby(a), default=0)

    def _f_median(self, a: list[Any]) -> float | int:
        if not (n := self._liczby(a)):
            raise BladExcela("#NUM!")
        return statistics.median(n)

    def _f_product(self, a: list[Any]) -> float | int:
        n = self._liczby(a)
        return math.prod(n) if n else 0

    def _odchylenie(self, a: list[Any], proba: bool) -> float:
        n = self._liczby(a)
        if len(n) < 1 + proba:
            raise BladExcela("#DIV/0!")
        return statistics.stdev(n) if proba else statistics.pstdev(n)

    def _f_stdev(self, a: list[Any]) -> float:
        return self._odchylenie(a, True)

    def _f_stdevp(self, a: list[Any]) -> float:
        return self._odchylenie(a, False)

    def _f_count(self, a: list[Any]) -> int:
        return sum(_czy_liczba(x) for x in self._wszystkie(a))

    def _f_counta(self, a: list[Any]) -> int:
        return sum(x is not None for x in self._wszystkie(a))

    def _f_countblank(self, a: list[Any]) -> int:
        if len(a) != 1 or not isinstance(a[0], Zakres) or a[0].obciety:
            raise Nieznane("puste komórki w całej kolumnie; podaj zakres od wiersza do wiersza")
        return sum(x is None or x == "" for x in self._wszystkie(a))

    def _f_and(self, a: list[Any]) -> bool:
        return all(self._logiczne(a))

    def _f_or(self, a: list[Any]) -> bool:
        return any(self._logiczne(a))

    def _logiczne(self, a: list[Any]) -> list[bool]:
        w = [
            _prawda(x)
            for v in a
            for x in (self._wszystkie([v]) if isinstance(v, Zakres) else [v])
            if not (isinstance(v, Zakres) and (x is None or isinstance(x, str)))
        ]
        if not w:
            raise BladExcela("#VALUE!")
        return w

    def _f_sumproduct(self, a: list[Any]) -> float | int:
        macierze = [v if isinstance(v, Tablica) else self.komorki(v) if isinstance(v, Zakres) else [[v]] for v in a]
        if not macierze:
            raise Nieznane("zapis formuły")
        if any((len(m), len(m[0])) != (len(macierze[0]), len(macierze[0][0])) for m in macierze):
            raise BladExcela("#VALUE!")
        skladniki = []
        for r in range(len(macierze[0])):
            for k in range(len(macierze[0][0])):
                czynniki = [m[r][k] for m in macierze]
                for x in czynniki:
                    if isinstance(x, Blad):
                        raise BladExcela(x.kod)
                skladniki.append(math.prod(x if _czy_liczba(x) else 0 for x in czynniki))
        return _suma(skladniki)

    # warunki

    def _pasujace(self, pary: list[Any], liczymy_puste: bool = False) -> list[tuple[int, int]]:
        if not pary or len(pary) % 2:
            raise Nieznane("zapis formuły")
        wynik: list[tuple[int, int]] | None = None
        rozmiar = None
        for i in range(0, len(pary), 2):
            z, w = pary[i], self._warunek_z(pary[i + 1])
            if not isinstance(z, Zakres):
                raise Nieznane("warunek na czymś innym niż zakres komórek")
            m = self.komorki(z)
            if rozmiar not in (None, (len(m), len(m[0]))):
                raise BladExcela("#VALUE!")
            rozmiar = (len(m), len(m[0]))
            if liczymy_puste and z.obciety and w(None):
                raise Nieznane("puste komórki w całej kolumnie; podaj zakres od wiersza do wiersza")
            if wynik is None:
                wynik = [(r, k) for r, wiersz in enumerate(m) for k, x in enumerate(wiersz) if w(x)]
            else:
                wynik = [(r, k) for r, k in wynik if w(m[r][k])]
        return wynik or []

    def _warunek_z(self, v: Any) -> Callable[[Any], bool]:
        if isinstance(v, Zakres) and not self._wiele(v):
            v = self.komorka((v.arkusz, v.w1, v.k1))
        elif not isinstance(v, Blad):
            v = self.skalar(v)
        return _warunek(v)

    def _wybrane(self, zakres: Any, pary: list[Any], dopasuj: bool = False) -> list[float | int]:
        if not isinstance(zakres, Zakres):
            raise Nieznane("warunek na czymś innym niż zakres komórek")
        miejsca = self._pasujace(pary)
        wzor = pary[0]
        ten_sam = (zakres.w2 - zakres.w1, zakres.k2 - zakres.k1) == (wzor.w2 - wzor.w1, wzor.k2 - wzor.k1)
        if not ten_sam and not dopasuj:
            raise BladExcela("#VALUE!")
        w = []
        for r, k in miejsca:
            x = self.komorka((zakres.arkusz, zakres.w1 + r, zakres.k1 + k))
            if isinstance(x, Blad):
                raise BladExcela(x.kod)
            if _czy_liczba(x):
                w.append(x)
        return w

    def _f_countif(self, a: list[Any]) -> int:
        return len(self._pasujace(a[:2], True))

    def _f_countifs(self, a: list[Any]) -> int:
        return len(self._pasujace(a, True))

    def _f_sumif(self, a: list[Any]) -> float | int:
        return _suma(self._wybrane(a[2] if len(a) > 2 else a[0], a[:2], True))

    def _f_averageif(self, a: list[Any]) -> float:
        return _srednia(self._wybrane(a[2] if len(a) > 2 else a[0], a[:2], True))

    def _f_sumifs(self, a: list[Any]) -> float | int:
        return _suma(self._wybrane(a[0], a[1:]))

    def _f_averageifs(self, a: list[Any]) -> float:
        return _srednia(self._wybrane(a[0], a[1:]))

    def _f_maxifs(self, a: list[Any]) -> float | int:
        return max(self._wybrane(a[0], a[1:]), default=0)

    def _f_minifs(self, a: list[Any]) -> float | int:
        return min(self._wybrane(a[0], a[1:]), default=0)

    # szukanie

    def _pozycja(self, szukane: Any, lista: list[Any], tryb: int, doslownie: bool = False) -> int:
        """Numer (od 0) na liście. tryb 0: dokładnie (* i ? to wzór, chyba że `doslownie`); 1: ostatni nie większy;
        -1: ostatni nie mniejszy."""
        szukane = self.skalar(szukane)
        if szukane is None:
            szukane = 0
        if tryb == 0:
            wzor = _wzor(szukane) if isinstance(szukane, str) and not doslownie else None
            for i, v in enumerate(lista):
                if v is None or isinstance(v, Blad):
                    continue
                if wzor.fullmatch(v) is not None if wzor and isinstance(v, str) else _porownaj(v, szukane) == 0:
                    return i
            raise _NieZnaleziono
        typ = str if isinstance(szukane, str) else int | float
        kandydaci = [(i, v) for i, v in enumerate(lista) if isinstance(v, typ) and not isinstance(v, bool)]
        if any(_porownaj(x[1], y[1]) * tryb > 0 for x, y in zip(kandydaci, kandydaci[1:], strict=False)):
            raise Nieznane("szukanie przybliżone na nieposortowanej liście; dodaj na końcu 0 (dokładnie)")
        dobre = [i for i, v in kandydaci if _porownaj(v, szukane) * tryb <= 0]
        if not dobre:
            raise _NieZnaleziono
        return dobre[-1]

    def _f_vlookup(self, a: list[Any], poziomo: bool = False) -> Any:
        if not 3 <= len(a) <= 4 or not isinstance(a[1], Zakres):
            raise Nieznane("zapis formuły")
        m = self.komorki(a[1])
        if poziomo:
            m = [list(x) for x in zip(*m, strict=True)]
        n = int(_liczba(self.skalar(a[2])))
        if n < 1:
            raise BladExcela("#VALUE!")
        if n > len(m[0]):
            raise BladExcela("#REF!")
        blisko = _prawda(self.skalar(a[3])) if len(a) > 3 else True
        return m[self._pozycja(a[0], [w[0] for w in m], int(blisko))][n - 1]

    def _f_hlookup(self, a: list[Any]) -> Any:
        return self._f_vlookup(a, True)

    def _lista(self, z: Any) -> list[Any]:
        if not isinstance(z, Zakres) or (z.w1 != z.w2 and z.k1 != z.k2):
            raise Nieznane("szukanie w zakresie szerszym niż jedna kolumna albo jeden wiersz")
        return self._wszystkie([z])

    def _f_match(self, a: list[Any]) -> int:
        if not 2 <= len(a) <= 3:
            raise Nieznane("zapis formuły")
        tryb = _liczba(self.skalar(a[2])) if len(a) > 2 else 1
        return self._pozycja(a[0], self._lista(a[1]), (tryb > 0) - (tryb < 0)) + 1

    def _f_xlookup(self, a: list[Any]) -> Any:
        if len(a) != 3:
            raise Nieznane("XLOOKUP z dodatkowymi ustawieniami")
        szukane, wyniki = self._lista(a[1]), self._lista(a[2])
        if len(szukane) != len(wyniki):
            raise BladExcela("#VALUE!")
        return wyniki[self._pozycja(a[0], szukane, 0, doslownie=True)]

    def _f_index(self, a: list[Any]) -> Any:
        if not 2 <= len(a) <= 3 or not isinstance(z := a[0], Zakres):
            raise Nieznane("zapis formuły")
        r = int(_liczba(self.skalar(a[1])))
        k = int(_liczba(self.skalar(a[2]))) if len(a) > 2 else None
        if k is None:
            r, k = (1, r) if z.w1 == z.w2 and z.k1 != z.k2 else (r, 1 if z.k1 == z.k2 else 0)
        if z.obciety and 0 <= r <= 1_048_576 and 0 <= k <= 16_384 and (r > z.w2 or k > z.k2):
            return None  # A:A sięga dalej niż dane: tam jest pusto
        if r < 0 or k < 0 or r > z.w2 - z.w1 + 1 or k > z.k2 - z.k1 + 1:
            raise BladExcela("#REF!")
        w1, w2 = (z.w1 + r - 1,) * 2 if r else (z.w1, z.w2)
        k1, k2 = (z.k1 + k - 1,) * 2 if k else (z.k1, z.k2)
        return Zakres(z.arkusz, w1, k1, w2, k2, z.obciety)

    # reszta

    def _f_row(self, a: list[Any]) -> int:
        if not isinstance(a[0], Zakres) or a[0].w1 != a[0].w2:
            raise Nieznane("ROW na zakresie")
        return a[0].w1

    def _f_large(self, a: list[Any], od_konca: bool = True) -> float | int:
        n, k = sorted(self._liczby(a[:1]), reverse=od_konca), int(_liczba(self.skalar(a[1])))
        if not 1 <= k <= len(n):
            raise BladExcela("#NUM!")
        return n[k - 1]

    def _f_small(self, a: list[Any]) -> float | int:
        return self._f_large(a, False)

    def _f_rank(self, a: list[Any]) -> int:
        x, n = _zwykla(_liczba(self.skalar(a[0]))), [_zwykla(v) for v in self._liczby(a[1:2])]
        if x not in n:
            raise BladExcela("#N/A")
        rosnaco = len(a) > 2 and _prawda(self.skalar(a[2]))
        return 1 + sum(v < x if rosnaco else v > x for v in n)

    def _f_rank_eq(self, a: list[Any]) -> int:
        return self._f_rank(a)

    def _f_subtotal(self, a: list[Any]) -> Any:
        n = int(_liczba(self.skalar(a[0]))) % 100
        co = {1: "average", 2: "count", 3: "counta", 4: "max", 5: "min", 6: "product", 9: "sum"}.get(n)
        zakresy = a[1:]
        if co is None or not all(isinstance(z, Zakres) for z in zakresy):
            raise Nieznane("ten rodzaj SUBTOTAL")
        if any(z.arkusz in self.ukryte for z in zakresy):
            raise Nieznane("SUBTOTAL przy ukrytych wierszach")
        for z in zakresy:
            for w in range(z.w1, z.w2 + 1):
                for k in range(z.k1, z.k2 + 1):
                    if "SUBTOTAL(" in str(self.formuly.get((z.arkusz, w, k), "")).upper():
                        raise Nieznane("SUBTOTAL w SUBTOTAL")
        return getattr(self, "_f_" + co)(zakresy)

    def _f_textjoin(self, a: list[Any]) -> str:
        lacznik, bez_pustych = _tekst(self.skalar(a[0])), _prawda(self.skalar(a[1]))
        return lacznik.join(t for t in map(_tekst, self._wszystkie(a[2:])) if t or not bez_pustych)

    def _f_concat(self, a: list[Any]) -> str:
        return "".join(map(_tekst, self._wszystkie(a)))

    def _f_networkdays(self, a: list[Any]) -> int:
        od, do = _data(self.skalar(a[0])), _data(self.skalar(a[1]))
        wolne = {_data(x) for x in self._liczby(a[2:3])}
        znak = 1 if od <= do else -1
        od, do = min(od, do), max(od, do)
        dni = (od + timedelta(days=i) for i in range((do - od).days + 1))
        return znak * sum(d.weekday() < 5 and d not in wolne for d in dni)


def _suma(n: list[float | int]) -> float | int:
    return sum(n) if all(isinstance(x, int) for x in n) else math.fsum(n)


def _srednia(n: list[float | int]) -> float:
    if not n:
        raise BladExcela("#DIV/0!")
    return _suma(n) / len(n)


def _mod(x: Any, y: Any) -> float | int:
    if not _liczba(y):
        raise BladExcela("#DIV/0!")
    return _liczba(x) - _liczba(y) * math.floor(_liczba(x) / _liczba(y))


def _pierwiastek(x: Any) -> float:
    if _liczba(x) < 0:
        raise BladExcela("#NUM!")
    return math.sqrt(_liczba(x))


def _z_dat(r: Any, m: Any, d: Any) -> int:
    rok, mies = int(_liczba(r)), int(_liczba(m))
    rok = rok + 1900 if 0 <= rok < 1900 else rok
    rok, mies = rok + (mies - 1) // 12, (mies - 1) % 12 + 1
    if not 1900 <= rok <= 9999:
        raise BladExcela("#NUM!")
    return _seryjna(date(rok, mies, 1)) + int(_liczba(d)) - 1


def _przesun(d: Any, o: Any, koniec: bool) -> int:
    start = _data(d)
    rok, mies = _miesiac(start, int(_liczba(o)))
    ostatni = _ostatni(rok, mies)
    return _seryjna(date(rok, mies, ostatni if koniec else min(start.day, ostatni)))


def _dzien_tygodnia(d: Any, tryb: Any = 1) -> int:
    n = _data(d).weekday()  # poniedziałek = 0
    if tryb == 1:
        return (n + 1) % 7 + 1
    if tryb in (2, 3):
        return n + (tryb == 2)
    raise Nieznane("ten rodzaj WEEKDAY")


def _znajdz(co: Any, gdzie: Any, od: Any = 1, rozrozniaj: bool = True) -> int:
    a, b = _tekst(co), _tekst(gdzie)
    if not rozrozniaj:
        if re.search(r"[*?~]", a):
            raise Nieznane("SEARCH ze znakami * i ?")
        a, b = a.lower(), b.lower()
    i = b.find(a, int(_liczba(od)) - 1)
    if i < 0:
        raise BladExcela("#VALUE!")
    return i + 1


def _podmien(t: Any, co: Any, na: Any, ktore: Any = None) -> str:
    tekst, stare, nowe = _tekst(t), _tekst(co), _tekst(na)
    if not stare:
        return tekst
    if ktore is None:
        return tekst.replace(stare, nowe)
    czesci = tekst.split(stare)
    n = int(_liczba(ktore))
    return tekst if n >= len(czesci) else stare.join(czesci[:n]) + nowe + stare.join(czesci[n:])


def _rata(stopa: Any, ile: Any, kwota: Any, koncowa: Any = 0, z_gory: Any = 0) -> float:
    r, n, pv, fv, t = (_liczba(x) for x in (stopa, ile, kwota, koncowa, z_gory))
    if not n:
        raise BladExcela("#NUM!")
    if not r:
        return -(pv + fv) / n
    q = (1 + r) ** n
    return -(pv * q + fv) * r / ((1 + r * bool(t)) * (q - 1))


def _sformatowany(v: Any, wzor: Any) -> str:
    """TEXT() dla zwykłych wzorów liczb i dat, w polskim zapisie. Reszta zostaje Excelowi."""
    w = _tekst(wzor)
    if isinstance(v, str):
        return v
    if m := re.fullmatch(r"(#,##)?0(?:\.(0+))?(%?)((?:\s*(?:zł|\"[^\"]*\"))?)", w):
        n = _liczba(v) * (100 if m[3] else 1)
        miejsca = len(m[2] or "")
        t = f"{_zaokraglij(n, miejsca):,.{miejsca}f}".replace(",", "\u00a0" if m[1] else "").replace(".", ",")
        return t + m[3] + m[4].replace('"', "")
    pola = {"d": "{0.day}", "dd": "{0:%d}", "m": "{0.month}", "mm": "{0:%m}", "yy": "{0:%y}"}
    pola |= {"yyyy": "{0.year}", "rrrr": "{0.year}"} | {z: z for z in " ./-"}
    czesci = re.findall(r"d+|m+|y+|r+|.", w.lower())
    if czesci and all(c in pola for c in czesci):
        return "".join(pola[c] for c in czesci).format(_data(v))
    raise Nieznane(f"TEXT ze wzorem „{w[:20]}”")


def _kawalek(t: Any, od: Any, ile: Any) -> str:
    start, n = int(_liczba(od)), int(_liczba(ile))
    if start < 1 or n < 0:
        raise BladExcela("#VALUE!")
    return _tekst(t)[start - 1 : start - 1 + n]


def _brak_danych() -> Any:
    raise BladExcela("#N/A")


# nazwa -> (najmniej argumentów, najwięcej, funkcja na pojedynczych wartościach)
_PROSTE: dict[str, tuple[int, int, Callable[..., Any]]] = {
    "NOT": (1, 1, lambda x: not _prawda(x)),
    "TRUE": (0, 0, lambda: True),
    "FALSE": (0, 0, lambda: False),
    "NA": (0, 0, _brak_danych),
    "ROUND": (2, 2, lambda x, n: _zaokraglij(_liczba(x), int(_liczba(n)))),
    "ROUNDUP": (2, 2, lambda x, n: _zaokraglij(_liczba(x), int(_liczba(n)), ROUND_UP)),
    "ROUNDDOWN": (2, 2, lambda x, n: _zaokraglij(_liczba(x), int(_liczba(n)), ROUND_DOWN)),
    "TRUNC": (1, 2, lambda x, n=0: _zaokraglij(_liczba(x), int(_liczba(n)), ROUND_DOWN)),
    "INT": (1, 1, lambda x: math.floor(_liczba(x))),
    "ABS": (1, 1, lambda x: abs(_liczba(x))),
    "SIGN": (1, 1, lambda x: (_liczba(x) > 0) - (_liczba(x) < 0)),
    "MOD": (2, 2, _mod),
    "SQRT": (1, 1, _pierwiastek),
    "POWER": (2, 2, lambda x, y: _potega(_liczba(x), _liczba(y))),
    "PMT": (3, 5, _rata),
    "TODAY": (0, 0, lambda: _seryjna(date.today())),
    "NOW": (0, 0, lambda: (datetime.now() - datetime(1899, 12, 30)).total_seconds() / 86_400),
    "DATE": (3, 3, _z_dat),
    "YEAR": (1, 1, lambda d: _z_daty(d)[0]),
    "MONTH": (1, 1, lambda d: _z_daty(d)[1]),
    "DAY": (1, 1, lambda d: _z_daty(d)[2]),
    "DAYS": (2, 2, lambda do, od: int(_liczba(do)) - int(_liczba(od))),
    "EDATE": (2, 2, lambda d, o: _przesun(d, o, False)),
    "EOMONTH": (2, 2, lambda d, o: _przesun(d, o, True)),
    "WEEKDAY": (1, 2, _dzien_tygodnia),
    "ISOWEEKNUM": (1, 1, lambda d: _data(d).isocalendar().week),
    "CONCATENATE": (1, 255, lambda *t: "".join(map(_tekst, t))),
    "LEN": (1, 1, lambda t: len(_tekst(t))),
    "LEFT": (1, 2, lambda t, n=1: _kawalek(t, 1, n)),
    "RIGHT": (1, 2, lambda t, n=1: _tekst(t)[-int(_liczba(n)) :] if int(_liczba(n)) else ""),
    "MID": (3, 3, _kawalek),
    "TRIM": (1, 1, lambda t: re.sub(" +", " ", _tekst(t)).strip(" ")),
    "UPPER": (1, 1, lambda t: _tekst(t).upper()),
    "LOWER": (1, 1, lambda t: _tekst(t).lower()),
    "FIND": (2, 3, _znajdz),
    "SEARCH": (2, 3, lambda co, gdzie, od=1: _znajdz(co, gdzie, od, False)),
    "SUBSTITUTE": (3, 4, _podmien),
    "REPT": (2, 2, lambda t, n: _tekst(t) * min(int(_liczba(n)), 32_767)),
    "VALUE": (1, 1, _liczba),
    "TEXT": (2, 2, _sformatowany),
    "HYPERLINK": (1, 2, lambda adres, napis=None: adres if napis is None else napis),
}


# --- plik ------------------------------------------------------------------------------------------------------------

_KOMORKA = re.compile(r"<c(?=[\s>/])([^>]*?)(?:/>|>(.*?)</c>)", re.DOTALL)
_WARTOSC = re.compile(r"<v\s*/>|<v(?:\s[^>]*)?>(.*?)</v>", re.DOTALL)
_WZOR_F = re.compile(r"(<f(?:\s[^>]*)?>)(.*?)(</f>)", re.DOTALL)
_NOWSZA = re.compile(r"(?<![\w.])(" + "|".join(sorted(_NOWSZE)) + r")(?=\s*\()", re.IGNORECASE)


# Napisy w cudzysłowie, znaki po ukośniku, kolory i AM/PM zostają takie, jakie są.
_STALE_FORMATU = re.compile(r'("[^"]*"|\\.|[_*].|\[[^\]]*\]|AM/PM|A/P)', re.IGNORECASE)
_FORMAT_XML = re.compile(r'(\bformatCode="|<(?:\w+:)?formatCode>)([^"<]*)("|</)')


def _z_przedrostkiem(formula: str) -> str:
    """XLOOKUP( -> _xlfn.XLOOKUP(, poza tekstem w cudzysłowie."""
    czesci = re.split(r"(\"[^\"]*\"|'[^']*')", unescape(formula))
    return escape("".join(t if i % 2 else _NOWSZA.sub(r"_xlfn.\1", t) for i, t in enumerate(czesci)), quote=False)


def _xml_wartosci(v: Any) -> tuple[str, str]:
    if isinstance(v, bool):
        return ' t="b"', str(int(v))
    if isinstance(v, Blad):
        return ' t="e"', v.kod
    if isinstance(v, str):
        # Znaków sterujących XML nie przyjmie.
        return ' t="str"', escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v), quote=False)
    return "", str(v) if isinstance(v, int) else f"{v:.17g}"


def _ma_wynik(atrybuty: str, srodek: str, policzony: bool) -> bool:
    """Czy formuła ma już zapisany wynik. Samo 0 to brak wyniku tylko w pliku, który każe się przeliczyć po otwarciu
    (xlsxwriter wpisuje 0 zamiast wyniku); w policzonym pliku 0 to prawdziwe zero."""
    if (jest := _WARTOSC.search(srodek)) is None:
        return False
    zapisana = (jest[1] or "").strip()
    if zapisana == "":
        return policzony and ' t="str"' in atrybuty  # formuła dała pusty tekst
    return zapisana != "0" or policzony


def _format_daty(wzor: str) -> str:
    """Ten sam format daty i godziny małymi literami. Excel nie rozróżnia wielkości, ale podgląd na Macu czyta `DD` jako
    dzień roku (309.11.2026). Polskie `rrrr` i `gg:mm` z okna Excela w pliku muszą być `yyyy` i `hh:mm`."""
    from openpyxl.styles.numbers import is_date_format

    if not is_date_format(wzor):
        return wzor
    czesci = _STALE_FORMATU.split(wzor)
    for i, t in enumerate(czesci):
        if i % 2 == 0:
            t = re.sub(r"rrrr", "yyyy", t, flags=re.IGNORECASE)
            t = re.sub(r"(?<!g)gg?(?=:)", lambda m: "h" * len(m[0]), t, flags=re.IGNORECASE)
            czesci[i] = re.sub(r"[DMYHS]", lambda m: m[0].lower(), t)
        elif re.fullmatch(r"\[[HMS]+\]", t, re.IGNORECASE):  # czas trwania ponad dobę
            czesci[i] = t.lower()
    return "".join(czesci)


def _popraw_daty(plik: Path) -> None:
    """Formaty dat w stylach i wykresach, bez ruszania reszty pliku."""
    with zipfile.ZipFile(plik) as z:
        zmienione = {}
        for n in z.namelist():
            if n != "xl/styles.xml" and not re.fullmatch(r"xl/charts/chart[^/]*\.xml", n):
                continue
            xml = z.read(n).decode("utf-8")
            nowy = _FORMAT_XML.sub(
                lambda m: m[1] + escape(_format_daty(unescape(m[2])), quote=m[1].endswith('"')) + m[3], xml
            )
            if nowy != xml:
                zmienione[n] = nowy.encode("utf-8")
    if zmienione:
        _podmien_w_paczce(plik, lambda nazwa, dane: zmienione.get(nazwa, dane))


def _wpisz(xml: str, wyniki: dict[tuple[int, int], Any], policzony: bool, od_nowa: bool = False) -> str:
    def komorka(m: re.Match[str]) -> str:
        atrybuty, srodek = m[1], m[2] or ""
        adres = re.search(r'\br="([A-Z]+)(\d+)"', atrybuty)
        if "<f" not in srodek or adres is None:
            return m.group()
        srodek = _WZOR_F.sub(lambda f: f[1] + _z_przedrostkiem(f[2]) + f[3], srodek)
        klucz = (int(adres[2]), _kolumna(adres[1]))
        if klucz not in wyniki or (not od_nowa and _ma_wynik(atrybuty, srodek, policzony)):
            return f"<c{atrybuty}>{srodek}</c>"
        typ, wartosc = _xml_wartosci(wyniki[klucz])
        atrybuty = re.sub(r'\st="[^"]*"', "", atrybuty) + typ
        return f"<c{atrybuty}>{_WARTOSC.sub('', srodek)}<v>{wartosc}</v></c>"

    return _KOMORKA.sub(komorka, xml)


def _pliki_arkuszy(z: zipfile.ZipFile) -> dict[str, str]:
    """Nazwa arkusza -> jego plik w paczce xlsx."""
    from openpyxl.xml.functions import fromstring

    powiazania = {r.get("Id"): r.get("Target") for r in fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    w = {}
    for el in fromstring(z.read("xl/workbook.xml")).iter():
        if el.tag.endswith("}sheet"):
            id_ = next((v for k, v in el.attrib.items() if k.endswith("}id")), None)
            if cel := powiazania.get(id_):
                w[el.get("name")] = cel.lstrip("/") if cel.startswith("/") else f"xl/{cel}"
    return w


def _policzony(z: zipfile.ZipFile) -> bool:
    """Plik zapisał program, który liczy formuły (Excel, LibreOffice), więc nie każe się przeliczyć po otwarciu."""
    m = re.search(rb"<(?:\w+:)?calcPr\b[^>]*", z.read("xl/workbook.xml"))
    return m is None or re.search(rb'\bfullCalcOnLoad="(1|true)"', m.group()) is None


def _zapisane(z: zipfile.ZipFile, sciezka: str) -> Iterator[tuple[tuple[int, int], Any]]:
    """Wyniki formuł, które już są w pliku. Prosto z XML: drugi raz wczytany cały skoroszyt podwajał pamięć."""
    for m in _KOMORKA.finditer(z.read(sciezka).decode("utf-8")):
        if not m[2] or "<f" not in m[2]:
            continue
        adres = re.search(r'\br="([A-Z]+)(\d+)"', m[1])
        jest = _WARTOSC.search(m[2])
        if adres is None or jest is None or not jest[1]:
            continue
        typ, v = re.search(r'\bt="(\w+)"', m[1]), unescape(jest[1])
        wartosc: Any
        match typ[1] if typ else "n":
            case "str":
                wartosc = v
            case "b":
                wartosc = v.strip() in ("1", "true")
            case "e":
                wartosc = Blad(v)
            case "n":
                try:
                    wartosc = _zwykla(float(v))
                except ValueError:
                    continue
            case _:
                continue
        yield (int(adres[2]), _kolumna(adres[1])), wartosc


def _wszystko_ma_wyniki(z: zipfile.ZipFile, sciezki: list[str]) -> bool:
    return all(
        _ma_wynik(m[1], m[2], True)
        for n in sciezki
        for m in _KOMORKA.finditer(z.read(n).decode("utf-8"))
        if m[2] and "<f" in m[2]
    )


def _podmien_w_paczce(plik: Path, zmien: Callable[[str, bytes], bytes]) -> None:
    """Zapisz paczkę xlsx od nowa z podmienionymi częściami; stary plik znika dopiero, gdy nowy jest cały."""
    uchwyt, tymczasowy = tempfile.mkstemp(dir=plik.parent, prefix=".przeliczany-", suffix=plik.suffix)
    os.close(uchwyt)
    try:
        with zipfile.ZipFile(plik) as z, zipfile.ZipFile(tymczasowy, "w", zipfile.ZIP_DEFLATED) as nowy:
            for info in z.infolist():
                nowy.writestr(info, zmien(info.filename, z.read(info)), compress_type=info.compress_type)
        shutil.copymode(plik, tymczasowy)
        os.replace(tymczasowy, plik)
    finally:
        Path(tymczasowy).unlink(missing_ok=True)


def _zapisz(
    plik: Path,
    wyniki: dict[str, dict[tuple[int, int], Any]],
    szerokosci: dict[str, dict[int, int]],
    policzony: bool,
    od_nowa: bool,
) -> None:
    with zipfile.ZipFile(plik) as z:
        arkusze = {sciezka: nazwa for nazwa, sciezka in _pliki_arkuszy(z).items()}

    def zmien(sciezka: str, dane: bytes) -> bytes:
        nazwa = arkusze.get(sciezka)
        if nazwa in wyniki:
            dane = _wpisz(dane.decode("utf-8"), wyniki[nazwa], policzony, od_nowa).encode("utf-8")
        if nazwa in szerokosci:
            dane = _poszerz(dane.decode("utf-8"), szerokosci[nazwa]).encode("utf-8")
        return dane

    _podmien_w_paczce(plik, zmien)


def _adres_dla_czlowieka(klucz: tuple[str, int, int]) -> str:
    from openpyxl.utils import get_column_letter

    return f"{klucz[0]}!{get_column_letter(klucz[2])}{klucz[1]}"


def _wypisz(pozycje: list[str]) -> str:
    reszta = len(pozycje) - MAX_ADRESOW
    return "; ".join(pozycje[:MAX_ADRESOW]) + (f" i {reszta} innych" if reszta > 0 else "")


def _napis(v: float | int, wzor: str) -> int:
    """Ile znaków zajmie liczba z tym formatem (bez dokładnego składania: chodzi o to, czy się zmieści)."""
    from openpyxl.styles.numbers import is_date_format

    if is_date_format(wzor):
        czysty = re.sub(r"\[[^\]]*\]|\"|\\\\|;.*|AM/PM", "", wzor)
        return len(czysty) if "mmm" not in czysty.lower() else 0
    pierwszy = re.sub(r"\[(?:\$([^\]-]*)[^\]]*|[^\]]*)\]", r"\1", wzor.split(";")[0])
    pierwszy = re.sub(r"[_*].", "", pierwszy)
    if not (m := re.search(r"[#0?][#0?,]*(?:\.([0#?]+))?", pierwszy)) or re.search(r"[eE][+-]|/", pierwszy):
        return 0
    stale = len(re.sub(r'["\\]', "", pierwszy[: m.start()] + pierwszy[m.end() :]))
    liczba = f"{abs(v) * (100 if '%' in pierwszy else 1):,.{len(m[1] or '')}f}"
    return len(liczba if "," in m.group() else liczba.replace(",", "")) + stale + (v < 0)


def _za_waskie(wb: Any, wartosci: dict[tuple[str, int, int], Any]) -> dict[str, dict[int, int]]:
    """Kolumny, w których Excel zamiast liczby albo daty pokaże „####”, i te bez ustawionej szerokości, w których
    sąsiednia komórka ucina tekst: arkusz -> numer kolumny -> dobra szerokość."""
    wynik = {}
    for ws in wb.worksheets:
        domyslna = ws.sheet_format.defaultColWidth or 8.43
        szerokosci = {}
        for wymiar in ws.column_dimensions.values():
            for k in range(wymiar.min or 0, min(wymiar.max or 0, 16_384) + 1):
                szerokosci[k] = 0 if wymiar.hidden else wymiar.width if wymiar.customWidth else domyslna
        scalone = {(z.min_row, z.min_col) for z in ws.merged_cells.ranges}  # wartość ma tylko pierwsza
        potrzeba: dict[int, int] = {}
        for kom in _komorki(ws):
            v = wartosci.get((ws.title, kom.row, kom.column))
            if (kom.row, kom.column) in scalone:
                continue
            if isinstance(v, str):
                obok = wartosci.get((ws.title, kom.row, kom.column + 1))
                znakow = min(max(map(len, v.splitlines() or [""])), MAX_SZEROKOSC)
                if kom.column not in szerokosci and obok is not None and znakow > domyslna:
                    potrzeba[kom.column] = max(potrzeba.get(kom.column, 0), znakow)
                continue
            if not _czy_liczba(v) or kom.number_format == "General":
                continue
            znakow = _napis(v, kom.number_format)
            szer = szerokosci.get(kom.column, domyslna)
            if szer and znakow > szer + 0.5 and not kom.alignment.shrink_to_fit:
                potrzeba[kom.column] = max(potrzeba.get(kom.column, 0), znakow)
        if potrzeba:
            wynik[ws.title] = {k: n + 2 for k, n in potrzeba.items()}
    return wynik


def _poszerz(xml: str, szerokosci: dict[int, int]) -> str:
    """Zmień w `<cols>` tylko te kolumny; wpis wspólny dla kilku kolumn dzieli się, żeby sąsiednie zostały takie same."""
    stare = re.search(r"<cols>(.*?)</cols>", xml, re.DOTALL)
    wpisy = [
        dict(re.findall(r'([\w:]+)="([^"]*)"', w)) for w in re.findall(r"<col\s([^>]*?)/?>", stare[1] if stare else "")
    ]
    nowe: list[tuple[int, dict[str, str]]] = []
    for w in wpisy:
        od, do = int(w["min"]), int(w["max"])
        for k in [k for k in sorted(szerokosci) if od <= k <= do]:
            if od < k:
                nowe.append((od, w | {"min": str(od), "max": str(k - 1)}))
            zmiana = {"min": str(k), "max": str(k), "width": str(szerokosci[k]), "customWidth": "1"}
            nowe.append((k, w | zmiana))
            od = k + 1
        if od <= do:
            nowe.append((od, w | {"min": str(od), "max": str(do)}))
    opisane = {int(w["min"]) for _, w in nowe if w["min"] == w["max"]}
    for k in szerokosci.keys() - opisane:
        nowe.append((k, {"min": str(k), "max": str(k), "width": str(szerokosci[k]), "customWidth": "1"}))
    kolumny = "".join(
        "<col " + " ".join(f'{n}="{v}"' for n, v in w.items()) + "/>" for _, w in sorted(nowe, key=lambda x: x[0])
    )
    if stare:
        return xml[: stare.start()] + f"<cols>{kolumny}</cols>" + xml[stare.end() :]
    return xml.replace("<sheetData", f"<cols>{kolumny}</cols><sheetData", 1)


def kopia(plik: Path, foldery: Iterable[Path | None]) -> bool:
    """Czy to niezmieniony plik z któregoś folderu (załącznik od człowieka, pobrany plik)."""
    rozmiar = plik.stat().st_size
    return any(
        x.is_file() and x.stat().st_size == rozmiar and not x.samefile(plik) and filecmp.cmp(x, plik, shallow=False)
        for f in foldery
        if f is not None and f.is_dir()
        for x in f.iterdir()
    )


def przelicz(plik: Path, cudze: Iterable[Path | None] = (), *, od_nowa: bool = False) -> str:
    """Dopisz do pliku Excela wyniki formuł, poszerz za wąskie kolumny i popraw zapis dat. Zwraca uwagę dla modelu,
    gdy coś trzeba poprawić, albo pusty tekst. Niezmieniona kopia pliku z folderów `cudze` i plik, który ma już wszystkie wyniki
    (zapisał go Excel), zostają bez zmian. `od_nowa`: dane się zmieniły, więc wyniki zapisane w pliku są stare."""
    if plik.suffix.lower() not in ROZSZERZENIA or kopia(plik, cudze):
        return ""
    try:
        _popraw_daty(plik)
        uwaga = _przelicz(plik, od_nowa)
        if uzupelnij := arkusz_wyglad.zmiany(plik):  # po wynikach: nagłówek nad formułą stoi tak jak to, co wyszło
            _podmien_w_paczce(plik, uzupelnij)
        return uwaga
    except zipfile.BadZipFile:
        return (
            f"{plik.name}: ten plik nie otwiera się jako Excel (uszkodzony albo z hasłem). Zapisz go jeszcze raz i "
            "sprawdź przez plik_czytaj, zanim go oddasz."
        )
    except Exception:
        log.exception("Nie udało się przeliczyć formuł w %s", plik.name)
        return (
            f"{plik.name}: nie udało się sprawdzić formuł w tym pliku. Otwórz go przez plik_czytaj i sprawdź, czy "
            "sumy mają wartości."
        )


def _ile_formul(z: zipfile.ZipFile, nazwa: str) -> int:
    """Liczy po kawałku: duży arkusz nie trafia cały do pamięci."""
    ile, ogon = 0, b""
    with z.open(nazwa) as f:
        while kawalek := f.read(1024 * 1024):
            ile += len(re.findall(rb"<f[\s>/]", ogon + kawalek))
            ogon = kawalek[-2:]
            if ile > MAX_FORMUL:
                break
    return ile


def _przelicz(plik: Path, od_nowa: bool = False) -> str:
    from openpyxl import load_workbook

    with zipfile.ZipFile(plik) as z:
        sciezki = [n for n in _pliki_arkuszy(z).values() if n in z.namelist()]
        rozmiar = sum(i.file_size for i in z.infolist())
        duzy = plik.stat().st_size > MAX_PLIK or rozmiar > MAX_ROZPAKOWANE
        formul = sum(_ile_formul(z, n) for n in sciezki)
        policzony = _policzony(z)
        if formul and policzony and not duzy and not od_nowa and _wszystko_ma_wyniki(z, sciezki):
            return ""
        zapisane = {}
        if formul and formul <= MAX_FORMUL and not duzy:
            for nazwa, sciezka in _pliki_arkuszy(z).items():
                if sciezka in sciezki:
                    zapisane |= {
                        (nazwa, *k): v for k, v in _zapisane(z, sciezka) if v or v is False or policzony or od_nowa
                    }
    if not formul and (duzy or rozmiar > MAX_BEZ_FORMUL):
        return ""
    if duzy or formul > MAX_FORMUL:
        return (
            f"{plik.name}: plik jest za duży, żeby dopisać do niego wyniki formuł. W podglądzie "
            "(na komputerze, w Slacku, na telefonie) sumy mogą pokazać 0. Najważniejsze sumy zapisz w programie jako gotowe liczby."
        )
    makra = plik.suffix.lower() == ".xlsm"
    wb = load_workbook(plik, keep_vba=makra)
    licz = Liczydlo(wb, zapisane, time.monotonic() + CZAS_S)
    wyniki: dict[str, dict[tuple[int, int], Any]] = {}
    bledy: list[str] = []
    zle: list[str] = []
    bez_wyniku: list[str] = []
    nie_zdazylismy = 0
    for klucz in licz.formuly:
        arkusz = wyniki.setdefault(klucz[0], {})
        try:
            w = licz.policz(klucz)
        except _KoniecCzasu:
            licz.w_toku.clear()
            nie_zdazylismy += 1
            continue
        except ZlaFormula as n:
            zle.append(f"{_adres_dla_czlowieka(klucz)} ({n})")
            continue
        except Nieznane as n:
            bez_wyniku.append(f"{_adres_dla_czlowieka(klucz)} ({n})")
            continue
        arkusz[klucz[1:]] = w
        if isinstance(w, Blad):
            bledy.append(f"{_adres_dla_czlowieka(klucz)} {w.kod}")
    szerokosci = _za_waskie(wb, licz.wartosci)
    if formul or szerokosci:
        _zapisz(plik, wyniki, szerokosci, policzony, od_nowa)
    uwagi = []
    if zle:
        uwagi.append(f"Tych formuł Excel nie policzy: {_wypisz(zle)}. Popraw je i zapisz plik jeszcze raz.")
    if bledy:
        uwagi.append(f"Te komórki pokażą błąd: {_wypisz(bledy)}. Popraw dane albo formuły i zapisz plik jeszcze raz.")
    if bez_wyniku or nie_zdazylismy:
        ktore = _wypisz(bez_wyniku) if bez_wyniku else f"{nie_zdazylismy} formuł (plik liczy się za długo)"
        uwagi.append(
            "Excel policzy je po otwarciu, ale w podglądzie (na komputerze, w Slacku, na telefonie) "
            f"będzie tam pusto albo 0: {ktore}. "
            "Policz te wartości w programie i zapisz je jako liczby albo użyj prostszej formuły."
        )
    if od_nowa and licz.z_pliku:
        uwagi.append(
            f"Tu w podglądzie zostaje wynik sprzed zmiany, a Excel policzy go po otwarciu: "
            f"{_wypisz([_adres_dla_czlowieka(k) for k in licz.z_pliku])}. Powiedz o tym człowiekowi."
        )
    if licz.po_polsku:
        uwagi.append(
            "TEXT ze wzorem z „yyyy” albo z „0.00” polski Excel pokaże inaczej: "
            f"{_wypisz([_adres_dla_czlowieka(k) for k in licz.po_polsku])}. Daj samą liczbę albo datę z formatem "
            "komórki, a rok, miesiąc i dzień przez YEAR, MONTH, DAY."
        )
    return f"{plik.name}: " + " ".join(uwagi) if uwagi else ""
