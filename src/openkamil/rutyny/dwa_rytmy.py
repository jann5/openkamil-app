"""Dwa rytmy w jednym zdaniu: „w każdy piątek o 15 podsumuj zamówienia od poniedziałku do piątku”.

Czytanie pory (`pora.py`) widzi słowa, a nie budowę zdania, więc zakres z treści potrafił nadpisać porę. Tu szukamy
wszystkich wzmianek o powtarzaniu (PL i EN) i grupujemy te, które stoją razem. Gdy zostają dwie różne grupy:

- porę wskazuje ta, która stoi przy godzinie albo na początku zdania, a druga jest wtedy treścią,
- gdy budowa zdania tego nie rozstrzyga, nie wybieramy po cichu: oddajemy oba odczyty.

Dni wyliczane równolegle („on Mondays about gym and on Thursdays about swimming”) należą do pory razem."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

from openkamil.rutyny import pora as rdzen

DZIENNIE, TYGODNIOWO, DNI, ZAKRES, MIESIECZNIE = "dziennie", "tygodniowo", "dni", "zakres", "miesiac"
_Z_DNIAMI = (DNI, ZAKRES)

_DZIEN = "(?:" + "|".join(rdzen._DZIEN_RDZEN) + ")"
_MNOGI = r"(?:poniedzialki|wtorki|srody|czwartki|piatki|soboty|niedziele)\b"
_LISTA = rf"(?:(?:\s*,\s*|\s+(?:i|oraz)\s+)(?:we?\s+)?{_DZIEN}\w*)*"
_FULL = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_KROTKI = r"(?:mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)"
_DAY = rf"(?:{_FULL}|{_KROTKI})s?\b"
_EN_LISTA = rf"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)(?:on\s+)?{_DAY})*"
_PRZYSLOWEK = r"(?=\s*(?:$|[,.;:!]|at\b|on\b|in\s+the\b|@))"
_NR = (
    r"(?:\d{1,2}(?:\s?-?(?:go|tego)|\.)?|pierwszego|drugiego|trzeciego|czwartego|piatego|szostego|siodmego|osmego|"
    r"dziewiatego|dziesiatego|pietnastego|dwudziestego|ostatni(?:ego|m)?|przedostatni(?:ego|m)?)"
)
_KTORY_EN = r"(?:\d{1,2}(?:st|nd|rd|th)?|first|second|third|fourth|fifth|tenth|fifteenth|twentieth|last)"

_WZMIANKI = tuple(
    (rodzaj, re.compile(wzor))
    for rodzaj, wzor in (
        (ZAKRES, rf"\bod\s+{_DZIEN}\w*\s+do\s+{_DZIEN}\w*"),
        (
            ZAKRES,
            r"\b(?:(?:w|we)\s+)?(?:kazd\w+\s+)?(?:dni\s+(?:robocze|powszednie)|dzien\s+(?:roboczy|powszedni)|"
            r"dnia\s+(?:roboczego|powszedniego))\b",
        ),
        (ZAKRES, rf"\b(?:from\s+)?{_DAY}\s*(?:\bto\b|\bthrough\b|\bthru\b|\buntil\b|\btill\b|-|–)\s*{_DAY}"),
        (
            ZAKRES,
            r"\b(?:(?:on|every|each)\s+)?(?:all\s+)?(?:weekdays|(?:working|business|week)\s+days|workdays)\b"
            r"|\b(?:every|each|on)\s+(?:weekday|(?:working|business|week)\s+day|workday)\b",
        ),
        (DNI, rf"\b(?:co|(?:w\s+)?kazd\w+)\s+(?:(?:drug\w+\s+)?tydzien\s+|drug\w+\s+)?(?:we?\s+)?{_DZIEN}\w*{_LISTA}"),
        (DNI, rf"\b(?:(?:w|we)\s+)?{_MNOGI}{_LISTA}"),
        (DNI, r"\b(?:w\s+weekendy|co\s+weekend|w\s+kazdy\s+weekend)\b"),
        (DNI, rf"\b(?:every|each)\s+(?:single\s+|other\s+)?{_DAY}{_EN_LISTA}"),
        (DNI, rf"\b(?:on\s+)?{_FULL}s\b{_EN_LISTA}"),
        (DNI, r"\b(?:(?:every|each|on)\s+(?:the\s+)?weekends?|weekends)\b"),
        (
            DZIENNIE,
            r"\b(?:codziennie|co\s?dzien(?:nie)?(?!\s+(?:roboczy|powszedni))|co\s+rano|co\s+wieczor\w*|"
            r"kazdego\s+(?:dnia(?!\s+(?:roboczego|powszedniego))|ranka|poranka|wieczoru)|"
            r"(?:w\s+)?kazdy\s+dzien(?!\s+(?:roboczy|powszedni))|raz\s+dziennie)\b",
        ),
        (
            DZIENNIE,
            r"\b(?:every|each)\s+(?:single\s+)?(?:day|morning|afternoon|evening|night)\b|\beveryday\b"
            rf"|\bonce\s+(?:a|per)\s+day\b|\b(?:daily|nightly)\b{_PRZYSLOWEK}",
        ),
        (
            TYGODNIOWO,
            r"\b(?:co\s+(?:(?:drugi|2)\s+)?tydzien|co\s+(?:dwa|2)\s+tygodnie|co\s+tygodnia|kazdego\s+tygodnia|"
            rf"raz\s+w\s+tygodniu|(?:every|each)\s+week|once\s+(?:a|per)\s+week)\b|\bweekly\b{_PRZYSLOWEK}",
        ),
        (
            MIESIECZNIE,
            rf"\b(?:{_NR}\s+(?:(?:dnia|dzien|dniu)\s+)?(?:(?:kazdego|kazdym|tego)\s+)?miesiaca|"
            r"(?:(?:\d{1,2}|jeden|dwa|trzy|cztery|piec)\s+)?(?:dni|dzien)\s+przed\s+(?:koncem|ostatnim\s+dniem)\s+"
            r"(?:(?:kazdego|tego)\s+)?miesiaca|co\s+miesiac(?:\s+\d{1,2}\s?-?(?:go|tego))?|kazdego\s+miesiaca|"
            r"kazdego\s+\d{1,2}\s?-?(?:go|tego)|na\s+(?:koniec|poczatku)\s+(?:kazdego\s+)?miesiaca|raz\s+w\s+miesiacu)\b",
        ),
        (
            MIESIECZNIE,
            rf"\b(?:on\s+)?(?:the\s+)?{_KTORY_EN}\s+(?:day\s+)?of\s+(?:the|each|every)\s+month\b"
            r"|\b(?:every|each)\s+month(?:\s+on\s+the\s+\d{1,2}(?:st|nd|rd|th)?)?\b"
            r"|\b(?:start|beginning|end)\s+of\s+(?:each|every)\s+month\b"
            rf"|\bmonthly\b{_PRZYSLOWEK}",
        ),
    )
)

# To, co może stać między godziną a porą albo między początkiem zdania a porą, i nadal jest to jedno wyrażenie.
_CZAS = (
    r"(?:(?:o|na)\s+(?:godz\w*\.?\s+)?\d{1,2}(?:[:.]\d\d)?|\d{1,2}[:.]\d\d|(?:at\s+|to\s+|@\s*)\d{1,2}(?:[:.]\d\d)?(?:\s*[ap]\.?m\b\.?)?"
    r"|\d{1,2}(?::\d\d)?\s*[ap]\.?m\b\.?|at\s+(?:noon|midnight)|o\s+(?:polnocy|poludniu)|w\s+poludnie|o\s+\w+(?:tej)\b)"
)
_PORA_DNIA = r"(?:rano|wieczorem|po\s+poludniu|w\s+nocy|in\s+the\s+(?:morning|afternoon|evening)|at\s+night)"
_OBOJETNE = (
    r"(?:w|we|na|on|tylko|only|jedynie|prosze|please|teraz|jednak|odtad|now|zmien\w*|przestaw\w*|ustaw\w*|przenies\w*|"
    r"przesun\w*|change|move|it|to|ma|byc|make|rob|zrob|zeby)\b"
)
_SCISLE = re.compile(rf"(?:\s|[,;:()\-–—]|(?<!\w)(?:{_CZAS}|{_PORA_DNIA}|{_OBOJETNE}))*")
_LACZNIE = re.compile(
    rf"(?:\s|[,;:()\-–—&]|(?<!\w)(?:{_CZAS}|{_PORA_DNIA}|{_OBOJETNE}|"
    r"(?:i|oraz|plus|a|takze|tez|rowniez|jeszcze|and|also|ale|but|zawsze|always|przypomin\w*|przypomnij|wysyl\w*|wyslij|"
    r"przysyla\w*|przyslij|pisz|napisz|daj|dawaj|sprawdzaj|sprawdz|rob|zrob|uruchamiaj|remind|send|check|mi|nam|me|us)"
    r"\b))*"
)
_ZACZYNA_GODZINA = re.compile(rf"\s*(?:[,–—-]\s*)?(?:(?:{_PORA_DNIA})\s+)?(?<!\w){_CZAS}")
_KONCZY_GODZINA = re.compile(rf"(?<!\w)(?:{_CZAS})(?:\s+{_PORA_DNIA})?\s*(?:[,–—-]\s*)?(?:(?:w|we|on)\s+)?$")
_ODRZUCONE = re.compile(
    r"\b(?:nie|zamiast|bez|oprocz|poza|z\s+wyjatkiem|not|instead\s+of|rather\s+than|except|without)\s+"
    r"(?:(?:w|we|na|on|the)\s+)*$"
)
_CYTAT = re.compile(r"„[^”\"]*[”\"]|\"[^\"]*\"|«[^»]*»|“[^”]*”")
_ZAMIAST = re.compile(r"\b(?:zamiast|instead\s+of|rather\s+than)\s+(?:(?:w|we|na|on|the)\s+)*$")
_I = re.compile(r"^[^.!?]*\b(?:i|oraz|and)\s+$")
_TYLKO = re.compile(r"\b(?:tylko|only|jedynie)\s+$")
_ZNACZNIK = re.compile(r"(?:on|every|each|we?|co|kazd\w+)\s")  # dzień powiedziany jak pora, nie sama nazwa w treści
_PO_PRZECINKU = re.compile(r"[,;]\s*(?:(?:and|i|oraz|a)\s+)?$")


@dataclass
class _Wzmianka:
    rodzaj: str
    od: int
    do: int
    dni: frozenset[int] = frozenset()


def _dni(rodzaj: str, t: str) -> frozenset[int]:
    if rodzaj not in _Z_DNIAMI:
        return frozenset()
    if "weekend" in t:
        return frozenset({5, 6})
    numery = []
    for x in re.findall(rf"{_DZIEN}\w*|\b{_DAY}", t):
        if re.match(_DZIEN, x):
            numery.append(next(i for i, r in enumerate(rdzen._DZIEN_RDZEN) if re.match(r, x)))
        else:
            numery.append(("mon", "tue", "wed", "thu", "fri", "sat", "sun").index(x[:3]))
    if rodzaj == ZAKRES:
        if len(numery) < 2:
            return frozenset(range(5))
        od, do = numery[0], numery[-1]
        return frozenset((od + i) % 7 for i in range((do - od) % 7 + 1))
    return frozenset(numery)


def _przygotuj(tekst: str) -> tuple[str, str]:
    """Tekst z rozwiniętymi skrótami dni i jego wersja do szukania (te same pozycje znaków, bez ogonków)."""
    pelny = rdzen._rozwin_skroty(unicodedata.normalize("NFC", tekst))
    proste = rdzen._bez_ogonkow(pelny).replace("’", "'")
    return pelny, proste if len(proste) == len(pelny) else ""


def _wzmianki(t: str) -> list[_Wzmianka]:
    wszystkie = sorted(
        ((m.start(), -m.end(), rodzaj) for rodzaj, wzor in _WZMIANKI for m in wzor.finditer(t)),
    )
    pominiete = [m.span() for wzor in (rdzen._OPROCZ, *rdzen._BEZ_DNI, _CYTAT) for m in wzor.finditer(t)]
    wynik: list[_Wzmianka] = []
    for od, do, rodzaj in wszystkie:
        do = -do
        przed, po = t[:od], t[do:]
        if wynik and od < wynik[-1].do:
            continue
        if any(a <= od < b for a, b in pominiete) or _ODRZUCONE.search(przed):
            continue
        # „od środy” i „do soboty” to nie „w środy”, a „z piątku na …” to pora, z której osoba rezygnuje.
        if rodzaj == DNI and not re.match(r"we?\s", t[od:]) and re.search(r"\b(?:od|do|z|ze|za)\s+$", przed):
            continue
        if re.search(r"\b(?:z|ze|from)\s+$", przed) and re.match(r"\s+(?:na|to)\b", po):
            continue
        if rodzaj == MIESIECZNIE and re.search(r"\b(?:z|za|o)\s+$", przed):
            continue  # „raport z końca miesiąca” to treść
        wynik.append(_Wzmianka(rodzaj, od, do, _dni(rodzaj, t[od:do])))
    return wynik


def _pasuja(grupa: list[_Wzmianka], nowa: _Wzmianka) -> bool:
    """Czy dwie wzmianki stojące obok siebie mogą mówić o jednej porze."""
    rodzaje = {w.rodzaj for w in grupa}
    if MIESIECZNIE in rodzaje or nowa.rodzaj == MIESIECZNIE:
        return rodzaje == {nowa.rodzaj}
    if nowa.rodzaj in _Z_DNIAMI:  # dni dokładają się („w dni robocze i w soboty”), te same dwa razy to dwie pory
        return all(not (w.dni & nowa.dni) for w in grupa)
    return True  # „codziennie w dni robocze”, „co tydzień w piątki”


def _grupy(t: str, wzmianki: list[_Wzmianka]) -> list[list[_Wzmianka]]:
    grupy: list[list[_Wzmianka]] = []
    for w in wzmianki:
        obok = grupy and _LACZNIE.fullmatch(t[grupy[-1][-1].do : w.od]) is not None
        wyliczane = (  # „w poniedziałki o siłowni i w czwartki o basenie”: treść między dniami nie rozdziela wyliczenia
            grupy and w.rodzaj == DNI == grupy[-1][-1].rodzaj and _I.search(t[grupy[-1][-1].do : w.od])
        )
        if (obok or wyliczane) and _pasuja(grupy[-1], w):
            grupy[-1].append(w)
        elif (  # „codziennie o 9 sprawdzaj sklep, ale tylko w dni robocze”: „tylko” zawęża porę
            grupy
            and w.rodzaj in (*_Z_DNIAMI, MIESIECZNIE)
            and _TYLKO.search(t[: w.od])
            and {x.rodzaj for x in grupy[-1]} <= {DZIENNIE, TYGODNIOWO}
        ):
            grupy[-1].append(w)
        else:
            grupy.append([w])
    return grupy


def _przy_porze(t: str, grupa: list[_Wzmianka]) -> bool:
    """Grupa stoi na początku zdania albo tuż przy godzinie, więc to pora, a nie część treści."""
    od, do = grupa[0].od, grupa[-1].do
    return bool(_SCISLE.fullmatch(t[:od]) or _ZACZYNA_GODZINA.match(t[do:]) or _KONCZY_GODZINA.search(t[:od]))


def _przy_godzinie(t: str, grupa: list[_Wzmianka]) -> bool:
    return bool(_ZACZYNA_GODZINA.match(t[grupa[-1].do :]) or _KONCZY_GODZINA.search(t[: grupa[0].od]))


def _rownolegle(t: str, wzmianka: _Wzmianka) -> bool:
    """Kolejny dzień powiedziany tak samo jak pora, więc może być drugą pozycją tego samego wyliczenia."""
    return wzmianka.rodzaj == DNI and bool(_ZNACZNIK.match(t, wzmianka.od))


def _z_dniami(pora: rdzen.Pora | None, wzmianki: list[_Wzmianka]) -> rdzen.Pora | None:
    """Pora tygodniowa z dniami wszystkich wzmianek; None, gdy niczego do niej nie dodają."""
    if pora is None or pora.rodzaj != rdzen.TYGODNIOWO:
        return None
    dni = set(pora.dni).union(*(w.dni for w in wzmianki))
    return replace(pora, dni=tuple(sorted(dni))) if len(dni) > len(pora.dni) else None


def _bez(pelny: str, wzmianki: list[_Wzmianka]) -> str:
    for w in sorted(wzmianki, key=lambda w: w.od, reverse=True):
        pelny = f"{pelny[: w.od]} {pelny[w.do :]}"
    return pelny


def _klucz(p: rdzen.Pora) -> tuple:
    return (p.rodzaj, p.dni, p.dzien if p.rodzaj == rdzen.MIESIECZNIE else 0, p.co)


def odczyty(tekst: str) -> tuple[rdzen.Pora, ...]:
    """(): w słowach nie ma dwóch różnych rytmów, czytamy całość jak zwykle. Jedna pora: rytm wskazuje budowa zdania.
    Więcej: nie da się rozstrzygnąć, to są możliwe odczyty."""
    from openkamil.rutyny import koniec  # koniec importuje porę, a pora ten moduł

    pelny, t = _przygotuj(koniec.usun(tekst))  # słowa o końcu zadania to nie rytm
    if not t:
        return ()
    grupy = _grupy(t, _wzmianki(t))
    if len(grupy) == 1:  # „zamiast w dni robocze rób to w piątki”: ten, z którego osoba rezygnuje, nie jest porą
        zastapione = [
            _Wzmianka(rodzaj, m.start(), m.end())
            for rodzaj, wzor in _WZMIANKI
            for m in wzor.finditer(t)
            if _ZAMIAST.search(t[: m.start()])
        ]
        if zastapione and (pora := rdzen._rozpoznaj_calosc(_bez(pelny, zastapione))):
            return (pora,)
    if len(grupy) == 1 and len(grupa := grupy[0]) > 1 and grupa[0].rodzaj == DNI:
        # Angielski czytnik bierze tylko pierwsze „on Mondays”, a „and on Thursdays” po treści to dalej ta sama pora.
        dalsze = [w for w in grupa[1:] if _rownolegle(t, w)]
        if pora := _z_dniami(rdzen._rozpoznaj_calosc(pelny), dalsze):
            return (pora,)
    if len(grupy) < 2:
        return ()
    pory = []
    for i, _ in enumerate(grupy):
        inne = [w for j, g in enumerate(grupy) if j != i for w in g]
        pory.append(rdzen._rozpoznaj_calosc(_bez(pelny, inne)))
    if len({_klucz(p) for p in pory if p}) < 2:
        return tuple(p for p in pory if p)[:1] if all(pory) else ()
    # „on Mondays gym, on Thursdays swimming, at 6pm”: godzina nie stoi przy żadnym, więc same poniedziałki po cichu
    # to zgadywanie. Oddajemy pierwszy dzień i całe wyliczenie.
    if (
        all(_rownolegle(t, g[0]) and not _przy_godzinie(t, g) for g in grupy)
        and all(_PO_PRZECINKU.search(t[: g[0].od]) for g in grupy[1:])
        and pory[0]
        and (razem := _z_dniami(pory[0], [w for g in grupy for w in g]))
    ):
        return (pory[0], razem)
    przy = [i for i, g in enumerate(grupy) if _przy_porze(t, g)]
    if len(przy) == 1:
        rodzaje = {w.rodzaj for w in grupy[przy[0]]}
        dni_obok = any(w.rodzaj in (*_Z_DNIAMI, MIESIECZNIE) for i, g in enumerate(grupy) if i != przy[0] for w in g)
        # Samo „codziennie” albo „co tydzień” drugie miejsce mogłoby zawężać: tego nie rozstrzygamy.
        if not (rodzaje <= {DZIENNIE, TYGODNIOWO} and dni_obok):
            return (pory[przy[0]],) if pory[przy[0]] else ()
    wszystkie = {_klucz(p): p for p in pory if p}
    return tuple(wszystkie.values()) if len(wszystkie) > 1 else ()


def bez_zakresow(tekst: str, tresc: str) -> tuple[str, str]:
    """Do zmiany zadania. Zakres dni, który nie stoi przy godzinie ani po „na”, może być treścią („podsumuj zamówienia
    od poniedziałku do piątku”). Oddaje słowa bez tych, które są też w nowej treści (to na pewno treść), i słowa bez
    wszystkich takich (drugi możliwy odczyt)."""
    pelny, t = _przygotuj(tekst)
    if not t:
        return tekst, tekst
    nowa = " ".join(rdzen._bez_ogonkow(rdzen._rozwin_skroty(tresc)).split())
    luzne = [
        w
        for w in _wzmianki(t)
        if w.rodzaj == ZAKRES and not _przy_porze(t, [w]) and not re.search(r"\b(?:na|to)\s+$", t[: w.od])
    ]
    z_tresci = [w for w in luzne if " ".join(t[w.od : w.do].split()) in nowa]
    return _bez(pelny, z_tresci) if z_tresci else tekst, _bez(pelny, luzne) if luzne else tekst


def ten_rytm(a: rdzen.Pora, b: rdzen.Pora) -> bool:
    """Te same dni powtarzania (godzina może być inna)."""
    return _klucz(a) == _klucz(b)
