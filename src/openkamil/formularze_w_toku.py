"""Dane z formularza dla pracy, która jeszcze trwa.

Formularz pokazuje się od razu, a Kamil robi dalej to, co od danych nie zależy. Gdy człowiek odpowie wcześniej, niż
praca się skończy, dane trafiają do niej tak jak dopisek w wątku. Nigdy nie rusza z nich druga praca obok."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from openkamil import pliki_rozmowy, pytania
from openkamil.rozmowa import przytoczone
from openkamil.sterowanie import Sterowanie, Zmiana

log = logging.getLogger(__name__)


def zmiana(a: pytania.Ankieta, w_toku: bool = True) -> Zmiana:
    """Dane dla modelu (`w_toku=False`: praca jest inna niż ta, która pytała, więc dostaje też treść zlecenia). Do
    zgody liczy się tylko to, co osoba napisała zdaniem w wątku, a nie wypełnione pola."""
    return Zmiana(pytania.polecenie_wznowienia(a, w_toku=w_toku), "\n".join(przytoczone.slowa((a.napisal,))))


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
    """Dane do pracy z kolejki, która wciąż trwa albo czeka na swoją kolej. False: skończyła się, trzeba ją wznowić."""
    from openkamil import kolejka

    k = kolejka.aktywna()
    if not a.formularz or a.zlecenie is None or k is None:
        return False
    if not daj_pliki(a, k.sterowanie(a.zlecenie)):
        k.zmien_dane(a.zlecenie, _do_czekajacej(a))  # praca jeszcze nie ruszyła: weźmie je na starcie
    return k.dopisz(a.zlecenie, zmiana(a)) is not None
