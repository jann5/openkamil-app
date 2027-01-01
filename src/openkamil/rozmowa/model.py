"""Rozmowa niezależna od komunikatora. Slack i Teams tłumaczą swoje zdarzenia na te typy."""

from collections.abc import Callable
from dataclasses import astuple, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from openkamil.rozmowa import przytoczone


class Rodzaj(StrEnum):
    """Co się stało w rozmowie. Dziennik wątku tylko dopisuje, niczego nie nadpisuje."""

    WIADOMOSC = "wiadomosc"
    EDYCJA = "edycja"
    USUNIECIE = "usuniecie"
    REAKCJA_DODANA = "reakcja_dodana"
    REAKCJA_USUNIETA = "reakcja_usunieta"


@dataclass(frozen=True)
class Miejsce:
    """Wątek w komunikatorze: `rozmowa` to kanał albo rozmowa prywatna, `watek` to pierwsza wiadomość wątku."""

    kanal: str  # "slack" albo "teams"
    zespol: str  # Slack: team_id, Teams: tenant
    rozmowa: str
    watek: str


@dataclass(frozen=True)
class Nadawca:
    """Specjalista, który przygotował odpowiedź (specjalisci.py). Komunikator, który to umie, pokazuje jego nazwę i ikonę
    przy wiadomości; w pozostałych nazwa stoi w treści."""

    nazwa: str
    ikona: str = ""  # klucz z ikony_specjalistow.IKONY
    tylko_w: str | None = None  # prywatny: jedyna rozmowa, w której wolno pokazać jego nazwę; None: zna go cały zespół


@dataclass(frozen=True)
class Jako(Miejsce):
    """Miejsce razem z nadawcą, tylko na czas wysłania. Nie zapisujemy go: przy zleceniach i kartach zostaje Miejsce."""

    nadawca: Nadawca | None = None


def jako(m: Miejsce, nadawca: Nadawca | None) -> Miejsce:
    return m if nadawca is None else Jako(*astuple(m)[:4], nadawca)


@dataclass(frozen=True)
class Nagranie:
    """Dźwięk w wiadomości do Kamila (glosowki.py)."""

    nazwa: str
    rozmiar: int = 0  # w bajtach; 0: komunikator go nie podał
    glosowka: bool = False  # nagrana w komunikatorze przez autora wiadomości: to jego słowa, nie wysłany plik


@dataclass(frozen=True)
class Zdarzenie:
    """Jedno zdarzenie z komunikatora, już przetłumaczone."""

    kanal: str
    zespol: str
    rozmowa: str
    watek: str | None  # przy reakcji i usunięciu bywa nieznany; dziennik dopasuje go po wiadomości
    rodzaj: Rodzaj
    wiadomosc: str  # identyfikator wiadomości, której dotyczy zdarzenie
    autor: str | None = None
    tekst: str | None = None
    reakcja: str | None = None
    # Tylko dla nowych wiadomości:
    pliki: tuple[str, ...] = ()  # nazwy plików dołączonych do wiadomości
    prywatna: bool = False  # rozmowa jeden na jeden z Kamilem
    wzmianka: bool = False  # ktoś oznaczył Kamila
    od_kamila: bool = False
    od_bota: bool = False  # inny bot albo integracja
    zamknieta: bool = False  # kanał prywatny albo rozmowa kilku osób: nie cały zespół ją widzi
    # Wiadomość czekała, bo komputer z Kamilem był wyłączony: od kiedy (sekundy epoki). None: przyszła na czas.
    spoznione_od: float | None = None
    nagrania: tuple[Nagranie, ...] = ()  # głosówki i pliki dźwiękowe z tej wiadomości
    nota: str | None = None  # co program wie o tej prośbie, dla Kamila (`Zlecenie.nota`)

    @property
    def miejsce(self) -> Miejsce | None:
        if self.watek is None:
            return None
        return Miejsce(self.kanal, self.zespol, self.rozmowa, self.watek)


@dataclass(frozen=True)
class Zlecenie:
    """To, co dostaje wykonawca: kto prosi, gdzie odpisać i co jest w wątku."""

    miejsce: Miejsce
    zlecajacy: str
    tekst: str
    historia: list["Wpis"]
    prywatna: bool
    zalaczniki: Path | None = None  # katalog z plikami z wątku, pobranymi przed zleceniem (Kamil czyta je narzędziem)
    # Tło sprzed tego wątku: ostatnie wiadomości na kanale albo wcześniejsza rozmowa prywatna (od najstarszej).
    tlo: tuple["Wpis", ...] = ()
    uwagi: tuple[str, ...] = ()  # pliki z wątku, których nie udało się otworzyć; idą pod odpowiedzią
    # Zlecenie czeka w kolejce konta AI: rdzeń rozmowy dostaje jego miejsce (1 = następne) i daje znać w wątku.
    w_kolejce: Callable[[int], None] | None = field(default=None, compare=False, repr=False)
    # Krótka wiadomość o postępie do wątku w trakcie pracy (narzędzie postep), bez kończenia zlecenia.
    postep: Callable[[str], None] | None = field(default=None, compare=False, repr=False)
    # Praca naprawdę rusza (po kolejce konta AI): od tej chwili liczy się czas w wiadomości „Kamil pracuje…”.
    zaczynam: Callable[[], None] | None = field(default=None, compare=False, repr=False)
    # Po odpowiedziach na pytania: sesja programu dostawcy, w której Kamil pracuje dalej (pytania.Wznowienie).
    wznowienie: object | None = field(default=None, compare=False, repr=False)
    zamknieta: bool = False  # zamknięta rozmowa: wiedza z niej tylko dla osób, które w niej są
    # Informacja od OpenKamila dla modelu (np. zlecenie podjęte ponownie po restarcie). To nie są słowa osoby:
    # nie liczy się do zgody wprost.
    nota: str | None = None
    # „Zatrzymaj” i dopiski w trakcie (sterowanie.Sterowanie); daje je kolejka zleceń.
    sterowanie: object | None = field(default=None, compare=False, repr=False)
    # Koniec zadania w tle uruchomionego w tym zleceniu: (polecenie dla Kamila, gotowe pliki, katalog z wyjściem).
    # Rdzeń rozmowy wznawia wtedy pracę w tym samym wątku.
    w_tle: Callable[[str, tuple[Path, ...], Path], None] | None = field(default=None, compare=False, repr=False)
    gotowe: tuple[Path, ...] = ()  # pliki gotowe przed zleceniem (z zadania w tle): Kamil wybiera, co z nich wysłać
    # Dopisek „odpowiedź spóźniona” (komputer był wyłączony): rdzeń rozmowy stawia go na początku odpowiedzi.
    spoznienie: str | None = None
    # Zlecenie zgłosiła inna osoba, a właściciel konta zatwierdził je kartą (zespol_prosby.py): to jej identyfikator.
    # Zlecającym jest wtedy właściciel, ale jej słowa nie są jego zgodą na wysyłkę, usunięcie ani płatność.
    od_innej: str | None = None
    # `tekst` napisał OpenKamil, a nie osoba (np. „Zrób notatkę z nagrania…”): nie liczy się do zgody wprost.
    tekst_programu: bool = False
    # Co z `tekst` napisał sam człowiek, gdy resztę złożył OpenKamil („Popraw” z poprzednim szkicem, odpowiedzi z karty
    # pytań, „Gotowe”). None: `tekst` to jego wiadomość. Zgoda wprost powstaje tylko z tych słów.
    slowa: str | None = None
    # Numer zlecenia wspólny dla jego prób i dalszych ciągów (po karcie, po pytaniach): powtorki.py. Daje go kolejka.
    ciag: str | None = None
    nagrania: tuple[Nagranie, ...] = ()  # dźwięk z tej wiadomości: Kamil słucha go, zanim zacznie (glosowki.py)
    przyjeto: float | None = None  # kiedy przyszła wiadomość osoby (None: zadanie bez nowej wiadomości)
    sam: bool = False  # ruszyło samo (termin, czekanie): nikt teraz nie czeka, więc o kolejce nie mówimy

    @property
    def wlasne(self) -> str:
        """Tylko to, co w tym zleceniu napisał człowiek; bez szkiców Kamila, kart, zdań OpenKamila i cudzej treści,
        którą tylko przekazał."""
        if self.tekst_programu:
            return ""
        return przytoczone.bez(self.tekst if self.slowa is None else self.slowa)


AKCJA_DOKONCZ = "dokoncz"  # akcja przycisku: wznów przerwane zlecenie (wartość to numer w kolejce)
AKCJA_PANEL = "panel"  # akcja przycisku: pokaż panel w aplikacji (wartość to numer panelu, panele_rozmowa.py)
AKCJA_NAPRAW = "napraw"  # akcja przycisku: połącz ponownie to, co się rozłączyło (wartość to cel z naprawy.py)
AKCJA_PROJEKT = (
    "projekt"  # akcja przycisku: otwórz stronę zrobioną przez Kamila na komputerze właściciela (wartość: id)
)


@dataclass(frozen=True)
class Przycisk:
    """Przycisk pod odpowiedzią Kamila: otwiera stronę (`adres`) albo wykonuje akcję w Kamilu (`akcja` z `wartosc`,
    np. „dokoncz” z numerem zlecenia). Komunikator bez przycisków akcji pokazuje samą treść odpowiedzi."""

    etykieta: str
    adres: str = ""
    akcja: str = ""
    wartosc: str = ""


@dataclass(frozen=True)
class Odpowiedz:
    """Odpowiedź wykonawcy z przyciskiem, szkicami do zgody albo plikami. Zwykła odpowiedź to sam tekst (str)."""

    tekst: str
    przycisk: Przycisk | None = None
    szkice: tuple[int, ...] = ()  # szkice do zgody (szkice.py): pod odpowiedzią karta Zatwierdź / Odrzuć / Popraw
    pliki: tuple[Path, ...] = ()  # pliki wskazane przez Kamila: idą do wątku razem z tekstem
    prosby: tuple[str, ...] = ()  # prośby o pomoc człowieka (uwaga.py): pod odpowiedzią karta „Wymaga uwagi”
    pytania: tuple[str, ...] = ()  # pytania do człowieka (pytania.py): pod odpowiedzią karta, pytanie po pytaniu
    nadawca: Nadawca | None = None  # jeden specjalista zrobił całość; jego nazwa jest też w `tekst`


@dataclass(frozen=True)
class Kontekst:
    """Rozmowa wokół zlecenia prosto z komunikatora (nie z dziennika Kamila).

    `watek`: wszystkie wiadomości wątku, także te sprzed oznaczenia Kamila; `tlo`: ostatnie wiadomości kanału przed
    wątkiem. Kolejność od najstarszej."""

    watek: tuple["Wpis", ...] = ()
    tlo: tuple["Wpis", ...] = ()


@dataclass
class Wpis:
    """Wiadomość w obecnym stanie wątku, złożona z dziennika (po edycjach, usunięciach i reakcjach)."""

    wiadomosc: str
    autor: str | None
    tekst: str
    od_kamila: bool = False
    edytowana: bool = False
    usunieta: bool = False
    reakcje: dict[str, set[str]] = field(default_factory=dict)  # reakcja -> kto
    link: str = ""  # adres wiadomości w komunikatorze, gdy umie go podać
    po_odpowiedzi: bool = False  # zmieniona albo usunięta już po tym, jak Kamil coś w tym wątku odpisał


class Kanal(Protocol):
    """Co rdzeń rozmowy potrzebuje od komunikatora. Slack i Teams mają własne wykonania."""

    nazwa: str

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        """Pokaż albo zdejmij znak „pracuję” (w Slacku ⏳ na wiadomości zlecającej)."""

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        """Odpisz w wątku; z wzmianką osoby, gdy podana, i z przyciskiem, gdy podany. Zwraca identyfikator
        wysłanej wiadomości."""

    def napisz(self, rozmowa: str, tekst: str) -> str | None:
        """Nowa wiadomość poza wątkiem (np. powitanie w rozmowie prywatnej). Slack, Teams, Telegram i Discord przyjmują
        też `przycisk`, jak `odpisz`."""
