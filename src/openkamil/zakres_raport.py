"""Raport z zadania na jedną zgodę: ile zrobione, ile odłożone, kto odpisał.

Liczby bierze kod z dziennika, z kart i ze skrzynki, a Kamil tylko je przekazuje. Rzecz spoza zakresu ma w szkicu
znacznik zgody i odbiorców (`KLUCZ`), więc następne uruchomienie wie, co człowiek z nią zrobił: czekającej nie stawia na
drugiej karcie, a o odrzuconą nie pyta od nowa. Nowe odłożone rzeczy dołączają do karty, która już czeka: po tygodniu
człowiek ma jedną kartę, a nie siedem."""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import karta_zbiorcza, szkice, zgody
from openkamil.db.modele import DzialanieBezPytania, Szkic
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.zakres import Zakres

KLUCZ = "_poza_zgoda"  # w argumentach szkicu; nie trafia do narzędzia
NIEPEWNE = "nie wiadomo, czy doszło"  # początek wyniku w dzienniku
WSTECZ = timedelta(days=90)
ODPOWIEDZI = timedelta(days=30)  # tyle wstecz szukamy odpowiedzi w skrzynce
MAX_KART, MAX_NAZW, MAX_LACZONYCH = 500, 20, 20
_NUMER_MAILA = re.compile(r"(.*?)(<[^<>\s]+@[^<>\s]+>)", re.S)


def znacznik(z: Zakres | None, komu: Iterable[str], start: datetime, *, tekst: bool = False) -> dict:
    """`start`: początek zlecenia, które to odłożyło. Zostaje przy rzeczy także na karcie z późniejszego dnia.
    `tekst`: po kliknięciu ta sama treść pójdzie w zadaniu bez pytania (`zakres.Ocena.tekst`), więc karta to mówi."""
    if z is None:
        return {}
    return {KLUCZ: {"zgoda": z.id, "komu": list(komu), "od": start.isoformat(), **({"tekst": True} if tekst else {})}}


def _komu(sz: szkice.WidokSzkicu) -> list[str]:
    return sz.argumenty[KLUCZ].get("komu") or []


def _odlozone(znak: dict, utworzono: datetime) -> datetime:
    """Kiedy tę rzecz odłożono. Karta złożona z kilku dni ma datę najnowszego."""
    try:
        return min(utworzono, datetime.fromisoformat(znak["od"]))
    except (KeyError, TypeError, ValueError):
        return utworzono


def wczesniejsze(p: Praca, sz: szkice.WidokSzkicu) -> list[int]:
    """Karty z poprzednich uruchomień stałego zadania, do których dołączy ta nowa: ta sama zgoda, to samo narzędzie i
    miejsce. Karta z rzeczą dla tej samej osoby zostaje osobno, bo jedno kliknięcie wysłałoby jej obie."""
    if p.rutyna is None:
        return []
    znaki = [x["argumenty"].get(KLUCZ) for x in karta_zbiorcza.pozycje(sz)]
    if not znaki or not all(isinstance(x, dict) for x in znaki):
        return []
    from openkamil.db import sesja
    from openkamil.zakres import aktualna

    zgoda = aktualna(znaki[0]["zgoda"], sz.kto)
    numery = {znaki[0]["zgoda"], *((zgoda.id, *zgoda.poprzednie) if zgoda is not None else ())}
    if any(x["zgoda"] not in numery for x in znaki):
        return []
    q = select(Szkic).where(
        Szkic.stan == szkice.CZEKA,
        Szkic.kto == sz.kto,
        Szkic.osoba == sz.osoba,
        Szkic.narzedzie == sz.narzedzie,
        Szkic.argumenty.contains(f'"{KLUCZ}"'),
        Szkic.utworzono > datetime.now(UTC) - szkice.WAZNOSC,
        Szkic.id.not_in([sz.id, *p.szkice]),
    )
    with sesja() as s:
        karty = [szkice._widok(w) for w in s.scalars(q.order_by(Szkic.id.desc()).limit(MAX_LACZONYCH))]
    nowi = {o for x in znaki for o in x.get("komu") or []}
    pasuja = []
    for k in karty:
        stare = [x["argumenty"].get(KLUCZ) for x in karta_zbiorcza.pozycje(k)]
        if (
            (k.kanal, k.rozmowa) == (sz.kanal, sz.rozmowa)
            and all(isinstance(x, dict) and x.get("zgoda") in numery for x in stare)
            and not nowi & {o for x in stare for o in x.get("komu") or []}
        ):
            pasuja.append(k.id)
            nowi |= {o for x in stare for o in x.get("komu") or []}
    return pasuja


def z_poprzednich_dni(sz: szkice.WidokSzkicu, start: datetime) -> str:
    """Zdanie dla Kamila: karta, którą odda człowiekowi, ma też rzeczy odłożone wcześniej."""
    znaki = [x["argumenty"].get(KLUCZ) or {} for x in karta_zbiorcza.pozycje(sz)]
    dawne = [o for x in znaki if x.get("od") not in (None, start.isoformat()) for o in x.get("komu") or []]
    if not dawne:
        return ""
    return (
        f" Na tej karcie są też rzeczy odłożone w poprzednich uruchomieniach ({_lista([zgody._krotko(o) for o in dawne])}"
        "), a poprzednia karta już nie działa: powiedz o tym człowiekowi jednym zdaniem."
    )


def _odmowa(x: szkice.WidokSzkicu) -> bool:
    """Człowiek tego nie chce. Z uwagą chciał poprawki, a kartę zdjętą przez program można pokazać jeszcze raz."""
    return not x.uwaga and not x.zdjal_program


def z_kart(s: Any, z: Zakres) -> list[szkice.WidokSzkicu]:
    """Rzeczy spoza tej zgody, które trafiły na karty, od najnowszej; każda pozycja wspólnej karty osobno."""
    teraz = datetime.now(UTC)
    q = select(Szkic).where(Szkic.argumenty.contains(f'"{KLUCZ}"'), Szkic.utworzono > teraz - WSTECZ)
    numery = {z.id, *z.poprzednie}
    return [
        dataclasses.replace(x, utworzono=_odlozone(x.argumenty[KLUCZ], x.utworzono))
        for w in s.scalars(q.order_by(Szkic.id.desc()).limit(MAX_KART))
        for x in karta_zbiorcza.osobno(szkice._widok(w))
        if isinstance(x.argumenty.get(KLUCZ), dict)
        and x.argumenty[KLUCZ].get("zgoda") in numery
        and (x.stan != szkice.CZEKA or x.utworzono > teraz - szkice.WAZNOSC)
    ]


def z_kart_komu(z: Zakres, od: datetime | None, *, odrzucone: bool) -> list[list[str]]:
    """Odbiorcy rzeczy z kart, których nie robimy drugi raz: zrobione, niepewne, czekające, a z `odrzucone` też te."""
    from openkamil.db import sesja

    zajete = {szkice.WYKONANY, szkice.ZATWIERDZONY, szkice.CZEKA}
    with sesja() as s:
        return [
            _komu(x)
            for x in z_kart(s, z)
            if (od is None or x.utworzono >= od)
            and (x.stan in zajete or (odrzucone and x.stan == szkice.ODRZUCONY and _odmowa(x)))
        ]


def rozstrzygniete(
    z: Zakres,
    komu: Iterable[str],
    od: datetime | None,
    *,
    pomin: Iterable[int],
    start: datetime,
    odrzucone: bool,
    zdejmij: Callable[[szkice.WidokSzkicu], bool] | None = None,
) -> str:
    """Co już wiadomo o tych odbiorcach z kart tego zadania. Pusty tekst: nic, można działać. `pomin`: karty z tego
    zlecenia (`start`: jego początek; na jego karcie mogą być też rzeczy z poprzednich dni), `odrzucone`: czy odmowa człowieka też zatrzymuje (w uruchomieniu bez niego tak), `zdejmij`: rzecz mieści
    się już w zgodzie, więc jej czekająca karta jest zbędna (prawda: zdjęta, można działać)."""
    from openkamil.db import sesja

    komu, pomin = set(komu), set(pomin)
    if not komu:
        return ""
    with sesja() as s:
        z_wczesniej = z_kart(s, z)
    for x in z_wczesniej:
        trafieni = komu & set(_komu(x))
        z_tego = x.id in pomin and x.argumenty[KLUCZ].get("od") in (None, start.isoformat())
        if not trafieni or z_tego or (od is not None and x.utworzono < od):
            continue
        kto = ", ".join(zgody._krotko(o) for o in sorted(trafieni)[:5])
        if x.stan == szkice.CZEKA:
            if zdejmij is not None and zdejmij(x):
                continue
            return (
                f"Pominięte: {kto} już czeka na karcie z {x.utworzono.astimezone():%d.%m, %H:%M}. Nie rób "
                "drugiej karty; wymień to w podsumowaniu jako odłożone."
            )
        if x.stan == szkice.ZATWIERDZONY:
            return (
                f"Pominięte: {kto}. Człowiek kliknął „Zatwierdź”, ale nie wiadomo, czy to doszło. Nie rób tego drugi raz "
                "bez sprawdzenia i wymień to w podsumowaniu."
            )
        if x.stan == szkice.WYKONANY:
            return f"Pominięte: {kto} już to dostał po kliknięciu człowieka na karcie. Nic nie wysłałem drugi raz."
        if odrzucone and x.stan == szkice.ODRZUCONY and _odmowa(x):
            return f"Pominięte: {kto} człowiek już odrzucił na karcie w tym zadaniu, więc nie pytam o to drugi raz."
    return ""


def karty(s: Any, z: Zakres, od: datetime) -> str:
    """Zdania o rzeczach z kart: zrobione po kliknięciu od `od`, czekające i odrzucone."""
    wszystkie = z_kart(s, z)

    def nazwy(stan: str) -> list[str]:
        return [
            ", ".join(zgody._krotko(o) for o in _komu(x)) or x.tytul
            for x in wszystkie
            if x.stan == stan and not (stan == szkice.ODRZUCONY and not _odmowa(x))
        ]

    t = ""
    if po_kliknieciu := sum(x.stan == szkice.WYKONANY and (x.rozstrzygnieto or x.utworzono) >= od for x in wszystkie):
        t += f" Dziś zrobione też po kliknięciu na karcie: {po_kliknieciu}."
    if niepewne := nazwy(szkice.ZATWIERDZONY):
        t += f" Po kliknięciu nie wiadomo, czy doszło (sprawdź, zanim powtórzysz): {_lista(niepewne)}."
    if czeka := nazwy(szkice.CZEKA):
        t += f" Odłożone, czekają na kliknięcie człowieka: {len(czeka)} ({_lista(czeka)})."
    if nie := nazwy(szkice.ODRZUCONY):
        t += f" Odrzucone przez człowieka, pomiń: {_lista(nie)}."
    return t


def _lista(nazwy: list[str]) -> str:
    n = list(dict.fromkeys(nazwy))
    return ", ".join(n[:MAX_NAZW]) + (f" i jeszcze {len(n) - MAX_NAZW}" if len(n) > MAX_NAZW else "")


def _wyslane_maile(s: Any, z: Zakres) -> dict[str, dict[str, tuple[str, datetime]]]:
    """Skrzynka -> numer wiadomości -> (do kogo, kiedy). Z dziennika i z kart."""
    od = datetime.now(UTC) - ODPOWIEDZI
    q = (
        select(Szkic, DzialanieBezPytania.odbiorcy)
        .join(DzialanieBezPytania, DzialanieBezPytania.szkic == Szkic.id)
        .where(
            DzialanieBezPytania.zgoda.in_((z.id, *z.poprzednie)),
            DzialanieBezPytania.rodzaj == zgody.MAIL,
            DzialanieBezPytania.kiedy >= od,
        )
    )
    pary = [(szkice._widok(w), json.loads(odbiorcy)) for w, odbiorcy in s.execute(q)]
    pary += [(x, _komu(x)) for x in z_kart(s, z) if x.stan == szkice.WYKONANY and x.utworzono >= od]
    wynik: dict[str, dict[str, tuple[str, datetime]]] = {}
    for x, komu in pary:
        adresy = [o.split(":", 1)[-1].casefold() for o in komu]
        for przed, numer in _NUMER_MAILA.findall(x.wynik or ""):  # wspólna karta ma w wyniku kilka maili
            if any(a in przed.casefold() for a in adresy):
                konto = str(x.argumenty.get("skrzynka") or z.konto or "")
                kto = ", ".join(zgody._krotko(o) for o in komu)
                wynik.setdefault(konto, {})[numer] = (kto, x.utworzono)
    return wynik


def _ze_strony(s: Any, z: Zakres) -> str:
    """Maile wysłane ze strony poczty nie mają numeru, po którym program znajduje odpowiedzi."""
    q = (
        select(Szkic.argumenty)
        .join(DzialanieBezPytania, DzialanieBezPytania.szkic == Szkic.id)
        .where(
            DzialanieBezPytania.zgoda.in_((z.id, *z.poprzednie)),
            DzialanieBezPytania.rodzaj == zgody.MAIL,
            DzialanieBezPytania.kiedy >= datetime.now(UTC) - ODPOWIEDZI,
            DzialanieBezPytania.narzedzie == "przegladarka_zatwierdz_klik",
        )
    )
    if not (ile := len(list(s.scalars(q)))):
        return ""
    return (
        f" Ze strony poczty wysłane: {ile}. Odpowiedzi na nie sprawdź w tej skrzynce w przeglądarce (szukaj po adresach "
        "z listy), zanim podasz ich liczbę."
    )


def odpowiedzi(z: Zakres) -> str:
    """Kto odpisał na maile z tego zadania. Pusty tekst, gdy żaden nie wyszedł; nieudane sprawdzenie nazwane wprost."""
    from openkamil.db import sesja
    from openkamil.poczta import porzadek

    with sesja() as s:
        maile = _wyslane_maile(s, z)
        strona = _ze_strony(s, z)
    if not maile:
        return strona
    odpisali: list[str] = []
    uciete = False
    for konto, wyslane in maile.items():
        try:
            kto, za_duzo = porzadek.kto_odpisal(
                {nr: do for nr, (do, _) in wyslane.items()}, min(k for _, k in wyslane.values()), konto or None
            )
        except BladPamieci as e:
            return f" Odpowiedzi nie sprawdzone: {e} Nie podawaj ich liczby.{strona}"
        odpisali += kto
        uciete |= za_duzo
    ile = len(dict.fromkeys(odpisali))
    co = "co najmniej " if uciete else ""
    return f" Odpowiedziało na maile z ostatnich {ODPOWIEDZI.days} dni: {co}{ile}" + (
        f" ({_lista(odpisali)}).{strona}" if odpisali else f".{strona}"
    )
