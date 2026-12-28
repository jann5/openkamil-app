"""Dziennik serwera bez sekretów z adresów: kody dostępu (`?kod=`), kody i stany OAuth (`?code=`, `?state=`) i tokeny
nie trafiają do dziennika dostępu uvicorna. Wartość zastępuje „***”, reszta adresu zostaje, żeby dało się szukać błędów."""

from __future__ import annotations

import copy
import logging
import re
from typing import Any

from openkamil.siec_firmowa import ukryj

# Nazwy parametrów, których wartości są sekretem albo jednorazowym kodem (porównanie bez wielkości liter).
SEKRETNE = ("kod", "code", "state", "token", "access_token", "id_token", "refresh_token", "sekret", "bilet", "haslo")
# Pytania aplikacji co dwie sekundy: udane odpowiedzi zapełniłyby dziennik, więc zostają w nim tylko błędy.
CO_CHWILE = ("/ai/drugi-komputer/pasek",)
CZAS = "%Y-%m-%d %H:%M:%S"

_PARAMETR = re.compile(r"([?&](?:" + "|".join(SEKRETNE) + r")=)[^&#\s]*", re.IGNORECASE)


def bez_sekretow(adres: str) -> str:
    """Adres z ukrytymi wartościami sekretnych parametrów zapytania."""
    return _PARAMETR.sub(r"\1***", adres)


class BezSekretowWAdresie(logging.Filter):
    """Filtr dziennika dostępu uvicorna: argumenty to (klient, metoda, ścieżka z zapytaniem, wersja HTTP, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 5 and args[2] in CO_CHWILE and args[4] == 200:
            return False
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], bez_sekretow(args[2]), *args[3:])
        elif isinstance(record.msg, str) and "?" in record.msg:
            record.msg = bez_sekretow(record.msg)
        return True


class Uchwyt(logging.StreamHandler):
    """Każdy wpis, razem ze śladem błędu, bez hasła do pośrednika sieciowego firmy."""

    def format(self, record: logging.LogRecord) -> str:
        return ukryj(super().format(record))


def konfiguracja_uvicorna() -> dict[str, Any]:
    """Konfiguracja dziennika uvicorna z datą, filtrem sekretów na dzienniku dostępu i wpisami samego Kamila."""
    from uvicorn.config import LOGGING_CONFIG

    k = copy.deepcopy(LOGGING_CONFIG)
    k.setdefault("filters", {})["bez_sekretow"] = {"()": BezSekretowWAdresie}
    k["loggers"]["uvicorn.access"]["filters"] = ["bez_sekretow"]
    for f in k["formatters"].values():
        f["fmt"], f["datefmt"] = f"%(asctime)s {f['fmt']}", CZAS
    # Ostrzeżenia Kamila: bez tego trafiały do dziennika bez daty i bez nazwy modułu.
    k["formatters"]["kamil"] = {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s", "datefmt": CZAS}
    k["handlers"]["kamil"] = {"class": "logging.StreamHandler", "formatter": "kamil", "stream": "ext://sys.stderr"}
    for h in k["handlers"].values():
        h["class"] = "openkamil.logi.Uchwyt"
    k["root"] = {"handlers": ["kamil"], "level": "WARNING"}
    # Przebieg zleceń (dostawca, użyte narzędzia, czasy) bez treści rozmów: bez tego widać było tylko ostrzeżenia.
    k["loggers"]["openkamil"] = {"level": "INFO"}  # wypisuje go „kamil” z korzenia, więc bez drugiego uchwytu
    return k
