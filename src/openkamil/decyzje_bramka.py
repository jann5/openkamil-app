"""Decyzja osoby o pytaniu (decyzje.py) w chwili, gdy Kamil ma coś zrobić.

Jedno pytanie dla wszystkich dróg: zwykła czynność, seria, zgoda na całe zadanie, stałe zadanie i narzędzie bez karty.
Dopóki osoba nic nie postanowiła po nowemu, odpowiedź brzmi None i działają zwykłe zasady razem z dawnymi zapisami. Tak
samo, gdy z porównania wychodzi dawna zgoda: rozstrzygają ją dawne zasady, więc niczego to nie poszerza.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from openkamil import decyzje, decyzje_dawne, zgody
from openkamil.db import sesja
from openkamil.decyzje import NIE_PYTAJ, ZAKAZ, Krok, Stan
from openkamil.zgody import Decyzja, Dzialanie

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca


@dataclass(frozen=True)
class Prosba:
    """Prośba „pytaj” albo zakaz w takim kształcie, w jakim czyta go zasada_pytania."""

    id: str
    cytat: str
    klasy: frozenset[str]
    utworzono: datetime | None


def stan(k: Krok) -> Stan | None:
    """Co obowiązuje, gdy mówi o tym nowa decyzja. None: rozstrzygają zwykłe zasady i dawne zapisy."""
    kto = k.moje | k.wspolne
    with sesja() as s:
        nowe = [decyzje._widok(w) for w in decyzje._czynne(s, kto)]
        if not nowe:
            return None
        dawne = decyzje_dawne.widoki(kto, s)
    x = decyzje.obowiazuje(k, sorted([*dawne, *nowe], key=lambda w: (w.utworzono, w.id)))
    if x.wpis is None or x.decyzja is None or (x.wpis.dawny and (x.decyzja == NIE_PYTAJ or _same_dawne(x))):
        return None
    return x


def _same_dawne(x: Stan) -> bool:
    return all(w.dawny for w in (x.wpis, *x.obok))


def z_kroku(d: Dzialanie, k: Krok) -> Decyzja | None:
    if d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE or (d.odbiorcy and not set(d.odbiorcy) - zgody.wlasne(d.kto)):
        return None
    if (x := stan(k)) is None:
        return None
    if x.decyzja == NIE_PYTAJ and decyzje.twarde(d) is not None:
        return None  # płatność, cudza rzecz, podsunięty krok: pyta zwykła droga, ze swoim powodem
    return decyzje.ze_stanu(d, x)


def z_pracy(p: Praca, n: Narzedzie, a: dict, d: Dzialanie | None) -> Dzialanie:
    """To samo działanie z dopisaną decyzją osoby, żeby każde następne sprawdzenie dostało tę samą odpowiedź."""
    from openkamil import zasada_pytania

    d = replace(zasada_pytania._dzialanie(p, n, a, d) if d is None else d, postanowione=False)
    if n.nazwa in zasada_pytania.ZAPIS_ZGODY:
        return d
    k = decyzje.krok(p, n, a, d)
    return replace(d, postanowione=z_kroku(k.d, k) or False)


def bez_pracy(d: Dzialanie) -> Decyzja | None:
    """Dla dróg, które nie mają pracy: wynik stałego zadania, sprawdzenie z ekranu zgód."""
    if d.postanowione is not None:
        return d.postanowione or None
    rutyna = None if d.rutyna is None else f"{decyzje.RUTYNA}{d.rutyna}"
    d = replace(d, postanowione=False)
    return z_kroku(d, decyzje.z_dzialania(d, d.pola, zadania={d.watek, rutyna} - {None}))


def poza_zgoda(d: Dzialanie) -> str:
    """Zgoda na to miejsce jest, ale tego nie obejmuje: zdanie na kartę, które mówi czego. Pusto: takiej zgody nie ma."""
    k = decyzje.z_dzialania(
        d, d.pola, zadania={d.watek, None if d.rutyna is None else f"{decyzje.RUTYNA}{d.rutyna}"} - {None}
    )
    with sesja() as s:
        wpisy = [w for x in decyzje._czynne(s, k.moje) if (w := decyzje._widok(x)).decyzja == NIE_PYTAJ and not w.cale]
    return decyzje.czego_brak(k, wpisy) if wpisy else ""


def prosba(x: Decyzja | None) -> Prosba | None:
    """Decyzja „pytaj” albo zakaz jako prośba osoby. None: osoba na to pozwoliła albo nic nie postanowiła."""
    if x is None or x.sam or x.wpis is None:
        return None
    w = x.wpis
    from openkamil import zasada_pytania

    klasy = {f"{zasada_pytania.O_CZYM}{t}" for t in w.slowa_tematu}
    if w.skutek == decyzje.POLECENIA:
        klasy.add(f"{zasada_pytania.PYTAJ_O}polecenia")
    elif w.skutek != decyzje.WSZYSTKO:
        dawne = {v: k for k, v in decyzje.Z_RYZYKA.items()}
        klasy.add(f"{zasada_pytania.RODZAJ}{dawne.get(w.skutek, w.skutek)}")
    return Prosba(numer(w), w.cytat, frozenset(klasy), w.utworzono)


def _slowa(t: str) -> str:
    return " ".join(t.casefold().split())


def z_tych_slow(p: Praca, x: Decyzja | None) -> bool:
    """Czy ta decyzja wzięła się z wiadomości, od której zaczęła się ta praca, albo z dopisku w jej trakcie."""
    if not x or x.wpis is None or not (cytat := _slowa(x.wpis.cytat)):
        return False
    na_start = p.slowa_na_start or p.slowa
    return any(cytat in _slowa(t) for t in (*p.slowa[:1], *(t for t in p.slowa[1:] if t not in na_start)))


def nowszy_zakaz(p: Praca, x: Decyzja | None) -> bool:
    return bool(x) and zakaz(x) and (z_tych_slow(p, x) or (x.wpis.utworzono or p.start) >= p.start)


def numer(w: decyzje.Wpis) -> str:
    """Numer dla modelu: „d7” to decyzja po nowemu, sama liczba to dawny zapis."""
    return str(w.zgoda) if w.dawny else f"d{w.id}"


def zakaz(x: Decyzja | None) -> bool:
    return x is not None and x.wpis is not None and x.wpis.decyzja == ZAKAZ
