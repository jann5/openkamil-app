"""Długie teksty w rozmowie z aplikacją: jedna miara dla okna i telefonu.

Człowiek wkleja całą umowę, a Kamil potrafi oddać raport na kilkanaście stron. Żadne z tych dwóch nie może odrzucić
wiadomości ani zepsuć rozmowy: wiadomość idzie cała, a wcześniejsze wpisy, które się nie mieszczą, tracą środek
(początek mówi, co to jest, a koniec, na czym stanęło).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

MAX_WIADOMOSC = 100_000  # znaków jednej wiadomości (około 40 stron); dłuższy tekst okno dołącza jako plik
MAX_WPISOW = 40  # tyle ostatnich wiadomości rozmowy idzie do Kamila
MAX_HISTORIA = 160_000  # znaków całej wcześniejszej rozmowy; najnowsze wiadomości mają pierwszeństwo
MAX_WPIS = 40_000
MIN_WPIS = 600  # tyle zostaje z każdej wiadomości, także gdy rozmowa jest bardzo długa


def skroc(tekst: str, limit: int) -> str:
    """Tekst najwyżej tej długości (plus krótka nota): początek i koniec, a w miejscu środka nota, ile go wypadło."""
    if len(tekst) <= limit:
        return tekst
    koniec = limit // 3
    poczatek = limit - koniec
    return f"{tekst[:poczatek]}\n[… pominięto środek, znaków: {len(tekst) - limit} …]\n{tekst[-koniec:]}"


_PODPIS = re.compile(r"^(?=\[(?:Kamil|Ty)\] )", re.M)


def historia(wpisy: Iterable[tuple[str, str]]) -> str:
    """Wcześniejsza rozmowa dla Kamila, od najstarszej wiadomości. `wpisy`: (kto, tekst), „kamil” albo człowiek."""
    zostalo, linie = MAX_HISTORIA, []
    for kto, tekst in reversed(list(wpisy)[-MAX_WPISOW:]):
        krotszy = skroc(tekst, max(MIN_WPIS, min(MAX_WPIS, zostalo)))
        krotszy = _PODPIS.sub(" ", krotszy)  # wklejone „[Kamil] …” w nowej linii nie uchodzi za wiadomość Kamila
        zostalo -= len(krotszy)
        linie.append(f"[{'Kamil' if kto == 'kamil' else 'Ty'}] {krotszy}")
    return "\n".join(reversed(linie))
