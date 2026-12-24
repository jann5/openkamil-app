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
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from openkamil import dlugie
from openkamil.ai.api import tylko_lokalnie
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji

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


class Tresc(BaseModel):
    rozmowy: list[RozmowaZWersja]
    dalej: list[str] = Field(default=[], description="rozmowy, które nie zmieściły się w tej odpowiedzi")


class Zapis(BaseModel):
    rozmowy: list[RozmowaZapis] = Field(max_length=MAKS_NA_RAZ)


def _utc(d: datetime) -> datetime:
    return d.replace(tzinfo=UTC) if d.tzinfo is None else d.astimezone(UTC)  # SQLite oddaje czas bez strefy


def _wersja(d: datetime) -> str:
    return str((_utc(d) - datetime.fromtimestamp(0, UTC)) // timedelta(microseconds=1))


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
            wynik.append({"id": id_, "dane": d})
    return wynik


def spis(stan: str = "", ile: int = MAKS_ROZMOW) -> Spis:
    """Wersje wątków w kolejności z listy. Pytane co kilka sekund, więc najpierw sprawdzamy tanio, czy coś się ruszyło."""
    from openkamil.ai.api import rozmowy_w_toku

    w_toku = rozmowy_w_toku()
    with sesja() as s:
        razem, ostatnia = s.execute(select(func.count(), func.max(RozmowaAplikacji.zmieniono))).one()
        nowy = f"{razem}-{_wersja(ostatnia) if ostatnia else 0}-{zlib.crc32('|'.join(w_toku).encode())}-{ile}"
        if nowy == stan:
            return Spis(stan=nowy, bez_zmian=True, razem=razem)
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
    return w


class WynikZapisu(BaseModel):
    zapisane: int
    pominiete: list[str] = []  # wątki, których nie dało się zapisać (zostaje ich wcześniejsza wersja)
    komunikat: str | None = None
    wersje: dict[str, str] = {}  # nowe wersje zapisanych wątków
    nowsze: list[str] = []  # wątki zmienione w międzyczasie gdzie indziej: nie zapisane, trzeba je najpierw połączyć


def zapisz(rozmowy: list[RozmowaZapis]) -> WynikZapisu:
    """Zapisuje każdy wątek osobno: za długi albo ponad limit zostaje pominięty, reszta i tak się zapisuje."""
    from openkamil import usuniete_wiadomosci

    w = WynikZapisu(zapisane=0)
    zmiany: list[tuple[str, dict[str, Any] | None, dict[str, Any]]] = []
    with _zapis, sesja() as s:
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
    with _zapis, sesja() as s:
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
        "zadania": w.zadania,
        "przebieg": {**w.przebieg.model_dump(), "zatrzymane": w.zatrzymane} if w.przebieg else None,
        "dokoncz": not w.ok and not w.zatrzymane,
    }
    return {k: v for k, v in m.items() if k in ("id", "kto", "tekst") or v}


def wpisz_wynik(id_: str, odpowiedz: int, w: WynikZlecenia, zadanie: str, uwagi: str = "") -> bool:
    """Odpowiedź Kamila w miejsce „Kamil pracuje…”. False: rozmowy albo tego miejsca już nie ma (usunięte, zapisane)."""
    with _zapis, sesja() as s:
        x = s.get(RozmowaAplikacji, id_)
        dane = _z_tekstu(x.dane) if x is not None else None
        msgs = dane.get("msgs") if dane else None
        if not isinstance(msgs, list) or not any(_pracuje(m) and m.get("id") == odpowiedz for m in msgs):
            return False
        nowa = wiadomosc_wyniku(odpowiedz, w, zadanie, uwagi)
        dane["msgs"] = [nowa if _pracuje(m) and m.get("id") == odpowiedz else m for m in msgs]
        if not any(_pracuje(m) for m in dane["msgs"]):
            dane["status"] = "gotowe" if w.ok and not w.szkice and not w.prosby else "czeka"
        x.dane, x.zmieniono = _tekst(dane), _nowa_wersja(x.zmieniono)
    return True


def wyciszona(id_: str) -> bool:
    """„Wycisz” z menu rozmowy: bez powiadomień z tej rozmowy."""
    with sesja() as s:
        x = s.get(RozmowaAplikacji, id_)
        return bool(((_z_tekstu(x.dane) if x is not None else None) or {}).get("wyciszone"))


def usun(id_: str) -> bool:
    from openkamil import karty_po_restarcie

    with _zapis, sesja() as s:
        ok = bool(s.execute(delete(RozmowaAplikacji).where(RozmowaAplikacji.id == id_)).rowcount)
        if ok:
            _usuniete.add(id_)
    karty_po_restarcie.zapomnij_rozmowe(id_)
    return ok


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
):
    """Co jest na liście i w jakiej wersji. Okno i telefon pytają co kilka sekund i pobierają tylko zmienione wątki."""
    return spis(stan, ile)


@router.get("/tresc", response_model=Tresc)
def tresc_rozmow(id: Annotated[list[str], Query(min_length=1, max_length=MAKS_NA_RAZ)]):  # noqa: A002
    return tresc(id)


@router.post("", response_model=WynikZapisu)
def zapis(z: Zapis):
    return zapisz(z.rozmowy)


@router.delete("/{id_}")
def usuniecie(id_: str):
    return {"ok": usun(id_)}
