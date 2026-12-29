"""Skąd są dane listy i panelu, kiedy przyszły ostatnio i kiedy przyjdą następnym razem.

Kamil nie zgaduje, czy coś „odświeża się samo”: dostaje to w wyniku narzędzia. Stałe zadanie, które uzupełnia listę,
poznajemy po jego zapisach na niej, po kafelku panelu, który je wskazuje, albo po nazwie listy w jego treści."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import rutyny
from openkamil.db import sesja
from openkamil.db.modele import Lista, ZmianaListy
from openkamil.rutyny.pora import strefa_tz

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.panele import Obraz

UDANE = ("ok", "bez_zmian")
NAJWIECEJ = 2  # zadań przy jednej liście; więcej i tak nikt nie przeczyta

_pisze: ContextVar[int | None] = ContextVar("rutyna_pisze_na_liste", default=None)


@contextmanager
def zapisuje(p: Praca) -> Iterator[None]:
    """Zmiany list w tym bloku robi stałe zadanie `p.rutyna` (None: zwykła rozmowa)."""
    znak = _pisze.set(p.rutyna)
    try:
        yield
    finally:
        _pisze.reset(znak)


def slad() -> dict[str, int]:
    """Do zapisu zmiany listy (listy.py): które stałe zadanie ją zrobiło."""
    return {"rutyna": nr} if (nr := _pisze.get()) else {}


# --- które zadania ----------------------------------------------------------------------------------------------------


def _pisaly(lista: int) -> list[int]:
    """Stałe zadania, które naprawdę coś na tej liście zapisały, od ostatniego."""
    with sesja() as s:
        q = select(ZmianaListy.przed).where(ZmianaListy.lista == lista).order_by(ZmianaListy.id.desc())
        return [nr for x in s.scalars(q.limit(50)) if (nr := json.loads(x).get("rutyna"))]


def _moje(p: Praca) -> list[dict]:
    from openkamil.rutyny.narzedzia_rutyn import _kto

    return rutyny.lista(_kto(p))


def _wspomina(r: dict, nazwa: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(nazwa.casefold())}(?!\w)", (r["tresc"] or "").casefold()) is not None


def _zadania(p: Praca, lista: int, nazwa: str, z_kafelkow: Iterable[int], moje: list[dict]) -> list[tuple[dict, bool]]:
    """(zadanie, czy wiadomo, że to ono uzupełnia listę). Najpierw działające."""
    moje_nr = {r["id"]: r for r in moje}
    pewne = dict.fromkeys([*z_kafelkow, *_pisaly(lista)])
    znane = [(r, True) for nr in pewne if (r := moje_nr.get(nr) or rutyny.jedna(nr)) is not None]
    znane += [(r, False) for r in moje if r["id"] not in pewne and _wspomina(r, nazwa)]
    return sorted(znane, key=lambda x: (not x[0]["aktywna"], not x[1]))[:NAJWIECEJ]


# --- słowami ----------------------------------------------------------------------------------------------------------


def _kiedy(iso: str | datetime, strefa: str) -> str:
    t = (datetime.fromisoformat(iso) if isinstance(iso, str) else iso).astimezone(strefa_tz(strefa))
    return f"{t.day}.{t:%m.%Y} o {t.hour}:{t:%M}"


def _nazwa(p: Praca, r: dict, widac: bool) -> str:
    if not widac:
        return "stałe zadanie innej osoby"
    if r["prywatna"] and not p.gdzie.tylko_osoba():
        return f"prywatne stałe zadanie nr {r['id']} (na kanale nie podawaj jego nazwy)"
    return f"stałe zadanie „{r['nazwa']}” (nr {r['id']})"


def _przebieg(p: Praca, r: dict, widac: bool, strefa: str) -> str:
    """Ostatnie i następne uruchomienie, a przy zatrzymanym: jak je włączyć."""
    if p.rutyna == r["id"]:
        ostatnio = "właśnie trwa"
    elif not r["ostatnio"]:
        ostatnio = "jeszcze ani razu nie ruszyło"
    elif r["wynik"] is None:
        ostatnio = f"ruszyło {_kiedy(r['ostatnio'], strefa)} i jeszcze trwa"
    elif r["wynik"] in UDANE:
        ostatnio = f"ostatnio udało się {_kiedy(r['ostatnio'], strefa)}"
    else:
        ostatnio = f"ostatnie uruchomienie {_kiedy(r['ostatnio'], strefa)} NIE wyszło"
    if r["zrobione"] or r["skonczone"]:
        return f"{ostatnio}; to był ostatni raz, więc teraz NIE odświeża się"
    if not r["aktywna"]:
        jak = f"rutyna_zmien, id {r['id']}, akcja wznow" if widac else "wznawia je jego właściciel"
        return f"{ostatnio}; jest wstrzymane, więc teraz NIE odświeża się; żeby je włączyć: {jak}"
    kiedy, dalej = r["kiedy"], "następnie"
    if r["warunek"]:  # pora to samo zaglądanie; dane ruszają dopiero po zmianie
        jawne = widac and (not r["prywatna"] or p.gdzie.tylko_osoba())
        gdy = r["warunek"].split(" (")[0] if jawne else "tylko po zmianie, na którą czeka"
        kiedy, dalej = f"sprawdza {kiedy}, uzupełnia {gdy}", "następne sprawdzenie"
    return f"{kiedy}; {ostatnio}" + (f"; {dalej} {_kiedy(r['nastepna'], strefa)}" if r["nastepna"] else "")


def _o_liscie(
    p: Praca, lista: int, strefa: str, moje: list[dict], z_kafelkow: Iterable[int] = ()
) -> tuple[str, list[int]]:
    """Zdanie o jednej liście i numery zadań, które ją uzupełniają."""
    with sesja() as s:
        w = s.get(Lista, lista)
        if w is None or w.usunieta is not None:
            return "", []
        nazwa, zmieniono = w.nazwa, rutyny._utc(w.zmieniono)
    widac = {r["id"] for r in moje}
    zadania = _zadania(p, lista, nazwa, z_kafelkow, moje)
    if not zadania:
        return (
            f"lista „{nazwa}” NIE odświeża się sama: zmienia się, gdy ktoś coś na niej zapisze; ostatnia zmiana "
            f"{_kiedy(zmieniono, strefa)}. Żeby "
            "uzupełniała się sama: rutyna_zaloz, w treści skąd brać dane i nazwa listy",
            [],
        )
    zdania = [
        f"{'uzupełnia ją' if pewne else 'wspomina o niej w treści'} {_nazwa(p, r, r['id'] in widac)}: "
        f"{_przebieg(p, r, r['id'] in widac, strefa)}"
        for r, pewne in zadania
    ]
    return f"lista „{nazwa}”, ostatnia zmiana {_kiedy(zmieniono, strefa)}: {'. Poza tym '.join(zdania)}", [
        r["id"] for r, _ in zadania if r["id"] in widac
    ]


def listy(p: Praca, lista: int) -> str:
    """Do wyniku narzędzia listy. W samym stałym zadaniu zbędne: ono wie, że właśnie ją uzupełnia."""
    from openkamil.rutyny.narzedzia_rutyn import strefa_osoby

    if p.rutyna is not None:
        return ""
    return f"Odświeżanie: {_o_liscie(p, lista, strefa_osoby(p), _moje(p))[0]}."


def panelu(p: Praca, o: Obraz) -> str:
    """Do wyniku narzędzia panelu: każda baza i każda lista, z której liczą się kafelki."""
    from openkamil import panele

    tresc, linie, moje = o.widok.tresc, [], _moje(p)
    strefa = tresc["strefa"]
    for baza in dict.fromkeys(k["baza"] for k in o.widok.kafelki if k.get("baza")):
        byly = [k.kiedy for k in o.kafelki if k.tresc.get("baza") == baza and k.kiedy]
        t = f"baza „{baza}”: program czyta ją sam {panele.opis_odswiezania(tresc)}"
        t += f"; ostatnio {_kiedy(min(byly), strefa)}" if byly else ""
        linie.append(t + (f"; następnie {_kiedy(o.nastepna, strefa)}" if o.nastepna else ""))
    z_kafelkow: dict[int, list[dict[str, Any]]] = {}
    for k in o.widok.kafelki:
        for lista in set((k.get("listy") or {}).values()):
            z_kafelkow.setdefault(lista, []).append(k)
    for lista, kafelki in z_kafelkow.items():
        wskazane = [k["rutyna"] for k in kafelki if k.get("rutyna")]
        t, numery = _o_liscie(p, lista, strefa, moje, wskazane)
        if numery and not wskazane:
            t += f". Wpisz {numery[0]} w polu rutyna kafelka, wtedy panel sam pokaże, gdy zadanie nie wyjdzie"
        linie.append(t)
    linie = [f"- {x}." for x in linie if x]
    if not linie:
        return ""
    return "\n".join(["Skąd są dane i kiedy się odświeżają (gdy o tym mówisz, trzymaj się tego):", *linie])
