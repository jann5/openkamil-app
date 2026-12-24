"""Seria rzeczy z jednego wywołania (np. sto maili z listy) na zgodzie na całe zadanie.

Narzędzie z `razem` może z jednego wywołania zrobić od razu wiele pozycji. Bez zgody na całość idą na jedną kartę. Ze
zgodą każda jest sprawdzana osobno, tak samo jak pojedyncze działanie (zakres.py): ta w zakresie idzie od razu, ta spoza
niego zostaje na wspólnej karcie i nie zatrzymuje reszty. Gdy człowiek w trakcie kliknie „Zatrzymaj”, następna już nie
rusza. Długą serię dzielimy na wywołania, a kto już dostał, tego pomija dziennik."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from openkamil import karta_zbiorcza, szkice, zakres, zakres_raport, zgody
from openkamil.jezyk_okna import polacz, z_przekladem
from openkamil.karta_zbiorcza import KLUCZ, TYLKO_KARTA

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

CZAS = 90.0  # sekund na jedno wywołanie: konta AI przerywają narzędzie, które milczy kilka minut
MAX_POWODOW = 20
DALEJ = "Wywołaj teraz to samo narzędzie jeszcze raz z tymi samymi polami: kto już dostał, tego pominę sam."


@dataclass
class Seria:
    tekst: str  # co poszło, co nie i czemu, dla modelu
    podglad: szkice.Podglad | None = None  # karta na to, co jest poza zgodą; None: nic nie zostało


@dataclass
class _Licznik:
    kto: dict[str, list[str]] = field(default_factory=dict)  # jak się skończyło -> komu
    powody: list[str] = field(default_factory=list)

    def dodaj(self, jak: str, kto: str) -> None:
        self.kto.setdefault(jak, []).append(kto)

    def opis(self, jak: str, co: str) -> str:
        lista = self.kto.get(jak) or []
        return f"{co}: {len(lista)} ({zakres_raport._lista(lista)})." if lista else ""


def _kto(x: dict, komu: Iterable[str]) -> str:
    return ", ".join(zgody._krotko(o) for o in komu) or x["tytul"]


def _karta(n: Narzedzie, reszta: list[dict]) -> szkice.Podglad:
    wspolny = n.razem(reszta) if n.razem is not None else None
    if wspolny is not None:
        return wspolny
    pelne = polacz(*(polacz(karta_zbiorcza.tytul(x), "\n", x["podglad"]) for x in reszta), sep="\n\n")
    skrot = z_przekladem(pelne[: karta_zbiorcza.MAX_KARTA], pelne.en[: karta_zbiorcza.MAX_KARTA])
    ile = karta_zbiorcza.ile(len(reszta), "działanie", "działania", "działań")
    return szkice.Podglad(ile + " na jednej karcie", skrot, calosc=pelne)


def zrob(
    p: Praca,
    n: Narzedzie,
    a: dict,
    podglad: szkice.Podglad,
    stoi: Callable[[bool], str | None] = lambda zaczete: None,
) -> Seria | None:
    """None: to nie seria albo nie ma dla niej zgody na całe zadanie. Pozycje spoza zgody zostają w `a`. `stoi` przed
    każdą pozycją: co osoba dopisała w trakcie („reszty nie”); wtedy ta i dalsze nie ruszają, także na kartę."""
    from openkamil.narzedzia import _dzialanie

    poz = a.get(KLUCZ)
    if not isinstance(poz, list) or not n.w_zakresie or a.get(TYLKO_KARTA) or not zakres.dotyczy(p, n):
        return None
    jeden = replace(n, tylko_karta=False)  # kartę zastępuje zgoda na całe zadanie, sprawdzona przy każdej pozycji
    licz, reszta, poza = _Licznik(), [], {}
    dalsze = poz[0].pop("zostalo", 0) if poz else 0  # ciąg dalszy listy, który nie zmieścił się w tym wywołaniu
    koniec, zostalo, do = "", dalsze, time.monotonic() + CZAS
    for i, x in enumerate(poz):
        if time.monotonic() > do:
            zostalo += len(poz) - i
            break
        if dopisek := stoi(zakres.ZROBIONE in licz.kto):
            koniec, zostalo, reszta = dopisek, len(poz) - i + len(reszta) + dalsze, []
            break
        arg = x["argumenty"]
        d = _dzialanie(p, n, arg)
        komu = zakres.obcy(p, arg, d)
        kto = _kto(x, komu or (d.odbiorcy if d is not None else ()))
        ocena = zakres.ocen(p, jeden, arg, d)
        z = ocena.zakres if ocena is not None else None
        if ocena is None and d is not None and d.odbiorcy and not komu:
            z = zakres.pasujacy(p, n)  # osoba jest na własnej liście: do siebie nie potrzebuje karty
        if z is not None:
            karta = szkice.Podglad(x["tytul"], x["podglad"], komu=x.get("komu") or "", dokad=x.get("dokad") or "")
            tekst, jak = zakres.wykonaj(p, jeden, z, arg, d, karta)
            if jak == zakres.KONIEC:
                koniec, zostalo = tekst, len(poz) - i + dalsze
                break
            licz.dodaj(jak, kto)
            if jak == zakres.NIE_WYSZLO:
                licz.powody.append(tekst.split("\n")[0])
        elif ocena is not None and ocena.stop:
            if not ocena.tylko_ta:
                koniec, zostalo, reszta = ocena.stop, len(poz) - i + dalsze, []
                break
            licz.dodaj(zakres.POMINIETE, kto)
        else:
            if ocena is not None:
                poza.setdefault(ocena.poza, kto)
                arg = {**arg, **zakres_raport.znacznik(ocena.odklada, komu, p.start, tekst=ocena.tekst)}
            reszta.append({**x, "argumenty": arg})
            licz.dodaj("karta", kto)
    if reszta and poz[0].get("uwagi"):  # uwagi do całej serii stoją przy pierwszej pozycji karty
        reszta[0]["uwagi"] = poz[0]["uwagi"]
    czesci = [
        licz.opis(zakres.ZROBIONE, "Zrobione od razu, bez karty") or "Teraz nic nowego nie poszło.",
        licz.opis(zakres.NIEPEWNE, "Nie wiadomo, czy doszło (sprawdź, zanim powtórzysz, i wymień w podsumowaniu)"),
        licz.opis(zakres.NIE_WYSZLO, "Nie wyszło"),
        *licz.powody[:MAX_POWODOW],
        licz.opis(zakres.POMINIETE, "Pominięte, bo już to dostali albo czekają na karcie"),
        licz.opis("karta", "Poza zgodą na całe zadanie, odłożone na jedną wspólną kartę") if reszta else "",
        "Powód: " + "; ".join(list(poza)[:3]) + "." if reszta and any(poza) else "",
        f"Nie ruszone: {zostalo}." if zostalo else "",
        koniec or (DALEJ if zostalo else ""),
    ]
    tekst = "\n".join(c for c in czesci if c)
    a[KLUCZ] = reszta
    if not reszta:
        return Seria(f"{tekst}\n{podglad.dla_modelu}".strip())
    return Seria(tekst, replace(_karta(n, reszta), dla_modelu=podglad.dla_modelu))
