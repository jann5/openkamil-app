"""Własne wpisy Kamila w komunikatorach (narzędzia *_napisz): które to były, żeby dało się je poprawić albo usunąć.

Jeden wiersz Meta na wpis. Treść zapisujemy tylko do karty i do wyboru z listy, więc długa jest skrócona.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from openkamil import zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta

_KLUCZ = "wpis:"
_MIEJSCE = 512  # tyle mieści Meta.wartosc
_PAMIETAMY = timedelta(days=90)
_blokada = threading.Lock()


@dataclass(frozen=True)
class Wpis:
    nr: int
    kto: str  # kto o niego prosił
    komunikator: str  # slack, teams, telegram, discord
    zespol: str
    adres: str  # kanał albo rozmowa, w której stoi
    wiadomosc: str  # identyfikator wiadomości w komunikatorze
    nazwa: str  # „#social”, „Ania Nowak”
    osoba: bool  # wiadomość do osoby, nie wpis na kanale
    odbiorca: str  # klucz odbiorcy jak przy wysyłce (zgody.py)
    tresc: str
    kiedy: datetime
    caly: bool = True  # False: długi tekst poszedł w kilku wiadomościach, a znamy tylko pierwszą
    usuniety: bool = False
    skad: str = ""  # `skrot_rozmowy`, z której poszła prośba; puste: nie wiadomo (starsze wiersze)


def skrot_rozmowy(komunikator: str | None, rozmowa: str | None) -> str:
    """Krótki ślad rozmowy: identyfikatory z Teams są długie, a wiersz Meta ma mało miejsca."""
    if not komunikator or not rozmowa:
        return ""
    return hashlib.sha256(f"{komunikator}:{rozmowa}".encode()).hexdigest()[:16]


def _zapis(w: Wpis) -> str:
    pola = dataclasses.asdict(w)
    pola.pop("nr")
    pola["kiedy"] = w.kiedy.isoformat()
    while len(tekst := json.dumps(pola, ensure_ascii=False)) > _MIEJSCE and pola["tresc"]:
        pola["tresc"] = pola["tresc"][: max(0, len(pola["tresc"]) - (len(tekst) - _MIEJSCE) - 1)].rstrip() + "…"
        if pola["tresc"] == "…":
            pola["tresc"] = ""
    return tekst


def _z_wiersza(m: Meta) -> Wpis | None:
    try:
        pola = json.loads(m.wartosc)
        pola["kiedy"] = datetime.fromisoformat(pola["kiedy"])
        return Wpis(nr=int(m.klucz.removeprefix(_KLUCZ)), **pola)
    except (ValueError, TypeError, KeyError):
        return None


def _wiersze(s) -> list[Meta]:  # noqa: ANN001
    return list(s.scalars(select(Meta).where(Meta.klucz.like(f"{_KLUCZ}%"))))


def dodaj(**pola) -> Wpis:
    teraz = datetime.now(UTC)
    with _blokada, sesja() as s:
        numery = [0]
        for m in _wiersze(s):
            w = _z_wiersza(m)
            numery.append(w.nr if w else 0)
            if w is not None and teraz - w.kiedy > _PAMIETAMY:
                s.delete(m)
        w = Wpis(nr=max(numery) + 1, kiedy=teraz, **pola)
        s.add(Meta(klucz=f"{_KLUCZ}{w.nr}", wartosc=_zapis(w)))
    return w


def _ta_sama_osoba(a: str, b: str) -> bool:
    """Właściciel to jedna osoba, czy pisze ze Slacka, czy z aplikacji."""
    return a == b or (zgody._jest_wlascicielem(a) and zgody._jest_wlascicielem(b))


def moje(kto: str) -> list[Wpis]:
    """Wpisy tej osoby, które jeszcze wiszą; najnowsze pierwsze."""
    with sesja() as s:
        wpisy = [w for m in _wiersze(s) if (w := _z_wiersza(m)) is not None]
    return sorted((w for w in wpisy if not w.usuniety and _ta_sama_osoba(kto, w.kto)), key=lambda w: -w.nr)


def zmien(nr: int, **pola) -> None:
    with _blokada, sesja() as s:
        m = s.get(Meta, f"{_KLUCZ}{nr}")
        if m is not None and (w := _z_wiersza(m)) is not None:
            m.wartosc = _zapis(dataclasses.replace(w, **pola))


def usun_osob(s, osoby: set[str] | list[str]) -> None:  # noqa: ANN001
    """„Usuń moje dane”: w sesji kasowania."""
    for m in _wiersze(s):
        w = _z_wiersza(m)
        if w is None or w.kto in osoby:
            s.delete(m)
