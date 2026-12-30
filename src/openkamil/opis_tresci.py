"""Co jest w wysyłanej treści, słowami modelu: oferta, umowa, obietnica albo dane osobowe, w każdym języku.

Listy słów w kodzie (`klasy_slowa`) znają polski i angielski i zostają jako minimum. Opis modelu tylko dokłada: może
sprawić, że Kamil zapyta, a nigdy, że nie zapyta o coś, co znalazł kod. Nie jest zgodą i niczego w zgodach nie zapisuje."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from openkamil import dane_osob

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie

POLE = "w_tresci"
KLUCZ = "_w_tresci"  # ten sam opis w argumentach szkicu: karta kliknięta jutro ma go dalej
NIC = "nic"
NAZWY = ("oferta", "umowa", "zobowiazanie", "obietnica", *dane_osob.W_TRESCI)  # to wybiera model
KLASY = (*NAZWY, dane_osob.KLASA)  # „dane_osobowe” bez rodzaju zostaje w szkicach sprzed podziału na rodzaje
OPIS = (
    "Co jest w tym, co wysyłasz, w jakimkolwiek języku. oferta: cena albo propozycja handlowa; umowa: umowa, zamówienie, "
    "warunki; zobowiazanie: zapłata, zwrot pieniędzy, rabat, gwarancja, zamówienie albo przyjęcie oferty, "
    "które ta treść dopiero składa w imieniu osoby, a nie wzmianka w raporcie; obietnica: zwykły "
    "termin albo ustalenie bez pieniędzy, np. „przyjadę ósmego”; dane_zarobki: ile zarabia konkretna osoba, jej premia; "
    "dane_dokument: PESEL, numer dowodu, paszportu; dane_konto: numer konta osoby; dane_zdrowie: choroba, zwolnienie "
    "lekarskie. Samo imię, nazwisko, stanowisko i telefon to „nic”. Gdy nic z tego: [„nic”]."
)
SCHEMAT = {"type": "array", "items": {"type": "string", "enum": [*NAZWY, NIC]}, "minItems": 1}
# Treść jest na stronie albo w oknie programu, nie w argumentach.
_TRESC_NA_EKRANIE = frozenset({"przegladarka_zatwierdz_klik", "ekran_zatwierdz_krok"})


def pyta(n: Narzedzie) -> bool:
    """Czy narzędzie pyta model o treść: wysyła tekst i bywa, że bez karty."""
    if n.podglad is None or n.dzialanie is None or n.tylko_karta or n.nazwa.startswith("dysk_"):
        return False
    return n.nazwa in _TRESC_NA_EKRANIE or bool({"tekst", "tresc"} & set(n.parametry))


def czytaj(surowe: Any) -> frozenset[str] | None:
    """Klasy z opisu. None: opisu nie ma albo nic z niego nie wynika, więc zostaje to, co widzi kod."""
    pola = surowe if isinstance(surowe, list | tuple | set | frozenset) else str(surowe or "").replace(",", " ").split()
    nazwy = {str(x).strip().casefold().replace(" ", "_") for x in pola}
    znane = frozenset(nazwy & set(KLASY))
    return znane if znane or NIC in nazwy else None


def dopisz(a: dict, opisane: frozenset[str] | None) -> None:
    if opisane is not None:
        a[KLUCZ] = sorted(opisane)


def z_argumentow(a: dict) -> Collection[str] | None:
    zapis = a.get(KLUCZ)
    return frozenset(x for x in zapis if x in KLASY) if isinstance(zapis, list) else None
