"""Ustawienia › Urządzenia w oknie na tym komputerze: kod QR, prośby z cyframi, wstrzymanie, odłączenie i konto.

Tylko z okna aplikacji. Telefon nie ma tu wstępu: swoje decyzje podpisuje i wysyła szyfrowanym kanałem."""

from __future__ import annotations

import re
from typing import Annotated, Literal

import segno
from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field

from openkamil.ai.api import _tylko_okno_aplikacji
from openkamil.zdania_serwera import tu

from . import wlaczone
from .komputer import Komputer
from .konto import BladKonta

router = APIRouter(prefix="/ai/urzadzenia", tags=["urządzenia"], dependencies=[Depends(_tylko_okno_aplikacji)])

Urzadzenie = Annotated[str, Path(pattern=r"^[0-9a-f]{16}$")]
Nr = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Jezyk = Literal["pl", "en"]

ZALOGUJ = "Zaloguj się jeszcze raz."
NIE_CZEKA = "Ta prośba już nie czeka."
BRAK_KONTA = "Konto OpenKamil nie odpowiada. Połączone urządzenia działają dalej. Spróbuj jeszcze raz za chwilę."


class Wpis(BaseModel):
    id: str
    nazwa: str
    dodano: str
    ostatnio: str | None = None
    zaufane: bool = Field(description="może wpuszczać i odłączać inne urządzenia")
    wstrzymane: bool
    prosi: bool = Field(description="wstrzymane urządzenie prosi o powrót")
    klucz_czeka: str | None = Field(None, description="starszy telefon czeka na potwierdzenie; oddaj w /zaufaj")
    konto: str | None = Field(None, description="numer tego urządzenia na koncie; ten sam co w /konto")


class Czeka(BaseModel):
    nr: str
    nazwa: str
    stan: Literal["czeka", "przerwana", "wpuszczone", "koniec"]
    powod: str = ""
    zostalo_prob: int
    zostalo_s: int


class CzekaZmiana(BaseModel):
    co: Literal["usun", "mail"]
    kiedy: str | None = Field(None, description="brak daty: usunięcie czeka na decyzję przy komputerze `komputer`")
    komputer: str | None = Field(
        None, description="nazwa komputera, który założył konto, gdy prośba przyszła bez niego"
    )
    odezwal: bool = Field(False, description="tamten komputer odezwał się po prośbie, więc sama się nie wykona")


class DoUsuniecia(BaseModel):
    """Ktoś zalogowany na innym urządzeniu prosi o usunięcie konta założonego na tym komputerze."""

    konto: str
    mail: str
    od: int = Field(description="kiedy poprosił; oddaj bez zmian w /konto/decyzja")


class KontoZalozone(BaseModel):
    """Konto założone na tym komputerze, z którego go wylogowano. Usunąć je można tu dalej, bez logowania."""

    mail: str
    zmieni_mail: bool = Field(description="false: komputer jest odłączony, więc mail zmieni dopiero po zalogowaniu")


class Stan(BaseModel):
    wlaczone: bool
    konto: str | None = Field(None, description="mail konta; brak: komputer nie jest na koncie")
    urzadzenia: list[Wpis] = []
    prosby: list[Czeka] = []
    kod_s: int = Field(0, description="ile sekund działa jeszcze pokazany kod; 0: zużyty albo wygasł")
    zmiana: CzekaZmiana | None = None
    usuniecia: list[DoUsuniecia] = []
    zalozone: KontoZalozone | None = None


class Kod(BaseModel):
    adres: str
    qr_svg: str
    wazny_s: int


class Cyfry(BaseModel):
    cyfry: str = Field(max_length=12, description="cztery cyfry z ekranu nowego urządzenia")


class PoCyfrach(BaseModel):
    ok: bool
    kod: Literal["", "zle_cyfry", "nie_czeka", "pelno"] = ""
    zostalo: int = 0
    urz: str = ""


class ToNieJa(BaseModel):
    wylogowane: bool = Field(description="czy konto zakończyło sesję tamtego urządzenia")


class Klucz(BaseModel):
    klucz: str = Field(pattern=r"^[0-9a-f]{64}$")


class Mail(BaseModel):
    mail: str = Field(max_length=254)
    jezyk: Jezyk = "pl"


class KodZMaila(BaseModel):
    kod: str = Field(max_length=20)
    jezyk: Jezyk = "pl"


class Wyslany(BaseModel):
    wazny_s: int
    nowy_za_s: int


class NaKoncie(BaseModel):
    mail: str


class Potwierdza(BaseModel):
    id: str
    nazwa: str
    ten: bool = False


class NowyMail(BaseModel):
    nowy: str = Field(max_length=254)
    jezyk: Jezyk = "pl"


class Nadany(BaseModel):
    wazny_s: int


class PoZmianie(BaseModel):
    mail: str | None = None
    czeka: str | None = Field(None, description="konto bez komputera: zmiana wykona się dopiero wtedy")


class WJezyku(BaseModel):
    jezyk: Jezyk = "pl"


class KontoDoUsuniecia(WJezyku):
    mail: str = Field("", max_length=320, description="konto, które człowiek widział w pytaniu")


class PoUsunieciu(BaseModel):
    usuniete: bool
    czeka: str | None = Field(None, description="konto bez komputera: usunie się dopiero wtedy")


class Decyzja(BaseModel):
    konto: str = Field(max_length=80)
    od: int
    usun: bool = Field(description="false: konto zostaje, a prośba znika")
    jezyk: Jezyk = "pl"


class KomputerKonta(BaseModel):
    id: str
    nazwa: str
    ostatnio: str | None = None
    zalogowane: bool = False
    ten: bool = False
    serwer: bool = False
    odlaczony: bool = False


class UrzadzenieKonta(BaseModel):
    id: str
    nazwa: str
    rodzaj: str = "przegladarka"
    ostatnio: str | None = None
    zalogowane: bool = False
    wejscie: str | None = None


class ListaKonta(BaseModel):
    """Co widzi konto. Kto naprawdę ma dostęp do tego komputera, mówi `GET /ai/urzadzenia`."""

    mail: str
    potwierdza: Potwierdza | None = Field(None, description="komputer, który potwierdza zmianę maila i usunięcie konta")
    zmiana: CzekaZmiana | None = None
    komputery: list[KomputerKonta] = []
    urzadzenia: list[UrzadzenieKonta] = []


def _komputer() -> Komputer:
    from openkamil.telefon import telefony

    if not wlaczone() or (k := telefony().urzadzenia) is None:
        raise HTTPException(404, tu("Łączenie urządzeń jest na razie wyłączone."))
    return k


Moj = Annotated[Komputer, Depends(_komputer)]


def _z_konta(f, *a):
    try:
        return f(*a)
    except BladKonta as e:
        # X-Krok mówi oknu, co się stało, żeby napisało to po swojemu i podpowiedziało następny krok.
        status = e.status if 400 <= e.status < 500 else 503
        raise HTTPException(
            status,
            e.tekst or tu({"zaloguj": ZALOGUJ, "nie_czeka": NIE_CZEKA, "inne_konto": NIE_CZEKA}.get(e.kod, BRAK_KONTA)),
            headers={"X-Krok": _krok(e.kod)},
        ) from None


def _krok(kod: str) -> str:
    return kod if re.fullmatch(r"[a-z_]{1,40}", kod) else "awaria"


@router.get("")
def stan() -> Stan:
    return Stan(wlaczone=True, **_komputer().stan()) if wlaczone() else Stan(wlaczone=False)


@router.post("/kod")
def kod(k: Moj) -> Kod:
    try:
        d = k.kod()
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    qr = segno.make(d["adres"], error="m").svg_inline(omitsize=True, border=4, dark="#0c1030")
    return Kod(**d, qr_svg=qr)


@router.delete("/kod", status_code=204)
def schowaj_kod(k: Moj) -> None:
    k.kody.skasuj()


@router.post("/prosby/{nr}/wpusc")
def wpusc(nr: Nr, c: Cyfry, k: Moj) -> PoCyfrach:
    return PoCyfrach(**k.wpusc(nr, c.cyfry))


@router.post("/prosby/{nr}/to-nie-ja")
def to_nie_ja(nr: Nr, k: Moj) -> ToNieJa:
    w = k.to_nie_ja(nr)
    if not w["ok"]:
        raise HTTPException(409, tu(NIE_CZEKA))
    return ToNieJa(wylogowane=w["wylogowane"])


def _zrobione(ok: bool) -> None:
    if not ok:
        raise HTTPException(404, tu("Nie ma takiego urządzenia."))


@router.post("/{urz}/wstrzymaj", status_code=204)
def wstrzymaj(urz: Urzadzenie, k: Moj) -> None:
    _zrobione(k.wstrzymaj(urz))


@router.post("/{urz}/wznow", status_code=204)
def wznow(urz: Urzadzenie, k: Moj) -> None:
    _zrobione(k.wznow(urz))


@router.delete("/{urz}", status_code=204)
def odlacz(urz: Urzadzenie, k: Moj) -> None:
    _zrobione(k.odlacz_na_dobre(urz))


@router.post("/{urz}/zaufaj", status_code=204)
def zaufaj(urz: Urzadzenie, c: Klucz, k: Moj) -> None:
    _zrobione(k.zaufaj(urz, c.klucz))


@router.get("/konto")
def konto(k: Moj) -> ListaKonta:
    return ListaKonta(**_z_konta(k.lista_konta))


@router.post("/konto/kod")
def kod_na_maila(m: Mail, k: Moj) -> Wyslany:
    return Wyslany(**_z_konta(k.wyslij_kod_konta, m.mail, m.jezyk))


@router.post("/konto/wejscie")
def wejdz_na_konto(m: KodZMaila, k: Moj) -> NaKoncie:
    return NaKoncie(**_z_konta(k.zaloguj_na_konto, m.kod, m.jezyk))


@router.post("/konto/wyloguj", status_code=204)
def wyloguj(k: Moj) -> None:
    k.wyloguj_z_konta()


@router.post("/konto/wyloguj-wszedzie", status_code=204)
def wyloguj_wszedzie(k: Moj) -> None:
    _z_konta(k.wyloguj_wszedzie)


@router.post("/konto/{id_konta}/odlacz", status_code=204)
def odlacz_na_koncie(id_konta: Annotated[str, Path(pattern=r"^[\w-]{1,80}$")], k: Moj) -> None:
    """Komputer albo urządzenie z konta, którego nie ma na liście tego komputera."""
    _z_konta(k.odlacz_na_koncie, id_konta)


@router.post("/konto/mail")
def zmien_mail(m: NowyMail, k: Moj) -> Nadany:
    return Nadany(**_z_konta(k.zmien_mail, m.nowy, m.jezyk))


@router.post("/konto/mail/kod")
def potwierdz_mail(m: KodZMaila, k: Moj) -> PoZmianie:
    return PoZmianie(**_z_konta(k.potwierdz_mail, m.kod, m.jezyk))


@router.post("/konto/usun")
def usun_konto(m: KontoDoUsuniecia, k: Moj) -> PoUsunieciu:
    """Konto znika, a rozmowy, pliki i Kamil na tym komputerze zostają."""
    return PoUsunieciu(**_z_konta(k.usun_konto, m.jezyk, m.mail))


@router.post("/konto/odwolaj", status_code=204)
def odwolaj_zmiane(k: Moj) -> None:
    _z_konta(k.odwolaj_zmiane)


@router.post("/konto/decyzja")
def rozstrzygnij(d: Decyzja, k: Moj) -> PoUsunieciu:
    """Decyzja o prośbie z `usuniecia`. Podpisuje ją klucz tego komputera, więc działa też po wylogowaniu."""
    return PoUsunieciu(usuniete=_z_konta(k.zalozone.rozstrzygnij, d.konto, d.od, d.usun, d.jezyk))
