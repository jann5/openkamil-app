"""Kiedy Kamil podejmuje pracę, a kiedy tylko notuje albo milczy.

Zasady:
- wiadomość prywatna do Kamila: zawsze zlecenie;
- kanał: tylko po @wzmiance;
- w wątku, który Kamil już prowadzi, osoba zlecająca może pisać dalej bez wzmianki;
- własne wiadomości Kamila i innych botów nigdy nie są zleceniem (bez pętli);
- na kanale Kamil zapisuje tylko wątki, w których pracuje. Reszty kanału nie zapisuje.
"""

from enum import StrEnum

from openkamil.rozmowa.model import Rodzaj, Zdarzenie


class Decyzja(StrEnum):
    ZLECENIE = "zlecenie"  # zapisz i weź do pracy
    DOPISZ = "dopisz"  # zapisz w dzienniku wątku, bez odpowiedzi
    POMIN = "pomin"  # nie zapisuj i nie odpowiadaj


def decyzja(z: Zdarzenie, zlecajacy_watku: str | None) -> Decyzja:
    """`zlecajacy_watku` to osoba, która zleciła pracę w tym wątku, albo None, gdy Kamil go nie prowadzi."""
    prowadzony = zlecajacy_watku is not None
    if z.rodzaj is not Rodzaj.WIADOMOSC:
        return Decyzja.DOPISZ if (prowadzony or z.prywatna) else Decyzja.POMIN
    if z.od_kamila or z.od_bota:
        return Decyzja.DOPISZ if (prowadzony or z.prywatna) else Decyzja.POMIN
    if z.prywatna or z.wzmianka:
        return Decyzja.ZLECENIE
    if prowadzony and z.autor == zlecajacy_watku:
        return Decyzja.ZLECENIE
    return Decyzja.DOPISZ if prowadzony else Decyzja.POMIN
