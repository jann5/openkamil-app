"""Karta, która przyszła, bo osoba sama prosiła, żeby ją pytać: mówi, o którą prośbę chodzi, i jednym kliknięciem ją
kończy. Gdy osoba odwołała tu zgodę, to samo kliknięcie ją przywraca.

Bez tego Kamil pytałby w kółko o coś, o czym osoba dawno zapomniała, a ona musiałaby szukać ekranu zgód."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from openkamil.jezyk_okna import dwa, polacz, wersja, z_przekladem

if TYPE_CHECKING:
    from openkamil.szkice import Podglad, WidokSzkicu
    from openkamil.zgody import Decyzja, Zgoda

SKONCZONA = " Ta prośba już nie obowiązuje."
KLUCZ = "_prosba"  # w argumentach działania na karcie: którą prośbę kończy drugi przycisk
KONIEC, PRZYWROC, TERAZ = "koniec_prosby", "przywroc_zgode", "teraz"


def znacznik(kto: str, prosba: Zgoda | Any, decyzja: Decyzja | None) -> dict[str, Any] | None:
    """None: to nie jest prośba tej osoby (np. zasada zespołu), więc kliknięcie jej nie kończy, albo to zakaz, który
    osoba zdejmuje słowami."""
    from openkamil import decyzje, decyzje_bramka, zasada_pytania

    moje = zasada_pytania.klucze(kto)
    if decyzja is not None and decyzja.wpis is not None and not decyzja.wpis.dawny:
        w = decyzja.wpis
        if decyzje_bramka.zakaz(decyzja) or not {w.kto, w.udzielil} & moje:
            return None
        zdanie = decyzje.powod_pytania(w, kto)
        return _pola(decyzje_bramka.numer(w), zdanie, bool(w.granice.get("odwolana")))
    nr = str(getattr(prosba, "id", "") or "")
    if not nr.isdigit() or not any(z.id == int(nr) for z in zasada_pytania.jej(kto)):
        return None
    slowa = " ".join((prosba.cytat or "").split())
    slowa = slowa[:120].rstrip() + "…" if len(slowa) > 120 else slowa
    return _pola(nr, dwa("prosisz, żeby o to pytać: „{}”", slowa) if slowa else dwa(zasada_pytania.POWOD), False)


def _pola(nr: str, zdanie: str, przywroc: bool) -> dict[str, Any]:
    return {"nr": nr, "zdanie": wersja(zdanie, False), "en": wersja(zdanie, True), "przywroc": przywroc}


def oznacz(a: dict, podglad: Podglad, znak: dict[str, Any] | None) -> Podglad:
    from openkamil import karta_zbiorcza

    if znak is None:
        return podglad
    poz = a.get(karta_zbiorcza.KLUCZ)
    if isinstance(poz, list):
        for x in poz:
            x["argumenty"] = {**x["argumenty"], KLUCZ: znak}
    else:
        a[KLUCZ] = znak
        poz = [{"argumenty": a}]
    return z_wyborem(podglad, poz)


def _znaki(poz: Collection[dict]) -> list[dict]:
    znaki = {z["nr"]: z for x in poz if isinstance(z := x["argumenty"].get(KLUCZ), dict)}
    return list(znaki.values())


def nota(poz: Collection[dict]) -> str:
    zdania = [dwa("Pytam, bo {}.", z_przekladem(z["zdanie"], z["en"])) for z in _znaki(poz)]
    return polacz(*dict.fromkeys(zdania), sep="\n") if zdania else ""


def z_wyborem(podglad: Podglad, poz: Collection[dict]) -> Podglad:
    if not (znaki := _znaki(poz)):
        return podglad
    podglad = replace(podglad, tekst=polacz(nota(poz), "\n\n", podglad.tekst))
    if podglad.wybory:
        return podglad
    if all(z["przywroc"] for z in znaki):
        dalej = (PRZYWROC, dwa("Zatwierdź i przywróć zgodę"))
    else:
        dalej = (KONIEC, dwa("Zatwierdź i zakończ tę prośbę"))
    return replace(podglad, wybory=(dalej, (TERAZ, dwa("Zatwierdź"))))


def bez_noty(tekst: str, argumenty: dict) -> str:
    """Podgląd jednego działania bez zdania o prośbie: wspólna karta dopisuje je raz, na górze."""
    if zdanie := nota([{"argumenty": argumenty}]):
        for en in (False, True):
            tekst = tekst.removeprefix(f"{wersja(zdanie, en)}\n\n")
    return tekst


def po_kliknieciu(sz: WidokSzkicu) -> str:
    """Kończy prośby z tej karty, raz na całą kartę, i mówi, co teraz obowiązuje. Także wtedy, gdy sama czynność się nie
    udała: osoba powiedziała, że o to nie trzeba już pytać."""
    from openkamil import decyzje, karta_zbiorcza, szkice, zasada_pytania

    wybor = sz.argumenty.get(szkice.WYBOR)
    if wybor not in (KONIEC, PRZYWROC):
        return ""
    # Starsza zgoda wraca tylko wtedy, gdy przycisk to mówił.
    powod = decyzje.POMYLKA if wybor == PRZYWROC else decyzje.ODWOLANIE
    skonczone = wrocila = False
    for nr in (str(z["nr"]) for z in _znaki(karta_zbiorcza.pozycje(sz))):
        if not nr.startswith("d"):
            skonczone |= bool(zasada_pytania.cofnij(sz.kto, [int(nr)]))
        elif (wynik := decyzje.cofnij(int(nr[1:]), sz.kto, powod)) is not None:
            skonczone = True
            wrocila |= any(w.decyzja == decyzje.NIE_PYTAJ for w in wynik.wrocily)
    if wrocila:
        return dwa(" Zgoda wróciła, więc następnym razem zrobię to bez pytania.")
    return dwa(SKONCZONA) if skonczone else ""


__all__ = [
    "KLUCZ",
    "KONIEC",
    "PRZYWROC",
    "TERAZ",
    "bez_noty",
    "nota",
    "oznacz",
    "po_kliknieciu",
    "z_wyborem",
    "znacznik",
]
