"""Zlecenia w toku dla aplikacji: lista „W toku”, „Zatrzymaj” i „Dokończ” (tylko z tego komputera albo przez bramkę)."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from openkamil.ai.api import LOKALNE, tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.zdania_serwera import tu

router = APIRouter(prefix="/zlecenia", tags=["zlecenia"], dependencies=[Depends(tylko_lokalnie)])


class ZlecenieApi(BaseModel):
    id: int
    stan: str  # "czeka" albo "pracuje"
    kanal: str
    zlecajacy: str
    tekst: str
    utworzono: str | None = None
    zaczeto: str | None = None
    nie_przed: str | None = None  # rusza dopiero wtedy: limit konta AI albo godzina wybrana przez osobę


class PrzerwaneApi(BaseModel):
    id: int
    kanal: str
    zlecajacy: str
    tekst: str
    przerwano: str | None = None
    po_kopii: str | None = None  # zamknięte po powrocie do kopii danych: „moglo” (coś mogło wyjść) albo „nic”


class WynikZatrzymania(BaseModel):
    ok: bool
    tekst: str


def _z_okna_aplikacji(request: Request) -> None:
    """Zatrzymać może człowiek w oknie aplikacji (nie strona z internetu)."""
    if ustawienia().brama_sekret is not None:
        return  # bramka sprawdziła już sesję i pochodzenie żądania
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        raise HTTPException(403, tu("Zlecenia zatrzymujesz w aplikacji OpenKamil na tym komputerze albo w Slacku."))


@router.get("", response_model=list[ZlecenieApi])
def w_toku():
    """Zlecenia, które czekają w kolejce albo nad którymi Kamil teraz pracuje."""
    from openkamil.kolejka import kolejka

    return [ZlecenieApi(**z) for z in kolejka().lista()]


@router.get("/przerwane", response_model=list[PrzerwaneApi])
def przerwane():
    """Przerwane zlecenia z komunikatorów (ostatnie dni), które można dokończyć jednym kliknięciem."""
    from openkamil.kolejka import kolejka

    return [PrzerwaneApi(**z) for z in kolejka().przerwane()]


@router.post("/{id_}/zatrzymaj", response_model=WynikZatrzymania, dependencies=[Depends(_z_okna_aplikacji)])
def zatrzymaj(id_: int):
    """„Zatrzymaj” z aplikacji: właściciel tego komputera może zatrzymać każde zlecenie swojego Kamila."""
    from openkamil.kolejka import kolejka

    r = kolejka().zatrzymaj_zlecenie(id_, None)
    return WynikZatrzymania(ok=r.ok, tekst=r.tekst)


@router.post("/{id_}/dokoncz", response_model=WynikZatrzymania, dependencies=[Depends(_z_okna_aplikacji)])
def dokoncz(id_: int):
    """„Dokończ” z aplikacji: przerwane zlecenie wraca do kolejki jako to samo zlecenie (właściciel tego komputera)."""
    from openkamil.kolejka import kolejka

    r = kolejka().dokoncz_zlecenie(id_, None)
    return WynikZatrzymania(ok=r.ok, tekst=r.tekst)
