"""Co może siedzieć w zmiennych polecenia: sama nazwa, droga do innego folderu, treść pliku.

„/tmp/raport-$(date +%F).html” i „/tmp/$i.png” w pętli leżą w /tmp, a „/tmp/$x” z „x=../Documents” już nie. „-d q=$x”
z „x=Kraków” to zwykłe słowo, a z „x=$(cat umowa.txt)” to treść pliku. Niczego nie uruchamia, tylko czyta polecenie.
Czego nie zna, to może być wszystkim.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from types import MappingProxyType
from typing import NamedTuple

NAZWA = 0  # bez „/” i nigdy „..”: data, licznik, słowo
KROPKI = 1  # jedna nazwa, ale może to być samo „..”
SCIEZKA = 2  # ma „/”, ale nie wychodzi w górę
NIEZNANE = 3  # treść pliku albo wynik obcego programu
WPROST = 4  # w poleceniu stoi „..”
_GLEBOKO = 12
_DLUGO = 50_000  # tyle znaków we wszystkich wartościach razem; dalszych nie warto rozwikływać, więc nie wiadomo


class Wartosc(NamedTuple):
    poziom: int = NAZWA
    kropki: int = 0  # ile ich ma, najwyżej 2; 3: dzielą je same znaki przestankowe, więc po ich usunięciu zostaje „..”


_NIC = Wartosc()
_NIE_WIADOMO = Wartosc(NIEZNANE, 3)


def _razem(*w: Wartosc) -> Wartosc:
    """To albo tamto."""
    poziomy = {x.poziom for x in w}
    razem = NIEZNANE if poziomy >= {KROPKI, SCIEZKA} else 0
    return Wartosc(max(razem, *poziomy, 0), max((x.kropki for x in w), default=0))


def _obok(*w: Wartosc) -> Wartosc:
    """Jedno sklejone z drugim."""
    razem = _razem(*w)
    return razem._replace(kropki=max(razem.kropki, min(2, sum(x.kropki for x in w))))


def _czesc(w: Wartosc) -> Wartosc:
    """Kawałek tego: z „.a” może zostać sama kropka, a dwie takie obok siebie to „..”."""
    return _razem(w, Wartosc(KROPKI)) if w.kropki else w


# --- słowa polecenia --------------------------------------------------------------------------------------------------
_PARY = {"(": ")", "{": "}"}


def domyka(t: str, i: int) -> int:
    """Gdzie kończy się nawias, który stoi na `i`, licząc cudzysłowy i nawiasy w środku."""
    otwarte, i = [_PARY[t[i]]], i + 1
    while i < len(t):
        z = t[i]
        if z == "\\":
            i += 1
        elif z == "'" and '"' not in otwarte:
            i = t.find("'", i + 1)
            if i < 0:
                return len(t)
        elif z == otwarte[-1]:
            otwarte.pop()
            if not otwarte:
                return i + 1
        elif z == '"':
            otwarte.append('"')
        elif z == "$" and t[i + 1 : i + 2] in _PARY:
            otwarte.append(_PARY[t[i + 1]])
            i += 1
        elif z in _PARY and '"' not in otwarte:
            otwarte.append(_PARY[z])
        i += 1
    return len(t)


def _kawalki(t: str, i: int = 0, *, cale: bool = False) -> Iterator[tuple[str, str, int]]:
    """Kolejne części słowa od `i`: rodzaj („tekst”, „zmienna”, „liczba”, „program”), co w nim stoi i gdzie się kończy.
    `cale`: czytaj do końca, także przez odstępy."""
    cudzyslow = False
    while i < len(t):
        z = t[i]
        if z == '"':
            cudzyslow, i = not cudzyslow, i + 1
            yield "tekst", "", i
        elif z == "'" and not cudzyslow and (k := t.find("'", i + 1)) >= 0:
            yield "tekst", t[i + 1 : k], k + 1
            i = k + 1
        elif z == "\\":
            yield "tekst", t[i + 1 : i + 2] if not cudzyslow else t[i : i + 2], i + 2
            i += 2
        elif t.startswith("$((", i):
            k = domyka(t, i + 1)
            yield "liczba", t[i + 3 : k - 2], k
            i = k
        elif t.startswith("$(", i) or (z in "<>" and not cudzyslow and t.startswith("(", i + 1)):
            k = domyka(t, i + 1)
            yield "program", t[i + 2 : k - 1], k
            i = k
        elif z == "`":
            k = t.find("`", i + 1)
            k = len(t) if k < 0 else k
            yield "program", t[i + 1 : k], k + 1
            i = k + 1
        elif t.startswith("${", i):
            k = domyka(t, i + 1)
            yield "zmienna", t[i + 2 : k - 1], k
            i = k
        elif z == "$" and (m := re.compile(r"\$(\w+|[@*?$!#-])").match(t, i)):
            nazwa = m[1][0] if m[1][0].isdigit() else m[1]
            i += 1 + len(nazwa)
            yield "zmienna", nazwa, i
        elif z == "$" and not cudzyslow and t.startswith("'", i + 1):  # $'\x2e'
            k = t.find("'", i + 2)
            k = len(t) if k < 0 else k
            yield "program" if "\\" in t[i:k] else "tekst", t[i + 2 : k], k + 1
            i = k + 1
        elif z == "{" and not cudzyslow and (m := re.compile(r"\{\w+\.\.\w+(?:\.\.\d+)?\}").match(t, i)):
            i = m.end()
            yield "liczba", "", i
        elif not cale and not cudzyslow and z in " \t\r\n;&|()<>":
            return
        else:
            i += 1
            yield "tekst", z, i


def _slowo(t: str, i: int) -> int:
    """Gdzie kończy się słowo, które zaczyna się na `i`. Lista „(a b)” to jedno słowo."""
    if t.startswith("(", i):
        return domyka(t, i)
    return max((k for _, _, k in _kawalki(t, i)), default=i)


def slowa(t: str) -> Iterator[tuple[str, bool]]:
    """Słowa z cudzysłowami tak, jak stoją, oraz znaki między poleceniami."""
    i = 0
    while i < len(t):
        if t[i] in " \t\r":
            i += 1
        elif (m := re.compile(r"\d?(?:>>|>&|<<<|[<>](?!\())|&>>?|\|\||&&|[\n;&|()]").match(t, i)) is not None:
            i = m.end()
            yield m[0], True
        else:
            k = max(_slowo(t, i), i + 1)
            yield t[i:k], False
            i = k


def _goly(slowo: str) -> str:
    return "".join(x for typ, x, _ in _kawalki(slowo, cale=True) if typ == "tekst")


def kawalki(t: str) -> Iterator[tuple[str, str, int]]:
    """Całe słowo po kawałku: „tekst”, „zmienna”, „liczba” albo „program”."""
    return _kawalki(t, cale=True)


# --- droga ------------------------------------------------------------------------------------------------------------
def _z_tekstu(x: str) -> Wartosc:
    kropki = 3 if re.search(r"\.[^\w/]+\.", x) else min(2, x.count("."))
    if ".." in x or re.search(r"(?:^|\s|/)\.(?:\s|$)", x):
        return Wartosc(WPROST, 3)
    if "/" in x:
        return Wartosc(SCIEZKA, kropki)
    return Wartosc(KROPKI if re.search(r"(?:^|\s)\.[*?\[{]", x) else NAZWA, kropki)


def wartosc(slowo: str, znane: Mapping[str, Wartosc], gleboko: int = 0) -> Wartosc:
    """Co może być w tym słowie. `znane`: wartości zmiennych z tego samego polecenia; o innych nie wiadomo nic złego."""
    if gleboko > _GLEBOKO:
        return _NIE_WIADOMO
    czesci = list(_kawalki(slowo, cale=True))
    tekst = "".join(x if typ == "tekst" else "\0" for typ, x, _ in czesci)
    return _obok(_z_tekstu(tekst), *(_kawalek(typ, x, znane, gleboko + 1) for typ, x, _ in czesci if typ != "tekst"))


def _kawalek(typ: str, x: str, znane: Mapping[str, Wartosc], gleboko: int) -> Wartosc:
    if typ == "liczba":
        return _NIC
    return _z_programu(x, znane, gleboko) if typ == "program" else _zmienna(x, znane, gleboko)


def _zmienna(x: str, znane: Mapping[str, Wartosc], gleboko: int) -> Wartosc:
    """„n”, „n##*/”, „n%.*”, „n:-inna”, „n// /_”: to, co stoi w „${…}”."""
    m = re.match(r"(\w+|[@*?$!#-])(?:\[[^\]]*\])?(.*)", x, re.S)
    if m is None or (m[2] and not m[1][0].isalnum() and m[1][0] != "_" and m[1] not in "@*"):
        return _NIC if re.fullmatch(r"#\w+(?:\[[@*]\])?", x) else _NIE_WIADOMO
    nazwa, reszta = m[1], m[2]
    w = _NIE_WIADOMO if nazwa.isdigit() or nazwa in "@*" else znane.get(nazwa, _NIC)
    if reszta.startswith(("##*/", ":t")):
        return _ostatnia(w)
    if not reszta or re.match(r"%%?\.[\w*]*$|[\^,]|:\?", reszta):  # to samo albo bez rozszerzenia
        return w
    if re.match(r"[%#]|:\s*\d", reszta):
        return _czesc(w)
    if m := re.match(r":?[-=+](.*)", reszta, re.S):
        return _razem(w, wartosc(m[1], znane, gleboko))
    if m := re.match(r"//?[#%]?((?:\\.|[^/\\])+)(?:/(.*))?$", reszta, re.S):
        return _zamiana(w, _goly(m[1]), wartosc(m[2] or "", znane, gleboko), _goly(m[2] or ""))
    return _NIE_WIADOMO


def _ostatnia(w: Wartosc) -> Wartosc:
    return Wartosc(NAZWA if w.poziom in (NAZWA, SCIEZKA) else KROPKI, w.kropki)


def _zamiana(w: Wartosc, co: str, na: Wartosc, tekst: str) -> Wartosc:
    """`w` po zamianie `co` na `tekst`. Kropki z obu stron mogą się przy tym zejść w „..”."""
    if na.poziom or re.search(r"\.(?!\w)|\\", tekst) or tekst.count(".") > 1:
        return _NIE_WIADOMO
    if tekst.strip("\0"):
        return w
    return _bez_znakow(w, co)


def _bez_znakow(w: Wartosc, co: str) -> Wartosc:
    """`w` po usunięciu tego, co pasuje do `co`."""
    if re.fullmatch(r"\\?\.\w+\$?", co) and w.kropki < 2:  # rozszerzenie razem z jedyną kropką
        return w
    laczy = 2 if re.search(r"\w|[*?\[]", re.sub(r"\\[nrts]", "", co)) else 3
    return _NIE_WIADOMO if w.kropki >= laczy else _czesc(w)


# Wynik to liczba, data, identyfikator albo skrót. Wypisuje najwyżej jeszcze swój argument.
_LICZBY = frozenset(
    "uuidgen whoami hostname id wc jot seq md5 md5sum shasum sha1sum sha256sum sha512sum cksum stat uname "
    "sw_vers nproc arch du true false : exit return test [ [[ sleep cd".split()
)
_LINIE = frozenset("sort uniq head tail rev column less more tee nl".split())


def _z_programu(t: str, znane: Mapping[str, Wartosc], gleboko: int) -> Wartosc:
    """Co wypisze to polecenie."""
    if gleboko > _GLEBOKO:
        return _NIE_WIADOMO
    wynik, wejscie, sl = [], None, []
    pomin = False
    wszystkie = [*slowa(t), (";", True)]
    for nr, (x, znak) in enumerate(wszystkie):
        if pomin:
            pomin = False
        elif not znak:
            sl.append(x)
        elif x.strip("0123456789") in ("<", "<<<", ">", ">>", ">&", "&>", "&>>"):
            pomin = True
            if x == "<<<":
                wejscie = wartosc(wszystkie[nr + 1][0], znane, gleboko + 1)
            elif x.endswith("<"):
                wejscie = _NIE_WIADOMO
        elif x in "()":
            return _NIE_WIADOMO
        else:
            w = _jeden(sl, wejscie, znane, gleboko + 1) if sl else _NIC
            sl, wejscie = [], w if x == "|" else None
            if x != "|":
                wynik.append(w)
    return _razem(*wynik, _NIE_WIADOMO if t.lstrip().startswith("<") else _NIC)


def _jeden(sl: list[str], wejscie: Wartosc | None, znane: Mapping[str, Wartosc], gleboko: int) -> Wartosc:
    while sl and (re.match(r"\w+=", sl[0]) or sl[0] in ("command", "env", "builtin")):
        sl = sl[1:]
    if not sl or gleboko > _GLEBOKO:
        return _NIC if not sl else _NIE_WIADOMO
    prog, a = _goly(sl[0]).rsplit("/", 1)[-1], sl[1:]
    if prog == "xargs":
        a = a[1:] if a[:1] in (["-0"], ["-r"]) else a
        if not a:
            return wejscie or _NIE_WIADOMO
        if a[0].startswith("-") or wejscie is None:
            return _NIE_WIADOMO
        znane, a, wejscie = {**znane, "\1": wejscie}, [*a, "${\1}"], None
        prog, a = _goly(a[0]).rsplit("/", 1)[-1], a[1:]
    wart = [znane["\1"] if x == "${\1}" else wartosc(x, znane, gleboko) for x in a]
    argumenty = _obok(*wart)
    zwykle = [(_goly(x), w) for x, w in zip(a, wart, strict=True) if not x.startswith("-") or x == "-"]
    if prog in ("date", "gdate", "expr"):  # wypisują też swój argument: „date +%d.%m”
        return argumenty
    if prog in _LICZBY:
        return argumenty if argumenty.poziom >= NIEZNANE else _NIC
    if prog in ("echo", "printf"):
        return _wypisane(prog, a, argumenty)
    if prog == "basename":
        return _ostatnia(argumenty)
    if prog == "dirname":  # dla samej nazwy to „.”
        return _NIE_WIADOMO
    if prog in ("realpath", "find"):
        return _razem(Wartosc(SCIEZKA), argumenty)
    if prog == "pwd":
        return Wartosc(SCIEZKA)
    if prog == "ls":
        if any(re.match(r"-\w*[af]", x) for x in a):
            return Wartosc(max(KROPKI, argumenty.poziom))
        return argumenty if argumenty.poziom >= NIEZNANE else _NIC
    if prog == "shuf" and any(x.startswith("-i") for x in a):
        return _NIC
    if prog in ("openssl", "base64", "xxd"):  # skrót, liczby losowe i base64 nie mają kropek
        czyta = any(re.fullmatch(r"-(?:-decode|\w*[dDr]\w*)", x) for x in a)
        bez = [x for x, _ in zwykle][:1] in (["rand"], ["dgst"]) if prog == "openssl" else not czyta
        return _NIC if bez else _NIE_WIADOMO
    if prog == "git":
        bez = zwykle and zwykle[0][0] in ("rev-parse", "branch", "describe", "rev-list")
        return _razem(Wartosc(SCIEZKA), argumenty) if bez and "--show-cdup" not in a else _NIE_WIADOMO
    return _przerobione(prog, a, zwykle, wejscie)


def _wypisane(prog: str, a: list[str], argumenty: Wartosc) -> Wartosc:
    if re.search(r"\\[^nrt\"'$` \\]", " ".join(a)):  # „printf '\056\056'”
        return _NIE_WIADOMO
    wzor = _goly(a[0]) if prog == "printf" and a else "x"
    if len(a) > 1 and re.sub(r"%[^a-zA-Z%]*[a-zA-Z]", "", wzor) == ".":  # „printf '.%.0s' 1 2”
        return _NIE_WIADOMO
    return argumenty


def _przerobione(prog: str, a: list[str], zwykle: list[tuple[str, Wartosc]], w: Wartosc | None) -> Wartosc:
    """Programy, które przerabiają to, co dostaną z „|”. Same z siebie nie dokładają drogi."""
    if w is None:
        return _NIE_WIADOMO
    opcje = [x for x in a if x.startswith("-") and x != "-"]
    wzory = [x for x, _ in zwykle]
    if any(x.poziom for _, x in zwykle if x.poziom != SCIEZKA) and prog not in ("sed", "tr", "awk", "gawk"):
        return _NIE_WIADOMO
    if prog in _LINIE:
        return w if all(re.fullmatch(r"[+-]?\d+", x) for x in wzory) else _NIE_WIADOMO
    if prog in ("grep", "egrep", "fgrep"):
        plik = len(wzory) > 1 or any(re.match(r"-\w*[frReH]|--", x) for x in opcje)
        kawalek = any(re.match(r"-\w*o", x) for x in opcje) and re.search(r"[.^\\]", "".join(wzory))
        return _NIE_WIADOMO if plik or (kawalek and w.kropki > 1) else _czesc(w) if kawalek else w
    if prog == "tr":
        return _tr(opcje, wzory, w)
    if prog == "sed":
        return _sed(opcje, wzory, w)
    if prog == "cut":
        prosty = all(re.match(r"-[dfcbs]", x) for x in opcje) and all(re.fullmatch(r"\W|[\d,-]+", x) for x in wzory)
        kilka = any("," in x and re.match(r"-?[cb]?[\d,-]+$", x) for x in (*opcje, *wzory))
        return _NIE_WIADOMO if not prosty or (kilka and w.kropki > 1) else _czesc(w)
    if prog in ("awk", "gawk") and re.fullmatch(r"\s*\{\s*print\s+\$(?:\d+|NF)\s*;?\s*\}\s*", "".join(wzory[-1:])):
        prosty = len(wzory) == 1 or (len(wzory) == 2 and opcje == ["-F"])
        return _czesc(w) if prosty and all(x.startswith("-F") for x in opcje) else _NIE_WIADOMO
    return _NIE_WIADOMO


def _tr(opcje: list[str], wzory: list[str], w: Wartosc) -> Wartosc:
    if any(re.search(r"[cC]", x) for x in opcje):
        co = "\\w"  # „wszystko oprócz”: usuwa albo zamienia także litery
    else:
        co = "".join(wzory[:1])
    if any("d" in x for x in opcje):
        return w if "." in co and co != "\\w" else _bez_znakow(w, co)
    if any("s" in x for x in opcje) and len(wzory) == 1:
        return w
    na = re.sub(r"\[:\w+:\]|a-z|A-Z|0-9|\\[nrt]", "", "".join(wzory[1:2]))
    return w if len(wzory) == 2 and re.fullmatch(r"[^./\\-]*-?", na) else _NIE_WIADOMO


_ZAMIEN = re.compile(r"\s*s([/|#,:@!~])((?:\\.|(?!\1)[^\\])*)\1((?:\\.|(?!\1)[^\\])*)\1[gIi\d]*\s*(?:;|$)", re.S)


def _sed(opcje: list[str], wzory: list[str], w: Wartosc) -> Wartosc:
    if any(not re.fullmatch(r"-[nErue]+", x) for x in opcje) or (len(wzory) > 1 and "-e" not in opcje):
        return _NIE_WIADOMO
    for x in wzory:
        if re.fullmatch(r"\s*(?:\d+|\$)(?:,(?:\d+|\$))?[pdq]\s*", x):
            continue
        i = 0
        while i < len(x):
            if (m := _ZAMIEN.match(x, i)) is None:
                return _NIE_WIADOMO
            grupy = re.findall(r"\\\d|(?<!\\)&", m[3])
            na = re.sub(r"\\\d|(?<!\\)&", "" if w.kropki > 1 or len(grupy) > 1 else "\0", m[3])
            w = _zamiana(w, "\\w" if grupy else m[2], _z_tekstu(na), na)
            i = m.end()
    return w


# --- przypisania ------------------------------------------------------------------------------------------------------
_PRZYPISANIE = re.compile(r"(?<![\w$%?&-])(\w+)(?:\[[^\]\s]*\])?\+?=(?!=)")
_DOMYSLNA = re.compile(r"\$\{(\w+):?=([^{}]*)\}")
_LISTA = re.compile(
    r"\b(?:for|foreach|select)\s+(\w+(?:[ \t]+(?!in\b)\w+){0,20})\s*(?:\bin\b\s*([^;\n]*)|(\([^)\n]*\))|(?=[;\n]))"
)
_PRINTF = re.compile(r"\bprintf\s+-v\s+(\w+)\s+([^;\n&|]*)")
_WCZYTANE = re.compile(r"\b(?:read|vared|getopts|mapfile|readarray)\b([^;\n&|<]*)(<?)")
_DRUGA_NAZWA = re.compile(r"\b(?:declare|typeset|local|export)\s+(?:-\w+\s+)*-\w*n\w*\s+(\w+)=[\"']?(\$?\w+)")
_Z_POTOKU = re.compile(
    r"(?:^|[;\n&(]|\bdo\b|\bthen\b)([^;\n&()`]*(?:\([^;\n&()`]*\)[^;\n&()`]*)*)\|\s*while\s+(?:IFS=\S*\s+)?read\b([^;\n&|<]*)[;\n]"
)


def przypisane(t: str) -> list[tuple[str, str, bool]]:
    """Zmienna, słowo z jej wartością i czy przyszła z zewnątrz („read”)."""
    wynik, razem = [], 0
    for m in _PRZYPISANIE.finditer(t):
        x = t[m.end() : _slowo(t, m.end())] if razem < _DLUGO else "$@"
        wynik.append((m[1], x, razem >= _DLUGO))
        razem += len(x)
    wynik += [(m[1], m[2], False) for m in _DOMYSLNA.finditer(t)]
    for m in _LISTA.finditer(t):
        wynik += [(n, m[2] or m[3] or "$@", False) for n in m[1].split()]
    wynik += [(m[1], f"$(printf {m[2]})", False) for m in _PRINTF.finditer(t)]
    z_potoku = {} if re.search(r"\bdone\s*<", t) else {m.start(2): m[1] for m in _Z_POTOKU.finditer(t)}
    for m in _WCZYTANE.finditer(t):
        skad = z_potoku.get(m.start(1))
        wynik += [
            (n, f"$({skad})" if skad else "$@", True) for n in re.findall(r"(?<![\w-])[A-Za-z_]\w*", m[1]) or ["REPLY"]
        ]
    for m in _DRUGA_NAZWA.finditer(t):  # „declare -n n=x”: „n” to od teraz „x”
        wynik += [(m[1], f"${{!{m[2]}}}", False)] if m[2].startswith("$") else [(m[1], f"${m[2]}", False)]
        wynik += [] if m[2].startswith("$") else [(m[2], f"${m[1]}", False)]
    return list(dict.fromkeys(wynik))


def drugie_nazwy(t: str) -> set[str]:
    """Zmienne z „declare -n”: ich wartość to wartość innej zmiennej."""
    return {m[1] for m in _DRUGA_NAZWA.finditer(t)}


def _po_zmianie(wszystkie: list[tuple[str, str, bool]]) -> Iterator[tuple[str, str, set[str]]]:
    """Kolejne przypisania, a po dopisaniu zmiennej do zwróconego zbioru jeszcze raz te, które z niej korzystają."""
    korzysta: dict[str, set[int]] = {n: set() for n, _, _ in wszystkie}
    for i, (_, x, _z) in enumerate(wszystkie):
        for n in korzysta.keys() & set(re.findall(r"\w+", x)):
            korzysta[n].add(i)
    kolejka = set(range(len(wszystkie)))
    while kolejka:
        zmienione: set[str] = set()
        for i in sorted(kolejka):
            yield wszystkie[i][0], wszystkie[i][1], zmienione
        kolejka = set().union(*(korzysta[n] for n in zmienione))


def wartosci(t: str, dotad: Mapping[str, Wartosc] = MappingProxyType({})) -> dict[str, Wartosc]:
    """Co może być w każdej zmiennej, której to polecenie nadaje wartość. `dotad`: z polecenia, w którym to stoi."""
    wynik = dict(dotad)
    for n, x, zmienione in _po_zmianie(przypisane(t)):  # „y=$x” niesie to samo co x
        nowa = _razem(wynik.get(n, _NIC), wartosc(x[1:-1] if x.startswith("(") else x, wynik))
        if wynik.get(n) != nowa:
            wynik[n] = nowa
            zmienione.add(n)
    return wynik


def wychodzi(sciezka: str, znane: Mapping[str, Wartosc]) -> bool:
    """Czy przez zmienną ta ścieżka może prowadzić gdzie indziej, niż widać po jej początku."""
    przed, dwie = "", False  # tekst w tej samej części ścieżki; czy cała może być „..”
    for typ, x, _ in _kawalki(sciezka, cale=True):
        if typ == "tekst":
            if x == "/":
                if dwie and not przed.strip("."):
                    return True
                przed, dwie = "", False
            else:
                przed += x
            continue
        w = _kawalek(typ, x, znane, 0)
        # „/tmp/raport-$x”: nieznany dalszy ciąg nazwy nie zacznie się od „../”
        if w.poziom == WPROST or (w.poziom >= SCIEZKA and not re.search(r"\w", przed)):
            return True
        dwie = dwie or w.poziom == KROPKI
    return False


def z_gwiazdka(sciezka: str) -> str:
    """„/tmp/s-${n%.*}.png” jako „/tmp/s-*.png”: skoro nie wiadomo, który plik, to każdy pasujący."""
    czesci = [(typ, x) for typ, x, _ in _kawalki(sciezka, cale=True)]
    if czesci and czesci[0][0] == "zmienna":  # „$TMPDIR/…”
        czesci[0] = ("tekst", "${" + czesci[0][1] + "}")
    return "".join(x if typ == "tekst" else "*" for typ, x in czesci)


# --- treść ------------------------------------------------------------------------------------------------------------
WSZYSTKO = "*"  # w zbiorze zmiennych z treścią: każde słowo może być treścią („xargs”)
_Z_LISTY = "$?"  # tak `skutek_polecenia` zapisuje miejsce, w które „xargs” wstawi to, co dostał


def przez_nazwe(x: str) -> bool:
    """„${!n}” i „${(P)n}”: zmienna, której nazwę podaje inna zmienna. „${!a[@]}” i „${!pre*}” to same nazwy."""
    return re.fullmatch(r"!\w+(?:[^\w\[*@].*)?|\(\w*P\w*\)\w+.*", x, re.S) is not None


def niesie_tresc(slowo: str, z_tresci: Collection[str], gleboko: int = 0) -> bool:
    """Czy w tym słowie jest treść pliku albo wynik programu, a nie samo słowo wpisane w poleceniu."""
    if (
        WSZYSTKO in z_tresci or _Z_LISTY in slowo or slowo.endswith("$") or gleboko > _GLEBOKO
    ):  # „q=$” zostaje z q=$(cat a)
        return True
    for typ, x, _ in _kawalki(slowo, cale=True):
        if typ == "program":
            return True
        if typ == "liczba" and set(re.findall(r"[A-Za-z_]\w*", x)) & {*z_tresci}:
            return True
        if typ == "zmienna":
            if przez_nazwe(x) and any(n[0] not in "@<" for n in z_tresci):
                return True
            nazwy = set(re.findall(r"\w+", x)) if len(x) > 1 else {"@" if x in "@*123456789" else x}
            if nazwy & {*z_tresci} or re.search(r"\$\(|`", x):
                return True
    return False


def z_trescia(t: str, dotad: Collection[str] = ()) -> set[str]:
    """Zmienne z treścią pliku albo wynikiem programu. „@”: tak samo argumenty funkcji i skryptu. „@x”: x to „@plik”."""
    wszystkie = przypisane(t)
    wynik = {*dotad, *(n for n, _, wczytana in wszystkie if wczytana)}
    if re.search(r"(?:^|[\s;&|(])(?:source|\.|eval)\s", t):  # zmienne mógł nadać tamten plik
        nadane = {n for n, _, _ in wszystkie}
        wynik |= {n for n in re.findall(r"\$\{?([A-Za-z_]\w*)", t) if n not in nadane}
    if re.search(r"\$\((?!\()|`|<|\bxargs\b|\bparallel\b", t):
        wynik.add("@")
    for n, x, zmienione in _po_zmianie(wszystkie):
        if n not in wynik and niesie_tresc(x, wynik):
            wynik.add(n)
            zmienione.add(n)
    return wynik | {f"@{n}" for n, x, _ in wszystkie if "@" in x}
