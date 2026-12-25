"""Czego brakuje, żeby działanie wyszło: jedno miejsce dla Kamila i dla człowieka.

Skrzynka, baza, Notion, folder na Macu albo przeglądarka bywają niepodłączone. Kamil czyta o tym w narzedzia_szukaj i
tłumaczy, co kliknąć, a człowiek widzi to samo na karcie zgody, w telefonie i w prośbie o pomoc: jedno zdanie, co jest
nie tak, i jeden następny krok. Oba teksty powstają z tych samych dwóch zdań (`Brak`), więc nie mówią różnych rzeczy.

Karta, której działanie na pewno się nie zaczęło (`BladPamieci.nie_ruszylo`), nie przepada: wraca do czekających i po
podłączeniu wystarczy kliknąć jeszcze raz. Gdy nie wiadomo, czy coś wyszło, tej drogi nie ma: najpierw sprawdzenie.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from openkamil.config import ustawienia
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, wynik_po_angielsku, z_bledu, z_przekladem
from openkamil.zdania_serwera import ZRZUT_EKRANU, na_serwerze, tu

NIC = dwa("Jeszcze nic nie zrobiłem.")
POTEM = dwa("Potem zatwierdź jeszcze raz: ta karta dalej czeka.")
ZA_CHWILE = dwa("Ta karta dalej czeka: zatwierdź ją jeszcze raz za kilka minut.")
TYLKO_WLASCICIEL = dwa("Może to włączyć tylko właściciel Kamila: poproś o to.")


@dataclass(frozen=True)
class Brak:
    """`fakt`: czego nie ma. `krok`: co kliknąć, z nazwą ekranu taką jak w menu aplikacji."""

    fakt: Dwujezyczny
    krok: Dwujezyczny
    serwer: Brak | None = None  # to samo na serwerze jednej osoby, gdzie nie ma okna aplikacji ani Maca

    def tu(self) -> Brak:
        """Wersja na miejsce, w którym Kamil teraz działa."""
        return self.serwer if self.serwer is not None and ustawienia().serwer_osoby else self

    @property
    def dla_modelu(self) -> str:
        b = self.tu()
        return f"{b.fakt} Jak włączyć (robi to człowiek): {b.krok}"

    def dla_czlowieka(self, wlasciciel: bool = True) -> Dwujezyczny:
        b = self.tu()
        return polacz(b.fakt, b.krok if wlasciciel else TYLKO_WLASCICIEL, sep=" ")


_URUCHOM = dwa(tu("Uruchom aplikację OpenKamil na swoim komputerze."))
_WINDOWS = sys.platform == "win32"
FOLDERY = Brak(
    dwa(tu("Foldery na komputerze nie są udostępnione Kamilowi."))
    if _WINDOWS
    else dwa(tu("Foldery na Macu nie są udostępnione Kamilowi.")),
    dwa(
        tu(
            "Kliknij ikonę OpenKamil w zasobniku obok zegara › Pliki na komputerze › „Folder domowy i podfoldery” "
            "(albo „Dodaj foldery…” i wybierz folder)."
        )
    )
    if _WINDOWS
    else dwa(
        tu(
            "Kliknij ikonę OpenKamil na górnym pasku Maca › Pliki na Macu › „Folder domowy i podfoldery” (albo „Dodaj "
            "foldery…” i wybierz folder)."
        )
    ),
)

_POCZTA_NA_SERWERZE = dwa(
    "Otwórz OpenKamil w przeglądarce albo w telefonie, potem Ustawienia › Aplikacje i poczta, i podłącz skrzynkę."
)
POCZTA = Brak(
    dwa("Nie ma podłączonej skrzynki."),
    dwa(tu("Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i podłącz skrzynkę.")),
    Brak(dwa("Nie ma podłączonej skrzynki."), _POCZTA_NA_SERWERZE),
)

_INNA = dwa("Skrzynka z tej karty nie jest już podłączona.")
INNA_SKRZYNKA = Brak(_INNA, POCZTA.krok, Brak(_INNA, _POCZTA_NA_SERWERZE))

BAZA = Brak(
    dwa("Nie ma podłączonej bazy danych."),
    dwa(tu("Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i dodaj bazę. Dane logowania wpisuje się tylko tam.")),
)
INNA_BAZA = Brak(dwa("Baza z tej karty nie jest już podłączona."), BAZA.krok)

# Według modułu warunku `wlaczone` narzędzia: jedno miejsce zamiast tekstu przy każdym narzędziu.
BRAKI = {
    "openkamil.poczta.narzedzia_poczty": POCZTA,
    "openkamil.wiedza.uslugi": Brak(
        dwa("Notion ani Confluence nie są podłączone."),
        dwa(tu("Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i połącz konto.")),
    ),
    "openkamil.wiedza.obsidian": Brak(
        dwa("Sejf Obsidian nie jest podłączony."),
        dwa(tu("Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i wskaż folder sejfu.")),
    ),
    "openkamil.bazy.narzedzia_baz": BAZA,
    "openkamil.kalendarz_adres": Brak(  # tylko tam, gdzie Kamil widzi ekran Maca, więc niczego nie trzeba podłączać
        dwa("Na tym Macu Kamil zagląda do programu Kalendarz."),
        dwa("Nic nie trzeba podłączać. Poproś Kamila, żeby sprawdził wydarzenia w Kalendarzu."),
    ),
    "openkamil.dysk": FOLDERY,
    "openkamil.przegladarka.narzedzia_przegladarki": Brak(
        dwa(tu("Przeglądarka Kamila działa tylko w aplikacji OpenKamil na komputerze właściciela.")),
        _URUCHOM,
        Brak(
            dwa("Przeglądarka Kamila jest na tym serwerze wyłączona."),
            dwa("Napisz do pomocy OpenKamil, żeby ją włączyć."),
        ),
    ),
    "openkamil.komputer": Brak(
        dwa(tu("Programy i polecenia Kamila działają tylko w aplikacji OpenKamil na komputerze właściciela.")), _URUCHOM
    ),
    "openkamil.komputer_zgoda": Brak(
        dwa(
            tu(
                "Program za jednorazową zgodą właściciela Kamil uruchamia tylko w aplikacji OpenKamil na komputerze z Windowsem."
            )
        ),
        _URUCHOM,
    ),
    "openkamil.ekran.narzedzia_ekranu": Brak(
        dwa(tu("Ekran komputera Kamil widzi tylko przez aplikację OpenKamil na komputerze właściciela.")),
        dwa(ZRZUT_EKRANU[0]) if na_serwerze() else _URUCHOM,
    ),
    "openkamil.ekran.windows_apki": Brak(
        dwa(tu("Programy na Windowsie Kamil obsługuje tylko przez aplikację OpenKamil na komputerze właściciela.")),
        dwa(ZRZUT_EKRANU[0]) if na_serwerze() else _URUCHOM,
    ),
    "openkamil.zrodla": Brak(
        dwa(tu("Strony otwiera tylko Kamil w aplikacji OpenKamil na komputerze właściciela.")), _URUCHOM
    ),
    "openkamil.kamile": Brak(
        dwa("Kamile innych osób z firmy łączą się przez Slacka, a Slack nie jest teraz połączony."),
        dwa(tu("Otwórz w aplikacji OpenKamil Ustawienia › Komunikatory i połącz {}."), "Slack"),
    ),
}


def uslugi(nazwa: str, wygaslo: bool = False) -> Brak:
    """Notion albo Confluence: niepołączone albo połączenie wygasło."""
    return Brak(
        dwa("Połączenie z {} wygasło.", nazwa) if wygaslo else dwa("Brak połączenia z {}.", nazwa),
        dwa(tu("Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i połącz {}."), nazwa),
    )


def logowania(nazwa: str, klucz: bool = False) -> Brak:
    """Aplikacja z listy, która czeka na zalogowanie albo na klucz."""
    if klucz:
        krok = dwa(tu("Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i przy {} wpisz klucz."), nazwa)
        return Brak(dwa("{} czeka na klucz.", nazwa), krok)
    krok = dwa(
        tu("Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i przy {} zaloguj się jeszcze raz."), nazwa
    )
    return Brak(dwa("{} czeka na zalogowanie.", nazwa), krok)


def bazy(fakt: Dwujezyczny) -> Brak:
    return Brak(fakt, dwa(tu("Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i popraw dane tej bazy.")))


def modulu(modul: str) -> Brak | None:
    return BRAKI.get(modul)


SLACK_KTO = Brak(
    dwa("Slack działa, ale Kamil nie wie jeszcze, które konto jest tam Twoje."),
    dwa(
        tu(
            "Otwórz w aplikacji OpenKamil Ustawienia › Zespół i kliknij „To ja” przy swoim nazwisku. Jeśli nie ma Cię na "
            "liście, najpierw napisz cokolwiek do Kamila w Slacku."
        )
    ),
)


def komunikatora(nazwa: str) -> Brak:
    from openkamil.kanaly import tozsamosc

    if nazwa == tozsamosc.NAZWY["slack"] and tozsamosc.slack_nie_wie_kto():
        return SLACK_KTO
    return Brak(
        dwa("{} nie jest teraz połączony z Kamilem.", nazwa),
        dwa(tu("Otwórz w aplikacji OpenKamil Ustawienia › Komunikatory i połącz {}."), nazwa),
    )


def aplikacji(narzedzie: str) -> Brak | None:
    """Narzędzie podłączonej aplikacji, której już nie ma na liście albo której logowanie wygasło."""
    from openkamil.aplikacje import narzedzia_aplikacji, rdzen

    id_, jest, _ = narzedzie.partition(narzedzia_aplikacji.SEP)
    if not jest:
        return None
    r = rdzen.rekord(id_)
    if r is not None and rdzen.gotowa(r):  # aplikacja działa, tylko tego działania już w niej nie ma
        return None
    nazwa = str((r or {}).get("nazwa") or "")
    return Brak(
        dwa("Aplikacja {} nie jest teraz połączona z Kamilem.", nazwa)
        if nazwa
        else dwa("Potrzebna do tego aplikacja nie jest już połączona z Kamilem."),
        dwa(tu("Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i połącz ją jeszcze raz.")),
    )


def karta_czeka(e: Exception, wlasciciel: bool = True) -> Dwujezyczny | None:
    """Co przeczyta człowiek, gdy karta wraca do czekających; None, gdy działanie mogło się zacząć."""
    if not getattr(e, "nie_ruszylo", False):
        return None
    if (brak := getattr(e, "brak", None)) is not None:
        return polacz(NIC, brak.dla_czlowieka(wlasciciel), POTEM, sep=" ")
    stan = getattr(e, "stan", None)
    powod = z_przekladem(stan, wynik_po_angielsku(stan)) if isinstance(stan, str) else z_bledu(e)
    return polacz(NIC, powod, ZA_CHWILE if getattr(e, "krok", "") == "poczekaj" else POTEM, sep=" ")
