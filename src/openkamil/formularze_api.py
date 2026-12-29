"""Formularz Kamila w rozmowie w aplikacji i na telefonie: pokaż, wyślij, „Zdecyduj sam”.

Kafelek pyta o swój stan, więc odpowiedź z okna widać też na telefonie i odwrotnie. Wypełniony drugi raz nic nie robi.
Formularze z komunikatorów tędy nie wychodzą: tam wypełnia je osoba, której Kamil zadał pytanie."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi import Path as Sciezka
from pydantic import BaseModel, Field

from openkamil import formularz, formularze_okna, pliki_zlecen, pytania, tajne_pole
from openkamil.ai.api import tylko_lokalnie
from openkamil.rutyny import aplikacja
from openkamil.zdania_serwera import tu

router = APIRouter(prefix="/ai/formularze", tags=["formularze"], dependencies=[Depends(tylko_lokalnie)])

IdFormularza = Annotated[str, Sciezka(max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
NIE_MA = tu("Tego formularza już nie ma. Napisz do Kamila w tej rozmowie, a zapyta jeszcze raz.")
BEZ_PLIKU = tu("Nie mam pliku „{}”. Dołącz go jeszcze raz.")


class PoleApi(BaseModel):
    nazwa: str
    rodzaj: str
    opcje: list[str]
    propozycja: str
    na_zewnatrz: bool  # Kamil nie wybierze tego sam
    cel: str = ""  # tylko pole tajne: strona, do której jest hasło, albo nazwa i adres usługi
    aplikacja: str = ""  # klucz do tej podłączonej usługi; okno zapisuje go przez /ai/aplikacje/{id}/klucz
    zapisane: bool = False  # hasło jest już w Hasłach Kamila; samego hasła serwer nie ma
    odpowiedz: str | None = None  # dopiero po wypełnieniu; None: puste albo wybiera Kamil


class FormularzApi(BaseModel):
    id: str
    tytul: str
    stan: Literal["czeka", "gotowe", "wygaslo"]
    pola: list[PoleApi]
    zdaniem: bool = False  # osoba odpisała zwykłą wiadomością zamiast wypełniać


class Wypelniony(BaseModel):
    wartosci: dict[int, str] = Field(default_factory=dict, max_length=formularz.MAX_POL)
    decyduj: bool = False  # „Zdecyduj sam”
    zlecenie: str = Field("", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")  # rozmowa, do której poszły pliki


class BladPola(BaseModel):
    pole: int
    blad: str


class WynikApi(BaseModel):
    ok: bool
    tekst: str
    bledy: list[BladPola] = []
    formularz: FormularzApi


def _ankieta(id_: str) -> pytania.Ankieta:
    a = pytania.ankieta(id_)
    if a is None or not a.formularz or a.miejsce is None or a.miejsce.kanal != aplikacja.KANAL:
        raise HTTPException(404, NIE_MA)
    return a


def _opis(a: pytania.Ankieta) -> FormularzApi:
    odpowiedzi = [*a.odpowiedzi, *[""] * len(a.pytania)] if a.stan != pytania.CZEKA else [""] * len(a.pytania)
    return FormularzApi(
        id=a.id,
        tytul=a.tytul,
        stan={pytania.CZEKA: "czeka", pytania.GOTOWE: "gotowe"}.get(a.stan, "wygaslo"),
        pola=[
            PoleApi(
                nazwa=p.tekst,
                rodzaj=p.rodzaj,
                opcje=list(p.opcje),
                propozycja=p.propozycja,
                na_zewnatrz=p.na_zewnatrz,
                cel=tajne_pole.pokaz(p.cel) if (usluga := tajne_pole.aplikacja(p.cel)) else p.cel,
                aplikacja=usluga,
                zapisane=bool(p.cel)
                and (o in pytania.ZAPISANO or (a.stan == pytania.CZEKA and tajne_pole.zapisane(p.cel))),
                odpowiedz=o if o and o not in pytania.BEZ_WYBORU else None,
            )
            for p, o in zip(a.pytania, odpowiedzi, strict=False)
        ],
        zdaniem=bool(a.napisal),
    )


def _wybrane(a: pytania.Ankieta, o: Wypelniony) -> dict[int, list[Path]]:
    """Pliki wskazane w polach. Okno i telefon wysłały je przed chwilą do załączników tej rozmowy."""
    wynik: dict[int, list[Path]] = {}
    for i, p in enumerate(a.pytania):
        nazwy = [n for n in (o.wartosci.get(i) or "").split(formularz.KILKA) if n] if p.rodzaj == formularz.PLIK else []
        if nazwy:
            k = pliki_zlecen.katalog_wejscia(o.zlecenie) if o.zlecenie else None
            wynik[i] = [k / Path(n).name if k is not None else Path(n) for n in nazwy]
    return wynik


@router.get("/osoby", response_model=list[str])
def osoby() -> list[str]:
    """Podpowiedzi do pola „osoba”: imiona z zespołu w Slacku. Bez Slacka lista jest pusta, a pole przyjmuje tekst."""
    from openkamil.ai.api import _slack_do_zaproszen
    from openkamil.kanaly import slack_zaproszenia

    try:
        return [o["nazwa"] for o in slack_zaproszenia.ludzie(*_slack_do_zaproszen()) or []]
    except HTTPException:  # Slack nie jest podłączony
        return []


@router.get("/{id_}", response_model=FormularzApi)
def formularz_z_rozmowy(id_: IdFormularza) -> FormularzApi:
    return _opis(_ankieta(id_))


@router.post("/{id_}", response_model=WynikApi)
def wyslij(id_: IdFormularza, o: Wypelniony) -> WynikApi:
    a = _ankieta(id_)
    if o.decyduj:
        r = formularz.zdecyduj_sam(id_, a.kto)
        return WynikApi(ok=r.ok, tekst=r.tekst, formularz=_opis(a))
    pliki, katalog = _wybrane(a, o), None
    if a.stan == pytania.CZEKA:
        brak = [BladPola(pole=i, blad=tu(BEZ_PLIKU, p.name)) for i, ps in pliki.items() for p in ps if not p.is_file()]
        if brak:
            return WynikApi(ok=False, tekst=brak[0].blad, bledy=brak, formularz=_opis(a))
        if pliki and not formularze_okna.z_rozmowy(id_) and not formularz.bledy(id_, o.wartosci, a.kto):
            # Stałe zadanie nie sięga do załączników rozmowy: dostaje własne kopie.
            katalog = Path(tempfile.mkdtemp(prefix="formularz-"))
            for p in {p for ps in pliki.values() for p in ps}:
                shutil.copy2(p, katalog / p.name)
    r = formularz.wyslij(id_, o.wartosci, a.kto, katalog)
    if not r.ok and katalog is not None:
        shutil.rmtree(katalog, ignore_errors=True)
    bledy = [BladPola(pole=i, blad=t) for i, t in r.bledy.items()]
    return WynikApi(ok=r.ok, tekst=r.tekst, bledy=bledy, formularz=_opis(a))


@router.post("/{id_}/wypelniam")
def wypelniam(id_: IdFormularza) -> dict[str, bool]:
    """Osoba zaczęła wpisywać: cisza liczy się dłużej, żeby Kamil nie zdecydował w połowie wypełniania."""
    _ankieta(id_)
    pytania.wypelnia(id_)
    return {"ok": True}
