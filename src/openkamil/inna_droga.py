"""Brakujące narzędzie, które ma inną działającą drogę: Kamil dostaje ją zamiast prośby do człowieka o podłączenie.

Poczta bez podłączonej skrzynki działa na swojej stronie w przeglądarce Kamila, a na Macu wydarzenia są w programie
Kalendarz. narzedzia_szukaj pokazuje wtedy drogę do zrobienia, a nie brak, a popros_o_mozliwosc oddaje ją zamiast karty,
także gdy Kamil opisał prośbę samymi słowami (`z_opisu`). Gdy innej drogi nie ma, wszystko idzie jak zwykle: kartą.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from openkamil import polaczenia
from openkamil.jezyk_okna import miejsce_w_aplikacji
from openkamil.pamiec_tekst import STOP, bez_ogonkow

if TYPE_CHECKING:
    from collections.abc import Iterable

    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
INNE = "inne"  # pole `usluga`: człowiek ma coś udostępnić albo zrobić, a nie podłączyć
BEZ_PROSZENIA = "Karty nie ma i nie trzeba jej robić."
TO_CO_INNEGO = (
    f" Gdy człowiek ma zrobić coś innego niż podłączenie (np. udostępnić plik), wywołaj jeszcze raz z usluga={INNE}."
)
KTORA = (
    "Ta prośba prowadzi do podłączania, a nie mówi czego. Wywołaj jeszcze raz z usluga (poczta, notion, confluence, "
    "obsidian, baza, foldery albo nazwa aplikacji) lub z narzedzie (nazwa z narzedzia_szukaj): wtedy wiem, czy nie da się "
    "tego zrobić od razu bez człowieka."
)


# --- droga zamiast wyłączonego narzędzia --------------------------------------------------------------------------------
def _poczta(p: Praca | None) -> str:
    from openkamil import narzedzia

    return narzedzia._poczta_na_stronie(p)


def _kalendarz(p: Praca | None) -> str:
    from openkamil import narzedzia

    if narzedzia._po_nazwie("windows_kalendarz", p=p) is not None:
        return (
            "Gdy na tym komputerze jest klasyczny Outlook, wydarzenia czytasz z niego przez windows_kalendarz "
            "(z narzedzia_wywolaj). Podłączać niczego nie trzeba."
        )
    if narzedzia._po_nazwie("mac_kalendarz", p=p) is None:
        return ""
    return (
        "Wydarzenia są w programie Kalendarz na tym Macu: czytasz je przez mac_kalendarz, a dodajesz i zmieniasz przez "
        "mac_kalendarz_zmien (oba z narzedzia_wywolaj). Podłączać niczego nie trzeba."
    )


_NAZW = 8  # tyle nazw zastąpionych narzędzi wystarczy, żeby Kamil wiedział, o co chodzi
_DROGI = {"openkamil.poczta.narzedzia_poczty": _poczta, "openkamil.kalendarz_adres": _kalendarz}  # jak BRAKI


def narzedzia(n: Narzedzie, p: Praca | None, powod: str | None = None) -> str:
    """Droga zamiast tego narzędzia. Pusto: działa, innej drogi nie ma albo stoi z innego powodu niż brak podłączenia
    (np. zleca ktoś inny niż właściciel danych)."""
    droga = _DROGI.get(getattr(n.wlaczone, "__module__", ""))
    powod = powod or n.niedostepne(p)
    if droga is None or powod is None or (brak := n.brak(p)) is None:
        return ""
    opis = droga(p)
    return opis if powod in (opis, brak.dla_modelu) else ""


def tylko_odsylaja(p: Praca | None, nazwy: Iterable[str]) -> list[str]:
    """Które z tych narzędzi są na liście, ale teraz nic nie zrobią, tylko pokażą inną drogę (poczta bez podłączonej
    skrzynki). Sędzia końca, widząc same nazwy, kazał ich używać, a one odsyłały do przeglądarki."""
    from openkamil import narzedzia

    moduly = {n.nazwa: n.wykonaj.__module__ for n in narzedzia.NARZEDZIA}
    pocztowe = [x for x in nazwy if polaczenia.z_narzedzia(x, moduly.get(x, "")) == polaczenia.POCZTA]
    try:
        return pocztowe if pocztowe and _poczta(p) else []
    except Exception:  # noqa: BLE001 - przeglądarka mogła się zamknąć; sprawdzenie końca ma ruszyć i bez tego
        log.debug("czy skrzynka jest podłączona: nie wiadomo", exc_info=True)
        return []


def z_zapytania(zapytanie: str, wylaczone: dict[str, Narzedzie]) -> list[Narzedzie]:
    """Wyłączone narzędzia usługi nazwanej w zapytaniu wprost („gmail”, „send email”): opisy są po polsku, więc same
    słowa zapytania po angielsku ich nie znajdą."""
    pytane = {u for z in _zdania(zapytanie)[0] for u in _uslugi(z).values()}
    return [
        n
        for n in (wylaczone.values() if pytane else ())
        if n.wlaczone is not None and polaczenia.z_narzedzia(n.nazwa, n.wlaczone.__module__) in pytane
    ]


def cos_jeszcze(zapytanie: str) -> bool:
    """Czy zapytanie mówi coś poza nazwą usługi („gmail salesforce”): droga tej usługi może nie być całą odpowiedzią."""
    return any(len(_uslugi(z)) < len(z) for z in _zdania(zapytanie)[0])


def spis(drogi: list[tuple[str, str]]) -> str:
    """(narzędzie, droga) do wyniku wyszukiwania; wspólna droga kilku narzędzi stoi raz."""
    razem: dict[str, list[str]] = {}
    for nazwa, droga in drogi:
        razem.setdefault(droga, []).append(nazwa)
    return "Zrobisz to od razu inną drogą, bez proszenia człowieka:\n" + "\n".join(
        f"- {droga} (Zamiast: {', '.join(nazwy[:_NAZW])}.)" for droga, nazwy in razem.items()
    )


# --- prośba opisana samymi słowami ----------------------------------------------------------------------------------------
_LACZENIE = ("podlacz", "polacz", "podepn", "podpie", "podpin", "podpia", "connect", "integra")
_DOSTEP = ("dostep", "access", "zalog", "logow", "login")
_OBOK = 3  # tyle słów najdalej od „podłącz” stoi nazwa tego, co się podłącza
_KONCOWKA = 4  # „poczt-owej”, „Notion-a”
_EKRANY = ("Aplikacje i poczta", "Źródła wiedzy")  # tu człowiek podłącza usługi: tak kończą się kroki z czego_brakuje
_ADRES = re.compile(r"\S+@\S+|https?://\S+")


def _ekrany() -> list[str]:
    return [bez_ogonkow(x) for e in _EKRANY for x in (e, miejsce_w_aplikacji(e).en)]


def _zdania(tekst: str) -> tuple[list[list[str]], bool]:
    """Słowa każdego zdania bez adresów i nazw ekranów oraz to, czy tekst prowadzi na ekran podłączania."""
    t = bez_ogonkow(_ADRES.sub(" ", tekst))
    ekran = False
    for e in _ekrany():
        t, ile = re.subn(rf"(?:\w+\s*[›>→/]\s*)?{re.escape(e)}", " ", t)  # razem z nazwą działu przed ekranem
        ekran |= ile > 0
    zdania = [re.findall(r"\w+", z) for z in re.split(r"[.;:!?\n]+", t)]
    return [[w for w in z if len(w) > 1 and w not in STOP] for z in zdania], ekran


def _uslugi(slowa: list[str]) -> dict[int, str]:
    """Miejsce w zdaniu -> usługa, której nazwa tam stoi."""
    jest: dict[int, str] = {}
    for usluga, nazwa in polaczenia.nazwy():
        czlony = [w for w in re.findall(r"\w+", bez_ogonkow(nazwa)) if len(w) > 1]
        rdzenie = [w.rstrip("aeiouy") if len(w) > 3 else w for w in czlony]
        for i in range(len(slowa) - len(czlony) + 1) if czlony else ():
            pary = zip(slowa[i:], czlony, rdzenie, strict=False)
            if all(s == c or (len(r) > 2 and s.startswith(r) and len(s) - len(r) <= _KONCOWKA) for s, c, r in pary):
                jest.setdefault(i, usluga)
    return jest


def _przy(slowa: list[str], jest: dict[int, str], dostep: bool) -> str:
    """Usługa najbliżej słowa o podłączaniu (`dostep`: albo o dostępie i logowaniu)."""
    for i, s in enumerate(slowa):
        if any(x in s for x in _LACZENIE) or (dostep and s.startswith(_DOSTEP)):
            blisko = sorted((abs(j - i), -j) for j in jest if abs(j - i) <= _OBOK)
            if blisko:
                return jest[-blisko[0][1]]
    return ""


def z_opisu(co: str, jak: str) -> tuple[str, bool]:
    """(usługa, o podłączenie której chodzi; czy to na pewno prośba o podłączenie, ale nie wiadomo czego).

    Sama wzmianka to za mało: „wyślij mi ten plik mailem” albo „udostępnij folder” to praca człowieka, nie podłączanie."""
    zdania_co, ekran_co = _zdania(co)
    zdania_jak, ekran_jak = _zdania(jak)
    nazwane = []
    for zdania, dostep in ((zdania_co, True), (zdania_jak, False)):
        for z in zdania:
            jest = _uslugi(z)
            if usluga := _przy(z, jest, dostep):
                return usluga, False
            if dostep and z and len(jest) == len(z):  # tytułem prośby jest sama nazwa: „skrzynka pocztowa”
                return jest[0], False
            nazwane += [jest[i] for i in sorted(jest)]
    if ekran_co or ekran_jak:
        return (nazwane[0], False) if nazwane else ("", True)
    return "", False


def nazwana(tekst: str) -> str:
    """Usługa z pola `usluga`, gdy to nie jej dokładna nazwa, np. „firmowa skrzynka Gmail”. Kilka różnych: pusto."""
    rozne = {u for z in _zdania(tekst)[0] for u in _uslugi(z).values()}
    return rozne.pop() if len(rozne) == 1 else ""
