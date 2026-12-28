"""`openkamil polacz`: parowanie właściciela na jego własnym serwerze, bez żadnego ekranu. Kod QR i link w terminalu.

Woła Kamila, który już działa w tym samym kontenerze. Link daje pełny dostęp, więc idzie tylko na wyjście, nie do dziennika,
a nieużyty gaśnie po WAZNOSC_PAROWANIA_S."""

import json
import os
import sys
import time

import segno

from openkamil.config import ustawienia
from openkamil.serwer_wspolny.wewnatrz import Blad, _zapytaj
from openkamil.telefon import WAZNOSC_PAROWANIA_S

CZEKAJ_NA_PRZEKAZNIK_S = 60


def _po_polsku() -> bool:
    return not os.environ.get("OPENKAMIL_JEZYK_TERMINALA", "pl").startswith("en")


def _polaczony(czekaj_s: float) -> bool:
    do = time.monotonic() + czekaj_s
    while not _zapytaj("GET", "/ai/telefon")["polaczony"]:
        if time.monotonic() > do:
            return False
        time.sleep(1)
    return True


def polacz(maszynowo: bool = False, czekaj_s: float = CZEKAJ_NA_PRZEKAZNIK_S) -> int:
    pl = _po_polsku()

    def nie(powod: str, tekst_pl: str, tekst_en: str) -> int:
        print(powod if maszynowo else tekst_pl if pl else tekst_en, file=sys.stderr)
        return 1

    if not ustawienia().serwer_osoby:
        return nie("nie_serwer", "To polecenie działa na własnym serwerze.", "This command works on your own server.")
    wazne_do = int(time.time()) + WAZNOSC_PAROWANIA_S
    try:
        adres = _zapytaj("POST", "/ai/telefon", {"nazwa": "Połączone z terminala", "wlasciciel": True})["adres"]
        jest = _polaczony(czekaj_s)
    except Blad as e:
        if str(e) == "za_duzo_urzadzen":
            return nie(
                str(e),
                "Masz już połączonych tyle urządzeń, ile się da. Odłącz któreś w ustawieniach Kamila.",
                "You already have the maximum number of connected devices. Disconnect one in Kamil’s settings.",
            )
        return nie(
            str(e),
            "Kamil jeszcze nie odpowiada. Spróbuj za minutę.",
            "Kamil is not responding yet. Try again in a minute.",
        )
    if not jest:
        return nie(
            "bez_polaczenia",
            "Kamil działa, ale nie może połączyć się z openkamil.com. Sprawdź internet na tym serwerze.",
            "Kamil is running but cannot reach openkamil.com. Check this server’s internet connection.",
        )
    if maszynowo:
        print(json.dumps({"adres": adres, "wazne_do": wazne_do}))
        return 0
    segno.make(adres, error="l").terminal(compact=True)
    minuty = WAZNOSC_PAROWANIA_S // 60
    print(
        f"\nZeskanuj kod telefonem albo otwórz ten link w przeglądarce:\n\n{adres}\n\n"
        f"Działa przez {minuty} minut. Kto go otworzy, ma pełny dostęp do Kamila, więc nikomu go nie wysyłaj."
        if pl
        else f"\nScan the code with your phone or open this link in a browser:\n\n{adres}\n\n"
        f"It works for {minuty} minutes. Whoever opens it has full access to Kamil, so don’t share it."
    )
    return 0
