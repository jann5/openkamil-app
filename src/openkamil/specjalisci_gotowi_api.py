"""API specjalistów w aplikacji (ekran „Umiejętności”): gotowe role i ci, których założyła firma. Włączenie, zlecenia na
próbę, podgląd, wyłączenie i powrót. Zmienia się ich zwykłym zdaniem w rozmowie."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from openkamil import specjalisci
from openkamil import specjalisci_gotowi as sg
from openkamil.ai.api import tylko_lokalnie
from openkamil.pamiec import BladPamieci
from openkamil.pamiec_api import _blad, _ja, z_okna
from openkamil.specjalisci import Widok
from openkamil.specjalisci_gotowi_tresc import WZORY, Wzor

router = APIRouter(prefix="/ai", tags=["specjaliści"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])
Jezyk = Annotated[str, Header(alias="Accept-Language")]


class ProbaApi(BaseModel):
    nazwa: str
    wynik: str
    polecenie: str


class GotowySpecjalista(BaseModel):
    klucz: str  # gotowa rola albo „wlasny-12”
    nazwa: str  # po włączeniu taka, jaką nadała firma
    opis: str
    wlaczony: bool
    wspolny: bool = True  # False: widzi go tylko właściciel
    instrukcja: str = ""  # puste, dopóki nikt go nie włączył
    wiedza: list[str] = []
    proby: list[ProbaApi] = []  # tylko z gotowej roli
    wroci_do: datetime | None = None  # wyłączony: do kiedy „Włącz” przywróci go z tym, co miał


class ListaSpecjalistow(BaseModel):
    specjalisci: list[GotowySpecjalista]
    poczta: bool


class Prowadzacy(BaseModel):
    nazwa: str | None  # None: zwykły Kamil


def _pokaz(klucz: str, x: Widok | None, en: bool, poczta: bool, *, dziala: bool = True) -> GotowySpecjalista:
    w: Wzor | None = WZORY.get(klucz)
    if x is None:
        t = w.tresc(en)
        return GotowySpecjalista(klucz=klucz, nazwa=t.nazwa, opis=t.opis, wlaczony=False)
    proby = sg.proby(x, w, en=en, z_poczta=poczta) if w and dziala else ()
    return GotowySpecjalista(
        klucz=klucz,
        nazwa=x.nazwa,
        opis=x.rola or (w.tresc(en).opis if w else ""),
        wlaczony=dziala,
        wspolny=x.zakres != "osoba",
        instrukcja=x.instrukcja,
        wiedza=list(x.wiedza),
        wroci_do=None if dziala else x.wroci_do,
        proby=[ProbaApi(nazwa=z.nazwa, wynik=z.wynik, polecenie=z.polecenie) for z in proby],
    )


def _nie_ma() -> HTTPException:
    return HTTPException(404, "Nie ma takiego specjalisty.")


@router.get("/specjalisci/gotowi")
def gotowi(accept_language: Jezyk = "") -> ListaSpecjalistow:
    g, en, poczta = _ja()[0], accept_language == "en", sg.poczta()
    obecni = sg.obecni(g)
    wroca, wylaczeni = sg.do_przywrocenia(g, wlasciciel=True)
    role = [_pokaz(k, obecni.get(k) or wroca.get(k), en, poczta, dziala=k in obecni) for k in WZORY]
    wlasni = [_pokaz(f"{sg.WLASNY}{x.id}", x, en, poczta) for x in sg.wlasni(g)]
    dawni = [_pokaz(f"{sg.WLASNY}{x.id}", x, en, poczta, dziala=False) for x in wylaczeni]
    return ListaSpecjalistow(specjalisci=[*wlasni, *role, *dawni], poczta=poczta)


@router.get("/specjalisci/prowadzi")
def prowadzi(rozmowa: Annotated[str, Query(min_length=1, max_length=64)]) -> Prowadzacy:
    """Kto prowadzi rozmowę z okna. Wyłączony specjalista już jej nie prowadzi, tak samo jak przy pracy."""
    id_ = specjalisci.prowadzi(specjalisci.klucz_watku(None, rozmowa))
    x = next((x for x in specjalisci.widoczni(_ja()[0]) if x.id == id_), None) if id_ else None
    return Prowadzacy(nazwa=x.nazwa if x else None)


@router.post("/specjalisci/gotowi/{klucz}")
def wlacz(klucz: str, accept_language: Jezyk = "") -> GotowySpecjalista:
    """Włącza gotową rolę dla całego zespołu albo przywraca wyłączonego. Kto już działa, zostaje bez zmian."""
    g, en = _ja()[0], accept_language == "en"
    try:
        if (w := WZORY.get(klucz)) is not None:
            x, _ = sg.wlacz(g, None, w, en=en, wspolny=False, wlasciciel=True)
        elif (x := sg.wlacz_wlasnego(g, klucz)) is None:
            raise _nie_ma()
    except BladPamieci as e:
        raise _blad(e) from None
    return _pokaz(sg.klucz(g, x), x, en, sg.poczta())


@router.delete("/specjalisci/gotowi/{klucz}")
def wylacz(klucz: str, accept_language: Jezyk = "") -> GotowySpecjalista:
    """Wyłącza dla wszystkich, którzy go widzą. Ten sam adres z POST przywraca go z tym, co miał."""
    g, en = _ja()[0], accept_language == "en"
    try:
        x = sg.wylacz(g, klucz)
    except BladPamieci as e:
        raise _blad(e) from None
    if x is None and klucz not in WZORY:
        raise _nie_ma()
    return _pokaz(klucz, x, en, False, dziala=False)
