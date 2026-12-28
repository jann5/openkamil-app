"""Zgody Windowsa jako wpisy wspólnego mechanizmu (dostepy.py) i odmowy, po których je poznajemy.

Windows nie pyta programów o zgodę na czytanie okien i klikanie. Odmawia gdzie indziej: ochrona folderów przed
ransomware nie wpuszcza do Dokumentów, a program uruchomiony jako administrator nie słucha zwykłego programu."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from functools import partial
from pathlib import Path

from openkamil.dostepy import Dostep
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem

FOLDERY = "foldery"
ADMINISTRATOR = "administrator"
_OCHRONA = r"SOFTWARE\Microsoft\Windows Defender\Windows Defender Exploit Guard\Controlled Folder Access"
_ODMOWA, _PODNIESIENIE = 5, 740  # ERROR_ACCESS_DENIED, ERROR_ELEVATION_REQUIRED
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


def _otworz(adres: str, _naprawa: bool) -> None:
    os.startfile(adres)  # type: ignore[attr-defined]  # noqa: S606 - stały adres ustawień Windowsa


def _nic(_naprawa: bool) -> None:
    raise OSError("tego nie włącza się w ustawieniach")


def _zdanie(tekst: str, en: str) -> Callable[[bool], Dwujezyczny]:
    return lambda _otwarte: z_przekladem(tekst, en)


_KOMPUTER = z_przekladem("na Twoim komputerze", "on your computer")
_WPISY = (
    Dostep(
        id=FOLDERY,
        nazwa=z_przekladem("Kontrolowany dostęp do folderu", "Controlled folder access"),
        po_co=z_przekladem(
            "zapisywać pliki w Dokumentach, na Pulpicie i w innych chronionych folderach",
            "save files in Documents, on the Desktop and in other protected folders",
        ),
        sprawdz=_foldery,
        otworz=partial(_otworz, "windowsdefender://RansomwareProtection"),
        gdzie=_zdanie(
            "Zabezpieczenia Windows › Ochrona przed wirusami i zagrożeniami › Ochrona przed oprogramowaniem wymuszającym "
            "okup: kliknij „Zezwalaj aplikacji na kontrolowany dostęp do folderu” i dodaj OpenKamil",
            "Windows Security › Virus & threat protection › Ransomware protection: click “Allow an app through Controlled "
            "folder access” and add OpenKamil",
        ),
        odnow=_zdanie(
            "Na tej samej liście usuń OpenKamil i dodaj go od nowa („Ostatnio zablokowane aplikacje” podpowie właściwy "
            "plik), potem zamknij OpenKamil i otwórz ponownie.",
            "On the same list, remove OpenKamil and add it again (“Recently blocked apps” suggests the right file), then "
            "quit OpenKamil and open it again.",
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
        gdzie=_zdanie(
            "menu Start: znajdź program, kliknij go prawym przyciskiem i wybierz „Uruchom jako administrator”. Ten jeden "
            "krok należy do Ciebie, Kamil nie dostaje tych praw na stałe",
            "Start menu: find the program, right-click it and choose “Run as administrator”. This one step is yours; "
            "Kamil doesn’t get these rights permanently",
        ),
        odnow=_zdanie(
            "Jeśli to komputer firmowy, prawa administratora może mieć tylko dział IT: poproś ich o ten jeden krok.",
            "If this is a work computer, only the IT department may have administrator rights: ask them for this one step.",
        ),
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
