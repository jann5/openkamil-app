"""Tabele z PDF-a i Worda jako wiersze i kolumny: wyciąg, cennik, zestawienie, raport z programu.

PDF nie wie, że ma tabelę: zna tylko miejsce każdej litery i narysowane linie. Kolumny i wiersze wynikają z linii, a gdzie
linii nie ma, z pustych pasów między tekstem. Wartości idą prosto z pliku, więc model niczego nie przepisuje, a sumy i salda
z dokumentu sprawdzają, czy nic nie zginęło.

Skan i zdjęcie idą tą samą drogą, gdy komputer umie odczytać słowa z obrazu (tekst_skanu). Komórka, w której odczyty się nie
zgadzają, jest w wyniku oznaczona razem z numerem strony, a nie poprawiona po cichu.
"""

from __future__ import annotations

import ctypes
import itertools
import math
import re
import statistics
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import (
    obrazy,
    podglad_plikow,
    porownanie,
    rodzaje_plikow,
    strony_pdf,
    tekst_skanu,
    tresc_pdf,
    uklad_kolumn,
)
from openkamil.pamiec import BladPamieci
from openkamil.tabela import RAZEM
from openkamil.zmiany_wspolne import skrot

CZYTANE = {".pdf", ".docx"} | obrazy.OBRAZY
CZAS_SKANU_S = 120  # na jedno wywołanie; przeczytane strony zostają w pamięci, więc następne idzie dalej
MAX_STRON = 300
ZOLTY = "#FFF2A8"
MAX_KRESEK = 20_000  # tyle linii na stronie to rysunek techniczny albo mapa, a nie tabela
_STRONA = 100_000.0  # strony stoją jedna pod drugą, więc tabela przez kilka stron jest jedną tabelą
_KONIEC_SLOWA, _KONIEC_POLA = 0.22, 0.9  # odstęp w wielkościach pisma: między słowami i między polami tabeli
_NR_STRONY = re.compile(r"(?i)(stron[ay]|str\.|page)?\s*\d+\s*(/|z|of|-)?\s*\d*\s*")
_ZNAK = 0xF0000  # znak prywatny za niepewnym słowem ze skanu: idzie z nim przez całe składanie tabeli do swojej komórki
_ZNAKI = re.compile("[\U000f0000-\U000fffff]")
_WALUTA = re.compile(r"(?i)\s*(zł|pln|eur|usd|gbp|chf|czk|€|\$|£)$")
_WALUTA_PRZED = re.compile(r"(?i)^([-+]?)\s*(zł|pln|eur|usd|gbp|chf|czk|€|\$|£)\s*(?=-?\d)")

POD = 1_000_000  # wiersze pod tabelą w Tabela.niepewne


@dataclass
class Tabela:
    kolumny: list[str]
    wiersze: list[list[str]]
    strony: list[int] = field(default_factory=list)
    tytul: str = ""
    bez_naglowka: bool = False
    pod_spodem: list[tuple[str, str]] = field(default_factory=list)  # „VAT 8%”, „Do zapłaty” pod tabelą
    # komórki do sprawdzenia: (wiersz, kolumna) -> co jest niepewne; wiersz -1 to nazwy kolumn, POD + i to pod_spodem[i]
    niepewne: dict[tuple[int, int], str] = field(default_factory=dict)


@dataclass
class Odczyt:
    tabele: list[Tabela]
    skany: list[int] = field(default_factory=list)  # strony bez tekstu, których program nie odczyta
    stron: int = 0
    ze_skanu: list[int] = field(default_factory=list)  # strony odczytane z obrazu
    dalej: list[int] = field(default_factory=list)  # strony skanu, na które zabrakło czasu
    watpliwe: list[str] = field(default_factory=list)  # niepewne miejsca na tych stronach
    z_programu: list[int] = field(default_factory=list)  # strony z tekstem, który dołożył program skanera


# --- strona: słowa i linie ----------------------------------------------------------------------------------------------


@dataclass
class _Slowo:
    lewo: float
    prawo: float
    tekst: str


@dataclass
class _Linia:
    y: float  # linia pisma, w dół
    pismo: float
    slowa: list[_Slowo]

    @property
    def strona(self) -> int:
        return int(self.y // _STRONA)

    @property
    def tekst(self) -> str:
        return " ".join(s.tekst for s in self.slowa)

    def pola(self) -> list[list[_Slowo]]:
        wynik = [[self.slowa[0]]]
        for a, b in itertools.pairwise(self.slowa):
            if b.lewo - a.prawo > _KONIEC_POLA * self.pismo:
                wynik.append([])
            wynik[-1].append(b)
        return wynik


@dataclass
class _Kreski:
    poziome: list[tuple[float, float, float]] = field(default_factory=list)  # wysokość, od, do
    pionowe: list[tuple[float, float, float]] = field(default_factory=list)  # miejsce, góra, dół


def _obrot(a: float, b: float) -> int:
    """Kierunek pisma: 0 w prawo, 1 w górę, 2 do góry nogami, 3 w dół. Tabela bywa położona bokiem."""
    if abs(a) >= abs(b):
        return 0 if a >= 0 else 2
    return 1 if b > 0 else 3


def _punkt(x: float, y: float, k: int, o: tuple[float, float, float, float]) -> tuple[float, float]:
    """Punkt strony tak, jak widzi go czytający: w prawo i w dół."""
    return ((x - o[0], o[3] - y), (y - o[1], x - o[0]), (o[2] - x, y - o[1]), (o[3] - y, o[2] - x))[k]


def _linie_pisma(znaki: list[tuple[float, float, float, float, str]]) -> list[_Linia]:
    """Litery (linia pisma, lewo, prawo, wielkość, znak) złożone w słowa i linie."""
    rzedy: list[list[tuple[float, float, float, float, str]]] = []
    for z in sorted(znaki):
        if rzedy and z[0] - rzedy[-1][0][0] <= 0.3 * max(z[3], rzedy[-1][0][3]):
            rzedy[-1].append(z)
        else:
            rzedy.append([z])
    linie = []
    for r in rzedy:
        r.sort(key=lambda z: z[1])
        slowa: list[_Slowo] = []
        odstep = True
        poprzedni = ("", -1e9)
        for _, lewo, prawo, pismo, znak in r:
            if znak.isspace():
                odstep = True
                continue
            if znak == poprzedni[0] and abs(lewo - poprzedni[1]) < 0.12 * pismo:
                continue  # pogrubienie zrobione drugim wydrukiem tego samego znaku
            poprzedni = znak, lewo
            if odstep or lewo - slowa[-1].prawo > _KONIEC_SLOWA * pismo:
                slowa.append(_Slowo(lewo, prawo, znak))
            else:
                slowa[-1].tekst += znak
                slowa[-1].prawo = max(slowa[-1].prawo, prawo)
            odstep = False
        if slowa:
            linie.append(_Linia(r[0][0], statistics.median(z[3] for z in r), slowa))
    return linie


def _kreski(k: _Kreski, o: Any, obrot: int, obszar: tuple[float, float, float, float], y0: float) -> None:
    import pypdfium2.raw as raw

    m = o.get_matrix()
    x, y = ctypes.c_float(), ctypes.c_float()
    czesci: list[list[tuple[float, float]]] = []
    for i in range(min(raw.FPDFPath_CountSegments(o), MAX_KRESEK)):
        s = raw.FPDFPath_GetPathSegment(o, i)
        if not raw.FPDFPathSegment_GetPoint(s, x, y):
            continue
        p = _punkt(m.a * x.value + m.c * y.value + m.e, m.b * x.value + m.d * y.value + m.f, obrot, obszar)
        if raw.FPDFPathSegment_GetType(s) == raw.FPDF_SEGMENT_MOVETO or not czesci:
            czesci.append([])
        czesci[-1].append(p)
        if raw.FPDFPathSegment_GetClose(s) and len(czesci[-1]) > 1:
            czesci[-1].append(czesci[-1][0])
    for c in czesci:
        for (x0, a), (x1, b) in itertools.pairwise(c):
            if abs(b - a) < 1 and abs(x1 - x0) > 4:
                k.poziome.append((y0 + (a + b) / 2, min(x0, x1), max(x0, x1)))
            elif abs(x1 - x0) < 1 and abs(b - a) > 4:
                k.pionowe.append(((x0 + x1) / 2, y0 + min(a, b), y0 + max(a, b)))


def _strona(strona: Any, nr: int) -> tuple[list[_Linia], _Kreski]:
    import pypdfium2.raw as raw

    tp = strona.get_textpage()
    obszar = strona.get_cropbox()
    x, y, m = ctypes.c_double(), ctypes.c_double(), raw.FS_MATRIX()
    znaki, kierunki = [], Counter()
    for i in range(tp.count_chars()):
        kod = raw.FPDFText_GetUnicode(tp, i)
        if not 31 < kod < 0x110000 or 0xD800 <= kod < 0xE000 or kod in (0xFFFE, 0xFFFF, 0xAD):
            continue
        raw.FPDFText_GetCharOrigin(tp, i, x, y)
        ma = raw.FPDFText_GetMatrix(tp, i, m)
        obrot = _obrot(m.a, m.b) if ma else 0
        pismo = raw.FPDFText_GetFontSize(tp, i) * (math.hypot(m.c, m.d) if ma else 1)
        if not chr(kod).isspace():
            kierunki[obrot] += 1
        znaki.append((obrot, x.value, y.value, tp.get_charbox(i, loose=True), pismo or 10.0, chr(kod)))
    if not kierunki:
        return [], _Kreski()
    glowny = kierunki.most_common(1)[0][0]
    y0 = nr * _STRONA
    litery = []
    for obrot, px, py, (lewo, dol, prawo, gora), pismo, znak in znaki:
        if obrot != glowny:
            continue
        a, b = _punkt(lewo, dol, obrot, obszar)[0], _punkt(prawo, gora, obrot, obszar)[0]
        litery.append((y0 + _punkt(px, py, obrot, obszar)[1], min(a, b), max(a, b), pismo, znak))
    kreski = _Kreski()
    for o in strona.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=1):
        _kreski(kreski, o, glowny, obszar, y0)
        if len(kreski.poziome) + len(kreski.pionowe) > MAX_KRESEK:
            kreski = _Kreski()
            break
    return _linie_pisma(litery), kreski


# --- tabela narysowana liniami ------------------------------------------------------------------------------------------


def _zlacz(kreski: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Kawałki tej samej linii (każda komórka rysuje swoje brzegi) jako jedna linia."""
    wynik: list[list[float]] = []
    grupa: list[list[float]] = []
    for gdzie, od, do in sorted(kreski):
        if grupa and gdzie - grupa[0][0] > 2:
            wynik += grupa
            grupa = []
        for g in grupa:
            if od <= g[2] + 3 and do >= g[1] - 3:
                g[1], g[2] = min(g[1], od), max(g[2], do)
                break
        else:
            grupa.append([gdzie, od, do])
    # po rozszerzeniu dwa kawałki mogły się zetknąć
    pelne: list[list[float]] = []
    for g in sorted(wynik + grupa, key=lambda g: (g[0], g[1])):
        for p in reversed(pelne[-20:]):
            if abs(p[0] - g[0]) <= 2 and g[1] <= p[2] + 3 and g[2] >= p[1] - 3:
                p[1], p[2] = min(p[1], g[1]), max(p[2], g[2])
                break
        else:
            pelne.append(g)
    return [(a, b, c) for a, b, c in pelne]


def _miejsca(x: list[float]) -> list[float]:
    """Miejsca linii bez powtórek: gruba linia to dwa brzegi obok siebie."""
    wynik: list[float] = []
    for v in sorted(x):
        if not wynik or v - wynik[-1] > 3.5:
            wynik.append(v)
    return wynik


@dataclass
class _Siatka:
    xs: list[float]
    ys: list[float]
    poziome: list[tuple[float, float, float]]
    pionowe: list[tuple[float, float, float]]

    def ma_linie(self, x: float, y: float) -> bool:
        return self.xs[0] - 2 <= x <= self.xs[-1] + 2 and self.ys[0] - 2 <= y <= self.ys[-1] + 2


def _siatki(k: _Kreski) -> list[_Siatka]:
    poziome, pionowe = _zlacz(k.poziome), _zlacz(k.pionowe)
    n = len(poziome)
    rodzic = list(range(n + len(pionowe)))

    def korzen(i: int) -> int:
        while rodzic[i] != i:
            rodzic[i] = rodzic[rodzic[i]]
            i = rodzic[i]
        return i

    for i, (y, od, do) in enumerate(poziome):
        for j, (x, gora, dol) in enumerate(pionowe):
            if od - 3 <= x <= do + 3 and gora - 3 <= y <= dol + 3:
                rodzic[korzen(i)] = korzen(n + j)
    grupy: dict[int, tuple[list, list]] = defaultdict(lambda: ([], []))
    for i in range(len(rodzic)):
        grupy[korzen(i)][i >= n].append(poziome[i] if i < n else pionowe[i - n])
    wynik = []
    for h, v in grupy.values():
        if not h or not v:
            continue
        xs = _miejsca([x for x, _, _ in v])
        ys = _miejsca([y for y, _, _ in h])
        # tabela bez ramki z boku albo z góry: tam kończą się linie
        lewo, prawo = min(a for _, a, _ in h), max(b for _, _, b in h)
        gora, dol = min(a for _, a, _ in v), max(b for _, _, b in v)
        xs = ([lewo] if xs[0] - lewo > 10 else []) + xs + ([prawo] if prawo - xs[-1] > 10 else [])
        ys = ([gora] if ys[0] - gora > 5 else []) + ys + ([dol] if dol - ys[-1] > 5 else [])
        if len(xs) > 2 and len(ys) > 1:
            wynik.append(_Siatka(xs, ys, h, v))
    return sorted(wynik, key=lambda s: (s.ys[0], s.xs[0]))


def _ktory(granice: list[float], v: float) -> int:
    return max(0, min(sum(g <= v for g in granice) - 1, len(granice) - 2))


# --- co jest w polu -----------------------------------------------------------------------------------------------------


def liczba(t: str) -> Decimal | None:
    t = _WALUTA.sub("", _ZNAKI.sub("", t).strip().replace("\u2212", "-").replace("\u2013", "-")).strip()
    t = _WALUTA_PRZED.sub(r"\1", t)
    if re.match(r"^[+]\s*\d", t):
        t = t[1:].strip()
    if re.match(r"^-\s+\d", t):
        t = "-" + t[1:].strip()
    if re.fullmatch(r"\(.*\d\)", t):  # księgowy minus
        t = "-" + t[1:-1]
    if re.fullmatch(r"\d.*-", t):
        t = "-" + t[:-1].strip()
    return porownanie._liczba(t, t)


def dzien(t: str) -> date | None:
    t = _ZNAKI.sub("", t)
    return porownanie._data(t, t)


def _dana(t: str) -> bool:
    return liczba(t) is not None or dzien(t) is not None


def _razem(w: list[str]) -> bool:
    podpis = next((t for t in w if t), "").strip(" :")
    return bool(RAZEM.fullmatch(podpis)) and (" " not in podpis or sum(bool(t) for t in w) < len(w))


# --- z linii w wiersze tabeli -------------------------------------------------------------------------------------------

_Rzad = tuple[_Linia, dict[int, str], dict[int, tuple[float, float]]]  # linia, teksty w kolumnach, ich miejsce


def _w_kolumnach(linia: _Linia, kolumny: list[tuple[float, float]], *, naglowek: bool = False) -> _Rzad:
    """Tekst linii rozłożony na kolumny. Tekst, który wychodzi poza swoją kolumnę, zostaje tam, gdzie się zaczął."""
    pola = linia.pola()
    teksty: dict[int, list[str]] = defaultdict(list)
    boki: dict[int, tuple[float, float]] = {}

    def wloz(k: int, s: _Slowo) -> None:
        teksty[k].append(s.tekst)
        a, b = boki.get(k, (s.lewo, s.prawo))
        boki[k] = min(a, s.lewo), max(b, s.prawo)

    def kolumna(s: _Slowo) -> int:
        srodek = (s.lewo + s.prawo) / 2
        return min(range(len(kolumny)), key=lambda i: max(kolumny[i][0] - srodek, srodek - kolumny[i][1], 0))

    if naglowek and len(pola) == len(kolumny):
        for k, pole in enumerate(pola):
            for s in pole:
                wloz(k, s)
    else:
        for pole in pola:
            pod = [i for i, (a, b) in enumerate(kolumny) if pole[0].lewo < b and pole[-1].prawo > a]
            if len(pod) == 1 and liczba(" ".join(s.tekst for s in pole)) is not None:
                for s in pole:  # duża suma zaczyna się przed swoją kolumną, ale stoi tylko nad nią
                    wloz(pod[0], s)
                continue
            poprzednia, prawo = -1, 0.0
            for s in pole:
                k = kolumna(s)
                # Przerwa między kolumnami wypada między tymi słowami? Jeśli nie, to dalszy ciąg tego samego tekstu.
                if poprzednia >= 0 and k > poprzednia and not naglowek:
                    od, do = kolumny[k - 1][1], kolumny[k][0]
                    if min(s.lewo, do) - max(prawo, od) < min(0.4 * linia.pismo, 0.6 * max(do - od, 0)):
                        k = poprzednia
                k = max(k, poprzednia)
                wloz(k, s)
                poprzednia, prawo = k, s.prawo
    return linia, {k: " ".join(t) for k, t in teksty.items()}, boki


def _liczbowe(rzedy: list[_Rzad]) -> set[int]:
    """Kolumny z liczbami i datami: po nich widać, gdzie zaczyna się nowy wiersz tabeli."""
    ile, dane = Counter(), Counter()
    for _, t, _ in rzedy:
        for k, x in t.items():
            ile[k] += 1
            dane[k] += _dana(x)
    return {k for k in ile if dane[k] * 2 >= ile[k] and dane[k]}


def _kotwice(rzedy: list[_Rzad]) -> list[bool]:
    """Linie, od których zaczyna się wiersz tabeli. Reszta to dalszy ciąg długiego tekstu w polu."""
    kol = _liczbowe(rzedy)
    if not kol:
        return [len(t) > 1 and min(t) == 0 for _, t, _ in rzedy]
    ile = [sum(k in kol and _dana(x) for k, x in t.items()) for _, t, _ in rzedy]
    zwykle = sorted(x for x in ile if x)
    prog = max(1, math.ceil(zwykle[len(zwykle) * 3 // 4] / 2)) if zwykle else 1
    pewne = [
        n >= prog or bool(n and RAZEM.fullmatch(next(iter(t.values())).strip(" :")))
        for n, (_, t, _) in zip(ile, rzedy, strict=True)
    ]
    odstepy = [
        b[0].y - a[0].y
        for (a, x), (b, y) in itertools.pairwise(zip(rzedy, pewne, strict=True))
        if x and y and a[0].strona == b[0].strona
    ]
    if odstepy:  # wiersz z jedną liczbą zamiast trzech, ale w pełnym odstępie od poprzedniego
        for i in range(1, len(rzedy)):
            if ile[i] and rzedy[i][0].y - rzedy[i - 1][0].y >= min(odstepy) * 0.97 and min(rzedy[i][1]) == 0:
                pewne[i] = True
    return pewne


def _na_wiersze(rzedy: list[_Rzad], kolumny: list[tuple[float, float]], ciecia: list[float]) -> list[list[_Rzad]]:
    """Linie jednego wiersza tabeli razem. `ciecia`: poziome linie na stronie, przez które wiersz nie przechodzi."""
    if not rzedy:
        return []
    kotwice = _kotwice(rzedy)

    def odstep(a: int, b: int) -> float:
        if not (0 <= a < len(rzedy) and 0 <= b < len(rzedy)):
            return 1e9
        y0, y1 = rzedy[a][0].y, rzedy[b][0].y
        pismo = rzedy[b][0].pismo
        if any(y0 < c <= y1 - 0.5 * pismo for c in ciecia):
            return 1e9
        return 20.0 if rzedy[a][0].strona != rzedy[b][0].strona else y1 - y0

    glowne = [odstep(i - 1, i) for i in range(1, len(rzedy)) if kotwice[i] and kotwice[i - 1]]
    glowne = [x for x in glowne if x < 1e9]
    # Bez dwóch wierszy pod sobą odstępu nie znamy: dalszy ciąg tekstu stoi wtedy najwyżej o dwie wysokości pisma.
    zwykly = min(glowne) if glowne else 2.0 * statistics.median(r[0].pismo for r in rzedy)
    # do której kotwicy należy linia: 0 nowy wiersz, -1 do poprzedniej linii, 1 do następnej
    gdzie = []
    for i, (linia, t, boki) in enumerate(rzedy):
        przed, po = odstep(i - 1, i), odstep(i, i + 1)
        if kotwice[i]:
            gdzie.append(0)
        elif min(t) > 0:
            gdzie.append(1 if po < przed * 0.8 or przed >= 1e9 > po else -1 if przed < 1e9 else 0)
        elif przed >= 1e9:
            gdzie.append(1 if po < zwykly * 0.9 and len(t) == 1 else 0)
        elif przed < zwykly * 0.93 and przed <= po * 1.15:
            gdzie.append(-1)
        elif po < zwykly * 0.93 and po < przed * 0.87 and len(t) == 1:
            gdzie.append(1)
        else:  # ten sam odstęp wszędzie: dalszy ciąg tylko wtedy, gdy poprzednia linia nie zmieściła następnego słowa
            nad = rzedy[i - 1][2].get(0)
            koniec = kolumny[1][0] if len(kolumny) > 1 else kolumny[0][1]
            slowo = linia.slowa[0].prawo - linia.slowa[0].lewo
            zawiniety = len(t) == 1 and nad is not None and nad[1] + slowo + 0.25 * linia.pismo > koniec
            gdzie.append(-1 if zawiniety and boki[0][1] <= koniec else 0)
    wiersze: list[list[_Rzad]] = []
    otwarty = False  # poprzednie linie czekają na swoją kotwicę
    for i, r in enumerate(rzedy):
        if wiersze and (gdzie[i] == -1 or otwarty):
            wiersze[-1].append(r)
        else:
            wiersze.append([r])
        otwarty = gdzie[i] == 1
    return wiersze


def _sklej(rzedy: list[_Rzad], ile: int) -> list[str]:
    wynik: list[list[str]] = [[] for _ in range(ile)]
    for _, t, _ in rzedy:
        for k, x in t.items():
            wynik[k].append(x)
    return [" ".join(x) for x in wynik]


# --- nagłówek i całość --------------------------------------------------------------------------------------------------


def _lata(w: list[str]) -> bool:
    """Nagłówek z samych lat, miesięcy albo dni („Towar | 2025 | 2026”) wygląda jak wiersz danych."""
    reszta = [t for t in w[1:] if t]
    liczby = [int(t) for t in reszta if re.fullmatch(r"\d{1,2}|(19|20)\d\d", t)]
    return (
        bool(w)
        and not _dana(w[0])
        and len(reszta) > 1
        and len(liczby) == len(reszta)
        and all(b - a == liczby[1] - liczby[0] != 0 for a, b in itertools.pairwise(liczby))
    )


def _numeracja(w: list[str]) -> bool:
    """Wiersz „1 | 2 | 3” pod nagłówkiem urzędowej tabeli."""
    return len(w) > 2 and [t.strip("().") for t in w] == [str(i) for i in range(1, len(w) + 1)]


_PODOBNE = str.maketrans("łi1|!0", "lllllo")


def _klucz(nazwa: str) -> str:
    """Nazwa kolumny do porównań: ten sam nagłówek na dwóch stronach skanu bywa odczytany raz „Ilość”, a raz „llosc”."""
    bez_ogonkow = unicodedata.normalize("NFKD", _ZNAKI.sub("", nazwa).casefold())
    return "".join(z for z in bez_ogonkow if z.isalnum() or z in "|!%").translate(_PODOBNE)


def _nazwy(naglowek: list[list[str]]) -> list[str]:
    return [" ".join(dict.fromkeys(t for t in kolumna if t)) for kolumna in zip(*naglowek, strict=True)]


def _rozdziel_daty(kolumny: list[str], dane: list[list[str]]) -> None:
    """Dwie daty jedna pod drugą („Data operacji” i „Data waluty”) to dwie kolumny."""
    for k in reversed(range(len(kolumny))):
        pary = [w[k].split() for w in dane if w[k]]
        if not pary or sum(len(p) == 2 and all(map(dzien, p)) for p in pary) < 0.8 * len(pary):
            continue
        slowa = kolumny[k].replace(" / ", " ").split()
        pol = next((i for i in range(1, len(slowa)) if slowa[i].casefold() == slowa[0].casefold()), len(slowa))
        kolumny[k : k + 1] = [" ".join(slowa[:pol]), " ".join(slowa[pol:]) or f"{' '.join(slowa)} (2)".strip()]
        for w in dane:
            p = w[k].split()
            w[k : k + 1] = p if len(p) == 2 and all(map(dzien, p)) else [w[k], ""]


def _zloz(wiersze: list[list[str]], strony: list[int]) -> Tabela | None:
    wiersze = [w for w in wiersze if any(w)]
    tytul = []
    while wiersze and sum(bool(t) for t in wiersze[0]) == 1 and len(wiersze[0]) > 1 and not _dana("".join(wiersze[0])):
        if len(wiersze) > 1 and sum(bool(t) for t in wiersze[1]) == 1 and len(tytul) > 2:
            break
        tytul.append("".join(wiersze.pop(0)))
    if len(wiersze) < 2:
        return None
    ile = 0
    while ile < min(4, len(wiersze) - 1) and not any(map(_dana, wiersze[ile])):
        ile += 1
    if ile and not any(any(map(_dana, w)) for w in wiersze):  # same teksty: nagłówek to pierwszy wiersz
        ile = int(all(t and len(t) <= 60 and not re.match(r"[\d•▪‣*–-]", t) for t in wiersze[0]))
    elif not ile and _lata(wiersze[0]):
        ile = 1
    elif (
        ile > 1
    ):  # drugi wiersz bez liczb należy do nagłówka, gdy pierwszy ma puste pola albo nazwę nad kilkoma kolumnami
        nazwy = [_nazwy(wiersze[:i]) for i in range(1, ile + 1)]
        pelne = [i for i, n in enumerate(nazwy, 1) if all(n)]
        ile = next((i for i in pelne if len(set(nazwy[i - 1])) == len(nazwy[i - 1])), pelne[0] if pelne else ile)
    kolumny = _nazwy(wiersze[:ile]) if ile else [""] * len(wiersze[0])
    dane = wiersze[ile:]
    if not ile and tytul and any(w[0] and not any(w[1:]) for w in dane):  # „Włosy”, a niżej „Paznokcie”: to działy
        dane.insert(0, [tytul.pop(), *[""] * (len(kolumny) - 1)])
    if dane and ile and _numeracja(dane[0]):
        dane = dane[1:]
    naglowek = [_klucz(k) for k in kolumny]
    if ile:  # nagłówek powtórzony na następnej stronie
        dane = [w for w in dane if [_klucz(t) for t in w] != naglowek]
    _rozdziel_daty(kolumny, dane)
    zostaja = [k for k in range(len(kolumny)) if kolumny[k] or any(w[k] for w in dane)]
    if len(zostaja) < 2 or not dane:
        return None
    return Tabela(
        [kolumny[k] or f"Kolumna {i}" for i, k in enumerate(zostaja, 1)],
        [[w[k] for k in zostaja] for w in dane],
        strony,
        skrot(" ".join(tytul), 120),
        not ile,
    )


# --- tabela z linii -----------------------------------------------------------------------------------------------------


def _z_siatki(s: _Siatka, linie: list[_Linia]) -> list[list[str]]:
    ile_k, ile_w = len(s.xs) - 1, len(s.ys) - 1
    kolumny = list(itertools.pairwise(s.xs))

    def pion(k: int, y: float) -> bool:
        return any(abs(x - s.xs[k]) <= 3.5 and a - 2 <= y <= b + 2 for x, a, b in s.pionowe)

    def poziom(w: int, k: int) -> bool:
        x = sum(kolumny[k]) / 2
        return any(abs(y - s.ys[w]) <= 3.5 and a - 2 <= x <= b + 2 for y, a, b in s.poziome)

    pasy: list[list[_Rzad]] = [[] for _ in range(ile_w)]
    for linia in linie:
        y = linia.y - 0.3 * linia.pismo
        granice = [0, *(k for k in range(1, ile_k) if pion(k, y)), ile_k]
        szerokie = [(s.xs[a], s.xs[b]) for a, b in itertools.pairwise(granice)]
        teksty: dict[int, list[str]] = defaultdict(list)
        boki: dict[int, tuple[float, float]] = {}
        for sl in linia.slowa:
            g = _ktory([a for a, _ in szerokie] + [szerokie[-1][1]], (sl.lewo + sl.prawo) / 2)
            k = granice[g]
            if granice[g + 1] - k > 1:  # pole przez kilka kolumn albo wiersz bez pionowych linii
                w_srodku = _ktory(s.xs, (sl.lewo + sl.prawo) / 2)
                wolne = [
                    i
                    for i in range(k, w_srodku + 1)
                    if i == k or not any(x.lewo < s.xs[i] - 1 < x.prawo - 1 for x in linia.slowa)
                ]
                if len(linia.pola()) > 1:
                    k = max(wolne)
            teksty[k].append(sl.tekst)
            a, b = boki.get(k, (sl.lewo, sl.prawo))
            boki[k] = min(a, sl.lewo), max(b, sl.prawo)
        if teksty:
            pasy[_ktory(s.ys, y)].append((linia, {k: " ".join(t) for k, t in sorted(teksty.items())}, boki))

    wynik: list[list[str]] = []
    zlane = {(w, k) for w in range(1, ile_w) for k in range(ile_k) if not poziom(w, k)}
    for w, pas in enumerate(pasy):
        # linie poziome bywają tylko pod nagłówkiem i na końcu: wtedy wiersze rozpoznaje się po liczbach
        if len(pas) > 2 and _liczbowe(pas) and sum(_kotwice(pas)) > 2:
            wynik += [_sklej(x, ile_k) for x in _na_wiersze(pas, kolumny, [])]
            continue
        wiersz = _sklej(pas, ile_k)
        for k in range(ile_k):  # komórka scalona w pionie: tekst stoi w jej środku, a należy do wszystkich wierszy
            if (w, k) not in zlane:
                continue
            nad = wynik[-1][k] if wynik else ""
            if wiersz[k] and wynik:
                od = w
                while (od, k) in zlane and od > 0:
                    od -= 1
                for wyzej in wynik[len(wynik) - (w - od) :]:
                    if not _dana(wiersz[k]):
                        wyzej[k] = " ".join(x for x in (wyzej[k], wiersz[k]) if x)
                if nad and not _dana(wiersz[k]):
                    wiersz[k] = f"{nad} {wiersz[k]}"
            elif nad and not _dana(nad):
                wiersz[k] = nad
        wynik.append(wiersz)
    # napis nad kilkoma kolumnami nagłówka należy do każdej z nich
    for w in range(min(2, len(wynik) - 1, ile_w - 1)):
        if len(wynik) != ile_w or any(map(_dana, wynik[w])) or sum(bool(t) for t in wynik[w]) < 2:
            break
        y = (s.ys[w] + s.ys[w + 1]) / 2
        for k in range(1, ile_k):
            if not wynik[w][k] and not pion(k, y) and wynik[w + 1][k] and not any(map(_dana, wynik[w + 1])):
                wynik[w][k] = wynik[w][k - 1]
    return wynik


# --- tabela bez linii ---------------------------------------------------------------------------------------------------


def _pasy(linie: list[_Linia]) -> list[tuple[float, float]]:
    """Kolumny: miejsca, w których stoi tekst, rozdzielone pasami pustymi we wszystkich wierszach."""
    dane = [x for x in linie if len(x.pola()) > 1 and any(_dana(" ".join(s.tekst for s in p)) for p in x.pola())]
    # Suma bywa większym pismem i wychodzi poza swoją kolumnę.
    bez_sum = [x for x in dane if not RAZEM.match(" ".join(s.tekst for s in x.pola()[0]))]
    dane = bez_sum if len(bez_sum) >= 3 else dane
    if len(dane) < 3:
        dane = [x for x in linie if len(x.pola()) > 1]
    if not dane:
        return []
    pismo = statistics.median(x.pismo for x in dane)
    znaki = [(s.prawo - s.lewo) / len(s.tekst) for x in dane for s in x.slowa if len(s.tekst) > 3]
    rowne = len(znaki) > 5 and statistics.pstdev(znaki) < 0.03 * statistics.mean(znaki)  # pismo maszynowe
    przerwa = pismo * (0.9 if rowne or len(dane) < 5 else 0.6 if len(dane) < 12 else 0.42)
    wolno = len(dane) // 25  # tyle wierszy może mieć tekst dłuższy niż kolumna
    zdarzenia = Counter()
    for x in dane:
        for s in x.slowa:
            zdarzenia[round(s.lewo, 1)] += 1
            zdarzenia[round(s.prawo, 1)] -= 1
    kolumny: list[list[float]] = []
    stan, od = 0, None
    for miejsce in sorted(zdarzenia):
        przed, stan = stan, stan + zdarzenia[miejsce]
        if przed <= wolno < stan:
            if kolumny and miejsce - kolumny[-1][1] < przerwa:
                od = kolumny.pop()[0]
            else:
                od = miejsce
        elif przed > wolno >= stan and od is not None:
            kolumny.append([od, miejsce])
            od = None
    return [(a, b) for a, b in kolumny]


def _tytul(linia: _Linia, pod: _Linia) -> str:
    """Tytuł tabeli: krótki napis większym pismem niż ona albo zakończony dwukropkiem."""
    t = linia.tekst
    dobry = len(linia.pola()) == 1 and len(t) <= 70 and (linia.pismo > 1.05 * pod.pismo or t.endswith(":"))
    return t.strip(" :") if dobry else ""


def _boki(linia: _Linia) -> set[tuple[str, int]]:
    return {x for p in linia.pola() for x in (("l", round(p[0].lewo / 4)), ("p", round(p[-1].prawo / 4)))}


def _pasuje(linia: _Linia, blok: list[_Linia]) -> bool:
    nowe = {(k, v + d) for k, v in _boki(linia) for d in (-1, 0, 1)}
    return any(nowe & _boki(x) for x in [x for x in blok if len(x.pola()) > 1][-6:])


def _luzno(x: _Linia, blok: list[_Linia], czekaja: list[_Linia]) -> bool:
    """Tabela z dużym odstępem między wierszami: ten sam układ pól i podobny odstęp jak wyżej."""
    y = blok[-1].y
    if czekaja or x.strona != blok[-1].strona or x.y - y > 9 * x.pismo or len(x.pola()) < 2:
        return False
    if len(blok) > 1 and len(blok[-2].pola()) > 1 and x.y - y > 1.6 * (y - blok[-2].y):
        return False
    nad = [(p[0].lewo, p[-1].prawo) for p in blok[-1].pola()]
    moje = [(p[0].lewo, p[-1].prawo) for p in x.pola()]
    wspolne = sum(any(abs(a - c) < 2.5 or abs(b - d) < 2.5 for c, d in nad) for a, b in moje)
    return wspolne >= max(2, 0.6 * min(len(nad), len(moje)))


def _bloki(linie: list[_Linia]) -> list[list[_Linia]]:
    """Kawałki strony, w których linie dzielą się na pola pod sobą."""
    bloki: list[list[_Linia]] = []
    blok: list[_Linia] = []
    czekaja: list[_Linia] = []
    przed: _Linia | None = None  # napis tuż nad tabelą: tytuł albo pierwszy dział

    def zamknij() -> None:
        nonlocal blok, czekaja
        if blok:
            starty = {round(p[0].lewo / 4) for x in blok for p in x.pola()[1:]}
            for x in czekaja:  # dalszy ciąg tekstu w ostatnim wierszu
                if (
                    x.y - blok[-1].y > 1.5 * x.pismo
                    or not {round(x.slowa[0].lewo / 4) + d for d in (-1, 0, 1)} & starty
                ):
                    break
                blok.append(x)
            bloki.append(blok)
        blok, czekaja = [], []

    for x in linie:
        nad = (czekaja or blok or [x])[-1]
        daleko = x.strona == nad.strona and x.y - nad.y > 4 * max(x.pismo, nad.pismo) or x.strona > nad.strona + 1
        if blok and daleko and not _luzno(x, blok, czekaja):
            przed = czekaja[-1] if czekaja else None
            zamknij()
        if len(x.pola()) > 1:
            if blok and not _pasuje(x, blok):
                przed = czekaja[-1] if czekaja else None
                zamknij()
            if not blok and przed is not None:
                blisko = x.strona == przed.strona and x.y - przed.y <= 4 * max(x.pismo, przed.pismo)
                blok = [przed] if blisko and abs(x.slowa[0].lewo - przed.slowa[0].lewo) < 4 else []
            blok += [*czekaja, x]
            czekaja, przed = [], None
        elif blok:
            czekaja.append(x)
            if len(czekaja) > 6:
                przed = x
                zamknij()
        else:
            przed = x
    zamknij()
    return bloki


def _bez_linii(blok: list[_Linia], ciecia: list[float], glebokosc: int = 0) -> list[tuple[Tabela, list[float], bool]]:
    """Tabele z bloku: tabela, miejsca jej kolumn i czy jest za mała, żeby stać sama."""
    kolumny = _pasy(blok)
    if len(kolumny) < 2:
        return []
    # Zdanie przez całą szerokość to tekst między tabelami; dwa takie pod rząd dzielą blok.
    przez = [
        len(x.pola()) == 1 and sum(x.slowa[0].lewo < b and x.slowa[-1].prawo > a for a, b in kolumny) > 1 for x in blok
    ]
    for i in range(1, len(blok)):
        if przez[i] and przez[i - 1] and glebokosc < 20:
            return _bez_linii(blok[: i - 1], ciecia, glebokosc + 1) + _bez_linii(blok[i + 1 :], ciecia, glebokosc + 1)
    rzedy = [_w_kolumnach(x, kolumny) for x in blok]
    kol = _liczbowe(rzedy)
    pierwsza = next((i for i, (_, t, _) in enumerate(rzedy) if any(k in kol and _dana(x) for k, x in t.items())), 0)
    if not kol:
        pierwsza = next(i for i, x in enumerate(blok) if len(x.pola()) > 1) + 1
    # Zawinięty tekst pierwszego wiersza bywa nad jego liczbami: stoi bliżej nich niż nagłówka.
    while (
        kol
        and pierwsza > 1
        and len(blok[pierwsza - 1].pola()) == 1
        and blok[pierwsza].y - blok[pierwsza - 1].y < 0.8 * (blok[pierwsza - 1].y - blok[pierwsza - 2].y)
    ):
        pierwsza -= 1
    od = next((i for i in range(pierwsza) if len(blok[i].pola()) > 1), None)
    tytul = ""
    if od is None:  # nad liczbami nie ma nagłówka: napis nad pierwszym wierszem to dział albo tytuł
        naglowek, pierwsza = [], 0
    else:
        tytul = _tytul(blok[od - 1], blok[-1]) if od else ""
        # „Materiały” pod gotowym nagłówkiem, dalej niż następna linia tego samego napisu: pierwszy dział, nie nagłówek.
        ostatnia = blok[pierwsza - 1]
        if (
            pierwsza - 1 > od
            and len(ostatnia.pola()) == 1
            and min(rzedy[pierwsza - 1][1]) == 0
            and ostatnia.y - blok[pierwsza - 2].y > 1.7 * ostatnia.pismo
        ):
            pierwsza -= 1
        naglowek = [
            _w_kolumnach(x, kolumny, naglowek=len(x.pola()) > 1) for x in blok[max(od, pierwsza - 4) : pierwsza]
        ]
    dane = _na_wiersze(rzedy[pierwsza:], kolumny, ciecia)
    if len(kolumny) == 2 and not kol:
        return []
    pelne = sum(len({k for _, t, _ in w for k in t}) > 1 for w in dane)
    wiersze = [_sklej(x, len(kolumny)) for x in dane]
    if naglowek:
        wiersze.insert(0, _sklej(naglowek, len(kolumny)))
    strony = sorted({x.strona + 1 for x in blok})
    miejsca = [kolumny[0][0], *(b for _, b in kolumny[1:])]
    malo = pelne < (2 if naglowek and kol and len(kolumny) > 3 else 3)
    if malo and (naglowek or not kol):
        return []
    if malo:  # mały kawałek czeka na tabelę, do której należy; napis nad nim to dział
        dzial = wiersze.pop(0)[0] if len(wiersze) > 1 and wiersze[0][0] and not any(wiersze[0][1:]) else ""
        t = Tabela([f"Kolumna {i + 1}" for i in range(len(kolumny))], wiersze, strony, dzial, True)
    else:
        t = _zloz(wiersze, strony)
    if t is None:
        return []
    t.tytul = t.tytul or tytul
    return [(t, miejsca, malo)]


# --- plik ---------------------------------------------------------------------------------------------------------------


def _bez_powtorek(linie: list[_Linia], wysokosci: dict[int, float]) -> list[_Linia]:
    """Bez numerów stron i napisów powtarzanych na brzegu każdej strony; nagłówek tabeli zostaje raz."""
    widziane: Counter[tuple[str, int]] = Counter()
    wynik = []
    for x in linie:
        y = x.y - x.strona * _STRONA
        klucz = x.tekst.casefold(), round(y / 6)
        brzeg = y < 0.2 * wysokosci[x.strona] or y > 0.9 * wysokosci[x.strona]
        litery = re.search(r"[^\W\d]{3}", x.tekst)
        powtorka = litery and any((klucz[0], klucz[1] + d) in widziane for d in (-1, 0, 1))
        widziane[klucz] += 1
        if brzeg and (powtorka or (y > 0.9 * wysokosci[x.strona] and _NR_STRONY.fullmatch(x.tekst))):
            continue
        wynik.append(x)
    return wynik


def _polacz(tabele: list[tuple[Tabela, list[float], bool]]) -> list[Tabela]:
    """Tabela, która idzie dalej na następnej stronie albo pod nazwą działu, jest jedną tabelą."""
    wynik: list[tuple[Tabela, list[float]]] = []
    for t, xs, malo in tabele:
        if wynik:
            p, pxs = wynik[-1]
            ten_sam = [_klucz(k) for k in p.kolumny] == [_klucz(k) for k in t.kolumny] and not t.bez_naglowka
            obok = 0 <= t.strony[0] - p.strony[-1] <= 1
            miejsca = len(xs) == len(pxs) > 0 and all(abs(a - b) < 8 for a, b in zip(xs, pxs, strict=True))
            dalej = miejsca and (t.bez_naglowka or t.strony[0] > p.strony[-1])
            if len(t.kolumny) == len(p.kolumny) and obok and (ten_sam or dalej):
                puste = [""] * (len(t.kolumny) - 1)
                if not ten_sam and not t.bez_naglowka:  # to nie nagłówek, tylko zwykły wiersz bez liczb
                    p.wiersze.append(t.kolumny)
                elif t.bez_naglowka and t.tytul:  # dział pod działem
                    if p.bez_naglowka and p.tytul and p.wiersze[0][1:] != puste:
                        p.wiersze.insert(0, [p.tytul, *puste])
                        p.tytul = ""
                    p.wiersze.append([t.tytul, *puste])
                p.wiersze += t.wiersze
                p.strony = sorted({*p.strony, *t.strony})
                continue
            if (
                len(t.kolumny) == 2 < len(p.kolumny)
                and t.bez_naglowka
                and obok
                and len(t.wiersze) <= 8
                and abs(xs[-1] - pxs[-1]) < 12
                and all(liczba(w[1]) is not None for w in t.wiersze)
            ):
                p.pod_spodem += [(w[0], w[1]) for w in t.wiersze]
                continue
        if not malo:
            wynik.append((t, xs))
    return [t for t, _ in wynik]


def _slowa_skanu(s: tekst_skanu.Strona, znaki: list[str]) -> list[_Linia]:
    """Odczytana strona jako linie takie jak z PDF-a, z niepewnymi słowami oznaczonymi numerem opisu w `znaki`."""
    y0, linie = (s.nr - 1) * _STRONA, []
    for linia in s.linie:
        slowa = []
        for x in linia:
            tekst = x.tekst
            if x.watpliwe >= 0:
                inne = s.watpliwe[x.watpliwe][1]
                znaki.append(f"strona {s.nr}: " + (f"może też być „{inne}”" if inne else "widać słabo"))
                tekst += chr(_ZNAK + len(znaki) - 1)
            slowa.append(_Slowo(x.lewo, x.prawo, tekst))
        if slowa:
            y, pismo = (statistics.median(v) for v in zip(*((x.y, x.pismo) for x in linia), strict=True))
            linie.append(_Linia(y0 + y, pismo, sorted(slowa, key=lambda w: w.lewo)))
    return linie


def _kreski_skanu(s: tekst_skanu.Strona) -> _Kreski:
    y0 = (s.nr - 1) * _STRONA
    return _Kreski([(y0 + y, a, b) for y, a, b in s.poziome], [(x, y0 + a, y0 + b) for x, a, b in s.pionowe])


def _oznacz(tabele: list[Tabela], znaki: list[str]) -> None:
    """Zdejmuje znaki niepewnych słów i zapisuje, w której komórce stały."""

    def czysty(t: Tabela, gdzie: tuple[int, int] | None, tekst: str) -> str:
        if gdzie and (nr := [ord(z) - _ZNAK for z in _ZNAKI.findall(tekst)]):
            t.niepewne[gdzie] = "; ".join(dict.fromkeys(znaki[i] for i in nr))
        return _ZNAKI.sub("", tekst)

    for t in tabele:
        t.tytul = czysty(t, None, t.tytul)
        t.kolumny = [czysty(t, (-1, k), x) for k, x in enumerate(t.kolumny)]
        t.wiersze = [[czysty(t, (i, k), x) for k, x in enumerate(w)] for i, w in enumerate(t.wiersze)]
        t.pod_spodem = [(czysty(t, None, a), czysty(t, (POD + i, 1), b)) for i, (a, b) in enumerate(t.pod_spodem)]


def _ze_skanu(o: Odczyt, plik: Path, numery: list[int] | None, znaki: list[str]) -> list[tekst_skanu.Strona]:
    """Strony odczytane z obrazu; reszta zostaje w `o.skany` (nie da się) albo w `o.dalej` (zabrakło czasu)."""
    if numery == [] or not tekst_skanu.mozna():
        o.skany = numery or []
        return []
    strony, brak = [], False
    try:
        for s in tekst_skanu.strony(plik, numery, time.monotonic() + CZAS_SKANU_S):
            strony.append(s)
    except tekst_skanu.BladOdczytu:
        brak = True
    o.ze_skanu = [s.nr for s in strony]
    reszta = [n for n in numery or [1] if n not in o.ze_skanu]
    o.skany, o.dalej = (reszta, []) if brak else ([], reszta)
    o.watpliwe = tekst_skanu.do_sprawdzenia(strony)
    return strony


def _ze_zdjecia(plik: Path) -> Odczyt:
    o, znaki = Odczyt([], stron=1), []
    linie: list[_Linia] = []
    kreski: list[_Kreski] = []
    for s in _ze_skanu(o, plik, None, znaki):
        linie += _slowa_skanu(s, znaki)
        kreski.append(_kreski_skanu(s))
    o.tabele = _uloz(linie, kreski, {0: max((x.y for x in linie), default=0) + 20})
    if not o.ze_skanu:
        o.skany = [1]
    _oznacz(o.tabele, znaki)
    return o


def _z_pdf(plik: Path, strony: str) -> Odczyt:
    import pypdfium2 as pdfium

    linie: list[_Linia] = []
    kreski: list[_Kreski] = []
    wysokosci: dict[int, float] = {}
    with podglad_plikow._PDFIUM:
        dok = podglad_plikow._otworz_pdf(plik)
        try:
            ile = len(dok)
            numery = sorted(set(strony_pdf.numery(strony, ile, plik.name)))
            if len(numery) > MAX_STRON:
                raise BladPamieci(
                    f"„{plik.name}” ma {len(numery)} stron, a naraz czytam tabele z {MAX_STRON}. Podaj strony, np. "
                    f"1-{MAX_STRON}, a resztę następnym wywołaniem"
                )
            for nr in numery:
                try:
                    li, kr = _strona(dok[nr], nr)
                    wysokosci[nr] = max(dok[nr].get_size())
                except pdfium.PdfiumError as e:
                    raise BladPamieci(f"„{plik.name}”: strona {nr + 1} jest uszkodzona i się nie otwiera") from e
                linie += li
                kreski.append(kr)
        finally:
            dok.close()
    teksty = {nr: "" for nr in numery}
    for x in linie:
        teksty[x.strona] += x.tekst
    o, znaki = Odczyt([], stron=ile), []
    do_odczytu, warstwa = tresc_pdf.strony_obrazu(plik, {nr + 1: t for nr, t in teksty.items()})
    for s in _ze_skanu(o, plik, do_odczytu, znaki):
        # dopisek skanera jest też na obrazie, więc strona idzie w całości z odczytu
        linie = [x for x in linie if x.strona != s.nr - 1] + _slowa_skanu(s, znaki)
        kreski.append(_kreski_skanu(s))
        wysokosci[s.nr - 1] = s.wysokosc
    o.z_programu = [n for n in warstwa if n not in o.ze_skanu and n not in o.dalej]
    o.skany = [n for n in o.skany if n not in warstwa]
    linie = [x for x in linie if x.strona + 1 not in o.dalej]  # za chwilę będzie z niej lepszy odczyt
    linie.sort(key=lambda x: x.y)
    o.tabele = _uloz(linie, kreski, wysokosci)
    _oznacz(o.tabele, znaki)
    return o


def _uloz(linie: list[_Linia], kreski: list[_Kreski], wysokosci: dict[int, float]) -> list[Tabela]:
    """Linie pisma i narysowane linie ze wszystkich stron złożone w tabele."""
    for x in linie:
        wysokosci[x.strona] = max(wysokosci[x.strona], x.y - x.strona * _STRONA + 20)
    gotowe: list[tuple[float, Tabela, list[float], bool]] = []
    ciecia: list[float] = []
    uzyte: set[int] = set()
    for kr in kreski:
        w_siatkach = []
        for s in _siatki(kr):
            srodki = [x for x in linie if id(x) not in uzyte and s.ys[0] - 2 <= x.y - 0.3 * x.pismo <= s.ys[-1] + 2]
            moje = []
            for x in srodki:  # obok tabeli może stać inny tekst
                slowa = [w for w in x.slowa if s.xs[0] - 3 <= (w.lewo + w.prawo) / 2 <= s.xs[-1] + 3]
                if slowa:
                    moje.append((x, _Linia(x.y, x.pismo, slowa)))
            wiersze = _z_siatki(s, [m for _, m in moje])
            t = _zloz(wiersze, [int(s.ys[0] // _STRONA) + 1])
            if t is None:
                continue
            for x, m in moje:
                zostaje = [w for w in x.slowa if w not in m.slowa]
                if zostaje:
                    x.slowa = zostaje
                else:
                    uzyte.add(id(x))
            w_siatkach.append(s)
            nad = max(
                (x for x in linie if 0 < s.ys[0] - x.y < 2.5 * x.pismo and id(x) not in uzyte),
                key=lambda x: x.y,
                default=None,
            )
            t.tytul = t.tytul or (_tytul(nad, moje[-1][1]) if nad else "")
            gotowe.append((s.ys[0], t, s.xs, False))
        ciecia += [
            y
            for y, a, b in _zlacz(kr.poziome)
            if b - a > 100 and not any(s.ma_linie((a + b) / 2, y) for s in w_siatkach)
        ]
    reszta = _bez_powtorek([x for x in linie if id(x) not in uzyte], wysokosci)
    brzegi = sorted(y for y, *_ in gotowe)
    for blok in _bloki(reszta):
        # tabela z liniami między dwoma kawałkami tekstu dzieli je
        for _, czesc in itertools.groupby(blok, key=lambda x: sum(b < x.y for b in brzegi)):
            kawalek = list(czesc)
            gotowe += [(kawalek[0].y + i, *t) for i, t in enumerate(_bez_linii(kawalek, ciecia))]
    gotowe.sort(key=lambda x: x[0])
    return _polacz([x[1:] for x in gotowe])


def _z_worda(plik: Path) -> Odczyt:
    from docx import Document
    from docx.table import Table

    try:
        d = Document(str(plik))
    except Exception as e:  # noqa: BLE001 - uszkodzony plik z zewnątrz: różne wyjątki bibliotek
        raise BladPamieci(f"„{plik.name}” się nie otwiera: jest uszkodzony albo ma hasło") from e
    tabele, tytul = [], ""
    for blok in d.iter_inner_content():
        if not isinstance(blok, Table):
            tytul = blok.text.strip() or tytul
            continue
        wiersze, poprzednie = [], {}
        for w in blok.rows:
            wiersz, uzyte = [], set()
            for k, c in enumerate(w.cells):
                t = " ".join(c.text.split())
                # komórka scalona w pionie wraca w każdym wierszu, w poziomie w każdej kolumnie: liczba idzie raz
                pierwszy_raz = c._tc not in uzyte and (poprzednie.get(k) is not c._tc or not _dana(t))
                wiersz.append(t if pierwszy_raz else "")
                uzyte.add(c._tc)
                poprzednie[k] = c._tc
            wiersze.append(wiersz)
        szer = max(map(len, wiersze), default=0)
        t = _zloz([w + [""] * (szer - len(w)) for w in wiersze], [])
        if t:
            t.tytul = t.tytul or skrot(tytul, 120)
            tabele.append(t)
        tytul = ""
    return Odczyt(tabele)


def czytaj(plik: Path, strony: str = "") -> Odczyt:
    """Tabele z pliku, w kolejności z dokumentu. Błąd mówi, co zrobić, gdy ich nie ma."""
    roz = rodzaje_plikow.rodzaj(plik)
    if roz not in CZYTANE:
        raise BladPamieci(f"tabele czytam z PDF-a, Worda (.docx) i zdjęcia, a „{plik.name}” nim nie jest")
    o = _z_pdf(plik, strony) if roz == ".pdf" else _z_worda(plik) if roz == ".docx" else _ze_zdjecia(plik)
    if o.tabele:
        return o
    if o.dalej:
        raise BladPamieci(f"„{plik.name}”: " + " ".join(skany(o)))
    if o.skany:
        nr = ", ".join(map(str, o.skany[:6]))
        raise BladPamieci(
            f"„{plik.name}”: strony {nr} to skan albo zdjęcie, z którego program nie wziął tekstu. Obejrzyj je "
            f"(plik_podglad ze strony=[{nr}]) i podaj odczytane wiersze w polu dane albo zrób z nich arkusz (xlsx_utworz), "
            "a sumy porównaj z dokumentem"
        )
    raise BladPamieci(
        f"w „{plik.name}” nie widzę tabeli. Przeczytaj go (plik_czytaj) i podaj w polu dane jego wiersze albo zrób z nich arkusz "
        "(xlsx_utworz)"
    )


# --- czy nic nie zginęło ------------------------------------------------------------------------------------------------


def _pl(x: Decimal) -> str:
    return f"{x:,.2f}".replace(",", "\u00a0").replace(".", ",")


def sprawdz(t: Tabela) -> tuple[list[str], list[str]]:
    """Sumy i salda z dokumentu porównane z wierszami: (co się zgadza, co nie)."""
    dobrze, zle = [], []
    sumy = [i for i, w in enumerate(t.wiersze) if _razem(w)]
    kolumny = {k: [liczba(w[k]) for w in t.wiersze] for k in range(len(t.kolumny))}
    for i in sumy:
        od = max((j + 1 for j in sumy if j < i), default=0)
        for k, x in kolumny.items():
            if x[i] is None or "%" in t.wiersze[i][k]:
                continue
            czesci = [v for j, v in enumerate(x[od:i], od) if v is not None]
            wszystko = [v for j, v in enumerate(x[:i]) if v is not None and j not in sumy]
            if not wszystko:
                continue
            opis = f"„{t.kolumny[k]}” ({next(p for p in t.wiersze[i] if p)}: {t.wiersze[i][k]})"
            if x[i] in (sum(czesci), sum(wszystko)):
                dobrze.append(opis)
            else:
                zle.append(f"{opis}, a z wierszy wychodzi {_pl(sum(wszystko, Decimal(0)))}")
    for podpis, wartosc in t.pod_spodem:
        if RAZEM.fullmatch(podpis.strip(" :")):
            razem = {
                sum((v for j, v in enumerate(x) if v is not None and j not in sumy), Decimal(0))
                for x in kolumny.values()
            }
            (dobrze if liczba(wartosc) in razem else zle).append(f"„{podpis}: {wartosc}” pod tabelą")
    zle += _saldo(t, kolumny, dobrze)
    return dobrze, zle


def _saldo(t: Tabela, kolumny: dict[int, list[Decimal | None]], dobrze: list[str]) -> list[str]:
    """Wyciąg z banku: saldo po każdym przelewie wynika z poprzedniego, więc brak wiersza od razu widać."""
    saldo = next((k for k, n in enumerate(t.kolumny) if re.match(r"(?i)saldo|balance", n)), None)
    if saldo is None:
        return []
    wiersze = [
        (kolumny[saldo][i], [kolumny[k][i] for k in kolumny if k != saldo and kolumny[k][i] is not None], i)
        for i in range(len(t.wiersze))
        if kolumny[saldo][i] is not None and not _razem(t.wiersze[i])
    ]
    if len(wiersze) < 3:
        return []
    zle: dict[bool, list[int]] = {}
    for od_najstarszych in (True, False):
        zle[od_najstarszych] = []
        for a, b in itertools.pairwise(wiersze):
            roznica = abs(b[0] - a[0])
            if roznica not in [abs(x) for x in (b if od_najstarszych else a)[1]]:
                zle[od_najstarszych].append(b[2] + 1)
    naj = min(zle.values(), key=len)
    if not naj:
        dobrze.append("saldo po każdym wierszu")
        return []
    if len(naj) * 4 > len(wiersze):  # to nie jest saldo narastające
        return []
    return [f"saldo nie wynika z poprzedniego wiersza w wierszach danych: {', '.join(map(str, naj[:10]))}"]


def uwagi(t: Tabela, o: Odczyt) -> list[str]:
    """Co powiedzieć, gdy tabela idzie prosto do liczenia albo porównania, bez oglądania jej po drodze."""
    zle = sprawdz(t)[1]
    wynik = (
        [f"Tabela z PDF-a nie zgadza się z sumą w dokumencie: {skrot('; '.join(zle), 400)}. Sprawdź to."] if zle else []
    )
    return wynik + skany(o)


def skany(o: Odczyt) -> list[str]:
    """Co powiedzieć o stronach, które są obrazem: skąd są liczby, co jest niepewne i czego tu nie ma."""
    wynik = []
    if o.ze_skanu:
        tekst = f"Strony {tresc_pdf.zakresy(o.ze_skanu)} to skan, wartości są odczytane z obrazu {tekst_skanu.gdzie()}."
        if o.watpliwe:
            ile = tresc_pdf.MAX_MIEJSC
            tekst += (
                f" Niepewne miejsca ({len(o.watpliwe)}): {'; '.join(o.watpliwe[:ile])}"
                + ("; i dalsze" if len(o.watpliwe) > ile else "")
                + ". Obejrzyj je w powiększeniu (plik_podglad, po jednej stronie), a czego nie widać na pewno, pokaż "
                "człowiekowi z numerem strony."
            )
        else:
            tekst += " Dwa odczyty każdej strony dały te same liczby."
        wynik.append(tekst)
    if o.z_programu:
        wynik.append(tresc_pdf.z_programu(o.z_programu))
    if o.dalej:
        wynik.append(
            f"Stron {tresc_pdf.zakresy(o.dalej)} jeszcze nie przeczytałem, bo to długi skan. Wywołaj to samo jeszcze raz: "
            "przeczytane strony pamiętam i pójdę dalej."
        )
    if o.skany:
        wynik.append(
            f"Strony {tresc_pdf.zakresy(o.skany)} to skan bez tekstu, więc ich tabel tu nie ma: obejrzyj je (plik_podglad) i "
            "dopisz wiersze."
        )
    return wynik


def nazwy(tabele: list[Tabela]) -> list[str]:
    """Nazwy tabel z pliku, do wyboru jak arkusz w Excelu."""
    wynik: list[str] = []
    for i, t in enumerate(tabele, 1):
        n = t.tytul or (f"Tabela {i} (strona {t.strony[0]})" if t.strony else f"Tabela {i}")
        wynik.append(f"{n} ({i})" if n in wynik else n)
    return wynik


# --- Excel --------------------------------------------------------------------------------------------------------------


@dataclass
class Karta:
    nazwa: str
    tabela: Tabela
    dobrze: list[str]
    zle: list[str]


def _typ(kolumna: list[str]) -> str:
    """Co jest w kolumnie: liczba, data albo tekst. Numery (konto, NIP, telefon, kod z zerem) zostają tekstem."""
    pelne = [t for t in kolumna if t and t not in ("-", "–", "—")]
    if not pelne:
        return "tekst"
    if sum(dzien(t) is not None for t in pelne) >= 0.8 * len(pelne):
        return "data"
    if any(re.match(r"0\d", t) and liczba(t) is None for t in pelne):
        return "tekst"
    cyfry = [re.sub(r"\s", "", t) for t in pelne]
    if all(re.fullmatch(r"\d{9,}", c) for c in cyfry):
        return "tekst"
    if any(len(re.sub(r"\D", "", c)) > 15 for c in cyfry):  # Excel pamięta 15 cyfr, resztę numeru by wyzerował
        return "tekst"
    return "liczba" if sum(liczba(t) is not None for t in pelne) >= 0.8 * len(pelne) else "tekst"


def _waluta(t: str) -> str:
    if m := _WALUTA.search(t):
        return m[1]
    return m[2] if (m := _WALUTA_PRZED.match(t)) else ""


def _rozne_waluty(kolumna: list[str]) -> bool:
    return len({w.casefold() for t in kolumna if liczba(t) is not None and (w := _waluta(t))}) > 1


def _format(kolumna: list[str]) -> str:
    pelne = [t for t in kolumna if liczba(t) is not None]
    if all(t.endswith("%") for t in pelne):
        return "0.##%" if any(re.search(r"[.,]\d", t) for t in pelne) else "0%"
    waluty = {m for t in pelne if (m := _waluta(t))}
    ulamki = [len(m[1]) for t in pelne if (m := re.search(r"[.,](\d{1,2}|\d{4,6})$", _WALUTA.sub("", t).strip()))]
    baza = "#,##0" + ("." + "0" * max(ulamki) if ulamki else "")
    if len(waluty) != 1:
        return baza
    znak = waluty.pop()
    return f'"{znak}"{baza}' if all(_WALUTA_PRZED.match(t) or not _waluta(t) for t in pelne) else f'{baza} "{znak}"'


def nazwa_karty(nazwa: str, zajete: set[str]) -> str:
    baza = re.sub(r"[\[\]:*?/\\]", " ", nazwa).strip(" '")[:31].strip() or "Tabela"
    n, nr = baza, 2
    while n.casefold() in zajete:
        n = f"{baza[:27].strip()} {nr}"
        nr += 1
    zajete.add(n.casefold())
    return n


def zloz_karty(odczyty: list[tuple[str, list[Tabela]]], en: bool = False) -> list[Karta]:
    """Tabele z tymi samymi kolumnami trafiają na jedną kartę, z kolumną „Plik”, gdy są z kilku plików. `en`: nazwy,
    które dopisuje program, po angielsku."""
    n_plik, n_razem, n_tabela, n_podsumowanie, n_kolumna = (
        ("File", "All files", "Table", "Summary", "Column")
        if en
        else ("Plik", "Razem z plików", "Tabela", "Podsumowanie", "Kolumna")
    )
    grupy: dict[tuple[str, ...], list[tuple[str, Tabela]]] = defaultdict(list)
    for i, (plik, tabele) in enumerate(odczyty):
        for j, t in enumerate(tabele):
            klucz = tuple(_klucz(k) for k in t.kolumny)
            grupy[klucz if not t.bez_naglowka else (*klucz, str(i), str(j))].append((plik, t))
    karty: list[Karta] = []
    zajete: set[str] = set()
    for grupa in grupy.values():
        dobrze, zle = [], []
        for plik, t in grupa:
            a, b = sprawdz(t)
            z = f"{plik}: " if len(odczyty) > 1 else ""
            dobrze += [z + x for x in a]
            zle += [z + x for x in b]
        pliki = list(dict.fromkeys(p for p, _ in grupa))
        t = grupa[0][1]
        pod_spodem = [(p, x) for p, x in grupa if x.pod_spodem]
        if len(grupa) > 1:
            obok = len(pliki) > 1  # kolumna „Plik” na początku
            niepewne: dict[tuple[int, int], str] = {}
            wiersze: list[list[str]] = []
            for p, x in grupa:
                for (i, k), opis_ in x.niepewne.items():
                    if i < POD:
                        niepewne[i + len(wiersze) if i >= 0 else i, k + obok] = f"{p}, {opis_}" if obok else opis_
                wiersze += [[p, *w] if obok else w for w in x.wiersze]
            strony = [] if obok else sorted({s for _, x in grupa for s in x.strony})
            t = Tabela([*[n_plik] * obok, *t.kolumny], wiersze, strony, "" if obok else t.tytul, niepewne=niepewne)
        jeden = len(pliki) == 1 and (len(odczyty) > 1 or len(grupy) == 1)
        nazwa = t.tytul or (
            Path(pliki[0]).stem if jeden else n_razem if len(pliki) > 1 else f"{n_tabela} {len(karty) + 1}"
        )
        if en and t.bez_naglowka:
            t.kolumny = [re.sub(r"^Kolumna (?=\d+$)", f"{n_kolumna} ", k) for k in t.kolumny]
        karty.append(Karta(nazwa_karty(nazwa, zajete), t, dobrze, zle))
        if len(grupa) > 1 and pod_spodem:  # sumy spod każdej faktury: jeden wiersz na plik
            podpisy = list(dict.fromkeys(a.strip(" :") for _, x in pod_spodem for a, _ in x.pod_spodem))
            razem = Tabela([n_plik, *podpisy], [])
            for i, (p, x) in enumerate(pod_spodem):
                razem.wiersze.append([p, *[""] * len(podpisy)])
                for j, (a, b) in reversed(list(enumerate(x.pod_spodem))):  # przy powtórce zostaje pierwsza
                    k = podpisy.index(a.strip(" :")) + 1
                    razem.wiersze[i][k] = b
                    razem.niepewne.pop((i, k), None)
                    if (POD + j, 1) in x.niepewne:
                        razem.niepewne[i, k] = f"{p}, {x.niepewne[POD + j, 1]}"
            karty.append(Karta(nazwa_karty(n_podsumowanie, zajete), razem, [], []))
    return karty


def _komentarz(opis_: str, en: bool) -> str:
    if en:
        for pl_, en_ in (("strona ", "page "), ("może też być", "could also be"), ("widać słabo", "hard to read")):
            opis_ = opis_.replace(pl_, en_)
    return f"{'Check with the scan' if en else 'Sprawdź ze skanem'}, {opis_}"


def zapisz(sciezka: Path, karty: list[Karta], en: bool = False) -> None:
    from xlsxwriter import Workbook
    from xlsxwriter.utility import xl_col_to_name

    sciezka.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook(str(sciezka), {"strings_to_formulas": False, "strings_to_urls": False})
    formaty: dict[tuple, Any] = {}

    def f(wzor: str, gruby: bool = False, zolty: bool = False, uklad: dict | None = None) -> Any:
        klucz = wzor, gruby, zolty, tuple((uklad or {}).items())
        if klucz not in formaty:
            formaty[klucz] = wb.add_format(
                {"num_format": wzor or "General", "bold": gruby, "valign": "top", "text_wrap": not wzor}
                | (uklad or {})
                | ({"bg_color": ZOLTY} if zolty else {})
            )
        return formaty[klucz]

    wyglad = {"bold": True, "text_wrap": True, "valign": "vcenter", "bg_color": "#EDEDED", "bottom": 1}
    for karta in karty:
        t = karta.tabela
        ws = wb.add_worksheet(karta.nazwa)
        razem = [_razem(w) for w in t.wiersze]
        sumy_na_koncu = sum(razem) == 1 and razem[-1]
        bez_sum = [[w[k] for w, r in zip(t.wiersze, razem, strict=True) if not r] for k in range(len(t.kolumny))]
        typy = [_typ(x) for x in bez_sum]
        uklady = uklad_kolumn.odstepy(
            [
                "center"
                if typ == "data" or (typ == "liczba" and uklad_kolumn.porzadkowa(x))
                else "right"
                if typ == "liczba"
                else ""
                for typ, x in zip(typy, bez_sum, strict=True)
            ]
        )
        szer: list[float] = []
        for k, nazwa in enumerate(t.kolumny):
            kolumna, typ, ulozenie = [w[k] for w in t.wiersze], typy[k], uklady[k]
            ws.write_string(0, k, nazwa, wb.add_format(wyglad | ulozenie))
            wzor = _format(kolumna) if typ == "liczba" else "dd.mm.yyyy" if typ == "data" else ""
            rozne = typ == "liczba" and _rozne_waluty(kolumna)  # wtedy każda kwota ma swoją walutę
            dodane = Decimal(0)
            for i, x in enumerate(kolumna):
                v = liczba(x) if typ == "liczba" else dzien(x) if typ == "data" else None
                zolty = (i, k) in t.niepewne
                if v is None:
                    if x or zolty:
                        ws.write_string(i + 1, k, x, f("", razem[i], zolty, {} if typ == "liczba" else ulozenie))
                elif isinstance(v, date):
                    ws.write_datetime(i + 1, k, v, f(wzor, razem[i], zolty, ulozenie))
                elif razem[i] and sumy_na_koncu and i and v == dodane:
                    kol = xl_col_to_name(k)
                    ws.write_formula(i + 1, k, f"=SUM({kol}2:{kol}{i + 1})", f(wzor, True, zolty, ulozenie), float(v))
                else:
                    ws.write_number(i + 1, k, float(v), f(_format([x]) if rozne else wzor, razem[i], zolty, ulozenie))
                    dodane += v
            szer.append(min(max(max(len(nazwa) * 0.7, *(len(x) for x in kolumna)) + 3, 9), 55))
        slowa = {
            k: uklad_kolumn.najdluzsze_slowo([t.kolumny[k], *x]) for k, x in enumerate(bez_sum) if typy[k] == "tekst"
        }
        for k, s in enumerate(uklad_kolumn.zmiesc(szer, slowa)):
            ws.set_column(k, k, s)
        for i, (podpis, x) in enumerate(
            t.pod_spodem, len(t.wiersze) + 2
        ):  # po pustym wierszu, więc filtr ich nie rusza
            ws.write_string(i, len(t.kolumny) - 2, podpis, f("", True))
            zolty = (POD + i - len(t.wiersze) - 2, 1) in t.niepewne
            if (v := liczba(x)) is None:
                ws.write_string(i, len(t.kolumny) - 1, x, f("", True, zolty))
            else:
                ws.write_number(i, len(t.kolumny) - 1, float(v), f(_format([x]), True, zolty))
        for (i, k), opis_ in t.niepewne.items():
            wiersz, kol_ = (i - POD + len(t.wiersze) + 2, len(t.kolumny) - 1) if i >= POD else (i + 1, k)
            ws.write_comment(wiersz, kol_, _komentarz(opis_, en), {"x_scale": 1.6, "y_scale": 0.7})
        ws.freeze_panes(1, 0)
        ws.autofilter(0, 0, len(t.wiersze) - sumy_na_koncu, len(t.kolumny) - 1)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0)
    wb.close()


def opis(karta: Karta, nr: int) -> str:
    """Co jest na karcie i czy zgadza się z dokumentem: do sprawdzenia przed oddaniem."""
    t = karta.tabela
    linie = [f"Karta {nr} „{karta.nazwa}”: {len(t.wiersze)} wierszy, kolumny: {' | '.join(t.kolumny)}"]
    if t.strony:
        linie[0] += f" (strony {t.strony[0]} do {t.strony[-1]})" if len(t.strony) > 1 else f" (strona {t.strony[0]})"
    linie.append(f"  pierwszy: {skrot(' | '.join(t.wiersze[0]), 300)}")
    if len(t.wiersze) > 1:
        linie.append(f"  ostatni: {skrot(' | '.join(t.wiersze[-1]), 300)}")
    if t.pod_spodem:
        linie.append(f"  pod tabelą: {'; '.join(f'{a}: {b}' for a, b in t.pod_spodem)}")
    if karta.dobrze:
        linie.append(f"  Zgadza się z dokumentem: {skrot('; '.join(karta.dobrze), 500)}.")
    if karta.zle:
        linie.append(f"  UWAGA, nie zgadza się: {skrot('; '.join(karta.zle), 700)}. Znajdź to miejsce w pliku.")
    if not karta.dobrze and not karta.zle:
        linie.append("  Dokument nie ma sumy ani salda do porównania: sprawdź pierwszy i ostatni wiersz z plikiem.")
    if t.niepewne:
        linie.append(f"  Komórki do sprawdzenia ze skanem: {len(t.niepewne)}, żółte, w komentarzu jest numer strony.")
    if t.bez_naglowka:
        linie.append("  Tabela w dokumencie nie ma nazw kolumn. Zrób ją jeszcze raz z nazwami w polu kolumny.")
    return "\n".join(linie)
