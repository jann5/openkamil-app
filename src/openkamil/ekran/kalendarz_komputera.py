"""Kalendarz komputera właściciela, jeden dla wszystkich narzędzi: Kalendarz na Macu albo klasyczny Outlook na Windowsie.

Kto potrzebuje spotkań z tego komputera (wolna pora, przygotowanie do spotkania, stałe zadania), bierze je stąd i nie pyta o
system. Wydarzenia z obu mają te same pola i te same numery odpowiedzi (`mac_apki.wydarzenia`).

Outlook bywa zamknięty, a stałe zadanie zagląda do kalendarza co kilka minut. Dlatego samo go nie otwiera: czyta, gdy program
i tak działa, i pamięta terminy na tydzień naprzód (tytuł i godziny, bez osób i notatek). Zamknięty Outlook nie psuje więc
kartki przed spotkaniem.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import klucz_serwera
from openkamil.config import ustawienia
from openkamil.ekran import system
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

PLIK = "kalendarz_komputera.json"
NAPRZOD = timedelta(days=7)
CZAS_ODCZYTU = 15.0
CZAS_Z_OTWARCIEM = 30.0  # s; tyle potrafi wstawać sam Outlook
SWIEZE_S = 3600  # gdy Outlook jest otwarty, ale chwilowo nie odpowiada
_POLA = ("id", "tytul", "od", "do", "caly_dzien", "powtarza", "stan", "odrzucone", "kalendarz")
ZAMKNIETY_ZA_DLUGO = (
    "Outlook jest zamknięty, a z ostatniego odczytu nie znam już najbliższych spotkań. Otwórz Outlooka na kilka minut albo "
    "podłącz kalendarz w aplikacji OpenKamil (Ustawienia → Aplikacje i poczta → Kalendarz)."
)


def tekst(mac: str, windows: str) -> str:
    """Zdanie w słowach tego komputera."""
    return windows if system.windows() else mac


def nazwa() -> str:
    return tekst("Kalendarz na Macu", "Kalendarz w Outlooku na komputerze")


def dla(p: Praca) -> bool:
    """Tylko komputer człowieka i tylko zlecenia jego właściciela."""
    from openkamil.ekran import narzedzia_ekranu as ne

    return ne.na_komputerze_czlowieka() and ne.wlasciciela(p)


def wydarzenia(od: datetime, do: datetime, nazwy: list[str], *, otworz: bool = True, **opcje: Any) -> list[dict]:
    """Wydarzenia z podanych kalendarzy (pusta lista: ze wszystkich). `otworz`: czy wolno uruchomić zamkniętego Outlooka;
    na Macu kalendarz czyta system, więc niczego się nie otwiera."""
    from openkamil.ekran import mac_apki, windows_apki

    if not system.windows():
        return mac_apki.wydarzenia(od, do, nazwy, **opcje)
    if otworz and "czas" in opcje:
        opcje["czas"] = max(opcje["czas"], CZAS_Z_OTWARCIEM)
    return windows_apki.wydarzenia(od, do, nazwy, otworz=otworz, **opcje)


# --- stałe zadania: Outlook nie jest otwierany, a zamknięty nie przeszkadza ------------------------------------------
def _plik() -> Path:
    return Path(ustawienia().katalog_danych) / PLIK


def odswiez(od: datetime, do: datetime, *, otworz: bool = False) -> list[dict]:
    """Świeże terminy i ich zapis na później."""
    koniec = max(do, od + NAPRZOD)
    w = wydarzenia(od, koniec, [], otworz=otworz, czas=CZAS_ODCZYTU, krotko=True)
    krotkie = [{k: x[k] for k in _POLA if k in x} for x in w]
    dane = {"czytane": time.time(), "do": koniec.timestamp(), "wydarzenia": krotkie}
    klucz_serwera.zapisz(_plik(), json.dumps(dane, ensure_ascii=False).encode())
    return krotkie


def _zapamietane(do: datetime) -> tuple[list[dict], float] | None:
    """(terminy, ile sekund temu czytane); None, gdy zapis nie sięga do `do`."""
    try:
        z = json.loads(klucz_serwera.czytaj(_plik()))
        return (z["wydarzenia"], time.time() - z["czytane"]) if z["do"] >= do.timestamp() else None
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        log.warning("kalendarz komputera: uszkodzony zapis")
        return None


def do_sprawdzania(od: datetime, do: datetime) -> list[dict]:
    """Terminy dla zegara stałych zadań, bez otwierania czegokolwiek na ekranie."""
    from openkamil.ekran import mac_apki, windows_apki

    if not system.windows():
        return mac_apki.wydarzenia(od, do, [], czas=CZAS_ODCZYTU)
    try:
        lista = odswiez(od, do)
    except windows_apki.BrakOutlooka:
        raise
    except BladPamieci as e:
        zamkniety = isinstance(e, windows_apki.OutlookZamkniety)
        z = _zapamietane(do)
        if z is None or not (zamkniety or z[1] < SWIEZE_S):
            raise (BladPamieci(dwa(ZAMKNIETY_ZA_DLUGO)) if zamkniety else e) from e
        lista = z[0]
    return [w for w in lista if w["od"] < do.timestamp() and w["do"] > od.timestamp()]


def sa() -> bool:
    return _plik().exists()


def usun_wszystko() -> None:
    with contextlib.suppress(FileNotFoundError):
        _plik().unlink()
