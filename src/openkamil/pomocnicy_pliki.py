"""Pliki między Kamilem a pomocnikiem (pomocnicy.py).

Na start pomocnik dostaje wszystkie pliki zlecenia: załączniki człowieka, to, co Kamil wziął już z maila albo z dysku, i
to, co sam zrobił. Na koniec wraca wszystko, co pomocnik zrobił i co zdobył po drodze, więc Kamil otworzy to i wyśle tak
jak własne pliki. Sprawdzający z innej firmy AI dostaje tylko pliki wskazane w wywołaniu (`tylko`), a bez nich pusty
folder i ani jednej nazwy. Pliki są dowiązaniami twardymi, więc nie zajmują miejsca drugi raz; na innym dysku to zwykłe kopie.
"""

from __future__ import annotations

import filecmp
import os
import shutil
import threading
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import pliki

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.pomocnicy import Pomocnik

MAX_NAZW = 60  # tyle nazw plików widać w poleceniu; pełną listę pokazuje plik_czytaj

_odbior = threading.Lock()  # dwaj pomocnicy kończą naraz: każdy plik dostaje własną nazwę


def _zwykle(k: Path) -> list[Path]:
    """Pliki z folderu bez ukrytych i dowiązań symbolicznych."""
    if not k.is_dir():
        return []
    return sorted(p for p in k.iterdir() if p.is_file() and not p.is_symlink() and not p.name.startswith("."))


def klucz(nazwa: str) -> str:
    """Ta sama nazwa pliku mimo wielkości liter i zapisu znaków z Maca."""
    return unicodedata.normalize("NFC", nazwa).casefold()


def _poloz(f: Path, cel: Path) -> None:
    try:
        os.link(f, cel)
    except OSError:  # inny dysk albo system plików bez dowiązań
        shutil.copy2(f, cel)


def wydaj(praca: Praca, folder: Path, tylko: tuple[Path, ...] | None = None) -> dict[str, int]:
    """Kładzie pliki zlecenia w `folder` pomocnika: wszystkie albo `tylko` wskazane. Zwraca, co w nim leży (nazwa i
    numer pliku), żeby na koniec poznać nowe."""
    zajete: set[str] = set()
    for f in [f for k in praca.katalogi() for f in _zwykle(k)] if tylko is None else tylko:
        if klucz(f.name) in zajete:
            continue  # wcześniejszy folder ma nowszą wersję pliku o tej nazwie
        try:
            _poloz(f, folder / f.name)
        except FileNotFoundError:  # Kamil właśnie zastępuje ten plik
            continue
        zajete.add(klucz(f.name))
    return {f.name: f.stat().st_ino for f in _zwykle(folder)}


def nota(folder: Path) -> str:
    """Dopisek do polecenia: jakie pliki pomocnik ma pod ręką."""
    if not (nazwy := pliki.lista([folder])):
        return ""
    reszta = f" i {len(nazwy) - MAX_NAZW} innych" if len(nazwy) > MAX_NAZW else ""
    return f"\n\n[Pliki z tego zlecenia, otwierasz je przez plik_czytaj: {', '.join(nazwy[:MAX_NAZW])}{reszta}]"


def odbierz(pm: Pomocnik, praca: Praca, jego: Praca, wydane: dict[str, int]) -> None:
    """Przenosi do zlecenia pliki, które pomocnik zrobił (`pm.pliki`) i które zdobył po drodze (`pm.zdobyte`)."""
    zrobione = [f for f in jego.pliki if f.is_file()]
    zdobyte = [f for f in _zwykle(jego._wyniki) if f not in zrobione] if jego._wyniki is not None else []
    if jego.wejscie is not None:
        zdobyte += [f for f in _zwykle(jego.wejscie) if wydane.get(f.name) != f.stat().st_ino]
    if jego.dawne is not None:
        zdobyte += _zwykle(jego.dawne)
    if not zrobione and not zdobyte:
        return
    with _odbior:
        cel = praca.katalog_wynikow()
        # Zrobiony plik może nosić nazwę załącznika (to jego poprawiona wersja); zdobyty nie może niczego zasłonić.
        for f in zrobione:
            pm.pliki.append(_wstaw(pm, f, cel, [cel]))
        for f in zdobyte:
            pm.zdobyte.append(_wstaw(pm, f, cel, praca.katalogi()))


def _wstaw(pm: Pomocnik, f: Path, cel: Path, katalogi: list[Path]) -> Path:
    zajete = {klucz(x.name): x for k in reversed(katalogi) for x in _zwykle(k)}
    nazwa, i = f.name, pm.nr
    while (jest := zajete.get(klucz(nazwa))) is not None:
        if filecmp.cmp(f, jest, shallow=False):
            break  # ten sam plik już jest w zleceniu
        nazwa, i = f"{f.stem}-{i}{f.suffix}", i + 1
    if jest is None:
        _poloz(f, jest := cel / nazwa)
    if jest.name != f.name:
        pm.u_niego[jest.name] = f.name
    return jest
