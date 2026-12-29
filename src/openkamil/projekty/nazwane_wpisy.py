"""Czy osoba nazwała dokładnie te wpisy, które mają zniknąć.

O karcie decyduje `zgody.ocen`: sprawdza, czy zlecenie nazwało rzecz. Wpis z cudzej tabeli nie ma jednak nazwy, tylko pola
i datę. Ten moduł znajduje w słowach osoby te, które wskazują dokładnie wybrane wpisy („rezerwacja Oli z piątku”), i oddaje
je jako nazwę rzeczy. Gdy pasuje więcej wpisów, niż osoba nazwała, albo coś w jej słowach do nich nie pasuje, nazwy nie ma.

To samo pytanie dotyczy rzeczy, które zrobił sam Kamil (`rzeczy=True`, usuwanie_wlasnych.py): „usuń aplikacje, które dziś
zrobiłeś”. Tam wpis w aplikacji jest już czymś innym: „usuń rezerwację Oli z aplikacji Kawa” nie każe usunąć aplikacji.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import TYPE_CHECKING, Any

from openkamil import wlasne_slowa, zgody

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

WIADOMOSCI = 3  # tyle ostatnich wiadomości osoby: „usuń ją” wskazuje rzecz z poprzedniej

_DNI = (
    r"poniedzial(?:ek|ku|kow\w*)|monday",
    r"wtor(?:ek|ku|kow\w*)|tuesday",
    r"srod(?:a|y|e|zie|ow\w*)|wednesday",
    r"czwart(?:ek|ku|kow\w*)|thursday",
    r"piat(?:ek|ku|kow\w*)|friday",
    r"sobo(?:ta|ty|te|cie|tni\w*)|saturday",
    r"niedziel(?:a|i|e|n\w*)|sunday",
)
_MIESIACE = (
    r"stycz(?:en|nia|niu|niow\w*)|january",
    r"lut(?:y|ego|ym|ow\w*)|february",
    r"mar(?:zec|ca|cu|cow\w*)|march",
    r"kwie(?:cien|tnia|tniu|tniow\w*)|april",
    r"maj(?:a|u|ow\w*)?|may",
    r"czerw(?:iec|ca|cu|cow\w*)|june",
    r"lip(?:iec|ca|cu|cow\w*)|july",
    r"sierp(?:ien|nia|niu|niow\w*)|august",
    r"wrzes(?:ien|nia|niu|niow\w*)|september",
    r"pazdziernik\w*|october",
    r"listopad\w*|november",
    r"grud(?:zien|nia|niu|niow\w*)|december",
)
_WZGLEDNE = {
    -2: r"przedwczoraj\w*",
    -1: r"wczoraj\w*|yesterday",
    0: r"dzis\w*|today",
    1: r"jutr\w*|tomorrow",
    2: r"pojutrz\w*",
}
_OKRES = r"tydzien|tygodni\w*|miesi\w*|roku?|lat|weekend\w*|weeks?|months?|years?|przeszl\w*|przyszl\w*|zeszl\w*|ubiegl\w*|stare|starsze|older?"
_CZAS = re.compile("|".join((*_DNI, *_MIESIACE, *_WZGLEDNE.values(), _OKRES)))
_WPISANE = re.compile(
    r"(?:do|w|za)?pisan\w*|dodan\w*|zrob\w*|stworz\w*|utworz\w*|przygotowa\w*|postawi\w*|zbudowa\w*|"
    r"added|created|entered|made|built|build|wrote"
)
_OSTATNI = re.compile(r"ostatni(?:a|ego|ej)?|najnowsz(?:y|a|ego|ej)|last|latest|newest")
_ILE = {
    **dict.fromkeys(("dwa", "dwie", "oba", "obie", "obydwa", "obydwie", "two", "both"), 2),
    **dict.fromkeys(("trzy", "three"), 3),
    **dict.fromkeys(("cztery", "four"), 4),
    **dict.fromkeys(("piec", "five"), 5),
}
_WPIS = re.compile(  # czym jest wpis: nie mówi, który to
    r"rezerwac\w*|zamowie\w*|zglosze\w*|zapis(?:y|u|ow|em)?|wpis\w*|wizyt\w*|pozycj\w*|wiersz\w*|rekord\w*|dan(?:e|ych)|"
    r"osob\w*|termin\w*|odpowied\w*|wynik\w*|formularz\w*|booking\w*|reservation\w*|orders?|entry|entries|records?|rows?|"
    r"signups?|answers?|results?|submissions?|items?"
)
_GDZIE = re.compile(
    r"aplikac\w*|apk\w*|apce|stron\w*|tabel\w*|baz(?:a|y|ie|e)|list(?:a|y|e|cie)|projek\w*|system\w*|zbior\w*|"
    r"apps?|pages?|sites?|tables?|lists?|databases?|numer\w*|number"
)
_RZECZ = re.compile(  # czym jest rzecz zrobiona przez Kamila: nie mówi, która to
    r"aplikacj\w*|apk\w*|apce|program\w*|stron(?:a|y|e|ie|ke|ka|ki)|projekt\w*|plik\w*|dokument\w*|arkusz\w*|zadani\w*|"
    r"przypomnieni\w*|rutyn\w*|list(?:a|y|e|cie)|rzecz\w*|"
    r"(?:apps?|applications?|pages?|sites?|websites?|projects?|files?|documents?|sheets?|tasks?|reminders?|lists?|things?)"
)
_RZECZY = re.compile(  # kilka naraz: „aplikacje, które dziś zrobiłeś”
    r"aplikacje|apki|programy|strony|projekty|pliki|dokumenty|arkusze|zadania|przypomnienia|rutyny|listy|rzeczy|"
    r"apps|applications|pages|sites|websites|projects|files|documents|sheets|tasks|reminders|lists|things"
)
_ZE_SRODKA = re.compile(r"ze?|we?|from|in|of|on|na")  # „usuń z aplikacji Kawa…”: znika coś w środku, nie sama aplikacja
_DROBNE = re.compile(
    r"tylko|tez|jeszcze|jest|byl\w*|ktor\w*|moj\w*|nasz\w*|swoj\w*|jedn\w*|jedyn\w*|testow\w*|probn\w*|bledn\w*|zbedn\w*|"
    r"only|which|that|my|our|the|from|with|for|test|wrong|od|do|dla|na|ze?|we?|po|przy|imie\w*|nazwisk\w*|pan\w*|"
    r"zostaw\w*|zostaj\w*|zachowaj\w*|keep|leave|mnie|mi|nam|nas|me|us|you|i|we"
)
_POWOD = re.compile(r",?\s*\b(?:bo|poniewa[zż]|gdy[zż]|because|since)\b.*", re.I | re.S)
_WYJATEK = re.compile(r"\s*(?:opr[oó]cz|pr[oó]cz|poza|z wyj[aą]tkiem|except|but not|bez)\b", re.I)
_ZOSTAW = re.compile(r"\b(?:zostaw|zachowaj|zostaj|keep|leave)\w*", re.I)
_I = re.compile(r"\s*,\s*|\s+(?:i|oraz|and)\s+", re.I)
_DATA = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)|(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)")


def _liczba(x: str) -> str:
    return str(int(x)) if x.isdigit() else x


def _usun(g: str) -> bool:
    return bool(zgody._wzor_usuwania().fullmatch(g) or zgody._CO_ZLECA[zgody.R_USUWANIE].fullmatch(g))


def _daty(t: str) -> list[date]:
    wynik = []
    for m in _DATA.finditer(t):
        r, mi, d = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
        try:
            wynik.append(date(int(r), int(mi), int(d)))
        except ValueError:
            continue
    return wynik


def _wartosci(w: Any) -> Iterable[tuple[str, str]]:  # noqa: ANN401 - wpis człowieka
    if isinstance(w, dict):
        for k, x in w.items():
            if isinstance(x, dict | list):
                yield from _wartosci(x)
            elif x is not None and not isinstance(x, bool):
                yield str(k), str(x)
    elif isinstance(w, list):
        for x in w:
            yield from _wartosci(x)
    elif w is not None:
        yield "", str(w)


@dataclass(frozen=True)
class _Wpis:
    numer: str
    slowa: frozenset[str]
    daty: frozenset[date]
    zapisany: frozenset[date]  # kiedy powstał, dla „dodany wczoraj”


def _wpis(numer: str, tresc: Any, czas_osobno: bool) -> _Wpis:  # noqa: ANN401
    slowa = {_liczba(x) for x in zgody._slowa_gole(numer)}
    same, z_godzina, zapisany = set[date](), set[date](), set[date]()
    for pole, w in _wartosci(tresc):
        d = _daty(w)
        if czas_osobno and pole == "czas":  # chwila zapisu z /api/dane, a nie treść wpisu
            zapisany |= set(d)
            continue
        slowa |= {_liczba(x) for x in zgody._slowa_gole(w)}
        if len(w) <= 80:
            slowa |= {g for x in zgody.imiona(w) for g in zgody._slowa_gole(x)}
        if d:
            (same if re.fullmatch(r"\s*[\d./-]+\s*", w) else z_godzina).update(d)
    return _Wpis(numer, frozenset(slowa), frozenset(same or z_godzina or zapisany), frozenset(zapisany or z_godzina))


def _w_dacie(g: str, d: date, dzis: date) -> bool:
    return bool(
        re.fullmatch(_DNI[d.weekday()], g)
        or re.fullmatch(_MIESIACE[d.month - 1], g)
        or ((w := _WZGLEDNE.get((d - dzis).days)) and re.fullmatch(w, g))
    )


@dataclass
class _Czesc:
    """Wyrazy jednej części zdania: które wskazują wpis, a które do żadnego nie pasują."""

    trafione: list[str] = field(default_factory=list)
    obce: list[str] = field(default_factory=list)  # nazwa, liczba albo data, której nie ma w żadnym wpisie
    reszta: list[str] = field(default_factory=list)
    hurtem: str = ""
    ile: int = 0
    ostatni: str = ""
    wiele: str = ""  # „aplikacje”, „pliki”: kilka rzeczy naraz


class _Slowa:
    def __init__(
        self, wpisy: Sequence[tuple[str, Any]], obok: Collection[str], czas_osobno: bool, rzeczy: bool = False
    ) -> None:
        self.wpisy, self.rzeczy = [_wpis(nr, w, czas_osobno) for nr, w in wpisy], rzeczy
        if rzeczy:  # „lista” z tytułu „Lista zakupów” nie wskazuje tej listy
            self.wpisy = [
                replace(w, slowa=frozenset(x for x in w.slowa if not _RZECZ.fullmatch(x)) or w.slowa)
                for w in self.wpisy
            ]
        self.obok = {g for t in obok for g in zgody._slowa_gole(t) if len(g) > 2}
        self.obok |= {g for _, w in wpisy[:1] if isinstance(w, dict) for k in w for g in zgody._slowa_gole(str(k))}
        self.dzis = date.today()

    def pasuje(self, w: _Wpis, slowo: str, zapisane: bool = False) -> bool:
        g = _liczba(zgody._gole(slowo))
        if any(g == x or zgody._ta_sama_nazwa(g, x) for x in w.slowa):
            return True
        return any(_w_dacie(g, d, self.dzis) for d in (w.zapisany if zapisane else w.daty))

    def rozbierz(self, tekst: str) -> _Czesc:
        c, slowa = _Czesc(), re.findall(r"\w+", tekst)
        zapisane = any(_WPISANE.fullmatch(g) for g in zgody._slowa_gole(tekst))
        for i, s in enumerate(slowa):
            g = zgody._gole(s)
            dalej = zgody._gole(slowa[i + 1]) if i + 1 < len(slowa) else ""
            if zgody._HURTEM.fullmatch(g):
                c.hurtem = c.hurtem or s
            elif _usun(g) or g in zgody._TO_SAMO or g in zgody._GRZECZNIE or _WPISANE.fullmatch(g):
                continue
            elif _OSTATNI.fullmatch(g):
                c.ostatni = s
            elif (n := _ILE.get(g) or (int(g) if g.isdigit() and len(g) < 4 else 0)) > 1 and self._co_to().fullmatch(
                dalej
            ):
                c.ile = n
            elif g in _ILE:
                c.ile = _ILE[g]
            elif any(self.pasuje(w, s, zapisane) for w in self.wpisy) and (len(g) > 2 or g.isdigit()):
                c.trafione.append(s)
            elif self.rzeczy and _RZECZ.fullmatch(g):
                c.wiele = c.wiele or (s if _RZECZY.fullmatch(s.casefold()) else "")  # „aplikację” to jedna
            elif self.rzeczy and _WPIS.fullmatch(g):
                c.obce.append(s)
            elif _WPIS.fullmatch(g) or _GDZIE.fullmatch(g) or any(zgody._ta_sama_nazwa(g, x) for x in self.obok):
                continue
            elif any(z.isdigit() for z in g) or _CZAS.fullmatch(g) or (s[0].isupper() and (i or not c.trafione)):
                c.obce.append(s)
            elif g not in zgody.STOP and not _DROBNE.fullmatch(g):
                c.reszta.append(s)
        c.obce = [x for x in c.obce if not _DROBNE.fullmatch(zgody._gole(x)) and zgody._gole(x) not in zgody.STOP]
        self._zapisane = zapisane
        if c.trafione and not c.hurtem:
            co = re.search(r"(?<!\w)(?:co|what)(?!\w)", tekst, re.I) if self.rzeczy and zapisane else None
            c.hurtem = c.wiele or (co[0] if co else "")  # „usuń to, co dziś zrobiłeś”
        return c

    def _co_to(self) -> re.Pattern[str]:
        return _RZECZ if self.rzeczy else _WPIS

    def _wprost(self, tekst: str) -> bool:
        """„Usuń aplikację Kawa”, a nie „usuń zielony przycisk z aplikacji Kawa”: zaraz po poleceniu stoi sama rzecz."""
        slowa = zgody._slowa_gole(tekst)
        od = max((i + 1 for i, g in enumerate(slowa) if _usun(g)), default=0)
        for g in slowa[od:] or slowa:
            if _ZE_SRODKA.fullmatch(g):
                return False
            if _RZECZ.fullmatch(g) or zgody._HURTEM.fullmatch(g) or g in _ILE or g.isdigit() or _OSTATNI.fullmatch(g):
                return True
            if any(self.pasuje(w, g) for w in self.wpisy) and not _WPIS.fullmatch(g):
                return True
            if not (
                _usun(g) or g in zgody._TO_SAMO or g in zgody._GRZECZNIE or g in zgody.STOP or _DROBNE.fullmatch(g)
            ):
                return False
        return True

    def wszystkie_z(self, slowa: Collection[str]) -> set[str]:
        return {w.numer for w in self.wpisy if all(self.pasuje(w, s, self._zapisane) for s in slowa)}

    @staticmethod
    def _cala(w: _Wpis, trafione: Collection[str]) -> bool:
        padly = [_liczba(zgody._gole(s)) for s in trafione]
        return all(any(x == g or zgody._ta_sama_nazwa(g, x) for g in padly) for x in w.slowa if x != w.numer)

    def pewne(self, c: _Czesc) -> bool:
        """Nic w tej części nie wskazuje czegoś innego. Sama data nie wystarcza, gdy obok stoi niezrozumiałe słowo."""
        if c.obce:
            return False
        return not c.reszta or any(not _CZAS.fullmatch(zgody._gole(s)) and not s.isdigit() for s in c.trafione)

    def zbior(self, tekst: str, wiele: bool = False) -> tuple[set[str], str] | None:
        """(numery wpisów, nazwa z tekstu), gdy ta część zdania wskazuje je jednoznacznie."""
        c = self.rozbierz(tekst)
        if not self.pewne(c) or (self.rzeczy and not wiele and not self._wprost(tekst)):
            return None
        if c.ostatni and not c.trafione:
            return ({self.wpisy[0].numer}, c.ostatni) if self.wpisy and not c.reszta and not c.ile else None
        if not c.trafione:
            if (c.hurtem or c.ile == len(self.wpisy)) and not c.reszta and self.wpisy:
                return {w.numer for w in self.wpisy}, c.hurtem or tekst
            return None
        nazwa = " ".join(c.trafione)
        sa = self.wszystkie_z(c.trafione)
        if self.rzeczy and len(sa) > 1 and not c.hurtem and c.ile < 2:  # „kawa” to aplikacja Kawa, a nie Kawa 2
            cale = [w for w in self.wpisy if w.numer in sa and self._cala(w, c.trafione)]
            sa = {cale[0].numer} if len(cale) == 1 else sa
        if len(sa) == 1 and c.ile < 2:
            return sa, nazwa
        if sa and (wiele or c.ile == len(sa) or (c.hurtem and not c.reszta)):
            return sa, f"{c.hurtem} {nazwa}".strip()
        if sa or len(czesci := [x for x in _I.split(tekst) if x.strip()]) < 2:
            return None
        razem = [self.zbior(x) for x in czesci if self.rozbierz(x).trafione]
        if len(razem) < 2 or any(x is None for x in razem) or any(self.rozbierz(x).obce for x in czesci):
            return None
        return {n for x in razem if x for n in x[0]}, nazwa


def nazwy(
    wiadomosci: Sequence[str],
    wpisy: Sequence[tuple[str, Any]],
    wybrane: Collection[str],
    obok: Collection[str] = (),
    *,
    czas_osobno: bool = False,
    rzeczy: bool = False,
) -> tuple[str, ...]:
    """Słowa osoby, które wskazują dokładnie `wybrane` spośród `wpisy` (od najnowszych). `obok`: tytuł aplikacji i nazwa
    zbioru, które mówią, gdzie to jest, a nie który to wpis. `rzeczy`: to całe aplikacje, pliki i zadania, a nie wpisy."""
    if not wybrane or not wpisy:
        return ()
    s, wynik, cel = _Slowa(wpisy, obok, czas_osobno, rzeczy), dict[str, None](), set(wybrane)
    for w in wiadomosci[:WIADOMOSCI]:
        for zdanie in zgody._DO_KONCA_ZDANIA.split(wlasne_slowa.wlasne(w)):
            granice = [0, *(m.start() for m in zgody._INNA_CZESC.finditer(zdanie)), len(zdanie)]
            czesci = [zdanie[a:b] for a, b in zip(granice, granice[1:], strict=False) if zdanie[a:b].strip()]
            for i, czesc in enumerate(czesci):
                czesc = _POWOD.sub("", czesc)
                if _WYJATEK.match(czesc) or (x := s.zbior(czesc)) is None:
                    continue
                numery, nazwa = x
                if len(numery) > 1 and (dalej := czesci[i + 1 :]):
                    bez = [s.zbior(_POWOD.sub("", y), wiele=True) for y in dalej]
                    if any(y is None for y in bez) or not all(_WYJATEK.match(y) or _ZOSTAW.search(y) for y in dalej):
                        continue
                    numery = numery - {n for y in bez if y for n in y[0]}
                if numery == cel and nazwa.strip():
                    wynik[nazwa.strip()] = None
    return tuple(wynik)


def slowa_osoby(p: Praca) -> tuple[str, ...]:
    """Jej wiadomości, od najnowszej; w stałym zadaniu słowa z chwili, gdy je zlecała (tak samo jak w ocenie zgody)."""
    if p.slowa or p.rutyna is None:
        return tuple(p.slowa)
    from openkamil import rutyny
    from openkamil.db import sesja

    with sesja() as s:
        return tuple(x for x in (rutyny.slowa(s, p.rutyna),) if x)


def ten_czas(d: date, dzis: date | None = None) -> tuple[str, ...]:
    """Jak osoba nazwie ten dzień: „dziś”, „wczoraj”, “today”."""
    ile = (d - (dzis or date.today())).days
    return {0: ("dziś", "dzisiaj", "today"), -1: ("wczoraj", "yesterday")}.get(ile, ())


__all__ = ["nazwy", "slowa_osoby", "ten_czas"]
