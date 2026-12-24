"""Okno „Kamil czeka na Twoją zgodę” na komputerze (prototyp; w Slacku tę samą rolę ma karta zgody z A1).

Uruchomienie: python -m openkamil.ekran.zgoda_okno TYTUL PODGLAD
Wypisuje „zatwierdz” albo „odrzuc” i kończy. Okno pojawia się w prawym górnym rogu i nie zasłania pracy.
"""

from __future__ import annotations

import sys

import objc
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
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from openkamil.ekran.obszar import ramka_cocoa


class Okno(NSObject):
    def initZ_(self, dane):  # noqa: N802, ANN001, ANN202
        self = objc.super(Okno, self).init()
        tytul, podglad = dane
        ekran = NSScreen.mainScreen().frame()
        sz, wy = 460, 230
        p = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(*ramka_cocoa(ekran, sz, wy, gdzie="prawo", odstep=110), sz, wy),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        p.setTitle_("Kamil czeka na Twoją zgodę")
        p.setLevel_(NSStatusWindowLevel)
        p.setHidesOnDeactivate_(False)
        v = p.contentView()
        t = NSTextField.wrappingLabelWithString_(tytul)
        t.setFont_(NSFont.boldSystemFontOfSize_(15))
        t.setFrame_(NSMakeRect(18, wy - 52, sz - 36, 40))
        v.addSubview_(t)
        o = NSTextField.wrappingLabelWithString_(podglad)
        o.setFont_(NSFont.systemFontOfSize_(13))
        o.setTextColor_(NSColor.secondaryLabelColor())
        o.setFrame_(NSMakeRect(18, 62, sz - 36, wy - 120))
        v.addSubview_(o)
        z = NSButton.buttonWithTitle_target_action_("Zatwierdź", self, "zatwierdz:")
        z.setFrame_(NSMakeRect(sz - 140, 16, 122, 34))
        z.setKeyEquivalent_("\r")
        v.addSubview_(z)
        r = NSButton.buttonWithTitle_target_action_("Odrzuć", self, "odrzuc:")
        r.setFrame_(NSMakeRect(sz - 270, 16, 122, 34))
        v.addSubview_(r)
        p.orderFrontRegardless()
        self.panel = p
        return self

    def zatwierdz_(self, _s):  # noqa: N802, ANN001, ANN202
        print("zatwierdz", flush=True)
        NSApp.terminate_(None)

    def odrzuc_(self, _s):  # noqa: N802, ANN001, ANN202
        print("odrzuc", flush=True)
        NSApp.terminate_(None)


if __name__ == "__main__":
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    okno = Okno.alloc().initZ_((sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
    app.run()
