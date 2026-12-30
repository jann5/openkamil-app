"""Skrypt, który polecenie uruchamia z pliku: jego treść przechodzi tę samą ocenę co polecenie wpisane wprost.

Czego nie da się przeczytać (za duży plik, program po kompilacji, nazwa ze zmiennej, plik, którego jeszcze nie ma), o tym
ten moduł milczy: to nie jest powód do pytania. Zainstalowanych programów i ich katalogów nie czyta. Odcisk treści pilnuje,
żeby uruchomił się ten sam plik, który został oceniony.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from openkamil.pamiec import BladPamieci

MAX_PLIK = 512_000
SH, PYTHON, JS, INNY = "sh", "python", "js", "inny"

_JEZYKI = {
    **dict.fromkeys("sh bash zsh dash ksh source .".split(), SH),
    **dict.fromkeys("python python3 py pythonw pypy pypy3".split(), PYTHON),
    **dict.fromkeys("node nodejs deno bun tsx ts-node".split(), JS),
    **dict.fromkeys("ruby perl php osascript".split(), INNY),
}
# Opcje, po których stoi wartość, a nie plik skryptu.
_Z_WARTOSCIA = {
    SH: re.compile(r"[-+]\w*[oO]|--rcfile|--init-file"),
    PYTHON: re.compile(r"-[WXQ]|--check-hash-based-pycs"),
    JS: re.compile(
        r"-[rC]|--(?:require|import|loader|experimental-loader|conditions|env-file|config|tsconfig|project)"
    ),
    INNY: re.compile(r"-[Il]"),
}
_BEZ_PLIKU = {  # kod stoi w poleceniu albo to moduł
    # „-n” tylko sprawdza składnię; „-norc” i „-login” bash przyjmuje też z jedną kreską
    SH: re.compile(r"-(?!(?:norc|noprofile|noediting|login|rcfile|restricted)$)\w*[cn]\w*"),
    PYTHON: re.compile(r"-\w*[cm]"),
    JS: re.compile(r"-[ep]+|--(?:eval|print|check|test)|-c"),
    INNY: re.compile(r"-\w*[eErR]"),
}
_PODPOLECENIA = frozenset("run exec".split())  # „uv run x.py”, „deno run x.ts”
_PRZEZ = frozenset("uv poetry pipenv hatch pdm rye".split())
# Skrypty zainstalowanych programów (brew, npm, venv) to nie skrypt tego zadania.
_ZAINSTALOWANE = re.compile(
    r"^/(?:usr|bin|sbin|opt|nix|System|Library|Applications)/|/(?:node_modules|site-packages|\.?venv|\.cargo|\.nvm|\.pyenv|"
    r"\.rbenv|\.asdf|\.volta|\.bun|\.deno|\.local/(?:bin|share|pipx)|Cellar|Library/(?:Python|Application Support))/"
)
_ROZSZERZENIA = {
    ".sh": SH, ".bash": SH, ".zsh": SH, ".command": SH, ".py": PYTHON, ".js": JS, ".mjs": JS, ".cjs": JS, ".ts": JS,
}  # fmt: skip


@dataclass(frozen=True)
class Skrypt:
    plik: Path | None  # None: skrypt stoi w samym poleceniu
    jezyk: str
    tresc: str
    argumenty: tuple[str, ...] = ()


def odcisk(tresc: str | None) -> str:
    """„”: przy ocenie nie było czego czytać. Gdy skrypt pojawi się, zanim człowiek kliknie, też nie ruszy bez oceny."""
    return "" if tresc is None else hashlib.sha256(tresc.encode("utf-8", "surrogateescape")).hexdigest()


def czytaj(plik: Path) -> str | None:
    """Tekst skryptu albo None, gdy nie ma czego ocenić."""
    try:
        if not plik.is_file() or plik.stat().st_size > MAX_PLIK:
            return None
        dane = plik.read_bytes()
    except (OSError, ValueError):
        return None
    if dane[:2] in (b"\xff\xfe", b"\xfe\xff"):  # tak zapisuje Notatnik i starszy PowerShell
        tekst = dane.decode("utf-16", "replace")
    elif b"\0" in dane[:4096]:
        return None
    else:
        tekst = dane.decode("utf-8", "surrogateescape").removeprefix("\ufeff")
    return tekst.replace("\r\n", "\n")


def ten_sam(odciski: Mapping[str, str]) -> Path | None:
    """Pierwszy plik, którego treść jest już inna niż w chwili oceny. None: wszystkie bez zmian."""
    for sciezka, byl in odciski.items():
        if odcisk(czytaj(Path(sciezka))) != byl:
            return Path(sciezka)
    return None


def pilnuj(odciski: Mapping[str, str] | None) -> None:
    """Tuż przed uruchomieniem: skrypt podmieniony po ocenie (na przykład gdy karta czekała) nie rusza."""
    if odciski and (plik := ten_sam(odciski)):
        raise BladPamieci(
            f"plik {plik.name} zmienił się po ocenie polecenia; nic nie uruchomiłem. Wywołaj to samo polecenie jeszcze raz"
        )


def _jezyk(prog: str) -> str | None:
    return _JEZYKI.get(re.sub(r"(?<=[a-z])\d[\d.]*$", "", prog)) or _JEZYKI.get(prog)


def _po_naglowku(plik: Path, tresc: str) -> str:
    if m := re.match(r"#!\s*(\S+)(?:\s+(?:-S\s+)?(\S+))?", tresc):
        prog = m[2] if m[1].endswith("/env") and m[2] else m[1]
        return _jezyk(prog.rsplit("/", 1)[-1]) or INNY
    return _ROZSZERZENIA.get(plik.suffix.casefold(), SH)


def _slowa(sl: list[str]) -> tuple[list[str], str]:
    """Słowa bez przekierowań i plik podany po „<”."""
    wynik, wejscie, i = [], "", 0
    while i < len(sl):
        if re.fullmatch(r"[<>&]+", sl[i]):
            if sl[i] == "<":
                wejscie = "".join(sl[i + 1 : i + 2])
            i += 2
        else:
            wynik.append(sl[i])
            i += 1
    return wynik, wejscie


def nazwany(sl: list[str], potok: list[list[str]]) -> tuple[str, str | None, tuple[str, ...]] | None:
    """Plik, który to polecenie uruchomi, język („None”: mówi go sam plik) i argumenty skryptu."""
    sl, wejscie = _slowa(sl)
    if not sl:
        return None
    prog = sl[0].rsplit("/", 1)[-1]
    if prog in _PRZEZ and sl[1:2] == ["run"]:
        sl = sl[2:]
        while sl and sl[0].startswith("-"):
            sl = sl[2 if sl[0] in ("--with", "--python", "-p", "--extra", "--group") else 1 :]
        if not sl:
            return None
        if sl[0].endswith(".py"):
            sl = ["python3", *sl]
        prog = sl[0].rsplit("/", 1)[-1]
    jezyk = _jezyk(prog)
    if jezyk is None:
        return (sl[0], None, tuple(sl[1:])) if "/" in sl[0] else None
    reszta, stdin = sl[1:], False
    if prog in ("deno", "bun") and reszta[:1] and reszta[0] in _PODPOLECENIA:
        reszta = reszta[1:]
    while reszta:
        x = reszta[0]
        if x == "--":
            reszta = reszta[1:]
            break
        if x == "-" or (jezyk == SH and re.fullmatch(r"-\w*s", x)):
            reszta, stdin = reszta[1:], True
            break
        if not re.match(r"[-+].", x):
            break
        if _BEZ_PLIKU[jezyk].fullmatch(x) and prog not in ("source", "."):
            return None
        reszta = reszta[2 if _Z_WARTOSCIA[jezyk].fullmatch(x) else 1 :]
    if reszta and not stdin:
        return reszta[0], jezyk, tuple(reszta[1:])
    if wejscie:
        return wejscie, jezyk, tuple(reszta)
    # „cat x.sh | sh”: skrypt idzie potokiem
    if len(potok) == 1 and potok[0][0].rsplit("/", 1)[-1] == "cat":
        pliki = [x for x in _slowa(potok[0])[0][1:] if not x.startswith("-")]
        if len(pliki) == 1:
            return pliki[0], jezyk, tuple(reszta)
    return None


Gdzie = Callable[[Path | None, str], Path | None]  # jak z nazwy zrobić pełną ścieżkę


class Pisane:
    """Pliki, które samo polecenie zapisuje, zanim któryś uruchomi: „echo … > x.sh; sh x.sh”. Na dysku leży jeszcze stara
    treść, więc liczy się ta z polecenia. None: zapisuje, ale nie widać co."""

    def __init__(self, gdzie: Gdzie, teksty: Mapping[str, str] = MappingProxyType({})) -> None:
        self.gdzie, self.teksty = gdzie, teksty  # `teksty`: „cat > plik <<KONIEC”
        self.tresci: dict[str, str | None] = {}
        self.odciski: dict[str, str] = {}  # skąd na dysku pochodzi to, co zostało ocenione

    def tresc(self, plik: Path) -> str | None:
        klucz = os.path.normpath(plik)
        if klucz in self.tresci:
            return self.tresci[klucz]
        t = czytaj(plik)
        self.odciski[klucz] = odcisk(t)
        return t

    def _zapisz(self, folder: Path | None, nazwa: str, tresc: str | None, dopisuje: bool = False) -> None:
        if (plik := self.gdzie(folder, nazwa)) is None:
            return
        if dopisuje and tresc is not None and (przed := self.tresc(plik)) is not None:
            tresc = przed + tresc
        self.tresci[os.path.normpath(plik)] = tresc

    def poznaj(self, sl: list[str], potok: list[list[str]], folder: Path | None) -> None:
        prog = sl[0].rsplit("/", 1)[-1]
        a = [x for x in _slowa(sl)[0][1:] if not x.startswith("-")]
        for i, x in enumerate(sl[:-1]):
            if re.fullmatch(r"&?>{1,2}[|&]?", x) and not re.fullmatch(r"/dev/\w+|\d", cel := sl[i + 1]):
                tresc = self.teksty.get(cel) if cel in self.teksty else z_echa(sl)
                if tresc is None and prog == "cat" and len(a) == 1 and (plik := self.gdzie(folder, a[0])):
                    tresc = self.tresc(plik)
                self._zapisz(folder, cel, tresc, ">>" in x)
        if prog == "tee":
            for x in a:
                tresc = self.teksty.get(x, z_echa(potok[-1]) if potok else None)
                self._zapisz(folder, x, tresc, "-a" in sl)
        elif prog in ("cp", "gcp", "mv", "gmv", "ln", "install") and len(a) == 2:
            skad, dokad = self.gdzie(folder, a[0]), self.gdzie(folder, a[1])
            if skad and dokad and not skad.is_dir():
                self._zapisz(None, str(dokad / skad.name if dokad.is_dir() else dokad), self.tresc(skad))
        elif prog in ("sed", "gsed", "perl", "ruby") and any(re.match(r"-\w*i|--in-place", x) for x in sl[1:]):
            for x in a:
                self._zapisz(folder, x, None)


def _inne_wywolania(sl: list[str]) -> list[str]:
    """„find … -exec sh x.sh {} ;” i „open x.command” też uruchamiają skrypt."""
    prog = sl[0].rsplit("/", 1)[-1]
    if prog == "find" and (nr := next((i for i, x in enumerate(sl) if re.fullmatch(r"-(?:exec|ok)(?:dir)?", x)), 0)):
        w = [x if x != "{}" else "$?" for x in sl[nr + 1 :]]
        return w[: next((i for i, x in enumerate(w) if x in (";", "+", "\\;")), len(w))] or sl
    if prog == "open" and (plik := next((x for x in sl[1:] if x.endswith((".command", ".sh"))), "")):
        return ["sh", plik] if plik.endswith(".command") or {"Terminal", "iTerm"} & {*sl} else sl
    return sl


def uruchamiany(
    sl: list[str], folder: Path | None, potok: list[list[str]], pisane: Pisane, swoj: Callable[[Path], bool]
) -> Skrypt | None:
    """Skrypt, który uruchamia to jedno polecenie. `swoj`: czy plik powstał w tym zadaniu; takiego nie chroni to, że leży
    w folderze programów."""
    sl = _inne_wywolania(sl)
    if (n := nazwany(sl, potok)) is None:
        jezyk = _jezyk(sl[0].rsplit("/", 1)[-1])
        # „echo '…' | sh”
        if jezyk and potok and all(x.startswith("-") for x in sl[1:]) and (t := z_echa(potok[-1])) is not None:
            return Skrypt(None, jezyk, t)
        return None
    nazwa, jezyk, argumenty = n
    if (plik := pisane.gdzie(folder, nazwa)) is None:
        return None
    klucz = os.path.normpath(plik)
    if klucz not in pisane.tresci and any(map(_ZAINSTALOWANE.search, (str(plik), os.path.realpath(plik)))):
        if not swoj(plik):
            return None
    if (tresc := pisane.tresc(plik)) is None:
        return None
    return Skrypt(plik, jezyk or _po_naglowku(plik, tresc), tresc, argumenty)


_TEKST_DO_PLIKU = re.compile(r"(?:>>?|\btee\b(?:[ \t]+-a)?)[ \t]*[\"']?([^\s\"';&|<>]+)")


def z_tekstow(teksty: list[Tekst]) -> dict[str, str]:
    """Co „cat > plik <<KONIEC” zapisze i gdzie."""
    return {c[1]: x.tresc for x in teksty if (c := _TEKST_DO_PLIKU.search(x.wiersz))}


def z_echa(sl: list[str]) -> str | None:
    """Co wypisze „echo …” albo „printf …”: skrypt, który polecenie pisze samo i zaraz uruchamia."""
    slowa = _slowa(sl)[0]
    prog = slowa[0].rsplit("/", 1)[-1] if slowa else ""
    if prog not in ("echo", "printf"):
        return None
    a = slowa[1:]
    while a and re.fullmatch(r"-[neE]+|--", a[0]):
        a = a[1:]
    if prog == "printf" and a:
        if "%" in a[0]:
            wzor, wart = a[0], list(a[1:])
            a = [
                re.sub(r"%(?:%|[-\d.]*[a-zA-Z])", lambda m: "%" if m[0] == "%%" else wart.pop(0) if wart else "", wzor)
            ]
            a += wart
    return " ".join(a).replace("\\n", "\n").replace("\\t", "\t")


# --- treść skryptu powłoki --------------------------------------------------------------------------------------------
_POCZATEK_TEKSTU = re.compile(r"<<(-?)[ \t]*((?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s;&|<>()'\"\\`])+)")


class Tekst(NamedTuple):
    """To, co stoi po „<<KONIEC”: dane dla programu, nie polecenia, o ile tym programem nie jest powłoka."""

    tresc: str
    wiersz: str  # polecenie, które go czyta
    wykonuje: bool  # „<<K”: powłoka uruchomi „$(…)” ze środka; „<<'K'”: nie


class _Odczyt(NamedTuple):
    bez: str  # bez komentarzy
    bez_tekstow: str  # i bez tekstów po „<<”
    teksty: list[Tekst]
    caly: bool  # wszystko, co otwarte, ma swój koniec
    niepewny: bool  # przy którymś „#” nie wiadomo, czy to komentarz


_PRZED_KOMENTARZEM = frozenset(" \t\n;&|")
# „(” w tym miejscu otwiera polecenia; gdzie indziej to wzór („^(#|$)”, „*(#q)”) albo lista i „#” do niego należy
_TU_POLECENIE = re.compile(r"(?:^|(?<!\\)[;&|\n(]|(?:^|[\s;&|(])(?:then|do|else|elif|if|while|until|time|!|\{))[ \t]*$")

_WARUNEK = re.compile(r"\[\[\s")


def zlacz(t: str) -> str:
    """Wiersze połączone „\\” na końcu. Wołać po `bez_komentarzy`: komentarza taki znak nie przedłuża."""

    def razem(m: re.Match[str]) -> str:
        if len(m[1]) % 2 == 0:  # „a\\\\” na końcu to zwykły ukośnik, a następny wiersz jest osobnym poleceniem
            return m[0]
        w_slowie = m.start() and not t[m.start() - 1].isspace() and not t[m.end() : m.end() + 1].isspace()
        return m[1][:-1] + ("" if w_slowie else " ")

    return re.sub(r"(\\+)\n", razem, t)


def bez_komentarzy(t: str) -> tuple[str, bool]:
    """Polecenie albo skrypt powłoki bez komentarzy i czy wszystko, co otwarte, ma swój koniec."""
    o = _czytaj(t)
    return o.bez, o.caly


def z_tekstami(t: str) -> tuple[str, list[Tekst], bool]:
    """Same polecenia, bez komentarzy i tekstów po „<<”; te teksty osobno; czy wszystko, co otwarte, ma swój koniec."""
    o = _czytaj(t)
    return zlacz(o.bez_tekstow), o.teksty, o.caly


def drugi_odczyt(t: str) -> str | None:
    """To samo, gdy przy którymś „#” nie ma pewności, czy to komentarz: z tym znakiem jako zwykłą literą.

    Bash i zsh czytają takie miejsca różnie, a niżej jest tylko przybliżenie ich składni. Oceniać trzeba oba odczyty:
    zły domysł nie może schować polecenia, które powłoka jednak wykona."""
    return _czytaj(t, zostaw=True).bez if _czytaj(t).niepewny else None


def _czytaj(t: str, zostaw: bool = False) -> _Odczyt:
    """`zostaw`: wątpliwy „#” nie zaczyna komentarza, tylko staje się „\\#”.

    „don't” w komentarzu popsułoby podział na słowa: reszta polecenia wyglądałaby jak napis. Tekst po „<<” zostaje, a „#”
    jest komentarzem tylko tam, gdzie powłoka czyta polecenia, także w „"$( … )"”."""
    wynik: list[str] = []
    gdzie = [
        ""
    ]  # co jest otwarte: „"”, „`”, „(”, „((”, „{” (w środku „${…}”), „$[”, „[[”, „wzor” (nawias, który nie jest poleceniem)
    podpowloki: list[int] = []  # które z otwartych „(” to osobne polecenia, a nie „$(”
    czeka: list[tuple[str, bool, bool, int]] = []
    teksty: list[Tekst] = []
    puste: set[int] = set()  # które kawałki wyniku to „<<KONIEC” i treść po nim
    niepewny = False

    def odczyt(caly: bool) -> _Odczyt:
        bez_tekstow = "".join(x for nr, x in enumerate(wynik) if nr not in puste)
        return _Odczyt("".join(wynik), bez_tekstow, teksty, caly, niepewny)

    i, n = 0, len(t)
    slowo_od = 0  # tu może zacząć się słowo, więc i komentarz; w „$(x)#a”, „\\ #a” i „^(#|$)” kratka jest częścią słowa
    while i < n:
        z, tu = t[i], gdzie[-1]
        polecenie = tu in ("", "(", "`", "wzor")
        poczatek = False  # czy zaraz za tym znakiem może zacząć się słowo
        ile = 1
        if z == "\\":
            ile = 2
            poczatek = i == slowo_od and t.startswith("\\\n", i)
        elif z == "'" and tu != '"' and not (tu == "{" and '"' in gdzie):
            if t[i - 1 : i] == "$":  # w „$'it\'s'” apostrof ze środka nie kończy napisu
                m = re.compile(r"'((?:[^'\\]|\\.)*)'", re.S).match(t, i)
                if m:
                    wynik.append("'" + m[1].replace("\\'", "'\"'\"'") + "'")
                    i = m.end()
                    continue
            k = t.find("'", i + 1)
            if k < 0:
                wynik.append(t[i:])
                return odczyt(False)
            ile = k + 1 - i
        elif tu in ("", "(", "`") and i == slowo_od and _WARUNEK.match(t, i):
            ile = 2
            gdzie.append("[[")  # w warunku „|”, „(” i „#” należą do wzoru: „[[ $l =~ ^(//|#) ]]”
        elif tu == "[[" and t.startswith("]]", i) and t[i - 1].isspace():
            ile = 2
            gdzie.pop()
        elif z == '"':
            if tu == '"':
                gdzie.pop()
            else:
                gdzie.append('"')
        elif z == "`":
            if tu == "`":
                gdzie.pop()
            elif "`" not in gdzie:
                gdzie.append("`")
                poczatek = True
        elif t.startswith("$((", i) or (polecenie and t.startswith("((", i)):
            ile = 3 if z == "$" else 2
            gdzie.append("((")
        elif polecenie and re.compile(r"\$\[[^\]\n]*\]").match(t, i):  # dawne „$((…))”
            ile = 2
            gdzie.append("$[")
        elif tu == "$[" and z == "]":
            gdzie.pop()
        elif t.startswith(("$(", "${"), i):
            ile = 2
            gdzie.append(t[i + 1])
            poczatek = t[i + 1] == "("
        elif tu == "((" and z == ")" and t.startswith("))", i):
            ile = 2
            gdzie.pop()
        elif z == "(" and tu not in ('"', "{", "[["):
            poczatek = tu not in ("wzor", "((", "$[") and bool(_TU_POLECENIE.search(t, max(0, i - 40), i))
            gdzie.append("(" if poczatek else "wzor")
            podpowloki.append(len(gdzie)) if poczatek else None
        elif (z == ")" and tu in ("(", "wzor")) or (z == "}" and tu == "{"):
            if podpowloki[-1:] == [len(gdzie)]:  # „(…)# komentarz”, ale „$(…)#to-samo-słowo”
                podpowloki.pop()
                poczatek = True
            gdzie.pop()
        elif polecenie and z == "#" and i == slowo_od:
            k = re.compile(r"[\n`]" if "`" in gdzie else r"\n").search(t, i)  # „`” kończy też komentarz w środku
            koniec = k.start() if k else n
            po_odstepie = not i or (t[i - 1] in " \t\n" and t[i - 2 : i] != "\\\n")
            zamyka = (
                len(gdzie) > 1 and ")" in t[i:koniec]
            )  # „$(a #b)”: dla jednej powłoki to komentarz, dla drugiej nie
            if not po_odstepie or zamyka or not all(x in ("", "(") for x in gdzie):
                niepewny = True
                if zostaw:
                    wynik.append("\\#")
                    i += 1
                    continue
            i = slowo_od = koniec
            continue
        elif polecenie and z == "<" and not t.startswith("<<<", i) and t[i - 1 : i] != "<":
            if m := _POCZATEK_TEKSTU.match(t, i):
                haslo = re.sub(r"'([^']*)'|\"([^\"]*)\"|\\(.)", lambda x: x[1] or x[2] or x[3] or "", m[2])
                czeka.append((haslo, bool(m[1]), haslo == m[2], len(wynik)))
                puste.add(len(wynik))
                ile = len(m[0])
        elif z == "\n" and czeka:
            for haslo, wciete, wykonuje, nr in czeka:
                k = re.compile(rf"\n{'[ \t]*' if wciete else ''}{re.escape(haslo)}(?=\n|$)").search(t, i)
                tresc = t[i + 1 : k.start() if k else n]
                przed = "".join(wynik[max(0, nr - 200) : nr]).rpartition("\n")[2].rpartition(";")[2]
                po = "".join(x for y, x in enumerate(wynik[nr + 1 :], nr + 1) if y not in puste)
                teksty.append(Tekst(zlacz(tresc) if wykonuje else tresc, f"{przed} {po}", wykonuje))
                puste.add(len(wynik))
                wynik.append(t[i : k.end() if k else n])
                i = k.end() if k else n
            slowo_od = i
            czeka = []
            continue
        wynik.append(t[i : i + ile])
        i += ile
        if poczatek or z in (_PRZED_KOMENTARZEM if tu != "wzor" else " \t\n"):  # „*(a|#b)”
            slowo_od = i
    return odczyt(len(gdzie) == 1)


_BEZPIECZNE = re.compile(r"[\w/.,:=+@%~ *?-]*")  # nic, co w środku cudzysłowu znaczyłoby coś dla powłoki
_FOLDER_SKRYPTU = re.compile(
    r"\$\(\s*cd\s+(?:-P\s+)?(?:--\s+)?\"?@KATALOG@\"?\s*(?:>\s*/dev/null\s*(?:2>&1\s*)?)?(?:&&|;)\s*pwd(?:\s+-P)?\s*\)"
)
_DIRNAME = re.compile(
    r"\$\(\s*dirname\s+(?:--\s+)?\"?(?:\$0|\$\{0\}|\$\{?BASH_SOURCE(?:\[0\])?\}?|\$\{BASH_SOURCE\[0\]:-\$0\}|\$\{\(%\):-%[xN]\})\"?\s*\)"
    r"|\$\{0%/\*\}|\$\{0:[aA]:h\}|\$0:[aA]:h|\$\{BASH_SOURCE\[0\]%/\*\}"
)
_INNE_ARGUMENTY = re.compile(r"\bshift\b|\bset\s+--|\bfunction\s+\w|[\w-]\s*\(\s*\)")


def teksty_powloki(s: Skrypt) -> list[str]:
    """Skrypt jako polecenie: bez komentarzy, z podstawionym własnym folderem i argumentami. Dwa, gdy są dwa odczyty."""
    return [_z_argumentami(s, t) for t in (bez_komentarzy(s.tresc)[0], drugi_odczyt(s.tresc)) if t is not None]


def _z_argumentami(s: Skrypt, t: str) -> str:
    katalog = str(s.plik.parent) if s.plik else " "
    if _BEZPIECZNE.fullmatch(katalog) and " " not in katalog:
        t = _FOLDER_SKRYPTU.sub(lambda _: katalog, _DIRNAME.sub("@KATALOG@", t)).replace("@KATALOG@", katalog)
    if _INNE_ARGUMENTY.search(t) or not all(map(_BEZPIECZNE.fullmatch, s.argumenty)):
        return t
    a = s.argumenty

    def ktory(m: re.Match[str]) -> str:
        nr = int(m["nr"] or m["goly"])
        if nr > len(a):
            return m["inaczej"] or "" if m["nr"] else ""
        return a[nr - 1]

    t = re.sub(r'"\$(?:[@*]|\{[@*]\})"', lambda _: " ".join(f'"{x}"' for x in a), t)
    t = re.sub(r"\$(?:[@*]|\{[@*]\})", lambda _: " ".join(a), t)
    return re.sub(r"\$(?:\{(?P<nr>[1-9]\d*)(?::?[-?](?P<inaczej>[^{}$`]*))?\}|(?P<goly>[1-9]))", ktory, t)
