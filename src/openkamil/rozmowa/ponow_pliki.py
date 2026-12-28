"""Plik nie doszedł do rozmowy: wiadomość mówi o tym na początku i ma przycisk „Wyślij plik jeszcze raz”.

Wynik stałego zadania idzie najpierw tekstem, a plik do jego wątku, więc „w załączniku jest Excel” stoi w rozmowie, zanim
wiadomo, czy plik doszedł. Gdy nie doszedł, poprawiamy tę samą wiadomość, a po udanej próbie wraca jej pierwotna treść.
Działa w komunikatorze, który umie poprawić wiadomość i przyjąć kliknięcie (`pokaz_ponow`); w pozostałych powód idzie
osobną wiadomością. Zapis leży obok plików, w folderze zlecenia, więc znika razem z nimi."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import wysylka_plikow
from openkamil.db import sesja
from openkamil.jezyk_okna import wersja
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie, Zlecenie

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

NIE_TWOJE = "Ten plik może wysłać jeszcze raz tylko osoba, dla której go zrobiłem."
JUZ_IDZIE = "Już wysyłam ten plik."
NIE_MA = "Tego pliku już nie mam pod ręką. Poproś mnie o niego jeszcze raz."
DALEJ_NIE = "Plik dalej nie doszedł: {}. Możesz kliknąć jeszcze raz za chwilę."
_ZNAK = re.compile(r"[0-9a-f]{16}")
PRZERWANE_S = 900  # Kamil zgasł w trakcie wysyłania: po tym czasie przycisk działa znowu


@dataclass(frozen=True)
class Zapis:
    m: Miejsce
    nr: str  # wiadomość z wynikiem
    kto: str
    tekst: str  # jej pierwotna treść, tak jak poszła do komunikatora
    dziennik: str  # i tak, jak stoi w historii
    wzmianka: str | None
    en: bool
    pliki: tuple[Path, ...]


@dataclass(frozen=True)
class Proba:
    tekst: str = ""  # odpowiedź tylko dla osoby, która kliknęła
    zapis: Zapis | None = None  # wysłane: wiadomość wraca do pierwotnej treści


def _zapisz(z: Zapis) -> str | None:
    from openkamil import pliki_oddane

    folder = z.pliki[0].parent
    if any(p.parent != folder for p in z.pliki) or folder.parent.resolve() != pliki_oddane._korzen().resolve():
        return None  # plik spoza folderu zlecenia: nie wiadomo, jak długo zostanie
    znak = secrets.token_hex(8)
    m = z.m
    d = {
        "miejsce": [m.kanal, m.zespol, m.rozmowa, m.watek],
        "nr": z.nr,
        "kto": z.kto,
        "tekst": z.tekst,
        "dziennik": z.dziennik,
        "wzmianka": z.wzmianka,
        "en": z.en,
        "pliki": [p.name for p in z.pliki],
    }
    cel = folder / pliki_oddane.FOLDER / f"ponow-{znak}.json"
    cel.parent.mkdir(exist_ok=True)
    cel.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return znak


def _sciezka(znak: str, stan: str) -> Path | None:
    from openkamil import pliki_oddane

    if not _ZNAK.fullmatch(znak):
        return None
    return next(pliki_oddane._korzen().glob(f"*/{pliki_oddane.FOLDER}/ponow-{znak}.{stan}"), None)


def _wczytaj(plik: Path) -> Zapis | None:
    try:
        d = json.loads(plik.read_text(encoding="utf-8"))
        pliki = tuple(plik.parent.parent / Path(str(n)).name for n in d["pliki"])
        if not pliki or not all(p.is_file() and not p.is_symlink() for p in pliki):
            return None
        return Zapis(
            Miejsce(*d["miejsce"]), d["nr"], d["kto"], d["tekst"], d["dziennik"], d["wzmianka"], bool(d["en"]), pliki
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def popraw_historie(m: Miejsce, nr: str, tekst: str) -> None:
    """Historia rozmowy mówi to samo, co wiadomość: Kamil przy następnym zleceniu wie, czy plik doszedł."""
    with sesja() as s:
        z = Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.EDYCJA, nr, tekst=tekst, od_kamila=True)
        dziennik.dopisz(s, z, m.watek)


def po_porazce(
    rozmowa: Rozmowa,
    zl: Zlecenie,
    m: Miejsce,
    nr: str,
    wyslany: str,
    tekst: str,
    wzmianka: str | None,
    powod: str,
    pliki: tuple[Path, ...],
) -> bool:
    """Wiadomość `nr` zaczyna się od prawdy o pliku. `wyslany`: jej treść bez dopisku, `tekst`: ta sama w historii.
    False: komunikator tego nie umie albo się nie udało, więc człowiek ma dostać osobną wiadomość."""
    from openkamil import kolejka

    pokaz = getattr(rozmowa.kanal, "pokaz_ponow", None)
    if pokaz is None or not zl.zlecajacy:
        return False
    en = kolejka.zleca_po_angielsku(zl)
    nie_poszly = tuple(powod.nie_poszly if isinstance(powod, wysylka_plikow.NieDoszly) else pliki)
    poczatek = str(wersja(wysylka_plikow.w_wiadomosci(powod, pliki), en))
    try:
        # Te, które mogły dojść, drugi raz nie idą: wtedy sama prawda, bez przycisku.
        znak = _zapisz(Zapis(m, nr, zl.zlecajacy, wyslany, tekst, wzmianka, en, nie_poszly)) if nie_poszly else None
        if not pokaz(m, nr, poczatek, wyslany, wzmianka, znak, len(nie_poszly), en):
            return False
    except Exception as e:  # noqa: BLE001  (powód pójdzie osobną wiadomością)
        log.warning("wiadomość o pliku, który nie doszedł: %s", type(e).__name__)
        return False
    try:
        popraw_historie(m, nr, f"{poczatek}\n\n{tekst}")
    except Exception:  # noqa: BLE001  (człowiek widzi już poprawioną wiadomość)
        log.warning("historia wiadomości o pliku", exc_info=True)
    return True


def wyslij(rozmowa: Rozmowa, znak: str, kto: str) -> Proba:
    """Kliknięty przycisk: te same pliki jeszcze raz do tego samego wątku."""
    from openkamil.jezyk_okna import dwa, po_angielsku, z_przekladem

    if (plik := _sciezka(znak, "json")) is None and (plik := _sciezka(znak, "wysylam")) is not None:
        if time.time() - plik.stat().st_mtime < PRZERWANE_S:
            return Proba(JUZ_IDZIE)
    if plik is None:
        return Proba(NIE_MA)
    if (z := _wczytaj(plik)) is None:
        return Proba(NIE_MA)

    def slowa(t: Any) -> str:
        return str(wersja(t if not isinstance(t, str) else dwa(t), z.en))

    if kto != z.kto:
        return Proba(slowa(NIE_TWOJE))
    zajete = plik.with_suffix(".wysylam")
    try:
        os.utime(plik)
        plik.rename(zajete)  # drugi klik w tej samej chwili już go nie znajdzie
    except OSError:
        return Proba(slowa(JUZ_IDZIE))
    try:
        powod = rozmowa._wyslij_pliki(z.m, z.pliki, z.kto)
    except BaseException:
        zajete.rename(plik.with_suffix(".json"))
        raise
    if powod is not None and not (isinstance(powod, wysylka_plikow.NieDoszly) and powod.niepewne):
        zajete.rename(plik.with_suffix(".json"))
        return Proba(str(wersja(dwa(DALEJ_NIE, z_przekladem(str(powod), po_angielsku(str(powod)))), z.en)))
    zajete.unlink(missing_ok=True)
    if powod is not None:  # Slack zamilkł: plik mógł dojść, więc nie wysyłamy go trzeci raz
        return Proba(str(wersja(wysylka_plikow.dla_czlowieka(powod, z.pliki), z.en)), z)
    try:
        popraw_historie(z.m, z.nr, z.dziennik)
    except Exception:  # noqa: BLE001  (plik już jest w wątku)
        log.warning("historia wiadomości o pliku", exc_info=True)
    return Proba(zapis=z)
