"""Polecenie w poleceniu na Windowsie: co naprawdę dostanie do wykonania powłoka uruchomiona z innego polecenia.

`powershell -c "…"`, `cmd /c "if exist … del …"`, `wsl bash -c '…'`, `Start-Process cmd -ArgumentList '/c','…'`: tekst w
środku jest takim samym poleceniem jak to na wierzchu, więc ocenia go ta sama ocena (skutek_windows.przejrzyj), tak jak na
Macu `sh -c`. Tu tylko wyjmujemy te teksty, warstwa po warstwie. Czego nie da się wyjąć, to „nie widać”, czyli karta.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from openkamil.ekran.skutek_polecenia import _czesci

PS, CMD, SH = "powershell", "cmd", "sh"
MAKS_WARSTW = 40

# Cudzysłów w środku napisu (`" "" '') dostaje na czas czytania własny znak, żeby nie kończył napisu.
# Tak samo „`$”, które w napisie jest zwykłym znakiem, a nie początkiem zmiennej albo `$(polecenia)`.
_ZNAKI = {"\ue000": '"', "\ue001": '""', "\ue002": "''", "\ue003": "'", "\ue004": "$", "\ue005": "`"}
_W_SRODKU = str.maketrans(_ZNAKI | {"\ue001": '"', "\ue002": "'"})
_WSTAWKA = str.maketrans({'"': "\ue000", "'": "\ue003", "`": "\ue005"})
_ZE_WSTAWKI = str.maketrans({"\ue000": '"', "\ue003": "'", "\ue005": "`"})
_NAPIS = re.compile(r"'[^']*'|\"([^\"]*)\"")
_SAMA_WARTOSC = re.compile(r"\s*\$[\w.:]*\s*")
_BLOK_TEKSTU = re.compile(r"@(['\"])[ \t]*\r?\n(.*?)\n\1@", re.S)
_KOMENTARZ = re.compile(r"<#.*?(?:#>|$)|#[^\n]*", re.S)

_POWLOKA = re.compile(
    r"(?:.*[\\/])?(?:(?P<ps>powershell|pwsh(?:-preview)?)|(?P<cmd>cmd)|(?P<wsl>wsl)|(?P<sh>sh|bash|zsh|dash|ksh|fish))"
    r"(?:\.exe|\.com)?|\$\{?env:comspec\}?|%comspec%",
    re.I | re.S,
)
_CMD_SKLEJONE = re.compile(r"((?:.*[\\/])?cmd(?:\.exe)?)(/.+)", re.I | re.S)  # cmd/c del x
_KRESKA = r"[-/–—―]"
_PRZELACZNIK = re.compile(rf"\s*[\"']?{_KRESKA}+\w")
_PS_TEKST = re.compile(rf"{_KRESKA}+(?:c|co|com[a-z]*|cwa)", re.I)
_PS_KOD = re.compile(rf"{_KRESKA}+(?:e|ec|en[a-z]*)", re.I)
_PS_PLIK = re.compile(rf"{_KRESKA}+f[a-z]*", re.I)
_PS_WARTOSC = re.compile(
    rf"{_KRESKA}+(?:ep|ex[a-z]*|w|wi[a-z]*|wd|wo[a-z]*|v|ve[a-z]*|i|in[a-z]*|if|o|ou[a-z]*|of|config[a-z]*|psc[a-z]*|"
    r"cus[a-z]*|settings[a-z]*)",
    re.I,
)
_CMD_TEKST = re.compile(r"(?:/(?![ckr])[^/\s]*|\s)*/[ckr]", re.I)
_WSL_WARTOSC = frozenset("-d --distribution -u --user --cd --shell-type --distribution-id".split())
_SH_TEKST = re.compile(r"-[a-z]*c", re.I)
# Napis, który sam jest całym poleceniem dla powłoki: zadanie w harmonogramie, WScript.Shell.Run, WMI.
_CALE_POLECENIE = re.compile(
    r"\s*[\"']?(?:[^\"'\n]*[\\/])?(?:powershell|pwsh|cmd|wsl|sh|bash|zsh)(?:\.exe)?[\"']?\s*(?:/|\s[-–—―]|\s\w)", re.I
)
_SAME_ARGUMENTY = re.compile(rf"\s*(?:(?P<cmd>/[ckr]\b)|{_KRESKA}(?:c|command)\s)", re.I)
_TYLKO_PISZE = re.compile(
    r"(?:write|out|add|set|select)-(?:\w*(?:host|output|content|file|string|verbose|warning))|echo|sls", re.I
)

_URUCHAMIA = re.compile(r"(?:[\w.]+\\)?(?:start-process|saps|start)", re.I)
_ZADANIE = re.compile(r"new-scheduledtaskaction", re.I)
# To samo dalej w poleceniu: `$p = Start-Process …`, `[void](saps …)`, `@{ a=Start-Process … }`. Samo „start” bywa też słowem
# innego programu (`npm start`), więc liczy się tylko tam, gdzie polecenie naprawdę się zaczyna.
_URUCHAMIA_DALEJ = re.compile(r"(?:[^\s=]*=)?(?:[\w.]+\\)?(?:start-process|saps|new-scheduledtaskaction)", re.I)
_PRZED_STARTEM = re.compile(
    r"[$\[].*|[-+*/%?]{0,2}=|return|throw|exit|if|elseif|while|until|switch|in|foreach|!|-not|@|\.", re.I
)
_O_PROCESIE = re.compile(
    r"\.(?:id|exitcode|hasexited|handle|waitforexit|kill)", re.I
)  # `(Start-Process … -PassThru).Id`
_SAME_SLOWA = re.compile(r"-(?:wai|pas|p|n|no|l|u|whatif|as|debug|verb(?=ose))[a-z]*", re.I)

_JESLI = re.compile(
    r"if\s+(?:/i\s+)?(?:not\s+)?(?:/i\s+)?(?:(?:exist|defined|errorlevel|cmdextversion)\s+(?:\"[^\"]*\"|[^\s\"(])+|"
    r"(?:\"[^\"]*\"|[^\s\"=])+\s*==\s*(?:\"[^\"]*\"|[^\s\"(])+|"
    r"(?:\"[^\"]*\"|[^\s\"])+\s+(?:equ|neq|lss|leq|gtr|geq)\s+(?:\"[^\"]*\"|[^\s\"(])+)\s*",
    re.I,
)
_DLA = re.compile(
    r"for\s+(?P<jak>[^%]*?)%{1,2}(?P<co>[^\s%])\s+in\s*\((?P<z>(?:\"[^\"]*\"|'[^']*'|[^()\"'])*)\)\s*do\b\s*", re.I
)
_KASUJE = re.compile(r"(?<![\w.\\/$-])(?:del|erase|rd|rmdir)(?=[\s/\"]|$)", re.I)
_START = re.compile(r"start\s+(?:\"[^\"]*\"\s*)?(?:/d\s*(?:\"[^\"]*\"|\S+)\s+|/\w\S*\s+)*", re.I)
_PRZED_POLECENIEM = re.compile(r"(?:call|else)\b(?!\s*:)\s*", re.I)
_Z_ZMIENNEJ = re.compile(r"\"?(?:%[^%\s]+%|![^!\s]+!|%~?[a-z]*[a-z](?=\s|$))(?![\\/\w])", re.I)


@dataclass
class Warstwa:
    """Jeden tekst do oceny. `polecenia`: kolejne proste polecenia cmd, bez `if`, `for … do`, `call`, `@` i nawiasów."""

    jezyk: str
    tekst: str
    polecenia: list[str] = field(default_factory=list)
    z_pliku: bool = False
    z_napisu: bool = (
        False  # `$( … )` ze środka napisu: jego otoczenie (np. `$f = { … }`) stoi w tekście, z którego pochodzi
    )


@dataclass(frozen=True)
class _Slowo:
    t: str
    napis: bool  # stało w cudzysłowie
    dalej: bool  # po przecinku: dalszy ciąg tej samej listy
    surowe: str = ""  # w cmd: słowo razem z cudzysłowami


def _koniec_wstawki(s: str, i: int) -> int:
    """Gdzie kończy się `$( … )` zaczynające się w `i`. W środku mogą stać napisy, a w nich następne wstawki. -1: nigdzie."""
    otwarte, i = [")"], i + 2
    while i < len(s):
        z, teraz = s[i], otwarte[-1]
        if teraz == "'":
            if z == "'":
                otwarte.pop()  # dwa apostrofy obok siebie otworzą napis z powrotem
        elif z == "`":
            i += 1
        elif teraz == '"':
            if z == '"':
                otwarte.pop()
            elif s.startswith("$(", i):
                otwarte.append(")")
                i += 1
        elif z in "\"'":
            if m := _BLOK_TEKSTU.match(s, i - 1):
                i = m.end()
                continue
            otwarte.append(z)
        elif z == "(":
            otwarte.append(")")
        elif z == ")":
            otwarte.pop()
            if not otwarte:
                return i + 1
        elif (z == "#" and s[i - 1] in " \t\n;(){}|") or s.startswith("<#", i):
            i = _KOMENTARZ.match(s, i).end()
            continue
        i += 1
    return -1


def _tekst_w_tekscie(s: str) -> str:
    """Treść bloku `@" … "@`: cudzysłowy niczego w nim nie kończą, a `$( … )` działa jak w zwykłym napisie."""
    wynik, i, calosc = [], 0, True
    while i < len(s):
        if s[i] == "`" and s[i + 1 : i + 2] in ("$", "`"):
            wynik.append("\ue004" if s[i + 1] == "$" else "\ue005")
            i += 2
        elif calosc and s.startswith("$(", i):
            k = _koniec_wstawki(s, i)
            calosc = k > 0
            wynik.append(s[i:k].translate(_WSTAWKA) if calosc else "$(")
            i = k if calosc else i + 2
        else:
            wynik.append({'"': "\ue000", "'": "\ue003"}.get(s[i], s[i]))
            i += 1
    return "".join(wynik)


def wstawki(t: str) -> str:
    """Polecenia z `$( … )` w środku napisów, każde w swoim wierszu. PowerShell wykonuje je, gdy składa napis; w pojedynczym
    cudzysłowie to zwykły tekst. `t` przychodzi po `zaznacz` bez komentarzy."""
    wynik = []
    for m in _NAPIS.finditer(t):
        x, i = (m[1] or "").translate(_ZE_WSTAWKI), 0
        while (i := x.find("$(", i)) >= 0 and (k := _koniec_wstawki(x, i)) > 0:
            if not _SAMA_WARTOSC.fullmatch(x, i + 2, k - 1):
                wynik.append(x[i + 2 : k - 1])
            i = k
    return "\n".join(wynik)


def zaznacz(s: str, komentarze: bool = True) -> str:
    """Cudzysłowy ze środka napisów zamienia na znaki, które go nie kończą."""
    calosc = True  # jedna niedomknięta wstawka i dalej czytamy po prostu od cudzysłowu do cudzysłowu
    wynik, i, napis = [], 0, ""
    while i < len(s):
        z = s[i]
        if napis:
            if z == "`" and napis == '"' and s[i + 1 : i + 2] == '"':
                wynik.append("\ue000")
                i += 2
                continue
            if z == "`" and napis == '"' and s[i + 1 : i + 2] in ("$", "`"):
                wynik.append("\ue004" if s[i + 1] == "$" else "\ue005")
                i += 2
                continue
            if calosc and napis == '"' and s.startswith("$(", i):
                if (k := _koniec_wstawki(s, i)) > 0:
                    wynik.append(s[i:k].translate(_WSTAWKA))
                    i = k
                    continue
                calosc = False
            if z == napis:
                if s[i + 1 : i + 2] == napis:
                    wynik.append("\ue001" if napis == '"' else "\ue002")
                    i += 2
                    continue
                napis = ""
        elif m := _BLOK_TEKSTU.match(s, i):
            srodek = _tekst_w_tekscie(m[2]) if m[1] == '"' else m[2].replace('"', "\ue000").replace("'", "\ue003")
            wynik.append(s[i : m.start(2)] + srodek + s[m.end(2) : m.end()])
            i = m.end()
            continue
        elif (z == "#" and (not i or s[i - 1] in " \t\n;(){}|")) or s.startswith("<#", i):
            m = _KOMENTARZ.match(s, i)
            wynik.append(m[0] if komentarze else " ")
            i = m.end()
            continue
        elif z in "\"'" and s.find(z, i + 1) > 0:
            napis = z
        wynik.append(z)
        i += 1
    return "".join(wynik)


def odznacz(s: str) -> str:
    for z, co in _ZNAKI.items():
        s = s.replace(z, co)
    return s


def _slowa(t: str, cudzyslowy: str = "\"'") -> list[tuple[str, list[_Slowo]]]:
    """Kolejne polecenia (słowa bez cudzysłowów) i znak przed każdym. Nawias tylko dzieli słowa."""
    wynik: list[tuple[str, list[_Slowo]]] = []
    teraz: list[_Slowo] = []
    znak, slowo, napis, dalej, i = "", None, False, False, 0

    def koniec_slowa() -> None:
        nonlocal slowo, napis, dalej
        if slowo is not None:
            teraz.append(_Slowo(slowo.translate(_W_SRODKU), napis, dalej))
            dalej = False
        slowo, napis = None, False

    while i < len(t):
        z = t[i]
        if z in cudzyslowy and (k := t.find(z, i + 1)) > 0:
            blok = slowo == "@" and t[k + 1 : k + 2] == "@"
            napis = napis or slowo is None or blok
            slowo = ("" if blok else slowo or "") + t[i + 1 : k]
            i = k + (2 if blok else 1)
            continue
        if (z == "#" and slowo is None) or t.startswith("<#", i):
            koniec_slowa()
            i = _KOMENTARZ.match(t, i).end()
            continue
        if z == "&" and slowo and slowo[-1] in "<>":  # 2>&1
            slowo += z
        elif z in ";\n{}|&":
            koniec_slowa()
            if teraz:
                wynik.append((znak, teraz))
                teraz = []
            znak, dalej = z, False
        elif z.isspace() or z in "()":
            koniec_slowa()
        elif z == ",":
            koniec_slowa()
            dalej = True
        elif z == "=" and slowo and (slowo[0] == "$" or t[i + 1 : i + 2] in ("'", '"')):
            koniec_slowa()
        else:
            slowo = (slowo or "") + z
        i += 1
    koniec_slowa()
    return [*wynik, (znak, teraz)] if teraz else wynik


def _rozbij(x: str) -> list[str]:
    """Kilka argumentów w jednym napisie, jak zobaczy je program: spacja dzieli, chyba że w cudzysłowie."""
    return re.findall(r"(?:\"[^\"]*\"|[^\s\"]|\")+", x)


def _dla_ps(args: list[str]) -> tuple[list[str], bool]:
    args, i, pierwszy = list(args), 0, None
    while i < len(args):
        x = args[i]
        if _PRZELACZNIK.match(x):
            if re.search(r"\s", x):
                args[i : i + 1] = _rozbij(x)
            x = args[i].strip("\"'")
            if _PS_TEKST.fullmatch(x):
                wczesniej = [" ".join(args[pierwszy:i])] if pierwszy is not None else []
                return [*wczesniej, " ".join(args[i + 1 :])], False
            if _PS_KOD.fullmatch(x):
                return [], True
            if _PS_PLIK.fullmatch(x):
                return [f"& '{args[i + 1]}'"] if i + 1 < len(args) else [], False
            i += bool(_PS_WARTOSC.fullmatch(x))
        elif pierwszy is None:
            pierwszy = i
        i += 1
    return ([] if pierwszy is None else [" ".join(args[pierwszy:])]), False


def _dla_cmd(args: list[str], doslownie: bool) -> list[str]:
    for i, a in enumerate(args):
        x = a.lstrip(" \"'") if doslownie else a
        if not (m := _CMD_TEKST.match(x)):
            continue
        poczatek, reszta = x[m.end() :].strip(), args[i + 1 :]
        if not doslownie:  # argument ze spacją PowerShell podaje programowi w cudzysłowie
            reszta = [
                f'"{y}"' if (poczatek or j) and re.search(r"\s", y) and '"' not in y else y
                for j, y in enumerate(reszta)
            ]
        tekst = " ".join(x for x in (poczatek, *reszta) if x)
        return [tekst[1:-1] if len(tekst) > 1 and tekst[0] == tekst[-1] == '"' else tekst]
    return []


def _dla_sh(args: list[str]) -> list[str]:
    return next(([args[i + 1]] for i, x in enumerate(args[:-1]) if _SH_TEKST.fullmatch(x)), [])


def _dla_wsl(args: list[str]) -> list[str]:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in ("-e", "--exec", "--"):
            i += 1
            break
        i += 2 if args[i] in _WSL_WARTOSC else 1
    reszta = args[i:]
    if len(reszta) < 2:
        return reszta
    return [" ".join(shlex.quote(x) if re.search(r"[\s\"';&|<>()]", x) else x for x in reszta)]


def _dla_powloki(prog: str, args: list[str], doslownie: bool) -> tuple[list[tuple[str, str]], bool] | None:
    """Teksty, które ta powłoka wykona, i czy coś jest zakodowane. None: to nie powłoka."""
    if m := _CMD_SKLEJONE.fullmatch(prog):
        prog, args = m[1], [m[2], *args]
    if not (m := _POWLOKA.fullmatch(prog)):
        return None
    if m["ps"]:
        teksty, kod = _dla_ps(args)
        return [(PS, x) for x in teksty], kod
    if m["wsl"]:
        return [(SH, x) for x in _dla_wsl(args)], False
    if m["sh"]:
        return [(SH, x) for x in _dla_sh(args)], False
    return [(CMD, x) for x in _dla_cmd(args, doslownie)], False


def dla_okna_uruchamiania(t: str) -> str:
    """Win+R i pasek adresu nie znają `|`, `&` ani `;`: po nazwie PowerShella wszystko idzie do niego."""
    m = re.match(r"\s*(\"[^\"]*\"|\S+)\s+(.+)", t, re.S)
    if not m or not (p := _POWLOKA.fullmatch(m[1].strip('"'))) or p["ps"] is None:
        return ""
    return " ".join(_dla_ps(_rozbij(m[2]))[0])


def _slowa_cmd(k: str) -> list[_Slowo]:
    """Słowa jednego polecenia cmd tak, jak zobaczy je program: `\\"` to cudzysłów w środku argumentu."""
    slowa = re.findall(r"(?:\"(?:\\\"|[^\"])*\"|[^\s\"]|\")+", k)
    return [_Slowo(re.sub(r"(?<!\\)\"", "", x).replace('\\"', '"'), x[0] == '"', False, x) for x in slowa]


def _program_i_argumenty(sl: list[_Slowo]) -> tuple[str, list[str]]:
    """`Start-Process` i czynność zadania z harmonogramu: co uruchomi i z jakimi argumentami, w dowolnej kolejności."""
    zadanie = bool(_ZADANIE.fullmatch(sl[0].t))
    program, args = "", []
    kolejne, cel = 0, None
    for x in sl[1:]:
        if not x.napis and _O_PROCESIE.fullmatch(x.t):
            break
        if x.dalej:
            if cel == "args":
                args.append(x.t)
            continue
        if not x.napis and re.match(r"-[a-z]", x.t, re.I):
            nazwa, _, wartosc = x.t.partition(":")
            n = nazwa.casefold()
            if n.startswith("-a") and not n.startswith("-as"):
                cel = "args"
            elif (n.startswith("-exe") and zadanie) or (n.startswith(("-f", "-pat")) and not zadanie):
                cel = "program"
            else:
                cel = None if _SAME_SLOWA.fullmatch(n) else "inne"
            if not wartosc:
                continue
            x = _Slowo(wartosc, False, False)
        elif cel not in ("args", "program", "inne") or (cel == "inne" and x.napis and not program):
            cel = ("program", "args")[min(kolejne, 1)] if not program or kolejne else "args"
            kolejne += 1
        if cel == "program":
            program, cel = x.t, None
        elif cel == "args":
            args.append(x.t)
            cel = "args"
            continue
        else:
            cel = None
    return program, args


# --- cmd: jedno proste polecenie po drugim ---------------------------------------------------------------------------------
def _petla(m: re.Match, cialo: str) -> tuple[list[str], list[str]]:
    """Treść `for … do` dla każdej rzeczy z nawiasu i polecenia, które pętla sama wykonuje, żeby dostać listę."""
    zmienna = re.compile(rf"%{{1,2}}(?:~[a-z]*)?{re.escape(m['co'])}")
    rzeczy = [x.strip('"') for x in _rozbij(m["z"].replace(",", " ").replace(";", " "))]
    if re.match(r"/f\b", m["jak"], re.I):
        z = m["z"].strip()
        wykonuje = z[:1] in "'`" or "usebackq" in m["jak"].casefold()
        return [zmienna.sub(lambda _: "$?", cialo)], [z.strip("'`")] if wykonuje else []
    if re.match(r"/[rl]\b", m["jak"], re.I) or not rzeczy or len(rzeczy) > 10:
        rzeczy = ["$?"]
    return [zmienna.sub(lambda _, x=x: x, cialo) for x in rzeczy], []


def _polecenia_cmd(t: str, glebiej: int = 0) -> list[tuple[str, str]]:
    """Kolejne polecenia i znak przed każdym."""
    wynik: list[tuple[str, str]] = []
    if glebiej > 8:
        return [("", "$?")]
    znak, i, nawiasy = "", 0, 0
    while i < len(t):
        if t[i] in " \t\r\n@;,=&|" or (t[i] == ")" and nawiasy):
            znak = t[i] if t[i] in "&|\n" else znak
            nawiasy -= t[i] == ")"
            i += 1
        elif t[i] == "(":
            nawiasy += 1
            i += 1
        elif m := _DLA.match(t, i):
            ciala, listy = _petla(m, t[m.end() :])
            for x in (*listy, *ciala):
                wynik += _polecenia_cmd(x, glebiej + 1)
            return wynik
        elif (m := _JESLI.match(t, i) or _PRZED_POLECENIEM.match(t, i) or _START.match(t, i)) and m.end() > i:
            i = m.end()
        else:
            od, napis = i, False
            while i < len(t) and (napis or not (t[i] in "&|\n" or (t[i] == ")" and nawiasy))):
                if t[i] == '"' and (napis or '"' in t[i + 1 :]):
                    napis = not napis
                elif t[i] in "<>" and t[i + 1 : i + 2] == "&":  # 2>&1
                    i += 1
                i += 1
            wynik.append((znak, _porzadek(t[od:i].strip())))
            znak = ""
    return wynik


def _porzadek(k: str) -> str:
    """`del/s/q"x"` to samo co `del /s /q "x"`. Niezrozumiany początek nie zasłania kasowania, które stoi po nim."""
    if re.match(r"(?:if|for)\b", k, re.I) and (m := _KASUJE.search(k)):
        k = k[m.start() :]
    if m := re.match(
        r"((?:del|erase|rd|rmdir)(?:\.exe)?)((?:\s*/[a-z](?::[-\w]+)?(?=[\s/\"]|$))*)(?=[\s/\"]|$)", k, re.I
    ):
        return " ".join([m[1], *re.findall(r"/[a-z](?::[-\w]+)?", m[2], re.I), k[m.end() :].strip()]).strip()
    return k


# --- warstwa po warstwie ----------------------------------------------------------------------------------------------------
_SKRYPT = re.compile(r".+\.(?:(?P<ps>ps1)|bat|cmd)", re.I | re.S)
_IEX = re.compile(r"iex|invoke-expression", re.I)
MAKS_SKRYPT = 256 * 1024


def _z_pliku(sciezka: str) -> Warstwa | None:
    """Skrypt z dysku. Gdy go nie widać (powstanie dopiero w tym poleceniu, inny folder), nie ma czego oceniać."""
    if not (m := _SKRYPT.fullmatch(sciezka)):
        return None
    dom = str(Path.home()).replace("\\", "/")
    x = re.sub(
        r"^~(?=/)|\$\{?(?:env:userprofile|home)\}?(?!\w)|%userprofile%",
        lambda _: dom,
        sciezka.replace("\\", "/"),
        flags=re.I,
    )
    try:
        if x.startswith("//"):  # cudzy komputer w sieci: samo zajrzenie tam przedstawiałoby mu właściciela
            return None
        plik = Path.home() / x
        if not plik.is_file() or plik.stat().st_size > MAKS_SKRYPT:
            return None
        dane = plik.read_bytes()
    except (OSError, ValueError):
        return None
    kod = "utf-16" if dane[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    tekst = dane.decode(kod, "replace").replace("\r\n", "\n")
    if m["ps"]:
        return Warstwa(PS, odznacz(zaznacz(tekst, komentarze=False)), z_pliku=True)
    return Warstwa(CMD, re.sub(r"(?im)^[ \t@]*(?:rem\b|::|:\w).*$", "", tekst), z_pliku=True)


def _od_uruchomienia(sl: list[_Slowo]) -> list[_Slowo]:
    """Słowa od `Start-Process`, gdy nie stoi na początku: `$p = Start-Process git …`, `return (saps git …)`."""
    for i, x in enumerate(sl):
        if x.napis:
            continue
        if _POWLOKA.fullmatch(x.t):
            break
        if _URUCHAMIA_DALEJ.fullmatch(x.t):
            return [_Slowo(x.t.rpartition("=")[2], False, False), *sl[i + 1 :]]
        if x.t.casefold() == "start" and all(
            _PRZED_STARTEM.fullmatch(y.t) or [n.t for n in sl[j + 1 : j + 2]] == ["="] for j, y in enumerate(sl[:i])
        ):
            return sl[i:]
    return []


def _wlozone(znak: str, sl: list[_Slowo], przed: list[_Slowo], doslownie: bool) -> tuple[list[tuple[str, str]], bool]:
    """Teksty, które jedno polecenie poda powłoce, i czy czegoś z nich nie widać."""
    pisze = bool(_TYLKO_PISZE.fullmatch(sl[0].t))
    wynik: list[tuple[str, str]] = []
    if _URUCHAMIA.fullmatch(sl[0].t) or _ZADANIE.fullmatch(sl[0].t):
        prog, args = _program_i_argumenty(sl)
        args = [y for x in args for y in (_rozbij(x) if len(args) == 1 else [x])] if args else args
        bez = [x[1:-1] if len(x) > 1 and x[0] == x[-1] == '"' else x for x in args]
        if (co := _dla_powloki(prog, bez, doslownie)) is not None:
            return co
        if m := _SAME_ARGUMENTY.match(" ".join(args)):  # nie wiadomo, jaki to program, ale argumenty są dla powłoki
            return [(CMD if m["cmd"] else PS, " ".join(args)[m.end() :])], False
        if _SKRYPT.fullmatch(prog):
            return [(PS, "& " + " ".join("'{}'".format(x.replace("'", "''")) for x in (prog, *args)))], False
        if not prog or _ZADANIE.fullmatch(sl[0].t):
            return [], False
        # zwykły program (msiexec, winget, reg, git…): to samo polecenie, tylko podane w częściach
        return [(CMD, " ".join(f'"{x}"' if re.search(r"\s", x) and '"' not in x else x for x in (prog, *args)))], False
    if _IEX.fullmatch(sl[0].t) and all(x.napis for x in sl[1:]):
        return [(PS, " ".join(x.t for x in sl[1:]))], False
    if not pisze:
        if (dalej := _od_uruchomienia(sl)) and any(co := _wlozone(znak, dalej, przed, doslownie)):
            return co
        for i, x in enumerate(sl):
            if x.napis and i:
                continue
            surowe = doslownie and bool(re.search(r"cmd|comspec", x.t, re.I))
            co = _dla_powloki(x.t, [y.surowe or y.t if surowe else y.t for y in sl[i + 1 :]], doslownie)
            if co is None:
                continue
            if not co[0] and znak == "|" and i == 0:  # `… | cmd`: powłoka wykona to, co przyjdzie potokiem
                jezyk = CMD if _POWLOKA.fullmatch(x.t)["cmd"] else SH if _POWLOKA.fullmatch(x.t)["ps"] is None else PS
                tresc = przed[1:] if przed and _TYLKO_PISZE.fullmatch(przed[0].t) else przed
                widac = bool(przed) and (przed[0].napis or tresc is not przed)
                return [(jezyk, " ".join(y.t for y in tresc))] if widac else [], not widac
            return co
        wynik += [(CMD, x.t) for x in sl[1:] if x.napis and _CALE_POLECENIE.match(x.t)]
    return wynik, False


def _uruchamiany(znak: str, sl: list[_Slowo]) -> str:
    """Pierwsze słowo, czyli to, co polecenie uruchamia, bez `$wynik =` i kropki przed nazwą skryptu."""
    if sl[0].t.startswith("$") and not sl[0].napis:
        sl = sl[2:] if [x.t for x in sl[1:2]] == ["="] else sl[1:]
        znak = ""
    if sl and sl[0].t == ".":
        sl, znak = sl[1:], "&"
    return sl[0].t if sl and (znak == "&" or not sl[0].napis or sl[0].surowe) else ""


def warstwy(polecenie: str, prosty: Callable[[str], str], jezyk: str = PS) -> tuple[list[Warstwa], bool]:
    """Wszystko, co poza poleceniem PowerShella z wierzchu dostanie do wykonania jakaś powłoka, i czy części nie widać.

    `prosty` rozwija zmienne i zapis PowerShella (skutek_windows._prosty)."""
    wierzch = Warstwa(jezyk, polecenie)
    kolejka, wynik = [wierzch], []
    bylo: set[tuple[str, str]] = set()
    nie_widac = False
    while kolejka:
        w = kolejka.pop(0)
        if (w.jezyk, w.tekst.strip()) in bylo:
            continue
        if len(bylo) > MAKS_WARSTW:
            return wynik, True
        bylo.add((w.jezyk, w.tekst.strip()))
        if w is not wierzch or jezyk != PS:
            wynik.append(w)
        if w.jezyk == PS:
            t = prosty(zaznacz(w.tekst, komentarze=False))
            polecenia = _slowa(t)
            if (x := wstawki(t)).strip():
                kolejka.append(Warstwa(PS, x, z_pliku=w.z_pliku, z_napisu=True))
        elif w.jezyk == CMD:
            t = re.sub(r"\^(\r?\n)?(.?)", r"\2", w.tekst)
            pary = [(z, k) for z, k in _polecenia_cmd(t) if k]
            w.polecenia = [k for _, k in pary]
            if not w.z_pliku:
                nie_widac |= any(
                    re.match(r"\"?\$\?", k) or (_Z_ZMIENNEJ.match(k) and not _POWLOKA.match(k)) for _, k in pary
                )
            polecenia = [(z, _slowa_cmd(k)) for z, k in pary]
        else:
            polecenia = [(z, [_Slowo(x, False, False) for x in sl]) for sl, z in _czesci(w.tekst)]
        przed: list[_Slowo] = []
        for z, sl in polecenia:
            if not sl:
                continue
            teksty, brak = _wlozone(z, sl, przed, w.jezyk != PS)
            nie_widac |= brak and not w.z_pliku
            kolejka += [Warstwa(j, x, z_pliku=w.z_pliku) for j, x in teksty if x.strip()]
            if w.jezyk != SH and (plik := _z_pliku(_uruchamiany(z, sl))):
                kolejka.append(plik)
            przed = sl
    return wynik, nie_widac
