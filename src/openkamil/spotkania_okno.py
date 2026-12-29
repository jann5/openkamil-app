"""„Przygotuj mnie przed każdym spotkaniem” włączane jednym kliknięciem w oknie aplikacji (Zaplanowane › Gotowe do
włączenia). Zadanie jest to samo, które Kamil zakłada w rozmowie (rutyny/przed_spotkaniem.py); tu jest tylko droga od
przycisku: czy ten komputer ma Kalendarz i czy OpenKamil może go czytać.

Zdania w rozmowie mówią modelowi, które narzędzie wywołać. W oknie klika człowiek, więc brak zgody macOS od razu
pokazuje okienko z pytaniem albo właściwe miejsce w Ustawieniach, a zdanie mówi, co wybrać."""

from __future__ import annotations

import logging
import subprocess

from fastapi import HTTPException

from openkamil.ekran import zgody_mac as zm
from openkamil.rutyny import przed_spotkaniem

log = logging.getLogger(__name__)

JEST, NIE_PYTANO, PROFIL_FIRMY = 3, 0, 1  # EKAuthorizationStatus

STALA_PORA = "Zamiast tego ustaw stałą porę, np. codziennie o 7:30, i poproś o przygotowanie do dzisiejszych spotkań."
BEZ_KALENDARZA = f"Przed spotkaniami Kamil rusza tylko na Macu, bo czyta jego Kalendarz. {STALA_PORA}"
MAC_PYTA = (
    "Mac, na którym działa Kamil, pyta teraz o zgodę na Kalendarz. Wybierz „Zezwól na pełny dostęp” i kliknij „Włącz” "
    "jeszcze raz."
)
W_USTAWIENIACH = (
    "Kamil nie ma zgody na czytanie Kalendarza. Na Macu, na którym działa, otworzyły się Ustawienia systemowe: przy "
    "OpenKamil wybierz „Pełny dostęp” i kliknij „Włącz” jeszcze raz."
)
BLOKUJE_FIRMA = f"Na tym Macu Kalendarz blokuje profil firmy. Poproś o dostęp swój dział IT. {STALA_PORA}"
NIE_ODCZYTAL = (
    "Nie udało się teraz odczytać Kalendarza. Sprawdź, czy na Macu, na którym działa Kamil, nie czeka okienko z "
    "pytaniem o zgodę, i kliknij „Włącz” jeszcze raz."
)
TYLKO_DLA_CIEBIE = (
    "Przygotowanie do spotkania zagląda do poczty i prywatnych rozmów, więc wynik idzie tylko do Ciebie. Wybierz "
    "wiadomość prywatną albo „W aplikacji”."
)
JEDNO_NARAZ = "To zadanie rusza przed spotkaniami. Do obserwowania załóż osobne."


def dostepne() -> bool:
    """Czy na tym komputerze jest co włączać: Mac człowieka, a nie serwer ani konto próbne w przeglądarce."""
    from openkamil.ekran.narzedzia_ekranu import wlaczone

    return wlaczone()


def warunek(minut: int) -> dict:
    """Warunek dla stałego zadania po kliknięciu „Włącz”; gdy Kamil nie może czytać Kalendarza, co zrobić."""
    if not dostepne():
        raise HTTPException(409, BEZ_KALENDARZA)
    _zgoda()
    return {"rodzaj": przed_spotkaniem.RODZAJ, "minut": minut}


def _zgoda() -> None:
    try:
        stan = zm.stan_jxa(zm.KALENDARZ)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        raise nie_odczytal(e) from e
    if stan == JEST:
        return
    if stan == PROFIL_FIRMY:
        raise HTTPException(409, BLOKUJE_FIRMA)
    zm.popros_systemowo(zm.KALENDARZ)
    if stan == NIE_PYTANO:
        raise HTTPException(409, MAC_PYTA)
    try:  # po odmowie macOS nie zapyta drugi raz, więc prowadzą tam Ustawienia
        zm.otworz_ustawienia(zm.KALENDARZ)
    except (OSError, subprocess.SubprocessError) as e:
        raise nie_odczytal(e) from e
    raise HTTPException(409, W_USTAWIENIACH)


def nie_odczytal(e: Exception) -> HTTPException:
    log.warning("kalendarz przed włączeniem zadania: %s", type(e).__name__)
    return HTTPException(409, NIE_ODCZYTAL)
