"""Liczenie z tabeli: wybór wierszy, ich liczba, sumy i podział na grupy robi program, a nie model z pamięci.

Wynik zawsze mówi, z ilu wierszy wybrano ile, i pokazuje te wiersze z numerami z pliku. Czego nie dało się policzyć
(tekst zamiast kwoty, wiersz „Razem”, warunek, którego nie ma w kolumnie), jest nazwane, a nie pominięte po cichu.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import porownanie, seria
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

TABELE = {".csv", ".xlsx", ".xlsm", ".xls"}
PODPOWIEDZ_OD = 8  # od tylu wierszy liczenie z pamięci zaczyna się mylić
_WIERSZ_Z_LICZBA = re.compile(
    r"(?m)^(?=.*[^\W\d]{2}).*[ |\t](?!\d+\.\d+\.\d)-?\d[\d.,]*(?: ?(?:zł|PLN|EUR|%|€))?[ |\t]*$"
)  # wiersz tabeli kończy liczba
MAX_WIERSZY = 150  # tyle wybranych wierszy idzie do modelu; liczby i tak są z całości
MAX_GRUP = 200
MAX_WARTOSCI = 12
W_WIERSZU = "razem w wierszu"
KOLOR = "kolor w arkuszu"
UKRYTY = "ukryty w arkuszu"
DODANE = {W_WIERSZU, KOLOR, UKRYTY}  # kolumny od programu, nie z pliku
MAX_ZNAKOW = 16_000  # na wypisane wiersze albo grupy
WARUNKI = ("jest", "nie_jest", "zawiera", "od", "do", "puste")
OKRESY = {"dzien": "%d.%m.%Y", "miesiac": "%m.%Y", "rok": "%Y"}
RAZEM = re.compile(
    r"(razem|suma|sumy|w sumie|ogółem|ogolem|łącznie|lacznie|podsumowanie|total|subtotal|grand total)\b.{0,20}", re.I
)


@dataclass
class Suma:
    kolumna: str
    razem: Decimal = Decimal(0)
    ile: int = 0
    najmniej: Decimal | None = None
    najwiecej: Decimal | None = None
    godziny: bool = False

    def dodaj(self, x: Decimal) -> None:
        self.razem += x
        self.ile += 1
        self.najmniej = x if self.najmniej is None else min(self.najmniej, x)
        self.najwiecej = x if self.najwiecej is None else max(self.najwiecej, x)

    def pisz(self, x: Decimal | None) -> str:
        if x is None:
            return ""
        if self.godziny:
            minuty = int((x * 60).to_integral_value())
            return f"{'-' if minuty < 0 else ''}{abs(minuty) // 60}:{abs(minuty) % 60:02d}"
        x = x.quantize(Decimal("0.0001")).normalize()
        ulamek = max(-int(x.as_tuple().exponent), 0)
        return f"{x:,.{2 if 0 < ulamek < 2 else ulamek}f}".replace(",", "\u00a0").replace(".", ",")  # noqa: PLR2004


@dataclass
class Grupa:
    nazwy: list[str]
    wiersze: int = 0
    sumy: list[Suma] = field(default_factory=list)


def _norma(t: object) -> str:
    return " ".join(str(t).casefold().split())


def _godziny(v: Any, t: str) -> Decimal | None:
    """Czas pracy: 8:00 w arkuszu albo w tekście. Data z godziną to nie czas pracy."""
    if isinstance(v, timedelta):
        return Decimal(str(v.total_seconds())) / 3600
    if isinstance(v, time):
        return Decimal(v.hour) + Decimal(v.minute) / 60 + Decimal(v.second) / 3600
    if isinstance(v, str) and (m := re.fullmatch(r"(\d{1,4}):([0-5]\d)(?::([0-5]\d))?", t.strip())):
        return Decimal(m[1]) + Decimal(m[2]) / 60 + Decimal(m[3] or 0) / 3600
    return None


def nazwa_kolumny(lista: seria.Lista, n: object, pole: str) -> str:
    """Nazwa kolumny tak, jak stoi w pliku."""
    k = seria.klucz(n)
    pasuje = [x for x in lista.kolumny if seria.klucz(x) == k]
    if not k or not pasuje:
        raise BladPamieci(f"{pole}: w tabeli ({lista.skad}) nie ma kolumny „{n}”; są: {', '.join(lista.kolumny)}")
    if len(pasuje) > 1:
        raise BladPamieci(
            f"{pole}: w tabeli są {len(pasuje)} kolumny „{pasuje[0]}”, więc nie wiadomo, o którą chodzi. Policz to w "
            "kod_uruchom albo podaj tabelę w polu dane z różnymi nazwami kolumn"
        )
    return pasuje[0]


def _nazwy(lista: seria.Lista, n: Any, pole: str) -> list[str]:
    n = n if isinstance(n, list) else [n] if n else []
    return list(dict.fromkeys(nazwa_kolumny(lista, x, pole) for x in n))


def _bez_sum(lista: seria.Lista) -> tuple[list[seria.Wiersz], list[seria.Wiersz]]:
    """Wiersze danych osobno od wierszy „Razem”, które policzyłyby wszystko drugi raz. Wiersz sumy bywa bez podpisu:
    same liczby, a pierwsza kolumna, wypełniona wszędzie indziej, jest pusta."""
    dane, sumy = [], []
    z_pliku = [k for k in lista.kolumny if seria.klucz(k) not in DODANE]
    pierwsza = seria.klucz(lista.kolumny[0]) if lista.kolumny else ""
    bez_pierwszej = [w for w in lista.wiersze if not w.teksty.get(pierwsza)]
    for w in lista.wiersze:
        pelne = {k: t for k, t in w.teksty.items() if t and k not in DODANE}
        podpis = next(iter(pelne.values())).strip(" :")
        # „Suma” bywa też początkiem nazwy firmy, więc dłuższy podpis przy komplecie danych to zwykły wiersz.
        razem = RAZEM.fullmatch(podpis) and (" " not in podpis or len(pelne) < len(z_pliku))
        razem = razem or (
            len(bez_pierwszej) == 1
            and w is bez_pierwszej[0]
            and len(lista.wiersze) > 2  # noqa: PLR2004
            and all(porownanie._liczba(w.surowe.get(k), t) is not None for k, t in pelne.items())
        )
        (sumy if razem else dane).append(w)
    return dane, sumy


# --- warunki --------------------------------------------------------------------------------------------------------------


class _Warunek:
    def __init__(self, lista: seria.Lista, w: Any) -> None:
        if not isinstance(w, dict) or not any(k in w for k in WARUNKI) or set(w) - {"kolumna", *WARUNKI}:
            raise BladPamieci(
                'gdzie: [{"kolumna": "Status", "jest": ["nowe", "w toku"]}, {"kolumna": "Data", "od": "2026-12-01", '
                f'"do": "2026-12-31"}}]; w każdym warunku kolumna i coś z: {", ".join(WARUNKI)}'
            )
        self.kolumna = nazwa_kolumny(lista, w.get("kolumna"), "gdzie")
        self.k = seria.klucz(self.kolumna)
        self.w = w
        self.nieczytelne: list[int] = []
        self.jest, self.nie_jest, self.zawiera = (self._lista(w.get(x)) for x in ("jest", "nie_jest", "zawiera"))
        self.granice = {x: self._granica(x, w[x]) for x in ("od", "do") if w.get(x) not in (None, "")}

    @staticmethod
    def _lista(x: Any) -> list[str]:
        return [str(v) for v in (x if isinstance(x, list) else [] if x is None else [x])]

    def _granica(self, pole: str, x: Any) -> date | Decimal:
        t = str(x)
        g = porownanie._data(x, t) or porownanie._liczba(x, t)
        if g is None:
            raise BladPamieci(
                f"gdzie, {self.kolumna}: „{pole}” to liczba albo data, np. 100 albo 2026-12-31, a jest „{x}”"
            )
        return g

    @staticmethod
    def _rowne(v: Any, t: str, x: str) -> bool:
        if _norma(t) == _norma(x):
            return True
        if (a := porownanie._data(v, t)) and (b := porownanie._data(x, x)):
            return a == b
        a, b = porownanie._liczba(v, t), porownanie._liczba(x, x)
        return a is not None and a == b

    def pasuje(self, wiersz: seria.Wiersz) -> bool:
        v, t = wiersz.surowe.get(self.k), wiersz.teksty.get(self.k, "")
        if self.w.get("puste") is not None and bool(self.w["puste"]) != (not t):
            return False
        if self.jest and not any(self._rowne(v, t, x) for x in self.jest):
            return False
        if any(self._rowne(v, t, x) for x in self.nie_jest):
            return False
        if self.zawiera and not any(_norma(x) in _norma(t) for x in self.zawiera):
            return False
        for pole, g in self.granice.items():
            x = porownanie._data(v, t) if isinstance(g, date) else porownanie._liczba(v, t)
            if x is None:
                if t:
                    self.nieczytelne.append(wiersz.nr)
                return False
            if (x < g) if pole == "od" else (x > g):
                return False
        return True

    def opis(self) -> str:
        cz = []
        for pole, slowo in (("jest", "to"), ("nie_jest", "to nie"), ("zawiera", "zawiera")):
            if x := getattr(self, pole):
                cz.append(f"{slowo} „{'” albo „'.join(x)}”")
        cz += [f"{pole} {seria.tekst(g) if isinstance(g, date) else g}" for pole, g in self.granice.items()]
        if self.w.get("puste") is not None:
            cz.append("puste" if self.w["puste"] else "niepuste")
        return f"{self.kolumna} {' i '.join(cz)}"

    def uwagi(self, wiersze: list[seria.Wiersz]) -> list[str]:
        """Wartość z warunku, której w kolumnie nie ma, to najczęściej inne słowo na to samo."""
        wynik = []
        pola = [(w.surowe.get(self.k), w.teksty.get(self.k, "")) for w in wiersze]
        brak = [x for x in (*self.jest, *self.nie_jest) if not any(self._rowne(v, t, x) for v, t in pola)]
        brak += [x for x in self.zawiera if not any(_norma(x) in _norma(t) for _, t in pola)]
        ile = Counter(t or "(puste)" for _, t in pola)
        jakie = ", ".join(f"„{skrot(t, 40)}” ({n})" for t, n in ile.most_common(MAX_WARTOSCI))
        jakie += f" i {len(ile) - MAX_WARTOSCI} innych" if len(ile) > MAX_WARTOSCI else ""
        if brak:
            wynik.append(f"UWAGA: w kolumnie „{self.kolumna}” nigdzie nie ma „{'”, „'.join(brak)}”. Jest tam: {jakie}.")
        elif len(ile) <= MAX_WARTOSCI and not self.granice:
            wynik.append(f"W kolumnie „{self.kolumna}” jest w całej tabeli: {jakie}.")
        if self.nieczytelne:
            wynik.append(
                f"UWAGA: „{self.kolumna}” w wierszach {seria._numery(sorted(set(self.nieczytelne)))} nie jest datą ani "
                "liczbą, więc te wiersze nie weszły. Obejrzyj je."
            )
        return wynik


# --- całość ---------------------------------------------------------------------------------------------------------------


def _wartosc_grupy(w: seria.Wiersz, kolumna: str, okres: str) -> tuple[tuple, str]:
    k = seria.klucz(kolumna)
    t = w.teksty.get(k, "")
    if okres and (d := porownanie._data(w.surowe.get(k), t)):
        t = d.strftime(OKRESY[okres])
        return (0, d.year, d.month if okres != "rok" else 0, d.day if okres == "dzien" else 0), t
    return (1, _norma(t)), t or "(puste)"


def _sumuj(wiersze: list[seria.Wiersz], kolumny: list[str], uwagi: list[str] | None = None) -> list[Suma]:
    wynik = []
    for kolumna in kolumny:
        s, k, zle, puste = Suma(kolumna), seria.klucz(kolumna), [], []
        czasy = {w.nr: x for w in wiersze if (x := _godziny(w.surowe.get(k), w.teksty.get(k, ""))) is not None}
        s.godziny = bool(czasy)
        for w in wiersze:
            t = w.teksty.get(k, "")
            x = czasy.get(w.nr) if czasy else porownanie._liczba(w.surowe.get(k), t)
            if x is not None:
                s.dodaj(x)
            else:
                (zle if t else puste).append(w.nr)
        if uwagi is not None and zle:
            co = ", ".join(f"„{t}”" for t in dict.fromkeys(skrot(w.teksty[k], 30) for w in wiersze if w.nr in zle[:5]))
            uwagi.append(
                f"UWAGA: „{kolumna}” w wierszach {seria._numery(zle)} nie jest liczbą ({co}), więc suma ich nie obejmuje."
            )
        if uwagi is not None and puste:
            uwagi.append(f"„{kolumna}” jest pusta w wierszach {seria._numery(puste)}.")
        wynik.append(s)
    return wynik


def _tabelka(naglowek: list[str], wiersze: list[list[str]]) -> tuple[str, int]:
    """Tyle wierszy, ile mieści się w wyniku, i ich liczba."""
    linie, znakow = [" | ".join(naglowek)], 0
    for w in wiersze:
        linie.append(" | ".join(w))
        znakow += len(linie[-1])
        if znakow > MAX_ZNAKOW:
            break
    return "\n".join(linie), len(linie) - 1


def _dodaj_wierszami(lista: seria.Lista, kolumny: list[str]) -> list[str]:
    """Nowa kolumna z sumą kolumn obok siebie: godziny osoby z dni tygodnia, sprzedaż towaru z miesięcy."""
    if W_WIERSZU in {seria.klucz(k) for k in lista.kolumny}:
        raise BladPamieci(f"w tabeli jest już kolumna „{W_WIERSZU}”, użyj jej w suma zamiast razem_z")
    zle: list[str] = []
    godziny = False
    for w in lista.wiersze:
        razem, ile = Decimal(0), 0
        for k in map(seria.klucz, kolumny):
            v, t = w.surowe.get(k), w.teksty.get(k, "")
            czas = _godziny(v, t)
            x = czas if czas is not None else porownanie._liczba(v, t)
            godziny = godziny or czas is not None
            if x is not None:
                razem, ile = razem + x, ile + 1
            elif t:
                zle.append(f"wiersz {w.nr}, {next(n for n in kolumny if seria.klucz(n) == k)}: „{skrot(t, 30)}”")
        w.surowe[W_WIERSZU] = razem if ile else None
        w.teksty[W_WIERSZU] = Suma(W_WIERSZU).pisz(razem) if ile else ""
    lista.kolumny.append(W_WIERSZU)
    uwagi = [f"„{W_WIERSZU}” to {' + '.join(kolumny)}" + (", w godzinach." if godziny else ".")]
    if zle:
        reszta = f" i {len(zle) - 15} dalszych" if len(zle) > 15 else ""  # noqa: PLR2004
        uwagi.append(f"UWAGA: nie są liczbami, więc nie weszły do sumy: {'; '.join(zle[:15])}{reszta}.")
    return uwagi


def dodaj_wyglad(lista: seria.Lista) -> list[str]:
    """Kolory i ukryte wiersze jako zwykłe kolumny: „te na żółto” i „podziel według koloru” liczą się jak każde inne."""
    if lista.plik is None or lista.plik.suffix.lower() not in (".xlsx", ".xlsm"):
        return []
    from openkamil import wyglad_arkusza

    w = wyglad_arkusza.czytaj(lista.plik).get(lista.arkusz)
    if w is None:
        return []
    ukryte = set(w.ukryte_wiersze)
    for nazwa, wartosci in (
        (KOLOR, {x.nr: w.kolory(x.nr) for x in lista.wiersze}),
        (UKRYTY, {x.nr: "tak" if x.nr in ukryte else "nie" for x in lista.wiersze}),
    ):
        if len(set(wartosci.values())) < 2 or nazwa in map(seria.klucz, lista.kolumny):  # noqa: PLR2004
            continue
        lista.kolumny.append(nazwa)
        for x in lista.wiersze:
            x.surowe[nazwa] = x.teksty[nazwa] = wartosci[x.nr]
    if not w.reguly:
        return []
    return [f"Kolory z reguł arkusza nie są w kolumnie „{KOLOR}”, policz je warunkiem: {'; '.join(w.reguly[:5])}."]


@dataclass
class Wybor:
    warunki: list[_Warunek]
    dane: list[seria.Wiersz]
    razem: list[seria.Wiersz]  # wiersze „Razem”, poza danymi
    wybrane: list[seria.Wiersz]


def wybierz(lista: seria.Lista, gdzie: list[Any] | None, dopiski: list[str]) -> Wybor:
    """Wiersze, które spełniają wszystkie warunki naraz. `dopiski`: z `dodaj_wyglad`."""
    brak = {seria.klucz(w.get("kolumna")) for w in gdzie or [] if isinstance(w, dict)} - set(lista.kolumny)
    if UKRYTY in brak:  # nic się nie różni: wszystkie wiersze widać albo wszystkie są ukryte
        lista.kolumny.append(UKRYTY)
        for x in lista.wiersze:
            x.surowe[UKRYTY] = x.teksty[UKRYTY] = "tak" if lista.ukryte else "nie"
    if KOLOR in brak:
        raise BladPamieci(
            " ".join([f"w tabeli ({lista.skad}) wiersze nie różnią się kolorem komórek ani liter.", *dopiski])
        )
    warunki = [_Warunek(lista, w) for w in gdzie or []]
    dane, razem = _bez_sum(lista)
    return Wybor(warunki, dane, razem, [w for w in dane if all(x.pasuje(w) for x in warunki)])


def policz(
    lista: seria.Lista,
    *,
    gdzie: list[Any] | None = None,
    suma: Any = None,
    razem_z: Any = None,
    grupuj: Any = None,
    okres: str = "",
    kolumny: Any = None,
    sortuj: str = "",
    malejaco: bool = False,
    ile: int | None = None,
    druga: tuple[seria.Lista, str, str] | None = None,
) -> str:
    """Tekst dla modelu. `druga`: (lista, kolumna z nazwą, kolumna z wartością) do zestawienia z grupami, np. stan na
    półce obok tego, co zamówiono."""
    if okres and okres not in OKRESY:
        raise BladPamieci(f"okres: {', '.join(OKRESY)}")
    dopiski: list[str] = []
    if razem_z:
        dopiski = _dodaj_wierszami(lista, _nazwy(lista, razem_z, "razem_z"))
        suma = [*(suma if isinstance(suma, list) else [suma] if suma else []), W_WIERSZU]
    dopiski += dodaj_wyglad(lista)
    wybor = wybierz(lista, gdzie, dopiski)
    dane, razem, warunki, wybrane = wybor.dane, wybor.razem, wybor.warunki, wybor.wybrane
    sumy_k, grupy_k = _nazwy(lista, suma, "suma"), _nazwy(lista, grupuj, "grupuj")
    pokaz_k = _nazwy(lista, kolumny, "kolumny")
    if not pokaz_k:
        ile_razy = Counter(seria.klucz(k) for k in lista.kolumny)
        pokaz_k = [k for k in lista.kolumny if ile_razy[seria.klucz(k)] == 1]
    if druga and (len(grupy_k) != 1 or len(sumy_k) > 1):
        raise BladPamieci("zestaw: podaj jedną kolumnę w grupuj (nazwa towaru, osoby) i najwyżej jedną w suma")
    uwagi = [*lista.uwagi, *dopiski, *(u for x in warunki for u in x.uwagi(dane))]
    if lista.ukryte:
        uwagi.append(
            f"W arkuszu są ukryte wiersze ({lista.ukryte}, filtr albo ukrycie); są policzone razem z resztą. "
            f"Tylko to, co widać na ekranie: gdzie „{UKRYTY}” jest „nie”."
        )
    if razem:
        uwagi.append(f"Wiersze z sumą ({seria._numery([w.nr for w in razem])}) pominąłem, żeby nie liczyć dwa razy.")
    sumy = _sumuj(wybrane, sumy_k, uwagi)
    czesci = [
        f"Policzone przez program z {lista.skad}: pasuje {len(wybrane)} z {len(dane)} wierszy danych"
        + (f" ({'; '.join(x.opis() for x in warunki)})" if warunki else "")
        + "."
    ]
    czesci += [
        f"Suma „{s.kolumna}”: {s.pisz(s.razem)}"
        + (
            f" (liczb: {s.ile}, najmniej {s.pisz(s.najmniej)}, najwięcej {s.pisz(s.najwiecej)}, "
            f"średnio {s.pisz(round(s.razem / s.ile, 2))})"
            if s.ile > 1
            else ""
        )
        for s in sumy
    ]
    if grupy_k:
        czesci.append(_podzial(wybrane, grupy_k, sumy_k, okres, sortuj, malejaco, ile, druga, uwagi))
    else:
        if sortuj:
            k = nazwa_kolumny(lista, sortuj, "sortuj")
            wybrane = _posortowane(wybrane, k, malejaco)
        limit = min(ile or MAX_WIERSZY, MAX_WIERSZY)
        tresc = [[str(w.nr), *(skrot(w.teksty.get(seria.klucz(k), ""), 200) for k in pokaz_k)] for w in wybrane[:limit]]
        tabelka, limit = _tabelka(["nr", *pokaz_k], tresc)
        if tresc:
            czesci.append("Wiersze (numer z pliku na początku):\n" + tabelka)
        if len(wybrane) > limit:
            czesci.append(f"Pokazano {limit} z {len(wybrane)} wierszy; liczba i sumy są ze wszystkich {len(wybrane)}.")
    return "\n".join([*czesci, *dict.fromkeys(uwagi)])


def _posortowane(wiersze: list[seria.Wiersz], kolumna: str, malejaco: bool) -> list[seria.Wiersz]:
    k = seria.klucz(kolumna)

    def wartosc(w: seria.Wiersz) -> tuple:
        v, t = w.surowe.get(k), w.teksty.get(k, "")
        if (d := porownanie._data(v, t)) is not None:
            return 0, Decimal(d.toordinal()), ""
        if (x := _godziny(v, t)) is not None or (x := porownanie._liczba(v, t)) is not None:
            return 0, x, ""
        return 1, Decimal(0), _norma(t)

    pelne = sorted((w for w in wiersze if w.teksty.get(k)), key=wartosc, reverse=malejaco)
    return [*pelne, *(w for w in wiersze if not w.teksty.get(k))]


def _podzial(
    wiersze: list[seria.Wiersz],
    grupy_k: list[str],
    sumy_k: list[str],
    okres: str,
    sortuj: str,
    malejaco: bool,
    ile: int | None,
    druga: tuple[seria.Lista, str, str] | None,
    uwagi: list[str],
) -> str:
    grupy: dict[tuple, tuple[list[str], list[seria.Wiersz]]] = {}
    for w in wiersze:
        pola = [_wartosc_grupy(w, k, okres) for k in grupy_k]
        grupy.setdefault(tuple(p[0] for p in pola), ([p[1] for p in pola], []))[1].append(w)
    wynik = [(klucz, Grupa(nazwy, len(ww), _sumuj(ww, sumy_k))) for klucz, (nazwy, ww) in grupy.items()]
    wynik.sort(key=lambda x: x[0])
    if sortuj:
        ktora = [seria.klucz(k) for k in sumy_k]
        if seria.klucz(sortuj) in ktora:
            i = ktora.index(seria.klucz(sortuj))
            wynik.sort(key=lambda x: x[1].sumy[i].razem, reverse=malejaco)
        elif seria.klucz(sortuj) == "wierszy":
            wynik.sort(key=lambda x: x[1].wiersze, reverse=malejaco)
        elif seria.klucz(sortuj) in {seria.klucz(k) for k in grupy_k}:
            wynik.sort(key=lambda x: x[0], reverse=malejaco)
        else:
            raise BladPamieci(f"sortuj przy grupuj: „wierszy” albo jedna z: {', '.join([*grupy_k, *sumy_k])}")
    naglowek = [*grupy_k, "wierszy", *(f"suma {k}" for k in sumy_k)]
    dodatek: dict[str, list[str]] = {}
    if druga:
        dodatek = _zestaw(wynik, druga, sumy_k, uwagi)
        naglowek += [f"{druga[2]} ({druga[0].skad})", "różnica (druga minus ta)"]
    limit = min(ile or MAX_GRUP, MAX_GRUP)
    tresc = [
        [*g.nazwy, str(g.wiersze), *(s.pisz(s.razem) for s in g.sumy), *dodatek.get(_norma(g.nazwy[0]), [])]
        for _, g in wynik[:limit]
    ]
    tabelka, limit = _tabelka(naglowek, tresc)
    return f"Podział, grup: {len(wynik)}\n{tabelka}" + (
        f"\nPokazano {limit} z {len(wynik)} grup." if len(wynik) > limit else ""
    )


def _zestaw(
    grupy: list[tuple[tuple, Grupa]], druga: tuple[seria.Lista, str, str], sumy_k: list[str], uwagi: list[str]
) -> dict[str, list[str]]:
    lista, nazwa, wartosc = druga
    wiersze, _ = _bez_sum(lista)
    tam: dict[str, list[seria.Wiersz]] = {}
    for w in wiersze:
        if t := w.teksty.get(seria.klucz(nazwa), ""):
            tam.setdefault(_norma(t), []).append(w)
    wynik, brak, malo = {}, [], []
    for _, g in grupy:
        n = _norma(g.nazwy[0])
        if n not in tam:
            wynik[n] = ["brak", ""]
            brak.append(g.nazwy[0])
            continue
        s = _sumuj(tam[n], [wartosc], uwagi)[0]
        tu = g.sumy[0].razem if sumy_k else Decimal(g.wiersze)
        if not s.ile:
            wynik[n] = ["nie podano", ""]
            brak.append(g.nazwy[0])
            continue
        roznica = s.razem - tu
        wynik[n] = [s.pisz(s.razem), s.pisz(roznica)]
        if roznica < 0:
            malo.append(f"{g.nazwy[0]} ({s.pisz(-roznica)})")
    if malo:
        uwagi.append(f"Na drugiej liście jest mniej niż policzone tu, brakuje: {', '.join(malo[:30])}.")
    elif not brak:
        uwagi.append("Na drugiej liście nigdzie nie jest mniej niż policzone tu.")
    tylko_tam = [n for n in tam if n not in wynik]
    if brak:
        blisko = {b: difflib.get_close_matches(_norma(b), tylko_tam, 1, 0.6) for b in brak[:30]}
        opisy = [f"{b} (podobne: „{tam[x[0]][0].teksty[seria.klucz(nazwa)]}”)" if x else b for b, x in blisko.items()]
        uwagi.append(
            f"UWAGA: na drugiej liście ({lista.skad}) nie ma wartości dla: {', '.join(opisy)}. Sprawdź, czy nie nazywa "
            "się tam inaczej, i nie pisz, że to zero."
        )
    if tylko_tam:
        nazwy = [tam[n][0].teksty[seria.klucz(nazwa)] for n in tylko_tam[:15]]
        reszta = f" i {len(tylko_tam) - 15} innych" if len(tylko_tam) > 15 else ""  # noqa: PLR2004
        uwagi.append(f"Tylko na drugiej liście: {', '.join(nazwy)}{reszta}.")
    return wynik


def podpowiedz(plik: Path, tekst: str) -> str:
    """Do przeczytanej tabeli: czym ją policzyć. Pusty tekst dla krótkich tabel i innych plików."""
    roz = plik.suffix.lower()
    if roz in (".pdf", ".docx") and len(_WIERSZ_Z_LICZBA.findall(tekst)) >= PODPOWIEDZ_OD:
        return (
            "\n(Tabelę z tego pliku program bierze wprost, bez przepisywania: tabele_do_excela robi z niej arkusz, a "
            "tabela_policz, listy_porownaj i wplaty_rozlicz liczą prosto z tego pliku.)"
        )
    if roz not in TABELE or tekst.count("\n") < PODPOWIEDZ_OD:
        return ""
    return (
        "\n(Wybór wierszy, ich liczbę, sumy i podział według kolumny policz przez tabela_policz albo programem w "
        "kod_uruchom. Policzone z pamięci gubi wiersze.)"
    )
