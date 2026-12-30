"""Zmienne, które polecenie albo skrypt ustawia raz, na pewno i na widoczną wartość: „OUT=build; rm -rf "$OUT"”.

W miejsce takiej zmiennej wchodzi jej wartość, więc dalej ocenia się prawdziwą ścieżkę. Gdy cokolwiek jest niepewne
(druga wartość, `read`, `eval`, użycie poza blokiem, w którym ją ustawiono), zmienna zostaje taka, jak stała, i jej cel
jest niewiadomy.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping

from openkamil.ekran import zmienne

NOWY = "$TMPDIR/kamil-nowy-plik-tymczasowy"  # to, co założy „mktemp”
_BEZPIECZNA = re.compile(r"(?:~(?=/|$))?(?:[\w./+@%,:-]|\$\$|\$(?:HOME|TMPDIR)(?!\w)|\$\{(?:HOME|TMPDIR)\})*")
_NADANIE = re.compile(
    r"(?:^|[;\n{(]|(?<![\w$./-])(?:then|do|else)(?=\s))[ \t]*(?:(?:export|readonly|declare|typeset|local)(?:[ \t]+-[rxg]+)*[ \t]+)?"
    r"(?P<n>[A-Za-z_]\w*)="
)
_PO_NADANIU = re.compile(r"[ \t]*(?:$|[;\n#)]|&&)")
# Zmienną może wtedy zmienić coś, czego nazwy tu nie widać.
_NIEPEWNE = re.compile(
    r"(?:^|[\s;&|({])(?:eval|source|\.)\s|\b(?:declare|typeset|local|export|readonly|read|printf\s+-v|unset)\b[^;\n]*\$\{?\w+\}?=|"
    r"\b(?:read|unset|mapfile|readarray|printf\s+-v)\b[^;\n]*\$|\b(?:declare|typeset|local)\s+-\w*n"
)
_GOLA_NAZWA = re.compile(r"(?<![\w$/.-])(?<!\$\{)([A-Za-z_]\w*)|\$\{[#!]?(\w+):?=")
_UZYCIE = re.compile(r"\$\{?[#!]?(?:([A-Za-z_]\w*)(?=\})|([A-Za-z_]\w*))")
_BLOK = re.compile(
    r"(?P<nawias>[()])|(?<![\w$./=-])(?P<otwiera>if|for|while|until|case|select|repeat)(?![\w./=-])|(?P<klamra>(?<![$\w}])\{(?=\s))|"
    r"(?:(?<=[;\n&|)}])|(?<=fi)|(?<=done)|(?<=esac)|^)\s*(?P<zamyka>\}|fi|done|esac)(?![\w./=-])"
)


def _zaslon(t: str) -> str:
    """Ten sam tekst z napisami w cudzysłowach zamienionymi na „_”, żeby nie udawały składni. Długość bez zmian."""
    return re.sub(r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"", lambda m: "_" * len(m[0]), t, flags=re.S)


def _glebokosc(t: str) -> list[tuple[int, int]]:
    """Od którego miejsca w tekście jak głęboko w blokach jest się."""
    wynik, nawiasy, bloki = [(0, 0)], 0, 0
    for m in _BLOK.finditer(t):
        if m["nawias"]:
            nawiasy = max(0, nawiasy + (1 if m["nawias"] == "(" else -1))
        else:
            bloki = max(0, bloki + (-1 if m["zamyka"] else 1))
        wynik.append((m.end(), nawiasy + bloki))
    return wynik


def _wartosc(t: str, i: int, znane: Mapping[str, str], stoi: bool) -> tuple[str, int] | None:
    """Wartość, która zaczyna się na `i`, i gdzie się kończy. None: nie jest zwykłym tekstem."""
    if m := re.compile(r"\"\$\((?:cygpath|realpath)(?:\s+-\w+)*\s+(?=\"\$\(\s*mktemp\b)").match(t, i):
        w = _wartosc(t, m.end(), znane, stoi)
        return (w[0], w[1] + 2) if w and t.startswith(')"', w[1]) else None
    if m := re.compile(r"\"?\$\(\s*mktemp\b([^()`$;&|<>]*)\)\"?|\"?`mktemp\b([^()`$;&|<>]*)`\"?").match(t, i):
        wzor = next((x for x in (m[1] or m[2] or "").replace('"', "").split() if "XX" in x), "")
        w_folderze = "/" in wzor and not re.search(r"-\w*[tp]|--tmpdir", m[0])
        return (wzor if w_folderze and _BEZPIECZNA.fullmatch(wzor) else NOWY), m.end()
    if m := re.compile(r"\"?(?:\$\(\s*pwd\s*\)|\$PWD(?!\w)|\$\{PWD\})(/[\w./-]*)?\"?").match(t, i):
        return ("." + (m[1] or ""), m.end()) if stoi else None
    if m := re.compile(r"'([^'\n]*)'|\"((?:[^\"\\`\n])*)\"|([^\s;&|()<>\"'`\\#]*)").match(t, i):
        tekst = m[3] if m[3] is not None else m[2] if m[2] is not None else m[1]
        if m[1] is None:
            tekst = _wstaw(tekst, znane)
        elif "$" in tekst:
            return None
        if (m[3] is None and tekst.startswith("~")) or not _BEZPIECZNA.fullmatch(tekst):
            return None
        return tekst, m.end()
    return None


def _wstaw(t: str, znane: Mapping[str, str]) -> str:
    return re.sub(r"(?<!\\)\$(?:\{(\w+)\}|([A-Za-z_]\w*))", lambda m: znane.get(m[1] or m[2], m[0]), t)


def podstaw(t: str) -> tuple[str, dict[str, str]]:
    """Tekst z wartościami w miejscu takich zmiennych oraz same wartości. W pojedynczym cudzysłowie nic się nie zmienia."""
    if "=" not in t or "$" not in t or _NIEPEWNE.search(czysty := _zaslon(t)):
        return t, {}
    stoi = not re.search(r"\b(?:cd|chdir|pushd|popd)\b", t)
    glebokosc, nr = _glebokosc(czysty), 0
    ile = Counter(x or y for x, y in _GOLA_NAZWA.findall(t))
    znane: dict[str, str] = {}
    uzycia: dict[str, list[int]] = {}
    for m in _UZYCIE.finditer(t):
        uzycia.setdefault(m[1] or m[2], []).append(m.start())
    od: list[tuple[int, str]] = []  # od którego miejsca wartość obowiązuje
    for m in _NADANIE.finditer(czysty):
        while nr + 1 < len(glebokosc) and glebokosc[nr + 1][0] <= m.start("n"):
            nr += 1
        n = m["n"]
        przed = czysty[: m.start()].rstrip()
        if przed.endswith(("&&", "||", "|", "\\")) or n in ("HOME", "TMPDIR", "PWD", "IFS"):
            continue
        if ile[n] != 1:  # nazwa bez „$” drugi raz: może ktoś ją jeszcze zmienia
            continue
        w = _wartosc(t, m.end(), znane, stoi)
        if w is None or not _PO_NADANIU.match(czysty, w[1]):
            continue
        if ile_w := glebokosc[nr][1]:  # w bloku: tylko gdy całe jej życie jest w nim i po tym miejscu
            koniec = next((gdzie for gdzie, y in glebokosc[nr + 1 :] if y < ile_w), len(t))
            if any(not w[1] <= x < koniec for x in uzycia.get(n, ())):
                continue
        znane[n] = w[0]
        od.append((w[1], n))
    if not znane:
        return t, {}
    wynik, i = [], 0
    od.append((len(t), ""))
    teraz: dict[str, str] = {}
    for gdzie, n in od:
        wynik.append(_poza_pojedynczym(t[i:gdzie], teraz))
        i = gdzie
        if n:
            teraz = {**teraz, n: znane[n]}
    return "".join(wynik), znane


def _poza_pojedynczym(t: str, znane: Mapping[str, str]) -> str:
    if not znane:
        return t
    czesci = re.split(r"(\\.|'[^']*'|\"(?:\\.|[^\"\\])*\")", t, flags=re.S)
    return "".join(x if x.startswith(("'", "\\")) else _wstaw(x, znane) for x in czesci)


def wstaw(t: str, znane: Mapping[str, str]) -> str:
    """To samo dla tekstu, który ta sama powłoka wykona później („trap '…' EXIT”)."""
    return _wstaw(t, znane)


_PETLA = re.compile(
    r"(?<![\w$./-])for[ \t]+(?P<n>[A-Za-z_]\w*)[ \t]+in(?=[ \t])(?P<lista>[^;\n]*)[;\n]\s*do(?![\w./-])"
)
_NA_LISCIE = re.compile(_BEZPIECZNA.pattern.replace("[", "[*?", 1))
_KROKOW = 50


def petle(t: str) -> dict[str, list[str]]:
    """Co po kolei wejdzie w zmienną pętli: „for d in build dist; do rm -rf "$d"; done” kasuje build i dist."""
    if "for" not in t or _NIEPEWNE.search(czysty := _zaslon(t)):
        return {}
    znalezione: dict[str, list[tuple[int, list[str]]]] = {}
    for m in _PETLA.finditer(czysty):
        slowa = re.findall(r"\"[^\"\n]*\"|[^\s\"]+", t[m.start("lista") : m.end("lista")])
        gole = [x.strip('"') for x in slowa]
        pewne = gole and all(
            _NA_LISCIE.fullmatch(x) and not (y[0] == '"' and re.search(r"^~|[*?]", x))
            for x, y in zip(gole, slowa, strict=True)
        )
        znalezione.setdefault(m["n"], []).append((m.end(), gole if pewne else []))
    if not znalezione:
        return {}
    ile = Counter(x or y for x, y in _GOLA_NAZWA.findall(t))
    pierwsze: dict[str, int] = {}
    for m in _UZYCIE.finditer(t):
        pierwsze.setdefault(m[1] or m[2], m.start())
    return {
        n: [x for _, lista in w for x in lista][:_KROKOW]
        for n, w in znalezione.items()
        if all(lista for _, lista in w)
        and sum(len(lista) for _, lista in w) <= _KROKOW
        and ile[n] == len(w)  # nikt inny jej nie zmienia
        and pierwsze.get(n, len(t)) > w[0][0]
    }


def z_petli(slowa: list[str], znane: Mapping[str, list[str]]) -> list[str]:
    """Te same słowa polecenia, a w miejscu zmiennej pętli po kolei wszystko, co w nią wejdzie."""
    if not znane:
        return slowa
    wynik: list[str] = []
    for x in slowa:
        warianty = [x]
        for n, lista in znane.items():
            if re.search(rf"\$(?:\{{{n}\}}|{n}(?!\w))", x) and len(warianty) * len(lista) <= _KROKOW:
                warianty = [_wstaw(w, {n: y}) for w in warianty for y in lista]
        wynik += dict.fromkeys(warianty)
    return wynik


def rowne_cudzyslowy(t: str) -> str:
    """W „"$(grep '"a' plik)"” cudzysłowy ze środka nie kończą zewnętrznego. Tu znikają, a sam środek ocenia się osobno."""
    if '"' not in t or "$(" not in t:
        return t
    wynik: list[str] = []
    od = i = 0
    w_srodku = False
    while i < len(t):
        z = t[i]
        if z == "\\":
            i += 2
        elif z == "'" and not w_srodku:
            i = t.find("'", i + 1) + 1 or len(t)
        elif z == '"':
            w_srodku = not w_srodku
            i += 1
        elif w_srodku and t.startswith("$(", i):
            koniec = zmienne.domyka(t, i + 1)
            srodek = t[i:koniec]
            if re.search(r"[\"']", srodek):
                wynik += [t[od:i], re.sub(r"\\?[\"']", "", srodek)]
                od = koniec
            i = max(koniec, i + 2)
        else:
            i += 1
    return "".join([*wynik, t[od:]])
