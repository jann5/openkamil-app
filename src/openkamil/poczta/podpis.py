"""Podpis pod mailami ze skrzynki: dopisanie bez powtórzeń i znalezienie tego, którego właściciel już używa.

Podpis jest przy skrzynce (`Konto.podpis`), bo inny bywa w każdej firmie. Właściciel ustawia go w oknie aplikacji
albo zdaniem do Kamila (`poczta_podpis`). Sam z siebie Kamil niczego nie ustawia: znaleziony podpis to propozycja.
"""

from __future__ import annotations

import re
from collections import Counter
from math import ceil

from openkamil.pamiec import BladPamieci

MAX_PODPIS = 2000
MAX_LINII = 12  # dłuższy wspólny koniec maili to już powtarzana treść, nie podpis
ZNAK = "-- "  # umowny znak podpisu w poczcie: programy zwijają to, co pod nim

_ODDZIELA = re.compile(r"^(?:--|—|_{2,}|-{3,})\s*$")
_Z_TELEFONU = re.compile(
    r"^(?:Wysłan\w+ z .{0,60}|Sent from .{0,60}|Pobierz (?:aplikację )?Outlook.*|Get Outlook .*)$", re.I
)
_POWTORZONY_LINK = re.compile(r"\s*<(?:https?://|mailto:|tel:)[^>\s]*>")
_OBRAZEK = re.compile(r"^\[(?:image|cid|obraz|zdjęcie)\b[^\]]*\]$", re.I)
_ZAKONCZENIE = re.compile(
    r"^(?:(?:serdecznie |ciepło )?pozdraw|z poważaniem|z wyrazami|z pozdrowieniami|łączę|serdeczno|z góry dzięk|dzięk|"
    r"do usłyszenia|do zobaczenia|miłego|ściskam|(?:best|kind|warm)\b|regards|sincerely|yours|thanks|thank you|cheers|"
    r"viele grüße|mit freundlichen|mfg|lg\b|liebe grüße)",
    re.I,
)


def czysty(podpis: str | None) -> str:
    """Podpis do zapisania: bez pustych brzegów i bez własnego „-- ”, które i tak się dopisze."""
    linie = [x.rstrip() for x in (podpis or "").replace("\r\n", "\n").replace("\xa0", " ").split("\n")]
    while linie and (not linie[0].strip() or _ODDZIELA.match(linie[0].strip())):
        linie.pop(0)
    t = re.sub(r"\n{3,}", "\n\n", "\n".join(linie)).rstrip()
    if len(t) > MAX_PODPIS:
        raise BladPamieci(f"Podpis może mieć najwyżej {MAX_PODPIS} znaków. Skróć go i zapisz jeszcze raz.")
    return t


def _slowa(linia: str) -> str:
    return " ".join(linia.split()).strip(" ,.;").casefold()


def dopisz(tresc: str, podpis: str, *, znak: bool = True) -> str:
    """Treść z podpisem pod spodem. Gdy treść kończy się tym, od czego podpis się zaczyna (zwykle imię i nazwisko),
    te linie są raz: w podpisie. Bez `znak`, gdy pod podpisem jest jeszcze inny mail: programy zwinęłyby go razem
    z podpisem."""
    podpis = podpis.strip()
    if not podpis or podpis in tresc:
        return tresc
    linie = tresc.rstrip().split("\n")
    pelne = [i for i, x in enumerate(linie) if x.strip()]
    gora = [_slowa(x) for x in podpis.split("\n") if x.strip()]
    for n in range(min(len(pelne) - 1, len(gora)), 0, -1):
        if [_slowa(linie[i]) for i in pelne[-n:]] == gora[:n]:
            linie = linie[: pelne[-n]]
            break
    gotowa = "\n".join(linie).rstrip()
    return f"{gotowa}\n\n{ZNAK}\n{podpis}" if znak else f"{gotowa}\n\n{podpis}".strip()


def _linie(tekst: str) -> list[str]:
    """Mail linia po linii, bez dopisków telefonu, bez obrazków i bez adresu powtórzonego za linkiem."""
    linie = [_POWTORZONY_LINK.sub("", x).strip() for x in tekst.replace("\xa0", " ").split("\n")]
    linie = [x for x in linie if not _OBRAZEK.match(x) and not _Z_TELEFONU.match(x)]
    while linie and not linie[-1]:
        linie.pop()
    return linie


def _po_zakonczeniu(linie: list[str]) -> list[str]:
    """Sam podpis: „Pozdrawiam,” należy do treści i Kamil pisze je sam. Kreska dalej niż na początku (np. nad
    klauzulą poufności) jest częścią podpisu."""
    od = next((i for i, x in enumerate(linie) if _ZAKONCZENIE.match(x) or _ODDZIELA.match(x)), None)
    if od is None:
        return linie
    while od < len(linie) and (not linie[od] or _ZAKONCZENIE.match(linie[od]) or _ODDZIELA.match(linie[od])):
        od += 1
    return linie[od:]


def z_maili(teksty: list[str]) -> str:
    """Podpis, który powtarza się pod mailami (najnowsze pierwsze), albo pusty. Ten sam list do wielu osób liczy się
    raz, bo inaczej jego treść wyglądałaby jak podpis."""
    maile = list({tuple(x for x in linie if x): linie for t in teksty if (linie := _linie(t))}.values())
    if len(maile) < 2:
        return ""
    prog = max(2, ceil(len(maile) / 3))
    for n in range(MAX_LINII, 0, -1):
        konce = Counter(tuple(_slowa(x) for x in pelne[-n:]) for m in maile if len(pelne := [x for x in m if x]) > n)
        if not konce:
            continue
        koniec, ile = konce.most_common(1)[0]
        if ile < prog:
            continue
        wzor = next(m for m in maile if tuple(_slowa(x) for x in [y for y in m if y][-n:]) == koniec)
        od = [i for i, x in enumerate(wzor) if x][-n]
        return czysty("\n".join(_po_zakonczeniu(wzor[od:])))
    return ""
