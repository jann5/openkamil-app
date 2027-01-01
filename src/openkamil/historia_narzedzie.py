"""Narzędzie historia_pracy: Kamil odpowiada, co robił i czemu coś nie przyszło, z zapisu, a nie z domysłu.

Źródła: historia_pracy.py (kroki zleceń i uruchomienia stałych zadań), kolejka zleceń (stan i powód, także prac sprzed
tego zapisu), karty do zgody z danego zlecenia i przerwy, w których komputer był wyłączony. Czego zapis nie mówi, to
narzędzie mówi wprost.

Kto co widzi:
- odpowiedź czyta tylko osoba, która zleca: wszystkie jej zlecenia i stałe zadania, ze szczegółami. Właściciel widzi
  swoje z aplikacji i ze swoich komunikatorów; cudzych nie widać nigdy;
- odpowiedź czytają też inni: tylko ta rozmowa, z niej prace z tego wątku i własne tej osoby, bez szczegółów i bez
  prywatnych. Wynik zawsze kończy się tym samym zdaniem, więc nie zdradza, czy poza tym coś jest."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, or_, select

from openkamil import historia_pracy as hp
from openkamil import kolejka
from openkamil.dawne_rozmowy import KANALY, NAZWY, _data, _konta, _prywatnie, _skrot, _strefa, _utc, _wlasciciel, _znak
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, ZlecenieWKolejce
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.przerwanie import (
    AWARIA,
    BRAK_KONTA,
    CZAS,
    FIRMA,
    LIMIT,
    LOGOWANIE,
    LOKALNY,
    MODEL,
    NARZEDZIA,
    PLATNOSC,
    PRZECIAZENIE,
    TRESC,
)
from openkamil.wspolne import pasuje

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

MAX_PRAC, MAX_BIEGOW, MAX_ZADAN = 15, 12, 12
MAX_KROKOW, PIERWSZE = 90, 30  # w opisie jednej pracy; reszta kroków to jedna linia
PRZEJRZANE = 200  # tyle najnowszych prac przeszukujemy razem z krokami
SPOZNIENIE_S = 5 * 60
OKNO_PORY_S = 90

TYLKO_TU = (
    "Tutaj odpowiedź czytają też inni, więc pokazuję tylko prace z tego wątku i własne tej osoby z tej rozmowy, bez "
    "szczegółów. O reszcie opowiem jej w rozmowie prywatnej."
)
Z_ZAPISU = (
    "To zapis programu, a nie wspomnienie. Odpowiedz z niego; czego tu nie ma, o tym powiedz, że zapis tego nie mówi."
)
TYLKO_WLASNE = (
    "To wszystko zleciła osoba, która teraz pisze. Zleceń innych osób nie pokazuję nikomu, w żadnym narzędziu: gdy o nie "
    "pyta, powiedz jej to wprost i nie szukaj ich gdzie indziej."
)
# Powód bez nazw kont i bez treści: tyle może przeczytać każdy w wątku.
POWODY = {
    LIMIT: "skończył się limit planu AI",
    PLATNOSC: "dostawca AI odrzucił pracę z powodu planu lub płatności",
    PRZECIAZENIE: "dostawca AI był przeciążony albo chwilowo nie odpowiadał",
    LOGOWANIE: "wygasło połączenie z kontem AI",
    BRAK_KONTA: "nie było połączonego konta AI",
    MODEL: "konto AI nie przyjęło wybranego modelu",
    FIRMA: "firma nie pozwala pracować na tym koncie AI",
    NARZEDZIA: "program AI nie miał dostępu do narzędzi Kamila",
    TRESC: "dostawca AI nie przyjął treści tej prośby",
    CZAS: "praca trwała za długo na jeden raz",
    LOKALNY: "model na komputerze nie odpowiadał",
    AWARIA: "program AI nagle przestał działać",
}
STANY = {
    hp.TRWA: "w trakcie",
    hp.GOTOWE: "gotowe",
    hp.BLAD: "nie wyszło",
    hp.ZATRZYMANE: "zatrzymane przez osobę",
    hp.AWARIA: "przerwane: program został zamknięty w trakcie",
    "czeka": "czeka w kolejce",
    "w_tle": "czeka na program w tle",
    "oddaje": "zrobione, odpowiedź czeka na połączenie z komunikatorem",
    "przerwane": "przerwane i niedokończone",
}
NIEUDANE = {hp.BLAD, hp.ZATRZYMANE, hp.AWARIA, "przerwane", "oddaje"}
BIEGI = {
    hp.TRWA: "ruszyło i jeszcze trwa",
    hp.GOTOWE: "gotowe",
    hp.CICHO: "sprawdzone, nie było o czym pisać, więc bez wiadomości",
    hp.W_DRODZE: "praca zrobiona, ale wynik jeszcze nie doszedł: czeka na połączenie z komunikatorem",
    hp.BEZ_POLACZENIA: "nie ruszyło, bo komunikator nie był połączony z Kamilem",
    hp.POPRZEDNIE_TRWA: "nie ruszyło, bo poprzednie uruchomienie jeszcze się nie skończyło",
    hp.PRZERWA: "pominięte, bo zadanie ma wtedy przerwę",
    hp.AWARIA: "nie ruszyło przez błąd programu",
    hp.BLAD: "nie wyszło",
    hp.ZATRZYMANE: "zatrzymane przez osobę",
}


@dataclass(frozen=True)
class Zakres:
    prywatnie: bool
    osoby: tuple[str, ...]
    rozmowa: str
    watek: str

    def widac(self, kto: str, rozmowa: str, watek: str, prywatna: bool) -> bool:
        if self.prywatnie:
            return kto in self.osoby
        return rozmowa == self.rozmowa and not prywatna and (kto in self.osoby or watek == self.watek)


@dataclass
class Sprawa:
    """Jedna praca Kamila: z zapisu, z kolejki albo z obu naraz."""

    znak: str  # „12” z zapisu, „k45”: tylko z kolejki
    kto: str
    rozmowa: str
    watek: str
    tytul: str
    start: float
    koniec: float | None
    stan: str
    prywatna: bool = True
    rutyna: int | None = None
    ciag: str = ""
    nr: int | None = None
    zapis: int | None = None
    powod: str = ""  # bezpieczny dla wszystkich
    szczegol: str = ""  # tylko dla osoby, która zleciła
    wroci: float | None = None
    pliki: list[str] = field(default_factory=list)


def zakres(p: Praca) -> Zakres:
    if _prywatnie(p):
        osoby = [f"{k}:{z}:{o}" for k, z, o in _konta(p)] + [p.zlecajacy]
        if _wlasciciel(p):
            osoby += [WLASCICIEL, "aplikacja::ty"]
        return Zakres(True, tuple(dict.fromkeys(osoby)), hp.rozmowa(p), "")
    return Zakres(False, (hp.kto(p),), hp.rozmowa(p), p.miejsce.watek if p.miejsce is not None else "")


# --- zlecenia ---------------------------------------------------------------------------------------------------------
def _json(t: str | None) -> dict:
    try:
        d = json.loads(t or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _czas(d: datetime | None) -> float | None:
    return None if d is None else _utc(d).timestamp()


def _wiersze(z: Zakres, numery: Iterable[int]) -> dict[int, ZlecenieWKolejce]:
    """Kolejka: stan prac, które mają zapis, i prace starsze niż zapis."""
    q, numery = ZlecenieWKolejce, list(numery)
    if z.prywatnie:
        trojki = [o.split(":", 2) for o in z.osoby if o.count(":") >= 2]
        moje = [and_(q.kanal == k, q.zespol == t, q.zlecajacy == o) for k, t, o in trojki]
    else:
        czesci = z.rozmowa.split(":", 2)
        moje = [and_(q.kanal == czesci[0], q.zespol == czesci[1], q.rozmowa == czesci[2])] if len(czesci) == 3 else []
    if numery:
        moje.append(q.id.in_(numery))
    if not moje:
        return {}
    with sesja() as s:
        wiersze = s.scalars(select(q).where(or_(*moje)).order_by(q.id.desc()).limit(PRZEJRZANE * 2)).all()
        s.expunge_all()
        return {w.id: w for w in wiersze}


def _z_kolejki(sp: Sprawa, w: ZlecenieWKolejce) -> Sprawa:
    """Kolejka wie ostatnia: ponawia, czeka na limit, oddaje. Jej stan jest ważniejszy niż wynik jednej próby."""
    d = _json(w.dane)
    powod, blad = POWODY.get(d.get("powod_przerwania") or "", ""), " ".join((w.blad or "").split())
    stan = {"pracuje": hp.TRWA}.get(w.stan, w.stan)
    konczy = stan in (hp.BLAD, "przerwane", "czeka")
    return replace(
        sp,
        stan=stan,
        koniec=_czas(w.zakonczono) or (sp.koniec if konczy or stan == hp.GOTOWE else None),
        powod=powod if konczy else "",
        szczegol=_skrot(blad, 400) if konczy else "",
        wroci=_czas(w.nie_przed) if stan == "czeka" and not d.get(kolejka.PO_PRACACH) else None,
        ciag=sp.ciag or str(d.get("ciag") or ""),
        rutyna=sp.rutyna or w.rutyna_id,
    )


def _sprawy(p: Praca, z: Zakres) -> list[Sprawa]:
    """Prace, które wolno tu pokazać, od najnowszej. Bez tej, w której pada pytanie."""
    zapisane = hp.prace(osoby=z.osoby) if z.prywatnie else hp.prace(rozmowa=z.rozmowa)
    zapisane = [x for x in zapisane if z.widac(x.kto, x.rozmowa, x.dane.get("watek", ""), x.dane.get("prywatna", True))]
    kolejka = _wiersze(z, [x.nr for x in zapisane if x.nr][:PRZEJRZANE])
    wynik, znane = [], {x.nr for x in zapisane if x.nr}
    if (biezace := hp._nr_z_klucza(p.slad or "")) is not None:
        znane.add(biezace)
    for x in zapisane:
        if x.id == p.historia:
            continue
        sp = Sprawa(
            str(x.id),
            x.kto,
            x.rozmowa,
            x.dane.get("watek", ""),
            x.dane.get("tytul", ""),
            x.start,
            x.koniec,
            x.stan,
            x.dane.get("prywatna", True),
            x.rutyna,
            x.dane.get("ciag", ""),
            x.nr,
            x.id,
            szczegol=x.dane.get("powod", "") if x.stan == hp.BLAD else "",
            pliki=x.dane.get("pliki") or [],
        )
        if (w := kolejka.get(x.nr or 0)) is not None:
            sp = _z_kolejki(sp, w)
        elif sp.stan == hp.TRWA and x.start < hp.start_programu:
            sp = replace(sp, stan=hp.AWARIA)
        wynik.append(sp)
    for nr, w in kolejka.items():
        d = _json(w.dane)
        if nr in znane or w.stan == "w_oknie":
            continue
        kto = f"{w.kanal}:{w.zespol}:{d.get('od_innej') or w.zlecajacy}"
        rozmowa = hp.z_miejsca(w)
        if not z.widac(kto, rozmowa, w.watek, bool(d.get("prywatna", True))):
            continue
        tytul = _skrot(str(d.get("slowa") or d.get("tekst") or ""), hp.MAX_TYTULU)
        start = _czas(w.zaczeto) or _czas(w.utworzono) or 0.0
        sp = Sprawa(f"k{nr}", kto, rozmowa, w.watek, tytul, start, None, w.stan, bool(d.get("prywatna", True)), nr=nr)
        wynik.append(_z_kolejki(sp, w))
    return sorted(wynik, key=lambda sp: sp.start, reverse=True)


def _kiedy(t: float) -> str:
    return datetime.fromtimestamp(t, _strefa()).strftime("%d.%m.%Y %H:%M")


def _godzina(t: float, przy: float) -> str:
    a, b = (datetime.fromtimestamp(x, _strefa()) for x in (t, przy))
    return a.strftime("%H:%M" if a.date() == b.date() else "%d.%m %H:%M")


def _stan(sp: Sprawa, z: Zakres) -> str:
    t = STANY.get(sp.stan, sp.stan)
    if sp.stan == "czeka" and sp.wroci and sp.wroci > time.time():
        t = f"odłożone, wróci do tego samo {_kiedy(sp.wroci)}"
    if sp.stan in (hp.BLAD, "przerwane", "czeka"):
        if powod := sp.powod or (sp.szczegol if z.prywatnie else ""):
            t += f": {powod}"
        elif sp.stan != "czeka":
            t += ": zapis nie mówi czemu" if z.prywatnie else ": powód podam osobie w rozmowie prywatnej"
    return t


def _gdzie(sp: Sprawa) -> str:
    kanal = sp.rozmowa.split(":", 1)[0]
    return NAZWY.get(kanal, kanal) + ("" if sp.prywatna or kanal == "aplikacja" else ", na kanale")


def _linia(sp: Sprawa, z: Zakres, kroki: int = 0) -> str:
    czas = _kiedy(sp.start) + (f"–{_godzina(sp.koniec, sp.start)}" if sp.koniec else "")
    czesci = [f"praca {sp.znak}", czas, f"„{_skrot(sp.tytul, 140)}”" if sp.tytul else "bez treści", _gdzie(sp)]
    czesci.append(_stan(sp, z))
    if sp.rutyna:
        czesci.append(f"stałe zadanie nr {sp.rutyna}")
    if kroki:
        czesci.append(f"kroków: {kroki}")
    if sp.pliki:
        czesci.append("oddane pliki: " + ", ".join(sp.pliki[:5]))
    return "- " + " · ".join(czesci)


def _kroki(sp: Sprawa, z: Zakres) -> list[str]:
    if sp.zapis is None:
        return [
            "Kroków tej pracy nie mam: jest starsza niż zapis kroków. Znam tylko jej stan. Treść i odpowiedź są w "
            "tamtej rozmowie."
        ]
    kroki = hp.kroki(sp.zapis)
    if not kroki:
        return ["Nie użyłem w tej pracy żadnego narzędzia: była to sama odpowiedź albo wyszukiwanie w internecie."]
    linie, pominiete = [f"Kroki ({len(kroki)}):"], len(kroki) - MAX_KROKOW
    for i, k in enumerate(kroki, 1):
        if pominiete > 0 and PIERWSZE < i <= PIERWSZE + pominiete:
            if i == PIERWSZE + 1:
                linie.append(f"… {pominiete} kroków pośrodku pominiętych …")
            continue
        t = f"{i}. {_godzina(k.kiedy, sp.start)} {'pomocnik: ' if k.pomocnik else ''}{k.pl}"
        if z.prywatnie:
            t += f" ({k.opis})" if k.opis else ""
            t += f" → {k.wynik}" if k.wynik else ""
        if k.blad:
            t += f" ✗ nie udało się: {k.blad}" if z.prywatnie else " ✗ nie udało się"
        linie.append(t)
    return linie


KARTY = {
    "czeka": "czeka na kliknięcie",
    "zatwierdzony": "zatwierdzona, w trakcie wykonania",
    "wykonany": "zatwierdzona i wykonana",
    "odrzucony": "odrzucona",
    "blad": "zatwierdzona, ale się nie udała",
}


def _karty(sp: Sprawa) -> list[str]:
    """Co z tej pracy czekało na zgodę człowieka i co się z tym stało: częsty powód, że „nic nie poszło”."""
    from openkamil import powtorki, szkice

    if not sp.ciag:
        return []
    od = datetime.fromtimestamp(sp.start - 60, UTC)
    with sesja() as s:
        wiersze = s.scalars(
            select(Szkic).where(Szkic.kto == sp.kto, Szkic.utworzono >= od).order_by(Szkic.id).limit(200)
        ).all()
        widoki = [szkice._widok(w) for w in wiersze]
    linie = []
    for sz in widoki:
        if powtorki.numer(sz) != sp.ciag:
            continue
        uwaga = f" ({_skrot(sz.wycofana or sz.uwaga or '', 160)})" if sz.wycofana or sz.uwaga else ""
        wynik = f": {_skrot(sz.wynik, 200)}" if sz.wynik and sz.stan in ("wykonany", "blad") else ""
        linie.append(f"- karta „{_skrot(sz.tytul, 120)}”: {KARTY.get(sz.stan, sz.stan)}{uwaga}{wynik}")
    return ["Karty do zgody z tej pracy:", *linie] if linie else []


def _wznowienie(sp: Sprawa, z: Zakres) -> list[str]:
    """Praca zatrzymana z listy rusza dalej z całą treścią prośby, więc osoba nie musi jej pisać drugi raz."""
    if sp.stan != hp.ZATRZYMANE:
        return []
    for nr, _, zmiany in hp.do_cofniecia(z.osoby, ile=30):
        # Pracę z okna poznaje rozmowa, zlecenie z komunikatora jego numer w kolejce.
        if any(
            x.dane.get("nr") == sp.nr if "nr" in x.dane else "praca" in x.dane and x.rozmowa == sp.rozmowa
            for x in zmiany
        ):
            return [
                f"Gdy osoba chce ją jednak mieć: lista_zlecen z co=cofnij i zmiana={nr} "
                "rusza z nią sama dalej, bez dopytywania."
            ]
    return []


def _jedna(p: Praca, z: Zakres, znak: str) -> str:
    znak = znak.strip().strip("[]#").lower().removeprefix("praca").strip()
    sp = next((x for x in _sprawy(p, z) if x.znak == znak), None)
    if sp is None:
        t = f"Nie widzę pracy {znak}. Wywołaj historia_pracy bez pola praca i weź numer z listy."
        return t if z.prywatnie else f"{t} {TYLKO_TU}"
    linie = [_linia(sp, z)[2:], *_kroki(sp, z)]
    if z.prywatnie:
        linie += [*_karty(sp), *_wznowienie(sp, z)]
        kanal, _, reszta = sp.rozmowa.partition(":")
        if kanal in KANALY and sp.watek:
            klucz = sp.watek if kanal == "aplikacja" else f"{reszta.replace(':', '|', 1)}|{sp.watek}"
            linie.append(f"Co wtedy napisałem: rozmowa_szukaj z watek={_znak(kanal, klucz)}.")
    linie.append(Z_ZAPISU)
    return "\n".join(linie if z.prywatnie else [*linie, TYLKO_TU])


# --- stałe zadania ----------------------------------------------------------------------------------------------------
def _czyje(w: dict) -> str:
    return f"{w['kanal']}:{w['zespol']}:{w['wlasciciel']}"


def _rutyny(z: Zakres) -> list[dict]:
    """Stałe zadania tej osoby; przy innych tylko te, których wynik i tak idzie do tej rozmowy."""
    from openkamil import rutyny

    moje = [w for w in rutyny.lista(None) if _czyje(w) in z.osoby]
    if z.prywatnie:
        return moje
    with sesja() as s:
        tu = {
            r.id
            for r in s.scalars(select(Rutyna).where(Rutyna.id.in_([w["id"] for w in moje])))
            if hp.z_miejsca(r) == z.rozmowa and not r.prywatna and not r.mail
        }
    return [w for w in moje if w["id"] in tu]


def _bieg(b: hp.Bieg, z: Zakres, sprawy: dict[int, Sprawa], ciche: list[dict]) -> str:
    stan, sp = b.stan, sprawy.get(b.nr or 0)
    powod = b.dane.get("powod", "") if z.prywatnie else ""
    dalej = ""
    if stan == hp.TRWA and sp is not None:
        if sp.stan != hp.TRWA:  # zapis zegara skończył się wcześniej niż praca, np. osoba ją zatrzymała
            stan, dalej = "", _stan(sp, z)
    elif stan == hp.TRWA and b.kiedy < hp.start_programu:
        stan, dalej = "", STANY[hp.AWARIA]
    t = dalej or BIEGI.get(stan, stan)
    if stan == hp.BLAD:
        powod = (sp.powod if sp is not None else "") or powod
        t += f": {powod}" if powod else ": zapis nie mówi czemu" if z.prywatnie else ": powód podam osobie prywatnie"
    if stan == hp.CICHO and z.prywatnie:
        co = [c.get("co") for c in ciche if abs(_iso(c.get("kiedy")) - (b.koniec or b.kiedy)) < 120]
        t += f" ({_skrot(str(co[0]), 200)})" if co and co[0] else ""
    ruszylo = stan not in (hp.BEZ_POLACZENIA, hp.POPRZEDNIE_TRWA, hp.PRZERWA, hp.AWARIA)
    czas = _kiedy(b.plan or b.kiedy)
    if ruszylo and b.plan and b.kiedy - b.plan > SPOZNIENIE_S:
        czemu = ", bo komputer był wyłączony albo uśpiony" if _wylaczony(b.plan) else ""
        czas += f", ruszyło dopiero {_godzina(b.kiedy, b.plan)}{czemu}"
    if b.ile > 1:
        t += f" ({b.ile} razy z rzędu, ostatnio {_godzina(b.koniec or b.kiedy, b.plan or b.kiedy)})"
    elif b.koniec and ruszylo and b.koniec - b.kiedy > 60:
        t += f", koniec {_godzina(b.koniec, b.plan or b.kiedy)}"
    return f"  · {czas}: {t}" + (f" (praca {sp.znak})" if sp is not None else "")


def _iso(t: Any) -> float:
    try:
        return _utc(datetime.fromisoformat(str(t))).timestamp()
    except ValueError:
        return 0.0


def _wylaczony(chwila: float) -> bool:
    from openkamil import podpowiedz_serwera

    return podpowiedz_serwera._byl_wylaczony(chwila, 60)


def _bez_sladu(w: dict, biegi: list[hp.Bieg], od: float, do: float) -> list[tuple[float, str]]:
    """Pory, o których zadanie miało ruszyć, a zapis nie zna żadnego uruchomienia."""
    from openkamil import rutyny

    pora = rutyny.pora_zadania(w["id"])
    if pora is None or pora.jednorazowa or w.get("warunek"):
        return []  # zadanie z warunkiem zagląda samo i o ciszy mówi osobny wpis
    with sesja() as s:
        r = s.get(Rutyna, w["id"])
        zalozone = _czas(r.utworzono) if r is not None else None
    t = datetime.fromtimestamp(max(od, hp.od_kiedy(), zalozone or 0), UTC)
    koniec, wynik = min(do, time.time() - 120), []
    for _ in range(60):
        try:
            t = pora.nastepna(t, w["strefa"])
        except ValueError:
            break
        chwila = t.timestamp()
        if chwila > koniec:
            break
        blisko = any(
            abs((b.plan or b.kiedy) - chwila) < OKNO_PORY_S or (b.plan or b.kiedy) <= chwila <= (b.koniec or b.kiedy)
            for b in biegi
        )
        if blisko:
            continue
        if _wylaczony(chwila):
            czemu = "nie ruszyło, bo komputer był wtedy wyłączony albo uśpiony"
        elif not w["aktywna"]:
            czemu = "nie ruszyło; zadanie jest teraz wstrzymane, a zapis nie mówi, od kiedy"
        else:
            czemu = "według obecnej pory miało ruszyć, a śladu uruchomienia nie ma; zapis nie mówi czemu"
        wynik.append((chwila, f"  · {_kiedy(chwila)}: {czemu}"))
    return wynik


def _zadanie(w: dict, z: Zakres, sprawy: dict[int, Sprawa], od: float | None, do: float | None, ile: int) -> list[str]:
    """Jedno stałe zadanie: gdzie idzie, kiedy następne i ostatnie uruchomienia. Pusto: w tych dniach nic nie było."""
    from openkamil.rutyny import narzedzia_rutyn, przebieg

    zapis = przebieg.odczytaj(w["id"]) if z.prywatnie else {}
    biegi = hp.biegi(osoby=[_czyje(w)], rutyna=w["id"])
    a, b_ = od or 0, do or time.time() + 60
    w_dniach = [b for b in biegi if a <= (b.plan or b.kiedy) < b_ or a <= b.kiedy < b_ or b.kiedy < a < (b.koniec or 0)]
    if od is None:
        w_dniach = w_dniach[:ile]
        a = min((b.plan or b.kiedy for b in w_dniach), default=time.time() - 7 * 86400)
    linie = [(b.plan or b.kiedy, _bieg(b, z, sprawy, zapis.get("ciche") or [])) for b in w_dniach]
    linie = sorted(linie + _bez_sladu(w, biegi, a, b_), reverse=True)
    if not linie and od is not None:
        return []
    tekst = narzedzia_rutyn._linia(w)
    if not linie:
        ost = _iso(w.get("ostatnio")) if w.get("ostatnio") else 0
        wynik = {"ok": "wyszło", "blad": "nie wyszło", "bez_zmian": "nie było o czym pisać"}.get(w.get("wynik") or "")
        linie = [
            (0, f"  · ostatnio {_kiedy(ost)}" + (f": {wynik}" if wynik else "") + "; wcześniejszego zapisu nie mam")
            if ost
            else (0, "  · jeszcze ani razu nie ruszyło")
        ]
    if len(linie) > ile:
        linie = [*linie[:ile], (0, f"  · i {len(linie) - ile} wcześniejszych: zawęź przez od i do")]
    ostatni = zapis.get("wynik") if ile > 3 else None
    dopisek = [f"  Ostatni oddany wynik: „{_skrot(str(ostatni), 400)}”"] if ostatni else []
    return [tekst, *(t for _, t in linie), *dopisek]


def _stale(p: Praca, z: Zakres, ktore: str, od: float | None, do: float | None) -> str:
    from openkamil.rutyny import narzedzia_rutyn

    moje = _rutyny(z)
    if not moje:
        t = "Nie widzę żadnego stałego zadania tej osoby."
        return t if z.prywatnie else f"{t} {TYLKO_TU}"
    ktore = ktore.strip().lower().removeprefix("nr").strip(" .#")
    pytanie = {"numer": int(ktore)} if ktore.isdigit() else {"nazwa": ktore}
    if not ktore.isdigit() and len(moje) == 1 and not pasuje(ktore, moje[0]["nazwa"], moje[0]["tresc"]):
        pytanie = {"numer": -1}  # jedyne zadanie to nie zawsze to, o które osoba pyta
    w = narzedzia_rutyn._ktora(pytanie, moje)
    sprawy = {sp.nr: sp for sp in _sprawy(p, z) if sp.nr}
    linie = _zadanie(w, z, sprawy, od, do, MAX_BIEGOW)
    if not linie:
        linie = [narzedzia_rutyn._linia(w), "  · w tych dniach nie miało ruszać i nie ruszało"]
    if od is not None and od < hp.od_kiedy():
        linie.append(_od_kiedy())
    return "\n".join(
        [*linie, "Kroki uruchomienia: historia_pracy z praca=numer.", Z_ZAPISU, *([] if z.prywatnie else [TYLKO_TU])]
    )


# --- całość -----------------------------------------------------------------------------------------------------------
def _od_kiedy() -> str:
    from openkamil.config import ustawienia

    dni = ustawienia().przechowuj_rozmowy_dni
    return f"Zapis mam od {_kiedy(hp.od_kiedy())}" + (f", a starszy niż {dni} dni znika." if dni else ".")


def _granice(a: dict) -> tuple[float | None, float | None]:
    od, do = _data(a, "od"), _data(a, "do")
    if od and do and od > do:
        raise BladPamieci("Pole od jest późniejsze niż do. Zamień je miejscami.")

    def poczatek(d: date) -> float:
        return datetime(d.year, d.month, d.day, tzinfo=_strefa()).timestamp()

    return (
        poczatek(od) if od else 0.0 if do else None,
        poczatek(do + timedelta(days=1)) if do else None,
    )


def historia(p: Praca, a: dict) -> str:
    z, (od, do) = zakres(p), _granice(a)
    if praca := str(a.get("praca") or "").strip():
        return _jedna(p, z, praca)
    if ktore := str(a.get("stale_zadanie") or "").strip():
        return _stale(p, z, ktore, od, do)
    czego, nieudane = " ".join(str(a.get("czego") or "").split()), a.get("tylko_nieudane") is True
    wszystkie = _sprawy(p, z)
    sprawy = [sp for sp in wszystkie if (od is None or (sp.koniec or sp.start) >= od) and (do is None or sp.start < do)]
    if nieudane:
        sprawy = [sp for sp in sprawy if sp.stan in NIEUDANE or (sp.stan == "czeka" and sp.powod)]
    if czego:
        punkty = {}
        for sp in sprawy[:PRZEJRZANE]:
            teksty = [sp.tytul, *sp.pliki]
            if z.prywatnie and sp.zapis is not None:
                teksty += [f"{k.pl} {k.opis} {k.wynik}" for k in hp.kroki(sp.zapis)]
            punkty[sp.znak] = pasuje(czego, *teksty)
        naj = max(punkty.values(), default=0)
        sprawy = [sp for sp in sprawy if naj and punkty.get(sp.znak, 0) * 2 >= naj]
        sprawy.sort(key=lambda sp: (punkty[sp.znak], sp.start), reverse=True)
    ile = hp.ile_krokow(sp.zapis for sp in sprawy[:MAX_PRAC] if sp.zapis is not None)
    linie = [_linia(sp, z, ile.get(sp.zapis or 0, 0)) for sp in sprawy[:MAX_PRAC]]
    if linie:
        linie = ["Prace, od najnowszej:" if not czego else "Prace, od najlepiej pasującej:", *linie]
    if len(sprawy) > MAX_PRAC:
        linie.append(f"I {len(sprawy) - MAX_PRAC} innych: zawęź przez czego, od i do.")
    numery, zadania = {sp.nr: sp for sp in wszystkie if sp.nr}, []
    for w in _rutyny(z):
        if czego and not pasuje(czego, w["nazwa"], w["tresc"]):
            continue
        # Bez dni i bez słów liczy się ostatnia doba: to o niej są pytania „czemu nie przyszło”.
        zadania.append(_zadanie(w, z, numery, od if od is not None or czego else time.time() - 86400, do, 3))
    zadania = [t for t in zadania if t]
    if nieudane:
        zadania = [t for t in zadania if any("nie wyszło" in x or "nie ruszyło" in x or "śladu" in x for x in t[1:])]
    if zadania:
        linie += ["Stałe zadania i ich uruchomienia:", *(x for t in zadania[:MAX_ZADAN] for x in t)]
        if len(zadania) > MAX_ZADAN:
            linie.append(f"I {len(zadania) - MAX_ZADAN} innych stałych zadań: zawęź przez stale_zadanie.")
    if not linie:
        linie = [
            "W zapisie nie ma takiej pracy ani takiego stałego zadania. Spróbuj innych słów albo innych dni. "
            "Powiedz osobie, że nie masz tego w zapisie, i nie zgaduj, co się stało."
        ]
    else:
        linie += ["Kroki jednej pracy: praca=numer. Uruchomienia jednego zadania: stale_zadanie=numer.", Z_ZAPISU]
    if od is None or od < hp.od_kiedy():
        linie.append(_od_kiedy())
    return "\n".join([*linie, TYLKO_WLASNE if z.prywatnie else TYLKO_TU])


def dla(p: Praca) -> bool:
    return p.miejsce is not None or p.gdzie.osoba == WLASCICIEL


def bez_ryzyka() -> dict:
    """Skutek dla wspólnej decyzji o zgodzie: narzędzie niczego nie usuwa, nie wysyła do ludzi i nie daje dostępu.
    Gałąź bez tego mechanizmu nie zna pola `skutek`, a tam takie narzędzie i tak działa od razu."""
    from openkamil import zgody

    return {"skutek": zgody.BEZ_RYZYKA} if hasattr(zgody, "BEZ_RYZYKA") else {}


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "historia_pracy",
            "Sprawdź w zapisie programu, co Kamil naprawdę robił i czemu coś nie przyszło: zlecenia tej osoby z krokami, "
            "wynikiem i powodem błędu oraz uruchomienia jej stałych zadań, także te, które nie ruszyły (wyłączony "
            "komputer, przerwa, brak połączenia). Bez pól: ostatnie prace i ostatnia doba stałych zadań. Gdy odpowiedź "
            "czytają też inni, pokazuje tylko tę rozmowę. Tylko czyta, nic nie pisze.",
            {
                "czego": ("string", False, "słowa ze sprawy, np. „oferta Nowak”; puste: najnowsze prace"),
                "praca": ("string", False, "numer pracy z wyniku, np. 12 albo k45: jej kroki, karty i pliki"),
                "stale_zadanie": ("string", False, "numer albo nazwa stałego zadania: jego ostatnie uruchomienia"),
                "od": ("string", False, "od tego dnia, RRRR-MM-DD"),
                "do": ("string", False, "do tego dnia włącznie, RRRR-MM-DD"),
                "tylko_nieudane": ("boolean", False, "true: tylko to, co nie wyszło, nie ruszyło albo stanęło"),
            },
            historia,
            "Osoba pyta, co zrobiłeś w jakiejś sprawie, czy coś wysłałeś, czemu coś nie przyszło, nie zadziałało albo "
            "przyszło późno: sprawdź tutaj, zanim odpowiesz. Pamięć i rozmowa mówią, co obiecałeś, a zapis, co się stało.",
            dla=dla,
            czyta=True,
            **bez_ryzyka(),
        )
    ]
