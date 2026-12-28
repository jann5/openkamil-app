"""Ile długich programów działa naraz i kto czeka.

Liczba zależy od komputera (rdzenie i pamięć), a nie jest stała. Jedna osoba nie zajmie wszystkich miejsc. Gdy brak
miejsca albo wolnej pamięci, program czeka w kolejce i sam rusza. Pamięci każdego programu i wszystkich razem pilnuje
`pamiec_procesow`; tu chodzi o to, żeby nie startować kolejnych, gdy komputer już jest zajęty.

Krótkie polecenie, na które Kamil właśnie czeka, nie stoi w tej kolejce (inaczej `ls` czekałby na godzinną budowę),
a gdy samo przejdzie w tło, zajmuje miejsce jak każde inne."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from openkamil import pamiec_procesow

GB = pamiec_procesow.GB
MIN_WOLNEJ = 3 * GB // 4  # poniżej tego nie startujemy następnego programu obok działających


@dataclass
class Miejsce:
    klucz: str
    osoba: str
    opis: str
    od: float = field(default_factory=time.monotonic)


_zajete: list[Miejsce] = []
_czekaja: list[Miejsce] = []
_zmiana = threading.Condition()


def pojemnosc() -> int:
    """Długich programów naraz: po jednym na dwa GB pamięci i nie więcej niż rdzenie minus dwa (dla właściciela)."""
    gb = pamiec_procesow.pamiec_komputera() // GB
    return max(2, min((os.cpu_count() or 4) - 2, gb // 2))


def na_osobe() -> int:
    return max(1, pojemnosc() - 1)


def wolna_pamiec() -> int | None:
    """Wolna pamięć teraz. None: nie wiadomo (wtedy liczy się tylko liczba programów)."""
    if pamiec_procesow.LINUX:
        try:
            with open("/proc/meminfo", encoding="ascii") as f:
                for linia in f:
                    if linia.startswith("MemAvailable:"):
                        return int(linia.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            return None
        return None
    if sys.platform != "darwin":
        return None
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.dylib")
        procent, rozmiar = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
        if libc.sysctlbyname(b"kern.memorystatus_level", ctypes.byref(procent), ctypes.byref(rozmiar), None, 0):
            return None
    except (OSError, AttributeError):
        return None
    return pamiec_procesow.pamiec_komputera() * procent.value // 100


def _ile(osoba: str) -> int:
    return sum(m.osoba == osoba for m in _zajete)


def _przeszkoda(m: Miejsce) -> str:
    """ "" : może ruszyć. Inaczej na co czeka. Kolejka idzie po kolei, ale osoba ze wszystkimi swoimi miejscami zajętymi
    nie zatrzymuje innych."""
    if len(_zajete) >= pojemnosc():
        return "wolne miejsce: działa już tyle programów, ile ten komputer udźwignie naraz"
    if _ile(m.osoba) >= na_osobe():
        return "koniec któregoś ze swoich programów: jedna osoba nie zajmuje wszystkich miejsc"
    wolna = wolna_pamiec()
    if _zajete and wolna is not None and wolna < MIN_WOLNEJ:
        return "wolną pamięć: komputer ma jej teraz za mało"
    for inny in _czekaja:
        if inny is m:
            break
        if _ile(inny.osoba) < na_osobe():
            return "swoją kolej: przed nim czekają inne programy"
    return ""


def zajmij(m: Miejsce) -> str:
    """Bez czekania: "" i miejsce zajęte albo na co trzeba czekać (program stoi już wtedy w kolejce)."""
    with _zmiana:
        powod = _przeszkoda(m)
        if not powod:
            _zajete.append(m)
        elif m not in _czekaja:
            _czekaja.append(m)
        return powod


def czekaj(m: Miejsce, przerwij: Callable[[], bool]) -> bool:
    """Czeka w kolejce na miejsce. False: `przerwij` kazało zrezygnować."""
    with _zmiana:
        if m not in _czekaja and m not in _zajete:
            _czekaja.append(m)
        while True:
            if m in _zajete:
                return True
            if przerwij():
                _czekaja.remove(m)
                _zmiana.notify_all()
                return False
            if not _przeszkoda(m):
                _czekaja.remove(m)
                _zajete.append(m)
                _zmiana.notify_all()
                return True
            _zmiana.wait(1.0)  # pamięć zwalnia się też poza Kamilem, więc sprawdzamy co chwilę


def w_kolejce(osoba: str) -> int:
    with _zmiana:
        return sum(m.osoba == osoba for m in _czekaja)


def powod(m: Miejsce) -> str:
    with _zmiana:
        return "" if m in _zajete else _przeszkoda(m)


def dopisz(m: Miejsce) -> None:
    """Program już działa (przeszedł w tło): zajmuje miejsce bez pytania."""
    with _zmiana:
        if m not in _zajete:
            _zajete.append(m)


def zwolnij(m: Miejsce) -> None:
    with _zmiana:
        if m in _zajete:
            _zajete.remove(m)
        if m in _czekaja:
            _czekaja.remove(m)
        _zmiana.notify_all()
