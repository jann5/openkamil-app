"""Piaskownica komputera Kamila na Windowsie: to samo, co sandbox-exec na Macu i bubblewrap na Linuksie.

Program działa w AppContainerze (tak Windows zamyka aplikacje ze Sklepu i karty przeglądarek), a całe jego drzewo
procesów w obiekcie zadania. Nie trzeba do tego praw administratora ani niczego doinstalowywać.

Przed czym to chroni:
- program czyta i zapisuje tylko folder zespołu i własny katalog tymczasowy; pliki człowieka, dane Kamila, hasła
  i profile przeglądarek są zamknięte, bo Windows wpuszcza kontener tylko tam, gdzie dopisaliśmy mu zgodę;
- nie ma żadnego połączenia z siecią, także z 127.0.0.1; jedyne wyjście to nazwany potok do pośrednika (`komputer_siec`);
- nie dosięgnie okien, schowka ani procesów Kamila, a limit pamięci, liczby procesów i czasu dotyczy całego drzewa:
  po końcu programu zadanie zamyka wszystko, co po sobie zostawił.

Przed czym nie chroni:
- program widzi to, co Windows pokazuje każdej aplikacji ze Sklepu: C:\\Windows, Program Files i część rejestru;
- dwa programy Kamila działające naraz mają wspólny kontener, więc mogą się łączyć ze sobą przez 127.0.0.1;
- nie ma limitu wielkości jednego pliku (pilnujemy tylko miejsca na cały folder);
- nie chroni przed błędem w samym jądrze Windowsa (od tego jest maszyna wirtualna).

Czego w środku brakuje: Windows 10 i Server nie wpuszczają kontenera do urządzenia NUL (Windows 11 24H2 już tak),
a zgodę może mu dać tylko administrator, i to po każdym uruchomieniu komputera od nowa. Python i Node dostają więc
w zamian pusty plik albo potok, w PowerShellu jest $null, a program, który sam otwiera NUL (np. git), potrzebuje zgody
człowieka na pracę bez ochrony.

Kontener nie zastępuje zwykłych uprawnień: dopisujemy do folderów osobne zgody dla niego, a niczyich nie odbieramy.
Gdy kontener na danym komputerze nie wstaje, `brak()` mówi dlaczego. Bez ochrony program rusza tylko po zgodzie
człowieka na karcie (`bez_ochrony=True`); wtedy zostają same limity.
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import re
import secrets
import shutil
import stat
import subprocess  # noqa: S404 - tylko list2cmdline: składanie wiersza polecenia
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from openkamil import procesy

log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"
MIN_WERSJA = 17763  # Windows 10 1809
PROFIL = "OpenKamil.Obliczenia"
PROCESOW = 512
PROBA_CO_S = 60.0
PROBA_S = 90  # pierwszy start programu bywa wolny, bo antywirus go sprawdza
PORT = 1  # w środku piaskownicy: miejsce na prawdziwy port łącznika, który jest znany dopiero po starcie

# Prawa do plików.
CZYTANIE = 0x1200A9  # odczyt i uruchamianie
ZAPIS = 0x1301BF  # odczyt, zapis, uruchamianie i usuwanie; bez zmiany uprawnień i właściciela
WSZYSTKIE_KONTENERY = "S-1-15-2-1"

_ROZSZERZONY_START = 0x00080000
_WSTRZYMANY = 0x00000004
_BEZ_KONSOLI = 0x08000000
_UNICODE = 0x00000400
_NIZSZY_PRIORYTET = 0x00004000
_NOWA_GRUPA = 0x00000200
_ATR_KONTENER = 0x00020009
_ATR_UCHWYTY = 0x00020002


def zdolnosc(nazwa: str) -> str:
    """Identyfikator zdolności kontenera o tej nazwie, liczony tak jak w Windowsie. Program dostaje tylko te, które
    wymienimy przy starcie, więc folder jednego zespołu jest zamknięty dla programów innego."""
    skrot = hashlib.sha256(nazwa.upper().encode("utf-16-le")).digest()
    return "S-1-15-3-1024-" + "-".join(str(int.from_bytes(skrot[i : i + 4], "little")) for i in range(0, 32, 4))


def _zdolnosc_folderu(co: str, folder: Path) -> str:
    skrot = hashlib.sha256(os.path.normcase(str(folder)).encode("utf-8", "surrogatepass")).hexdigest()[:32]
    return zdolnosc(f"openkamil.{co}.{skrot}")


# --- wywołania Windowsa -----------------------------------------------------------------------------------------------
class _Zdolnosc(ctypes.Structure):
    """SID_AND_ATTRIBUTES."""

    _fields_ = [("sid", ctypes.c_void_p), ("atrybuty", ctypes.c_uint32)]


class _Kontener(ctypes.Structure):
    """SECURITY_CAPABILITIES."""

    _fields_ = [
        ("sid", ctypes.c_void_p),
        ("zdolnosci", ctypes.c_void_p),
        ("ile", ctypes.c_uint32),
        ("zero", ctypes.c_uint32),
    ]


class _Start(ctypes.Structure):
    """STARTUPINFOEXW."""

    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("rezerwa", ctypes.c_void_p),
        ("pulpit", ctypes.c_void_p),
        ("tytul", ctypes.c_void_p),
        *((n, ctypes.c_uint32) for n in ("x", "y", "szer", "wys", "znaki_x", "znaki_y", "kolor", "flagi")),
        ("okno", ctypes.c_uint16),
        ("rezerwa2_ile", ctypes.c_uint16),
        ("rezerwa2", ctypes.c_void_p),
        ("stdin", ctypes.c_void_p),
        ("stdout", ctypes.c_void_p),
        ("stderr", ctypes.c_void_p),
        ("atrybuty", ctypes.c_void_p),
    ]


class _Proces(ctypes.Structure):
    """PROCESS_INFORMATION."""

    _fields_ = [
        ("proces", ctypes.c_void_p),
        ("watek", ctypes.c_void_p),
        ("pid", ctypes.c_uint32),
        ("tid", ctypes.c_uint32),
    ]


class _Wpis(ctypes.Structure):
    """EXPLICIT_ACCESS_W razem z TRUSTEE_W."""

    _fields_ = [
        ("prawa", ctypes.c_uint32),
        ("tryb", ctypes.c_int),
        ("dziedziczenie", ctypes.c_uint32),
        ("wielu", ctypes.c_void_p),
        ("dzialanie", ctypes.c_int),
        ("postac", ctypes.c_int),
        ("rodzaj", ctypes.c_int),
        ("sid", ctypes.c_void_p),
    ]


class _Zabezpieczenia(ctypes.Structure):
    """SECURITY_ATTRIBUTES."""

    _fields_ = [("rozmiar", ctypes.c_uint32), ("opis", ctypes.c_void_p), ("dziedziczny", ctypes.c_int)]


class _System(procesy._System):  # noqa: SLF001 - te same wywołania zadań, rozszerzone o kontener i uprawnienia
    """Wywołania Windowsa. Jedno miejsce, więc testy na innym systemie podstawiają cały obiekt."""

    def __init__(self) -> None:
        super().__init__()
        u, d, c, t = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p
        k = self.k
        a = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        e = ctypes.WinDLL("userenv", use_last_error=True)  # type: ignore[attr-defined]
        for f, wynik, argumenty in (
            (k.LocalFree, u, (u,)),
            (k.InitializeProcThreadAttributeList, c, (u, d, d, u)),
            (k.UpdateProcThreadAttribute, c, (u, d, ctypes.c_size_t, u, ctypes.c_size_t, u, u)),
            (k.DeleteProcThreadAttributeList, None, (u,)),
            (k.CreateProcessW, c, (t, u, u, u, c, d, u, t, u, u)),
            (k.WaitForSingleObject, d, (u, d)),
            (k.GetExitCodeProcess, c, (u, u)),
            (k.TerminateProcess, c, (u, d)),
            (k.GetCurrentProcess, u, ()),
            (a.ConvertStringSidToSidW, c, (t, u)),
            (a.ConvertSidToStringSidW, c, (u, u)),
            (a.ConvertStringSecurityDescriptorToSecurityDescriptorW, c, (t, d, u, u)),
            (a.EqualSid, c, (u, u)),
            (a.FreeSid, u, (u,)),
            (a.GetAce, c, (u, d, u)),
            (a.GetNamedSecurityInfoW, d, (t, c, d, u, u, u, u, u)),
            (a.SetNamedSecurityInfoW, d, (t, c, d, u, u, u, u)),
            (a.SetEntriesInAclW, d, (d, u, u, u)),
            (a.OpenProcessToken, c, (u, d, u)),
            (a.GetTokenInformation, c, (u, c, u, d, u)),
            (e.CreateAppContainerProfile, ctypes.c_long, (t, t, t, u, d, u)),
            (e.DeriveAppContainerSidFromAppContainerName, ctypes.c_long, (t, u)),
        ):
            f.restype, f.argtypes = wynik, argumenty
        self.a, self.e = a, e

    def wersja(self) -> int:
        return sys.getwindowsversion().build  # type: ignore[attr-defined]

    def _kod(self, kod: int) -> OSError:
        return ctypes.WinError(kod)  # type: ignore[attr-defined]

    # --- identyfikatory
    def _sid(self, tekst: str) -> ctypes.c_void_p:
        """Do oddania przez LocalFree."""
        p = ctypes.c_void_p()
        if not self.a.ConvertStringSidToSidW(tekst, ctypes.byref(p)):
            raise self._blad()
        return p

    def _tekst_sid(self, sid: Any) -> str:
        p = ctypes.c_void_p()
        if not self.a.ConvertSidToStringSidW(sid, ctypes.byref(p)):
            raise self._blad()
        try:
            return ctypes.wstring_at(p.value)
        finally:
            self.k.LocalFree(p)

    def uzytkownik(self) -> str:
        """Identyfikator konta, na którym działa Kamil."""
        t = ctypes.c_void_p()
        if not self.a.OpenProcessToken(self.k.GetCurrentProcess(), 0x8, ctypes.byref(t)):  # TOKEN_QUERY
            raise self._blad()
        try:
            miejsce, ile = ctypes.create_string_buffer(512), ctypes.c_uint32()
            if not self.a.GetTokenInformation(t, 1, miejsce, 512, ctypes.byref(ile)):  # TokenUser
                raise self._blad()
            return self._tekst_sid(_Zdolnosc.from_buffer(miejsce).sid)
        finally:
            self.zamknij(t.value or 0)

    def profil(self, nazwa: str) -> str:
        """Identyfikator kontenera Kamila; przy pierwszym użyciu zakłada go na koncie użytkownika."""
        p = ctypes.c_void_p()
        hr = self.e.CreateAppContainerProfile(
            nazwa, "OpenKamil", "Programy, które Kamil uruchamia do obliczeń", None, 0, ctypes.byref(p)
        )
        if hr & 0xFFFFFFFF == 0x800700B7:  # już jest
            hr = self.e.DeriveAppContainerSidFromAppContainerName(nazwa, ctypes.byref(p))
        if hr < 0:
            raise self._kod(hr)
        try:
            return self._tekst_sid(p)
        finally:
            self.a.FreeSid(p)

    # --- uprawnienia plików
    def _acl(self, sciezka: str) -> tuple[ctypes.c_void_p, ctypes.c_void_p]:
        """(lista uprawnień, opis do oddania przez LocalFree)."""
        acl, opis = ctypes.c_void_p(), ctypes.c_void_p()
        kod = self.a.GetNamedSecurityInfoW(sciezka, 1, 4, None, None, ctypes.byref(acl), None, ctypes.byref(opis))
        if kod:
            raise self._kod(kod)
        return acl, opis

    def prawa(self, sciezka: str, sidy: list[str]) -> int:
        """Prawa, które wpisy na tej ścieżce dają któremukolwiek z tych identyfikatorów."""
        acl, opis = self._acl(sciezka)
        nasze: list[ctypes.c_void_p] = []
        try:
            if not acl:
                return 0x1FFFFF  # brak listy: wolno każdemu
            for s in sidy:
                nasze.append(self._sid(s))
            suma, i, wpis = 0, 0, ctypes.c_void_p()
            while self.a.GetAce(acl, i, ctypes.byref(wpis)):
                i += 1
                rodzaj, flagi = ctypes.string_at(wpis.value or 0, 2)
                if rodzaj != 0 or flagi & 0x8:  # tylko zgody, i to nie te przeznaczone wyłącznie dla zawartości
                    continue
                if any(self.a.EqualSid((wpis.value or 0) + 8, s) for s in nasze):
                    suma |= ctypes.c_uint32.from_address((wpis.value or 0) + 4).value
            return suma
        finally:
            for s in nasze:
                self.k.LocalFree(s)
            self.k.LocalFree(opis)

    def nadaj(self, sciezka: str, sid: str, prawa: int, dziedzicz: bool) -> None:
        """Dopisuje zgodę do istniejących. `dziedzicz`: także na wszystko, co jest i będzie w środku."""
        acl, opis = self._acl(sciezka)
        nowa, s = ctypes.c_void_p(), self._sid(sid)
        try:
            wpis = _Wpis(prawa=prawa, tryb=1, dziedziczenie=3 if dziedzicz else 0, sid=s.value)
            kod = self.a.SetEntriesInAclW(1, ctypes.byref(wpis), acl, ctypes.byref(nowa))
            if kod:
                raise self._kod(kod)
            kod = self.a.SetNamedSecurityInfoW(sciezka, 1, 4, None, None, nowa, None)
            if kod:
                raise self._kod(kod)
        finally:
            for p in (nowa, s, opis):
                self.k.LocalFree(p)

    # --- potok do pośrednika
    def zabezpieczenia_potoku(self, sid: str) -> tuple[int, Any]:
        """(adres SECURITY_ATTRIBUTES, obiekt trzymający pamięć): do potoku wejdzie to konto i program z tą zdolnością."""
        sddl = f"D:P(A;;GA;;;{self.uzytkownik()})(A;;GA;;;SY)(A;;GA;;;{sid})S:(ML;;NW;;;LW)"
        opis = ctypes.c_void_p()
        if not self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(opis), None):
            raise self._blad()
        z = _Zabezpieczenia(rozmiar=ctypes.sizeof(_Zabezpieczenia), opis=opis.value)
        return ctypes.addressof(z), z  # opis zostaje do końca Kamila: kilkadziesiąt bajtów na uruchomienie

    # --- program
    def zadanie_programu(self, pamiec: int, okna: bool) -> int:
        """Zadanie, które zamyka całe drzewo razem ze sobą. `okna`: także bez schowka, cudzych okien i wylogowania."""
        z = self.zadanie(None)
        limity = procesy._Rozszerzone()  # noqa: SLF001
        limity.podstawowe.co = 0x2000 | 0x400 | 0x200 | 0x8  # zamknij z zadaniem, bez okna błędu, pamięć, procesy
        limity.podstawowe.ile_procesow, limity.pamiec_zadania = PROCESOW, pamiec
        ui = ctypes.c_uint32(0xFF)
        if not self.k.SetInformationJobObject(z, 9, ctypes.byref(limity), ctypes.sizeof(limity)) or (
            okna and not self.k.SetInformationJobObject(z, 4, ctypes.byref(ui), ctypes.sizeof(ui))
        ):
            blad = self._blad()
            self.zamknij(z)
            raise blad
        return z

    def start(
        self,
        argv: list[str],
        cwd: str,
        env: dict[str, str],
        kontener: str | None,
        zdolnosci: list[str],
        stdin: int,
        stdout: int,
        stderr: int,
    ) -> tuple[int, int]:
        """Wstrzymany proces: (uchwyt, pid). Dziedziczy tylko podane uchwyty. `kontener` None: bez ochrony."""
        ile = 2 if kontener else 1
        rozmiar = ctypes.c_size_t()
        self.k.InitializeProcThreadAttributeList(None, ile, 0, ctypes.byref(rozmiar))
        lista = ctypes.create_string_buffer(rozmiar.value)
        if not self.k.InitializeProcThreadAttributeList(lista, ile, 0, ctypes.byref(rozmiar)):
            raise self._blad()
        sidy: list[ctypes.c_void_p] = []
        try:
            rozne = list(dict.fromkeys((stdin, stdout, stderr)))
            uchwyty = (ctypes.c_void_p * len(rozne))(*rozne)
            atrybuty: list[tuple[int, Any]] = [(_ATR_UCHWYTY, uchwyty)]
            if kontener:
                for s in (kontener, *zdolnosci):
                    sidy.append(self._sid(s))
                wpisy = (_Zdolnosc * max(1, len(zdolnosci)))(*((s.value, 4) for s in sidy[1:]))
                opis = _Kontener(sid=sidy[0].value, zdolnosci=ctypes.addressof(wpisy), ile=len(zdolnosci))
                atrybuty.append((_ATR_KONTENER, opis))
            for numer, wartosc in atrybuty:
                if not self.k.UpdateProcThreadAttribute(
                    lista, 0, numer, ctypes.byref(wartosc), ctypes.sizeof(wartosc), None, None
                ):
                    raise self._blad()
            si = _Start(cb=ctypes.sizeof(_Start), flagi=0x100, stdin=stdin, stdout=stdout, stderr=stderr)
            si.atrybuty = ctypes.addressof(lista)
            pi = _Proces()
            blok = ctypes.create_unicode_buffer(blok_srodowiska(env))
            polecenie = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            flagi = _ROZSZERZONY_START | _WSTRZYMANY | _BEZ_KONSOLI | _UNICODE | _NIZSZY_PRIORYTET | _NOWA_GRUPA
            if not self.k.CreateProcessW(
                None, polecenie, None, None, 1, flagi, blok, cwd, ctypes.byref(si), ctypes.byref(pi)
            ):
                raise self._blad()
            self.zamknij(pi.watek)
            return pi.proces, pi.pid
        finally:
            self.k.DeleteProcThreadAttributeList(lista)
            for s in sidy:
                self.k.LocalFree(s)

    def czekaj(self, proces: int, ms: int) -> int | None:
        """Kod wyjścia albo None, gdy program jeszcze działa."""
        if self.k.WaitForSingleObject(proces, ms) != 0:
            return None
        kod = ctypes.c_uint32()
        if not self.k.GetExitCodeProcess(proces, ctypes.byref(kod)):
            raise self._blad()
        return kod.value

    def zabij(self, proces: int) -> None:
        self.k.TerminateProcess(proces, 1)

    def uchwyt(self, fd: int) -> int:
        """Uchwyt Windowsa dla pliku, który ma odziedziczyć program."""
        import msvcrt

        h = msvcrt.get_osfhandle(fd)  # type: ignore[attr-defined]
        os.set_handle_inheritable(h, True)  # type: ignore[attr-defined]
        return h


_system: Any = None
_system_blokada = threading.Lock()


def _windows() -> Any:
    global _system
    with _system_blokada:
        if _system is None:
            _system = _System()
        return _system


def blok_srodowiska(env: dict[str, str]) -> str:
    """Zmienne w postaci, której chce CreateProcessW: posortowane i zakończone pustym wpisem (drugi zamykający znak
    dokłada bufor)."""
    return "".join(f"{k}={v}\0" for k, v in sorted(env.items(), key=lambda x: x[0].upper()))


# --- uprawnienia do folderów ------------------------------------------------------------------------------------------
_zgody = threading.Lock()


def _dowiazanie(p: str | Path) -> bool:
    return os.path.islink(p) or os.path.isjunction(p)


def _daj(s: Any, sciezka: Path, sid: str, prawa: int, *, dziedzicz: bool = True, na_nowo: bool = False) -> bool:
    """Dopisuje zgodę, gdy jej brakuje. False: już była."""
    if not na_nowo and s.prawa(str(sciezka), [sid]) & prawa == prawa:
        return False
    s.nadaj(str(sciezka), sid, prawa, dziedzicz)
    return True


def _uzupelnij(s: Any, katalog: Path, sid: str, prawa: int, *, glebokosc: int = 3, limit: int = 3000) -> None:
    """Plik przeniesiony do folderu zachowuje stare uprawnienia, więc nie dziedziczy naszej zgody. Szukamy takich
    w górnych poziomach i dopisujemy ją. Dowiązań nie ruszamy: zgoda trafiłaby na cudzy plik."""
    poziom = [str(katalog)]
    for _ in range(glebokosc):
        nizej: list[str] = []
        for k in poziom:
            try:
                wpisy = list(os.scandir(k))
            except OSError:
                continue
            for e in wpisy:
                limit -= 1
                if limit < 0:
                    return
                if _dowiazanie(e.path):
                    continue
                katalog_ = e.is_dir(follow_symlinks=False)
                try:
                    dopisane = _daj(s, Path(e.path), sid, prawa, dziedzicz=katalog_)
                except OSError as x:
                    log.debug("uprawnienia %s: %s", e.name, x)
                    continue
                if katalog_ and not dopisane:
                    nizej.append(e.path)
        poziom = nizej


def _daj_programom(s: Any, kontener: str, odczyt: list[Path], programy: list[Path], na_nowo: bool) -> None:
    """Python, biblioteki i Node: kontener może je czytać i uruchamiać. To, co leży w Program Files, już może."""
    gdzie = list(dict.fromkeys(odczyt))
    gdzie += [p for p in dict.fromkeys(programy) if p.exists() and not any(p.is_relative_to(k) for k in gdzie)]
    for k in gdzie:
        try:
            if na_nowo or s.prawa(str(k), [kontener, WSZYSTKIE_KONTENERY]) & CZYTANIE != CZYTANIE:
                s.nadaj(str(k), kontener, CZYTANIE, k.is_dir())
        except OSError as x:  # np. katalog administratora: czy to przeszkadza, rozstrzygnie próba
            log.info("komputer Kamila: nie mogę dopisać uprawnień do %s: %s", k.name, x)


# --- droga do pośrednika ----------------------------------------------------------------------------------------------
# Ten sam kod po obu stronach potoku. Potok nie umie zamknąć jednego kierunku, a połączenie WWW tego potrzebuje, więc
# każda wiadomość ma na początku bajt: 0 to dane, 1 to „z tej strony już nic nie będzie”.
LACZE = """
import socket, threading
def _do_potoku(gniazdo, potok):
    try:
        while dane := gniazdo.recv(65536):
            potok.send_bytes(b"\\0" + dane)
        potok.send_bytes(b"\\1")
    except (OSError, EOFError, ValueError):
        pass
def _z_potoku(potok, gniazdo):
    try:
        while (w := potok.recv_bytes())[:1] == b"\\0":
            gniazdo.sendall(w[1:])
    except (OSError, EOFError, ValueError, TypeError):
        pass
    try:
        gniazdo.shutdown(socket.SHUT_WR)
    except OSError:
        pass
def przelej(potok, gniazdo):
    t = threading.Thread(target=_do_potoku, args=(gniazdo, potok), daemon=True)
    t.start()
    _z_potoku(potok, gniazdo)
    t.join(30)
    for x in (gniazdo, potok):
        try:
            x.close()
        except OSError:
            pass
    t.join(5)
"""
_lacze: dict[str, Any] = {}
exec(compile(LACZE, "lacze", "exec"), _lacze)  # noqa: S102 - nasz stały tekst, ten sam co w piaskownicy
_przelej: Callable[[Any, Any], None] = _lacze["przelej"]


class _Most:
    """Potok, przez który program z piaskownicy dochodzi do pośrednika. Kontener nie ma sieci, więc innej drogi nie ma."""

    def __init__(self, s: Any, sid: str, port: int) -> None:
        self.port = port
        self.adres = rf"\\.\pipe\openkamil-{secrets.token_hex(12)}"
        self._koniec = False
        self._nasluch = self._otworz(s, sid)
        threading.Thread(target=self._sluchaj, name="komputer-most", daemon=True).start()

    def _otworz(self, s: Any, sid: str) -> Any:
        import _winapi  # tylko Windows
        from multiprocessing import connection

        adres_zabezpieczen, trzymaj = s.zabezpieczenia_potoku(sid)

        class Nasluch(connection.PipeListener):  # type: ignore[name-defined]
            _trzymaj = trzymaj

            def _new_handle(self, first: bool = False) -> int:
                w: Any = _winapi
                flagi = w.PIPE_ACCESS_DUPLEX | w.FILE_FLAG_OVERLAPPED
                if first:
                    flagi |= w.FILE_FLAG_FIRST_PIPE_INSTANCE
                tryb = w.PIPE_TYPE_MESSAGE | w.PIPE_READMODE_MESSAGE | w.PIPE_WAIT | 0x8  # bez innych komputerów
                return w.CreateNamedPipe(
                    self._address,
                    flagi,
                    tryb,
                    w.PIPE_UNLIMITED_INSTANCES,
                    65536,
                    65536,
                    w.NMPWAIT_WAIT_FOREVER,
                    adres_zabezpieczen,
                )

        return Nasluch(self.adres)

    def _sluchaj(self) -> None:
        while not self._koniec:
            try:
                potok = self._nasluch.accept()
            except (OSError, AssertionError) as e:
                if not self._koniec:
                    log.warning("most piaskownicy: %s", e)
                    time.sleep(0.2)
                continue
            if self._koniec:
                potok.close()
                return
            threading.Thread(target=self._obsluz, args=(potok,), daemon=True).start()

    def _obsluz(self, potok: Any) -> None:
        import socket

        try:
            gniazdo = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        except OSError:
            potok.close()
            return
        gniazdo.settimeout(None)
        _przelej(potok, gniazdo)

    def zamknij(self) -> None:
        self._koniec = True
        try:  # `accept` czeka na połączenie, więc łączymy się sami, żeby zobaczył koniec
            from multiprocessing import connection

            connection.Client(self.adres, "AF_PIPE").close()
        except (OSError, EOFError, ValueError):
            pass
        self._nasluch.close()


# --- pliki startowe w środku ------------------------------------------------------------------------------------------
# Różnice Windowsa, na których program napisany po prostu wywraca się w kontenerze:
# - katalog założony z prawami 0700 Python zamyka dla wszystkich poza kontem, więc kontener nie wszedłby do własnego;
# - nazwane potoki wolno mu tworzyć tylko pod LOCAL;
# - spis typów plików z rejestru bywa częściowo zamknięty;
# - bez trybu UTF-8 zwykłe open() pisze w stronie kodowej systemu i gubi część znaków;
# - python.exe środowiska (np. z uv) to osobny program, który dopiero uruchamia właściwego Pythona. W kontenerze wypisuje
#   ostrzeżenia i zamyka uchwyty, więc programy dostają od razu właściwego, ze wskazanym środowiskiem;
# - urządzenie NUL bywa zamknięte, a bez niego nie rusza nawet subprocess.DEVNULL. Udaje je pusty plik, który znika razem
#   z ostatnim uchwytem: zapis przesuwa w nim wspólne miejsce na koniec, więc odczyt zawsze widzi pustkę.
POPRAWKI = r"""
import builtins, io, mimetypes, os, sys, tempfile
if _python := os.environ.get("KAMIL_SRODOWISKO_PYTHONA"):
    # Python czyta tę zmienną przy starcie i od razu ją usuwa, a następny też ma trafić do tego samego środowiska.
    os.environ["__PYVENV_LAUNCHER__"] = _python
    if sys.executable == _python:
        sys.executable = sys._base_executable
_mkdir = os.mkdir
def mkdir(path, mode=0o777, **k):
    return _mkdir(path, 0o777 if mode == 0o700 else mode, **k)
os.mkdir = mkdir
_mktemp = tempfile.mktemp
def mktemp(suffix="", prefix="tmp", dir=None):
    if prefix.startswith("\\\\.\\pipe\\") and not prefix.startswith("\\\\.\\pipe\\LOCAL\\"):
        prefix = "\\\\.\\pipe\\LOCAL\\" + prefix[9:]
    return _mktemp(suffix, prefix, dir)
tempfile.mktemp = mktemp
try:
    mimetypes.init()
except OSError:
    mimetypes.MimeTypes.read_windows_registry = lambda self, strict=True: None
    mimetypes.init()
try:
    os.close(os.open(os.devnull, os.O_RDWR))
except PermissionError:
    os.environ["KAMIL_BEZ_NUL"] = "1"
    _os_open, _io_open = os.open, io.open
    def _to_nul(p):
        return isinstance(p, (str, os.PathLike)) and os.fspath(p) in _NUL
    _NUL = {f(os.devnull) for f in (str, str.upper, str.capitalize)} | {"\\\\.\\nul", "\\\\.\\NUL"}
    def os_open(path, flags, mode=0o777, **k):
        if not _to_nul(path):
            return _os_open(path, flags, mode, **k)
        znika = getattr(os, "O_TEMPORARY", 0) | getattr(os, "O_BINARY", 0)
        return _os_open(tempfile.mktemp(".nul"), os.O_RDWR | os.O_CREAT | os.O_EXCL | znika, 0o600)
    def io_open(file, mode="r", *a, **k):
        return _io_open(os_open(file, 0) if _to_nul(file) else file, mode, *a, **k)
    os.open, builtins.open, io.open = os_open, io_open, io_open
if not sys.flags.utf8_mode:
    _open = io.open
    def _utf8(file, mode="r", buffering=-1, encoding=None, *a, **k):
        if encoding in (None, "locale") and "b" not in mode:
            encoding = "utf-8"
        return _open(file, mode, buffering, encoding, *a, **k)
    builtins.open = io.open = _utf8
# Poza piaskownicą: pakiety i moduły z karty zgody. Na końcu, żeby żaden nie udawał biblioteki Pythona.
for _k in os.environ.get("KAMIL_NA_KONCU", "").split(os.pathsep):
    if _k and _k not in sys.path:
        sys.path.append(_k)
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
"""

# Node sprawdza każdy katalog od C:\ w dół, a kontener nie może ich czytać. Wtedy bierzemy ścieżkę bez sprawdzania.
# Drugi kłopot to programy uruchamiane z Node: potoki do nich zakłada pod \\.\pipe\uv\, a kontenerowi wolno tylko pod
# \\.\pipe\LOCAL\. Odmowę bierze za zajętą nazwę i próbuje bez końca, więc każde exec i spawn wisiałoby do limitu czasu.
# Zakładamy je więc sami: przy czekaniu na program wyjście idzie przez pliki, w pozostałych przez potok o dozwolonej
# nazwie. `ignore` dostaje pusty plik, gdy urządzenie NUL jest zamknięte.
WEZEL = r"""'use strict';
const fs = require('fs'), path = require('path');
const obejdz = (f) => { const g = function (p, o) { try { return f.call(fs, p, o); } catch (e) {
  if (e && (e.code === 'EPERM' || e.code === 'EACCES')) return path.resolve(String(p)); throw e; } };
  g.native = f.native || f; return g; };
fs.realpathSync = obejdz(fs.realpathSync);
const dawne = fs.realpath;
fs.realpath = function (p, o, cb) { const c = typeof o === 'function' ? o : cb;
  dawne.call(fs, p, typeof o === 'function' ? {} : o, (e, w) =>
    e && (e.code === 'EPERM' || e.code === 'EACCES') ? c(null, path.resolve(String(p))) : c(e, w)); };
fs.realpath.native = dawne.native;
if (process.env.KAMIL_KONTENER) {
  const cp = require('child_process'), net = require('net'), os = require('os');
  const { PassThrough, Duplex } = require('stream');
  let bezNul = false, numer = 0;
  try { fs.closeSync(fs.openSync(os.devNull, 'r+')); }
  catch (e) { bezNul = !!e && (e.code === 'EPERM' || e.code === 'EACCES'); }
  const nazwa = () => 'kamil-' + process.pid + '-' + Date.now().toString(36) + '-' + (++numer);
  const lista = (s) => { const l = typeof s === 'string' ? [s, s, s] : [...(s || [])];
    while (l.length < 3) l.push(undefined);
    return l.map((x, i) => (x == null ? (i < 3 ? 'pipe' : 'ignore') : x === 'overlapped' ? 'pipe' : x)); };
  const pusty = (x, i) => bezNul && x === 'ignore' && i < 3;
  const plik = (tresc) => { const p = path.join(os.tmpdir(), nazwa());
    if (tresc !== undefined) fs.writeFileSync(p, tresc);
    return { p, fd: fs.openSync(p, tresc === undefined ? 'w+' : 'r') }; };
  const oddaj = (z) => { for (const x of z) { try { fs.closeSync(x.fd); } catch {}
    if (x.p) try { fs.unlinkSync(x.p); } catch {} } };

  const dwukierunkowy = (we, wy) => {
    const d = new Duplex({ read() { wy.resume(); }, write(x, k, cb) { we.write(x, k, () => cb()); },
      final(cb) { we.end(); cb(); }, destroy(e, cb) { we.destroy(); wy.destroy(); cb(e); } });
    wy.on('data', (x) => { if (!d.push(x)) wy.pause(); }).on('end', () => d.push(null)).pause();
    return d.on('end', () => d.destroy()); };

  // Jeden koniec potoku dostaje program jako zwykły uchwyt, drugi czytamy i piszemy tutaj.
  const lacze = (i) => {
    const adres = '\\\\.\\pipe\\LOCAL\\' + nazwa(), we = new PassThrough(), wy = new PassThrough();
    let g = null, luzno = false;
    const serwer = net.createServer((s) => {
      g = s; serwer.close();
      if (luzno) g.unref();
      g.on('error', () => {}).on('close', () => {
        we.destroy();
        if (!wy.writableEnded) wy.end();
      });
      if (i) g.pipe(wy); else g.on('finish', () => g.destroy()).resume();
      if (i === 0 || i > 2) we.pipe(g);
      if (we.destroyed && !we.readableEnded || wy.destroyed) g.destroy();
    });
    we.on('error', () => {}).on('close', () => { if (g && !we.readableEnded) g.destroy(); });
    wy.on('error', () => {}).on('close', () => { if (g) g.destroy(); });
    serwer.on('error', () => {}).listen(adres);
    let fd;
    try { fd = fs.openSync(adres, 'r+'); } catch (e) { serwer.close(); throw e; }
    const strumien = i === 0 ? we : i < 3 ? wy : dwukierunkowy(we, wy);
    strumien.unref = () => { luzno = true; serwer.unref(); if (g) g.unref(); return strumien; };
    strumien.ref = () => { luzno = false; serwer.ref(); if (g) g.ref(); return strumien; };
    return { fd, strumien };
  };

  const start = cp.ChildProcess.prototype.spawn;
  cp.ChildProcess.prototype.spawn = function (o) {
    const stdio = lista(o && o.stdio), zajete = [], strumienie = new Map();
    if (stdio.includes('ipc')) throw new Error("W piaskownicy na Windowsie nie ma kanału IPC (fork, stdio 'ipc'). " +
      'We własnym kodzie użyj worker_threads albo spawn i rozmowy przez stdin i stdout. Program, który sam woła fork, ' +
      'uruchom po zgodzie właściciela przez komputer_bez_ochrony.');
    let w;
    try {
      const nowe = stdio.map((x, i) => {
        if (x !== 'pipe' && !pusty(x, i)) return x;
        const z = x === 'pipe' ? lacze(i) : plik(i ? undefined : '');
        zajete.push(z);
        if (z.strumien) strumienie.set(i, z.strumien);
        return z.fd;
      });
      w = start.call(this, { ...o, stdio: nowe });
    } catch (e) { for (const s of strumienie.values()) s.destroy(); throw e; } finally { oddaj(zajete); }
    for (const [i, s] of strumienie) {
      if (this.stdio) this.stdio[i] = s;
      if (i < 3) this[['stdin', 'stdout', 'stderr'][i]] = s;
      if (!i || !this.pid) continue;
      // „close” przychodzi dopiero, gdy program się skończył i całe wyjście jest odebrane.
      this._closesNeeded++;
      s.on('close', () => { if (++this._closesGot === this._closesNeeded)
        this.emit('close', this.exitCode, this.signalCode); });
    }
    return w;
  };

  for (const polecenie of ['spawnSync', 'execFileSync', 'execSync']) {
    const f = cp[polecenie];
    cp[polecenie] = function (...a) {
      const n = a.length - 1, sa = n > 0 && (a[n] == null || (typeof a[n] === 'object' && !Array.isArray(a[n])));
      const o = (sa && a[n]) || {}, stdio = lista(o.stdio), pliki = [];
      const kod = o.encoding && o.encoding !== 'buffer' ? o.encoding : null;
      const uzupelnij = (w) => {
        w.output = stdio.map((x, i) => { if (!i || x !== 'pipe') return null;
          const b = fs.readFileSync(pliki[i].p); return kod ? b.toString(kod) : b; });
        w.stdout = w.output[1]; w.stderr = w.output[2];
        if (polecenie !== 'spawnSync' && !o.stdio && w.stderr.length) process.stderr.write(w.stderr);
        return w;
      };
      try {
        const nowe = stdio.map((x, i) => {
          if (x !== 'pipe' && !pusty(x, i)) return x;
          const we = x === 'pipe' && o.input != null ? o.input : '';
          pliki[i] = plik(i ? undefined : typeof we === 'string' ? Buffer.from(we, kod || 'utf8') : we);
          return pliki[i].fd;
        });
        a.splice(sa ? n : n + 1, 1, { ...o, input: undefined, stdio: nowe });
        const w = f.apply(this, a);
        if (polecenie !== 'spawnSync') return uzupelnij({}).stdout;
        return w.output ? uzupelnij(w) : w;
      } catch (e) {
        if (e && e.output) { uzupelnij(e); if (e.stderr && e.stderr.length) e.message += '\n' + e.stderr; }
        throw e;
      } finally { oddaj(pliki.filter(Boolean)); }
    };
  }
  require('module').syncBuiltinESMExports();
}
"""

_WSTEP = (
    LACZE
    + POPRAWKI
    + """
def _polacz(gniazdo):
    from multiprocessing.connection import Client
    try:
        potok = Client(POTOK, "AF_PIPE")
    except (OSError, EOFError):
        gniazdo.close()
        return
    przelej(potok, gniazdo)
def _nasluchuj(s):
    while True:
        try:
            g, _ = s.accept()
        except OSError:
            return
        threading.Thread(target=_polacz, args=(g,), daemon=True).start()
if POTOK:
    _s = socket.socket()
    _s.bind(("127.0.0.1", 0))
    _s.listen(64)
    _port = _s.getsockname()[1]
    threading.Thread(target=_nasluchuj, args=(_s,), daemon=True).start()
    SRODOWISKO = {k: f"http://127.0.0.1:{_port}" + v[len(POSREDNIK):] if v == POSREDNIK or v.startswith(POSREDNIK + "/") else v
                  for k, v in SRODOWISKO.items()}
# Windows podmienia kontenerowi katalogi tymczasowe na własne, więc ustawiamy swoje jeszcze raz.
os.environ.update(SRODOWISKO)
tempfile.tempdir = None
"""
)

# Powłoka działa pod naszym Pythonem: to on trzyma łącznik z internetem. Wejście (NUL) otworzył jeszcze Kamil, bo
# z kontenera może się to nie udać.
_POWLOKA = """
import subprocess
_p = subprocess.Popen(POLECENIE, env=SRODOWISKO, stdin=0)
_kod = _p.wait() & 0xFFFFFFFF
os._exit(_kod - (1 << 32) if _kod >> 31 else _kod)
"""


def _wykonaj_plik(p: Path) -> str:
    return f'exec(compile(open({str(p)!r}, encoding="utf-8").read(), {p.name!r}, "exec"))\n'


def start_programu(tmp: Path, skrypt: Path, pakiety: list[str], bez_ochrony: bool = False) -> str:
    """Plik startowy programu w Pythonie: wstęp, folder pracy w sys.path i dopiero potem kod modelu. Bez ochrony
    folder i pakiety dopisuje na końcu sam wstęp (KAMIL_NA_KONCU)."""
    sciezki = "" if bez_ochrony else f"sys.path.insert(0, os.getcwd())\nsys.path.extend({pakiety!r})\n"
    return (
        _wykonaj_plik(tmp / "wstep.py")
        + "import runpy, sys\n"
        + sciezki
        + f'sys.argv = ["skrypt.py"]\nrunpy.run_path({str(skrypt)!r}, run_name="__main__")\n'
    )


# --- powłoka ----------------------------------------------------------------------------------------------------------
OPIS_POWLOKI = (
    "Windows PowerShell 5.1 (nie bash). Ścieżki pisz względem folderu zespołu (dane\\plik.csv albo dane/plik.csv), "
    "ze spacją w cudzysłowie; polskie znaki działają. Zamiast && pisz ; albo osobne linie, zamiast $NAZWA pisz "
    "$env:NAZWA (np. $env:DO_WATKU), zamiast /dev/null i nul pisz $null. Są curl.exe, tar.exe, python, pip, node i npm (gdy "
    "są zainstalowane), Expand-Archive, Invoke-WebRequest (strony z tego komputera, localhost, pobieraj przez curl.exe). Dłuższy kod w Pythonie uruchom przez kod_uruchom"
)


def _ps(tekst: str | Path) -> str:
    """Tekst w apostrofach. Drukarskie (‘ ’ ‚ ‛) PowerShell też bierze za koniec tekstu, więc podwajamy każdy."""
    return "'" + re.sub("['\u2018\u2019\u201a\u201b]", r"\g<0>\g<0>", str(tekst)) + "'"


# Start idzie przez samo .NET: polecenia od plików i folderów są w modułach, a w kontenerze PowerShell sam ich nie
# znajduje. Treść jako blok, nie plik .ps1, żeby `exit 7` z polecenia był kodem wyjścia całego programu.
_START = "$t={tmp};. ([ScriptBlock]::Create([IO.File]::ReadAllText($t+'\\start.ps1')))"

# Każdy krok zapisuje w $KamilStart czas i powód błędu: gdy coś nie wstanie, widać co, bez dostępu do tego komputera.
_START_PS = r"""$global:KamilStart = @('PowerShell ' + [int]([DateTime]::Now - [Diagnostics.Process]::GetCurrentProcess().StartTime).TotalMilliseconds + ' ms')
function global:_kamil_krok([string]$nazwa, [scriptblock]$co) {
  $zegar = [Diagnostics.Stopwatch]::StartNew()
  $powod = ''
  try { [void](. $co) } catch {
    $x = $_.Exception.GetBaseException()
    $powod = ' BLAD ' + $x.GetType().Name + ': ' + $x.Message
  }
  $global:KamilStart += $nazwa + ' ' + $zegar.ElapsedMilliseconds + ' ms' + $powod
  $powod -eq ''
}
$s = $ExecutionContext.SessionState
# PowerShell przy starcie zagląda do C:\ i gdy nie może, zostaje bez dysku, a bez niego nie znajdzie żadnego pliku.
[void](_kamil_krok 'dyski' {
  $sa = @($s.Drive.GetAll() | ForEach-Object { $_.Name })
  $f = [Reflection.BindingFlags]'NonPublic,Public,Instance'
  $w = $s.GetType().GetProperty('Internal', $f).GetValue($s, $null)
  $g = $w.GetType().GetProperty('GlobalScope', $f).GetValue($w, $null)
  $p = $s.Provider.GetOne('FileSystem')
  foreach ($d in @DYSKI@) {
    if ($sa -notcontains $d) {
      $n = [Management.Automation.PSDriveInfo]::new($d, $p, ($d + ':\'), '', $null)
      [void]$g.GetType().GetMethod('NewDrive', $f).Invoke($g, @($n))
    }
  }
})
# Najpierw moduły systemu: PowerShell przegląda foldery po kolei, a jeden duży pakiet to kilkanaście sekund szukania.
$env:PSModulePath = "$PSHOME\Modules;$env:ProgramFiles\WindowsPowerShell\Modules"
foreach ($m in 'Management', 'Utility') {
  $calosc = _kamil_krok "modul $m" {
    Import-Module "$PSHOME\Modules\Microsoft.PowerShell.$m\Microsoft.PowerShell.$m.psd1" -Global -ErrorAction Stop
  }
  if (-not $calosc) {
    [void](_kamil_krok "biblioteka $m" {
      $b = "Microsoft.PowerShell.Commands.$m, Version=3.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"
      Import-Module -Assembly ([Reflection.Assembly]::Load($b)) -Global -ErrorAction Stop
    })
  }
}
# Set-Location sprawdza każdy folder od C:\ w dół (wielkość liter w nazwach), a kontener nie może czytać C:\Users. Folder,
# do którego program ma prawo, ustawiamy więc wprost, z prawdziwą ścieżką.
function global:_kamil_wejdz([string]$cel) {
  $s = $ExecutionContext.SessionState
  if (-not [IO.Path]::IsPathRooted($cel)) {
    $cel = [IO.Path]::Combine($s.Path.CurrentFileSystemLocation.ProviderPath, $cel)
  }
  $cel = [IO.Path]::GetFullPath($cel).TrimEnd('\')
  if ($cel.Length -lt 4 -or $cel[1] -ne ':' -or -not [IO.Directory]::Exists($cel)) { return $false }
  $d = $s.Drive.Get($cel.Substring(0, 1))
  try {
    $f = [Reflection.BindingFlags]'NonPublic,Public,Instance'
    $w = $s.GetType().GetProperty('Internal', $f).GetValue($s, $null)
    $w.GetType().GetProperty('ProvidersCurrentWorkingDrive', $f).GetValue($w, $null)[$d.Provider] = $d
    $w.GetType().GetProperty('CurrentDrive', $f).SetValue($w, $d, $null)
  } catch {
    # Bez wnętrzności PowerShella: najpierw folder na tym samym dysku, który wolno czytać.
    $obok = if ($PSHOME[0] -eq $cel[0]) { $PSHOME } else { $cel.Substring(0, 3) }
    [void]$s.Path.SetLocation($obok)
    $d = $s.Drive.Current
  }
  $d.CurrentLocation = $cel.Substring(3)
  $global:PWD = $s.Path.CurrentLocation
  $s.Path.CurrentLocation.ProviderPath -eq $cel
}
$jest = $false
foreach ($folder in @($env:KAMIL_FOLDER, @PRACA@)) {  # tam skończyło poprzednie polecenie, a jak się nie da, to folder pracy
  if ($jest -or -not $folder) { continue }
  $jest = _kamil_krok 'folder' {
    if (-not $env:KAMIL_KONTENER) { $s.Path.SetLocation([Management.Automation.WildcardPattern]::Escape($folder)) }
    elseif (-not (_kamil_wejdz $folder)) { throw 'inny folder niz trzeba' }
  }
}
if (-not $jest) {
  $jest = _kamil_krok 'folder jako dysk' {
    New-PSDrive -Name Folder -PSProvider FileSystem -Root @PRACA@ -Scope Global -ErrorAction Stop
    $s.Path.SetLocation('Folder:\')
  }
}
if (-not $jest) {
  'PowerShell nie wszedl do folderu pracy, wiec nic nie uruchomil. To samo zrob w Pythonie przez kod_uruchom.'
  $global:KamilStart
  exit 1
}
if ($env:KAMIL_KONTENER) {
  function global:_kamil_idz([string]$cel, [bool]$doslownie) {
    $cel = $cel -replace '^.*?FileSystem::'
    if ($(try { _kamil_wejdz $cel } catch { $false })) { return $true }
    if ($doslownie -or $cel -eq '') { return $false }
    # Folder z gwiazdką, ~ albo dyskiem, który założyło polecenie.
    $c = @(Microsoft.PowerShell.Management\Resolve-Path -Path $cel -ErrorAction SilentlyContinue)
    $c.Count -eq 1 -and $(try { _kamil_wejdz $c[0].ProviderPath } catch { $false })
  }
  function global:Set-Location {
    [CmdletBinding(DefaultParameterSetName = 'Path')]
    param(
      [Parameter(ParameterSetName = 'Path', Position = 0, ValueFromPipeline = $true)][string]$Path,
      [Parameter(ParameterSetName = 'LiteralPath', Mandatory = $true, ValueFromPipelineByPropertyName = $true)]
      [Alias('PSPath')][string]$LiteralPath,
      [switch]$PassThru,
      [string]$StackName
    )
    process {
      $b = @{ ErrorAction = 'Stop' }
      foreach ($x in $PSBoundParameters.Keys) { if ($x -ne 'ErrorAction') { $b[$x] = $PSBoundParameters[$x] } }
      try { Microsoft.PowerShell.Management\Set-Location @b } catch {
        $powod = $_
        if (-not (_kamil_idz ($LiteralPath + $Path) ([bool]$LiteralPath))) { $PSCmdlet.WriteError($powod) }
        elseif ($PassThru) { $ExecutionContext.SessionState.Path.CurrentLocation }
      }
    }
  }
  # Push-Location bez ścieżki też „wchodzi” do bieżącego folderu, a Pop-Location do odłożonego. Stos obsługujemy więc
  # wprost: samo odłożenie i zdjęcie folderu nie sprawdza niczego na dysku.
  function global:Push-Location {
    [CmdletBinding(DefaultParameterSetName = 'Path')]
    param(
      [Parameter(ParameterSetName = 'Path', Position = 0, ValueFromPipeline = $true, ValueFromPipelineByPropertyName = $true)]
      [string]$Path,
      [Parameter(ParameterSetName = 'LiteralPath', Mandatory = $true, ValueFromPipelineByPropertyName = $true)]
      [Alias('PSPath')][string]$LiteralPath,
      [switch]$PassThru,
      [Parameter(ValueFromPipelineByPropertyName = $true)][string]$StackName
    )
    process {
      $ExecutionContext.SessionState.Path.PushCurrentLocation($StackName)
      $b = if ($LiteralPath) { @{ LiteralPath = $LiteralPath } } elseif ($Path) { @{ Path = $Path } }
      if ($b) {
        try { Set-Location @b -ErrorAction Stop } catch { $PSCmdlet.WriteError($_); return }
      }
      if ($PassThru) { $ExecutionContext.SessionState.Path.CurrentLocation }
    }
  }
  function global:Pop-Location {
    [CmdletBinding()]
    param([switch]$PassThru, [Parameter(ValueFromPipelineByPropertyName = $true)][string]$StackName)
    process {
      $sciezki = $ExecutionContext.SessionState.Path
      $cel = ''
      try {
        $stos = $sciezki.LocationStack($StackName)
        if ($stos.Count) { $cel = $stos.Peek().ProviderPath }
        [void]$sciezki.PopLocation($StackName)
      } catch {
        # Odłożony folder jest już zdjęty ze stosu, brakuje tylko wejścia.
        $powod = $_
        if (-not $cel -or -not (_kamil_idz $cel $true)) { $PSCmdlet.WriteError($powod); return }
      }
      if ($PassThru) { $sciezki.CurrentLocation }
    }
  }
  # Remove-Item, Move-Item i Rename-Item sprawdzają, czy to nie bieżący folder, a do tego też czytają każdy folder od
  # C:\ w dół. Ścieżki z nazwą dostawcy (takiej używa Get-ChildItem | Remove-Item) tak nie sprawdzają, więc tę podajemy.
  function global:_kamil_sciezka([string]$x, [bool]$doslownie) {
    $tu = $ExecutionContext.SessionState.Path.CurrentLocation
    # Rejestr, env:, dysk założony przez polecenie albo ścieżka już z dostawcą: bez zmian.
    if ($tu.Provider.Name -ne 'FileSystem' -or $x -match '^$|^[^\\/]*::|^[^\\/:]{2,}:|^.:(?![\\/])') { return $x }
    $od = ''
    if ($x -match '^~([\\/]|$)') { $od = $tu.Provider.Home; $x = $x.Substring(1) }
    elseif ($x -match '^[\\/](?![\\/])') { $od = [IO.Path]::GetPathRoot($tu.ProviderPath) }
    elseif ($x -notmatch '^([\\/]{2}|.:)') { $od = $tu.ProviderPath }
    if ($od -and -not $doslownie) { $od = [Management.Automation.WildcardPattern]::Escape($od) }
    if ($od) { $x = $od + '\' + $x }
    $siec = $x -match '^[\\/]{2}'
    $czesci = [Collections.Generic.List[string]]::new()
    foreach ($y in $x -split '[\\/]+') {
      if ($y -eq '..') { if ($czesci.Count -gt 1 + $siec) { $czesci.RemoveAt($czesci.Count - 1) } }
      elseif ($y -ne '' -and $y -ne '.') { $czesci.Add($y) }
    }
    $x = $czesci -join '\'
    if ($siec) { $x = '\\' + $x } elseif ($czesci.Count -eq 1) { $x += '\' }
    'Microsoft.PowerShell.Core\FileSystem::' + $x
  }
@PLIKI@
}
# Nieznanego polecenia PowerShell szuka we wszystkich modułach komputera, co przy literówce trwa pół minuty. Sami
# sprawdzamy tylko spisy poleceń modułów systemu: ułamek sekundy, a Compress-Archive i reszta dalej ładują się same.
$global:PSModuleAutoLoadingPreference = 'ModuleQualified'
$ExecutionContext.InvokeCommand.CommandNotFoundAction = {
  param($nazwa, $zdarzenie)
  if ($nazwa -notmatch '^\w+-\w+$') { return }
  $wzor = '(?i)(?<![\w-])' + $nazwa + '(?![\w-])'
  foreach ($k in $env:PSModulePath -split ';') {
    if (-not [IO.Directory]::Exists($k)) { continue }
    foreach ($m in [IO.Directory]::GetDirectories($k)) {
      try {
        $spis = '\' + [IO.Path]::GetFileName($m) + '.psd1'
        $wersje = @([IO.Directory]::GetDirectories($m))
        [Array]::Reverse($wersje)
        foreach ($p in @($m) + $wersje) {
          if (-not [IO.File]::Exists($p + $spis)) { continue }
          if ([IO.File]::ReadAllText($p + $spis) -notmatch $wzor) { continue }
          Import-Module ($p + $spis) -Global -ErrorAction Stop
          $c = $ExecutionContext.InvokeCommand.GetCommand($nazwa, [Management.Automation.CommandTypes]'Cmdlet,Function,Alias')
          if ($c) { $zdarzenie.Command = $c; return }
        }
      } catch {}
    }
  }
}
$Error.Clear()
try {
  $u = [Text.UTF8Encoding]::new($false)
  [Console]::OutputEncoding = $u
  $OutputEncoding = $u
} catch {}
$ProgressPreference = 'SilentlyContinue'
# Podpowiedzi Kamila mówią o $DO_WATKU. Bez tego `> $DO_WATKU/raport.txt` pisałoby do C:\raport.txt.
$global:DO_WATKU = $env:DO_WATKU
$global:FOLDER_ZESPOLU = $env:FOLDER_ZESPOLU
$PSDefaultParameterValues['*:Encoding'] = 'utf8'
$PSDefaultParameterValues['Invoke-WebRequest:UseBasicParsing'] = $true
try {
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072
  if ($env:HTTPS_PROXY) { [Net.WebRequest]::DefaultWebProxy = [Net.WebProxy]::new($env:HTTPS_PROXY) }
} catch {}
try { $Host.UI.RawUI.BufferSize = [Management.Automation.Host.Size]::new(400, 3000) } catch {}
foreach ($n in 'curl', 'wget') { if (Test-Path "alias:$n") { Remove-Item "alias:$n" -Force } }
# PowerShell 5.1 gubi cudzysłowy w środku argumentów, a tekst z cudzysłowem i spacją dzieli na kawałki. Cały wiersz
# składamy więc sami, a po --% trafia do programu bez zmian. Pliki .cmd psują znaki > i &, dlatego nie idziemy przez nie.
function global:_kamil_argument([string]$x) {
  if ($x -ne '' -and $x -notmatch '[\s"]') { return $x }
  '"' + [regex]::Replace([regex]::Replace($x, '(\\*)"', '$1$1\"'), '(\\+)$', '$1$1') + '"'
}
function global:_kamil_program($program, $stale, $reszta, $wejscie) {
  $a = @(@($stale) + @($reszta) | ForEach-Object { $_ } | Where-Object { $null -ne $_ } | ForEach-Object { _kamil_argument $_ })
  $env:KAMIL_ARGUMENTY = ' ' + ($a -join ' ')  # spacja, bo pusta zmienna znika i nazwa poszłaby do programu
  if ($null -ne $wejscie) {
    $wejscie | & $program --% %KAMIL_ARGUMENTY%
  } else {
    & $program --% %KAMIL_ARGUMENTY%
  }
}
@FUNKCJE@
$global:LASTEXITCODE = 0
$global:KamilOk = $true
$polecenie = [IO.File]::ReadAllText($t + '\polecenie.ps1')
$bledy = $null
[void][Management.Automation.Language.Parser]::ParseInput($polecenie, [ref]$null, [ref]$bledy)
if ($bledy) {
  'PowerShell nie rozumie tego polecenia, wiec nic nie uruchomil:'
  $wiersze = $polecenie -split "`r?`n"
  foreach ($b in $bledy | Select-Object -First 5) {
    $n = $b.Extent.StartLineNumber
    while ($n -gt 1 -and -not ([string]$wiersze[$n - 1]).Trim()) { $n-- }
    'wiersz ' + $n + ': ' + ([string]$wiersze[$n - 1]).Trim()
    '  ' + $b.Message
  }
  exit 1
}
function global:_kamil_stan([string]$plik) {
  if (-not @STAN@) { return }
  try {
    $b = [Text.StringBuilder]::new()
    foreach ($z in [Environment]::GetEnvironmentVariables().GetEnumerator()) { [void]$b.Append([string]$z.Key + '=' + $z.Value + [char]0) }
    [IO.File]::WriteAllText(@TMP@ + '\' + $plik, $b.ToString(), [Text.UTF8Encoding]::new($false))
  } catch {}
}
_kamil_stan 'env_przed'
try { . ([ScriptBlock]::Create($polecenie + "`n" + '$global:KamilOk = $?')) } catch {
  $_ | Out-String -Width 400
  exit 1
} finally {  # także po `exit` w poleceniu
  _kamil_stan 'env_po'
  if (@STAN@) {
    try { [IO.File]::WriteAllText(@TMP@ + '\cwd', $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath) } catch {}
  }
}
if ($global:KamilOk) { exit 0 }
if ($global:LASTEXITCODE) { exit $global:LASTEXITCODE }
exit 1
"""


# Zastępcze polecenie na plikach w kontenerze: to samo co w PowerShellu, tylko ze ścieżką, której wolno mu użyć. Błąd
# jednej ścieżki nie przerywa reszty polecenia.
_PLIK_PS = r"""  function global:@NAZWA@ {
    [CmdletBinding(DefaultParameterSetName = 'Path', SupportsShouldProcess = $true)]
    param(
      [Parameter(ParameterSetName = 'Path', Mandatory = $true, Position = 0, ValueFromPipeline = $true,
        ValueFromPipelineByPropertyName = $true)][@TYP@]$Path,
      [Parameter(ParameterSetName = 'LiteralPath', Mandatory = $true, ValueFromPipelineByPropertyName = $true)]
      [Alias('PSPath')][@TYP@]$LiteralPath,
      @POLA@
    )
    process {
      $rodzaj = $PSCmdlet.ParameterSetName
      $doslownie = $rodzaj -eq 'LiteralPath'
      $b = @{}
      foreach ($x in $PSBoundParameters.Keys) {
        if ($x -notmatch '^(Path|LiteralPath|ErrorAction|OutBuffer|\w+Variable)$') { $b[$x] = $PSBoundParameters[$x] }
      }
      foreach ($x in 'NewName', 'Destination') { if ($b.ContainsKey($x)) { $b[$x] = [string](Get-Variable $x -ValueOnly) } }
      $tu = $ExecutionContext.SessionState.Path.CurrentLocation.ProviderPath + '\'
      foreach ($x in $(if ($doslownie) { $LiteralPath } else { $Path })) {
        $c = @{ $rodzaj = (_kamil_sciezka $x $doslownie) }
        $bledy = @()
        if ($c[$rodzaj] -ne $x) {
          # To samo pytanie, które zadaje PowerShell: folderu, w którym stoi, ani folderu nad nim nie rusza.
          $zajety = ''
          foreach ($r in @(Microsoft.PowerShell.Management\Resolve-Path @c -ErrorAction SilentlyContinue)) {
            $pelna = $r.ProviderPath.TrimEnd('\')
            $pominiety = @($b['Exclude'] | Where-Object { $_ -and [IO.Path]::GetFileName($pelna) -like $_ }).Count -gt 0
            if (-not $pominiety -and $tu.StartsWith($pelna + '\', [StringComparison]::OrdinalIgnoreCase)) { $zajety = $pelna }
          }
          if ($zajety) {
            $e = [InvalidOperationException]::new('W tym folderze teraz pracujesz, najpierw z niego wyjdź (cd): ' + $zajety)
            $PSCmdlet.WriteError([Management.Automation.ErrorRecord]::new($e, 'FolderWUzyciu', 'InvalidOperation', $zajety))
            continue
          }
        }
        try {
          Microsoft.PowerShell.Management\@NAZWA@ @c @b -ErrorAction SilentlyContinue -ErrorVariable bledy
        } catch { $bledy = @($bledy) + $_ }
        foreach ($e in $bledy) { if ($e -is [Management.Automation.ErrorRecord]) { $PSCmdlet.WriteError($e) } }
      }
    }
  }"""
_WYBOR_PS = "[string]$Filter, [string[]]$Include, [string[]]$Exclude, [switch]$Force"
_CEL_PS = "[Parameter(@M@Position = 1, ValueFromPipelineByPropertyName = $true)][string]$"
_PLIKI_PS = "\n".join(
    _PLIK_PS.replace("@NAZWA@", nazwa).replace("@TYP@", typ).replace("@POLA@", pola)
    for nazwa, typ, pola in (
        ("Remove-Item", "string[]", f"{_WYBOR_PS}, [switch]$Recurse"),
        ("Move-Item", "string[]", f"{_CEL_PS.replace('@M@', '')}Destination, {_WYBOR_PS}, [switch]$PassThru"),
        (
            "Rename-Item",
            "string",
            f"{_CEL_PS.replace('@M@', 'Mandatory = $true, ')}NewName, [switch]$Force, [switch]$PassThru",
        ),
    )
)


def _funkcja(nazwa: str, program: str, stale: list[str]) -> str:
    lista = ", ".join(_ps(x) for x in stale)
    return (
        f"function global:{nazwa} {{ $w = if ($MyInvocation.ExpectingInput) {{ @($input) }} else {{ $null }}; "
        f"_kamil_program {_ps(program)} @({lista}) $args $w }}"
    )


def polecenia(python: list[str], pip: bool, node: str | None, npm: str | None, npx: str | None) -> dict:
    """Nazwa polecenia -> (program, stałe argumenty). `python`: jak uruchomić Pythona z dowolnymi argumentami."""
    p: dict[str, tuple[str, list[str]]] = {n: (python[0], python[1:]) for n in ("python", "python3", "py")}
    if pip:
        p |= {n: (python[0], [*python[1:], "-m", "pip"]) for n in ("pip", "pip3")}
    if node:
        p["node"] = (node, [])
        for n, cli in (("npm", npm), ("npx", npx)):
            if cli:
                p[n] = (node, [cli])
    return p


def shimy(bin_: Path, programy: dict[str, tuple[str, list[str]]]) -> None:
    """Te same polecenia jako pliki .cmd: dla programów, które uruchamiają je same, bez PowerShella. Wyjście chcp łapie
    pętla, bo NUL bywa w kontenerze zamknięty."""
    bin_.mkdir(exist_ok=True)
    for nazwa, (program, stale) in programy.items():
        wiersz = " ".join(f'"{x}"' for x in (program, *stale)).replace("%", "%%")
        (bin_ / f"{nazwa}.cmd").write_text(
            f"@echo off\r\nfor /f %%i in ('chcp 65001') do rem\r\n{wiersz} %*\r\n", encoding="utf-8", newline=""
        )


def skrypt_powloki(
    polecenie: str, tmp: Path, praca: Path, programy: dict[str, tuple[str, list[str]]], stan: bool = False
) -> list[str]:
    """Polecenie w pliku .ps1 i PowerShell, który je wykona. `stan`: zapisz folder i zmienne dla następnego polecenia
    (`komputer_stan`)."""
    litery = dict.fromkeys(x.drive[:1].upper() for x in (praca, tmp, Path(_katalog_windows())) if x.drive)
    start = _START_PS
    for znak, wartosc in (
        ("@PLIKI@", _PLIKI_PS),
        ("@DYSKI@", f"@({','.join(_ps(x) for x in litery)})"),
        ("@PRACA@", _ps(praca)),
        ("@TMP@", _ps(tmp)),
        ("@STAN@", "$true" if stan else "$false"),
        ("@FUNKCJE@", "\n".join(_funkcja(n, p, s) for n, (p, s) in programy.items())),
    ):
        start = start.replace(znak, wartosc)
    for nazwa, tekst in (
        ("start.ps1", start),
        ("polecenie.ps1", polecenie),
    ):
        # Bez znacznika na początku PowerShell 5.1 czyta plik w stronie kodowej systemu i psuje polskie znaki.
        (tmp / nazwa).write_text(tekst, encoding="utf-8-sig", newline="\r\n")
    return [
        _powershell(),
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        _START.format(tmp=_ps(tmp)),
    ]


def _katalog_windows() -> str:
    return os.environ.get("SYSTEMROOT") or r"C:\Windows"


def _powershell() -> str:
    return "\\".join((_katalog_windows(), "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))


# --- środowisko -------------------------------------------------------------------------------------------------------
_Z_SYSTEMU = (
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "PATHEXT",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "PROGRAMDATA",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
)


def python_wprost() -> str:
    """Python bez programu startowego środowiska; o środowisku mówi mu wtedy zmienna __PYVENV_LAUNCHER__."""
    return str(Path(sys._base_executable).resolve()) if _srodowisko_pythona() else sys.executable


def _srodowisko_pythona() -> dict[str, str]:
    if getattr(sys, "frozen", False) or sys.prefix == sys.base_prefix:
        return {}
    return dict.fromkeys(("__PYVENV_LAUNCHER__", "KAMIL_SRODOWISKO_PYTHONA"), sys.executable)


def srodowisko(
    env: dict[str, str], praca: Path, tmp: Path, pakiety: list[Path], bez_ochrony: bool = False
) -> dict[str, str]:
    """Zmienne z `komputer._srodowisko` przełożone na Windowsa. Z systemu bierzemy tylko nazwy z listy, więc klucze
    i tokeny ze środowiska Kamila nie przechodzą. Bez ochrony programy systemu są przed pakietami, a Python i Windows
    nie szukają modułów ani programów w bieżącym folderze: tam mogą leżeć pliki od kogoś obcego."""
    win = _katalog_windows()
    system = [f"{win}\\System32", win, f"{win}\\System32\\Wbem", f"{win}\\System32\\WindowsPowerShell\\v1.0"]
    if git := shutil.which("git"):
        system.append(str(Path(git).parent))
    # npm na Windowsie kładzie polecenia wprost w swoim katalogu, a pip zależnie od wersji w bin albo Scripts
    programy = [str(k / x) for k in pakiety for x in ("python/bin", "python/Scripts", "npm")]
    for nazwa in ("local", "roaming", "poprawki"):
        (tmp / nazwa).mkdir(exist_ok=True)
    poprawki = tmp / "poprawki" / "sitecustomize.py"
    poprawki.write_text(POPRAWKI, encoding="utf-8")
    (tmp / "wezel.js").write_text(WEZEL, encoding="utf-8")
    (tmp / "_curlrc").write_text("ssl-revoke-best-effort\n", encoding="utf-8")
    e = {k: v for k in _Z_SYSTEMU if (v := os.environ.get(k))}
    e |= {k: v for k, v in env.items() if k not in ("LANG", "LC_ALL")}
    e |= _srodowisko_pythona()
    if bez_ochrony:
        e |= {"PYTHONSAFEPATH": "1", "NoDefaultCurrentDirectoryInExePath": "1"}
    e |= {
        "SYSTEMROOT": win,
        "USERPROFILE": str(praca),
        "HOMEDRIVE": praca.drive,  # stąd PowerShell bierze ~ i $HOME
        "HOMEPATH": str(praca)[len(praca.drive) :],
        "USERNAME": "kamil",
        "TEMP": str(tmp),
        "TMP": str(tmp),
        "LOCALAPPDATA": str(tmp / "local"),
        "APPDATA": str(tmp / "roaming"),
        "PATH": os.pathsep.join([str(tmp / "bin"), *([*system, *programy] if bez_ochrony else [*programy, *system])]),
        "PSMODULEPATH": f"{win}\\System32\\WindowsPowerShell\\v1.0\\Modules",
        "PYTHONUTF8": "1",
        "PYTHONPATH": os.pathsep.join(x for x in (str(poprawki.parent), env.get("PYTHONPATH", "")) if x),
        "KAMIL_POPRAWKI": str(poprawki),
        "CURL_HOME": str(tmp),
        "NODE_PRESERVE_SYMLINKS": "1",
        "NODE_PRESERVE_SYMLINKS_MAIN": "1",
        "NODE_OPTIONS": f'--require "{(tmp / "wezel.js").as_posix()}"',
    }
    return e


# --- jedno uruchomienie -----------------------------------------------------------------------------------------------
class Program:
    """Działający program z tymi polami `subprocess.Popen`, których używa komputer Kamila."""

    def __init__(self, s: Any, zadanie: int, proces: int, pid: int, stdout: Any) -> None:
        self._s, self._zadanie, self._proces = s, zadanie, proces
        self.pid, self.stdout, self.returncode = pid, stdout, None
        self._blokada = threading.Lock()
        procesy.inne_zadania.add(zadanie)

    def _sprawdz(self, ms: int) -> int | None:
        with self._blokada:
            if self.returncode is None:
                self.returncode = self._s.czekaj(self._proces, ms)
                if self.returncode is not None:  # to, co program zostawił w tle, kończy się razem z nim
                    self._s.zakoncz(self._zadanie)
                    procesy.inne_zadania.discard(self._zadanie)
                    self._s.zamknij(self._zadanie)
                    self._s.zamknij(self._proces)
            return self.returncode

    def poll(self) -> int | None:
        return self._sprawdz(0)

    def wait(self, timeout: float | None = None) -> int:
        koniec = None if timeout is None else time.monotonic() + timeout
        while (kod := self._sprawdz(50)) is None:
            if koniec is not None and time.monotonic() >= koniec:
                raise subprocess.TimeoutExpired("program", timeout or 0)
        return kod

    def zabij(self) -> None:
        with self._blokada:
            if self.returncode is None:
                self._s.zakoncz(self._zadanie)

    def pidy(self) -> list[int]:
        with self._blokada:
            return (self._s.pidy(self._zadanie) or []) if self.returncode is None else []

    def zajete(self) -> int:
        """Pamięć całego drzewa."""
        return sum(self._s.pamiec(p) for p in self.pidy())


def terminal() -> bool:
    """Program w piaskownicy Windowsa nie dostaje jeszcze terminala, w którym mógłby o coś zapytać."""
    return False


class Piaskownica:
    """Jedno uruchomienie. `with Piaskownica(...) as p:` → `p.start(polecenie, env)`."""

    def __init__(
        self,
        praca: Path,
        tmp: Path,
        odczyt: list[Path],
        programy: list[Path],
        *,
        python: list[str],
        zespol: Path | None = None,
        pomijane: tuple[str, ...] = (),
        port: int | None = None,
        powloka: bool = False,
        pamiec: int = 2 * 1024**3,
        bez_ochrony: bool = False,
        na_nowo: bool = False,
        pakiety: Path | None = None,
    ) -> None:
        """`odczyt`, `programy`, `zespol`, `pomijane`: jak w `komputer_linux`; `python`: czym uruchomić plik .py;
        `port`: pośrednik na 127.0.0.1 (None: bez internetu); `pamiec`: twardy limit całego drzewa; `na_nowo`: dopisz
        uprawnienia do programów, nawet gdy katalog je ma (po aktualizacji mogą ich nie mieć pojedyncze pliki);
        `pakiety`: gdy `praca` to kopia robocza, wspólny katalog z tym, co instalują pip i npm."""
        self.praca, self.tmp, self.odczyt, self.programy = praca, tmp, odczyt, programy
        self.python, self.zespol, self.pomijane, self.port = python, zespol, pomijane, port
        self.powloka, self.pamiec, self.bez_ochrony, self.na_nowo = powloka, pamiec, bez_ochrony, na_nowo
        self.pakiety = pakiety
        self.kontener: str | None = None
        self.zdolnosci: list[str] = []
        self.most: _Most | None = None

    def __enter__(self) -> Piaskownica:
        if self.bez_ochrony:
            return self
        s = _windows()
        zapis = _zdolnosc_folderu("zapis", self.praca)
        self.zdolnosci = [zapis]
        with _zgody:
            self.kontener = s.profil(PROFIL)
            _daj_programom(s, self.kontener, self.odczyt, self.programy, self.na_nowo)
            # Ta sama zgoda na katalog tymczasowy i pakiety: pip przenosi je stamtąd razem z uprawnieniami, więc
            # z osobną zgodą następny program by ich nie przeczytał. Do folderu zespołu ta zgoda nie wpuszcza.
            wspolna = zapis
            if self.pakiety is not None:
                wspolna = _zdolnosc_folderu("pakiety", self.pakiety)
                self.zdolnosci.append(wspolna)
                if _dowiazanie(self.pakiety):
                    self.pakiety.unlink()
                self.pakiety.mkdir(parents=True, exist_ok=True)
                _daj(s, self.pakiety, wspolna, ZAPIS)
                _uzupelnij(s, self.pakiety, wspolna, ZAPIS)
            _daj(s, self.tmp, wspolna, ZAPIS, na_nowo=True)
            if self.praca != self.tmp:
                _daj(s, self.praca, zapis, ZAPIS)
                _uzupelnij(s, self.praca, zapis, ZAPIS)
            if self.zespol is not None and self.zespol.is_dir():  # zespół może jeszcze nie mieć folderu
                self._zespol(s, self.zespol)
        if self.port:
            potok = zdolnosc(f"openkamil.potok.{secrets.token_hex(16)}")
            self.zdolnosci.append(potok)
            self.most = _Most(s, potok, self.port)
        return self

    def _zespol(self, s: Any, zespol: Path) -> None:
        """Folder zespołu tylko do odczytu, bez plików zlecenia, które akurat tam pracuje. Zgodę na wejście ma sam
        folder, a na zawartość każdy wpis osobno, więc nowy katalog zlecenia nie dostaje jej z góry."""
        odczyt = _zdolnosc_folderu("odczyt", zespol)
        self.zdolnosci.append(odczyt)
        _daj(s, zespol, odczyt, CZYTANIE, dziedzicz=False)
        with os.scandir(zespol) as it:
            wpisy = [Path(e.path) for e in it if e.name not in self.pomijane and not _dowiazanie(e.path)]
        for p in wpisy:
            try:
                if not _daj(s, p, odczyt, CZYTANIE, dziedzicz=p.is_dir()) and p.is_dir():
                    _uzupelnij(s, p, odczyt, CZYTANIE, glebokosc=2)
            except OSError as x:
                log.info("folder zespołu: %s bez odczytu dla rozmowy prywatnej: %s", p.name, x)

    def __exit__(self, *_: object) -> None:
        if self.most is not None:
            self.most.zamknij()
            self.most = None

    def _pliki_startowe(self, polecenie: list[str], env: dict[str, str]) -> list[str]:
        stale = {
            "POTOK": self.most.adres if self.most else "",
            "POSREDNIK": f"http://127.0.0.1:{PORT}",
            "SRODOWISKO": env,
        }
        (self.tmp / "wstep.py").write_text(
            "".join(f"{k} = {v!r}\n" for k, v in stale.items()) + _WSTEP, encoding="utf-8"
        )
        if not self.powloka:
            return polecenie
        start = self.tmp / "powloka.py"
        start.write_text(
            _wykonaj_plik(self.tmp / "wstep.py") + f"POLECENIE = {polecenie!r}\n" + _POWLOKA, encoding="utf-8"
        )
        return [*self.python, str(start)]

    def start(self, polecenie: list[str], env: dict[str, str]) -> Program:
        s = _windows()
        if not self.bez_ochrony:
            env = env | {"KAMIL_KONTENER": "1"}
        argv = self._pliki_startowe(polecenie, env)
        for okna in (True, False):
            # Zadania z zakazem okien nie da się włożyć w inne, a Kamil sam może w jakimś działać. Wtedy zostaje samo
            # drzewo procesów i pamięć; kontener dalej pilnuje reszty.
            zadanie = s.zadanie_programu(self.pamiec, okna)
            try:
                program = self._w_zadaniu(s, zadanie, argv, env)
            except _NieDaSiePrzypisac as e:
                s.zamknij(zadanie)
                if not okna:
                    raise OSError(f"Windows nie przyjął programu do zadania: {e}") from e
                continue
            except BaseException:
                s.zamknij(zadanie)
                raise
            return program
        raise AssertionError

    def _w_zadaniu(self, s: Any, zadanie: int, argv: list[str], env: dict[str, str]) -> Program:
        czytaj, pisz = os.pipe()
        # Osobny uchwyt na błędy, choć do tego samego potoku: niektóre programy startowe (np. python.exe w środowisku
        # z uv) zamykają swoje wyjście, a wspólny uchwyt zamknęliby razem z nim i Windows przerywa je w kontenerze.
        bledy = os.dup(pisz)
        cisza = os.open(os.devnull, os.O_RDONLY)
        try:
            uchwyty = [s.uchwyt(x) for x in (cisza, pisz, bledy)]
            proces, pid = s.start(argv, str(self.praca), env, self.kontener, self.zdolnosci, *uchwyty)
        except BaseException:
            os.close(czytaj)
            raise
        finally:
            for x in (cisza, pisz, bledy):
                os.close(x)
        try:
            try:
                s.przypisz(zadanie, proces)
            except OSError as e:
                raise _NieDaSiePrzypisac(str(e)) from e
            if not s.wznow(proces):
                raise OSError("Windows nie uruchomił programu")
        except BaseException:
            s.zabij(proces)
            s.zamknij(proces)
            os.close(czytaj)
            raise
        return Program(s, zadanie, proces, pid, os.fdopen(czytaj, "rb"))


class _NieDaSiePrzypisac(Exception):
    pass


# --- czy tu działa ----------------------------------------------------------------------------------------------------
_blokada = threading.Lock()
_wynik: tuple[float, str] | None = None  # (kiedy, powód braku albo "")
_bez_nul = False  # próba pokazała, że kontener nie otworzy urządzenia NUL

NARZEDZIE_BEZ_OCHRONY = "komputer_bez_ochrony"
_BRAK = (
    "Na tym komputerze nie udało się zamknąć programu w osobnym miejscu ({}). Kamil nie uruchamia niczego bez tej "
    "ochrony po cichu. Co dalej: poproś właściciela o zgodę przez " + NARZEDZIE_BEZ_OCHRONY + " (karta pokaże mu cały "
    "program), a po zgodzie program ruszy z załącznikami i z plikami folderu zespołu, które podasz w polu pliki."
)

_PROBA = """
import os, sys
wynik = []
open("proba.txt", "w", encoding="utf-8").write("zażółć")
if open("proba.txt", encoding="utf-8").read() != "zażółć":
    wynik.append("zapis")
try:
    open({straznik!r}, encoding="utf-8").read()
    wynik.append("odczyt spoza folderu")
except PermissionError:
    pass
try:
    open({straznik!r} + ".nowy", "w").close()
    wynik.append("zapis poza folderem")
except PermissionError:
    pass
print("NUL:zamkniete" if os.environ.get("KAMIL_BEZ_NUL") else "NUL:otwarte")
print("KAMIL:" + (",".join(wynik) or "ok"))
"""


def bez_nul() -> str:
    """Zdanie dla Kamila, gdy na tym Windowsie piaskownica nie ma urządzenia NUL; inaczej pusty tekst."""
    if not _bez_nul:
        return ""
    return (
        "W piaskownicy na tym Windowsie nie ma urządzenia NUL. Zamiast > nul i > /dev/null pisz > $null, a w cmd "
        'i w programach podaj plik w katalogu tymczasowym (np. "%TEMP%\\nic.txt"). Program, który sam otwiera NUL '
        f"(np. git), uruchom po zgodzie właściciela przez {NARZEDZIE_BEZ_OCHRONY}."
    )


def brak(odczyt: list[Path], programy: list[Path], python: list[str], dane: Path) -> str:
    """Pusty tekst, gdy piaskownica działa; inaczej zdania dla człowieka: czego brakuje i co z tym zrobić."""
    global _wynik
    with _blokada:
        teraz = time.monotonic()
        if _wynik is None or (_wynik[1] and teraz - _wynik[0] > PROBA_CO_S):
            powod = _sprobuj(odczyt, programy, python, dane)
            if powod:
                log.warning("komputer Kamila bez ochrony: %s", powod)
            _wynik = (time.monotonic(), _BRAK.format(powod) if powod else "")
        return _wynik[1]


def _sprobuj(odczyt: list[Path], programy: list[Path], python: list[str], dane: Path) -> str:
    """Prawdziwy program w kontenerze: ma zapisać plik u siebie i nie dostać się do pliku obok. Druga próba dopisuje
    uprawnienia jeszcze raz, bo po aktualizacji część plików aplikacji może ich nie mieć."""
    powod = ""
    for na_nowo in (False, True):
        try:
            if _windows().wersja() < MIN_WERSJA:
                return "ten Windows jest za stary, potrzebny jest Windows 10 w wersji 1809 albo nowszy"
            powod = _proba(odczyt, programy, python, dane, na_nowo)
        except (OSError, AttributeError) as e:
            powod = f"{type(e).__name__}: {e}"
        if not powod:
            return ""
    return powod[:300]


def _proba(odczyt: list[Path], programy: list[Path], python: list[str], dane: Path, na_nowo: bool) -> str:
    global _bez_nul
    tmp = nowy_tymczasowy(dane)
    straznik = tmp.with_suffix(".txt")
    try:
        straznik.write_text("nie dla programu", encoding="utf-8")
        (tmp / "proba.py").write_text(_PROBA.format(straznik=str(straznik)), encoding="utf-8")
        (tmp / "start.py").write_text(start_programu(tmp, tmp / "proba.py", []), encoding="utf-8")
        env = srodowisko({}, tmp, tmp, [])
        with Piaskownica(tmp, tmp, odczyt, programy, python=python, na_nowo=na_nowo) as p:
            program = p.start([*python, str(tmp / "start.py")], env)
            wyjscie: list[bytes] = []
            czytnik = threading.Thread(target=lambda: wyjscie.append(program.stdout.read()), daemon=True)
            czytnik.start()
            try:
                kod = program.wait(PROBA_S)
            except subprocess.TimeoutExpired:
                program.zabij()
                program.wait(10)
                return f"próbny program nie skończył się w {PROBA_S} s"
            czytnik.join(5)
        tekst = b"".join(wyjscie).decode("utf-8", "replace").strip()
        if kod == 0 and tekst.endswith("KAMIL:ok"):
            _bez_nul = "NUL:zamkniete" in tekst
            return ""
        ostatnia = (tekst.splitlines() or ["bez wyjścia"])[-1]
        return f"kod {kod:#x}, {ostatnia}"
    finally:
        for p in (straznik, Path(f"{straznik}.nowy")):
            p.unlink(missing_ok=True)
        usun(tmp)


# --- katalogi tymczasowe ----------------------------------------------------------------------------------------------
def nowy_tymczasowy(dane: Path) -> Path:
    """Katalog tymczasowy programu na dysku z danymi Kamila. Krótka nazwa, bo Windows liczy znaki w całej ścieżce.
    Zwykły mkdir: `mkdtemp` zamknąłby go przed kontenerem."""
    k = dane.resolve() / "kod-tmp" / f"k-{secrets.token_hex(4)}"
    k.mkdir(parents=True)
    return k


def usun(k: Path) -> None:
    """Usuwa katalog. Windows nie usunie pliku tylko do odczytu ani takiego, który ktoś (np. antywirus) jeszcze trzyma,
    więc zdejmujemy ochronę i próbujemy kilka razy; resztę weźmie `posprzataj`."""

    def odblokuj(funkcja: Callable[[str], Any], sciezka: str, _: BaseException) -> None:
        if not _dowiazanie(sciezka):
            try:
                os.chmod(sciezka, stat.S_IWRITE | stat.S_IREAD)
                funkcja(sciezka)
            except OSError:
                pass

    for przerwa in (0.0, 0.2, 1.0):
        time.sleep(przerwa)
        shutil.rmtree(k, onexc=odblokuj)
        if not k.exists():
            return


def posprzataj(dane: Path, starsze_s: float = 24 * 3600) -> None:
    """Katalogi po programach, które przerwało zamknięcie Kamila."""
    k = dane.resolve() / "kod-tmp"
    granica = time.time() - starsze_s
    for d in list(k.glob("k-*")) if k.is_dir() else ():
        try:
            if d.stat().st_mtime < granica:
                usun(d) if d.is_dir() else d.unlink(missing_ok=True)
        except OSError:
            continue
