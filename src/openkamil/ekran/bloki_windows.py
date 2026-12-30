"""Polecenia, które PowerShell trzyma w klamrach: `if (…) { … }`, `| % { … }`, `try { … }`, `function x { … }`, `& { … }`.

Program w klamrach działa tak samo jak wpisany wprost, więc ocena (skutek_windows) ma dostać treść każdej klamry osobno, na
każdej głębokości. Tekst przychodzi po `zlozone_windows.zaznacz`: bez komentarzy i z cudzysłowami, które na pewno się domykają.
"""

from __future__ import annotations

import re
from itertools import pairwise

_NAPIS = re.compile(r"\"[^\"]*\"|'[^']*'")
_NAZWA = re.compile(r"\$\{[^{}\n]*\}")  # „${zmienna}”: ta klamra to nie blok
_ZWYKLE = re.compile(r"[^{}\"'$;\n]+")
# To, co stoi przed programem, a go nie zmienia: „return”, „. ”, „$wynik =”, „[string]$x.y['z'] +=”, „nazwa =” w tabeli.
_PRZED = re.compile(
    r"(?:(?<=[;\n{(|&])|^)[ \t]*(?:(?:return|throw|exit)[ \t]+)?"
    r"(?:(?:\[[\w.\[\], ]+\][ \t]*)?(?:\$\{?[\w:]+\}?(?:\[[^\]\n]*\]|\.\w+)*|\w+)[ \t]*[-+*/%?]{0,2}=(?!=)[ \t]*)*(?:\.[ \t]+)?",
    re.I,
)


class _Poziom:
    def __init__(self) -> None:
        self.czesci: list[str] = []
        self.po: list[int] = []  # gdzie kończy się blok, po którym w tym samym wierszu może stać następne polecenie

    def teksty(self) -> list[str]:
        ogony = ("".join(self.czesci[a:b]) for a, b in pairwise([*self.po, len(self.czesci)]))
        return ["".join(self.czesci), *(re.split(r"[;\n]", x, maxsplit=1)[0] for x in ogony)]


def polecenia(t: str) -> list[str]:
    """Najpierw całe polecenie z pustymi klamrami, potem treść każdej klamry i to, co stoi zaraz za nią."""
    poziomy, wynik, i = [_Poziom()], [], 0
    while i < len(t):
        z = t[i]
        if z == "{":
            poziomy.append(_Poziom())
        elif z == "}" and len(poziomy) > 1:
            srodek = poziomy.pop().teksty()
            wynik += srodek
            # zmienna w środku: programowi, który dostał ten blok jako argument, dalej wolno policzyć ją za treść
            poziomy[-1].czesci.append("{$}" if "$" in srodek[0] else "{}")
            poziomy[-1].po.append(len(poziomy[-1].czesci))
        else:
            m = _NAPIS.match(t, i) or _NAZWA.match(t, i) or _ZWYKLE.match(t, i)
            poziomy[-1].czesci.append(m[0] if m else " ; " if z == "}" else z)
            i = m.end() if m else i + 1
            continue
        i += 1
    gora = [x for p in poziomy for x in p.teksty()]  # razem z klamrami, których nikt nie domknął
    return [y for x in (*gora, *wynik) if (y := _PRZED.sub(" ", x)).strip()]
