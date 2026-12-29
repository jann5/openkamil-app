"""API ekranu „Umiejętności” w aplikacji: lista, zapis z plikami, eksport i import paczek, gotowe dla biura.

Zmienia człowiek, więc obowiązują te same zasady co w `pamiec_api`: tylko okno aplikacji albo bramka serwera.
Historia i przywracanie wersji: /ai/pamiec/procedury/historia i /przywroc (wersja obejmuje też pliki).
"""

from __future__ import annotations

import base64
import binascii
import mimetypes
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from openkamil import pamiec
from openkamil import umiejetnosci as um
from openkamil.ai.api import tylko_lokalnie
from openkamil.ludzki_tekst import ludzki
from openkamil.pamiec import BladPamieci, Gdzie, WidokProcedury
from openkamil.pamiec_api import _blad, _data, _ja, _znajdz_procedure, jak_zapisane, z_okna

router = APIRouter(prefix="/ai", tags=["umiejętności"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])
MAX_BASE64 = um.MAX_PACZKA * 4 // 3 + 8


class PlikApi(BaseModel):
    sciezka: str
    rozmiar: int
    skrypt: bool


class UmiejetnoscApi(BaseModel):
    id: int
    nazwa: str
    opis: str
    tresc: str
    wersja: int
    zakres: Literal["osoba", "zespol"]
    zmieniono: datetime | str
    pliki: list[PlikApi]
    skrocona: bool = Field(False, description="w treści jest kod kanału albo nazwa narzędzia; tu jej nie widać")
    wlaczona: bool = Field(True, description="wyłączona zostaje zapisana, ale Kamil z niej nie korzysta")


class ListaUmiejetnosci(BaseModel):
    umiejetnosci: list[UmiejetnoscApi]


class NowyPlik(BaseModel):
    sciezka: str = Field(min_length=1, max_length=200)
    dane: str = Field(description="zawartość pliku w base64", max_length=MAX_BASE64)


class NowaUmiejetnosc(BaseModel):
    nazwa: str = Field(min_length=2, max_length=80)
    tresc: str = Field(min_length=1, max_length=pamiec.MAX_PROCEDURA)
    opis: str = Field(default="", max_length=300)
    zakres: Literal["osoba", "zespol"] = "zespol"
    pliki: list[NowyPlik] = Field(default_factory=list, max_length=um.MAX_PLIKOW)
    usun_pliki: list[str] = Field(default_factory=list, max_length=um.MAX_PLIKOW)


class ImportPaczki(BaseModel):
    nazwa_pliku: str = Field(min_length=1, max_length=200)
    dane: str = Field(description="plik .zip albo .md w base64", max_length=MAX_BASE64)
    zakres: Literal["osoba", "zespol"] = "zespol"
    zastap: bool = False


class Zapisana(BaseModel):
    id: int
    opis: str


class GotowaApi(BaseModel):
    klucz: str
    nazwa: str = Field(description="pod tą nazwą Kamil ją zna; własna wersja musi mieć taką samą")
    etykieta: str = Field(description="nazwa do pokazania, w języku okna")
    opis: str
    tresc: str
    pliki: list[PlikApi]
    wlaczona: bool
    zmieniona: bool


class ListaGotowych(BaseModel):
    gotowe: list[GotowaApi]


class Przelacznik(BaseModel):
    wlaczona: bool


class Wynik(BaseModel):
    opis: str


def _pliki_api(rozmiary: dict[str, int]) -> list[PlikApi]:
    return [PlikApi(sciezka=s, rozmiar=r, skrypt=s.lower().endswith(um.SKRYPTY)) for s, r in sorted(rozmiary.items())]


def _moje() -> dict[int, tuple[Gdzie, WidokProcedury]]:
    """Wszystko, co widzi właściciel, każde raz: oczami tożsamości, do której należy (jak w pamiec_api)."""
    wynik: dict[int, tuple[Gdzie, WidokProcedury]] = {}
    for g in _ja():
        for p in pamiec.procedury(g):
            if p.id not in wynik or p.klucz == g.klucz(p.zakres):
                wynik[p.id] = (g, p)
    return wynik


def _jedna(id_: int) -> tuple[Gdzie, WidokProcedury]:
    try:
        return _moje()[id_]
    except KeyError:
        raise HTTPException(404, "Nie ma takiej umiejętności.") from None


def _base64(dane: str) -> bytes:
    try:
        return base64.b64decode(dane, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Nie udało się odczytać pliku. Wybierz go jeszcze raz.") from None


def _zapisz(
    nazwa: str, tresc: str, opis: str, zakres: str, nowe: dict[str, bytes], usun: list[str], powod: str
) -> Zapisana:
    g = _znajdz_procedure(nazwa, zakres) or _ja()[0]
    try:
        wynik = um.zapisz(g, nazwa, tresc, opis=opis, zakres=zakres, nowe=nowe, usun=usun, powod=powod)
    except BladPamieci as e:
        raise _blad(e) from None
    p = next(p for p in pamiec.procedury(g) if (p.nazwa, p.zakres) == (pamiec.czysta_nazwa(nazwa), zakres))
    return Zapisana(id=p.id, opis=wynik)


def _do_pobrania(nazwa: str, dane: bytes, typ: str) -> Response:
    naglowki = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(nazwa)}",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(dane, media_type=typ, headers=naglowki)


@router.get("/umiejetnosci", response_model=ListaUmiejetnosci)
def lista():
    return ListaUmiejetnosci(
        umiejetnosci=[
            UmiejetnoscApi(
                id=p.id,
                nazwa=p.nazwa,
                opis=ludzki(g.osoba, p.opis),
                tresc=(tresc := ludzki(g.osoba, p.tresc)),
                wersja=p.wersja,
                zakres=p.zakres,
                zmieniono=_data(p.zmieniono) or "",
                pliki=_pliki_api({s: r for s, (_, r) in p.pliki.items()}),
                skrocona=tresc != p.tresc,
                wlaczona=p.wlaczona,
            )
            for g, p in sorted(_moje().values(), key=lambda x: x[1].nazwa.casefold())
        ]
    )


@router.post("/umiejetnosci", response_model=Zapisana)
def zapisz(n: NowaUmiejetnosc):
    """Nowa umiejętność albo nowa wersja (ta sama nazwa i zakres). Pliki niewymienione zostają."""
    nowe = {p.sciezka: _base64(p.dane) for p in n.pliki}
    g = _znajdz_procedure(n.nazwa, n.zakres) or _ja()[0]
    tresc, opis = jak_zapisane(g, n.nazwa, n.zakres, n.tresc, n.opis)
    return _zapisz(n.nazwa, tresc, opis, n.zakres, nowe, n.usun_pliki, "zmienione w aplikacji")


@router.get("/umiejetnosci/gotowe", response_model=ListaGotowych)
def gotowe(accept_language: Annotated[str, Header(alias="Accept-Language")] = ""):
    en = accept_language == "en"
    bez = um.wylaczone()
    wlasne = {p.nazwa.casefold() for _, p in _moje().values()}
    return ListaGotowych(
        gotowe=[
            GotowaApi(
                klucz=k,
                nazwa=p.nazwa,
                etykieta=p.pokaz(en)[0],
                opis=p.pokaz(en)[1],
                tresc=ludzki(None, p.tresc),
                pliki=_pliki_api({s: len(b) for s, b in p.pliki.items()}),
                wlaczona=k not in bez,
                zmieniona=p.nazwa.casefold() in wlasne,
            )
            for k, p in um.gotowe().items()
        ]
    )


@router.post("/umiejetnosci/gotowe/{klucz}", response_model=Wynik)
def gotowa(klucz: str, p: Przelacznik):
    try:
        return Wynik(opis=um.przelacz(klucz, p.wlaczona))
    except BladPamieci as e:
        raise HTTPException(404, "Nie ma takiej gotowej umiejętności.") from e


@router.post("/umiejetnosci/{id_}/wlaczona", response_model=Wynik)
def wlaczona(id_: int, p: Przelacznik):
    """Wyłączona własna umiejętność zostaje na liście i w całości, a Kamil z niej nie korzysta."""
    return Wynik(opis=um.przelacz_wlasna(_jedna(id_)[1], p.wlaczona))


@router.post("/umiejetnosci/import", response_model=Zapisana)
def importuj(i: ImportPaczki):
    try:
        p = um.czytaj_paczke(i.nazwa_pliku, _base64(i.dane))
    except BladPamieci as e:
        raise _blad(e) from None
    stara = next((x for _, x in _moje().values() if (x.nazwa, x.zakres) == (p.nazwa, i.zakres)), None)
    if stara is not None and not i.zastap:
        raise HTTPException(409, f"Masz już umiejętność „{p.nazwa}”. Zastąpić ją? Obecna wersja zostanie w historii.")
    usun = [s for s in stara.pliki if s not in p.pliki] if stara else []
    return _zapisz(p.nazwa, p.tresc, p.opis, i.zakres, p.pliki, usun, f"wczytano z pliku {i.nazwa_pliku}")


@router.get("/umiejetnosci/{id_}/eksport")
def eksport(id_: int):
    g, p = _jedna(id_)
    return _do_pobrania(f"{um.krotka_nazwa(p.nazwa)}.zip", um.pakuj(um.paczka(g, p)), "application/zip")


@router.get("/umiejetnosci/{id_}/plik")
def plik(id_: int, sciezka: Annotated[str, Query(min_length=1, max_length=200)]):
    g, p = _jedna(id_)
    dane = um.pliki(g, p).get(sciezka)
    if dane is None:
        raise HTTPException(404, "Nie ma takiego pliku w tej umiejętności.")
    typ = mimetypes.guess_type(sciezka)[0] or "application/octet-stream"
    return _do_pobrania(sciezka.rsplit("/", 1)[-1], dane, typ)


class Usunieta(Wynik):
    cofnij: str | None = Field(None, description="znak dla „Cofnij” (/umiejetnosci/przywroc), ważny godzinę")


@router.delete("/umiejetnosci/{id_}", response_model=Usunieta)
def usun(id_: int):
    g, p = _jedna(id_)
    znak = pamiec.odloz_procedure(p.id)
    return Usunieta(opis=pamiec.usun_procedure(g, p.nazwa, p.zakres, p.klucz), cofnij=znak)


class Znak(BaseModel):
    znak: str = Field(min_length=32, max_length=32)


@router.post("/umiejetnosci/przywroc", response_model=Wynik)
def przywroc(z: Znak):
    try:
        return Wynik(opis=pamiec.przywroc_usunieta_procedure(z.znak))
    except BladPamieci as e:
        raise HTTPException(409, str(e)) from None
