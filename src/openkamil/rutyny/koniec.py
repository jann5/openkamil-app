"""Do kiedy chodzi stałe zadanie („do 31 stycznia”, „przez dwa tygodnie”, „10 razy”, “until Friday”).

`znajdz()` czyta koniec ze słów osoby. „Pewny” jest tylko ten, którego nie da się wziąć za treść zadania („przypomnij,
że oferta jest ważna do piątku”); o pozostałych rozstrzyga model. `usun()` wyjmuje te słowa, zanim czytana jest pora,
bo „do końca miesiąca” to nie jest rytm „na koniec miesiąca”."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from openkamil.rutyny import poczatek
from openkamil.rutyny.pora import Pora, _bez_ogonkow

_LICZBY = {
    "jeden": 1, "jedna": 1, "jedno": 1, "dwa": 2, "dwie": 2, "trzy": 3, "cztery": 4, "piec": 5, "szesc": 6,
    "siedem": 7, "osiem": 8, "dziewiec": 9, "dziesiec": 10, "dwanascie": 12, "a": 1, "an": 1, "one": 1, "two": 2,
    "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
}  # fmt: skip
_N = rf"(?:\d{{1,3}}|{'|'.join(sorted(_LICZBY, key=len, reverse=True))})\b"
_DZIEN = (
    r"(?:poniedzialku|wtorku|srody|czwartku|piatku|soboty|niedzieli|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|pon|wt|sr|czw|pt|sob|nd|mon|tue|wed|thu|fri|sat|sun)\b"
)

_BEZ = re.compile(
    r"\b(?:do\s+odwolania|bezterminowo|bez\s+(?:daty\s+)?konca|na\s+zawsze|until\s+further\s+notice|indefinitely"
    r"|no\s+end(?:\s+date)?|without\s+an?\s+end(?:\s+date)?|forever)\b"
)
_OSTATNI_RAZ = r"(?:po\s+raz\s+ostatni|ostatni\s+raz|(?:for\s+the\s+)?last\s+time)"
_DATA = re.compile(
    r"\b(?:(?:(?:az\s+)?do|until|till|through|thru|(?P<to>to))\s+(?:dnia\s+|the\s+(?!end\b))?"
    # „ostatni raz 8 stycznia”: tylko z datą, bo „ostatni raz w piątek” nie mówi w który.
    rf"|{_OSTATNI_RAZ}\s+(?:(?:dnia|on)\s+)?(?=\d|(?:{poczatek._MIESIACE})\b))(?:"
    r"(?:konca|(?:the\s+)?end\s+of)\s+(?:(?:the|tego|this)\s+)?(?:(?P<nast>przyszlego|nastepnego|next)\s+)?"
    rf"(?:(?P<okres>tygodnia|week|miesiaca|month|roku|year)\b|(?P<kmies>{poczatek._MIESIACE})\b(?:\s+(?P<kr>20\d\d))?)"
    rf"|{poczatek._DATA_CALA}"
    r"|(?P<dg>\d{1,2})(?:-?go|st|nd|rd|th)\b"
    r"|(?P<nrok>nowego\s+roku|(?:the\s+)?new\s+year)\b"
    rf"|(?P<mies>{poczatek._MIESIACE})\b(?:\s+(?P<r3>20\d\d))?"
    rf"|(?:(?P<nastd>przyszlego|przyszlej|nastepnego|nastepnej|next)\s+)?(?P<wd>{_DZIEN})"
    r"|(?:(?:konca|(?:the\s+)?end\s+of)\s+(?:the\s+)?)?(?P<inne>swiat|wakacji|ferii|christmas|easter|the\s+holidays)\b"
    r")(?:\s+(?:wlacznie|inclusive)\b)?"
)
_PRZEZ = re.compile(
    r"\b(?:przez|for)\s+(?:(?:kolejne|kolejnych|nastepne|nastepnych|najblizsze|najblizszych|najblizszy|caly|cala"
    r"|the\s+next|next|only)\s+)*"
    rf"(?:(?P<n>{_N})\s+)?"
    r"(?P<j>dni|dzien|tydzien|tygodnie|tygodni|miesiac|miesiace|miesiecy|rok|lata|lat|days?|weeks?|months?|years?)\b"
)
# „3 razy w tygodniu” to rytm, a „10 razy więcej” to treść.
_NIE_LICZBA_RAZY = (
    r"(?!\s+(?:dziennie|na\s+(?:dzien|tydzien|miesiac|rok|godzine|dobe)|w\s+(?:tygodniu|miesiacu|roku|ciagu|dzien)"
    r"|(?:a|per|each|every)\s+(?:day|week|month|year|hour)|daily|weekly|monthly|more|wiecej|mniej|wieksz\w*|mniejsz\w*"
    r"|wyzsz\w*|nizsz\w*|drozsz\w*|tansz\w*|szybciej|czesciej|niz|than|bigger|higher|lower|as)\b)"
)
_RAZY = re.compile(
    r"\b(?:(?:po|after)\s+)?(?:(?P<slowo>tylko|jeszcze|lacznie|w\s+sumie|razem|only|just|another|a\s+total\s+of)\s+)?"
    rf"(?P<n>{_N})\s+(?:(?:more\s+)?times|razy|razach)\b{_NIE_LICZBA_RAZY}(?:\s+(?:wiecej|more)\b)?"
)

# Co może stać po końcu, żeby nie był częścią zdania z treści zadania.
_CZYSTO_PO = re.compile(
    r"\s*(?:$|[,.;:!?)\-–]|(?:codziennie|co\b|w\s+(?:poniedzial|wtor|srod|czwart|piat|sobot|niedziel|dni|kazd)|we\s"
    r"|every|daily|weekly|monthly|on\b|o\s+\d|at\s+\d|rano|wieczorem|przypomin|przypomn|wysyl|wysla|przysyl|sprawdz"
    r"|pisz|napisz|daj|rob|zrob|send|remind|check|post|i\s+(?:koniec|tyle)|potem|then|lacznie|w\s+sumie|in\s+total"
    r"|od\b|from\b|starting|please|prosze))"
)
# „do piątku trzeba oddać” mówi o terminie z treści, nie o końcu zadania.
_TRESC_PO = re.compile(
    r"\s*(?:trzeba|musz\w*|musi\w*|nalezy|mija|uplywa|jest|bedzie|zostal\w*|mamy|masz|must|is\b|has\s+to|have\s+to)"
)
# Czasowniki, po których „do …” mówi o samym zadaniu („przedłuż do marca”, “run it until Friday”).
_O_ZADANIU = re.compile(
    r"\b(?:przedluz\w*|wydluz\w*|skroc\w*|skoncz\w*|zakoncz\w*|konczy\w*|chodzi\w*|dzialal?\w*|trwa\w*|ciagnij"
    r"|ma\s+byc|godzine|godziny|godzin|minut|minutes|hour|hours|extend\w*|end\w*|stop\w*|keep\s+(?:it\s+)?(?:going|running)|run|nr\s*\d+|numer\s+\d+|zadanie|task)"
    r"\s*(?:to\s+|je\s+|go\s+|it\s+|this\s+)?$"
)
# „Przedłuż raport do marca”: polecenie na początku zdania dotyczy zadania, „żeby przedłużyć ubezpieczenie” już nie.
_PRZEDLUZ = re.compile(r"(?:^|[,.;:!?]\s*)(?:prosze\s+)?(?:przedluz|wydluz|skroc|extend)\s+(?:[\w\"]+\s+){0,3}$")
_WYPELNIACZ = re.compile(r"(?:\b(?:tylko|jeszcze|az|only|just|but|ale)\s*)+$")
_ZAKRES_DNI = re.compile(rf"\b(?:od|from)\s+{poczatek._DZIEN_DALEJ}[^.;!?]*$|\b{poczatek._DZIEN_DALEJ}\.?\s*$")
_PRZED_KONCEM_MIESIACA = re.compile(r"\b(?:dni|dzien|dnia|days?)\s*$")  # „2 dni do końca miesiąca” to pora

# Słowa, przy których model może sam podać koniec, gdy program go nie przeczytał.
O_KONCU = re.compile(
    r"\b(?:until|till|through|przez|razy|times|koniec|konca|koncu|skoncz\w*|zakoncz\w*|konczy\w*|end\w*|stop\w*"
    r"|przedluz\w*|wydluz\w*|extend\w*|bezterminowo|odwolania|zawsze|forever|indefinitely)\b"
    rf"|\b{_OSTATNI_RAZ}\b|\b(?:ostatnie\s+przypomnienie|last\s+(?:reminder|one))\b"
    rf"|\bdo\s+(?:\d|konca|(?:{poczatek._MIESIACE}|{_DZIEN})\b)|\bfor\s+(?:\d|an?\s|one\s|two\s|three\s)"
)


@dataclass(frozen=True)
class Koniec:
    slowa: str  # to, co osoba napisała
    gdzie: tuple[int, int] = (0, 0)
    pewny: bool = True
    bez: bool = False  # „do odwołania”
    razy: int = 0
    ile: int = 0  # czas trwania: ile jednostek
    jednostka: str = ""  # „dni”, „tyg”, „mies”
    g: dict = field(default_factory=dict)  # grupy daty

    @property
    def rodzaj(self) -> str:
        return "bez" if self.bez else "razy" if self.razy else "data"

    def zapis(self, pierwszy: date, dzis: date) -> tuple[str, int] | None:
        """(ostatni dzień RRRR-MM-DD albo "", ile razy albo 0). `pierwszy`: dzień najbliższego uruchomienia, od niego
        liczy się „przez dwa tygodnie”. None: z tych słów daty nie policzę („do świąt”, „do marca”)."""
        if self.bez:
            return "", 0
        if self.razy:
            return "", self.razy
        try:
            d = self._trwanie(pierwszy) if self.ile else self._dzien(pierwszy, dzis)
        except (ValueError, OverflowError):  # „do 31 lutego”
            return None
        return None if d is None else (d.isoformat(), 0)

    def _trwanie(self, pierwszy: date) -> date:
        if self.jednostka == "mies":
            m = pierwszy.month - 1 + self.ile
            rok, miesiac = pierwszy.year + m // 12, m % 12 + 1
            return date(rok, miesiac, min(pierwszy.day, _koniec_miesiaca(rok, miesiac).day)) - timedelta(days=1)
        return pierwszy + timedelta(days=self.ile * (7 if self.jednostka == "tyg" else 1) - 1)

    def _dzien(self, pierwszy: date, dzis: date) -> date | None:
        g = self.g
        if g.get("okres"):
            nast = bool(g.get("nast"))
            od = dzis if nast else pierwszy
            if g["okres"] in ("tygodnia", "week"):
                return od + timedelta(days=6 - od.weekday() + 7 * nast)
            if g["okres"] in ("miesiaca", "month"):
                m = od.month - 1 + nast
                return _koniec_miesiaca(od.year + m // 12, m % 12 + 1)
            return date(od.year + nast, 12, 31)
        if g.get("kmies"):
            miesiac = poczatek._NUMERY[g["kmies"][:3]]
            if g.get("kr"):
                return _koniec_miesiaca(int(g["kr"]), miesiac)
            d = _koniec_miesiaca(pierwszy.year, miesiac)
            return d if d >= pierwszy else _koniec_miesiaca(pierwszy.year + 1, miesiac)
        if g.get("nrok"):
            return date(pierwszy.year, 12, 31)
        if g.get("wd"):
            if g.get("nastd"):
                return dzis + timedelta(days=7 - dzis.weekday() + poczatek._numer_tygodniowy(g["wd"]))
            return pierwszy + timedelta(days=(poczatek._numer_tygodniowy(g["wd"]) - pierwszy.weekday()) % 7)
        if g.get("dg"):
            d = pierwszy
            for _ in range(63):
                if d.day == int(g["dg"]):
                    return d
                d += timedelta(days=1)
            return None
        if g.get("inne") or g.get("mies") or not (pola := poczatek._z_daty(g)) or not pola["dzien"]:
            return None
        if pola["rok"]:
            return date(pola["rok"], pola["miesiac"], pola["dzien"])
        d = date(pierwszy.year, pola["miesiac"], pola["dzien"])
        # Dzień sprzed chwili to ten, który minął, a nie ten sam za rok.
        return d if d >= pierwszy - poczatek.DOPIERO_CO else d.replace(year=d.year + 1)


def _koniec_miesiaca(rok: int, miesiac: int) -> date:
    return (date(rok, miesiac, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _liczba(slowo: str) -> int:
    return int(slowo) if slowo.isdigit() else _LICZBY[slowo]


def _starty(t: str) -> list[tuple[int, bool]]:
    """Gdzie kończą się słowa o początku i czy to na pewno początek zadania."""
    wynik = []
    for m in poczatek._POCZATEK.finditer(t):
        s = poczatek._start(m, t)
        wynik.append((m.start() + len(s.slowa), s.pewny))
    return wynik


def _pewny(t: str, a: int, b: int, *, razy: bool = False) -> bool:
    przed, po = _WYPELNIACZ.sub("", t[:a]), t[b:]
    if _TRESC_PO.match(po):
        return False
    znak = re.search(r"(?:^|[,.;:!?(])\s*$", przed) is not None
    mocne = not znak and any(w.search(przed) for w in (poczatek._PRZED, _O_ZADANIU, _PRZEDLUZ))
    czysto = _CZYSTO_PO.match(po) is not None
    if razy:  # „przypomnij mi 10 razy powtórzyć słówka” to treść
        return czysto and (mocne or znak)
    return mocne or (znak and czysto)


def _wszystkie(t: str) -> list[Koniec]:
    """Końce w tekście bez znaków diakrytycznych, w kolejności."""
    wynik = [Koniec(m[0], m.span(), bez=True) for m in _BEZ.finditer(t)]
    starty = _starty(t)
    for m in _DATA.finditer(t):
        a, b = m.span()
        g = m.groupdict()
        przed = t[:a]
        if any(x.gdzie[0] <= a < x.gdzie[1] for x in wynik):
            continue
        po_starcie = [pewny for koniec, pewny in starty if koniec <= a and re.fullmatch(r"[\s,)]*", t[koniec:a])]
        if g["to"] and not po_starcie:
            continue
        if g["wd"] and _ZAKRES_DNI.search(przed):
            continue
        if (g["okres"] or g["kmies"]) and _PRZED_KONCEM_MIESIACA.search(przed):
            continue
        if po_starcie:
            if not any(po_starcie):
                continue  # „sumę od 1 do 31 stycznia”: zakres danych
            pewny = not _TRESC_PO.match(t[b:])
        else:
            pewny = _pewny(t, a, b)
        # „do marca” bez dnia: nie wiadomo, czy z marcem, więc dzień poda model.
        wynik.append(Koniec(m[0], m.span(), pewny=pewny and not g["mies"], g=g))
    for m in _PRZEZ.finditer(t):
        j, n = m["j"], m["n"]
        jeden = j in ("dzien", "tydzien", "miesiac", "rok", "day", "week", "month", "year")
        if n is None and (not jeden or j in ("dzien", "day")):  # „przez cały dzień” to nie koniec
            continue
        ile = _liczba(n) if n else 1
        if j.startswith(("t", "w")):
            jednostka = "tyg"
        elif j.startswith(("mies", "mon")):
            jednostka = "mies"
        elif j.startswith(("rok", "lat", "year")):
            jednostka, ile = "mies", ile * 12
        else:
            jednostka = "dni"
        if ile:
            wynik.append(Koniec(m[0], m.span(), pewny=_pewny(t, *m.span()), ile=ile, jednostka=jednostka))
    for m in _RAZY.finditer(t):
        if ile := _liczba(m["n"]):
            wynik.append(Koniec(m[0], m.span(), pewny=_pewny(t, *m.span(), razy=True), razy=ile))
    return sorted(wynik, key=lambda k: k.gdzie)


def znajdz(tekst: str) -> list[Koniec]:
    return _wszystkie(" ".join(_bez_ogonkow(tekst).split()))


def z_pola(wartosc: str) -> Koniec | None:
    """Pole `do_kiedy` od modelu: RRRR-MM-DD, „N razy”, „bez końca” albo słowa jak u osoby."""
    for proba in (wartosc, f"do {wartosc}", f"przez {wartosc}"):
        if k := znajdz(proba):
            return k[0]
    return None


def usun(tekst: str) -> str:
    """Tekst bez słów o końcu zadania; bez nich zostaje nietknięty."""
    t = _bez_ogonkow(tekst)
    if not (konce := _wszystkie(t)):
        return tekst
    zrodlo = tekst if len(tekst) == len(t) else t  # zwykle litery stoją w tych samych miejscach
    wynik, od = [], 0
    for k in konce:
        a, b = k.gdzie
        if a >= od:
            wynik.append(zrodlo[od:a])
            od = b
    wynik.append(zrodlo[od:])
    return re.sub(r"\s+(?=[,.;:!?])", "", " ".join(" ".join(wynik).split())).strip(" ,;")


def dopisek(pora: Pora, *, skonczone: bool = False) -> str:
    """„, do 31.01” za opisem pory; na liście widać, do kiedy zadanie chodzi."""
    if skonczone:
        return ", zakończone"
    if pora.razy:
        return f", jeszcze {pora.razy} {'raz' if pora.razy == 1 else 'razy'}"
    return f", do {date.fromisoformat(pora.do):%d.%m.%Y}" if pora.do else ""
