"""Czy polecenie zmienia bazę zgód Maca (`com.apple.TCC`), a nie tylko do niej zagląda.

Taki zapis nadaje albo odbiera programom dostęp tak samo jak `tccutil`, tylko z pominięciem systemu. Znany jest tu odczyt;
wszystko inne, co dotyka tego miejsca, uchodzi za zapis."""

from __future__ import annotations

import os
import re
from bisect import bisect_left
from collections.abc import Iterable
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import Path

FOLDER, PLIK = "com.apple.tcc", "tcc.db"
_TCC = re.compile(r"com\.apple\.tcc(?![\w-]|\.\w)", re.I)
_SKLEJONE = re.compile(r"([\"'])\s{0,20}(?:\+|\.\.?)?\s{0,20}\1")  # "com.apple." + "TCC"
# Nazwa trafia do zmiennej albo na listę, więc dalej w poleceniu widać już tylko `$x` albo `{}`.
_PRZYPISANIE = re.compile(r"(?<![\w$])\w+=(?:\"[^\"\n]*\"?|'[^'\n]*'?|\\.|[^\s\\;|&\"'])*")
_WYPISUJE = re.compile(r"\b(?:in|set\s+--|echo|printf|find|ls)\b", re.I)
_MIEJSCE = re.compile(r"com\.apple\.tcc(?![\w-]|\.\w)|(?<![\w-])tcc\.db\b", re.I)
_Z_NAZWY = re.compile(r"\$[\w{(@*?]|`|\{\}")
_DO_PLIKU = re.compile(r"(?:\d*|&)>{1,2}[|&]?(.*)", re.S)

_CZYTA = frozenset(
    "ls cat stat file grep egrep fgrep rg head tail less more shasum sha1sum sha256sum md5 md5sum cksum wc du echo printf "
    "test [ [[ cmp diff strings xxd hexdump od realpath readlink dirname basename cd chdir pushd popd mdls sort uniq cut "
    "tr jq lsof pwd open mdfind tree export local declare typeset readonly unset read for select case true false :".split()
)
_WLASNA_OCENA = frozenset("sh bash zsh dash ksh fish eval trap ssh source . sudo doas su".split())  # środek jest osobno
_KOPIUJE = frozenset("cp gcp ditto rsync install scp".split())
_KOD = re.compile(r"(?:python|node|ruby|perl|php|osascript|deno|bun|swift|tclsh|lua)[\d.]*")
_SQL_ZMIENIA = re.compile(
    r"\b(?:insert|update|delete|replace|drop|alter|create|vacuum|reindex|writefile)\b|\bpragma\s+[\w.]+\s*[=(]|"
    r"(?:^|[\s\"';])\.(?:read|import|restore|load|save|backup|clone|shell|system|open|output|once|excel|archive|ar)\b",
    re.I,
)
_SQL_CZYTA = re.compile(
    r"\bselect\b|\bpragma\b|\bexplain\b|\.(?:schema|tables|dump|indexes|databases|headers|mode)\b", re.I
)
_KOD_ZMIENIA = re.compile(
    r"\bopen\w*\([^()]*(?:\([^()]*\)[^()]*)*,\s*(?:mode\s*=\s*)?[\"'][^\"']*[wax+]|\.open\(\s*[\"'][^\"']*[wax+]|"
    r"writ|copy|copie|\bcp|move|rename|replace|remove|delete|unlink|rmtree|\brm|symlink|link_to|touch|mkdir|chmod|chown|"
    r"truncate|system|popen|subprocess|spawn|exec(?:File|Sync|v|l)|do shell script|duplicate|executescript|backup",
    re.I,
)
_KOD_CZYTA = re.compile(
    r"\bopen\(|\bread|\bload|\bexists|\bis_?(?:file|dir)|\blistdir|\bscandir|\biterdir|\bstat|\bglob|\bselect\b|\bgetsize",
    re.I,
)


def _wspomina(t: str) -> bool:
    return bool(_TCC.search(_SKLEJONE.sub("", t)))


@lru_cache(maxsize=4)  # to samo całe polecenie pada przy każdym jego kroku
def _nazwane(t: str) -> bool:
    """Jedno przejście po tekście: długie polecenie nie może zatrzymać oceny."""
    miejsca = [m.start() for m in _MIEJSCE.finditer(t)]
    if not miejsca:
        return False
    for m in _PRZYPISANIE.finditer(t):
        i = bisect_left(miejsca, m.start())
        if i < len(miejsca) and miejsca[i] < m.end():
            return True
    od = 0
    for czesc in re.split(r"[;\n]", t):
        i = bisect_left(miejsca, od + len(czesc)) - 1
        if i >= 0 and miejsca[i] >= od and (m := _WYPISUJE.search(czesc)) and od + m.end() <= miejsca[i]:
            return True
        od += len(czesc) + 1
    return False


def _tam(x: str, gdzie: Path | None, pelna: Path | None) -> bool:
    """Czy `x` nazywa to miejsce: wprost, gwiazdką, przez łącze albo z folderu, w którym stoi polecenie."""
    if _TCC.search(x):
        return True
    czesci = [c.casefold() for c in re.split(r"[/=]", x)]
    if any(re.search(r"[*?\[]", c) and c.strip("*?") and fnmatch(FOLDER, c) for c in czesci):
        return True
    if gdzie is None and not x.startswith(("/", "~")):
        return PLIK in (c.removesuffix("-wal").removesuffix("-shm").removesuffix("-journal") for c in czesci)
    return pelna is not None and bool(_TCC.search(f"{pelna}\n{os.path.realpath(pelna)}"))


def kod_zmienia(tresc: str, *obok: str) -> bool:
    """Program w Pythonie, JavaScripcie i podobnym. `obok`: jego argumenty i to, co stoi w poleceniu."""
    calosc = "\n".join((tresc, *obok))
    if not _wspomina(calosc):
        return False
    if _KOD_ZMIENIA.search(calosc) or _SQL_ZMIENIA.search(calosc):
        return True
    if re.search(r"\bexecute(?:many)?\(", calosc) and not _SQL_CZYTA.search(calosc):
        return True  # polecenie do bazy przychodzi skądinąd
    return not _KOD_CZYTA.search(calosc)


def zmienia(sl: list[str], folder: Path | None, w_folderze, tekst: str, srodki: Iterable[str] = ()) -> bool:  # noqa: ANN001
    """`sl`: jeden program z argumentami, `w_folderze`: jak odczytać ścieżkę, `tekst`: całe polecenie bez tekstów po „<<”,
    `srodki`: te teksty."""
    prog = sl[0].rsplit("/", 1)[-1].casefold()
    z_nazwy = _nazwane(tekst)

    def tam(x: str) -> bool:
        if z_nazwy and _Z_NAZWY.search(x):
            return True
        return _tam(x, folder, w_folderze(folder, x) if x and not x.startswith("-") else None)

    argumenty: list[str] = []
    slowa = iter(sl[1:])
    for x in slowa:
        if (m := _DO_PLIKU.fullmatch(x)) is None:
            argumenty.append(x)
        elif tam(m[1] or next(slowa, "")):
            return True
    if prog in _CZYTA or prog in _WLASNA_OCENA:
        return False
    if _KOD.fullmatch(prog):
        gdzie = [str(folder or "")] if folder is not None and _tam("", folder, folder) else []
        return kod_zmienia("\n".join((*argumenty, *srodki)), *gdzie, *([tekst] if z_nazwy else []))
    if prog == "git":  # „git commit -m …” ma w opisie zwykłe słowa
        argumenty = [argumenty[i + 1] for i, x in enumerate(argumenty[:-1]) if x in ("-C", "--work-tree")]
    te = [x for x in argumenty if tam(x) or (prog == "find" and x.casefold() == PLIK)]
    if not te:
        return False
    if prog in ("sqlite3", "sqlite"):
        return _baza(argumenty, " ".join((tekst, *srodki)))
    if prog in _KOPIUJE and not any(re.match(r"-(?:-target|\w*t$)", x) for x in argumenty):
        return "--remove-source-files" in argumenty or tam([x for x in argumenty if not x.startswith("-")][-1])
    if prog == "dd":
        return any(x.startswith("of=") for x in te)
    if prog in ("sed", "gsed"):
        return any(re.match(r"-(?:-in-place|[A-Za-z]*i)", x) for x in argumenty)
    if prog in ("awk", "gawk"):
        return any(">" in x or "system" in x or "inplace" in x for x in argumenty)
    if prog == "find":
        return any(re.match(r"-(?:delete|exec|ok|fprint|fls)", x) for x in argumenty)
    if prog == "plutil":
        return not {"-p", "-lint"} & set(argumenty)
    if prog == "xattr":
        return any(re.match(r"-\w*[wdc]", x) for x in argumenty)
    if prog in ("tar", "zip"):  # kopia zapasowa tego folderu to odczyt, rozpakowanie do niego już nie
        return (
            not re.match(r"-?\w*c", argumenty[0]) if prog == "tar" else tam(next(x for x in argumenty if x[:1] != "-"))
        )
    return True


def _baza(argumenty: list[str], calosc: str) -> bool:
    wprost = " ".join(argumenty)
    if _SQL_ZMIENIA.search(wprost) or "-init" in argumenty:
        return True
    if "-readonly" in argumenty or _SQL_CZYTA.search(wprost):
        return False
    # polecenia do bazy przychodzą potokiem, z tekstu albo z pliku
    z_pliku = re.search(r"(?<!<)<(?![<(])", calosc)
    return bool(z_pliku or _SQL_ZMIENIA.search(calosc) or not _SQL_CZYTA.search(calosc))
