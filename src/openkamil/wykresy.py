"""Wykresy z podanych liczb: jeden opis danych, dwa wyniki. PNG do rozmowy (`png`) i wykres edytowalny w prezentacji
(prezentacje.py). Liczby pokazuje i liczy kod, a model dostaje sumy i skrajne wartości do przepisania (`fakty`).

Wykres powstaje w tym procesie (matplotlib bez okna, sam Figure bez pyplot), więc działa też tam, gdzie nie ma
piaskownicy komputera Kamila. Nietypowe wykresy Kamil dalej rysuje sam programem w kod_uruchom.
"""

from __future__ import annotations

import io
import textwrap
import threading
from dataclasses import dataclass
from pathlib import Path

from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci

SLUPKI, POZIOME, SKUMULOWANE, LINIA, OBSZAR, KOLO, PUNKTY = (
    "slupki",
    "slupki_poziome",
    "slupki_skumulowane",
    "linia",
    "obszar",
    "kolo",
    "punkty",
)
TYPY = (SLUPKI, POZIOME, SKUMULOWANE, LINIA, OBSZAR, KOLO, PUNKTY)
# Kolejne kolory serii: czytelne obok siebie także przy zaburzeniach widzenia barw i w druku.
PALETA = ("2F5BEA", "F28E2B", "2CA58D", "8E5BD6", "D9485F", "6B7A90", "C9A227", "3BA3D0")
SZARY = "C3CAD6"
MAX_KATEGORII, MAX_SERII, MAX_KOLO = 60, 8, 7
WALUTY = ("zł", "PLN", "€", "EUR", "$", "USD", "£", "GBP")  # kwoty: pełne albo z groszami, nigdy „15 250,2 zł”
ETYKIETY_DO = 14  # przy tylu słupkach albo punktach jednej serii liczby stoją na wykresie zamiast na osi

SCHEMAT_DANYCH = {
    "typ": {
        "type": "string",
        "enum": list(TYPY),
        "description": "slupki: porównanie; slupki_poziome: ranking i długie nazwy; slupki_skumulowane: z czego składa się "
        "suma; linia albo obszar: zmiana w czasie; kolo: udziały, do 7 części; punkty: zależność dwóch liczb",
    },
    "kategorie": {
        "type": "array",
        "items": {"type": "string"},
        "description": "podpisy osi, np. miesiące albo klienci; przy typie punkty: wartości x",
    },
    "serie": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "nazwa": {"type": "string", "description": "co to za liczby, np. „Sprzedaż 2026”"},
                "wartosci": {
                    "type": "array",
                    "items": {"type": ["number", "null"]},
                    "description": "tyle liczb, ile kategorii; null: brak danych",
                },
            },
            "required": ["nazwa", "wartosci"],
        },
    },
    "jednostka": {"type": "string", "description": "np. zł, %, szt."},
    "wyroznij": {"type": "string", "description": "jedna kategoria w kolorze, reszta szara (przy jednej serii)"},
}


@dataclass(frozen=True)
class Seria:
    nazwa: str
    wartosci: tuple[float | None, ...]


@dataclass(frozen=True)
class Dane:
    typ: str
    kategorie: tuple[str, ...]
    serie: tuple[Seria, ...]
    jednostka: str = ""
    wyroznij: str = ""

    @property
    def x(self) -> list[float]:
        return [_liczba(k, "kategorie (x)") for k in self.kategorie]

    @property
    def po_przecinku(self) -> int:
        """Najmniej miejsc po przecinku, które oddają podane liczby (najwyżej 2)."""
        w = [v for s in self.serie for v in s.wartosci if v is not None]
        if self.jednostka in WALUTY:
            return 0 if all(abs(v - round(v)) < 1e-9 for v in w) else 2
        return next((n for n in (0, 1) if all(abs(v - round(v, n)) < 1e-9 for v in w)), 2)


def _liczba(v: object, gdzie: str) -> float:
    try:
        return float(pl.kwota(v))
    except (BladPamieci, ArithmeticError, ValueError, TypeError):
        raise BladPamieci(f"{gdzie}: „{v}” to nie liczba (podaj np. 1525.20 albo null, gdy brak danych)") from None


def dane(a: object) -> Dane:
    if not isinstance(a, dict):
        raise BladPamieci("wykres: podaj typ, kategorie i serie")
    typ = str(a.get("typ") or "").strip()
    if typ not in TYPY:
        raise BladPamieci(f"typ wykresu: jeden z {', '.join(TYPY)}")
    kategorie = tuple(" ".join(str(k).split())[:80] for k in a.get("kategorie") or [])
    if not 1 <= len(kategorie) <= MAX_KATEGORII:
        raise BladPamieci(
            f"kategorie: od 1 do {MAX_KATEGORII}, jest {len(kategorie)}. Dłuższy okres zsumuj (np. dni w tygodnie), "
            "a w rankingu zostaw największe i dodaj „Pozostałe”"
        )
    serie = []
    for s in a.get("serie") or []:
        if not isinstance(s, dict):
            raise BladPamieci("serie: lista obiektów z polami nazwa i wartosci")
        nazwa = " ".join(str(s.get("nazwa") or "").split())[:80]
        w = tuple(None if v is None or v == "" else _liczba(v, f"seria „{nazwa}”") for v in s.get("wartosci") or [])
        if len(w) != len(kategorie):
            raise BladPamieci(f"seria „{nazwa}” ma {len(w)} wartości, a kategorii jest {len(kategorie)}")
        if all(v is None for v in w):
            raise BladPamieci(f"seria „{nazwa}” nie ma żadnej liczby")
        serie.append(Seria(nazwa, w))
    if not 1 <= len(serie) <= MAX_SERII:
        raise BladPamieci(f"serie: od 1 do {MAX_SERII}, jest {len(serie)}; więcej serii pokaż na osobnych wykresach")
    if typ == KOLO:
        if len(serie) != 1 or any(v is None or v < 0 for v in serie[0].wartosci) or not sum(serie[0].wartosci):
            raise BladPamieci("kolo: jedna seria nieujemnych liczb (udziały w całości); inaczej użyj slupki")
        if len(kategorie) > MAX_KOLO:
            raise BladPamieci(
                f"kolo: najwyżej {MAX_KOLO} części, jest {len(kategorie)}; połącz małe w „Pozostałe” albo użyj "
                "slupki_poziome"
            )
    if typ == SKUMULOWANE and any((v or 0) < 0 for s in serie for v in s.wartosci):
        raise BladPamieci("slupki_skumulowane: liczby ujemne nie składają się na sumę; użyj slupki")
    wyroznij = " ".join(str(a.get("wyroznij") or "").split())
    if wyroznij and wyroznij not in kategorie:
        raise BladPamieci(f"wyroznij: nie ma kategorii „{wyroznij}”; są: {', '.join(kategorie)}")
    d = Dane(typ, kategorie, tuple(serie), " ".join(str(a.get("jednostka") or "").split())[:12], wyroznij)
    if typ == PUNKTY:
        d.x  # noqa: B018 - sprawdza, że x to liczby
    return d


def liczba(v: float, po_przecinku: int = 2) -> str:
    """1234.5 -> „1 234,5” (twarda spacja, bez zbędnych zer)."""
    t = f"{v:,.{po_przecinku}f}".replace(",", "\u00a0").replace(".", ",").replace("-", "−")
    return t.rstrip("0").rstrip(",") if "," in t else t


def z_jednostka(v: float, d: Dane) -> str:
    j = d.jednostka
    t = liczba(v, d.po_przecinku)
    if j in WALUTY and len(t.partition(",")[2]) == 1:
        t += "0"
    return t + (j if j == "%" else f"\u00a0{j}" if j else "")


def fakty(d: Dane) -> str:
    """Policzone przez kod: model przepisuje te liczby do odpowiedzi i wniosków."""
    wiersze = []
    for s in d.serie:
        pary = [(k, v) for k, v in zip(d.kategorie, s.wartosci, strict=True) if v is not None]
        naj, najm = max(pary, key=lambda p: p[1]), min(pary, key=lambda p: p[1])
        t = f"{s.nazwa or 'seria'}: najwięcej {z_jednostka(naj[1], d)} ({naj[0]}), najmniej {z_jednostka(najm[1], d)} ({najm[0]})"
        if d.jednostka != "%" and d.typ != PUNKTY:
            t += f", razem {z_jednostka(sum(v for _, v in pary), d)}"
        if d.typ in (LINIA, OBSZAR) and len(pary) > 1 and pary[0][1]:
            zmiana = (pary[-1][1] / pary[0][1] - 1) * 100
            t += f", od {pary[0][0]} do {pary[-1][0]} {'+' if zmiana > 0 else ''}{liczba(zmiana, 1)}%"
        if d.typ == KOLO:
            suma = sum(v for _, v in pary)
            t += ", udziały: " + ", ".join(f"{k} {liczba(v / suma * 100, 1)}%" for k, v in pary)
        wiersze.append(t)
    return "; ".join(wiersze)


def kolory(d: Dane) -> list[str] | None:
    """Kolor każdego słupka albo kawałka, gdy jedna kategoria jest wyróżniona; None: zwykłe kolory serii."""
    if not d.wyroznij or len(d.serie) != 1:
        return None
    return [PALETA[0] if k == d.wyroznij else SZARY for k in d.kategorie]


# --- PNG --------------------------------------------------------------------------------------------------------------
_blokada = threading.Lock()  # ustawienia matplotlib są wspólne dla procesu
TEKST, CICHY, SIATKA = "#1B2333", "#5B6577", "#E4E8EF"


def _os(v: float, d: Dane) -> str:
    for prog, dziel, skrot in ((1e6, 1e6, " mln"), (1e4, 1e3, " tys.")):
        if max(abs(x) for s in d.serie for x in s.wartosci if x is not None) >= prog:
            return liczba(v / dziel, 2) + (skrot if v else "")
    return liczba(v, 2)


def png(
    d: Dane,
    sciezka: Path | io.BytesIO,
    *,
    tytul: str,
    podtytul: str = "",
    zrodlo: str = "",
    cel: float | None = None,
    wymiar: tuple[float, float] | None = None,
) -> None:
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patheffects import withStroke

    n, k = len(d.kategorie), len(d.serie)
    wys = max(5.4, 1.9 + 0.42 * n * (1 if k == 1 else 0.6 * k)) if d.typ == POZIOME else 5.4
    with (
        _blokada,
        matplotlib.rc_context(
            {
                "font.family": ["Arial", "DejaVu Sans"],
                "font.size": 12,
                "text.parse_math": False,
            }  # „od $5 do $10” to nie wzór
        ),
    ):
        fig = Figure(figsize=wymiar or (9.6, wys), dpi=160, facecolor="white", layout="constrained")
        fig.get_layout_engine().set(w_pad=0.16, h_pad=0.12)
        FigureCanvasAgg(fig)
        obwodka = [withStroke(linewidth=3.5, foreground="white")]  # liczba czytelna także na linii
        ax = fig.add_subplot()
        kol = [f"#{c}" for c in PALETA]
        osobne = kolory(d)
        osobne = [f"#{c}" for c in osobne] if osobne else None
        nan = float("nan")
        serie = [(s.nazwa, [nan if v is None else v for v in s.wartosci]) for s in d.serie]
        etykiety = d.typ != KOLO and k == 1 and n <= ETYKIETY_DO and d.typ != PUNKTY
        if d.typ == KOLO:
            w = serie[0][1]
            kawalki, _ = ax.pie(
                w,
                colors=osobne or kol,
                startangle=90,
                counterclock=False,
                wedgeprops={"width": 0.42, "edgecolor": "white"},
            )
            suma = sum(w)
            opisy = [
                f"{n_}: {z_jednostka(v, d)}" + ("" if d.jednostka == "%" else f" ({liczba(v / suma * 100, 1)}%)")
                for n_, v in zip(d.kategorie, w, strict=True)
            ]
            ax.legend(kawalki, opisy, loc="center left", bbox_to_anchor=(1.02, 0.5), frameon=False, labelcolor=TEKST)
        elif d.typ == PUNKTY:
            for i, (nazwa, w) in enumerate(serie):
                ax.scatter(d.x, w, s=46, color=kol[i], label=nazwa, alpha=0.85, edgecolors="white")
        elif d.typ in (LINIA, OBSZAR):
            for i, (nazwa, w) in enumerate(serie):
                ax.plot(
                    range(n), w, color=kol[i], linewidth=2.6, marker="o" if n <= 24 else None, markersize=5, label=nazwa
                )
                if d.typ == OBSZAR:
                    ax.fill_between(range(n), w, color=kol[i], alpha=0.16)
        elif d.typ == SKUMULOWANE:
            dol = [0.0] * n
            for i, (nazwa, w) in enumerate(serie):
                w = [0 if v != v else v for v in w]  # noqa: PLR0124 - NaN
                ax.bar(range(n), w, 0.66, bottom=dol, color=kol[i], label=nazwa, edgecolor="white", linewidth=0.8)
                dol = [a + b for a, b in zip(dol, w, strict=True)]
            if n <= ETYKIETY_DO:
                for i, v in enumerate(dol):
                    ax.annotate(
                        z_jednostka(v, d),
                        (i, v),
                        (0, 4),
                        textcoords="offset points",
                        ha="center",
                        color=TEKST,
                        path_effects=obwodka,
                    )
        else:
            szer = 0.66 / k
            rysuj = ax.barh if d.typ == POZIOME else ax.bar
            for i, (nazwa, w) in enumerate(serie):
                slupki = rysuj(
                    [j + (i - (k - 1) / 2) * szer for j in range(n)], w, szer, color=(osobne or kol[i]), label=nazwa
                )
                if etykiety:
                    ax.bar_label(
                        slupki,
                        ["" if v != v else z_jednostka(v, d) for v in w],
                        padding=4,
                        color=TEKST,
                        path_effects=obwodka,
                        zorder=5,
                    )  # noqa: PLR0124
        if d.typ != KOLO:
            _osie(ax, d, etykiety=etykiety)
            if etykiety and d.typ in (LINIA, OBSZAR):
                for i, v in enumerate(serie[0][1]):
                    if v == v:  # noqa: PLR0124
                        ax.annotate(
                            z_jednostka(v, d),
                            (i, v),
                            (0, 9),
                            textcoords="offset points",
                            ha="center",
                            color=TEKST,
                            path_effects=obwodka,
                        )
            if cel is not None:
                linia = ax.axvline if d.typ == POZIOME else ax.axhline
                kreska = linia(
                    cel,
                    color=TEKST,
                    linewidth=1.4,
                    linestyle=(0, (5, 4)),
                    zorder=2,
                    label=f"Cel: {z_jednostka(cel, d)}",
                )
            if k > 1 or cel is not None:
                uchwyty, opisy = ax.get_legend_handles_labels()
                if k == 1:  # jedną serię opisuje tytuł, w legendzie zostaje cel
                    uchwyty, opisy = [kreska], [kreska.get_label()]
                ax.legend(
                    uchwyty,
                    opisy,
                    loc="lower left",
                    bbox_to_anchor=(0, 1.0),
                    ncols=min(k + 1, 4),
                    frameon=False,
                    labelcolor=TEKST,
                    borderaxespad=0.2,
                )
        naglowek = textwrap.fill(tytul, 62)
        if naglowek:
            fig.suptitle(naglowek, x=0.012, ha="left", fontsize=17, fontweight="bold", color=TEKST)
        if podtytul or (zrodlo and d.typ == KOLO):
            ax.set_title(podtytul, loc="left", fontsize=12, color=CICHY, pad=30 if k > 1 or cel is not None else 12)
        if zrodlo:
            fig.supxlabel(f"Źródło: {zrodlo}", x=0.012, ha="left", fontsize=10, color=CICHY)
        if isinstance(sciezka, Path):
            sciezka.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(sciezka)


def _osie(ax, d: Dane, *, etykiety: bool) -> None:  # noqa: ANN001
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    n = len(d.kategorie)
    for bok in ("top", "right", "left", "bottom"):
        ax.spines[bok].set_visible(False)
    ax.tick_params(length=0, colors=CICHY)
    ax.set_axisbelow(True)
    poziome = d.typ == POZIOME
    wart, kat = (ax.xaxis, ax.yaxis) if poziome else (ax.yaxis, ax.xaxis)
    wart.set_major_formatter(FuncFormatter(lambda v, _: _os(v, d)))
    wart.grid(True, color=SIATKA, linewidth=1)
    ax.margins(**({"x": 0.12} if poziome else {"y": 0.12}))
    if d.typ == PUNKTY:
        kat.set_major_formatter(FuncFormatter(lambda v, _: liczba(v)))
    else:
        co = max(1, -(-n // 16)) if not poziome else 1
        miejsca = range(0, n, co)
        zawin = 34 if poziome else max(8, 110 // max(1, len(miejsca)))
        kat.set_ticks(list(miejsca), [textwrap.fill(d.kategorie[i], zawin) for i in miejsca], color=TEKST)
        if poziome:
            ax.invert_yaxis()  # pierwsza kategoria na górze, jak w tabeli
    if etykiety and d.typ in (SLUPKI, POZIOME):
        wart.set_ticks([])  # liczby stoją przy słupkach: oś by je powtarzała
    elif d.typ in (LINIA, PUNKTY) or d.jednostka:
        wart.set_major_locator(MaxNLocator(6))
        if d.jednostka and not etykiety:
            (ax.set_xlabel if poziome else ax.set_ylabel)(d.jednostka, color=CICHY)
