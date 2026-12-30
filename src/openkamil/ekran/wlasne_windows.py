"""Czy to, co polecenie chce skasować na Windowsie, na pewno zrobiło samo to zadanie. Tylko wtedy znika bez pytania.

Każda wątpliwość znaczy „nie wiadomo”, czyli kartę: zegar Windowsa idzie skokami co ok. 16 ms, przeniesiony plik zachowuje
swoje daty, ale folder nad nim jest już nowy, a odłączony dysk albo udział wygląda z bliska tak, jakby pliku nie było.
Dokument człowieka zapisany od nowa (nowy plik podmienia stary) ma świeże daty, więc nazwy starych rzeczy z miejsc,
których dotyka polecenie, zapamiętujemy, zanim ono ruszy.
"""

from __future__ import annotations

import itertools
import ntpath
import os
import re
import stat as st_
import time
from datetime import datetime
from pathlib import Path

from openkamil import dysk_windows
from openkamil.ekran.skutek_polecenia import _ODTWARZALNE

ZAPAS_S = (
    1.0  # tyle najmniej po starcie zadania musi powstać rzecz, żeby na pewno była jego; Kamil i tak startuje dłużej
)
MAX_RZECZY = 20_000  # tyle najwyżej oglądamy w kasowanym folderze
MAX_SCIEZKA = 240  # dłuższej ścieżki Windows może nie znaleźć, choć plik jest
MAX_ZADAN = 100  # dla tylu ostatnich zadań pamiętamy, co było na dysku przed nimi
MAX_FOLDEROW = 50  # do tylu folderów z jednego polecenia zaglądamy
_NIE_MA = (None, 2, 3)  # nie ma pliku albo folderu; inne kody („nie ma serwera”, „zła nazwa”) o pliku nic nie mówią
_LACZE = 0x20000000  # znacznik „to tylko nazwa innego miejsca”: łącze albo punkt montowania, ale nie plik z OneDrive
_PEWNE_DYSKI = (3, 6)  # wbudowany i RAM-dysk; sieciowy, wymienny i odłączony nie

# Po takim poleceniu pod nową nazwą może leżeć stara rzecz człowieka: przeniesiona, podłączona albo tylko dowiązana.
STARE_POD_NOWA_NAZWA = re.compile(
    r"(?<![\w.$-])(?:move-item|rename-item|mi|move|mv|rni|ren|new-psdrive|subst|mklink|mountvol|mount-\w+|new-smbmapping|"
    r"new-smbglobalmapping|net1?(?:\.exe)?\s+use)(?![\w-])|"
    r"\.(?:move|rename)\w*\(|(?:::|\bos\.)replace\(|\bjunction\b|\bsymboliclink\b|\bhardlink\b|\.create\w*link\w*\(|"
    r"\brobocopy(?:\.exe)?\b[^\n;|]*\s/mov|--remove-(?:source-)?files\b|\s-sdel\b",
    re.I,
)


_stare: dict[float, set[str]] = {}  # początek zadania -> rzeczy, które były na dysku już przed nim


def _nazwa(p: str | Path) -> str:
    """Jedna nazwa jednego miejsca. Samego łącza nie rozwijamy, bo kasowane jest łącze."""
    nad, sama = os.path.split(os.path.abspath(p))
    return os.path.normcase(os.path.join(os.path.realpath(nad), sama))


def zapamietaj_stare(slowa: list[str], od: datetime) -> None:
    """Zanim ruszy polecenie: co człowiek ma w folderach, o których ono mówi. Potem daty mogą już tego nie pokazać."""
    granica, foldery = od.timestamp() + ZAPAS_S, dict[str, None]()
    stare = _stare.setdefault(od.timestamp(), set())
    while len(_stare) > MAX_ZADAN:
        _stare.pop(next(iter(_stare)), None)
    for x in slowa:
        try:
            p = Path.home() / Path(x).expanduser()
            if len(foldery) >= MAX_FOLDEROW or not _dysk_na_miejscu(str(p)):
                continue
            foldery |= dict.fromkeys(str(f) for f in (p, p.parent) if f.is_dir())
        except (OSError, RuntimeError, ValueError):
            continue
    for f in foldery:
        try:
            nad = os.path.realpath(f)
            if _dysk_na_miejscu(nad):
                with os.scandir(nad) as lista:
                    stare |= {
                        os.path.normcase(e.path)
                        for e in itertools.islice(lista, MAX_RZECZY)
                        if _powstanie(e.stat(follow_symlinks=False)) <= granica
                    }
        except (OSError, AttributeError, ValueError):
            continue


def z_tego_zadania(rzecz: Path, od: datetime) -> bool:
    """Prawda tylko, gdy to pewne: rzecz i wszystko w niej powstało w tym zadaniu albo na pewno jej nie ma."""
    try:
        if not (_dysk_na_miejscu(str(rzecz)) and _dysk_na_miejscu(os.path.realpath(rzecz))):
            return False
        try:
            s = os.lstat(rzecz)
        except FileNotFoundError as e:
            return getattr(e, "winerror", None) in _NIE_MA and len(str(rzecz)) < MAX_SCIEZKA
        granica, teraz = od.timestamp() + ZAPAS_S, time.time() + ZAPAS_S
        stare = _stare.get(od.timestamp(), set())
        if _nazwa(rzecz) in stare or not _nowe(s, granica, teraz):
            return False
        return not st_.S_ISDIR(s.st_mode) or _nowe_w_srodku(os.path.realpath(rzecz), granica, teraz, stare)
    except (OSError, AttributeError, ValueError):
        return False


def _dysk_na_miejscu(sciezka: str) -> bool:
    dysk = ntpath.splitdrive(sciezka)[0]
    if not dysk:
        return os.name != "nt"
    return len(dysk) == 2 and dysk_windows.rodzaj_dysku(dysk + "\\") in _PEWNE_DYSKI


def _powstanie(s: os.stat_result) -> float:
    return s.st_birthtime  # type: ignore[attr-defined]


def _nowe(s: os.stat_result, granica: float, teraz: float) -> bool:
    """Data powstania i zmiany. Plik przeniesiony z innego dysku powstaje tu na nowo, ale datę zmiany ma dalej starą."""
    if st_.S_ISLNK(s.st_mode) or getattr(s, "st_reparse_tag", 0) & _LACZE:
        return False
    return granica < _powstanie(s) <= teraz and s.st_mtime > granica


def _nowe_w_srodku(folder: str, granica: float, teraz: float, stare: set[str]) -> bool:
    zostalo, foldery = MAX_RZECZY, [folder]
    while foldery:
        with os.scandir(foldery.pop()) as lista:
            for x in lista:
                s = x.stat(follow_symlinks=False)
                zostalo -= 1
                if zostalo < 0 or not _nowe(s, granica, teraz) or os.path.normcase(x.path) in stare:
                    return False
                if st_.S_ISDIR(s.st_mode) and not _ODTWARZALNE.search(x.name):  # npm wpisuje w plikach dawne daty
                    foldery.append(x.path)
    return True
