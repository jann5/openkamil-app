"""Odpowiedzi z karty albo formularza dla pracy, która jeszcze trwa.

Karta pokazuje się od razu, a Kamil robi dalej to, co od odpowiedzi nie zależy. Gdy człowiek odpowie wcześniej, niż
praca się skończy, odpowiedzi trafiają do niej tak jak dopisek w wątku. Nigdy nie rusza z nich druga praca obok."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from openkamil import pliki_rozmowy, pytania
from openkamil.rozmowa import przytoczone
from openkamil.sterowanie import Sterowanie, Zmiana

log = logging.getLogger(__name__)


def zmiana(a: pytania.Ankieta, w_toku: bool = True) -> Zmiana:
    """Odpowiedzi dla modelu (`w_toku=False`: praca jest inna niż ta, która pytała, więc dostaje też treść zlecenia).
    Do zgody wprost liczą się słowa, które osoba sama napisała; kliknięcie na karcie znaczy tyle co przy wznowieniu
    (`karta`), a wypełnione pola formularza nic."""
    a = replace(a, odpowiedzi=list(a.odpowiedzi))  # jedna chwila: kliknięcie obok nie zmienia tekstu w połowie
    od = a.przekazane if w_toku else 0
    slowa = "\n".join(przytoczone.slowa((a.napisal,))) if a.formularz else pytania.slowa_czlowieka(a, "", od)
    tekst = pytania.polecenie_wznowienia(a, w_toku=w_toku)
    return Zmiana(tekst, slowa, karta=not a.formularz, ankieta=a.id, ile=a.nr)


def daj_pliki(a: pytania.Ankieta, sterowanie: Sterowanie | None) -> bool:
    """Pliki z formularza do załączników trwającej pracy. False: nie ma tam na nie miejsca."""
    if a.pliki is None:
        return True
    daj = getattr(sterowanie, "daj_pliki", None)
    if daj is None:
        return False
    try:
        daj(a.pliki)
    except OSError:
        log.exception("pliki z formularza %s", a.id)
        return False
    return True


def _do_czekajacej(a: pytania.Ankieta) -> Callable[[dict], None]:
    def wpisz(d: dict) -> None:
        if d.get("zalaczniki") and Path(d["zalaczniki"]).is_dir():
            pliki_rozmowy.daj_do_zadania(Path(d["zalaczniki"]), a.pliki)
        else:
            d["zalaczniki"] = str(a.pliki)

    return wpisz


def dopisz(a: pytania.Ankieta) -> bool:
    """Odpowiedzi do pracy z kolejki, która wciąż trwa albo czeka na swoją kolej. False: skończyła się, trzeba ją
    wznowić."""
    from openkamil import kolejka

    k = kolejka.aktywna()
    if a.zlecenie is None or k is None:
        return False
    with a.dostawa:  # dwie odpowiedzi naraz: każda dochodzi do pracy raz
        if not a.formularz and a.przekazane >= a.nr:
            return True  # zabrała je dostawa, która szła tuż przed tą
        if not daj_pliki(a, k.sterowanie(a.zlecenie)):
            k.zmien_dane(a.zlecenie, _do_czekajacej(a))  # praca jeszcze nie ruszyła: weźmie je na starcie
        z = zmiana(a)
        if k.dopisz(a.zlecenie, z) is None:
            return False
        a.przekazane = z.ile
    return True
