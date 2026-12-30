"""Skąd jest plik w katalogu zlecenia: z tej wiadomości czy z wcześniejszej rozmowy.

W katalogu załączników leżą obok siebie pliki z wątku, z wiadomości tuż przed prośbą i z samej prośby. Sama nazwa nie
mówi, który przyszedł teraz, więc kanał zapisuje przy każdym pliku jego pochodzenie (`dopisz`), a Kamil dostaje dwie
listy (`linie`): „Pliki z tej wiadomości” i „Wcześniejsze pliki w rozmowie” z datą i nadawcą, od najnowszego. Nic nie
jest ukryte: wcześniejszy plik dalej otwiera się po nazwie.

Pliki, które Kamil sam oddał w tej rozmowie, leżą w osobnym folderze (`pliki_oddane`) z własnym spisem. Funkcje dla
Kamila biorą go jako `obok`: to zawsze wcześniejsze pliki, więc żaden nie udaje pliku z bieżącej wiadomości.

Spis żyje w pamięci procesu, tak długo jak katalog (`zapomnij`). Plik bez wpisu (np. pobrany w trakcie pracy) jest na
liście „Pozostałe pliki zlecenia”: o czym nie wiemy, tego nie twierdzimy."""

from __future__ import annotations

import filecmp
import os
import re
import shutil
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from openkamil import nazwy_plikow

NA_LISCIE = 30
KAMIL = "Kamil"  # autor plików, które zrobił on sam
_NUMER = re.compile(r" \(\d+\)$")


@dataclass(frozen=True)
class Pochodzenie:
    """`id`: numer pliku w komunikatorze (ta sama nazwa to jeszcze nie ten sam plik). `nazwa`: tak, jak w rozmowie."""

    id: str = ""
    nazwa: str = ""
    kiedy: float | None = None
    autor: str = ""
    wiadomosc: str = ""
    do_zadania: bool = False  # dał go OpenKamil do tego zadania (np. wynik zadania w tle), nie człowiek w rozmowie
    niewyslany: bool = False  # zrobił go Kamil i został u niego: człowiek go nie widział


@dataclass
class _Spis:
    wiadomosc: str = ""  # wiadomość, od której zaczęło się zlecenie
    zlecajacy: str = ""
    od: float | None = None  # kiedy przyszła
    pliki: dict[str, Pochodzenie] = field(default_factory=dict)  # nazwa w katalogu -> skąd jest
    niepobrane: list[tuple[Pochodzenie, dict]] = field(default_factory=list)
    utracone: list[tuple[Pochodzenie, str]] = field(default_factory=list)  # (plik, dlaczego go nie ma)


_spisy: dict[str, _Spis] = {}
_blokada = threading.RLock()


def _klucz(katalog: Path) -> str:
    return str(Path(katalog).resolve())


def zacznij(katalog: Path, wiadomosc: str = "", zlecajacy: str = "", od: float | None = None) -> None:
    """Nowe zlecenie: od której wiadomości i od kogo. Wołane, zanim kanał pobierze pliki."""
    with _blokada:
        _spisy[_klucz(katalog)] = _Spis(wiadomosc or "", zlecajacy or "", od)


def zapomnij(katalog: Path) -> None:
    with _blokada:
        _spisy.pop(_klucz(katalog), None)


def _z_tej(s: _Spis, p: Pochodzenie) -> bool:
    """Plik z tej wiadomości albo z późniejszej tej samej osoby (dosłany, gdy zlecenie czekało lub trwało)."""
    if p.do_zadania:
        return False
    if s.wiadomosc and p.wiadomosc == s.wiadomosc:
        return True
    return s.od is not None and p.kiedy is not None and p.kiedy > s.od and p.autor == s.zlecajacy


def z_tej(katalog: Path, p: Pochodzenie) -> bool:
    with _blokada:
        s = _spisy.get(_klucz(katalog))
        return s is not None and _z_tej(s, p)


def po_kolei[T](katalog: Path, pliki: Iterable[T], skad: Callable[[T], Pochodzenie]) -> list[T]:
    """Kolejność pobierania: najpierw z tej wiadomości, potem od najnowszych. Limit liczby i rozmiaru obcina wtedy
    najstarsze, a dopisek „(2)” przy tej samej nazwie dostaje starszy plik."""
    with _blokada:
        s = _spisy.get(_klucz(katalog)) or _Spis()
        return sorted(pliki, key=lambda x: (not _z_tej(s, skad(x)), -(skad(x).kiedy or 0)))


def mam(katalog: Path, id_: str) -> str | None:
    """Nazwa pliku o tym numerze, gdy już leży w katalogu."""
    with _blokada:
        s = _spisy.get(_klucz(katalog))
        nazwa = next((n for n, p in s.pliki.items() if id_ and p.id == id_), None) if s else None
    return nazwa if nazwa and (Path(katalog) / nazwa).is_file() else None


def nazwy_z(wiadomosc: str, zlecajacy: str) -> list[str]:
    """Pliki z tej wiadomości, które mają trwające zlecenia tej osoby."""
    with _blokada:
        spisy = [s for s in _spisy.values() if s.zlecajacy == zlecajacy]
        return sorted({n for s in spisy for n, p in s.pliki.items() if wiadomosc and p.wiadomosc == wiadomosc})


def znany(plik: Path) -> bool:
    with _blokada:
        s = _spisy.get(_klucz(plik.parent))
        return s is not None and plik.name in s.pliki


def pochodzenie(plik: Path) -> Pochodzenie | None:
    with _blokada:
        s = _spisy.get(_klucz(plik.parent))
        return s.pliki.get(plik.name) if s else None


def od_zlecajacego(plik: Path) -> bool:
    """Plik przysłał człowiek, który teraz zleca (z tą prośbą albo wcześniej), więc to nie plik oddany przez Kamila."""
    with _blokada:
        s = _spisy.get(_klucz(plik.parent))
        p = s.pliki.get(plik.name) if s else None
        return bool(s and p and (_z_tej(s, p) or (p.autor and p.autor == s.zlecajacy)))


def zajete(katalog: Path) -> set[str]:
    """Nazwy, których nowy plik nie może dostać (`nazwy_plikow.klucz`)."""
    return {nazwy_plikow.klucz(p.name) for p in Path(katalog).iterdir()} if Path(katalog).is_dir() else set()


def dopisz(plik: Path, skad: Pochodzenie) -> None:
    """Zapisany właśnie plik i jego pochodzenie. Data pliku to data wiadomości, żeby „najnowszy” znaczyło najnowszy."""
    if skad.kiedy:
        os.utime(plik, (skad.kiedy, skad.kiedy))
    with _blokada:
        _spisy.setdefault(_klucz(plik.parent), _Spis()).pliki[plik.name] = skad


def niepobrane(katalog: Path, pliki: list[tuple[Pochodzenie, dict]]) -> None:
    """Starsze pliki tej rozmowy, których nie pobieramy na zapas: Kamil widzi je na liście i bierze, gdy są potrzebne."""
    with _blokada:
        _spisy.setdefault(_klucz(katalog), _Spis()).niepobrane = list(pliki)


def do_pobrania(katalog: Path | None) -> dict[str, dict]:
    """Numer pliku -> obiekt komunikatora, dla narzędzia, które go pobiera."""
    if katalog is None:
        return {}
    with _blokada:
        s = _spisy.get(_klucz(katalog))
        return {p.id: dict(f) for p, f in s.niepobrane} if s else {}


def utracone(katalog: Path, pliki: list[tuple[Pochodzenie, str]]) -> None:
    """Wcześniejsze pliki, których komunikator już nie da: Kamil zna ich nazwę i datę, więc prosi o ten jeden plik."""
    with _blokada:
        _spisy.setdefault(_klucz(katalog), _Spis()).utracone = list(pliki)


def sa_na_liscie(katalog: Path | None) -> bool:
    """Czy rozmowa miała pliki, których nie ma w katalogu (jeszcze niepobrane albo utracone)."""
    if katalog is None:
        return False
    with _blokada:
        s = _spisy.get(_klucz(katalog))
        return bool(s and (s.niepobrane or s.utracone))


def co_z_brakujacym(katalog: Path, nazwa: str) -> str | None:
    """Plik, o który pyta Kamil, był w rozmowie, ale nie ma go w katalogu: co się stało i co dalej."""
    d = podziel(katalog)
    n = Path((nazwa or "").strip()).name.casefold()
    for p, powod in d.utracone if d and n else ():
        if p.nazwa.casefold() == n:
            return f"Plik był w rozmowie, ale go nie mam: {_opis(p.nazwa, p, d.zlecajacy)}: {powod}. {POPROS}"  # type: ignore[union-attr]
    return None


def daj_do_zadania(katalog: Path, zrodlo: Path) -> None:
    """Pliki dane do zadania obok plików z rozmowy. Polecenie mówi o nich po nazwie, więc przy tej samej nazwie i innej
    treści numer dostaje plik z rozmowy; żaden nie ginie."""
    for f in sorted(zrodlo.iterdir()):
        if not f.is_file() or f.is_symlink():
            continue
        cel = katalog / f.name
        if cel.exists():
            if filecmp.cmp(f, cel, shallow=False):
                continue
            nr = 2
            while (inna := katalog / f"{cel.stem} ({nr}){cel.suffix}").exists():
                nr += 1
            cel.rename(inna)
            with _blokada:
                s = _spisy.get(_klucz(katalog))
                if s and (p := s.pliki.pop(cel.name, None)):
                    s.pliki[inna.name] = p
        shutil.copy2(f, cel)
        dopisz(cel, Pochodzenie(nazwa=f.name, do_zadania=True))


POPROS = "Gdy jest potrzebny, poproś osobę o ponowne wysłanie tego jednego pliku i podaj jego nazwę i datę."


# --- co widzi Kamil ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Podzial:
    nowe: tuple[str, ...]
    wczesniejsze: tuple[tuple[str, Pochodzenie], ...]  # od najnowszego
    do_zadania: tuple[str, ...]
    pozostale: tuple[str, ...]
    niepobrane: tuple[Pochodzenie, ...]  # od najnowszego
    zlecajacy: str = ""
    utracone: tuple[tuple[Pochodzenie, str], ...] = ()


def _nazwy(katalog: Path | None) -> list[str]:
    return sorted(p.name for p in katalog.iterdir() if p.is_file()) if katalog is not None and katalog.is_dir() else []


def _kopia(katalog: Path | None) -> _Spis:
    s = (_spisy.get(_klucz(katalog)) if katalog is not None else None) or _Spis()
    return replace(s, pliki=dict(s.pliki), niepobrane=list(s.niepobrane), utracone=list(s.utracone))


def podziel(katalog: Path | None, obok: Path | None = None) -> Podzial | None:
    """None: nikt nie zapisał pochodzenia plików w tych katalogach."""
    with _blokada:
        s, dolozone = _kopia(katalog), _kopia(obok).pliki
    if not (s.pliki or s.niepobrane or s.utracone or dolozone):
        return None
    nazwy, nazwy_obok = _nazwy(katalog), _nazwy(obok)
    znane = {n: s.pliki[n] for n in nazwy if n in s.pliki}
    dawne = [(n, p) for n, p in znane.items() if not p.do_zadania and not _z_tej(s, p)]
    dawne += [(n, dolozone[n]) for n in nazwy_obok if n in dolozone]
    pobrane = {p.id for p in znane.values() if p.id}
    return Podzial(
        nowe=tuple(n for n, p in znane.items() if _z_tej(s, p)),
        wczesniejsze=tuple(sorted(dawne, key=lambda x: -(x[1].kiedy or 0))),
        do_zadania=tuple(n for n, p in znane.items() if p.do_zadania),
        pozostale=tuple([n for n in nazwy if n not in znane] + [n for n in nazwy_obok if n not in dolozone]),
        niepobrane=tuple(p for p, _ in s.niepobrane if p.id not in pobrane),
        zlecajacy=s.zlecajacy,
        utracone=tuple((p, powod) for p, powod in s.utracone if p.id not in pobrane),
    )


def _opis(nazwa: str, p: Pochodzenie, zlecajacy: str, numer: str = "") -> str:
    czesci = []
    if p.nazwa and _NUMER.search(Path(nazwa).stem) and not _NUMER.search(Path(p.nazwa).stem):
        czesci.append(f"w rozmowie: {p.nazwa}")
    if p.kiedy:
        czesci.append(datetime.fromtimestamp(p.kiedy).strftime("%d.%m.%Y %H:%M"))
    if p.autor:
        czesci.append("od osoby, która teraz zleca" if p.autor == zlecajacy else f"od {p.autor}")
    if p.niewyslany:
        czesci.append("został u Ciebie, człowiek go nie dostał")
    if numer:
        czesci.append(f"numer {numer}")
    return f"{nazwa} ({', '.join(czesci)})" if czesci else nazwa


def _lista(pozycje: list[str]) -> str:
    reszta = len(pozycje) - NA_LISCIE
    return "; ".join(pozycje[:NA_LISCIE]) + (f"; i {reszta} starszych" if reszta > 0 else "")


def linie(katalog: Path | None, obok: Path | None = None) -> list[str]:
    """Pliki zlecenia dla Kamila, z podziałem na te z tej wiadomości i wcześniejsze. Pusta lista: nic nie wiadomo."""
    d = podziel(katalog, obok)
    if d is None:
        return []
    wynik = ["Pliki z tej wiadomości: " + (", ".join(d.nowe) or "brak")]
    if d.do_zadania:
        wynik.append("Pliki dane do tego zadania: " + ", ".join(d.do_zadania))
    if d.wczesniejsze:
        opisy = [_opis(n, p, d.zlecajacy) for n, p in d.wczesniejsze]
        wynik.append("Wcześniejsze pliki w rozmowie (od najnowszego): " + _lista(opisy))
    if d.niepobrane:
        opisy = [_opis(p.nazwa, p, d.zlecajacy, p.id) for p in d.niepobrane]
        wynik.append("Starsze pliki w rozmowie, jeszcze niepobrane (rozmowa_szukaj, pobierz=[numer]): " + _lista(opisy))
    if d.utracone:
        opisy = [f"{_opis(p.nazwa, p, d.zlecajacy)}: {powod}" for p, powod in d.utracone]
        wynik.append(f"Wcześniejsze pliki w rozmowie, których nie mam: {_lista(opisy)}. {POPROS}")
    if d.pozostale:
        wynik.append("Pozostałe pliki zlecenia: " + ", ".join(d.pozostale))
    return wynik


def podpisane(katalog: Path | None, obok: Path | None = None) -> list[str]:
    """Nazwy plików w katalogach, a przy wcześniejszych dopisek, że nie są z tej wiadomości."""
    d = podziel(katalog, obok)
    dawne = {n for n, _ in d.wczesniejsze} if d else set()
    nazwy = sorted({*_nazwy(katalog), *_nazwy(obok)})
    return [f"{n} (z wcześniejszej wiadomości)" if n in dawne else n for n in nazwy]
