"""Od którego dnia rusza stałe zadanie („od 7 stycznia co drugą środę”, “starting January 7”).

`znajdz()` czyta datę początku ze słów osoby. „Pewny” jest tylko ten początek, którego nie da się wziąć za zakres
danych: „sumę wpłat od 1 grudnia” to treść zadania, więc o tym rozstrzyga model."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

from openkamil.rutyny.pora import _SKROT, Pora, _bez_ogonkow, _numer_dnia
from openkamil.rutyny.pora_en import _SKROTY

BEZ_DATY = (
    "kiedy: nie umiem policzyć dnia, od którego ma ruszyć, więc nic nie zapisano. Podaj go datą, np. „w piątki o 9 od "
    "2027-01-08”, albo pomiń, gdy ma ruszyć od razu. Dzień tygodnia obok daty musi się z nią zgadzać"
)
# Data bez roku sprzed najwyżej tylu dni to ta, która właśnie minęła, a nie ta sama za rok.
DOPIERO_CO = timedelta(days=90)

_MIESIACE = (
    r"stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|wrzesnia|pazdziernika|listopada|grudnia|january"
    r"|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept"
    r"|sep|oct|nov|dec"
)
_NUMERY = {
    "sty": 1, "lut": 2, "mar": 3, "kwi": 4, "maj": 5, "cze": 6, "lip": 7, "sie": 8, "wrz": 9, "paz": 10, "lis": 11,
    "gru": 12, "jan": 1, "feb": 2, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11,
    "dec": 12,
}  # fmt: skip
_DNI_TYG = (
    r"poniedzialku|wtorku|srody|czwartku|piatku|soboty|niedzieli"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
)
_PELNE_DNI = _DNI_TYG.split("|")  # siedem polskich i siedem angielskich
# Słowa między „od” a nazwą dnia: „od najbliższej środy”, “from this coming Monday”.
_KTORY_TO = r"(?:przyszlego|przyszlej|nastepnego|nastepnej|najblizszego|najblizszej|kolejnego|kolejnej|tego|tej|next|this|coming|the)"
# Nazwa dnia w każdej postaci, także skrót („pt”, „fri”): tylko taka po „do” robi z „od … do …” zakres dni.
_DZIEN_DALEJ = (
    r"(?:poniedzial\w*|wtor\w*|srod\w*|czwart(?:ek|ku|ki)|piat(?:ek|ku|ki)|sobot\w*|niedziel\w*"
    rf"|{_SKROT}|(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?|{'|'.join(_SKROTY)})\b"
)
_DATA = (  # sama data, bez grup: do podglądania, co stoi dalej
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.(?:0?[1-9]|1[0-2])(?![\d:])"
    rf"|\d{{1,2}}(?:-?go|st|nd|rd|th|\.)?\s+(?:of\s+)?(?:{_MIESIACE})\b|(?:{_MIESIACE})\s+\d{{1,2}}\b)"
)
# Data z grupami do odczytu: 2027-01-04, 4.01, 4 stycznia, January 4th, a w „od 4 do 8 stycznia” także samo „4”.
_DATA_CALA = (
    r"(?:(?P<iso>\d{4}-\d{2}-\d{2})"
    r"|(?P<dn>\d{1,2})\.(?P<mn>0?[1-9]|1[0-2])(?:\.(?P<rn>\d{4}))?(?![\d:])"
    rf"|(?P<d>\d{{1,2}})(?:-?go|st|nd|rd|th|\.)?\s+(?:of\s+)?(?P<m>{_MIESIACE})\b(?:\s+(?P<r>20\d\d))?"
    rf"|(?P<m2>{_MIESIACE})\s+(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\b(?![:.]\d)(?:,?\s+(?P<r2>20\d\d))?"
    rf"|(?P<d3>\d{{1,2}})(?=\s*(?:do|to|-|–)\s*(?:{_DZIEN_DALEJ}\s+)?\d{{1,2}}(?:-?go|st|nd|rd|th|\.)?\s+(?P<m3>{_MIESIACE})\b))"
)
# Skrót dnia zaraz po słowach o początku („od śr.”, “starting thu”). Skróty są te same, które czyta pora.
_SKROT_STARTU = re.compile(
    r"\b(?P<przed>(?:od|po|niz|from|after|since|start|starting|begin|beginning|before|effective)\s+"
    rf"(?:(?:it|on|from|in|after|dnia|{_KTORY_TO}|pierwszego|drugiego|first|second)\s+)*)"
    rf"(?:(?P<pl>{_SKROT})|(?P<en>{'|'.join(_SKROTY)}))\b(?!\.?\s*[\"„“«])\.?"  # „pt. „…”” to „pod tytułem”
)
# Początki nazw dni w kolejności od poniedziałku: polskie, angielskie, skrót „wt”.
_DZIEN_SKROCONY = ("pon", "wto", "sr", "czw", "pi", "sob", "nie", "mon", "tue", "wed", "thu", "fri", "sat", "sun",
                   "pon", "wt", "sr", "czw", "pt", "sob", "nd")  # fmt: skip

_POCZATEK = re.compile(
    # słowa, które same mówią o początku
    r"\b(?:(?P<mocne>(?:poczawszy|zaczynajac|poczynajac|startujac)\s+od|(?:zacznij|zaczynaj|rusz|startuj)\w*"
    r"(?:\s+(?:to\s+|je\s+)?(?:dopiero\s+)?(?:od|po))?|dopiero\s+(?:od|po)|nie\s+wczesniej\s+niz|not\s+before"
    r"|(?:starting|start|beginning|begin)(?:\s+(?:it\s+)?(?:on|from|in|after))?|effective(?:\s+from)?)"
    # „od”, “from” bywają też zakresem danych
    r"|(?P<slabe>od|from|since|after|po))\s+(?:dnia\s+|the\s+)?"
    rf"(?:{_DATA_CALA}"
    rf"|(?P<mies>{_MIESIACE})\b(?:\s+(?P<r3>20\d\d))?"
    r"|(?P<rok>new\s+year|nowego\s+roku)"
    r"|(?P<tydzien>(?:przyszlego|nastepnego)\s+tygodnia|next\s+week)"
    r"|(?P<nmies>(?:przyszlego|nastepnego)\s+miesiaca|next\s+month)"
    r"|(?P<jutro>jutra|tomorrow)"
    # „od pierwszego poniedziałku stycznia”, “from the next Monday”
    rf"|(?:{_KTORY_TO}\s+)*(?:(?P<ktory>pierwsz\w+|drugi(?:ego)?|trzeci\w*|czwartego|ostatni\w+|first|second|third|fourth|last"
    rf"|1\.|2\.|3\.|4\.|1st|2nd|3rd|4th)\s+)?(?P<wd>{_DNI_TYG})\b"
    # „od poniedziałku do piątku” to zakres dni, a „do 31 stycznia”, „do końca”, „do odwołania” już nie
    rf"(?!\s*(?:do\b|to\b|till\b|until\b|through\b|thru\b|-|–)\s*(?:{_DZIEN_DALEJ}(?!\.?\s*,?\s*{_DATA})"
    r"|(?:dzis|dzisiaj|wczoraj|teraz|today|yesterday|now|date)\b))"
    r")(?!\w)"
)
# Co stoi zaraz za nazwą dnia i też mówi, który to dzień. Data obok dnia rozstrzyga.
_OBOK = re.compile(
    r"\s*[,(]?\s*(?:(?:dnia|tj\.?|czyli|tzn\.?|the|on|od|from)\s+){0,3}"
    rf"(?:(?P<po>(?:po|after)\s+(?:(?P<po_data>{_DATA})|(?:nowym\s+roku|(?:the\s+)?new\s+year)))"
    rf"|{_DATA_CALA}"
    r"|(?P<dg>\d{1,2})(?:-?go|st|nd|rd|th)\b"
    r"|(?P<nast>w\s+(?:przyszlym|nastepnym)\s+tygodniu|next\s+week)"
    r"|(?P<za>za\s+(?:(?:\d+|dwa|dwie|trzy|cztery)\s+)?(?:dni|tydzien|tygodnie|tygodni|miesiac|miesiace)\b"
    r"|in\s+(?:a|one|two|three|\d+)\s+(?:days?|weeks?|months?))"
    r"|(?:(?P<wp>w|in|of)\s+)?(?P<wm>stycz(?:niu|nia)|lut(?:ym|ego)|mar(?:cu|ca)|kwiet(?:niu|nia)|maj[ua]|czerw(?:cu|ca)"
    r"|lip(?:cu|ca)|sierp(?:niu|nia)|wrzes(?:niu|nia)|pazdziernik[ua]|listopad(?:zie|a)|grud(?:niu|nia)"
    r"|january|february|march|april|may|june|july|august|september|october|november|december)"
    r"(?:\s+(?P<wr>20\d\d))?)\b\)?"
)
# „od 4 stycznia (poniedziałek)”, „od 4.01, czyli od wtorku”: dzień dopisany za datą, do sprawdzenia.
_NAZWANY_ZA_DATA = re.compile(
    r"\s*(?:\(\s*(?:to\s+)?|,?\s*(?:czyli|tj\.?|tzn\.?|i\.?e\.?)\s+(?:od\s+|from\s+)?)"
    r"(?P<n>pon(?:iedzialek|iedzialku)?|wt(?:orek|orku)?|sr(?:oda|ode|ody)?|czw(?:artek|artku)?|pt|piat(?:ek|ku)"
    r"|sob(?:ota|ote|oty)?|niedz(?:iela|iele|ieli)?|(?:mon|tue|wednes|thurs|fri|satur|sun)day|mon|tue|wed|thu|fri|sat|sun)"
    r"\b\.?\)?"
)
# Zacznij / od świąt: mowa o początku, a daty z tego nie policzę.
_SAM_POCZATEK = re.compile(
    r"\b(?:poczawszy|zaczynajac|poczynajac|startujac|dopiero\s+(?:od|po|w|za)|starting\s+(?:on|from|after|in)"
    r"|beginning\s+(?:on|from|in)|(?:zacznij|zaczynaj|startuj|rusz|start|begin)\s+(?:to\s+|it\s+)?(?:za|w|po|in|after)"
    r"|od\s+(?:swiat|wakacji|ferii|wielkanocy|urlopu)|(?:from|after)\s+(?:christmas|easter|the\s+holidays))\b"
)
# To, co może stać przed „od …”, żeby był to początek zadania: nic, znak przestankowy, rytm, godzina albo samo „wyślij mi”.
_PRZED = re.compile(
    r"(?:^|[,.;:!?(]|\b(?:a|i|ale|no|to|ok|hej|kamil|jednak|prosze|please|and|but|so|mi|nam|me|us|it|je|go"
    r"|(?:wysyl|wysla|przysyl|przypomin|przypomn|sprawdz|pisz|napisz|daw|rob|zrob|uruchom|publikuj|wrzuc|zacznij"
    r"|zaczynaj)\w*|send|remind|check|post|run|do|codziennie|rano|wieczorem|daily|weekly|monthly|tydzien|miesiac"
    r"|week|month|day|morning|evening|poniedzial\w*|wtor\w*|srod\w*|czwart\w*|piat\w*|sobot\w*|niedziel\w*"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|(?:o|at)\s+\d{1,2}(?:[:.]\d{2})?(?:\s*[ap]m)?|\d{1,2}\s*[ap]m))\s*$"
)


@dataclass(frozen=True)
class Start:
    slowa: str  # to, co osoba napisała
    pewny: bool = True  # to na pewno początek zadania
    dzien: int = 0
    miesiac: int = 0
    rok: int = 0
    wzgledny: str = ""  # „rok”, „tydzien”, „nmies”, „jutro”
    dzien_tyg: int = -1
    po: bool = False  # „po 7 stycznia”: od następnego dnia
    nazwany: int = -1  # dzień tygodnia powiedziany obok daty: rozstrzyga data, ten tylko sprawdzamy
    ktory: int = 0  # „pierwszego poniedziałku stycznia”: który w miesiącu, -1 to ostatni
    po_dacie: bool = False  # „od poniedziałku po 10 stycznia”
    niejasny: bool = False  # „od poniedziałku za tydzień”: nie zgaduję, który to

    def data(self, dzis: date) -> date | None:
        """Pierwszy dzień. None: z tych słów daty nie policzę. Wcześniejsza niż `dzis`: już minęła."""
        try:
            d = None if self.niejasny else self._data(dzis)
        except ValueError:  # „od 31 lutego”
            return None
        return d + timedelta(days=1) if d is not None and self.po else d

    def niezgodny(self, dzis: date) -> bool:
        """Dzień tygodnia obok daty nie pasuje do niej („od wtorku 4 stycznia”)."""
        return self.nazwany >= 0 and (d := self.data(dzis)) is not None and d.weekday() != self.nazwany

    def _data(self, dzis: date) -> date | None:
        if self.wzgledny == "jutro":
            return dzis + timedelta(days=1)
        if self.wzgledny == "tydzien":  # z dniem: ten dzień w przyszłym tygodniu
            return dzis + timedelta(days=7 - dzis.weekday() + max(self.dzien_tyg, 0))
        if self.wzgledny == "nmies":
            return (dzis.replace(day=28) + timedelta(days=4)).replace(day=1)
        if self.wzgledny == "rok":
            return date(dzis.year + 1, 1, 1)
        if self.po_dacie:
            dzien = self._z_kalendarza(dzis) if self.miesiac else date(dzis.year + 1, 1, 1)
            return None if dzien is None else dzien + timedelta(days=(self.dzien_tyg - dzien.weekday() - 1) % 7 + 1)
        if self.ktory:
            return self._ktory_w_miesiacu(dzis)
        if self.dzien_tyg >= 0:
            return dzis + timedelta(days=(self.dzien_tyg - dzis.weekday() - 1) % 7 + 1)
        return self._z_kalendarza(dzis)

    def _z_kalendarza(self, dzis: date) -> date | None:
        if not self.miesiac:
            if not self.dzien:
                return None
            d = dzis  # „od poniedziałku 4-go”: najbliższy czwarty
            for _ in range(63):
                if d.day == self.dzien:
                    return d
                d += timedelta(days=1)
            return None
        if self.rok:
            return date(self.rok, self.miesiac, self.dzien or 1)
        d = date(dzis.year, self.miesiac, self.dzien or 1)
        return d if d >= dzis - DOPIERO_CO else d.replace(year=d.year + 1)

    def _ktory_w_miesiacu(self, dzis: date) -> date | None:
        if not self.miesiac:
            return None
        rok = self.rok or dzis.year + (date(dzis.year, self.miesiac, 28) < dzis - DOPIERO_CO)
        dni = [date(rok, self.miesiac, 1) + timedelta(days=i) for i in range(31)]
        dni = [d for d in dni if d.month == self.miesiac and d.weekday() == self.dzien_tyg]
        return dni[-1] if self.ktory < 0 else dni[self.ktory - 1]


def _z_daty(g: dict) -> dict:
    """Pola daty z grup `_DATA_CALA`."""
    if g.get("iso"):
        rok, miesiac, dzien = (int(x) for x in g["iso"].split("-"))
        return {"rok": rok, "miesiac": miesiac, "dzien": dzien}
    slownie = g.get("m") or g.get("m2") or g.get("m3") or g.get("mies")
    if not slownie and not g.get("mn"):
        return {}
    return {
        "miesiac": _NUMERY[slownie[:3]] if slownie else int(g["mn"]),
        "dzien": int(g.get("d") or g.get("d2") or g.get("d3") or g.get("dn") or 0),
        "rok": int(g.get("r") or g.get("r2") or g.get("r3") or g.get("rn") or 0),
    }


def _numer_tygodniowy(slowo: str) -> int:
    return next(i for i, r in enumerate(_DZIEN_SKROCONY) if slowo.startswith(r)) % 7


def _ktory(slowo: str) -> int:
    for rdzen, n in (("pierw", 1), ("drug", 2), ("trzec", 3), ("czwart", 4), ("ostat", -1), ("first", 1),
                     ("second", 2), ("third", 3), ("fourth", 4), ("last", -1)):  # fmt: skip
        if slowo.startswith(rdzen):
            return n
    return int(slowo[0])


def _z_dniem(s: Start, m: re.Match, t: str) -> tuple[Start, int]:
    """Początek nazwany dniem tygodnia, razem z tym, co stoi obok i mówi, który to dzień."""
    dzien = _numer_tygodniowy(m["wd"])
    ktory = _ktory(m["ktory"]) if m["ktory"] else 0
    o = _OBOK.match(t, m.end())
    if o is None:
        return replace(s, dzien_tyg=dzien, ktory=ktory, niejasny=bool(ktory and ktory != 1)), m.end()
    g, koniec = o.groupdict(), o.end()
    if g["wm"] and not (g["wp"] or ktory):
        return replace(s, dzien_tyg=dzien), m.end()
    if g["za"]:
        return replace(s, niejasny=True), koniec
    if g["nast"]:
        return replace(s, wzgledny="tydzien", dzien_tyg=dzien), koniec
    if g["po"]:  # bez daty to „po Nowym Roku”
        data = re.match(_DATA_CALA, g["po_data"]) if g["po_data"] else None
        return replace(s, dzien_tyg=dzien, po_dacie=True, **(_z_daty(data.groupdict()) if data else {})), koniec
    if g["wm"]:
        rok = int(g["wr"] or 0)
        return replace(s, dzien_tyg=dzien, ktory=ktory or 1, miesiac=_NUMERY[g["wm"][:3]], rok=rok), koniec
    pola = {"dzien": int(g["dg"])} if g["dg"] else _z_daty(g)
    return replace(s, nazwany=dzien, **pola), koniec


def _start(m: re.Match, t: str) -> Start:
    g = m.groupdict()
    mocne = g["mocne"] is not None
    po = (g["mocne"] or g["slabe"] or "").split()[-1] in ("po", "after")
    pewny = mocne or (not po and g["slabe"] != "since" and _PRZED.search(t[: m.start()]) is not None)
    s = Start(m[0], pewny, po=po)
    koniec = m.end()
    if g["wd"]:
        s, koniec = _z_dniem(s, m, t)
        s = replace(s, slowa=t[m.start() : koniec])
    elif nazwa := next((n for n in ("rok", "tydzien", "nmies", "jutro") if g[n]), None):
        s = replace(s, wzgledny=nazwa)
    else:
        s = replace(s, **_z_daty(g))
        if n := _NAZWANY_ZA_DATA.match(t, koniec):
            s, koniec = replace(s, nazwany=_numer_tygodniowy(n["n"]), slowa=t[m.start() : n.end()]), n.end()
    return s


def _pelny_dzien(m: re.Match) -> str:
    n = _numer_dnia(m["pl"]) if m["pl"] else 7 + _SKROTY[m["en"]]
    return m["przed"] + _PELNE_DNI[n]


def _czytelnie(tekst: str) -> str:
    return _SKROT_STARTU.sub(_pelny_dzien, " ".join(_bez_ogonkow(tekst).split()))


def znajdz(tekst: str) -> Start | None:
    """Początek zadania w tych słowach: najpierw pewny, potem taki, o którym trzeba rozstrzygnąć."""
    t = _czytelnie(tekst)
    wszystkie = [_start(m, t) for m in _POCZATEK.finditer(t)]
    if s := next((x for x in wszystkie if x.pewny), None) or next(iter(wszystkie), None):
        return s
    if m := _SAM_POCZATEK.search(t):
        return Start(t[m.start() :][:40])
    return None


def od_dnia(pora: Pora, dzis: date) -> str:
    """„, od 07.01” za opisem pory, dopóki pierwszy dzień jest przed nami."""
    if not pora.od or (d := date.fromisoformat(pora.od)) <= dzis:
        return ""
    return f", od {d:%d.%m}"


def z_poczatkiem(pora: Pora, kiedy: str, dzis: date) -> Pora | None:
    """Dla pola, w którym stoi sama pora („od 7 stycznia w środy o 9”): dokłada do niej pierwszy dzień. None: jest
    w nim mowa o początku, ale daty z tego nie policzę, więc pory nie wolno przyjąć bez niego."""
    if pora.jednorazowa or (s := znajdz(kiedy)) is None:
        return pora
    d = s.data(dzis)
    return None if d is None or s.niezgodny(dzis) else replace(pora, od=d.isoformat())
