"""Co liczy jeden kafelek panelu (panele.py): okres, filtr, zapytanie i kształt wyniku.

Zapytanie kafelka pisze Kamil raz, a potem liczy je program. Dlatego daty nie stoją w nim na sztywno: `:od` i `:do` to
początek i koniec wybranego okresu, a `:opiekun` wartość wybrana w filtrze. Wstawiamy je jako teksty SQL i sprawdzamy, że
poza nimi zapytanie ma dokładnie te same słowa i znaki co przedtem: wartość filtra pochodzi z danych, więc może w niej
stać cokolwiek.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from openkamil.bazy.sql import Tok, skanuj
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.listy import Kolumna

OKRESY = ("dzien", "tydzien", "miesiac", "kwartal", "rok")
CZASOWE = ("od", "do", "poprz_od", "poprz_do", "dzis")
LICZBOWE = ("liczba", "postep")
Z_ZAPYTANIEM = (*LICZBOWE, "wykres", "tabela", "widok")
RODZAJE = (*Z_ZAPYTANIEM, "tekst")
MAX_PUNKTOW = 400
MAX_SERII = 4
MAX_W_TABELI = 200  # wierszy na ekranie; suma i liczba wierszy są ze wszystkich
MAX_W_WIDOKU = 1000
MAX_OPCJI = 200
MAX_TEKST = 500
_DATA = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}.*)?")
_LICZBA = re.compile(r"[+-]?\d+(?:\.\d+)?")
_GROSZE = re.compile(r"-?\d{1,12}\.\d{2}")  # kwota, którą baza oddała jako tekst
_SUMUJE = re.compile(r"\b(?:sum|avg|total)\s*\(", re.IGNORECASE)
_FORMATUJE = re.compile(r"\b(?:printf|format)\s*\(\s*'[^']*%[^'a-z%]*[fg]", re.IGNORECASE)
WALUTY = ("zł", "PLN", "€", "EUR", "$", "USD")
_PIENIADZE = re.compile(  # po nazwie kolumny: „1 445,00”, a nie „1 445,0”
    r"\b(?:zł|pln|eur|usd)\b|[€$]|\bkwot|\bcen[ayę]?\b|\bwartoś|\bbrutto|\bnetto|\bkoszt|\bprzych[oó]d|\bzaległ|\bnależn|\bdo zapłaty|\bwynagrodz|\bstawk|\bsalary"
    r"|\bamount|\bprice|\bvalue|\bcost|\brevenue|\bgross\b",
    re.IGNORECASE,
)


# --- okres ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Okres:
    rodzaj: str
    od: date
    do: date  # pierwszy dzień po okresie
    poprz_od: date
    poprz_do: (
        date  # w trwającym okresie: ten sam moment poprzedniego, żeby 5 grudnia porównać z pięcioma dniami listopada
    )
    dzis: date

    @property
    def trwa(self) -> bool:
        return self.od <= self.dzis < self.do


def _poczatek(rodzaj: str, d: date) -> date:
    if rodzaj == "tydzien":
        return d - timedelta(days=d.weekday())
    if rodzaj == "miesiac":
        return d.replace(day=1)
    if rodzaj == "kwartal":
        return date(d.year, (d.month - 1) // 3 * 3 + 1, 1)
    return date(d.year, 1, 1) if rodzaj == "rok" else d


def okres(rodzaj: str, dzis: date, dzien: date | None = None) -> Okres:
    """Okres, w którym leży `dzien` (domyślnie dzisiejszy)."""
    od = _poczatek(rodzaj, dzien or dzis)
    do = _poczatek(
        rodzaj, od + timedelta(days={"dzien": 1, "tydzien": 7, "miesiac": 32, "kwartal": 93, "rok": 366}[rodzaj])
    )
    poprz = _poczatek(rodzaj, od - timedelta(days=1))
    minelo = (dzis - od).days + 1
    poprz_do = min(poprz + timedelta(days=minelo), od) if od <= dzis < do else od
    return Okres(rodzaj, od, do, poprz, poprz_do, dzis)


# --- zapytanie z okresem i filtrem ------------------------------------------------------------------------------------


def _wzor(nazwy: tuple[str, ...], typ: str) -> re.Pattern:
    tekst = r"'(?:\\.|[^'\\]|'')*'" if typ == "mysql" else r"'(?:[^']|'')*'"
    pomijane = rf"""{tekst}|"(?:[^"]|"")*"|`[^`]*`|--[^\n]*|/\*.*?\*/"""
    return re.compile(rf"{pomijane}|(?<![:\w]):(?P<nazwa>{'|'.join(map(re.escape, nazwy))})\b", re.S)


_OBCE = re.compile(
    r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|--[^\n]*|/\*.*?\*/|(?<![:\w]):(?P<obce>[^\W\d]\w*)""", re.S
)


def uzywane(sql: str, nazwy: tuple[str, ...], typ: str = "sqlite") -> set[str]:
    return {m["nazwa"] for m in _wzor(nazwy, typ).finditer(sql) if m["nazwa"]} if nazwy else set()


def _literal(v: object, typ: str) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, int | float):
        return repr(v)
    t = str(v).replace("\0", "").replace("'", "''")
    return "'" + (t.replace("\\", "\\\\") if typ == "mysql" else t) + "'"


def _slowa(sql: str, typ: str, nazwy: tuple[str, ...] = ()) -> list[Tok]:
    """Słowa i znaki zapytania; `:od` liczy się tu tak, jak wartość, która stanie na jego miejscu."""
    wynik: list[Tok] = []
    for t in skanuj(sql, typ)[1]:
        dwukropek = bool(wynik) and wynik[-1] == Tok("p", ":") and wynik[-2:] != [Tok("p", ":")] * 2
        if t.rodzaj == "w" and t.tekst in nazwy and dwukropek:
            wynik[-1] = Tok("s", "")
        elif (t.rodzaj == "w" and t.tekst == "null") or t.rodzaj == "n":
            wynik.append(Tok("s", ""))
        else:
            wynik.append(t)
    return [t for t in wynik if t != Tok("p", "-")]  # minus przed liczbą z filtra


def wstaw(sql: str, wartosci: Mapping[str, object], typ: str = "sqlite") -> str:
    """Zapytanie gotowe do policzenia. `wartosci`: nazwa po dwukropku → wartość (None: bez wyboru, czyli NULL)."""
    nazwy = tuple(wartosci)
    if typ == "sqlite" and (obce := sorted({m["obce"] for m in _OBCE.finditer(sql) if m["obce"]} - set(nazwy))):
        raise BladPamieci(f"zapytanie: nie znam :{obce[0]}. Można użyć: {', '.join(':' + n for n in nazwy)}")
    if not uzywane(sql, nazwy, typ):
        return sql
    gotowe = _wzor(nazwy, typ).sub(lambda m: _literal(wartosci[m["nazwa"]], typ) if m["nazwa"] else m[0], sql)
    if _slowa(gotowe, typ) != _slowa(sql, typ, nazwy):
        raise BladPamieci(
            "zapytanie: :od, :do i filtry stoją poza cudzysłowem i komentarzem, zawsze jako osobne wartości"
        )
    return gotowe


def daty(o: Okres) -> dict[str, object]:
    return {n: getattr(o, n).isoformat() for n in CZASOWE}


# --- wynik zapytania --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Surowe:
    """Wynik zapytania, z listy albo z bazy."""

    kolumny: list[str]
    wiersze: list[tuple]
    wiecej: bool = False
    typy: Mapping[str, Kolumna] | None = None


def _liczba(v: object) -> int | float | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, str):
        if not _LICZBA.fullmatch(v.strip()):
            raise ValueError
        v = Decimal(v.strip())
    if isinstance(v, int):
        return v
    try:
        x = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError, InvalidOperation):
        raise ValueError from None
    if not math.isfinite(x):
        raise ValueError
    x = round(x, 6)
    return int(x) if x == int(x) and abs(x) < 1e15 else x


def _pole(v: object) -> Any:
    if v is None or isinstance(v, bool):
        return v if v is None else ("tak" if v else "nie")
    if isinstance(v, int | float | Decimal):
        try:
            return _liczba(v)
        except ValueError:
            return None
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d") if (v.hour, v.minute, v.second) == (0, 0, 0) else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict | list):
        v = json.dumps(v, ensure_ascii=False, default=str)
    elif isinstance(v, bytes | bytearray | memoryview):
        v = ""
    t = " ".join(str(v).split())
    return t if len(t) <= MAX_TEKST else t[: MAX_TEKST - 1] + "…"


def _liczby(w: Surowe, j: int, co: str) -> list[int | float | None]:
    try:
        return [_liczba(x[j]) for x in w.wiersze]
    except ValueError:
        zle = next(x[j] for x in w.wiersze if not _da_sie(x[j]))
        raise BladPamieci(f"{co}: w kolumnie „{w.kolumny[j]}” ma być liczba, a jest „{str(zle)[:60]}”") from None


def _da_sie(v: object) -> bool:
    try:
        _liczba(v)
    except ValueError:
        return False
    return True


def _typ(w: Surowe, j: int, pola: list[Any]) -> str:
    znany = (w.typy or {}).get(w.kolumny[j])
    pieniadze = _PIENIADZE.search(w.kolumny[j])
    if znany is not None and znany.typ not in ("wybor", "liczba"):
        return znany.typ
    sa = [v for v in pola if v is not None]
    if pieniadze and (not sa or any(isinstance(v, int | float) for v in sa)):
        return "kwota"  # także obok słów, np. „brak”, i gdy żadna nie jest znana
    if sa and all(isinstance(v, int | float) for v in sa):
        return "liczba"
    return "data" if sa and all(isinstance(v, str) and _DATA.fullmatch(v) for v in sa) else "tekst"


def _jeden(w: Surowe, rodzaj: str) -> list[int | float | None]:
    if len(w.wiersze) > 1 or w.wiecej:
        raise BladPamieci(
            f"{rodzaj}: zapytanie daje jeden wiersz, a tu jest ich więcej. Policz całość: sum(…) albo count(*)"
        )
    if len(w.kolumny) > 2:
        raise BladPamieci(f"{rodzaj}: najwyżej dwie kolumny, liczba i to, z czym ją porównać")
    return [_liczby(w, j, rodzaj)[0] for j in range(len(w.kolumny))] if w.wiersze else [None]


def _tabela(k: Mapping[str, Any], w: Surowe) -> dict[str, Any]:
    wiersze = [[_pole(v) for v in x] for x in w.wiersze]
    for j, nazwa in enumerate(w.kolumny):
        if nazwa not in (w.typy or {}) and _PIENIADZE.search(nazwa):
            for x in wiersze:
                if isinstance(x[j], str) and _GROSZE.fullmatch(x[j]):
                    x[j] = _liczba(x[j])
    kolumny = [{"nazwa": n, "typ": _typ(w, j, [x[j] for x in wiersze])} for j, n in enumerate(w.kolumny)]
    dane: dict[str, Any] = {"kolumny": kolumny, "wiersze": wiersze[:MAX_W_TABELI], "razem": len(wiersze)}
    if w.wiecej:
        dane["wiecej"] = True
    suma = {}
    for nazwa in k.get("suma") or []:
        if nazwa not in w.kolumny:
            raise BladPamieci(f"suma: w wyniku nie ma kolumny „{nazwa}”; są: {', '.join(w.kolumny)}")
        j = w.kolumny.index(nazwa)
        if not w.wiecej:  # suma z części wierszy byłaby fałszywa
            liczby = _liczby(w, j, "suma")
            suma[nazwa] = _liczba(sum(Decimal(str(v)) for v in liczby if v is not None))
            if None in liczby:
                dane["bez_kwoty"] = True
        if k.get("jednostka") in WALUTY:
            kolumny[j]["typ"] = "kwota"
    return dane | ({"suma": suma} if suma else {})


def dane(k: Mapping[str, Any], w: Surowe) -> dict[str, Any]:
    """Wynik zapytania w kształcie, który rysuje ekran i raport."""
    rodzaj = k["rodzaj"]
    if not w.kolumny:
        raise BladPamieci("zapytanie nic nie oddaje: ma zaczynać się od SELECT albo WITH")
    if rodzaj in LICZBOWE:
        liczby = _jeden(w, rodzaj)
        druga = "cel" if rodzaj == "postep" else "porownanie"
        wynik: dict[str, Any] = {"wartosc": liczby[0]}
        if len(liczby) > 1:
            wynik[druga] = liczby[1]
        elif rodzaj == "postep":
            wynik["cel"] = k.get("cel")
        return wynik
    if rodzaj == "wykres":
        if not 2 <= len(w.kolumny) <= MAX_SERII + 1:
            raise BladPamieci(f"wykres: pierwsza kolumna to podpisy, dalej od 1 do {MAX_SERII} kolumn z liczbami")
        if w.wiecej or len(w.wiersze) > MAX_PUNKTOW:
            raise BladPamieci(f"wykres: najwyżej {MAX_PUNKTOW} punktów. Zbierz dane w dni, tygodnie albo grupy")
        serie = [{"nazwa": w.kolumny[j], "y": _liczby(w, j, "wykres")} for j in range(1, len(w.kolumny))]
        return {"x": ["" if x[0] is None else str(_pole(x[0])) for x in w.wiersze], "serie": serie}
    if rodzaj == "widok":
        if w.wiecej or len(w.wiersze) > MAX_W_WIDOKU:
            raise BladPamieci(f"widok: najwyżej {MAX_W_WIDOKU} wierszy. Policz zestawienie w zapytaniu")
        return {"kolumny": w.kolumny, "wiersze": [[_pole(v) for v in x] for x in w.wiersze]}
    return _tabela(k, w)


def kwotowa(k: Kolumna) -> bool:
    return k.typ == "kwota" or (k.typ == "liczba" and bool(_PIENIADZE.search(k.nazwa)))


def sumuje(zapytanie: str) -> bool:
    return bool(_SUMUJE.search(zapytanie))


def bez_kwoty(w: Surowe, z_jedynka: Surowe) -> bool:
    """Czy na wynik czekają kwoty, których nikt nie podał: to samo zapytanie daje co innego, gdy zamiast pustych
    stoi 1. Suma i średnia w SQL-u pomijają puste po cichu, a wiersz spoza zapytania niczego tu nie zmienia."""
    return len(w.wiersze) == len(z_jedynka.wiersze) and any(
        a is not None and a != b
        for x, y in zip(w.wiersze, z_jedynka.wiersze, strict=True)
        for a, b in zip(x, y, strict=True)
    )


def sprawdz_zapis_liczb(zapytanie: str) -> None:
    if _FORMATUJE.search(zapytanie):
        raise BladPamieci(
            "zapytanie: oddaj samą liczbę, bez printf i format. Panel sam zapisze ją w języku osoby (1 240,00), a "
            "nieznaną kwotę pokaże jako „brak danych”; printf zrobiłby z niej 0.00"
        )


def opcje(w: Surowe) -> list[Any]:
    """Wartości do wyboru w filtrze: pierwsza kolumna, bez pustych i powtórek."""
    return list(dict.fromkeys(v for x in w.wiersze if (v := _pole(x[0])) not in (None, "")))[:MAX_OPCJI]


# --- układ ------------------------------------------------------------------------------------------------------------


def _maly(k: Mapping[str, Any], d: Any) -> bool:
    if k["rodzaj"] == "wykres":
        return k.get("wykres") == "paski" and len((d or {}).get("x", ())) <= 8
    if k["rodzaj"] == "tabela":
        return len((d or {}).get("kolumny", ())) <= 2 and len((d or {}).get("wiersze", ())) <= 8
    return k["rodzaj"] != "widok"


def uklad(kafelki: list[tuple[Mapping[str, Any], Any]]) -> list[list[tuple[int, list[int]]]]:
    """Rzędy panelu: kolumny (szerokość w trzecich częściach, numery kafelków). Kolejność zostaje, a mały kafelek
    (liczba, kilka pasków) staje obok dużego (wykres w czasie, tabela). Tak samo na ekranie i w raporcie; na telefonie
    wszystko jest pod sobą."""
    male = [_maly(k, d) for k, d in kafelki]
    rzedy: list[list[tuple[int, list[int]]]] = []
    i, n = 0, len(kafelki)
    while i < n:
        j = i
        while j < n and male[j]:
            j += 1
        if i < j < n and j - i <= 2:  # jeden albo dwa małe, a za nimi duży
            rzedy.append([(1, list(range(i, j))), (2, [j])])
            i = j + 1
        elif i < j:
            ile = 2 if j - i == 4 and j == n else min(3, j - i)
            rzedy.append([(3 if ile == 1 else 1, [x]) for x in range(i, i + ile)])
            i += ile
        else:
            po = i + 1
            while po < n and po <= i + 2 and male[po]:
                po += 1
            # Małe, za którymi stoi następny duży, idą z tamtym, chyba że i tak starczy ich dla obu.
            if po > i + 1 and (po == n or male[po] or po - i > 2):
                po = po if po == n or male[po] else po - 1
                rzedy.append([(2, [i]), (1, list(range(i + 1, po)))])
                i = po
            else:
                rzedy.append([(3, [i])])
                i += 1
    return rzedy
