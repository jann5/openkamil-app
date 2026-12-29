"""Kilka terminów w jednej wiadomości („4.01 o 9 o przeglądzie, 8.01 o 10 o dentyście”): który jest który.

`znajdz()` wyjmuje z wiadomości osoby każdy dzień i godzinę i łączy je w terminy (dzień wspólny dla kilku godzin,
„jutro o 9 X, o 12 Y”, przechodzi na każdą z nich). Porę każdego liczy `pora.termin`, jak przy jednym terminie.
`wybierz()` znajduje ten, który wskazał model słowami człowieka.

Termin rozumie model, a program go sprawdza i liczy: `od_modelu()` czyta chwilę z pola `kiedy` („2026-12-22 15:00”,
„dzisiaj o 15”), a `godziny()` mówi, jakie godziny da się w ogóle wyczytać ze słów osoby, w dowolnym zapisie."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from openkamil.rutyny import pora as rdzen
from openkamil.rutyny.pora import Pora, strefa_tz

_NAZWY_DNI = (
    r"poniedzial(?:ek|ku)|wtor(?:ek|ku)|sro(?:da|de|dy)|czwart(?:ek|ku)|piat(?:ek|ku)|sobot(?:a|e|y)|"
    r"niedziel(?:a|e|i)"
)
_DAYS = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\b\.?"
)
_PL_N = r"(?:\d{1,3}|" + "|".join(rdzen._ILE) + r")"
_EN_N = r"(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty)"
_ILE_CZASU = re.compile(  # „one hour later”, „o dwie godziny”, „15 minut”: ile czasu, nie która godzina
    rf"\b(?:{_PL_N}|{_EN_N})[\s-]*(?:godzin\w*|godz\b|hours?\b|hrs?\b|minut\w*|mins?\b|dni\b|dzien\b|days?\b"
    r"|tydzien\b|tygodni\w*|weeks?\b)"
)
_GODZ_SLOWNIE = "|".join(rdzen._SLOWNIE_GODZ)
_DOPISEK = r"(?:\s+(?:rano|z\s+rana|wieczorem|wieczor|po\s+poludniu|w\s+nocy)\b)?"
_EN_DOPISEK = r"(?:\s*o['’]?clock)?(?:\s+(?:in\s+the\s+(?:morning|afternoon|evening)|at\s+night))?"

_DZIEN = re.compile(
    "|".join(
        (
            rf"\b(?:(?:w|we|na|do)\s+)?(?:(?:przyszl|nastepn|najblizsz)\w+\s+)?(?:{_NAZWY_DNI})\b",
            r"\bpojutrze\b|\bjutro\b|\bdzis(?:iaj)?\b",
            rf"\bza\s+(?:{_PL_N}\s+)?(?:dni|dzien|doby|dobe|tydzien|tygodni\w*)\b",
            # „8.01”, „8.01.2027”, ale nie „o 8.30”
            r"(?<![\d.:])(?<!\bo )(?<!godz\. )(?<!godzinie )\b(?:[0-2]?\d|3[01])\.(?:0?[1-9]|1[0-2])"
            r"(?:\.20\d\d)?(?![\d:]|\.\d)",
            r"\b\d{1,2}\s+(?:stycz|lut|marc|kwiet|maj|czerw|lip|sierp|wrze|pazdzier|listopad|grud)\w*(?:\s+20\d\d)?",
            r"\b20\d\d-\d\d-\d\d\b",
            r"\bday\s+after\s+tomorrow\b|\btomorrow\b|\btoday\b|\btonight\b",
            rf"\bin\s+{_EN_N}\s+(?:days?|weeks?)\b",
            rf"\b(?:(?:on|next|this|by)\s+)?(?:{_DAYS})\b",
            rf"\b(?:on\s+)?{_MONTHS}\s+(?:the\s+)?\d{{1,2}}(?:st|nd|rd|th)?\b(?!:)(?:,?\s+20\d\d)?",
            rf"\b(?:on\s+)?(?:the\s+)?\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTHS}(?![a-z])(?:,?\s+20\d\d)?",
            r"\b(?:on|by)\s+\d{1,2}/\d{1,2}(?:/20\d\d)?\b",
        )
    )
    + _DOPISEK
)
_GODZINA = re.compile(
    "|".join(
        (
            r"\bo\s+(?:godz(?:inie|\.)?\s+)?\d{1,2}(?:[:.]\d\d|\s(?:00|15|30|45)\b)?(?![\d%])" + _DOPISEK,
            rf"\bo\s+(?:{_GODZ_SLOWNIE})\b" + _DOPISEK,
            r"\bo\s+polnocy\b|\bw\s+poludnie\b|\bo\s+poludniu\b",
            rf"\bwpol\s+do\s+(?:{_GODZ_SLOWNIE})\b" + _DOPISEK,
            r"(?:\bat\s+|@\s*)\d{1,2}(?:[:.]\d\d)?(?![\d%/])(?:\s*[ap]\.?\s?m\b\.?)?" + _EN_DOPISEK,
            r"\b\d{1,2}(?:[:.]\d\d)?\s*[ap]\.?m\b\.?" + _EN_DOPISEK,
            r"\bat\s+(?:noon|midday|midnight)\b",
            r"\bat\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b(?:\s*[ap]\.?\s?m\b\.?)?",
        )
    )
)
_SAMA = re.compile(r"(?<![\d:.])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d:])")  # „jutro 8:30”: liczy się tylko przy dniu
_OD_TERAZ = re.compile(  # „za 10 minut” to już cały termin
    rf"\bza\s+(?:(?:{_PL_N})\s+)?(?:minut\w*|min\b|godzin\w*|godz\b)|\bza\s+(?:kwadrans|pol(?:torej)?\s+godziny)\b"
    rf"|\bin\s+(?:about\s+)?(?:half\s+an\s+hour|a\s+quarter\s+of\s+an\s+hour|{_EN_N}\s*(?:min(?:ute)?s?|hours?|hrs?))\b"
)
_STYK = re.compile(r"[\s,]*(?:at\s+)?")


@dataclass(frozen=True)
class Termin:
    slowa: str  # słowa osoby, z których liczona jest pora: „8.01 o 10”, „jutro o 12”
    pora: Pora | None  # None: już minął albo dalej niż za rok
    godz: tuple[int, int] | None  # miejsce godziny w tekście
    dzien: tuple[int, int] | None  # miejsce dnia w tekście

    @property
    def klucz(self) -> tuple:
        p = self.pora
        return (p.data, p.godzina, p.minuta) if p else (self.slowa,)


@dataclass(frozen=True)
class _Kawalek:
    od: int
    do: int
    co: str  # dzien, godzina, sama, teraz


def _plasko(tekst: str) -> str:
    """Bez polskich znaków i wielkich liter, znak w znak z oryginałem (NFC)."""
    return rdzen._bez_ogonkow(tekst)


def _kawalki(t: str) -> list[_Kawalek]:
    for zbedne in (rdzen._STARE, rdzen._ILOSC):  # „zamiast o 8”, „o 2 pozycje”: to nie terminy
        t = zbedne.sub(lambda m: " " * len(m.group(0)), t)
    wszystkie = [
        _Kawalek(m.start(), m.end(), co)
        for co, wzor in (("teraz", _OD_TERAZ), ("dzien", _DZIEN), ("godzina", _GODZINA), ("sama", _SAMA))
        for m in wzor.finditer(t)
    ]
    wynik: list[_Kawalek] = []
    for k in sorted(wszystkie, key=lambda k: (k.od, k.od - k.do)):
        if not wynik or k.od >= wynik[-1].do:
            wynik.append(k)
    # Sama godzina bez „o” liczy się tylko tuż po dniu („jutro 8:30”).
    return [
        k
        for i, k in enumerate(wynik)
        if k.co != "sama" or (i and wynik[i - 1].co == "dzien" and _styk(t, wynik[i - 1], k))
    ]


def _styk(t: str, a: _Kawalek, b: _Kawalek) -> bool:
    return _STYK.fullmatch(t, a.do, b.od) is not None


def _pary(t: str, kawalki: list[_Kawalek]) -> list[tuple[_Kawalek | None, _Kawalek | None]]:
    """(dzień, godzina) każdego terminu. Godzina należy do dnia tuż przed nią; inaczej do dnia tuż po niej, który
    nie ma własnej („o 12 w piątek”), chyba że wcześniejszy dzień czeka jeszcze na godzinę („4.01 przegląd o 9”);
    inaczej do ostatniego dnia przed nią."""
    wynik: list[tuple[_Kawalek | None, _Kawalek | None]] = [(None, k) for k in kawalki if k.co == "teraz"]
    k = [x for x in kawalki if x.co != "teraz"]

    def tuz(i: int, j: int) -> bool:  # dzień i godzina obok siebie, w tej kolejności
        return (
            0 <= i and j < len(k) and {k[i].co == "dzien", k[j].co == "dzien"} == {True, False} and _styk(t, k[i], k[j])
        )

    przypisane: dict[int, int | None] = {}
    dzien = None
    for i, x in enumerate(k):
        if x.co == "dzien":
            dzien = i
        elif tuz(i - 1, i):
            przypisane[i] = i - 1
        elif tuz(i, i + 1) and not tuz(i + 1, i + 2) and (dzien is None or dzien in przypisane.values()):
            przypisane[i] = i + 1
        else:
            przypisane[i] = dzien
    for i, x in enumerate(k):
        if x.co != "dzien" or i in przypisane.values():
            continue
        # Dzień bez godziny przy sobie bierze wcześniejsze godziny bez dnia („o 10, a chodzi o jutro”).
        wolne = [g for g, d in przypisane.items() if d is None and g < i]
        for g in wolne:
            przypisane[g] = i
        if not wolne:
            wynik.append((x, None))
    wynik += [(None if d is None else k[d], k[g]) for g, d in przypisane.items()]
    return sorted(wynik, key=lambda p: (p[1] or p[0]).od)


def znajdz(tekst: str, teraz: datetime, strefa: str) -> list[Termin]:
    """Terminy z wiadomości w kolejności, w jakiej padły."""
    tekst = unicodedata.normalize("NFC", tekst)
    t = _plasko(tekst)
    if len(t) != len(tekst):
        tekst = t
    wynik = []
    for d, g in _pary(t, _kawalki(t)):
        czesci = [tekst[d.od : d.do]] if d else []
        if g:
            godzina = tekst[g.od : g.do]
            czesci.append(f"o {godzina}" if g.co == "sama" else godzina)
        if d and g and g.co != "sama" and d.do <= g.od and _styk(t, d, g):
            slowa = tekst[d.od : g.do]
        else:
            slowa = " ".join(czesci)
        slowa = " ".join(slowa.split())
        wynik.append(
            Termin(slowa, rdzen.termin(slowa, teraz, strefa), (g.od, g.do) if g else None, (d.od, d.do) if d else None)
        )
    return wynik


def rozne(terminy: list[Termin]) -> list[Termin]:
    """Po jednym terminie na każdą chwilę (to samo powiedziane dwa razy to jeden termin)."""
    return list({x.klucz: x for x in reversed(terminy)}.values())[::-1]


def miejsca(fragment: str, tekst: str) -> list[tuple[int, int]]:
    """Gdzie w słowach osoby stoi dokładnie ten fragment (całe słowa, bez wielkości liter i polskich znaków)."""
    slowa = [s.strip(".,;:!?„”\"'()") for s in _plasko(unicodedata.normalize("NFC", fragment)).split()]
    if not (slowa := [s for s in slowa if s]):
        return []
    wzor = r"(?<![\w.:])" + r"[\s,]+".join(map(re.escape, slowa)) + r"(?!\w|[.:]\d)"
    return [m.span() for m in re.finditer(wzor, _plasko(unicodedata.normalize("NFC", tekst)))]


def wybierz(terminy: list[Termin], fragment: str, tekst: str, teraz: datetime, strefa: str) -> Termin | None:
    """Ten jeden termin z wiadomości, o który chodzi we fragmencie; None, gdy żaden albo więcej niż jeden."""

    def nachodzi(a: tuple[int, int] | None, b: list[tuple[int, int]]) -> bool:
        return a is not None and any(a[0] < do and od < a[1] for od, do in b)

    if gdzie := miejsca(fragment, tekst):
        trafione = [x for x in terminy if nachodzi(x.godz, gdzie)] or [x for x in terminy if nachodzi(x.dzien, gdzie)]
        if len(jeden := rozne(trafione)) == 1:
            return jeden[0]
    # Fragment złożony ze słów z dwóch miejsc („jutro o 12”) albo godzina zapisana inaczej („o 10:00”): ta sama chwila.
    chwile = {x.klucz for x in znajdz(fragment, teraz, strefa) if x.pora}
    if len(chwile) != 1:
        return None
    return next((x for x in terminy if x.klucz in chwile), None)


# --- godzina na raz czy stała --------------------------------------------------------------------------------------------

_CYKL = re.compile(
    r"\b(?:codzien\w*|dziennie|tygodniowo|miesiecznie|kazd\w+|daily|weekly|monthly|nightly|every|each|weekdays|weekends"
    r"|co\s+(?:dzien|noc|tydzien|miesiac|rok|godzin\w*|rano|wieczor|weekend|pol|kwadrans|drug\w+|pare|kilka|\d+|dwa|trzy)"
    r"|raz\s+(?:w|we|na)\s+(?:dzien|dobe|tygodniu|tydzien|miesiacu|miesiac|roku|rok)|once\s+(?:a|an|per|every)"
    r"|w\s+dni\s+(?:robocze|powszednie)|weekendy|poniedzialki|wtorki|srody|czwartki|piatki|soboty|niedziele"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days)\b"
)
_RAZ = re.compile(  # „raz, o 15”, ale nie „jeszcze raz” ani „raz w miesiącu”
    r"(?<!jeszcze )\b(?:raz|jednorazow\w*|once|one[- ](?:off|time))\b(?!\s+(?:jeszcze|w|we|na|dziennie|a|an|per|every)\b)"
)
_ZAKRES = re.compile(r"\b(?:od|do|from|until|till|since|starting|przed|before|po|after)\s+$")  # „od 28.12”: początek
_POCZATEK_ZDANIA = re.compile(
    r"(?:^|[.!?;:,\n]|\b(?:a|i|and|oraz|natomiast|ale|but|then|potem)\b)[\s\"„]*(?:(?:tylko|jeszcze|also|just|on)\s+)*$"
)
_PRZYPOMNIJ = re.compile(r"\b(?:przypomnij|remind)(?:\s+(?:mi|nam|me|us))?\s+$")
_OBOK = re.compile(r"[\s,]*(?:at\s+)?")


def _dni_i_raz(t: str) -> list[tuple[int, int]]:
    """Daty („jutro”, „28.12”, „za dwa dni”) i słowa „raz”. Nazwy dni tygodnia liczą osobno `nieuzyte` i `pora`."""
    daty = [m.span() for m in _DZIEN.finditer(t) if not re.search(rf"\b(?:{_NAZWY_DNI})\b|{_DAYS}", m.group())]
    return [(od, do) for od, do in daty + [m.span() for m in _RAZ.finditer(t)] if not _ZAKRES.search(t[:od])]


def na_jeden_raz(tekst: str, kiedy: str, godzina: tuple[int, int], teraz: datetime, strefa: str) -> str | None:
    """Godzina ma własny dzień albo jest na raz, więc nie jest porą stałego zadania: oddaje słowa, z których to widać.

    Rozstrzyga to, co stoi najbliżej godziny: data albo „raz” przed nią (lub tuż za nią) kontra rytm („codziennie”,
    „w piątki”). Data liczy się jako pora tylko przy godzinie, na początku zdania albo po „przypomnij”, bo „co mam
    dziś w kalendarzu” to treść."""
    k = _plasko(unicodedata.normalize("NFC", kiedy))
    if _dni_i_raz(k) and not _CYKL.search(k):
        return " ".join(kiedy.split())
    tekst = unicodedata.normalize("NFC", tekst)
    if len(t := _plasko(tekst)) != len(tekst):
        tekst = t
    znalezione = [x for x in znajdz(tekst, teraz, strefa) if x.godz]
    wszystkie = [x.godz for x in znalezione]
    pasuja = [x.godz for x in znalezione if x.pora and (x.pora.godzina, x.pora.minuta) == godzina]

    def z_tresci(od: int, do: int) -> bool:
        """„…at 15:00 tomorrow's meetings”, „o 9 listę na dziś, o 15 …”: to słowo należy do treści, nie do tej pory."""
        if re.match(r"['’]s\b", t[do:]):
            return True
        dalej = min((a for a, _ in wszystkie if a >= do), default=None)
        if dalej is None or "," not in t[do:dalej] or _POCZATEK_ZDANIA.search(t[:od]):
            return False
        return any(b <= od for _, b in wszystkie)  # koniec zdania o wcześniejszej godzinie

    def przy_godzinie(od: int, do: int) -> bool:
        return any(
            (do <= a and _OBOK.fullmatch(t, do, a)) or (b <= od and _OBOK.fullmatch(t, b, od)) for a, b in wszystkie
        )

    na_raz = [
        (od, do)
        for od, do in _dni_i_raz(t)
        if not z_tresci(od, do)
        and (przy_godzinie(od, do) or _POCZATEK_ZDANIA.search(t[:od]) or _PRZYPOMNIJ.search(t[:od]))
    ]
    znaczniki = [(od, do, True) for od, do in na_raz] + [(*m.span(), False) for m in _CYKL.finditer(t)]
    slowa = []
    for a, b in pasuja:
        # Tuż za godziną („o 15 jutro”), o ile nie otwiera następnej („o 9, jutro o 15”).
        tuz = [
            z
            for z in znaczniki
            if z[0] >= b
            and _OBOK.fullmatch(t, b, z[0])
            and not any(x >= z[1] and _OBOK.fullmatch(t, z[1], x) for x, _ in wszystkie)
        ]
        przed = [z for z in znaczniki if z[1] <= a]
        znacznik = min(tuz) if tuz else max(przed, key=lambda z: z[1], default=None)
        if znacznik is None or not znacznik[2]:
            return None  # choć raz ta godzina stoi jako stała
        slowa.append(tekst[min(a, znacznik[0]) : max(b, znacznik[1])])
    return " ".join(slowa[0].split()) if slowa else None


# --- termin od modelu a słowa człowieka ----------------------------------------------------------------------------------

_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)(?:[ t]|,\s*)(?:o |at )?(\d{1,2}):(\d\d)(?![\d:])")
_AMPM = re.compile(r"\b(\d{1,2})(?:[:.]\d\d)?\s*([ap])\.?\s?m\b")
_LICZBA = re.compile(r"(?<![\d.:])(\d{1,2})(?:[:.](\d\d))?(?![\d%])")
_GODZINY_SLOWEM = {
    s: h
    for h, slowa in enumerate(
        (
            "pierwszej|one", "drugiej|two", "trzeciej|three", "czwartej|four", "piatej|piata|five", "szostej|szosta|six",
            "siodmej|siodma|seven", "osmej|osma|eight", "dziewiatej|dziewiata|nine", "dziesiatej|dziesiata|ten",
            "jedenastej|jedenasta|eleven", "dwunastej|dwunasta|twelve", "trzynastej", "czternastej", "pietnastej",
            "szesnastej", "siedemnastej", "osiemnastej", "dziewietnastej", "dwudziestej",
        ),
        start=1,
    )
    for s in slowa.split("|")
}  # fmt: skip


def pelna_data(kiedy: str) -> bool:
    """„2026-12-22 15:00”: dzień i godzina wprost, więc nie dopasowujemy tego do słów osoby."""
    return _ISO.search(rdzen._bez_ogonkow(kiedy)) is not None


def od_modelu(kiedy: str, teraz: datetime, strefa: str) -> tuple[datetime, bool] | None:
    """(chwila, czy podany jest dzień) z pola `kiedy`; None, gdy nie da się z niego odczytać godziny. Chwila może być
    w przeszłości: to wywołujący mówi wtedy, że ten termin minął."""
    tz = strefa_tz(strefa)
    t = " ".join(rdzen._bez_ogonkow(kiedy).split())
    if m := _ISO.search(t):
        try:
            return datetime(*map(int, m.groups()), tzinfo=tz), True
        except ValueError:
            return None
    if rdzen.rozpoznaj(kiedy) is not None:
        return None
    pl = " ".join(rdzen._bez_ogonkow(rdzen._po_polsku(kiedy)).split())
    dzis = teraz.astimezone(tz).date()
    d, g = rdzen._dzien(pl, dzis), rdzen._godzina(pl, sama=True)
    if g is None and rdzen._odstep(pl) is None:  # sam dzień: godziny model nie podał
        return None
    if (p := rdzen.termin(kiedy, teraz, strefa)) is not None and (g is None or (p.godzina, p.minuta) == g):
        chwila = rdzen._lokalnie(date.fromisoformat(p.data), p.godzina, p.minuta, tz)
        return chwila, d is not None or rdzen._odstep(pl) is not None
    if g is None:
        return None
    chwila = rdzen._lokalnie(d or dzis, *g, tz)  # „22.12 15:00” bez „o” albo termin, który minął
    return (chwila, True) if d is not None else (chwila if chwila > teraz else chwila + timedelta(days=1), False)


def godziny(tekst: str) -> set[int]:
    """Godziny (0–23), które da się wyczytać ze słów osoby w dowolnym zapisie. Szeroko: to tylko sprawdzian, czy model
    nie wziął godziny znikąd. „At 3” to 15, a 3 w nocy tylko przy „w nocy”, „rano”, „3 am” albo zapisie cyframi („3:00”)."""
    t = rdzen._bez_ogonkow(unicodedata.normalize("NFC", tekst))
    noc = rdzen._NOCA.search(t) is not None
    wynik: set[int] = set()
    if re.search(r"\bpolnoc\w*|\bmidnight\b", t):
        wynik.add(0)
    if re.search(r"\b(?:w|do|przed|o) poludni[eau]\b|\bnoon\b|\bmidday\b", t):
        wynik.add(12)
    for zbedne in (rdzen._STARE, rdzen._ILOSC, _DZIEN, _OD_TERAZ, _ILE_CZASU):  # „zamiast o 8”, „4.01”: to nie godziny
        t = zbedne.sub(" ", t)
    for m in _AMPM.finditer(t):
        if (h := int(m[1])) <= 12:
            wynik.add(h % 12 + (12 if m[2] == "p" else 0))
    t = _AMPM.sub(" ", t)
    liczby = []
    popoludnie = re.search(r"\bwieczor\w*|\bpo poludniu\b|\bpo pol\b|\bafternoon\b|\bevening\b|\btonight\b", t)
    for m in _LICZBA.finditer(t):
        if m[2] and popoludnie and int(m[1]) < 12:  # „o 5:00 po południu”
            wynik.add(int(m[1]) + 12)
        liczby.append((int(m[1]), m[1].startswith("0") or m[2] is not None))
    liczby += [(h, False) for s, h in _GODZINY_SLOWEM.items() if re.search(rf"\b{s}\b", t)]
    for h, doslownie in liczby:
        if h > 23:
            continue
        if doslownie or h == 0 or h > 12:
            wynik.add(h)
        elif h == 12:
            wynik |= {12, 0} if noc else {12}
        elif h <= 4:
            wynik |= {h, h + 12} if noc else {h + 12}
        else:
            wynik |= {h, h + 12}
    return wynik


def domyslne_godziny(tekst: str) -> set[int]:
    """Godziny, które program sam daje dniu bez godziny: 9, po południu 15, wieczorem 18."""
    t = rdzen._bez_ogonkow(tekst)
    wynik = {9}
    if re.search(r"\bpo poludniu\b|\bafternoon\b", t):
        wynik.add(15)
    if re.search(r"\bwieczor\w*|\bevening\b|\btonight\b", t):
        wynik.add(18)
    return wynik


def godzina_bez_dnia(terminy: list[Termin], tekst: str) -> bool:
    """Czy któraś godzina padła bez dnia tuż przy sobie („w czwartek mam lekarza, przypomnij o 12”): może wtedy chodzić
    o dziś albo jutro, choć program dopisał jej dzień z innej części zdania."""
    t = _plasko(unicodedata.normalize("NFC", tekst))
    for x in terminy:
        if x.godz is None:
            continue
        if x.dzien is None:
            return True
        pierwszy, drugi = sorted((x.dzien, x.godz))
        if _STYK.fullmatch(t, pierwszy[1], drugi[0]) is None:
            return True
    return False
