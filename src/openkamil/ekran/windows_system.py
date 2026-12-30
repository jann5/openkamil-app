"""Wywołania Windowsa dla `ekran/windows.py`: okna, mysz, klawiatura, schowek, zrzut i UI Automation.

Same małe funkcje bez decyzji; decyzje są w `ekran/windows.py`. Import działa na każdym systemie (testy podstawiają ten
moduł), a biblioteki Windowsa ładują się przy pierwszym użyciu.

UI Automation to interfejs dostępności Windowsa, ten sam, z którego korzystają czytniki ekranu. Nie wymaga zgody w
ustawieniach. Wszystko idzie przez jeden wątek (`na_watku`): ma własny COM, prawdziwe piksele na każdym ekranie
(skalowanie 125-200%) i limit czasu, więc zawieszony program nie zatrzymuje Kamila.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import hashlib
import os
import queue
import re
import subprocess  # noqa: S404 - otwieranie programów i plików wskazanych przez narzędzia
import sys
import threading
import time
from ctypes import wintypes as wt
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

CZAS_S = 30.0


class BladSystemu(RuntimeError):
    """Windows odmówił albo program nie odpowiada; treść idzie do narzędzia."""


@dataclass
class Okno:
    hwnd: int
    pid: int
    tytul: str
    klasa: str
    exe: str  # pełna ścieżka programu albo "", gdy Windows jej nie podaje
    opis: str  # nazwa programu dla człowieka, np. „Microsoft Excel”, „Notatnik”
    zminimalizowane: bool = False
    wlasciciel: int = 0  # okno, nad którym stoi okienko


@dataclass
class El:
    """Element okna z chwili odczytu. `com` to uchwyt do działania na nim."""

    typ: int
    nazwa: str = ""
    wartosc: str = ""
    haslo: bool = False
    ramka: tuple[int, int, int, int] | None = None  # x, y, szerokość, wysokość w pikselach
    poza_ekranem: bool = False
    aktywny: bool = True
    autoid: str = ""
    klasa: str = ""
    framework: str = ""
    skrot: str = ""  # klawisz dostępu, np. „Alt+Z”
    rodzaj: str = ""  # nazwa rodzaju w języku systemu, np. „okno dialogowe”
    opis: str = ""
    pid: int = 0
    hwnd: int = 0
    id: tuple[int, ...] = ()
    okno: int = 0  # okno najwyższego poziomu, z którego go odczytano (ustawia ekran/windows.py)
    com: Any = field(default=None, repr=False)


# --- jeden wątek na wszystko ------------------------------------------------------------------------------------------
_lokalne = threading.local()  # biblioteki i zlecenie tego wątku


class _Zlecenie:
    """Jedna czynność dla wątku ekranu. `porzucone`: minął czas i narzędzie już odpowiedziało, że się nie udało."""

    def __init__(self, f: Callable[[], Any]) -> None:
        self.f, self.wynik, self.porzucone = f, queue.SimpleQueue(), False


def _jeszcze_czekaja() -> None:
    """Przed wszystkim, co zmienia ekran. Program, który odwiesił się po czasie, oddaje sterowanie porzuconej
    czynności: bez tego pisałaby i klikała dalej, w okno, w którym jest już ktoś inny."""
    zlecenie = getattr(_lokalne, "zlecenie", None)
    if zlecenie is not None and zlecenie.porzucone:
        raise BladSystemu("minął czas na tę czynność, więc jej nie kończę")


class _Watek:
    def __init__(self) -> None:
        self.kolejka: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._petla, name="ekran-windows", daemon=True).start()

    def _petla(self) -> None:
        with contextlib.suppress(Exception):
            _prawdziwe_piksele()
        while True:
            z = self.kolejka.get()
            if z is None:
                return
            if z.porzucone:  # czekało za zawieszonym programem
                continue
            _lokalne.zlecenie = z
            try:
                z.wynik.put((True, z.f()))
            except BaseException as e:  # noqa: BLE001 - błąd wraca do wątku, który pytał
                z.wynik.put((False, e))


_watek: _Watek | None = None
_watek_blokada = threading.Lock()


def na_watku(f: Callable[[], Any], czas: float = CZAS_S) -> Any:  # noqa: ANN401
    """Wykonaj `f` w wątku ekranu. Gdy program nie odpowiada, wątek zostaje porzucony, a następne wywołanie ma nowy.
    Porzucony kończy przy pierwszej próbie zmiany czegokolwiek na ekranie (`_jeszcze_czekaja`)."""
    global _watek
    if threading.current_thread().name == "ekran-windows":
        return f()
    with _watek_blokada:
        _watek = watek = _watek or _Watek()
    zlecenie = _Zlecenie(f)
    watek.kolejka.put(zlecenie)
    try:
        dobrze, co = zlecenie.wynik.get(timeout=czas)
    except queue.Empty:
        zlecenie.porzucone = True
        with _watek_blokada:
            if _watek is watek:
                _watek = None
        watek.kolejka.put(None)
        raise BladSystemu(f"program nie odpowiedział przez {czas:.0f} s") from None
    if dobrze:
        return co
    raise co


def _bez_com(f: Callable[..., Any]) -> Callable[..., Any]:
    """COMError z UI Automation (element zniknął, program nie odpowiada) jako BladSystemu z powodem po polsku."""

    @functools.wraps(f)
    def opakowane(*a: Any) -> Any:  # noqa: ANN401
        for proba in range(3):
            try:
                return f(*a)
            except Exception as e:
                if type(e).__name__ != "COMError":  # nie jest ani OSError, ani RuntimeError
                    raise
                if proba == 2 or getattr(e, "hresult", 0) & 0xFFFFFFFF not in _ZAJETY:
                    raise BladSystemu(_opis_com(e)) from e
            time.sleep(0.15)
        return None

    return opakowane


# Program jest akurat w środku obsługi zdarzenia i odrzucił pytanie, zanim je wykonał: za chwilę odpowie.
_ZAJETY = {0x8001010D, 0x80010001, 0x8001010A}


def _opis_com(e: Any) -> str:  # noqa: ANN401
    kod = getattr(e, "hresult", 0) & 0xFFFFFFFF
    znane = {
        **dict.fromkeys(_ZAJETY, "program jest zajęty i nie przyjął pytania"),
        0x80040201: "tego elementu już nie ma w oknie",
        0x80040200: "ten element jest nieaktywny",
        0x80131505: "program nie odpowiedział na czas",
        0x80070005: "Windows odmówił dostępu do tego okna",
    }
    return znane.get(kod) or f"{(getattr(e, 'text', None) or 'program odmówił').strip()} (0x{kod:08X})"


# --- biblioteki --------------------------------------------------------------------------------------------------------
@functools.cache
def _dll(nazwa: str) -> Any:  # noqa: ANN401
    return ctypes.WinDLL(nazwa, use_last_error=True)


def _f(dll: str, nazwa: str, wynik: Any, *argumenty: Any) -> Any:  # noqa: ANN401
    f = getattr(_dll(dll), nazwa)
    f.restype, f.argtypes = wynik, list(argumenty)
    return f


def _blad(co: str) -> BladSystemu:
    kod = ctypes.get_last_error()
    return BladSystemu(f"{co}: {ctypes.FormatError(kod).strip()} (kod {kod})" if kod else co)


def _prawdziwe_piksele() -> None:
    """Ten wątek widzi prawdziwe piksele każdego ekranu (per monitor v2, od Windows 10 1703)."""
    _f("user32", "SetThreadDpiAwarenessContext", ctypes.c_void_p, ctypes.c_void_p)(ctypes.c_void_p(-4))


# --- okna --------------------------------------------------------------------------------------------------------------
def _napis_okna(funkcja: str, hwnd: int, limit: int = 512) -> str:
    b = ctypes.create_unicode_buffer(limit)
    _f("user32", funkcja, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)(hwnd, b, limit)
    return b.value


def klasa_okna(hwnd: int) -> str:
    return _napis_okna("GetClassNameW", hwnd)


def pid_okna(hwnd: int) -> int:
    pid = wt.DWORD()
    _f("user32", "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _program_w_ramce(hwnd: int) -> int:
    """Program ze Sklepu (np. Kalkulator) stoi w oknie systemu ApplicationFrameHost: oddaje numer samego programu."""
    dziecko = _f("user32", "FindWindowExW", wt.HWND, wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR)(
        hwnd, None, "Windows.UI.Core.CoreWindow", None
    )
    return pid_okna(dziecko) if dziecko else pid_okna(hwnd)


def _ukryte(hwnd: int) -> bool:
    """Okno uśpione przez system albo z innego pulpitu wirtualnego (DWMWA_CLOAKED)."""
    stan = wt.DWORD()
    with contextlib.suppress(OSError, AttributeError):
        f = _f("dwmapi", "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD)
        if f(hwnd, 14, ctypes.byref(stan), 4) == 0:
            return bool(stan.value)
    return False


def _przezroczyste(hwnd: int) -> bool:
    """Okno otwarte, którego nikt nie widzi ani nie kliknie: krycie 0 i mysz przechodzi na wylot (np. strony Kamila w tle)."""
    styl = int(_f("user32", "GetWindowLongW", ctypes.c_long, wt.HWND, ctypes.c_int)(hwnd, -20))
    if styl & 0x80020 != 0x80020:  # WS_EX_LAYERED | WS_EX_TRANSPARENT
        return False
    krycie, znaczniki = wt.BYTE(255), wt.DWORD()
    f = _f("user32", "GetLayeredWindowAttributes", wt.BOOL, wt.HWND, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    return bool(
        f(hwnd, None, ctypes.byref(krycie), ctypes.byref(znaczniki)) and znaczniki.value & 2 and not krycie.value
    )


POWLOKA = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}


def okno(hwnd: int) -> Okno:
    klasa = klasa_okna(hwnd)
    pid = _program_w_ramce(hwnd) if klasa == "ApplicationFrameWindow" else pid_okna(hwnd)
    exe = exe_procesu(pid)
    tytul = _napis_okna("GetWindowTextW", hwnd)
    opis = tytul if klasa == "ApplicationFrameWindow" and tytul else opis_programu(exe)
    return Okno(
        hwnd,
        pid,
        tytul,
        klasa,
        exe,
        opis or Path(exe.replace("\\", "/")).stem or tytul,
        bool(_f("user32", "IsIconic", wt.BOOL, wt.HWND)(hwnd)),
        int(_f("user32", "GetWindow", wt.HWND, wt.HWND, wt.UINT)(hwnd, 4) or 0),
    )


def okna() -> list[Okno]:
    """Widoczne okna programów od wierzchu. Bez pulpitu i paska zadań."""
    uchwyty: list[int] = []
    typ = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def zbierz(hwnd: int, _l: int) -> bool:
        uchwyty.append(int(hwnd))
        return True

    _f("user32", "EnumWindows", wt.BOOL, typ, wt.LPARAM)(typ(zbierz), 0)
    widoczne = _f("user32", "IsWindowVisible", wt.BOOL, wt.HWND)
    wynik = []
    for h in uchwyty:
        if not widoczne(h) or klasa_okna(h) in POWLOKA or _ukryte(h) or _przezroczyste(h):
            continue
        x, y, prawo, dol = ramka_okna(h)
        if (prawo <= x or dol <= y) and not _f("user32", "IsIconic", wt.BOOL, wt.HWND)(h):
            continue
        wynik.append(okno(h))
    return wynik


def okno_z_przodu() -> int:
    return int(_f("user32", "GetForegroundWindow", wt.HWND)() or 0)


def okno_glowne(hwnd: int) -> int:
    """Okno najwyższego poziomu, w którym leży `hwnd` (GA_ROOT)."""
    return int(_f("user32", "GetAncestor", wt.HWND, wt.HWND, wt.UINT)(hwnd, 2) or hwnd)


def okno_w_punkcie(x: int, y: int) -> int:
    h = _f("user32", "WindowFromPoint", wt.HWND, wt.POINT)(wt.POINT(int(x), int(y)))
    return okno_glowne(int(h)) if h else 0


def ramka_okna(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    _f("user32", "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))(hwnd, ctypes.byref(r))
    return int(r.left), int(r.top), int(r.right), int(r.bottom)


# --- plik na dysku ----------------------------------------------------------------------------------------------------
class _PlikInfo(ctypes.Structure):  # BY_HANDLE_FILE_INFORMATION
    _fields_ = [
        ("atrybuty", wt.DWORD),
        ("utworzony", wt.FILETIME),
        ("czytany", wt.FILETIME),
        ("zapisany", wt.FILETIME),
        ("dysk", wt.DWORD),
        ("rozmiar_g", wt.DWORD),
        ("rozmiar_d", wt.DWORD),
        ("dowiazania", wt.DWORD),
        ("numer_g", wt.DWORD),
        ("numer_d", wt.DWORD),
    ]


def _dluga_sciezka(plik: Path) -> str:
    """Ścieżki od 260 znaków Windows przyjmuje tylko z tym przedrostkiem."""
    s = str(plik)
    if len(s) < 248 or s.startswith("\\\\?\\"):
        return s
    return "\\\\?\\UNC\\" + s[2:] if s.startswith("\\\\") else "\\\\?\\" + s


def _uchwyt_pliku(plik: Path, dostep: int) -> int | None:
    """Otwarcie, które pozwala innym programom czytać, pisać i podmieniać plik (udostępnianie 7)."""
    f = _f(
        "kernel32",
        "CreateFileW",
        wt.HANDLE,
        *(wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE),
    )
    h = f(_dluga_sciezka(plik), dostep, 7, None, 3, 0, None)
    return None if h in (None, ctypes.c_void_p(-1).value) else h


def stan_pliku(plik: Path) -> tuple[int, int, int] | None:
    """Czas zapisu, rozmiar i numer pliku; None, gdy go nie ma.

    Otwarcie do samych atrybutów nie przeszkadza programowi, który właśnie zapisuje.
    """
    if (h := _uchwyt_pliku(plik, 0x80)) is None:  # FILE_READ_ATTRIBUTES
        return None
    try:
        i = _PlikInfo()
        if not _f("kernel32", "GetFileInformationByHandle", wt.BOOL, wt.HANDLE, ctypes.c_void_p)(h, ctypes.byref(i)):
            return None
        czas = i.zapisany.dwHighDateTime << 32 | i.zapisany.dwLowDateTime
        return czas, i.rozmiar_g << 32 | i.rozmiar_d, i.numer_g << 32 | i.numer_d
    finally:
        _f("kernel32", "CloseHandle", wt.BOOL, wt.HANDLE)(h)


def odcisk_pliku(plik: Path) -> str | None:
    """Skrót treści; None, gdy pliku nie ma, jest zajęty albo ma ponad 64 MB."""
    if (s := stan_pliku(plik)) is None or s[1] > 64 * 1024 * 1024:
        return None
    if (h := _uchwyt_pliku(plik, 0x80000000)) is None:  # GENERIC_READ
        return None
    import msvcrt

    try:
        with os.fdopen(msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY), "rb") as f:  # zamyka też uchwyt
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def istnieje(hwnd: int) -> bool:
    return bool(_f("user32", "IsWindow", wt.BOOL, wt.HWND)(hwnd)) and bool(
        _f("user32", "IsWindowVisible", wt.BOOL, wt.HWND)(hwnd)
    )


def styl(hwnd: int) -> int:
    return int(_f("user32", "GetWindowLongW", ctypes.c_long, wt.HWND, ctypes.c_int)(hwnd, -16)) & 0xFFFFFFFF


def zawieszone(hwnd: int) -> bool:
    return bool(_f("user32", "IsHungAppWindow", wt.BOOL, wt.HWND)(hwnd))


def rozwin(hwnd: int) -> None:
    """Zminimalizowane okno wraca na ekran bez zabierania klawiatury (zwinięte nie podaje swojej treści)."""
    _jeszcze_czekaja()
    if _f("user32", "IsIconic", wt.BOOL, wt.HWND)(hwnd):
        _f("user32", "ShowWindowAsync", wt.BOOL, wt.HWND, ctypes.c_int)(hwnd, 4)
        time.sleep(0.5)


def pokaz(hwnd: int) -> bool:
    """Okno na przód; zminimalizowane najpierw wraca. Windows wpuszcza na przód tylko program, który ostatni coś
    nacisnął, stąd puste zdarzenie myszy przed prośbą."""
    _jeszcze_czekaja()
    if _f("user32", "IsIconic", wt.BOOL, wt.HWND)(hwnd):
        _f("user32", "ShowWindowAsync", wt.BOOL, wt.HWND, ctypes.c_int)(hwnd, 9)
        time.sleep(0.4)
    na_przod = _f("user32", "SetForegroundWindow", wt.BOOL, wt.HWND)
    for proba in range(3):
        if okno_z_przodu() == hwnd:
            return True
        _wyslij([_mysz(0)])
        na_przod(hwnd)
        time.sleep(0.15)
        if okno_z_przodu() == hwnd:
            return True
        if proba:  # drugie podejście: przez wątek okna, które jest teraz z przodu
            _przez_watek_okna(hwnd)
            time.sleep(0.2)
    return okno_z_przodu() == hwnd


def _przez_watek_okna(hwnd: int) -> None:
    watek_okna = _f("user32", "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.c_void_p)
    polacz = _f("user32", "AttachThreadInput", wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
    ten = _f("kernel32", "GetCurrentThreadId", wt.DWORD)()
    przod = okno_z_przodu()
    tamten = watek_okna(przod, None) if przod else 0
    dolaczony = bool(tamten and tamten != ten and not zawieszone(przod) and polacz(ten, tamten, True))
    try:
        _f("user32", "BringWindowToTop", wt.BOOL, wt.HWND)(hwnd)
        _f("user32", "SetForegroundWindow", wt.BOOL, wt.HWND)(hwnd)
    finally:
        if dolaczony:
            polacz(ten, tamten, False)


def pulpit_dostepny() -> bool:
    """Fałsz, gdy ekran jest zablokowany albo Windows pyta o zgodę administratora (przyciemniony ekran)."""
    h = _f("user32", "OpenInputDesktop", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0, False, 0x0001)
    if not h:
        return False
    try:
        b, ile = ctypes.create_unicode_buffer(64), wt.DWORD()
        f = _f(
            "user32",
            "GetUserObjectInformationW",
            wt.BOOL,
            wt.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(wt.DWORD),
        )
        return not f(h, 2, b, ctypes.sizeof(b), ctypes.byref(ile)) or b.value.casefold() == "default"
    finally:
        _f("user32", "CloseDesktop", wt.BOOL, wt.HANDLE)(h)


# --- procesy -----------------------------------------------------------------------------------------------------------
def _proces(pid: int) -> int:
    return int(_f("kernel32", "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0x1000, False, pid) or 0)


def _zamknij(uchwyt: int) -> None:
    _f("kernel32", "CloseHandle", wt.BOOL, wt.HANDLE)(uchwyt)


def exe_procesu(pid: int) -> str:
    if not (h := _proces(pid)):
        return ""
    try:
        b, n = ctypes.create_unicode_buffer(32768), wt.DWORD(32768)
        f = _f(
            "kernel32",
            "QueryFullProcessImageNameW",
            wt.BOOL,
            wt.HANDLE,
            wt.DWORD,
            wt.LPWSTR,
            ctypes.POINTER(wt.DWORD),
        )
        return b.value if f(h, 0, b, ctypes.byref(n)) else ""
    finally:
        _zamknij(h)


@functools.lru_cache(maxsize=256)
def opis_programu(exe: str) -> str:
    """Nazwa programu z jego pliku (FileDescription) w języku systemu, np. „Notatnik”."""
    if not exe:
        return ""
    p = ctypes.c_void_p
    nic = wt.DWORD()
    ile = _f("version", "GetFileVersionInfoSizeExW", wt.DWORD, wt.DWORD, wt.LPCWSTR, ctypes.POINTER(wt.DWORD))(
        1, exe, ctypes.byref(nic)
    )
    if not ile:
        return ""
    dane = ctypes.create_string_buffer(ile)
    if not _f("version", "GetFileVersionInfoExW", wt.BOOL, wt.DWORD, wt.LPCWSTR, wt.DWORD, wt.DWORD, p)(
        1, exe, 0, ile, dane
    ):
        return ""
    pytaj = _f("version", "VerQueryValueW", wt.BOOL, p, wt.LPCWSTR, ctypes.POINTER(p), ctypes.POINTER(wt.UINT))
    gdzie, dl = p(), wt.UINT()
    if not pytaj(dane, "\\VarFileInfo\\Translation", ctypes.byref(gdzie), ctypes.byref(dl)) or dl.value < 4:
        return ""
    jezyk, strona = (ctypes.c_uint16 * 2).from_address(gdzie.value)
    klucz = f"\\StringFileInfo\\{jezyk:04x}{strona:04x}\\FileDescription"
    if not pytaj(dane, klucz, ctypes.byref(gdzie), ctypes.byref(dl)) or not dl.value:
        return ""
    return ctypes.wstring_at(gdzie.value, dl.value).rstrip("\0").strip()


def _poziom(pid: int | None) -> int | None:
    """Poziom uprawnień procesu (zwykły 0x2000, administrator 0x3000); None: Windows nie pozwala nawet sprawdzić."""
    uchwyt = _f("kernel32", "GetCurrentProcess", wt.HANDLE)() if pid is None else _proces(pid)
    if not uchwyt:
        return None
    token = wt.HANDLE()
    try:
        if not _f("advapi32", "OpenProcessToken", wt.BOOL, wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE))(
            uchwyt, 0x0008, ctypes.byref(token)
        ):
            return None
    finally:
        if pid is not None:
            _zamknij(uchwyt)
    try:
        b, ile = ctypes.create_string_buffer(256), wt.DWORD()
        p = ctypes.c_void_p
        if not _f(
            "advapi32", "GetTokenInformation", wt.BOOL, wt.HANDLE, ctypes.c_int, p, wt.DWORD, ctypes.POINTER(wt.DWORD)
        )(token, 25, b, len(b), ctypes.byref(ile)):
            return None
        sid = p.from_buffer(b).value
        n = _f("advapi32", "GetSidSubAuthorityCount", ctypes.POINTER(ctypes.c_ubyte), p)(sid).contents.value
        return int(
            _f("advapi32", "GetSidSubAuthority", ctypes.POINTER(wt.DWORD), p, wt.DWORD)(sid, n - 1).contents.value
        )
    finally:
        _zamknij(token.value)


def wyzsze_uprawnienia(pid: int) -> bool:
    """Program działa jako administrator, a Kamil nie: Windows nie przepuszcza wtedy myszy ani klawiatury Kamila."""
    moj = _poziom(None) or 0x2000
    if moj >= 0x3000:
        return False
    jego = _poziom(pid)
    return jego is None or jego > moj


# --- ekrany i zrzut ----------------------------------------------------------------------------------------------------
class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def ekrany() -> list[tuple[int, int, int, int]]:
    """Ekrany (lewo, góra, prawo, dół) w prawdziwych pikselach; główny pierwszy."""
    znalezione: list[tuple[bool, tuple[int, int, int, int]]] = []
    typ = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def zbierz(m: int, _dc: int, _r: Any, _l: int) -> bool:  # noqa: ANN401
        i = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        if _f("user32", "GetMonitorInfoW", wt.BOOL, wt.HMONITOR, ctypes.POINTER(_MONITORINFO))(m, ctypes.byref(i)):
            r = i.rcMonitor
            znalezione.append((bool(i.dwFlags & 1), (int(r.left), int(r.top), int(r.right), int(r.bottom))))
        return True

    _f("user32", "EnumDisplayMonitors", wt.BOOL, wt.HDC, ctypes.c_void_p, typ, wt.LPARAM)(None, None, typ(zbierz), 0)
    return [r for _glowny, r in sorted(znalezione, key=lambda x: (not x[0], x[1]))]


def obraz(ramka: tuple[int, int, int, int]) -> Any:  # noqa: ANN401 - PIL.Image
    from PIL import ImageGrab

    return ImageGrab.grab(bbox=ramka, all_screens=True)


# --- mysz i klawiatura -------------------------------------------------------------------------------------------------
class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _WEJSCIE(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _WEJSCIE)]


def _mysz(flagi: int) -> INPUT:
    return INPUT(0, _WEJSCIE(mi=_MOUSEINPUT(0, 0, 0, flagi, 0, 0)))


# Klawisze, które na pełnej klawiaturze mają też wersję na bloku numerycznym: bez tej flagi Windows bierze tamtą.
ROZSZERZONE = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D}


def _klawisz(vk: int, w_dol: bool) -> INPUT:
    skan = _f("user32", "MapVirtualKeyW", wt.UINT, wt.UINT, wt.UINT)(vk, 0)
    flagi = (0 if w_dol else 2) | (1 if vk in ROZSZERZONE else 0)
    return INPUT(1, _WEJSCIE(ki=_KEYBDINPUT(vk, skan, flagi, 0, 0)))


def _znak(jednostka: int, w_dol: bool) -> INPUT:
    return INPUT(1, _WEJSCIE(ki=_KEYBDINPUT(0, jednostka, 4 | (0 if w_dol else 2), 0, 0)))


def _puszcza(z: INPUT) -> bool:
    return bool(z.u.ki.dwFlags & 2) if z.type == 1 else bool(z.u.mi.dwFlags & 0x14)


def _wyslij(zdarzenia: list[INPUT]) -> None:
    if not all(map(_puszcza, zdarzenia)):  # wciśnięty klawisz i przycisk myszy puszczamy zawsze
        _jeszcze_czekaja()
    tab = (INPUT * len(zdarzenia))(*zdarzenia)
    ile = _f("user32", "SendInput", wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_int)(
        len(zdarzenia), tab, ctypes.sizeof(INPUT)
    )
    if ile != len(zdarzenia):
        raise _blad("Windows nie przyjął kliknięcia albo klawisza")


def kliknij(x: int, y: int, razy: int = 1) -> None:
    _jeszcze_czekaja()
    if not _f("user32", "SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)(int(x), int(y)):
        raise _blad("Windows nie pozwolił przesunąć kursora")
    time.sleep(0.05)
    zamienione = bool(_f("user32", "GetSystemMetrics", ctypes.c_int, ctypes.c_int)(23))  # mysz dla leworęcznych
    dol, gora = (0x0008, 0x0010) if zamienione else (0x0002, 0x0004)
    for _ in range(razy):
        _wyslij([_mysz(dol)])
        time.sleep(0.02)
        _wyslij([_mysz(gora)])
        time.sleep(0.05)


def skrot(modyfikatory: list[int], vk: int) -> None:
    wcisniete: list[int] = []
    try:
        for m in modyfikatory:
            _wyslij([_klawisz(m, True)])
            wcisniete.append(m)
            time.sleep(0.02)
        _wyslij([_klawisz(vk, True)])
        time.sleep(0.03)
        _wyslij([_klawisz(vk, False)])
        time.sleep(0.02)
    finally:
        for m in reversed(wcisniete):
            _wyslij([_klawisz(m, False)])
            time.sleep(0.02)


def znak(z: str) -> None:
    """Jeden znak wprost, niezależnie od układu klawiatury (polskie litery, emoji)."""
    b = z.encode("utf-16-le")
    jednostki = [int.from_bytes(b[i : i + 2], "little") for i in range(0, len(b), 2)]
    _wyslij([_znak(j, w_dol) for j in jednostki for w_dol in (True, False)])
    time.sleep(0.01)


def pusc_modyfikatory() -> None:
    stan = _f("user32", "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
    for vk in (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C):
        if stan(vk) & 0x8000:
            _wyslij([_klawisz(vk, False)])


def bezczynnosc_s() -> float | None:
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

    i = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not _f("user32", "GetLastInputInfo", wt.BOOL, ctypes.c_void_p)(ctypes.byref(i)):
        return None
    teraz = _f("kernel32", "GetTickCount", wt.DWORD)()
    return ((teraz - i.dwTime) & 0xFFFFFFFF) / 1000


# --- schowek -----------------------------------------------------------------------------------------------------------
CF_UNICODETEXT = 13
_NIE_PAMIEC = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}  # uchwyty graficzne; Windows sam odtworzy je z innych formatów
MAX_SCHOWEK = 64 * 1024 * 1024


@contextlib.contextmanager
def _schowek():  # noqa: ANN202
    p = ctypes.c_void_p
    utworz = _f(
        "user32",
        "CreateWindowExW",
        wt.HWND,
        wt.DWORD,
        wt.LPCWSTR,
        wt.LPCWSTR,
        wt.DWORD,
        *[ctypes.c_int] * 4,
        p,
        p,
        p,
        p,
    )
    hwnd = utworz(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    otworz = _f("user32", "OpenClipboard", wt.BOOL, wt.HWND)
    try:
        for _ in range(20):
            if otworz(hwnd):
                break
            time.sleep(0.05)
        else:
            raise _blad("schowek jest zajęty przez inny program")
        try:
            yield
        finally:
            _f("user32", "CloseClipboard", wt.BOOL)()
    finally:
        _f("user32", "DestroyWindow", wt.BOOL, wt.HWND)(hwnd)


def _wloz(format_: int, dane: bytes) -> None:
    p = ctypes.c_void_p
    h = _f("kernel32", "GlobalAlloc", p, wt.UINT, ctypes.c_size_t)(0x0002, max(1, len(dane)))
    if not h:
        raise _blad("brak pamięci na schowek")
    w = _f("kernel32", "GlobalLock", p, p)(h)
    ctypes.memmove(w, dane, len(dane))
    _f("kernel32", "GlobalUnlock", wt.BOOL, p)(h)
    if not _f("user32", "SetClipboardData", p, wt.UINT, p)(format_, h):
        _f("kernel32", "GlobalFree", p, p)(h)
        raise _blad("nie udało się włożyć tekstu do schowka")


def schowek_zapamietaj() -> list[tuple[int, bytes]]:
    p, wynik, razem = ctypes.c_void_p, [], 0
    with _schowek():
        nastepny = _f("user32", "EnumClipboardFormats", wt.UINT, wt.UINT)
        f = nastepny(0)
        while f:
            if f not in _NIE_PAMIEC and not 0x200 <= f <= 0x3FF:
                h = _f("user32", "GetClipboardData", p, wt.UINT)(f)
                ile = _f("kernel32", "GlobalSize", ctypes.c_size_t, p)(h) if h else 0
                if ile and razem + ile <= MAX_SCHOWEK and (w := _f("kernel32", "GlobalLock", p, p)(h)):
                    wynik.append((f, ctypes.string_at(w, ile)))
                    razem += ile
                    _f("kernel32", "GlobalUnlock", wt.BOOL, p)(h)
            f = nastepny(f)
    return wynik


def schowek_ustaw(formaty: list[tuple[int, bytes]]) -> None:
    with _schowek():
        _f("user32", "EmptyClipboard", wt.BOOL)()
        for f, dane in formaty:
            with contextlib.suppress(BladSystemu):
                _wloz(f, dane)


def schowek_na_chwile(tekst: str) -> None:
    """Tekst do wklejenia, którego Windows nie zapisuje w historii schowka ani w chmurze."""
    _jeszcze_czekaja()
    nazwa = _f("user32", "RegisterClipboardFormatW", wt.UINT, wt.LPCWSTR)
    with _schowek():
        _f("user32", "EmptyClipboard", wt.BOOL)()
        _wloz(CF_UNICODETEXT, tekst.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0")
        for f in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory"):
            with contextlib.suppress(BladSystemu):
                _wloz(nazwa(f), bytes(4))


# --- programy i pliki --------------------------------------------------------------------------------------------------
@_bez_com
def programy_menu() -> list[tuple[str, str]]:
    """(nazwa, adres) programów z menu Start, także ze Sklepu; nazwy w języku systemu."""
    _uia()  # COM w tym wątku
    from comtypes.client import CreateObject

    folder = CreateObject("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder")
    pozycje = folder.Items()
    wynik = []
    for i in range(int(pozycje.Count)):
        x = pozycje.Item(i)
        if x.Name and x.Path:
            wynik.append((str(x.Name), f"shell:AppsFolder\\{x.Path}"))
    return wynik


def sciezka_z_rejestru(exe: str) -> str | None:
    """Program z „App Paths”, np. „excel.exe” → pełna ścieżka."""
    import winreg

    for korzen in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        with contextlib.suppress(OSError):
            wartosc = winreg.QueryValue(korzen, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
            sciezka = os.path.expandvars(wartosc.strip().strip('"'))
            if sciezka and Path(sciezka).is_file():
                return sciezka
    return None


def uruchom(adres: str, *argumenty: str) -> None:
    """Jak dwuklik (bez argumentów) albo sam program z plikiem.

    Program należy do człowieka, więc nie może być dzieckiem Kamila: przy zamknięciu albo aktualizacji OpenKamil znika
    całe drzewo jego procesów, a z nim niezapisana praca. Uruchamia go więc pulpit, tak jak przy prawdziwym dwukliku, a
    gdy pulpit nie może (nie działa Eksplorator, nieznany rodzaj pliku), proces, który zaraz potem się kończy.
    """
    _jeszcze_czekaja()
    parametry = subprocess.list2cmdline(argumenty)
    folder = str(PureWindowsPath(adres).parent) if re.match(r"[A-Za-z]:\\|\\\\", adres) else ""
    if _otworzy_sie(adres):
        with contextlib.suppress(Exception):  # dowolny kłopot z pulpitem: zostaje druga droga
            _przez_pulpit(adres, parametry, folder)
            return
    elif _bez_programu(adres):
        # Dwuklik pokazałby pytanie „Czym otworzyć?” i zgłosił sukces, a plik czekałby na człowieka.
        raise OSError(0, "żaden program nie jest przypisany do takich plików", adres, 1155)
    _przez_posrednika(adres, parametry, folder)


def _otworzy_sie(adres: str) -> bool:
    """Czy Windows wie, czym to otworzyć. Pulpit nie oddaje błędu, więc resztę otwiera pośrednik, który go oddaje."""
    if not re.match(r"[A-Za-z]:\\|\\\\", adres):  # program z menu Start, strona, ustawienia
        return True
    if (p := Path(adres)).is_dir():
        return True
    if not p.is_file() or not p.suffix:
        return False
    # „AppX”: program ze Sklepu, który nie ma zwykłej ścieżki
    return bool(_o_typie(p.suffix, 2, "open")) or _o_typie(p.suffix, 20).startswith("AppX")


def _bez_programu(adres: str) -> bool:
    """Windows zna tylko jedną odpowiedź: zapytać człowieka, czym otworzyć (OpenWith.exe)."""
    p = Path(adres)
    return p.is_file() and PureWindowsPath(_o_typie(p.suffix or ".", 2, flagi=0)).name.casefold() == PYTANIE_CZYM


PYTANIE_CZYM = "openwith.exe"  # okienko „Wybierz aplikację, aby otworzyć ten plik”


def _o_typie(rozszerzenie: str, co: int, czynnosc: str | None = None, flagi: int = 0x400) -> str:
    """Co Windows wie o rodzaju pliku: 2 program, który go otwiera, 20 nazwa rodzaju; pusto: nie wie."""
    b, ile = ctypes.create_unicode_buffer(2048), wt.DWORD(2048)
    f = _f(
        "shlwapi",
        "AssocQueryStringW",
        ctypes.c_long,
        *(ctypes.c_uint32, ctypes.c_int, wt.LPCWSTR, wt.LPCWSTR, wt.LPWSTR, ctypes.POINTER(wt.DWORD)),
    )
    # 0x400: „nieznany rodzaj” (okienko z pytaniem, czym otworzyć) to też „nie wie”
    return b.value if f(flagi, co, rozszerzenie, czynnosc, b, ctypes.byref(ile)) == 0 else ""


def program_typu(rozszerzenie: str) -> str:
    """Program, którym Windows otwiera takie pliki, np. „.txt” → …\\notepad.exe; pusto, gdy nie wiadomo."""
    return _o_typie(rozszerzenie, 2, "open") or _o_typie(rozszerzenie, 2)  # w tej kolejności otwiera `uruchom`


def grozny_typ(rozszerzenie: str) -> bool:
    """Windows sam uważa taki plik za coś, co się uruchamia."""
    return bool(_f("shlwapi", "AssocIsDangerous", wt.BOOL, wt.LPCWSTR)(rozszerzenie))


def podsystem(plik: str) -> int | None:
    """2: program z oknami, 3: program z konsoli, None: nie wiadomo."""
    from openkamil.procesy import podsystem as z_naglowka

    return z_naglowka(plik)


def _przez_pulpit(adres: str, parametry: str, folder: str) -> None:
    """Prosi Eksplorator, który rysuje pulpit, żeby otworzył to u siebie: jego dziecko ma też jego środowisko."""
    _uia()  # COM w tym wątku
    from comtypes.automation import VARIANT, VT_UI4
    from comtypes.client import CreateObject

    pulpit = VARIANT()  # SWC_DESKTOP; zwykła liczba znaczyłaby „ósme otwarte okno folderu”
    pulpit.vt = VT_UI4
    pulpit._.VT_UI4 = 8
    okno_pulpitu = CreateObject("Shell.Application", dynamic=True).Windows().Item(pulpit)
    okno_pulpitu.Document.Application.ShellExecute(adres, parametry, folder, "open", 1)


BLAD_WINDOWSA = 0x20000000  # w kodzie wyjścia pośrednika: dalej jest numer błędu Windowsa


def _przez_posrednika(adres: str, parametry: str, folder: str) -> None:
    """Otwiera osobny, krótki proces. Gdy się skończy, otwarty program nie ma już rodzica, więc nie należy do drzewa
    Kamila. Błąd Windowsa wraca jako OSError z jego numerem."""
    kod = subprocess.run(  # noqa: S603 - nasz własny program
        [*_posrednik(), adres, parametry, folder],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    ).returncode
    if kod & BLAD_WINDOWSA and kod < 2 * BLAD_WINDOWSA:
        nr = kod & ~BLAD_WINDOWSA
        raise OSError(0, ctypes.FormatError(nr).strip(), adres, nr)
    if kod:
        raise BladSystemu(f"nie udało się uruchomić programu, który to otwiera (kod {kod}); spróbuj jeszcze raz")


def _posrednik() -> list[str]:
    if getattr(sys, "frozen", False):  # desktop/kamil_wejscie.py
        return [sys.executable, "otworz"]
    return [sys.executable, "-m", "openkamil.ekran.windows_system"]


class _SHELLEXECUTEINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("fMask", ctypes.c_uint32),
        ("hwnd", wt.HWND),
        ("lpVerb", wt.LPCWSTR),
        ("lpFile", wt.LPCWSTR),
        ("lpParameters", wt.LPCWSTR),
        ("lpDirectory", wt.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wt.LPCWSTR),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", wt.DWORD),
        ("hIcon", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    ]


def posrednik(argumenty: list[str]) -> int:
    """Wnętrze procesu z `_przez_posrednika`: otwiera i kończy. Oddaje kod wyjścia."""
    adres, parametry, folder = argumenty
    _f("ole32", "CoInitializeEx", ctypes.c_long, ctypes.c_void_p, wt.DWORD)(None, 0x2 | 0x4)
    # 0x100: czeka, aż naprawdę otworzy, bo ten proces zaraz znika; 0x400: błąd wraca do nas, a nie do okienka
    i = _SHELLEXECUTEINFO(fMask=0x100 | 0x400, lpFile=adres, nShow=1)
    i.cbSize, i.lpParameters, i.lpDirectory = ctypes.sizeof(i), parametry or None, folder or None
    if _f("shell32", "ShellExecuteExW", wt.BOOL, ctypes.POINTER(_SHELLEXECUTEINFO))(ctypes.byref(i)):
        return 0
    return BLAD_WINDOWSA | (ctypes.get_last_error() or 1)


FOLDERY = {
    "pulpit": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "dokumenty": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "pobrane": "{374DE290-123F-4565-9164-39C4925E467B}",
    "obrazy": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
}


def znany_folder(nazwa: str) -> Path | None:
    """Prawdziwe miejsce Pulpitu, Dokumentów i Pobranych, także przeniesionych do OneDrive albo na inny dysk."""
    import uuid

    b = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(FOLDERY[nazwa]).bytes_le)
    p, gdzie = ctypes.c_void_p, ctypes.c_void_p()
    f = _f("shell32", "SHGetKnownFolderPath", ctypes.c_long, p, wt.DWORD, wt.HANDLE, ctypes.POINTER(p))
    try:
        return Path(ctypes.wstring_at(gdzie.value)) if f(b, 0, None, ctypes.byref(gdzie)) == 0 else None
    finally:
        _f("ole32", "CoTaskMemFree", None, p)(gdzie)


def uzywa_mikrofonu_i_kamery(exe: str) -> bool:
    """Czy program prosił kiedyś o mikrofon i o kamerę (spis Windowsa z ustawień prywatności)."""
    import winreg

    baza = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
    for co in ("microphone", "webcam"):
        try:
            winreg.CloseKey(
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{baza}\{co}\NonPackaged\{exe.replace(chr(92), '#')}")
            )
        except OSError:
            return False
    return True


# --- UI Automation -----------------------------------------------------------------------------------------------------
def _uia() -> Any:  # noqa: ANN401 - (moduł, obiekt automatyzacji, gotowe zapytanie o elementy) na wątek
    if getattr(_lokalne, "uia", None) is None:
        sys.coinit_flags = 0  # COM dla wielu wątków; comtypes czyta to przy pierwszym imporcie
        import comtypes
        import comtypes.client

        with contextlib.suppress(OSError):  # drugi i dalszy wątek ekranu; pierwszy zrobił to import
            comtypes.CoInitializeEx(0)
        comtypes.client.gen_dir = None  # opis UI Automation powstaje w pamięci, bez plików na dysku
        u = comtypes.client.GetModule("UIAutomationCore.dll")
        a = comtypes.client.CreateObject(u.CUIAutomation8, interface=u.IUIAutomation2, clsctx=1)
        a.ConnectionTimeout, a.TransactionTimeout = 4000, 4000
        zapytanie = a.CreateCacheRequest()
        for nazwa in (
            "RuntimeId BoundingRectangle ProcessId ControlType LocalizedControlType Name AccessKey IsEnabled "
            "AutomationId ClassName HelpText IsPassword NativeWindowHandle IsOffscreen FrameworkId ValueValue "
            "IsTogglePatternAvailable ToggleToggleState IsSelectionItemPatternAvailable SelectionItemIsSelected"
        ).split():
            zapytanie.AddProperty(getattr(u, f"UIA_{nazwa}PropertyId"))
        _lokalne.uia = (u, a, zapytanie)
    return _lokalne.uia


_Z_PRZELACZNIKIEM = {50002, 50013, 50019}  # pole wyboru, opcja, karta


def _el(e: Any) -> El | None:  # noqa: ANN401
    if not e:
        return None
    u = _uia()[0]
    r = e.CachedBoundingRectangle
    szer, wys = int(r.right - r.left), int(r.bottom - r.top)
    typ, haslo = int(e.CachedControlType), bool(e.CachedIsPassword)
    wartosc = "" if haslo else str(e.GetCachedPropertyValue(u.UIA_ValueValuePropertyId) or "")
    if typ in _Z_PRZELACZNIKIEM and not wartosc:
        if e.GetCachedPropertyValue(u.UIA_IsTogglePatternAvailablePropertyId):
            wartosc = "1" if e.GetCachedPropertyValue(u.UIA_ToggleToggleStatePropertyId) == 1 else "0"
        elif e.GetCachedPropertyValue(u.UIA_IsSelectionItemPatternAvailablePropertyId):
            wartosc = "1" if e.GetCachedPropertyValue(u.UIA_SelectionItemIsSelectedPropertyId) else "0"
    return El(
        typ,
        e.CachedName or "",
        wartosc,
        haslo,
        (int(r.left), int(r.top), szer, wys) if szer > 0 and wys > 0 else None,
        bool(e.CachedIsOffscreen),
        bool(e.CachedIsEnabled),
        e.CachedAutomationId or "",
        e.CachedClassName or "",
        e.CachedFrameworkId or "",
        e.CachedAccessKey or "",
        e.CachedLocalizedControlType or "",
        e.CachedHelpText or "",
        int(e.CachedProcessId or 0),
        int(e.CachedNativeWindowHandle or 0),
        tuple(e.GetRuntimeId() or ()) if not e.CachedNativeWindowHandle else (42, int(e.CachedNativeWindowHandle)),
        com=e,
    )


@_bez_com
def element_okna(hwnd: int) -> El | None:
    _u, a, z = _uia()
    return _el(a.ElementFromHandleBuildCache(hwnd, z))


@_bez_com
def dzieci(el: El, limit: int = 400) -> list[El]:
    u, a, z = _uia()
    lista = el.com.FindAllBuildCache(u.TreeScope_Children, a.ControlViewCondition, z)
    if not lista:
        return []
    return [x for i in range(min(int(lista.Length), limit)) if (x := _el(lista.GetElement(i))) is not None]


@_bez_com
def rodzic(el: El) -> El | None:
    _u, a, z = _uia()
    return _el(a.ControlViewWalker.GetParentElementBuildCache(el.com, z))


@_bez_com
def element_w_punkcie(x: int, y: int) -> El | None:
    u, a, z = _uia()
    return _el(a.ElementFromPointBuildCache(getattr(u, "tagPOINT", wt.POINT)(int(x), int(y)), z))


@_bez_com
def element_z_klawiatura() -> El | None:
    _u, a, z = _uia()
    for _ in range(3):  # pusto bywa przez chwilę, gdy klawiatura przechodzi między oknami
        if (el := _el(a.GetFocusedElementBuildCache(z))) is not None:
            return el
        time.sleep(0.1)
    return None


@_bez_com
def odswiez(el: El) -> El | None:
    return _el(el.com.BuildUpdatedCache(_uia()[2]))


@_bez_com
def tekst_dokumentu(el: El, limit: int) -> str:
    """Początek tekstu z pola, które nie podaje wartości (Notatnik, Word). Haseł nie dotyka."""
    if el.haslo:
        return ""
    w = _wzorzec(el, "Text")
    return str(w.DocumentRange.GetText(limit) or "") if w is not None else ""


def _wzorzec(el: El, nazwa: str) -> Any:  # noqa: ANN401
    u = _uia()[0]
    p = el.com.GetCurrentPattern(getattr(u, f"UIA_{nazwa}PatternId"))
    _jeszcze_czekaja()  # zaraz potem pada naciśnięcie, a na to pytanie zawieszony program odpowiada najpóźniej
    return p.QueryInterface(getattr(u, f"IUIAutomation{nazwa}Pattern")) if p else None


@_bez_com
def nacisnij(el: El) -> bool:
    """Naciśnięcie bez myszy, gdy element to umie: przycisk, przełącznik, pozycja listy, rozwijane menu."""
    if (w := _wzorzec(el, "Invoke")) is not None:
        w.Invoke()
    elif (w := _wzorzec(el, "Toggle")) is not None:
        w.Toggle()
    elif (w := _wzorzec(el, "SelectionItem")) is not None:
        w.Select()
    elif (w := _wzorzec(el, "ExpandCollapse")) is not None:
        w.Collapse() if w.CurrentExpandCollapseState == 1 else w.Expand()
    else:
        return False
    return True


@_bez_com
def przewin_do(el: El) -> bool:
    if (w := _wzorzec(el, "ScrollItem")) is None:
        return False
    w.ScrollIntoView()
    return True


@_bez_com
def ustaw_fokus(el: El) -> None:
    _jeszcze_czekaja()
    el.com.SetFocus()


@_bez_com
def przyciski_domyslne(el: El, limit: int = 400) -> list[tuple[El, bool]]:
    """Przyciski okienka i to, czy program oznaczył je jako domyślne (ten naciska Enter)."""
    u, a, z = _uia()
    z = z.Clone()
    z.AddProperty(u.UIA_LegacyIAccessibleStatePropertyId)
    warunek = a.CreatePropertyCondition(u.UIA_ControlTypePropertyId, u.UIA_ButtonControlTypeId)
    lista = el.com.FindAllBuildCache(u.TreeScope_Descendants, warunek, z)
    wynik = []
    for i in range(min(int(lista.Length), limit) if lista else 0):
        e = lista.GetElement(i)
        stan = e.GetCachedPropertyValue(u.UIA_LegacyIAccessibleStatePropertyId)
        if (x := _el(e)) is not None:
            wynik.append((x, bool(isinstance(stan, int) and stan & 0x100)))
    return wynik


def wersja() -> str:
    v = sys.getwindowsversion()
    return f"Windows {v.major}.{v.minor}.{v.build}"


if __name__ == "__main__":
    raise SystemExit(posrednik(sys.argv[1:]))
