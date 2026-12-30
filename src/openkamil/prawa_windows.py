"""Windows: kto poza tym kontem może czytać folder danych Kamila.

Na Macu i Linuksie pliki z tokenami i hasłami mają prawa 0600. Windows nie zna takich praw: `chmod` nic tam nie robi,
a plik dostaje uprawnienia folderu, w którym powstał. Dlatego jedno miejsce pilnuje całości: folder danych należy tylko
do konta człowieka, a wszystko w środku to dziedziczy. W zwykłym miejscu (profil człowieka) już tak jest i nic się nie
zmienia; pilnowanie jest potrzebne, gdy ktoś przeniesie dane np. na `D:\\Kamil`, gdzie domyślnie czyta każdy.

System i administratorzy komputera zostają: jak root na Macu i tak mogą wszystko, a bez nich nie działa kopia zapasowa.
"""

from __future__ import annotations

import ctypes
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

# Skróty z zapisu SDDL: system, administratorzy, właściciel pliku, twórca pliku.
SWOI = frozenset({"SY", "BA", "OW", "CO"})
_PLIK, _DACL, _CHRONIONE = 1, 0x4, 0x80000000
_WSKAZNIK = ctypes.c_void_p


def _obcy(sddl: str, ja: str) -> set[str]:
    """Konta i grupy spoza `SWOI`, którym zapis `sddl` cokolwiek pozwala. „WD” to każdy."""
    if "NO_ACCESS_CONTROL" in sddl or "D:" not in sddl:
        return {"WD"}
    # Wbudowane konto Administrator system zapisuje skrótem, a nie numerem.
    swoi = SWOI | {ja} | ({"LA"} if ja.endswith("-500") else set())
    wpisy = re.findall(r"\(([^;()]*);[^;()]*;[^;()]*;[^;()]*;[^;()]*;([^;()]*)", sddl)
    return {kto for rodzaj, kto in wpisy if "D" not in rodzaj and kto not in swoi}


def _biblioteki() -> tuple[ctypes.CDLL, ctypes.CDLL]:
    a = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.GetCurrentProcess.restype = _WSKAZNIK
    k.CloseHandle.argtypes = k.LocalFree.argtypes = [_WSKAZNIK]
    k.LocalFree.restype = _WSKAZNIK
    a.OpenProcessToken.argtypes = [_WSKAZNIK, ctypes.c_ulong, _WSKAZNIK]
    a.GetTokenInformation.argtypes = [_WSKAZNIK, ctypes.c_int, _WSKAZNIK, ctypes.c_ulong, _WSKAZNIK]
    a.ConvertSidToStringSidW.argtypes = [_WSKAZNIK, _WSKAZNIK]
    a.GetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_ulong, *[_WSKAZNIK] * 5]
    a.GetNamedSecurityInfoW.restype = ctypes.c_ulong
    a.SetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_ulong, *[_WSKAZNIK] * 4]
    a.SetNamedSecurityInfoW.restype = ctypes.c_ulong
    zapis = a.ConvertSecurityDescriptorToStringSecurityDescriptorW
    zapis.argtypes = [_WSKAZNIK, ctypes.c_ulong, ctypes.c_ulong, _WSKAZNIK, _WSKAZNIK]
    odczyt = a.ConvertStringSecurityDescriptorToSecurityDescriptorW
    odczyt.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, _WSKAZNIK, _WSKAZNIK]
    a.GetSecurityDescriptorDacl.argtypes = [_WSKAZNIK] * 4
    return a, k


def _udalo_sie(wynik: int) -> None:
    if not wynik:
        raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]


def moje_konto() -> str:
    """Numer (SID) konta, na którym działa Kamil."""
    a, k = _biblioteki()
    token, ile, napis = _WSKAZNIK(), ctypes.c_ulong(), ctypes.c_wchar_p()
    _udalo_sie(a.OpenProcessToken(k.GetCurrentProcess(), 0x8, ctypes.byref(token)))  # tylko pytanie
    try:
        a.GetTokenInformation(token, 1, None, 0, ctypes.byref(ile))
        dane = ctypes.create_string_buffer(ile.value)
        _udalo_sie(a.GetTokenInformation(token, 1, dane, ile, ctypes.byref(ile)))
        sid = ctypes.cast(dane, ctypes.POINTER(_WSKAZNIK))[0]  # pierwsze pole to adres numeru konta
        _udalo_sie(a.ConvertSidToStringSidW(sid, ctypes.byref(napis)))
        try:
            return napis.value or ""
        finally:
            k.LocalFree(ctypes.cast(napis, _WSKAZNIK))
    finally:
        k.CloseHandle(token)


def zapis(sciezka: Path) -> str:
    """Uprawnienia pliku albo folderu w zapisie SDDL."""
    a, k = _biblioteki()
    opis, napis = _WSKAZNIK(), ctypes.c_wchar_p()
    kod = a.GetNamedSecurityInfoW(str(sciezka), _PLIK, _DACL, None, None, None, None, ctypes.byref(opis))
    if kod:
        raise ctypes.WinError(kod)  # type: ignore[attr-defined]
    try:
        f = a.ConvertSecurityDescriptorToStringSecurityDescriptorW
        _udalo_sie(f(opis, 1, _DACL, ctypes.byref(napis), None))
        try:
            return napis.value or ""
        finally:
            k.LocalFree(ctypes.cast(napis, _WSKAZNIK))
    finally:
        k.LocalFree(opis)


def obcy(sciezka: Path) -> set[str]:
    """Kto poza tym kontem (oraz systemem i administratorami) ma dostęp. Puste: nikt."""
    return _obcy(zapis(sciezka), moje_konto())


def tylko_to_konto(folder: Path) -> None:
    """Folder danych tylko dla tego konta, razem ze wszystkim, co już w nim jest. Gdy tak jest, nic nie rusza."""
    if folder.resolve() == Path(folder.resolve().anchor) or not obcy(folder):
        return  # całego dysku nie zamykamy nikomu
    a, k = _biblioteki()
    opis, lista, jest, domyslna = _WSKAZNIK(), _WSKAZNIK(), ctypes.c_int(), ctypes.c_int()
    sddl = f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{moje_konto()})"
    f = a.ConvertStringSecurityDescriptorToSecurityDescriptorW
    _udalo_sie(f(sddl, 1, ctypes.byref(opis), None))
    try:
        _udalo_sie(a.GetSecurityDescriptorDacl(opis, ctypes.byref(jest), ctypes.byref(lista), ctypes.byref(domyslna)))
        kod = a.SetNamedSecurityInfoW(str(folder), _PLIK, _DACL | _CHRONIONE, None, None, lista, None)
        if kod:
            raise ctypes.WinError(kod)  # type: ignore[attr-defined]
    finally:
        k.LocalFree(opis)
    log.info("folder danych: dostęp tylko dla tego konta")
