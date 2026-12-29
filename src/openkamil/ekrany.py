"""Gdzie w aplikacji OpenKamil jest dane ustawienie: Kamil podaje drogę („Ustawienia › Wygląd”), a okno samo dokłada pod
odpowiedzią przycisk, który tam prowadzi (`web/aplikacja/src/app/ekranZTekstu.ts`). Nazwy pilnuje test ze słowników okna.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from openkamil.pamiec_tekst import bez_ogonkow
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NARZEDZIE = "ustawienia_gdzie"
NAJWYZEJ = 3


class Ekran(NamedTuple):
    pl: str
    en: str
    co: str  # co tam człowiek zrobi; po tych słowach (i po nazwach) szukamy
    slowa: str = ""  # inne słowa, którymi ludzie o to pytają


KORZEN = {"ustawienia": ("Ustawienia", "Settings"), "wiedza": ("Wiedza", "Knowledge")}

USTAWIENIA: dict[str, Ekran] = {
    "konto": Ekran("Konto", "Account", "imię, firma, wylogowanie, usunięcie swoich danych", "profil profile name"),
    "kontaai": Ekran(
        "Konta AI",
        "AI accounts",
        "konto Claude, ChatGPT albo inne, kilka kont, co robić po końcu limitu",
        "model subskrypcja plan lokalny ollama subscription limit",
    ),
    "uzycie": Ekran("Użycie", "Usage", "ile limitu już poszło", "zużycie koszt cost"),
    "ogolne": Ekran(
        "Ogólne",
        "General",
        "język okna, klawisz wysyłania, podpowiedzi, dźwięk, start razem z komputerem, pobieranie nowej wersji",
        "language sound powiadomienia notifications enter aktualizacja update",
    ),
    "wyglad": Ekran(
        "Wygląd",
        "Appearance",
        "motyw jasny albo ciemny, kolor, wielkość tekstu",
        "tryb nocny czcionka theme dark mode font",
    ),
    "komunikatory": Ekran(
        "Komunikatory",
        "Messengers",
        "połączenie Slacka, Teams, Telegrama i Discorda",
        "czat kanał podłącz messenger connect",
    ),
    "email": Ekran(
        "E-mail Kamila",
        "Kamil by email",
        "własny adres Kamila: pisanie do niego mailem",
        "adres napisać mailem zlecenie address",
    ),
    "aplikacje": Ekran(
        "Aplikacje i poczta",
        "Apps and email",
        "podłączanie, wyłączanie i odłączanie aplikacji, skrzynki pocztowej i przeglądarki Kamila",
        "podłącz odłącz wyłącz gmail outlook skrzynka integracja mcp connect disconnect mailbox browser",
    ),
    "zgody": Ekran(
        "Na co Kamil ma zgodę",
        "What Kamil may do",
        "co Kamil robi bez pytania, cofanie zgód, dziennik tego, co wysłał",
        "uprawnienia pytanie zatwierdzanie permissions approvals",
    ),
    "dostep": Ekran(
        "Dostęp do Maca",
        "Mac access",
        "zgody systemu Mac: ekran, sterowanie, mikrofon, pliki, kalendarz, kontakty (tylko na Macu)",
        "nagrywanie dostępność permissions screen microphone",
    ),
    "hasla": Ekran(
        "Hasła Kamila", "Kamil’s passwords", "hasła, którymi Kamil loguje się na strony", "sejf login password vault"
    ),
    "zespol": Ekran("Zespół", "Team", "osoby w zespole i zaproszenia", "członkowie zaproś role members invite"),
    "udostepnione": Ekran(
        "Udostępnione zespołowi",
        "Shared with the team",
        "co Twój Kamil pokazuje Kamilom innych osób",
        "pliki foldery udostępnianie share",
    ),
    "dane": Ekran(
        "Dane i prywatność",
        "Data and privacy",
        "gdzie działa Kamil, kopia i pobranie danych",
        "eksport archiwum serwer przeniesienie export backup",
    ),
}
WIEDZA: dict[str, Ekran] = {
    "pamiec": Ekran("Pamięć", "Memory", "co Kamil zapamiętał: poprawianie i zapominanie", "zapomnij fakty forget"),
    "ustalenia": Ekran("Ustalenia", "Agreements", "kto co obiecał i na kiedy", "obietnice terminy promises"),
    "listy": Ekran("Listy", "Lists", "tabele, które prowadzi Kamil", "rejestr wiersze tables rows"),
    "instrukcje": Ekran(
        "Umiejętności", "Skills", "instrukcje krok po kroku, według których Kamil pracuje", "procedury procedures"
    ),
    "firma": Ekran(
        "Firma i cennik",
        "Company and prices",
        "dane do ofert i faktur, podpis, cennik",
        "nip logo ceny adres prices invoice signature",
    ),
    "wiedza": Ekran(
        "Źródła wiedzy",
        "Knowledge sources",
        "notatki, Notion i bazy danych, z których Kamil czyta",
        "obsidian confluence sql database notes",
    ),
}
WSZYSTKIE = [("ustawienia", e) for e in USTAWIENIA.values()] + [("wiedza", e) for e in WIEDZA.values()]

_PUSTE = frozenset(
    "gdzie jak jest moge mozna zmienic ustawic ustawienia ustawienie wlaczyc kamil kamila where how the".split()
)


def _slowa(t: str) -> set[str]:
    return {s for s in re.findall(r"\w+", bez_ogonkow(t).casefold()) if len(s) > 2}


def _pasuje(szukane: str, slowo: str) -> bool:
    """Odmiana nie przeszkadza: „hasłem” i „hasła”, „motywu” i „motyw” mają ten sam początek."""
    n = max(3, min(len(szukane), len(slowo)) - 2)
    return szukane[:n] == slowo[:n] and abs(len(szukane) - len(slowo)) <= 4


def _ocena(szukane: set[str], e: Ekran) -> int:
    nazwa, reszta = _slowa(f"{e.pl} {e.en}"), _slowa(f"{e.co} {e.slowa}")
    return sum(3 if any(_pasuje(s, x) for x in nazwa) else any(_pasuje(s, x) for x in reszta) for s in szukane - _PUSTE)


def znajdz(czego: str) -> list[tuple[str, Ekran]]:
    """Najlepiej pasujące ekrany, najwyżej kilka; pusto, gdy żadne słowo nic nie mówi."""
    szukane = _slowa(czego)
    oceny = [(_ocena(szukane, e), k, e) for k, e in WSZYSTKIE]
    najlepsza = max(o for o, _, _ in oceny)
    if not najlepsza:
        return []
    dobre = sorted((x for x in oceny if x[0] * 2 > najlepsza), key=lambda x: -x[0])
    return [(k, e) for _, k, e in dobre[:NAJWYZEJ]]


def droga(korzen: str, e: Ekran, en: bool = False) -> str:
    return f"{KORZEN[korzen][en]} › {e.en if en else e.pl}"


def _wiersz(korzen: str, e: Ekran) -> str:
    return f"- {droga(korzen, e)} (po angielsku: {droga(korzen, e, True)}): {e.co}"


def _wykonaj(p: Praca, a: dict) -> str:
    trafione = znajdz(a["czego"])
    wstep = "Pasuje:" if trafione else "Żaden ekran nie pasuje wprost. Wszystkie, jakie są:"
    return "\n".join(
        [
            wstep,
            *(_wiersz(k, e) for k, e in trafione or WSZYSTKIE),
            tu(
                "Podaj w odpowiedzi jedną drogę, dokładnie tak zapisaną, w języku osoby. W aplikacji OpenKamil na komputerze "
                "pod odpowiedzią sam pojawi się przycisk, który otwiera ten ekran; w komunikatorze i na telefonie człowiek "
                "idzie tą drogą w aplikacji na komputerze. Jeśli możesz zrobić to za niego swoim narzędziem, zaproponuj to."
            ),
        ]
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            tu(
                "Znajduje ekran aplikacji OpenKamil, na którym człowiek sam coś zobaczy albo przestawi: motyw, hasła, zgody, "
                "zespół, podłączone konta, kopia danych. Użyj, zanim napiszesz, gdzie kliknąć: nazwy ekranów bierz stąd, "
                "nie z pamięci."
            ),
            {
                "czego": (
                    "string",
                    True,
                    "czego człowiek szuka, kilka słów, np. „ciemny motyw” albo „odłączyć skrzynkę”",
                )
            },
            _wykonaj,
            w_katalogu=True,
            czyta=True,
        )
    ]
