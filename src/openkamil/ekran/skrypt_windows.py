"""„python x.py”, „py”, „node”, „wscript”, „bash x.sh” i „wsl bash x.sh” na Windowsie: treść pliku przechodzi tę samą ocenę,
co polecenie wpisane wprost. Skrypty PowerShella i .cmd czyta `zlozone_windows`.

Pliku, którego nie widać (powstanie dopiero w tym poleceniu, stoi w folderze ze zmiennej), ten moduł nie ocenia i o nic
z tego powodu nie pyta."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from openkamil.ekran import skrypt_z_pliku, skutek_kodu
from openkamil.ekran import skutek_polecenia as sp

_PROGRAM = re.compile(
    r"(?:.*/)?(python[\d.]*w?|pyw?|pypy3?|node|deno|bun|tsx|wscript|cscript|bash|sh|zsh)(?:\.exe)?", re.I
)
_WYPISUJE = re.compile(r"(?:echo|write-\w+|get-command|gcm|where(?:\.exe)?|get-help|man)", re.I)
_NAZWA_ARGUMENTOW = re.compile(r"-(?:argumentlist|args|filepath|wait|nonewwindow|passthru)|@\(?|[(){}]", re.I)
_FOLDER = re.compile(
    r"(?:^|[;\n|&{])\s*(?:cd|chdir|sl|pushd|set-location|push-location)\s+(?:/d\s+|-(?:literal)?path\s+)?"
    r"(\"[^\"\n]*\"|'[^'\n]*'|[^\s;|&}]+)",
    re.I,
)
_DOM = re.compile(r"^~(?=/|$)|\$\{?(?:env:userprofile|home)\}?(?!\w)|%userprofile%", re.I)
_VBS_KASUJE = re.compile(r"\.\s*(?:DeleteFile|DeleteFolder|Delete)\b", re.I)
_VBS_WYSYLA = re.compile(r"\bCreateItem\s*\(|CDO\.Message|\.\s*open\s*\(?\s*[\"'](?:POST|PUT|PATCH|DELETE)[\"']", re.I)
_VBS_PROCES = re.compile(r"\.\s*(?:Run|Exec|ShellExecute)\s*\(?\s*\"((?:[^\"\n]|\"\")*)\"", re.I)


@dataclass(frozen=True)
class Ocena:
    """Co skrypt robi. Reszta karty (słowa, pytanie, ochrona własnych plików zadania) należy do `skutek_windows`."""

    skrypty: dict[str, str]
    powloki: list[str]  # treść dla Uniksowej powłoki
    polecenia: list[str]  # polecenia, które program sam uruchamia
    kasuje: list[str]
    kasuje_nie_wiadomo_co: bool
    wysyla: list[str]
    pisze_do_ludzi: bool


def _sciezka(x: str, folder: Path | None) -> Path | None:
    x = _DOM.sub(lambda _: str(Path.home()).replace("\\", "/"), x.strip("\"'").replace("\\", "/"))
    if m := re.match(r"/mnt/([a-z])/(.*)", x):  # tak WSL widzi dysk Windowsa
        x = f"{m[1].upper()}:/{m[2]}"
    if not x or "$" in x or "%" in x or x.startswith("//"):  # „//serwer”: cudzy komputer, tam nie zaglądamy
        return None
    try:
        return Path(os.path.normpath(x)) if Path(x).is_absolute() else None if folder is None else folder / x
    except (OSError, ValueError):
        return None


def _folder(t: str) -> Path | None:
    """Gdzie stoi polecenie: dom, a po „cd” z jednym widocznym adresem ten folder."""
    cele = {m[1] for m in _FOLDER.finditer(t)}
    if not cele:
        return Path.home()
    return _sciezka(cele.pop(), Path.home()) if len(cele) == 1 else None


def _wywolania(t: str) -> Iterator[list[str]]:
    for slowa, _ in sp._czesci(t.replace("\\", "/")):  # noqa: SLF001
        sl = [y for x in slowa if (y := x.strip("(){},")) and not _NAZWA_ARGUMENTOW.fullmatch(x)]
        if not sl or _WYPISUJE.fullmatch(sl[0]):
            continue
        nr = next((i for i, x in enumerate(sl) if _PROGRAM.fullmatch(x)), None)
        if nr is not None:
            yield [y for x in sl[nr:] for y in (x.split() if nr and " " in x else [x])]


def _vbs(tresc: str) -> skutek_kodu.Fakty:
    t = re.sub(r"(?im)^\s*(?:'|rem\b|//).*$", "", tresc)
    return skutek_kodu.Fakty(
        kasuje=[skutek_kodu.NIE_WIADOMO] if _VBS_KASUJE.search(t) else [],
        wysyla=[skutek_kodu.NIE_WIADOMO] if _VBS_WYSYLA.search(t) else [],
        polecenia=[(m[1].replace('""', '"'), None) for m in _VBS_PROCES.finditer(t)],
    )


def ocen(t: str, czytaj: Callable[[Path], str | None] = skrypt_z_pliku.czytaj) -> Ocena:
    """`t`: jedno polecenie po uproszczeniu (`_prosty`)."""
    o = Ocena({}, [], [], [], False, [], False)
    folder, nie_wiadomo, ludzie = _folder(t), False, False
    for sl in _wywolania(t):
        prog = re.sub(r"\.exe$", "", sl[0].rsplit("/", 1)[-1].casefold())
        if prog in ("wscript", "cscript"):
            nazwa, argumenty = next((x for x in sl[1:] if not re.fullmatch(r"//?\w+(?::\S*)?", x)), ""), ()
        elif n := skrypt_z_pliku.nazwany([prog, *sl[1:]], []):
            nazwa, argumenty = n[0], n[2]
        else:
            continue
        if (plik := _sciezka(nazwa, folder)) is None:
            continue
        tresc = czytaj(plik)
        o.skrypty[os.path.normpath(plik)] = skrypt_z_pliku.odcisk(tresc)
        if tresc is None:
            continue
        if prog in ("bash", "sh", "zsh"):
            s = skrypt_z_pliku.Skrypt(plik, skrypt_z_pliku.SH, tresc, argumenty)
            o.powloki.extend(skrypt_z_pliku.teksty_powloki(s))
            continue
        if prog in ("wscript", "cscript"):
            f = _vbs(tresc)
        elif prog.startswith("py"):
            f = skutek_kodu.python(tresc, str(plik), argumenty)
        else:
            f = skutek_kodu.javascript(tresc, str(plik), argumenty)
        if f is None:
            continue
        nie_wiadomo = nie_wiadomo or skutek_kodu.NIE_WIADOMO in f.kasuje or (bool(f.kasuje) and f.zmienia_folder)
        ludzie = ludzie or f.pisze_do_ludzi
        for x in f.kasuje:
            if x == skutek_kodu.NIE_WIADOMO or x.startswith(skutek_kodu.SWOJE):
                continue
            if (cel := _sciezka(x, folder)) is None:
                nie_wiadomo = True
            else:
                o.kasuje.append(str(cel))
        o.wysyla.extend(f.wysyla)
        o.polecenia.extend(x for x, _ in f.polecenia)
    return Ocena(o.skrypty, o.powloki, o.polecenia, o.kasuje, nie_wiadomo, o.wysyla, ludzie)
