"""Ekran macOS: drzewo dostępności (Accessibility API), zrzuty, kliknięcia i pisanie. Własny kod na pyobjc.

Wymaga zgód macOS dla procesu OpenKamil: Dostępność (odczyt drzewa, zdarzenia) i Nagrywanie ekranu (zrzuty).
Pola haseł (AXSecureTextField) nigdy nie są odczytywane: w drzewie mają tylko oznaczenie „pole hasła”.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import ApplicationServices as AS  # pyobjc-framework-ApplicationServices
import Quartz  # pyobjc-framework-Quartz
from AppKit import (  # pyobjc-framework-Cocoa
    NSPasteboard,
    NSPasteboardItem,
    NSPasteboardTypeString,
    NSRunningApplication,
    NSWorkspace,
)

from openkamil.ekran import wlasne

HASLO = ("AXSecureTextField",)
POMIN_ROLE = {"AXUnknown", "AXGrowArea", "AXSplitter", "AXScrollBar", "AXValueIndicator"}
MAX_WEZLOW = 400
MAX_GLEBOKOSC = 25


class BladEkranu(RuntimeError):
    pass


# --- odczyt ------------------------------------------------------------------------------------------------------------
def _attr(el, nazwa: str):  # noqa: ANN001, ANN202
    err, v = AS.AXUIElementCopyAttributeValue(el, nazwa, None)
    return v if err == 0 else None


def _punkt(el) -> tuple[float, float, float, float] | None:  # noqa: ANN001
    p, r = _attr(el, "AXPosition"), _attr(el, "AXSize")
    if p is None or r is None:
        return None
    ok1, pt = AS.AXValueGetValue(p, AS.kAXValueCGPointType, None)
    ok2, sz = AS.AXValueGetValue(r, AS.kAXValueCGSizeType, None)
    if not (ok1 and ok2):
        return None
    return (pt.x, pt.y, sz.width, sz.height)


def _tekst(v, limit: int = 120) -> str:  # noqa: ANN001
    if v is None:
        return ""
    s = str(v).replace("\n", " ").strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


def czy_haslo(el) -> bool:  # noqa: ANN001
    return _attr(el, "AXRole") in HASLO or _attr(el, "AXSubrole") in HASLO


@dataclass
class Wezel:
    nr: int
    rola: str
    nazwa: str
    wartosc: str
    ramka: tuple[float, float, float, float] | None
    el: object = field(repr=False)
    glebokosc: int = 0
    haslo: bool = False

    def linia(self) -> str:
        r = self.ramka
        gdzie = f" @({int(r[0] + r[2] / 2)},{int(r[1] + r[3] / 2)})" if r else ""
        if self.haslo:
            return f"{'  ' * self.glebokosc}[{self.nr}] {self.rola} „{self.nazwa}” (pole hasła, treść pominięta){gdzie}"
        w = f" = „{self.wartosc}”" if self.wartosc else ""
        return f"{'  ' * self.glebokosc}[{self.nr}] {self.rola} „{self.nazwa}”{w}{gdzie}"


def programy() -> list:
    """Uruchomione programy według systemu w tej chwili.

    NSWorkspace odświeża spis i program z przodu tylko w głównej pętli zdarzeń, której Kamil nie ma: pokazywałby stan z
    chwili swojego startu. Dlatego numery procesów daje spis okien, a każdy program jest pytany osobno.

    Gdy jakiś program właśnie się zamknął, system przez moment nie zna żadnego. Pusty spis albo brak programu, który
    przed chwilą był i nadal działa, to znak, żeby zapytać jeszcze raz."""
    for proba in range(PROBY_SPISU):
        if proba:
            time.sleep(0.05)
        te = _spis_programow()
        nowe = {int(a.processIdentifier()) for a in te}
        if te and not any(_dziala(x) for x in _znane - nowe):
            break
    _znane.clear()
    _znane.update(nowe)
    return te


PROBY_SPISU = 10
_znane: set[int] = set()  # programy z ostatniego spisu


def _dziala(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def _spis_programow() -> list:
    pidy = [int(w["kCGWindowOwnerPID"]) for w in Quartz.CGWindowListCopyWindowInfo(0, Quartz.kCGNullWindowID) or []]
    pidy += [int(a.processIdentifier()) for a in NSWorkspace.sharedWorkspace().runningApplications()]
    te = (NSRunningApplication.runningApplicationWithProcessIdentifier_(x) for x in dict.fromkeys(pidy) if x > 0)
    return [a for a in te if a is not None and not a.isTerminated()]


def _z_przodu():  # noqa: ANN202 - NSRunningApplication
    te = [a for a in programy() if a.isActive()]
    return next((a for a in te if a.activationPolicy() == 0), None) or (
        te[0] if te else NSWorkspace.sharedWorkspace().frontmostApplication()
    )


def aplikacja_z_przodu() -> tuple[int, str]:
    a = _z_przodu()
    pid, nazwa = int(a.processIdentifier()), str(a.localizedName())
    if pid <= 0:
        pid = pid_aplikacji(nazwa) or pid
    return pid, nazwa


def _nazwa_app(pid: int) -> str:
    a = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    if a is not None and a.localizedName():
        return str(a.localizedName())
    # Niektóre programy (np. LibreOffice) nie są widoczne pod swoim numerem procesu: nazwa z drzewa dostępności.
    return str(_attr(AS.AXUIElementCreateApplication(int(pid)), "AXTitle") or "")


def pid_aplikacji(nazwa: str) -> int | None:
    for a in programy():
        if str(a.localizedName() or "") == nazwa and int(a.processIdentifier()) > 0:
            return int(a.processIdentifier())
    # Zapasowo po nazwie procesu (LibreOffice: soffice).
    proc = {"LibreOffice": "soffice"}.get(nazwa, nazwa)
    r = subprocess.run(["/usr/bin/pgrep", "-x", proc], capture_output=True, text=True)  # noqa: S603
    pidy = [int(x) for x in r.stdout.split() if x.isdigit()]
    return pidy[0] if pidy else None


def _okno(pid: int):  # noqa: ANN202
    app = AS.AXUIElementCreateApplication(pid)
    okno = _attr(app, "AXFocusedWindow") or _attr(app, "AXMainWindow")
    if okno is None:
        okna = _attr(app, "AXWindows") or []
        okno = okna[0] if okna else None
    return app, okno


def _rozwiniete(pid: int) -> list:
    """Otwarte teraz menu programu. Menu spod prawego przycisku nie należy do drzewa okna, więc szukamy go po miejscu."""
    app = AS.AXUIElementCreateApplication(pid)
    wynik: list = []
    for w in Quartz.CGWindowListCopyWindowInfo(1, Quartz.kCGNullWindowID) or []:  # tylko widoczne okna
        if int(w["kCGWindowOwnerPID"]) != pid or int(w["kCGWindowLayer"]) != Quartz.kCGPopUpMenuWindowLevel:
            continue
        r = w["kCGWindowBounds"]
        srodek = (float(r["X"] + r["Width"] / 2), float(r["Y"] + r["Height"] / 2))
        err, el = AS.AXUIElementCopyElementAtPosition(app, *srodek, None)
        for _ in range(3):
            if err != 0 or el is None:
                break
            if str(_attr(el, "AXRole") or "") == "AXMenu":
                if el not in wynik:
                    wynik.append(el)
                break
            el = _attr(el, "AXParent")
    return wynik


def drzewo(pid: int | None = None, maks: int = MAX_WEZLOW, okno: object = None) -> tuple[str, list[Wezel]]:
    """Zwięzłe drzewo okna aplikacji z przodu: numerowane elementy z rolą, nazwą, wartością i środkiem na ekranie.
    `okno`: konkretne okno programu `pid` (okna()), a nie to, którego program ostatnio używał."""
    if pid is None:
        pid, nazwa_app = aplikacja_z_przodu()
    else:
        nazwa_app = _nazwa_app(pid)
    if okno is None:
        _, okno = _okno(pid)
    if okno is None:
        return f"Aplikacja {nazwa_app}: brak okna", []
    wezly: list[Wezel] = []
    menu = _rozwiniete(pid)
    kolejka = [(okno, 0), *((m, 1) for m in menu)]
    while kolejka and len(wezly) < maks:
        el, g = kolejka.pop(0)
        rola = str(_attr(el, "AXRole") or "")
        haslo = czy_haslo(el)
        nazwa = _tekst(_attr(el, "AXTitle") or _attr(el, "AXDescription") or _attr(el, "AXHelp"))
        wartosc = "" if haslo else _tekst(_attr(el, "AXValue"))
        if rola not in POMIN_ROLE and (
            nazwa
            or wartosc
            or rola in ("AXButton", "AXTextField", "AXComboBox", "AXWindow", "AXMenuButton", "AXCell", "AXTextArea")
        ):
            wezly.append(Wezel(len(wezly) + 1, rola.removeprefix("AX"), nazwa, wartosc, _punkt(el), el, g, haslo))
        if g < MAX_GLEBOKOSC and not haslo:
            dzieci = list(_attr(el, "AXChildren") or [])
            if rola == "AXTable":
                dzieci = _komorki(dzieci)
            if menu:
                dzieci = [] if rola == "AXMenuItem" else [d for d in dzieci if d not in menu]
            kolejka += [(d, g + 1) for d in dzieci[:400]]
    tytul = _tekst(_attr(okno, "AXTitle"))
    naglowek = f"Aplikacja: {nazwa_app}; okno: „{tytul}”; elementów: {len(wezly)}"
    if kolejka:
        naglowek += f" (ucięte po {maks}; okno ma więcej)"
    return naglowek + "\n" + "\n".join(w.linia() for w in wezly), wezly


_ADRES = re.compile(r"^([A-Z]{1,3})(\d{1,7})$")


def _kolumna(litery: str) -> int:
    n = 0
    for c in litery:
        n = n * 26 + ord(c) - 64
    return n


def _komorki(dzieci: list) -> list:
    """Arkusz ma na ekranie tysiące komórek: zostają wypełnione oraz dwa puste wiersze pod nimi (tam się dopisuje)."""
    opis = []
    for d in dzieci:
        m = _ADRES.match(str(_attr(d, "AXTitle") or _attr(d, "AXDescription") or ""))
        if m:
            opis.append((d, _kolumna(m.group(1)), int(m.group(2)), bool(_tekst(_attr(d, "AXValue")))))
    pelne = [o for o in opis if o[3]]
    if not pelne:
        return [o[0] for o in opis if o[1] <= 6 and o[2] <= 3]
    max_w = max(o[2] for o in pelne) + 2
    max_k = max(o[1] for o in pelne) + 1
    return [o[0] for o in opis if o[2] <= max_w and o[1] <= max_k]


def element_w_punkcie(x: float, y: float) -> dict:
    """Co jest pod kursorem: do opisu kroku w nagraniu (rola, nazwa, wartość, aplikacja, okno)."""
    sw = AS.AXUIElementCreateSystemWide()
    err, el = AS.AXUIElementCopyElementAtPosition(sw, float(x), float(y), None)
    if err != 0 or el is None:
        return {}
    haslo = czy_haslo(el)
    err, pid = AS.AXUIElementGetPid(el, None)
    nazwa_app = _nazwa_app(pid) if err == 0 else ""
    okno = _attr(el, "AXWindow")
    return {
        "rola": str(_attr(el, "AXRole") or "").removeprefix("AX"),
        "nazwa": _tekst(_attr(el, "AXTitle") or _attr(el, "AXDescription")),
        "wartosc": "" if haslo else _tekst(_attr(el, "AXValue")),
        "haslo": haslo,
        "aplikacja": nazwa_app,
        "okno": _tekst(_attr(okno, "AXTitle")) if okno is not None else "",
        "pid": int(pid) if err == 0 else None,
    }


def fokus() -> dict:
    """Element, który teraz przyjmuje klawiaturę (żeby nie zapisać tekstu wpisanego w pole hasła), i przycisk domyślny
    jego okienka, który Enter naciska."""
    sw = AS.AXUIElementCreateSystemWide()
    el = _attr(sw, "AXFocusedUIElement")
    if el is None:
        return {"domyslny": _domyslny(_okno(aplikacja_z_przodu()[0])[1])}
    return opis_fokusu(el)


def opis_fokusu(el) -> dict:  # noqa: ANN001
    return {
        "rola": str(_attr(el, "AXRole") or "").removeprefix("AX"),
        "podrola": str(_attr(el, "AXSubrole") or "").removeprefix("AX"),
        "nazwa": _tekst(_attr(el, "AXTitle") or _attr(el, "AXDescription") or _attr(el, "AXPlaceholderValue")),
        "haslo": czy_haslo(el),
        "ramka": _punkt(el),
        "domyslny": _domyslny(el),
    }


def _domyslny(el) -> str:  # noqa: ANN001
    for _ in range(MAX_GLEBOKOSC):
        if el is None:
            break
        d = _attr(el, "AXDefaultButton")
        if d is not None:
            return _tekst(_attr(d, "AXTitle") or _attr(d, "AXDescription"))
        el = _attr(el, "AXParent")
    return ""


def program_z_przodu(pid: int | None = None) -> dict:
    """Rodzaj programu z przodu (albo `pid`), jak sam się przedstawia systemowi (Info.plist): kategoria, schematy
    adresów i to, czy prosi o mikrofon i kamerę (programy do rozmów z ludźmi)."""
    a = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid)) if pid else None
    a = a or _z_przodu()
    url = a.bundleURL()
    info: dict = {}
    if url is not None:
        try:
            with open(Path(str(url.path())) / "Contents" / "Info.plist", "rb") as f:
                info = plistlib.load(f)
        except (OSError, plistlib.InvalidFileException, ValueError):
            info = {}
    return {
        "kategoria": str(info.get("LSApplicationCategoryType") or "").removeprefix("public.app-category."),
        "schematy": [
            str(s).casefold() for u in info.get("CFBundleURLTypes") or [] for s in u.get("CFBundleURLSchemes") or []
        ],
        "rozmowy": "NSMicrophoneUsageDescription" in info and "NSCameraUsageDescription" in info,
    }


def zrzut(sciezka: str | Path, szerokosc: int = 1280) -> Path:
    """Zrzut całego głównego ekranu (bez dźwięku migawki), zmniejszony do podanej szerokości."""
    sciezka = Path(sciezka)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "png", str(sciezka)], check=True, timeout=20)  # noqa: S603
    subprocess.run(["/usr/bin/sips", "--resampleWidth", str(szerokosc), str(sciezka)], capture_output=True, timeout=20)  # noqa: S603
    return sciezka


# --- działanie ---------------------------------------------------------------------------------------------------------
def nie_wlasne(pid: int | None) -> None:
    """W okna samego OpenKamil klika i pisze tylko człowiek (wlasne.py)."""
    if pid is None:
        return
    a = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    if wlasne.moje(int(pid), str((a.bundleIdentifier() if a is not None else "") or "")):
        wlasne.odmow()


def _wlasciciel(el) -> int | None:  # noqa: ANN001
    err, pid = AS.AXUIElementGetPid(el, None) if el is not None else (1, None)
    return int(pid) if err == 0 else None


def _w_punkt(x: float, y: float) -> None:
    """Czyje jest to, co dostanie prawdziwe kliknięcie. Gdy program nie odpowiada, liczy się okno na wierzchu."""
    err, el = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), float(x), float(y), None)
    if err == 0 and (pid := _wlasciciel(el)) is not None:
        nie_wlasne(pid)
        return
    for w in Quartz.CGWindowListCopyWindowInfo(1, Quartz.kCGNullWindowID) or []:  # od wierzchu, tylko widoczne
        r = w["kCGWindowBounds"]
        if r["X"] <= x < r["X"] + r["Width"] and r["Y"] <= y < r["Y"] + r["Height"] and w.get("kCGWindowAlpha"):
            nie_wlasne(int(w["kCGWindowOwnerPID"]))
            return


def _z_klawiatury() -> None:
    """Czyje jest to, co dostanie prawdziwy klawisz: pole z kursorem (także w okienku, które nie jest z przodu) i
    program z przodu."""
    nie_wlasne(_wlasciciel(_attr(AS.AXUIElementCreateSystemWide(), "AXFocusedUIElement")))
    nie_wlasne(aplikacja_z_przodu()[0])


def _mysz(typ: int, x: float, y: float) -> None:
    e = Quartz.CGEventCreateMouseEvent(None, typ, (x, y), Quartz.kCGMouseButtonLeft)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)


def kliknij(x: float, y: float, razy: int = 1) -> None:
    _w_punkt(x, y)
    _mysz(Quartz.kCGEventMouseMoved, x, y)
    time.sleep(0.05)
    for i in range(razy):
        d = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, (x, y), Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(d, Quartz.kCGMouseEventClickState, i + 1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, d)
        u = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseUp, (x, y), Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(u, Quartz.kCGMouseEventClickState, i + 1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, u)
        time.sleep(0.05)


def kliknij_wezel(w: Wezel) -> str:
    if w.ramka is None:
        nie_wlasne(_wlasciciel(w.el))
        if AS.AXUIElementPerformAction(w.el, "AXPress") == 0:
            return f"naciśnięto [{w.nr}] {w.rola} „{w.nazwa}”"
        raise BladEkranu(
            "element nie ma położenia na ekranie; kliknij go w punkcie (x, y) widocznym na ekran_zrzut albo dojdź do "
            "niego klawiaturą (tab, potem enter)"
        )
    x, y, sz, wy = w.ramka
    kliknij(x + sz / 2, y + wy / 2)
    return f"kliknięto [{w.nr}] {w.rola} „{w.nazwa}”"


KLAWISZE = {
    "enter": 36,
    "return": 36,
    "tab": 48,
    "spacja": 49,
    "space": 49,
    "backspace": 51,
    "delete": 51,
    "esc": 53,
    "escape": 53,
    "lewo": 123,
    "left": 123,
    "prawo": 124,
    "right": 124,
    "dol": 125,
    "down": 125,
    "gora": 126,
    "up": 126,
    "home": 115,
    "end": 119,
    "pageup": 116,
    "pagedown": 121,
    "f2": 120,
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "o": 31,
    "u": 32,
    "i": 34,
    "p": 35,
    "l": 37,
    "j": 38,
    "k": 40,
    "n": 45,
    "m": 46,
}
MODYFIKATORY = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl,
}
MOD_KLAWISZE = {  # kod klawisza modyfikatora (lewy) i jego flaga
    "cmd": (55, Quartz.kCGEventFlagMaskCommand),
    "command": (55, Quartz.kCGEventFlagMaskCommand),
    "shift": (56, Quartz.kCGEventFlagMaskShift),
    "alt": (58, Quartz.kCGEventFlagMaskAlternate),
    "option": (58, Quartz.kCGEventFlagMaskAlternate),
    "ctrl": (59, Quartz.kCGEventFlagMaskControl),
    "control": (59, Quartz.kCGEventFlagMaskControl),
}


def rozbierz_skrot(skrot: str) -> tuple[int, int]:
    """Kod klawisza i flagi modyfikatorów dla „cmd+shift+e”."""
    czesci = [c.strip().lower() for c in skrot.split("+") if c.strip()]
    if not czesci or czesci[-1] not in KLAWISZE:
        raise BladEkranu(
            f"nieznany klawisz: {skrot}; dostępne: {', '.join(k for k in KLAWISZE if len(k) > 1)} i litery"
        )
    flagi = 0
    for m in czesci[:-1]:
        if m not in MODYFIKATORY:
            raise BladEkranu(f"nieznany modyfikator: {m}; dostępne: cmd, shift, alt, ctrl, np. cmd+shift+z")
        flagi |= MODYFIKATORY[m]
    return KLAWISZE[czesci[-1]], flagi


def klawisz(skrot: str) -> None:
    """Np. "enter", "tab", "cmd+s", "cmd+shift+e"."""
    kod, flagi = rozbierz_skrot(skrot)
    _z_klawiatury()
    czesci = [c.strip().lower() for c in skrot.split("+") if c.strip()]
    # Modyfikatory naciskamy i puszczamy jak prawdziwe klawisze. Sama flaga na zdarzeniu zostawia w systemie
    # „wciśnięty” Cmd i potem każdy Tab czy litera w innych programach działa jak skrót.
    mods = [MOD_KLAWISZE[m] for m in czesci[:-1]]
    stan = 0
    for kod_m, flaga in mods:
        stan |= flaga
        _modyfikator(kod_m, True, stan)
    for wcisniety in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, kod, wcisniety)
        Quartz.CGEventSetFlags(e, flagi)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.03)
    for kod_m, flaga in reversed(mods):
        stan &= ~flaga
        _modyfikator(kod_m, False, stan)
    puszczone()


def _modyfikator(kod: int, wcisniety: bool, flagi: int) -> None:
    e = Quartz.CGEventCreateKeyboardEvent(None, kod, wcisniety)
    Quartz.CGEventSetType(e, Quartz.kCGEventFlagsChanged)
    Quartz.CGEventSetFlags(e, flagi)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
    time.sleep(0.02)


def puszczone() -> None:
    """Upewnia się, że żaden modyfikator nie został w systemie „wciśnięty” (Cmd, Shift, Alt, Ctrl)."""
    maska = (
        Quartz.kCGEventFlagMaskCommand
        | Quartz.kCGEventFlagMaskShift
        | Quartz.kCGEventFlagMaskAlternate
        | Quartz.kCGEventFlagMaskControl
    )
    if Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState) & maska:
        for kod_m, _f in {v for v in MOD_KLAWISZE.values()}:
            _modyfikator(kod_m, False, 0)


def wpisz(tekst: str) -> None:
    """Wpisuje tekst jak klawiatura (także polskie znaki), znak po znaku."""
    _z_klawiatury()
    puszczone()
    for znak in tekst:
        if znak == "\n":
            klawisz("enter")
            continue
        if znak == "\t":
            klawisz("tab")
            continue
        for wcisniety in (True, False):
            e = Quartz.CGEventCreateKeyboardEvent(None, 0, wcisniety)
            Quartz.CGEventKeyboardSetUnicodeString(e, len(znak.encode("utf-16-le")) // 2, znak)
            # bez tego zdarzenie dziedziczy wciśnięte modyfikatory systemu: „zawieszony” Cmd zamienia tekst w skróty
            Quartz.CGEventSetFlags(e, 0)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.015)


def wklej(tekst: str) -> None:
    """Wkleja tekst (Cmd+V) i przywraca schowek. Wklejone nowe linie nie wysyłają wiadomości, w przeciwieństwie do
    Entera."""
    schowek = NSPasteboard.generalPasteboard()
    dawne = [{t: e.dataForType_(t) for t in e.types()} for e in schowek.pasteboardItems() or []]
    schowek.clearContents()
    schowek.setString_forType_(tekst, NSPasteboardTypeString)
    try:
        klawisz("cmd+v")
        time.sleep(0.5)
    finally:
        schowek.clearContents()
        nowe = []
        for dane in dawne:
            e = NSPasteboardItem.alloc().init()
            for t, d in dane.items():
                if d is not None:
                    e.setData_forType_(d, t)
            nowe.append(e)
        if nowe:
            schowek.writeObjects_(nowe)


def otworz(sciezka: str | Path, aplikacja: str | None = None) -> None:
    cmd = ["/usr/bin/open"] + (["-a", aplikacja] if aplikacja else []) + [str(sciezka)]
    subprocess.run(cmd, check=True, timeout=30)  # noqa: S603


def otworz_aplikacje(nazwa: str) -> None:
    """Program na przód (jak kliknięcie w Docku)."""
    subprocess.run(["/usr/bin/open", "-a", nazwa], check=True, timeout=30)  # noqa: S603


def na_przod(nazwa: str) -> bool:
    for a in programy():
        if str(a.localizedName() or "") == nazwa:
            return bool(a.activateWithOptions_(0))
    return False


def okna():  # noqa: ANN201 - moduł
    """Okna, ekrany i praca w tle na tym systemie (zestaw funkcji: mac_okna.py)."""
    from openkamil.ekran import mac_okna

    return mac_okna
