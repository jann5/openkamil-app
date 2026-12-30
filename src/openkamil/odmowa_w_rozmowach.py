"""„Nie wysyłaj” napisane, gdy stałe zadanie pracuje albo wysyłka czeka na swoją porę, w dowolnej rozmowie z Kamilem.

Taka praca nie ma własnego wątku, więc odmowa przychodzi obok: nową wiadomością albo na kanale, na który ma iść wpis.
Program czyta dziennik rozmów tuż przed skutkiem, więc odmowa działa także po restarcie i po czekaniu na łącze. Skutek
idzie wtedy na kartę, dopóki ta sama osoba nie napisze, że jednak ma pójść.

Samo „nie wysyłaj” liczy się tam, gdzie nie może dotyczyć czego innego: w wątku tego zadania albo jako cała nowa
wiadomość. W innym wątku i w dłuższym poleceniu osoba musi nazwać miejsce, odbiorcę albo zadanie.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import select

from openkamil import pozniejsza_odmowa as po
from openkamil import wlasne_slowa, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.rozmowa.model import Rodzaj
from openkamil.wlasne_slowa import _norm

_W_TOKU = ("czeka", "pracuje", "w_tle", "oddaje")
# Jak człowiek nazywa wynik stałego zadania, gdy nie podaje jego nazwy.
_WYNIK = re.compile(
    r"raport|podsumowan|wpis|wynik|zestawien|zadani|rutyn|report|summar|post|result|task|update|routine"
)


@dataclass(frozen=True)
class _Slowa:
    tekst: str
    nowa: bool  # zaczyna rozmowę, a nie odpowiada w czyimś wątku
    u_siebie: bool  # w wątku tego zadania


@dataclass(frozen=True)
class PoOdmowie(zgody.Decyzja):
    """Zadanie ma zgodę, ale ten jeden raz osoba napisała, żeby nie wysyłać."""


def pilnuj(rutyna_id: int, d: zgody.Dzialanie, decyzja: zgody.Decyzja) -> zgody.Decyzja:
    """Wynik stałego zadania, który poszedłby sam: po „nie wysyłaj” w trakcie pracy czeka na karcie."""
    if not decyzja.sam or not (slowa := przebiegu(rutyna_id, d)):
        return decyzja
    return PoOdmowie(False, zgody.PYTA, po.powod(slowa))


def przebiegu(rutyna_id: int, d: zgody.Dzialanie) -> str | None:
    """Późniejsza odmowa wobec trwającego (albo czekającego na oddanie) przebiegu stałego zadania."""
    with sesja() as s:
        r = s.get(Rutyna, rutyna_id)
        zlecenia = s.execute(
            select(ZlecenieWKolejce.utworzono, ZlecenieWKolejce.dane)
            .where(ZlecenieWKolejce.rutyna_id == rutyna_id, ZlecenieWKolejce.stan.in_(_W_TOKU))
            .order_by(ZlecenieWKolejce.id)
        ).all()
        if r is None or not zlecenia:
            return None
        watek, nazwa = (r.kanal, r.zespol, r.rozmowa, r.watek), r.nazwa
    dopiski = [str(z.get("slowa") or z.get("tekst") or "") for _, dane in zlecenia for z in _zmiany(dane)]
    return _znajdz(d, min(zgody._utc(t) for t, _ in zlecenia), watek, nazwa, dopiski)


def wysylki(rutyna_id: int, d: zgody.Dzialanie, od: datetime | None = None) -> str | None:
    """Późniejsza odmowa wobec wiadomości, która jest zatwierdzona i czeka na swoją porę. `od`: kliknięcie „Wyślij
    teraz”, bez niego chwila zatwierdzenia."""
    with sesja() as s:
        r = s.get(Rutyna, rutyna_id)
        if r is None:
            return None
        od, watek = od or zgody._utc(r.utworzono), (r.kanal, r.zespol, r.rozmowa, r.watek)
    return _znajdz(d, od, watek, "")


def _zmiany(dane: str) -> list[dict]:
    return [z for z in json.loads(dane).get("zmiany") or [] if isinstance(z, dict)]


def _znajdz(
    d: zgody.Dzialanie, od: datetime, watek: tuple[str, str, str, str | None], nazwa: str, dopiski: Iterable[str] = ()
) -> str | None:
    if d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE or (d.skutek is not None and not d.skutek.ryzyko):
        return None
    if d.skutek is None and d.odbiorcy and not set(d.odbiorcy) - zgody.wlasne(d.kto):
        return None  # do samej siebie
    skutek = po._skutek(d)
    z_rozmow = _napisane(d.kto, od, watek)
    znane = {x.tekst for x in z_rozmow}
    # Dopisek trafił wprost do tej pracy. Gdy nie ma go w dzienniku, nie wiadomo, o której: stoi jako ostatni.
    wszystko = [*z_rozmow, *(_Slowa(t, False, True) for t in dopiski if t and t not in znane)]
    for x in reversed(wszystko):
        w = po.Wypowiedz(x.tekst)
        samo, zadanie = _tylko_to(x.tekst, skutek), _nazywa_zadanie(x.tekst, skutek, nazwa)
        miejsce = _nazywa_miejsce(x.tekst, skutek, d)
        if not (x.u_siebie or zadanie or miejsce or (x.nowa and samo)):
            continue
        # Nowe polecenie „wyślij na #social życzenia” to inna rzecz: odmowy tego wpisu nie cofa.
        if x.u_siebie or zadanie or samo:
            if any(po._pozwala(y, d, skutek, [], bool) for y in (w, _bez_nazwy(w, nazwa))):
                return None
        if po._odmawia(w, d, skutek):
            return " ".join(x.tekst.split())[:200]
    return None


def _napisane(kto: str, od: datetime, watek: tuple[str, str, str, str | None]) -> list[_Slowa]:
    """Wiadomości tej osoby do Kamila od `od`, od najstarszej, po poprawkach i bez usuniętych."""
    moje, wlasciciel = zgody.wlasne(kto) | {kto}, zgody._jest_wlascicielem(kto)
    Z = ZdarzenieRozmowy
    rodzaje = (Rodzaj.WIADOMOSC.value, Rodzaj.EDYCJA.value, Rodzaj.USUNIECIE.value)
    with sesja() as s:
        wiersze = s.scalars(
            select(Z).where(Z.zapisano >= od, Z.od_kamila.is_(False), Z.rodzaj.in_(rodzaje)).order_by(Z.id)
        ).all()
        s.expunge_all()
    wynik: dict[tuple, _Slowa] = {}
    for z in wiersze:
        klucz = (z.kanal, z.zespol, z.rozmowa, z.wiadomosc)
        if z.rodzaj == Rodzaj.USUNIECIE.value:
            wynik.pop(klucz, None)
        elif f"{z.kanal}:{z.zespol}:{z.autor}" in moje or (wlasciciel and z.kanal == "aplikacja"):
            wynik.pop(klucz, None)
            u_siebie = bool(watek[3]) and (z.kanal, z.zespol, z.rozmowa, z.watek) == watek
            wynik[klucz] = _Slowa(z.tekst or "", z.watek == z.wiadomosc, u_siebie)
    return list(wynik.values())


def _wyrazy(tekst: str) -> list[str]:
    return [_norm(x) for x in re.findall(r"[\w'’]+", tekst)]


def _z_nazwy(nazwa: str) -> list[str]:
    """Początki wyrazów z nazwy zadania: „Raport sprzedaży” pada też jako „raportu”."""
    return [x[: max(4, len(x) - 2)] for x in _wyrazy(nazwa) if len(x) >= 4]


def _o_wyslaniu(tekst: str, skutek: re.Pattern[str]) -> list[tuple[str, list[str]]]:
    return [(c, w) for c, w in po._czesci(tekst) if any(skutek.match(x) or re.match(po._PISZ, x) for x in w)]


def _nazywa_miejsce(tekst: str, skutek: re.Pattern[str], d: zgody.Dzialanie) -> bool:
    for czesc, _ in _o_wyslaniu(tekst, skutek):
        if po._ADRES.search(czesc) or any(x[0].isupper() for x in re.findall(r"(?<=\s)\w{3,}", czesc)):
            if po._o_tym(czesc, ["?"], d):
                return True
    return False


def _nazywa_zadanie(tekst: str, skutek: re.Pattern[str], nazwa: str) -> bool:
    poczatki = _z_nazwy(nazwa)
    return bool(poczatki) and any(
        all(any(x.startswith(k) for x in w) for k in poczatki) for _, w in _o_wyslaniu(tekst, skutek)
    )


def _bez_nazwy(x: po.Wypowiedz, nazwa: str) -> po.Wypowiedz:
    poczatki = _z_nazwy(nazwa)
    zostaje = [
        y
        for y in re.split(r"(\s+)", x.tekst)
        if not any(_norm(y).startswith(k) for k in poczatki) and not _WYNIK.match(_norm(y))
    ]
    return replace(x, tekst="".join(zostaje))


def _tylko_to(tekst: str, skutek: re.Pattern[str]) -> bool:
    """Cała wiadomość mówi tylko o wysłaniu: „nie wysyłaj dziś tego raportu”, „stop”, „dobra, wyślij”."""
    znane = po._OBOK | po._ZAPRZECZENIA | po._STOP | po._NIE | po._ZOSTAW | po._TAK | po._ZLACZKI | {"kamil", "dzisiaj"}
    w = _wyrazy(po._ADRES.sub(" ", wlasne_slowa.wlasne(tekst)))
    return bool(w) and all(x in znane or skutek.match(x) or re.match(po._PISZ, x) or _WYNIK.match(x) for x in w)
