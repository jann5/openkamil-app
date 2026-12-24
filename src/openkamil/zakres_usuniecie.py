"""Co kończy się razem z usuniętym stałym zadaniem i co z niego do tej chwili wyszło.

- Zgoda jednorazowa dana przy zadaniu („wyślij jeszcze dziś do pozostałych 37 osób z arkusza”) powstaje często w innej
  rozmowie i nie ma numeru zadania. Poznajemy ją po tym, że powstała po nim, jest od tej samej osoby, na tę samą listę i na
  te same działania. Kończy się razem z nim: osoba, która je usuwa, nie spodziewa się dalszych maili.
- `stan` liczy z dziennika i z kart, co wyszło, co nie i które karty osoba zatwierdziła. Kamil dostaje to przy
  usuwaniu, więc nie odpowiada z pamięci."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import PurePath
from typing import Any

from sqlalchemy import select

from openkamil import czekajace_karty, karta_zbiorcza, szkice, zakres, zakres_ciag, zakres_raport, zgody
from openkamil.db import sesja
from openkamil.db.modele import DzialanieBezPytania, Rutyna, Szkic, ZgodaStala

log = logging.getLogger(__name__)


def _lista(z: zakres.Zakres) -> str | frozenset[str]:
    """Do kogo idzie: plik z listą, a bez niego opis grupy albo podani wprost."""
    if z.zrodlo:
        return PurePath(z.zrodlo.replace("\\", "/")).name.casefold()
    return z.grupa.casefold() or z.odbiorcy


def zgody_zadania(nr: int, zalozone: datetime) -> list[zakres.Zakres]:
    """Zgody stałego zadania, także cofnięte już po jego założeniu (numer mógł kiedyś mieć inne zadanie)."""
    q = select(ZgodaStala).where(ZgodaStala.rodzaj == zakres.RODZAJ, ZgodaStala.rutyna == str(nr))
    od = zgody._utc(zalozone)
    with sesja() as s:
        return [
            z
            for w in s.scalars(q.order_by(ZgodaStala.id))
            if (w.cofnieto is None or zgody._utc(w.cofnieto) >= od) and (z := zakres._wczytaj(s, w)) is not None
        ]


def jednorazowe(nr: int, zalozone: datetime) -> list[zakres.Zakres]:
    """Ważne zgody jednorazowe, które powstały przy tym zadaniu."""
    moje = zgody_zadania(nr, zalozone)
    if not moje or zakres_ciag.jednorazowa(str(nr)):
        return []
    narzedzia = frozenset().union(*(z.narzedzia for z in moje))
    listy, osoby = {_lista(z) for z in moje if _lista(z)}, {z.zgoda.kto for z in moje}
    with sesja() as s:
        wszystkie = [
            z
            for kto in osoby
            for w in zgody._aktywne(s, kto, zakres.RODZAJ)
            if w.rutyna != str(nr) and (z := zakres._wczytaj(s, w)) is not None
        ]
        stale = {str(x) for x in s.scalars(select(Rutyna.id))}
    pasuja = [z for z in wszystkie if _lista(z) in listy and z.narzedzia <= narzedzia]
    raz = {z.id for z in pasuja if z.zgoda.rutyna is None or zakres_ciag.jednorazowa(z.zgoda.rutyna)}
    if any(z.id not in raz and z.zgoda.rutyna in stale for z in pasuja):
        return []  # tę samą listę obsługuje też inne stałe zadanie, więc nie wiadomo, przy którym powstała
    od = zgody._utc(zalozone)
    return [z for z in pasuja if z.id in raz and not z.na_stale and zgody._utc(z.zgoda.utworzono) >= od]


def przed_usunieciem(nr: int, zalozone: datetime) -> list[zakres.Zakres]:
    """`jednorazowe` dla `rutyny.usun`: błąd tutaj nie może zatrzymać usuwania."""
    try:
        return jednorazowe(nr, zalozone)
    except Exception:
        log.exception("zgody jednorazowe przy zadaniu %s", nr)
        return []


def po_usunieciu(jednorazowe_: list[zakres.Zakres]) -> list[szkice.WidokSzkicu]:
    """`zakoncz` dla `rutyny.usun`: samo zadanie jest już usunięte, więc błąd idzie tylko do dziennika."""
    try:
        return zakoncz(jednorazowe_)
    except Exception:
        log.exception("zgody jednorazowe po usuniętym zadaniu")
        return []


def zakoncz(jednorazowe_: list[zakres.Zakres]) -> list[szkice.WidokSzkicu]:
    """Cofa te zgody, zatrzymuje ich zaplanowaną resztę i zdejmuje ich czekające karty. Zwraca zdjęte karty."""
    from openkamil import rutyny

    if not jednorazowe_:
        return []
    for z in jednorazowe_:
        zgody.cofnij(z.id, z.zgoda.kto)
        if z.zgoda.rutyna is not None:
            rutyny.wstrzymaj(int(z.zgoda.rutyna))
    log.info("zgody jednorazowe %s skończone razem z zadaniem", [z.id for z in jednorazowe_])
    numery = {n for z in jednorazowe_ for n in (z.id, *z.poprzednie)}

    def z_nich(_s: Any, sz: szkice.WidokSzkicu) -> bool:
        znaki = [x["argumenty"].get(zakres_raport.KLUCZ) for x in karta_zbiorcza.pozycje(sz)]
        return bool(znaki) and all(isinstance(x, dict) and x.get("zgoda") in numery for x in znaki)

    return czekajace_karty._zdejmij(z_nich)


# --- co wyszło, a co nie ----------------------------------------------------------------------------------------------
_KARTY = (
    (szkice.WYKONANY, "człowiek zatwierdził i zrobione"),
    (szkice.ZATWIERDZONY, "człowiek zatwierdził, ale nie wiadomo, czy doszło"),
    (szkice.BLAD, "człowiek zatwierdził, ale się nie udało i nie wyszło"),
    (szkice.CZEKA, "czekały na kliknięcie, nikt ich nie zatwierdził i nie wyszły"),
    (szkice.ODRZUCONY, "odrzucone albo wycofane, nie wyszły"),
    (szkice.WYGASL, "wygasły bez kliknięcia, nie wyszły"),
)


def _karty(s: Any, nr: int, zalozone: datetime, numery: set[int], bez: set[int]) -> list[szkice.WidokSzkicu]:
    """Karty zadania i jego zgód, każda rzecz osobno. `bez`: ślady działań bez karty."""
    q = select(Szkic).where(Szkic.utworzono >= zalozone, Szkic.id.not_in(bez)).order_by(Szkic.id.desc())
    wynik = []
    for w in s.scalars(q.limit(zakres_raport.MAX_KART)):
        sz = szkice._widok(w)
        z_zadania = czekajace_karty._nr_zadania(s, sz) == nr
        for x in karta_zbiorcza.osobno(sz):
            znak = x.argumenty.get(zakres_raport.KLUCZ)
            if z_zadania or (isinstance(znak, dict) and znak.get("zgoda") in numery):
                wynik.append(x)
    return wynik


def _kto(x: szkice.WidokSzkicu) -> str:
    znak = x.argumenty.get(zakres_raport.KLUCZ)
    komu = znak.get("komu") if isinstance(znak, dict) else None
    return ", ".join(zgody._krotko(o) for o in komu or []) or f"„{x.tytul}”"


def stan(nr: int) -> str:
    """Dane dla Kamila, zebrane przed usunięciem. Pusty tekst: zadanie nie miało zgody ani kart."""
    try:
        with sesja() as s:
            zalozone = zgody._utc(s.get(Rutyna, nr).utworzono)
        return _stan(nr, zalozone)
    except Exception:
        log.exception("stan usuwanego zadania %s", nr)
        return " Nie udało się sprawdzić, co z tego zadania już wyszło: nie podawaj tego z pamięci."


def _stan(nr: int, zalozone: datetime) -> str:
    raz = jednorazowe(nr, zalozone)
    wszystkie = [*zgody_zadania(nr, zalozone), *raz]
    numery = {n for z in wszystkie for n in (z.id, *z.poprzednie)}
    with sesja() as s:
        q = select(DzialanieBezPytania).where(DzialanieBezPytania.zgoda.in_(numery)).order_by(DzialanieBezPytania.id)
        wpisy = [w for w in s.scalars(q) if zgody._utc(w.kiedy) >= zalozone or w.zgoda in {z.id for z in raz}]
        karty = _karty(s, nr, zalozone, numery, {w.szkic for w in wpisy if w.szkic is not None})
        if not wszystkie and not karty:
            return ""

        def opis(ktore: list[DzialanieBezPytania]) -> str:
            nazwy = [", ".join(zgody._krotko(o) for o in json.loads(w.odbiorcy)) or w.tytul for w in ktore]
            return f"{len(ktore)} ({zakres_raport._lista(nazwy)})"

        niepewne = [w for w in wpisy if (w.wynik or "").startswith(zakres_raport.NIEPEWNE)]
        w_trakcie = [w for w in wpisy if w.wynik is None]
        pewne = [w for w in wpisy if w not in niepewne and w not in w_trakcie]
        dzis = len(zakres._dzisiejsze(pewne))
        t = "\nCo z tego zadania wyszło do tej chwili (z dziennika programu, to podaj osobie, gdy o to pyta):"
        t += f"\n- bez karty, na jego zgodę: {opis(pewne)}, z tego dziś {dzis}" if pewne else "\n- bez karty: nic"
        t += f"\n- nie wiadomo, czy doszło: {opis(niepewne)}" if niepewne else ""
        t += f"\n- przerwane albo właśnie w trakcie: {opis(w_trakcie)}" if w_trakcie else ""
        for co, slownie in _KARTY:
            if ktore := [x for x in karty if x.stan == co]:
                t += f"\n- na karcie, {slownie}: {len(ktore)} ({zakres_raport._lista([_kto(x) for x in ktore])})"
        if not karty:
            t += "\n- karty: to zadanie żadnej nie miało, więc nikt niczego nie zatwierdzał kliknięciem"
        for z in raz:
            ile = sum(w.zgoda in (z.id, *z.poprzednie) for w in pewne)
            t += (
                f"\n- zgoda jednorazowa nr {z.id} dana przy tym zadaniu ({z.zgoda.opis}) też jest skończona; wyszło z "
                f"niej: {ile}"
            )
        return t + "\nPozostałe osoby z listy nic nie dostały i z tego zadania już nie dostaną."
