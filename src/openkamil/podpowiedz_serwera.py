"""Podpowiedź o serwerze tylko z prawdziwego zdarzenia: coś
ruszyło później albo czekało, bo ten komputer był wyłączony lub uśpiony.

Dowody są dwa, oba z zapisów:
- zegar rutyn w działającym programie stanął na dłużej: komputer spał,
- po starcie programu widać, że komputer włączył się dopiero po ostatnim znaku życia: był wyłączony.
Samo zamknięcie aplikacji, brak sieci, limit AI, brak zgody, błąd i pauza nimi nie są, a bez dowodu jest cisza.

Jedno zdanie dostaje tylko właściciel tego komputera: w spóźnionym wyniku zadania albo przypomnieniu, które i tak idzie
prywatnie, najwyżej raz na 7 dni wspólnie z aplikacją (`GET /podpowiedz-serwera`). „Nie pokazuj” wyłącza na stałe.
Odpowiedzi na wiadomości o serwerze nie mówią, a zdanie nie trafia do historii, którą czyta Kamil. Stan w tabeli Meta.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import urljoin

from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk_okna import Dwujezyczny, dwa
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

PRZERWA_S = spoznienie.PROG_S  # krótsza przerwa w znakach życia to nie uśpienie
ZAPIS_S = 60.0  # jak często znak życia idzie do bazy
ZAPAS_S = 60.0  # pora tuż przed ostatnim znakiem życia: zapis w bazie bywa tyle starszy niż koniec pracy
PAMIEC_S = 7 * 24 * 3600  # tyle wstecz liczą się zdarzenia i tyle trwa cisza po jednej podpowiedzi
MAX_PRZERW = 8
MAX_ZDARZEN = 10  # z zapasem w 512 znakach pola Meta
OFERTA_S, OFERTA_PONOW_S = 3600.0, 300.0

PULS, PRZERWY, ZDARZENIA, STAN = "serwer_puls", "serwer_przerwy", "serwer_zdarzenia", "serwer_podpowiedz"
RUTYNA, PROSBA = "r", "p"
SPOZNIONE_ZADANIA, CZEKALY_PROSBY = "spoznione_zadania", "czekaly_prosby"

_blokada = threading.RLock()
_widziany: float | None = None  # ostatni znak życia tego programu; None: jeszcze żadnego
_zapisany: float | None = None
_oferta: tuple[float, bool] | None = None  # (do kiedy ważne, sprzedaż trwa)


def adres() -> str:
    """Ekran serwera na stronie OpenKamil."""
    return urljoin(ustawienia().strona_telefonu, "?sciezka=serwer")


def zdanie() -> Dwujezyczny:
    return dwa("Żeby Kamil działał też przy wyłączonym komputerze, zobacz [plany serwera]({}).", adres())


# --- zapis -------------------------------------------------------------------------------------------------------------
def _czytaj(klucz: str, domyslne):
    with sesja() as s:
        w = s.get(Meta, klucz)
        wartosc = w.wartosc if w is not None else None
    if wartosc is None:
        return domyslne
    try:
        dane = json.loads(wartosc)
    except ValueError:
        return domyslne
    return dane if isinstance(dane, type(domyslne)) else domyslne


def _zapisz(klucz: str, dane) -> None:
    with sesja() as s:
        s.merge(Meta(klucz=klucz, wartosc=json.dumps(dane, separators=(",", ":"))))


# --- dowód, że komputer był wyłączony ----------------------------------------------------------------------------------
def _wlaczony_od() -> float | None:
    """Kiedy komputer się włączył (sekundy epoki). Uśpienie tego nie zmienia. None: nie da się ustalić."""
    try:
        if sys.platform == "win32":
            import ctypes

            licznik = ctypes.windll.kernel32.GetTickCount64
            licznik.restype = ctypes.c_uint64
            return time.time() - licznik() / 1000
        zegar = time.CLOCK_BOOTTIME if sys.platform.startswith("linux") else time.CLOCK_MONOTONIC
        return time.time() - time.clock_gettime(zegar)
    except (OSError, AttributeError):
        return None


def puls(teraz: datetime) -> None:
    """Znak życia programu (co tik zegara rutyn). Dłuższa przerwa od poprzedniego zostaje zapisana jako czas, gdy
    komputer nie działał."""
    global _widziany, _zapisany
    try:
        if not spoznienie.na_komputerze():
            return
        t = teraz.timestamp()
        with _blokada:
            przerwa = None
            if _widziany is None:  # pierwszy po starcie: liczy się tylko czas do włączenia komputera
                ostatni, start = _czytaj(PULS, 0), _wlaczony_od()
                if ostatni and start is not None and start - ostatni > PRZERWA_S and start <= t:
                    przerwa = (ostatni, start)
            elif t - _widziany > PRZERWA_S:
                przerwa = (_widziany, t)
            _widziany = t
            if przerwa:
                _dopisz_przerwe(*przerwa)
            if przerwa or _zapisany is None or abs(t - _zapisany) >= ZAPIS_S:
                _zapisz(PULS, int(t))
                _zapisany = t
    except Exception:  # noqa: BLE001  (podpowiedź nigdy nie zatrzymuje pracy)
        log.warning("znak życia dla podpowiedzi o serwerze", exc_info=True)


def _dopisz_przerwe(od: float, do: float) -> None:
    przerwy = _czytaj(PRZERWY, [])
    # Mac w uśpieniu budzi się na chwile: krótkie przebudzenia to nadal ta sama przerwa.
    if przerwy and od - przerwy[-1][1] < 2 * PRZERWA_S:
        przerwy[-1][1] = int(do)
    else:
        przerwy.append([int(od), int(do)])
    _zapisz(PRZERWY, przerwy[-MAX_PRZERW:])


def _byl_wylaczony(chwila: float, zapas: float) -> bool:
    return any(od - zapas <= chwila <= do for od, do in _czytaj(PRZERWY, []))


def _zanotuj(rodzaj: str, chwila: float, klucz: str, teraz: float) -> None:
    zdarzenia = [z for z in _czytaj(ZDARZENIA, []) if teraz - z[1] < PAMIEC_S]
    nowe = [rodzaj, int(chwila), klucz]
    if nowe not in zdarzenia:
        zdarzenia.append(nowe)
    _zapisz(ZDARZENIA, zdarzenia[-MAX_ZDARZEN:])


def rutyna_spozniona(rutyna: int, plan: datetime, teraz: datetime) -> bool:
    """Zadanie rusza po porze `plan`. True: bo komputer był wtedy wyłączony (i to zostaje zapisane)."""
    try:
        if not spoznienie.na_komputerze():
            return False
        with _blokada:
            if not _byl_wylaczony(plan.timestamp(), ZAPAS_S):
                return False
            _zanotuj(RUTYNA, plan.timestamp(), str(rutyna), teraz.timestamp())
        return True
    except Exception:  # noqa: BLE001
        log.warning("spóźnione zadanie a podpowiedź o serwerze", exc_info=True)
        return False


def prosba_czekala(od: float, numer: str, teraz: datetime | None = None) -> None:
    """Wiadomość dotarła spóźniona; `od`: od kiedy czekała. Liczy się tylko, gdy to komputer był wtedy wyłączony."""
    try:
        if not spoznienie.na_komputerze():
            return
        teraz = teraz or datetime.now(UTC)
        puls(teraz)  # wiadomość po przebudzeniu bywa szybsza niż zegar rutyn
        with _blokada:
            if _byl_wylaczony(od, PRZERWA_S):
                _zanotuj(PROSBA, od, str(numer)[-10:], teraz.timestamp())
    except Exception:  # noqa: BLE001
        log.warning("spóźniona prośba a podpowiedź o serwerze", exc_info=True)


# --- czy wolno ---------------------------------------------------------------------------------------------------------
def sprzedaz_trwa() -> bool:
    """openkamil.com/serwery/oferta mówi, że serwer da się teraz kupić. Każda wątpliwość: nie."""
    global _oferta
    if _oferta is not None and time.monotonic() < _oferta[0]:
        return _oferta[1]
    try:
        url = urljoin(ustawienia().strona_telefonu, "/serwery/oferta")
        zapytanie = urllib.request.Request(url, headers={"User-Agent": "OpenKamil"})  # noqa: S310
        with urllib.request.urlopen(zapytanie, timeout=3) as r:  # noqa: S310  (stały adres https)
            d = json.load(r)
        trwa, waznosc = d.get("sprzedaz") == "zywa" and d.get("wolne") is True, OFERTA_S
    except Exception:  # noqa: BLE001  (bez sieci albo bez oferty: cisza)
        trwa, waznosc = False, OFERTA_PONOW_S
    _oferta = (time.monotonic() + waznosc, trwa)
    return trwa


def _cisza(stan: dict, teraz: float) -> bool:
    return bool(stan.get("nie")) or teraz - stan.get("pokazana", 0) < PAMIEC_S


def _wlasciciela(m: Miejsce, osoba: str, prywatna: bool) -> bool:
    """Ta wiadomość trafia tylko do właściciela komputera."""
    if m.kanal == "aplikacja":
        return True
    if not prywatna:
        return False
    from openkamil.kanaly import tozsamosc

    return tozsamosc.wlasciciel_w(m.kanal) == (m.zespol, osoba)


def _zajmij(teraz: float) -> dict | None:
    """Bierze jedną podpowiedź tego tygodnia. Zwraca poprzedni stan (do oddania) albo None, gdy nie wolno."""
    with _blokada:
        stan = _czytaj(STAN, {})
        if _cisza(stan, teraz):
            return None
        _zapisz(STAN, {**stan, "pokazana": int(teraz)})
        return stan


@contextmanager
def przy_zdarzeniu(
    gdy: bool,
    m: Miejsce,
    osoba: str,
    prywatna: bool,
    tekst: str,
    jezyk: Callable[[Dwujezyczny], str],
    teraz: datetime | None = None,
) -> Iterator[str]:
    """Treść do wysłania: `tekst`, a gdy `gdy` (spóźnione przez wyłączony komputer) i wolno, z jednym zdaniem o
    serwerze. Wyjątek z wysyłki oddaje tę podpowiedź na później."""
    poprzednio = None
    try:
        if gdy and spoznienie.na_komputerze() and _wlasciciela(m, osoba, prywatna):
            t = (teraz or datetime.now(UTC)).timestamp()
            if not _cisza(_czytaj(STAN, {}), t) and sprzedaz_trwa():
                poprzednio = _zajmij(t)
    except Exception:  # noqa: BLE001
        log.warning("zdanie o serwerze", exc_info=True)
    if poprzednio is None:
        yield tekst
        return
    try:
        yield f"{tekst}\n\n{jezyk(zdanie())}"
    except BaseException:
        with _blokada:
            _zapisz(STAN, poprzednio)
        raise


# --- aplikacja i telefon -----------------------------------------------------------------------------------------------
def dla_aplikacji(teraz: datetime | None = None) -> dict:
    """Odpowiedź `GET /podpowiedz-serwera`. Liczby i daty z zapisów z ostatnich 7 dni są też przy `pokaz` False (ekran
    planu pokazuje własny fakt człowieka)."""
    pusto = {"pokaz": False, "powod": None, "liczba": 0, "od": None, "do": None}
    if not spoznienie.na_komputerze():
        return pusto
    t = (teraz or datetime.now(UTC)).timestamp()
    zdarzenia = [z for z in _czytaj(ZDARZENIA, []) if t - z[1] < PAMIEC_S]
    rutyny = [z for z in zdarzenia if z[0] == RUTYNA]
    wybrane = rutyny or zdarzenia
    if not wybrane:
        return pusto
    chwile = [z[1] for z in wybrane]
    return {
        "pokaz": not _cisza(_czytaj(STAN, {}), t) and sprzedaz_trwa(),
        "powod": SPOZNIONE_ZADANIA if rutyny else CZEKALY_PROSBY,
        "liczba": len(wybrane),
        "od": datetime.fromtimestamp(min(chwile), UTC).isoformat(),
        "do": datetime.fromtimestamp(max(chwile), UTC).isoformat(),
    }


def ustaw(co: str, teraz: datetime | None = None) -> None:
    """„pokazana”, „nie_pokazuj” albo „pokazuj” z aplikacji."""
    with _blokada:
        stan = _czytaj(STAN, {})
        if co == "pokazana":
            stan["pokazana"] = int((teraz or datetime.now(UTC)).timestamp())
        else:
            stan["nie"] = co == "nie_pokazuj"
        _zapisz(STAN, stan)


def staly_przycisk(zespol: str, osoba: str) -> bool:
    """Stałe wejście „Kamil całą dobę” w /kamil w Slacku: tylko właściciel i tylko gdy Kamil jest na jego komputerze."""
    from openkamil.kanaly import tozsamosc

    return spoznienie.na_komputerze() and tozsamosc.wlasciciel_w("slack") == (zespol, osoba)
