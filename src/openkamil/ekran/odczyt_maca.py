"""Polecenia, które tylko czytają stan Maca: Kamil uruchamia je bez karty, bo nie ma o co pytać.

Człowiek, który pisze „nie działa mi drukarka” albo „komputer zwalnia”, chce wyniku, a nie zgody na sprawdzenie. Każdy
program na liście ma własną regułę argumentów, bo ten sam program często umie też coś zmienić. Kilka odczytów można
połączyć (`;`, `&&`, `||`), a wynik odczytu przesiać przez `|`. Wszystko inne, także przekierowania, zmienne, polecenia w
nawiasach i program podany ze ścieżką, zostaje na karcie. Nie ma tu programów, które czytają treść plików, hasła albo
wysyłają coś na podany adres.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable

_NIEPROSTE = re.compile(r"[<>`$\\\n\r(){}*?\[\]~]")  # przekierowania, zmienne, podstawienia, wzorce nazw
_LACZNIKI = {";", "&&", "||", "|"}
_Regula = Callable[[list[str]], bool]


def _bez_argumentow(arg: list[str]) -> bool:
    return not arg


def _pierwszy(*dozwolone: str, najwyzej: int = 9) -> _Regula:
    """Podpolecenie z listy i najwyżej tyle zwykłych argumentów za nim (bez dalszych przełączników)."""
    return lambda arg: (
        arg[:1] != [] and arg[0] in dozwolone and len(arg) <= najwyzej + 1 and not any(x[0:1] == "-" for x in arg[1:])
    )


def _wzory(*wzory: str) -> _Regula:
    """Każdy argument pasuje do któregoś wzoru."""
    r = re.compile("|".join(f"(?:{w})" for w in wzory))
    return lambda arg: all(r.fullmatch(x) for x in arg)


_KOLUMNA = "(?:pid|ppid|user|[%p]cpu|[%p]mem|rss|time|etime|comm)=?"
_ODCZYT: dict[str, _Regula] = {
    # system, pamięć, dysk, bateria
    **dict.fromkeys(("uptime", "sw_vers", "df", "uname", "vm_stat", "whoami", "system_profiler"), lambda _: True),
    "date": lambda arg: all(x.startswith("+") for x in arg),
    "hostname": _bez_argumentow,
    "arch": _bez_argumentow,  # z argumentami uruchamia inny program
    "pmset": lambda arg: arg[:1] == ["-g"] and len(arg) <= 2,
    "scutil": lambda arg: arg[:1] == ["--get"],
    "sysctl": lambda arg: bool(arg) and not any("=" in x or x.startswith(("-w", "-f")) for x in arg),
    # bez „e” i „-E”: pokazują zmienne programów, a w nich bywają hasła
    "ps": _wzory("-[axuAeflcmrj]*o?", "[axuclmrj]+", f"{_KOLUMNA}(,{_KOLUMNA})*"),
    "top": lambda arg: "-l" in arg and _wzory("-l", "-n", "-o", "-s", r"\d{1,2}", "cpu", "mem")(arg),
    "diskutil": _pierwszy("list", "info", "activity", najwyzej=1),
    "tmutil": _pierwszy("status", "latestbackup", "listbackups", "destinationinfo", najwyzej=0),
    "softwareupdate": lambda arg: arg in (["-l"], ["--list"], ["--history"]),
    # drukarki i sieć
    "lpstat": _wzory("-[acdeloprstuvW]", "completed", "not-completed", r"\w[\w.@-]*"),  # bez -h: inny serwer
    "ippfind": _wzory("-T", r"\d{1,2}", "-l", "--ls", "-s", "--print-name", r"_[a-z-]+\._tcp(,_[a-z-]+)*"),
    "networksetup": lambda arg: bool(arg) and bool(re.match(r"-(get|list|show)", arg[0])),
    "ifconfig": lambda arg: arg in ([], ["-a"], ["-l"]) or (len(arg) == 1 and re.fullmatch(r"[a-z]+\d+", arg[0])),
    "netstat": _wzory("-[anrilsb]+", r"-[fp]", "inet6?", "tcp", "udp"),
    "echo": lambda _: True,
}
# Po `|`: przesiewają to, co dostaną, i nie otwierają plików ani niczego nie zapisują.
_SITO: dict[str, _Regula] = {
    "grep": lambda arg: len([x for x in arg if not x.startswith("-")]) == 1 and _wzory("-[ivcEFnowq]+", "[^-].*")(arg),
    "head": _wzory("-n", r"-?\d+", r"-n\d+"),
    "tail": _wzory("-n", r"[-+]?\d+", r"-n\d+"),
    "wc": _wzory("-[lwcm]+"),
    "sort": _wzory("-[nrufhb]*k?", r"-?k?\d+(,\d+)?[nr]*"),
    "cut": _wzory(r"-[cf][\d,-]+", "-d.", "-[cfd]", r"[\d,-]+"),
}


def _jedno(slowa: list[str], po_rurze: bool) -> bool:
    regula = (_SITO if po_rurze else _ODCZYT).get(slowa[0]) if slowa else None
    return regula is not None and bool(regula(slowa[1:]))


def tylko_odczyt(polecenie: str) -> bool:
    """Czy całe polecenie to same odczyty z listy. Program bez ścieżki, żeby nikt nie podstawił pliku o tej nazwie."""
    if not polecenie.strip() or _NIEPROSTE.search(polecenie):
        return False
    czytnik = shlex.shlex(polecenie, posix=True, punctuation_chars=True)
    czytnik.whitespace_split = True  # inaczej przecinek i „%” dzielą słowa
    czytnik.commenters = ""
    try:
        slowa = list(czytnik)
    except ValueError:  # niedomknięty cudzysłów
        return False
    if slowa and slowa[-1] == ";":
        slowa.pop()
    czesc: list[str] = []
    po_rurze = False
    for s in [*slowa, ";"]:
        if set(s) <= set("();<>|&") and s:
            if s not in _LACZNIKI or not _jedno(czesc, po_rurze):
                return False
            czesc, po_rurze = [], s == "|"
        else:
            czesc.append(s)
    return True
