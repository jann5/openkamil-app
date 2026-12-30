"""Argumenty odłożone do zmiennej w PowerShellu: `$a = 'push', '--force'; git @a`, `$p = @{ FilePath = 'git' … }; Start-Process @p`.

`wstaw` oddaje to samo polecenie z argumentami na miejscu, żeby dalej było oceniane jak wpisane wprost.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable

_NAPIS = r"(?:\"[^\"\n]*\"|'[^'\n]*')"
_LISTA = rf"{_NAPIS}(?:\s*,\s*{_NAPIS})*"
# To, co stoi w nawiasie listy: napisy, zmienne i gołe słowa, bez następnego nawiasu
_W_NAWIASIE = r"[^(){}]*"
_START = r"(?<![\w-])(?:start-process|saps|start)(?=\s)"
_UZYTE = re.compile(rf"\s@\w|{_START}", re.I)
_ODLOZONE = re.compile(
    rf"\$(\w+)[ \t]*=[ \t]*(?:@\(({_W_NAWIASIE})\)|({_LISTA})(?=[ \t]*(?:$|[;\n}}]))|@\{{([^{{}}]*)\}})", re.M
)
_PRZYPISANIE = re.compile(r"\$(\w+)(?:\[[^\]\n]*\]|\.\w+)?\s*[-+*/]?=(?!=)")
_WPIS = re.compile(rf"(\w+)[ \t]*=[ \t]*(@\({_W_NAWIASIE}\)|{_LISTA}|\$?\w+)")
_NAWIAS = rf"(?<=[\s:])(?:@\(|\((?=\s*[\"'$]))(?P<x>{_W_NAWIASIE})\)"
_TABELA = r"(?<=\s)@(?P<x>\w+)\b"
_ZMIENNA = r"(?<=[\s:])\$(?P<x>\w+)\b(?![\[.:(]|\s*=)"


def _pozycje(w_nawiasie: str) -> list[str]:
    """`'push', "$x"`, także w osobnych wierszach. `'push ' + $x` to jeden napis."""
    s = re.sub(r"(\"[^\"]*\"|'[^']*')|(?<!\s)\s*\+\s*", lambda m: m[1] or "", w_nawiasie)
    return re.findall(r"(?:\"[^\"]*\"|'[^']*'|[^\s,'\"])+", s)


def _w_starcie(wzor: str, zamien: Callable[[re.Match], str], s: str) -> str:
    """Zamiana tylko tam, gdzie wcześniej w tym samym poleceniu stoi `Start-Process`."""
    start = False

    def jedno(m: re.Match) -> str:
        nonlocal start
        if m["x"] is not None:
            return zamien(m) if start else m[0]
        if m["znak"]:
            start = False
        elif m["start"]:
            start = True
        return m[0]

    return re.sub(rf"{_NAPIS}|(?P<start>{_START})|(?P<znak>[\n;|])|{wzor}", jedno, s, flags=re.I)


def wstaw(s: str) -> str:
    if not _UZYTE.search(s):
        return s
    s = _w_starcie(_NAWIAS, lambda m: ", ".join(_pozycje(m["x"])), s)
    ile = Counter(x.casefold() for x in _PRZYPISANIE.findall(s))
    listy, tabele = {}, {}
    for m in _ODLOZONE.finditer(s):
        nazwa = m[1].casefold()
        if ile[nazwa] != 1:
            continue  # zmienia się po drodze: nie wiadomo, co w niej stoi
        if m[4] is None:
            listy[nazwa] = _pozycje(m[2] or m[3] or "")
        else:
            pary = [(k, ", ".join(_pozycje(w[2:-1])) if w[0] == "@" else w) for k, w in _WPIS.findall(m[4])]
            tabele[nazwa] = " ".join(
                f"-{k}" if w.casefold() == "$true" else f"-{k} {w}" for k, w in pary if w.casefold() != "$false"
            )
    if tabele:
        s = _w_starcie(_TABELA, lambda m: tabele.get(m["x"].casefold(), m[0]), s)
    if listy:
        s = re.sub(_TABELA, lambda m: " ".join(listy.get(m["x"].casefold(), [m[0]])), s)
        s = _w_starcie(_ZMIENNA, lambda m: ", ".join(listy.get(m["x"].casefold(), [m[0]])), s)
    return s
