"""Zgoda na całe zadanie liczy się od wiadomości, z której jest cytat, a nie od chwili zapisu.

Zlecenie, które dalej pracuje, pamięta dawne słowa osoby. Gdy ona w międzyczasie poprosiła „pytaj mnie”, zabroniła tego
albo zatrzymała tę zgodę, dawne słowa nowej zgody już nie dają. Sprawdzenie idzie w tej samej transakcji co zapis.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import decyzje, decyzje_dawne, zasada_pytania, zgody
from openkamil.db.modele import DecyzjaZgody, ZgodaStala
from openkamil.decyzje import NIE_PYTAJ, WSZEDZIE, Wpis
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca


@dataclass(frozen=True)
class Slowa:
    """Skąd jest cytat. `kiedy` None: z wcześniejszej wiadomości w wątku, `nowsze` to wiadomości napisane po niej."""

    kiedy: datetime | None
    nowsze: tuple[str, ...] = ()

    def po(self, x: Wpis, chwila: datetime | None) -> bool:
        """Czy decyzja `x` padła już po tych słowach."""
        from openkamil.zgoda_zapisz import _jest, _slowa

        if self.kiedy is not None:
            return chwila is not None and zgody._utc(chwila) > zgody._utc(self.kiedy)
        c = _slowa(x.cytat)
        return bool(c) and any(_jest(c, _slowa(t)) for t in self.nowsze)


def slowa(p: Praca, cytat: str) -> Slowa:
    from openkamil.zgoda_zapisz import _jest, _slowa, kiedy

    c, na_start = _slowa(cytat), p.slowa_na_start or p.slowa
    teraz = [t for i, t in enumerate(p.slowa) if i == 0 or t not in na_start]
    if pasuja := [t for t in teraz if _jest(c, _slowa(t))]:
        return Slowa(max(kiedy(p, t) for t in pasuja))
    for i, t in enumerate(p.slowa):  # dawne wiadomości idą od najnowszej
        if t not in teraz and _jest(c, _slowa(t)):
            return Slowa(None, tuple(x for x in p.slowa if x in teraz or x in p.slowa[:i]))
    return Slowa(p.napisano or p.start)


def _pozniejsze(s: Any, p: Praca, od: Slowa, zadania: Collection[str]) -> Iterator[Wpis]:
    """Prośby „pytaj”, zakazy i odwołania tej osoby, które padły po tych słowach."""
    kto = sorted(zasada_pytania.klucze(p.zlecajacy))
    for x in map(decyzje._widok, s.scalars(select(DecyzjaZgody).where(DecyzjaZgody.kto.in_(kto)))):
        if x.zadanie and x.zadanie not in zadania:
            continue
        if x.decyzja == NIE_PYTAJ:
            if x.koniec is not None and decyzje._przez_osobe(x) and od.kiedy is not None and od.po(x, x.koniec):
                yield x
        elif x.koniec is None and od.po(x, x.utworzono):
            yield x
    if od.kiedy is None:
        return
    q = select(ZgodaStala).where(
        ZgodaStala.kto.in_(kto), ZgodaStala.rodzaj == zgody.PYTAJ, ZgodaStala.cofnieto.is_(None)
    )
    for z in s.scalars(q):
        if z.id not in p.zapisane_prosby and zgody._utc(z.utworzono) > zgody._utc(od.kiedy):
            yield from (y for y in decyzje_dawne._wiersz(s, zgody._widok(z)) if not y.zadanie or y.zadanie in zadania)


def _zatrzymana(s: Any, p: Praca, od: Slowa, nazwy: Collection[str], wszyscy: Collection[str]) -> bool:
    """Taka sama zgoda, którą osoba zatrzymała po tych słowach przyciskiem albo w innym zleceniu."""
    from openkamil import zakres

    if od.kiedy is None or p.droga_powrotu or p.cofniete_zgody:  # zmienia ją właśnie to zlecenie
        return False
    q = select(ZgodaStala).where(ZgodaStala.kto == zakres.osoba(p), ZgodaStala.rodzaj == zakres.RODZAJ)
    for x in s.scalars(q.where(ZgodaStala.cofnieto.is_not(None))):
        if zgody._utc(x.cofnieto) <= zgody._utc(od.kiedy) or not decyzje_dawne._przez_osobe(
            x.cofnal or "", zakres.ZASTAPIONA
        ):
            continue
        z = zakres._wczytaj(s, x)
        if z is not None and z.narzedzia & set(nazwy) and set(zgody._widok(x).odbiorcy) & set(wszyscy):
            return True
    return False


def _obejmuje(x: Wpis, skutek: str, miejsce: str) -> bool:
    if x.temat or x.cale or x.granice.get("wyjatek") or not decyzje._skutek_w(x.skutek, skutek):
        return False
    return decyzje._miejsce_w(x, Wpis(x.kto, skutek, miejsce, NIE_PYTAJ))


def sprawdz(
    s: Any,
    p: Praca,
    od: Slowa | None,
    nazwy: Collection[str],
    odbiorcy: Collection[str],
    miejsca: Collection[str],
    wszyscy: Collection[str],
    zadania: Collection[str],
) -> float | None:
    """Zatrzymuje zapis, gdy całą tę zgodę osoba już odwołała. Gdy tylko część, zwraca czas słów do zapisania przy
    zgodzie: w tej części rozstrzyga potem nowsza decyzja (decyzje.obowiazuje)."""
    from openkamil import zakres

    if od is None:
        return None
    nowsze = list(_pozniejsze(s, p, od, zadania))
    skutki = {
        x
        for n in nazwy
        for x in ([f"{decyzje.RODZAJ}{r}" for r in zakres._RODZAJE.get(n, ())] or [f"{decyzje.NARZEDZIE}{n}"])
    }
    gdzie = [f"mail:{o}" if "@" in o and ":" not in o else o for o in (*odbiorcy, *miejsca)]
    gdzie = gdzie or (["mail:"] if set(nazwy) == {"poczta_wyslij"} else [WSZEDZIE])
    trafione = [next((x for x in nowsze if _obejmuje(x, sk, m)), None) for sk in sorted(skutki) for m in gdzie]
    if trafione and all(trafione):
        raise _odwolana(trafione[0].cytat)
    if _zatrzymana(s, p, od, nazwy, wszyscy):
        raise _odwolana("")
    if od.kiedy is None or not any(x.decyzja != NIE_PYTAJ for x in nowsze):
        return None
    return zgody._utc(od.kiedy).timestamp()


def _odwolana(cytat: str) -> BladPamieci:
    co = f" („{' '.join(cytat.split())[:120]}”)" if cytat else ""
    return BladPamieci(
        f"nie zapisano zgody: osoba zmieniła zdanie już po tych słowach{co}. Nie próbuj ponownie z tym cytatem i "
        "pracuj dalej: przed tym krokiem pokaże się zwykła karta. Powiedz osobie jednym zdaniem, że zgodę cofnęła w "
        "międzyczasie"
    )
