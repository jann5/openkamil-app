"""Która zmienna i które słowo polecenia niosą treść pliku z tego komputera.

Potrzebne tam, gdzie treść wychodzi w samym adresie: „curl "https://…?q=$x"” to zwykłe czytanie strony, dopóki `x` nie
wzięło się z pliku. Lista całych adresów („curl -O "$u"”) niczego nie wynosi, a to, co przyszło z sieci, już tam było."""

from __future__ import annotations

import re
from collections.abc import Collection

from openkamil.ekran import zmienne

ZNAK = "<"  # „<x” w zbiorze zmiennych z treścią: ta treść jest z pliku; „<@”: tak samo argumenty funkcji
_CZYTA = frozenset(
    "cat tac bat less more head tail nl rev base64 base32 xxd od hexdump strings gzip gunzip zcat gzcat bzip2 xz zstd "
    "sed gsed awk gawk mawk grep egrep fgrep rg cut sort uniq tr paste fold fmt column jq yq openssl iconv perl".split()
)
_WZOR = frozenset(
    "sed gsed awk gawk mawk grep egrep fgrep rg jq yq tr perl".split()
)  # pierwsze słowo to wzór, nie plik
_Z_WARTOSCIA = {"head": "nc", "tail": "nc", "cut": "dfc", "sort": "tko", "nl": "bw", "fold": "w", "paste": "d",
                "base64": "bwo", "xxd": "lscg", "od": "AjNtw", "column": "st", "awk": "Fv", "gawk": "Fv",
                "grep": "ABCm", "rg": "ABCmgt", "iconv": "ft"}  # fmt: skip
_SIEC = re.compile(r"^\s*(?:\S*/)?(?:curl|wget|http|https|xh|aria2c|gh|git|npm|pnpm|yarn|pip3?|brew|docker)\b")
LISTA = frozenset({"_lista", f"{ZNAK}_lista", "@", f"{ZNAK}@"})  # to, co „xargs” wstawia w polecenie
_NIC = frozenset({"/dev/null", "/dev/random", "/dev/urandom", "/dev/zero", "/dev/tty", "/dev/stdin"})
_DO_PLIKU = re.compile(r"(?<![<>&\d])>>?\s*(\"[^\"]+\"|'[^']+'|[^\s;&|()<>]+)")
_DO_PLIKU_SIECI = re.compile(r"(?:\s-\w*[oO]|\s--output(?:-document)?)[ =]?\s*(\"[^\"]+\"|'[^']+'|[^\s;&|()<>]+)")
_PETLA_Z = re.compile(r"\bdone\s*<(<<|\s*<\(|(?!<))")
_WCZYTAJ = re.compile(r"\b(?:read|mapfile|readarray)\b([^;\n&|<]*)(<<<|<\s*<\(|<(?!<))?")
_FUNKCJA = re.compile(r"(?:^|[\s;&{(])(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{|\bfunction\s+([\w-]+)")
_SLUCHA = re.compile(r"\$\{?[@*1-9]")


def pobrane(t: str) -> frozenset[str]:
    """Pliki, które to samo polecenie zapełnia wyłącznie tym, co ściągnęło z sieci."""
    z_sieci: set[str] = set()
    inne: set[str] = set()
    for czesc in re.split(r"\n|;|&&|\|\||\bdo\b|\bthen\b", t):
        siec = bool(_SIEC.match(czesc))
        for m in _DO_PLIKU.finditer(czesc):
            (z_sieci if siec else inne).add(m[1].strip("\"'"))
        if siec:
            z_sieci |= {m[1].strip("\"'") for m in _DO_PLIKU_SIECI.finditer(czesc)}
    return frozenset(z_sieci - inne)


def z_pliku(program: str, z_tresci: Collection[str], z_sieci: Collection[str] = (), gleboko: int = 0) -> bool:
    """Czy ten program („cat a | tr b c”) wypisuje treść pliku z tego komputera."""
    if gleboko > 4 or _SIEC.match(program):
        return False
    slowa, dalej = [], False
    for x, znak in zmienne.slowa(program):
        if znak and x in ("|", "|&", ";", "\n", "&&", "||", "&"):
            break
        if znak and x == "<":
            dalej = True
        elif dalej:
            return x.strip("\"'") not in {*_NIC, *z_sieci}
        elif not znak:
            slowa.append(x)
    while slowa and (re.match(r"\w+=", slowa[0]) or slowa[0] in ("sudo", "command", "env", "LC_ALL=C")):
        slowa.pop(0)
    if not slowa:
        return False
    prog = slowa[0].rsplit("/", 1)[-1]
    if prog in ("echo", "printf", "print"):  # „echo "$x" | base64”
        return any(niesie(x, z_tresci, z_sieci, gleboko + 1) for x in slowa[1:])
    if prog not in _CZYTA:
        return False
    pliki, pomin, wzor = [], False, prog in _WZOR
    for x in slowa[1:]:
        goly = x.strip("\"'")
        if pomin:
            pomin = False
        elif re.match(r"-\w", goly):
            pomin = len(goly) == 2 and goly[1] in _Z_WARTOSCIA.get(prog, "")
            if goly in ("-e", "-f", "--regexp") and wzor:
                pomin, wzor = True, False
            if prog in ("base64", "openssl") and goly in ("-i", "-in"):
                pomin = False
        elif goly.startswith("-") or (prog == "openssl" and "/" not in goly and "." not in goly):
            continue
        elif wzor:
            wzor = False
        else:
            pliki.append(goly)
    return any(x not in _NIC and x not in z_sieci for x in pliki)


def niesie(slowo: str, z_tresci: Collection[str], z_sieci: Collection[str] = (), gleboko: int = 0) -> bool:
    """Czy w tym słowie jest treść pliku. `z_tresci`: zbiór z `zmienne.z_trescia` i `zmienne_z_pliku`."""
    for typ, x, _ in zmienne.kawalki(slowo[1:-1] if slowo.startswith("(") else slowo):
        if typ == "program" and z_pliku(x, z_tresci, z_sieci, gleboko):
            return True
        if typ == "zmienna" and x and not x.startswith("#"):
            if zmienne.przez_nazwe(x):
                if any(n.startswith(ZNAK) for n in z_tresci):
                    return True
                continue
            nazwy = {"@" if n in "@*" or n.isdigit() else n for n in re.findall(r"\w+|^[@*]", x)}
            if {ZNAK + n for n in nazwy} & {*z_tresci}:
                return True
    return False


def zmienne_z_pliku(t: str, dotad: Collection[str] = ()) -> set[str]:
    """Zmienne tego polecenia, w których jest treść pliku, każda jako „<nazwa”."""
    z_sieci = pobrane(t)
    wynik = {n for n in dotad if n.startswith(ZNAK)}
    for m in _WCZYTAJ.finditer(t):
        nazwy = re.findall(r"(?<![\w-])[A-Za-z_]\w*", m[1]) or ["REPLY", "MAPFILE"]
        if _wczytuje(t, m, wynik, z_sieci):
            wynik |= {ZNAK + n for n in nazwy}
    przypisane = zmienne.przypisane(t)
    for _ in range(4):  # „y=$x”, „z=$y”: treść idzie dalej
        przed = len(wynik)
        wynik |= {ZNAK + n for n, x, zewn in przypisane if not zewn and niesie(x, wynik, z_sieci)}
        funkcje = {m[1] or m[2] for m in _FUNKCJA.finditer(t)}
        if funkcje and _SLUCHA.search(t) and _podaje(t, funkcje, wynik, z_sieci):
            wynik.add(f"{ZNAK}@")
        if len(wynik) == przed:
            break
    return wynik


def _wczytuje(t: str, m: re.Match[str], z_tresci: Collection[str], z_sieci: Collection[str]) -> bool:
    if m[2]:
        return _wejscie(t, m.end(), m[2], z_tresci, z_sieci)
    if petla := _PETLA_Z.search(t, m.end()):
        return _wejscie(t, petla.end(), petla[1], z_tresci, z_sieci)
    przed = re.split(r"[;\n]|&&|\|\||\bdo\b|\bthen\b", t[: m.start()])
    while przed and re.fullmatch(r"\s*(?:while|until)?\s*(?:IFS=\S*)?\s*", przed[-1]):
        przed.pop()
    potok = przed[-1] if przed else ""
    return bool(re.search(r"\|\s*(?:while|until|\{|\()?\s*(?:IFS=\S*\s*)?$", potok)) and z_pliku(
        potok, z_tresci, z_sieci
    )


def _wejscie(t: str, i: int, jak: str, z_tresci: Collection[str], z_sieci: Collection[str]) -> bool:
    if "(" in jak:  # „< <(cat plik)”
        return z_pliku(t[i : zmienne.domyka(t, i - 1) - 1], z_tresci, z_sieci)
    reszta = t[i:].lstrip(" \t")
    slowo = next((x for x, znak in zmienne.slowa(reszta[:2000]) if not znak), "")
    if jak == "<<<":
        return niesie(slowo, z_tresci, z_sieci)
    return bool(slowo) and not reszta.startswith("&") and slowo.strip("\"'") not in {*_NIC, *z_sieci}


def _podaje(t: str, funkcje: Collection[str], z_tresci: Collection[str], z_sieci: Collection[str]) -> bool:
    poczatek, wola = True, False
    for x, znak in zmienne.slowa(t):
        if znak:
            poczatek, wola = True, False
        elif poczatek and x not in ("do", "then", "else", "{", "!", "time"):
            poczatek, wola = False, x in funkcje
        elif wola and niesie(x, z_tresci, z_sieci):
            return True
    return False


# --- adres ------------------------------------------------------------------------------------------------------------
_BEZ_KONCA = 50  # tyle niezamkniętych nawiasów czytamy do końca; więcej nie ma w żadnym działającym poleceniu


def nazwij_programy(t: str, z_tresci: Collection[str]) -> tuple[str, set[str]]:
    """„…?q=$(cat plik)” jako „…?q=$_plik0”: dalszy rozbiór na słowa nie zgubi, że stoi tam treść pliku."""
    z_sieci, wynik, nowe, i = pobrane(t), "", set(), 0
    apostrof, bez_konca = False, 0
    while (m := re.compile(r"\\.|'|\"|\$\((?!\()|`", re.S).search(t, i)) is not None:
        wynik += t[i : m.start()]
        i = m.end()
        if m[0] in ("$(", "`") and not apostrof and bez_konca < _BEZ_KONCA:
            k = zmienne.domyka(t, i - 1) if m[0] == "$(" else (t.find("`", i) + 1 or len(t))
            bez_konca += k == len(t)
            if z_pliku(t[i : k - 1], z_tresci, z_sieci):
                nazwa = f"_plik{len(nowe)}"
                nowe.add(ZNAK + nazwa)
                wynik, i = f"{wynik}${{{nazwa}}}", k
                continue
        elif m[0] == "'" and (apostrof or wynik.count('"') % 2 == 0):
            apostrof = not apostrof
        wynik += m[0]
    return wynik + t[i:], nowe


def w_adresie(adres: str, z_tresci: Collection[str]) -> str:
    """Serwis, do którego idzie treść pliku wpisana w ten adres, albo „”. Sam adres wzięty z pliku nikomu nic nie mówi."""
    m = re.match(r"(?:[a-z]+://)?(?:[^/@\s]+@)?([^/?#]*)(.*)", adres.strip("\"'"), re.S | re.I)
    if m is None:
        return ""
    czesci = [(typ, x) for typ, x, _ in zmienne.kawalki(m[1])]
    host = "".join(x if typ == "tekst" else "\0" for typ, x in czesci)
    if not (widac := re.search(r"(?:^|\0[\w-]*\.)((?:[\w-]+\.)+[a-z]{2,}|[\d.]+|\[[\w:]+\])(?::\d+)?$", host, re.I)):
        return ""
    return widac[1] if niesie(adres, z_tresci) else ""


def w_miejsce_listy(sl: list[str], miejsca: Collection[str]) -> list[str]:
    """Słowa po „xargs” z nazwaną treścią w miejscu znaku, pod który ją wstawi."""
    wzor = "|".join(map(re.escape, miejsca))
    return [re.sub(wzor, "${_lista}", x) if wzor else x for x in sl]


# --- program ----------------------------------------------------------------------------------------------------------
_CZYTA_W_KODZIE = re.compile(
    r"\bopen\s*\([^()\n]*\)\s*\.read(?:lines?)?\s*\(|\.read_(?:text|bytes)\s*\(|\breadFile(?:Sync)?\s*\(|\bfile_get_contents\s*\("
)
_Z_UCHWYTU = re.compile(
    r"\bopen\s*\([^\n]*\)\s+as\s+(\w+)|(?:^|[\n;])\s*(\w+)\s*=\s*open\s*\([^()\n]*\)\s*(?=[\n;#]|$)"
)
_NADANIE_W_KODZIE = re.compile(r"(?:^|[\n;{(])[ \t]*(?:const |let |var )?[ \t]*(\w+)\s*(?::=|\+?=)(?!=)\s*([^\n]*)")
_PETLA_W_KODZIE = re.compile(r"\bfor\s*\(?\s*(?:const |let |var )?\s*(\w+(?:\s*,\s*\w+)*)\s+(?:in|of)\s+([^\n]*)")
_USTAWIENIA = re.compile(
    r"\bjson\.loads?\s*\(|\bJSON\.parse\s*\(|\btomllib\.|\byaml\.|\bcsv\."
)  # pole z pliku, nie jego treść
_NAPIS_W_KODZIE = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")


def _slowa_kodu(x: str) -> set[str]:
    """Nazwy użyte w wyrażeniu, także w „f"…{x}"” i w „`…${x}`”, bez zwykłych napisów."""
    bez = _NAPIS_W_KODZIE.sub(lambda m: " " if x[m.start() - 1 : m.start()] not in ("f", "F") else m[0], x)
    w_napisach = re.findall(r"\{([^{}]*)\}", " ".join(re.findall(r"[fF]\"[^\"\n]*\"|[fF]'[^'\n]*'|`[^`]*`", bez)))
    bez = re.sub(r"[fF]\"[^\"\n]*\"|[fF]'[^'\n]*'|`[^`]*`", " ", bez)
    return set(re.findall(r"(?<![\w.])[A-Za-z_]\w*", " ".join([bez, *w_napisach])))


def nazwy_w_kodzie(kod: str) -> set[str]:
    """Zmienne programu w Pythonie albo JavaScripcie, w których stoi treść pliku wczytanego z dysku."""
    if not (_CZYTA_W_KODZIE.search(kod) or _Z_UCHWYTU.search(kod)):
        return set()
    uchwyty = {m[1] or m[2] for m in _Z_UCHWYTU.finditer(kod)}
    nadane = [(m[1], m[2], False) for m in _NADANIE_W_KODZIE.finditer(kod)]
    nadane += [(n, m[2], True) for m in _PETLA_W_KODZIE.finditer(kod) for n in re.findall(r"\w+", m[1])]
    nadane = [(n, x, _slowa_kodu(x), petla) for n, x, petla in nadane if not _USTAWIENIA.search(x)]
    z_uchwytu = re.compile(rf"\b(?:{'|'.join(map(re.escape, uchwyty))})\.read") if uchwyty else None
    wynik: set[str] = set()
    for _ in range(6):
        nowe = {
            n
            for n, x, slowa, petla in nadane
            if n not in uchwyty
            and (
                _CZYTA_W_KODZIE.search(x)
                or (z_uchwytu and z_uchwytu.search(x))
                or slowa & wynik
                or (petla and (slowa & uchwyty or re.match(r"open\s*\(", x)))
            )
        }
        if nowe <= wynik:
            break
        wynik |= nowe
    return wynik


def w_wywolaniu(argumenty: str, nazwy: Collection[str]) -> bool:
    """Czy adres albo „params” tego zapytania niosą treść pliku. Nagłówki to klucz do serwisu, nie treść."""
    glebokosc, koniec, napis = 0, len(argumenty), ""
    for i, z in enumerate(argumenty):
        if napis:
            napis = "" if z == napis else napis
        elif z in "\"'`":
            napis = z
        elif z in "([{":
            glebokosc += 1
        elif z in ")]}":
            glebokosc -= 1
        if not napis and (glebokosc < 0 or (z == "," and glebokosc == 0)):
            koniec = i
            break
    pola = re.search(r"\bparams\s*[=:]\s*(\{[^}]*\}|[^,)\n]*)", argumenty[koniec:])
    czesci = [argumenty[:koniec], pola[1] if pola else ""]
    return any(_CZYTA_W_KODZIE.search(x) or _slowa_kodu(x) & {*nazwy} for x in czesci)
