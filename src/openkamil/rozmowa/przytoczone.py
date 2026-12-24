"""Wiadomość przekazana dalej: cudza treść, którą osoba pokazuje Kamilowi, a nie jej własne słowa.

Komunikatory z przyciskiem „Przekaż” (Telegram, Discord) podają taką treść jak zwykłą wiadomość tego, kto przekazał.
Bez oznaczenia „tak, wysyłaj” z cudzej wiadomości byłoby zgodą osoby, a „stop” zatrzymałoby jej zlecenie. Kanał
oznacza więc przekazaną treść nagłówkiem (`oznacz`), a miejsca, które pytają o słowa osoby, biorą tylko to, co stoi
przed nim (`bez`, `slowa`). Kamil dalej dostaje całość z nagłówkiem, więc wie, że to materiał.

Tak samo wklejona na kilka stron umowa albo korespondencja: nikt tyle nie pisze sam w jednej wiadomości, więc za słowa
osoby liczy się jej pierwszy akapit („Wyślij to Ani:”), a nie zdania z wklejonej treści."""

from __future__ import annotations

import re
from collections.abc import Iterable

MAX_OD = 100
MAX_WLASNE = 8000  # dłuższa wiadomość to wklejona treść
MAX_AKAPIT = 600
_KRESKI = "-" * 10
# Od nagłówka do końca: w cudzej treści nic już nie może „zamknąć” cytatu i udawać słów osoby.
_PRZEKAZANA = re.compile(
    rf"^{_KRESKI} Przekazana wiadomość(?: \(od: [^\n]*\))? {_KRESKI}[ \t]*(?:\n.*)?\Z", re.M | re.S
)


def oznacz(od: str | None, tresc: str | None, wlasne: str = "") -> str:
    """Własne słowa osoby (gdy są), a pod nimi przekazana treść z nagłówkiem. `od`: autor, gdy go znamy."""
    tresc = (tresc or "").strip()
    if not tresc:
        return wlasne
    kto = " ".join((od or "").split())[:MAX_OD]
    naglowek = f"{_KRESKI} Przekazana wiadomość{f' (od: {kto})' if kto else ''} {_KRESKI}"
    return "\n\n".join(t for t in (wlasne, f"{naglowek}\n{tresc}") if t)


def bez(tekst: str | None) -> str:
    """Tylko to, co osoba napisała sama; pusty tekst, gdy wiadomość jest w całości przekazana. Z wiadomości na kilka
    stron zostaje pierwszy akapit."""
    t = _PRZEKAZANA.sub("", tekst or "").strip() if _KRESKI in (tekst or "") else (tekst or "")
    return t if len(t) <= MAX_WLASNE else t.lstrip().split("\n", 1)[0].strip()[:MAX_AKAPIT]


def slowa(teksty: Iterable[str | None]) -> tuple[str, ...]:
    """Własne słowa z kilku wiadomości, bez pustych."""
    return tuple(w for t in teksty if (w := bez(t)))


def dopisz(tekst: str, *dopiski: str) -> str:
    """Kolejne słowa osoby do jej wiadomości: nad cudzą treścią, żeby nie wyglądały na jej część."""
    m = _PRZEKAZANA.search(tekst)
    wlasne, cudze = (tekst[: m.start()].strip(), m[0]) if m else (tekst, "")
    return "\n\n".join(t for t in (wlasne, *dopiski, cudze) if t).strip()
