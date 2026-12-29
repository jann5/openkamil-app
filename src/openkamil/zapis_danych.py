"""Zapis danych w tabeli (CSV i Excel): daty, liczby, puste pola, znak rozdzielający i kodowanie.

Człowiek daje „2026-11-02” i „1 200,50”, a programy lubią oddać „02.11.2026” i „1200.5”. Treść ta sama, ale program,
który ten plik wczyta, może się pomylić. Tu porównujemy plik człowieka z gotowym: ta sama wartość ma być zapisana tak
samo, a nowa tak jak reszta jej kolumny. Nie ma tu żadnych nazw kolumn ani listy dozwolonych zapisów: wzorem jest plik."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from openkamil import rodzaje_plikow
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

CSV = {".csv", ".tsv"}
EXCEL = {".xlsx", ".xlsm"}
MAX_CSV, MAX_EXCEL = 5 * 1024 * 1024, 2 * 1024 * 1024
MAX_KOMOREK = 300_000
MAX_NAGLOWEK = 30  # nad tabelą bywa tytuł, dane konta i okres
TA_SAMA = 0.6  # tyle wspólnej treści ma poprawiony plik
PEWNE = 0.9
MAX_KOLUMN, MAX_WZOROW = 6, 6

_SPACJE = " \u00a0\u202f\u2009"
_PUSTE_PROGRAMU = {"nan", "NaN", "None", "NaT", "<NA>", "NULL", "null"}


# --- jedna wartość ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Zalozenie:
    """Czego nie widać w jednej komórce: czy 03/04 to 3 kwietnia i czy w „1.234” kropka oddziela grosze."""

    dzien_pierwszy: bool = True
    ulamek: str = ","


@dataclass(frozen=True)
class Wartosc:
    klucz: tuple  # co to jest: ("d", data, godzina, strefa), ("t", godzina), ("n", liczba, "%"), ("s",), ("",)
    wzor: tuple = ()  # jak zapisane
    szerokosci: tuple = ()  # (co, ile cyfr), tylko gdy widać, czy jest zero z przodu


_NAZWY = (
    "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia",
    "styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień",
    "sty lut mar kwi maj cze lip sie wrz paź lis gru",
    "january february march april may june july august september october november december",
    "jan feb mar apr may jun jul aug sep oct nov dec",
)
MIESIACE = [n.split() for n in _NAZWY]

_CZAS = (
    r"(?P<h>\d{1,2}):(?P<mi>\d\d)(?::(?P<sek>\d\d)(?:\.(?P<ul>\d{1,6}))?)?(?: ?(?P<ap>[AaPp]\.?[Mm]\.?))?"
    r"(?P<st>Z|[+-]\d\d:?\d\d)?"
)
_PO_DACIE = rf"(?: ?r\.)?(?:(?:[T ]|, ?){_CZAS})?"
_DATY = [
    re.compile(x + _PO_DACIE)
    for x in (
        r"(?P<r>\d{4})(?P<z>[-./])(?P<m>\d{1,2})(?P=z)(?P<d>\d{1,2})",
        r"(?P<a>\d{1,2})(?P<z>[-./])(?P<b>\d{1,2})(?P=z)(?P<r>\d{4}|\d\d)",
        r"(?P<d>\d{1,2})[ -](?P<M>[^\W\d_]{3,12})\.?,?[ -](?P<r>\d{4}|\d\d)",
        r"(?P<M>[^\W\d_]{3,12})\.? (?P<d>\d{1,2}),? (?P<r>\d{4})",
    )
]
_GODZINA = re.compile(_CZAS)
_WALUTA = r"[$€£]|zł|(?:PLN|EUR|USD|GBP|CHF|CZK)\b"
_LICZBA = re.compile(
    rf"(?P<m1>[-\u2212(]?)(?P<przed>(?:(?:{_WALUTA})[{_SPACJE}]?)?)(?P<m2>[-\u2212]?)"
    rf"(?P<c>\d(?:[\d.,'{_SPACJE}]*\d)?)"
    rf"(?P<po>(?:[{_SPACJE}]?(?:%|{_WALUTA})|[{_SPACJE}][^\W\d_]{{1,5}}\.?)?)(?P<m3>[-)]?)"
)
_NAUKOWA = re.compile(r"-?\d(?:\.\d+)?[eE][+-]?\d+")
_NUMER = re.compile(r"\+?[\d /()-]{6,}")  # telefon, NIP, konto: liczą się same cyfry


def _czas(m: re.Match[str]) -> time | None:
    if m["h"] is None:
        return time()
    h = int(m["h"])
    if m["ap"]:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if m["ap"][0] in "pP" else 0)
    try:
        return time(h, int(m["mi"]), int(m["sek"] or 0), int((m["ul"] or "0").ljust(6, "0")))
    except ValueError:
        return None


def _wzor(m: re.Match[str], znaczenie: dict[str, str]) -> tuple[tuple, tuple]:
    """Zapis bez wartości: kolejne części i to, co stoi między nimi."""
    wzor, szer, tu = [], [], 0
    czesci = sorted((m.span(g), g) for g, v in m.groupdict().items() if v is not None and g not in ("z", "st"))
    for (od, do), g in czesci:
        if od > tu:
            wzor.append(m.string[tu:od])
        co, t = znaczenie.get(g, g), m.string[od:do]
        if co in ("d", "m", "h"):
            if len(t) == 1 or t[0] == "0":
                szer.append((co, len(t)))
            wzor.append((co,))
        elif co == "M":
            wzor.append((co, _miesiac(t)[1], "g" if t.isupper() else "d" if t.islower() else "t"))
        elif co == "ap":
            wzor.append((co, re.sub("[AP]", "A", re.sub("[ap]", "a", t))))
        else:
            wzor.append((co, len(t)))
        tu = do
    if tu < len(m.string):
        wzor.append(m.string[tu:])
    if m["ap"]:
        wzor = [("h12",) if x == ("h",) else x for x in wzor]
    return tuple(wzor), tuple(szer)


def _miesiac(t: str) -> tuple[int, int]:
    t = t.casefold()
    return next(((n.index(t) + 1, i) for i, n in enumerate(MIESIACE) if t in n), (0, 0))


def _data(t: str, z: Zalozenie) -> Wartosc | None:
    for w in _DATY:
        if (m := w.fullmatch(t)) is None:
            continue
        g = m.groupdict()
        znaczenie: dict[str, str] = {}
        if "a" in g:
            znaczenie = {"a": "d", "b": "m"} if z.dzien_pierwszy else {"a": "m", "b": "d"}
            d, mi = (g["a"], g["b"]) if z.dzien_pierwszy else (g["b"], g["a"])
        else:
            d, mi = g["d"], g["m"] if "m" in g else _miesiac(g["M"])[0]
        rok = int(g["r"]) + (0 if len(g["r"]) == 4 else 2000 if int(g["r"]) < 70 else 1900)
        try:
            dzien = date(rok, int(mi), int(d))
        except ValueError:
            return None
        if not 1800 <= rok <= 2200 or (czas := _czas(m)) is None:
            return None
        return Wartosc(("d", dzien, czas, m["st"] or ""), *_wzor(m, znaczenie))
    return None


def _liczba(t: str, z: Zalozenie) -> Wartosc | None:
    if _NAUKOWA.fullmatch(t):
        return Wartosc(("n", Decimal(t).normalize(), ""), ("e",))
    m = _LICZBA.fullmatch(t)
    if (
        m is None
        or (m["m1"] == "(") != (m["m3"] == ")")
        or sum(bool(m[x]) for x in ("m1", "m2", "m3")) > 1 + (m["m1"] == "(")
    ):
        return None
    tysiace = f"[.'{_SPACJE}]" if z.ulamek == "," else f"[,'{_SPACJE}]"
    c = re.fullmatch(rf"(\d{{1,3}}(?:({tysiace})\d{{3}}(?:\2\d{{3}})*)?|\d+)(?:{re.escape(z.ulamek)}(\d+))?", m["c"])
    if c is None:
        return None
    calosc = re.sub(r"\D", "", c[1])
    minus = "(" if m["m1"] == "(" else m["m3"] or m["m1"] or m["m2"]
    x = Decimal(f"{calosc}.{c[3] or 0}").normalize()
    wzor = (m["przed"], m["po"], minus, c[2] or ("" if len(calosc) > 3 else None), z.ulamek if c[3] else "", c[3] or "")
    zera = (("n", len(calosc)),) if len(calosc) > 1 and calosc[0] == "0" else ()
    return Wartosc(("n", -x if minus and x else x, "%" if "%" in m["po"] else ""), (*wzor[:5], len(wzor[5])), zera)


@lru_cache(maxsize=200_000)
def odczytaj(t: str, z: Zalozenie) -> Wartosc:
    t = t.strip()
    if not t:
        return Wartosc(("",))
    if len(t) > 40 or not any(x.isdigit() for x in t):
        return Wartosc(("s",))
    if (w := _data(t, z)) is not None:
        return w
    if (m := _GODZINA.fullmatch(t)) is not None and (czas := _czas(m)) is not None:
        return Wartosc(("t", czas, m["st"] or ""), *_wzor(m, {}))
    return _liczba(t, z) or Wartosc(("s",))


def _numer(t: str) -> str:
    """Same cyfry długiego numeru; pusty, gdy to nie numer. Kropka i przecinek mogą zmieniać wartość, więc nie tu."""
    t = t.strip()
    cyfry = re.sub(r"\D", "", t)
    return cyfry.lstrip("0") if len(cyfry) >= 6 and _NUMER.fullmatch(t) else ""


# --- jedna kolumna ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Pole:
    """Komórka Excela, która nie jest tekstem: liczba albo data i jej format."""

    wartosc: Any
    format: str

    @property
    def klucz(self) -> tuple:
        """To samo co w odczytanym tekście: rodzaj i wartość."""
        v = self.wartosc
        if isinstance(v, datetime):
            return ("d", v.date(), v.time(), "")
        if isinstance(v, date):
            return ("d", v, time(), "")
        if isinstance(v, time):
            return ("t", v, "")
        return ("n", Decimal(str(v)).normalize(), "")


Komorka = str | Pole


def _klucz(k: Komorka, z: Zalozenie) -> tuple:
    return k.klucz if isinstance(k, Pole) else odczytaj(k, z).klucz


def _czysty(f: str) -> str:
    return re.sub(r"\[\$-[^\]]*\]|;@$|\\|\"", "", f or "General").strip().lower()


def _ten_sam_format(a: str, b: str) -> bool:
    a, b = _czysty(a), _czysty(b)
    # „mm-dd-yy” to w Excelu data według ustawień komputera, więc nie wiadomo, jak człowiek ją widzi.
    return a == b or {a, b} == {"general", "0"} or ("mm-dd-yy" in (a, b) and "h" not in a + b and "d" in a and "d" in b)


def _taki_sam(a: Komorka, b: Komorka) -> bool:
    if isinstance(a, Pole) and isinstance(b, Pole):
        return _ten_sam_format(a.format, b.format)
    return type(a) is type(b) and (not isinstance(a, str) or a.strip() == b.strip())  # type: ignore[union-attr]


class Kolumna:
    """Jak człowiek zapisuje wartości w tej kolumnie."""

    def __init__(self, dane: list[Komorka], z: Zalozenie, ulamek: str = ","):
        self.z, self.ulamek = z, ulamek
        self.zapisy: dict[tuple, Counter[Komorka]] = {}
        self.numery: dict[str, str] = {}
        self.widziane = set(dane)
        razem: Counter[str] = Counter()
        self._wzory: dict[str, Counter[tuple]] = {}
        self._szer: dict[str, Counter[int]] = {}
        self._pola: Counter[tuple[str, str]] = Counter()
        self.waluty: set[str] = set()
        for k, ile in Counter(dane).items():
            klucz = _klucz(k, z)
            razem[klucz[0]] += ile
            if klucz[0] in ("s", ""):
                if isinstance(k, str) and (n := _numer(k)):
                    self.numery.setdefault(n, k)
                continue
            self.zapisy.setdefault(klucz, Counter())[k] += ile
            if isinstance(k, Pole):
                self._pola[klucz[0], k.format] += ile
                continue
            if n := _numer(k):
                self.numery.setdefault(n, k)
            w = odczytaj(k, z)
            self._wzory.setdefault(klucz[0], Counter())[w.wzor] += ile
            for co, s in w.szerokosci:
                self._szer.setdefault(co, Counter())[s] += ile
        self.ile = sum(razem.values()) - razem[""]
        self.puste = razem[""]
        self.rodzaj = next((r for r in "dtn" if self.ile and razem[r] >= PEWNE * self.ile), "")
        self._liczby()
        self.pewna = self._czy_pewna(razem)

    def _liczby(self) -> None:
        self.miejsca: int | None = None  # tyle cyfr po przecinku ma każda liczba
        w = self._wzory.get("n", Counter())
        zwykle = {x: ile for x, ile in w.items() if x != ("e",)}
        if not zwykle:
            self.przed = self.po = self.tysiace = ""
            self.minus = "-"
            return

        def najczesciej(i: int, pomin: tuple = ()) -> Any:
            c: Counter[Any] = Counter()
            for x, ile in zwykle.items():
                if x[i] not in pomin:
                    c[x[i]] += ile
            return c.most_common(1)[0][0] if c else None

        self.przed, self.po = najczesciej(0), najczesciej(1)
        self.waluty = {t for x in zwykle for t in (_jednostka(x),) if t}
        self.minus = najczesciej(2, ("",)) or "-"
        self.tysiace = najczesciej(3, (None,)) or ""
        self.ulamek = najczesciej(4, ("",)) or self.ulamek
        dlugosci = {x[5] for x in zwykle}
        self.miejsca = dlugosci.pop() if len(dlugosci) == 1 else None

    def _czy_pewna(self, razem: Counter[str]) -> bool:
        if not self.rodzaj:
            return False
        if ile := sum(n for (r, _), n in self._pola.items() if r == self.rodzaj):
            formaty = Counter({f: n for (r, f), n in self._pola.items() if r == self.rodzaj})
            self.format = formaty.most_common(1)[0][0]
            return ile == razem[self.rodzaj] and formaty[self.format] >= PEWNE * ile
        self.format = ""
        dobre = sum(
            n
            for klucz, c in self.zapisy.items()
            if klucz[0] == self.rodzaj
            for k, n in c.items()
            if self.zapisz(klucz) == k.strip()  # type: ignore[union-attr]
        )
        return dobre >= PEWNE * razem[self.rodzaj]

    # --- zapisanie wartości tak jak reszta kolumny

    def zapisz(self, klucz: tuple) -> str | None:
        """Tekst wartości; None, gdy w zapisie kolumny czegoś by zabrakło."""
        if klucz[0] == "n":
            return self._zapisz_liczbe(klucz[1], klucz[2])
        if klucz[0] not in ("d", "t") or klucz[0] not in self._wzory:
            return None
        dzien = klucz[1] if klucz[0] == "d" else None
        czas, strefa = klucz[-2] if dzien else klucz[1], klucz[-1]
        wzor = self._wzory[klucz[0]].most_common(1)[0][0]
        czesci = {x[0] for x in wzor if isinstance(x, tuple)}
        if (czas != time() and not czesci & {"h", "h12"}) or (czas.second and "sek" not in czesci):
            return None
        wynik = ""
        for x in wzor:
            if isinstance(x, str):
                wynik += x
                continue
            match x[0]:
                case "r":
                    wynik += str(dzien.year)[-x[1] :]
                case "d":
                    wynik += self._zera("d", dzien.day)
                case "m":
                    wynik += self._zera("m", dzien.month)
                case "M":
                    n = MIESIACE[x[1]][dzien.month - 1]
                    wynik += {"g": n.upper(), "d": n, "t": n[0].upper() + n[1:]}[x[2]]
                case "h":
                    wynik += self._zera("h", czas.hour)
                case "h12":
                    wynik += self._zera("h", czas.hour % 12 or 12, domyslnie=1)
                case "mi":
                    wynik += f"{czas.minute:02}"
                case "sek":
                    wynik += f"{czas.second:02}"
                case "ul":
                    wynik += f"{czas.microsecond:06}"[: x[1]]
                case "ap":
                    wynik += x[1] if czas.hour < 12 else x[1].replace("A", "P").replace("a", "p")
        return wynik if not strefa or wynik.endswith(strefa) else None

    def _zera(self, co: str, x: int, domyslnie: int = 2) -> str:
        c = self._szer.get(co)
        return f"{x:0{c.most_common(1)[0][0] if c else domyslnie}}"

    def _zapisz_liczbe(self, x: Decimal, procent: str) -> str | None:
        if bool(procent) != ("%" in self.po):
            return None
        calosc, _, ulamek = f"{abs(x):f}".partition(".")
        if self.miejsca is not None:
            ulamek = ulamek.ljust(self.miejsca, "0")
        if (c := self._szer.get("n")) and calosc != "0":
            calosc = calosc.zfill(c.most_common(1)[0][0])
        elif self.tysiace:
            calosc = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", lambda _: self.tysiace, calosc)
        t = calosc + (self.ulamek + ulamek if ulamek else "")
        if x >= 0:
            return self.przed + t + self.po
        if self.minus == "(":
            return f"({self.przed}{t}{self.po})"
        return f"{self.przed}{t}{self.po}-" if self.minus == "-" and self._minus_na_koncu() else self._z_minusem(t)

    def _z_minusem(self, t: str) -> str:
        return f"{self.minus}{self.przed}{t}{self.po}"

    def _minus_na_koncu(self) -> bool:
        ujemne = [k for klucz, c in self.zapisy.items() if klucz[0] == "n" and klucz[1] < 0 for k in c]
        return bool(ujemne) and all(isinstance(k, str) and k.strip().endswith("-") for k in ujemne)

    # --- czy gotowa komórka jest zapisana tak samo

    def ocena(self, k: Komorka, z: Zalozenie) -> tuple[bool, Komorka | None]:
        """(czy zapis się zgadza, jaki ma być); None: innego zapisu nie da się wpisać bez straty."""
        if k in self.widziane:
            return True, None
        if isinstance(k, str) and k.strip() in _PUSTE_PROGRAMU:
            return (False, "") if self.puste else (True, None)
        klucz = _klucz(k, z)
        if (byly := self.zapisy.get(klucz)) is not None:
            if any(_taki_sam(x, k) for x in byly) or self._inna_waluta(k, z):
                return True, None
            wzor = byly.most_common(1)[0][0]
            return False, replace(wzor, wartosc=wartosc(klucz)) if isinstance(wzor, Pole) else wzor
        numer = _numer(k) if isinstance(k, str) else str(k.wartosc) if isinstance(k.wartosc, int) else ""
        if numer and (byl := self.numery.get(numer)) is not None:
            return False, byl
        if klucz[0] in ("s", "") or klucz[0] != self.rodzaj or not self.pewna or self._inna_waluta(k, z):
            return True, None
        if self.format:
            ma_byc: Komorka | None = Pole(wartosc(klucz), self.format)
        elif klucz[0] == "n" and klucz[1] % 1 and self.miejsca == 0:
            return True, None  # pierwsza liczba z groszami: kolumna nie mówi, jak ją zapisać
        else:
            ma_byc = self.zapisz(klucz)
            if ma_byc is None:
                bez_godziny = klucz[0] == "d" and klucz[2] != time()
                return bez_godziny, None  # nowa data ma więcej niż kolumna: to treść, nie zapis
            if klucz[0] == "d" and klucz[2] == time() and ":" in ma_byc and ":" not in str(k):
                return False, None  # w kolumnie są godziny, a tej nikt nie podał
        return (True, None) if _taki_sam(ma_byc, k) else (False, ma_byc)

    def _inna_waluta(self, k: Komorka, z: Zalozenie) -> bool:
        if isinstance(k, Pole) or not self.waluty or len(w := odczytaj(k, z).wzor) != 6:
            return False
        return bool(j := _jednostka(w)) and j not in self.waluty


def _jednostka(wzor: tuple) -> str:
    return (wzor[0] + wzor[1]).strip(_SPACJE).casefold()


def wartosc(klucz: tuple) -> Any:
    if klucz[0] == "d":
        return datetime.combine(klucz[1], klucz[2]) if klucz[2] != time() else klucz[1]
    return klucz[1]


def _zalozenia(dane: set[Komorka]) -> list[Zalozenie]:
    """Założenia, przy których w kolumnie jest najwięcej dat i liczb. Kilka, gdy z samej kolumny nie widać."""
    teksty = [k for k in dane if isinstance(k, str)][:1000]
    if not any(x.isdigit() for t in teksty for x in t):
        return [Zalozenie()]
    oceny = {
        z: sum(odczytaj(t, z).klucz[0] in ("d", "t", "n") for t in teksty)
        for z in (Zalozenie(d, u) for d in (True, False) for u in (",", "."))
    }
    return [z for z, o in oceny.items() if o == max(oceny.values())]


def kolumna(dane: list[Komorka], ulamek: str = ",") -> Kolumna:
    return Kolumna(dane, _zalozenia(set(dane))[0], ulamek)


def tekstowa_kolumna(dane: list[Any]) -> Kolumna | None:
    """Kolumna Excela, w której liczby albo daty są tekstem w jednym zapisie; None, gdy to nie taka kolumna."""
    dane = [x for x in dane if not (isinstance(x, str) and x.startswith("="))]
    while dane and isinstance(dane[0], str) and odczytaj(dane[0], Zalozenie()).klucz[0] in ("s", ""):
        dane = dane[1:]  # tytuł i nazwa kolumny
    teksty = [x for x in dane if isinstance(x, str)]
    if not teksty or len(teksty) < PEWNE * len(dane):
        return None
    k = kolumna(teksty)
    return k if k.pewna else None


# --- dwie tabele --------------------------------------------------------------------------------------------------------
@dataclass
class Inne:
    """Komórki jednej kolumny zapisane inaczej niż u człowieka."""

    nazwa: str
    bylo: Komorka
    jest: Komorka
    miejsca: list[tuple[int, int, Komorka | None]] = field(default_factory=list)  # wiersz, kolumna, jak ma być


@dataclass
class Porownanie:
    wspolne: float = 0.0
    inne: list[Inne] = field(default_factory=list)
    pary: list[tuple[int, int]] = field(default_factory=list)  # kolumna u człowieka i w gotowym
    dane_od: tuple[int, int] = (0, 0)


def _nazwa(k: Komorka) -> str:
    return " ".join(k.split()).casefold() if isinstance(k, str) else ""


def _nazwy(w: list[Komorka]) -> list[str]:
    return [_nazwa(k) if isinstance(k, str) and odczytaj(k, Zalozenie()).klucz[0] == "s" else "" for k in w]


def naglowek(wiersze: list[list[Komorka]]) -> int | None:
    """Numer wiersza z nazwami kolumn: pierwszy bez liczb i dat, tak szeroki jak tabela."""
    szer = Counter(sum(k != "" for k in w) for w in wiersze[:200] if any(k != "" for k in w))
    ile = max(szer, key=lambda n: (szer[n] * n, n), default=0)
    for i, w in enumerate(wiersze[:MAX_NAGLOWEK]):
        if (pelne := sum(k != "" for k in w)) and pelne >= PEWNE * ile:
            return i if sum(map(bool, _nazwy(w))) == pelne else None
    return None


def _zestaw(a: list[list[Komorka]], b: list[list[Komorka]]) -> tuple[int, int, list[tuple[int, int]]] | None:
    """Pierwszy wiersz danych w obu tabelach i pary kolumn."""
    najlepsze: tuple[float, int, int] = (0, 0, 0)
    nazwy_b = [_nazwy(w) for w in b[:MAX_NAGLOWEK]]
    for i, w in enumerate(a[:MAX_NAGLOWEK]):
        if not (moje := set(_nazwy(w)) - {""}) or sum(k != "" for k in w) > len(moje) * 1.5 + 1:
            continue
        for j, n in enumerate(nazwy_b):
            wspolne = len(moje & set(n))
            if wspolne >= max(1, TA_SAMA * min(len(moje), len(set(n) - {""}))):
                najlepsze = max(najlepsze, (wspolne, -i, -j))
    if najlepsze[0]:
        i, j = -najlepsze[1], -najlepsze[2]
        lewe, prawe = _nazwy(a[i]), nazwy_b[j]
        pary, zajete = [], set()
        for y, n in enumerate(prawe):
            x = next((x for x, m in enumerate(lewe) if n and m == n and x not in zajete), None)
            if x is not None:
                pary.append((x, y))
                zajete.add(x)
        if len(a[i]) == len(b[j]):  # zmieniona nazwa kolumny w tym samym miejscu
            wolne = {y for y in range(len(prawe))} - {y for _, y in pary}
            pary += [(y, y) for y in sorted(wolne) if y not in zajete]
        return i + 1, j + 1, pary
    if a and b and naglowek(a) is None and naglowek(b) is None and max(map(len, a)) == max(map(len, b)):
        return 0, 0, [(x, x) for x in range(max(map(len, a)))]
    return None


def _w_kolumnie(wiersze: list[list[Komorka]], k: int, od: int) -> list[Komorka]:
    return [w[k] if k < len(w) else "" for w in wiersze[od:]]


def _porownywalne(dane: Counter[Komorka], z: Zalozenie) -> Counter[tuple]:
    c: Counter[tuple] = Counter()
    for k, ile in dane.items():
        klucz = _klucz(k, z)
        if klucz[0] == "s":
            klucz = ("s", _numer(k) or _nazwa(k)) if isinstance(k, str) else ("s", str(k.wartosc))
        if klucz[0]:
            c[klucz] += ile
    return c


def porownaj(a: list[list[Komorka]], b: list[list[Komorka]], *, wycinek: bool) -> Porownanie:
    """Zapis w `b` względem pliku człowieka `a`. `wycinek`: także gdy `b` to tylko część wierszy z `a`."""
    if (z := _zestaw(a, b)) is None:
        return Porownanie()
    od_a, od_b, pary = z
    wynik = Porownanie(pary=pary, dane_od=(od_a, od_b))
    wspolne = w_a = w_b = 0
    for x, y in pary:
        lewa, prawa = _w_kolumnie(a, x, od_a), _w_kolumnie(b, y, od_b)
        ile_a, ile_b = Counter(lewa), Counter(prawa)
        w_a += sum(k != "" for k in lewa)
        w_b += sum(k != "" for k in prawa)
        te_same = ile_a & ile_b  # znak w znak to samo: nie ma czego odczytywać
        wspolne += sum(ile for k, ile in te_same.items() if k != "")
        inne_b = ile_b - te_same
        if not any(k not in ile_a for k in inne_b):
            continue
        inne_a = ile_a - te_same
        lewe = {za: _porownywalne(inne_a, za) for za in _zalozenia(set(ile_a))}
        prawe = {zb: _porownywalne(inne_b, zb) for zb in _zalozenia(set(ile_b))}
        ile, _, za, zb = max(
            ((sum((ca & cb).values()), za == zb, za, zb) for za, ca in lewe.items() for zb, cb in prawe.items()),
            key=lambda w: w[:2],
        )
        wspolne += ile
        kol = Kolumna(lewa, za)
        oceny = {k: kol.ocena(k, zb) for k in ile_b}
        zle = [(od_b + i, y, oceny[k][1]) for i, k in enumerate(prawa) if not oceny[k][0]]
        if zle:
            w, _, ma_byc = next((m for m in zle if m[2] is not None), zle[0])
            nazwa = a[od_a - 1][x] if od_a and x < len(a[od_a - 1]) else ""
            wynik.inne.append(
                Inne(
                    str(nazwa).strip() or f"nr {x + 1}",
                    ma_byc if ma_byc is not None else next((k for k in lewa if k != ""), ""),
                    b[w][y],
                    zle,
                )
            )
    mianownik = min(w_a, w_b) if wycinek else w_a
    wynik.wspolne = wspolne / mianownik if mianownik else 0.0
    return wynik


# --- CSV ----------------------------------------------------------------------------------------------------------------
_KODOWANIA = {
    "utf-8": "UTF-8", "utf-8-sig": "UTF-8 ze znacznikiem na początku (BOM)", "utf-16-le": "UTF-16",
    "utf-16-be": "UTF-16", "cp1250": "Windows-1250", "iso8859_2": "ISO-8859-2", "cp852": "CP852 (DOS)",
}  # fmt: skip
_ZNAKI = {",": "przecinek", ";": "średnik", "\t": "tabulator", "|": "kreska |"}


@dataclass
class Tekstowa:
    """Plik CSV razem z tym, jak jest zapisany."""

    wiersze: list[list[str]]
    znak: str
    kodowanie: str
    koniec: str = "\r\n"
    ostatni_koniec: bool = True
    w_cudzyslowie: set[int] = field(default_factory=set)  # kolumny danych, w których każde pole ma cudzysłów
    naglowek_w_cudzyslowie: bool = False
    dane_od: int = 0
    sep: str = ""  # pierwsza linia „sep=;” dla Excela
    czysty_ascii: bool = False
    puste_w_cudzyslowie: bool = False

    @property
    def szerokosc(self) -> int:
        return max(map(len, self.wiersze), default=0)


def _pola(tekst: str, znak: str) -> tuple[list[list[str]], list[list[bool]]]:
    wzor = re.compile(rf'("(?:[^"]|"")*"|[^{re.escape(znak)}\r\n]*)({re.escape(znak)}|\r\n|\r|\n|\Z)')
    wiersze, cudzyslowy, w, c, tu = [], [], [], [], 0  # type: ignore[var-annotated]
    while tu < len(tekst) or w:
        m = wzor.match(tekst, tu)
        if m is None:  # nie zdarza się: drugi wariant pasuje do wszystkiego
            break
        pole = m[1]
        jest = len(pole) > 1 and pole[0] == pole[-1] == '"'
        w.append(pole[1:-1].replace('""', '"') if jest else pole)
        c.append(jest)
        tu = m.end()
        if m[2] != znak:
            wiersze.append([] if w == [""] else w)
            cudzyslowy.append(c)
            w, c = [], []
            if not m[2]:
                break
    return wiersze, cudzyslowy


def _znak(tekst: str) -> str:
    """Znak, przy którym wiersze mają tyle samo pól."""

    def ocena(z: str) -> tuple[float, int]:
        dlugosci = Counter(len(w) for w in _pola(tekst, z)[0] if w)
        szer, ile = max(dlugosci.items(), key=lambda x: (x[1] * (x[0] > 1), x[0]), default=(1, 0))
        return (0.0, 0) if szer < 2 else (ile / sum(dlugosci.values()), szer)

    return max(";\t,|", key=ocena)


def czytaj_csv(plik: Path) -> Tekstowa:
    dane = plik.read_bytes()
    kod = rodzaje_plikow.kodowanie(dane)
    tekst = dane.decode(kod, errors="replace").removeprefix("\ufeff")
    sep = m[0] if (m := re.match(r'"?sep=(.)"?\r?\n', tekst, re.I)) else ""
    tekst = tekst[len(sep) :]
    probka = tekst[:20_000]
    znak = m[1] if m else _znak(probka if len(tekst) <= 20_000 else probka[: probka.rfind("\n") + 1] or probka)
    wiersze, cudzyslowy = _pola(tekst, znak)
    od = 0 if (n := naglowek(wiersze)) is None else n + 1  # type: ignore[arg-type]
    szer = max(map(len, wiersze), default=0)
    return Tekstowa(
        wiersze,
        znak,
        kod,
        next((x for x in ("\r\n", "\n", "\r") if x in tekst), "\r\n"),
        tekst.endswith(("\n", "\r")),
        {
            k
            for k in range(szer)
            if any(w[k] for w in wiersze[od:] if k < len(w))
            and all(c[k] for w, c in zip(wiersze[od:], cudzyslowy[od:], strict=True) if k < len(w) and w[k])
        },
        bool(od) and all(c for c, t in zip(cudzyslowy[od - 1], wiersze[od - 1], strict=False) if t),
        od,
        sep,
        dane.isascii(),
        any(c and not x for w, cw in zip(wiersze, cudzyslowy, strict=True) for x, c in zip(w, cw, strict=False)),
    )


def zapisz_csv(t: Tekstowa, cel: Path) -> list[str]:
    def pole(x: str, zawsze: bool) -> str:
        return (
            '"' + x.replace('"', '""') + '"'
            if zawsze and (x or t.puste_w_cudzyslowie) or any(z in x for z in (t.znak, '"', "\r", "\n"))
            else x
        )

    linie = [
        t.znak.join(
            pole(x, k in t.w_cudzyslowie if i >= t.dane_od else t.naglowek_w_cudzyslowie) for k, x in enumerate(w)
        )
        for i, w in enumerate(t.wiersze)
    ]
    tekst = t.sep + t.koniec.join(linie) + (t.koniec if t.ostatni_koniec and linie else "")
    kod, uwagi = t.kodowanie, []
    try:
        dane = tekst.encode(kod)
    except UnicodeEncodeError as e:
        kod = "utf-8-sig"
        dane = tekst.encode(kod)
        uwagi.append(
            f"Znaku „{tekst[e.start]}” nie ma w kodowaniu pliku człowieka ({_KODOWANIA[t.kodowanie]}), więc plik jest "
            "zapisany jako UTF-8. Powiedz o tym człowiekowi jednym zdaniem."
        )
    cel.write_bytes((b"\xff\xfe" if kod == "utf-16-le" else b"\xfe\xff" if kod == "utf-16-be" else b"") + dane)
    return uwagi


# --- Excel --------------------------------------------------------------------------------------------------------------
def _czytaj_excel(plik: Path) -> dict[str, list[list[Komorka]]] | None:
    """Arkusze z wartościami i formatami; None, gdy skoroszyt jest za duży."""
    from openpyxl import load_workbook

    def komorka(c: Any) -> Komorka:
        v = c.value
        if v is None:
            return ""
        if isinstance(v, int | float | date | time) and not isinstance(v, bool):
            return Pole(v, c.number_format or "General")
        return v if isinstance(v, str) else str(v) if isinstance(v, bool) else "="  # „=”: formuła tablicowa

    wb = load_workbook(plik, read_only=True)
    try:
        arkusze, ile = {}, 0
        for ws in wb.worksheets:
            wiersze = arkusze.setdefault(ws.title, [])
            for w in ws.iter_rows():
                if (ile := ile + len(w)) > MAX_KOMOREK:
                    return None
                wiersze.append([komorka(c) for c in w])
        return arkusze
    finally:
        wb.close()


def _pary_arkuszy(a: dict[str, Any], b: dict[str, Any]) -> list[tuple[str, str]]:
    if len(a) == len(b) == 1:
        return [(next(iter(a)), next(iter(b)))]
    return [(n, n) for n in b if n in a]


# --- gotowy plik i plik człowieka ---------------------------------------------------------------------------------------
@dataclass
class Zmieniony:
    wzor: Path
    wspolne: float
    kolumny: list[tuple[str, Inne]]  # arkusz („” w CSV) i co się zmieniło
    calosc: list[str]  # znak rozdzielający, kodowanie


def _za_duzy(p: Path) -> bool:
    return p.stat().st_size > (MAX_CSV if p.suffix.lower() in CSV else MAX_EXCEL)


def _tabela(p: Path) -> Any:
    return czytaj_csv(p) if p.suffix.lower() in CSV else _czytaj_excel(p)


def _zmieniony(wzor: Path, a: Any, b: Any) -> Zmieniony | None:
    if a is None or b is None:
        return None
    if isinstance(a, Tekstowa):
        r = porownaj(a.wiersze, b.wiersze, wycinek=True)  # type: ignore[arg-type]
        if r.wspolne < TA_SAMA:
            return None
        calosc = (
            [f"znak między polami: {_ZNAKI[a.znak]} → {_ZNAKI[b.znak]}"]
            if a.znak != b.znak and min(a.szerokosc, b.szerokosc) > 1
            else []
        )
        if a.kodowanie != b.kodowanie and not (a.czysty_ascii and b.kodowanie == "utf-8") and not b.czysty_ascii:
            calosc.append(f"kodowanie: {_KODOWANIA[a.kodowanie]} → {_KODOWANIA[b.kodowanie]}")
        return Zmieniony(wzor, r.wspolne, [("", x) for x in r.inne], calosc)
    kolumny, wspolne = [], []
    for x, y in _pary_arkuszy(a, b):
        r = porownaj(a[x], b[y], wycinek=False)
        if r.wspolne >= TA_SAMA:
            wspolne.append(r.wspolne)
            kolumny += [(y, k) for k in r.inne]
    return Zmieniony(wzor, max(wspolne), kolumny, []) if wspolne else None


def ta_sama_tabela(gotowy: Path, wzor: Path) -> bool:
    """Czy gotowy CSV powstał z tego pliku człowieka (cały, jego część albo z dopisanymi wierszami)."""
    return _zmieniony(wzor, czytaj_csv(wzor), czytaj_csv(gotowy)) is not None


def sprawdz(gotowy: Path, wejscie: list[Path]) -> Zmieniony | None:
    """Co w gotowym pliku jest zapisane inaczej niż w pliku człowieka, z którego powstał. None: nic albo nie wiadomo."""
    roz = gotowy.suffix.lower()
    rodzina = CSV if roz in CSV else EXCEL if roz in EXCEL else set()
    wzory = [x for x in wejscie if x.suffix.lower() in rodzina and not _za_duzy(x)]
    wzory = sorted(wzory, key=lambda x: x.name != gotowy.name)[:MAX_WZOROW]
    if not wzory or _za_duzy(gotowy):
        return None
    b = _tabela(gotowy)
    wyniki = []
    for x in wzory:
        if (z := _zmieniony(x, _tabela(x), b)) is None:
            continue
        if z.wspolne >= PEWNE and not z.kolumny and not z.calosc:
            return None  # zapisany tak jak ten plik człowieka
        wyniki.append(z)
    if not wyniki:
        return None
    z = max(wyniki, key=lambda z: (round(z.wspolne, 2), -len(z.kolumny) - len(z.calosc)))
    return z if z.kolumny or z.calosc else None


_CZESC_DATY = re.compile(r"y+|m+|d+|h+|s+|am/pm|.", re.I)


def _wyglad(k: Pole) -> str:
    """Jak Excel pokazuje datę albo liczbę w tym formacie (zwykłe formaty; w innych sama wartość)."""
    from openkamil import seria

    v = k.wartosc
    if not isinstance(v, date | time):
        return seria.tekst(v, k.format)
    if _czysty(k.format) == "mm-dd-yy":
        return seria.tekst(v, k.format)
    dzien = v if isinstance(v, date) else date(1900, 1, 1)
    czas = v if isinstance(v, time) else v.time() if isinstance(v, datetime) else time()
    wynik, po_godzinie, ampm = "", False, "am/pm" in _czysty(k.format)
    for x in _CZESC_DATY.findall(_czysty(k.format).split(";")[0]):
        match x[0], len(x):
            case "y", n:
                wynik += f"{dzien.year}" if n > 2 else f"{dzien.year % 100:02}"
            case "m", n if po_godzinie:
                wynik += f"{czas.minute:0{n}}"
            case "m", n:
                nazwa = MIESIACE[0][dzien.month - 1]
                wynik += f"{dzien.month:0{n}}" if n < 3 else nazwa[:3] if n == 3 else nazwa
            case "d", n:
                wynik += f"{dzien.day:0{min(n, 2)}}"
            case "h", n:
                wynik += f"{(czas.hour % 12 or 12) if ampm else czas.hour:0{min(n, 2)}}"
            case "s", n:
                wynik += f"{czas.second:0{min(n, 2)}}"
            case "a", 5:
                wynik += "AM" if czas.hour < 12 else "PM"
            case _:
                wynik += x
        if x[0] in "hymds":
            po_godzinie = x[0] == "h"
    return wynik


def _pokaz(k: Komorka) -> str:
    if isinstance(k, str):
        return f"„{skrot(k, 40)}”" if k.strip() else "puste pole"
    return f"„{skrot(_wyglad(k), 40)}”"


def _para(x: Inne) -> str:
    bylo, jest = _pokaz(x.bylo), _pokaz(x.jest)
    if isinstance(x.bylo, Pole) and isinstance(x.jest, Pole) and bylo == jest:
        return f"{bylo}: format {x.bylo.format} → {x.jest.format}"
    if type(x.bylo) is type(x.jest):
        return f"{bylo} → {jest}"

    def rodzaj(k: Komorka) -> str:
        return "tekst" if isinstance(k, str) else "data" if isinstance(k.wartosc, date | time) else "liczba"

    return f"{bylo} ({rodzaj(x.bylo)}) → {jest} ({rodzaj(x.jest)})"


def opis(z: Zmieniony) -> str:
    czesci = [
        f"kolumna „{skrot(x.nazwa, 40)}”{f' w arkuszu „{ark}”' if ark else ''}: {_para(x)} (miejsc: {len(x.miejsca)})"
        for ark, x in z.kolumny[:MAX_KOLUMN]
    ]
    if len(z.kolumny) > MAX_KOLUMN:
        czesci.append(f"i {len(z.kolumny) - MAX_KOLUMN} dalszych kolumn")
    return "; ".join(czesci + z.calosc)


def uwagi(gotowy: Path, wejscie: list[Path]) -> list[str]:
    if (z := sprawdz(gotowy, wejscie)) is None:
        return []
    return [
        f"{gotowy.name}: ta sama treść jest zapisana inaczej niż w pliku człowieka „{z.wzor.name}”: {opis(z)}. "
        "Program, który wczyta ten plik, może się pomylić. Gdy człowiek nie prosił o inny zapis, "
        f"przywróć go jednym krokiem: plik_zmien, nazwa „{gotowy.name}”, zmiany "
        f'[{{"zapis_z": "{z.wzor.name}"}}]. Gdy prosił albo inny zapis jest konieczny, zostaw i napisz mu o tym jednym '
        "zdaniem."
    ]


def przywroc(plik: Path, wzor: Path, cel: Path) -> tuple[list[str], list[str]]:
    """Zapis z pliku człowieka `wzor` w pliku `plik`; wartości zostają. Zwraca opisy zmian i uwagi."""
    rodziny = [CSV if p.suffix.lower() in CSV else EXCEL if p.suffix.lower() in EXCEL else set() for p in (plik, wzor)]
    if not rodziny[0] or rodziny[0] is not rodziny[1]:
        raise BladPamieci(
            "zapis_z: oba pliki to CSV albo oba to Excel (.xlsx); inny plik zapisz programem (kod_uruchom)"
        )
    if _za_duzy(plik) or _za_duzy(wzor):
        raise BladPamieci("zapis_z: plik jest za duży, popraw zapis programem (kod_uruchom)")
    a, b = _tabela(wzor), _tabela(plik)
    z = _zmieniony(wzor, a, b)
    if z is None:
        raise BladPamieci(
            f"zapis_z: „{plik.name}” i „{wzor.name}” to nie ta sama tabela (za mało wspólnych kolumn i wartości). Podaj "
            "plik człowieka, z którego powstał ten plik, albo popraw zapis programem (kod_uruchom)"
        )
    dopiski = []
    if isinstance(b, Tekstowa):
        r = porownaj(a.wiersze, b.wiersze, wycinek=True)
        for x in r.inne:
            for w, k, ma_byc in x.miejsca:
                if isinstance(ma_byc, str):
                    b.wiersze[w][k] = ma_byc
        cudzyslow = {y for x, y in r.pary if x in a.w_cudzyslowie}
        if len(a.w_cudzyslowie) == a.szerokosc:
            cudzyslow = set(range(b.szerokosc))
        nowy = replace(a, wiersze=b.wiersze, w_cudzyslowie=cudzyslow, dane_od=r.dane_od[1])
        dopiski += zapisz_csv(nowy, cel)
    else:
        _przywroc_excel(plik, b, z, cel)
    opisy = [f"zapis jak w „{wzor.name}”: {odwroc}"] if (odwroc := _odwrocony(z)) else []
    zostalo = sum(m[2] is None for _, x in z.kolumny for m in x.miejsca)
    if zostalo:
        dopiski.append(
            f"W {zostalo} miejscach nie dało się wrócić do zapisu człowieka bez zgadywania (np. brakuje godziny); zostały "
            "bez zmian. Sprawdź je i powiedz o nich człowiekowi."
        )
    return opisy or [f"zapis był już taki jak w „{wzor.name}”"], dopiski


def _odwrocony(z: Zmieniony) -> str:
    kolumny = [(ark, Inne(x.nazwa, x.jest, x.bylo, [m for m in x.miejsca if m[2] is not None])) for ark, x in z.kolumny]
    calosc = [re.sub(r": (.+) → (.+)$", r": \2 → \1", x) for x in z.calosc]
    return opis(replace(z, kolumny=[k for k in kolumny if k[1].miejsca], calosc=calosc))


def _przywroc_excel(plik: Path, teraz: dict[str, list[list[Komorka]]], z: Zmieniony, cel: Path) -> None:
    from openkamil.zmiany_arkusza import Skoroszyt

    s = Skoroszyt(plik)
    with s.paczka:
        for nazwa, x in z.kolumny:
            ark = s.arkusz(nazwa)
            for w, k, ma_byc in x.miejsca:
                if ma_byc is None:
                    continue
                if isinstance(ma_byc, str):
                    s.ustaw(ark, w + 1, k + 1, ma_byc, doslownie=True)
                    continue
                if isinstance(teraz[nazwa][w][k], str):  # liczba albo data zmienia tylko format
                    v = ma_byc.wartosc
                    if isinstance(v, time):
                        v = Decimal(v.hour * 3600 + v.minute * 60 + v.second) / 86400
                    s.ustaw(ark, w + 1, k + 1, v if isinstance(v, date | Decimal) else Decimal(str(v)))
                s.format(ark, w + 1, k + 1, ma_byc.format)
        s.zapisz(cel)
