"""API ekranu „Panele”: liczby, wykresy i tabele, które Kamil ułożył na prośbę człowieka (panele.py).

Panel układa i zmienia Kamil w rozmowie. Tu człowiek na niego patrzy, przełącza okres i filtry, odświeża, pobiera
raport, usuwa i cofa. Nic z tego nie pyta modelu. Widać to samo, co Kamil widzi w zleceniu z okna aplikacji: panele
zespołu i prywatne panele właściciela.

Czemu dane nie są świeże, mówi `blad.rodzaj`: zdanie dla człowieka dobiera ekran, a tekst techniczny zostaje u Kamila.
"""

from __future__ import annotations

import base64
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from openkamil import listy, panele, panele_licz
from openkamil.ai.api import tylko_lokalnie
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.pamiec_api import AUTOR, z_okna

router = APIRouter(prefix="/ai/panele", tags=["panele"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])


class PanelApi(BaseModel):
    id: int
    nazwa: str
    dopisek: str
    zakres: Literal["osoba", "zespol"]
    klopot: bool  # przy ostatnim odczycie czegoś nie udało się odświeżyć
    zmieniono: datetime


class SpisPaneli(BaseModel):
    panele: list[PanelApi]
    usuniete: list[PanelApi]
    dni_cofania: int


class OkresApi(BaseModel):
    rodzaj: Literal["dzien", "tydzien", "miesiac", "kwartal", "rok"]
    od: date
    do: date  # pierwszy dzień po okresie
    trwa: bool


class FiltrApi(BaseModel):
    nazwa: str
    jako: str
    opcje: list[str]
    wybrane: str | None


class BladApi(BaseModel):
    rodzaj: Literal["baza", "lista", "zadanie", "zadanie_stoi", "odczyt", "zapytanie"]
    co: str  # nazwa bazy, listy albo stałego zadania; przy „odczyt” zdanie od Kamila
    kiedy: datetime | None


class PrzyciskApi(BaseModel):
    napis: str
    prosba: str


class KafelekApi(BaseModel):
    nazwa: str
    rodzaj: Literal["liczba", "postep", "wykres", "tabela", "widok", "tekst"]
    wykres: Literal["linia", "slupki", "paski"] | None = None
    jednostka: str = ""
    porownanie: str = ""
    dobrze: Literal["wiecej", "mniej"] | None = None
    tekst: str = ""
    html: str = ""
    przycisk: PrzyciskApi | None = None
    dane: Any = None  # kształt zależy od rodzaju: panele_licz.dane
    kiedy: datetime | None = None
    blad: BladApi | None = None


class KolumnaApi(BaseModel):
    szerokosc: int  # w trzecich częściach
    kafelki: list[int]


class ObrazPanelu(BaseModel):
    panel: PanelApi
    okres: OkresApi | None
    filtry: list[FiltrApi]
    kafelki: list[KafelekApi]
    uklad: list[list[KolumnaApi]]
    odczytano: datetime
    nastepna: datetime | None
    z_bazy: bool


class PlikPanelu(BaseModel):
    nazwa: str
    base64: str


class StanPanelu(BaseModel):
    zmieniono: datetime  # stan, który człowiek miał przed oczami


def _ja() -> Gdzie:
    return Gdzie(WLASCICIEL, None, autor=AUTOR)


def _panel(w: panele.Widok) -> PanelApi:
    klopot = any("blad" in v for v in w.wyniki.values())
    dopisek = w.tresc.get("opis", "")
    return PanelApi(id=w.id, nazwa=w.nazwa, dopisek=dopisek, zakres=w.zakres, klopot=klopot, zmieniono=w.zmieniono)


def _wez(id_: int, *, usuniete: bool = False) -> panele.Widok:
    try:
        return panele.znajdz_numer(_ja(), id_, usuniete=usuniete)
    except BladPamieci:
        raise HTTPException(404, "Tego panelu już nie ma. Wróć do spisu paneli.") from None


def _kafelek(k: panele.Kafelek) -> KafelekApi:
    pola = {p: v for p, v in k.tresc.items() if p in KafelekApi.model_fields}
    blad = None
    if k.blad:
        co = k.blad["tekst"] if k.blad["rodzaj"] == "odczyt" else k.blad["co"]
        blad = BladApi(rodzaj=k.blad["rodzaj"], co=co, kiedy=k.blad["kiedy"])
    return KafelekApi(**pola, dane=k.dane, kiedy=k.kiedy, blad=blad)


def _pokaz(o: panele.Obraz) -> ObrazPanelu:
    okres = OkresApi(rodzaj=o.okres.rodzaj, od=o.okres.od, do=o.okres.do, trwa=o.okres.trwa) if o.okres else None
    kafelki = [_kafelek(k) for k in o.kafelki]
    panel = _panel(o.widok)
    panel.klopot = any(k.blad for k in kafelki)
    return ObrazPanelu(
        panel=panel,
        okres=okres,
        filtry=[FiltrApi(**{**f, "opcje": [str(v) for v in f["opcje"]]}) for f in o.filtry],
        kafelki=kafelki,
        uklad=[
            [KolumnaApi(szerokosc=s, kafelki=k) for s, k in rzad]
            for rzad in panele_licz.uklad([(k.tresc, k.dane) for k in o.kafelki])
        ],
        odczytano=o.odczytano,
        nastepna=o.nastepna,
        z_bazy=panele.z_bazy(o.widok.tresc),
    )


Filtr = Annotated[list[str], Query(max_length=panele.MAX_FILTROW, description="jako:wartość, np. opiekun:Anna")]


def _obraz(id_: int, dzien: date | None, filtr: list[str], *, odswiez: bool = False) -> panele.Obraz:
    w = _wez(id_)
    filtry = {jako: v for f in filtr for jako, _, v in [f.partition(":")]}
    try:
        return panele.obraz(w, panele.Wybor(dzien, filtry), odswiez=odswiez)
    except BladPamieci as e:
        listy.log.info("panel z okna: %s", e)
        raise HTTPException(409, "Tej wartości nie ma już do wyboru. Wybierz inną.") from None


@router.get("", response_model=SpisPaneli)
def spis():
    g = _ja()
    return SpisPaneli(
        panele=[_panel(w) for w in panele.moje(g)],
        usuniete=[_panel(w) for w in panele.moje(g, usuniete=True)],
        dni_cofania=listy.DNI_COFANIA,
    )


@router.get("/{id_}", response_model=ObrazPanelu)
def pokaz(id_: int, dzien: date | None = None, filtr: Filtr = []):  # noqa: B006 - FastAPI kopiuje domyślną wartość
    return _pokaz(_obraz(id_, dzien, filtr))


@router.post("/{id_}/odswiez", response_model=ObrazPanelu)
def odswiez(id_: int, dzien: date | None = None, filtr: Filtr = []):  # noqa: B006
    """„Odśwież” i „Spróbuj ponownie”: czyta też bazy, nie czekając na ich porę."""
    return _pokaz(_obraz(id_, dzien, filtr, odswiez=True))


@router.get("/{id_}/raport", response_model=PlikPanelu)
def raport(
    id_: int,
    rodzaj: Literal["pdf", "obraz"],
    dzien: date | None = None,
    filtr: Filtr = [],  # noqa: B006
    accept_language: Annotated[str, Header(alias="Accept-Language")] = "",
):
    """To, co widać na ekranie, jako plik. W base64, bo tak samo jedzie na telefon (telefon_api.py)."""
    from openkamil import panele_raport
    from openkamil.pliki import nazwa_pliku

    o = _obraz(id_, dzien, filtr)
    with tempfile.TemporaryDirectory() as k:
        p = Path(k) / f"raport{'.pdf' if rodzaj == 'pdf' else '.png'}"
        panele_raport.zapisz(p, o, en=accept_language == "en")
        return PlikPanelu(nazwa=nazwa_pliku(o.widok.nazwa, p.suffix), base64=base64.b64encode(p.read_bytes()).decode())


@router.post("/{id_}/usun", response_model=PanelApi)
def usun(id_: int):
    panele.usun(_ja(), _wez(id_), slowa=())
    return _panel(_wez(id_, usuniete=True))


@router.post("/{id_}/przywroc", response_model=PanelApi)
def przywroc(id_: int):
    w = _wez(id_, usuniete=True)
    try:
        panele.cofnij(_ja(), w, slowa=())
    except BladPamieci:
        raise HTTPException(
            409,
            f"Jest już nowy panel „{w.nazwa}”. Poproś Kamila, żeby zmienił jego nazwę, i przywróć ten jeszcze raz.",
        ) from None
    return _panel(_wez(id_))


@router.post("/{id_}/cofnij", response_model=PanelApi)
def cofnij(id_: int, stan: StanPanelu):
    """Panel wraca do stanu sprzed ostatniej zmiany. Gdy ktoś zmienił go w tym czasie, nic nie rusza."""
    w = _wez(id_)
    if w.zmieniono != stan.zmieniono:
        raise HTTPException(409, "Ktoś zmienił ten panel w tym czasie. Zobacz go jeszcze raz, zanim cofniesz zmianę.")
    try:
        panele.cofnij(_ja(), w, slowa=())
    except BladPamieci:
        raise HTTPException(409, "Na tym panelu nie ma już zmian do cofnięcia.") from None
    return _panel(_wez(id_))
