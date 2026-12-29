"""Jeden wspólny obiekt na cały proces.

Samo `lru_cache` przy pierwszym użyciu z kilku wątków naraz buduje obiekt kilka razy i każdemu wątkowi oddaje inny.
Okno aplikacji po starcie pyta serwer kilkoma żądaniami jednocześnie, więc obiekt z własnym stanem (trwające pobieranie,
sesje logowania) musi powstać dokładnie raz, a pozostałe wątki czekają na ten sam."""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import lru_cache, wraps


def jeden_na_proces[T](zbuduj: Callable[[], T]) -> Callable[[], T]:
    blokada, pamietany = threading.RLock(), lru_cache(zbuduj)

    @wraps(zbuduj)
    def daj() -> T:
        with blokada:
            return pamietany()

    daj.cache_clear = pamietany.cache_clear
    return daj
