"""Wzory w kolumnach arkusza: „Do wypłaty” liczy się z godzin i stawki, a nie stoi wpisane na stałe.

Kto dostaje arkusz, poprawia w nim jedną liczbę i czeka, że reszta się przeliczy. Model woli wpisać gotowe kwoty.
`rozpoznaj` sprawdza na samych liczbach, czy kolumna w każdym wierszu wynika z kolumn po lewej (iloczyn, suma, różnica,
procent, stały mnożnik, udział, stan narastająco), i podaje wzór, który daje dokładnie te same liczby. Nazw kolumn nie
czyta. `prawie` znajduje kolumnę, w której wzór nie zgadza się tylko w pojedynczych wierszach: to zwykle pomyłka."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation
from functools import cache
from itertools import combinations, islice
from pathlib import Path
from typing import Any

from openkamil.pamiec import BladPamieci

MAX_KOLUMN = 14  # po lewej, z liczbami; szersze zestawienie to dane, nie wyliczenie
MAX_WIERSZY = 5_000
MAX_PLIK = 2 * 1024 * 1024
PROBKA = 12
MIN_ILOCZYN, MIN_WIERSZY = 2, 3
PRAWIE_WIERSZY, PRAWIE_ZLYCH = 5, 3
STO = Decimal(100)
ZERO = Decimal(0)

Liczby = Sequence[Decimal | None]


@dataclass(frozen=True)
class Wzor:
    """`tresc`: wzór z miejscami {2} (kolumna nr 2 w tym wierszu), {^2} (wiersz wyżej) i {|2} (cała kolumna danych)."""

    kolumna: int
    tresc: str
    zrodla: tuple[int, ...]
    miejsca: int | None = None  # zaokrąglenie wyniku
    od: int = 0  # pierwszy wiersz danych, w którym stoi wzór
    pierwszy: str | None = None  # wzór w pierwszym wierszu, gdy inny niż dalej

    def formula(self, i: int, pierwszy: int, ostatni: int, kolumny: Sequence[int] | None = None) -> str:
        """Formuła dla wiersza danych `i` (od 0); `pierwszy` i `ostatni` to numery wierszy arkusza z danymi."""

        def adres(m: re.Match[str]) -> str:
            k = int(m[2])
            lit = _litery((kolumny[k] if kolumny else k) + 1)
            w = pierwszy + i
            if m[1] == "|":
                return f"{lit}${pierwszy}:{lit}${ostatni}"
            return f"{lit}{w - 1 if m[1] == '^' else w}"

        t = re.sub(r"\{([\^|]?)(\d+)\}", adres, self.pierwszy if self.pierwszy and i == self.od else self.tresc)
        return f"=ROUND({t},{self.miejsca})" if self.miejsca is not None else f"={t}"

    def opis(self, nazwy: Sequence[str]) -> str:
        t = re.sub(r"\{\^(\d+)\}", "poprzedni wiersz", self.tresc)
        t = re.sub(r"\{\|(\d+)\}", "cała kolumna", t).replace("SUM(cała kolumna)", "suma całej kolumny")
        t = re.sub(r"([*/+])", r" \1 ", t).replace("-{", " - {").replace("*", "×")
        t = re.sub(r"\{(\d+)\}", lambda m: f"„{nazwy[int(m[1])]}”", t)
        return re.sub(r"(?<=\d)\.(?=\d)", ",", re.sub(" +", " ", t))


def _litery(k: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(k)


def liczba(v: Any) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, Decimal | int):
        return Decimal(v)
    return Decimal(repr(round(v, 10))) if isinstance(v, float) and abs(v) < 1e15 else None


def _zaokr(x: Decimal, miejsca: int) -> Decimal:
    return x.quantize(Decimal(1).scaleb(-miejsca), rounding=ROUND_HALF_UP)


# --- kandydaci --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Kandydat:
    tresc: str
    zrodla: tuple[int, ...]
    licz: Callable[[int], Decimal]
    mowi: Callable[[int], bool]  # wiersz coś mówi o wzorze (mnożenie przez 1 albo dodanie zera nie mówi nic)
    minimum: int = MIN_WIERSZY
    od: int = 0
    pierwszy: str | None = None
    prawie: bool = True  # wolno zgłosić wiersze, które się nie zgadzają


def _kandydaci(k: dict[int, Liczby], t: Liczby, n: int) -> Iterator[_Kandydat]:
    def w(j: int, i: int) -> Decimal:
        return k[j][i] or ZERO

    def rusza(*j: int) -> Callable[[int], bool]:
        return lambda i: all(w(x, i) not in (0, 1) for x in j)

    kol = sorted(k)
    for a, b in combinations(kol, 2):
        yield _Kandydat(f"{{{a}}}*{{{b}}}", (a, b), lambda i, a=a, b=b: w(a, i) * w(b, i), rusza(a, b), MIN_ILOCZYN)
        yield _Kandydat(
            f"{{{a}}}*{{{b}}}/100", (a, b), lambda i, a=a, b=b: w(a, i) * w(b, i) / STO, rusza(a, b), MIN_ILOCZYN
        )
    for a, b, c in combinations(kol, 3):
        yield _Kandydat(
            f"{{{a}}}*{{{b}}}*{{{c}}}",
            (a, b, c),
            lambda i, a=a, b=b, c=c: w(a, i) * w(b, i) * w(c, i),
            rusza(a, b, c),
            MIN_ILOCZYN,
        )
    for do in range(len(kol), 2, -1):  # miesiące i ich suma: ciąg sąsiednich kolumn, najdłuższy pierwszy
        for od in range(do - 2):
            z = tuple(kol[od:do])
            if z[-1] - z[0] != len(z) - 1:
                continue
            tresc = f"SUM({{{z[0]}}}:{{{z[-1]}}})"
            yield _Kandydat(tresc, z, lambda i, z=z: sum((w(x, i) for x in z), ZERO), rusza(z[0], z[-1]))
    for a, b in combinations(kol, 2):
        yield _Kandydat(f"{{{a}}}+{{{b}}}", (a, b), lambda i, a=a, b=b: w(a, i) + w(b, i), rusza(a, b))
        for x, y in ((a, b), (b, a)):
            yield _Kandydat(f"{{{x}}}-{{{y}}}", (x, y), lambda i, x=x, y=y: w(x, i) - w(y, i), rusza(x, y))
            yield _Kandydat(f"{{{x}}}/{{{y}}}", (x, y), lambda i, x=x, y=y: w(x, i) / w(y, i), rusza(x, y))
            for znak in "+-":
                for dziel in (1, 100):
                    r = Decimal(1 if znak == "+" else -1) / dziel
                    yield _Kandydat(
                        f"{{{x}}}*(1{znak}{{{y}}}{'/100' if dziel > 1 else ''})",
                        (x, y),
                        lambda i, x=x, y=y, r=r: w(x, i) * (1 + r * w(y, i)),
                        rusza(x, y),
                    )
    for a in reversed(kol):
        yield from _stale(a, k[a], t, n)
        razem = sum((v for v in k[a] if v is not None), ZERO)
        if razem:
            for m, dop in ((1, ""), (100, "*100")):
                yield _Kandydat(
                    f"{{{a}}}/SUM({{|{a}}}){dop}",
                    (a,),
                    lambda i, a=a, m=m, razem=razem: w(a, i) / razem * m,
                    lambda i, a=a: w(a, i) != 0,
                )
    yield from _narastajaco(kol, w, t)


def _stale(a: int, kol: Liczby, t: Liczby, n: int) -> Iterator[_Kandydat]:
    """Stały mnożnik albo dzielnik (VAT 23%, brutto z netto). Liczba porządkowa niczego nie wylicza."""
    pary = [(kol[i], t[i]) for i in range(n) if kol[i] and t[i]]
    rozne = {x for x, _ in pary}
    if len(rozne) < MIN_WIERSZY or _porzadkowa([x for x, _ in pary]):  # type: ignore[misc]
        return
    x, y = max(pary, key=lambda p: abs(p[0]))  # type: ignore[arg-type]
    for tresc, r in (("*", y / x), ("/", x / y)):  # type: ignore[operator]
        for m in range(4):
            s = _zaokr(r, m)
            if s in (0, 1, -1) or abs(s - r) > abs(r) * Decimal("0.001"):
                continue
            s_ = f"{s.normalize():f}"
            yield _Kandydat(
                f"{{{a}}}{tresc}{s_}",
                (a,),
                (lambda i, s=s: (kol[i] or ZERO) * s) if tresc == "*" else (lambda i, s=s: (kol[i] or ZERO) / s),
                lambda i: bool(kol[i]),
                prawie=False,
            )


def _porzadkowa(v: list[Decimal]) -> bool:
    return len({b - a for a, b in zip(v, v[1:], strict=False)}) == 1


def _narastajaco(kol: list[int], w: Callable[[int, int], Decimal], t: Liczby) -> Iterator[_Kandydat]:
    """Saldo: stan z wiersza wyżej i ruch z tego wiersza. Pierwszy stan zostaje liczbą, gdy nie wynika z ruchu."""
    ruchy = [((a,), f"{{{a}}}", lambda i, a=a: w(a, i)) for a in kol]
    for a, b in combinations(kol, 2):
        ruchy += [
            ((x, y), f"{{{x}}}-{{{y}}}", lambda i, x=x, y=y: w(x, i) - w(y, i))  # type: ignore[misc]
            for x, y in ((a, b), (b, a))
        ]
    for zrodla, tresc, ruch in ruchy:
        zgodny = t[0] is not None and ruch(0) == t[0]
        yield _Kandydat(
            f"{{^T}}+{tresc}",
            zrodla,
            lambda i, ruch=ruch: (t[i - 1] or ZERO if i else ZERO) + ruch(i),
            lambda i, ruch=ruch: bool(i) and ruch(i) != 0 and bool(t[i - 1]),
            od=0 if zgodny else 1,
            pierwszy=tresc if zgodny else None,
        )


# --- porównanie z liczbami w kolumnie ---------------------------------------------------------------------------------


def _wynik(c: _Kandydat, i: int) -> Decimal | None:
    try:
        return c.licz(i)
    except (DivisionByZero, InvalidOperation, ZeroDivisionError):
        return None


def _zle(c: _Kandydat, t: Liczby, wiersze: Sequence[int], miejsca: int | None) -> list[int]:
    zle = []
    for i in wiersze:
        e = _wynik(c, i)
        if e is None or (_zaokr(e, miejsca) if miejsca is not None else _zaokr(e, 9)) != _zaokr(t[i] or ZERO, 9):
            zle.append(i)
    return zle


def _dopasuj(c: _Kandydat, t: Liczby, pelne: list[int]) -> tuple[int | None, list[int]] | None:
    """Najlepsze zaokrąglenie i wiersze, które się z nim nie zgadzają. None: to nie ten wzór."""
    probka = list(islice((i for i in pelne if i >= c.od and c.mowi(i)), PROBKA))
    # Szybkie odrzucenie: większość wzorów nie pasuje już w pierwszych wierszach.
    daleko = sum((e := _wynik(c, i)) is None or abs(e - (t[i] or ZERO)) > 1 for i in probka)
    if len(probka) < c.minimum or daleko * 3 > len(probka):
        return None
    wiersze = [i for i in pelne if i >= c.od]
    mowiace = [i for i in wiersze if c.mowi(i)]
    najm = max((-int(t[i].normalize().as_tuple().exponent) for i in wiersze if t[i]), default=0)  # type: ignore[union-attr,arg-type]
    if len({t[i] for i in mowiace}) < min(c.minimum, MIN_ILOCZYN if c.minimum < MIN_WIERSZY else 3):
        return None
    najlepszy: tuple[int | None, list[int]] | None = None
    for m in (None, *(x for x in (2, 0, 4, 1, 3) if x >= najm)):
        if len(_zle(c, t, probka, m)) * 3 > len(probka):
            continue
        zle = _zle(c, t, wiersze, m)
        if najlepszy is None or len(zle) < len(najlepszy[1]):
            najlepszy = m, zle
        if not zle:
            break
    return najlepszy


def _liczbowe(dane: Sequence[Sequence[Any]], szer: int) -> dict[int, list[Decimal | None]]:
    """Kolumny z samymi liczbami (puste pola wolno). Tekst w środku oznacza, że kolumna nie jest do liczenia."""
    wynik = {}
    for j in range(szer):
        pola = [w[j] if j < len(w) else None for w in dane]
        v = [liczba(x) for x in pola]
        if any(x is not None for x in v) and all(
            b is not None or a in (None, "") for a, b in zip(pola, v, strict=True)
        ):
            wynik[j] = v
    return wynik


def _dla_kolumny(j: int, kol: dict[int, list[Decimal | None]]) -> tuple[Wzor, list[int]] | None:
    lewe = {x: v for x, v in kol.items() if x < j}
    t = kol[j]
    pelne = [i for i, v in enumerate(t) if v is not None]
    if not lewe or len(lewe) > MAX_KOLUMN or len(pelne) < MIN_ILOCZYN or not any(t[i] for i in pelne):
        return None
    prawie: tuple[Wzor, list[int]] | None = None
    for c in _kandydaci(lewe, t, len(t)):
        if (d := _dopasuj(c, t, pelne)) is None:
            continue
        m, zle = d
        w = Wzor(j, c.tresc.replace("^T", f"^{j}"), c.zrodla, m, c.od, c.pierwszy)
        if not zle:
            return w, []
        dobre = sum(c.mowi(i) for i in pelne if i not in zle and i >= c.od)
        if (
            c.prawie
            and "^" not in c.tresc
            and "|" not in c.tresc
            and dobre >= PRAWIE_WIERSZY
            and len(zle) <= PRAWIE_ZLYCH
        ):
            if dobre >= 4 * len(zle) and (prawie is None or len(zle) < len(prawie[1])):
                prawie = w, zle
    return prawie


def rozpoznaj(dane: Sequence[Sequence[Any]], szer: int, tylko: set[int] | None = None) -> list[tuple[Wzor, list[int]]]:
    """Kolumny, które wynikają z kolumn po lewej: wzór i numery wierszy, w których liczba jest inna (zwykle żadne)."""
    if len(dane) > MAX_WIERSZY:
        return []
    kol = _liczbowe(dane, szer)
    znane = [_dla_kolumny(j, kol) for j in sorted(kol) if tylko is None or j in tylko]
    return [x for x in znane if x]


def _istota(w: Wzor) -> str:
    """Samo wyliczenie: bez zaokrąglenia, odstępów i kolejności czynników, więc ROUND([Ilość]*[Cena],2) to cena × ilość."""
    t = re.sub(r"\s|\$", "", w.tresc).upper()
    if m := re.fullmatch(r"ROUND\((.*),\d\)", t):
        t = m[1]
    for znak in "*+":
        if re.fullmatch(rf"[^()*/+-]+(\{znak}[^()*/+-]+)+", t):
            return znak.join(sorted(t.split(znak)))
    return t


def porownane(nowe: Sequence[Wzor], stojace: Sequence[Wzor] = ()) -> set[int]:
    """Kolumny z `nowe`, w których liczba jest dana, choć zgadza się ze wzorem: obok stoi druga z tym samym wyliczeniem.

    Tabela porównuje wtedy podane z policzonym (wartość ze skanu i ilość × cena). Wzór w obu kolumnach skasowałby liczbę
    z dokumentu, a różnica byłaby zawsze zerem. `stojace`: wzory, które w tabeli już są."""
    istoty = [(w.kolumna, _istota(w)) for w in (*nowe, *stojace)]
    return {k for k, t in istoty[: len(nowe)] if any(k != k2 and t == t2 for k2, t2 in istoty)}


def wiersz_sumy(dane: Sequence[Sequence[Any]], szer: int) -> list[int]:
    """Kolumny sumowane w ostatnim wierszu, gdy to ręcznie wpisany wiersz „Razem”; pusta lista: to zwykły wiersz."""
    if len(dane) < 3 or not dane[-1] or liczba(dane[-1][0]) is not None or isinstance(dane[-1][0], date):
        return []
    kol, wynik = _liczbowe(dane, szer), []
    for j, v in kol.items():
        if v[-1] is None:
            continue
        nad = [x for x in v[:-1] if x is not None]
        if len(nad) > 1 and v[-1] and abs(sum(nad, ZERO) - v[-1]) < Decimal("0.005"):
            wynik.append(j)
    return wynik


# --- wzór podany wprost -----------------------------------------------------------------------------------------------

FUNKCJE = {
    "SUM",
    "ROUND",
    "ROUNDUP",
    "ROUNDDOWN",
    "IF",
    "MIN",
    "MAX",
    "ABS",
    "AND",
    "OR",
    "NOT",
    "INT",
    "MOD",
    "AVERAGE",
}
FUNKCJE |= {"DAYS", "EDATE", "EOMONTH", "YEAR", "MONTH", "DAY", "IFERROR", "NETWORKDAYS"}
_NAZWA = re.compile(r"\[([^\[\]]+)\]")
_ELEMENT = re.compile(r'"[^"]*"|\d+(?:\.\d+)?%?|[A-Za-z][A-Za-z0-9.]*|<>|<=|>=|\{\d+\}|[-+*/^&(),<>=:%]|\s+')
JAK_WZOR = (
    "Wzór to nazwy kolumn w nawiasach kwadratowych, znaki + - * / i nawiasy, np. „ROUND([Godziny]*[Stawka],2)”; "
    "liczby z kropką, funkcje po angielsku"
)


def z_tekstu(kolumna: str, wzor: str, kolumny: Sequence[str]) -> Wzor:
    """Wzór od modelu, np. „[Godziny]*[Stawka]”. Tylko działania na kolumnach tego arkusza: nic, co łączy się z siecią."""
    if kolumna not in kolumny:
        raise BladPamieci(f"wzory: nie ma kolumny „{kolumna}”; są: {', '.join(kolumny)}")
    cel, zrodla = kolumny.index(kolumna), []

    def numer(m: re.Match[str]) -> str:
        nazwa = m[1].strip()
        pasuje = [i for i, k in enumerate(kolumny) if k.strip().casefold() == nazwa.casefold()]
        if not pasuje:
            raise BladPamieci(f"wzory: we wzorze „{wzor}” nie ma kolumny „{nazwa}”; są: {', '.join(kolumny)}")
        zrodla.append(pasuje[0])
        return f"{{{pasuje[0]}}}"

    tresc = _NAZWA.sub(numer, wzor.strip().removeprefix("=")).strip()
    if not zrodla:
        raise BladPamieci(f"wzory: we wzorze „{wzor}” nie ma żadnej kolumny. {JAK_WZOR}")
    if cel in zrodla:
        raise BladPamieci(f"wzory: „{kolumna}” nie może liczyć się sama z siebie ({wzor})")
    miejsce = poziom = 0
    while miejsce < len(tresc):
        m = _ELEMENT.match(tresc, miejsce)
        if m is None or (m[0][0].isalpha() and m[0].upper() not in FUNKCJE):
            zly = m[0] if m else tresc[miejsce]
            raise BladPamieci(f"wzory: „{zly}” we wzorze „{wzor}” jest nieznane. {JAK_WZOR}")
        poziom += (m[0] == "(") - (m[0] == ")")
        if m[0] == "," and poziom == 0:  # „*1,23”: Excel wziąłby przecinek za koniec argumentu
            raise BladPamieci(f"wzory: we wzorze „{wzor}” liczbę z ułamkiem zapisz z kropką, np. 1.23")
        miejsce = m.end()
    if tresc.count("(") != tresc.count(")"):
        raise BladPamieci(f"wzory: we wzorze „{wzor}” brakuje nawiasu")
    return Wzor(cel, tresc, tuple(zrodla))


def w_kolejnosci(wzory: list[Wzor], kolumny: Sequence[str]) -> list[Wzor]:
    """Bez pętli: dwie kolumny liczone z siebie nawzajem Excel pokazałby jako błąd."""
    wynik: list[Wzor] = []
    czekaja = {w.kolumna: w for w in wzory}
    while czekaja:
        gotowe = [w for w in czekaja.values() if not any(z in czekaja for z in w.zrodla)]
        if not gotowe:
            nazwy = ", ".join(f"„{kolumny[j]}”" for j in czekaja)
            raise BladPamieci(f"wzory: kolumny {nazwy} liczą się z siebie nawzajem; jedną z nich podaj jako liczby")
        for w in gotowe:
            wynik.append(czekaja.pop(w.kolumna))
    return wynik


def po_przeliczeniu(plik: Path, arkusze: Sequence[Any]) -> list[str]:
    """Po policzeniu wzorów podanych wprost: uzupełnia sumy i mówi, gdzie model wpisał inną liczbę niż daje wzór."""
    if not any(a.podane for a in arkusze):
        return []
    from openpyxl import load_workbook

    wb, wynik = load_workbook(plik, data_only=True), []
    for a in arkusze:
        ws = wb[a.nazwa]
        for nazwa in a.sumy:
            if (j := a.kolumny.index(nazwa)) in a.podane:
                a.sumy[nazwa] = liczba(ws.cell(a.wiersze + 2, j + 1).value) or ZERO
        for j, podane in a.podane.items():
            inne = []
            for i, v in podane.items():
                jest = liczba(ws.cell(i + 2, j + 1).value)
                if jest is not None and abs(jest - v) >= Decimal("0.01"):
                    inne.append(f"{_litery(j + 1)}{i + 2}: {_pokaz(jest)}, podane {_pokaz(v)}")
            if inne:
                wynik.append(
                    f"W arkuszu „{a.nazwa}” kolumna „{a.kolumny[j]}” ma wynik wzoru, inny niż podana liczba: "
                    f"{'; '.join(inne[:8])}{f' i {len(inne) - 8} dalszych' if len(inne) > 8 else ''}. Sprawdź, co jest "
                    "dobre, i nie podawaj człowiekowi starej liczby."
                )
    return wynik


# --- gotowy plik ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tabela:
    arkusz: str
    naglowek: int  # numer wiersza arkusza
    kolumny: list[int]  # numery kolumn arkusza, od 0
    nazwy: list[str]
    dane: list[list[Any]]
    formuly: set[int]  # kolumny, w których stoi już jakaś formuła
    suma_formula: bool


def tabele(plik: Path) -> list[Tabela]:
    """Tabela z każdego arkusza: nagłówek i dane pod nim do pierwszego pustego wiersza."""
    from openpyxl import load_workbook

    if plik.stat().st_size > MAX_PLIK:
        return []
    wb, wartosci = load_workbook(plik), load_workbook(plik, data_only=True)
    wynik = []
    for ws in wb.worksheets:
        if ws.max_row > MAX_WIERSZY or ws.max_column > 100:
            continue
        wv = wartosci[ws.title]
        wiersze = [[c.value for c in w] for w in ws.iter_rows()]
        for n, w in enumerate(wiersze):
            kol = [j for j, v in enumerate(w) if isinstance(v, str) and v.strip() and not v.startswith("=")]
            pod = wiersze[n + 1] if n + 1 < len(wiersze) else []
            if len(kol) < 2 or not any(liczba(pod[j]) is not None or str(pod[j]).startswith("=") for j in kol):
                continue
            koniec = n + 1
            while koniec < len(wiersze) and any(v not in (None, "") for v in wiersze[koniec]):
                koniec += 1
            czesc = wiersze[n + 1 : koniec]
            formuly = {i for i, j in enumerate(kol) if any(str(x[j]).startswith("=") for x in czesc[:-1] or czesc)}
            ostatni = any(str(czesc[-1][j]).startswith("=") for j in kol)
            dane = [[wv.cell(n + 2 + i, j + 1).value for j in kol] for i in range(len(czesc))]
            wynik.append(Tabela(ws.title, n + 1, kol, [str(w[j]).strip() for j in kol], dane, formuly, ostatni))
            break
    return wynik


def znane_kolumny(wejscie: list[Path]) -> set[str]:
    """Nagłówki kolumn z plików człowieka: takich kolumn nie on zlecił liczyć, tylko już je miał."""
    from openkamil import pliki as pl

    znane: set[str] = set()
    for p in wejscie[:20]:
        roz = p.suffix.lower()
        try:
            if roz in (".xlsx", ".xlsm"):
                for t in tabele(p):
                    znane |= {x.casefold() for i, x in enumerate(t.nazwy) if i not in t.formuly}
            elif roz in (".csv", ".tsv") and p.stat().st_size <= MAX_PLIK:
                linie = pl.czytaj(p).splitlines()[:40]
                znane |= {x.strip(' "').casefold() for y in linie for x in re.split(r"[;,\t|]", y.split(": ", 1)[-1])}
        except Exception:  # noqa: S112  # nieczytelny plik wejściowy nie zatrzymuje kontroli gotowego
            continue
    return znane


def uwagi(plik: Path, wejscie: list[Path]) -> list[str]:
    """Wpisane na stałe liczby, które powinny się liczyć, i pojedyncze wiersze, które nie zgadzają się z resztą."""
    if plik.suffix.lower() not in (".xlsx", ".xlsm"):
        return []
    wynik: list[str] = []
    znane = cache(lambda: znane_kolumny(wejscie))  # pliki człowieka czytamy dopiero, gdy jest o co pytać
    for t in tabele(plik):
        szer = len(t.nazwy)
        sumy = [] if t.suma_formula else wiersz_sumy(t.dane, szer)
        dane = t.dane[:-1] if sumy or t.suma_formula else t.dane
        stale = set(range(szer)) - t.formuly
        pierwszy, ostatni = t.naglowek + 1, t.naglowek + len(dane)
        ark = "'" + t.arkusz.replace("'", "''") + "'!" if re.search(r"\W", t.arkusz) else f"{t.arkusz}!"
        zmiany, opisy = [], []
        wszystkie = [w for w, _ in rozpoznaj(dane, szer)]
        podane = porownane(
            [w for w in wszystkie if w.kolumna in stale], [w for w in wszystkie if w.kolumna in t.formuly]
        )
        for w, zle in rozpoznaj(dane, szer, stale):
            if w.kolumna in podane or t.nazwy[w.kolumna].casefold() in znane():
                continue
            nazwa, lit = t.nazwy[w.kolumna], _litery(t.kolumny[w.kolumna] + 1)
            if zle:
                miejsca = "; ".join(f"{lit}{pierwszy + i}: jest {_pokaz(dane[i][w.kolumna])}" for i in zle)
                wynik.append(
                    f"{plik.name}, arkusz „{t.arkusz}”: kolumna „{nazwa}” to w każdym innym wierszu {w.opis(t.nazwy)}, a "
                    f"tu wychodzi co innego: {miejsca}. Sprawdź te wiersze i popraw pomyłkę; gdy tak ma być (np. "
                    "rabat), zostaw."
                )
                continue
            if any(dane[i][w.kolumna] is None for i in range(w.od, len(dane))):
                continue
            od = w.od
            if w.pierwszy:
                zmiany.append(
                    f'{{"komorki": "{ark}{lit}{pierwszy}", "wartosc": "{_wzor(w, 0, t, pierwszy, ostatni)}"}}'
                )
                od = 1
            zmiany.append(
                f'{{"komorki": "{ark}{lit}{pierwszy + od}:{lit}{ostatni}", '
                f'"wartosc": "{_wzor(w, od, t, pierwszy, ostatni)}"}}'
            )
            opisy.append(f"„{nazwa}” ({w.opis(t.nazwy)})")
        if sumy:
            nowe = [j for j in sumy if t.nazwy[j].casefold() not in znane()]
            for j in nowe:
                lit = _litery(t.kolumny[j] + 1)
                suma = f"=SUM({lit}{pierwszy}:{lit}{ostatni})"
                zmiany.append(f'{{"komorki": "{ark}{lit}{ostatni + 1}", "wartosc": "{suma}"}}')
            if nowe:
                opisy.append(f"suma w ostatnim wierszu ({', '.join(t.nazwy[j] for j in nowe)})")
        if opisy:
            wynik.append(
                f"{plik.name}, arkusz „{t.arkusz}”: wpisane na stałe są {', '.join(opisy)}. Gdy człowiek zmieni jedną "
                f"liczbę w Excelu, te się nie przeliczą. Wstaw wzory przez plik_zmien, liczby zostaną takie same: "
                f"[{', '.join(zmiany)}]. Zostaw liczby tylko wtedy, gdy człowiek chciał same wartości."
            )
    return wynik


def _wzor(w: Wzor, i: int, t: Tabela, pierwszy: int, ostatni: int) -> str:
    return w.formula(i, pierwszy, ostatni, t.kolumny)


def _pokaz(v: Any) -> str:
    x = liczba(v)
    return f"{x.normalize():f}".replace(".", ",") if x is not None else str(v)
