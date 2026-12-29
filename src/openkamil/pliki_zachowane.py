"""„Zachowaj” na ekranie „Pliki”: plik ze zlecenia nie znika sam po `przechowuj_pliki_dni`.

Surowe pliki zleceń wygasają (`przechowywanie`), bo nikt ich nie sprząta ręcznie. Gotowa umowa albo cennik to już nie
odpadek: człowiek widzi na liście, kiedy plik zniknie, i jednym kliknięciem go zostawia. Porządki idą całymi folderami
zleceń, więc zachowany plik zatrzymuje cały swój folder, a lista mówi o tym przy każdym pliku z tego folderu.
Tak samo stoją pliki odłożone do folderów (`pliki_foldery`) i ostatnie pliki stałego zadania, dopóki nie odda nowszych: następne uruchomienie na nich pracuje.

Zapis: `<katalog danych>/pliki-zachowane.json`, lista kluczy (`pliki_zlecen.klucz`). Klucz bez pliku nic nie trzyma."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from openkamil import pliki_usuniete, pliki_zlecen
from openkamil.config import ustawienia
from openkamil.pliki_zlecen import BladPliku

log = logging.getLogger(__name__)

PLIK = "pliki-zachowane.json"
DOBA_S = 24 * 3600
_blokada = threading.Lock()


def _klucze() -> set[str]:
    """OSError albo ValueError: zapisu nie da się odczytać, więc nie wiadomo, co człowiek kazał zostawić."""
    try:
        d = json.loads((ustawienia().katalog_danych / PLIK).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    if not isinstance(d, list):
        raise ValueError(PLIK)
    return {k for k in d if isinstance(k, str)}


def _bez_bledu() -> set[str]:
    try:
        return _klucze()
    except (OSError, ValueError):
        log.warning("nie odczytano listy zachowanych plików", exc_info=True)
        return set()


def _do_zmiany() -> set[str]:
    """Zachowane przed zmianą. Uszkodzony zapis: nie wiadomo, co człowiek kazał zostawić, więc zostaje wszystko, co jest
    na dysku. Pusta lista w tym miejscu skasowałaby przy porządkach pliki, które człowiek zachował."""
    try:
        return _klucze()
    except ValueError:
        log.warning("lista zachowanych plików jest uszkodzona, zachowuję wszystkie pliki", exc_info=True)
        return {o["klucz"] for o in pliki_zlecen.wszystkie()}
    except OSError as e:
        log.warning("nie odczytano listy zachowanych plików", exc_info=True)
        raise BladPliku(500, "Nie udało się tego zapisać. Spróbuj jeszcze raz.") from e


def zachowaj(klucze: list[str], tak: bool = True) -> list[str]:
    """Zachowuje pliki albo pozwala im znowu wygasnąć. Zwraca zdania dla człowieka o plikach, których już nie ma."""
    dobre, bledy = [], []
    for k in dict.fromkeys(klucze):
        try:
            pliki_zlecen.sciezka(k)
            dobre.append(k)
        except BladPliku as e:
            bledy.append(e.komunikat)
    dane = ustawienia().katalog_danych
    with _blokada:
        stare = _do_zmiany()
        nowe = stare | set(dobre) if tak else stare - set(dobre)
        # Plik w ostatnio usuniętych może wrócić, wtedy nadal jest zachowany.
        nowe = {k for k in nowe if (dane / k).is_file() or pliki_usuniete.jest(k)}
        obok = dane / f".{PLIK}.nowy"
        try:
            obok.write_text(json.dumps(sorted(nowe), ensure_ascii=False), encoding="utf-8")
            os.replace(obok, dane / PLIK)
        except OSError as e:
            log.warning("nie zapisano listy zachowanych plików", exc_info=True)
            raise BladPliku(500, "Nie udało się tego zapisać. Sprawdź, czy na dysku jest wolne miejsce.") from e
    return list(dict.fromkeys(bledy))


def _folder(klucz: str) -> Path:
    """Folder zlecenia, który porządki usuwają w całości."""
    return ustawienia().katalog_danych.joinpath(*klucz.split("/")[:2])


def _zatrzymane(klucze: set[str]) -> set[Path]:
    from openkamil import pliki_foldery
    from openkamil.rutyny import przebieg

    dane = ustawienia().katalog_danych
    odlozone = pliki_foldery.pliki_w_folderach().keys()
    return {_folder(k) for k in klucze | odlozone | przebieg.klucze_plikow() if (dane / k).is_file()}


def foldery() -> set[Path] | None:
    """Foldery zleceń, których porządki nie ruszają. None: zapisu nie da się odczytać, więc nie wolno usuwać żadnego."""
    try:
        return _zatrzymane(_klucze())
    except (OSError, ValueError):
        log.exception("nie odczytano listy zachowanych plików, pliki zleceń zostają")
        return None


def terminy(pliki: list[dict]) -> list[dict]:
    """Do opisów plików dopisuje `zachowany` i `zniknie` (sekundy unix; None, gdy plik sam nie zniknie)."""
    from openkamil.przechowywanie import najnowszy

    dni = ustawienia().przechowuj_pliki_dni
    klucze = _bez_bledu()
    try:
        stoja = _zatrzymane(klucze)
    except (OSError, ValueError):  # porządki też wtedy stoją (`foldery`), więc żadnego terminu nie ma
        log.warning("nie odczytano folderów plików", exc_info=True)
        dni, stoja = 0, set()
    znikna: dict[Path, float | None] = {}
    for o in pliki:
        f = _folder(o["klucz"])
        if f not in znikna:
            try:
                znikna[f] = None if dni <= 0 or f in stoja else najnowszy(f) + dni * DOBA_S
            except OSError:  # zniknął w trakcie czytania
                znikna[f] = None
        o["zachowany"] = o["klucz"] in klucze
        o["zniknie"] = znikna[f]
    return pliki
