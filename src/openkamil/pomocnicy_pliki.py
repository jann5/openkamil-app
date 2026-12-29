"""Pliki między Kamilem a pomocnikiem (pomocnicy.py).

Na start pomocnik dostaje wszystkie pliki zlecenia: załączniki człowieka, to, co Kamil wziął już z maila albo z dysku, i
to, co sam zrobił. Na koniec wraca wszystko, co pomocnik zrobił i co zdobył po drodze, więc Kamil otworzy to i wyśle tak
jak własne pliki. Sprawdzający z innej firmy AI dostaje tylko pliki wskazane w wywołaniu (`tylko`), a bez nich pusty
folder i ani jednej nazwy. Pliki są dowiązaniami twardymi, więc nie zajmują miejsca drugi raz; na innym dysku to zwykłe kopie.

Miejsce pracy pomocnika (`Stanowisko`) zostaje do końca zlecenia: po przerwie i po dopisku pracuje dalej na swoich
plikach. Sprząta je udany koniec zlecenia (slad_pracy.koniec), a po porzuconym przechowywanie.py.
"""

from __future__ import annotations

import filecmp
import os
import shutil
import tempfile
import threading
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import pliki
from openkamil.config import ustawienia

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.pomocnicy import Pomocnik

MAX_NAZW = 60  # tyle nazw plików widać w poleceniu; pełną listę pokazuje plik_czytaj

PREFIKS = "pomocnik-"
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


@dataclass
class Stanowisko:
    """Miejsce pracy jednego pomocnika."""

    cwd: Path  # folder programu AI; ta sama ścieżka po przerwie, bo program szuka po niej swojej rozmowy
    folder: Path  # w danych Kamila: `pliki` (co dostał) i `wyniki` (co zrobił i zdobył)
    wydane: dict[str, int] = field(default_factory=dict)  # co dostał: nazwa i numer pliku, żeby na koniec poznać nowe
    zrobione: list[Path] = field(default_factory=list)  # ta sama lista, co `Praca.pliki` jego sesji

    @property
    def pliki(self) -> Path:
        return self.folder / "pliki"

    @property
    def wyniki(self) -> Path:
        return self.folder / "wyniki"

    def przygotuj(self) -> None:
        """Foldery istnieją, także gdy system posprzątał je w czasie przerwy."""
        for k in (self.cwd, self.pliki, self.wyniki):
            k.mkdir(mode=0o700, parents=True, exist_ok=True)

    def zapis(self) -> dict:
        return {
            "cwd": str(self.cwd),
            "folder": str(self.folder),
            "wydane": self.wydane,
            "zrobione": [f.name for f in self.zrobione],
        }

    @classmethod
    def z_zapisu(cls, d: object) -> Stanowisko | None:
        if not isinstance(d, dict) or not d.get("cwd") or not d.get("folder"):
            return None
        s = cls(Path(d["cwd"]), Path(d["folder"]), dict(d.get("wydane") or {}))
        if not all(k.name.startswith(PREFIKS) for k in (s.cwd, s.folder)):
            return None
        s.zrobione = [f for n in d.get("zrobione") or [] if (f := s.wyniki / Path(n).name).is_file()]
        return s

    def sprzatnij(self) -> None:
        for k in (self.cwd, self.folder):
            shutil.rmtree(k, ignore_errors=True)


def stanowisko(baza: Path) -> Stanowisko:
    """Nowe miejsce pracy. Pliki leżą w danych Kamila, żeby porzucone zniknęły razem z resztą starych plików."""
    dane = ustawienia().katalog_danych / "niedokonczone"
    dane.mkdir(parents=True, exist_ok=True)
    return Stanowisko(
        Path(tempfile.mkdtemp(prefix=PREFIKS, dir=baza)), Path(tempfile.mkdtemp(prefix=PREFIKS, dir=dane))
    )


def posprzataj(czesci: Iterable[dict]) -> None:
    """Miejsca pracy z zapisu części: zlecenie skończone, nikt do nich nie wróci."""
    for c in czesci:
        if (s := Stanowisko.z_zapisu(c.get("stanowisko"))) is not None:
            s.sprzatnij()


def dostaw(praca: Praca, s: Stanowisko, tylko: tuple[Path, ...] | None = None) -> list[str]:
    """Kładzie u pomocnika pliki zlecenia, których jeszcze nie ma albo które od tamtej pory się zmieniły. Oddaje ich
    nazwy."""
    bylo = s.wydane
    s.wydane = wydaj(praca, s.pliki, tylko, bylo)
    return [n for n, nr in s.wydane.items() if bylo.get(n) != nr]


def wydaj(
    praca: Praca, folder: Path, tylko: tuple[Path, ...] | None = None, bylo: dict[str, int] | None = None
) -> dict[str, int]:
    """Kładzie pliki zlecenia w `folder` pomocnika: wszystkie albo `tylko` wskazane. Zwraca, co położył (nazwa i
    numer pliku), żeby na koniec poznać nowe. `bylo`: co leży tu z poprzedniego razu; jego własnych zmian nie rusza."""
    zajete: set[str] = set()
    wydane = dict(bylo or {})
    for f in [f for k in praca.katalogi() for f in _zwykle(k)] if tylko is None else tylko:
        if klucz(f.name) in zajete:
            continue  # wcześniejszy folder ma nowszą wersję pliku o tej nazwie
        cel = folder / f.name
        try:
            if cel.exists():
                if wydane.get(f.name) != cel.stat().st_ino or filecmp.cmp(f, cel, shallow=False):
                    zajete.add(klucz(f.name))
                    continue
                cel.unlink()
            _poloz(f, cel)
        except FileNotFoundError:  # Kamil właśnie zastępuje ten plik
            continue
        zajete.add(klucz(f.name))
        wydane[f.name] = cel.stat().st_ino
    return wydane


def nota(*foldery: Path) -> str:
    """Dopisek do polecenia: jakie pliki pomocnik ma pod ręką."""
    if not (nazwy := pliki.lista(list(foldery))):
        return ""
    reszta = f" i {len(nazwy) - MAX_NAZW} innych" if len(nazwy) > MAX_NAZW else ""
    return f"\n\n[Pliki z tego zlecenia, otwierasz je przez plik_czytaj: {', '.join(nazwy[:MAX_NAZW])}{reszta}]"


def nota_nowych(nazwy: list[str]) -> str:
    """Dla pomocnika, który już pracował: co doszło do plików zlecenia od tamtej pory."""
    reszta = f" i {len(nazwy) - MAX_NAZW} innych" if len(nazwy) > MAX_NAZW else ""
    return f"[Nowe pliki w tym zleceniu, otwierasz je przez plik_czytaj: {', '.join(nazwy[:MAX_NAZW])}{reszta}]"


def odbierz(pm: Pomocnik, praca: Praca, jego: Praca, wydane: dict[str, int]) -> None:
    """Przenosi do zlecenia pliki, które pomocnik zrobił (`pm.pliki`) i które zdobył po drodze (`pm.zdobyte`). Po
    dopisku oddaje je drugi raz: nowa wersja zajmuje miejsce jego poprzedniej, chyba że Kamil już ją zmienił."""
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
        nowe = [_wstaw(pm, f, cel, [cel]) for f in zrobione]
        wziete = [_wstaw(pm, f, cel, praca.katalogi()) for f in zdobyte]
        pm.pliki = list(dict.fromkeys([*(p for p in pm.pliki if p not in wziete), *nowe]))
        pm.zdobyte = list(dict.fromkeys([*(p for p in pm.zdobyte if p not in nowe), *wziete]))


def _stan(f: Path) -> list[int]:
    s = f.stat()
    return [s.st_ino, s.st_mtime_ns, s.st_size]


def _wstaw(pm: Pomocnik, f: Path, cel: Path, katalogi: list[Path]) -> Path:
    if (dawny := pm.oddane.get(f.name)) and (p := cel / dawny[0]).is_file() and _stan(p) == dawny[1]:
        if not filecmp.cmp(f, p, shallow=False):
            tmp = cel / f".{p.name}.nowy"
            tmp.unlink(missing_ok=True)
            _poloz(f, tmp)
            os.replace(tmp, p)
        jest = p
    else:
        jest = _pod_wolna_nazwa(pm, f, cel, katalogi)
    if jest.parent == cel:
        pm.oddane[f.name] = [jest.name, _stan(jest)]
    return jest


def _pod_wolna_nazwa(pm: Pomocnik, f: Path, cel: Path, katalogi: list[Path]) -> Path:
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
