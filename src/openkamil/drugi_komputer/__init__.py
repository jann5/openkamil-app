"""Drugi komputer tej samej osoby: prośba z laptopa wykonana przez Kamila na komputerze w domu.

- `protokol.py`: kod parowania, cyfry na obu ekranach, dozwolone wiadomości i ich pola.
- `dom.py`: strona, która przyjmuje zlecenia. `laptop.py`: strona, która zleca.
- `wykonanie.py`: praca nad zleceniem w domu. `granice.py`: czego zlecenie z drugiego komputera nie może użyć.
- `narzedzie.py`: jedno narzędzie Kamila na laptopie. `karta.py`: karta z domu odbita na laptopie.
  `powrot.py`: wynik, który wraca do rozmowy sam.
- `zgoda_systemu.py`: Touch ID albo hasło przy groźnych kartach.

Droga jest ta sama co telefonu: przekaźnik widzi tylko szyfrogram. Funkcja jest wyłączona, dopóki
OPENKAMIL_DRUGI_KOMPUTER nie jest włączone."""

from __future__ import annotations

from openkamil.config import ustawienia


def wlaczone() -> bool:
    """Tylko komputer jednej osoby: na serwerze zespołu nie wiadomo, czyj byłby ten drugi komputer."""
    u = ustawienia()
    return bool(u.drugi_komputer) and u.brama_sekret is None
