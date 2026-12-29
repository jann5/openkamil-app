"""Narzędzie zuzycie_ai: ile zostało z limitów kont AI tej osoby i kiedy się odnowią, w aplikacji i w komunikatorach.

Dane są te same, co na ekranie „Konta AI” (ai/logowanie.py `limity`). Dostawca, który ich nie podaje, jest nazwany
wprost: „nie wiadomo” to inna odpowiedź niż „zostało 100%”. Zużycie widzi tylko osoba, do której należą konta. Gdy
odpowiedź czytają też inni, wynik nie ma nazw kont, bo bywają w nich adresy."""

from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING

from openkamil import ustawienia_osoby
from openkamil.config import ustawienia
from openkamil.dawne_rozmowy import _prywatnie, _strefa, _wlasciciel
from openkamil.pamiec import WLASCICIEL
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

OKNA = {"5h": "okno 5 godzin", "tydzien": "tydzień", "miesiac": "miesiąc"}
STARE_S = 15 * 60


def _za(ile: float) -> str:
    minuty = max(1, round(ile / 60))
    dni, godziny, minuty = minuty // 1440, minuty % 1440 // 60, minuty % 60
    if dni:
        return f"za {dni} dni {godziny} h" if dni > 1 else f"za 1 dzień {godziny} h"
    return f"za {godziny} h {minuty} min" if godziny else f"za {minuty} min"


def _chwila(t: float) -> str:
    return datetime.fromtimestamp(t, _strefa()).strftime("%d.%m.%Y %H:%M")


def _konto(limit: dict | None, lokalne: bool) -> str:
    if lokalne:
        return "model na komputerze osoby, bez limitu"
    okna, teraz = (limit or {}).get("okna") or [], time.time()
    if not okna:
        return "dostawca nie podał teraz zużycia ani daty odnowienia, więc nie wiadomo, ile zostało"
    czesci = []
    for o in okna:
        t = f"{OKNA.get(o['nazwa'], o['nazwa'])}: zostało {100 - o['procent']}% (zużyte {o['procent']}%)"
        if o.get("reset"):
            t += f", odnowi się {_chwila(o['reset'])}, {_za(o['reset'] - teraz)}"
        elif o["procent"]:
            t += ", daty odnowienia dostawca nie podał"
        czesci.append(t)
    if plan := (limit or {}).get("plan"):
        czesci.append(f"plan {plan}")
    odczyt = (limit or {}).get("odczytano") or teraz
    if teraz - odczyt > STARE_S:
        czesci.append(f"stan z {_chwila(odczyt)}")
    return "; ".join(czesci)


def zuzycie(p: Praca, a: dict) -> str:
    if ustawienia().polecenie_ai:
        return tu(
            "Zużycia limitów tu nie odczytam. Właściciel konta AI widzi je w aplikacji OpenKamil. Powiedz to osobie."
        )
    if not _wlasciciel(p):
        return (
            "Ta osoba nie ma tu własnego konta AI: Kamil pracuje na koncie właściciela tego Kamila i tylko właściciel "
            "widzi jego zużycie. Powiedz to osobie i nie podawaj żadnych liczb."
        )
    s = (
        ustawienia_osoby.stan(*p.kto.split(":", 2))
        if p.miejsce is not None and p.kto and p.kto.count(":") == 2
        else None
    )
    usluga = s.usluga if s is not None else ustawienia_osoby.stan("aplikacja", "", WLASCICIEL).usluga
    konta = ustawienia_osoby._polaczone(usluga)
    if not konta:
        return f"{ustawienia_osoby.BEZ_KONTA} Powiedz to osobie."
    limity = {(x["dostawca"], x["konto"]): x["limit"] for x in usluga.limity()}
    prywatnie, linie = _prywatnie(p), []
    for i, k in enumerate(konta, 1):
        nazwa = k.nazwa if prywatnie else f"{k.nazwa.split(' (')[0]}" + (f", konto {i}" if len(konta) > 1 else "")
        tutaj = " (na nim pracuje tu Kamil)" if s is not None and len(konta) > 1 and s.konto == k else ""
        linie.append(f"- {nazwa}{tutaj}: {_konto(limity.get((k.dostawca, k.konto)), k.dostawca == 'lokalny')}")
    return "\n".join(["Limity kont AI tej osoby, prosto od dostawców:", *linie])


def narzedzia() -> list[Narzedzie]:
    from openkamil.historia_narzedzie import bez_ryzyka
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "zuzycie_ai",
            "Sprawdź, ile zostało z limitu na kontach AI (Claude, ChatGPT i innych), na których pracuje Kamil, i kiedy "
            "limit się odnowi. Mówi też, gdy dostawca tego nie podaje. Tylko czyta.",
            {},
            zuzycie,
            "Osoba pyta, ile jej zostało, czy starczy limitu albo kiedy się odnowi: podaj liczby i godziny stąd.",
            czyta=True,
            **bez_ryzyka(),
        )
    ]
