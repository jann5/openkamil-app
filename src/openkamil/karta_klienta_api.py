"""API karty klienta w oknie (karta_klienta.py). Tylko czyta i nie pyta modelu.

Odhaczenie kroku, poprawka wiersza i cofnięcie idą przez to samo API, co na ekranie „Listy” i w pamięci, więc obowiązują
tam te same zasady. Widać to, co w zleceniu z okna: rzeczy zespołu i osobiste właściciela.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from openkamil import karta_klienta
from openkamil.ai.api import tylko_lokalnie
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.pamiec_api import AUTOR, z_okna

router = APIRouter(prefix="/ai/klienci", tags=["klienci"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])


class _Z(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class KlientApi(_Z):
    nazwa: str
    po_terminie: bool


class SkadApi(_Z):
    rodzaj: Literal["pamiec", "lista"]
    id: int
    nazwa: str
    wiersz: int | None
    prywatne: bool


class KontaktApi(_Z):
    rodzaj: Literal["osoba", "email", "telefon", "nip", "adres"]
    wartosc: str


class ZPlikuApi(BaseModel):
    pliki: list[str]
    wiersz: int | None  # w tabeli, gdy plik jest jeden
    kontakt: list[KontaktApi]


class KrokApi(_Z):
    tekst: str
    skad: SkadApi
    termin: date | None
    kto: str
    zrobione: bool
    kolumna: str  # czym odhaczyć na liście; pusta przy wpisie z pamięci i gdy lista nie ma takiej kolumny
    gotowe: str | bool | None
    teraz: str | bool | None


class WplataApi(_Z):
    nazwa: str
    kwota: float
    zostalo: float | None
    termin: date | None
    waluta: str
    skad: SkadApi
    spozniona: bool = False


class SumaApi(_Z):
    waluta: str
    zostalo: float
    po_terminie: float
    zaplacono: float


class WiedzaApi(_Z):
    tekst: str
    zmieniono: datetime
    skad: SkadApi


class PoleApi(BaseModel):
    nazwa: str
    typ: str
    wartosc: Any


class WierszApi(BaseModel):
    nr: int
    pola: list[PoleApi]


class ZListyApi(BaseModel):
    skad: SkadApi
    razem: int
    wiersze: list[WierszApi]


class KartaApi(BaseModel):
    nazwa: str
    tez: list[str]
    opis: str
    kontakt: list[KontaktApi]
    z_plikow: list[ZPlikuApi]  # każdy pasujący wpis osobno, z nazwą pliku
    z_plikow_razem: int
    kroki: list[KrokApi]
    zrobione: list[KrokApi]
    wplaty: list[WplataApi]
    wplat_razem: int
    sumy: list[SumaApi]
    bez_statusu: int
    wiedza: list[WiedzaApi]
    inne: list[ZListyApi]


Dzis = Annotated[date | None, Query()]  # dzień u człowieka: serwer może stać w innej strefie


def _ja() -> Gdzie:
    return Gdzie(WLASCICIEL, None, autor=AUTOR)


@router.get("")
def spis(dzis: Dzis = None) -> list[KlientApi]:
    return [KlientApi.model_validate(k) for k in karta_klienta.klienci(_ja(), dzis or date.today())]


@router.get("/karta")
def karta(nazwa: Annotated[str, Query(min_length=1, max_length=200)], dzis: Dzis = None) -> KartaApi:
    dzis = dzis or date.today()
    k = karta_klienta.karta(_ja(), nazwa, dzis)
    if not k.znany and k.pusta:
        raise HTTPException(404, "Nie ma już nic o tym kliencie. Wróć do spisu klientów.")
    return KartaApi(
        nazwa=k.nazwa,
        tez=list(k.tez),
        opis=k.opis,
        kontakt=[KontaktApi.model_validate(x) for x in k.kontakt],
        z_plikow=[
            ZPlikuApi(
                pliki=list(x.pliki), wiersz=x.wiersz, kontakt=[KontaktApi(rodzaj=r, wartosc=v) for r, v in x.kontakt]
            )
            for x in k.z_plikow[: karta_klienta.MAX_WIERSZY]
        ],
        z_plikow_razem=len(k.z_plikow),
        kroki=[KrokApi.model_validate(x) for x in k.kroki],
        zrobione=[KrokApi.model_validate(x) for x in k.zrobione],
        wplaty=[
            WplataApi.model_validate(x).model_copy(update={"spozniona": x.po_terminie(dzis)})
            for x in k.wplaty[: karta_klienta.MAX_WPLAT]
        ],
        wplat_razem=len(k.wplaty),
        sumy=[SumaApi.model_validate(x) for x in k.sumy],
        bez_statusu=k.bez_statusu,
        wiedza=[WiedzaApi.model_validate(x) for x in k.wiedza],
        inne=[
            ZListyApi(
                skad=SkadApi.model_validate(x.skad),
                razem=x.razem,
                wiersze=[
                    WierszApi(nr=nr, pola=[PoleApi(nazwa=c.nazwa, typ=c.typ, wartosc=v) for c, v in pola])
                    for nr, pola in x.wiersze
                ],
            )
            for x in k.inne
        ],
    )
