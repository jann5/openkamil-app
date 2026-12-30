"""„Tak” na pytanie Kamila w stałym zadaniu jest zgodą na to, o co pytał: karta o to samo byłaby drugim pytaniem.

Kamil pyta w trakcie zadania („czy wrzucić na #premie listę z kwotami?”), osoba klika „Tak, wrzuć pełną listę”, a praca
wraca do niego jako dalszy ciąg. Kliknąć mogła tylko ona (`pytania.py`), więc to jej decyzja. Obejmuje jedną wysyłkę, w
miejsce z pytania albo z samego zadania, i tylko dane osób, ofertę, umowę albo zobowiązanie, o których była mowa: PESEL po pytaniu o premie pokaże kartę.
Gdy pytanie pokazało samą treść, inna treść też pokaże kartę.
Usuwanie i płatności zawsze mają kartę.

W każdym innym zleceniu „Tak” zatwierdza dokładnie to, co pytanie pokazało: tę treść, te załączniki i tych odbiorców, raz.
Druga karta o to samo byłaby drugim pytaniem (`pokazana`).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from openkamil import dane_osob, pytania, samo_tak, wlasne_slowa, zgody

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

_WYSYLA = re.compile(
    r"\b(?:wrzuc|wrzuć|wysł|wysła|wyśl|wysyła|opublik|publik|napis|napisz|wstaw|zamieś|umieś|przesł|prześl|"
    r"udostępni|post|send|publish|share|put\b|write)",
    re.I,
)
_WARUNEK = re.compile(
    r"\b(?:ale|tylko|jeśli|jeżeli|najpierw|dopiero|but|only|if|unless|first|once|after|except)\b", re.I
)
_CZESC = re.compile(r"[;:,.?!()\n]+")


_NIE = wlasne_slowa._ZAPRZECZENIA | wlasne_slowa._BEZ | wlasne_slowa._NIE


def _przeczy(t: str) -> bool:
    return bool({re.sub(r"['’]", "", x) for x in re.findall(r"[\w'’]+", t.casefold())} & _NIE)


def _zgodna(pytanie: str, odpowiedz: str, napisane: str) -> bool:
    """Czy pytanie było o wysłanie, a odpowiedź to samo „tak”, bez warunku i zaprzeczenia."""
    if napisane:
        if not wlasne_slowa.sama_zgoda(napisane, pytanie=pytanie):
            return False
        odpowiedz = ""
    else:
        slowa = re.findall(r"\w+", odpowiedz.casefold())
        if not slowa or _WARUNEK.search(odpowiedz) or _przeczy(odpowiedz):
            return False
        if slowa[0] not in wlasne_slowa._TAK and not (wlasne_slowa.rozkaz(slowa[0]) and _WYSYLA.match(slowa[0])):
            return False
    o_wyslaniu = [c for c in _CZESC.split(pytanie) if _WYSYLA.search(c)]
    if any(_przeczy(c) for c in o_wyslaniu):
        return False
    return bool(o_wyslaniu) or bool(_WYSYLA.search(odpowiedz))


def _to_miejsce(d: zgody.Dzialanie, tekst: str) -> bool:
    from openkamil import zakres, zakres_wpis

    tekst = tekst.casefold()
    for o in set(d.odbiorcy) - zgody.wlasne(d.kto):
        nazwy = (zakres._cel(o), zakres_wpis._nazwa_kanalu(o, d.kto))
        if not any(re.search(rf"(?<!\w){re.escape(n.casefold())}(?![\w-])", tekst) for n in nazwy if n):
            return False
    return True


def zgoda(p: Praca, d: zgody.Dzialanie | None) -> str | None:
    """Odpowiedź osoby z karty z pytaniami, gdy zgadza się na `d`, inaczej None."""
    from openkamil import zakres_wpis
    from openkamil.rutyny import zrodla_wysylki

    if d is None or p.tak_uzyte or d.rodzaj in zgody.ZAWSZE_PYTAJ or zrodla_wysylki.zadanie(p) is None:
        return None
    for pytanie, odpowiedz, napisane in pytania.z_karty(p.zadanie):
        if not _zgodna(pytanie, odpowiedz, napisane) or not _to_miejsce(d, f"{pytanie}\n{odpowiedz}\n{_zlecenie(p)}"):
            continue
        if samo_tak.inna_tresc(pytanie, d):
            continue
        klasy = zgody.klasy_dzialania(d)
        mowa = dane_osob.stanowisko([], [(pytanie, napisane or odpowiedz)])
        # Oferta, umowa czy zobowiązanie: tylko gdy nazwało je pytanie albo samo zadanie, tak jak dane osób.
        nazwane = zgody.klasy_ze_slow(f"{pytanie}\n{odpowiedz}") | set(zakres_wpis.klasy(zrodla_wysylki.zadanie(p)))
        zgodzone = (
            (nazwane - {dane_osob.KLASA})
            | {zgody.INNY_JEZYK}
            | set(dane_osob.klasy_zgody([r for r, tak in mowa.items() if tak]))
        )
        if False in mowa.values() or zgody.brakuje(d, klasy, zgodzone):
            continue
        return (napisane or odpowiedz)[:300]
    return None


def pokazana(p: Praca, d: zgody.Dzialanie | None) -> tuple[str, str] | None:
    """(odpowiedź, pytanie), gdy osoba zgodziła się na dokładnie tę rzecz: pytanie pokazało całą treść, załączniki i
    odbiorców. Porównuje program. Inna treść, odbiorca albo załącznik to już inna rzecz."""
    if d is None or zgody.tylko_klikniecie(d) or samo_tak._znak(d) in p.tak_zuzyte:
        return None
    from openkamil import uwaga

    for tekst in (*(str(z) for z in reversed(p.karty)), p.zadanie or ""):
        for pytanie, odpowiedz, napisane in pytania.z_karty(uwaga.zadanie_z(tekst)):
            slowa = napisane or odpowiedz
            if not _zgodna(pytanie, odpowiedz, napisane) or not samo_tak._ta_rzecz(pytanie, slowa, d):
                continue
            if samo_tak.bez_zastrzezen(slowa, pytanie, d, wybrana=not napisane):
                return slowa[:300], pytanie
    return None


def _zlecenie(p: Praca) -> str:
    """Polecenie samego stałego zadania: miejsce, które osoba ustaliła przy zakładaniu."""
    return pytania.zadanie_z(p.zadanie)


__all__ = ["pokazana", "zgoda"]
