"""Okienko „Kamil pracuje na ekranie”: widoczny znak, że Kamil sam steruje komputerem, z ostatnimi linijkami jego pracy.

Uruchomienie: python -m openkamil.ekran.status_okno PLIK_LOGU [--tytul T]
Pokazuje koniec pliku (odświeżany co pół sekundy). Kończy się po SIGTERM.
"""

from __future__ import annotations

import argparse
import signal
from pathlib import Path

import objc
from AppKit import (
    NSApp,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSColor,
    NSFont,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSStatusWindowLevel,
    NSTextField,
    NSWindowStyleMaskNonactivatingPanel,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject, NSTimer

from openkamil.ekran.obszar import obszar

LINII = 9


class Status(NSObject):
    def initZ_(self, dane):  # noqa: N802, ANN001, ANN202
        self = objc.super(Status, self).init()
        self.plik, tytul = dane
        ekran = NSScreen.mainScreen().frame()
        x0, y0, s, w = obszar(ekran.size.width, ekran.size.height)
        sz, wy = s - 40, 210
        p = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x0 + 20, ekran.size.height - (y0 + w) + 20, sz, wy),
            NSWindowStyleMaskTitled | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered,
            False,
        )
        p.setTitle_(tytul)
        p.setLevel_(NSStatusWindowLevel)
        p.setHidesOnDeactivate_(False)
        p.setBackgroundColor_(NSColor.colorWithRed_green_blue_alpha_(0.10, 0.22, 0.45, 0.96))
        t = NSTextField.wrappingLabelWithString_("")
        t.setFont_(NSFont.monospacedSystemFontOfSize_weight_(12, 0))
        t.setTextColor_(NSColor.whiteColor())
        t.setFrame_(NSMakeRect(12, 8, sz - 24, wy - 16))
        p.contentView().addSubview_(t)
        p.orderFrontRegardless()
        self.panel, self.pole = p, t
        self.odswiez_(None)
        return self

    def odswiez_(self, _t):  # noqa: N802, ANN001, ANN202
        try:
            linie = Path(self.plik).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            linie = []
        self.pole.setStringValue_("\n".join(linie[-LINII:]))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("plik")
    a.add_argument("--tytul", default="Kamil pracuje na ekranie")
    arg = a.parse_args()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    st = Status.alloc().initZ_((arg.plik, arg.tytul))
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.5, st, "odswiez:", None, True)
    signal.signal(signal.SIGTERM, lambda *_: NSApp.terminate_(None))
    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.3, True, lambda _t: None)
    app.run()
