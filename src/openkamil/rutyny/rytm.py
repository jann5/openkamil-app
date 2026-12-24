"""Powtarzana praca: ta sama osoba prosi o podobną rzecz w stałym rytmie („w każdy poniedziałek rano raport”).

Rytm liczy kod z dat wcześniejszych próśb (dziennik rozmów w komunikatorach, rozmowy w oknie aplikacji), bez modelu AI
i bez nowego zapisu o osobie. Gdy rytm widać pierwszy raz, Kamil robi zlecenie jak zwykle i dokłada kartę „Założyć stałe
zadanie…?”. Tę samą propozycję osoba dostaje raz, we wszystkich miejscach razem: pamiętają ją zapisane karty (szkice),
także odrzucone i te bez odpowiedzi. O tym, czy praca nadaje się do robienia bez
człowieka, decyduje Kamil, a o założeniu człowiek jednym kliknięciem."""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from statistics import median_low

from sqlalchemy import select

from openkamil import pamiec_md, pamiec_tekst, rutyny, zgody
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, Szkic, ZdarzenieRozmowy
from openkamil.pamiec import WLASCICIEL
from openkamil.rutyny import aplikacja
from openkamil.rutyny.pora import (
    CODZIENNIE,
    DNI_ROBOCZE,
    JEDNORAZOWO,
    MIESIECZNIE,
    OSTATNI,
    TYGODNIOWO,
    Pora,
    rozpoznaj,
    strefa_tz,
)

PROPOZYCJA = "rutyna_zaproponuj"  # narzędzie, które zapisuje kartę
DNI = 100  # trzy prośby co miesiąc mieszczą się w tym oknie
PROG = 0.5  # część wspólna rdzeni słów, od której dwie prośby to ta sama praca
MIN_RDZENI = 3
MAX_WIERSZY = 2000
MAX_PROSBY = 2000  # znaków prośby zapisanych przy karcie: po nich widać, że propozycja już była


def podobne(a: str, b: str) -> bool:
    za, zb = pamiec_tekst.zbior(a), pamiec_tekst.zbior(b)
    return min(len(za), len(zb)) >= MIN_RDZENI and len(za & zb) / len(za | zb) >= PROG


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo is not None else d.replace(tzinfo=UTC)


def w_komunikatorze(kanal: str, zespol: str, autor: str, tekst: str, teraz: datetime) -> list[datetime]:
    """Kiedy ta osoba prosiła o coś podobnego w tym komunikatorze."""
    z = ZdarzenieRozmowy
    with sesja() as s:
        wiersze = s.execute(
            select(z.zapisano, z.tekst)
            .where(z.kanal == kanal, z.zespol == zespol, z.autor == autor, z.rodzaj == "wiadomosc")
            .where(z.od_kamila.is_(False), z.zapisano >= teraz - timedelta(days=DNI))
            .order_by(z.id.desc())
            .limit(MAX_WIERSZY)
        ).all()
    return [_utc(kiedy) for kiedy, t in wiersze if t and podobne(t, tekst)]


def w_aplikacji(tekst: str, teraz: datetime) -> list[datetime]:
    """Kiedy właściciel zaczynał podobne zlecenie w oknie aplikacji (pierwsza wiadomość rozmowy)."""
    r = RozmowaAplikacji
    with sesja() as s:
        wiersze = s.execute(
            select(r.utworzono, r.dane)
            .where(r.utworzono >= teraz - timedelta(days=DNI))
            .order_by(r.utworzono.desc())
            .limit(MAX_WIERSZY)
        ).all()
    wynik = []
    for kiedy, dane in wiersze:
        try:
            msgs = json.loads(dane).get("msgs") or []
            pierwsza = next((m.get("tekst") for m in msgs if m.get("kto") == "ty"), None)
        except (ValueError, AttributeError):  # uszkodzony wpis: pomijamy, reszta się liczy
            continue
        if isinstance(pierwsza, str) and podobne(pierwsza, tekst):
            wynik.append(_utc(kiedy))
    return wynik


def _ostatni_dzien(d: date) -> bool:
    return (d + timedelta(days=1)).day == 1


def _nastepny_roboczy(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d


def pora(chwile: list[datetime], strefa: str) -> Pora | None:
    """Stała pora, w której wypadają te prośby, albo None. Dwie prośby tego samego dnia to jedna."""
    dni: dict[date, datetime] = {}
    for c in sorted(_utc(c).astimezone(strefa_tz(strefa)) for c in chwile):
        dni.setdefault(c.date(), c)
    daty = list(dni)

    def o(rodzaj: str, ile: int, **k) -> Pora:
        # Pełna albo wpół, nie później niż zwykle pada prośba: wynik ma czekać, a nie przychodzić po czasie.
        minuty = median_low([dni[d].hour * 60 + dni[d].minute for d in daty[-ile:]]) // 30 * 30
        return Pora(rodzaj, minuty // 60, minuty % 60, **k)

    if len(daty) >= 4:
        a = daty[-4:]
        pary = list(zip(a, a[1:], strict=False))
        if all(y == x + timedelta(days=1) for x, y in pary) and any(d.weekday() > 4 for d in a):
            return o(CODZIENNIE, 4)
        if all(d.weekday() < 5 for d in a) and all(y == _nastepny_roboczy(x) for x, y in pary):
            return o(DNI_ROBOCZE, 4)
    if len(daty) < 3:
        return None
    a = daty[-3:]
    odstepy = [(y - x).days for x, y in zip(a, a[1:], strict=False)]
    if all(6 <= x <= 8 for x in odstepy):
        ile = Counter(d.weekday() for d in a)
        return o(TYGODNIOWO, 3, dni=(max(ile, key=lambda d: (ile[d], d == a[-1].weekday())),))
    if all(27 <= x <= 35 for x in odstepy):
        if all(_ostatni_dzien(d) for d in a):
            return o(MIESIECZNIE, 3, dzien=OSTATNI)
        if max(d.day for d in a) - min(d.day for d in a) <= 4:
            return o(MIESIECZNIE, 3, dzien=median_low([d.day for d in a]))
    return None


def nowy(wczesniej: list[datetime], teraz: datetime, strefa: str) -> Pora | None:
    """Rytm, który widać dopiero z tą prośbą. Gdy było go widać już wczoraj, Kamil nie proponuje drugi raz."""
    dzis = teraz.astimezone(strefa_tz(strefa)).date()
    przed = [c for c in wczesniej if _utc(c).astimezone(strefa_tz(strefa)).date() < dzis]
    if len(przed) < len(wczesniej) - 1 or pora(przed, strefa) is not None:
        return None  # prosi o to kolejny raz tego samego dnia (już zaproponowane) albo rytm nie jest nowy
    return pora([*przed, teraz], strefa)


def to_samo(tekst: str, zadanie: str) -> bool:
    """Czy opis stałego zadania (słowa Kamila, zwykle krótsze albo dłuższe od prośby) mówi o tej pracy."""
    a, b = pamiec_tekst.zbior(tekst), pamiec_tekst.zbior(zadanie)
    return len(a & b) >= 2 and len(a & b) / min(len(a), len(b)) >= PROG


def _osoby(kto: str) -> set[str]:
    """Wszystkie klucze tej osoby: właściciel w aplikacji, Slacku i Teams to jeden człowiek."""
    if not zgody._jest_wlascicielem(kto):
        return {kto}
    return {kto, WLASCICIEL, *(g.osoba for g in pamiec_md.wlasciciel())}


def ma_juz(tekst: str, kto: str) -> bool:
    """Ta osoba ma już, w dowolnym miejscu, stałe zadanie o tym samym (także wstrzymane: sama je zatrzymała)."""
    osoby = _osoby(kto)
    klucze = osoby | ({f"{aplikacja.KANAL}::{aplikacja.WLASCICIEL}"} if WLASCICIEL in osoby else set())
    return any(to_samo(tekst, f"{r['nazwa']} {r['tresc']}") for k in klucze for r in rutyny.lista(k))


def bylo(tekst: str, kto: str) -> bool:
    """Ta osoba widziała już, w dowolnym miejscu, kartę z propozycją stałego zadania o tym samym. Nieważne, czy ją
    odrzuciła, pominęła czy zatwierdziła: Kamil nie pyta drugi raz, a o stałe zadanie może poprosić ona sama."""
    with sesja() as s:
        karty = s.scalars(
            select(Szkic.argumenty).where(Szkic.narzedzie == PROPOZYCJA, Szkic.kto.in_(_osoby(kto)))
        ).all()
    for zapis in karty:
        a = json.loads(zapis)
        if Pora.z_json(str(a["_pora"])).rodzaj == JEDNORAZOWO:
            continue  # jednorazowe zadanie z pracy w tle: za każdym razem inna sprawa
        prosba = a.get("_prosba")
        if podobne(prosba, tekst[:MAX_PROSBY]) if prosba else to_samo(tekst, f"{a.get('nazwa') or ''} {a['tresc']}"):
            return True
    return False


def z_prosby(tekst: str, *, miejsce, autor: str | None, w_oknie: bool, strefa) -> Pora | None:  # noqa: ANN001
    """Rytm dla tego zlecenia albo None. `strefa()`: strefa czasowa osoby, liczona dopiero, gdy jest po co."""
    if len(pamiec_tekst.zbior(tekst)) < MIN_RDZENI or rozpoznaj(tekst) is not None:
        return None  # za mało słów do porównania albo osoba sama podała stałą porę
    teraz = rutyny._teraz()
    if w_oknie:
        wczesniej, kto = w_aplikacji(tekst, teraz), WLASCICIEL
    elif miejsce is not None and miejsce.watek and autor:
        wczesniej = w_komunikatorze(miejsce.kanal, miejsce.zespol, autor, tekst, teraz)
        kto = f"{miejsce.kanal}:{miejsce.zespol}:{autor}"
    else:
        return None  # uruchomienie stałego zadania albo praca w tle: to nie prośba człowieka
    if len(wczesniej) < 2 or (p := nowy(wczesniej, teraz, strefa())) is None:
        return None
    if ma_juz(tekst, kto) or bylo(tekst, kto):
        return None
    return p


def dopisek(p: Pora) -> str:
    return (
        f"\n\n[OpenKamil: ta osoba prosi o to w stałym rytmie ({p.opis()}). Zrób zlecenie jak zwykle. Jeśli tę pracę da "
        "się robić bez niej, za każdym razem tak samo, przygotuj na koniec narzędziem rutyna_zaproponuj kartę z tą "
        "porą i napisz o niej jednym zdaniem. Gdy za każdym razem potrzebne są nowe dane albo decyzja tej osoby, nie "
        "proponuj i nie wspominaj o tym.]"
    )
