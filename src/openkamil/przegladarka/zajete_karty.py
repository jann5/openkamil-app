"""Czyja jest karta przeglądarki: kilka zleceń pracuje w jednym oknie, a każde ma zostać przy swojej stronie.

Karta „Zatwierdź” opisuje przycisk na konkretnej stronie. Gdy inne zlecenie otworzyło na niej coś swojego, po zgodzie
człowieka nie było już czego kliknąć. Dlatego zlecenie wraca do karty, którą samo czytało, a nowa strona nie otwiera
się na karcie, która czeka na zgodę albo na której właśnie pracuje kto inny.
"""

from __future__ import annotations

import time
from collections.abc import Collection
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

ZATWIERDZ = "przegladarka_zatwierdz_klik"
PRACUJE_S = 600  # tyle po ostatnim odczycie karta dalej jest tej rozmowy; potem może ją zająć następna strona
TA_SAMA_OSOBA_S = 60  # dwa zlecenia jednej osoby naraz; dłużej nie, bo kolejna prośba zwykle idzie dalej tą samą kartą
_uzyte: dict[tuple[str, str], tuple[str, str, float]] = {}  # (przeglądarka, karta) -> (rozmowa, wątek, kiedy)


def rozmowa(p: Praca) -> str:
    """Rozmowa i osoba, dla której Kamil pracuje. Stoi też w opisie przycisku na karcie zgody."""
    m = p.miejsce
    gdzie = (m.kanal, m.zespol, m.rozmowa) if m is not None else ("", str(p.gdzie.zespol or ""), str(p.gdzie.osoba))
    return "|".join((*gdzie, p.kto or ""))


def _watek(p: Praca) -> str:
    return p.miejsce.watek if p.miejsce is not None else ""


def uzyto(p: Praca, przegladarka: str, karta: str) -> None:
    _uzyte[przegladarka, karta] = (rozmowa(p), _watek(p), time.monotonic())


def moja(p: Praca, przegladarka: str, otwarte: Collection[str]) -> str | None:
    """Karta tego zlecenia: ta z ostatniego odczytu, a na początku zlecenia ostatnia z tej rozmowy."""
    o = p.odczyt_strony
    if o is not None and o.przegladarka == przegladarka and o.karta in otwarte:
        return o.karta
    swoje = [
        (watek == _watek(p), kiedy, karta)
        for (b, karta), (czyja, watek, kiedy) in _uzyte.items()
        if b == przegladarka and karta in otwarte and czyja == rozmowa(p)
    ]
    return max(swoje)[2] if swoje else None


def czekajace(przegladarka: str, karta: dict) -> list[str]:
    """Rozmowy, których karta „Zatwierdź” dotyczy przycisku na tej karcie przeglądarki i jeszcze nie ma odpowiedzi.
    Pusty napis: stara karta, która nie pamięta swojej rozmowy."""
    from openkamil import szkice

    cele = [c for x in szkice.czekajace_argumenty(ZATWIERDZ) if isinstance(c := x.get("cel"), dict)]
    return [str(c.get("rozmowa") or "") for c in cele if _o_tej_karcie(c, przegladarka, karta)]


def _o_tej_karcie(cel: dict, przegladarka: str, karta: dict) -> bool:
    if (cel.get("karta"), cel.get("przegladarka")) != (karta["id"], przegladarka):
        return False
    if cel.get("okienko"):  # okienko przeglądarki zna tylko nazwę strony, bez reszty adresu
        return cel.get("adres") in ("", None, urlsplit(karta["adres"]).netloc, urlsplit(karta["adres"]).hostname)
    return cel.get("adres") == karta["adres"]


def pracuje_inny(p: Praca, przegladarka: str, karta: str) -> bool:
    """Tę kartę czytało niedawno inne zlecenie i pewnie jeszcze z niej korzysta."""
    if (przegladarka, karta) not in _uzyte:
        return False
    czyja, watek, kiedy = _uzyte[przegladarka, karta]
    minelo = time.monotonic() - kiedy
    if czyja != rozmowa(p):
        return minelo < PRACUJE_S
    return watek != _watek(p) and minelo < TA_SAMA_OSOBA_S


def porzucona(przegladarka: str, karta: str) -> bool:
    """Kartę otworzył Kamil, a od dawna nikt z niej nie korzysta: następna strona może otworzyć się na niej."""
    return (przegladarka, karta) in _uzyte and time.monotonic() - _uzyte[przegladarka, karta][2] >= PRACUJE_S


def zapomnij() -> None:
    _uzyte.clear()
