"""„Usuń” przy wiadomości w aplikacji: jej treść nie idzie już do AI, także z tego, co leży obok rozmowy.

Rozmowa trzyma w polu `usuniete` same numery skasowanych wiadomości (bez treści). Gdy numer się pojawia, załączniki tej
wiadomości schodzą do „Ostatnio usunięte”, a ślad zatrzymanej albo przerwanej pracy nad nią znika, żeby następne zlecenie
go nie przejęło. Znika też czekająca prośba „Połącz…”, której kafelek zszedł razem z wiadomością: inaczej słowa osoby
zostałyby na dysku. Gdy numer znika („Cofnij”), załączniki i prośba wracają. Telefon, który o usunięciu jeszcze nie
wie albo wysyła zlecenie zrobione bez zasięgu, przysyła starą historię: `bez_usunietych` wyjmuje z niej te wiadomości.

Rozgałęziona rozmowa ma własny folder załączników. Dostaje kopie tylko tych, które są w jej wiadomościach."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from openkamil import karty_po_restarcie, pliki_usuniete, pliki_zlecen, slad_pracy, slowa_rozmow
from openkamil.config import ustawienia
from openkamil.pliki_zlecen import BladPliku

log = logging.getLogger(__name__)


def numery(dane: dict[str, Any] | None) -> set[int]:
    lista = (dane or {}).get("usuniete")
    return {n for n in lista if type(n) is int} if isinstance(lista, list) else set()


def bez_usunietych[T](usuniete: set[int], wpisy: Iterable[tuple[object, T]]) -> list[T]:
    """Wpisy historii (numer wiadomości, wpis) bez skasowanych. Starsza aplikacja numerów nie przysyła."""
    return [w for nr, w in wpisy if type(nr) is not int or nr not in usuniete]


def skasowane(zid: str | None) -> set[int]:
    """Numery wiadomości skasowanych w rozmowie z okna."""
    from openkamil.rozmowy_aplikacji import usuniete

    return usuniete(zid)


def _msgs(dane: dict[str, Any] | None) -> list[dict[str, Any]]:
    lista = (dane or {}).get("msgs")
    return [m for m in lista if isinstance(m, dict)] if isinstance(lista, list) else []


def _zalaczniki(msgs: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Nazwa pliku w folderze załączników rozmowy -> klucz, pod którym zna go wiadomość."""
    wynik: dict[str, str] = {}
    for m in msgs:
        for p in m.get("pliki") or [] if m.get("kto") == "ty" and isinstance(m.get("pliki"), list) else []:
            kl = p.get("klucz") if isinstance(p, dict) else None
            if isinstance(kl, str) and Path(kl).parts[:1] == (pliki_zlecen.KATALOG,):
                wynik[Path(kl).name] = kl
    return wynik


def _prosby(dane: dict[str, Any]) -> set[str]:
    """Numery próśb „Połącz…” i formularzy, których kafelki stoją w rozmowie."""
    listy = [x for m in _msgs(dane) if isinstance(x := m.get("prosby"), list)]
    formularze = {i for m in _msgs(dane) if isinstance(x := m.get("formularze"), list) for i in x if isinstance(i, str)}
    return formularze | {
        id_ for lista in listy for p in lista if isinstance(p, dict) and isinstance(id_ := p.get("id"), str)
    }


def _odloz_pliki(zid: str, nazwy: Iterable[str]) -> None:
    for n in nazwy:
        kl = pliki_zlecen.klucz(p) if (p := pliki_zlecen.katalog_wejscia(zid) / n).is_file() else None
        if kl:
            pliki_usuniete.usun(kl)


def _przywroc_pliki(zid: str, nazwy: Iterable[str]) -> None:
    k = pliki_zlecen.katalog_wejscia(zid)
    klucze = {pliki_zlecen.klucz(k / n): n for n in nazwy if not (k / n).exists()}
    wrocily = []
    for u in pliki_usuniete._wszystkie():  # od najnowszych: ten sam plik skasowany dwa razy wraca raz
        if (n := klucze.pop(u.klucz, None)) is not None:
            pliki_usuniete.przywroc(u.id)
            wrocily.append(n)
    if wrocily:
        pliki_zlecen.wczesniejsze(k, wrocily)


def _zapomnij_prace(zid: str, stare: list[dict[str, Any]], nowe: list[dict[str, Any]], skasowane: set[int]) -> None:
    """Zapisane kroki przerwanej pracy (z wynikami narzędzi) dostaje następne zlecenie w rozmowie. Praca nad skasowaną
    prośbą albo skasowana odpowiedź: nie ma czego kontynuować."""
    for i, m in enumerate(stare):
        if m.get("id") not in skasowane:
            continue
        dalej = [i + 1 + j for j, x in enumerate(stare[i + 1 :]) if x.get("kto") == "ty"]
        wymiana = stare[i : dalej[0]] if dalej else stare[i:]
        przerwana = any(x.get("dokoncz") or (x.get("przebieg") or {}).get("zatrzymane") for x in wymiana)
        if przerwana or (not dalej and not any(x.get("kto") == "pracuje" for x in nowe)):
            for kl in (f"aplikacja|{zid}", zid):  # z okna i z telefonu
                slad_pracy.koniec(kl, ok=True, oddane=True)
            return


def po_zapisie(zid: str, stare: dict[str, Any] | None, nowe: dict[str, Any]) -> None:
    """Po zapisaniu rozmowy. Kłopot z plikiem nie cofa zapisu: treść wiadomości i tak już zniknęła."""
    from openkamil import rozmowy_aplikacji

    try:
        if stare is None:
            _kopie_z_innej_rozmowy(zid, nowe)
            if isinstance(skad := nowe.get("kopiaZ"), str) and skad != zid:
                slowa_rozmow.po_rozgalezieniu(zid, skad, _msgs(nowe), rozmowy_aplikacji.wiadomosci(skad))
            return
        przed, po = numery(stare), numery(nowe)
        if przed == po:
            return
        zostaly = _zalaczniki(_msgs(nowe))
        if skasowane := po - przed:
            byly = [m for m in _msgs(stare) if m.get("id") in skasowane]
            slowa_rozmow.po_skasowaniu(zid, skasowane)
            _odloz_pliki(zid, _zalaczniki(byly).keys() - zostaly.keys())
            _zapomnij_prace(zid, _msgs(stare), _msgs(nowe), skasowane)
            karty_po_restarcie.odloz_okno(zid, _prosby(stare) - _prosby(nowe))
        if cofniete := przed - po:
            karty_po_restarcie.oddaj_okno(zid, _prosby(nowe) - _prosby(stare))
            _przywroc_pliki(zid, _zalaczniki(m for m in _msgs(nowe) if m.get("id") in cofniete))
    except (OSError, BladPliku):
        log.warning("nie uporządkowano plików po usunięciu wiadomości", exc_info=True)


def _kopie_z_innej_rozmowy(zid: str, dane: dict[str, Any]) -> None:
    """„Rozgałęź stąd”: załączniki wiadomości sprzed rozgałęzienia Kamil ma pod ręką także w nowej rozmowie."""
    k = pliki_zlecen.katalog_wejscia(zid)
    skopiowane = []
    for nazwa, kl in _zalaczniki(_msgs(dane)).items():
        zrodlo = ustawienia().katalog_danych / kl
        if zrodlo.parent == k or (k / nazwa).exists() or pliki_zlecen.klucz(zrodlo) != kl or not zrodlo.is_file():
            continue
        k.mkdir(parents=True, exist_ok=True)
        shutil.copy2(zrodlo, k / nazwa)
        skopiowane.append(nazwa)
    if skopiowane:
        pliki_zlecen.wczesniejsze(k, skopiowane)
