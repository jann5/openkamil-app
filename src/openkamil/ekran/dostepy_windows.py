"""Zgody Windowsa jako wpisy wspólnego mechanizmu (dostepy.py) i odmowy, po których je poznajemy.

Windows nie pyta programów o zgodę na czytanie okien i klikanie. Odmawia gdzie indziej: ochrona folderów przed
ransomware nie wpuszcza do Dokumentów, a program uruchomiony jako administrator nie słucha zwykłego programu."""

from __future__ import annotations

import os
import re
import tempfile
import time
from functools import partial
from pathlib import Path

from openkamil.dostepy import OKNO, Dostep
from openkamil.jezyk_okna import z_przekladem

FOLDERY = "foldery"
ADMINISTRATOR = "administrator"
_OCHRONA = r"SOFTWARE\Microsoft\Windows Defender\Windows Defender Exploit Guard\Controlled Folder Access"
_ODMOWA, _PODNIESIENIE = 5, 740  # ERROR_ACCESS_DENIED, ERROR_ELEVATION_REQUIRED
RODZAJE = (FOLDERY, ADMINISTRATOR)
OSOBNE = (ADMINISTRATOR,)
CHRONIONE = ("Desktop", "Documents", "Pictures", "Videos", "Music", "OneDrive")


def _rejestr(klucz: str, nazwa: str) -> object:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, klucz) as k:
        return winreg.QueryValueEx(k, nazwa)[0]


def _foldery() -> bool | None:
    """True: ochrona folderów jest wyłączona, więc nikogo nie zatrzymuje. Włączona wpuszcza programy z listy, której
    zwykły program nie przeczyta, stąd None."""
    try:
        return None if _rejestr(_OCHRONA, "EnableControlledFolderAccess") == 1 else True
    except FileNotFoundError:
        return True
    except (OSError, ImportError):
        return None


def _otworz(adres: str, _zgody: tuple[str, ...], _naprawa: bool, ktos: bool) -> str:
    from openkamil.ekran import windows_system as ws

    if not ktos:
        return ""
    przed = ws.okno_z_przodu()
    os.startfile(adres)  # type: ignore[attr-defined]  # noqa: S606 - stały adres ustawień Windowsa
    for _ in range(10):  # ustawienia otwierają się bez potwierdzenia, więc patrzymy, czy coś naprawdę stanęło z przodu
        time.sleep(0.3)
        if ws.okno_z_przodu() not in (przed, 0):
            return OKNO
    return ""


def _nic(*_: object) -> str:
    return ""


# Ochrona nie mówi zwykłemu programowi, kogo wpuszcza, więc czekające zadanie sprawdza to próbą zapisu. Każda nieudana
# to powiadomienie Windowsa, stąd coraz rzadziej: po 2, 10 i 60 minutach, potem raz na dobę.
_ODSTEPY_S = (120, 600, 3600, 86400)
_proby: list[float] = []  # kiedy były; po ponownym uruchomieniu OpenKamil liczymy od nowa


def czekanie(rodzaj: str) -> tuple[bool | None, bool] | None:
    if rodzaj != FOLDERY:
        return None
    teraz = time.time()
    if _proby and teraz - _proby[-1] < _ODSTEPY_S[min(len(_proby), len(_ODSTEPY_S)) - 1]:
        return None, False
    jest = _foldery() or _da_sie_zapisac()
    if jest:
        _proby.clear()
    else:
        _proby.append(teraz)
    return jest, False


def _da_sie_zapisac() -> bool:
    try:
        with tempfile.TemporaryFile(prefix=".openkamil-", dir=Path.home() / "Documents"):
            return True
    except OSError:
        return False


_KOMPUTER = z_przekladem("na Twoim komputerze", "on your computer")
_WPISY = (
    Dostep(
        id=FOLDERY,
        nazwa=z_przekladem("Kontrolowany dostęp do folderu", "Controlled folder access"),
        po_co=z_przekladem("zapisywać pliki w Dokumentach i na Pulpicie", "save files in Documents and on the Desktop"),
        sprawdz=_foldery,
        otworz=partial(_otworz, "windowsdefender://RansomwareProtection"),
        gdzie=z_przekladem(
            "Zabezpieczenia Windows › Ochrona przed oprogramowaniem wymuszającym okup › „Zezwalaj aplikacji na "
            "kontrolowany dostęp do folderu”: dodaj OpenKamil",
            "Windows Security › Ransomware protection › “Allow an app through Controlled folder access”: add OpenKamil",
        ),
        odnow=lambda _okno: z_przekladem(
            "Na tej samej liście usuń OpenKamil i dodaj go od nowa: „Ostatnio zablokowane aplikacje” podpowie właściwy "
            "plik.",
            "On the same list, remove OpenKamil and add it again: “Recently blocked apps” suggests the right file.",
        ),
        system="Windowsa",
        komputer=_KOMPUTER,
    ),
    Dostep(
        id=ADMINISTRATOR,
        nazwa=z_przekladem("Uruchom jako administrator", "Run as administrator"),
        po_co=z_przekladem(
            "zmieniać ustawienia i programy, które Windows zostawia administratorowi",
            "change settings and programs that Windows reserves for the administrator",
        ),
        sprawdz=lambda: None,
        otworz=_nic,
        gdzie=z_przekladem(
            "W menu Start znajdź ten program, kliknij go prawym przyciskiem i wybierz „Uruchom jako administrator”. Na "
            "komputerze firmowym może to zrobić tylko dział IT.",
            "In the Start menu, find that program, right-click it and choose “Run as administrator”. On a work computer "
            "only the IT department may be able to do that.",
        ),
        odnow=lambda _okno: z_przekladem("", ""),
        w_zestawie=False,
        na_stale=False,
        system="Windowsa",
        komputer=_KOMPUTER,
    ),
)


def wszystkie() -> dict[str, Dostep]:
    return {d.id: d for d in _WPISY}


# Kody zostają te same w każdym języku Windowsa; zdania są w dwóch, które mówi OpenKamil.
_PODNIES = re.compile(r"\b740\b.*elevat|requires elevation|wymaga podniesienia uprawnień|0x800702E4", re.I)
_BRAK_DOSTEPU = re.compile(r"0x80070005|Access (?:is denied|to the path)|Odmowa dostępu|UnauthorizedAccess", re.I)
_SCIEZKA = re.compile(r"[A-Za-z]:\\[^\n'\"<>|]+")


def z_tekstu(tekst: str) -> str | None:
    if _PODNIES.search(tekst):
        return ADMINISTRATOR
    if not _BRAK_DOSTEPU.search(tekst):
        return None
    return next((id_ for m in _SCIEZKA.finditer(tekst) if (id_ := _z_miejsca(m[0]))), None)


def z_przerwanego(_polecenie: str) -> None:
    """Windows niczego nie wstrzymuje do kliknięcia: odmawia od razu."""


def z_pliku(e: OSError) -> str | None:
    kod = getattr(e, "winerror", None)
    if kod == _PODNIESIENIE:
        return ADMINISTRATOR
    return _z_miejsca(str(e.filename)) if kod == _ODMOWA and e.filename else None


def _z_miejsca(plik: str) -> str | None:
    """Chroniony folder człowieka tylko przy włączonej ochronie: bez niej odmawia coś innego, np. otwarty plik."""
    p = plik.replace("/", "\\").casefold()
    dom = str(Path.home()).replace("/", "\\").casefold().rstrip("\\")
    if any(p.startswith(f"{dom}\\{k.casefold()}") for k in CHRONIONE):
        return FOLDERY if _foldery() is None else None
    systemowe = (os.environ.get("SystemRoot") or r"C:\Windows", r"C:\Program Files", r"C:\ProgramData")
    return ADMINISTRATOR if any(p.startswith(k.casefold()) for k in systemowe) else None
