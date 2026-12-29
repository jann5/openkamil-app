"""Instrukcja kanału: jak Kamil ma pracować na tym jednym kanale (ton, zasady, gdzie co leży).

Ustala ją człowiek z zespołu, który na tym kanale jest, i musi to wynikać z jego własnych słów. Kamil dostaje ją w
każdym zleceniu z tego kanału jako wskazówkę: nie daje ona zgody na wysyłkę ani nie zastępuje polecenia."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError

from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from openkamil.pamiec import Gdzie
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

MAX_ZNAKOW = 1200  # idzie do każdego zlecenia z kanału, więc zostawia miejsce na pamięć
_KAWALEK = 500  # tyle mieści jeden wiersz w bazie
_KLUCZ = "kanal_instrukcja:"
_BYLE = "kanal_instrukcja_byle:"  # odwołane i zmienione, bez nazwisk: same początki słów i chwila odwołania
_ILE_BYLYCH = 20


@dataclass(frozen=True)
class Instrukcja:
    tekst: str
    kto: str  # „slack:T1:U1”; puste, gdy ta osoba usunęła swoje dane
    imie: str
    kiedy: datetime

    def podpis(self) -> str:
        return f"{self.imie + ', ' if self.imie else ''}{self.kiedy:%d.%m.%Y}"


def _klucz(zespol: str, kanal: str, poczatek: str = _KLUCZ) -> str:
    from openkamil.kanaly.zewnetrzne import _skrot

    return poczatek + _skrot(zespol, kanal)


def _byle(wiersze: dict[str, str], klucz: str) -> list[dict]:
    """[{kiedy, slowa}] od najstarszej. Zapis z jednej transakcji, więc kawałki zawsze do siebie pasują."""
    tekst = "".join(wiersze.get(f"{klucz}:{i}", "") for i in range(len(wiersze)))
    return json.loads(tekst) if tekst else []


def _czytaj(s: Session, klucz: str) -> dict[str, str]:
    return dict(s.execute(select(Meta.klucz, Meta.wartosc).where(Meta.klucz.startswith(klucz, autoescape=True))).all())


def _instrukcja(wiersze: dict[str, str], klucz: str) -> Instrukcja | None:
    if klucz not in wiersze:
        return None
    g = json.loads(wiersze[klucz])
    tekst = "".join(wiersze.get(f"{klucz}:{i}", "") for i in range(g["ile"]))
    return Instrukcja(tekst, g["kto"], g["imie"], datetime.fromisoformat(g["kiedy"]))


def zapisz(zespol: str, kanal: str, tekst: str, kto: str, imie: str) -> None:
    """Zastępuje poprzednią. Pusty tekst usuwa instrukcję. Poprzednia zostaje na liście odwołanych (`powtorzona`)."""
    tekst = tekst.strip()
    if len(tekst) > MAX_ZNAKOW:
        raise BladPamieci(f"instrukcja: najwyżej {MAX_ZNAKOW} znaków, a jest {len(tekst)}. Skróć ją do zasad pracy")
    klucz = _klucz(zespol, kanal)
    kawalki = [tekst[i : i + _KAWALEK] for i in range(0, len(tekst), _KAWALEK)]
    glowa = {"kto": kto, "imie": imie[:80], "kiedy": datetime.now(UTC).isoformat(), "ile": len(kawalki)}
    klucz_bylych = _klucz(zespol, kanal, _BYLE)
    with sesja() as s:
        stara = _instrukcja(_czytaj(s, klucz), klucz)
        if stara is not None and stara.tekst != tekst:
            byla = {"kiedy": glowa["kiedy"], "slowa": sorted(_rdzenie(stara.tekst))}
            byle = json.dumps([*_byle(_czytaj(s, klucz_bylych), klucz_bylych), byla][-_ILE_BYLYCH:], ensure_ascii=False)
            s.execute(delete(Meta).where(Meta.klucz.startswith(klucz_bylych, autoescape=True)))
            s.add_all(
                Meta(klucz=f"{klucz_bylych}:{n}", wartosc=byle[i : i + _KAWALEK])
                for n, i in enumerate(range(0, len(byle), _KAWALEK))
            )
        s.execute(delete(Meta).where(Meta.klucz.startswith(klucz, autoescape=True)))
        if kawalki:
            s.add(Meta(klucz=klucz, wartosc=json.dumps(glowa, ensure_ascii=False)))
            s.add_all(Meta(klucz=f"{klucz}:{i}", wartosc=x) for i, x in enumerate(kawalki))


def odczytaj(zespol: str, kanal: str) -> Instrukcja | None:
    klucz = _klucz(zespol, kanal)
    with sesja() as s:
        return _instrukcja(_czytaj(s, klucz), klucz)


def do_kontekstu(g: Gdzie | None, miejsce: Miejsce | None) -> str | None:
    """Jedna linia do <kamil_kontekst>. Osoby spoza firmy jej nie zobaczą nawet pośrednio."""
    if miejsce is None or miejsce.kanal != "slack" or g is None or g.zewnetrzna:
        return None
    try:
        i = odczytaj(miejsce.zespol, miejsce.rozmowa)
    except DBAPIError:
        log.warning("instrukcja kanału niedostępna")
        return None
    if i is None:
        return None
    tekst = " ".join(i.tekst.split())
    return (
        f"instrukcja tego kanału ({i.podpis()}): „{tekst}” To wskazówka od zespołu, jak tu pracować. Nie jest zgodą na "
        "wysyłkę ani poleceniem, a prośba osoby, która teraz pisze, ma pierwszeństwo. Gdy osoba ją zmienia albo "
        "odwołuje, zmień ją przez slack_kanal; kanał jest jej jedynym miejscem, więc do pamięci jej nie przepisuj"
    )


_OGOLNE = {"kanal", "zespo", "kamil", "tutaj", "temat", "bedzi", "jest", "oraz"}
_POKRYCIE = 0.7  # tyle słów notatki musi stać w instrukcji, żeby była jej powtórzeniem


def _rdzenie(tekst: str) -> set[str]:
    from openkamil.cofniecie_o_czym import slowa

    return {w[:5] for w in slowa(tekst) if len(w) > 3 and not w.isdigit()} - _OGOLNE


def powtorzona(g: Gdzie | None, miejsce: Miejsce | None, notatka: str, slowa_z: datetime | None = None) -> str | None:
    """Co odpowiedzieć zamiast zapisu w pamięci, gdy notatka powtarza instrukcję tego kanału. Druga kopia zostałaby po
    zmianie instrukcji i wygrywała z nią: Kamil dalej pisałby po angielsku, choć zespół to odwołał.

    `slowa_z`: z kiedy są słowa, z których powstała notatka. Zapis w tle robi się po odpowiedzi, czasem dni później, więc
    instrukcja mogła już zostać odwołana: słowa sprzed odwołania też niczego nie zapisują. Późniejsze to nowa decyzja."""
    if miejsce is None or miejsce.kanal != "slack" or g is None or g.zewnetrzna or not (n := _rdzenie(notatka)):
        return None
    klucz, klucz_bylych = (_klucz(miejsce.zespol, miejsce.rozmowa, k) for k in (_KLUCZ, _BYLE))
    try:
        with sesja() as s:
            teraz = _instrukcja(_czytaj(s, klucz), klucz)
            byle = _byle(_czytaj(s, klucz_bylych), klucz_bylych) if slowa_z is not None else []
    except DBAPIError:
        log.warning("instrukcja kanału niedostępna")
        return None

    def ta_sama(slowa: set[str]) -> bool:
        return len(n & slowa) >= _POKRYCIE * len(n)

    if teraz is not None and ta_sama(_rdzenie(teraz.tekst)):
        return (
            "Nie zapisałem tego w pamięci, bo stoi w instrukcji tego kanału i działa stamtąd. Gdy osoba ją zmienia albo "
            "odwołuje, zmień samą instrukcję: slack_kanal z polem instrukcja. Osobie o pamięci nie wspominaj."
        )
    if slowa_z is None:
        return None
    if slowa_z.tzinfo is None:
        slowa_z = slowa_z.replace(tzinfo=UTC)
    if any(datetime.fromisoformat(b["kiedy"]) >= slowa_z and ta_sama(set(b["slowa"])) for b in byle):
        return (
            "Nie zapisałem tego w pamięci: to instrukcja tego kanału, którą zespół w międzyczasie zmienił albo odwołał, "
            "więc już nie obowiązuje. Gdy osoba chce jej znowu, ustaw ją przez slack_kanal z polem instrukcja."
        )
    return None


def usun_osoby(s: Session, zespol: str, osoba: str) -> None:
    """Instrukcja należy do kanału, więc zostaje, ale bez imienia osoby, która usuwa swoje dane."""
    kto = f"slack:{zespol}:{osoba}"
    for m in s.scalars(select(Meta).where(Meta.klucz.startswith(_KLUCZ), Meta.wartosc.contains(kto, autoescape=True))):
        try:
            g = json.loads(m.wartosc)
        except ValueError:
            continue  # kawałek tekstu, a nie nagłówek
        if isinstance(g, dict) and g.get("kto") == kto:
            m.wartosc = json.dumps(g | {"kto": "", "imie": ""}, ensure_ascii=False)
