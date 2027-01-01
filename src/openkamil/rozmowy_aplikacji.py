"""Rozmowy w oknie aplikacji: lista po lewej z całą treścią wątków, zapisana w bazie Kamila na tym komputerze.

Okno trzyma rozmowy w pamięci, więc bez zapisu znikały po zamknięciu aplikacji, restarcie i każdej aktualizacji.
Aplikacja odczytuje je na starcie (GET) i zapisuje zmienione wątki chwilę po zmianie (POST), usunięty wątek znika
(DELETE). Treść wątku to JSON aplikacji.

Te same rozmowy ma sparowany telefon, więc zapis pilnuje wersji: kto zapisuje wątek zmieniony w międzyczasie gdzie
indziej, dostaje go na liście `nowsze`, odczytuje aktualny (/tresc) i łączy ze swoim. Okno i telefon pytają co chwilę
o /spis (same wersje), a treść pobierają tylko dla zmienionych wątków. Zlecenie z telefonu (`dopisz_zlecenie`) i wynik
pracy Kamila (`wpisz_wynik`) dopisuje sam serwer, więc nie giną, gdy okno albo telefon jest zamknięte.

Pod /ai, jak reszta API aplikacji: tę samą drogę przepuszcza bramka serwera (zna tylko GET, POST i DELETE)."""

from __future__ import annotations

import json
import logging
import re
import threading
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, event, func, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from openkamil import dlugie
from openkamil.ai.api import tylko_lokalnie
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji
from openkamil.ludzki_tekst import ludzki, z_powrotem
from openkamil.zmiany_rozmow import Zmiana, zmiany

if TYPE_CHECKING:
    from openkamil.ai.api import WynikZlecenia

log = logging.getLogger(__name__)
router = APIRouter(prefix="/ai/rozmowy", tags=["rozmowy"], dependencies=[Depends(tylko_lokalnie)])

MAKS_ROZMOWA = 4_000_000  # znaków JSON-a na jeden wątek (kilka tysięcy długich wiadomości)
MAKS_ROZMOW = 5000  # tyle najnowszych wątków wraca do okna
MAKS_NA_RAZ = 200
MAKS_TRESCI = 600_000  # tyle znaków rozmów wraca jedną odpowiedzią /tresc (telefon dostaje je przez przekaźnik)
MAKS_ZLECENIE = 2 * dlugie.MAX_WIADOMOSC  # znaków JSON-a z nową wiadomością z telefonu
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

ZA_DLUGA = (
    "Ta rozmowa jest już za długa, żeby zapisać ją w całości. Wcześniejsza część zostaje zapisana; "
    "dalszą pracę zacznij w nowym zleceniu."
)
ZA_DUZO = "Masz już {n} zapisanych rozmów. Usuń starsze rozmowy z listy, żeby zapisać nowe."


# Odczyt wątku, zmiana i zapis idą po kolei, żeby wynik Kamila i zapis z okna nie nadpisały się nawzajem.
_zapis = threading.Lock()
_ostatnia = datetime.fromtimestamp(0, UTC)


class RozmowaApi(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    dane: dict[str, Any]


class RozmowaZapis(RozmowaApi):
    """Bez `msgs` w `dane`: zmiana samych pól wątku (tytuł, przypięcie…; null usuwa pole), wiadomości zostają."""

    # Wersja, którą zapisujący zmienił (null: nowy wątek). Bez tego pola zapis nadpisuje, jak w starszym oknie.
    wersja: str | None = Field(default=None, max_length=32)


class RozmowaZWersja(RozmowaApi):
    wersja: str


class WpisSpisu(BaseModel):
    id: str
    wersja: str
    pracuje: bool = Field(description="Kamil pracuje teraz w tej rozmowie (zlecenie z okna albo z telefonu)")


class Spis(BaseModel):
    stan: str = Field(description="podany w następnym pytaniu: bez zmian od niego wraca sama informacja `bez_zmian`")
    bez_zmian: bool = False
    razem: int = 0
    rozmowy: list[WpisSpisu] = []
    epoka: str = Field(default="", description="podana w następnym pytaniu i przy zapisie (epoka_rozmow.py)")
    inna_epoka: bool = Field(
        default=False,
        description="komputer wrócił do starszych danych: brak rozmowy na liście nie znaczy, że ktoś ją usunął",
    )
    wyczyszczono: int | None = Field(
        default=None, description="kiedy (ms) człowiek usunął swoje dane, jeśli urządzenie jeszcze o tym nie wie"
    )


class Tresc(BaseModel):
    rozmowy: list[RozmowaZWersja]
    dalej: list[str] = Field(default=[], description="rozmowy, które nie zmieściły się w tej odpowiedzi")


class Zapis(BaseModel):
    rozmowy: list[RozmowaZapis] = Field(max_length=MAKS_NA_RAZ)
    # Epoka ze spisu, na którym opiera się zapis. Nieaktualna: nic nie zapisujemy, urządzenie najpierw pyta o spis.
    epoka: str | None = Field(default=None, max_length=32)


@contextmanager
def _zapisujac() -> Iterator[Session]:
    """Jedyna droga zapisu rozmów. Po zatwierdzeniu w bazie, a przed następnym zapisem, zmianę dostają okno i telefon
    (zmiany_rozmow.py), więc zmiany przychodzą w kolejności zapisów."""
    from openkamil import epoka_rozmow

    zebrane: list[Zmiana] = []
    with _zapis:
        with sesja() as s:
            event.listen(s, "before_flush", lambda s, *_: zebrane.extend(_co_zmienione(s)))
            s.info[_ZEBRANE] = zebrane
            yield s
            s.flush()
            epoka = epoka_rozmow.biezaca(s) if zebrane else ""
        try:
            zmiany.oglos(None if any(z is _WSZYSTKO for z in zebrane) else zebrane, epoka)
        except Exception:  # noqa: BLE001  (rozmowa jest już zapisana, a urządzenia i tak zapytają o spis)
            log.exception("rozmowy na żywo: nie ogłoszono zmiany")


_ZEBRANE = "zmiany_rozmow"
_WSZYSTKO = Zmiana("", None, None)


def _co_zmienione(s: Session) -> Iterator[Zmiana]:
    for x in s.new:
        if isinstance(x, RozmowaAplikacji):
            yield Zmiana(x.id, None, _wersja(x.zmieniono), None, x.dane)
    for x in s.dirty:
        if isinstance(x, RozmowaAplikacji) and s.is_modified(x):
            przed, stare = (_przed_zmiana(x, pole) for pole in ("zmieniono", "dane"))
            yield Zmiana(x.id, _wersja(przed) if przed else None, _wersja(x.zmieniono), stare, x.dane)


def _przed_zmiana(x: RozmowaAplikacji, pole: str) -> Any:
    """Wartość z bazy. None: nie było jej w pamięci, więc urządzenie pobierze całą rozmowę."""
    h = inspect(x).attrs[pole].history
    return next(iter(h.deleted or h.unchanged or ()), None)


def _utc(d: datetime) -> datetime:
    return d.replace(tzinfo=UTC) if d.tzinfo is None else d.astimezone(UTC)  # SQLite oddaje czas bez strefy


def wersja_liczba(d: datetime) -> int:
    return (_utc(d) - datetime.fromtimestamp(0, UTC)) // timedelta(microseconds=1)


def _wersja(d: datetime) -> str:
    return str(wersja_liczba(d))


def _nowa_wersja(stara: datetime | None = None) -> datetime:
    """Zawsze późniejsza od poprzednich, także po cofnięciu zegara: po niej okno i telefon poznają zmianę."""
    global _ostatnia
    chwila = timedelta(microseconds=1)
    _ostatnia = max(datetime.now(UTC), _ostatnia + chwila, *([_utc(stara) + chwila] if stara else []))
    return _ostatnia


def _tekst(dane: dict[str, Any]) -> str:
    return json.dumps(dane, ensure_ascii=False, separators=(",", ":"))


def _z_tekstu(tekst: str) -> dict[str, Any] | None:
    try:
        d = json.loads(tekst)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _dla_czlowieka(dane: dict[str, Any]) -> dict[str, Any]:
    """Wątek do okna i telefonu: w tytule i odpowiedziach Kamila nazwa kanału zamiast kodu. Zapis zostaje bez zmian."""
    wynik = dict(dane)
    if isinstance(t := dane.get("tytul"), str):
        wynik["tytul"] = ludzki(None, t)
    if isinstance(msgs := dane.get("msgs"), list):
        wynik["msgs"] = [_odpowiedz(m, lambda _, t, reszta: ludzki(None, t, **reszta)) for m in msgs]
    return wynik


def _do_zapisu(stare: dict[str, Any], dane: dict[str, Any]) -> dict[str, Any]:
    """Odwrotność `_dla_czlowieka`: co okno odsyła tak, jak dostało, zapisuje się w dawnej postaci."""
    wynik = dict(dane)
    if isinstance(t := dane.get("tytul"), str) and isinstance(s := stare.get("tytul"), str):
        wynik["tytul"] = z_powrotem(s, t)
    if isinstance(msgs := dane.get("msgs"), list) and isinstance(dawne := stare.get("msgs"), list):
        byly: dict[tuple, str] = {}
        for m in dawne:
            _odpowiedz(m, lambda klucz, t, _: byly.setdefault(klucz, t))
        wynik["msgs"] = [_odpowiedz(m, lambda klucz, t, _: z_powrotem(byly.get(klucz), t)) for m in msgs]
    return wynik


def _odpowiedz(m: Any, zamien: Callable[[tuple, str, dict[str, bool]], str]) -> Any:
    """Odpowiedź Kamila z zamienioną treścią i dopiskami „Zapamiętałem”; słowa człowieka i reszta bez zmian."""
    if not isinstance(m, dict) or m.get("kto") != "kamil":
        return m
    wynik = dict(m)
    if isinstance(t := m.get("tekst"), str):
        # Nazw narzędzi w treści nie ruszamy: bywa w niej kod programu, o który ktoś prosił.
        wynik["tekst"] = zamien((m.get("id"), None), t, {"narzedzia": False})
    if isinstance(fakty := m.get("pamiec"), list):
        wynik["pamiec"] = [
            {**f, "tekst": zamien((m.get("id"), f.get("id")), f["tekst"], {})}
            if isinstance(f, dict) and isinstance(f.get("tekst"), str)
            else f
            for f in fakty
        ]
    return wynik


def _powstala(dane: dict[str, Any], teraz: datetime) -> datetime:
    """Kiedy wątek powstał: rozmowa z telefonu, który nie miał połączenia, staje na liście tam, gdzie jej miejsce."""
    p = dane.get("powstalo")
    if isinstance(p, int | float) and not isinstance(p, bool) and 1_600_000_000_000 < p < teraz.timestamp() * 1000:
        return datetime.fromtimestamp(p / 1000, UTC)
    return teraz


def lista() -> list[dict[str, Any]]:
    """Zapisane wątki, najnowsze najpierw (tak, jak stały na liście). Uszkodzony wpis pomijamy, reszta wraca."""
    with sesja() as s:
        wiersze = s.execute(
            select(RozmowaAplikacji.id, RozmowaAplikacji.dane)
            .order_by(RozmowaAplikacji.utworzono.desc(), RozmowaAplikacji.id.desc())
            .limit(MAKS_ROZMOW)
        ).all()
    wynik = []
    for id_, dane in wiersze:
        if (d := _z_tekstu(dane)) is not None:
            wynik.append({"id": id_, "dane": _dla_czlowieka(d)})
    return wynik


def spis(stan: str = "", ile: int = MAKS_ROZMOW, epoka: str | None = None, widziane: int = 0) -> Spis:
    """Wersje wątków w kolejności z listy. Pytane co kilka sekund, więc najpierw sprawdzamy tanio, czy coś się ruszyło.
    `epoka`, `widziane`: co urządzenie wie z poprzednich spisów (None: starsze okno albo telefon, nie pyta o epokę)."""
    from openkamil import epoka_rozmow
    from openkamil.ai.api import rozmowy_w_toku
    from openkamil.zlecenia_okna import rozmowy_w_kolejce

    w_toku = sorted({*rozmowy_w_toku(), *rozmowy_w_kolejce()})
    # Numer przed odczytem bazy: zapis w trakcie najwyżej powtórzy spis. Sama data nie wystarczy, bo jedna rozmowa
    # z przyszłości (zły zegar Maca) zasłaniałaby zmiany w pozostałych.
    nr = zmiany.nr
    with sesja() as s:
        razem = s.scalar(select(func.count()).select_from(RozmowaAplikacji)) or 0
        nowy = f"{razem}-{nr}-{zlib.crc32('|'.join(w_toku).encode())}-{ile}"
        teraz = epoka_rozmow.biezaca(s)
        nowy = f"{nowy}-{teraz}"
        if nowy == stan:
            return Spis(stan=nowy, bez_zmian=True, razem=razem, epoka=teraz)
        ocena = epoka_rozmow.ocen(s, epoka, widziane) if epoka is not None else epoka_rozmow.Ocena(ta_sama=True)
        wiersze = s.execute(
            select(RozmowaAplikacji.id, RozmowaAplikacji.zmieniono)
            .order_by(RozmowaAplikacji.utworzono.desc(), RozmowaAplikacji.id.desc())
            .limit(ile)
        ).all()
    trwa = set(w_toku)
    return Spis(
        stan=nowy,
        razem=razem,
        rozmowy=[WpisSpisu(id=id_, wersja=_wersja(kiedy), pracuje=id_ in trwa) for id_, kiedy in wiersze],
        epoka=teraz,
        inna_epoka=not ocena.ta_sama and ocena.wyczyszczono is None,
        wyczyszczono=ocena.wyczyszczono // 1000 if ocena.wyczyszczono is not None else None,
    )


def tresc(ids: list[str]) -> Tresc:
    with sesja() as s:
        sa = {x.id: x for x in s.scalars(select(RozmowaAplikacji).where(RozmowaAplikacji.id.in_(ids)))}
        w, znakow = Tresc(rozmowy=[]), 0
        for id_ in dict.fromkeys(ids):
            if (x := sa.get(id_)) is None or (dane := _z_tekstu(x.dane)) is None:
                continue
            znakow += len(x.dane)
            if w.rozmowy and znakow > MAKS_TRESCI:
                w.dalej.append(id_)
            else:
                w.rozmowy.append(RozmowaZWersja(id=id_, dane=dane, wersja=_wersja(x.zmieniono)))
    for r in w.rozmowy:  # po zamknięciu bazy: o nieznaną nazwę kanału trzeba zapytać Slacka
        r.dane = _dla_czlowieka(r.dane)
    return w


class WynikZapisu(BaseModel):
    zapisane: int
    pominiete: list[str] = []  # wątki, których nie dało się zapisać (zostaje ich wcześniejsza wersja)
    komunikat: str | None = None
    wersje: dict[str, str] = {}  # nowe wersje zapisanych wątków
    nowsze: list[str] = []  # wątki zmienione w międzyczasie gdzie indziej: nie zapisane, trzeba je najpierw połączyć
    inna_epoka: bool = False  # nic nie zapisane: Kamil wstał od nowa, wrócił do kopii albo dane usunięto


def zapisz(rozmowy: list[RozmowaZapis], epoka: str | None = None) -> WynikZapisu:
    """Zapisuje każdy wątek osobno: za długi albo ponad limit zostaje pominięty, reszta i tak się zapisuje."""
    from openkamil import epoka_rozmow, usuniete_wiadomosci

    w = WynikZapisu(zapisane=0)
    zmiany: list[tuple[str, dict[str, Any] | None, dict[str, Any]]] = []
    with _zapisujac() as s:
        if epoka is not None and epoka != epoka_rozmow.biezaca(s):
            w.inna_epoka = True
            return w
        ids = {r.id for r in rozmowy}
        istniejace = {x.id: x for x in s.scalars(select(RozmowaAplikacji).where(RozmowaAplikacji.id.in_(ids)))}
        ile = s.scalar(select(func.count()).select_from(RozmowaAplikacji)) or 0
        for r in {r.id: r for r in rozmowy}.values():
            stary, dane = istniejace.get(r.id), r.dane
            obecna = _wersja(stary.zmieniono) if stary is not None else None
            if "wersja" in r.model_fields_set and stary is not None and r.wersja != obecna:
                w.nowsze.append(r.id)
                continue
            if "msgs" not in dane:
                if stary is None:  # sama zmiana pól wątku, którego już nie ma
                    w.nowsze.append(r.id)
                    continue
                dane = {k: v for k, v in {**(_z_tekstu(stary.dane) or {}), **dane}.items() if v is not None}
            if stary is not None:
                dane = _do_zapisu(_z_tekstu(stary.dane) or {}, dane)
            tekst = _tekst(dane)
            if len(tekst) > MAKS_ROZMOWA:
                w.pominiete.append(r.id)
                w.komunikat = ZA_DLUGA
                continue
            if stary is None and ile >= MAKS_ROZMOW:
                w.pominiete.append(r.id)
                w.komunikat = ZA_DUZO.format(n=ile)
                continue
            zmiany.append((r.id, (_z_tekstu(stary.dane) or {}) if stary is not None else None, dane))
            teraz = _nowa_wersja(stary.zmieniono if stary is not None else None)
            if stary is not None:
                stary.dane, stary.zmieniono = tekst, teraz
            else:
                s.add(RozmowaAplikacji(id=r.id, dane=tekst, utworzono=_powstala(dane, teraz), zmieniono=teraz))
                ile += 1
            w.zapisane += 1
            w.wersje[r.id] = _wersja(teraz)
    for z in zmiany:
        usuniete_wiadomosci.po_zapisie(*z)
    return w


def usuniete(id_: str | None) -> set[int]:
    """Numery wiadomości skasowanych w tej rozmowie: ich treść nie idzie do AI, nawet gdy przysłał ją telefon."""
    from openkamil import usuniete_wiadomosci

    if not id_:
        return set()
    try:
        with sesja() as s:
            x = s.get(RozmowaAplikacji, id_)
            return usuniete_wiadomosci.numery(_z_tekstu(x.dane)) if x is not None else set()
    except SQLAlchemyError:  # okno samo nie wysyła skasowanych, więc zlecenie idzie dalej
        log.warning("nie odczytano, które wiadomości skasowano", exc_info=True)
        return set()


# ---------- to, co do rozmowy dopisuje sam serwer ----------


def _pracuje(m: object) -> bool:
    return isinstance(m, dict) and m.get("kto") == "pracuje"


def miejsce_na_odpowiedz(watek: object) -> int | None:
    """Id wiadomości „Kamil pracuje…” w rozmowie przysłanej z telefonu; None, gdy telefon jej nie przysłał."""
    msgs = watek.get("msgs") if isinstance(watek, dict) else None
    if not isinstance(msgs, list) or len(msgs) > 10 or len(_tekst(watek)) > MAKS_ZLECENIE:
        return None
    ids = [m["id"] for m in msgs if _pracuje(m) and type(m.get("id")) is int]
    return ids[-1] if ids else None


def dopisz_zlecenie(id_: str, watek: dict[str, Any]) -> None:
    """Zlecenie z telefonu w rozmowie na komputerze: nowe wiadomości do istniejącego wątku albo cały nowy wątek."""
    if not _ID.match(id_):
        raise ValueError("nieprawidłowe id rozmowy")
    nowe = [m for m in watek["msgs"] if isinstance(m, dict)]
    with _zapisujac() as s:
        x = s.get(RozmowaAplikacji, id_)
        if x is None:
            teraz = _nowa_wersja()
            dane = {k: v for k, v in watek.items() if k not in ("kolejka", "pilot")}
            dane |= {"id": id_, "status": "w-toku", "msgs": nowe}
            s.add(RozmowaAplikacji(id=id_, dane=_tekst(dane), utworzono=_powstala(dane, teraz), zmieniono=teraz))
            return
        dane = _z_tekstu(x.dane) or {}
        msgs = dane.get("msgs") if isinstance(dane.get("msgs"), list) else []
        znane = {m.get("id") for m in msgs if isinstance(m, dict)}
        dane["msgs"] = [*msgs, *(m for m in nowe if m.get("id") not in znane)]
        dane["status"] = "w-toku"
        x.dane, x.zmieniono = _tekst(dane), _nowa_wersja(x.zmieniono)


def wiadomosci(id_: str) -> list[dict[str, Any]]:
    """Zapisane wiadomości rozmowy, od najstarszej. Pusta lista: nie ma jej."""
    with sesja() as s:
        x = s.get(RozmowaAplikacji, id_)
        msgs = ((_z_tekstu(x.dane) if x is not None else None) or {}).get("msgs")
    return [m for m in msgs if isinstance(m, dict)] if isinstance(msgs, list) else []


def w_zapisie(s: Session, id_: str) -> tuple[list[dict[str, Any]], set[int]]:
    """Wiadomości rozmowy i numery skasowanych, czytane w trwającym `_zapisujac`."""
    from openkamil import usuniete_wiadomosci

    x = s.get(RozmowaAplikacji, id_)
    dane = (_z_tekstu(x.dane) if x is not None else None) or {}
    msgs = dane.get("msgs")
    lista = [m for m in msgs if isinstance(m, dict)] if isinstance(msgs, list) else []
    return lista, usuniete_wiadomosci.numery(dane)


def dopisz_w_zapisie(s: Session, id_: str, wiadomosc: dict[str, Any]) -> None:
    """„Kamil pracuje…” na końcu rozmowy, w tym samym zapisie co zlecenie w kolejce."""
    x = s.get(RozmowaAplikacji, id_)
    dane = _z_tekstu(x.dane) or {}
    dane["msgs"], dane["status"] = [*(dane.get("msgs") or []), wiadomosc], "w-toku"
    x.dane, x.zmieniono = _tekst(dane), _nowa_wersja(x.zmieniono)


def wstaw_przed_praca(id_: str, wiadomosc: dict[str, Any]) -> bool:
    """Wiadomość osoby nad „Kamil pracuje…”: wynik, który z niej skorzysta, stanie pod nią. Okno i telefon łączą
    wątek po numerach wiadomości, w kolejności stąd. False: nie ma rozmowy."""
    with _zapisujac() as s:
        x = s.get(RozmowaAplikacji, id_)
        dane = _z_tekstu(x.dane) if x is not None else None
        if dane is None or not isinstance(msgs := dane.get("msgs"), list):
            return False
        gdzie = next((i for i in range(len(msgs) - 1, -1, -1) if _pracuje(msgs[i])), len(msgs))
        dane["msgs"] = [*msgs[:gdzie], wiadomosc, *msgs[gdzie:]]
        x.dane, x.zmieniono = _tekst(dane), _nowa_wersja(x.zmieniono)
    return True


def odpowiedz_w_trakcie(id_: str, numer: int, tekst: str, pliki: tuple[Path, ...]) -> tuple[bool, bool]:
    """„Pokaż” i pytanie obok w oknie i na telefonie: osobna wiadomość Kamila nad „Kamil pracuje…”, z tym, co już jest.
    Zwraca (czy wiadomość jest w rozmowie, czy są w niej wszystkie pliki)."""
    from openkamil import pliki_zlecen

    opisy = [o for p in pliki if (o := pliki_zlecen.opis(p))]
    m: dict[str, Any] = {"id": numer, "kto": "kamil", "tekst": tekst}
    if opisy:
        m["pliki"] = opisy
    return wstaw_przed_praca(id_, m), len(opisy) == len(pliki)


_BEZ_PRZEBIEGU = {"kroki": [], "sekundy": 0, "model": None, "wysilek": None}  # zatrzymane, zanim Kamil zaczął


def wiadomosc_wyniku(odpowiedz: int, w: WynikZlecenia, zadanie: str, uwagi: str = "") -> dict[str, Any]:
    """Odpowiedź Kamila jako wiadomość rozmowy, w tym samym kształcie, w jakim zapisuje ją okno (Aplikacja.tsx)."""
    m: dict[str, Any] = {
        "id": odpowiedz,
        "kto": "kamil",
        "tekst": f"{w.tekst}\n\n{uwagi}" if uwagi else w.tekst,
        "polacz": w.polacz_ponownie,
        "czekaNaKonto": w.czeka_na_konto,
        "poczta": ({"zadanie": zadanie} if w.poczta_przegladarka else True) if w.polacz_poczte else None,
        "szkice": [x.id for x in w.szkice],
        "pliki": [x.model_dump() for x in w.pliki],
        "pamiec": [x.model_dump() for x in w.pamiec],
        "prosby": [x.model_dump() for x in w.prosby],
        "formularze": w.formularze,
        "zadania": w.zadania,
        "przebieg": {**(w.przebieg.model_dump() if w.przebieg else _BEZ_PRZEBIEGU), "zatrzymane": w.zatrzymane}
        if w.przebieg or w.zatrzymane
        else None,
        "dokoncz": not w.ok and not w.zatrzymane,
    }
    return {k: v for k, v in m.items() if k in ("id", "kto", "tekst") or v}


def wpisz_wynik(
    id_: str, odpowiedz: int, w: WynikZlecenia, zadanie: str, uwagi: str = "", *, na_koniec: bool = False
) -> bool:
    """Odpowiedź Kamila w miejsce „Kamil pracuje…”. False: rozmowy albo tego miejsca już nie ma (usunięte, zapisane).
    `na_koniec`: praca wróciła po przerwie, więc wynik idzie pod wiadomości, które przyszły w międzyczasie."""
    with _zapisujac() as s:
        x = s.get(RozmowaAplikacji, id_)
        dane = _z_tekstu(x.dane) if x is not None else None
        msgs = dane.get("msgs") if dane else None
        if not isinstance(msgs, list) or not any(_pracuje(m) and m.get("id") == odpowiedz for m in msgs):
            return False
        nowa = wiadomosc_wyniku(odpowiedz, w, zadanie, uwagi)
        dane["msgs"] = [nowa if _pracuje(m) and m.get("id") == odpowiedz else m for m in msgs]
        if na_koniec:
            dane["msgs"] = [*(m for m in dane["msgs"] if m is not nowa), nowa]
        if not any(_pracuje(m) for m in dane["msgs"]):
            dane["status"] = "gotowe" if w.ok and not (w.szkice or w.prosby or w.formularze) else "czeka"
        x.dane, x.zmieniono = _tekst(dane), _nowa_wersja(x.zmieniono)
    return True


def wyciszona(id_: str) -> bool:
    """„Wycisz” z menu rozmowy: bez powiadomień z tej rozmowy."""
    with sesja() as s:
        x = s.get(RozmowaAplikacji, id_)
        return bool(((_z_tekstu(x.dane) if x is not None else None) or {}).get("wyciszone"))


def usun(id_: str) -> bool:
    from openkamil import epoka_rozmow, historia_pracy, karty_po_restarcie, slowa_rozmow, zlecenia_okna

    with _zapisujac() as s:
        slowa_rozmow.usun(s, id_)
        wersja = s.scalar(select(RozmowaAplikacji.zmieniono).where(RozmowaAplikacji.id == id_))
        ok = bool(s.execute(delete(RozmowaAplikacji).where(RozmowaAplikacji.id == id_)).rowcount)
        if ok:
            _usuniete.add(id_)
            if wersja is not None:
                epoka_rozmow.po_usunieciu(s, wersja_liczba(wersja))
                s.info[_ZEBRANE].append(Zmiana(id_, _wersja(wersja), None))
    karty_po_restarcie.zapomnij_rozmowe(id_)
    historia_pracy.zapomnij(historia_pracy.z_okna(id_))
    if ok:
        zlecenia_okna.porzuc(id_)
    return ok


@contextmanager
def usuwanie_wszystkich() -> Iterator[Session]:
    """„Usuń moje dane” (dane_osoby.py): zapis z okna albo telefonu nie wejdzie między skasowanie rozmów a nową epokę."""
    from openkamil import epoka_rozmow

    with _zapisujac() as s:
        ostatnia = s.scalar(select(func.max(RozmowaAplikacji.zmieniono)))
        yield s
        epoka_rozmow.wyczysc(s, wersja_liczba(_nowa_wersja(ostatnia)))
        s.info[_ZEBRANE].append(_WSZYSTKO)


_usuniete: set[str] = set()  # od startu aplikacji: Kamil mógł jeszcze pracować w tej rozmowie


def usunieta(id_: str) -> bool:
    """Człowiek usunął tę rozmowę i nie wróciła (telefon mógł ją zapisać od nowa)."""
    if id_ not in _usuniete:
        return False
    with sesja() as s:
        return s.get(RozmowaAplikacji, id_) is None


@router.get("", response_model=list[RozmowaApi])
def odczyt():
    """Rozmowy z listy w aplikacji, także te sprzed zamknięcia okna, restartu i aktualizacji."""
    return [RozmowaApi(**r) for r in lista()]


@router.get("/spis", response_model=Spis)
def spis_rozmow(
    stan: str = Query("", max_length=80),
    ile: int = Query(MAKS_ROZMOW, ge=1, le=MAKS_ROZMOW),
    epoka: str | None = Query(None, max_length=32),
    widziane: int = Query(0, ge=0),
):
    """Co jest na liście i w jakiej wersji. Okno i telefon pytają co kilka sekund i pobierają tylko zmienione wątki."""
    return spis(stan, ile, epoka, widziane)


class Czekanie(BaseModel):
    nr: str = Field(description="podany w następnym pytaniu; inny niż poprzednio: coś się zmieniło, pora na /spis")


@router.get("/czekaj", response_model=Czekanie)
async def czekaj_na_zmiane(od: str = Query("", max_length=32)):
    """Dla okna na tym komputerze: odpowiada w chwili, gdy zmieni się któraś rozmowa, a bez zmian po 25 sekundach."""
    return Czekanie(nr=await zmiany.czekaj(od))


@router.get("/tresc", response_model=Tresc)
def tresc_rozmow(id: Annotated[list[str], Query(min_length=1, max_length=MAKS_NA_RAZ)]):  # noqa: A002
    return tresc(id)


@router.post("", response_model=WynikZapisu)
def zapis(z: Zapis):
    return zapisz(z.rozmowy, z.epoka)


@router.delete("/{id_}")
def usuniecie(id_: str):
    return {"ok": usun(id_)}
