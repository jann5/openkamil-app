"""Czy działanie w ogóle doszło do usługi. Od tego zależy, czy wolno je powtórzyć bez sprawdzania."""

from __future__ import annotations

import urllib.error

# Slack zaczął pracę i się pogubił: wpis albo plik mógł już trafić do wątku
POGUBIONE_SLACKA = frozenset({"internal_error", "fatal_error", "request_timeout", "service_unavailable"})


def bez_sieci(e: BaseException) -> bool:
    """Czy prośba w ogóle nie doszła (wtedy ponowienie na pewno nie zrobi tego drugi raz). Slack i Teams oddają błąd
    urllib wprost, Telegram i Discord owijają go własnym (zostaje w __context__). Odpowiedź serwera (HTTPError) i cisza
    po wysłaniu (TimeoutError) to nie to."""
    return any(
        isinstance(blad, urllib.error.URLError) and not isinstance(blad, urllib.error.HTTPError)
        for blad in (e, e.__context__)
    )


def za_ile(e: BaseException) -> float | None:
    """Usługa na pewno nie przyjęła wpisu, ale prosi, żeby spróbować później (limit, przerwa, skrzynka do naprawy): za
    ile sekund. None: nic takiego nie powiedziała."""
    za = getattr(e, "czekaj", None)
    odp = getattr(e, "response", None)
    if za is None and getattr(odp, "status_code", None) == 429:  # Slack
        za = (getattr(odp, "headers", None) or {}).get("Retry-After") or 30
    try:
        return None if za is None else float(za)
    except (TypeError, ValueError):
        return 30.0


def chwilowe(e: BaseException) -> bool:
    """Na pewno nie doszło i za chwilę może się udać: brak sieci, krótki limit, przerwa serwera."""
    return bez_sieci(e) or ((za := za_ile(e)) is not None and za <= 60)


def moglo_dojsc(e: BaseException) -> bool:
    """Czy po tym błędzie wpis mógł jednak pójść: cisza po wysłaniu, błąd po stronie usługi (kod 5xx, odpowiedź bez
    kodu) albo odmowa dopiero przy dalszej części długiego wpisu (`moze_poszlo`). Odmowa z kodem 4xx to pewne „nie poszło”."""
    if getattr(e, "moze_poszlo", False):
        return True
    if bez_sieci(e) or za_ile(e) is not None:
        return False
    kod = getattr(e, "kod", None)
    if kod is None and (odp := getattr(e, "response", None)) is not None:  # Slack: odmowa przychodzi z kodem 200
        kod = getattr(odp, "status_code", None)
        if kod == 200:
            return odp.get("error") in POGUBIONE_SLACKA
    return kod is None or kod >= 500


def moze_poszlo[E: Exception](e: E) -> E:
    """Oznacza błąd, przy którym wpis (albo jego początek) mógł już pójść, choć kod tego nie mówi."""
    e.moze_poszlo = True  # type: ignore[attr-defined]
    return e
