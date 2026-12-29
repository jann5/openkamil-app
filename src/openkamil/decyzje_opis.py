"""Decyzja o pytaniu (decyzje.py) słowami człowieka: ta sama na karcie, w odpowiedzi, na ekranie zgód i w pobranych
danych. Miejsce i czas bierzemy z bazy, a nie z tego, co osoba albo model chcieli zapisać."""

from __future__ import annotations

from pathlib import Path

from openkamil import decyzje, dysk, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, Wpis
from openkamil.jezyk_okna import dwa, po_angielsku, polacz, z_przekladem


def skutek(w: Wpis) -> dwa:
    s = w.skutek
    if s == decyzje.WYSYLKA:
        return dwa("wysyłanie do ludzi")
    if s == decyzje.ZMIANA:
        return dwa("zmiany w plikach, kalendarzu i aplikacjach")
    if s == decyzje.USUWANIE:
        return dwa("usuwanie")
    if s == decyzje.DOSTEP:
        return dwa("dawanie dostępu")
    if s == decyzje.SEKRETY:
        return dwa("hasła i klucze")
    if s == decyzje.PUBLIKACJA:
        return dwa("wysyłanie plików i stron do tego serwisu")
    if s == decyzje.POLECENIA:
        return dwa("polecenia na komputerze")
    return dwa("wszystko, co zlecasz")


def miejsce(w: Wpis) -> dwa:
    m = w.miejsce
    if w.nazwa:
        return dwa("{}", w.nazwa)
    if m == decyzje.WSZEDZIE:
        return dwa("wszędzie")
    if m == decyzje.PLIK:
        return dwa("wszystkie foldery")
    if m == decyzje.NOTATKA:
        return dwa("wszystkie notatki")
    if m == decyzje.STRONA:
        return dwa("wszystkie strony internetowe")
    if m == decyzje.KALENDARZ:
        return dwa("wszystkie kalendarze")
    if m == decyzje.APLIKACJA:
        return dwa("wszystkie podłączone aplikacje")
    if m == "program:":
        return dwa("wszystkie programy")
    if m == "mail:":
        return dwa("wszystkie maile")
    if m.endswith(":#"):
        return dwa("wszystkie kanały")
    if m.endswith(":@"):
        return dwa("wiadomości do wszystkich osób")
    if m.startswith(decyzje.PLIK):
        return dwa("folder „{}”", str(dysk.po_ludzku(Path(m.removeprefix(decyzje.PLIK)))))
    return dwa("{}", m.partition(":")[2] or m)


def czas(w: Wpis) -> dwa:
    if w.zadanie:
        return dwa("tylko w tym zadaniu")
    if w.wazna_do is not None:
        return dwa("obowiązuje do {}", f"{w.wazna_do.astimezone():%d.%m.%Y}")
    return dwa("na stałe")


def opis(w: Wpis) -> dwa:
    """„bez pytania: wysyłanie do ludzi; gdzie: #social; tylko w tym zadaniu”. Dawny zapis zostaje przy swoim opisie."""
    if w.dawny:
        from openkamil import ktora_zgoda

        with sesja() as s:
            z = s.get(ZgodaStala, w.zgoda)
            if z is not None:
                t = ktora_zgoda.opis(zgody._widok(z))
                return z_przekladem(t, po_angielsku(t))
    if w.decyzja == NIE_PYTAJ:
        co = dwa("bez pytania: {}", skutek(w))
    elif w.decyzja == PYTAJ:
        co = dwa("najpierw pytam: {}", skutek(w))
    else:
        co = dwa("jeszcze tego nie robię: {}", skutek(w))
    czesci = [co, dwa("gdzie: {}", miejsce(w))]
    if w.temat:
        czesci.append(dwa("o czym: {}", ", ".join(w.slowa_tematu)))
    if w.decyzja == NIE_PYTAJ and (x := w.granice.get("oprocz")):
        czesci.append(dwa("oprócz: {}", x))
    t = polacz(*czesci, czas(w), sep="; ")
    return z_przekladem(t[:400], t.en[:400])


__all__ = ["czas", "miejsce", "opis", "skutek"]
