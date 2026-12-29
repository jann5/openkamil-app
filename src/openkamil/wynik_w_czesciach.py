"""Długi wynik narzędzia dla programu, który sam by go uciął.

Niektóre programy AI skracają za długi wynik narzędzia i zapisują całość do pliku, którego zamknięty model nie przeczyta
(np. Gemini powyżej 10 000 bajtów). Adapter podaje wtedy `limit_wyniku`: model dostaje pierwszą część i narzędzie
`dalsza_czesc`, którym bierze resztę. Programy bez limitu nie widzą ani tego narzędzia, ani żadnej zmiany."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

if TYPE_CHECKING:
    from starlette.requests import Request

    from .narzedzia import Praca

NAZWA = "dalsza_czesc"
PARAMETR = "limit_wyniku"
MIN_LIMIT = 4000
ZAPAS = 1500  # na nagłówek części i dopiski dokładane do wyniku
PAMIETANE = 20  # tyle ostatnich długich wyników jednej pracy da się jeszcze doczytać

OPIS = {
    "name": NAZWA,
    "description": (
        "Oddaje następną część długiego wyniku innego narzędzia. Nazwę wyniku i numer części podaje nagłówek poprzedniej "
        "części. Niczego nie uruchamia drugi raz."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "wynik": {"type": "string", "description": "nazwa wyniku z nagłówka, np. w1"},
            "czesc": {"type": "integer", "description": "numer części, od 1"},
        },
        "required": ["wynik", "czesc"],
    },
}


def adres(url: str, limit: int) -> str:
    return f"{url}{'&' if '?' in url else '?'}{urlencode({PARAMETR: limit})}"


def limit(request: Request | None) -> int | None:
    ile = request.query_params.get(PARAMETR, "") if request is not None else ""
    return max(int(ile), MIN_LIMIT) if ile.isascii() and ile.isdigit() else None


def _bajty(tekst: str) -> int:
    return len(tekst.encode("utf-8", "replace"))


def potnij(tekst: str, ile: int) -> list[str]:
    """Części po najwyżej `ile` bajtów, które razem dają dokładnie `tekst`; gdy się da, tną na końcu wiersza."""
    czesci = []
    while _bajty(tekst) > ile:
        kawalek = tekst.encode("utf-8", "replace")[:ile].decode("utf-8", "ignore")
        wiersz = kawalek.rfind("\n") + 1
        if wiersz > len(kawalek) * 3 // 4:
            kawalek = kawalek[:wiersz]
        czesci.append(tekst[: len(kawalek)])
        tekst = tekst[len(kawalek) :]
    return [*czesci, tekst]


def _z_naglowkiem(nazwa: str, nr: int, czesci: list[str]) -> str:
    if nr < len(czesci):
        co = (
            f"Część {nr} z {len(czesci)} długiego wyniku. Następna: {NAZWA} z wynik={nazwa}, czesc={nr + 1}. "
            "Gdy reszta jest potrzebna do zadania, przeczytaj ją, a nie zgaduj."
        )
    else:
        co = f"Część {nr} z {len(czesci)} długiego wyniku, ostatnia."
    return f"[OpenKamil: {co}]\n{czesci[nr - 1]}"


def podziel(p: Praca, tresc: list[dict], ile: int, glowny: int = 0) -> list[dict]:
    """Bloki wyniku mieszczące się w limicie. Skracany jest tylko główny tekst; dopiski i obrazy zostają całe."""
    razem = sum(_bajty(b["text"]) for b in tresc if b["type"] == "text")
    if razem <= ile:
        return tresc
    reszta = razem - _bajty(tresc[glowny]["text"])
    if reszta > ile // 2:  # same dopiski są za długie: dzielimy wszystko razem, z dopiskami na początku
        dopiski = [b["text"] for i, b in enumerate(tresc) if b["type"] == "text" and i != glowny]
        calosc = "\n\n".join([*dopiski, tresc[glowny]["text"]])
        tresc = [{"type": "text", "text": calosc}, *(b for b in tresc if b["type"] != "text")]
        glowny = reszta = 0
    czesci = potnij(tresc[glowny]["text"], ile - max(ZAPAS, reszta + 300))
    p.numer_wyniku += 1
    nazwa = f"w{p.numer_wyniku}"
    p.dlugie_wyniki[nazwa] = czesci
    while len(p.dlugie_wyniki) > PAMIETANE:
        p.dlugie_wyniki.pop(next(iter(p.dlugie_wyniki)))
    return [{**b, "text": _z_naglowkiem(nazwa, 1, czesci)} if i == glowny else b for i, b in enumerate(tresc)]


def oddaj(p: Praca, argumenty: Any) -> tuple[str, bool]:
    a = argumenty if isinstance(argumenty, dict) else {}
    nazwa = str(a.get("wynik") or "").strip()
    czesci = p.dlugie_wyniki.get(nazwa)
    if czesci is None:
        jest = ", ".join(p.dlugie_wyniki) or "żadnego"
        return f"Nie ma już wyniku „{nazwa}”. Są: {jest}. Wywołaj jeszcze raz narzędzie, które go dało.", True
    try:
        nr = int(a.get("czesc"))
    except (TypeError, ValueError):
        nr = 0
    if not 1 <= nr <= len(czesci):
        return f"Wynik {nazwa} ma części od 1 do {len(czesci)}.", True
    return _z_naglowkiem(nazwa, nr, czesci), False
