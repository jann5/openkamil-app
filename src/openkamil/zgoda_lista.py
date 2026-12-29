"""Decyzje o pytaniu na listach: ta sama treść w rozmowie (`zgody_lista`), na ekranie „Na co Kamil ma zgodę” i w
pobranych danych. Dawne zapisy pokazują swoje listy, więc tu są tylko decyzje z decyzje.py."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from openkamil import decyzje, decyzje_opis, zasada_pytania, zgoda_a_czekajace, zgody
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, ZAKAZ, Wpis
from openkamil.zgody import Zgoda

if TYPE_CHECKING:
    from collections.abc import Collection

    from openkamil.narzedzia import Praca
    from openkamil.zgoda_a_czekajace import Czekajaca

_NAGLOWKI = (
    (ZAKAZ, "Tego na razie nie robisz, bo tak kazała:"),
    (NIE_PYTAJ, "Decyzje „nie pytaj” (działasz bez karty):"),
    (PYTAJ, "Decyzje „pytaj” (najpierw karta):"),
)


def nowe(kto: Collection[str] | None) -> list[Wpis]:
    """`kto=None`: wszystkich osób (aplikacja na komputerze właściciela)."""
    return [w for w in decyzje.czynne(kto) if not w.dawny and not w.cale]


def bez_pytania(kto: str) -> bool:
    return any(w.decyzja == NIE_PYTAJ for w in nowe(zasada_pytania.klucze(kto)))


def w_rozmowie(p: Praca) -> str:
    watek = zgody.watek_pracy(p) or ""
    moje = [w for w in nowe(zasada_pytania.klucze(p.zlecajacy)) if w.zadanie in ("", watek)]
    linie = []
    for decyzja, naglowek in _NAGLOWKI:
        if te := [w for w in moje if w.decyzja == decyzja]:
            linie.append(naglowek)
            linie += [f"- d{w.id}: {decyzje_opis.opis(w)}" + (f", „{w.cytat[:200]}”" if w.cytat else "") for w in te]
    if linie:
        linie.append("Zmiana albo koniec takiej decyzji: zgoda_zapisz (pole cofnij z numerem d…).")
    return "\n".join(linie)


def na_ekran(kto: Collection[str] | None) -> list[Zgoda]:
    """Numer ujemny odróżnia decyzję od dawnego zapisu o tym samym numerze."""
    return [_na_ekran(w) for w in nowe(kto)]


def _na_ekran(w: Wpis) -> Zgoda:
    return Zgoda(
        id=-w.id,
        kto=w.kto,
        rodzaj=zgody.PYTAJ if w.decyzja != NIE_PYTAJ else w.skutek,
        opis=decyzje_opis.opis(w),
        odbiorcy=(),
        klasy=frozenset(),
        zrodlo=w.zrodlo if w.zrodlo in ("slowa", "przycisk", "rutyna", "pamiec") else "slowa",
        cytat=w.cytat or None,
        rutyna=None,
        udzielil=w.udzielil,
        utworzono=w.utworzono or zgody._teraz(),
        wazna_do=w.wazna_do,
        cofnieto=w.koniec,
    )


def cofnij(nr: int, kto: Collection[str] | None) -> Zgoda | None:
    """Przycisk „Cofnij” na ekranie. Cofnięta zgoda znaczy „od teraz pytaj” i nie włącza żadnej starszej; cofnięta prośba
    albo zakaz po prostu się kończą. None: nie ma takiej decyzji. Drugi klik niczego nie zmienia."""
    w = decyzje.jedna(nr)
    if w is None or w.dawny or w.cale or (kto is not None and w.kto not in kto and w.udzielil not in kto):
        return None
    if w.koniec is None:
        decyzje.cofnij(nr, w.kto, decyzje.ODWOLANIE)
        w = decyzje.jedna(nr)
    return _na_ekran(w)


def czekaja(nr: int) -> list[Czekajaca]:
    """Zatwierdzone wcześniej wysyłki, których dotyczyła cofnięta zgoda: i tak wyjdą o swojej porze."""
    w = decyzje.jedna(nr)
    if w is None or w.decyzja != NIE_PYTAJ or not zgody._jest_wlascicielem(w.kto):
        return []
    return zgoda_a_czekajace.czekajace_decyzji(w.kto, [replace(w, decyzja=PYTAJ)])
