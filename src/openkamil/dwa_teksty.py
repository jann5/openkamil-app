"""Wynik karty dla dwóch czytelników.

To samo wykonanie czyta człowiek (na karcie: w Slacku, Teams, mailu, telefonie i aplikacji) i model (gdy zadanie do
niego wraca). Człowiek dostaje, co się stało i co może zrobić; wskazówki dla modelu, co wywołać i czego nie powtarzać,
nie trafiają na kartę. Pełny tekst dla modelu leży w polu programu szkicu (`DLA_MODELU`), a w `wynik` jest tekst dla
człowieka.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from openkamil.jezyk_okna import wynik_po_angielsku
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from collections.abc import Iterable

    from openkamil.czego_brakuje import Brak
    from openkamil.szkice import WidokSzkicu

DLA_MODELU = "_dla_modelu"  # w argumentach szkicu: wynik ze wskazówkami dla modelu, gdy różni się od tego na karcie

_NIE_WIEM = {
    False: "coś zepsuło się po mojej stronie, nie u Ciebie. Nie wiem jeszcze, czy to weszło",
    True: "something broke on my side, not yours. I don’t know yet whether it went through",
}
_BEZ_SIECI = {
    False: "nic nie poszło, bo ten komputer nie ma teraz połączenia z internetem.",
    True: tu("nothing went out, because this computer is offline right now."),
}
_BEZ_POTWIERDZENIA = "there was no confirmation, so I don’t know yet whether it went through."
SPRAWDZ = "Sprawdź to narzędziem do odczytu, zanim zrobisz to drugi raz."  # dla modelu
_SAM = {
    False: "Sprawdzam to i napiszę tutaj, jak wyszło.",
    True: "I’m checking and will write here how it went.",
}
_NAPISZ = {
    False: "Napisz tutaj „sprawdź”, a sprawdzę i zrobię to, czego brakuje.",
    True: "Write “check” here and I’ll look, then do whatever is missing.",
}
# Odmowa na karcie z wyborem (`Podglad.wybory`): zadanie nie stanęło, tylko idzie dalej inną drogą.
BEZ_TEGO = {False: "Robię dalej bez tego.", True: "I’ll carry on without it."}
PO_ODMOWIE = "_po_odmowie"  # w argumentach szkicu: zdanie zamiast `BEZ_TEGO`, gdy odmowa jest wyborem, a nie obejściem
_PORAZKA = {False: "Nie udało się: ", True: "I couldn’t finish this: "}
_PONOW = {
    False: "Odpisz w tej rozmowie „spróbuj jeszcze raz” albo co zmienić, a przygotuję to od nowa.",
    True: "Reply here with “try again” or what to change, and I’ll prepare it again.",
}


_WYGASL = {
    False: "Ten szkic czekał ponad 7 dni i wygasł. Nic nie zrobiłem. Napisz „przygotuj jeszcze raz”.",
    True: "This draft waited over 7 days and expired. I did nothing. Write “prepare it again”.",
}
_JUZ_NIEUDANY = {
    False: "To już było zatwierdzone, ale się nie udało. Teraz nic nie zrobiłem. Napisz „spróbuj jeszcze raz”.",
    True: "This was already approved, but it didn’t work. I did nothing now. Write “try again”.",
}
_JUZ_NIEPEWNY = {
    False: "To już było zatwierdzone, ale nie wiem, czy weszło. Teraz nic nie zrobiłem. Napisz „sprawdź”.",
    True: "This was already approved, but I don’t know whether it went through. I did nothing now. Write “check”.",
}


class BladDzialania(BladPamieci):
    """Nieudane działanie z karty: `str` dla człowieka, `dla_modelu` ze wskazówkami."""

    def __init__(self, dla_czlowieka: str, dla_modelu: str, *, brak: Brak | None = None) -> None:
        super().__init__(dla_czlowieka, dla_modelu=dla_modelu, brak=brak)


def po_angielsku(sz: WidokSzkicu) -> bool:
    """Język osoby, która zleciła, ustalony przy tworzeniu karty: wynik mówi tym samym językiem co karta."""
    return sz.en


def po_odmowie(sz: WidokSzkicu) -> str:
    return sz.argumenty.get(PO_ODMOWIE) or BEZ_TEGO[po_angielsku(sz)]


def nieznany_blad(sz: WidokSzkicu) -> str:
    """Nieprzewidziany błąd jednym zdaniem dla człowieka: czyja wina i czy wiadomo, że zmiana weszła."""
    return _NIE_WIEM[po_angielsku(sz)] + "."


def bez_sieci(sz: WidokSzkicu) -> str:
    """Prośba nie wyszła z komputera, więc wolno ją powtórzyć od razu."""
    return _BEZ_SIECI[po_angielsku(sz)]


def niepewny(sz: WidokSzkicu, e: Exception) -> str:
    """Działanie wyszło, a potwierdzenia nie ma. Powód od narzędzia jest po polsku."""
    return _BEZ_POTWIERDZENIA if po_angielsku(sz) else str(e)


def porazka(sz: WidokSzkicu, powod: str) -> str:
    en = po_angielsku(sz)
    return _PORAZKA[en] + (wynik_po_angielsku(powod) if en else powod)


def porazka_na_karcie(wynik: str, en: bool = False) -> tuple[str, str]:
    """Nagłówek i treść karty z nieudanym działaniem, w języku zapisanego wyniku. Drogę dalej dopisuje tylko wtedy, gdy
    wynik jej jeszcze nie ma: przy nieznanym błędzie najpierw trzeba sprawdzić, a nie robić drugi raz."""
    if en and wynik.startswith(_PORAZKA[False]):  # zapisany przed zmianą albo bez karty
        wynik = _PORAZKA[True] + wynik_po_angielsku(wynik.removeprefix(_PORAZKA[False]))
    en = en or wynik.startswith(_PORAZKA[True])
    glowa = _PORAZKA[en].rstrip(": ") + "."
    tekst = wynik.removeprefix(_PORAZKA[en]).removeprefix(glowa).strip()
    droga = any(d in tekst for d in (_SAM[en], _NAPISZ[en]))
    return glowa, (tekst if droga else f"{tekst}\n{_PONOW[en]}").strip()


def co_dalej(sz: WidokSzkicu, wroc: bool) -> str:
    """Droga dalej po nieprzewidzianym błędzie. Gdy zadanie samo wraca do Kamila, człowiek nic nie musi pisać."""
    from openkamil.po_zgodzie import wroci

    return (_SAM if wroc and wroci(sz) else _NAPISZ)[po_angielsku(sz)]


def wygasl(sz: WidokSzkicu) -> str:
    """Klik na karcie, która czekała za długo."""
    return _WYGASL[po_angielsku(sz)]


def juz_nieudany(sz: WidokSzkicu) -> str:
    """Drugi klik na karcie, która się nie udała. Gdy nie wiadomo, czy zmiana weszła, najpierw sprawdzenie."""
    en = po_angielsku(sz)
    niepewny = any(d in (sz.wynik or "") for d in (_SAM[en], _NAPISZ[en]))
    return (_JUZ_NIEPEWNY if niepewny else _JUZ_NIEUDANY)[en]


# „Napisz człowiekowi dokładnie ten błąd”: polecenie dla modelu, także gdy nie pada w nim nazwa narzędzia.
_POLECENIE = re.compile(
    r"(?<!\w)((napisz|powiedz|opisz|poproś|zapytaj|pokaż|przekaż)\s+(mu|jej|człowiek\w*)|"
    r"człowiekowi\s+(napisz|powiedz|opisz|pokaż|przekaż)|tym samym narzędziem)(?!\w)",
    re.I,
)
_CYTAT = re.compile(r"„[^”]*”|“[^”]*”")


def bez_wskazowek(tekst: str, narzedzia: Iterable[str]) -> str:
    """Tekst bez zdań dla modelu: z nazwą narzędzia albo z poleceniem, co napisać człowiekowi. Słów w cudzysłowie
    (treści ze strony, od ludzi) to nie dotyczy."""
    nazwy = {n for n in narzedzia if "_" in n}

    def dla_modelu(zdanie: str) -> bool:
        return any(s in nazwy for s in re.findall(r"\w+", zdanie)) or bool(_POLECENIE.search(_CYTAT.sub("", zdanie)))

    linie = []
    for linia in tekst.split("\n"):
        zdania = re.split(r"(?<=[.!?;])\s+", linia)
        zostaja = [z for z in zdania if not dla_modelu(z)]
        if len(zostaja) == len(zdania):
            linie.append(linia)
        elif zostaja:
            linie.append(re.sub(r";$", ".", " ".join(zostaja)))
    return "\n".join(linie).strip()


def wynik_dla_modelu(sz: WidokSzkicu) -> str:
    pelny = sz.argumenty.get(DLA_MODELU)
    return pelny if isinstance(pelny, str) and pelny else (sz.wynik or "")
