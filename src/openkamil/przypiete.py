"""Przypięte wpisy pamięci: człowiek chce, żeby Kamil miał je przed oczami w każdym zleceniu, a nie tylko wtedy, gdy
pasują do jego słów. Wpis zostaje zwykłym wpisem: ten sam zakres, te same osoby go widzą, tak samo się go poprawia."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from functools import wraps
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from openkamil import znaczniki

if TYPE_CHECKING:
    from openkamil.pamiec import Gdzie, WidokFaktu

log = logging.getLogger(__name__)

# Połowa miejsca na pamięć w zleceniu (zachowanie.BUDZET_PAMIECI): druga zostaje na wpisy, które do niego pasują.
MAX_ZNAKOW = 1500


def _przypiete(s) -> dict[int, set[int]]:  # noqa: ANN001
    """{numer obowiązującego wpisu: wpisy, od których ma przypięcie}. Gdy nowa treść zastąpiła przypiętą, przypięta jest
    nowa; gdy człowiek cofnie zastąpienie, wraca do dawnej."""
    from openkamil.db.modele import Fakt

    znaki = znaczniki.zaznaczone(s, znaczniki.PRZYPIETY)
    if not znaki:
        return {}
    q = select(Fakt.id, Fakt.utworzono).where(Fakt.id.in_(znaki))
    od = {id_: {id_} for id_, kiedy in s.execute(q) if znaczniki.odcisk(kiedy) == znaki[id_]}
    byly = set(od)
    while True:
        q = select(Fakt.id, Fakt.zastapiony_przez).where(Fakt.id.in_(od), Fakt.zastapiony_przez.is_not(None))
        dalej = [(a, b) for a, b in s.execute(q) if b not in byly or b in od]
        if not dalej:
            return od
        for a, b in dalej:
            od.setdefault(b, set()).update(od.pop(a, set()))
            byly.add(b)


def zaznacz(czytaj: Callable[..., list[WidokFaktu]]) -> Callable[..., list[WidokFaktu]]:
    """Dopisuje `przypiety` wpisom, które oddaje `czytaj` (pamiec.fakty)."""

    @wraps(czytaj)
    def z_przypietymi(*a, **k) -> list[WidokFaktu]:  # noqa: ANN002, ANN003
        from openkamil.db import sesja

        w = czytaj(*a, **k)
        if not w:
            return w
        try:
            with sesja() as s:
                tak = _przypiete(s)
        except DBAPIError:
            log.warning("przypięte wpisy niedostępne", exc_info=True)
            return w
        return [replace(f, przypiety=True) if f.id in tak else f for f in w] if tak else w

    return z_przypietymi


def najpierw(fakty: list[WidokFaktu]) -> list[WidokFaktu]:
    return sorted(fakty, key=lambda f: not f.przypiety)


def przypnij(g: Gdzie, id_: int, tak: bool = True) -> str:
    from openkamil import pamiec
    from openkamil.db import sesja

    with sesja() as s:
        f = pamiec._moj_fakt(s, g, id_)
        od = _przypiete(s).get(id_, set())
        if tak == bool(od):
            return f"fakt [{id_}] " + ("już jest przypięty" if tak else "nie był przypięty")
        if not tak:
            for stary in od:
                znaczniki.zdejmij(s, znaczniki.PRZYPIETY, stary)
            return f"fakt [{id_}] odpięty: zostaje w pamięci i trafia do zleceń, do których pasuje"
        tekst, slad = f.tekst, znaczniki.odcisk(f.utworzono)
    # Wpisy, które widzi ta osoba: tyle samo Kamil przeczyta w jej zleceniu.
    teraz = [x for x in pamiec.fakty(g) if x.przypiety]
    if sum(len(x.tekst) for x in teraz) + len(tekst) > MAX_ZNAKOW:
        lista, _ = pamiec.dla_czytajacych(g, teraz)
        raise pamiec.BladPamieci(
            f"przypięte wpisy czytam w każdym zleceniu, więc razem mają najwyżej {MAX_ZNAKOW} znaków, a z tym byłoby "
            "więcej. Wpis zostaje w pamięci. Skróć go albo odepnij któryś z przypiętych: "
            + "; ".join(f"[{x.id}] {x.tekst[:60]}" for x in lista)
        )
    with sesja() as s:
        znaczniki.ustaw(s, znaczniki.PRZYPIETY, id_, slad)
    return f"fakt [{id_}] przypięty: będzie w każdym zleceniu, przy którym wolno go pokazać"
