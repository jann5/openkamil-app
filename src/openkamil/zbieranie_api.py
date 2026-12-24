"""Odpowiedzi na „Pytanie do osób” (zbieranie.py) w oknie aplikacji: kto odpowiedział, na kogo Kamil czeka i „Zakończ
teraz”. Pytanie zadaje i podsumowanie wysyła zegar stałych zadań; tu się je tylko ogląda i kończy przed czasem.

Okno widzi właściciel tego komputera. Odpowiedzi czyta osoba, która pytała albo zatwierdziła pytanie, tak samo jak
w rozmowie z Kamilem (`zbieranie.moje`). Cudze pytanie pokazuje więc same liczby, bez imion i słów."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from openkamil import zbieranie
from openkamil.ai.api import tylko_lokalnie
from openkamil.db import sesja
from openkamil.db.modele import OdpowiedzZbierania, RundaZbierania, Zbieranie
from openkamil.rutyny_api import NIE_MA, _z_okna_aplikacji

log = logging.getLogger(__name__)
router = APIRouter(prefix="/ai/rutyny", tags=["rutyny"], dependencies=[Depends(tylko_lokalnie)])

RUND = 20  # tyle ostatnich pytań do wyboru
JUZ_ZAKONCZONE = "To pytanie jest już zakończone. Podsumowanie znajdziesz tam, gdzie Kamil miał je wysłać."
CUDZE = "To pytanie zadała inna osoba, więc zakończyć może je tylko ona. Wystarczy, że poprosi o to Kamila w rozmowie."


class OsobaApi(BaseModel):
    imie: str
    stan: Literal["nowa", "czeka", "odpowiedz", "odmowa", "nie_doszlo"]
    wybor: str | None = None  # kliknięta gotowa odpowiedź
    slowa: str = ""
    kiedy: datetime | None = None
    powod: str | None = None  # dlaczego pytanie nie doszło


class RundaApi(BaseModel):
    id: int
    poczatek: datetime
    termin: datetime
    stan: Literal["zbiera", "wysyla", "wyslane", "nieudane"]


class OdpowiedziApi(BaseModel):
    pytanie: str
    opcje: list[str]
    dokad: str | None  # kanał na podsumowanie; None: prywatnie do osoby, która pytała
    moje: bool
    pytam_ja: bool  # pytanie jest od właściciela komputera, a nie od kogoś, komu je tylko zatwierdził
    osob: int
    odpowiedzialo: int
    osoby: list[OsobaApi]  # puste, gdy pytała inna osoba
    runda: RundaApi | None  # pokazana; None: Kamil jeszcze nie pytał
    rundy: list[RundaApi]  # od najnowszej


def _wlasciciela(*kto: str) -> bool:
    from openkamil.zgody import _jest_wlascicielem

    return any(_jest_wlascicielem(k) for k in kto)


def _runda(r: RundaZbierania) -> RundaApi:
    stan = {zbieranie.WYSLANE: "wyslane", zbieranie.NIEUDANE: "nieudane", zbieranie.WYSYLA: "wysyla"}.get(r.wynik)
    if stan is None:  # po terminie zegar za chwilę wyśle podsumowanie
        po = r.zamknieta is not None or zbieranie._utc(r.termin) <= zbieranie._teraz()
        stan = "wysyla" if po else "zbiera"
    return RundaApi(id=r.id, poczatek=zbieranie._utc(r.poczatek), termin=zbieranie._utc(r.termin), stan=stan)


def _czytelnie(z: Zbieranie, tekst: str | None) -> str | None:
    """Wzmianki z komunikatora imionami. Bez połączenia zostaje to, co przyszło."""
    if not tekst or "<" not in tekst:
        return tekst
    try:
        from openkamil.kanaly import slack_wpis

        return slack_wpis.czytelny(z.pyta, tekst)
    except Exception:  # noqa: BLE001  (imię we wzmiance to ozdoba, odpowiedź ma się pokazać)
        log.warning("zbieranie %s: wzmianki bez imion", z.id)
        return tekst


def _osoba(z: Zbieranie, o: OdpowiedzZbierania) -> OsobaApi:
    return OsobaApi(
        imie=o.imie,
        stan=zbieranie.CZEKA if o.stan == zbieranie.PYTAM else o.stan,
        wybor=_czytelnie(z, o.wybor),
        slowa=_czytelnie(z, zbieranie.slowa(o)) or "",
        kiedy=zbieranie._utc(o.kiedy),
        powod=o.powod,
    )


def _wczytaj(id_: int) -> tuple[Zbieranie, list[RundaZbierania]]:
    with sesja() as s:
        z = s.scalars(select(Zbieranie).where(Zbieranie.rutyna == id_, Zbieranie.odwolane.is_(False))).first()
        if z is None:
            raise HTTPException(404, NIE_MA)
        rundy = s.scalars(
            select(RundaZbierania)
            .where(RundaZbierania.zbieranie == z.id)
            .order_by(RundaZbierania.id.desc())
            .limit(RUND)
        ).all()
        s.expunge_all()
        return z, list(rundy)


@router.get("/{id_}/odpowiedzi", response_model=OdpowiedziApi)
def odpowiedzi(id_: int, runda: Annotated[int | None, Query(ge=1)] = None):
    """Bez `runda` ostatnia. Rundę, której już nie ma (odpowiedzi trzymamy miesiąc), też zastępuje ostatnia."""
    z, rundy = _wczytaj(id_)
    moje = _wlasciciela(z.pyta, z.kto)
    wybrana = next((r for r in rundy if r.id == runda), rundy[0] if rundy else None)
    dane = zbieranie.runda_z_osobami(wybrana.id) if wybrana is not None else None
    if dane is not None:
        wiersze = dane[2]
        osoby = [_osoba(z, o) for o in wiersze] if moje else []
        osob, odpowiedzialo = len(wiersze), sum(o.stan == zbieranie.ODPOWIEDZ for o in wiersze)
    else:
        lista = zbieranie.osoby_z_listy(z)
        osoby = [OsobaApi(imie=o["imie"], stan=zbieranie.NOWA) for o in lista] if moje else []
        osob, odpowiedzialo = len(lista), 0
    cel = json.loads(z.cel or "{}")
    return OdpowiedziApi(
        pytanie=_czytelnie(z, z.pytanie) or "",
        opcje=[_czytelnie(z, o) or "" for o in zbieranie.opcje(z)],
        dokad=(cel.get("nazwa") or None) if cel.get("rozmowa") else None,
        moje=moje,
        pytam_ja=_wlasciciela(z.pyta),
        osob=osob,
        odpowiedzialo=odpowiedzialo,
        osoby=osoby,
        runda=_runda(wybrana) if wybrana is not None else None,
        rundy=[_runda(r) for r in rundy],
    )


@router.post("/{id_}/odpowiedzi/zakoncz", response_model=OdpowiedziApi, dependencies=[Depends(_z_okna_aplikacji)])
def zakoncz(id_: int):
    """Podsumowanie z tego, co już jest. Drugie kliknięcie nic nie psuje: termin i tak już minął."""
    z, _ = _wczytaj(id_)
    if not _wlasciciela(z.pyta, z.kto):
        raise HTTPException(403, CUDZE)
    if not zbieranie.zakoncz_teraz(id_):
        raise HTTPException(409, JUZ_ZAKONCZONE)
    return odpowiedzi(id_)
