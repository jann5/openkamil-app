"""Co naprawi połączenie z komunikatorem: krótki kod obok zdania, żeby okno powiedziało to samo w swoim języku.

Wspólne dla botów, które firma zakłada sama (Telegram, Discord). Kody:
klucz: komunikator nie przyjmuje kodu bota; wyglad: wklejono coś, co nie jest kodem bota; gdzie_indziej: bota używa
inny program; siec: brak połączenia; poczekaj: komunikator chwilowo odmawia; publiczny, kod_oauth, tresc: jedno
ustawienie w panelu komunikatora; aktualizacja: komunikator wymaga nowszej aplikacji; zapis: wiadomości przychodzą, ale
dysk tego komputera nie przyjmuje ustawień.
"""

from __future__ import annotations

from typing import Literal

from openkamil.zdania_serwera import tu

Krok = Literal[
    "klucz",
    "wyglad",
    "gdzie_indziej",
    "siec",
    "poczekaj",
    "publiczny",
    "kod_oauth",
    "tresc",
    "aktualizacja",
    "zapis",
]
BLEDY_SIECI = 3  # tyle nieudanych prób z rzędu, zanim aplikacja powie „Sprawdź internet”


class BladPolaczenia(Exception):
    """Komunikat dla człowieka (co zrobić dalej) i krok, po którym okno mówi to swoimi słowami."""

    def __init__(self, tekst: str, krok: Krok):
        super().__init__(tu(tekst))
        self.krok: Krok = krok


def krok_z_kodu(kod: int | None) -> Krok:
    """Odpowiedź serwera komunikatora (None: w ogóle nie odpowiedział) → co dalej."""
    if kod is None:
        return "siec"
    return {401: "klucz", 409: "gdzie_indziej"}.get(kod, "poczekaj")  # type: ignore[return-value]
