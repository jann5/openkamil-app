"""Czy to, co polecenie chce skasować, na pewno powstało w tym zadaniu. Tylko wtedy znika bez pytania.

Wspólna zasada dla Maca i Windowsa: każda wątpliwość znaczy „nie wiadomo”, czyli kartę. Przeniesiony plik zachowuje swoje
daty, choć folder nad nim jest już nowy, łącze to tylko nazwa innego miejsca, a odłączony dysk albo udział wygląda z bliska
tak, jakby pliku nie było. Rozpakowanego archiwum nie da się tu poznać na pewno: pliki mają w nim dawne daty, dokładnie
tak samo jak pliki człowieka przeniesione z innego dysku.
"""

from __future__ import annotations

import os
import re
import stat as st_
import time
from datetime import datetime
from pathlib import Path

ZAPAS_S = 1.0  # tyle najmniej po starcie zadania musi powstać rzecz; Kamil i tak startuje dłużej
MAX_RZECZY = 50_000  # tyle najwyżej oglądamy w kasowanym folderze

# To, co powstaje samo i da się zrobić od nowa jednym poleceniem.
ODTWARZALNE = re.compile(
    r"(?:^|/)(?:node_modules|\.venv|venv|__pycache__|\.pytest_cache|\.ruff_cache|\.next|\.turbo|\.parcel-cache|dist|build|"
    r"target|\.ds_store)(?:/|$)",
    re.I,
)
_TYMCZASOWY = re.compile(r"^(?:/private)?(?:/tmp|/var/folders(?:/[^/]+){1,3})(?=/.)")
_PODRECZNE = re.compile(r"^.*?/library/caches(?=/.)", re.I)
_PODLACZANE = re.compile(r"^/(?:volumes|network|mnt|media)(?:/|$)", re.I)  # dyski i udziały, które mogą być odłączone


def z_tego_zadania(rzecz: Path, od: datetime) -> bool:
    """Prawda tylko, gdy to pewne: rzecz i wszystko w niej powstało w tym zadaniu albo na pewno jej nie ma."""
    try:
        prawdziwa = _prawdziwa(rzecz)
        try:
            s = os.lstat(prawdziwa)
        except FileNotFoundError:
            return not _PODLACZANE.match(str(prawdziwa))
        granica, teraz = od.timestamp() + ZAPAS_S, time.time() + ZAPAS_S
        if st_.S_ISLNK(s.st_mode) or s.st_dev not in {os.stat(x).st_dev for x in (Path.home(), "/")}:
            return False
        return _wszystko(prawdziwa, s, lambda x: _nowe(x, granica, teraz))
    except (OSError, AttributeError, ValueError):
        return False


def stary_smiec(rzecz: Path, od: datetime) -> bool:
    """Rzecz z folderu tymczasowego, której to zadanie nie przyniosło skądinąd: leżała tam wcześniej albo tu powstała.

    Przeniesienie nie zmienia dat powstania i zapisu, ale zostawia ślad w dacie zmiany opisu pliku (ctime). Windows tej daty
    tak nie podaje, więc tam odpowiedź brzmi zawsze „nie wiadomo”."""
    try:
        prawdziwa = _prawdziwa(rzecz)
        korzen = _tymczasowy(str(prawdziwa))
        if os.name == "nt" or korzen is None:
            return False
        start, teraz = od.timestamp(), time.time() + ZAPAS_S
        # „mv ~/Umowy /tmp/x”, a potem „rm /tmp/x/stare”: ślad ma tylko folder nad plikiem
        for nad in prawdziwa.parents:
            if nad == korzen:
                break
            if not _dawno(os.lstat(nad), start):
                return False
        s = os.lstat(prawdziwa)
        if st_.S_ISLNK(s.st_mode) or s.st_dev != os.stat(korzen).st_dev:
            return False
        return _wszystko(prawdziwa, s, lambda x: _dawno(x, start) or _nowe(x, start + ZAPAS_S, teraz))
    except FileNotFoundError:
        return True
    except (OSError, AttributeError, ValueError):
        return False


def _prawdziwa(rzecz: Path) -> Path:
    """Gdzie to naprawdę leży, gdy po drodze jest łącze. Samej rzeczy nie rozwija: łącze ma zostać łączem."""
    if rzecz.name in ("", ".."):
        return Path(os.path.realpath(rzecz))
    return Path(os.path.realpath(rzecz.parent)) / rzecz.name


def _tymczasowy(sciezka: str) -> Path | None:
    """Folder tymczasowy albo podręczny, w którym to leży. Dom człowieka nim nie jest, nawet gdy sam leży w takim."""
    dom = os.path.realpath(Path.home())
    if (t := os.environ.get("TMPDIR")) and (t := os.path.realpath(t)) not in ("/", dom) and not dom.startswith(t + "/"):
        if sciezka.startswith(t + "/"):
            return Path(t)
    if sciezka == dom or sciezka.startswith(dom + "/"):
        m = _PODRECZNE.match(sciezka[len(dom) :])
        return Path(dom + m[0]) if m else None
    m = _TYMCZASOWY.match(sciezka) or _PODRECZNE.match(sciezka)
    return Path(m[0]) if m else None


def _dawno(s: os.stat_result, start: float) -> bool:
    return max(s.st_ctime, s.st_mtime) < start


def _nowe(s: os.stat_result, granica: float, teraz: float) -> bool:
    """Data powstania i zapisu. Plik przeniesiony z innego dysku powstaje tu na nowo, ale datę zapisu ma dalej starą."""
    return granica < s.st_birthtime <= teraz and s.st_mtime > granica  # type: ignore[attr-defined]


def _wszystko(rzecz: Path, s: os.stat_result, dobre) -> bool:  # noqa: ANN001
    """Rzecz i cała jej zawartość spełnia warunek i leży na tym samym dysku. Łącze w środku znika samo, bez celu."""
    if not dobre(s):
        return False
    zostalo, foldery = MAX_RZECZY, [str(rzecz)] if st_.S_ISDIR(s.st_mode) else []
    while foldery:
        with os.scandir(foldery.pop()) as lista:
            for x in lista:
                w = x.stat(follow_symlinks=False)
                zostalo -= 1
                if zostalo < 0 or w.st_dev != s.st_dev or not dobre(w):
                    return False
                if st_.S_ISDIR(w.st_mode) and not ODTWARZALNE.search(x.name):  # npm wpisuje w plikach dawne daty
                    foldery.append(x.path)
    return True
