"""„Gdzie ma pracować Kamil?” w oknie na komputerze: tutaj czy na innym komputerze z konta. Tylko z okna aplikacji."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from openkamil import bez_usypiania
from openkamil.ai.api import _tylko_okno_aplikacji
from openkamil.zdania_serwera import tu

from . import okno, wlaczone
from .api import DoUsuniecia, KontoZalozone, Moj, _z_konta

router = APIRouter(prefix="/ai/okno", tags=["okno innego komputera"], dependencies=[Depends(_tylko_okno_aplikacji)])

# Tylko tyle okno robi na koncie jako urządzenie połączone z innym komputerem. Klucz sesji zostaje w programie.
NA_KONCIE = {
    "GET": re.compile(r"moje"),
    "POST": re.compile(r"prosba|wyloguj|wyloguj-wszedzie|urzadzenia/[\w-]{1,80}/odlacz"),
}


class InnyKomputer(BaseModel):
    id: str = Field(pattern=r"^[\w-]{1,80}$")
    nazwa: str = Field(min_length=1, max_length=120)


class StanOkna(BaseModel):
    wlaczone: bool
    uruchomienie: str = Field(description="zmienia się po każdym starcie programu")
    gdzie: dict[str, str] | None = Field(None, description="komputer, na którym pracuje Kamil; brak: ten")
    mail: str | None = None
    urzadzenie: str | None = Field(None, description="numer tego komputera na koncie")
    usuniecia: list[DoUsuniecia] = Field([], description="prośby o usunięcie konta założonego na tym komputerze")
    zalozone: KontoZalozone | None = None


class NaKoncie(BaseModel):
    metoda: Literal["GET", "POST"]
    sciezka: str = Field(max_length=120)
    cialo: dict | None = None


@router.get("")
def stan() -> StanOkna:
    if not wlaczone():
        return StanOkna(wlaczone=False, uruchomienie=okno.URUCHOMIENIE)
    from openkamil.telefon import telefony

    k = telefony().urzadzenia
    konto = (k.kto_na_koncie() if k else None) or {}
    return StanOkna(
        wlaczone=True,
        uruchomienie=okno.URUCHOMIENIE,
        gdzie=okno.tryb(),
        mail=konto.get("mail"),
        urzadzenie=konto.get("id"),
        usuniecia=k.zalozone.usuniecia if k else [],
        zalozone=k.zalozone.wylogowane() if k else None,
    )


@router.post("/konto")
def na_koncie(z: NaKoncie, k: Moj) -> dict:
    if not NA_KONCIE[z.metoda].fullmatch(z.sciezka):
        raise HTTPException(404, tu("Nie ma takiego urządzenia."))
    return _z_konta(k.konto_okna, z.metoda, z.sciezka, z.cialo)


@router.post("/inny", status_code=204)
def inny_komputer(c: InnyKomputer, k: Moj) -> None:
    """Od teraz to okno pokazuje Kamila z innego komputera. To, co było tutaj, zostaje na dysku i czeka."""
    _nic_nie_trwa()
    okno.zapisz(c.model_dump())
    okno.od_nowa()


@router.post("/ten", status_code=204)
def ten_komputer(k: Moj) -> None:
    """Kamil znowu pracuje tutaj, z rozmowami i ustawieniami, które tu zostały."""
    okno.zapisz(None)
    okno.od_nowa()


def _nic_nie_trwa() -> None:
    if bez_usypiania.trwa():
        raise HTTPException(
            409, tu("Kamil kończy tu jeszcze zadanie. Poczekaj, aż skończy, albo je zatrzymaj i spróbuj znowu.")
        )
