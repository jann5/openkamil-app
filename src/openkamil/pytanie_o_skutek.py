"""Pytanie „czy mam to wysłać / usunąć / kupić?” to karta z samą rzeczą, a nie osobne pytanie słowami.

Po „Tak” na zwykłej karcie z pytaniem i tak przyszłaby druga karta, z treścią i przyciskiem. Dlatego Kamil najpierw
przygotowuje rzecz i wywołuje narzędzie, a karta pokazuje ją od razu: jedno pytanie i jedno kliknięcie. Program wie wtedy,
o co zapytał (co, komu, pełna treść, załączniki, kwota), i pilnuje, żeby poszło dokładnie to. Zwykłe pytania („Excel czy
PDF?”, „wysłać po polsku czy po angielsku?”) zostają bez zmian i zgodą na nic nie są.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from openkamil import pozniejsza_odmowa, samo_tak
from openkamil.wlasne_slowa import _TAK, _norm

if TYPE_CHECKING:
    from openkamil.pytania import Pytanie

_SKUTEK = re.compile("|".join([*pozniejsza_odmowa._SKUTKI.values(), pozniejsza_odmowa._PISZ]))
_WSTEP = samo_tak._WSTEP_PYTANIA | set(
    "moge mozemy wolno zgadzasz sie abym aby zeby na pewno ci tobie twoim imieniu w to would like let ready".split()
)


def _o_zrobienie(tekst: str) -> bool:
    reszta = samo_tak._W_CUDZYSLOWIE.sub(" … ", samo_tak._CYTAT.sub(" … ", tekst))
    for zdanie in re.findall(r"[^.!?:;\n]*(?:[.:](?=\S)[^.!?:;\n]*)*(?::\s*…\s*)?\?", reszta):
        w = [_norm(x) for x in re.findall(r"[\w'’]+", zdanie)]
        k = next((n for n, x in enumerate(w) if _SKUTEK.match(x)), None)
        if k is not None and set(w[:k]) <= _WSTEP and not set(w[k + 1 :]) & samo_tak._ALBO:
            return True
    return False


def _tak_albo_nie(opcje: Iterable[str]) -> bool:
    """Jest odpowiedź „tak”: bez niej to wybór („Dziś”, „Jutro”), a nie pytanie, czy to zrobić."""
    pierwsze = [_norm(m[0]) for x in opcje if (m := re.match(r"[\w'’]+", x.strip()))]
    return any(x in _TAK or _SKUTEK.match(x) for x in pierwsze)


def znajdz(pytania: Iterable[Pytanie]) -> str:
    """Pierwsze z pytań, w którym Kamil pyta, czy zrobić coś, na co potrzebna jest zgoda. Pusto: takiego nie ma."""
    return next((q.tekst for q in pytania if _o_zrobienie(q.tekst) and _tak_albo_nie(q.opcje)), "")


def dla_modelu(pytanie: str) -> str:
    return (
        f"karty nie ma: „{pytanie[:200]}” to pytanie, czy coś zrobić. Nie pytaj o to osobno. Przygotuj tę rzecz do końca i "
        "wywołaj od razu narzędzie, które ją robi. Gdy zgoda jest potrzebna, człowiek zobaczy kartę z całą treścią i "
        "wystarczy jedno kliknięcie, a gdy już jest, rzecz po prostu się zrobi. Jeśli prosił, żeby najpierw mu ją pokazać, "
        "przepisz te jego słowa do pola najpierw_pokaz. Jeśli brakuje Ci czegoś innego (co, komu, kiedy, w jakiej "
        "wersji), zapytaj tylko o to. Pozostałe pytania możesz zadać jeszcze raz"
    )


__all__ = ["dla_modelu", "znajdz"]
