"""Praca w częściach oczami człowieka: ile ich jest, ile już gotowych i co teraz idzie.

Kamil dzieli duże zlecenie (głębokie badanie, wiele firm albo dokumentów) na części i przez kilka minut nic nie pisze.
Bez tego człowiek widział tylko „Szukam w sieci” i nie wiedział, czy to początek, czy koniec. Liczymy same części
zlecenia, bez drugiej opinii i obrazów. Zdania idą tą samą drogą co inne czynności (czynnosci.py): Slack, Teams, okno i
telefon."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING

from openkamil.czynnosci import MAX_SZCZEGOLU, Czynnosc

if TYPE_CHECKING:
    from openkamil.pomocnicy import Pomocnik


def _czesci(lista: Iterable[Pomocnik]) -> list[Pomocnik]:
    """Bez tych, które Kamil zatrzymał albo wziął na siebie, bo pomocnik ich nie skończył."""
    return [pm for pm in lista if pm.konto is None and not (pm.odebrany and not pm.wynik)]


def licznik(lista: Iterable[Pomocnik]) -> tuple[int, int] | None:
    """(gotowe, wszystkie). None: jedna część albo żadnej, więc nie ma czego liczyć."""
    czesci = _czesci(lista)
    return (sum(1 for pm in czesci if pm.gotowy and pm.wynik), len(czesci)) if len(czesci) > 1 else None


def trudniejsza(pm: Pomocnik) -> bool:
    """Czy tę część robi mocniejszy model, a nie model zlecenia (mocniejszy_model.py)."""
    return bool(pm.mocniejszy) and not pm.bez_mocniejszego


def krok(pm: Pomocnik, c: Czynnosc, lista: Iterable[Pomocnik]) -> Czynnosc:
    """Co robi teraz ta część. Przy trudniejszej każdy krok mówi, że to nadal ona."""
    if pm.konto is not None:
        return replace(c, czesci=None)
    if trudniejsza(pm):
        pl, en = c.pl[:1].lower() + c.pl[1:], c.en[:1].lower() + c.en[1:]
        c = replace(c, pl=f"Trudniejsza część: {pl}", en=f"The harder part: {en}")
    return replace(c, czesci=licznik(lista))


def _tytuly(czesci: list[Pomocnik]) -> str:
    t = ", ".join(pm.tytul for pm in czesci)
    return t if len(t) <= MAX_SZCZEGOLU else t[: MAX_SZCZEGOLU - 1].rstrip(" ,") + "…"


def zdanie(lista: Iterable[Pomocnik]) -> Czynnosc | None:
    """Co dzieje się teraz z całością. None: praca nie jest podzielona."""
    czesci = _czesci(lista)
    ile = licznik(czesci)
    trwa = [pm for pm in czesci if not pm.gotowy]
    if trudne := [pm for pm in trwa if trudniejsza(pm)]:
        # Mocniejszy model pracuje kilka razy dłużej, więc człowiek od razu wie, na co czeka, także przy jednej części.
        return Czynnosc(
            "Trwa trudniejsza część, to może potrwać dłużej",
            "Working on the harder part, this can take longer",
            _tytuly(trudne),
            ile,
        )
    if ile is None:
        return None
    if not trwa:
        return Czynnosc("Składam wyniki w całość", "Putting the results together")
    tytuly = _tytuly([pm for pm in trwa if pm.start is not None] or trwa)
    if not ile[0]:
        return Czynnosc(f"Robię to w {ile[1]} częściach", f"Working on this in {ile[1]} parts", tytuly)
    return Czynnosc("Robię resztę", "Working on the rest", tytuly, ile)
