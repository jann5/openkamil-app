"""Tekst, który osoba podała do wysłania („Treść: „Dzień dobry, od 4 stycznia…””), a nie jako polecenie dla Kamila.

Dwie rzeczy zależą od tego rozróżnienia:

- Pora zadania. „Codziennie o 17 wyślij: „biuro jest czynne od poniedziałku do piątku”” to codziennie, bo dni
  tygodnia stoją w treści maila. `bez_niego` oddaje słowa osoby bez takiego tekstu.
- Zgoda na całe zadanie. Osoba zgodziła się wysyłać ten tekst, a nie dowolny. `ten_sam` mówi, czy to, co ma wyjść, to
  dalej on: zwrot z imieniem, podpis i dane w miejscu na dane wolno dodać, żadnego innego słowa nie.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, select

from openkamil.db.modele import Meta
from openkamil.ta_sama_tresc import SLOWO, ten_sam

__all__ = ["bez_niego", "napisany", "ten_sam", "tresc", "z_etykieta", "zacytowane", "zapisane", "zapisz"]

META = "zakres_tresc:"  # zakres_tresc:{zgoda}:{nr tekstu}:{nr części}
CZESC = 500  # tyle mieści wiersz `meta`
MAX_TEKST, MAX_TEKSTOW = 20_000, 6
MIN_SLOW = 3  # krótsze („ok”, „Oferta”) nie wystarcza, żeby poznać, że to ta sama wiadomość

_CUDZYSLOW = re.compile(r"„[^”“\"„]*[”“\"]|“[^”“]*”|«[^»]*»|(?<![^\s(\[:,])\"[^\"]*\"(?!\w)")
_ETYKIETA = re.compile(
    r"(?<!\w)(?:tre[śs][ćc]|tekst|temat|tytu[łl]|text|body|message|subject|content)"
    r"(?:[ \t]+[^\s:„“«\".!?]+){0,3}[ \t]*:\s*",
    re.I,
)
_TEMAT = re.compile(r"(?:temat|tytu|subject)", re.I)


def _zakresy(tekst: str) -> list[tuple[int, int, bool]]:
    """(od, do, czy na pewno gotowy tekst) każdego podyktowanego tekstu, bez samej etykiety. Pewny jest cudzysłów po
    „Treść:”. Bez cudzysłowu to może być opis („Treść: raport z liczbą osób, codziennie o 9”)."""
    cudzyslowy = [m.span() for m in _CUDZYSLOW.finditer(tekst) if len(m.group()[1:-1].split()) > 1]
    etykiety = [m for m in _ETYKIETA.finditer(tekst) if not any(a < m.start() < b for a, b in cudzyslowy)]
    wynik = []
    for i, m in enumerate(etykiety):
        od = m.end()
        if (c := _CUDZYSLOW.match(tekst, od)) is not None:
            wynik.append((od, c.end(), True))
            continue
        do = etykiety[i + 1].start() if i + 1 < len(etykiety) else len(tekst)
        if _TEMAT.match(m.group()) and (nl := tekst.find("\n", od, do)) > 0:
            do = nl
        if tekst[od:do].strip():
            wynik.append((od, do, False))
    wynik += [(a, b, False) for a, b in cudzyslowy if not any(x <= a and b <= y for x, y, _ in wynik)]
    return sorted(wynik)


def _goly(t: str) -> str:
    return t.strip().strip('„”“"«»').strip()


def z_etykieta(wiadomosci: Iterable[str]) -> list[str]:
    """Gotowe treści, które osoba sama tak nazwała („Treść: „…””). Temat się nie liczy: pilnujemy tego, co w środku."""
    wynik = []
    for t in wiadomosci:
        for od, do, pewny in _zakresy(t):
            etykieta = next((m for m in _ETYKIETA.finditer(t) if m.end() == od), None)
            if pewny and etykieta is not None and not _TEMAT.match(etykieta.group()):
                wynik.append(_goly(t[od:do]))
    return [t for t in dict.fromkeys(wynik) if len(_slowa(t)) >= MIN_SLOW]


def bez_niego(wiadomosc: str, mowi_o_czasie, opis: str = "") -> str:  # noqa: ANN001
    """Słowa osoby bez tekstu do wysłania. Gdy poza nim nie ma nic o czasie, wypada tylko to, co na pewno jest gotowym
    tekstem: ktoś mógł w cudzysłowie podać samą porę. `opis`: opis zadania od modelu; to, co model w nim zacytował,
    a osoba napisała bez cudzysłowu, też jest tekstem do wysłania."""
    zakresy = [(a, b, pewny or _goly(wiadomosc[a:b]) in opis) for a, b, pewny in _zakresy(wiadomosc)]
    for m in _CUDZYSLOW.finditer(opis):
        t = _goly(m.group())
        if len(_slowa(t)) >= MIN_SLOW and (i := wiadomosc.find(t)) >= 0:
            if not any(a <= i and i + len(t) <= b for a, b, _ in zakresy):
                zakresy.append((i, i + len(t), False))
    if not zakresy:
        return wiadomosc

    def wytnij(tylko_pewne: bool) -> str:
        czesci, i = [], 0
        for od, do, pewny in sorted(zakresy):
            if pewny or not tylko_pewne:
                czesci.append(wiadomosc[i : max(i, od)])
                i = max(i, do)
        return " ".join([*czesci, wiadomosc[i:]])

    return reszta if mowi_o_czasie(reszta := wytnij(False)) else wytnij(True)


def zacytowane(opis: str) -> list[str]:
    """Dłuższe teksty w cudzysłowie w opisie zadania od modelu."""
    teksty = (_goly(m.group()) for m in _CUDZYSLOW.finditer(opis))
    return [t for t in teksty if len(_slowa(t)) > MIN_SLOW]


def napisany(wiadomosci: Iterable[str], tekst: str) -> bool:
    """Czy osoba sama napisała ten tekst, słowo w słowo."""
    szukany = f" {' '.join(_slowa(_goly(tekst)))} "
    return any(szukany in f" {' '.join(_slowa(t))} " for t in wiadomosci)


# --- czy to dalej ta sama wiadomość (ta_sama_tresc.py) ----------------------------------------------------------------
def _slowa(t: str) -> list[str]:
    t = unicodedata.normalize("NFC", str(t or "")).casefold()
    return [x.rstrip('.,;:!?)”"') for x in SLOWO.findall(t)]


def tresc(a: Any) -> str:
    """Najdłuższy tekst w argumentach działania: treść maila albo wpisu, jakkolwiek nazywa się jej pole."""
    if isinstance(a, dict):
        teksty = [tresc(v) for k, v in a.items() if not str(k).startswith("_")]
    elif isinstance(a, list | tuple):
        teksty = [tresc(v) for v in a]
    else:
        return a if isinstance(a, str) else ""
    return max(teksty, key=lambda x: len(x.split()), default="")


# --- zapis przy zgodzie -----------------------------------------------------------------------------------------------
def zapisz(s: Any, zgoda: int, teksty: Iterable[str]) -> None:
    """Teksty tej zgody zamiast poprzednich. Bez tekstów zgoda obejmuje każdą treść."""
    s.execute(delete(Meta).where(Meta.klucz.like(f"{META}{zgoda}:%")))
    for i, t in enumerate(list(dict.fromkeys(teksty))[-MAX_TEKSTOW:]):
        t = t[:MAX_TEKST]
        for j in range(0, len(t), CZESC):
            s.add(Meta(klucz=f"{META}{zgoda}:{i}:{j // CZESC:02d}", wartosc=t[j : j + CZESC]))


def zapisane(s: Any, zgoda: int) -> tuple[str, ...]:
    teksty: dict[str, str] = {}
    for m in s.scalars(select(Meta).where(Meta.klucz.like(f"{META}{zgoda}:%")).order_by(Meta.klucz)):
        nr = m.klucz.split(":")[2]
        teksty[nr] = teksty.get(nr, "") + m.wartosc
    return tuple(teksty.values())
