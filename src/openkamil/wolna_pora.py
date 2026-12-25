"""Wspólna wolna pora dla kilku osób, sal, ekip albo maszyn.

Model źle liczy przecięcia kalendarzy w głowie, więc robi to kod. Zajętość przychodzi z dowolnego źródła: kalendarz na
komputerze właściciela (Kalendarz na Macu, Outlook na Windowsie) i podłączony kalendarz osoby czytamy tu sami, a resztę Kamil przepisuje z podłączonej aplikacji, pliku albo z odpowiedzi osób.
Gdy wszyscy razem nie mają czasu, wynik mówi, kogo zabraknie w najlepszych porach, a nie tylko „nie ma”.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING

from openkamil import kalendarz_adres
from openkamil.ekran import kalendarz_komputera
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

MAKS_DNI = 62
MAKS_PROPOZYCJI = 12
KROK = timedelta(minutes=15)
MOJ_KALENDARZ = "Kalendarz osoby, która zleca"
DNI = ("pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz.")

Odcinek = tuple[datetime, datetime]


@dataclass
class Osoba:
    kto: str
    zajete: list[Odcinek] = field(default_factory=list)
    dostepne: list[Odcinek] | None = None  # None: cały czas poza `zajete`

    def wolna(self, od: datetime, do: datetime, przerwa: timedelta) -> bool:
        if any(z_od - przerwa < do and od < z_do + przerwa for z_od, z_do in self.zajete):
            return False
        return self.dostepne is None or any(d_od <= od and do <= d_do for d_od, d_do in self.dostepne)


# Strefa, w której liczymy godziny. None: czas tego komputera, a na serwerze strefa kalendarza osoby.
_STREFA: ContextVar[tzinfo | None] = ContextVar("wolna_pora_strefa", default=None)


# --- czas -------------------------------------------------------------------------------------------------------------
def _wielkanoc(rok: int) -> date:
    a, b, c = rok % 19, rok // 100, rok % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(rok, f // 31, f % 31 + 1)


def swieto(d: date) -> bool:
    """Dzień ustawowo wolny od pracy w Polsce (Wigilia od 2025 roku)."""
    if (d.month, d.day) in {(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 25), (12, 26)}:
        return True
    if (d.month, d.day) == (12, 24):
        return d.year >= 2025  # noqa: PLR2004
    return d - _wielkanoc(d.year) in (timedelta(0), timedelta(1), timedelta(49), timedelta(60))


def _miejscowy(t: datetime) -> datetime:
    """Czas w strefie tego zlecenia. Bez strefy: to już godzina w niej."""
    tu = _STREFA.get()
    return t.replace(tzinfo=tu) if tu is not None and t.tzinfo is None else t.astimezone(tu)


def _chwila(s: object, nazwa: str, *, koniec: bool = False) -> datetime:
    t = str(s or "").strip().replace(" ", "T")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            d = datetime.combine(date.fromisoformat(t), time())
            return _miejscowy(d + timedelta(days=1) if koniec else d)  # sam dzień jako koniec: razem z nim
        return _miejscowy(datetime.fromisoformat(t))
    except ValueError as e:
        raise BladPamieci(f"{nazwa}: „{s}” to nie data; pisz 2026-12-22 albo 2026-12-22T14:30") from e


def _odcinki(lista: object, nazwa: str) -> list[Odcinek]:
    if not isinstance(lista, list):
        raise BladPamieci(f"{nazwa}: lista obiektów {{od, do}}")
    wynik = []
    for x in lista:
        if not isinstance(x, dict) or not x.get("od"):
            raise BladPamieci(f"{nazwa}: każdy wpis to obiekt {{od, do}}")
        od = _chwila(x["od"], nazwa)
        do = _chwila(x.get("do") or x["od"], nazwa, koniec=True)
        if do <= od:
            raise BladPamieci(f"{nazwa}: koniec {x.get('do') or '(brak)'} nie jest po początku {x['od']}")
        wynik.append((od, do))
    return wynik


def _zlacz(odcinki: list[Odcinek]) -> list[Odcinek]:
    """„Mogę 10–11 i 11–12” to jedna wolna pora 10–12, a nie dwie za krótkie."""
    wynik: list[Odcinek] = []
    for od, do in sorted(odcinki):
        if wynik and od <= wynik[-1][1]:
            wynik[-1] = (wynik[-1][0], max(do, wynik[-1][1]))
        else:
            wynik.append((od, do))
    return wynik


def _godziny(s: object) -> tuple[time, time]:
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*[-–]\s*(\d{1,2})(?::(\d{2}))?", str(s or "8-17").strip())
    try:
        assert m is not None  # noqa: S101
        od, do = time(int(m[1]), int(m[2] or 0)), time(int(m[3]) % 24, int(m[4] or 0))
        do = time(23, 59) if int(m[3]) == 24 else do  # noqa: PLR2004
        assert od < do  # noqa: S101
    except (AssertionError, ValueError):
        raise BladPamieci("godziny: zakres w ciągu dnia, np. 8-17 albo 9:30-15:00") from None
    return od, do


def _okna(od: datetime, do: datetime, godziny: tuple[time, time], wolne_dni: bool) -> list[Odcinek]:
    """Godziny pracy w kolejnych dniach zakresu; bez weekendów i świąt, gdy nie `wolne_dni`."""
    okna = []
    d = od.date()
    while _miejscowy(datetime.combine(d, time())) < do:
        if wolne_dni or (d.weekday() < 5 and not swieto(d)):  # noqa: PLR2004
            p = max(od, _miejscowy(datetime.combine(d, godziny[0])))
            k = min(do, _miejscowy(datetime.combine(d, godziny[1])))
            if p < k:
                okna.append((p, k))
        d += timedelta(days=1)
    return okna


def _w_gore(t: datetime) -> datetime:
    """Najbliższy kwadrans, żeby nie proponować 10:07."""
    reszta = timedelta(minutes=t.minute % 15, seconds=t.second, microseconds=t.microsecond)
    return t if not reszta else t - reszta + KROK


# --- szukanie ---------------------------------------------------------------------------------------------------------
def szukaj(
    osoby: list[Osoba], okna: list[Odcinek], czas: timedelta, przerwa: timedelta
) -> list[tuple[datetime, datetime, tuple[str, ...]]]:
    """Najdłuższe odcinki, w których spotkanie może się zacząć i skończyć, z listą osób, których wtedy zabraknie.
    Kolejne możliwe początki z tym samym składem łączą się w jeden odcinek."""
    wynik: list[tuple[datetime, datetime, tuple[str, ...]]] = []
    for w_od, w_do in okna:
        t, ostatni = _w_gore(w_od), None
        while t + czas <= w_do:
            brak = tuple(o.kto for o in osoby if not o.wolna(t, t + czas, przerwa))
            if ostatni is not None and wynik[-1][2] == brak and t - ostatni == KROK:
                wynik[-1] = (wynik[-1][0], t + czas, brak)
            else:
                wynik.append((t, t + czas, brak))
            ostatni = t
            t += KROK
    return wynik


def _opis(od: datetime, do: datetime) -> str:
    return f"{DNI[od.weekday()]} {od:%Y-%m-%d} {od:%H:%M}–{do:%H:%M}"


def _z_komputera(p: Praca, od: datetime, do: datetime, nazwy: list[str]) -> tuple[Osoba, list[str]]:
    """Zajętość z kalendarza na komputerze właściciela i wydarzenia całodniowe, o których trzeba zdecydować osobno."""
    if not kalendarz_komputera.dla(p):
        czyj = kalendarz_komputera.tekst(
            "Kalendarz na Macu jest dostępny tylko w zleceniach właściciela tego Maca",
            tu("Kalendarz na tym komputerze jest dostępny tylko w zleceniach jego właściciela"),
        )
        raise BladPamieci(
            f"{czyj}. Zapytaj osobę o jej zajęte godziny albo weź je z podłączonej aplikacji i podaj w osoby."
        )
    wydarzenia = kalendarz_komputera.wydarzenia(od, do, nazwy)
    zwykle = [w for w in wydarzenia if not w.get("caly_dzien") and not w.get("wolny")]
    zajete = [
        (datetime.fromtimestamp(w["od"]).astimezone(), datetime.fromtimestamp(w["do"]).astimezone()) for w in zwykle
    ]
    calodniowe = [
        f"{datetime.fromtimestamp(w['od']).astimezone():%Y-%m-%d} „{w['tytul'] or 'bez tytułu'}” [{w['kalendarz']}]"
        for w in wydarzenia
        if w.get("caly_dzien")
    ]
    return Osoba(kalendarz_komputera.nazwa(), zajete), calodniowe


def _z_podlaczonego(p: Praca, od: datetime, do: datetime) -> tuple[Osoba, list[str]]:
    """Zajętość z podłączonego kalendarza osoby (kalendarz_adres.py), bez odrzuconych i oznaczonych jako „dostępny”."""
    from openkamil import spotkanie
    from openkamil.ekran import mac_apki

    if p.od_innej:
        raise BladPamieci(
            "To zlecenie zaczęła inna osoba, więc nie zaglądam do kalendarza. Podaj zajęte godziny w osoby."
        )
    osoba = p.gdzie.osoba
    moje = kalendarz_adres.adresy(osoba)
    wydarzenia = [w for w in kalendarz_adres.wydarzenia(osoba, od, do) if spotkanie.odbedzie_sie(w, moje)]
    zajete = [
        (_miejscowy(mac_apki.chwila(w["od"], w)), _miejscowy(mac_apki.chwila(w["do"], w)))
        for w in wydarzenia
        if not w["caly_dzien"] and not w["wolny"]
    ]
    calodniowe = [
        f"{mac_apki._kiedy(w).removesuffix(' (cały dzień)')} „{w['tytul'] or 'bez tytułu'}” [{w['kalendarz']}]"
        for w in wydarzenia
        if w["caly_dzien"]
    ]
    return Osoba(MOJ_KALENDARZ, zajete), calodniowe


def _pole_komputera() -> str:
    return kalendarz_komputera.tekst("kalendarze_maca", "kalendarze_komputera")


def wolna_pora(p: Praca, a: dict) -> str:
    znacznik = _STREFA.set(_strefa(p))
    try:
        return _wolna_pora(p, a)
    finally:
        _STREFA.reset(znacznik)


def _strefa(p: Praca) -> tzinfo | None:
    """Na serwerze godziny są takie jak u osoby, a nie jak na maszynie."""
    if not kalendarz_adres.dostepny():
        return None
    from openkamil.ekran import mac_apki
    from openkamil.rutyny.narzedzia_rutyn import strefa_osoby

    return mac_apki.strefa_z_nazwy(kalendarz_adres.strefa(p.gdzie.osoba) or strefa_osoby(p))


def _wolna_pora(p: Praca, a: dict) -> str:
    minuty, przerwa = a.get("minuty") or 60, a.get("przerwa") or 0
    if not 5 <= minuty <= 24 * 60 or not 0 <= przerwa <= 240:  # noqa: PLR2004
        raise BladPamieci("minuty: od 5 do 1440; przerwa: od 0 do 240")
    teraz = datetime.now().astimezone(_STREFA.get())
    od = _chwila(a["od"], "od") if a.get("od") else teraz
    do = _chwila(a["do"], "do", koniec=True) if a.get("do") else od + timedelta(days=7)
    if do <= od:
        raise BladPamieci("„do” musi być po „od”.")
    if do - od > timedelta(days=MAKS_DNI):
        raise BladPamieci(f"Najwyżej {MAKS_DNI} dni naraz: podziel okres na części.")
    if do <= teraz:
        raise BladPamieci(f"Ten okres już minął. Dziś jest {teraz:%Y-%m-%d}.")
    od = max(od, teraz)

    osoby: list[Osoba] = []
    for i, x in enumerate(a.get("osoby") or [], 1):
        kto = str(x.get("kto") or "").strip() if isinstance(x, dict) else ""
        if not kto:
            raise BladPamieci(f"osoby, wpis {i}: obiekt {{kto, zajete: [{{od, do}}], dostepne: [{{od, do}}]}}")
        dostepne = _zlacz(_odcinki(x["dostepne"], f"{kto}, dostepne")) if x.get("dostepne") else None
        osoby.append(Osoba(kto, _odcinki(x.get("zajete") or [], f"{kto}, zajete"), dostepne))
    calodniowe: list[str] = []
    if wybrane := a.get(_pole_komputera()):
        nazwy = [str(n).strip() for n in wybrane if str(n).strip() not in ("", "*")]
        z_komputera, calodniowe = _z_komputera(p, od, do, nazwy)
        osoby.append(z_komputera)
    if a.get("moj_kalendarz"):
        moj, dni = _z_podlaczonego(p, od, do)
        osoby.append(moj)
        calodniowe += dni
    if not osoby:
        raise BladPamieci(
            f'Podaj osoby z ich zajętymi godzinami, moj_kalendarz albo {_pole_komputera()}, np. ["*"]. Nie znasz czyichś godzin: weź je z '
            "podłączonego kalendarza (narzedzia_szukaj) albo zapytaj tę osobę."
        )

    okna = _okna(od, do, _godziny(a.get("godziny")), bool(a.get("wolne_dni")))
    if not okna:
        raise BladPamieci(
            "W tym okresie są tylko weekendy, święta albo godziny, które minęły. Zmień od i do albo daj wolne_dni=true."
        )
    wszystkie = szukaj(osoby, okna, timedelta(minutes=minuty), timedelta(minutes=przerwa))
    razem = [x for x in wszystkie if not x[2]]
    linie = [f"Szukane: {minuty} min, {_opis(od, od)[:-6]} – {do:%Y-%m-%d %H:%M}; {', '.join(o.kto for o in osoby)}."]
    if razem:
        linie.append("Wszyscy mają czas (spotkanie zmieści się w całym podanym odcinku):")
        linie += [f"- {_opis(x, y)}" for x, y, _ in razem[:MAKS_PROPOZYCJI]]
        if len(razem) > MAKS_PROPOZYCJI:
            linie.append(f"(…i jeszcze {len(razem) - MAKS_PROPOZYCJI} odcinków później)")
    elif not wszystkie:
        linie.append(f"W tych godzinach nie zmieści się {minuty} min. Wydłuż godziny albo skróć spotkanie.")
    else:
        najmniej = min(len(b) for _, _, b in wszystkie)
        linie.append("Nie ma pory, w której wszyscy mają czas. Najmniej osób brakuje tu:")
        najlepsze = [x for x in wszystkie if len(x[2]) == najmniej]
        linie += [f"- {_opis(x, y)}: zajęte: {', '.join(b)}" for x, y, b in najlepsze[:MAKS_PROPOZYCJI]]
        linie.append("Zaproponuj jedną z tych pór albo szukaj dalej: późniejsze do, szersze godziny, krótsze minuty.")
    z_kalendarza = (kalendarz_komputera.nazwa(), MOJ_KALENDARZ)
    bez_danych = [o.kto for o in osoby if not o.zajete and o.dostepne is None and o.kto not in z_kalendarza]
    if bez_danych:
        linie.append(
            f"Bez podanych zajętych godzin, więc liczone jako wolne cały czas: {', '.join(bez_danych)}. Gdy ich nie "
            "znasz, powiedz to człowiekowi albo zapytaj tę osobę, zanim umówisz spotkanie."
        )
    if calodniowe:
        linie.append(
            "Wydarzenia całodniowe w kalendarzu nie blokują czasu (urlop, urodziny?), sprawdź je: "
            + "; ".join(calodniowe[:10])
        )
    return "\n".join(linie)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    odcinki = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "od": {"type": "string", "description": "np. 2026-12-22T10:00; sam dzień to cały dzień"},
                "do": {"type": "string", "description": "np. 2026-12-22T11:30; brak przy samym dniu: tylko ten dzień"},
            },
            "required": ["od"],
        },
    }
    osoby = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "kto": {"type": "string", "description": "osoba, sala, ekipa, samochód, maszyna"},
                "zajete": {**odcinki, "description": "kiedy nie może"},
                "dostepne": {**odcinki, "description": "gdy może tylko w tych odcinkach, np. „mogę w środę po 14”"},
            },
            "required": ["kto"],
        },
    }
    return [
        Narzedzie(
            "wolna_pora",
            "Znajdź porę, w której kilka osób (także sala, ekipa, sprzęt) jest wolnych naraz: spotkanie, wizyta, montaż, "
            "dyżur. Liczy to kod z zajętych godzin, a gdy wspólnej pory nie ma, pokazuje, kogo zabraknie w "
            "najlepszych. Tylko liczy, niczego nie umawia.",
            {
                "osoby": (
                    osoby,
                    False,
                    "każda osoba z zajętymi albo dostępnymi godzinami (z podłączonego kalendarza, pliku, wiadomości)",
                ),
                _pole_komputera(): (
                    {"type": "array", "items": {"type": "string"}},
                    False,
                    kalendarz_komputera.tekst(
                        'dolicz zajętość z Kalendarza na Macu właściciela: ["*"] wszystkie albo nazwy z mac_kalendarz, ',
                        'dolicz zajętość z klasycznego Outlooka na komputerze właściciela: ["*"] wszystkie albo nazwy z '
                        "windows_kalendarz, ",
                    )
                    + "także udostępnione mu kalendarze innych osób",
                ),
                "moj_kalendarz": (
                    "boolean",
                    False,
                    "true: dolicz zajętość z podłączonego kalendarza osoby, która zleca (narzędzie kalendarz)",
                ),
                "minuty": ("integer", False, "ile trwa spotkanie; brak: 60"),
                "od": ("string", False, "od kiedy szukać, np. 2026-12-28; brak: teraz"),
                "do": ("string", False, "do kiedy, razem z tym dniem; brak: 7 dni od początku"),
                "godziny": ("string", False, "godziny w ciągu dnia, np. 9-15; brak: 8-17"),
                "wolne_dni": ("boolean", False, "true: także weekendy i święta"),
                "przerwa": ("integer", False, "minuty odstępu od innych zajęć, np. na dojazd"),
            },
            wolna_pora,
            "Godzin, których nie znasz, nie zgaduj: weź je z kalendarza "
            f"({kalendarz_komputera.tekst('mac_kalendarz', 'windows_kalendarz')}, kalendarz, podłączona aplikacja) albo "
            "zapytaj osobę (zespol_szukaj, zespol_popros). Człowiekowi podaj 2–3 pory, a po wyborze umów "
            + kalendarz_komputera.tekst(
                "przez mac_kalendarz_zmien albo na stronie kalendarza.", "na stronie kalendarza."
            ),
            w_katalogu=True,
            czyta=True,
        )
    ]
