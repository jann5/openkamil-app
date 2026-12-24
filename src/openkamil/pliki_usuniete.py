"""„Usuń” na ekranie „Pliki” i „Ostatnio usunięte”, z których plik wraca na swoje miejsce.

Usunięty plik od razu schodzi z oczu człowiekowi i Kamilowi: leży poza folderami zleceń, więc nie trafia do następnej
odpowiedzi, na telefon ani do szukania. Człowiek ma `DNI` na zmianę zdania, potem plik znika sam (`przechowywanie`).
Kosz systemu się do tego nie nadaje: na Macu wymaga osobnej zgody, a na serwerze i na innym dysku go nie ma.

Każdy plik ma własny folder: `<katalog danych>/pliki-usuniete/<id>/plik/<nazwa>` i obok `opis.json` ze starym miejscem.
Opis powstaje przed przeniesieniem, więc przerwana praca nie zostawia pliku, o którym nie wiadomo, skąd jest."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from openkamil import pliki_zlecen, przepisy
from openkamil.config import ustawienia
from openkamil.pliki_zlecen import BladPliku

log = logging.getLogger(__name__)

KATALOG = "pliki-usuniete"
DNI = 30
DOBA_S = 24 * 3600
OPIS = "opis.json"
ID = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True)
class Usuniety:
    id: str
    plik: Path
    klucz: str
    kiedy: float

    def dane(self) -> dict:
        return {
            "id": self.id,
            "nazwa": self.plik.name,
            "rozmiar": self.plik.stat().st_size,
            "usunieto": self.kiedy,
            "zniknie": self.kiedy + DNI * DOBA_S,
        }


def _korzen() -> Path:
    return ustawienia().katalog_danych / KATALOG


def _wczytaj(k: Path) -> Usuniety | None:
    """None: folder bez pliku albo bez opisu (praca przerwana w połowie). Sprzątają go porządki."""
    try:
        d = json.loads((k / OPIS).read_text(encoding="utf-8"))
        plik = next(p for p in (k / "plik").iterdir() if p.is_file() and not p.is_symlink())
        return Usuniety(k.name, plik, str(d["klucz"]), float(d["kiedy"]))
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def _wszystkie() -> list[Usuniety]:
    k = _korzen()
    foldery = [x for x in k.iterdir() if ID.match(x.name) and x.is_dir()] if k.is_dir() else []
    return sorted((u for x in foldery if (u := _wczytaj(x))), key=lambda u: u.kiedy, reverse=True)


def _po_id(id_: str) -> Usuniety:
    u = _wczytaj(_korzen() / id_) if ID.match(id_ or "") else None
    if u is None:
        raise BladPliku(404, "Tego pliku nie ma już w ostatnio usuniętych.")
    return u


def lista() -> list[dict]:
    """Ostatnio usunięte, od najnowszych."""
    return [u.dane() for u in _wszystkie()]


def jest(klucz: str) -> bool:
    """Czy plik o tym kluczu leży w ostatnio usuniętych (rozmowa nadal go pokazuje, a kliknięcie ma powiedzieć, gdzie
    jest)."""
    return any(u.klucz == klucz for u in _wszystkie())


def usun(klucz: str) -> dict:
    """Przenosi plik zlecenia do ostatnio usuniętych."""
    p = pliki_zlecen.sciezka(klucz)
    k = _korzen() / secrets.token_hex(8)
    try:
        (k / "plik").mkdir(parents=True)
        (k / OPIS).write_text(json.dumps({"klucz": klucz, "kiedy": time.time()}), encoding="utf-8")
        os.replace(p, k / "plik" / p.name)
    except OSError as e:
        shutil.rmtree(k, ignore_errors=True)
        log.warning("nie przeniesiono pliku do usuniętych", exc_info=True)
        raise BladPliku(
            409, f"Nie udało się usunąć pliku {p.name}. Zamknij program, w którym jest otwarty, i spróbuj jeszcze raz."
        ) from e
    return _po_id(k.name).dane()


def _wolne(cel: Path) -> Path:
    n = 2
    wolne = cel
    while wolne.exists() or wolne.is_symlink():
        wolne = cel.with_name(f"{cel.stem} ({n}){cel.suffix}")
        n += 1
    return wolne


def przywroc(id_: str) -> dict:
    """Plik wraca tam, gdzie był, więc działa też w rozmowie. Gdy leży tam już inny o tej nazwie, dostaje „(2)”."""
    u = _po_id(id_)
    dane = ustawienia().katalog_danych
    cel = dane / u.klucz
    if ".." in Path(u.klucz).parts or not any(
        cel.resolve().is_relative_to(k.resolve()) for k in pliki_zlecen._korzenie()
    ):
        raise BladPliku(404, "Tego pliku nie ma już w ostatnio usuniętych.")
    try:
        cel.parent.mkdir(parents=True, exist_ok=True)
        cel = _wolne(cel)
        os.replace(u.plik, cel)
    except OSError as e:
        log.warning("nie przywrócono pliku", exc_info=True)
        raise BladPliku(409, f"Nie udało się przywrócić pliku {u.plik.name}. Spróbuj jeszcze raz.") from e
    shutil.rmtree(_korzen() / u.id, ignore_errors=True)
    opis = pliki_zlecen.opis(cel)
    assert opis is not None  # noqa: S101 - cel leży w katalogach zleceń, sprawdzone wyżej
    return opis


def usun_na_zawsze(lista_id: list[str]) -> list[str]:
    """Zwraca zdania dla człowieka o plikach, z którymi się nie udało; reszta znika."""
    zniknely, bledy = [], []
    for id_ in dict.fromkeys(lista_id):
        try:
            u = _po_id(id_)
        except BladPliku as e:
            bledy.append(e.komunikat)
            continue
        try:
            shutil.rmtree(_korzen() / u.id)
            zniknely.append(u.klucz)
        except OSError:
            log.warning("nie usunięto pliku na zawsze", exc_info=True)
            bledy.append(f"Nie udało się usunąć pliku {u.plik.name}. Spróbuj jeszcze raz.")
    _zapomnij_przepisy(zniknely)
    return list(dict.fromkeys(bledy))


def _zapomnij_przepisy(klucze: list[str]) -> None:
    """Notatki, z czego powstał plik, mają w sobie jego dane. Znikają razem z ostatnim plikiem tego zlecenia; dopóki
    jest choć jeden (także w usuniętych), służą jego poprawkom."""
    if not klucze:
        return
    dane = ustawienia().katalog_danych
    zostaja = {(dane / u.klucz).parent for u in _wszystkie()}
    for folder in {(dane / k).parent for k in klucze} - zostaja:
        notatki = folder / przepisy.FOLDER
        if folder.parent != dane / pliki_zlecen.KORZEN_WYNIKOW or not notatki.is_dir():
            continue
        if not any(p.is_file() and not p.name.startswith(".") for p in folder.iterdir()):
            shutil.rmtree(notatki, ignore_errors=True)


def porzadki(teraz: float) -> int:
    """Po `DNI` dniach od usunięcia plik znika na zawsze. Zwraca, ile ich było."""
    k = _korzen()
    if not k.is_dir():
        return 0
    zniknely = []
    for x in list(k.iterdir()):
        u = _wczytaj(x) if x.is_dir() and not x.is_symlink() else None
        try:
            if (u.kiedy if u else x.lstat().st_mtime) > teraz - DNI * DOBA_S:
                continue
            shutil.rmtree(x) if x.is_dir() and not x.is_symlink() else x.unlink()
        except OSError:
            log.warning("nie usunięto starego pliku %s", x.name, exc_info=True)
            continue
        if u:
            zniknely.append(u.klucz)
    _zapomnij_przepisy(zniknely)
    return len(zniknely)
