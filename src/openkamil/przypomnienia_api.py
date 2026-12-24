"""Pilnowanie terminów z listy (przypomnienia_listy.py) w oknie aplikacji: komu Kamil przypomina, ile kto ma zadań i do
kogo wiadomość nie doszła. Przypomina zegar stałych zadań; tu się to tylko ogląda.

Tak jak przy „Pytaniu do osób” (zbieranie_api.py) imiona i zadania widzi osoba, która o przypominanie poprosiła. Cudze
przypominanie pokazuje same liczby."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel

from openkamil import listy, tablica
from openkamil import przypomnienia_listy as pl
from openkamil.ai.api import tylko_lokalnie
from openkamil.db.modele import Rutyna
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rutyny.pora import Pora, strefa_tz
from openkamil.rutyny_api import NIE_MA
from openkamil.tablica import Koniec, Obraz
from openkamil.zbieranie_api import _wlasciciela

router = APIRouter(prefix="/ai/rutyny", tags=["rutyny"], dependencies=[Depends(tylko_lokalnie)])

Stan = Literal["wyslane", "wysyla", "nie_doszlo", "wylaczone", "nic"]


class PrzypominanyApi(BaseModel):
    imie: str
    ja: bool
    stan: Stan  # dzisiejsza wiadomość; „nic”: dziś nie było o czym pisać albo pora dopiero będzie
    zadan: int  # niezrobione zadania z terminem
    pilne: int  # z nich po terminie albo z bliskim terminem: o takich Kamil pisze
    powod: str | None = None  # dlaczego wiadomość nie doszła


class PrzypominanieApi(BaseModel):
    lista: str
    lista_id: int | None  # None: okno nie może otworzyć tej listy (zniknęła albo należy do zamkniętej rozmowy)
    powod: str | None  # dlaczego Kamil nie może przypominać z tej listy
    moje: bool
    wszystko: bool  # o całej liście tylko osobie, która prosiła
    tylko: bool  # tylko wybrane osoby, zadania pozostałych pominięte
    dni: int  # ile dni przed terminem zaczyna
    kolumny: list[str]
    osob: int
    osoby: list[PrzypominanyApi]  # puste przy cudzym przypominaniu
    bez_osoby: int  # zadania z terminem, które widzi tylko osoba, która prosiła
    obce: list[str]  # imiona z listy, których nie było na karcie zgody


def _powod(powod: str) -> str:
    from openkamil.kanaly import slack_przypomnienia

    return slack_przypomnienia.POWODY[powod]


def _obraz(r: Rutyna, z: pl.Zgoda) -> tuple[Obraz | None, str | None]:
    """(lista oczami zgody, dlaczego nie da się z niej przypominać): te same warunki co w zegarze."""
    try:
        o = tablica._tresc(pl._lista(r, z))[0]
        if not o.odhaczanie or not o.termin or not (o.osoba or z.wszystko):
            raise Koniec("kolumny")
    except Koniec as e:
        return None, _powod(e.powod)
    return o, None if z.osoby or z.wszystko else _powod("osoby")


@router.get("/{id_}/przypominanie", response_model=PrzypominanieApi)
def przypominanie(id_: Annotated[int, Path(ge=1)]):
    if (dane := pl._wczytaj(id_)) is None:
        raise HTTPException(404, NIE_MA)
    r, z, stan = dane
    moje = _wlasciciela(f"{r.kanal}:{r.zespol}:{z.pyta}")
    o, powod = _obraz(r, z)
    w_oknie = {w.id: w.nazwa for w in listy.moje(Gdzie(WLASCICIEL, None))}
    z_terminem = [p for p in o.otwarte if p.termin is not None] if o else []
    do = pl.do_kiedy(Pora.z_json(r.pora), tablica._teraz(), r.strefa, z.dni)
    pilne = {p.nr for p in pl.pilne(o, do)} if o else set()
    czyje = {p.nr: pl.czyje(p, z.osoby) for p in z_terminem}
    dzis = tablica._teraz().astimezone(strefa_tz(r.strefa)).date().isoformat()
    wyslane = stan["wyslane"] if stan["dzien"] == dzis else {}

    def osoba(x: pl.Osoba) -> PrzypominanyApi:
        jej = [p.nr for p in z_terminem if z.wszystko or x in czyje[p.nr][0]]
        ten = "wylaczone" if x.id in stan["cisza"] else (wyslane.get(x.id) or {}).get("stan", "nic")
        powod = (stan["klopoty"].get(x.id) or {}).get("powod")
        if powod and ten == "nic":  # wczoraj nie doszło i dziś jeszcze nie próbowaliśmy
            ten = "nie_doszlo"
        return PrzypominanyApi(
            imie=x.imie,
            ja=x.id == z.pyta,
            stan=ten,
            zadan=len(jej),
            pilne=len(pilne.intersection(jej)),
            powod=powod if ten == "nie_doszlo" else None,
        )

    osoby = z.osoby or ((pl.Osoba(z.pyta, "", ()),) if z.wszystko else ())
    reszta = [] if z.wszystko or z.tylko else [nr for nr, (znane, _) in czyje.items() if not znane]
    obce = [] if z.wszystko or z.tylko else [x for _, nieznane in czyje.values() for x in nieznane]
    nazwa = w_oknie.get(z.lista) or (o.lista if o and moje else "")
    return PrzypominanieApi(
        lista=nazwa,
        lista_id=z.lista if z.lista in w_oknie else None,
        powod=powod,
        moje=moje,
        wszystko=z.wszystko,
        tylko=z.tylko,
        dni=z.dni,
        kolumny=list(z.uklad.kolumny) if moje else [],
        osob=len(osoby),
        osoby=[osoba(x) for x in osoby] if moje else [],
        bez_osoby=len(reszta) if moje else 0,
        obce=[x for x in dict.fromkeys(obce) if pl.nazwa(x) not in z.pomin] if moje else [],
    )
