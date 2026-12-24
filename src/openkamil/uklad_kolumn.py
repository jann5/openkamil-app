"""Układ kolumn tabeli wspólny dla arkuszy, dokumentów i slajdów: po której stronie stoją liczby, odstęp tekstu od liczby
obok i szerokości, przy których szeroka tabela dalej daje się przeczytać na kartce."""

from __future__ import annotations

import re
from typing import Any

SZER_CZYTELNA = 150.0  # znaków na A4 w poziomie: druk ma jeszcze ok. 9 pt
NAJWEZEJ = 16.0  # węższa kolumna zdań robi się słupkiem po jednym słowie
_JEDNOSTKA = (
    r"%|p\.\s?p\.|zł|PLN|€|EUR|\$|USD|CHF|GBP|szt\.?|tys\.?|mln|mld|godz\.?|h|min|dni|dnia|dzień|mies\.?|kg|g|t|km|m|cm|mm"
    r"|m²|m2|m³|l|pkt|os\.?|osób|osoby|kWh"
)
_LICZBOWA = re.compile(
    rf"(?:(?:ok\.|około|ponad|do|od|~|≈|<|>|≤|≥)\s*)?[+−–-]?\s?\d[\d\s.,]*(?:\s?(?:{_JEDNOSTKA}))*(?:\s?/\s?(?:{_JEDNOSTKA}|mies\.|rok))?"
)
PUSTE = {"", "-", "–", "—", "b.d.", "nd.", "n/d", "brak"}


def liczbowa(pola: list[str]) -> bool:
    """Kolumna samych liczb, także z „ok.” i jednostką. Kreska albo „brak” w jednym wierszu tego nie zmienia."""
    pelne = [t for x in pola if (t := x.strip()).casefold() not in PUSTE]
    return bool(pelne) and all(_LICZBOWA.fullmatch(t) for t in pelne)


def porzadkowa(wartosci: list[Any]) -> bool:
    """Numery kolejnych wierszy: 1, 2, 3."""
    try:
        return len(wartosci) > 1 and [float(str(x).strip().rstrip(".")) for x in wartosci] == list(
            range(1, len(wartosci) + 1)
        )
    except ValueError:
        return False


def odstepy(strony: list[str]) -> list[dict[str, Any]]:
    """Ustawienie kolumn dla xlsxwriter. Tekst zaraz za liczbą dostaje odstęp, bo liczba kończy się na jego krawędzi.
    Wcięcie działa tylko z podaną stroną: przy samym `indent` i wyrównaniu do góry Excel je pomija."""
    return [
        {"align": s} if s else {"align": "left", "indent": 1} if j and strony[j - 1] == "right" else {}
        for j, s in enumerate(strony)
    ]


def zmiesc(szer: list[float], slowa: dict[int, float], cel: float = SZER_CZYTELNA) -> list[float]:
    """Za szeroka tabela zwęża najpierw najszersze kolumny z tekstem, który da się zawinąć, zamiast zmniejszać cały
    wydruk. `slowa`: kolumna z tekstem i długość jej najdłuższego słowa."""
    dol = {j: min(szer[j], max(NAJWEZEJ, d + 2)) for j, d in slowa.items()}
    if sum(szer) <= cel or not dol:
        return szer

    def przy(g: float) -> list[float]:
        return [max(dol[j], min(s, g)) if j in dol else s for j, s in enumerate(szer)]

    gora = int(max(szer[j] for j in dol))
    return next((w for g in range(gora, int(NAJWEZEJ), -1) if sum(w := przy(g)) <= cel), przy(NAJWEZEJ))


def najdluzsze_slowo(teksty: list[str]) -> int:
    return max((len(s) for t in teksty for s in t.split()), default=0)
