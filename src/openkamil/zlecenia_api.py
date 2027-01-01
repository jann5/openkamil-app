"""Zlecenia w toku dla aplikacji: lista „W toku”, „Zatrzymaj” i „Dokończ” (tylko z tego komputera albo przez bramkę)."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from openkamil.ai.api import LOKALNE, tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.ludzki_tekst import ludzki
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
    na_zgode: list[str] | None = None  # czeka na te zgody systemu i wróci sam (kolejka_zgody)


class PrzerwaneApi(BaseModel):
    id: int
    kanal: str
    zlecajacy: str
    tekst: str
    przerwano: str | None = None
    po_kopii: str | None = None  # zamknięte po powrocie do kopii danych: „moglo” (coś mogło wyjść) albo „nic”


class ProgramApi(BaseModel):
    """Program, który Kamil zostawił działający w tle na tym komputerze."""

    id: str
    opis: str
    kanal: str
    prosba: str
    od: str
    czeka: bool  # stoi w kolejce, jeszcze nie ruszył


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


def _do_okna(z: dict) -> dict:
    """W kolejce stoi treść prosto z komunikatora; o nazwy kanałów pytamy Slacka, z którego przyszła."""
    return {**z, "tekst": ludzki(f"{z['kanal']}:{z['zespol']}:{z['zlecajacy']}", z["tekst"])}


@router.get("", response_model=list[ZlecenieApi])
def w_toku():
    """Zlecenia, które czekają w kolejce albo nad którymi Kamil teraz pracuje."""
    from openkamil.kolejka import kolejka

    return [ZlecenieApi(**_do_okna(z)) for z in kolejka().lista()]


@router.get("/przerwane", response_model=list[PrzerwaneApi])
def przerwane():
    """Przerwane zlecenia z komunikatorów (ostatnie dni), które można dokończyć jednym kliknięciem."""
    from openkamil.kolejka import kolejka

    return [PrzerwaneApi(**_do_okna(z)) for z in kolejka().przerwane()]


@router.get("/programy", response_model=list[ProgramApi])
def programy():
    """Długie programy, które działają albo czekają na miejsce."""
    from openkamil import komputer

    def czytelnie(z: komputer.ZadanieWTle, tekst: str) -> str:
        return ludzki(z.kto, tekst) if z.kto else tekst

    return [
        ProgramApi(
            id=z.id,
            opis=czytelnie(z, z.opis),
            kanal=z.kanal,
            prosba=czytelnie(z, z.prosba),
            od=z.od.isoformat(),
            czeka=bool(z.czeka_na),
        )
        for z in komputer.wszystkie_w_tle()
    ]


@router.post("/programy/{id_}/zatrzymaj", response_model=WynikZatrzymania, dependencies=[Depends(_z_okna_aplikacji)])
def zatrzymaj_program(id_: str):
    """„Zatrzymaj” przy programie: kończy go razem z programami, które uruchomił."""
    from openkamil import komputer
    from openkamil.kolejka import NIE_MA, kolejka

    z = next((z for z in komputer.wszystkie_w_tle() if z.id == id_), None)
    if z is None:
        return WynikZatrzymania(ok=False, tekst=NIE_MA)
    z.zatrzymal_czlowiek = True
    kolejka().zatrzymaj_program(z.id)
    return WynikZatrzymania(ok=True, tekst="")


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
