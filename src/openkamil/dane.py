"""Liczenie i zmiany na kilku listach naraz (listy.py), także razem z tabelami z plików.

Pytania ludzi rzadko mieszczą się w jednej tabeli: „kto z zamówień nie zapłacił”, „oznacz jako opłacone te faktury, które są
na wyciągu”. Tu zapytanie widzi wszystkie listy, które wolno tu zobaczyć, i podane pliki, każde pod swoją nazwą.

- Liczy i zmienia SQL na kopii w pamięci. Kopia nie ma dostępu do bazy OpenKamila ani do dysku.
- Zmiana wraca z kopii na listy tą samą drogą co zwykły zapis: typy kolumn, „ten sam wiersz”, limit, historia.
- Kilka list zmienia się razem albo wcale, a jedno „cofnij” przywraca wszystkie.
- Gdy w trakcie liczenia ktoś zmienił którąś z tych list, liczymy od nowa na świeżych danych.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar

from sqlalchemy import func, select

from openkamil import listy, listy_slowa, seria
from openkamil.db.modele import WierszListy
from openkamil.db.polaczenie import sesja
from openkamil.listy import NR, SYSTEMOWE, Kolumna, Podane, Widok, _q
from openkamil.pamiec import BladPamieci, Gdzie

if TYPE_CHECKING:
    from openkamil.rozmowa.model import Miejsce

T = TypeVar("T")
PROBY = 3  # tyle razy liczymy od nowa, gdy ktoś w tym czasie zmienia te same listy
CUDZYSLOW = re.compile(r'"([^"\n]+)"')
MAX_PLIKOW = 8
MAX_POLECEN = 20
W_SPISIE = 2500  # znaków spisu tabel w błędzie
# Dwie listy mogą mieć tę samą nazwę: moja prywatna i wspólna. Samą nazwę dostaje bliższa osobie, druga z dopiskiem.
_BLISKO = {"osoba": 0, "rozmowa": 1, "zespol": 2}
_DOPISEK = {"osoba": "prywatna", "rozmowa": "z tej rozmowy", "zespol": "zespołu"}
_ZAPIS = {sqlite3.SQLITE_INSERT: "INSERT", sqlite3.SQLITE_UPDATE: "UPDATE", sqlite3.SQLITE_DELETE: "DELETE"}


@dataclass(frozen=True)
class Plik:
    nazwa: str  # pod tą nazwą stoi w zapytaniu
    lista: seria.Lista


@dataclass
class Tabela:
    nazwa: str
    kolumny: tuple[Kolumna, ...]
    widok: Widok | None = None  # None: tabela z pliku
    surowe: dict[int, str] = field(default_factory=dict)

    def opis(self) -> str:
        kolumny = ", ".join(_q(k.nazwa) + ("" if k.typ == "tekst" else f" {k.typ}") for k in self.kolumny)
        return f"{_q(self.nazwa)} ({kolumny})"


def _z_nazwami(widoki: Iterable[Widok], stale: Mapping[str, int] | None = None) -> list[tuple[str, Widok]]:
    """`stale`: pod jaką nazwą zapisane zapytanie zna listę o tym numerze. Działa dalej, gdy ktoś zmieni jej nazwę albo
    założy drugą o takiej samej."""
    widoki = list(widoki)
    numery = {w.id: w for w in widoki}
    wynik = {nazwa: numery[id_] for nazwa, id_ in (stale or {}).items() if id_ in numery}
    zajete = {n.casefold() for n in wynik}
    for w in sorted(widoki, key=lambda w: _BLISKO[w.zakres]):  # w obrębie zakresu zostaje: ostatnio używane pierwsze
        nazwa = w.nazwa if w.nazwa.casefold() not in zajete else f"{w.nazwa} ({_DOPISEK[w.zakres]})"
        if nazwa.casefold() not in zajete:
            zajete.add(nazwa.casefold())
            wynik[nazwa] = w
    return list(wynik.items())


def _z_pliku(c: sqlite3.Connection, p: Plik) -> Tabela:
    """Tabela z arkusza z typami poznanymi po wartościach. Bez limitu kolumn: nic z niej nie zostaje na stałe."""
    ks, klucze = [], []
    for nazwa in p.lista.kolumny:
        kl = seria.klucz(nazwa)
        czysta = " ".join(nazwa.replace('"', "").split())
        if kl not in p.lista.miejsca or not czysta or czysta.casefold() in {k.nazwa.casefold() for k in ks}:
            continue
        pary = [(w.surowe.get(kl), w.teksty.get(kl, "")) for w in p.lista.wiersze if w.teksty.get(kl)]
        ks.append(Kolumna(czysta, listy._typ(pary)))
        klucze.append(kl)
    if not ks:
        raise BladPamieci(f"{p.lista.skad}: nie widzę wiersza z nazwami kolumn")

    def pole(k: Kolumna, kl: str, w: seria.Wiersz) -> object:
        if not w.teksty.get(kl):
            return None
        if k.typ == "tekst":
            return w.teksty[kl]
        return listy._do_sql(k, listy.wartosc(k, w.surowe.get(kl)))

    pola = [_q(NR), *(_q(k.nazwa) if k.typ in ("liczba", "kwota") else f"{_q(k.nazwa)} COLLATE pl" for k in ks)]
    c.execute(f"CREATE TABLE {_q(p.nazwa)} ({', '.join(pola)})")
    c.executemany(
        f"INSERT INTO {_q(p.nazwa)} VALUES ({', '.join('?' * len(pola))})",  # noqa: S608
        [[w.nr, *(pole(k, kl, w) for k, kl in zip(ks, klucze, strict=True))] for w in p.lista.wiersze],
    )
    return Tabela(p.nazwa, tuple(ks))


class Kopia:
    """Listy wymienione w zapytaniu i pliki jako tabele w pamięci. Pamięta, które tabele zapytanie czyta i zmienia."""

    def __init__(
        self,
        widoki: Iterable[Widok],
        pliki: Sequence[Plik],
        teksty: Sequence[str],
        *,
        zapis: bool,
        stale: Mapping[str, int] | None = None,
    ) -> None:
        self.wszystkie = _z_nazwami(widoki, stale)
        self.zapis = zapis
        self.czytane: set[str] = set()
        self.zmieniane: set[str] = set()
        self.tabele: dict[str, Tabela] = {}
        male = "\n".join(teksty).casefold()
        self.c = listy._polacz()
        zajete = {n.casefold() for n, _ in self.wszystkie}
        for p in pliki:
            if p.nazwa.casefold() in zajete:
                raise BladPamieci(f"„{p.nazwa}” to już nazwa listy albo innego pliku: podaj przy pliku inną (jako)")
            zajete.add(p.nazwa.casefold())
            self.tabele[p.nazwa.casefold()] = _z_pliku(self.c, p)
        for nazwa, w in self.wszystkie:
            if nazwa.casefold() in male:
                # Nowy wiersz dostaje kolejny numer, nigdy numer wiersza, którego już nie ma: po numerach poznajemy zmiany.
                surowe = listy._tabela(self.c, w, nazwa, "INTEGER PRIMARY KEY AUTOINCREMENT")
                self.tabele[nazwa.casefold()] = Tabela(nazwa, w.kolumny, w, surowe)
        listy._ogranicz(self.c, self._pozwol)

    def close(self) -> None:
        self.c.close()

    def _pozwol(self, co: int, a: str | None, b: str | None, *reszta: object) -> int:
        if co == sqlite3.SQLITE_READ and a is not None:
            self.czytane.add(a.casefold())
        if co not in _ZAPIS:
            return listy._pozwol(co, a, b, *reszta)
        t = self.tabele.get((a or "").casefold())
        if not self.zapis or t is None or t.widok is None or b in SYSTEMOWE:
            return sqlite3.SQLITE_DENY
        self.zmieniane.add(t.nazwa.casefold())
        return sqlite3.SQLITE_OK

    def wykonaj(self, sql: str, odbierz: Callable[[sqlite3.Cursor], T] = sqlite3.Cursor.fetchall) -> T:
        try:
            return odbierz(self.c.execute(sql.strip().rstrip(";")))
        except (sqlite3.Error, sqlite3.Warning) as e:
            raise BladPamieci(self.blad(e)) from None

    def uzyte(self) -> list[Widok]:
        return [t.widok for k, t in self.tabele.items() if t.widok is not None and k in self.czytane | self.zmieniane]

    def typy(self) -> tuple[Kolumna, ...]:
        """Kolumny, których typ jest pewny: pod jedną nazwą wszędzie taki sam. Przy innych decyduje wartość."""
        typy: dict[str, Kolumna | None] = {}
        for x in (x for t in self.tabele.values() for x in t.kolumny):
            typy[x.nazwa] = x if x.nazwa not in typy or typy[x.nazwa] == x else None
        return tuple(x for x in typy.values() if x is not None)

    def spis(self) -> str:
        """Co tu jest do użycia: bez tego po literówce w nazwie trzeba zgadywać."""
        tabele = [*self.tabele.values()]
        tabele += [Tabela(n, w.kolumny) for n, w in self.wszystkie if n.casefold() not in self.tabele]
        t = "; ".join(x.opis() for x in tabele)
        return t if len(t) <= W_SPISIE else t[:W_SPISIE] + "… (całość: lista_czytaj bez nazwy)"

    def blad(self, e: Exception) -> str:
        t = str(e)
        co = "polecenie" if self.zapis else "zapytanie"
        if "not authorized" in t or "prohibited" in t:
            if not self.zapis:
                return "zapytanie: tylko odczyt (SELECT albo WITH). Wiersze kilku list zmienia dane_zmien"
            return (
                "polecenie: INSERT, UPDATE albo DELETE na wierszach list. Pliki są tylko do odczytu, kolumn "
                f"{', '.join(SYSTEMOWE)} się nie zmienia, a nazwy i kolumny samej listy zmienia lista_zmien"
            )
        if "interrupted" in t:
            return f"{co} liczyło się ponad {listy.LIMIT_ZAPYTANIA_S:.0f} s; uprość je albo zawęź przez WHERE"
        if "one statement" in t:
            return f"{co}: jedno polecenie SQL w jednym tekście" + (", kolejne jako następne" if self.zapis else "")
        if f".{NR}" in t and "UNIQUE" in t:
            return (
                f"nowym wierszom numer ({NR}) nadaje lista: wymień w INSERT i w SELECT same kolumny z danymi, "
                "bez gwiazdki"
            )
        jest = self.spis()
        return f"{co} nie działa: {t}. " + (f"Tabele: {jest}. Teksty w apostrofach" if jest else BRAK_TABEL)


BRAK_TABEL = "Nie widać tu żadnej listy ani pliku: podaj pliki albo załóż listę (lista_zaloz)"


# --- liczenie ---------------------------------------------------------------------------------------------------------


class Policzone(NamedTuple):
    wynik: listy.Wynik
    uzyte: list[Widok]
    do_pliku: Widok  # typy kolumn wyniku, żeby kwota w Excelu była kwotą


def policz(
    g: Gdzie, miejsce: Miejsce | None, sql: str, pliki: Sequence[Plik] = (), *, ile: int = listy.W_ODPOWIEDZI
) -> Policzone:
    with closing(Kopia(listy.moje(g, miejsce), pliki, [sql], zapis=False)) as k:
        if not k.wszystkie and not pliki:
            raise BladPamieci(BRAK_TABEL)
        wynik = k.wykonaj(sql, lambda kursor: listy._wynik(kursor, ile))
        return Policzone(wynik, k.uzyte(), Widok(0, "osoba", "", "Wynik", "", k.typy(), (), listy._teraz()))


# --- zmiana -----------------------------------------------------------------------------------------------------------


@dataclass
class Plan:
    """Co zapytania zrobiły z jedną listą na kopii."""

    tabela: Tabela
    usun: list[int] = field(default_factory=list)
    podane: Podane = field(default_factory=Podane)

    @property
    def widok(self) -> Widok:
        assert self.tabela.widok is not None  # noqa: S101
        return self.tabela.widok


class Zmieniona(NamedTuple):
    widok: Widok
    opis: str
    ile: int


class Zmienione(NamedTuple):
    listy: list[Zmieniona]
    uwagi: list[str]


def _wartosc(k: Kolumna, v: object) -> str | bool | None:
    """Wynik rachunku w SQL-u to liczba dwójkowa: 0,1 + 0,2 ma zostać 0,3."""
    return listy.wartosc(k, round(v, 6) if isinstance(v, float) else v)


def _wiersze(k: Kopia, t: Tabela) -> dict[int, tuple]:
    pola = ", ".join(_q(n) for n in (NR, *(x.nazwa for x in t.kolumny)))
    return {x[0]: x[1:] for x in k.wykonaj(f"SELECT {pola} FROM {_q(t.nazwa)}")}  # noqa: S608


def _plan(t: Tabela, przed: dict[int, tuple], po: dict[int, tuple]) -> Plan:
    plan = Plan(t, usun=[nr for nr in przed if nr not in po])
    grosze: set[str] = set()
    nowych = 0
    for nr, w in po.items():
        if (stare := przed.get(nr)) == w:
            continue
        nowych += stare is None
        miejsce = f"„{t.nazwa}”, " + (f"wiersz {nr}" if stare is not None else f"nowy wiersz {nowych}")
        dane: dict[str, Any] = {}
        for j, k in enumerate(t.kolumny):
            if (w[j] is None) if stare is None else (w[j] == stare[j]):
                continue
            try:
                dane[k.nazwa] = _wartosc(k, w[j])
            except ValueError as e:
                plan.podane.bledy.append(f"{miejsce}, „{k.nazwa}”: „{str(w[j])[:60]}” {e}")
                continue
            if k.typ == "kwota" and isinstance(w[j], float) and Decimal(str(dane[k.nazwa])).as_tuple().exponent < -2:
                grosze.add(k.nazwa)
        if stare is None and not dane:
            plan.podane.bledy.append(f"{miejsce} jest pusty")
        elif dane:
            plan.podane.wiersze.append((miejsce, nr if stare is not None else None, dane))
    if grosze:
        plan.podane.uwagi.append(
            f"Na liście „{t.nazwa}” kwoty mają ułamki grosza ({', '.join(sorted(grosze))}): zwykle trzeba round(…, 2)"
        )
    return plan


def _policz_zmiany(
    g: Gdzie, miejsce: Miejsce | None, polecenia: Sequence[str], pliki: Sequence[Plik], slowa: tuple[str, ...]
) -> list[Plan]:
    with closing(Kopia(listy.moje(g, miejsce), pliki, polecenia, zapis=True)) as k:
        if not k.wszystkie:
            raise BladPamieci("nie widać tu żadnej listy do zmiany. Nową zakłada lista_zaloz")
        przed = {n: _wiersze(k, t) for n, t in k.tabele.items() if t.widok is not None}
        for sql in polecenia:
            k.wykonaj(sql)
        if not k.zmieniane:
            raise BladPamieci("te polecenia niczego nie zmieniają: podaj INSERT, UPDATE albo DELETE. Liczy dane_policz")
        plany = [_plan(k.tabele[n], przed[n], _wiersze(k, k.tabele[n])) for n in sorted(k.zmieniane)]
    for x in plany:
        if x.podane.wiersze:
            listy_slowa.sprawdz(g, x.widok, slowa)
    bledy = Podane(bledy=[b for x in plany for b in x.podane.bledy])
    bledy.sprawdz()
    return [x for x in plany if x.usun or x.podane.wiersze]


def _aktualny(z: listy.Zapis, plan: Plan) -> bool:
    w = plan.widok
    teraz = replace(z.widok, zmieniono=w.zmieniono, wierszy=w.wierszy)
    return z.lista.usunieta is None and teraz == w and {nr: x.dane for nr, x in z.wiersze.items()} == plan.tabela.surowe


def zmien(
    g: Gdzie,
    miejsce: Miejsce | None,
    polecenia: Sequence[str],
    pliki: Sequence[Plik] = (),
    *,
    slowa: Iterable[str],
    proba: bool = False,
) -> Zmienione:
    """Wykonuje polecenia na kopii i przenosi skutek na listy: wszystko albo nic. `proba`: tylko mówi, co by się stało.
    `slowa`: jak w listy.zapisz."""
    slowa = tuple(slowa)
    for _ in range(PROBY):
        plany = _policz_zmiany(g, miejsce, polecenia, pliki, slowa)
        if not plany:
            return Zmienione([], [])
        with sesja() as s:
            # Zawsze od najniższego numeru: dwie takie zmiany naraz nie czekają na siebie nawzajem.
            pary = [(listy._otworz(s, x.widok.id, g.osoba), x) for x in sorted(plany, key=lambda x: x.widok.id)]
            if not all(_aktualny(z, x) for z, x in pary):
                s.rollback()
                continue
            wynik, uwagi = [], []
            for z, x in pary:
                for nr in x.usun:
                    z.usun(nr)
                s.flush()
                opis = listy._zapisz_wiersze(z, x.podane) if x.podane.wiersze else ""
                if x.usun:
                    usuniete = f"usunięte: {listy.ile_wierszy(len(x.usun))} (nr {listy._numery(x.usun)})"
                    opis = "; ".join(t for t in (usuniete, opis) if t)
                ile = s.scalar(select(func.count()).where(WierszListy.lista == x.widok.id)) or 0
                wynik.append(Zmieniona(x.widok, opis, ile))
                uwagi += x.podane.uwagi
            if proba:
                s.rollback()
                return Zmienione(wynik, uwagi)
            zapisane = [(z, x.opis) for (z, _), x in zip(pary, wynik, strict=True) if z.przed]
            razem = {"znak": uuid.uuid4().hex, "listy": [z.lista.id for z, _ in zapisane]}
            for z, opis in zapisane:
                z.zamknij(opis, razem if len(zapisane) > 1 else None)
            return Zmienione(wynik, uwagi)
    raise BladPamieci("nic nie zapisałem: ktoś właśnie zmienia te same listy. Spróbuj jeszcze raz za chwilę")


def nazwa_tabeli(jako: str | None, plik: str) -> str:
    nazwa = " ".join((jako or plik.rsplit(".", 1)[0]).replace('"', " ").split())
    if not nazwa or nazwa.casefold().startswith("sqlite_"):
        raise BladPamieci("jako: krótka nazwa tabeli do zapytania, np. wyciag")
    return nazwa
