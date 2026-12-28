"""Ustawienia › Urządzenia i pasek na tym komputerze: łączenie, odłączanie, zadania w toku, „Zatrzymaj”.

„przyjmuje” to strona domu (zadania przychodzą tutaj), „zleca” to strona laptopa (ten komputer prosi inny).
Z telefonu działa tylko to, co wpuszcza `telefon_api`: podgląd, odłączenie, ponowne potwierdzenie i zatrzymanie."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field

from openkamil.ai.api import _tylko_okno_aplikacji
from openkamil.zdania_serwera import tu

from . import uslugi, wlaczone
from .dom import ZYWE, Dom
from .laptop import Blad, Laptop

router = APIRouter(prefix="/ai/drugi-komputer", tags=["drugi komputer"], dependencies=[Depends(_tylko_okno_aplikacji)])

Urzadzenie = Annotated[str, Path(pattern=r"^[0-9a-f]{16}$")]
Numer = Annotated[str, Path(pattern=r"^[0-9a-f]{16}$")]


class ParowanieDomu(BaseModel):
    stan: Literal["brak", "czeka", "cyfry"]
    zostalo_s: int = 0
    laptop: str = ""
    cyfry: str = ""


class ParowanieLaptopa(BaseModel):
    stan: Literal["brak", "laczy", "cyfry", "czeka_na_dom", "gotowe", "blad"]
    dom: str = ""
    cyfry: str = ""
    blad: str = ""


class KomputerKtoryZleca(BaseModel):
    id: str
    nazwa: str
    dodano: int
    ostatnio: int
    do_potwierdzenia: bool
    dziala: bool


class KomputerWDomu(BaseModel):
    id: str
    nazwa: str
    dodano: int
    wlaczony: bool
    dziala: bool


class ZadaniePrzyjete(BaseModel):
    numer: str
    laptop: str
    stan: str
    przyjeto: int


class ZadanieZlecone(BaseModel):
    numer: str
    komputer: str
    opis: str
    stan: str
    postep: str = ""
    utworzono: int


class Przyjmuje(BaseModel):
    parowanie: ParowanieDomu
    komputery: list[KomputerKtoryZleca]
    pytaj_zawsze: bool
    zadania: list[ZadaniePrzyjete]


class Zleca(BaseModel):
    parowanie: ParowanieLaptopa
    komputery: list[KomputerWDomu]
    zadania: list[ZadanieZlecone]


class Stan(BaseModel):
    wlaczone: bool
    nazwa: str = Field("", description="jak ten komputer przedstawia się drugiemu")
    przyjmuje: Przyjmuje | None = None
    zleca: Zleca | None = None


class NowyKod(BaseModel):
    kod: str
    wazny_s: int


class WklejonyKod(BaseModel):
    kod: str = Field(max_length=400)


class Cyfry(BaseModel):
    cyfry: str = Field("", max_length=6, description="cyfry z ekranu, na który człowiek patrzył")
    tak: bool


class Pytaj(BaseModel):
    tak: bool


class Ktore(BaseModel):
    numer: str | None = Field(None, pattern=r"^[0-9a-f]{16}$", description="brak: wszystkie zadania w toku")


class Tresc(BaseModel):
    slowa: list[str]
    opis: str
    tekst: str


class Pasek(BaseModel):
    wlaczone: bool
    zadania: list[ZadaniePrzyjete] = []


def _dom() -> Dom:
    if (d := uslugi.dom()) is None:
        raise HTTPException(404, tu("Drugi komputer jest na razie wyłączony."))
    return d


def _laptop() -> Laptop:
    if (x := uslugi.laptop()) is None:
        raise HTTPException(404, tu("Drugi komputer jest na razie wyłączony."))
    return x


MojDom = Annotated[Dom, Depends(_dom)]
MojLaptop = Annotated[Laptop, Depends(_laptop)]


@router.get("")
def stan() -> Stan:
    if not wlaczone():
        return Stan(wlaczone=False)
    d, x = _dom(), _laptop()
    return Stan(
        wlaczone=True,
        nazwa=x.nazwa,
        przyjmuje=Przyjmuje.model_validate(
            {
                "parowanie": d.parowanie(),
                "komputery": d.lista(),
                "pytaj_zawsze": d.pytaj_zawsze,
                "zadania": sorted(d.zadania(), key=lambda z: z["przyjeto"], reverse=True),
            }
        ),
        zleca=Zleca.model_validate({"parowanie": x.parowanie(), "komputery": x.lista(), "zadania": x.zadania()}),
    )


@router.get("/pasek")
def pasek() -> Pasek:
    """Dla paska na wierzchu: co drugi komputer robi tu w tej chwili. Bez treści prośby."""
    if (d := uslugi.dom()) is None:
        return Pasek(wlaczone=False)
    return Pasek.model_validate({"wlaczone": True, "zadania": [z for z in d.zadania() if z["stan"] in ZYWE]})


# --- ten komputer przyjmuje zadania -----------------------------------------------------------------


@router.post("/kod")
def nowy_kod(d: MojDom) -> NowyKod:
    try:
        return NowyKod(**d.nowy_kod())
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@router.post("/cyfry", status_code=204)
def potwierdz(c: Cyfry, d: MojDom) -> None:
    """„To mój laptop” albo „To nie ja” (także zamknięcie okna z kodem, zanim ktoś go użył)."""
    if d.potwierdz(c.cyfry, c.tak) is None and c.tak:
        raise HTTPException(409, tu("Ten kod już nie działa. Zrób nowy."))


@router.put("/pytaj", status_code=204)
def pytaj(p: Pytaj, d: MojDom) -> None:
    d.ustaw_pytaj(p.tak)


@router.delete("/przyjmuje/{urz}", status_code=204)
def odlacz_laptop(urz: Urzadzenie, d: MojDom) -> None:
    if not d.odlacz(urz):
        raise HTTPException(404, tu("Nie ma takiego komputera."))


@router.post("/przyjmuje/{urz}/potwierdz", status_code=204)
def potwierdz_ponownie(urz: Urzadzenie, d: MojDom) -> None:
    if not d.potwierdz_ponownie(urz):
        raise HTTPException(404, tu("Nie ma takiego komputera."))


@router.post("/zadania/zatrzymaj", status_code=204)
def zatrzymaj(k: Ktore, d: MojDom) -> None:
    d.zatrzymaj(k.numer)


@router.post("/zadania/{numer}/zacznij", status_code=204)
def zacznij(numer: Numer, d: MojDom) -> None:
    if not d.zacznij(numer):
        raise HTTPException(409, tu("To zadanie już nie czeka."))


@router.get("/zadania/{numer}")
def tresc(numer: Numer, d: MojDom) -> Tresc:
    if (t := d.tresc(numer)) is None:
        raise HTTPException(404, tu("Nie ma takiego zadania."))
    return Tresc(**t)


# --- ten komputer zleca -----------------------------------------------------------------------------


@router.post("/polacz")
def polacz(k: WklejonyKod, x: MojLaptop) -> ParowanieLaptopa:
    try:
        x.polacz(k.kod)
    except Blad as e:
        raise HTTPException(409, e.tekst) from None
    return ParowanieLaptopa(**x.parowanie())


@router.post("/polacz/cyfry")
def cyfry_na_laptopie(c: Cyfry, x: MojLaptop) -> ParowanieLaptopa:
    return ParowanieLaptopa(**x.potwierdz(c.cyfry, c.tak))


@router.delete("/polacz", status_code=204)
def anuluj(x: MojLaptop) -> None:
    x.anuluj_parowanie()


@router.delete("/zleca/{urz}", status_code=204)
def odlacz_dom(urz: Urzadzenie, x: MojLaptop) -> None:
    if not x.odlacz(urz):
        raise HTTPException(404, tu("Nie ma takiego komputera."))


@router.post("/zlecone/{numer}/zatrzymaj", status_code=204)
def zatrzymaj_zlecone(numer: Numer, x: MojLaptop) -> None:
    if x.zadanie(numer) is None:
        raise HTTPException(404, tu("Nie ma takiego zadania."))
    try:
        x.zatrzymaj(numer)
    except Blad as e:
        raise HTTPException(409, e.tekst) from None
