"""Nowe urządzenie dostaje dostęp do Kamila na Macu z oknem: kodem QR albo mailem i czterema cyframi.

Konto i przekaźnik traktujemy tak, jakby mogły kłamać: zgoda powstaje i jest sprawdzana na tym komputerze.

- `protokol.py`: klucze, odcisk komputera, wymiana z kodem QR i z cyframi, podpisy zaufanych urządzeń.
- `sejf.py`: tajne dane komputera i numery jednorazowe, zapisane na dysku.
- `poczekalnia.py`: osobne pokoje w przekaźniku dla obcych. Głównego pokoju ani innych urządzeń obcy tam nie pozna.
- `wpuszczanie.py`: kod QR i prośby z cyframi, z limitami.
- `konto.py`: rozmowa z kontem OpenKamil. `komputer.py`: całość razem z decyzjami, wstrzymaniem i odłączaniem.
- `api.py`: okno aplikacji.

Wyłączone, dopóki OPENKAMIL_LACZENIE_URZADZEN nie jest włączone. Wtedy telefony i parowanie działają jak dotąd."""

from __future__ import annotations

import os
import sys

from openkamil.config import ustawienia


def wlaczone() -> bool:
    """Tylko Mac z oknem aplikacji: na serwerze bez ekranu nie ma kto wpisać cyfr ani zobaczyć ostrzeżenia."""
    from openkamil.rozmowa import spoznienie

    return (
        bool(ustawienia().laczenie_urzadzen)
        and sys.platform == "darwin"
        and bool(os.environ.get("OPENKAMIL_URUCHOMIENIE"))  # znak od aplikacji na komputer
        and spoznienie.na_komputerze()
    )
