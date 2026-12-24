"""Nagrywanie pokazu: „Pokażę Ci, jak to robię”.

Startuje tylko na wyraźne polecenie człowieka. Przez cały czas na ekranie wisi czerwony znacznik „Kamil patrzy”
z przyciskiem „Zakończ pokaz”. Zapisuje kliknięcia (z opisem elementu pod kursorem z drzewa dostępności), wpisany tekst,
klawisze specjalne i skróty oraz zrzut ekranu przy każdym kliknięciu i skrócie. Tekstu wpisanego w pole hasła nie
zapisuje: krok ma tylko oznaczenie „pole hasła”.

Uruchomienie: python -m openkamil.ekran.nagrywanie KATALOG [--maks-sekund 600]
Wynik: KATALOG/nagranie.json i KATALOG/zrzuty/NNN.png. Koniec: przycisk „Zakończ pokaz”, SIGTERM albo limit czasu.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

import objc
import Quartz
from AppKit import (
    NSApp,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSButton,
    NSColor,
    NSFont,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSStatusWindowLevel,
    NSTextField,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Foundation import NSObject, NSTimer

from openkamil.ekran import mac
from openkamil.ekran.obszar import ramka_cocoa

SPECJALNE = {
    36: "Enter",
    76: "Enter",
    48: "Tab",
    53: "Esc",
    51: "Backspace",
    117: "Delete",
    123: "Lewo",
    124: "Prawo",
    125: "Dół",
    126: "Góra",
    115: "Home",
    119: "End",
    116: "PageUp",
    121: "PageDown",
}


class Nagranie:
    def __init__(self, katalog: Path) -> None:
        self.katalog = katalog
        self.kroki: list[dict] = []
        self.start = time.time()
        self.blokada = threading.Lock()
        self.wpis: dict | None = None  # bieżący ciąg wpisywanych znaków
        self.nr_zrzutu = 0
        self.wlasny_pid = os.getpid()
        (katalog / "zrzuty").mkdir(parents=True, exist_ok=True)

    def _czas(self) -> float:
        return round(time.time() - self.start, 2)

    def _zrzut(self) -> str:
        self.nr_zrzutu += 1
        nazwa = f"zrzuty/{self.nr_zrzutu:03d}.png"
        threading.Thread(target=mac.zrzut, args=(self.katalog / nazwa,), daemon=True).start()
        return nazwa

    def _zamknij_wpis(self) -> None:
        self.wpis = None

    def klik(self, x: float, y: float) -> None:
        el = mac.element_w_punkcie(x, y)
        if el.get("pid") == self.wlasny_pid:
            return  # klik w nasz znacznik „Kamil patrzy”
        with self.blokada:
            self._zamknij_wpis()
            self.kroki.append(
                {
                    "typ": "klik",
                    "czas": self._czas(),
                    "x": round(x),
                    "y": round(y),
                    "element": el,
                    "zrzut": self._zrzut(),
                }
            )

    def klawisz(self, kod: int, znaki: str, flagi: int) -> None:
        cmd = bool(flagi & Quartz.kCGEventFlagMaskCommand)
        ctrl = bool(flagi & Quartz.kCGEventFlagMaskControl)
        with self.blokada:
            if cmd or ctrl:
                mods = [
                    n
                    for n, m in (
                        ("cmd", Quartz.kCGEventFlagMaskCommand),
                        ("ctrl", Quartz.kCGEventFlagMaskControl),
                        ("alt", Quartz.kCGEventFlagMaskAlternate),
                        ("shift", Quartz.kCGEventFlagMaskShift),
                    )
                    if flagi & m
                ]
                nazwa = SPECJALNE.get(kod) or (znaki.lower() if znaki and znaki.isprintable() else f"kod{kod}")
                self._zamknij_wpis()
                self.kroki.append(
                    {"typ": "skrot", "czas": self._czas(), "skrot": "+".join(mods + [nazwa]), "zrzut": self._zrzut()}
                )
                return
            if kod in SPECJALNE:
                if SPECJALNE[kod] == "Backspace" and self.wpis and self.wpis.get("tekst"):
                    self.wpis["tekst"] = self.wpis["tekst"][:-1]
                    return
                self._zamknij_wpis()
                self.kroki.append({"typ": "klawisz", "czas": self._czas(), "klawisz": SPECJALNE[kod]})
                return
            if not znaki or not znaki.isprintable():
                return
            if self.wpis is None:
                f = mac.fokus()
                self.wpis = {"typ": "wpisano", "czas": self._czas(), "pole": f, "tekst": "", "haslo": f.get("haslo")}
                if f.get("haslo"):
                    self.wpis["tekst"] = None
                self.kroki.append(self.wpis)
            if not self.wpis.get("haslo"):
                self.wpis["tekst"] += znaki

    def zapisz(self) -> Path:
        with self.blokada:
            dane = {
                "start": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.start)),
                "sekund": self._czas(),
                "kroki": self.kroki,
            }
        p = self.katalog / "nagranie.json"
        p.write_text(json.dumps(dane, ensure_ascii=False, indent=1), encoding="utf-8")
        return p


def _tap(nagr: Nagranie):  # noqa: ANN202
    maska = Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown) | Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)

    def cb(_proxy, typ, e, _ref):  # noqa: ANN001, ANN202
        try:
            if typ == Quartz.kCGEventLeftMouseDown:
                p = Quartz.CGEventGetLocation(e)
                nagr.klik(p.x, p.y)
            elif typ == Quartz.kCGEventKeyDown:
                kod = Quartz.CGEventGetIntegerValueField(e, Quartz.kCGKeyboardEventKeycode)
                _n, znaki = Quartz.CGEventKeyboardGetUnicodeString(e, 8, None, None)
                nagr.klawisz(int(kod), znaki or "", int(Quartz.CGEventGetFlags(e)))
            elif typ in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                Quartz.CGEventTapEnable(tap, True)
        except Exception as ex:  # noqa: BLE001 - nagrywanie nie może przerwać pracy człowieka
            print("błąd nagrywania:", ex, file=sys.stderr)
        return e

    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap, Quartz.kCGEventTapOptionListenOnly, maska, cb, None
    )
    if tap is None:
        raise mac.BladEkranu("brak zgody na odczyt zdarzeń (Dostępność / Monitorowanie wejścia)")
    zrodlo = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), zrodlo, Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    return tap


class Znacznik(NSObject):
    """Czerwony pasek „Kamil patrzy” na górze ekranu, widoczny przez cały pokaz."""

    def initZ_(self, koniec):  # noqa: N802, ANN001, ANN202
        self = objc.super(Znacznik, self).init()
        self.koniec = koniec
        ekran = NSScreen.mainScreen().frame()
        sz, wy = 430, 44
        x, y = ramka_cocoa(ekran, sz, wy, gdzie="gora", odstep=40)
        p = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, sz, wy),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered,
            False,
        )
        p.setLevel_(NSStatusWindowLevel + 1)
        p.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces)
        p.setBackgroundColor_(NSColor.colorWithRed_green_blue_alpha_(0.80, 0.10, 0.12, 0.95))
        p.setHidesOnDeactivate_(False)
        etykieta = NSTextField.labelWithString_("●  Kamil patrzy: nagrywam pokaz")
        etykieta.setTextColor_(NSColor.whiteColor())
        etykieta.setFont_(NSFont.boldSystemFontOfSize_(15))
        etykieta.setFrame_(NSMakeRect(14, 12, 280, 20))
        p.contentView().addSubview_(etykieta)
        b = NSButton.buttonWithTitle_target_action_("Zakończ pokaz", self, "zakoncz:")
        b.setFrame_(NSMakeRect(300, 7, 120, 30))
        p.contentView().addSubview_(b)
        p.orderFrontRegardless()
        self.panel = p
        return self

    def zakoncz_(self, _s):  # noqa: N802, ANN001, ANN202
        self.koniec()


def nagrywaj(katalog: Path, maks_sekund: int = 600) -> Path:
    nagr = Nagranie(katalog)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

    def koniec() -> None:
        sciezka = nagr.zapisz()
        print(f"zapisano {sciezka} ({len(nagr.kroki)} kroków)", flush=True)
        time.sleep(0.6)  # ostatni zrzut w tle
        NSApp.terminate_(None)

    znacznik = Znacznik.alloc().initZ_(koniec)  # noqa: F841 - musi żyć do końca
    tap = _tap(nagr)  # noqa: F841
    signal.signal(signal.SIGTERM, lambda *_: koniec())
    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(float(maks_sekund), False, lambda _t: koniec())
    # Sygnały Pythona działają tylko, gdy interpreter dostaje czas: krótki pusty zegar.
    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.3, True, lambda _t: None)
    print("nagrywam", flush=True)
    app.run()
    return katalog / "nagranie.json"


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("katalog")
    a.add_argument("--maks-sekund", type=int, default=600)
    arg = a.parse_args()
    nagrywaj(Path(arg.katalog), arg.maks_sekund)
