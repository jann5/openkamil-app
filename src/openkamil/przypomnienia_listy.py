"""Pilnowanie terminów z listy: raz dziennie każda osoba dostaje prywatnie swoje zadania, którym zbliża się termin.

To zwykłe stałe zadanie (rutyny), tylko że o jego porze pracuje ten kod, a nie model AI. Zgoda jest jedna: na tę listę,
te osoby i tę porę. Nowe zadania tych osób wchodzą same, bo na tym polega pilnowanie; nowa osoba to nowa karta, a do
tego czasu jej zadania widzi ten, kto o przypominanie poprosił. Kto nie chce, wyłącza je u siebie jednym przyciskiem.

Treść i odhaczanie są te same co na żywej tablicy (tablica.py). Wygląd i wysyłanie: kanaly/slack_przypomnienia.py."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from openkamil import nowosci, tablica, zbieranie
from openkamil.db.modele import Rutyna, Tablica
from openkamil.db.polaczenie import sesja
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import warunki
from openkamil.rutyny.pora import Pora, strefa_tz
from openkamil.siec import moglo_dojsc
from openkamil.tablica import Koniec, Obraz, Pozycja, Uklad
from openkamil.zbieranie import NieDojdzie, NieWiadomo

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

RODZAJ = "zadania_z_listy"
PONOW = timedelta(minutes=2)
SPOZNIONE = timedelta(hours=1)  # po tym czasie nie nadrabiamy w nocy ani w weekend
NIE_CZEKAJ = timedelta(minutes=30)  # tyle osoba, która poprosiła, czeka, aż dojdą wiadomości do innych
PO_TERMINIE = timedelta(days=14)
W_WIADOMOSCI = 30
WYSYLA, WYSLANE, NIE_DOSZLO = "wysyla", "wyslane", "nie_doszlo"

NIE_DA_SIE = (
    "Tego zadania nie da się już stąd odhaczyć, więc nic nie zmieniłem. Napisz do Kamila, a zmieni to na liście."
)
NIE_TWOJE = "To przypomnienie jest dla innej osoby, więc nic nie zmieniłem."
NIEAKTUALNE = "Te przypomnienia są już wyłączone."
WYLACZONE = "Dobrze, nie będę Ci już przypominać o zadaniach z tej listy. Powiem o tym osobie, która o to poprosiła."
WYLACZONE_SOBIE = (
    "Dobrze, nie będę Ci już o tym pisać. Innym przypominam dalej. Żeby zakończyć to u wszystkich, napisz mi."
)
WLACZONE = "Dobrze, będę znowu przypominać Ci o zadaniach z tej listy."

BEZ_ZGODY = "Na liście są osoby, do których nie piszę, bo nie było ich na karcie zgody: {}. Ich zadania pokazuję Tobie."
JAK_DODAC = "Jeśli mam przypominać także im, napisz mi to."
NIE_PISZE = "Nie przypominam tym osobom: {}. Ich zadania pokazuję Tobie."


# --- zgoda i stan -------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Osoba:
    id: str
    imie: str
    nazwy: tuple[str, ...]  # tak ta osoba jest zapisana na liście, małymi literami


@dataclass(frozen=True)
class Zgoda:
    """To, co człowiek zatwierdził. Leży w `Rutyna.warunek`."""

    lista: int
    uklad: Uklad
    osoby: tuple[Osoba, ...]
    dni: int
    pyta: str  # id osoby, w której imieniu Kamil przypomina
    tylko: bool = False  # tylko wybrane osoby: zadania pozostałych nie trafiają do nikogo
    wszystko: bool = False  # cała lista do osoby, która prosi
    pomin: tuple[str, ...] = ()  # osoby pominięte świadomie, bez uwagi przy każdej z nich
    en: bool = False
    start: int = 0  # od tego numeru liczą się wersje wiadomości: przycisk ze starej bazy nie trafi w nowe zadanie

    def json(self) -> dict:
        return {"rodzaj": RODZAJ, **asdict(self), "uklad": self.uklad.json()}

    @classmethod
    def z_warunku(cls, w: dict | None) -> Zgoda | None:
        if (w or {}).get("rodzaj") != RODZAJ:
            return None
        d = {k: v for k, v in w.items() if k != "rodzaj"}  # type: ignore[union-attr]
        osoby = tuple(Osoba(o["id"], o["imie"], tuple(o["nazwy"])) for o in d["osoby"])
        return cls(**d | {"uklad": Uklad.z_json(d["uklad"]), "osoby": osoby, "pomin": tuple(d["pomin"])})


def z_rutyny(r: Rutyna) -> Zgoda | None:
    return Zgoda.z_warunku(warunki.z_tekstu(r.warunek))


def _pusty() -> dict:
    """`cisza`: kto wyłączył, `wiadomo_o_ciszy`: o kim ten, kto poprosił, już wie; `wersja`: ostatni
    numer wiadomości; `dzien`, `od`, `wyslane`: dzisiejsze wysyłanie; `klopoty` i `nieznane`: o czym ten, kto poprosił, już wie."""
    puste = {"cisza": [], "wiadomo_o_ciszy": [], "wyslane": {}, "klopoty": {}, "nieznane": [], "jezyk": {}}
    return {"wersja": 0, "dzien": "", "od": "", **puste}


_stan_zamek = threading.Lock()
_zegary: defaultdict[int, threading.Lock] = defaultdict(threading.Lock)
_rysuje: defaultdict[int, threading.Lock] = defaultdict(threading.Lock)
_ostatni_klik: dict[tuple[str, str], int] = {}


def _stan(r: Rutyna) -> dict:
    return _pusty() | (json.loads(r.warunek_stan) if r.warunek_stan else {})


def _wczytaj(id_: int) -> tuple[Rutyna, Zgoda, dict] | None:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        z = z_rutyny(r) if r is not None else None
        return (r, z, _stan(r)) if z is not None else None  # type: ignore[arg-type,return-value]


def _w_stanie[T](id_: int, zmien: Callable[[dict], T]) -> T | None:
    """Jedna zmiana stanu naraz: zegar i kliknięcia pracują w osobnych wątkach. None: zadania już nie ma."""
    with _stan_zamek, sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or z_rutyny(r) is None:
            return None
        stan = _stan(r)
        wynik = zmien(stan)
        r.warunek_stan = json.dumps(stan, ensure_ascii=False)
        return wynik


def _komunikator(kanal: str) -> Any:
    from openkamil.kanaly import slack_przypomnienia

    return {"slack": slack_przypomnienia}[kanal]


# --- czyje są zadania ---------------------------------------------------------------------------------------------
_ROZDZIEL = re.compile(r"[,;/&+\n]|\s+(?:i|oraz|and)\s+")
_WZMIANKA = re.compile(r"<@([UW][A-Z0-9_]+)(?:\|[^>]*)?>")


def nazwa(tekst: str) -> str:
    """Imię z listy w postaci do porównania."""
    return " ".join(tekst.split()).lstrip("@").casefold()


def imiona(komorka: str) -> list[str]:
    """„Ania, Bob i Ewa” to trzy osoby. Wzmianka ze Slacka zostaje swoim numerem."""
    t = _WZMIANKA.sub(lambda m: f",{m.group(1)},", komorka or "")
    return list(dict.fromkeys(" ".join(x.split()).lstrip("@") for x in _ROZDZIEL.split(t) if x.strip(" @\t")))


def czyje(p: Pozycja, osoby: Iterable[Osoba]) -> tuple[list[Osoba], list[str]]:
    """(znane osoby przy tym zadaniu, imiona, których nie ma na karcie zgody)"""
    znane, obce = [], []
    osoby = list(osoby)
    for x in [p.osoba] if any(nazwa(p.osoba) in o.nazwy for o in osoby) else imiona(p.osoba):
        kto = [o for o in osoby if x == o.id or nazwa(x) in o.nazwy]
        znane += kto
        if not kto:
            obce.append(x)
    return list(dict.fromkeys(znane)), obce


def do_kiedy(pora: Pora, teraz: datetime, strefa: str, dni: int) -> date:
    """Najdalszy termin, o którym trzeba powiedzieć już teraz: w piątek także to, co na weekend i poniedziałek."""
    tz = strefa_tz(strefa)
    nastepny = pora.nastepna(teraz, strefa)
    while nastepny.astimezone(tz).date() <= teraz.astimezone(tz).date():  # nadrabiamy wczoraj, a dziś jeszcze przyjdzie
        nastepny = pora.nastepna(nastepny, strefa)
    return nastepny.astimezone(tz).date() + timedelta(days=dni - 1)


def pilne(o: Obraz, do: date) -> list[Pozycja]:
    return [p for p in o.otwarte if p.termin is not None and o.dzis - PO_TERMINIE <= p.termin <= do]


def _lista(r: Rutyna, z: Zgoda) -> Tablica:
    """Lista oczami tej zgody. Nie zapisujemy jej: to tylko sposób, żeby czytać i odhaczać tak jak na tablicy."""
    pola = {
        "lista": z.lista,
        "widok": z.uklad.json(),
        "strefa": r.strefa,
        "en": z.en,
        "kto": f"slack:{r.zespol}:{z.pyta}",
    }
    return Tablica(kanal=r.kanal, zespol=r.zespol, rozmowa="", **pola)


def _dla_osoby(o: Obraz, pozycje: Iterable[Pozycja], *, z_osoba: bool) -> Obraz:
    """Obraz tylko z tymi zadaniami. Kto dostaje same swoje, nie czyta przy każdym swojego imienia."""
    if z_osoba or not o.osoba:
        return replace(o, pozycje=tuple(pozycje))
    ktore = [i for i, k in enumerate(o.kolumny) if k.nazwa != o.osoba]
    return replace(
        o,
        osoba="",
        kolumny=tuple(o.kolumny[i] for i in ktore),
        pozycje=tuple(replace(p, osoba="", wartosci=tuple(p.wartosci[i] for i in ktore)) for p in pozycje),
    )


@dataclass(frozen=True)
class Kartka:
    """Jedna wiadomość do jednej osoby, w kształcie, który rozumie rysowanie tablicy (id, wersja, kto, en, strefa)."""

    id: int
    wersja: int
    kto: str
    en: bool
    strefa: str
    zespol: str
    rozmowa: str
    osoba: str
    dzien: str
    start: int
    cudze: bool = False  # są tu też zadania bez osoby albo osób, do których Kamil nie pisze
    cisza: bool = False

    @property
    def sobie(self) -> bool:
        return self.kto.endswith(f":{self.osoba}")


# --- zegar --------------------------------------------------------------------------------------------------------
def krok(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> int:
    """Zegar stałych zadań: przesuwa porę o chwilę (gdyby program padł w połowie), a pracę robi w tle."""
    if not zbieranie._zmien(Rutyna, id_, Rutyna.nastepna == plan, Rutyna.aktywna.is_(True), nastepna=teraz + PONOW):
        return 0
    plan = plan if plan.tzinfo else plan.replace(tzinfo=UTC)
    zbieranie._w_tle(lambda: _prowadz(rozmowa, id_, plan, teraz))
    return 1


def _prowadz(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> None:
    if not _zegary[id_].acquire(blocking=False):
        return  # poprzednie wysyłanie jeszcze trwa
    try:
        _dzisiaj(rozmowa, id_, plan, teraz)
    except Exception:
        log.exception("przypomnienia z listy %s", id_)  # pora jest już przesunięta, więc zegar spróbuje znowu
    finally:
        _zegary[id_].release()


def _dzisiaj(rozmowa: Rozmowa, id_: int, plan: datetime, teraz: datetime) -> None:
    if (dane := _wczytaj(id_)) is None:
        return
    r, z, _ = dane
    k, pora = _komunikator(r.kanal), Pora.z_json(r.pora)
    if not nowosci.wlaczona("przypomnienia"):  # ten dzień przepada po cichu, a po włączeniu przychodzi następny
        zbieranie._zmien(Rutyna, id_, Rutyna.aktywna.is_(True), nastepna=pora.nastepna(teraz, r.strefa))
        return
    dzis = teraz.astimezone(strefa_tz(r.strefa)).date().isoformat()

    def zacznij(stan: dict) -> datetime:
        if stan["dzien"] != dzis:
            stan |= {"dzien": dzis, "od": plan.isoformat(), "wyslane": {}}
        stan["wersja"] = max(stan["wersja"], z.start)
        return datetime.fromisoformat(stan["od"])

    od = _w_stanie(id_, zacznij)
    if od is None:
        return
    if teraz - od > SPOZNIONE and zbieranie.cisza(teraz, r.strefa):
        _na_dzis_koniec(id_, pora.nastepna(teraz, r.strefa), teraz)
        return
    if powod := k.konto(r.zespol, z.pyta):  # nie ma już osoby, w której imieniu piszemy, więc i komu o tym powiedzieć
        log.warning("przypomnienia z listy %s: koniec, osoba, która o nie prosiła: %s", id_, powod)
        _zatrzymaj(id_, teraz)
        return
    try:
        if not (z.osoby or z.wszystko):
            raise Koniec("osoby")
        if powod := k.w_rozmowie(z.uklad.dostep, z.pyta):
            raise Koniec("zakres")
        o = tablica._tresc(_lista(r, z))[0]
        if not o.odhaczanie or not o.termin or not (o.osoba or z.wszystko):
            raise Koniec("kolumny")
    except Koniec as e:
        _powiedz_i_zatrzymaj(k, r, z, e.powod, teraz)
        return

    grupy, dla_mnie, obce = _podziel(z, pilne(o, do_kiedy(pora, teraz, r.strefa, z.dni)))
    czekaja: list[datetime] = []
    for osoba in (x for x in z.osoby if x.id != z.pyta):
        if grupy.get(osoba.id) and (kiedy := _wyslij(rozmowa, id_, osoba, o, grupy[osoba.id], teraz, od)) is not None:
            czekaja.append(kiedy)
    if not any(x == teraz + PONOW for x in czekaja) or teraz - od > NIE_CZEKAJ:
        stan = (_wczytaj(id_) or dane)[2]
        klopoty = {i for i in stan["klopoty"] if i != z.pyta}
        moje = [p for i in klopoty for p in grupy.get(i, [])] + grupy.get(z.pyta, []) + dla_mnie
        moje = sorted({p.nr: p for p in moje}.values(), key=lambda p: (p.termin or date.max, p.nr))
        uwagi = _uwagi(z, stan, obce)
        if moje or uwagi:
            ja = next((x for x in z.osoby if x.id == z.pyta), Osoba(z.pyta, "", ()))
            if (kiedy := _wyslij(rozmowa, id_, ja, o, moje, teraz, od, uwagi)) is not None:
                czekaja.append(kiedy)
    if czekaja:
        zbieranie._zmien(Rutyna, id_, Rutyna.aktywna.is_(True), nastepna=min(czekaja))
    else:
        _na_dzis_koniec(id_, pora.nastepna(teraz, r.strefa), teraz)


def _podziel(z: Zgoda, pozycje: list[Pozycja]) -> tuple[dict[str, list[Pozycja]], list[Pozycja], list[str]]:
    """(zadania każdej osoby, zadania bez nikogo znajomego, imiona spoza karty)"""
    grupy: dict[str, list[Pozycja]] = {}
    reszta, obce = [], []
    if z.wszystko:
        return {}, pozycje, []
    for p in pozycje:
        znane, nieznane = czyje(p, z.osoby)
        for x in znane:
            grupy.setdefault(x.id, []).append(p)
        obce += [x for x in nieznane if nazwa(x) not in z.pomin]
        if not znane:
            reszta.append(p)
    return (grupy, [], []) if z.tylko else (grupy, reszta, list(dict.fromkeys(obce)))


def _uwagi(z: Zgoda, stan: dict, obce: list[str]) -> list[list[str]]:
    """Co ten, kto poprosił, ma wiedzieć, a jeszcze nie wie: [zdanie, wstawka]."""
    imie = {x.id: x.imie for x in z.osoby}
    uwagi = []
    if nowe := [f"{imie.get(i, i)} ({x['powod']})" for i, x in stan["klopoty"].items() if not x["wie"] and i != z.pyta]:
        uwagi.append([NIE_PISZE, ", ".join(nowe)])
    if nowe := [x for x in obce if nazwa(x) not in stan["nieznane"]]:
        uwagi += [[BEZ_ZGODY, ", ".join(nowe[:10])], [JAK_DODAC, ""]]
    return uwagi


def _wyslij(
    rozmowa: Rozmowa,
    id_: int,
    osoba: Osoba,
    o: Obraz,
    pozycje: list[Pozycja],
    teraz: datetime,
    od: datetime,
    uwagi: list[list[str]] | None = None,
) -> datetime | None:
    """Wiadomość do jednej osoby, najwyżej raz dziennie. Zwraca, kiedy spróbować znowu; None: na dziś załatwione."""
    if (dane := _wczytaj(id_)) is None or not dane[0].aktywna:
        return None
    r, z, stan = dane
    k, jest = _komunikator(r.kanal), stan["wyslane"].get(osoba.id)
    if osoba.id in stan["cisza"] or (jest and jest["stan"] != WYSYLA):
        return None
    w_drodze = jest is not None
    try:
        if powod := k.konto(r.zespol, osoba.id) or k.w_rozmowie(z.uklad.dostep, osoba.id):
            raise NieDojdzie(powod)
        if jest is None:
            gdzie, strefa, en = k.poznaj(r.zespol, osoba.id, z.en)
            if strefa and zbieranie.cisza(teraz, strefa) and not zbieranie.cisza(od, r.strefa):
                rano = zbieranie.po_ciszy(teraz, strefa)
                return rano if rano.astimezone(strefa_tz(r.strefa)).date() == o.dzis else None
        else:
            gdzie, en = jest["rozmowa"], jest["en"]
        kartka = _kartka(r, z, stan, osoba.id, gdzie, en, o.dzis.isoformat(), pozycje)
        if jest is not None:
            try:
                ts = k.znajdz(kartka, od)
            except NieWiadomo:  # bez wglądu w historię lepiej nie przypomnieć niż przypomnieć dwa razy
                ts = ""
            if ts is not None:
                _doszlo(rozmowa, r, z, kartka, ts, o, pozycje, jest.get("uwagi") or [])
                return None

        def zapisz(stan: dict) -> int:
            stan["wersja"] += 1
            stan["wyslane"][osoba.id] = {"stan": WYSYLA, "rozmowa": gdzie, "en": en, "uwagi": uwagi or []}
            return stan["wersja"]

        if (wersja := _w_stanie(id_, zapisz)) is None:
            return None
        w_drodze = True
        kartka = replace(kartka, wersja=wersja)
        ts = k.wyslij(kartka, _dla_osoby(o, pozycje, z_osoba=kartka.sobie), uwagi or [])
    except NieDojdzie as e:
        _klopot(id_, osoba.id, str(e))
        return None
    except Exception as e:  # noqa: BLE001  (zegar spróbuje za chwilę, aż do wieczora)
        log.warning("przypomnienia z listy %s: osoba %s: %s", id_, osoba.id, type(e).__name__)
        if w_drodze and not moglo_dojsc(e):
            _w_stanie(id_, lambda stan: stan["wyslane"].pop(osoba.id, None))
        return teraz + PONOW
    _doszlo(rozmowa, r, z, kartka, ts, o, pozycje, uwagi or [])
    return None


def _kartka(
    r: Rutyna, z: Zgoda, stan: dict, osoba: str, gdzie: str, en: bool, dzien: str, pozycje: list[Pozycja]
) -> Kartka:
    sobie = osoba == z.pyta
    cudze = sobie and not z.wszystko and any(all(x.id != osoba for x in czyje(p, z.osoby)[0]) for p in pozycje)
    kto = f"{r.kanal}:{r.zespol}:{z.pyta}"
    cisza = osoba in stan["cisza"]
    return Kartka(r.id, stan["wersja"], kto, en, r.strefa, r.zespol, gdzie, osoba, dzien, z.start, cudze, cisza)


def _klopot(id_: int, osoba: str, powod: str) -> None:
    def zapisz(stan: dict) -> None:
        stan["wyslane"][osoba] = {"stan": NIE_DOSZLO}
        dawny = stan["klopoty"].get(osoba) or {}
        stan["klopoty"][osoba] = {"powod": powod, "wie": bool(dawny.get("wie")) and dawny.get("powod") == powod}

    _w_stanie(id_, zapisz)


def _doszlo(
    rozmowa: Rozmowa, r: Rutyna, z: Zgoda, w: Kartka, ts: str, o: Obraz, pozycje: list[Pozycja], uwagi: list[list[str]]
) -> None:
    obce = [nazwa(x) for p in pozycje for x in czyje(p, z.osoby)[1]] if w.sobie else []

    def zapisz(stan: dict) -> None:
        wpis = {"stan": WYSLANE, "rozmowa": w.rozmowa, "ts": ts, "en": w.en, "uwagi": uwagi}
        stan["wyslane"][w.osoba] = wpis
        stan["jezyk"][w.osoba] = w.en
        stan["klopoty"].pop(w.osoba, None)
        if any(x[0] == NIE_PISZE for x in uwagi):
            for x in stan["klopoty"].values():
                x["wie"] = True
        if any(x[0] == BEZ_ZGODY for x in uwagi):
            stan["nieznane"] = sorted({*stan["nieznane"], *obce})

    _w_stanie(r.id, zapisz)
    if not ts:
        return
    try:
        _slad(r, w)
        rozmowa._zapisz_kamila(Miejsce(r.kanal, r.zespol, w.rozmowa, ts), ts, _slowami(o, pozycje))
        if w.sobie and (przypisz := getattr(rozmowa.kanal, "przypisz_rutyne", None)) is not None:
            przypisz(ts, r.id)
    except Exception:  # noqa: BLE001  (przypomnienie już jest na miejscu)
        log.warning("przypomnienia z listy %s: nie trafiło do dziennika", r.id, exc_info=True)


def _slowami(o: Obraz, pozycje: list[Pozycja]) -> str:
    """Do historii rozmowy: gdy osoba odpisze „pierwsze już zrobione”, Kamil wie, o czym mowa."""
    linie = [f"- nr {p.nr}: {p.tekst}" + (f", do {p.termin:%d.%m.%Y}" if p.termin else "") for p in pozycje]
    return "\n".join([f"Przypomnienie o zadaniach z listy „{o.lista}”:", *linie[:W_WIADOMOSCI]])


def _slad(r: Rutyna, w: Kartka) -> None:
    from openkamil import zgody
    from openkamil.rutyny import zgody_rutyn

    d = zgody.Dzialanie(
        w.kto,
        zgody_rutyn.rodzaj(r.kanal, True),
        (zgody_rutyn.odbiorca(r.kanal, r.zespol, w.rozmowa, w.osoba, True),),
        "Przypomnienie o zadaniach z listy",
        rutyna=r.id,
        narzedzie="rutyna",
        zespol=f"{r.kanal}:{r.zespol}",
    )
    zgody.zapisz_slad(d, zgody.Decyzja(True, zgody.BEZ_PYTANIA, "zgoda z karty na te przypomnienia"), wynik="wysłane")


def _na_dzis_koniec(id_: int, nastepna: datetime, teraz: datetime) -> None:
    stan = (_wczytaj(id_) or (None, None, _pusty()))[2]
    wynik = "ok" if any(x["stan"] == WYSLANE for x in stan["wyslane"].values()) else "bez_zmian"
    pola = {"nastepna": nastepna, "ostatnio": teraz, "wynik": wynik, "bledy": 0, "alarm": False}
    zbieranie._zmien(Rutyna, id_, Rutyna.aktywna.is_(True), **pola)


def _zatrzymaj(id_: int, teraz: datetime) -> None:
    zbieranie._zmien(Rutyna, id_, aktywna=False, nastepna=None, ostatnio=teraz, wynik="blad")


def _powiedz_i_zatrzymaj(k: Any, r: Rutyna, z: Zgoda, powod: str, teraz: datetime) -> None:
    try:
        k.powiedz_koniec(r.zespol, z.pyta, r.nazwa, powod, (_wczytaj(r.id) or (r, z, _pusty()))[2]["jezyk"], z.en)
    except Exception as e:  # noqa: BLE001
        log.warning("przypomnienia z listy %s: koniec (%s), wiadomość: %s", r.id, powod, type(e).__name__)
        if not isinstance(e, NieDojdzie) and not moglo_dojsc(e):
            return  # powiemy, gdy wróci połączenie; do tego czasu i tak nic nie wychodzi
    _zatrzymaj(r.id, teraz)


# --- kliknięcia ---------------------------------------------------------------------------------------------------
def _czyja(id_: int, zespol: str, osoba: str) -> tuple[Rutyna, Zgoda, dict] | str:
    if (dane := _wczytaj(id_)) is None or dane[0].zespol != zespol:
        return NIEAKTUALNE
    z = dane[1]
    return dane if osoba in {z.pyta, *(x.id for x in z.osoby)} else NIE_TWOJE


@dataclass(frozen=True)
class Wiadomosc:
    """Klikana wiadomość: skąd jest i które zadania na niej stoją."""

    rozmowa: str
    ts: str
    dzien: str
    numery: tuple[int, ...]


def klik(
    id_: int,
    wersja: int,
    zespol: str,
    osoba: str,
    znacznik: str,
    pokazane: dict[int, bool],
    zaznaczone: frozenset[int],
    kiedy: float,
    w: Wiadomosc,
) -> str | None:
    """Odhaczenie na liście. Zwraca zdanie dla osoby, gdy coś się nie udało."""
    dane = _czyja(id_, zespol, osoba)
    if isinstance(dane, str):
        return dane
    r, z, stan = dane
    if not z.start <= wersja <= stan["wersja"]:
        return NIEAKTUALNE
    k = _komunikator(r.kanal)
    try:
        if k.konto(zespol, osoba) or k.w_rozmowie(z.uklad.dostep, osoba):
            return NIE_DA_SIE
    except NieDojdzie:
        return NIE_DA_SIE
    except Exception:  # noqa: BLE001  (nie wiemy, czy nadal wolno, więc nic nie zmieniamy, a pole wraca do prawdy)
        log.warning("przypomnienia z listy %s: nie sprawdziłem osoby", id_, exc_info=True)
        _przerysuj_po_chwili(id_, osoba, w)
        return k.NIE_SPRAWDZE
    zmienione = {nr for nr, bylo in pokazane.items() if bylo != (nr in zaznaczone)}
    if _cudze_teraz(r, z, osoba, zmienione):
        _przerysuj_po_chwili(id_, osoba, w)
        return NIE_DA_SIE
    wynik = tablica.zapisz_klik(_lista(r, z), f"{r.kanal}:{zespol}:{osoba}", znacznik, pokazane, zaznaczone, kiedy)
    if wynik is None:
        return None
    if wynik[1]:
        tablica.po_zmianie_listy(z.lista)
    _przerysuj_po_chwili(id_, osoba, w)
    return NIE_DA_SIE if wynik[0] in (tablica.NIEAKTUALNA, tablica.NIE_MA_WIERSZA) else wynik[0]


def _jej(z: Zgoda, osoba: str, p: Pozycja) -> bool:
    return osoba == z.pyta or any(x.id == osoba for x in czyje(p, z.osoby)[0])


def _cudze_teraz(r: Rutyna, z: Zgoda, osoba: str, numery: set[int]) -> bool:
    """Czy któreś z klikniętych zadań przeszło już do kogoś innego: zgoda jest tylko na odhaczanie swoich."""
    try:
        pozycje = tablica._tresc(_lista(r, z))[0].pozycje
    except tablica.Koniec:
        return False  # listy już nie ma: powie o tym sam zapis
    return any(p.nr in numery and not _jej(z, osoba, p) for p in pozycje)


def przelacz(id_: int, start: int, zespol: str, osoba: str, w: Wiadomosc) -> str:
    """„Nie przypominaj” i z powrotem. Drugie kliknięcie tego samego przycisku nic nie psuje."""
    dane = _czyja(id_, zespol, osoba)
    if isinstance(dane, str):
        return dane
    r, z, _ = dane
    if start != z.start:
        return NIEAKTUALNE

    def zmien(stan: dict) -> tuple[bool, bool]:
        cisza = osoba not in stan["cisza"]
        stan["cisza"] = sorted({*stan["cisza"], osoba} if cisza else {*stan["cisza"]} - {osoba})
        nowe = cisza and osoba not in stan["wiadomo_o_ciszy"]
        if nowe:
            stan["wiadomo_o_ciszy"].append(osoba)
        return cisza, nowe

    cisza, nowe = _w_stanie(id_, zmien) or (True, False)
    if nowe and osoba != z.pyta:
        imie = next((x.imie for x in z.osoby if x.id == osoba), osoba)
        en = bool((_wczytaj(id_) or dane)[2]["jezyk"].get(z.pyta, z.en))
        zbieranie._w_tle(lambda: _komunikator(r.kanal).powiedz_cisza(zespol, z.pyta, r.nazwa, imie, en))
    _przerysuj_po_chwili(id_, osoba, w)
    if not cisza:
        return WLACZONE
    return WYLACZONE_SOBIE if osoba == z.pyta else WYLACZONE


def _przerysuj_po_chwili(id_: int, osoba: str, w: Wiadomosc) -> None:
    klucz = (w.rozmowa, w.ts)
    with _stan_zamek:
        ktory = _ostatni_klik[klucz] = _ostatni_klik.get(klucz, 0) + 1

    def potem() -> None:
        time.sleep(tablica.PO_KLIKU_S)
        with _rysuje[id_]:
            if _ostatni_klik.get(klucz) != ktory:
                return  # było następne kliknięcie i to ono narysuje całość
            try:
                _przerysuj(id_, osoba, w)
            except Exception:  # noqa: BLE001  (zmiana jest już na liście, a widok poprawi następne kliknięcie)
                log.warning("przypomnienia z listy %s: widok nieodświeżony", id_, exc_info=True)
            with _stan_zamek:
                if _ostatni_klik.get(klucz) == ktory:
                    del _ostatni_klik[klucz]

    zbieranie._w_tle(potem)


def _przerysuj(id_: int, osoba: str, w: Wiadomosc) -> None:
    """Ta sama wiadomość po zmianie. Zadanie, które przeszło do kogoś innego, z niej znika.

    Kto nie ma już dostępu do listy, może wyłączyć przypomnienia, ale nie dostaje przy tym jej nowej treści. Gdy tego nie
    wiemy (wyjątek), wiadomość też zostaje taka, jaka była."""

    def nastepna(stan: dict) -> int:
        stan["wersja"] += 1
        return stan["wersja"]

    if not w.dzien or _w_stanie(id_, nastepna) is None or (dane := _wczytaj(id_)) is None:
        return
    r, z, stan = dane
    k = _komunikator(r.kanal)
    if k.konto(r.zespol, osoba) or k.w_rozmowie(z.uklad.dostep, osoba):
        return
    o = tablica._tresc(_lista(r, z))[0]
    pozycje = [p for p in o.pozycje if p.nr in w.numery and _jej(z, osoba, p)]
    wpis = stan["wyslane"].get(osoba) or {}
    uwagi = (wpis.get("uwagi") or []) if wpis.get("ts") == w.ts else []
    kartka = _kartka(r, z, stan, osoba, w.rozmowa, bool(stan["jezyk"].get(osoba, z.en)), w.dzien, pozycje)
    k.popraw(kartka, _dla_osoby(o, pozycje, z_osoba=kartka.sobie), uwagi, w.ts)


# --- sterowanie i porządki ----------------------------------------------------------------------------------------
def moje(kanal: str, zespol: str, osoba: str, lista: int) -> list[int]:
    """Numery stałych zadań, którymi ta osoba już kazała pilnować tej listy."""
    q = select(Rutyna).where(Rutyna.kanal == kanal, Rutyna.zespol == zespol, Rutyna.wlasciciel == osoba)
    with sesja() as s:
        return [r.id for r in s.scalars(q) if (z := z_rutyny(r)) is not None and z.lista == lista]


def _wszystkie(s, *warunek: Any) -> list[tuple[Rutyna, Zgoda]]:  # noqa: ANN001
    q = select(Rutyna).where(Rutyna.warunek.contains(f'"{RODZAJ}"'), *warunek)
    return [(r, z) for r in s.scalars(q) if (z := z_rutyny(r)) is not None]


def _zapisz_zgode(s, r: Rutyna, z: Zgoda) -> None:  # noqa: ANN001
    s.execute(update(Rutyna).where(Rutyna.id == r.id).values(warunek=json.dumps(z.json(), ensure_ascii=False)))


def nazwy_kolumn(s, lista: int, nazwy: dict[str, str]) -> None:  # noqa: ANN001
    """Kolumna zmieniła nazwę, a nie treść, więc zgoda idzie za nią."""
    for r, z in _wszystkie(s):
        if z.lista == lista:
            _zapisz_zgode(s, r, replace(z, uklad=z.uklad.z_nazwami(nazwy)))


def usun_osoby(s, kanal: str, zespol: str, osoba: str) -> None:  # noqa: ANN001
    """„Usuń moje dane”: osoba znika z cudzych przypomnień. Jej własne kasuje dane_osoby razem ze stałymi zadaniami."""
    for r, z in _wszystkie(s, Rutyna.kanal == kanal, Rutyna.zespol == zespol, Rutyna.wlasciciel != osoba):
        if all(x.id != osoba for x in z.osoby) and osoba not in (r.warunek_stan or ""):
            continue
        _zapisz_zgode(s, r, replace(z, osoby=tuple(x for x in z.osoby if x.id != osoba)))
        stan = _stan(r)
        for pole in ("wyslane", "klopoty", "jezyk"):
            stan[pole].pop(osoba, None)
        for pole in ("cisza", "wiadomo_o_ciszy"):
            stan[pole] = [x for x in stan[pole] if x != osoba]
        r.warunek_stan = json.dumps(stan, ensure_ascii=False)


warunki.zarejestruj(RODZAJ, lambda _w: "", lambda _w: "zadania z listy, którym zbliża się termin")
