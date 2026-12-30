"""Listy, które Kamil prowadzi na stałe: reklamacje, zapisy na szkolenie, sprzęt, wydatki.

Pamięć trzyma pojedyncze fakty, a plik Excela żyje w jednym zleceniu. Lista ma kolumny z typami i wiersze, do których
wraca się z każdego wątku: Kamil dopisuje, poprawia, liczy i oddaje je w Excelu.

- Liczy zapytanie SQL, nie model. Działa na kopii list w pamięci, tylko do odczytu, więc nie sięga do bazy OpenKamila.
- Kto widzi listę: cały zespół, sama osoba (tylko tam, gdzie odpowiedź czyta ona jedna) albo zamknięta rozmowa, w której
  lista powstała. W rozmowie z osobami spoza zespołu list nie ma.
- Zapis jest cały albo żaden, a każdą zmianę da się cofnąć przez `DNI_COFANIA` dni.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as godzina
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlalchemy import delete, false, func, insert, or_, select, update
from sqlalchemy.exc import DBAPIError

from openkamil import dla_zespolu, pamiec, pamiec_tekst, pamiec_wlasne, seria
from openkamil import pliki as pl
from openkamil.db.modele import Lista, WierszListy, ZmianaListy
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import WSPOLNE, BladPamieci, Gdzie

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

TYPY = ("tekst", "liczba", "kwota", "data", "tak_nie", "wybor")
MAX_LIST = 200
MAX_WIERSZY = 20_000
MAX_KOLUMN = 40
MAX_TEKST = 4000  # znaków w jednym polu
MAX_ZMIAN = 50  # tyle zmian wstecz da się cofnąć
DNI_COFANIA = 30  # potem usunięte listy i wiersze znikają z bazy na dobre
W_ODPOWIEDZI = 200  # wierszy wyniku do modelu
ZNAKOW_ODPOWIEDZI = 16_000
OSTATNICH = 30  # wierszy bez zapytania
LIMIT_ZAPYTANIA_S = 5.0
W_KONTEKSCIE = 12
ZNAKOW_KONTEKSTU = 900
NAZWA = re.compile(r"^[^\W_][^\n\"]{1,79}$")
KOLUMNA = re.compile(r"^[^\W_][^\n\"]{0,79}$")
NR = "_wiersz"
SYSTEMOWE = {NR: "Nr", "_dodano": "Dodano", "_zmieniono": "Zmieniono", "_kto": "Kto dopisał"}
KTO_WIDZI = {
    "zespol": "widzi ją cały zespół",
    "osoba": "widzi ją tylko ta osoba, w rozmowie prywatnej i w aplikacji",
    "rozmowa": "widzą ją tylko osoby z tej zamkniętej rozmowy i działa tylko tutaj",
}
_DATA = re.compile(
    r"^(?:(?P<r>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})|(?P<d2>\d{1,2})[./](?P<m2>\d{1,2})[./](?P<r2>\d{4}|\d{2}))"
    r"(?:[ T,]+(?P<g>\d{1,2}):(?P<min>\d{2})(?::\d{2}(?:\.\d+)?)?)?(?: ?r\.)?$"
)
_LICZBA = re.compile(r"^[+-]?(?:\d+|\d{1,3}(?:[ \u00a0\u202f.]\d{3})+)(?:[.,]\d+)?(?:\s*(?:zł|pln))?$", re.I)
_WALUTA = re.compile(r"€|\$|£|\b(?:EUR|USD|GBP|CHF|CZK)\b")


@dataclass(frozen=True)
class Kolumna:
    nazwa: str
    typ: str = "tekst"
    opcje: tuple[str, ...] = ()

    def opis(self) -> str:
        if self.typ == "tekst":
            return self.nazwa
        return f"{self.nazwa} ({', '.join(self.opcje) if self.opcje else self.typ.replace('_', '/')})"

    def slownik(self) -> dict:
        return {"nazwa": self.nazwa, "typ": self.typ, "opcje": list(self.opcje)}


@dataclass(frozen=True)
class Widok:
    id: int
    zakres: str
    klucz: str
    nazwa: str
    opis: str
    kolumny: tuple[Kolumna, ...]
    klucz_wiersza: tuple[str, ...]
    zmieniono: datetime
    wierszy: int = 0

    def naglowek(self) -> str:
        t = f"„{self.nazwa}”: {ile_wierszy(self.wierszy)}, {KTO_WIDZI[self.zakres]}."
        if self.opis:
            t += f" {self.opis.rstrip('.')}."
        t += f" Kolumny: {', '.join(k.opis() for k in self.kolumny)}."
        if self.klucz_wiersza:
            t += f" Ten sam wiersz poznajesz po: {', '.join(self.klucz_wiersza)}."
        return t


def ile_wierszy(n: int) -> str:
    if n == 1:
        return "1 wiersz"
    return f"{n} {'wiersze' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'wierszy'}"


def _teraz() -> datetime:
    return datetime.now(UTC)


def _json(x: object) -> str:
    return json.dumps(x, ensure_ascii=False)


# --- wartości ---------------------------------------------------------------------------------------------------------


def _na_date(v: object) -> str:
    if isinstance(v, datetime):
        return f"{v:%Y-%m-%d}" if v.time() == godzina() else f"{v:%Y-%m-%d %H:%M}"
    if isinstance(v, date):
        return v.isoformat()
    m = _DATA.match(str(v).strip())
    if m is None:
        raise ValueError("to nie data; podaj RRRR-MM-DD, także z godziną GG:MM")
    r, mies, d = (int(m[a] or m[b]) for a, b in (("r", "r2"), ("m", "m2"), ("d", "d2")))
    try:
        t = datetime(r + 2000 if r < 100 else r, mies, d, int(m["g"] or 0), int(m["min"] or 0))  # noqa: DTZ001
    except ValueError:
        raise ValueError("takiej daty nie ma w kalendarzu") from None
    return f"{t:%Y-%m-%d %H:%M}" if m["g"] else f"{t:%Y-%m-%d}"


# Telefon i NIP to nie liczby: „600 100 200” straciłoby odstępy, a „+48 600 100 200” plus.
_NUMER = re.compile(
    r"\b(?:tel|telefonu?|telefoniczny|kom[oó]rk[aię]|faks|fax|(?:tele|cell)?phone|mobile|nip|regon|pesel|krs|iban)\b",
    re.IGNORECASE,
)


def _na_liczbe(v: object) -> str:
    if isinstance(v, bool):
        raise ValueError("to nie liczba")
    if isinstance(v, str):
        if not _LICZBA.match(v.strip()):
            raise ValueError("to nie liczba (jednostkę albo obcą walutę zapisz w osobnej kolumnie)")
        v = re.sub(r"[\s\u00a0\u202f]|zł|pln", "", v.casefold())
        if re.fullmatch(r"[+-]?[1-9]\d{0,2}\.\d{3}", v):
            raise ValueError("nie wiadomo, czy kropka oddziela tysiące, czy grosze; podaj liczbę bez kropki")
        if v.count(".") > 1 and "," not in v:
            v = v.replace(".", "")
    x = pl.kwota(v)
    if not x.is_finite() or abs(x) >= 10**15:
        raise ValueError("ta liczba się nie mieści")
    return f"{x.normalize() or Decimal(0):f}"


def _na_tak_nie(v: object) -> bool:
    if isinstance(v, bool):
        return v
    t = str(v).strip().casefold()
    if t in ("tak", "t", "true", "1", "yes", "x"):
        return True
    if t in ("nie", "n", "false", "0", "no"):
        return False
    raise ValueError("podaj tak albo nie")


def wartosc(k: Kolumna, v: object) -> str | bool | None:
    """Wartość do zapisania; ValueError ma tekst dla modelu."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, list | dict):
        raise ValueError("w polu jest jedna wartość, a nie lista ani obiekt")
    if k.typ == "data":
        return _na_date(v)
    if k.typ in ("liczba", "kwota"):
        return _na_liczbe(v)
    if k.typ == "tak_nie":
        return _na_tak_nie(v)
    t = seria.tekst(v) if not isinstance(v, str) else v.strip()
    if len(t) > MAX_TEKST:
        raise ValueError(f"tekst ma {len(t)} znaków, a w polu mieści się {MAX_TEKST}")
    if k.typ == "wybor":
        for o in k.opcje:
            if pamiec_tekst.bez_ogonkow(o) == pamiec_tekst.bez_ogonkow(t):
                return o
        raise ValueError(f"do wyboru: {', '.join(k.opcje)} (nową wartość dodaje lista_zmien)")
    return t


def kolumny(opisy: object) -> tuple[Kolumna, ...]:
    if not isinstance(opisy, list) or not opisy:
        raise BladPamieci('kolumny: [{"nazwa": "Klient"}, {"nazwa": "Kwota", "typ": "kwota"}]')
    wynik = []
    for o in opisy:
        if isinstance(o, str):
            o = {"nazwa": o}
        if not isinstance(o, dict):
            raise BladPamieci("każda kolumna to nazwa albo obiekt {nazwa, typ, opcje}")
        nazwa = " ".join(str(o.get("nazwa") or "").split())
        if not KOLUMNA.match(nazwa):
            raise BladPamieci(
                f"„{nazwa}”: nazwa kolumny ma do 80 znaków, zaczyna się literą albo cyfrą, bez cudzysłowu"
            )
        opcje = tuple(dict.fromkeys(str(x).strip() for x in o.get("opcje") or [] if str(x).strip()))
        typ = str(o.get("typ") or ("wybor" if opcje else "tekst"))
        if typ not in TYPY:
            raise BladPamieci(f"kolumna „{nazwa}”: typ to jeden z: {', '.join(TYPY)}")
        if (typ == "wybor") != bool(opcje):
            raise BladPamieci(f"kolumna „{nazwa}”: opcje podaje się przy typie wybor, i tam są potrzebne")
        wynik.append(Kolumna(nazwa, typ, opcje))
    _sprawdz_kolumny(wynik)
    return tuple(wynik)


def _sprawdz_kolumny(ks: Iterable[Kolumna]) -> None:
    ks = list(ks)
    if len(ks) > MAX_KOLUMN:
        raise BladPamieci(f"lista ma najwyżej {MAX_KOLUMN} kolumn")
    if podwojne := [n for n, ile in Counter(seria.klucz(k.nazwa) for k in ks).items() if ile > 1]:
        raise BladPamieci(f"dwie kolumny nazywają się tak samo: {', '.join(podwojne)}")


def _kolumna(ks: Iterable[Kolumna], nazwa: object) -> Kolumna:
    ks = list(ks)
    for k in ks:
        if seria.klucz(k.nazwa) == seria.klucz(nazwa):
            return k
    raise BladPamieci(f"nie ma kolumny „{nazwa}”; są: {', '.join(k.nazwa for k in ks)}")


def _tozsamosc(dane: dict, klucz: Iterable[str]) -> tuple[str, ...]:
    return tuple(" ".join(("" if (v := dane.get(k)) is None else str(v)).casefold().split()) for k in klucz)


# --- kto widzi --------------------------------------------------------------------------------------------------------


def klucz_rozmowy(m: Miejsce) -> str:
    return f"{m.kanal}:{m.zespol}:{m.rozmowa}"


def _osoby(g: Gdzie) -> tuple[str, ...]:
    """Właściciel to ta sama osoba w aplikacji i w komunikatorach, więc jego listy są wszędzie te same."""
    from openkamil import pamiec_md

    moje = tuple(x.osoba for x in pamiec_md.wlasciciel())
    return moje if g.osoba in moje else (g.osoba,)


def _widoczne(g: Gdzie, miejsce: Miejsce | None):  # noqa: ANN202
    if g.zewnetrzna:
        return false()
    zespol = Lista.zakres == "zespol"
    if g.zespol is not None:
        zespol = zespol & Lista.klucz.in_([g.zespol, WSPOLNE])
    warunki = [zespol]
    if g.tylko_osoba():
        warunki.append((Lista.zakres == "osoba") & Lista.klucz.in_(_osoby(g)))
    if miejsce is not None:
        warunki.append((Lista.zakres == "rozmowa") & (Lista.klucz == klucz_rozmowy(miejsce)))
    return or_(*warunki)


def _widok(x: Lista, wierszy: int = 0) -> Widok:
    ks = tuple(Kolumna(k["nazwa"], k["typ"], tuple(k["opcje"])) for k in json.loads(x.kolumny))
    return Widok(x.id, x.zakres, x.klucz, x.nazwa, x.opis, ks, tuple(json.loads(x.klucz_wiersza)), x.zmieniono, wierszy)


def moje(g: Gdzie, miejsce: Miejsce | None = None, *, usuniete: bool = False) -> list[Widok]:
    """Listy widoczne w tym zleceniu, ostatnio używane pierwsze."""
    ile = select(func.count()).where(WierszListy.lista == Lista.id).correlate(Lista).scalar_subquery()
    q = select(Lista, ile).where(
        _widoczne(g, miejsce), Lista.usunieta.is_not(None) if usuniete else Lista.usunieta.is_(None)
    )
    with sesja() as s:
        return [_widok(x, n) for x, n in s.execute(q.order_by(Lista.zmieniono.desc(), Lista.id.desc()))]


# Zawsze to samo zdanie, także gdy osoba nie ma osobistych list: jak `pamiec.co_tu_widac`.
TU_WSPOLNE = (
    "Tu widać tylko listy wspólne, bo tę rozmowę czytają też inni. Osobiste czyta się w rozmowie prywatnej: gdy "
    "zlecenie może ich dotyczyć, zaproponuj ją"
)


def _co_tu_widac(g: Gdzie) -> str:
    return "" if g.zewnetrzna or g.tylko_osoba() else TU_WSPOLNE


def spis(g: Gdzie, miejsce: Miejsce | None = None) -> str:
    listy, uwaga = moje(g, miejsce), _co_tu_widac(g)
    brak = "Nie widać tu żadnej listy" if uwaga else "Nie ma jeszcze żadnej listy"
    t = "\n".join(f"- {x.naglowek()}" for x in listy) or f"{brak}. Nową zakłada lista_zaloz."
    return f"{t}\n{uwaga}." if uwaga else t


def do_kontekstu(g: Gdzie, miejsce: Miejsce | None = None) -> str | None:
    """Jedna linia do <kamil_kontekst>: jakie listy już są. Bez niej model założyłby drugą taką samą."""
    if g.zewnetrzna:
        return None
    try:
        listy = moje(g, miejsce)
    except DBAPIError:
        log.warning("listy niedostępne (brak migracji?)")
        return None
    if not listy:
        return None
    czesci: list[str] = []
    for x in listy[:W_KONTEKSCIE]:
        ks = [k.nazwa for k in x.kolumny]
        c = f"„{x.nazwa}” ({ile_wierszy(x.wierszy)}; {', '.join(ks[:8])}{', …' if len(ks) > 8 else ''})"
        if czesci and sum(map(len, czesci)) + len(c) > ZNAKOW_KONTEKSTU:
            break
        czesci.append(c)
    t = f"listy, które prowadzisz na stałe (lista_czytaj, lista_zapisz): {'; '.join(czesci)}"
    if len(czesci) < len(listy):
        t += f"; i {len(listy) - len(czesci)} innych, spis: lista_czytaj bez nazwy"
    return t


def znajdz(g: Gdzie, miejsce: Miejsce | None, nazwa: str, *, usuniete: bool = False) -> Widok:
    listy = moje(g, miejsce, usuniete=usuniete)
    szukana = seria.klucz(nazwa)
    pasuje = [x for x in listy if seria.klucz(x.nazwa) == szukana]
    if not pasuje:
        uwaga = _co_tu_widac(g)
        t = f"{'nie widać tu' if uwaga else 'nie ma'} listy „{nazwa}”. Są: "
        t += ", ".join(f"„{x.nazwa}”" for x in listy) or "żadne"
        t += ". Lista założona w zamkniętej rozmowie jest tylko w niej"
        if uwaga:
            t += f". {uwaga}"
        raise BladPamieci(t)
    return min(pasuje, key=lambda x: ("osoba", "rozmowa", "zespol").index(x.zakres))  # najbliższa osobie


# --- zapis ------------------------------------------------------------------------------------------------------------


@dataclass
class Zapis:
    """Jedna zmiana listy: blokuje ją do końca transakcji i zbiera stan sprzed zmiany."""

    s: Session
    lista: Lista
    widok: Widok
    autor: str | None
    wiersze: dict[int, WierszListy]
    przed: dict[int, dict | None] = field(default_factory=dict)
    stan: dict = field(default_factory=dict)
    nazwy: dict[str, str] = field(default_factory=dict)  # zmienione nazwy kolumn: dawna → nowa

    def dane(self, nr: int) -> dict:
        return json.loads(self.wiersze[nr].dane)

    def _zapamietaj(self, nr: int) -> None:
        if nr not in self.przed:
            w = self.wiersze.get(nr)
            self.przed[nr] = (
                None if w is None else {"dane": w.dane, "autor": w.autor, "dodano": _utc(w.dodano).isoformat()}
            )

    def zmien(self, nr: int, dane: dict) -> None:
        self._zapamietaj(nr)
        self.wiersze[nr].dane, self.wiersze[nr].zmieniono = _json(dane), _teraz()

    def usun(self, nr: int) -> None:
        self._zapamietaj(nr)
        self.s.delete(self.wiersze.pop(nr))

    def dodaj(self, nowe: list[dict]) -> list[int]:
        if len(self.wiersze) + len(nowe) > MAX_WIERSZY:
            raise BladPamieci(f"lista mieści {MAX_WIERSZY} wierszy; starsze przenieś na osobną listę, np. na ten rok")
        t, od = _teraz(), self.lista.nastepny
        numery = list(range(od, od + len(nowe)))
        if nowe:
            self.s.execute(
                insert(WierszListy),
                [
                    {
                        "lista": self.lista.id,
                        "nr": nr,
                        "dane": _json(d),
                        "autor": self.autor,
                        "dodano": t,
                        "zmieniono": t,
                    }
                    for nr, d in zip(numery, nowe, strict=True)
                ],
            )
        self.lista.nastepny = od + len(nowe)
        self.przed |= dict.fromkeys(numery)
        return numery

    def zamknij(self, opis: str, razem: dict | None = None) -> int:
        """Numer tej zmiany: „Cofnij” z okna cofa tylko ją, nigdy późniejszą. `razem`: znak zmiany kilku list naraz
        (dane.py) i numery tych list, żeby cofnąć je razem."""
        from openkamil.odswiezanie_stan import slad  # rutyny korzystają z list, więc nie na górze pliku

        przed = {"lista": self.stan, "wiersze": self.przed} | ({"nazwy": self.nazwy} if self.nazwy else {})
        if razem:
            przed["razem"] = razem
        przed |= slad()
        zmiana = ZmianaListy(lista=self.lista.id, autor=self.autor, opis=opis[:300], przed=_json(przed))
        self.s.add(zmiana)
        self.s.flush()
        stare = (
            select(ZmianaListy.id).where(ZmianaListy.lista == self.lista.id).order_by(ZmianaListy.id.desc())
        ).offset(MAX_ZMIAN)
        if ids := self.s.scalars(stare).all():
            self.s.execute(delete(ZmianaListy).where(ZmianaListy.id.in_(ids)))
        return zmiana.id


POLA_STANU = ("zakres", "klucz", "nazwa", "opis", "kolumny", "klucz_wiersza")


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _otworz(s: Session, id_: int, autor: str | None) -> Zapis:
    # Najpierw zapis: bierze blokadę, więc dwa zlecenia naraz nie dadzą dwóm wierszom tego samego numeru.
    s.execute(update(Lista).where(Lista.id == id_).values(zmieniono=_teraz()))
    x = s.get(Lista, id_)
    if x is None:
        raise BladPamieci("tej listy już nie ma")
    wiersze = {w.nr: w for w in s.scalars(select(WierszListy).where(WierszListy.lista == id_).order_by(WierszListy.nr))}
    stan = {p: getattr(x, p) for p in POLA_STANU}
    return Zapis(s, x, _widok(x, len(wiersze)), autor, wiersze, stan=stan)


@dataclass
class Podane:
    """Wiersze od modelu albo z pliku po sprawdzeniu typów."""

    wiersze: list[tuple[str, int | None, dict]] = field(default_factory=list)  # opis miejsca, numer, wartości
    bledy: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)

    def sprawdz(self) -> None:
        if self.bledy:
            wiecej = f" i {len(self.bledy) - 12} innych" if len(self.bledy) > 12 else ""
            raise BladPamieci(f"nic nie zapisałem, popraw i wyślij całość: {'; '.join(self.bledy[:12])}{wiecej}")


def z_obiektow(ks: tuple[Kolumna, ...], wiersze: object) -> Podane:
    if not isinstance(wiersze, list) or not all(isinstance(w, dict) for w in wiersze):
        raise BladPamieci('wiersze: lista obiektów {kolumna: wartość}, np. [{"Klient": "Nowak", "Kwota": 230}]')
    p = Podane()
    for i, w in enumerate(wiersze, 1):
        nr, dane = None, {}
        for nazwa, v in w.items():
            if nazwa == NR:
                if not str(v).strip().isdigit():
                    p.bledy.append(f"wiersz {i}: {NR} to numer z lista_czytaj")
                else:
                    nr = int(v)
                continue
            try:
                k = _kolumna(ks, nazwa)
                dane[k.nazwa] = wartosc(k, v)
            except BladPamieci as e:
                p.bledy.append(f"wiersz {i}: {e} (nową dodaje lista_zmien)")
            except ValueError as e:
                p.bledy.append(f"wiersz {i}, „{nazwa}”: „{str(v)[:60]}” {e}")
        if nr is None and not any(v is not None for v in dane.values()):
            p.bledy.append(f"wiersz {i} jest pusty")
        p.wiersze.append((f"wiersz {i}", nr, dane))
    return p


def z_pliku(ks: tuple[Kolumna, ...], z: seria.Lista) -> Podane:
    p = Podane(uwagi=list(z.uwagi))
    pary = {seria.klucz(k.nazwa): k for k in ks}
    wspolne = [pary[seria.klucz(n)] for n in z.kolumny if seria.klucz(n) in z.miejsca and seria.klucz(n) in pary]
    if not wspolne:
        raise BladPamieci(
            f"{z.skad}: żadna kolumna nie pasuje do listy. W pliku: {', '.join(z.kolumny)}. Na liście: "
            f"{', '.join(k.nazwa for k in ks)}"
        )
    if obce := [n for n in z.kolumny if seria.klucz(n) not in pary]:
        p.uwagi.append(f"Kolumn z pliku, których lista nie ma, nie wczytałem: {', '.join(obce)}.")
    for w in z.wiersze:
        dane = {}
        for k in wspolne:
            kl = seria.klucz(k.nazwa)
            v = w.teksty.get(kl) if k.typ in ("tekst", "wybor") else w.surowe.get(kl)
            try:
                if (x := wartosc(k, v)) is not None:  # pusta komórka nie kasuje tego, co już jest na liście
                    dane[k.nazwa] = x
            except ValueError as e:
                p.bledy.append(f"wiersz {w.nr} pliku, „{k.nazwa}”: „{w.teksty.get(kl, '')[:60]}” {e}")
        if dane:
            p.wiersze.append((f"wiersz {w.nr} pliku", None, dane))
    return p


def kolumny_z_pliku(z: seria.Lista) -> tuple[tuple[Kolumna, ...], list[str]]:
    """Kolumny z arkusza razem z typami poznanymi po wartościach. Numery (NIP, konto, 00123) zostają tekstem."""
    wynik, uwagi = [], []
    for nazwa in z.kolumny:
        kl = seria.klucz(nazwa)
        if kl not in z.miejsca:
            continue
        pary = [(w.surowe.get(kl), w.teksty.get(kl, "")) for w in z.wiersze if w.teksty.get(kl)]
        czysta = " ".join(nazwa.replace('"', "").split()).lstrip("_ ")[:80]
        wynik.append({"nazwa": czysta, "typ": _typ(pary, nazwa)})
        if wynik[-1]["typ"] in ("liczba", "kwota") and (m := next((_WALUTA.search(t) for _, t in pary), None)):
            uwagi.append(f"„{nazwa}”: w pliku kwoty są w {m.group()}, a na liście zostają same liczby.")
    if not wynik:
        raise BladPamieci(f"{z.skad}: nie widzę wiersza z nazwami kolumn")
    return kolumny(wynik), uwagi


def _typ(pary: list[tuple[Any, str]], nazwa: str = "") -> str:
    if not pary or _NUMER.search(nazwa):
        return "tekst"

    def wszystkie(f: Callable[[object], object]) -> bool:
        try:
            for v, _ in pary:
                f(v)
        except (ValueError, ArithmeticError):
            return False
        return True

    if all(isinstance(v, bool) or t.casefold() in ("tak", "nie") for v, t in pary):
        return "tak_nie"
    if wszystkie(_na_date):
        return "data"
    if any(re.match(r"^(?:0\d|\+\d[\d\s]{9})", t) or re.fullmatch(r"\d{9,}", t) for _, t in pary) or not wszystkie(
        _na_liczbe
    ):
        return "tekst"
    return "kwota" if any(re.search(r"zł|PLN", t) for _, t in pary) else "liczba"


def _numery(n: list[int]) -> str:
    if len(n) > 2 and n[-1] - n[0] == len(n) - 1:
        return f"{n[0]}–{n[-1]}"
    return seria._numery(n)


def _pokaz(v: object) -> str:
    if v is None:
        return "puste"
    return ("tak" if v else "nie") if isinstance(v, bool) else str(v)[:80]


def _zapisz_wiersze(z: Zapis, podane: Podane) -> str:
    """Dopisuje nowe i zmienia istniejące (po numerze albo po kolumnach rozpoznających). Zwraca opis zmian."""
    klucz = z.widok.klucz_wiersza
    znane = {_tozsamosc(z.dane(nr), klucz): nr for nr in z.wiersze} if klucz else {}
    tresci = {w.dane: nr for nr, w in z.wiersze.items()}
    nowe: list[dict] = []
    nowe_klucze: dict[tuple, int] = {}
    zmiany: list[str] = []
    zmienione: set[int] = set()
    bez_zmian = 0
    powtorzone: list[int] = []
    puste = {k.nazwa: None for k in z.widok.kolumny}
    for miejsce, nr, dane in podane.wiersze:
        if nr is None and klucz:
            t = _tozsamosc(dane, klucz)
            if not all(t):
                podane.bledy.append(f"{miejsce}: puste „{', '.join(klucz)}”, a po tym poznaję wiersz")
                continue
            if t in nowe_klucze:  # to samo dwa razy w jednym zapisie: późniejsze uzupełnia wcześniejsze
                nowe[nowe_klucze[t]] |= dane
                continue
            nr = znane.get(t)
            if nr is None:
                nowe_klucze[t] = len(nowe)
            else:  # „a/1” trafia w „A/1” i nie zmienia jego pisowni
                dane = {k: v for k, v in dane.items() if k not in klucz}
        if nr is None:
            nowe.append(puste | dane)
            if (taki := tresci.get(_json(nowe[-1]))) is not None:
                powtorzone.append(taki)
            continue
        if nr not in z.wiersze:
            podane.bledy.append(f"{miejsce}: na liście nie ma wiersza {nr}")
            continue
        stare = z.dane(nr)
        inne = {k: v for k, v in dane.items() if stare.get(k) != v}
        if not inne:
            bez_zmian += 1
            continue
        if klucz and (t := _tozsamosc(stare | inne, klucz)) != (dawna := _tozsamosc(stare, klucz)):
            if not all(t):
                podane.bledy.append(f"{miejsce}: „{', '.join(klucz)}” nie może być puste, bo po tym poznaję wiersz")
                continue
            if t in znane or t in nowe_klucze:
                podane.bledy.append(
                    f"{miejsce}: taki „{', '.join(klucz)}” ma już {f'wiersz {znane[t]}' if t in znane else 'nowy wiersz'}"
                )
                continue
            del znane[dawna]
            znane[t] = nr
        z.zmien(nr, puste | stare | inne)
        zmienione.add(nr)
        zmiany.append(f"{nr} ({', '.join(f'{k}: {_pokaz(stare.get(k))} → {_pokaz(v)}' for k, v in inne.items())})")
    podane.sprawdz()
    numery = z.dodaj(nowe)
    czesci = []
    if numery:
        czesci.append(f"dopisane: {ile_wierszy(len(numery))} (nr {_numery(numery)})")
    if zmiany:
        wiecej = f" i {len(zmiany) - 10} innych" if len(zmiany) > 10 else ""
        czesci.append(f"zmienione: {len(zmienione)}, nr {'; '.join(zmiany[:10])}{wiecej}")
    if bez_zmian:
        czesci.append(f"bez zmian, bo już tak było: {bez_zmian}")
    if powtorzone:
        podane.uwagi.append(
            f"Taki sam wiersz był już wcześniej (nr {_numery(powtorzone)}): sprawdź, czy to nie to samo zgłoszenie."
        )
    return "; ".join(czesci) or "bez zmian"


def zaloz(
    g: Gdzie,
    miejsce: Miejsce | None,
    nazwa: str,
    ks: tuple[Kolumna, ...],
    *,
    zakres: str,
    opis: str = "",
    klucz: Iterable[str] = (),
    podane: Podane | None = None,
) -> tuple[Widok, str]:
    nazwa = " ".join((nazwa or "").split())
    if not NAZWA.match(nazwa):
        raise BladPamieci("nazwa listy: 2–80 znaków, zaczyna się literą albo cyfrą, bez cudzysłowu (np. „Reklamacje”)")
    if zakres == "rozmowa":
        if miejsce is None:
            raise BladPamieci("lista z zamkniętej rozmowy powstaje tylko w tej rozmowie")
        gdzie = klucz_rozmowy(miejsce)
    else:
        gdzie = g.klucz(zakres)
    kl = [_kolumna(ks, k).nazwa for k in klucz]
    obecne = moje(g, miejsce)
    if len(obecne) >= MAX_LIST:
        raise BladPamieci(f"jest już {MAX_LIST} list; usuń nieużywane (lista_zmien)")
    if any(seria.klucz(x.nazwa) == seria.klucz(nazwa) and x.zakres == zakres for x in obecne):
        raise BladPamieci(f"lista „{nazwa}” już jest. Dopisz do niej przez lista_zapisz albo nazwij nową inaczej")
    with sesja() as s:
        x = Lista(
            zakres=zakres,
            klucz=gdzie,
            nazwa=nazwa,
            opis=" ".join((opis or "").split())[:500],
            kolumny=_json([k.slownik() for k in ks]),
            klucz_wiersza=_json(kl),
            nastepny=1,
            autor=g.osoba,
        )
        s.add(x)
        s.flush()
        z = Zapis(s, x, _widok(x), g.osoba, {})
        wynik = _zapisz_wiersze(z, podane) if podane is not None and podane.wiersze else ""
        if podane is not None:
            podane.sprawdz()
        return _widok(x, x.nastepny - 1), wynik


class Zapisane(NamedTuple):
    opis: str
    ile: int  # wierszy ma teraz lista
    zmiana: int | None  # None: nic się nie zmieniło
    nowe: list[int]  # numery dopisanych wierszy


def zapisz(
    g: Gdzie, widok: Widok, podane: Podane | None, usun: Iterable[int] = (), *, slowa: Iterable[str]
) -> tuple[str, int]:
    """(co się zmieniło, ile wierszy ma teraz lista). `slowa`: wiadomości osoby od najnowszej (listy_slowa.slowa)."""
    return zapisz_z_numerem(g, widok, podane, usun, slowa=slowa)[:2]


def zapisz_z_numerem(
    g: Gdzie, widok: Widok, podane: Podane | None, usun: Iterable[int] = (), *, slowa: Iterable[str]
) -> Zapisane:
    from openkamil import listy_slowa

    if podane is not None and podane.wiersze:
        listy_slowa.sprawdz(g, widok, slowa)
    with sesja() as s:
        z = _otworz(s, widok.id, g.osoba)
        usun = list(dict.fromkeys(usun))
        if brak := [n for n in usun if n not in z.wiersze]:
            raise BladPamieci(f"nic nie zapisałem: na liście nie ma wierszy {_numery(brak)}")
        for nr in usun:
            z.usun(nr)
        s.flush()
        opis = _zapisz_wiersze(z, podane) if podane is not None else ""
        if usun:
            opis = "; ".join(x for x in (f"usunięte: {ile_wierszy(len(usun))} (nr {_numery(usun)})", opis) if x)
        zmiana = z.zamknij(opis) if z.przed else None
        ile = s.scalar(select(func.count()).where(WierszListy.lista == widok.id)) or 0
        return Zapisane(opis, ile, zmiana, [nr for nr, stare in z.przed.items() if stare is None])


def zmien(
    g: Gdzie,
    widok: Widok,
    *,
    nazwa: str | None = None,
    opis: str | None = None,
    klucz: list | None = None,
    dodaj: list | None = None,
    zmiany: list | None = None,
    usun: list | None = None,
    dla_zespolu: bool = False,
    zajete: Iterable[str] = (),
    slowa: Iterable[str],
) -> str:
    """Zmiany samej listy: nazwa, opis, kolumny, po czym poznać wiersz, udostępnienie zespołowi."""
    from openkamil import listy_slowa, tablica

    if nazwa or opis or dodaj or zmiany:  # nazwa kolumny albo opcja też mówi, o co chodzi
        listy_slowa.sprawdz(g, widok, slowa)
    with sesja() as s:
        z = _otworz(s, widok.id, g.osoba)
        x, ks, kl = z.lista, list(z.widok.kolumny), list(z.widok.klucz_wiersza)
        wiersze = {nr: z.dane(nr) for nr in z.wiersze}
        co: list[str] = []
        for n in usun or []:
            k = _kolumna(ks, n)
            if k.nazwa in kl and klucz is None:
                raise BladPamieci(f"po „{k.nazwa}” lista poznaje ten sam wiersz; podaj też nowy klucz")
            ks.remove(k)
            for d in wiersze.values():
                d.pop(k.nazwa, None)
            co.append(f"bez kolumny „{k.nazwa}”")
        for o in zmiany or []:
            if not isinstance(o, dict) or not o.get("kolumna"):
                raise BladPamieci(
                    'zmien_kolumny: [{"kolumna": "Status", "nazwa": "Stan", "opcje": ["nowe", "zamknięte"]}]'
                )
            stara = _kolumna(ks, o["kolumna"])
            opcje = o.get("opcje") if o.get("opcje") is not None else list(stara.opcje)
            typ = o.get("typ") or ("wybor" if o.get("opcje") else stara.typ)
            (nowa,) = kolumny(
                [{"nazwa": o.get("nazwa") or stara.nazwa, "typ": typ, "opcje": opcje if typ == "wybor" else []}]
            )
            ks[ks.index(stara)] = nowa
            if nowa.nazwa != stara.nazwa:
                z.nazwy[stara.nazwa] = nowa.nazwa
            zle = []
            for nr, d in wiersze.items():
                v = d.pop(stara.nazwa, None)
                try:
                    d[nowa.nazwa] = wartosc(nowa, _pokaz(v) if isinstance(v, bool) else v)
                except ValueError as e:
                    zle.append(f"wiersz {nr}: „{_pokaz(v)}” {e}")
            if zle:
                wiecej = f" i {len(zle) - 8} innych" if len(zle) > 8 else ""
                raise BladPamieci(f"kolumny „{stara.nazwa}” nie zmieniam: {'; '.join(zle[:8])}{wiecej}")
            kl = [nowa.nazwa if k == stara.nazwa else k for k in kl]
            co.append(f"kolumna „{stara.nazwa}”: teraz {nowa.opis()}")
        if dodaj:
            nowe = kolumny(dodaj)
            ks += nowe
            for d in wiersze.values():
                d |= {k.nazwa: None for k in nowe}
            co.append(f"nowe kolumny: {', '.join(k.opis() for k in nowe)}")
        if not ks:
            raise BladPamieci("lista musi mieć choć jedną kolumnę")
        _sprawdz_kolumny(ks)
        if klucz is not None:
            kl = [_kolumna(ks, k).nazwa for k in klucz]
            co.append(f"ten sam wiersz po: {', '.join(kl)}" if kl else "każdy zapis to nowy wiersz")
        if kl:
            ile = Counter(_tozsamosc(d, kl) for d in wiersze.values())
            if zle := [nr for nr, d in wiersze.items() if ile[_tozsamosc(d, kl)] > 1 or not all(_tozsamosc(d, kl))]:
                raise BladPamieci(f"„{', '.join(kl)}” powtarza się albo jest puste w wierszach {_numery(zle)}")
        if nazwa:
            nazwa = " ".join(nazwa.split())
            if not NAZWA.match(nazwa):
                raise BladPamieci("nazwa listy: 2–80 znaków, zaczyna się literą albo cyfrą, bez cudzysłowu")
            if seria.klucz(nazwa) != seria.klucz(x.nazwa) and seria.klucz(nazwa) in {seria.klucz(n) for n in zajete}:
                raise BladPamieci(f"lista „{nazwa}” już jest")
            co.append(f"nazwa „{nazwa}”")
            x.nazwa = nazwa
        if opis is not None:
            x.opis = " ".join(opis.split())[:500]
            co.append("nowy opis")
        if dla_zespolu and x.zakres != "zespol":
            x.zakres, x.klucz = "zespol", g.klucz("zespol")
            co.append("widzi ją cały zespół")
        if not co:
            raise BladPamieci("podaj, co zmienić")
        x.kolumny, x.klucz_wiersza = _json([k.slownik() for k in ks]), _json(kl)
        for nr, d in wiersze.items():
            if d != z.dane(nr):
                z.zmien(nr, {k.nazwa: d.get(k.nazwa) for k in ks})
        tablica.nazwy_kolumn(s, widok.id, z.nazwy)
        z.zamknij("; ".join(co))
        return "; ".join(co)


ODHACZANIE = timedelta(minutes=10)  # tyle trwa jedna seria kliknięć tej samej osoby: cofa się ją razem
_ODHACZONE = "odhaczone na tablicy: nr "


def _sprzed_zrobienia(s: Session, lista: int, k: Kolumna, nr: int, gotowe: str) -> str | None:
    """Status, który zadanie miało przed „zrobione”; bez historii pierwszy inny do wyboru."""
    q = select(ZmianaListy.przed).where(ZmianaListy.lista == lista).order_by(ZmianaListy.id.desc())
    for przed in s.scalars(q):
        w = json.loads(przed)["wiersze"].get(str(nr))
        v = json.loads(w["dane"]).get(k.nazwa) if w else gotowe
        if v != gotowe and (v is None or v in k.opcje):
            return v
    return next((o for o in k.opcje if o != gotowe), None)


def odhacz(
    lista: int, autor: str, kolumna: str, gotowe: str | bool, ustaw: dict[int, bool]
) -> tuple[list[int], list[int]]:
    """(zmienione wiersze, wiersze, których już nie ma). Rusza tylko podane numery, każdy na podanej liście jest pod
    blokadą, więc dwie osoby klikające naraz nie kasują sobie zmian."""
    with sesja() as s:
        z = _otworz(s, lista, autor)
        k = next((x for x in z.widok.kolumny if x.nazwa == kolumna), None)
        if z.lista.usunieta is not None or k is None:
            s.rollback()
            raise BladPamieci("tej listy albo kolumny już nie ma")
        for nr in ustaw.keys() & z.wiersze.keys():
            dane = z.dane(nr)
            if (dane.get(kolumna) == gotowe) == ustaw[nr]:
                continue
            inaczej = False if k.typ == "tak_nie" else _sprzed_zrobienia(s, lista, k, nr, str(gotowe))
            z.zmien(nr, dane | {kolumna: gotowe if ustaw[nr] else inaczej})
        brak = sorted(ustaw.keys() - z.wiersze.keys())
        if not z.przed:
            s.rollback()  # nic się nie zmieniło, więc lista nie jest „zmieniona przed chwilą”
            return [], brak
        zmienione = sorted(z.przed)
        ostatnia = s.scalars(
            select(ZmianaListy).where(ZmianaListy.lista == lista).order_by(ZmianaListy.id.desc()).limit(1)
        ).first()
        if (
            ostatnia is not None
            and ostatnia.autor == autor
            and ostatnia.opis.startswith(_ODHACZONE)
            and _teraz() - _utc(ostatnia.kiedy) < ODHACZANIE
        ):
            przed = json.loads(ostatnia.przed)
            przed["wiersze"] = {str(nr): w for nr, w in z.przed.items()} | przed["wiersze"]
            ostatnia.przed = _json(przed)
            ostatnia.opis = f"{_ODHACZONE}{', '.join(sorted(przed['wiersze'], key=int))}"[:300]
        else:
            z.zamknij(f"{_ODHACZONE}{', '.join(map(str, zmienione))}")
        return zmienione, brak


def usun(g: Gdzie, widok: Widok) -> int:
    with sesja() as s:
        z = _otworz(s, widok.id, g.osoba)
        z.lista.usunieta = _teraz()
        return z.zamknij("usunięcie listy")


def _ostatnia(s: Session, lista: int) -> ZmianaListy | None:
    q = select(ZmianaListy).where(ZmianaListy.lista == lista).order_by(ZmianaListy.id.desc()).limit(1)
    return s.scalars(q).first()


def razem_z(widok: Widok) -> list[Widok]:
    """Listy, które wrócą razem z tą przy cofnięciu jej ostatniej zmiany (`cofnij_razem`), z nią na początku."""
    with sesja() as s:
        zm = _ostatnia(s, widok.id)
        grupa = json.loads(zm.przed).get("razem") if zm is not None else None
        numery = [x for x in (grupa["listy"] if grupa else ()) if x != widok.id]
        return [widok, *(_widok(x) for x in s.scalars(select(Lista).where(Lista.id.in_(numery))))]


def _cofnij_zmiane(z: Zapis, zm: ZmianaListy) -> None:
    from openkamil import tablica

    s, id_ = z.s, z.lista.id
    przed = json.loads(zm.przed)
    if przed["lista"]["zakres"] != z.lista.zakres:
        log.info("lista %s wraca do zakresu %s", id_, przed["lista"]["zakres"])
    tablica.nazwy_kolumn(s, id_, {nowa: stara for stara, nowa in przed.get("nazwy", {}).items()})
    for pole, v in przed["lista"].items():
        setattr(z.lista, pole, v)
    z.lista.usunieta = None
    for klucz, stare in przed["wiersze"].items():
        nr = int(klucz)
        if stare is None:
            if (w := z.wiersze.pop(nr, None)) is not None:
                s.delete(w)
            continue
        w = z.wiersze.get(nr)
        if w is None:
            w = WierszListy(lista=id_, nr=nr)
            s.add(w)
        w.dane, w.autor, w.zmieniono = stare["dane"], stare["autor"], _teraz()
        w.dodano = datetime.fromisoformat(stare["dodano"])
    s.delete(zm)


class Cofniete(NamedTuple):
    opis: str
    listy: list[int]  # numery list, które wróciły do stanu sprzed zmiany


def cofnij_razem(g: Gdzie, widok: Widok, miejsce: Miejsce | None = None, *, tylko_ta: bool = False) -> Cofniete:
    """Przywraca stan sprzed ostatniej zmiany. Kolejne wywołanie cofa wcześniejszą. Zmiana kilku list naraz (dane.py)
    wraca w całości albo wcale; `tylko_ta` cofa jedną z nich."""

    def razem(zm: ZmianaListy | None) -> dict | None:
        return json.loads(zm.przed).get("razem") if zm is not None else None

    with sesja() as s:
        grupa = None if tylko_ta else razem(_ostatnia(s, widok.id))
        numery = {widok.id, *(grupa["listy"] if grupa else ())}
        widac = set(s.scalars(select(Lista.id).where(Lista.id.in_(numery), _widoczne(g, miejsce)))) | {widok.id}
        if numery - widac:
            raise BladPamieci(
                f"nic nie cofnąłem: ostatnia zmiana listy „{widok.nazwa}” objęła też listę, której w tej rozmowie nie "
                "widać. Całość cofa osoba, która to zrobiła, w rozmowie, w której o to prosiła. Samą tę listę cofa "
                "lista_cofnij z tylko_ta: true"
            )
        zapisy = {id_: _otworz(s, id_, g.osoba) for id_ in sorted(numery)}
        zmiany = {id_: _ostatnia(s, id_) for id_ in zapisy}
        zm = zmiany[widok.id]
        if zm is None:
            raise BladPamieci(
                f"na liście „{widok.nazwa}” nie ma już zmian do cofnięcia (zostają {DNI_COFANIA} dni). Całą listę usuwa "
                "lista_zmien"
            )
        if grupa and (inne := [id_ for id_, x in zmiany.items() if (razem(x) or {}).get("znak") != grupa["znak"]]):
            nazwy = ", ".join(f"„{zapisy[id_].lista.nazwa}”" for id_ in inne)
            raise BladPamieci(
                f"nic nie cofnąłem: ta zmiana objęła kilka list naraz, a potem zmieniło się jeszcze: {nazwy}. Powiedz o "
                "tym osobie. Najpierw cofnij tamtą późniejszą zmianę (lista_cofnij) albo cofnij samą tę listę "
                "(tylko_ta: true)"
            )
        opisy = []
        for id_ in [widok.id, *(x for x in zapisy if x != widok.id)]:
            opisy.append(f"„{zapisy[id_].lista.nazwa}”: {zmiany[id_].opis}" if len(zapisy) > 1 else zmiany[id_].opis)
            _cofnij_zmiane(zapisy[id_], zmiany[id_])
        return Cofniete("; ".join(opisy), list(zapisy))


def cofnij(g: Gdzie, widok: Widok) -> str:
    return cofnij_razem(g, widok).opis


def ostatnie_zmiany(widok: Widok, ile: int = 3) -> str:
    """Co, kiedy i kto zmienił, od najnowszej: bez tego „cofnij to” z następnej wiadomości nie ma się do czego odnieść."""
    with sesja() as s:
        q = select(ZmianaListy).where(ZmianaListy.lista == widok.id).order_by(ZmianaListy.id.desc()).limit(ile)
        return "\n".join(f"- {_czas(z.kiedy)}, {_kto(z.autor) or 'ktoś'}: {z.opis}" for z in s.scalars(q))


# --- odczyt -----------------------------------------------------------------------------------------------------------


def _porzadek(a: str, b: str) -> int:
    x, y = (pamiec_tekst.bez_ogonkow(a), a.casefold()), (pamiec_tekst.bez_ogonkow(b), b.casefold())
    return (x > y) - (x < y)


@lru_cache(maxsize=64)
def _wzor(wzor: str, znak: str) -> re.Pattern:
    """Każdy kawałek między % bierze pierwsze trafienie i już się nie cofa, więc długi tekst nie zawiesi zapytania."""
    czesci, i = [""], 0
    while i < len(wzor):
        z = wzor[i]
        if znak and z == znak and i + 1 < len(wzor):
            i += 1
            czesci[-1] += re.escape(wzor[i])
        elif z == "%":
            czesci.append("")
        else:
            czesci[-1] += "." if z == "_" else re.escape(z)
        i += 1
    if len(czesci) == 1:
        return re.compile(czesci[0], re.S)
    srodek = "".join(f"(?>.*?{c})" for c in czesci[1:-1] if c)
    return re.compile(f"{czesci[0]}{srodek}.*{czesci[-1]}", re.S)


def _like(wzor: object, tekst: object, znak: str = "") -> bool | None:
    """LIKE bez patrzenia na wielkość liter i ogonki (wbudowany zna tylko angielskie litery)."""
    if wzor is None or tekst is None:
        return None
    return _wzor(pamiec_tekst.bez_ogonkow(str(wzor)), znak).fullmatch(pamiec_tekst.bez_ogonkow(str(tekst))) is not None


def _do_sql(k: Kolumna, v: str | bool | None) -> object:
    if v is None:
        return None
    if k.typ == "tak_nie":
        return "tak" if v else "nie"
    if k.typ in ("liczba", "kwota"):
        x = Decimal(str(v))
        return int(x) if x == x.to_integral_value() else float(x)
    return v


def _czas(t: datetime) -> str:
    return f"{_utc(t).astimezone():%Y-%m-%d %H:%M}"


def _kto(osoba: str | None) -> str | None:
    """Imię zamiast identyfikatora, gdy Kamil je zna."""
    if osoba is None:
        return None
    if osoba == pamiec.WLASCICIEL:
        return "właściciel"
    from openkamil.zespol import zespol

    czesci = osoba.split(":", 2)
    return (zespol().nazwa(*czesci) if len(czesci) == 3 else None) or czesci[-1]


def _q(nazwa: str) -> str:
    return '"' + nazwa.replace('"', '""') + '"'


def _tabela(c: sqlite3.Connection, w: Widok, nazwa: str = "", nr: str = "") -> dict[int, str]:
    """Kopia listy jako tabela. Zwraca wiersze tak, jak stoją w bazie: po nich widać, czy ktoś zmienił listę w trakcie."""
    nazwa = nazwa or w.nazwa
    pola = [f"{_q(NR)} {nr}"]
    for k in w.kolumny:
        pola.append(_q(k.nazwa) if k.typ in ("liczba", "kwota") else f"{_q(k.nazwa)} COLLATE pl")
    pola += [_q("_dodano"), _q("_zmieniono"), _q("_kto")]
    c.execute(f"CREATE TABLE {_q(nazwa)} ({', '.join(pola)})")
    with sesja() as s:
        q = select(WierszListy).where(WierszListy.lista == w.id).order_by(WierszListy.nr)
        wiersze, imiona, surowe = [], {}, {}
        for x in s.scalars(q):
            if x.autor not in imiona:
                imiona[x.autor] = _kto(x.autor)
            d, surowe[x.nr] = json.loads(x.dane), x.dane
            wiersze.append(
                [
                    x.nr,
                    *(_do_sql(k, d.get(k.nazwa)) for k in w.kolumny),
                    _czas(x.dodano),
                    _czas(x.zmieniono),
                    imiona[x.autor],
                ]
            )
    c.executemany(f"INSERT INTO {_q(nazwa)} VALUES ({', '.join('?' * len(pola))})", wiersze)  # noqa: S608
    return surowe


_WOLNO = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def _pozwol(co: int, a: str | None, b: str | None, *_: object) -> int:
    if co not in _WOLNO or (co == sqlite3.SQLITE_FUNCTION and b == "load_extension"):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


@dataclass(frozen=True)
class Wynik:
    kolumny: list[str]
    wiersze: list[tuple]
    wiecej: bool


def _polacz() -> sqlite3.Connection:
    """Pusta baza w pamięci, która porównuje i sortuje teksty po polsku."""
    c = sqlite3.connect(":memory:", isolation_level=None)
    # Literówka w nazwie kolumny ma być błędem, a nie po cichu tekstem.
    c.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)  # noqa: FBT003
    c.create_collation("pl", _porzadek)
    for arg in (2, 3):
        c.create_function("like", arg, _like, deterministic=True)
    c.create_function("lower", 1, lambda t: t.lower() if isinstance(t, str) else t, deterministic=True)
    c.create_function("upper", 1, lambda t: t.upper() if isinstance(t, str) else t, deterministic=True)
    return c


def _ogranicz(c: sqlite3.Connection, pozwol: Callable[..., int]) -> None:
    """Od tej chwili działa tylko to, na co pozwala `pozwol`, i najwyżej przez `LIMIT_ZAPYTANIA_S`."""
    c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 5_000_000)
    c.set_authorizer(pozwol)
    koniec = time.monotonic() + LIMIT_ZAPYTANIA_S
    c.set_progress_handler(lambda: time.monotonic() > koniec, 10_000)


def _wynik(k: sqlite3.Cursor, ile: int) -> Wynik:
    wiersze = k.fetchmany(ile + 1)
    if k.description is None:
        raise BladPamieci("zapytanie: tylko odczyt, zaczyna się od SELECT albo WITH")
    nazwy = [d[0] for d in k.description]
    # „SELECT _wiersz, *” daje tę samą kolumnę dwa razy; druga nic nie wnosi, a w pliku wygląda jak błąd.
    zostaje = [i for i, n in enumerate(nazwy) if (j := nazwy.index(n)) == i or any(x[i] != x[j] for x in wiersze)]
    return Wynik([nazwy[i] for i in zostaje], [tuple(x[i] for i in zostaje) for x in wiersze[:ile]], len(wiersze) > ile)


def zapytaj(widok: Widok, sql: str, wszystkie: Iterable[Widok] = (), *, ile: int = W_ODPOWIEDZI) -> Wynik:
    """SELECT na kopii listy w pamięci. `lista` to ta lista; inne widoczne są pod swoimi nazwami, gdy zapytanie je
    wymienia. Nic poza odczytem nie przejdzie, a za długie zapytanie samo się kończy."""
    male = sql.casefold()
    with closing(_polacz()) as c:
        _tabela(c, widok)
        nazwy = {widok.nazwa.casefold(), "lista"}
        for x in wszystkie:
            if x.id != widok.id and x.nazwa.casefold() in male and x.nazwa.casefold() not in nazwy:
                nazwy.add(x.nazwa.casefold())
                _tabela(c, x)
        if widok.nazwa.casefold() != "lista":
            c.execute(f"CREATE VIEW lista AS SELECT * FROM {_q(widok.nazwa)}")  # noqa: S608
        _ogranicz(c, _pozwol)
        try:
            return _wynik(c.execute(sql.strip().rstrip(";")), ile)
        except (sqlite3.Error, sqlite3.Warning) as e:
            raise BladPamieci(_blad_sql(e, widok)) from None


def _blad_sql(e: Exception, w: Widok) -> str:
    t = str(e)
    if "not authorized" in t or "prohibited" in t:
        return "zapytanie: tylko odczyt (SELECT). Wiersze zmienia lista_zapisz, a samą listę lista_zmien"
    if "interrupted" in t:
        return f"zapytanie liczyło się ponad {LIMIT_ZAPYTANIA_S:.0f} s; uprość je albo zawęź przez WHERE"
    if "one statement" in t:
        return "zapytanie: jedno polecenie SELECT naraz"
    return (
        f"zapytanie nie działa: {t}. Tabela nazywa się lista, a kolumny (nazwy w cudzysłowie): "
        f"{', '.join(_q(k.nazwa) for k in w.kolumny)}, {', '.join(SYSTEMOWE)}. Teksty w apostrofach"
    )


def _komorka(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(round(v, 4)).removesuffix(".0")
    t = " ".join(str(v).split()).replace("|", "/")
    return t if len(t) <= 300 else t[:299] + "…"


def tekstem(w: Wynik) -> str:
    linie = [" | ".join(w.kolumny)]
    znaki = len(linie[0])
    for x in w.wiersze:
        linia = " | ".join(_komorka(v) for v in x)
        znaki += len(linia) + 1
        if znaki > ZNAKOW_ODPOWIEDZI:
            break
        linie.append(linia)
    pokazane = len(linie) - 1
    if not w.wiersze:
        return "Żaden wiersz nie pasuje."
    if pokazane < len(w.wiersze) or w.wiecej:
        linie.append(f"(pokazane pierwsze {pokazane}, jest więcej: zawęź zapytanie, policz w SQL albo oddaj plik)")
    return "\n".join(linie)


def do_xlsx(sciezka: Path, widok: Widok, w: Wynik, sumy: list[str]) -> dict[str, Decimal]:
    """Wynik jako arkusz z prawdziwymi liczbami i datami. Numery zapisane jako tekst zostają tekstem."""
    typy = {k.nazwa: k.typ for k in widok.kolumny}

    def pole(nazwa: str, v: object) -> object:
        if isinstance(v, int | float):
            x = Decimal(str(v)) if isinstance(v, int) else Decimal(repr(round(v, 6)))
            return int(x) if typy.get(nazwa) != "kwota" and x == x.to_integral_value() else x
        if isinstance(v, str) and typy.get(nazwa, "data") == "data" and pl.DATA.match(v):
            try:
                return date.fromisoformat(v)
            except ValueError:
                return v
        return v

    dane = [[pole(n, v) for n, v in zip(w.kolumny, x, strict=True)] for x in w.wiersze]
    naglowki = [SYSTEMOWE.get(n, n) for n in w.kolumny]
    policzone: dict[str, Decimal] = {}
    for s in sumy:
        i = next((i for i, n in enumerate(w.kolumny) if seria.klucz(n) == seria.klucz(s)), None)
        if i is None:
            raise BladPamieci(f"sumy: w wyniku nie ma kolumny „{s}”; są: {', '.join(w.kolumny)}")
        if zle := next((x[i] for x in dane if x[i] is not None and not isinstance(x[i], int | Decimal)), None):
            raise BladPamieci(f"sumy: w kolumnie „{s}” jest „{zle}”, a to nie liczba")
        policzone[naglowki[i]] = sum((Decimal(x[i]) for x in dane if x[i] is not None), Decimal(0))
    tytul = re.sub(r"[\[\]:*?/\\]", " ", widok.nazwa).strip(" '")[:31] or "Lista"
    pl._zapisz_xlsx(sciezka, [pl.Karta(tytul, naglowki, dane, policzone)])
    return policzone


# --- porządki ---------------------------------------------------------------------------------------------------------


def _usun_na_dobre(s: Session, ids: list[int]) -> int:
    for model in (WierszListy, ZmianaListy):
        s.execute(delete(model).where(model.lista.in_(ids)))
    pamiec_wlasne.usun(s, pamiec_wlasne.LISTA, ids)
    return int(s.execute(delete(Lista).where(Lista.id.in_(ids))).rowcount or 0)


def porzadki(teraz: datetime | None = None) -> int:
    """Po `DNI_COFANIA` dniach znika to, co ktoś usunął: całe listy i stare wiersze zapamiętane do cofnięcia."""
    granica = (teraz or _teraz()) - timedelta(days=DNI_COFANIA)
    with sesja() as s:
        if s.get_bind().dialect.name == "sqlite":
            granica = granica.astimezone(UTC).replace(tzinfo=None)
        s.execute(delete(ZmianaListy).where(ZmianaListy.kiedy < granica))
        return _usun_na_dobre(s, list(s.scalars(select(Lista.id).where(Lista.usunieta < granica))))


def usun_osoby(s: Session, osoby: Iterable[str]) -> int:
    """„Usuń moje dane”: prywatne listy osoby razem z historią."""
    q = select(Lista.id).where(Lista.zakres == "osoba", Lista.klucz.in_(list(osoby)))
    return _usun_na_dobre(s, list(s.scalars(q)))


def zakres(g: Gdzie, chciany: str | None, slowa: Iterable[str], rzecz: str = dla_zespolu.NOWA) -> str:
    """Czyja będzie nowa lista (albo specjalista). O tym, co z rozmowy prywatnej idzie do zespołu, decydują słowa osoby, nie model."""
    if chciany not in (None, "", "zespol", "osoba"):
        raise BladPamieci('zakres to "zespol" albo "osoba"')
    if chciany == "osoba" and not g.tylko_osoba():
        raise BladPamieci(
            "tę rozmowę czytają też inni, a osobistą listę widać tylko w rozmowie prywatnej: tam ją załóż, albo zrób "
            "tu listę zespołu"
        )
    # Bez podanego zakresu decydują same słowa: w rozmowie prywatnej lista tej osoby, chyba że prosi o wspólną.
    z, _ = pamiec.zakres_zapisu(g, chciany or "zespol", slowa, rzecz=rzecz)
    if z == "osoba" and not g.tylko_osoba():
        raise BladPamieci(
            "nic nie założyłem: osoba zastrzegła, że inni mają tego nie widzieć, a tę rozmowę czyta zespół. Powiedz jej, "
            "żeby napisała o tym w rozmowie prywatnej z Tobą: tam powstanie to tylko dla niej. Jeśli jednak zespół ma to widzieć, "
            "wystarczy odpowiedź „tak, dla zespołu”"
        )
    return "rozmowa" if z == "ograniczony" else z
