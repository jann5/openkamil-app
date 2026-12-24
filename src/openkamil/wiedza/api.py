"""„Wiedza i dane” w oknie aplikacji: sejf Obsidian (folder wybrany w oknie systemowym) oraz Notion i Confluence.

Tylko z okna aplikacji na tym komputerze, tak jak bazy danych. Powrót z logowania Notion/Confluence przychodzi
z przeglądarki na tym komputerze (zwykłe przejście GET na 127.0.0.1, bez nagłówka Origin); chroni go jednorazowy,
losowy `state`, który zna tylko serwer Kamila."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from openkamil import powrot_logowania, strona_powrotu
from openkamil.ai.api import _tylko_okno_aplikacji, tylko_lokalnie
from openkamil.wiedza import obsidian, uslugi
from openkamil.wiedza.mcp import BladWiedzy

router = APIRouter(
    prefix="/ai/wiedza",
    tags=["wiedza"],
    dependencies=[Depends(tylko_lokalnie), Depends(_tylko_okno_aplikacji)],
)


class StanObsidian(BaseModel):
    folder: str | None = None
    zespol: bool = False
    notatek: int | None = None
    obciete: bool = False
    sejf_obsidian: bool = Field(False, description="w folderze jest .obsidian (to na pewno sejf Obsidian)")


class UstawObsidian(BaseModel):
    folder: str = Field(max_length=4096)
    zespol: bool = False


@router.get("/obsidian", response_model=StanObsidian)
async def stan_obsidian():
    s = obsidian.sejf()
    if s is None:
        return StanObsidian()
    return StanObsidian(**await run_in_threadpool(obsidian.stan, s))


@router.put("/obsidian", response_model=StanObsidian)
async def ustaw_obsidian(u: UstawObsidian):
    try:
        s = obsidian.zapisz_sejf(u.folder, u.zespol)
    except obsidian.BladObsidian as e:
        raise HTTPException(400, str(e)) from None
    return StanObsidian(**await run_in_threadpool(obsidian.stan, s))


@router.delete("/obsidian", status_code=204)
def odlacz_obsidian():
    obsidian.odlacz()


# --- Notion i Confluence ----------------------------------------------------------------------------------------------
IdUslugi = Literal["notion", "confluence"]


class StanUslugi(BaseModel):
    id: str
    nazwa: str
    polaczona: bool
    wygaslo: bool = Field(False, description="dostęp wygasł albo został cofnięty: trzeba połączyć ponownie")
    konto: str | None = None
    zespol: bool = False
    polaczono: str | None = None


class AdresLogowania(BaseModel):
    adres: str


class UstawUsluge(BaseModel):
    zespol: bool


@router.get("/uslugi", response_model=list[StanUslugi])
def stan_uslug():
    return [StanUslugi(**s) for s in uslugi.stan()]


@router.post("/uslugi/{id_}/polacz", response_model=AdresLogowania)
async def polacz_usluge(id_: IdUslugi, request: Request):
    powrot = powrot_logowania.adres(request.url.port, uslugi.SCIEZKA_POWROTU)
    try:
        return AdresLogowania(adres=await run_in_threadpool(uslugi.zacznij, id_, powrot))
    except BladWiedzy as e:
        raise HTTPException(502, str(e)) from None


@router.put("/uslugi/{id_}", response_model=list[StanUslugi])
def ustaw_usluge(id_: IdUslugi, u: UstawUsluge):
    try:
        uslugi.ustaw_zespol(id_, u.zespol)
    except BladWiedzy as e:
        raise HTTPException(400, str(e)) from None
    return [StanUslugi(**s) for s in uslugi.stan()]


@router.delete("/uslugi/{id_}", status_code=204)
async def odlacz_usluge(id_: IdUslugi):
    await run_in_threadpool(uslugi.odlacz, id_)


@router.get("/oauth/powrot", response_class=HTMLResponse, include_in_schema=False)
async def strona_po_logowaniu(
    request: Request, state: str = "", code: str | None = None, iss: str | None = None, error: str | None = None
):
    jezyki = request.headers.get("accept-language")
    try:
        nazwa = await run_in_threadpool(uslugi.dokoncz, state[:200], code, iss, error)
    except BladWiedzy as e:
        return strona_powrotu.nie_polaczono(str(e), jezyki, przerwane=error == "access_denied")
    return strona_powrotu.polaczono(nazwa, jezyki)
