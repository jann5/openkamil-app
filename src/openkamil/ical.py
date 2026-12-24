"""Plik kalendarza (iCalendar, RFC 5545) na zwykłe wydarzenia: strefy czasowe, powtórzenia, wyjątki i uczestnicy.

Wynik ma te same pola co Kalendarz na Macu (`ekran/mac_apki.py`), więc przygotowanie do spotkania, wolna pora i zadania
przed spotkaniem działają na jednym i drugim tak samo."""

from __future__ import annotations

import io
import logging
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

from dateutil import rrule, tz

log = logging.getLogger(__name__)

MAX_POWTORZEN = 2000  # jednego wydarzenia w pytanym okresie
MAX_NOTATEK = 400
STAN_OSOBY = {"NEEDS-ACTION": 1, "ACCEPTED": 2, "DECLINED": 3, "TENTATIVE": 4}  # jak EKParticipantStatus
TYP_OSOBY = {"INDIVIDUAL": 1, "ROOM": 2, "RESOURCE": 3, "GROUP": 4}  # jak EKParticipantType
_CZAS_TRWANIA = re.compile(
    r"(?P<znak>[+-])?P(?:(?P<w>\d+)W)?(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?$"
)


class ZlyPlik(ValueError):
    """To nie jest plik kalendarza."""


@dataclass
class Pole:
    wartosc: str
    par: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Wydarzenie:
    uid: str
    tytul: str
    od: datetime | date  # datetime zawsze ze strefą
    dlugosc: timedelta
    miejsce: str = ""
    notatki: str = ""
    osoby: tuple[dict, ...] = ()
    wolny: bool = False  # w kalendarzu „dostępny”: nie zajmuje czasu
    odwolane: bool = False
    regula: str = ""
    bez: frozenset = frozenset()  # początki, których nie ma
    tez: tuple = ()  # początki dopisane
    zamiast: datetime | date | None = None  # to jedno powtórzenie zastępuje to o tym początku


@dataclass
class Kalendarz:
    nazwa: str
    strefa: str  # nazwa IANA albo pusto, gdy plik jej nie podaje
    wydarzenia: list[Wydarzenie]


# --- wiersze ----------------------------------------------------------------------------------------------------------
def _wiersze(tekst: str) -> Iterator[str]:
    caly: str | None = None
    for w in tekst.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if w[:1] in (" ", "\t") and caly is not None:
            caly += w[1:]
            continue
        if caly:
            yield caly
        caly = w
    if caly:
        yield caly


def _pole(wiersz: str) -> tuple[str, Pole] | None:
    """NAZWA;PARAMETR="wartość: z dwukropkiem":treść."""
    w_cudzyslowie, ciecia = False, []
    for i, z in enumerate(wiersz):
        if z == '"':
            w_cudzyslowie = not w_cudzyslowie
        elif z == ";" and not w_cudzyslowie:
            ciecia.append(i)
        elif z == ":" and not w_cudzyslowie:
            ciecia.append(i)
            break
    else:
        return None
    czesci = [wiersz[a + 1 : b] for a, b in zip([-1, *ciecia], ciecia, strict=False)]
    par = {}
    for c in czesci[1:]:
        k, _, v = c.partition("=")
        par[k.strip().upper()] = v.strip().strip('"')
    return czesci[0].strip().upper(), Pole(wiersz[ciecia[-1] + 1 :], par)


_UCIECZKI = re.compile(r"\\([\\;,nN])")


def _tekst(p: Pole | None) -> str:
    return _UCIECZKI.sub(lambda m: "\n" if m[1] in "nN" else m[1], p.wartosc).strip() if p else ""


# --- czas -------------------------------------------------------------------------------------------------------------
def strefa(nazwa: str) -> tzinfo | None:
    try:
        return ZoneInfo(nazwa) if nazwa else None
    except (ValueError, OSError, KeyError):  # nieznana nazwa to ZoneInfoNotFoundError, podklasa KeyError
        return None


class _Strefy:
    """Strefa po nazwie z pliku: IANA, a własna definicja pliku („Central European Standard Time” z Outlooka) z niej."""

    def __init__(self, opisy: list[str], domyslna: tzinfo):
        self.opisy, self.domyslna, self.znane = opisy, domyslna, {}

    def __call__(self, nazwa: str | None) -> tzinfo:
        if not nazwa:
            return self.domyslna
        if nazwa not in self.znane:
            self.znane[nazwa] = strefa(nazwa.lstrip("/")) or self._z_pliku(nazwa) or self.domyslna
        return self.znane[nazwa]

    def _z_pliku(self, nazwa: str) -> tzinfo | None:
        for opis in self.opisy:
            try:
                plik = tz.tzical(io.StringIO(opis))
                if nazwa in plik.keys():  # noqa: SIM118 - tzical nie jest słownikiem
                    return plik.get(nazwa)
            except (ValueError, TypeError, IndexError):
                log.info("kalendarz: strefa czasowa, której nie rozumiem")
        return None


def _chwila(t: str, par: dict[str, str], strefy: _Strefy) -> datetime | date:
    t = t.strip()
    if par.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", t):
        return datetime.strptime(t[:8], "%Y%m%d").date()  # noqa: DTZ007 - sam dzień
    d = datetime.strptime(t.rstrip("Zz"), "%Y%m%dT%H%M%S")  # noqa: DTZ007 - strefa niżej
    return d.replace(tzinfo=UTC if t[-1:] in "Zz" else strefy(par.get("TZID")))


def _chwile(pola: list[Pole], strefy: _Strefy) -> list[datetime | date]:
    return [_chwila(x.split("/")[0], p.par, strefy) for p in pola for x in p.wartosc.split(",") if x.strip()]


def _trwa(t: str) -> timedelta:
    m = _CZAS_TRWANIA.match(t.strip())
    if m is None:
        return timedelta(0)
    w = {k: int(v or 0) for k, v in m.groupdict().items() if k != "znak"}
    return timedelta(weeks=w["w"], days=w["d"], hours=w["h"], minutes=w["m"], seconds=w["s"])


# --- wydarzenia -------------------------------------------------------------------------------------------------------
def _osoba(p: Pole) -> dict:
    adres = re.sub(r"^mailto:", "", p.wartosc.strip(), flags=re.I)
    nazwa = p.par.get("CN", "").strip()
    return {
        "nazwa": "" if nazwa.lower() == adres.lower() else nazwa,
        "adres": adres if "@" in adres else "",
        "stan": STAN_OSOBY.get(p.par.get("PARTSTAT", "").upper(), 0),
        "typ": TYP_OSOBY.get(p.par.get("CUTYPE", "INDIVIDUAL").upper(), 0),
    }


def _wydarzenie(pola: dict[str, list[Pole]], strefy: _Strefy) -> Wydarzenie | None:
    def jedno(n: str) -> Pole | None:
        return next(iter(pola.get(n, ())), None)

    start = jedno("DTSTART")
    if start is None:
        return None
    od = _chwila(start.wartosc, start.par, strefy)
    if (koniec := jedno("DTEND")) is not None:
        do = _chwila(koniec.wartosc, koniec.par, strefy)
        dlugosc = do - od if type(do) is type(od) else timedelta(0)
    elif (trwa := jedno("DURATION")) is not None:
        dlugosc = _trwa(trwa.wartosc)
    else:
        dlugosc = timedelta(0) if isinstance(od, datetime) else timedelta(days=1)
    osoby = [_osoba(p) for p in pola.get("ATTENDEE", ())]
    if (org := jedno("ORGANIZER")) is not None and osoby:
        kto = _osoba(org)
        if kto["adres"].lower() not in {o["adres"].lower() for o in osoby}:
            osoby.insert(0, {**kto, "stan": 2})
    zamiast = jedno("RECURRENCE-ID")
    return Wydarzenie(
        _tekst(jedno("UID")) or f"{od.isoformat()} {_tekst(jedno('SUMMARY'))[:80]}",
        _tekst(jedno("SUMMARY")),
        od,
        max(dlugosc, timedelta(0)),
        _tekst(jedno("LOCATION")),
        _tekst(jedno("DESCRIPTION"))[:MAX_NOTATEK],
        tuple(osoby),
        _tekst(jedno("TRANSP")).upper() == "TRANSPARENT",
        _tekst(jedno("STATUS")).upper() == "CANCELLED",
        _tekst(jedno("RRULE")),
        frozenset(_chwile(pola.get("EXDATE", []), strefy)),
        tuple(_chwile(pola.get("RDATE", []), strefy)),
        _chwila(zamiast.wartosc, zamiast.par, strefy) if zamiast else None,
    )


def czytaj(tekst: str, domyslna: tzinfo = UTC) -> Kalendarz:
    """Cały plik. Wpis, którego nie da się odczytać, nie psuje reszty. Strefa pliku ma pierwszeństwo przed `domyslna`."""
    tekst = tekst.lstrip("\ufeff \r\n\t")
    if not tekst[:15].upper().startswith("BEGIN:VCALENDAR"):
        raise ZlyPlik("to nie jest plik kalendarza")
    wiersze = list(_wiersze(tekst))
    nazwa = strefa_pliku = ""
    opisy, blok = [], None
    for w in wiersze:  # strefy najpierw: definicja może stać za wydarzeniami
        g = w.upper()
        if g == "BEGIN:VTIMEZONE":
            blok = []
        if blok is not None:
            blok.append(w)
            if g == "END:VTIMEZONE":
                opisy.append("\n".join(blok))
                blok = None
        elif g.startswith(("X-WR-CALNAME", "NAME:", "NAME;")) and (p := _pole(w)) and not nazwa:
            nazwa = _tekst(p[1])
        elif g.startswith("X-WR-TIMEZONE") and (p := _pole(w)) and strefa(p[1].wartosc.strip()):
            strefa_pliku = p[1].wartosc.strip()
    strefy = _Strefy(opisy, strefa(strefa_pliku) or domyslna)
    wynik: list[Wydarzenie] = []
    pola: dict[str, list[Pole]] | None = None
    glebiej = zle = 0
    for w in wiersze:
        g = w.upper()
        if g == "BEGIN:VEVENT":
            pola, glebiej = {}, 0
        elif pola is None:
            continue
        elif g == "END:VEVENT":
            try:
                if (x := _wydarzenie(pola, strefy)) is not None:
                    wynik.append(x)
            except (ValueError, TypeError, OverflowError):
                zle += 1
            pola = None
        elif g.startswith("BEGIN:"):  # przypomnienie w środku ma własne DESCRIPTION i DURATION
            glebiej += 1
        elif g.startswith("END:"):
            glebiej -= 1
        elif glebiej <= 0 and (p := _pole(w)):
            pola.setdefault(p[0], []).append(p[1])
    if zle:
        log.info("kalendarz: %s wpisów nie do odczytania", zle)
    return Kalendarz(nazwa, strefa_pliku, wynik)


# --- okres ------------------------------------------------------------------------------------------------------------
def _na_chwile(d: datetime | date, domyslna: tzinfo) -> datetime:
    """Wydarzenie całodniowe zaczyna się o północy tam, gdzie jest człowiek."""
    return d if isinstance(d, datetime) else datetime.combine(d, time(), domyslna)


def _regula(w: Wydarzenie, od: datetime, do: datetime, domyslna: tzinfo) -> list[datetime | date]:
    """Początki z RRULE w okresie. Liczone w czasie miejscowym: „co wtorek o 10” zostaje o 10 po zmianie czasu."""
    calodniowe = not isinstance(w.od, datetime)
    tu = domyslna if calodniowe else w.od.tzinfo
    start = _na_chwile(w.od, domyslna).replace(tzinfo=None)
    czesci = []
    until: datetime | None = None
    for c in w.regula.split(";"):
        k, _, v = c.partition("=")
        if k.upper() == "FREQ" and v.upper() in ("SECONDLY", "MINUTELY", "HOURLY"):
            return [w.od]  # tak gęste powtórzenia to nie spotkania
        if k.upper() == "UNTIL":
            u = _chwila(v, {}, _Strefy([], tu))
            until = (
                u.astimezone(tu).replace(tzinfo=None) if isinstance(u, datetime) else datetime.combine(u, time(23, 59))
            )
        elif k:
            czesci.append(c)
    koniec = min(x for x in (until, do.astimezone(tu).replace(tzinfo=None)) if x is not None)
    if koniec < start:
        return []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # COUNT razem z końcem: koniec tylko ucina liczenie
        r = rrule.rrulestr(";".join(czesci), dtstart=start).replace(until=koniec)
    # Godzina zapasu: przy zmianie czasu miejscowa godzina i chwila różnią się o tyle.
    poczatek = (od - w.dlugosc).astimezone(tu).replace(tzinfo=None) - timedelta(hours=1)
    wynik: list[datetime | date] = []
    for t in r.xafter(poczatek, inc=True):
        wynik.append(t.date() if calodniowe else t.replace(tzinfo=tu))
        if len(wynik) >= MAX_POWTORZEN:
            break
    return wynik


def _poczatki(w: Wydarzenie, od: datetime, do: datetime, domyslna: tzinfo) -> list[datetime | date]:
    if not w.regula:
        return [w.od, *w.tez]
    try:
        return [*_regula(w, od, do, domyslna), *w.tez]
    except (ValueError, TypeError, OverflowError, KeyError):
        log.info("kalendarz: powtórzenie, którego nie rozumiem")
        return [w.od, *w.tez]


def w_okresie(k: Kalendarz, od: datetime, do: datetime, domyslna: tzinfo) -> list[dict]:
    """Wydarzenia, które choć trochę są między `od` i `do`, od najwcześniejszego, bez odwołanych."""
    zmienione: dict[str, set[float]] = {}
    for w in k.wydarzenia:
        if w.zamiast is not None:
            zmienione.setdefault(w.uid, set()).add(_na_chwile(w.zamiast, domyslna).timestamp())
    wynik = {}
    for w in k.wydarzenia:
        if w.odwolane:
            continue
        cykl = bool(w.regula or w.tez) and w.zamiast is None
        bez = {_na_chwile(x, domyslna).timestamp() for x in w.bez}
        if cykl:
            bez |= zmienione.get(w.uid, set())
        for start in _poczatki(w if cykl else replace(w, regula="", tez=()), od, do, domyslna):
            calodniowe = not isinstance(start, datetime)
            t = _na_chwile(start, domyslna)
            if t.timestamp() in bez:
                continue
            if calodniowe:  # koniec to północ innego dnia, także gdy po drodze zmienia się czas
                kon = datetime.combine(start + max(w.dlugosc, timedelta(days=1)), time(), domyslna)
            else:
                kon = (t.astimezone(UTC) + w.dlugosc).astimezone(t.tzinfo)
            a, b = t.timestamp(), kon.timestamp()
            if a >= do.timestamp() or (b <= od.timestamp() and not a == b >= od.timestamp()):
                continue
            wynik[w.uid, a] = {
                "id": w.uid,
                "tytul": w.tytul,
                "od": a,
                "do": b,
                "caly_dzien": calodniowe,
                "miejsce": w.miejsce,
                "notatki": w.notatki,
                "kalendarz": k.nazwa,
                "osoby": [dict(o) for o in w.osoby],
                "powtarza": cykl or w.zamiast is not None,
                "stan": 0,
                "wolny": w.wolny,
            }
    return sorted(wynik.values(), key=lambda x: (x["od"], x["do"]))
