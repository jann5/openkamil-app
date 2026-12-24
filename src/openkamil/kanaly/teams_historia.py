"""Historia rozmów Teams w bazie: wątek, tło kanału, szukanie i nazwy miejsc przetrwają restart.

Bez Microsoft Graph bot nie czyta starszych wiadomości z Teams. Ma tylko to, co Teams mu przysłał: na kanałach i w
czatach grupowych każdą wiadomość (uprawnienia RSC z manifestu), w rozmowie prywatnej wiadomości do Kamila. To
zapisujemy tutaj: treść, autora, nazwy plików (bez adresów do pobrania), edycje i usunięcia. To surowy zapis, więc
wygasa po `przechowuj_rozmowy_dni` dniach (to samo ustawienie co dziennik rozmów; 0 wyłącza wygasanie), a jedna
rozmowa trzyma najwyżej `MAX_W_ROZMOWIE` wiadomości.

Dostęp: osoba widzi rozmowę, w której pracuje, i inne rozmowy tej organizacji, w których sama pisała (kanał, czat
grupowy, jej rozmowa prywatna z Kamilem). Bez Graph nie znamy list członków, więc „pisała tam” to dowód, że tam jest.
Cudzych rozmów prywatnych nie widać nigdy: pisze w nich tylko ich właściciel.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import MiejsceTeams, WiadomoscTeams
from openkamil.rozmowa.model import Wpis
from openkamil.wspolne import normalizuj

log = logging.getLogger(__name__)

MAX_W_ROZMOWIE = 3000
SPRZATANIE_S = 600  # wygasłe wiadomości usuwamy najwyżej co tyle sekund
MAX_TEKST = 8000
KANAL, CZAT, PRYWATNA, ZESPOL = "channel", "groupChat", "personal", "team"
_PRZEDROSTEK_ZESPOLU = "team:"

_blokada = threading.Lock()
_sprzatano = 0.0


def pamiec_dni() -> int:
    """Ile dni trzymamy historię Teams; 0: bez wygasania (jak dziennik rozmów w przechowywanie.py)."""
    return max(0, int(ustawienia().przechowuj_rozmowy_dni))


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)  # SQLite oddaje czas bez strefy


def kod(rozmowa: str) -> str:
    """Krótki, stały znak rozmowy do wskazania jej w narzędziu („k3f9a1”), gdy nazwy nie znamy."""
    return "k" + hashlib.sha256(rozmowa.encode()).hexdigest()[:5]


@dataclass(frozen=True)
class Zapis:
    rozmowa: str
    watek: str
    wiadomosc: str
    autor: str
    imie: str | None
    tekst: str
    pliki: tuple[str, ...]
    czas: datetime
    edytowana: bool = False
    usunieta: bool = False

    def wpis(self) -> Wpis:
        tekst = self.tekst
        if self.pliki and not self.usunieta:
            tekst = (tekst + "\n" if tekst else "") + "[pliki: " + ", ".join(self.pliki) + "]"
        return Wpis(self.wiadomosc, self.autor, tekst, edytowana=self.edytowana, usunieta=self.usunieta)


@dataclass(frozen=True)
class Miejsce:
    """Rozmowa w Teams po ludzku: kanał zespołu, czat grupowy albo rozmowa prywatna z Kamilem."""

    rozmowa: str
    rodzaj: str
    nazwa: str | None
    ostatnio: datetime

    @property
    def kod(self) -> str:
        return kod(self.rozmowa)

    def opis(self, osoby: tuple[str, ...] = ()) -> str:
        if self.rodzaj == KANAL:
            return f"kanał {self.nazwa}" if self.nazwa else "kanał (Teams nie podał nazwy)"
        if self.rodzaj == CZAT:
            if self.nazwa:
                return f"czat grupowy {self.nazwa}"
            return "czat grupowy" + (f" z: {', '.join(osoby)}" if osoby else "")
        return "rozmowa prywatna z Kamilem" + (f" ({osoby[0]})" if osoby else "")


def _z_wiersza(w: WiadomoscTeams) -> Zapis:
    try:
        pliki = tuple(str(n) for n in json.loads(w.pliki or "[]"))
    except ValueError:
        pliki = ()
    return Zapis(
        w.rozmowa, w.watek, w.wiadomosc, w.autor, w.imie, w.tekst or "", pliki, _utc(w.czas), w.edytowana, w.usunieta
    )


# --- zapis -------------------------------------------------------------------------------------------------------------
def zapisz(
    *,
    zespol: str,
    rozmowa: str,
    watek: str,
    wiadomosc: str,
    autor: str,
    imie: str | None,
    tekst: str,
    pliki: list[str] | tuple[str, ...] = (),
    rodzaj: str,
) -> None:
    """Nowa wiadomość. Powtórzona przez Teams (ta sama rozmowa i numer) zostaje jedna."""
    if not (tekst or pliki) or not rozmowa or not wiadomosc:
        return
    teraz = _teraz()
    try:
        with sesja() as s:
            s.add(
                WiadomoscTeams(
                    zespol=zespol[:64],
                    rozmowa=rozmowa[:255],
                    watek=(watek or wiadomosc)[:64],
                    wiadomosc=wiadomosc[:64],
                    autor=autor[:255],
                    imie=(imie or None) and imie[:80],
                    tekst=tekst[:MAX_TEKST],
                    pliki=json.dumps(list(pliki)[:20], ensure_ascii=False) if pliki else None,
                    czas=teraz,
                )
            )
    except IntegrityError:
        log.debug("teams: wiadomość już zapisana")
    oznacz_miejsce(rozmowa, zespol, rodzaj)
    _sprzatnij()


def zmien(rozmowa: str, wiadomosc: str, autor: str | None, tekst: str | None) -> None:
    """Edycja (`tekst`) albo usunięcie (`tekst` None). Autor, gdy Teams go podał, musi się zgadzać."""
    warunki = [WiadomoscTeams.rozmowa == rozmowa, WiadomoscTeams.wiadomosc == wiadomosc]
    if autor:
        warunki.append(WiadomoscTeams.autor == autor)
    zmiana = {"usunieta": True, "tekst": "", "pliki": None} if tekst is None else {"tekst": tekst, "edytowana": True}
    with sesja() as s:
        s.execute(update(WiadomoscTeams).where(*warunki).values(**zmiana))


def oznacz_miejsce(rozmowa: str, zespol: str, rodzaj: str, nazwa: str | None = None) -> None:
    """Rozmowa widziana teraz; `nazwa`, gdy Teams ją podał (instalacja, zmiana nazwy kanału)."""
    if not rozmowa:
        return
    teraz = _teraz()
    try:
        with sesja() as s:
            m = s.get(MiejsceTeams, rozmowa[:255])
            if m is None:
                s.add(
                    MiejsceTeams(
                        rozmowa=rozmowa[:255], zespol=zespol[:64], rodzaj=rodzaj[:16], nazwa=nazwa, ostatnio=teraz
                    )
                )
                return
            m.ostatnio = teraz
            if nazwa:
                m.nazwa = nazwa[:200]
    except IntegrityError:
        log.debug("teams: miejsce zapisane równolegle")


def nazwij_zespol(id_zespolu: str, zespol: str, nazwa: str) -> None:
    oznacz_miejsce(_PRZEDROSTEK_ZESPOLU + id_zespolu, zespol, ZESPOL, nazwa)


def _sprzatnij(teraz: float | None = None) -> None:
    global _sprzatano
    teraz = teraz or time.time()
    with _blokada:
        if teraz - _sprzatano < SPRZATANIE_S:
            return
        _sprzatano = teraz
    dni = pamiec_dni()
    try:
        with sesja() as s:
            if dni > 0:
                s.execute(delete(WiadomoscTeams).where(WiadomoscTeams.czas < _teraz() - timedelta(days=dni)))
            pelne = s.execute(
                select(WiadomoscTeams.rozmowa)
                .group_by(WiadomoscTeams.rozmowa)
                .having(func.count() > MAX_W_ROZMOWIE)
            ).scalars().all()  # fmt: skip
            for r in pelne:
                prog = s.execute(
                    select(WiadomoscTeams.id)
                    .where(WiadomoscTeams.rozmowa == r)
                    .order_by(WiadomoscTeams.id.desc())
                    .offset(MAX_W_ROZMOWIE)
                    .limit(1)
                ).scalar()
                if prog is not None:
                    s.execute(delete(WiadomoscTeams).where(WiadomoscTeams.rozmowa == r, WiadomoscTeams.id <= prog))
    except Exception:  # noqa: BLE001  (sprzątanie spróbuje przy następnej wiadomości)
        log.warning("teams: nie usunięto starej historii", exc_info=True)


def sprzatnij_teraz() -> None:
    """Dla testów i ręcznego sprzątania: bez czekania `SPRZATANIE_S`."""
    global _sprzatano
    with _blokada:
        _sprzatano = 0.0
    _sprzatnij()


# --- odczyt ------------------------------------------------------------------------------------------------------------
def rozmowa(rozmowa: str, *, od: datetime | None = None, watek: str | None = None, ile: int = 600) -> list[Zapis]:
    """Wiadomości rozmowy od najstarszej (najwyżej `ile` najnowszych)."""
    q = select(WiadomoscTeams).where(WiadomoscTeams.rozmowa == rozmowa)
    if od is not None:
        q = q.where(WiadomoscTeams.czas >= od)
    if watek is not None:
        q = q.where(WiadomoscTeams.watek == watek)
    with sesja() as s:
        wiersze = s.execute(q.order_by(WiadomoscTeams.id.desc()).limit(ile)).scalars().all()
        return [_z_wiersza(w) for w in reversed(wiersze)]


def miejsce(rozmowa: str) -> Miejsce | None:
    with sesja() as s:
        m = s.get(MiejsceTeams, rozmowa)
        return None if m is None else Miejsce(m.rozmowa, m.rodzaj, m.nazwa, _utc(m.ostatnio))


def osoby(rozmowa: str, ile: int = 6) -> tuple[str, ...]:
    """Imiona osób, które ostatnio pisały w rozmowie (do opisu czatu bez nazwy)."""
    with sesja() as s:
        wiersze = s.execute(
            select(WiadomoscTeams.imie, func.max(WiadomoscTeams.id).label("n"))
            .where(WiadomoscTeams.rozmowa == rozmowa, WiadomoscTeams.imie.is_not(None))
            .group_by(WiadomoscTeams.imie)
            .order_by(func.max(WiadomoscTeams.id).desc())
            .limit(ile)
        ).all()
    return tuple(w[0] for w in wiersze if w[0])


def miejsca_osoby(zespol: str, osoba: str) -> list[Miejsce]:
    """Rozmowy tej organizacji, w których osoba pisała (najnowsze najpierw), z nazwą zespołu przy kanale."""
    with sesja() as s:
        rozmowy = s.execute(
            select(WiadomoscTeams.rozmowa, func.max(WiadomoscTeams.czas))
            .where(WiadomoscTeams.zespol == zespol, WiadomoscTeams.autor == osoba)
            .group_by(WiadomoscTeams.rozmowa)
        ).all()
        if not rozmowy:
            return []
        ostatnio = {r: _utc(c) for r, c in rozmowy}
        znane = {
            m.rozmowa: m for m in s.execute(select(MiejsceTeams).where(MiejsceTeams.rozmowa.in_(ostatnio))).scalars()
        }
        wynik = []
        for r, czas in ostatnio.items():
            m = znane.get(r)
            wynik.append(Miejsce(r, m.rodzaj if m else CZAT, m.nazwa if m else None, czas))
    return sorted(wynik, key=lambda m: m.ostatnio, reverse=True)


def znajdz(miejsca: list[Miejsce], co: str) -> list[Miejsce]:
    """Miejsca pasujące do znaku („k3f9a1”), identyfikatora albo nazwy (bez wielkości liter i ogonków)."""
    co = (co or "").strip().lstrip("#").strip()
    if not co:
        return []
    dokladne = [m for m in miejsca if co in (m.kod, m.rozmowa)]
    if dokladne:
        return dokladne
    n = normalizuj(co)
    nazwane = [m for m in miejsca if m.nazwa and normalizuj(m.nazwa) == n]
    if nazwane:
        return nazwane
    return [m for m in miejsca if m.nazwa and n in normalizuj(m.nazwa)]


def nazwa_zespolu(id_zespolu: str) -> str | None:
    m = miejsce(_PRZEDROSTEK_ZESPOLU + id_zespolu)
    return m.nazwa if m else None


def ludzie(zespol: str) -> list[tuple[str, str]]:
    """(osoba, imię) z tej organizacji, które pisały do Kamila albo przy nim, najnowsze najpierw."""
    with sesja() as s:
        wiersze = s.execute(
            select(WiadomoscTeams.autor, WiadomoscTeams.imie, func.max(WiadomoscTeams.id))
            .where(WiadomoscTeams.zespol == zespol, WiadomoscTeams.imie.is_not(None))
            .group_by(WiadomoscTeams.autor, WiadomoscTeams.imie)
            .order_by(func.max(WiadomoscTeams.id).desc())
        ).all()
    wynik, widziane = [], set()
    for autor, imie, _ in wiersze:
        if autor not in widziane:
            widziane.add(autor)
            wynik.append((autor, imie))
    return wynik
