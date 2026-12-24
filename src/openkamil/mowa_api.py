"""Dyktowanie w aplikacji: mikrofon w polu wiadomości wysyła nagranie, Kamil odsyła tekst (patrz mowa.py).

Tylko z okna aplikacji na tym komputerze: bez bramki w chmurze i bez tunelu, bo model liczy na tym komputerze."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from openkamil.ai.api import bez_posrednika, tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.mowa import MAX_NAGRANIE, BladMowy, StanMowy, mowa
from openkamil.zdania_serwera import tu


def _na_komputerze() -> None:
    if ustawienia().brama_sekret is not None:
        raise HTTPException(404, tu("Dyktowanie działa w aplikacji OpenKamil na komputerze."))


router = APIRouter(
    prefix="/ai/mowa",
    tags=["dyktowanie"],
    dependencies=[Depends(tylko_lokalnie), Depends(bez_posrednika), Depends(_na_komputerze)],
)


class StanMowyApi(BaseModel):
    gotowe: bool
    pobieranie: int | None = None
    blad: str | None = None


class TekstMowy(BaseModel):
    tekst: str


def _api(s: StanMowy) -> StanMowyApi:
    return StanMowyApi(gotowe=s.gotowe, pobieranie=s.pobieranie, blad=s.blad)


@router.get("", response_model=StanMowyApi)
def stan() -> StanMowyApi:
    return _api(mowa().stan())


@router.post("/przygotuj", response_model=StanMowyApi)
def przygotuj() -> StanMowyApi:
    """Aplikacja woła to przy naciśnięciu mikrofonu: model wczytuje się, zanim człowiek skończy mówić."""
    return _api(mowa().przygotuj())


@router.post("", response_model=TekstMowy)
async def przepisz(
    request: Request,
    jezyk: Annotated[
        str | None, Query(pattern=r"^[a-z]{2}$", description="język aplikacji, gdy model nie jest pewny")
    ] = None,
) -> TekstMowy:
    typ = request.headers.get("content-type", "")
    if not (typ.startswith("audio/") or typ.startswith("video/webm") or typ == "application/octet-stream"):
        raise HTTPException(415, "Oczekiwano nagrania dźwięku.")
    dane = bytearray()
    async for kawalek in request.stream():
        dane += kawalek
        if len(dane) > MAX_NAGRANIE:
            raise HTTPException(413, "Nagranie jest za długie. Nagraj krócej, do 15 minut.")
    try:
        tekst = await run_in_threadpool(mowa().przepisz, bytes(dane), jezyk)
    except BladMowy as e:
        raise HTTPException(e.status, e.komunikat) from None
    finally:
        del dane
    return TekstMowy(tekst=tekst)
