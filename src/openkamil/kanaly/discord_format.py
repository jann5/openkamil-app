"""Odpowiedź modelu (Markdown) w formacie Discorda.

Discord sam rozumie większość Markdownu: pogrubienie, kursywę, nagłówki, listy, kod i linki `[tekst](adres)`. Nie umie
tabel ani poziomych kresek. Tabela idzie więc jako blok kodu z równymi kolumnami, a kreska znika. Kod zostaje bez zmian.
"""

from __future__ import annotations

import re

from openkamil.kanaly.podkreslenia import LINIA, doslowne_kreski
from openkamil.kanaly.slack_format import _tabela, kanal_raz

_LINIA_TABELI = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_PLOT = re.compile(r"^[ \t]*```")
_KOD = re.compile(r"(`+[^`]+`+)")


def na_discorda(tekst: str | None) -> str:
    if not tekst:
        return ""
    wynik: list[str] = []
    tabela: list[str] = []
    w_kodzie = False

    def zamknij_tabele() -> None:
        if tabela:
            if t := _tabela(tabela):
                wynik.append("```\n" + t + "\n```")
            tabela.clear()

    for linia in tekst.split("\n"):
        if _PLOT.match(linia):
            zamknij_tabele()
            w_kodzie = not w_kodzie
            wynik.append(linia)
            continue
        if w_kodzie:
            wynik.append(linia)
            continue
        if _LINIA_TABELI.match(linia):
            tabela.append(linia)
            continue
        zamknij_tabele()
        if LINIA.match(linia):
            continue
        # Co drugi kawałek to zapis w `kodzie`: zostaje co do znaku.
        linia = "".join(t if i % 2 else kanal_raz(t) for i, t in enumerate(_KOD.split(linia)))
        wynik.append(doslowne_kreski(linia))
    zamknij_tabele()
    return "\n".join(wynik).strip("\n")
