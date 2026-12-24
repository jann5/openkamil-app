"""Podkreślenia w odpowiedzi Kamila: `__słowo__` to pogrubienie, a „podpis: ______” to miejsce do wpisania.

Model pisze oba tymi samymi znakami. Pogrubienie ma w środku słowo i nie dotyka dłuższego ciągu kresek; wszystko inne to
kreska do wpisania i ma dojść do człowieka taka, jaka jest."""

from __future__ import annotations

import re
from collections.abc import Callable

_GWIAZDKI = r"\*\*(?=\S)(.+?)(?<=\S)\*\*"
_KRESKI = r"(?<!_)__(_?[^\s_/:;.,)-](?:.*?[^\s_/])?_?)__(?!_)"  # „__/__/2026” i „__:__” to miejsca na datę i godzinę
_POGRUB = re.compile(f"{_GWIAZDKI}|{_KRESKI}", re.S)
_POGRUB_W_WIERSZU = re.compile(f"{_GWIAZDKI}|{_KRESKI}")
_BEZ_ZMIAN_ALBO_KRESKI = re.compile(rf"`[^`\n]*`|https?://\S+|{_KRESKI}|_{{2,}}")
# Linia oddzielająca części odpowiedzi. Dłuższy ciąg podkreśleń to już wiersz na podpis.
LINIA = re.compile(r"^[ \t]*(?:([-*])(?:[ \t]*\1){2,}|_{3}|_ _ _)[ \t]*$")


def pogrub(tekst: str, jak: Callable[[str], str], *, przez_wiersze: bool = True) -> str:
    """`**słowo**` i `__słowo__` zamienione przez `jak`; kreski do wpisania zostają."""

    def jedno(m: re.Match) -> str:
        srodek = m[1] or m[2]
        return jak(srodek) if m[1] or re.search(r"[^\W_]", srodek) else m[0]

    return (_POGRUB if przez_wiersze else _POGRUB_W_WIERSZU).sub(jedno, tekst)


def bez_pogrubien(tekst: str) -> str:
    """Tekst nagłówka i linku: bez znaków pogrubienia, a z kreskami do wpisania."""
    return pogrub(tekst, str).replace("**", "")


def doslowne_kreski(tekst: str) -> str:
    """Dla programu, który sam rozumie `__podkreślenie__`: kreska do wpisania dostaje przed każdym znakiem `\\`."""

    def jedno(m: re.Match) -> str:
        if m[0][0] != "_" or (m[1] and re.search(r"[^\W_]", m[1])):
            return m[0]
        return m[0].replace("_", r"\_")

    return _BEZ_ZMIAN_ALBO_KRESKI.sub(jedno, tekst)
