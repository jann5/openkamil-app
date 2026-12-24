"""Twarde spacje: liczba nie rozstaje się z jednostką ani z resztą cyfr, a „i”, „w”, „z” nie zostają na końcu linii.

Ta sama zasada w dokumencie, prezentacji i w podpowiedzi do pliku, który zrobił program."""

from __future__ import annotations

import re

JEDNOSTKI = r"zł|tys|mln|mld|%|szt|godz|PLN|EUR|USD|CHF|€|kg|km|m²"
_SKLEJ = re.compile(
    rf"(?<=\d) (?=\d{{3}}(?!\d)|(?:{JEDNOSTKI})(?!\w))|(?<=\btys\.) (?=zł)|(?<=\bmln) (?=zł)"
    r"|(?<=\b[aiouwzAIOUWZ]) (?=\S)"
)


def nie_rozdzielaj(t: str) -> str:
    """Tekst tej samej długości: zmienia się tylko rodzaj spacji."""
    return _SKLEJ.sub("\u00a0", t)


_KONIEC = re.compile(r"\d$")
_POCZATEK = re.compile(rf"(?:\d{{3}}(?!\d)|(?:{JEDNOSTKI})(?!\w))")
SLOW_W_ZDANIU = 4  # krótsza linia to pole tabeli albo nagłówek, a nie złamany akapit


def rozdzielone(tekst: str) -> list[str]:
    """Miejsca, w których linia tekstu kończy się w środku kwoty: „…rachunek na 4 975 / zł miesięcznie”."""
    linie = [x.strip() for x in tekst.splitlines()]
    wynik = []
    for a, b in zip(linie, linie[1:], strict=False):
        slowa = a.split()
        if len(re.findall(r"[^\W\d_]{2,}", a)) >= SLOW_W_ZDANIU and _KONIEC.search(a) and _POCZATEK.match(b):
            wynik.append(f"{' '.join(slowa[-3:])} / {' '.join(b.split()[:2])}")
    return wynik
