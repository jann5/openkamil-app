"""Cofnięta zgoda a wiadomości, które już czekają na swoją porę („wyślij to jutro o 8”).

Taka wiadomość jest zatwierdzona wcześniej, więc cofnięcie zgody jej nie zatrzymuje. Kamil jej też nie kasuje: mówi, co
jeszcze wyjdzie, do kogo i kiedy, i pyta, czy ma zostać. Każda osoba widzi tylko swoje, a tego, co zaplanowała w innej
rozmowie, na wspólnym kanale nie pokazujemy."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import karta_zbiorcza, wysylka_pozniej, zasada_pytania, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZgodaStala
from openkamil.jezyk_okna import polacz, wersja
from openkamil.pamiec import Gdzie

if TYPE_CHECKING:
    from openkamil.decyzje import Wpis
    from openkamil.jezyk_okna import Dwujezyczny
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

NAJWYZEJ = 10  # tyle wymieniamy z nazwy; o reszcie mówimy, że jest
MAX_TRESCI = 80  # znaków początku wiadomości, której tytuł mówi tylko, dokąd idzie


@dataclass(frozen=True)
class Czekajaca:
    id: int  # numer w Zaplanowanych
    co: Dwujezyczny  # co i do kogo
    kiedy: Dwujezyczny
    o: datetime
    miejsce: tuple[str, str, str]
    prywatna: bool


def czekajace(cofniete: Iterable[zgody.Zgoda]) -> list[Czekajaca]:
    """Wysyłki, które wyjdą same, a obejmowała je któraś z tych zgód. Tylko tej osoby, która zgodę dała."""
    cofniete = list(cofniete)
    rodzaje = cache(lambda: _rodzaje(cofniete))  # liczone w środku _wybrane, żeby błąd nie zabrał odpowiedzi

    def dotyczy(kto: str, dzialania: list[zgody.Dzialanie | None]) -> bool:
        return any(_jego(z, kto) and any(_obejmuje(z, rodzaje()[z.id], d) for d in dzialania) for z in cofniete)

    return _wybrane(dotyczy) if cofniete else []


def czekajace_osoby(kto: str, rodzaje: Iterable[str] = ()) -> list[Czekajaca]:
    """To samo, gdy osoba każe pytać, a żadnej zgody nie miała: wszystkie jej wysyłki do kogoś (tych rodzajów)."""
    rodzaje = set(rodzaje)

    def dotyczy(czyja: str, dzialania: list[zgody.Dzialanie | None]) -> bool:
        return czyja == kto and any(d is None or not rodzaje or d.rodzaj in rodzaje for d in dzialania)

    return _wybrane(dotyczy)


def czekajace_decyzji(kto: str, decyzje_: Iterable[Wpis]) -> list[Czekajaca]:
    """To samo po decyzji „pytaj” albo „jeszcze nie”: tylko wysyłki w miejsce, o którym ta decyzja mówi."""
    from openkamil import decyzje

    lista, moje = [w for w in decyzje_ if w.decyzja != decyzje.NIE_PYTAJ], zasada_pytania.klucze(kto)

    def objete(w: Wpis, d: zgody.Dzialanie | None) -> bool:
        if d is None:
            return True
        if w.skutek not in (decyzje.WSZYSTKO, decyzje.WYSYLKA, decyzje.RODZAJ + d.rodzaj):
            return False
        return any(w.miejsce in decyzje.nadrzedne(o) or o.endswith(f":{w.nazwa or '-'}") for o in d.odbiorcy)

    def dotyczy(czyja: str, dzialania: list[zgody.Dzialanie | None]) -> bool:
        return czyja in moje and any(objete(w, d) for w in lista for d in dzialania)

    return _wybrane(dotyczy) if lista else []


def _wybrane(dotyczy) -> list[Czekajaca]:  # noqa: ANN001
    try:
        with sesja() as s:
            q = select(Rutyna).where(Rutyna.aktywna.is_(True), Rutyna.ostatnio.is_(None)).order_by(Rutyna.nastepna)
            wiersze = [(_czekajaca(r, w), w) for r in s.scalars(q) if r.nastepna and (w := wysylka_pozniej.z_rutyny(r))]
        return [c for c, w in wiersze if (d := _na_zewnatrz(w)) and dotyczy(w["kto"], d)]
    except Exception:  # noqa: BLE001  (zgoda jest już cofnięta; to tylko dopisek do odpowiedzi)
        log.warning("nie sprawdzono czekających wysyłek", exc_info=True)
        return []


def _czekajaca(r: Rutyna, w: dict) -> Czekajaca:
    co, tekst = karta_zbiorcza.tytul(w, True), " ".join(str(w["argumenty"].get("tekst") or "").split())
    if tekst:
        co = polacz(co, " („", tekst if len(tekst) <= MAX_TRESCI else tekst[:MAX_TRESCI].rstrip() + "…", "”)")
    o = r.nastepna if r.nastepna.tzinfo else r.nastepna.replace(tzinfo=UTC)
    return Czekajaca(r.id, co, wysylka_pozniej._kiedy(r.pora), o, (r.kanal, r.zespol, r.rozmowa), bool(r.prywatna))


def _na_zewnatrz(w: dict) -> list[zgody.Dzialanie | None]:
    """Działania z tej wysyłki, które idą do kogoś poza jej autorem: tylko o nie Kamil w ogóle pyta. None: narzędzie nie
    umie powiedzieć, do kogo, więc raczej wymieniamy niż milczymy."""
    from openkamil import narzedzia

    n = next((x for x in narzedzia._wszystkie() if x.nazwa == w["narzedzie"]), None)
    p = narzedzia.Praca(Gdzie(w["osoba"], w["zespol"]), kto=w["kto"])
    poz = w["argumenty"].get(karta_zbiorcza.KLUCZ)
    argumenty = [x["argumenty"] for x in poz] if isinstance(poz, list) else [w["argumenty"]]
    dzialania = [narzedzia._dzialanie(p, n, dict(a)) if n is not None else None for a in argumenty]
    moje = zgody.wlasne(w["kto"])
    return [d for d in dzialania if d is None or not d.odbiorcy or set(d.odbiorcy) - moje]


def _rodzaje(cofniete: list[zgody.Zgoda]) -> dict[int, set[str]]:
    from openkamil import zakres

    with sesja() as s:
        return {z.id: zakres.rodzaje_wiersza(s, w) for z in cofniete if (w := s.get(ZgodaStala, z.id)) is not None}


def _jego(z: zgody.Zgoda, kto: str) -> bool:
    """Swoboda z aplikacji należy do właściciela, a on pisze z aplikacji i z każdego komunikatora."""
    return z.kto == kto or (z.kto == zgody.SWOBODA_KTO and zgody._jest_wlascicielem(kto))


def _obejmuje(z: zgody.Zgoda, rodzaje: set[str], d: zgody.Dzialanie | None) -> bool:
    if d is None:
        return True
    if d.rodzaj not in rodzaje:
        return False
    # Zgoda na całe zadanie ma odbiorców we własnym zapisie, nie w tym polu: liczy się rodzaj.
    return z.rodzaj != d.rodzaj or zgody.KAZDY in z.odbiorcy or bool(set(d.odbiorcy) & set(z.odbiorcy))


def nota(p: Praca, lista: list[Czekajaca]) -> str:
    """Zdania dla modelu. Puste, gdy nic nie czeka."""
    if not lista:
        return ""
    from openkamil.rutyny.narzedzia_rutyn import _moja_prywatna

    m = p.miejsce
    if m is None or _moja_prywatna(p, m):
        widac = lista
    else:  # przy innych tylko to, co zaplanowano w tej samej rozmowie, więc i tak już tu padło
        widac = [c for c in lista if not c.prywatna and c.miejsce == (m.kanal, m.zespol, m.rozmowa)]
    zdania = []
    if widac:
        co = "; ".join(f"nr {c.id}: {wersja(polacz(c.co, ', ', c.kiedy), p.en)}" for c in widac[:NAJWYZEJ])
        reszta = f"; i jeszcze {len(widac) - NAJWYZEJ}" if len(widac) > NAJWYZEJ else ""
        zdania.append(
            f"Te wiadomości ta osoba zaplanowała wcześniej i one dalej wyjdą same o swojej porze: {co}{reszta}. Wymień je "
            "(co, do kogo, kiedy) i zapytaj jednym zdaniem, czy mają zostać. Sam ich nie usuwaj ani nie wstrzymuj, "
            "dopóki nie odpowie."
        )
    if len(widac) < len(lista):
        zdania.append(
            f"{'Oprócz tego czeka' if widac else 'Czeka'} jeszcze coś, co ta osoba zaplanowała poza tą rozmową, i to dalej "
            "wyjdzie samo. Tu powiedz tylko, że coś takiego czeka, bez żadnych szczegółów, i że szczegóły "
            "są w prywatnej rozmowie z Tobą albo w zakładce Zaplanowane i tam też zdecyduje, czy to ma zostać."
        )
    return " " + " ".join(zdania)
