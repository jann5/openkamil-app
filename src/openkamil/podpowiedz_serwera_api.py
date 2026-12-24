"""Podpowiedź o serwerze w aplikacji i na telefonie (podpowiedz_serwera.py). Tylko właściciel: ten adres działa
z komputera, na którym jest Kamil."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from openkamil import podpowiedz_serwera
from openkamil.ai.api import tylko_lokalnie

router = APIRouter(tags=["serwer"], dependencies=[Depends(tylko_lokalnie)])


class PodpowiedzApi(BaseModel):
    pokaz: bool
    powod: Literal["czekaly_prosby", "spoznione_zadania"] | None
    liczba: int
    od: str | None
    do: str | None


class ZmianaApi(BaseModel):
    co: Literal["pokazana", "nie_pokazuj", "pokazuj"]


@router.get("/podpowiedz-serwera")
def pobierz() -> PodpowiedzApi:
    return PodpowiedzApi(**podpowiedz_serwera.dla_aplikacji())


@router.post("/podpowiedz-serwera", status_code=204)
def zmien(cialo: ZmianaApi) -> None:
    podpowiedz_serwera.ustaw(cialo.co)
