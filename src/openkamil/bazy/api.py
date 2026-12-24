"""Bazy danych w oknie aplikacji: lista, dodanie, sprawdzenie połączenia, zmiana, usunięcie.

Tylko z okna aplikacji na tym komputerze. Hasło przychodzi tu raz, przy dodaniu albo zmianie, i nigdy nie wraca
(okno dostaje tylko „hasło zapisane: tak”)."""

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, SecretStr

from openkamil.ai.api import _tylko_okno_aplikacji, tylko_lokalnie
from openkamil.bazy import silniki
from openkamil.bazy.polaczenia import BladBazy, Dane, Polaczenie, bazy, sprawdz_dane, z_adresu

router = APIRouter(
    prefix="/ai/bazy",
    tags=["bazy danych"],
    dependencies=[Depends(tylko_lokalnie), Depends(_tylko_okno_aplikacji)],
)


class Baza(BaseModel):
    id: str
    nazwa: str
    typ: Literal["postgres", "mysql", "sqlite"]
    opis: str
    zespol: bool = Field(description="inne osoby z zespołu też mogą czytać (zmiany zawsze tylko właściciel)")
    tylko_odczyt: bool
    usuwanie_tabel: bool = Field(description="DROP, TRUNCATE i DELETE bez WHERE dozwolone (nadal przez kartę)")
    host: str
    port: int | None
    baza: str
    uzytkownik: str
    ssl: str
    plik: str
    haslo_zapisane: bool


class DaneBazy(BaseModel):
    """Albo `adres` (postgresql://…, mysql://…), albo pola osobno. Dla SQLite tylko `plik`."""

    typ: Literal["postgres", "mysql", "sqlite"] | None = None
    adres: SecretStr | None = Field(None, description="adres połączenia; może zawierać hasło")
    host: str = Field("", max_length=253)
    port: int | None = Field(None, ge=1, le=65535)
    baza: str = Field("", max_length=200)
    uzytkownik: str = Field("", max_length=200)
    haslo: SecretStr | None = None
    ssl: Literal["", "disable", "prefer", "require", "verify-ca", "verify-full"] = ""
    plik: str = Field("", max_length=4096)

    def rozbierz(self) -> tuple[str, Dane]:
        if self.adres is not None and self.adres.get_secret_value().strip():
            typ, d = z_adresu(self.adres.get_secret_value())
            if self.haslo is not None and self.haslo.get_secret_value():
                d = replace(d, haslo=self.haslo.get_secret_value())
            if self.ssl:
                d = replace(d, ssl=self.ssl)
            return typ, d
        if self.typ is None:
            raise BladBazy("Wybierz rodzaj bazy albo wklej adres połączenia.")
        haslo = self.haslo.get_secret_value() if self.haslo is not None else ""
        return self.typ, Dane(self.host.strip(), self.port, self.baza, self.uzytkownik, haslo, self.ssl, self.plik)


class NowaBaza(DaneBazy):
    nazwa: str = Field(max_length=60)
    opis: str = Field("", max_length=500)
    zespol: bool = False
    tylko_odczyt: bool = False
    usuwanie_tabel: bool = False


class ZmianaBazy(DaneBazy):
    nazwa: str | None = Field(None, max_length=60)
    opis: str | None = Field(None, max_length=500)
    zespol: bool | None = None
    tylko_odczyt: bool | None = None
    usuwanie_tabel: bool | None = None
    zmien_dane: bool = Field(False, description="True: zapisz też nowe dane połączenia (puste hasło: zostaje stare)")


class Sprawdzenie(BaseModel):
    ok: bool
    wersja: str | None = None
    tabel: int | None = None
    administrator: bool = False
    moze_zmieniac: bool = False
    rada: str | None = Field(None, description="podpowiedź dla człowieka, np. osobny użytkownik tylko do odczytu")
    blad: str | None = None


RADA = (
    "Ten użytkownik może zmieniać dane{admin}. Bezpieczniej dać Kamilowi osobnego użytkownika tylko do odczytu, "
    "a zmiany i tak zawsze czekają na Twoje „Zatwierdź”."
)


def _sprawdz(p: Polaczenie) -> Sprawdzenie:
    try:
        w = silniki.sprawdz(p)
    except BladBazy as e:
        return Sprawdzenie(ok=False, blad=str(e))
    rada = None
    if p.typ != "sqlite" and (w["administrator"] or (w["moze_zmieniac"] and p.tylko_odczyt)):
        rada = RADA.format(admin=" i ma uprawnienia administratora" if w["administrator"] else "")
    return Sprawdzenie(ok=True, rada=rada, **w)


@router.get("", response_model=list[Baza])
def lista():
    return [p.dla_aplikacji() for p in bazy().lista()]


@router.post("", response_model=Baza)
def dodaj(b: NowaBaza):
    try:
        typ, d = b.rozbierz()
        p = bazy().dodaj(
            b.nazwa, typ, d, opis=b.opis, zespol=b.zespol, tylko_odczyt=b.tylko_odczyt, usuwanie_tabel=b.usuwanie_tabel
        )
    except BladBazy as e:
        raise HTTPException(400, str(e)) from None
    return p.dla_aplikacji()


@router.post("/sprawdz", response_model=Sprawdzenie)
async def sprawdz_nowa(b: NowaBaza):
    """Sprawdzenie przed zapisaniem: połączenie, wersja, liczba tabel i czy użytkownik może więcej niż czytać."""
    try:
        typ, d = b.rozbierz()
        d = sprawdz_dane(typ, d)
    except BladBazy as e:
        return Sprawdzenie(ok=False, blad=str(e))
    p = Polaczenie("nowa", b.nazwa or "nowa baza", typ, tylko_odczyt=b.tylko_odczyt, dane=d)
    return await run_in_threadpool(_sprawdz, p)


@router.post("/{id_}/sprawdz", response_model=Sprawdzenie)
async def sprawdz_zapisana(id_: str):
    try:
        p = bazy().daj(id_)
    except BladBazy as e:
        raise HTTPException(404, str(e)) from None
    return await run_in_threadpool(_sprawdz, p)


@router.patch("/{id_}", response_model=Baza)
def zmien(id_: str, z: ZmianaBazy):
    try:
        dane = None
        if z.zmien_dane:
            stary = bazy().daj(id_)
            typ, dane = z.model_copy(update={"typ": z.typ or stary.typ}).rozbierz()
            if typ != stary.typ:
                raise BladBazy("Rodzaju bazy nie da się zmienić. Dodaj ją jako nową bazę.")
        p = bazy().zmien(
            id_,
            dane=dane,
            nazwa=z.nazwa,
            opis=z.opis,
            zespol=z.zespol,
            tylko_odczyt=z.tylko_odczyt,
            usuwanie_tabel=z.usuwanie_tabel,
        )
    except BladBazy as e:
        raise HTTPException(400, str(e)) from None
    return p.dla_aplikacji()


@router.delete("/{id_}", status_code=204)
def usun(id_: str):
    if not bazy().usun(id_):
        raise HTTPException(404, "Nie ma takiej bazy.")
