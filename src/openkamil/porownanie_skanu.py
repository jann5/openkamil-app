"""Porównanie, w którym jedna z wersji to skan albo zdjęcie: podpisana umowa, która wróciła na papierze.

Odczyt z obrazu gubi ogonki i przecinki, więc obok prawdziwych zmian wyszłyby dziesiątki pozornych. Każda różnica na
stronie ze skanu trafia do jednej z trzech grup: zmiana, możliwa pomyłka odczytu (pokazana osobno, do sprawdzenia na
obrazie) albo ten sam tekst zapisany podobnymi znakami. Trzeciej nie wypisujemy, tylko mówimy, ile jej było.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from openkamil import tekst_skanu
from openkamil.pamiec import BladPamieci
from openkamil.tresc_pdf import zakresy
from openkamil.zamazywanie_skanow import _roznica as ile_liter
from openkamil.zamazywanie_skanow import gladki

CZAS_S = 120  # czytania na jedno wywołanie; przeczytane strony zostają w pamięci, więc następne idzie dalej
TO_SAMO, MOZE, ZMIANA = "to samo", "może", "zmiana"

_LICZBA = re.compile(r"\d")
_PARAGRAF = re.compile(r"^(?:S\s?(?=\d{1,3}\.?(?:\s+\D|$))|\$\s?(?=\d{1,3}\.?$))")  # „§ 5” na początku linii
_TYSIACE = re.compile(r"[ \xa0\u202f]|\.(?=\d{3}(?!\d))")
_NR_STRONY = re.compile(r"^(strona|page) (\d+) \S{1,2} (\d+)$", re.IGNORECASE)  # „Strona 2 2 3” to „2 z 3”
MAX_WATPLIWYCH = 12


@dataclass
class Strona:
    linie: list[str]
    watpliwe: list[tuple[str, str]]  # wstawiony odczyt i ten drugi


def przeczytaj(p: Path, numery: list[int] | None) -> dict[int, Strona]:
    """Strony skanu (`numery` od 1) albo zdjęcie (None: jedna strona, numer 1), linia po linii."""
    wynik = {}
    for s in tekst_skanu.strony(p, numery, time.monotonic() + CZAS_S):
        linie = [_NR_STRONY.sub(r"\1 \2 / \3", _PARAGRAF.sub("§ ", x)) for x in s.czyste_linie() if x.strip()]
        wynik[s.nr] = Strona(linie, s.watpliwe)
    if numery is not None and len(wynik) < len(numery):
        raise BladPamieci(
            f"„{p.name}” to długi skan: przeczytałem {len(wynik)} z {len(numery)} stron i jeszcze nic nie porównałem. "
            "Wywołaj dokumenty_porownaj jeszcze raz tak samo, pójdę dalej od tego miejsca"
        )
    return wynik


def znaki(slowa: Iterable[str]) -> str:
    """Słowa bez tego, co odczyt gubi albo myli. Cyfry, przecinek w kwocie, kropka w dacie, procent i waluta zostają:
    „12,50” to nie „1250”, a „1.12” to nie „11.2”."""
    wynik = []
    for s in slowa:
        if s[0].isdigit():
            wynik.append(re.sub(r"\W", ",", _TYSIACE.sub("", s)))
        elif s in "%‰" or s[0].isalnum() or unicodedata.category(s[0]) == "Sc":
            wynik.append(gladki(s))
    return re.sub(
        r"(?<=\d) (?!\d)|(?<!\d) ", "", " ".join(wynik)
    )  # „1 2” to nie „12”, a pocięte słowo to dalej to słowo


def _liczby(slowa: Iterable[str]) -> list[str]:
    return [re.sub(r"\W", "", s) for s in slowa if _LICZBA.search(s)]


def ocen(bylo: list[str], jest: list[str], watpliwe: Iterable[tuple[str, str]]) -> str:
    """Czy różnica na stronie ze skanu to zmiana w dokumencie, czy raczej odczyt. `watpliwe`: odczyty, które się spierały."""
    if "§" in bylo or "§" in jest:  # znak paragrafu odczyt bierze za „S” albo „$”
        bylo, jest = ([x for x in t if x not in ("§", "$", "S")] for t in (bylo, jest))
    if znaki(bylo) == znaki(jest):
        return TO_SAMO
    a, b = _liczby(bylo), _liczby(jest)
    if a != b:
        # inna liczba to zmiana, chyba że jeden z dwóch odczytów tej strony widział w tym miejscu dawną
        pary = [t for p in watpliwe if all(t := [re.sub(r"\W", "", x) for x in p])]
        if len(a) != len(b) or any(x != y and not _spor(x, y, pary) for x, y in zip(a, b, strict=True)):
            return ZMIANA
    waluty = [{x for x in t if unicodedata.category(x[0]) == "Sc"} for t in (bylo, jest)]
    if all(waluty) and waluty[0] != waluty[1]:
        return ZMIANA
    s, n = ([x.casefold() for x in t if x[0].isalpha()] for t in (bylo, jest))
    if len(s) != len(n):  # doszło albo ubyło słowo: „nie” zmienia sens, więc zawsze zmiana, chyba że się skleiły
        return MOZE if s and n and _podobne("".join(s), "".join(n)) else ZMIANA
    return MOZE if all(x == y or _podobne(x, y) for x, y in zip(s, n, strict=True)) else ZMIANA


def _spor(x: str, y: str, pary: list[list[str]]) -> bool:
    """Czy różnica między liczbami to dokładnie to, o co spierały się odczyty („500” czy „600” w „12 500”)."""
    return any(p in a and a.replace(p, q, 1) == b for p, q in pary for a, b in ((x, y), (y, x)))


def _podobne(a: str, b: str) -> bool:
    """Słowa różne o literę, jak po złym odczycie („zł” to w nim też „zt”). Przy krótkich („do” i „od”) nie zgaduję."""
    if len(a) == len(b) and all(
        x == y or ("ł" in (x, y) and {x, y} <= set("łltfk")) for x, y in zip(a, b, strict=True)
    ):
        return True
    a, b = gladki(a), gladki(b)
    luz = 0 if min(len(a), len(b)) < 4 else 1 if max(len(a), len(b)) < 10 else 2
    return ile_liter(a, b, luz) <= luz


def _wahania(strony: dict[int, Strona]) -> str:
    """Liczby, przy których odczyty się różniły. Też te bez różnicy: wstawiony odczyt mógł przypadkiem trafić w dawną."""
    miejsca = [
        f"strona {nr}: „{a}”" + (f" czy „{b}”" if b else "")
        for nr, s in strony.items()
        for a, b in s.watpliwe
        if _LICZBA.search(a + b)
    ]
    if not miejsca:
        return ""
    reszta = f" i jeszcze {len(miejsca) - MAX_WATPLIWYCH}" if len(miejsca) > MAX_WATPLIWYCH else ""
    return (
        f" NIEPEWNE liczby, sprawdź je na obrazie, także gdy nie ma ich wśród różnic: "
        f"{'; '.join(miejsca[:MAX_WATPLIWYCH])}{reszta}."
    )


def uwaga(nazwa: str, strony: dict[int, Strona], wszystkich: int, skad: str = "") -> str:
    puste = [n for n, s in strony.items() if sum(map(len, s.linie)) < 5]
    ktore = "cały dokument" if len(strony) == wszystkich else f"strony {zakresy(sorted(strony))}"
    return (
        f"„{nazwa}”: {ktore} to skan, tekst {skad or f'odczytany z obrazu {tekst_skanu.gdzie()}'}. Dopisków ręcznych, skreśleń, podpisów i "
        "pieczątek odczyt może nie pokazać: obejrzyj strony (plik_podglad)."
        + _wahania(strony)
        + (f" Na stronach {zakresy(puste)} nic nie dało się odczytać, więc ich nie porównałem." if puste else "")
    )
