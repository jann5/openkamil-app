"""Windows: to, o co `dysk` musi zapytać system (foldery człowieka, dyski, Kosz, pliki zajęte, OneDrive).

Na Macu i Linuksie żadna z tych funkcji nie dochodzi do systemu: `dysk` woła je dopiero, gdy `jest()` mówi, że to
Windows, a testy na innym systemie podstawiają pojedyncze wywołania.
"""

from __future__ import annotations

import ctypes
import ntpath
import os
import re
import stat
import sys
import uuid
from pathlib import Path


def jest() -> bool:
    return sys.platform == "win32"


# --- nazwy i ścieżki ------------------------------------------------------------------------------------------------------
ZAKAZANE_ZNAKI = '<>:"/\\|?*'
_ZASTRZEZONE = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])$", re.IGNORECASE)
# Od tylu znaków programy Windowsa bez przedrostka `\\?\` potrafią nie otworzyć ścieżki (granica to 260).
DLUGA = 240
_PRZEDROSTEK, _PRZEDROSTEK_UNC = "\\\\?\\", "\\\\?\\UNC\\"


def zla_nazwa(n: str) -> str | None:
    """Nazwa, której Windows nie przyjmie (CON, NUL, kropka na końcu, `:`): propozycja, która przejdzie. Inaczej None."""
    czysta = "".join("-" if c in ZAKAZANE_ZNAKI or ord(c) < 32 else c for c in n).rstrip(" .") or "plik"
    rdzen, kropka, reszta = czysta.partition(".")
    if _ZASTRZEZONE.match(rdzen.rstrip()):
        czysta = f"{rdzen.rstrip()}_{kropka}{reszta}"
    return None if czysta == n else czysta


def krotka(p: Path | str) -> str:
    """Ścieżka bez przedrostka długich ścieżek: taką widzi człowiek i taką zna Kosz."""
    s = str(p)
    if s.startswith(_PRZEDROSTEK_UNC):
        return "\\\\" + s[len(_PRZEDROSTEK_UNC) :]
    return s.removeprefix(_PRZEDROSTEK)


def dluga(p: Path, *, zawsze: bool = False) -> Path:
    """Ta sama ścieżka w zapisie, który system otworzy mimo długości albo nazwy zastrzeżonej. Poza Windowsem: `p`."""
    if not jest():
        return p
    s = str(p)
    if s.startswith(_PRZEDROSTEK):
        return p
    if not zawsze and len(s) < DLUGA and not any(zla_nazwa(n) for n in p.parts[1:]):
        return p
    if re.match(r"^[A-Za-z]:\\", s):
        return Path(_PRZEDROSTEK + s)
    return Path(_PRZEDROSTEK_UNC + s[2:]) if s.startswith("\\\\") else p


# --- atrybuty -------------------------------------------------------------------------------------------------------------
UKRYTY, SYSTEMOWY = 0x2, 0x4
# „Tylko w chmurze”: otwarcie takiego pliku każe OneDrive (albo innej usłudze) najpierw go pobrać.
_W_CHMURZE = 0x1000 | 0x40000 | 0x400000  # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS
# Błędy Windowsa, którymi kończy się nieudane pobranie pliku z chmury.
BLEDY_CHMURY = frozenset({362, *range(380, 396)})
BLEDY_ZAJETOSCI = frozenset({32, 33})  # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION


def atrybuty(st: os.stat_result) -> int:
    return getattr(st, "st_file_attributes", 0)


def w_chmurze(st: os.stat_result) -> bool:
    return bool(atrybuty(st) & _W_CHMURZE)


def ukryty(p: Path) -> bool:
    """Ukryte w Eksploratorze (AppData, pliki robocze) i pliki systemowe. Folder z samym atrybutem „systemowy” to
    zwykle folder człowieka z własną ikoną, więc zostaje widoczny."""
    try:
        st = dluga(p).lstat()
    except OSError:
        return False
    a = atrybuty(st)
    return bool(a & UKRYTY) or bool(a & SYSTEMOWY and not stat.S_ISDIR(st.st_mode))


def dowiazanie(p: Path) -> bool:
    """Dowiązanie albo złącze (junction): prowadzą w inne miejsce. Pliki i foldery OneDrive też mają znacznik
    „reparse point”, ale nigdzie nie prowadzą, więc nimi nie są."""
    p = dluga(p)
    return p.is_symlink() or os.path.isjunction(p)


# --- katalogi systemowe ---------------------------------------------------------------------------------------------------
_PROGRAMOW = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
_USTAWIEN = ("APPDATA", "LOCALAPPDATA")


def _ze_srodowiska(nazwy: tuple[str, ...]) -> list[Path]:
    return [Path(w) for n in nazwy if (w := os.environ.get(n))]


def katalogi_systemowe() -> list[Path]:
    """Windows, programy i ustawienia programów: Kamil do nich nie zagląda, gdy człowiek udostępnił coś nad nimi."""
    return _ze_srodowiska(_PROGRAMOW + _USTAWIEN)


def za_szeroki(korzen: Path) -> bool:
    """Folderu systemowego nie da się udostępnić: ani całego dysku z Windowsem, ani samych programów czy wszystkich
    kont naraz. Tej samej zasady pilnuje aplikacja przy wyborze."""
    dom = Path.home()
    dysk_systemu = os.environ.get("SystemDrive")
    if korzen == dom.parent or (dysk_systemu and korzen == Path(dysk_systemu + os.sep)):
        return True
    return any(korzen.is_relative_to(k) for k in _ze_srodowiska(_PROGRAMOW))


# --- foldery człowieka i dyski --------------------------------------------------------------------------------------------
_ZNANE = {
    "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
}


class _Guid(ctypes.Structure):
    _fields_ = [("bajty", ctypes.c_ubyte * 16)]


def znany_folder(nazwa: str) -> Path | None:
    """Gdzie Windows naprawdę trzyma Pulpit, Dokumenty albo Pobrane (OneDrive, inny dysk). None: nie odpowiedział."""
    shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
    shell.SHGetKnownFolderPath.restype = ctypes.c_long
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    guid = _Guid.from_buffer_copy(uuid.UUID(_ZNANE[nazwa]).bytes_le)
    wynik = ctypes.c_void_p()
    try:
        if shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(wynik)):
            return None
        return Path(ctypes.wstring_at(wynik.value))
    finally:
        ole.CoTaskMemFree(wynik)


def folder_czlowieka(nazwa: str) -> Path:
    try:
        znaleziony = znany_folder(nazwa)
    except (OSError, AttributeError):
        znaleziony = None
    return znaleziony or Path.home() / nazwa


def domyslne() -> list[Path]:
    """Gdy człowiek nic nie wybrał: katalog domowy i te z trzech folderów, które leżą poza nim."""
    dom = Path.home()
    return [dom, *(k for n in _ZNANE if not (k := folder_czlowieka(n)).is_relative_to(dom))]


_STALY, _SIECIOWY, _WYMIENNY = 3, 4, 2
_RODZAJE = {_STALY: "dysk", _SIECIOWY: "dysk sieciowy", _WYMIENNY: "dysk wymienny"}


def rodzaj_dysku(korzen: str) -> int:
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    k.GetDriveTypeW.argtypes, k.GetDriveTypeW.restype = [ctypes.c_wchar_p], ctypes.c_uint
    return k.GetDriveTypeW(korzen)


def _litery() -> list[str]:
    maska = ctypes.WinDLL("kernel32").GetLogicalDrives()  # type: ignore[attr-defined]
    return [f"{chr(65 + i)}:\\" for i in range(26) if maska >> i & 1]


def _udzial(litera: str) -> str:
    """`\\\\serwer\\udział` pod literą dysku sieciowego; pusty, gdy Windows nie powie."""
    mpr = ctypes.WinDLL("mpr")  # type: ignore[attr-defined]
    bufor, rozmiar = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
    return "" if mpr.WNetGetConnectionW(litera[:2], bufor, ctypes.byref(rozmiar)) else bufor.value


def dyski() -> list[tuple[str, str]]:
    """(litera, opis) każdego dysku, na którym coś może leżeć."""
    wynik = []
    try:
        for litera in _litery():
            rodzaj = rodzaj_dysku(litera)
            if rodzaj not in _RODZAJE:
                continue
            udzial = _udzial(litera) if rodzaj == _SIECIOWY else ""
            wynik.append((litera, f"{_RODZAJE[rodzaj]} {udzial}".strip()))
    except (OSError, AttributeError):
        return []
    return wynik


# --- pliki zajęte ---------------------------------------------------------------------------------------------------------
_USUN, _DZIEL_WSZYSTKO, _ISTNIEJACY, _FOLDERY_TEZ = 0x00010000, 0x7, 3, 0x02000000


def blad_otwarcia(p: Path, dostep: int, dzielenie: int) -> int:
    """Kod błędu Windowsa przy otwarciu z takim dostępem; 0, gdy się udało (i od razu zamknęliśmy)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    uchwyt = k.CreateFileW(str(dluga(p)), dostep, dzielenie, None, _ISTNIEJACY, _FOLDERY_TEZ, None)
    if uchwyt == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error()  # type: ignore[attr-defined]
    k.CloseHandle(uchwyt)
    return 0


def zajety(p: Path) -> bool:
    """Inny program trzyma plik tak, że nie da się go teraz przenieść ani usunąć (Excel, Word, podgląd)."""
    return blad_otwarcia(p, _USUN, _DZIEL_WSZYSTKO) in BLEDY_ZAJETOSCI


# --- Kosz -----------------------------------------------------------------------------------------------------------------
class BladKosza(OSError):
    """Kosz nie przyjął pliku; plik został tam, gdzie był."""


class _Operacja(ctypes.Structure):
    """SHFILEOPSTRUCTW (układ 64-bitowy)."""

    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("wFunc", ctypes.c_uint),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_ushort),
        ("przerwane", ctypes.c_int),
        ("mapowania", ctypes.c_void_p),
        ("tytul", ctypes.c_void_p),
    ]


_USUWANIE = 3  # FO_DELETE
# ALLOWUNDO (do Kosza), NOCONFIRMATION, SILENT, NOERRORUI, WANTNUKEWARNING: gdyby system chciał jednak skasować na stałe,
# zapyta człowieka, zamiast zrobić to po cichu.
_FLAGI = 0x40 | 0x10 | 0x4 | 0x400 | 0x4000


def _do_kosza_systemowego(sciezka: str) -> None:
    shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
    zrodlo = ctypes.create_unicode_buffer(sciezka + "\0")  # lista ścieżek kończy się dwoma zerami
    operacja = _Operacja(wFunc=_USUWANIE, pFrom=ctypes.cast(zrodlo, ctypes.c_void_p), fFlags=_FLAGI)
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    com = ole.CoInitializeEx(None, 2)  # apartament; 0 i 1 to sukces, który trzeba zamknąć
    try:
        kod = shell.SHFileOperationW(ctypes.byref(operacja))
    finally:
        if com in (0, 1):
            ole.CoUninitialize()
    if kod or operacja.przerwane:
        raise BladKosza(f"Kosz nie przyjął pliku (kod Windowsa 0x{kod & 0xFFFFFFFF:X}).")


def _rejestr(klucz: str, nazwa: str, *, maszyna: bool = False) -> int | None:
    import winreg

    galaz = winreg.HKEY_LOCAL_MACHINE if maszyna else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(galaz, klucz) as k:
            return int(winreg.QueryValueEx(k, nazwa)[0])
    except (OSError, ValueError):
        return None


def _guid_woluminu(korzen: str) -> str:
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    bufor = ctypes.create_unicode_buffer(64)
    if not k.GetVolumeNameForVolumeMountPointW(korzen, bufor, 64):
        return ""
    m = re.search(r"\{[0-9a-fA-F-]+\}", bufor.value)
    return m[0] if m else ""


_EXPLORER = r"Software\Microsoft\Windows\CurrentVersion"


def _ustawienia_kosza(korzen: str) -> tuple[bool, int | None]:
    """(czy Kosz jest wyłączony, ile bajtów mieści) dla dysku; None: człowiek nie ustawiał pojemności."""
    zasady = rf"{_EXPLORER}\Policies\Explorer"
    if _rejestr(zasady, "NoRecycleFiles") or _rejestr(zasady, "NoRecycleFiles", maszyna=True):
        return True, None
    wolumin = rf"{_EXPLORER}\Explorer\BitBucket\Volume\{_guid_woluminu(korzen)}"
    if _rejestr(wolumin, "NukeOnDelete"):
        return True, None
    mb = _rejestr(wolumin, "MaxCapacity")
    return False, None if mb is None else mb * 1024**2


def _pojemnosc_dysku(korzen: str) -> int:
    import shutil

    return shutil.disk_usage(korzen).total


def _rozmiar(p: Path) -> int:
    p = dluga(p)
    if not p.is_dir():
        return p.lstat().st_size
    razem = 0
    for katalog, _, pliki in os.walk(p):
        for n in pliki:
            try:
                razem += os.lstat(os.path.join(katalog, n)).st_size
            except OSError:
                continue
    return razem


def _dysk_z_litera(sciezka: str) -> str:
    """`C:\\` dla ścieżki na dysku z literą, pusty dla sieciowej."""
    litera = ntpath.splitdrive(sciezka)[0]
    return litera + "\\" if len(litera) == 2 and litera[1] == ":" else ""


def ma_kosz(p: Path) -> bool:
    """Czy usunięcie tego pliku da się cofnąć z Kosza. Gdy nie (sieć, pendrive, długa ścieżka, za mały albo wyłączony
    Kosz), system skasowałby go na stałe, więc `dysk` odkłada go do folderu zamiast tego."""
    s = krotka(p)
    korzen = _dysk_z_litera(s)
    if not korzen or len(s) >= 260 or zla_nazwa(p.name):
        return False
    try:
        if rodzaj_dysku(korzen) != _STALY:
            return False
        wylaczony, miesci = _ustawienia_kosza(korzen)
        if wylaczony:
            return False
        # Domyślna pojemność to kilka procent dysku; liczymy ostrożnie, bo pomyłka kasuje na stałe.
        granica = miesci if miesci is not None else _pojemnosc_dysku(korzen) // 25
        return _rozmiar(p) < granica
    except (OSError, AttributeError):
        return False


def _oryginalna(dane: bytes) -> str:
    """Stara ścieżka z pliku `$I…` w Koszu (wersja 1: Windows do 8.1, wersja 2: od 10)."""
    wersja = int.from_bytes(dane[:8], "little")
    if wersja == 2 and len(dane) >= 28:
        znakow = int.from_bytes(dane[24:28], "little")
        return dane[28 : 28 + 2 * znakow].decode("utf-16-le", "replace").split("\0")[0]
    if wersja == 1:
        return dane[24:].decode("utf-16-le", "replace").split("\0")[0]
    return ""


def _opisy_w_koszu(korzen: str) -> set[Path]:
    """Pliki `$I…` z Kosza tego dysku. Cudze konta w nim są zamknięte, więc je pomijamy."""
    wynik: set[Path] = set()
    try:
        konta = list(os.scandir(os.path.join(korzen, "$Recycle.Bin")))
    except OSError:
        return wynik
    for konto in konta:
        try:
            with os.scandir(konto.path) as wpisy:
                wynik |= {Path(w.path) for w in wpisy if w.name.startswith("$I")}
        except OSError:
            continue
    return wynik


def _ta_sama(a: str, b: str) -> bool:
    return ntpath.normcase(a) == ntpath.normcase(b)


def do_kosza(p: Path) -> Path | None:
    """Przenosi do Kosza Windowsa i zwraca miejsce, w którym plik teraz leży (żeby dało się go cofnąć). None: plik jest
    w Koszu, ale nie wiemy pod jaką nazwą. Wołaj tylko, gdy `ma_kosz` mówi, że to cofalne."""
    sciezka = krotka(p)
    pelna = krotka(os.path.realpath(sciezka))  # Kosz zapisuje długie nazwy, a nie skróty 8.3
    korzen = _dysk_z_litera(sciezka)
    przed = _opisy_w_koszu(korzen)
    _do_kosza_systemowego(sciezka)
    if os.path.lexists(sciezka):
        raise BladKosza("Kosz nie przyjął pliku: został tam, gdzie był.")
    for opis in sorted(_opisy_w_koszu(korzen) - przed):
        try:
            stara = _oryginalna(opis.read_bytes())
        except OSError:
            continue
        tresc = opis.with_name("$R" + opis.name[2:])
        if (_ta_sama(stara, sciezka) or _ta_sama(stara, pelna)) and os.path.lexists(tresc):
            return tresc
    return None


def zapomnij_w_koszu(tresc: Path) -> None:
    """Po wyjęciu pliku z Kosza zostaje jego opis `$I…`; bez usunięcia Eksplorator pokazywałby pusty wpis."""
    if tresc.name.startswith("$R") and tresc.parent.parent.name.casefold() == "$recycle.bin":
        opis = tresc.with_name("$I" + tresc.name[2:])
        if not os.path.lexists(tresc):
            opis.unlink(missing_ok=True)
