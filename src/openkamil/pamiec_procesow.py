"""Ile pamięci zajmuje program z całą swoją rodziną i ile wolno mu zająć.

Jeden program, który weźmie całą pamięć, zawiesza komputer właściciela razem z aplikacją. macOS nie ma na to limitu
systemowego (RLIMIT_AS nic tam nie daje), więc programy Kamila mierzymy z zewnątrz i przerywamy, zanim do tego dojdzie.
Liczymy to samo, co system, gdy sam wybiera proces do zamknięcia (phys_footprint): razem z pamięcią skompresowaną
i zapisaną na dysk, której zwykłe RSS nie pokazuje.

Na serwerze z Linuksem Kamil siedzi w kontenerze z własnym limitem pamięci (cgroup). Liczy się wtedy ten limit, nie cała
pamięć maszyny. Gdy mimo wszystko pamięć się skończy, system zamyka proces z najwyższą oceną: `ustepuje` podnosi ją
programom Kamila i kartom przeglądarki, żeby sam Kamil został.
"""

from __future__ import annotations

import ctypes
import os
import subprocess  # noqa: S404 - tylko /bin/ps ze stałym argv
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

GB = 1024**3
MIN_LIMIT = 3 * GB // 2
MAX_LIMIT = 8 * GB
RAZEM = 2  # wszystkie programy naraz: tyle limitów jednego programu

LINUX = sys.platform.startswith("linux")
# Kto ustępuje pierwszy, gdy na Linuksie skończy się pamięć (0: Kamil, 1000: na pewno pierwszy). Karty Chromium sam
# ustawia na 300, więc okno przeglądarki jest niżej od nich: pada karta, a nie wszystkie karty naraz.
USTEPUJE_PROGRAM = 800
USTEPUJE_ZLECENIE = 200
USTEPUJE_OKNO = 100


class _Zuzycie(ctypes.Structure):
    """rusage_info_v0 z <sys/resource.h>."""

    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *(
            (n, ctypes.c_uint64)
            for n in (
                "czas_programu",
                "czas_systemu",
                "wybudzenia",
                "przerwania",
                "pageins",
                "wired",
                "rss",
                "phys_footprint",
                "start",
                "koniec",
            )
        ),
    ]


def _biblioteka() -> ctypes.CDLL | None:
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        return lib
    except (OSError, AttributeError):
        return None


_LIB = _biblioteka()


def _fizyczna() -> int | None:
    if sys.platform == "win32":
        from openkamil import windows

        stan = windows.pamiec()
        return stan and stan[0]
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return None


CGROUP, SWOJA_GRUPA = Path("/sys/fs/cgroup"), Path("/proc/self/cgroup")


def _grupy(cgroup: Path, proc: Path) -> list[tuple[Path, str]]:
    """(katalog, plik z limitem) grupy tego procesu i grup nad nią, w cgroup v2 i v1.

    W kontenerze własna grupa jest zwykle widoczna wprost w /sys/fs/cgroup, a poza nim (usługa systemd) pod ścieżką
    z /proc/self/cgroup, więc patrzymy w oba miejsca."""
    grupy: list[tuple[Path, str]] = [(cgroup, "memory.max"), (cgroup / "memory", "memory.limit_in_bytes")]
    try:
        linie = proc.read_text(encoding="utf-8").splitlines()
    except OSError:
        linie = []
    for linia in linie:
        _, _, reszta = linia.partition(":")
        kontrolery, _, sciezka = reszta.partition(":")
        if not kontrolery:
            korzen, plik = cgroup, "memory.max"
        elif "memory" in kontrolery.split(","):
            korzen, plik = cgroup / "memory", "memory.limit_in_bytes"
        else:
            continue
        czesci = [c for c in sciezka.split("/") if c and c != ".."]
        grupy += [(korzen.joinpath(*czesci[:n]), plik) for n in range(1, len(czesci) + 1)]
    return grupy


def limit_kontenera(cgroup: Path = CGROUP, proc: Path = SWOJA_GRUPA) -> int | None:
    """Najniższy limit pamięci z tych grup. None: bez limitu albo to nie Linux."""
    limity = []
    for k, plik in _grupy(cgroup, proc):
        try:
            limity.append(int((k / plik).read_text().strip()))
        except (OSError, ValueError):  # „max”: ta grupa nie ma limitu
            continue
    return min((x for x in limity if 0 < x < 1 << 60), default=None)  # v1 bez limitu podaje liczbę bliską 2^63


def zamkniete_z_braku_pamieci(cgroup: Path = CGROUP, proc: Path = SWOJA_GRUPA) -> int:
    """Ile procesów w tym kontenerze system zamknął dotąd z braku pamięci. Kod 137 sam nie mówi, kto zamknął program."""
    ile = [0]
    for k, plik in _grupy(cgroup, proc):
        try:
            tekst = (k / ("memory.events" if plik == "memory.max" else "memory.oom_control")).read_text()
        except OSError:
            continue
        ile += [int(w[1]) for x in tekst.splitlines() if len(w := x.split()) == 2 and w[0] == "oom_kill"]
    return max(ile)


def pamiec_dostepna() -> int | None:
    """Ile pamięci ma Kamil do podziału: cały komputer, a w kontenerze najwyżej jego limit. None: nie wiadomo."""
    znane = [x for x in (_fizyczna(), limit_kontenera() if LINUX else None) if x]
    return min(znane, default=None)


def pamiec_komputera() -> int:
    return pamiec_dostepna() or 8 * GB


def limit_automatyczny() -> int:
    """Ćwierć pamięci komputera: reszta zostaje dla właściciela, aplikacji i drugiego programu. Na małej maszynie
    najwyżej połowa: limit większy niż cała pamięć niczego by nie chronił."""
    ma = pamiec_komputera()
    return min(MAX_LIMIT, max(min(MIN_LIMIT, ma // 2), ma // 4))


def ustepuje(pid: int, ocena: int) -> None:
    """Na Linuksie: przy braku pamięci ten program i jego przyszłe procesy system zamknie przed Kamilem."""
    if LINUX:
        try:
            Path(f"/proc/{pid}/oom_score_adj").write_text(str(ocena), encoding="ascii")
        except OSError:
            pass  # program już się skończył


def ustepujace(argv: list[str], ocena: int) -> list[str]:
    """To samo polecenie, ale z oceną ustawioną, zanim program ruszy (dziedziczą ją wszystkie jego procesy)."""
    if not LINUX:
        return argv
    return ["/bin/sh", "-c", f'echo {int(ocena)} > /proc/self/oom_score_adj 2>/dev/null; exec "$@"', "sh", *argv]


def _z_proc(proc: Path = Path("/proc")) -> list[tuple[int, int, int, int]]:
    """To samo co ps, wprost z /proc (w obrazie serwera nie ma ps)."""
    dane = []
    for k in proc.iterdir():
        if not k.name.isdigit():
            continue
        try:
            # nazwa programu w nawiasie może mieć spacje i nawiasy, więc czytamy od ostatniego
            pola = (k / "stat").read_text("utf-8", "replace").rpartition(")")[2].split()
            dane.append((int(k.name), int(pola[1]), int(pola[2]), int(pola[21]) * os.sysconf("SC_PAGE_SIZE")))
        except (OSError, ValueError, IndexError):
            continue
    return dane


def _zajete_linux(pid: int, rss: int, proc: Path = Path("/proc")) -> tuple[int, int]:
    """Pamięć tylko tego procesu (bez współdzielonych plików programu, które liczylibyśmy wiele razy) i jego start."""
    try:
        start = int((proc / str(pid) / "stat").read_text("utf-8", "replace").rpartition(")")[2].split()[19])
        stan = (proc / str(pid) / "status").read_text("utf-8", "replace")
    except (OSError, ValueError, IndexError):
        return rss, 0
    kb = {n: int(w.split()[0]) for n, _, w in (x.partition(":") for x in stan.splitlines()) if n in _POLA_PAMIECI}
    return (sum(kb.values()) * 1024 if kb else rss), start


_POLA_PAMIECI = ("RssAnon", "RssShmem", "VmSwap")


def _procesy() -> list[tuple[int, int, int, int]]:
    """(pid, rodzic, grupa, rss w bajtach) wszystkich procesów."""
    if LINUX:
        return _z_proc()
    try:
        out = subprocess.run(  # noqa: S603
            ["/bin/ps", "-axo", "pid=,ppid=,pgid=,rss="],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    dane = [tuple(map(int, w)) for linia in out.splitlines() if len(w := linia.split()) == 4]
    return [(p, r, g, k * 1024) for p, r, g, k in dane]


def _zajete(pid: int, rss: int) -> tuple[int, int]:
    """(bajty, chwila startu procesu); chwila startu odróżnia nowy proces o tym samym numerze."""
    if LINUX:
        return _zajete_linux(pid, rss)
    z = _Zuzycie()
    if _LIB is not None and _LIB.proc_pid_rusage(pid, 0, ctypes.byref(z)) == 0:
        return z.phys_footprint, z.start
    return rss, 0


@dataclass
class Rodzina:
    """Program i wszystko, co uruchomił, także gdy potomek zmienił grupę albo stracił rodzica."""

    pid: int
    znane: dict[int, int] = field(default_factory=dict)  # pid -> chwila startu

    def zajete(self) -> int:
        if sys.platform == "win32":
            from openkamil import procesy

            return procesy.pamiec(self.pid)  # Windows sam wie, kto należy do programu
        dane = _procesy()
        rss = {p: k for p, _, _, k in dane}
        stany = {p: _zajete(p, rss[p]) for p in self.znane if p in rss}
        nasze = {p for p, (_, start) in stany.items() if start == self.znane[p]}
        nasze |= {p for p, _, g, _ in dane if self.pid in (p, g)}
        dzieci: dict[int, list[int]] = {}
        for p, rodzic, _, _ in dane:
            dzieci.setdefault(rodzic, []).append(p)
        kolejka = list(nasze)
        while kolejka:
            for p in dzieci.get(kolejka.pop(), ()):
                if p not in nasze:
                    nasze.add(p)
                    kolejka.append(p)
        razem = 0
        self.znane = {}
        for p in nasze:
            bajty, self.znane[p] = stany[p] if p in stany else _zajete(p, rss[p])
            razem += bajty
        return razem


_blokada = threading.Lock()
_teraz: dict[str, int] = {}


def za_duzo(klucz: str, bajty: int, limit: int) -> bool:
    """Czy ten program ma się skończyć: sam przekroczył limit albo wszystkie razem biorą za dużo, a on najwięcej."""
    with _blokada:
        _teraz[klucz] = bajty
        return bajty > limit or (sum(_teraz.values()) > RAZEM * limit and bajty == max(_teraz.values()))


def koniec(klucz: str) -> None:
    with _blokada:
        _teraz.pop(klucz, None)
