"""Zadania przydzielone ludziom: wiersz na zwykłej liście (listy.py) i wiadomość z przyciskami dla osoby.

Lista jest jedynym źródłem prawdy: stan zmienia przycisk, zdanie w rozmowie albo zapis na liście, a wiadomość idzie za
nią. W `Meta` jest tylko to, czego na liście nie ma: gdzie stoi wiadomość i kto kryje się za imieniem."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from dataclasses import asdict, dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select

from openkamil import listy, seria
from openkamil.db.modele import Lista, Meta
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from sqlalchemy.orm import Session

    from openkamil.pamiec import Gdzie
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)
DO_ZROBIENIA, W_TOKU, ZROBIONE, NIE_DA = range(4)
STANY = ("do zrobienia", "w toku", "zrobione", "nie da się")
STANY_EN = ("to do", "in progress", "done", "can't do")
_PRZED = "zadanie:"
# Nazwy, pod którymi ludzie prowadzą takie listy; pierwsza to ta, którą zakłada Kamil.
_NAZWY = {
    "zadanie": ("Zadanie", "Task", "Co", "Nazwa", "To do"),
    "osoba": ("Osoba", "Person", "Kto", "Odpowiedzialny", "Owner", "Assignee"),
    "termin": ("Termin", "Due", "Do kiedy", "Deadline", "Due date"),
    "stan": ("Stan", "Status", "State"),
    "link": ("Link", "Wiadomość", "Message"),
}


@dataclass(frozen=True)
class Karta:
    """Wiadomość z zadaniem. `osoba` puste: jeszcze nikogo, weźmie je pierwsza chętna. `widac`: skrót tego, co stoi."""

    zespol: str
    rozmowa: str
    ts: str
    osoba: str
    imie: str
    zlecil: str
    en: bool = False
    token: str = ""
    widac: str = ""


@dataclass(frozen=True)
class Zadanie:
    lista: int
    nr: int
    nazwa_listy: str
    tekst: str
    imie: str
    termin: date | None
    stan: int
    karta: Karta

    @property
    def osoba(self) -> str:
        """Numer osoby, o ile na liście nie wpisano potem kogoś innego."""
        return self.karta.osoba if self.imie == self.karta.imie else ""

    @property
    def wartosc(self) -> str:
        return f"{self.lista}:{self.nr}:{self.karta.token}"


# --- lista --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Uklad:
    zadanie: str
    osoba: str
    stan: str
    stany: tuple[str, ...]
    termin: str = ""
    link: str = ""


def kolumny(en: bool) -> tuple[listy.Kolumna, ...]:
    n = {k: v[en] for k, v in _NAZWY.items() if k != "link"}
    return (
        listy.Kolumna(n["zadanie"]),
        listy.Kolumna(n["osoba"]),
        listy.Kolumna(n["termin"], "data"),
        listy.Kolumna(n["stan"], "wybor", STANY_EN if en else STANY),
        listy.Kolumna("Link"),
    )


def uklad(w: listy.Widok) -> Uklad:
    """Które kolumny tej listy są od zadań. Lista może mieć też inne."""
    znane = {seria.klucz(k.nazwa): k for k in w.kolumny}
    role = {r: next((k for n in nazwy if (k := znane.get(seria.klucz(n)))), None) for r, nazwy in _NAZWY.items()}
    z, o, s, t, link = (role[r] for r in ("zadanie", "osoba", "stan", "termin", "link"))
    if z is not None and o is not None and s is not None and s.typ == "wybor":
        opcje = {seria.klucz(x): x for x in s.opcje}
        for stany in (STANY, STANY_EN):
            if all(seria.klucz(x) in opcje for x in stany):
                moje = tuple(opcje[seria.klucz(x)] for x in stany)
                termin = t.nazwa if t is not None and t.typ == "data" else ""
                return Uklad(z.nazwa, o.nazwa, s.nazwa, moje, termin, link.nazwa if link is not None else "")
    raise BladPamieci(
        f"lista „{w.nazwa}” nie nadaje się do przydzielania zadań: potrzebne są kolumny Zadanie, Osoba i Stan z opcjami: "
        f"{', '.join(STANY)}. Dodaj, czego brakuje (lista_zmien), albo pomiń pole lista: założę osobną"
    )


def znajdz_liste(g: Gdzie, zakres: str, miejsce: Miejsce, nazwa: str) -> listy.Widok | None:
    klucze = (
        (listy.klucz_rozmowy(miejsce),)
        if zakres == "rozmowa"
        else listy._osoby(g)
        if zakres == "osoba"
        else (g.klucz(zakres),)
    )
    with sesja() as s:
        warunki = (Lista.zakres == zakres, Lista.klucz.in_(klucze), Lista.usunieta.is_(None))
        for x in s.scalars(select(Lista).where(*warunki).order_by(Lista.id)):
            if seria.klucz(x.nazwa) == seria.klucz(nazwa):
                return listy._widok(x)
    return None


def zaloz_liste(g: Gdzie, zakres: str, miejsce: Miejsce, nazwa: str, en: bool) -> listy.Widok:
    return listy.zaloz(g, miejsce, nazwa, kolumny(en), zakres=zakres)[0]


def _wiersz(w: listy.Widok, **pola: Any) -> dict:
    u, wynik = uklad(w), {}
    for k in w.kolumny:
        rola = next((r for r in pola if getattr(u, r) == k.nazwa), None)
        try:
            wynik[k.nazwa] = listy.wartosc(k, pola[rola]) if rola else None
        except ValueError as e:
            raise BladPamieci(f"kolumna „{k.nazwa}” na liście „{w.nazwa}”: {e}") from e
    return wynik


def dopisz(w: listy.Widok, autor: str, zadania: Iterable[dict]) -> list[int]:
    """`zadania`: {zadanie, osoba (imię), termin}."""
    nowe = [_wiersz(w, **z, stan=uklad(w).stany[DO_ZROBIENIA]) for z in zadania]
    with sesja() as s:
        z = listy._otworz(s, w.id, autor)
        if z.lista.usunieta is not None:
            s.rollback()
            raise BladPamieci(f"listy „{w.nazwa}” już nie ma")
        numery = z.dodaj(nowe)
        z.zamknij(f"przydzielone zadania: {', '.join(map(str, numery))}")
        return numery


def wycofaj(lista: int, autor: str, numery: Iterable[int]) -> None:
    """Zadania, których wiadomość nie wyszła: bez niej osoba by o nich nie wiedziała."""
    with sesja() as s:
        z = listy._otworz(s, lista, autor)
        for nr in set(numery) & z.wiersze.keys():
            z.usun(nr)
        z.zamknij("zadania, których nie udało się wysłać")


# --- wiadomość ----------------------------------------------------------------------------------------------------
def _klucz(lista: int, nr: int) -> str:
    return f"{_PRZED}{lista}:{nr}"


def _karta(m: Meta | None) -> Karta | None:
    try:
        return Karta(**json.loads(m.wartosc)) if m is not None else None
    except (ValueError, TypeError):
        return None


def _meta(lista: int, nr: int, k: Karta) -> Meta:
    k = replace(k, imie=k.imie[:80])
    return Meta(klucz=_klucz(lista, nr), wartosc=json.dumps(asdict(k), ensure_ascii=False, separators=(",", ":")))


def nowy_token() -> str:
    return secrets.token_hex(4)


def zapamietaj(lista: int, nr: int, k: Karta, link: str = "") -> None:
    with sesja() as s:
        s.merge(_meta(lista, nr, k))
        x = s.get(Lista, lista)
        kolumna = uklad(listy._widok(x)).link if x is not None else ""
        if link and kolumna:
            z = listy._otworz(s, lista, None)
            if nr in z.wiersze:  # część tego samego przydziału, więc bez osobnej zmiany do cofnięcia
                z.wiersze[nr].dane = listy._json(z.dane(nr) | {kolumna: link})
        # Porządek przy okazji: karty list, których nie ma już na dobre.
        sa = {str(i) for i in s.scalars(select(Lista.id))}
        for klucz in s.scalars(select(Meta.klucz).where(Meta.klucz.startswith(_PRZED))).all():
            if klucz.split(":")[1] not in sa:
                s.execute(delete(Meta).where(Meta.klucz == klucz))


def narysowane(lista: int, nr: int, token: str, widac: str) -> None:
    with sesja() as s:
        m = s.get(Meta, _klucz(lista, nr))
        if (k := _karta(m)) is not None and k.token == token:
            m.wartosc = _meta(lista, nr, replace(k, widac=widac)).wartosc


def zapomnij(lista: int, nr: int) -> None:
    with sesja() as s:
        s.execute(delete(Meta).where(Meta.klucz == _klucz(lista, nr)))


def skrot_karty(tresc: object) -> str:
    return hashlib.sha256(json.dumps(tresc, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:8]


def _zadanie(w: listy.Widok, u: Uklad, nr: int, dane: dict, k: Karta) -> Zadanie:
    termin = str(dane.get(u.termin) or "")[:10] if u.termin else ""
    stan = u.stany.index(x) if (x := dane.get(u.stan)) in u.stany else DO_ZROBIENIA
    return Zadanie(
        w.id,
        nr,
        w.nazwa,
        str(dane.get(u.zadanie) or ""),
        str(dane.get(u.osoba) or ""),
        date.fromisoformat(termin) if termin else None,
        stan,
        k,
    )


def karty(lista: int) -> dict[int, Karta]:
    """{numer wiersza: jego wiadomość}"""
    with sesja() as s:
        wynik = {}
        for m in s.scalars(select(Meta).where(Meta.klucz.startswith(f"{_PRZED}{lista}:"))):
            if (k := _karta(m)) is not None:
                wynik[int(m.klucz.rsplit(":", 1)[1])] = k
        return wynik


def z_listy(lista: int) -> dict[int, Zadanie | None]:
    """Zadania tej listy, które mają wiadomość. None: wiersza już nie ma, a wiadomość została."""
    if not (moje := karty(lista)):
        return {}
    from openkamil.db.modele import WierszListy

    with sesja() as s:
        x = s.get(Lista, lista)
        if x is None or x.usunieta is not None:
            return dict.fromkeys(moje)
        w = listy._widok(x)
        dane = {
            v.nr: json.loads(v.dane)
            for v in s.scalars(select(WierszListy).where(WierszListy.lista == lista, WierszListy.nr.in_(moje)))
        }
    try:
        u = uklad(w)
    except BladPamieci:  # ktoś przebudował listę: wiadomości zostają, jak były
        log.info("zadania: lista %s nie ma już kolumn zadań", lista)
        return {}
    return {nr: _zadanie(w, u, nr, dane[nr], k) if nr in dane else None for nr, k in moje.items()}


def jedno(lista: int, nr: int) -> Zadanie | None:
    return z_listy(lista).get(nr)


def zmien(z: Zadanie, stan: int, autor: str, osoba: tuple[str, str] | None = None) -> bool:
    """Nowy stan na liście. `osoba` (numer, imię): kto właśnie wziął zadanie bez osoby; gdy ktoś był szybszy, BladPamieci.
    False: już tak było."""
    with sesja() as s:
        zapis = listy._otworz(s, z.lista, autor)
        k = _karta(s.get(Meta, _klucz(z.lista, z.nr)))
        if zapis.lista.usunieta is not None or z.nr not in zapis.wiersze or k is None or k.token != z.karta.token:
            s.rollback()
            raise BladPamieci("tego zadania nie ma już na liście")
        u, dane = uklad(zapis.widok), zapis.dane(z.nr)
        nowe = dane | {u.stan: u.stany[stan]}
        if osoba is not None:
            if dane.get(u.osoba) and (k.osoba, dane.get(u.osoba)) != osoba:
                s.rollback()
                raise BladPamieci("ktoś już wziął to zadanie")
            nowe[u.osoba] = osoba[1][:80]
            s.merge(_meta(z.lista, z.nr, replace(k, osoba=osoba[0], imie=osoba[1])))
        if nowe == dane:
            s.rollback()
            return False
        zapis.zmien(z.nr, nowe)
        zapis.zamknij(f"zadanie {z.nr}: {u.stany[stan]}")
        return True


# --- dla reszty programu ------------------------------------------------------------------------------------------
def widoczne(g: Gdzie, miejsce: Miejsce, osoba: str) -> list[Zadanie]:
    """Zadania z list, które widać w tej rozmowie, a w rozmowie prywatnej także te, które dostała ta osoba."""
    with sesja() as s:
        metki = [(m.klucz, _karta(m)) for m in s.scalars(select(Meta).where(Meta.klucz.startswith(_PRZED)))]
    z_list = {w.id for w in listy.moje(g, miejsce)}
    wynik = []
    for lista in sorted({int(k.split(":")[1]) for k, _ in metki}):
        moje = {int(k.split(":")[2]) for k, x in metki if x and k.startswith(f"{_PRZED}{lista}:") and x.osoba == osoba}
        if lista not in z_list and not (g.tylko_osoba() and moje):
            continue
        wynik += [z for nr, z in z_listy(lista).items() if z is not None and (lista in z_list or nr in moje)]
    return wynik


def po_zmianie_listy(lista: int, w_tle: Callable[[Callable[[], None]], None]) -> None:
    """Ktoś zmienił listę: wiadomości z zadaniami mają pokazywać to samo."""
    if karty(lista):
        from openkamil.kanaly import slack_zadania

        w_tle(lambda: slack_zadania.odswiez(lista))


def usun_osoby(s: Session, zespol: str, osoba: str) -> int:
    """„Usuń moje dane”: znika powiązanie osoby z wiadomościami. Wiersze na listach zespołu rządzą się listami."""
    ile = 0
    for m in s.scalars(select(Meta).where(Meta.klucz.startswith(_PRZED))).all():
        k = _karta(m)
        if k is None or k.zespol != zespol or osoba not in (k.osoba, k.zlecil):
            continue
        ile += 1
        if k.osoba == osoba:
            s.delete(m)
        else:
            m.wartosc = _meta(0, 0, replace(k, zlecil="")).wartosc
    return ile
