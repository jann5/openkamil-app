"""Windows: rzeczy, które Mac i Linux dają Pythonowi od razu, a tu trzeba po nie sięgnąć do systemu.

- `wlacz`: raz przy starcie serwera (zapis plików odporny na antywirusa, sieć firmowa z ustawień Windowsa);
- `pamiec`: ile pamięci ma komputer i ile jest wolne;
- `strefa`: strefa czasowa pod nazwą, którą zna Python („Europe/Warsaw”), a nie nazwą Windowsa;
- `posrednik` i `certyfikaty_firmy`: pośrednik (proxy) i certyfikaty wgrane przez administratora firmy.

Nic tu nie wymaga praw administratora. Poza Windowsem nikt tego modułu nie woła.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import hashlib
import logging
import os
import re
import shutil
import socket
import ssl
import threading
import time
import urllib.request
import warnings
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openkamil import prawa_windows

log = logging.getLogger(__name__)

ZAJETY = (5, 32, 33)  # odmowa dostępu, plik otwarty przez inny program, zablokowany fragment
ZAJETY_FOLDER = (*ZAJETY, 145)  # „folder nie jest pusty”: skasowany plik znika, dopiero gdy ostatni program go puści
CZEKAJ_S = 2.0
CZEKAJ_FOLDER_S = 8.0  # zamknięta przeglądarka zwalnia pliki profilu, dopiero gdy skończą się jej procesy w tle
CO_ILE_S = 60  # laptop zmienia sieć: dom, firma, VPN
PAC_S = 600
CZEKAJ_NA_SIEC_S = 1.0  # tyle start czeka na wykrycie pośrednika; reszta dzieje się w tle
USTAWIENIA = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
LISTA_URZEDOW = r"SOFTWARE\Microsoft\SystemCertificates\AuthRoot\AutoUpdate"
ADRES_PROBNY = "https://api.anthropic.com/"  # o ten adres pytamy skrypt sieci firmowej (PAC)
TEN_KOMPUTER = ("localhost", "127.0.0.1", "::1")


# --- pliki ------------------------------------------------------------------------------------------------------------
def cierpliwie(
    podmien: Callable[..., None], czas_s: float = CZEKAJ_S, kody: tuple[int, ...] = ZAJETY
) -> Callable[..., None]:
    """Antywirus i indeks wyszukiwania otwierają świeży plik na ułamek sekundy, a Windows nie pozwala wtedy podmienić
    ani przenieść pliku, ani skasować folderu. Na Macu to się nie zdarza, więc reszta kodu tego nie wie: próbujemy ponownie tutaj."""

    @functools.wraps(podmien)
    def z_powtorka(*a: Any, **k: Any) -> None:
        koniec = time.monotonic() + czas_s
        przerwa = 0.02
        while True:
            try:
                return podmien(*a, **k)
            except OSError as e:
                if getattr(e, "winerror", None) not in kody or time.monotonic() >= koniec:
                    raise
            time.sleep(przerwa)
            przerwa = min(przerwa * 2, 0.25)

    z_powtorka.cierpliwa = True  # type: ignore[attr-defined]
    return z_powtorka


def _cierpliwe_pliki() -> None:
    for nazwa in ("replace", "rename"):
        if not hasattr(getattr(os, nazwa), "cierpliwa"):
            setattr(os, nazwa, cierpliwie(getattr(os, nazwa)))
    if not hasattr(shutil.rmtree, "cierpliwa"):
        shutil.rmtree = cierpliwie(shutil.rmtree, CZEKAJ_FOLDER_S, ZAJETY_FOLDER)  # type: ignore[assignment]


# --- komputer ---------------------------------------------------------------------------------------------------------
class _Pamiec(ctypes.Structure):
    """MEMORYSTATUSEX"""

    _fields_ = [
        ("rozmiar", ctypes.c_uint32),
        ("zajete_procent", ctypes.c_uint32),
        *((n, ctypes.c_uint64) for n in ("cala", "wolna", "plik", "plik_wolny", "wirtualna", "wirtualna_wolna", "x")),
    ]


def pamiec() -> tuple[int, int] | None:
    """(cała pamięć w bajtach, procent wolnej) albo None, gdy system nie odpowiedział."""
    p = _Pamiec()
    p.rozmiar = ctypes.sizeof(p)
    try:
        if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(p)):
            return None
    except (AttributeError, OSError):
        return None
    return int(p.cala), 100 - int(p.zajete_procent)


def strefa() -> str | None:
    """Nazwa IANA z biblioteki ICU, którą ma Windows 10 1703 i nowszy. None: nie udało się."""
    for biblioteka in ("icu.dll", "icuin.dll"):
        try:
            pytaj = ctypes.WinDLL(biblioteka).ucal_getDefaultTimeZone
        except (AttributeError, OSError):
            continue
        nazwa, blad = (ctypes.c_uint16 * 128)(), ctypes.c_int(0)
        ile = pytaj(nazwa, 128, ctypes.byref(blad))
        if blad.value <= 0 and 0 < ile < 128:  # wartości ujemne to w ICU ostrzeżenia, nie błędy
            return "".join(map(chr, nazwa[:ile]))
    return None


# --- pośrednik firmy ---------------------------------------------------------------------------------------------------
def _ustawienia_internetu() -> dict[str, Any]:
    import winreg

    wynik: dict[str, Any] = {}
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, USTAWIENIA) as k:  # type: ignore[attr-defined]
        for nazwa in ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL"):
            with contextlib.suppress(OSError):
                wynik[nazwa] = winreg.QueryValueEx(k, nazwa)[0]  # type: ignore[attr-defined]
    with contextlib.suppress(AttributeError, OSError):
        wynik["wykrywaj"] = _wykrywa_sam()
    return wynik


class _UstawieniaWinHttp(ctypes.Structure):
    """WINHTTP_CURRENT_USER_IE_PROXY_CONFIG"""

    _fields_ = [
        ("wykrywaj", ctypes.c_int),
        ("skrypt", ctypes.c_void_p),
        ("serwer", ctypes.c_void_p),
        ("wyjatki", ctypes.c_void_p),
    ]


def _wykrywa_sam() -> bool:
    """„Automatycznie wykryj ustawienia” w Ustawieniach Windowsa. Rejestr trzyma to w nieopisanym ciągu bajtów."""
    http, jadro = ctypes.WinDLL("winhttp"), ctypes.WinDLL("kernel32")
    jadro.GlobalFree.argtypes = [ctypes.c_void_p]
    u = _UstawieniaWinHttp()
    if not http.WinHttpGetIEProxyConfigForCurrentUser(ctypes.byref(u)):
        return False
    for p in (u.skrypt, u.serwer, u.wyjatki):
        if p:
            jadro.GlobalFree(p)
    return bool(u.wykrywaj)


def _serwery(wpis: str) -> dict[str, str]:
    """„proxy:8080” albo „http=a:80;https=b:443;socks=c:1080” na adresy z początkiem."""
    zm: dict[str, str] = {}
    for czesc in re.split(r"[;\s]+", wpis.strip()):
        rodzaj, jest, adres = czesc.rpartition("=")
        rodzaj = rodzaj.lower()
        if not adres or (jest and rodzaj not in ("http", "https", "socks")):
            continue
        pelny = adres if "://" in adres else f"{'socks5' if rodzaj == 'socks' else 'http'}://{adres}"
        for nazwa in {"http": ["HTTP_PROXY"], "https": ["HTTPS_PROXY"], "socks": ["ALL_PROXY"]}.get(
            rodzaj, ["HTTP_PROXY", "HTTPS_PROXY"]
        ):
            zm.setdefault(nazwa, pelny)
    return zm


def _wyjatki(wpis: str) -> list[str]:
    """Wyjątki Windowsa zapisane tak, jak czytają je programy AI: „*.firma.pl” → „.firma.pl”, „10.*” → „10.0.0.0/8”."""
    wynik = []
    for x in re.split(r"[;,\s]+", wpis.strip().lower()):
        x = x.partition("://")[2] or x
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){0,2}\.\*(\.\*)*", x):
            liczby = [c for c in x.split(".") if c != "*"]
            wynik.append(".".join([*liczby, "0", "0", "0"][:4]) + f"/{8 * len(liczby)}")
        elif x and not x.startswith("<") and "*" not in x.lstrip("*"):
            wynik.append(x.lstrip("*") or "*")
    return wynik


class _OpcjePac(ctypes.Structure):
    """WINHTTP_AUTOPROXY_OPTIONS"""

    _fields_ = [
        ("flagi", ctypes.c_uint32),
        ("wykrywanie", ctypes.c_uint32),
        ("adres", ctypes.c_wchar_p),
        ("zapas", ctypes.c_void_p),
        ("zapas2", ctypes.c_uint32),
        ("zaloguj", ctypes.c_int),
    ]


class _WynikPac(ctypes.Structure):
    """WINHTTP_PROXY_INFO"""

    _fields_ = [("dostep", ctypes.c_uint32), ("serwer", ctypes.c_void_p), ("wyjatki", ctypes.c_void_p)]


def _z_pac(adres_pac: str, adres: str = ADRES_PROBNY) -> str:
    """Pośrednik, który dla tego adresu wskazuje skrypt sieci firmowej (PAC). Skrypt wykonuje Windows, nie my.

    Bez adresu skryptu Windows szuka go sam w tej sieci (WPAD): najpierw przez DHCP, potem przez DNS."""
    http, jadro = ctypes.WinDLL("winhttp"), ctypes.WinDLL("kernel32")
    http.WinHttpOpen.restype = ctypes.c_void_p
    http.WinHttpOpen.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    http.WinHttpGetProxyForUrl.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p]
    http.WinHttpCloseHandle.argtypes = [ctypes.c_void_p]
    jadro.GlobalFree.argtypes = [ctypes.c_void_p]
    sesja = http.WinHttpOpen("OpenKamil", 1, None, None, 0)  # 1: bez pośrednika przy pobieraniu samego skryptu
    if not sesja:
        return ""
    try:
        http.WinHttpSetTimeouts(ctypes.c_void_p(sesja), 5000, 5000, 5000, 5000)
        wynik = _WynikPac()
        # 2: skrypt spod podanego adresu; 1: znajdź go, a 3 to DHCP i DNS
        opcje = _OpcjePac(2, 0, adres_pac, None, 0, 1) if adres_pac else _OpcjePac(1, 3, None, None, 0, 0)
        if not http.WinHttpGetProxyForUrl(sesja, adres, ctypes.byref(opcje), ctypes.byref(wynik)):
            return ""
        try:
            return ctypes.wstring_at(wynik.serwer) if wynik.dostep == 3 and wynik.serwer else ""
        finally:
            for p in (wynik.serwer, wynik.wyjatki):
                if p:
                    jadro.GlobalFree(p)
    finally:
        http.WinHttpCloseHandle(sesja)


_pac: dict[str, tuple[float, str]] = {}
_zmiana_sieci = threading.Event()


def _adresy() -> tuple[str, ...]:
    """Po nich widać, że laptop jest już w innej sieci."""
    try:
        return tuple(sorted(socket.gethostbyname_ex(socket.gethostname())[2]))
    except OSError:
        return ()


class _Wykrywanie:
    """Pośrednik znaleziony w sieci przez Windowsa. Szukanie bywa długie, a włączone jest na każdym Windowsie, więc
    idzie w tle: dotąd liczy się poprzedni wynik, a nowy trafia do Kamila od razu."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._watek: threading.Thread | None = None
        self._kiedy: float | None = None
        self._siec: tuple[str, ...] = ()
        self._serwer = ""

    def serwer(self) -> str:
        siec = _adresy()
        with self._lock:
            pierwszy = self._kiedy is None
            stary = self._kiedy is None or siec != self._siec or time.monotonic() - self._kiedy > PAC_S
            if stary and not (self._watek and self._watek.is_alive()):
                self._watek = threading.Thread(target=self._szukaj, args=(siec,), name="posrednik-sieci", daemon=True)
                self._watek.start()
            watek = self._watek
        if pierwszy and watek:
            watek.join(CZEKAJ_NA_SIEC_S)
        return self._serwer

    def _szukaj(self, siec: tuple[str, ...]) -> None:
        serwer = ""
        try:
            serwer = _z_pac("")
        except (AttributeError, OSError):
            log.warning("nie wykryłem pośrednika sieci", exc_info=True)
        with self._lock:
            nowy = serwer != self._serwer
            self._serwer, self._siec, self._kiedy = serwer, siec, time.monotonic()
        if nowy:
            _zmiana_sieci.set()


_wykrywanie = _Wykrywanie()


def posrednik() -> dict[str, str]:
    """HTTPS_PROXY, HTTP_PROXY i NO_PROXY z systemu (Ustawienia Windowsa, Sieć i internet, Serwer proxy).

    Puste: bez pośrednika."""
    u = _ustawienia_internetu()
    zm: dict[str, str] = {}
    if adres_pac := str(u.get("AutoConfigURL") or "").strip():
        kiedy, serwer = _pac.get(adres_pac, (0.0, ""))
        if not kiedy or time.monotonic() - kiedy > PAC_S:
            try:
                serwer = _z_pac(adres_pac)
            except (AttributeError, OSError):
                log.warning("nie odczytałem skryptu sieci firmowej", exc_info=True)
            _pac[adres_pac] = (time.monotonic(), serwer)
        zm = _serwery(serwer)
    if not zm and u.get("wykrywaj"):
        zm = _serwery(_wykrywanie.serwer())
    if not zm and u.get("ProxyEnable"):
        zm = _serwery(str(u.get("ProxyServer") or ""))
    if zm:
        zm["NO_PROXY"] = ",".join(dict.fromkeys([*_wyjatki(str(u.get("ProxyOverride") or "")), *TEN_KOMPUTER]))
    return zm


# --- certyfikaty firmy -------------------------------------------------------------------------------------------------
def _lista_microsoftu() -> bytes:
    """Podpisana lista urzędów z programu Microsoftu, którą Windows sam pobiera i odświeża. Pusta: jeszcze jej nie ma."""
    import winreg

    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, LISTA_URZEDOW) as k:  # type: ignore[attr-defined]
        return bytes(winreg.QueryValueEx(k, "EncodedCtl")[0] or b"")  # type: ignore[attr-defined]
    return b""


def _znane_urzedy() -> Callable[[bytes], bool]:
    """Czy urząd jest znany całemu światu. Liczy się to, skąd jest, a nie w którym magazynie leży: administrator może
    wgrać zwykłe urzędy obok firmowych."""
    import certifi

    der = {d for d, _, _ in ssl.enum_certificates("AuthRoot")}  # type: ignore[attr-defined]
    pem = re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", certifi.contents(), re.S)
    der.update(map(ssl.PEM_cert_to_DER_cert, pem))
    lista = _lista_microsoftu()
    # Na liście każdy urząd stoi pod swoim odciskiem SHA-1 (20 bajtów w polu OCTET STRING).
    return lambda d: d in der or b"\x04\x14" + hashlib.sha1(d, usedforsecurity=False).digest() in lista


def certyfikaty_firmy() -> list[bytes]:
    """Certyfikaty, którym ten Windows ufa, bo dodał je administrator, w postaci DER.

    Python bierze je z systemu sam, a programy AI nie zawsze. Pomijamy urzędy znane całemu światu, więc na zwykłym
    domowym komputerze wynik jest pusty i nic się nie zmienia."""
    from cryptography import x509

    znany = _znane_urzedy()
    wynik = []
    for der, rodzaj, ufa in ssl.enum_certificates("ROOT"):  # type: ignore[attr-defined]
        if rodzaj != "x509_asn" or znany(der) or not (ufa is True or ssl.Purpose.SERVER_AUTH.oid in ufa):
            continue
        try:
            with warnings.catch_warnings():  # dziwny zapis to nie nasza sprawa: nie zaśmiecamy dziennika przy starcie
                warnings.simplefilter("ignore")
                c = x509.load_der_x509_certificate(der)
                urzad = c.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
                opis = c.subject.rfc4514_string()
        except Exception:  # noqa: BLE001, S112 - jeden stary albo zepsuty zapis nie zabiera firmie pozostałych
            continue
        if urzad and c.not_valid_after_utc > datetime.now(UTC) and not re.search(r"\bMicrosoft\b", opis):
            wynik.append(der)
    return list(dict.fromkeys(wynik))


# --- wszystko razem ----------------------------------------------------------------------------------------------------
_nasze: dict[str, str] = {}  # zmienne wpisane tutaj: tylko te wolno nam potem zmienić


def odswiez_siec(plik: Path) -> None:
    """Ustawienia sieci z Windowsa w zmiennych, które cały Kamil już czyta. Zmienne podane przez człowieka wygrywają."""
    nowe: dict[str, str] = {}
    if not any(os.environ.get(k) and k not in _nasze for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")):
        nowe = posrednik()
        if os.environ.get("NO_PROXY") and "NO_PROXY" not in _nasze:
            nowe.pop("NO_PROXY", None)
    if not os.environ.get("NODE_EXTRA_CA_CERTS") or "NODE_EXTRA_CA_CERTS" in _nasze:
        if pem := "".join(ssl.DER_cert_to_PEM_cert(c) for c in certyfikaty_firmy()):
            if not plik.is_file() or plik.read_text("ascii") != pem:
                plik.parent.mkdir(parents=True, exist_ok=True)
                nowy = plik.with_suffix(".nowy")
                nowy.write_text(pem, "ascii", newline="\n")
                os.replace(nowy, plik)
            nowe["NODE_EXTRA_CA_CERTS"] = str(plik)
    if nowe == _nasze:
        return
    for k in _nasze.keys() - nowe.keys():
        os.environ.pop(k, None)
    os.environ.update(nowe)
    _nasze.clear()
    _nasze.update(nowe)
    urllib.request.install_opener(None)  # type: ignore[arg-type]  # stary zapamiętał poprzedniego pośrednika
    log.info("sieć z ustawień Windowsa: %s", ", ".join(sorted(nowe)) or "bez pośrednika")


def wlacz(katalog_danych: Path) -> None:
    """Przy starcie serwera, zanim cokolwiek zapisze plik albo połączy się z internetem."""
    _cierpliwe_pliki()
    try:
        katalog_danych.mkdir(parents=True, exist_ok=True)
        prawa_windows.tylko_to_konto(katalog_danych)
    except OSError:  # np. dysk FAT albo folder sieciowy bez uprawnień
        log.warning("nie ustawiłem uprawnień folderu danych", exc_info=True)
    plik = katalog_danych / "siec" / "certyfikaty-firmy.pem"

    def raz() -> None:
        try:
            odswiez_siec(plik)
        except Exception:  # noqa: BLE001 - bez sieci firmowej Kamil i tak ma wstać
            log.warning("nie odczytałem ustawień sieci Windowsa", exc_info=True)

    def w_kolko() -> None:
        while True:
            _zmiana_sieci.wait(CO_ILE_S)
            _zmiana_sieci.clear()
            raz()

    raz()
    threading.Thread(target=w_kolko, name="siec-windows", daemon=True).start()
