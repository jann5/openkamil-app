"""Jeden spis tego, co Kamil zaproponował sam: stałe zadania i przypomnienia, o które nikt nie prosił.

Każda propozycja była kartą w innej rozmowie, więc pominięta ginęła: Kamil drugi raz o to samo nie pyta. Tu są wszystkie
razem: te, które czekają na decyzję, i te, które człowiek pominął albo które wygasły. Spis powstaje z zapisanych kart, bez
osobnej kopii. Pominiętą można pokazać jeszcze raz: powstaje nowa taka sama karta, a zgoda jest jak zawsze na niej."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import or_, select

from openkamil import szkice
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import Pora
from openkamil.rutyny.propozycja_przypomnien import LISTA
from openkamil.rutyny.propozycja_przypomnien import NAZWA as PRZYPOMNIENIA
from openkamil.rutyny.rytm import PROPOZYCJA as RUTYNA
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NARZEDZIE = "propozycje_lista"
RODZAJE = {RUTYNA: "stałe zadanie", PRZYPOMNIENIA: "przypomnienia"}  # narzędzie, którego karta jest propozycją Kamila
JAK_DLUGO = timedelta(days=90)  # starsza pominięta propozycja jest już zwykle o czymś nieaktualnym
MAX_POMINIETYCH = 30

CZEKA, POMINIETA, WYGASLA = "czeka na decyzję", "pominięta", "wygasła bez odpowiedzi"


def _teraz() -> datetime:
    return datetime.now(UTC)


def _moga_ruszyc(argumenty: dict) -> bool:
    """Przynajmniej jeden termin z karty jest jeszcze przed nami."""
    pory = [x["pora"] for x in argumenty[LISTA]] if LISTA in argumenty else [argumenty["_pora"]]
    for zapis in pory:
        try:
            Pora.z_json(str(zapis)).nastepna(_teraz(), argumenty["_strefa"])
        except ValueError:  # jednorazowy termin minął albo zadanie miało działać do dnia, który był
            continue
        return True
    return False


def _pominieta(sz: szkice.WidokSzkicu) -> bool:
    if sz.stan == szkice.ODRZUCONY:  # z uwagą: człowiek dostał poprawioną kartę; zdjęta przez program: nie odmówił
        return not sz.zdjal_program and (not sz.uwaga or bool(sz.wycofana))
    return sz.stan == szkice.WYGASL or sz.stan == szkice.CZEKA


def lista(kto: str = WLASCICIEL) -> tuple[list[szkice.WidokSzkicu], list[szkice.WidokSzkicu]]:
    """(czekające, pominięte) tej osoby, najnowsze pierwsze. O tym samym tylko ostatnia karta: gdy ją zatwierdzono,
    wcześniejsze też znikają."""
    with sesja() as s:
        karty = s.scalars(
            select(Szkic)
            .where(
                Szkic.narzedzie.in_(RODZAJE),
                or_(Szkic.kto == kto, Szkic.osoba == kto),
                Szkic.utworzono > _teraz() - JAK_DLUGO,
            )
            .order_by(Szkic.id.desc())
        ).all()
        widoki = [szkice._widok(x) for x in karty]  # noqa: SLF001
    czekaja, pominiete, byly = [], [], set()
    for sz in widoki:
        o_czym = json.dumps(
            [sz.narzedzie, *(sz.argumenty.get(k) for k in ("tresc", "_pora", LISTA))], ensure_ascii=False
        )
        if o_czym in byly:
            continue
        byly.add(o_czym)
        if sz.stan == szkice.CZEKA and szkice._utc(sz.utworzono) > _teraz() - szkice.WAZNOSC:  # noqa: SLF001
            czekaja.append(sz)
        elif _pominieta(sz) and _moga_ruszyc(sz.argumenty):
            pominiete.append(sz)
    return czekaja, pominiete[:MAX_POMINIETYCH]


def pokaz_znowu(id_: int, kto: str = WLASCICIEL, miejsce: Miejsce | None = None) -> szkice.WidokSzkicu:
    """Nowa karta z tą samą treścią. Gdy ta propozycja już czeka, ta sama karta, a nie druga obok."""
    czekaja, pominiete = lista(kto)
    if (czeka := next((x for x in czekaja if x.id == id_), None)) is not None:
        return czeka
    if all(x.id != id_ for x in pominiete):
        raise BladPamieci(
            dwa("Tej propozycji nie ma już na liście: jest nieaktualna albo decyzja już zapadła. Odśwież listę.")
        )
    if len(szkice.czekajace(kto)) >= szkice.MAX_CZEKAJACYCH:
        raise BladPamieci(dwa("Na Twoją zgodę czeka już bardzo dużo kart. Zatwierdź albo odrzuć część z nich."))
    with sesja() as s:
        stara = s.get(Szkic, id_)
        argumenty = json.loads(stara.argumenty)
        argumenty.pop(szkice._PASEK, None)  # noqa: SLF001
        nowa = Szkic(
            kto=stara.kto,
            osoba=stara.osoba,
            zespol=stara.zespol,
            autor=stara.autor,
            narzedzie=stara.narzedzie,
            argumenty=json.dumps(argumenty, ensure_ascii=False),
            tytul=stara.tytul,
            podglad=stara.podglad,
            stan=szkice.CZEKA,
            kanal=miejsce.kanal if miejsce else None,
            rozmowa=miejsce.rozmowa if miejsce else None,
            watek=miejsce.watek if miejsce else None,
            utworzono=_teraz(),
        )
        s.add(nowa)
        s.flush()
        return szkice._widok(nowa)  # noqa: SLF001


# --- narzędzie Kamila ------------------------------------------------------------------------------------------------
def _dla(p: Praca) -> bool:
    from openkamil import dawne_rozmowy

    return dawne_rozmowy._prywatnie(p) and dawne_rozmowy._wlasciciel(p)


def _wiersz(sz: szkice.WidokSzkicu, stan: str) -> str:
    co = " · ".join(" ".join(x.split()) for x in sz.podglad.splitlines()[:3] if x.strip())
    return f"- nr {sz.id}, {RODZAJE[sz.narzedzie]}, {stan}, {sz.utworzono:%d.%m.%Y}: {sz.tytul} {co[:300]}"


def _wykonaj(p: Praca, a: dict) -> str:
    if (nr := a.get("pokaz")) is not None:
        sz = pokaz_znowu(int(nr), miejsce=p.miejsce)
        if sz.id not in p.szkice:
            p.szkice.append(sz.id)
        return (
            f"Karta „{sz.tytul}” jest znowu przed osobą i czeka na jej kliknięcie. Napisz o tym jednym zdaniem; do tej "
            "chwili nic nie jest ustawione."
        )
    czekaja, pominiete = lista()
    if not czekaja and not pominiete:
        return "Nie ma żadnych propozycji: niczego ostatnio nie zaproponowałeś albo wszystkie są już ustawione."
    return "\n".join(
        [
            *(_wiersz(x, CZEKA) for x in czekaja),
            *(_wiersz(x, WYGASLA if x.stan != szkice.ODRZUCONY else POMINIETA) for x in pominiete),
            tu(
                "Ten sam spis osoba ma w aplikacji: Zaplanowane › Propozycje Kamila (po angielsku: Scheduled › Kamil's "
                "suggestions). Gdy chce którejś z nich, pokaż jej kartę polem pokaz."
            ),
        ]
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            "Spis stałych zadań i przypomnień, które Kamil sam tej osobie zaproponował, a które nie są ustawione: "
            "czekają na decyzję, zostały pominięte albo wygasły. Na „co mi proponowałeś?” i „jednak ustaw to, co "
            "wtedy chciałeś”. To, co już działa, pokazuje rutyny_lista.",
            {"pokaz": ("integer", False, "nr propozycji ze spisu: pokazuje jej kartę jeszcze raz, do zatwierdzenia")},
            _wykonaj,
            w_katalogu=True,
            powtarzalne=True,
            dla=_dla,
            poza_dla="propozycje widzi tylko ich właściciel w swojej prywatnej rozmowie",
        )
    ]
