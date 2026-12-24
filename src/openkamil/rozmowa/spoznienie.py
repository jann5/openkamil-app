"""Spóźnione odpowiedzi: komputer z Kamilem był wyłączony, więc wiadomość czekała w przekaźniku albo pora rutyny minęła.

Dopisek dokłada kod przy wysyłce odpowiedzi (rdzeń rozmowy), nie model: osoba ma wiedzieć, że odpowiedź przyszła
później, bo komputer był wyłączony, a nie że Kamil zwlekał. Zwykłe opóźnienia (sekundy) nie dostają dopisku.

Te dopiski nie mówią o serwerze. Zdanie o nim dokłada czasem podpowiedz_serwera.py, tylko przy spóźnionym zadaniu."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

from openkamil.config import ustawienia
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem

DAWNO_S = 24 * 3600  # prośba czekała na podłączenie tyle albo dłużej: zanim Kamil ją zrobi, pyta, czy nadal
CHWILA_S = 10 * 60  # krótsze czekanie to samo podłączanie: nie ma o czym mówić
PROG_S = 120  # wiadomość dotarła do komputera później niż tyle po napisaniu: odpowiedź jest spóźniona

KONTEKST = "openkamil_spoznione_od"  # klucz w kontekście Bolta (Slack): od kiedy komputer był wyłączony
ODPOWIEDZ = "(Odpowiedź spóźniona: Kamil był wyłączony od {kiedy}.)"
DOCKER = Path("/.dockerenv")  # jest w każdym kontenerze Dockera

_MIESIACE = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def godzina(chwila: datetime, teraz: datetime) -> Dwujezyczny:
    """„18:05”, „wczoraj 18:05” albo „16.12 18:05”, w strefie `chwila` (obie daty w tej samej strefie)."""
    g = f"{chwila.hour}:{chwila.minute:02d}"
    dzis = teraz.astimezone(chwila.tzinfo).date()
    if chwila.date() == dzis:
        return z_przekladem(g, g)
    if chwila.date() == dzis - timedelta(days=1):
        return z_przekladem(f"wczoraj {g}", f"yesterday {g}")
    return z_przekladem(f"{chwila.day}.{chwila.month:02d} {g}", f"{chwila.day} {_MIESIACE[chwila.month - 1]} {g}")


def spoznione_od(
    czas_wiadomosci: float | None, wylaczony_od_ms: object = None, teraz: float | None = None
) -> float | None:
    """Od kiedy komputer był wyłączony (sekundy epoki), gdy wiadomość dotarła później niż PROG_S po napisaniu.
    None: dotarła na czas (albo nie wiadomo kiedy ją napisano).

    `czas_wiadomosci`: kiedy osoba napisała. `wylaczony_od_ms`: ostatni znak życia komputera według przekaźnika
    (milisekundy, przy wiadomościach z jego kolejki). Bez niego liczy się czas wiadomości."""
    if czas_wiadomosci is None or czas_wiadomosci <= 0:
        return None
    teraz = time.time() if teraz is None else teraz
    if teraz - czas_wiadomosci <= PROG_S:
        return None
    if isinstance(wylaczony_od_ms, int | float) and not isinstance(wylaczony_od_ms, bool):
        od = wylaczony_od_ms / 1000
        if 0 < od <= czas_wiadomosci:
            return od
    return czas_wiadomosci


def dopisek_odpowiedzi(od: float, teraz: float | None = None, strefa: tzinfo | None = None) -> str:
    """„(Odpowiedź spóźniona: Kamil był wyłączony od 18:05.)” w czasie tego komputera."""
    teraz = time.time() if teraz is None else teraz
    chwila = datetime.fromtimestamp(od, strefa).astimezone(strefa)
    return ODPOWIEDZ.format(kiedy=godzina(chwila, datetime.fromtimestamp(teraz, strefa).astimezone(strefa)))


def po_przerwie(od: float, teraz: float | None = None, strefa: tzinfo | None = None) -> str:
    """Dla Kamila: od kiedy prośba czekała, aż człowiek podłączy usługę albo konto AI. Pusty napis: ruszyła od razu.

    Prośba rusza wtedy sama, więc człowiek może jej już nie chcieć. Po dobie Kamil pyta zawsze, wcześniej tylko wtedy,
    gdy minął termin, o który chodziło."""
    teraz = time.time() if teraz is None else teraz
    if teraz - od < CHWILA_S:
        return ""
    t = datetime.fromtimestamp(teraz, strefa).astimezone(strefa)
    kiedy = godzina(datetime.fromtimestamp(od, strefa).astimezone(strefa), t)
    czekala = f"Prośba czekała na podłączenie od {kiedy}, teraz jest {t.day}.{t.month:02d} {t.hour}:{t.minute:02d}."
    if teraz - od >= DAWNO_S:
        return (
            f"{czekala} Minęło dużo czasu: zanim cokolwiek zrobisz, zapytaj jednym zdaniem, czy nadal to zrobić, "
            "a resztę zrób dopiero po odpowiedzi."
        )
    return (
        f"{czekala} Jeśli dotyczyła terminu, który już minął, najpierw zapytaj jednym zdaniem, czy nadal to zrobić; "
        "inaczej rób od razu."
    )


def na_komputerze() -> bool:
    """Kamil działa na komputerze człowieka (aplikacja, `openkamil serwer` u siebie), który bywa wyłączony. Nie: nasz
    hosting (bramka, konto AI z hostingu, kontener osoby) ani kontener Dockera na serwerze."""
    u = ustawienia()
    if u.brama_sekret is not None or u.kontener_dedykowany or u.tryb_dostawcow != "client_runtime":
        return False
    return not DOCKER.exists()
