"""Zgody macOS i otwieranie programów dla Kamila na komputerze właściciela. Bez pyobjc: ctypes i /usr/bin/open.

Zgody (Dostępność, Nagrywanie ekranu, Kalendarze, Kontakty, Automatyzacja programu Kalendarz) sprawdzamy funkcjami
systemu, a prosimy o nie okienkiem macOS i otwarciem właściwego miejsca w Ustawieniach systemowych. Kalendarze i
Kontakty sprawdza i wywołuje mały skrypt JXA (osascript), uruchamiany jak każdy program Kamila: macOS przypisuje zgodę
aplikacji OpenKamil. Działa też w wersji bez modułu ekranu (pyobjc), więc Kamil zawsze wie,
czego brakuje i jak o to poprosić.
"""

from __future__ import annotations

import ctypes
import difflib
import functools
import re
import subprocess  # noqa: S404 - /usr/bin/open i /usr/bin/osascript ze stałymi skryptami
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

DOSTEPNOSC = "dostepnosc"
NAGRYWANIE = "nagrywanie"
KALENDARZ = "kalendarz"
KONTAKTY = "kontakty"
ZAPROSZENIA = "zaproszenia"  # Automatyzacja: OpenKamil steruje programem Kalendarz (dodaje zaproszonych)
KALENDARZ_APLIKACJA = "com.apple.iCal"


@dataclass(frozen=True)
class Zgoda:
    nazwa: str  # jak w Ustawieniach systemowych
    po_co: str
    adres: str  # otwiera właściwą listę w Ustawieniach systemowych
    en: tuple[str, str, str]  # nazwa, po co i jak po angielsku, dla osoby, która tak pisze
    jak: str = "włącz tam OpenKamil (gdy go nie ma na liście: przycisk +, Programy, OpenKamil)"


WLACZ_EN = "turn on OpenKamil there (if it isn’t on the list: the + button, Applications, OpenKamil)"
ZGODY = {
    DOSTEPNOSC: Zgoda(
        "Dostępność",
        "czytać okna programów, klikać i pisać",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
        ("Accessibility", "read app windows, click and type", WLACZ_EN),
    ),
    NAGRYWANIE: Zgoda(
        "Nagrywanie ekranu",
        "robić zrzuty ekranu",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
        ("Screen & System Audio Recording", "take screenshots", WLACZ_EN),
    ),
    KALENDARZ: Zgoda(
        "Kalendarze",
        "czytać i zmieniać wydarzenia w kalendarzu",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars",
        (
            "Calendars",
            "read and change events in the calendar",
            "choose “Full Access” next to OpenKamil (if macOS asks in a window: “Allow Full Access”)",
        ),
        "przy OpenKamil wybierz „Pełny dostęp” (gdy macOS pyta w okienku: „Zezwól na pełny dostęp”)",
    ),
    KONTAKTY: Zgoda(
        "Kontakty",
        "szukać osób w Kontaktach",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Contacts",
        (
            "Contacts",
            "look people up in Contacts",
            "turn on OpenKamil there (if macOS asks in a window: “Allow”)",
        ),
        "włącz tam OpenKamil (gdy macOS pyta w okienku: „Zezwól”)",
    ),
    ZAPROSZENIA: Zgoda(
        "Automatyzacja",
        "dodawać zaproszonych do spotkań w programie Kalendarz",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
        (
            "Automation",
            "add guests to events in the Calendar app",
            "expand OpenKamil and turn on “Calendar” (if macOS asks in a window: “Allow”)",
        ),
        "rozwiń OpenKamil i włącz „Kalendarz” (gdy macOS pyta w okienku: „Pozwól”)",
    ),
}

# Stan zgody dla procesu, który uruchomił skrypt (EKAuthorizationStatus i CNAuthorizationStatus): 3 pełny dostęp,
# 4 tylko zapis (kalendarz) albo wybrane osoby (kontakty), 0 jeszcze nie pytano, 1 i 2 zablokowane. JXA oddaje liczby
# całkowite jako tekst, stąd int() przy odczycie i Number() w skryptach.
_JXA_STAN = {
    KALENDARZ: 'ObjC.import("EventKit"); $.EKEventStore.authorizationStatusForEntityType(0)',
    KONTAKTY: 'ObjC.import("Contacts"); $.CNContactStore.authorizationStatusForEntityType(0)',
}
_JXA_PROSBA = {
    KALENDARZ: (
        'ObjC.import("EventKit"); var s = $.EKEventStore.alloc.init, k = false;'
        "s.requestFullAccessToEventsWithCompletion(function () { k = true; });"
    ),
    KONTAKTY: (
        'ObjC.import("Contacts"); var s = $.CNContactStore.alloc.init, k = false;'
        "s.requestAccessForEntityTypeCompletionHandler(0, function () { k = true; });"
    ),
}
_CZEKAJ_JXA = "var t = 0; while (!k && t++ < 1200) $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.1));"
_AE = "/System/Library/Frameworks/CoreServices.framework/CoreServices"


_AS = "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
_CG = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_CF = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
KATALOGI_PROGRAMOW = (
    Path("/Applications"),
    Path("/Applications/Utilities"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path.home() / "Applications",
)


@functools.cache
def _biblioteka(sciezka: str) -> ctypes.CDLL:
    return ctypes.cdll.LoadLibrary(sciezka)


def _funkcja(biblioteka: str, nazwa: str, wynik=ctypes.c_bool, argumenty: tuple = ()):  # noqa: ANN001, ANN202
    f = getattr(_biblioteka(biblioteka), nazwa)
    f.restype = wynik
    f.argtypes = list(argumenty)
    return f


def jest(zgoda: str) -> bool:
    """Czy proces OpenKamil ma tę zgodę macOS teraz (sprawdzenie bez okienka)."""
    if sys.platform != "darwin":
        return False
    try:
        if zgoda == DOSTEPNOSC:
            return bool(_funkcja(_AS, "AXIsProcessTrusted")())
        if zgoda == NAGRYWANIE:
            return bool(_funkcja(_CG, "CGPreflightScreenCaptureAccess")())
        if zgoda in _JXA_STAN:
            return stan_jxa(zgoda) == 3 or (zgoda == KONTAKTY and stan_jxa(zgoda) == 4)
        if zgoda == ZAPROSZENIA:
            return automatyzacja(KALENDARZ_APLIKACJA) == 0
    except (OSError, AttributeError, ValueError, subprocess.SubprocessError):
        return False
    return False


def jxa(skrypt: str, *argumenty: str, czas: float = 30) -> str:
    """Skrypt JavaScript for Automation (osascript); błąd skryptu: RuntimeError z jego treścią."""
    r = subprocess.run(  # noqa: S603
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", skrypt, *argumenty],
        capture_output=True,
        text=True,
        timeout=czas,
    )
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-500:] or f"osascript zakończył się kodem {r.returncode}")
    return r.stdout.strip()


def stan_jxa(zgoda: str) -> int:
    return int(jxa(_JXA_STAN[zgoda], czas=15))


def _ae_opis(bundle: str):  # noqa: ANN202 - AEAddressDesc programu po identyfikatorze
    class AEDesc(ctypes.Structure):
        _fields_ = [("typ", ctypes.c_uint32), ("dane", ctypes.c_void_p)]

    d = AEDesc()
    b = bundle.encode()
    utworz = _funkcja(
        _AE, "AECreateDesc", ctypes.c_int16, (ctypes.c_uint32, ctypes.c_char_p, ctypes.c_long, ctypes.c_void_p)
    )
    if utworz(int.from_bytes(b"bund", "big"), b, len(b), ctypes.byref(d)):
        raise OSError("AECreateDesc")
    return d


def automatyzacja(bundle: str, *, zapytaj: bool = False) -> int:
    """Zgoda Automatyzacji na sterowanie programem: 0 jest, -1743 odmowa, -1744 jeszcze nie pytano, -600 program nie
    działa (uruchamiamy go w tle i sprawdzamy jeszcze raz). Z `zapytaj` macOS pokazuje okienko i czeka na odpowiedź."""
    d = _ae_opis(bundle)
    spr = _funkcja(
        _AE,
        "AEDeterminePermissionToAutomateTarget",
        ctypes.c_int32,
        (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_bool),
    )
    wszystko = int.from_bytes(b"****", "big")
    try:
        kod = spr(ctypes.byref(d), wszystko, wszystko, zapytaj)
        if kod == -600:  # noqa: PLR2004 - procNotFound
            subprocess.run(["/usr/bin/open", "-g", "-b", bundle], check=False, timeout=15, capture_output=True)  # noqa: S603
            kod = spr(ctypes.byref(d), wszystko, wszystko, zapytaj)
        return int(kod)
    finally:
        _funkcja(_AE, "AEDisposeDesc", ctypes.c_int16, (ctypes.c_void_p,))(ctypes.byref(d))


def zgody() -> dict[str, bool]:
    return {z: jest(z) for z in ZGODY}


def popros_systemowo(zgoda: str) -> None:
    """Okienko macOS z prośbą o zgodę; przy okazji OpenKamil pojawia się na liście w Ustawieniach (do włączenia).
    macOS pokazuje je tylko za pierwszym razem, dlatego obok zawsze otwieramy też Ustawienia (otworz_ustawienia)."""
    if sys.platform != "darwin":
        return
    try:
        if zgoda == NAGRYWANIE:
            _funkcja(_CG, "CGRequestScreenCaptureAccess")()
            return
        if zgoda in _JXA_PROSBA:  # okienko macOS; skrypt czeka na odpowiedź w tle (najwyżej 2 minuty)
            subprocess.Popen(  # noqa: S603
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", _JXA_PROSBA[zgoda] + _CZEKAJ_JXA],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return
        if zgoda == ZAPROSZENIA:  # okienko czeka na kliknięcie, więc w osobnym wątku
            threading.Thread(
                target=automatyzacja, args=(KALENDARZ_APLIKACJA,), kwargs={"zapytaj": True}, daemon=True
            ).start()
            return
        if zgoda != DOSTEPNOSC:
            return
        cf = _biblioteka(_CF)
        klucz = ctypes.c_void_p.in_dll(_biblioteka(_AS), "kAXTrustedCheckOptionPrompt")
        prawda = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
        klucze = (ctypes.c_void_p * 1)(klucz.value)
        wartosci = (ctypes.c_void_p * 1)(prawda.value)
        p = ctypes.c_void_p
        utworz = _funkcja(_CF, "CFDictionaryCreate", p, (p, p, p, ctypes.c_long, p, p))
        slownik = utworz(
            None,
            klucze,
            wartosci,
            1,
            ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks")),
        )
        if not slownik:
            return
        try:
            _funkcja(_AS, "AXIsProcessTrustedWithOptions", ctypes.c_bool, (p,))(slownik)
        finally:
            _funkcja(_CF, "CFRelease", None, (p,))(slownik)
    except (OSError, AttributeError, ValueError, subprocess.SubprocessError):
        return


def otworz_ustawienia(zgoda: str) -> None:
    """Ustawienia systemowe › Prywatność i ochrona › lista tej zgody, na ekranie Maca."""
    subprocess.run(["/usr/bin/open", ZGODY[zgoda].adres], check=True, timeout=15, capture_output=True)  # noqa: S603


def bezczynnosc_s() -> float | None:
    """Od ilu sekund nikt nie dotyka klawiatury ani myszy tego Maca (None: nie wiadomo)."""
    try:
        r = subprocess.run(  # noqa: S603
            ["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', r.stdout)
    return int(m.group(1)) / 1e9 if m else None


# --- programy ----------------------------------------------------------------------------------------------------------
def programy() -> list[str]:
    """Nazwy programów zainstalowanych na tym Macu (Programy, Narzędzia, ~/Programy), bez „.app”."""
    nazwy: set[str] = set()
    for k in KATALOGI_PROGRAMOW:
        try:
            wpisy = list(k.iterdir())
        except OSError:
            continue
        for w in wpisy:
            if w.suffix == ".app":
                nazwy.add(w.stem)
            elif w.is_dir() and not w.name.startswith("."):  # np. /Applications/Microsoft Office/…
                try:
                    nazwy.update(x.stem for x in w.iterdir() if x.suffix == ".app")
                except OSError:
                    continue
    return sorted(nazwy, key=str.casefold)


def podobne(nazwa: str, wszystkie: list[str] | None = None, ile: int = 8) -> list[str]:
    wszystkie = programy() if wszystkie is None else wszystkie
    szukana = nazwa.casefold().strip()
    if not szukana:
        return []
    po_malych = {p.casefold(): p for p in wszystkie}
    wynik = [p for p in wszystkie if szukana in p.casefold() or p.casefold() in szukana]
    wynik += [po_malych[x] for x in difflib.get_close_matches(szukana, list(po_malych), n=ile, cutoff=0.6)]
    return list(dict.fromkeys(wynik))[:ile]


def otworz_program(nazwa: str) -> None:
    """Uruchamia program (albo wyciąga go na przód) jak kliknięcie w Docku. Brak programu: CalledProcessError."""
    subprocess.run(["/usr/bin/open", "-a", nazwa], check=True, timeout=30, capture_output=True)  # noqa: S603


def otworz_plik(sciezka: str | Path, aplikacja: str | None = None) -> None:
    cmd = ["/usr/bin/open"] + (["-a", aplikacja] if aplikacja else []) + ["--", str(sciezka)]
    subprocess.run(cmd, check=True, timeout=30, capture_output=True)  # noqa: S603
