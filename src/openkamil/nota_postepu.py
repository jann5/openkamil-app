"""Kiedy przypomnieć Kamilowi o zdaniu do człowieka w trakcie pracy.

Sam opis narzędzia postep nie wystarczał: pierwsze zdanie szło w połowie dłuższych prac, a czekając na pomocników Kamil
milczał kilkanaście minut, bo „Jeszcze pracują” nie niesie żadnej nowej wiadomości. Przypomnienie dochodzi więc pod wynik
narzędzia, tą samą drogą u każdego dostawcy i na każdym kanale. Zdanie pisze model: tu nie ma gotowej formułki."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

PIERWSZE_PO_S = 25.0  # krótsza praca kończy się samą odpowiedzią
CISZA_S = 240.0
CISZA_WE_WSPOLNYM_S = 480.0  # przy innych ludziach oszczędniej
_TUZ_PO_ZDANIU_S = 20.0

PIERWSZE = (
    "[OpenKamil: to dłuższa praca, a człowiek nie ma od Ciebie jeszcze żadnego zdania. Zanim zrobisz następny krok, "
    "napisz przez postep, co zrozumiałeś i od czego zaczynasz (albo, przy wznowionej pracy, co już jest i co teraz), "
    "swoimi słowami o jego sprawie. Jego warunków i zakazów mu nie powtarzaj.]"
)
ETAP = (
    "[OpenKamil: skończył się etap, o którym człowiek jeszcze nie wie. Zanim zrobisz następny krok, napisz przez postep "
    "jedno zdanie z faktem z tego, co wyszło (co gotowe, liczba, kłopot). Licz to, o co prosił (np. firmy, pliki, "
    "miesiące), a nie części, na które sam podzieliłeś pracę.]"
)
CISZA = (
    "[OpenKamil: od kilku minut człowiek nie dostał od Ciebie żadnego zdania. Jeśli od ostatniego coś się naprawdę "
    "zmieniło (coś gotowe, wynik, kłopot), napisz to przez postep jednym zdaniem; jeśli nie, pracuj dalej.]"
)

# „…; niczego nie rezerwuję ani nie wysyłam.” na końcu zdania: to jej własny warunek, wraca do niej jako szum. Tylko
# obietnica w czasie teraźniejszym, po której nie ma nic albo dopisek z tej krótkiej listy. Każdy inny ciąg dalszy
# (pytanie, powód, „w tym kwartale” w szkicu) znaczy, że to treść, i zdanie zostaje całe. Przecinek nie oddziela:
# „Dopóki nie potwierdzisz, niczego nie wysyłam” to jedno zdanie.
_CZASOWNIK = r"(?:wysyłam|rezerwuję|kupuję|publikuję|zamawiam)\b"
_DOPISEK = (
    rf"(?:ani\s+nie\s+{_CZASOWNIK}|do\s+ludzi|w\s+tym\s+zadaniu|nikomu|nigdzie|jeszcze|dopóki\s+trwa[^.;:?!\n]{{0,40}}|"
    r"(?:n?or\s+)?(?:send|book|buy|publish|order)(?:ing)?\b|anything|to\s+anyone|yet|(?:in|for|during)\s+this\s+task)"
)
_JEJ_ZAKAZ = re.compile(
    r"(?<=\S)(?:[;.]|,(?=\s*and\s)|\s[–—-]|(?=\s+i\s))\s*(?:i\s+)?(?:(?:w\s+tym\s+zadaniu\s+)?(?:nic|niczego)"
    rf"(?:\s+(?:nikomu|nigdzie|jeszcze|do\s+ludzi|w\s+tym\s+zadaniu))*\s+nie\s+{_CZASOWNIK}|"
    r"(?:and\s+)?(?:I\s+(?:will\s+not|won['’]t|am\s+not)|I['’]m\s+not)\s+(?:send|book|buy|publish|order)(?:ing)?\b)"
    rf"(?:,?\s+{_DOPISEK})*\s*[.!]?\s*$",
    re.I,
)
# W odpowiedzi końcowej może stać szkic do kogoś, więc tam znika tylko to, co samo mówi, że jest o tym zadaniu.
_O_ZADANIU = re.compile(r"\bw\s+tym\s+zadaniu\b|\b(?:in|for|during)\s+this\s+task\b", re.I)
_PROSI_O_NIE = re.compile(
    r"\bnie\s+(?:wysyłaj|rezerwuj|kupuj|publikuj|zamawiaj)|\b(?:don['’]t|do\s+not)\s+(?:send|book|buy|publish|order)\b",
    re.I,
)


def bez_jej_zakazow(zdanie: str) -> str:
    """Zdanie bez doklejonego na końcu „nic nie wysyłam”: sam opis narzędzia i przypomnienie nie wystarczały."""
    krotsze = _JEJ_ZAKAZ.sub("", zdanie)
    return zdanie if krotsze == zdanie else krotsze.rstrip(" .!") + "."


def odpowiedz_bez_jej_zakazow(odpowiedz: str, jej_slowa: tuple[str, ...]) -> str:
    """To samo dla odpowiedzi końcowej, ale tylko gdy sama tego zakazała i ogon mówi wprost o tym zadaniu."""
    m = _JEJ_ZAKAZ.search(odpowiedz)
    if not m or not _O_ZADANIU.search(m[0]) or not any(_PROSI_O_NIE.search(s) for s in jej_slowa):
        return odpowiedz
    return bez_jej_zakazow(odpowiedz)


def przypomnienie(p: Praca, nazwa: str) -> str:
    """Dopisek pod wynik narzędzia `nazwa` albo nic."""
    if p.postep is None or p.pomocnik or nazwa == "postep":
        return ""
    teraz = time.monotonic()
    trwa = (datetime.now(UTC) - p.start).total_seconds()
    ostatnie = max(p.postep_kiedy or 0.0, p.postep_przypomniany or 0.0)
    cisza = teraz - ostatnie if ostatnie else trwa
    prog = CISZA_S if p.gdzie.prywatna else CISZA_WE_WSPOLNYM_S
    if not p.postepy and not p.odpowiedzi_w_trakcie:
        dluzsza = nazwa in ("pomocnicy_zlec", "plan_zadania") or (trwa >= PIERWSZE_PO_S and len(p.uzyte) >= 2)
        if not dluzsza or (p.postep_przypomniany is not None and cisza < prog):
            return ""
        nota = PIERWSZE
    elif p.nowy_etap:
        if p.postep_kiedy is not None and teraz - p.postep_kiedy < _TUZ_PO_ZDANIU_S:
            p.nowy_etap = False  # właśnie o tym napisał
            return ""
        nota = ETAP
    elif cisza >= prog:
        nota = CISZA
    else:
        return ""
    p.nowy_etap, p.postep_przypomniany = False, teraz
    return nota
