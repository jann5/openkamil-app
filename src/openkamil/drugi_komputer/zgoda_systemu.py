"""Potwierdzenie systemem przed groźną kartą: Touch ID albo hasło do Maca. Okno rysuje system, więc Kamil, który umie
klikać na ekranie, nie potwierdzi za człowieka.

Bez wsparcia na tym komputerze odpowiedź brzmi `NIE_UMIEM`: kartę zatwierdza się wtedy w domu albo na telefonie."""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any

from openkamil.jezyk_okna import dwa, wersja

log = logging.getLogger(__name__)

TAK, NIE, NIE_UMIEM = "tak", "nie", "nie_umiem"
CZAS_S = 90.0
_WLASCICIEL_KOMPUTERA = 2  # LAPolicyDeviceOwnerAuthentication: Touch ID, zegarek albo hasło
_jedno_okno = threading.Lock()


def _kontekst() -> Any:
    """Świeży LAContext: wcześniejsze potwierdzenie nie może starczyć na następną kartę."""
    import objc

    klasy: dict[str, Any] = {}
    objc.loadBundle(
        "LocalAuthentication", klasy, bundle_path="/System/Library/Frameworks/LocalAuthentication.framework"
    )
    objc.registerMetaDataForSelector(
        b"LAContext",
        b"evaluatePolicy:localizedReason:reply:",
        {
            "arguments": {
                4: {
                    "callable": {
                        "retval": {"type": b"v"},
                        "arguments": {0: {"type": b"^v"}, 1: {"type": b"Z"}, 2: {"type": b"@"}},
                    }
                }
            }
        },
    )
    objc.registerMetaDataForSelector(
        b"LAContext", b"canEvaluatePolicy:error:", {"arguments": {3: {"type_modifier": b"o"}}}
    )
    k = klasy["LAContext"].alloc().init()
    k.setTouchIDAuthenticationAllowableReuseDuration_(0)
    return k


def umie() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        return bool(_kontekst().canEvaluatePolicy_error_(_WLASCICIEL_KOMPUTERA, None)[0])
    except Exception:
        log.info("Ten komputer nie umie potwierdzić człowieka", exc_info=True)
        return False


def potwierdz(co: str, *, czas_s: float = CZAS_S) -> str:
    """Pokazuje okno systemu i czeka na człowieka. `co` kończy zdanie systemu: „OpenKamil próbuje …”."""
    if not umie():
        return NIE_UMIEM
    if not _jedno_okno.acquire(blocking=False):
        return NIE  # jedno okno już wisi: drugie nie zastąpi go po cichu
    try:
        k = _kontekst()
        koniec, wynik = threading.Event(), [False]

        def odpowiedz(ok: bool, _blad: Any) -> None:
            wynik[0] = bool(ok)
            koniec.set()

        k.evaluatePolicy_localizedReason_reply_(_WLASCICIEL_KOMPUTERA, co[:300], odpowiedz)
        if not koniec.wait(czas_s):
            k.invalidate()  # zamyka okno; późniejsze „tak” już się nie liczy
            return NIE
        return TAK if wynik[0] else NIE
    except Exception:
        log.warning("Potwierdzenie systemem nie doszło do skutku", exc_info=True)
        return NIE
    finally:
        _jedno_okno.release()


def powod(tytul: str, en: bool = False) -> str:
    """Koniec zdania w oknie systemu, w języku karty."""
    return str(wersja(dwa("zatwierdzić na drugim komputerze: {}", tytul), en))
