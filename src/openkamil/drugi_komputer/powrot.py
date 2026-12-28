"""Wynik zadania z drugiego komputera wraca do rozmowy sam, gdy Kamil już na niego nie czeka.

W wątku komunikatora Kamil dostaje zadanie z powrotem i sam odpowiada. W oknie aplikacji takiego powrotu nie ma, więc
program dopisuje wynik, pliki i karty do tej samej rozmowy. Każdy wynik wraca tak raz, także po ponownym uruchomieniu."""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.jezyk_okna import dwa, wersja

from .laptop import ZYWE, Blad, Laptop

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

CZEKAJ_S = 30.0
ODSTEP_S = 0.5
_pytajacy: Counter[str] = Counter()  # zadania, na których wynik Kamil czeka w tej chwili narzędziem
_pilnowane: set[str] = set()
_blokada = threading.Lock()


@contextmanager
def przy_zadaniu(numer: str) -> Iterator[None]:
    """Kamil czeka na wynik: póki to trwa, wynik nie wraca do rozmowy drugą drogą."""
    with _blokada:
        _pytajacy[numer] += 1
    try:
        yield
    finally:
        with _blokada:
            _pytajacy[numer] -= 1


def pilnuj(lap: Laptop, numer: str, wroc: Any | None = None) -> bool:
    """Osobny wątek na zadanie. `wroc`: powrót do wątku komunikatora (po_tle.PoTle); None: rozmowa w aplikacji.
    False: ktoś już tego pilnuje."""
    with _blokada:
        if numer in _pilnowane:
            return False
        _pilnowane.add(numer)
    threading.Thread(target=_petla, args=(lap, numer, wroc), daemon=True, name=f"drugi-komputer-{numer[:6]}").start()
    return True


def po_starcie(lap: Laptop) -> None:
    """Zadania zlecone z okna aplikacji przed jej zamknięciem. Wątki komunikatora wznawia kolejka (po_tle.py)."""
    for z in lap.zadania():
        if (z.get("skad") or {}).get("aplikacja") and not z.get("oddane"):
            pilnuj(lap, z["numer"])


def _petla(lap: Laptop, numer: str, wroc: Any | None) -> None:
    try:
        while (z := lap.zadanie(numer)) is not None:
            if z.get("oddane"):
                break
            if z["stan"] in ZYWE:
                lap.czekaj(numer, CZEKAJ_S)
                continue
            with _blokada:
                pyta = _pytajacy[numer] > 0
            if pyta:
                time.sleep(ODSTEP_S)
            elif lap.odbierz_raz(numer):
                if wroc is None:
                    do_aplikacji(lap, z)
                else:
                    do_watku(lap, z, wroc)
                return
        if (odwolaj := getattr(wroc, "odwolaj", None)) is not None:
            odwolaj()
    except KeyError:  # zadanie starsze niż 7 dni zniknęło w trakcie
        log.info("drugi komputer: zadania %s już nie ma", numer)
    except Exception:
        log.exception("drugi komputer: wynik zadania %s nie wrócił do rozmowy", numer)
    finally:
        with _blokada:
            _pilnowane.discard(numer)
            _pytajacy.pop(numer, None) if not _pytajacy[numer] else None


def polecenie(numer: str) -> str:
    return (
        f"Zadanie {numer}, które zleciłeś drugiemu komputerowi z tej rozmowy, przestało się tam toczyć. Odbierz je: "
        f"drugi_komputer, akcja czekaj, zadanie {numer}. Potem odpowiedz osobie. Nie zlecaj go drugi raz."
    )


def do_watku(lap: Laptop, z: dict, wroc: Any) -> None:
    puste = lap.katalog_wyniku(z["numer"])
    puste.mkdir(parents=True, exist_ok=True)
    wroc(polecenie(z["numer"]), (), puste)


def pobierz(lap: Laptop, z: dict) -> tuple[list[Path], list[str]]:
    """Pliki z wyniku na tym komputerze oraz nazwy tych, które nie doszły."""
    gotowe, brak = [], []
    for f in z.get("pliki") or []:
        katalog = lap.katalog_wyniku(z["numer"]) / str(f["nr"])
        if katalog.is_dir() and (jest := [p for p in katalog.iterdir() if p.is_file()]):
            gotowe.append(jest[0])
            continue
        try:
            gotowe.append(lap.pobierz(z["numer"], f["nr"], katalog))
        except (Blad, OSError) as e:
            log.warning("drugi komputer: plik %s zadania %s: %s", f["nr"], z["numer"], type(e).__name__)
            brak.append(str(f["nazwa"]))
    return gotowe, brak


def zdanie(z: dict) -> Any:
    """Pierwsza linia wiadomości dla człowieka: co się stało z zadaniem."""
    wzor = {
        "gotowe": "Komputer „{}” skończył zadanie.",
        "czeka_na_zgode": "Komputer „{}” czeka na Twoją zgodę. Karta działa 10 minut.",
        "zatrzymane": "Zadanie na komputerze „{}” zostało zatrzymane.",
        "wygaslo": "Komputer „{}” nie odezwał się na czas, więc zadanie przepadło.",
        "przerwane": "Komputer „{}” przerwał zadanie w trakcie.",
    }.get(z["stan"], "Zadanie na komputerze „{}” się nie udało.")
    return dwa(wzor, z["komputer"])


def do_aplikacji(lap: Laptop, z: dict) -> None:
    from openkamil.rutyny import aplikacja

    from . import karta

    skad = z.get("skad") or {}
    en = bool(skad.get("en"))
    pliki, brak = pobierz(lap, z)
    czesci = [str(wersja(zdanie(z), en))]
    if z.get("tekst") and z["stan"] != "wygaslo":
        czesci.append(str(z["tekst"]))
    if brak:
        nazwy = ", ".join(brak)
        czesci.append(
            str(wersja(dwa("Tych plików nie udało się pobrać: {}. Zostały na tamtym komputerze.", nazwy), en))
        )
    karty = karta.postaw(z) if z["stan"] == "czeka_na_zgode" else []
    kanal = aplikacja.KanalAplikacji()
    nr = kanal.napisz(skad["aplikacja"], "\n\n".join(czesci)) or ""
    pod = aplikacja.Miejsce(aplikacja.KANAL, "", nr, nr)
    if pliki:
        kanal.wyslij_pliki(pod, tuple(pliki))
    for i in karty:
        kanal.karta(pod, i)


class Zlecone:
    """Zadanie na drugim komputerze widziane jak program w tle: „Zatrzymaj” w wątku zatrzymuje je także tam."""

    def __init__(self, lap: Laptop, numer: str):
        self.id, self._lap = numer, lap

    def zatrzymaj(self) -> None:
        def powiedz() -> None:
            try:
                self._lap.zatrzymaj(self.id)
            except (Blad, KeyError) as e:
                log.info("drugi komputer nie potwierdził zatrzymania (%s)", type(e).__name__)

        threading.Thread(target=powiedz, daemon=True, name="drugi-komputer-stop").start()


def zostaw(p: Praca, lap: Laptop, z: dict) -> bool:
    """Kamil przestaje czekać: od teraz wynik wróci do rozmowy sam. False: ta rozmowa nie ma takiej drogi."""
    numer = z["numer"]
    if p.w_tle is None:
        if not p.aplikacja:
            return False
        pilnuj(lap, numer)
        return True
    if numer in _pilnowane:
        return True
    zapowiedz = getattr(p.w_tle, "zapowiedz", None)
    opis = " ".join(z["opis"].split())[:200]
    wroc = zapowiedz(opis, przerwane=_PO_RESTARCIE.format(n=numer)) if zapowiedz is not None else p.w_tle
    if not pilnuj(lap, numer, wroc):
        if zapowiedz is not None:
            wroc.odwolaj()
        return True
    if (ruszyl := getattr(wroc, "ruszyl", None)) is not None:
        ruszyl(Zlecone(lap, numer))
    p.programy_w_tle.append(f"{numer}: {opis}")
    return True


def odebrane(p: Praca, numer: str) -> None:
    """Kamil ma już wynik: odpowiedź nie mówi, że zadanie dalej trwa w tle."""
    p.programy_w_tle[:] = [x for x in p.programy_w_tle if not x.startswith(f"{numer}: ")]


_PO_RESTARCIE = (
    "Aplikacja Kamila uruchomiła się ponownie. Zadanie {n}, które zleciłeś drugiemu komputerowi z tej rozmowy, toczy się "
    "tam dalej. Odbierz je: drugi_komputer, akcja czekaj, zadanie {n}. Nie zlecaj go drugi raz."
)
