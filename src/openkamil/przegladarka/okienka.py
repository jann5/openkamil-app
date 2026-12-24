"""Okienka stron (alert, confirm, prompt i „opuścić stronę?”) na kartach jednej przeglądarki sterowanej przez DevTools.

Otwarte okienko zatrzymuje całą stronę. Zwykły komunikat zamykamy od razu, a jego treść dostaje Kamil. Pytanie czeka na
odpowiedź: Kamil widzi je jako odczyt z numerami przycisków. W oknie aplikacji to samo robi desktop/okienka-strony.js.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from urllib.parse import urlsplit

MAKS_TEKST = 1000
MAKS_KOMUNIKATOW = 10
_TYPY = {"confirm": "pytanie", "prompt": "pole", "beforeunload": "wyjscie"}


class Okienka:
    def __init__(self) -> None:
        self._otwarte: dict[str, dict] = {}  # karta -> okienko
        self._komunikaty: dict[str, list[str]] = {}

    def otwarte(self, karta: str) -> dict | None:
        return self._otwarte.get(karta)

    def zamkniete(self, karta: str) -> None:
        self._otwarte.pop(karta, None)

    def komunikaty(self, karta: str) -> list[str]:
        """Treść komunikatów od poprzedniego pytania o nie."""
        return self._komunikaty.pop(karta, [])

    def zdarzenie(self, karta: str, m: dict, zamknij_komunikat: Callable[[], object]) -> dict | None:
        """Zdarzenie DevTools z tej karty. Zwraca okienko, które właśnie zatrzymało stronę."""
        if m.get("method") == "Page.javascriptDialogClosed":
            self.zamkniete(karta)
        if m.get("method") != "Page.javascriptDialogOpening":
            return None
        d = m.get("params") or {}
        tekst = str(d.get("message") or "")[:MAKS_TEKST]
        typ = _TYPY.get(str(d.get("type")))
        if typ is None:
            zamknij_komunikat()
            self._komunikaty[karta] = [*self._komunikaty.get(karta, []), tekst][-MAKS_KOMUNIKATOW:]
            return None
        self._otwarte[karta] = {
            "id": secrets.token_hex(4),
            "typ": typ,
            "tekst": tekst,
            "domyslny": str(d.get("defaultPrompt") or "")[:MAKS_TEKST],
            "strona": urlsplit(str(d.get("url") or "")).hostname or "",
        }
        return self._otwarte[karta]
