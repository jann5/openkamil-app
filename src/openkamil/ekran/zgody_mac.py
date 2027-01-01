"""Zgody macOS i otwieranie programów dla Kamila na komputerze właściciela. Bez pyobjc: ctypes i /usr/bin/open.

Zgody (Dostępność, Nagrywanie ekranu, Kalendarze, Kontakty, Automatyzacja programu Kalendarz) sprawdzamy funkcjami
systemu, a prosimy o nie okienkiem macOS i otwarciem właściwego miejsca w Ustawieniach systemowych. Kalendarze i
Kontakty sprawdza i wywołuje mały skrypt JXA (osascript), uruchamiany jak każdy program Kamila: macOS przypisuje zgodę
aplikacji OpenKamil. Działa też w wersji bez modułu ekranu (pyobjc), więc Kamil zawsze wie,
czego brakuje i jak o to poprosić.
"""

from __future__ import annotations

import contextlib
import ctypes
import difflib
import errno
import functools
import os
import plistlib
import re
import subprocess  # noqa: S404 - /usr/bin/open i /usr/bin/osascript ze stałymi skryptami
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from openkamil.config import ustawienia

DOSTEPNOSC = "dostepnosc"
NAGRYWANIE = "nagrywanie"
KALENDARZ = "kalendarz"
KONTAKTY = "kontakty"
ZAPROSZENIA = "zaproszenia"  # Automatyzacja: OpenKamil steruje programem Kalendarz (dodaje zaproszonych)
PLIKI = "pliki"
DYSK = "dysk"
AUTOMATYZACJA = "automatyzacja"  # sterowanie dowolnym programem, o którym mowa w odmowie macOS
KALENDARZ_APLIKACJA = "com.apple.iCal"


@dataclass(frozen=True)
class Zgoda:
    nazwa: str  # jak w Ustawieniach systemowych
    po_co: str
    adres: str  # otwiera właściwą listę w Ustawieniach systemowych
    en: tuple[str, str, str]  # nazwa, po co i jak po angielsku, dla osoby, która tak pisze
    jak: str = "włącz tam OpenKamil (gdy go nie ma na liście: przycisk +, Aplikacje, OpenKamil)"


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
    AUTOMATYZACJA: Zgoda(
        "Automatyzacja",
        "sterować innym programem",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
        (
            "Automation",
            "control another app",
            "expand OpenKamil and turn on the app in question (if macOS asks in a window: “Allow”)",
        ),
        "rozwiń OpenKamil i włącz program, o który chodzi (gdy macOS pyta w okienku: „Pozwól”)",
    ),
    PLIKI: Zgoda(
        "Pliki i foldery",
        "czytać i zapisywać pliki na Biurku, w Dokumentach i Pobranych",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
        (
            "Files & Folders",
            "read and save files on the Desktop, in Documents and Downloads",
            "expand OpenKamil and turn on the folders in question",
        ),
        "rozwiń OpenKamil i włącz foldery, o które chodzi",
    ),
    DYSK: Zgoda(
        "Pełny dostęp do dysku",
        "otworzyć pliki, które macOS chroni osobno, np. dane innych programów i Kosz",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
        ("Full Disk Access", "open files macOS protects separately, such as other apps’ data and the Trash", WLACZ_EN),
    ),
}

# Zgody, które włącza się tylko na liście w Ustawieniach. Lista ma przyciski + i −, więc stary wpis zastępuje się nowym.
NA_LISCIE = (DOSTEPNOSC, NAGRYWANIE, DYSK)
# Aplikacja na Maca prowadzi przez wszystkie zgody za jednym razem (desktop/zgody-maca.js, link openkamil://zgoda). Zgody
# na inne programy macOS daje osobno, przy pierwszym użyciu każdego z nich, więc nie da się ich zebrać wcześniej.
W_PRZEJSCIU = (DOSTEPNOSC, NAGRYWANIE, KALENDARZ, KONTAKTY, ZAPROSZENIA, PLIKI, DYSK)
CHRONIONE = ("Desktop", "Documents", "Downloads")
_odmowily: set[Path] = set()  # foldery z CHRONIONE, do których macOS już raz nie wpuścił w tym uruchomieniu


def w_aplikacji(zgoda: str) -> bool:
    return zgoda in W_PRZEJSCIU and ustawienia().zgody_w_aplikacji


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
# Ciche sprawdzenie zgód z listy. Dostępność czytamy funkcją od wysyłania kliknięć: odpowiada z tej samej zgody, a
# AXIsProcessTrusted bez zgody pokazuje okno macOS „chce sterować tym Makiem” przy każdym sprawdzeniu.
_SPRAWDZ = {DOSTEPNOSC: "CGPreflightPostEventAccess", NAGRYWANIE: "CGPreflightScreenCaptureAccess"}
_JXA_SPRAWDZ = 'ObjC.import("CoreGraphics"); ObjC.bindFunction("{0}", ["bool", []]); Boolean($.{0}())'
_CZEKAJ_JXA = "var t = 0; while (!k && t++ < 1200) $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.1));"
_AE_ODMOWA, _AE_NIE_PYTANO, _AE_NIE_DZIALA = -1743, -1744, -600
# Zapisana decyzja o folderach i całym dysku: 0 jest, 1 człowiek odmówił, 2 jeszcze nie pytano. Zajrzenie do folderu, o
# który macOS nie pytał, pokazałoby jego okno. Funkcja nie jest opisana przez Apple, więc bez odpowiedzi zostaje próba.
_JXA_TCC = """ObjC.bindFunction("dlopen", ["void *", ["char *", "int"]]);
$.dlopen("/System/Library/PrivateFrameworks/TCC.framework/TCC", 1);
ObjC.bindFunction("TCCAccessPreflight", ["int", ["id", "id"]]);
function run(a) { return a.map(function (s) { return $.TCCAccessPreflight($("kTCCService" + s), $()); }).join(","); }"""
_JEST, _ODMOWIL, _NIE_PYTANO = 0, 1, 2
_CALY_DYSK = "SystemPolicyAllFiles"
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


def stan(zgoda: str) -> bool | None:
    """Czy proces OpenKamil ma tę zgodę macOS teraz (sprawdzenie bez okienka). None: macOS nie odpowiedział, więc nie
    wiadomo. To nie jest brak: o zgodę, która może być dana, nie prosimy drugi raz."""
    if sys.platform != "darwin":
        return False
    try:
        if zgoda in _SPRAWDZ:
            if _funkcja(_CG, _SPRAWDZ[zgoda])():
                return True
            # Działający proces dostaje od macOS odpowiedź sprzed włączenia zgody, świeży już właściwą. Zrzut też robi
            # osobny program (screencapture), więc liczy się ta druga.
            return {"true": True, "false": False}.get(jxa(_JXA_SPRAWDZ.format(_SPRAWDZ[zgoda]), czas=15))
        if zgoda in _JXA_STAN:
            return stan_jxa(zgoda) in ((3, 4) if zgoda == KONTAKTY else (3,))
        if zgoda == ZAPROSZENIA:
            return stan_programu(KALENDARZ_APLIKACJA)
        if zgoda == AUTOMATYZACJA:
            return None  # osobna dla każdego programu: powie dopiero próba
        if zgoda == PLIKI:  # tylko foldery, których Kamil już potrzebował; bez żadnego nie wiadomo: powie próba
            wpuszcza = [stan_folderu(f) for f in sorted(_odmowily)]
            return False if False in wpuszcza else True if True in wpuszcza else None
        if zgoda == DYSK:
            return _wpuszcza(Path.home() / "Library" / "Safari")  # jest na każdym Macu i zawsze chroniony
    except (OSError, AttributeError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
    return False


def folder_chroniony(plik: Path) -> Path | None:
    """Folder, o który macOS pyta osobno (Biurko, Dokumenty, Pobrane), gdy w nim leży ten plik."""
    return next((f for k in CHRONIONE if plik.is_relative_to(f := Path.home() / k)), None)


def odmowil(folder: Path) -> None:
    """macOS nie wpuszcza do tego folderu, a praca go potrzebuje: od teraz sprawdzamy, czy już wpuszcza."""
    _odmowily.add(folder)


def tcc(*uslugi: str) -> list[int] | None:
    """Zapisane decyzje człowieka (_JXA_TCC), po cichu i ze świeżego procesu. None: macOS nie odpowiedział."""
    if sys.platform != "darwin":
        return None
    try:
        kody = [int(x) for x in jxa(_JXA_TCC, *uslugi, czas=15).split(",")]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
    return kody if len(kody) == len(uslugi) and all(_JEST <= k <= _NIE_PYTANO for k in kody) else None


def _decyzja(folder: Path) -> int | None:
    """Co człowiek postanowił o tym folderze; pełny dostęp do dysku otwiera każdy."""
    kody = tcc(_CALY_DYSK, f"SystemPolicy{folder.name}Folder")
    return None if kody is None else _JEST if _JEST in kody else kody[1]


def nie_pytano(folder: Path) -> bool:
    """macOS zapytałby o ten folder dopiero teraz. False także wtedy, gdy nie wiadomo."""
    return _decyzja(folder) == _NIE_PYTANO


def stan_folderu(folder: Path) -> bool | None:
    if (kod := _decyzja(folder)) is not None:
        return kod == _JEST
    # Bez odpowiedzi zostaje próba, a ta nie pokazuje okna tylko tam, gdzie macOS już raz odmówił.
    return _wpuszcza(folder) if folder in _odmowily else None


def stan_programu(bundle: str) -> bool | None:
    """Czy wolno sterować tym programem. Programu nie uruchamiamy tylko po to, żeby zapytać: wtedy None."""
    return {0: True, _AE_ODMOWA: False, _AE_NIE_PYTANO: False}.get(automatyzacja(bundle, uruchom=False))


def niewpuszczone() -> list[Path]:
    return sorted(_odmowily)


def odmowiono(zgoda: str) -> bool:
    """Człowiek kliknął „Nie zezwalaj” albo wyłączył zgodę, której macOS pilnuje osobnym okienkiem. Przy listach w
    Ustawieniach nie da się tego odróżnić od „jeszcze nie włączył”, więc tam mówi o tym tylko on sam."""
    try:
        if zgoda in _JXA_STAN:
            return stan_jxa(zgoda) in (1, 2)
        if zgoda == ZAPROSZENIA:
            return automatyzacja(KALENDARZ_APLIKACJA, uruchom=False) == _AE_ODMOWA
        if zgoda == PLIKI:
            return any(_decyzja(f) == _ODMOWIL for f in _odmowily)
    except (OSError, AttributeError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    return False


def nie_pytano_o_program(bundle: str) -> bool:
    return automatyzacja(bundle, uruchom=False) == _AE_NIE_PYTANO


def zapytaj_o_program(bundle: str) -> None:
    """Okienko macOS „OpenKamil chce sterować programem…”. Czeka na kliknięcie, więc w osobnym wątku."""
    threading.Thread(target=automatyzacja, args=(bundle,), kwargs={"zapytaj": True}, daemon=True).start()


def program_odmowiony(bundle: str) -> bool:
    return automatyzacja(bundle, uruchom=False) == _AE_ODMOWA


def folder_odmowiony(folder: Path) -> bool:
    return _decyzja(folder) == _ODMOWIL


def _wpuszcza(folder: Path) -> bool | None:
    """Czy macOS wpuszcza do folderu. None: folderu nie ma albo nie wpuszczają zwykłe prawa pliku (EACCES)."""
    try:
        with os.scandir(folder) as wpisy:
            next(wpisy, None)
    except OSError as e:
        return False if e.errno == errno.EPERM else None
    return True


def jest(zgoda: str) -> bool:
    return stan(zgoda) is True


def jxa(skrypt: str, *argumenty: str, czas: float = 30) -> str:
    """Skrypt JavaScript for Automation (osascript); błąd skryptu: RuntimeError z jego treścią."""
    r = subprocess.run(  # noqa: S603
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", skrypt, *argumenty],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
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


def automatyzacja(bundle: str, *, zapytaj: bool = False, uruchom: bool = True) -> int:
    """Zgoda Automatyzacji na sterowanie programem: 0 jest, -1743 odmowa, -1744 jeszcze nie pytano, -600 program nie
    działa (z `uruchom` startuje w tle i sprawdzamy jeszcze raz). Z `zapytaj` macOS pokazuje okienko i czeka na
    odpowiedź."""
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
        if kod == _AE_NIE_DZIALA and uruchom:
            subprocess.run(["/usr/bin/open", "-g", "-b", bundle], check=False, timeout=15, capture_output=True)  # noqa: S603
            kod = spr(ctypes.byref(d), wszystko, wszystko, zapytaj)
        return int(kod)
    finally:
        _funkcja(_AE, "AEDisposeDesc", ctypes.c_int16, (ctypes.c_void_p,))(ctypes.byref(d))


def popros_systemowo(zgoda: str) -> None:
    """Okienko macOS z prośbą o zgodę; przy okazji OpenKamil pojawia się na liście w Ustawieniach (do włączenia).
    macOS pokazuje je tylko za pierwszym razem, dlatego obok zawsze otwieramy też Ustawienia (otworz_ustawienia)."""
    if sys.platform != "darwin" or w_aplikacji(zgoda):  # okienko macOS zasłoniłoby to z ikoną do przeciągnięcia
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
        if zgoda == ZAPROSZENIA:
            zapytaj_o_program(KALENDARZ_APLIKACJA)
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


def pokaz_w_aplikacji(*zgody: str, naprawa: bool = False) -> None:
    """Aplikacja prowadzi przez te zgody jednym przejściem (desktop/zgody-maca.js). Gdy nikogo nie ma przy Macu, okno
    czeka tam na powrót człowieka. `naprawa`: zgoda jest włączona, a macOS odmawia; aplikacja pyta wtedy człowieka i
    usuwa stary wpis z listy, zanim ją otworzy."""
    link = ["/usr/bin/open", f"openkamil://zgoda?co={','.join(zgody)}" + ("&naprawa=1" if naprawa else "")]
    subprocess.run(link, check=True, timeout=15, capture_output=True)  # noqa: S603


def otworz_ustawienia(zgoda: str) -> None:
    """Ustawienia systemowe › Prywatność i ochrona › lista tej zgody, na ekranie Maca."""
    subprocess.run(["/usr/bin/open", ZGODY[zgoda].adres], check=True, timeout=15, capture_output=True)  # noqa: S603


# Okno Ustawień naprawdę stoi na ekranie, a nie tylko polecenie „open” skończyło się bez błędu.
_JXA_OKNO = """ObjC.import("CoreGraphics"); ObjC.import("AppKit");
var a = $.NSRunningApplication.runningApplicationsWithBundleIdentifier("com.apple.systempreferences");
var pid = a.count ? a.objectAtIndex(0).processIdentifier : -1;
ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0))).some(function (o) {
  return o.kCGWindowOwnerPID === pid && o.kCGWindowLayer === 0 && o.kCGWindowBounds.Width > 400;
});"""


def ustawienia_na_ekranie(czas: float = 6) -> bool:
    koniec = time.monotonic() + czas
    while True:
        try:
            if jxa(_JXA_OKNO, czas=10) == "true":
                return True
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return False
        if time.monotonic() >= koniec:
            return False
        time.sleep(0.5)


def bezczynnosc_s() -> float | None:
    """Od ilu sekund nikt nie dotyka klawiatury ani myszy tego Maca (None: nie wiadomo)."""
    try:
        r = subprocess.run(  # noqa: S603
            ["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', r.stdout)
    return int(m.group(1)) / 1e9 if m else None


# --- programy ----------------------------------------------------------------------------------------------------------
def programy() -> list[str]:
    """Nazwy programów zainstalowanych na tym Macu (Aplikacje, Narzędzia, ~/Applications), bez „.app”."""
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


def identyfikator(nazwa: str) -> str | None:
    """Identyfikator pakietu programu o tej nazwie („Notes” → com.apple.Notes), z jego pliku Info.plist."""
    for k in (*KATALOGI_PROGRAMOW, Path("/System/Library/CoreServices")):
        with contextlib.suppress(OSError, ValueError, plistlib.InvalidFileException):
            return plistlib.loads((k / f"{nazwa}.app" / "Contents" / "Info.plist").read_bytes())["CFBundleIdentifier"]
    return None


def otworz_program(nazwa: str, w_tle: bool = False) -> None:
    """Uruchamia program (albo wyciąga go na przód) jak kliknięcie w Docku. Brak programu: CalledProcessError.
    `w_tle`: okno programu nie wychodzi przed to, w czym człowiek pracuje."""
    cmd = ["/usr/bin/open", *(["-g"] if w_tle else []), "-a", nazwa]
    subprocess.run(cmd, check=True, timeout=30, capture_output=True)  # noqa: S603


def otworz_plik(sciezka: str | Path, aplikacja: str | None = None, w_tle: bool = False) -> None:
    cmd = ["/usr/bin/open"] + (["-g"] if w_tle else []) + (["-a", aplikacja] if aplikacja else [])
    cmd += ["--", str(sciezka)]
    subprocess.run(cmd, check=True, timeout=30, capture_output=True)  # noqa: S603
