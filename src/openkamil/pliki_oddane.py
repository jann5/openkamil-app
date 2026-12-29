"""Pliki, które Kamil zrobił wcześniej: w tej samej rozmowie są pod ręką, z innych da się je pobrać.

Człowiek pisze „dodaj jeszcze kolumnę” pod plikiem sprzed minuty. W Slacku plik jest w wątku, więc przychodzi razem z
nim. Okno aplikacji, telefon i pozostałe komunikatory dawały następnemu zleceniu tylko pliki od człowieka, więc Kamil
nie znajdował własnej pracy. Tu:
- `oddane` zapamiętuje, do której rozmowy z komunikatora poszły gotowe pliki (obok nich, w folderze zlecenia, więc zapis
  znika razem z nimi); w aplikacji mówi to sama rozmowa;
- `zostaly` zapamiętuje tam też pliki, które powstały, ale do rozmowy nie poszły (wybor_plikow.py): „wyślij mi ten plik”
  działa także później. Widzi je tylko ten, dla kogo powstały;
- `juz_oddany` mówi, czy ta sama treść doszła już do tej rozmowy, więc nic nie przychodzi drugi raz;
- `dolacz` kładzie pliki z tej rozmowy obok załączników następnego zlecenia (`Praca.dawne`). To kopie: praca na nich
  nie zmienia pliku, który człowiek już dostał. Na liście plików są wśród wcześniejszych, z datą i autorem Kamil;
- uruchomienie stałego zadania dostaje tak samo pliki z poprzedniego uruchomienia (rutyny/przebieg.py);
- `z_aplikacji` i `z_komunikatorow` mówią rozmowa_szukaj, jakie pliki były w dawnej rozmowie.
Kto co widzi, rozstrzyga ten, kto pyta: `dolacz` bierze tylko tę rozmowę, a dawne_rozmowy pilnują swoich granic."""

from __future__ import annotations

import filecmp
import hashlib
import json
import logging
import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import nazwy_plikow, pliki_rozmowy, pliki_zlecen, wybor_plikow
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji
from openkamil.kanaly.slack import _bezpieczna_nazwa

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

FOLDER, ZAPIS = ".oddane", "rozmowa.json"
MAX_PLIKOW = 10  # najnowsze pliki Kamila z tej rozmowy; starsze pokaże rozmowa_szukaj
MAX_RAZEM = 100 * 1024 * 1024
APLIKACJA = "aplikacja"  # „kanał” w zapisie o plikach, które zostały u Kamila; o wysłanych mówi tam sama rozmowa
# W rozmowie prywatnej człowiek rzadko odpowiada na konkretną wiadomość: „ten plik” to zwykle coś z ostatniej doby.
PRYWATNIE_WSTECZ = timedelta(hours=24)


@dataclass(frozen=True)
class Plik:
    sciezka: Path
    od_kamila: bool
    kiedy: datetime
    dla: str = ""  # kto zlecił (numer osoby w komunikatorze)
    wyslany: bool = True  # False: powstał, ale do rozmowy nie poszedł
    odcisk: str = ""  # treść w chwili wysłania; puste: nie wiadomo

    @property
    def znak(self) -> str:
        return "p" + hashlib.sha256(str(self.sciezka).encode()).hexdigest()[:8]


def _plik(sciezka: Path, od_kamila: bool, dla: str = "", wyslany: bool = True, odcisk: str = "") -> Plik:
    return Plik(sciezka, od_kamila, datetime.fromtimestamp(sciezka.stat().st_mtime, UTC), dla, wyslany, odcisk)


def _najnowsze(pliki: Iterable[Plik]) -> list[Plik]:
    """Przy tej samej godzinie (zegar plików na Windowsie skacze co ok. 15 ms) nowszy jest plik z dalszej wiadomości."""
    return sorted(list(dict.fromkeys(pliki))[::-1], key=lambda f: (f.kiedy, f.wyslany), reverse=True)


# --- komunikatory: zapis obok gotowych plików -------------------------------------------------------------------------
def _korzen() -> Path:
    return ustawienia().katalog_danych / pliki_zlecen.KORZEN_WYNIKOW


def _wczytaj(zapis: Path) -> dict[str, Any]:
    try:
        d = json.loads(zapis.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("pliki"), list) else {}
    except (OSError, ValueError):
        return {}


def oddane(m: Miejsce, pliki: Iterable[Path], kto: str = "") -> None:
    """Te pliki właśnie doszły do rozmowy. Kłopot z zapisem nie zatrzymuje odpowiedzi."""
    d = {"kanal": m.kanal, "zespol": m.zespol, "rozmowa": m.rozmowa, "watek": m.watek, "kto": kto}
    _zapamietaj(d, pliki, True)


def zostaly(p: Praca, pliki: Iterable[Path]) -> None:
    """Te pliki powstały w zleceniu, a człowiek ich nie dostał (`oddane` zdejmie te, które dojdą). Rutyna trzyma swoje w pamięci zadania (przebieg.py)."""
    if p.rutyna is not None or p.pomocnik:
        return
    if (m := p.miejsce) is not None:
        d = {"kanal": m.kanal, "zespol": m.zespol, "rozmowa": m.rozmowa, "watek": m.watek, "kto": _kto(p)}
    elif p.aplikacja:
        d = {"kanal": APLIKACJA, "zespol": "", "rozmowa": p.aplikacja, "watek": "", "kto": ""}
    else:
        return
    _zapamietaj(d, pliki, False)


def _kto(p: Praca) -> str:
    return p.zlecajacy.split(":", 2)[-1]


def _zapamietaj(d: dict[str, str], pliki: Iterable[Path], wyslane: bool) -> None:
    try:
        for p in pliki:
            if p.parent.parent.resolve() != _korzen().resolve():
                continue  # plik spoza folderów zleceń: nie wiadomo, jak długo zostanie
            zapis = p.parent / FOLDER / ZAPIS
            zapis.parent.mkdir(exist_ok=True)
            stare = _wczytaj(zapis)
            if not all(stare.get(k) == v for k, v in d.items()):
                stare = {}
            nazwy, u_kamila = set(stare.get("pliki", ())), set(stare.get("zostaly", ()))
            odciski = dict(stare.get("odciski") or {})
            if wyslane:
                nazwy.add(p.name)
                u_kamila.discard(p.name)
                odciski[p.name] = wybor_plikow.odcisk(p)
            elif p.name not in nazwy:
                u_kamila.add(p.name)
            calosc = {**d, "pliki": sorted(nazwy), "zostaly": sorted(u_kamila), "odciski": odciski}
            tmp = zapis.with_suffix(".tmp")
            tmp.write_text(json.dumps(calosc, ensure_ascii=False), encoding="utf-8")
            tmp.replace(zapis)
    except OSError:
        log.warning("nie zapisano, dokąd poszły pliki", exc_info=True)


Watek = tuple[str, str, str, str]  # kanał, zespół, rozmowa, wątek


def z_komunikatorow(*, niewyslane: bool = False) -> dict[Watek, list[Plik]]:
    """Pliki Kamila ze wszystkich wątków naraz (jeden przegląd folderów), w każdym od najnowszych.
    `niewyslane`: także te, które zostały u Kamila. Kto o nie pyta, pilnuje, żeby widziała je tylko osoba `dla`."""
    watki: dict[Watek, list[Plik]] = {}
    for zapis in _korzen().glob(f"*/{FOLDER}/{ZAPIS}"):
        d = _wczytaj(zapis)
        odciski = d.get("odciski") if isinstance(d.get("odciski"), dict) else {}
        for pole in ("pliki", "zostaly") if niewyslane else ("pliki",):
            for nazwa in d.get(pole) or ():
                f = zapis.parent.parent / Path(str(nazwa)).name
                if f.is_file() and not f.is_symlink():
                    klucz = tuple(str(d.get(k) or "") for k in ("kanal", "zespol", "rozmowa", "watek"))
                    odcisk = str(odciski.get(nazwa) or "")
                    plik = _plik(f, True, str(d.get("kto") or ""), pole == "pliki", odcisk)
                    watki.setdefault(klucz, []).append(plik)
    return {k: _najnowsze(v) for k, v in watki.items()}


# --- okno aplikacji i telefon: mówi sama rozmowa ----------------------------------------------------------------------
def z_aplikacji(id_: str, dane: dict[str, Any] | None = None) -> list[Plik]:
    """Pliki rozmowy z okna: Kamila (wysłane i te, które u niego zostały) i dołączone przez człowieka, od najnowszych."""
    if dane is None:
        with sesja() as s:
            w = s.get(RozmowaAplikacji, id_)
            surowe = w.dane if w is not None else "{}"
        try:
            dane = json.loads(surowe)
        except ValueError:
            return []
    msgs = dane.get("msgs") if isinstance(dane, dict) else None
    znalezione = [_plik(f, True) for f in _kamila(msgs if isinstance(msgs, list) else [])]
    wyslane = {f.sciezka for f in znalezione}
    u_kamila = z_komunikatorow(niewyslane=True).get((APLIKACJA, "", id_, ""), [])
    znalezione += [f for f in u_kamila if f.sciezka not in wyslane]
    try:
        k = pliki_zlecen.wejscie(id_)
    except pliki_zlecen.BladPliku:  # rozmowa bez numeru, który może być folderem
        k = None
    if k is not None:
        znalezione += [_plik(f, False) for f in k.iterdir() if f.is_file() and not f.is_symlink()]
    return _najnowsze(znalezione)


def _kamila(msgs: list) -> Iterator[Path]:
    for m in msgs:
        if not isinstance(m, dict) or m.get("kto") != "kamil" or not isinstance(m.get("pliki"), list):
            continue
        for x in m["pliki"]:
            try:
                yield pliki_zlecen.sciezka(str(x["klucz"]))
            except (pliki_zlecen.BladPliku, KeyError, TypeError):  # usunięty z dysku albo stary zapis
                continue


# --- do zlecenia ------------------------------------------------------------------------------------------------------
def poloz(p: Praca, sciezka: Path) -> str | None:
    """Kopia pliku obok plików zlecenia. Zwraca nazwę, pod którą leży (inną, gdy tak nazywa się już inny plik).
    None: nie udało się go skopiować."""
    try:
        zajete: set[str] = set()
        for k in p.katalogi():
            for f in k.iterdir():
                if not f.is_file():
                    continue
                if f.stat().st_size == sciezka.stat().st_size and filecmp.cmp(f, sciezka, shallow=False):
                    return f.name
                zajete.add(nazwy_plikow.klucz(f.name))
        nazwa = sciezka.name
        if nazwy_plikow.klucz(nazwa) in zajete:
            nazwa = _bezpieczna_nazwa(nazwa, zajete)
        shutil.copy2(sciezka, p.folder_dawnych() / nazwa)
    except OSError:
        log.warning("nie skopiowano pliku z dawnej rozmowy", exc_info=True)
        return None
    if nazwa != sciezka.name:
        p.dawne_nazwy[nazwa] = sciezka.name
    return nazwa


def _poloz_od_kamila(p: Praca, f: Plik) -> str | None:
    """`poloz` i wpis na liście plików: z wcześniejszej wiadomości, zrobił go Kamil."""
    nazwa = poloz(p, f.sciezka)
    if nazwa and p.dawne is not None and (kopia := p.dawne / nazwa).is_file():
        skad = pliki_rozmowy.Pochodzenie(
            f.znak, f.sciezka.name, f.kiedy.timestamp(), pliki_rozmowy.KAMIL, niewyslany=not f.wyslany
        )
        pliki_rozmowy.dopisz(kopia, skad)
    return nazwa


def z_zatrzymanej(p: Praca, pliki: Iterable[Path], nieoddane: Iterable[str] = ()) -> dict[str, str]:
    """Pliki pracy, którą człowiek zatrzymał, obok plików nowego zlecenia: nazwa -> nazwa kopii. Same nie wychodzą.
    `nieoddane`: nazwy tych, których nie dostał."""
    nazwy: dict[str, str] = {}
    razem = 0
    oddane_wczesniej = {f.name for f in p.dawne.iterdir()} if p.dawne is not None else set()
    try:
        for f in _najnowsze(_plik(x, True, wyslany=x.name not in nieoddane) for x in pliki):
            razem += f.sciezka.stat().st_size
            if len(nazwy) >= MAX_PLIKOW or razem > MAX_RAZEM:
                break
            if nazwa := _poloz_od_kamila(p, f):
                nazwy[f.sciezka.name] = nazwa
                nowa = nazwa not in oddane_wczesniej or not f.wyslany
                if nowa and p.dawne is not None and (p.dawne / nazwa).is_file():
                    p.z_zatrzymanej.add(nazwa)
    except OSError:
        log.warning("pliki zatrzymanej pracy", exc_info=True)
    return nazwy


def _z_tej_rozmowy(p: Praca) -> list[Plik]:
    if p.rutyna is not None:  # nowa praca bez rozmowy: ma to, co oddało poprzednie uruchomienie
        from openkamil.rutyny import przebieg

        return _najnowsze(_plik(f, True) for f in przebieg.ostatnie_pliki(p.rutyna))
    # W Slacku wysłane pliki Kamila są w wątku i przychodzą razem z nim. Tych, które zostały u niego, tam nie ma.
    slack = p.miejsce is not None and p.miejsce.kanal == "slack"
    return [f for f in _tej_rozmowy(p) if not (slack and f.wyslany)]


def _tej_rozmowy(p: Praca) -> list[Plik]:
    m = p.miejsce
    if m is None:
        return z_aplikacji(p.aplikacja) if p.aplikacja else []
    if not m.watek:
        return []
    od, ja = p.start - PRYWATNIE_WSTECZ, _kto(p)
    return _najnowsze(
        f
        for (kanal, zespol, rozmowa, watek), pliki in z_komunikatorow(niewyslane=True).items()
        if (kanal, zespol, rozmowa) == (m.kanal, m.zespol, m.rozmowa)
        for f in pliki
        if (watek == m.watek or (p.gdzie.prywatna and f.kiedy >= od)) and (f.wyslany or f.dla == ja)
    )


def juz_oddany(p: Praca, plik: Path) -> Plik | None:
    """Ten sam plik (ta sama treść, choćby pod inną nazwą), który człowiek dostał już w tej rozmowie. Każde uruchomienie
    stałego zadania to nowa praca, więc oddaje swój wynik także wtedy, gdy nic się nie zmieniło."""
    if p.rutyna is not None:
        return None
    try:
        nowy = ""
        for f in _tej_rozmowy(p):
            if not (f.od_kamila and f.wyslany) or f.sciezka.suffix.lower() != plik.suffix.lower():
                continue
            if not f.odcisk and f.sciezka == plik:
                continue  # stary zapis bez odcisku: nie wiadomo, czy treść się od tamtej pory nie zmieniła
            nowy = nowy or wybor_plikow.odcisk(plik)
            if (f.odcisk or wybor_plikow.odcisk(f.sciezka)) == nowy:
                return f
    except Exception:  # noqa: BLE001  (lepiej wysłać drugi raz niż zgubić wynik)
        log.warning("nie sprawdzono, czy plik już poszedł", exc_info=True)
    return None


def dolacz(p: Praca) -> list[str]:
    """Najnowsza wersja każdego pliku, który Kamil zrobił w tej rozmowie. Kłopot nie zatrzymuje pracy.
    Zwraca nazwy tych, których człowiek jeszcze nie dostał."""
    niewyslane: list[str] = []
    try:
        widziane: set[str] = set()
        razem = 0
        for f in _z_tej_rozmowy(p):
            if not f.od_kamila or nazwy_plikow.klucz(f.sciezka.name) in widziane:
                continue
            if len(widziane) >= MAX_PLIKOW:
                break
            widziane.add(nazwy_plikow.klucz(f.sciezka.name))
            razem += f.sciezka.stat().st_size
            if razem > MAX_RAZEM:
                break
            if (nazwa := _poloz_od_kamila(p, f)) and not f.wyslany:
                niewyslane.append(nazwa)
    except Exception:  # noqa: BLE001  (bez dawnych plików zlecenie i tak ma się zacząć)
        log.warning("pliki z tej rozmowy", exc_info=True)
    return niewyslane
