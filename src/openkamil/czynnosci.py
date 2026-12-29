"""Co Kamil robi w tej chwili, jednym zdaniem dla człowieka: „Szukam w sieci: ceny paneli”, „Otwieram stronę: allegro.pl”.

Zdania z narzędzia `postep` pisze model, więc bywa, że przez kilka minut nie ma żadnego. To zdanie bierze się z
narzędzia, którego Kamil właśnie używa, u każdego dostawcy AI tak samo. Nasze narzędzia zgłasza `narzedzia._uruchom`,
wbudowane w program AI (wyszukiwanie w sieci) `wykonawca._przebieg`. Dalej idzie przez `Sterowanie.czynnosc` do okna
aplikacji, telefonu i wiadomości „Kamil pracuje…”.

Człowiek widzi swoje sprawy, nie nazwy narzędzi. Do zdania trafia najwyżej jeden argument, wybrany w tabeli: nigdy hasło,
kod, wpisywany tekst, polecenie ani zapytanie do bazy, a z adresu strony tylko domena. Narzędzie spoza tabeli dostaje
zdanie swojej grupy (początek nazwy), a zupełnie nieznane: żadne.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlsplit

from openkamil import sciezki

log = logging.getLogger(__name__)
MAX_SZCZEGOLU = 70


@dataclass(frozen=True)
class Czynnosc:
    pl: str
    en: str
    szczegol: str = ""  # czego dotyczy: plik, strona, szukane słowa. Na kanale z innymi osobami go nie pokazujemy.
    czesci: tuple[int, int] | None = None  # (gotowe, wszystkie), gdy zlecenie idzie w częściach (pomocnicy_stan.py)

    def tekst(self, jezyk: str = "pl", *, szczegol: bool = True) -> str:
        zdanie = self.en if jezyk == "en" else self.pl
        if self.czesci:
            gotowe, razem = self.czesci
            zdanie += f" ({gotowe} of {razem} parts done)" if jezyk == "en" else f" (gotowe {gotowe} z {razem} części)"
        return f"{zdanie}: {self.szczegol}" if szczegol and self.szczegol else zdanie

    def zapis(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


Zdanie = tuple[str, str, tuple[str, ...]]  # po polsku, po angielsku, argumenty do szczegółu (pierwszy niepusty)


def _z(pl: str, en: str, *argumenty: str) -> Zdanie:
    return pl, en, argumenty


_PAMIEC = _z("Sprawdzam, co pamiętam", "Checking what I remember")
_ZAPAMIETUJE = _z("Zapamiętuję", "Making a note")
_TABELA = _z("Pracuję nad tabelą", "Working on a table", "nazwa")
_DOKUMENT = _z("Piszę dokument", "Writing a document", "nazwa")
_CZEKAM = _z("Czekam na Twój krok w przeglądarce", "Waiting for your step in the browser")
_STRONA = _z("Czytam stronę", "Reading a page")
_LOGUJE = _z("Loguję się na stronie", "Signing in to a site")
_KOMPUTER = _z("Pracuję w programie na komputerze", "Working in an app on the computer")
_KONTRAHENT = _z("Sprawdzam historię klienta", "Checking the client’s history", "nazwa")

NARZEDZIA: dict[str, Zdanie] = {
    # pamięć i umiejętności
    "pamiec_szukaj": _z("Sprawdzam, co pamiętam", "Checking what I remember", "zapytanie"),
    "pamiec_o": _z("Sprawdzam, co pamiętam", "Checking what I remember", "nazwa"),
    "pamiec_zapisz": _ZAPAMIETUJE,
    "pamiec_lekcja": _ZAPAMIETUJE,
    "pamiec_zmien": _ZAPAMIETUJE,
    "pamiec_encja": _ZAPAMIETUJE,
    "pamiec_zrobione": _ZAPAMIETUJE,
    "procedura_czytaj": _z("Sprawdzam, jak to robicie", "Checking how you do this", "nazwa"),
    "procedura_zapisz": _z("Zapisuję umiejętność", "Saving a skill", "nazwa"),
    "procedura_zaproponuj": _z("Kończę zlecenie", "Finishing up"),
    "firma_profil": _z("Zaglądam do danych firmy", "Looking at your company details", "zapytanie"),
    "cennik_importuj": _z("Czytam cennik", "Reading the price list", "plik"),
    "klient_sprawdz": _KONTRAHENT,
    # rozmowy i zespół
    "nieobecnosc_sprawdz": _z("Sprawdzam, co się działo", "Checking what happened"),
    "spotkanie_przygotuj": _z("Przygotowuję Cię na spotkanie", "Preparing you for the meeting", "szukaj"),
    "nowa_osoba_sprawdz": _z("Zbieram, od czego zacząć", "Gathering where to start"),
    "nowa_osoba_wyslij": _z("Przygotowuję wiadomość", "Preparing a message"),
    "zastepstwo_sprawy": _z("Zbieram otwarte sprawy", "Gathering open matters"),
    "zastepstwo_przekaz": _z("Przygotowuję przekazanie spraw", "Preparing the handover"),
    "slack_napisz": _z("Przygotowuję wiadomość", "Preparing a message"),
    "teams_napisz": _z("Przygotowuję wiadomość", "Preparing a message"),
    "telegram_napisz": _z("Przygotowuję wiadomość", "Preparing a message"),
    "discord_napisz": _z("Przygotowuję wiadomość", "Preparing a message"),
    "rozmowa_szukaj": _z("Szukam w rozmowach", "Searching conversations", "czego"),
    "historia_pracy": _z("Sprawdzam, co zrobiłem", "Checking what I did"),
    "zuzycie_ai": _z("Sprawdzam limity AI", "Checking the AI limits"),
    "osobne_zlecenie": _z("Zakładam osobne zlecenie", "Starting a separate task", "nazwa"),
    "lista_zlecen": _z("Zajmuję się listą zleceń", "Working on the task list"),
    "slack_szukaj": _z("Szukam w Slacku", "Searching Slack", "czego"),
    "slack_zareaguj": _z("Dodaję reakcję", "Adding a reaction", "emotka"),
    "rozmowa_cala": _z("Czytam całą rozmowę", "Reading the whole conversation"),
    "zgoda_cofnij": _z("Cofam zgodę", "Withdrawing the permission"),
    "polecenie_zgoda": _z("Pytam o zgodę", "Asking for approval"),
    "miejsce_zgoda": _z("Pytam o zgodę", "Asking for approval"),
    "zgoda_zapisz": _z("Zapisuję, o co pytać", "Noting what to ask about"),
    "ustawienia_kamila": _z("Sprawdzam ustawienia", "Checking the settings"),
    "pliki_foldery": _z("Układam pliki w foldery", "Sorting files into folders"),
    "propozycje_lista": _z("Sprawdzam swoje propozycje", "Checking my suggestions"),
    "ustawienia_gdzie": _z("Szukam właściwego ekranu", "Finding the right screen"),
    "rutyna_co_w_wyniku": _z("Sprawdzam, co jest w wyniku", "Checking what is in the result"),
    "ustalenia_z_rozmowy": _z("Zbieram ustalenia", "Collecting the decisions"),
    "zespol_szukaj": _z("Szukam u zespołu", "Searching with the team", "czego"),
    "zespol_popros": _z("Proszę osobę z zespołu", "Asking a teammate", "osoba"),
    "pula_szukaj": _z("Szukam u zespołu", "Searching with the team", "czego"),
    "wolna_pora": _z("Szukam wolnego terminu", "Looking for a free slot"),
    # pliki i dokumenty
    "plik_czytaj": _z("Czytam plik", "Reading a file", "nazwa", "nazwy"),
    "plik_podglad": _z("Sprawdzam, jak wygląda plik", "Checking how the file looks", "nazwa"),
    "plik_zmien": _z("Poprawiam plik", "Editing a file", "nazwa"),
    "plik_wyslij": _z("Wybieram pliki do odpowiedzi", "Choosing files to attach", "plik", "pliki"),
    "zrodla_sprawdz": _z("Sprawdzam źródła", "Checking the sources"),
    "xlsx_utworz": _z("Robię arkusz", "Building a spreadsheet", "nazwa"),
    "tabele_do_excela": _z("Przenoszę tabelę do Excela", "Moving a table into Excel", "pliki"),
    "arkusz_czytaj": _z("Czytam arkusz", "Reading a spreadsheet", "sciezka"),
    "pdf_oferta": _z("Piszę ofertę", "Writing an offer", "nazwa"),
    "pdf_dokument": _DOKUMENT,
    "docx_dokument": _DOKUMENT,
    "seria_dokumentow": _z("Przygotowuję serię dokumentów", "Preparing a set of documents"),
    "pdf_strony": _z("Przygotowuję PDF", "Preparing a PDF", "nazwa", "pliki"),
    "pdf_zamaz": _z("Zamazuję dane w pliku", "Redacting a file", "nazwa"),
    "zdjecia_zmien": _z("Obrabiam zdjęcia", "Editing photos"),
    "etykiety_utworz": _z("Robię etykiety", "Making labels", "nazwa"),
    "listy_porownaj": _z("Porównuję listy", "Comparing lists", "nowa"),
    "dokumenty_porownaj": _z("Porównuję dokumenty", "Comparing documents", "nowy"),
    "waluty_przelicz": _z("Przeliczam waluty", "Converting currencies"),
    "wplaty_rozlicz": _z("Rozliczam wpłaty", "Matching payments"),
    "wykres_utworz": _z("Robię wykres", "Making a chart", "tytul"),
    "prezentacja_utworz": _z("Robię prezentację", "Building a presentation", "nazwa"),
    "film_scena": _z("Nagrywam film", "Recording a video", "nazwa"),
    "film_kadry": _z("Oglądam klatki filmu", "Checking video frames", "strona"),
    "film_zloz": _z("Składam film", "Making a video", "nazwa"),
    "lektor_nagraj": _z("Nagrywam lektora", "Recording a voiceover", "nazwa"),
    "film_obejrzyj": _z("Oglądam film", "Watching a video", "film"),
    "grafika_utworz": _z("Tworzę grafikę", "Creating an image", "nazwa"),
    "dysk_lista": _z("Przeglądam foldery", "Looking through folders", "szukaj", "folder"),
    "dysk_otworz": _z("Otwieram plik", "Opening a file", "plik"),
    "dysk_zmien": _z("Porządkuję pliki", "Organising files", "plik"),
    # komputer
    "kod_uruchom": _z("Liczę", "Doing the calculations"),
    "kod_zmien": _z("Piszę kod", "Writing code", "plik"),
    "kod_szukaj": _z("Czytam kod", "Reading code", "szukaj", "plik", "folder"),
    "projekt_uruchom": _z("Uruchamiam kopię do prób", "Starting a test copy", "tytul", "nazwa"),
    "projekt_cofnij": _z("Wracam do wcześniejszej wersji", "Going back to an earlier version", "nazwa"),
    "projekt_wpisy": _z("Sprawdzam wpisy ze strony", "Checking entries from the site", "nazwa"),
    "projekt_stan": _z("Sprawdzam stronę, którą robię", "Checking the site I am building", "nazwa"),
    "projekt_zatrzymaj": _z("Zatrzymuję program strony", "Stopping the site's program", "nazwa"),
    "zrobione_usun": _z("Porządkuję to, co zrobiłem", "Tidying up what I made"),
    "projekt_spakuj": _z("Pakuję i sprawdzam program", "Packing and testing the app", "nazwa"),
    "projekt_pokaz": _z("Przygotowuję podgląd dla Ciebie", "Preparing a preview for you", "nazwa"),
    "drugi_komputer": _z("Pracuję na drugim komputerze", "Working on your other computer", "opis"),
    "komputer_bez_ochrony": _z("Pracuję w programie na komputerze", "Working in an app on the computer", "po_co"),
    "powloka_uruchom": _z("Pracuję na swoim komputerze", "Working on my computer", "opis"),
    "powloka_podglad": _z("Zaglądam do programu", "Checking on a program"),
    "powloka_napisz": _z("Odpowiadam programowi", "Answering a program"),
    "powloka_zatrzymaj": _z("Zatrzymuję program", "Stopping a program"),
    "ekran_otworz_program": _z("Otwieram program", "Opening an app", "nazwa"),
    "ekran_otworz": _z("Otwieram w programie", "Opening in an app", "sciezka"),
    "ekran_popros_o_zgode": _z("Czekam na Twoją zgodę na komputerze", "Waiting for your permission on the computer"),
    "ekran_okna": _z("Sprawdzam otwarte okna", "Checking the open windows", "aplikacja"),
    "ekran_okno": _z("Układam okna", "Arranging windows", "aplikacja"),
    "ekran_nagraj": _z("Nagrywam ekran", "Recording the screen", "aplikacja"),
    "mac_polecenie": _z("Pracuję w programie na komputerze", "Working in an app on the computer", "co"),
    "windows_polecenie": _z("Pracuję w programie na komputerze", "Working in an app on the computer", "co"),
    "kalendarz": _z("Zaglądam do kalendarza", "Checking the calendar", "szukaj"),
    "kalendarz_podlacz": _z("Podłączam kalendarz", "Connecting the calendar"),
    "kalendarz_odlacz": _z("Odłączam kalendarz", "Disconnecting the calendar"),
    "mac_kalendarz": _z("Zaglądam do kalendarza", "Checking the calendar", "szukaj"),
    "mac_kalendarz_zmien": _z("Zmieniam kalendarz", "Updating the calendar", "tytul"),
    "mac_kontakty": _z("Szukam w kontaktach", "Searching contacts", "szukaj"),
    "windows_kalendarz": _z("Zaglądam do kalendarza", "Checking the calendar", "szukaj"),
    "windows_kontakty": _z("Szukam w kontaktach", "Searching contacts", "szukaj"),
    # przeglądarka
    "przegladarka_otworz": _z("Otwieram stronę", "Opening a site", "adres"),
    "przegladarka_odczyt": _STRONA,
    "przegladarka_zrzut": _STRONA,
    "przegladarka_czekaj": _z("Czekam, aż strona skończy", "Waiting for the page to finish"),
    "przegladarka_kliknij": _z("Klikam na stronie", "Clicking on the page"),
    "przegladarka_kroki": _z("Wypełniam stronę", "Filling in the page"),
    "przegladarka_przeciagnij": _z("Przeciągam na stronie", "Dragging on the page"),
    "przegladarka_do_pdf": _z("Zapisuję stronę do PDF", "Saving the page as a PDF"),
    "przegladarka_widok": _z("Oglądam stronę na innym ekranie", "Checking the page on another screen"),
    "przegladarka_wpisz": _z("Wypełniam pola na stronie", "Filling in the page"),
    "przegladarka_klawisz": _z("Klikam na stronie", "Clicking on the page"),
    "przegladarka_przewin": _STRONA,
    "przegladarka_najedz": _STRONA,
    "przegladarka_historia": _STRONA,
    "przegladarka_zamknij_karte": _z("Zamykam kartę w przeglądarce", "Closing a browser tab"),
    "przegladarka_dolacz_plik": _z("Dołączam plik na stronie", "Attaching a file on the page", "plik"),
    "przegladarka_pobierz": _z("Pobieram plik ze strony", "Downloading a file from the page"),
    "przegladarka_pokaz_czlowiekowi": _CZEKAM,
    "przegladarka_czekaj_na_czlowieka": _CZEKAM,
    "przegladarka_zaloguj": _LOGUJE,
    "przegladarka_wpisz_haslo": _LOGUJE,
    "przegladarka_wpisz_kod": _LOGUJE,
    "przegladarka_zatwierdz_klik": _z("Przygotowuję krok do Twojej zgody", "Preparing a step for your approval"),
    # poczta
    "poczta_szukaj": _z("Szukam w poczcie", "Searching mail", "tekst", "temat", "od"),
    "poczta_przeglad": _z("Przeglądam pocztę", "Going through mail"),
    "poczta_podpis": _z("Ustawiam podpis pod mailami", "Setting your email signature"),
    "poczta_styl": _z("Sprawdzam, jak piszesz maile", "Checking how you write emails"),
    "poczta_czytaj": _z("Czytam mail", "Reading an email"),
    "poczta_zalacznik": _z("Otwieram załącznik z maila", "Opening an email attachment"),
    "poczta_wyslij": _z("Piszę mail", "Writing an email", "do"),
    "poczta_porzadkuj": _z("Porządkuję pocztę", "Organising mail"),
    "poczta_proba_reguly": _z("Sprawdzam, których maili by to dotyczyło", "Checking which emails this would match"),
    "szablon_wypelnij": _z("Wypełniam szablon", "Filling in a template", "szablon"),
    "szablon_zapisz": _z("Zapisuję szablon", "Saving a template", "nazwa"),
    "poczta_pokaz_wazny": _z("Pokazuję ważny mail", "Showing an important email", "od"),
    # bazy, notatki, aplikacje
    "baza_zapytanie": _z("Szukam w bazie danych", "Searching the database", "baza"),
    "baza_zmien": _z("Przygotowuję zmianę w bazie danych", "Preparing a database change", "baza"),
    "obsidian_szukaj": _z("Szukam w notatkach", "Searching notes", "zapytanie"),
    "obsidian_czytaj": _z("Czytam notatkę", "Reading a note", "notatka"),
    "obsidian_zapisz": _z("Piszę notatkę", "Writing a note", "notatka"),
    "obsidian_dopisz": _z("Dopisuję do notatki", "Adding to a note", "notatka"),
    "wiedza_czytaj": _z("Szukam w aplikacji", "Searching an app", "usluga"),
    "wiedza_zapytaj": _z("Szukam w wiedzy firmy", "Searching company knowledge", "pytanie"),
    "wiedza_zmien": _z("Przygotowuję zmianę w aplikacji", "Preparing a change in an app", "usluga"),
    "aplikacja_podlacz": _z("Podłączam aplikację", "Connecting an app", "nazwa"),
    "aplikacja_wlacz": _z("Włączam albo wyłączam aplikację", "Turning an app on or off", "aplikacja"),
    # stałe zadania i pomocnicy
    "rutyna_zaloz": _z("Ustawiam stałe zadanie", "Setting up a routine", "nazwa"),
    "przypomnienie_ustaw": _z("Ustawiam przypomnienie", "Setting a reminder"),
    "przypomnienia_zaproponuj": _z("Układam terminy przypomnień", "Working out reminder dates"),
    "czekaj_na_odpowiedz": _z("Ustawiam czekanie na odpowiedź", "Setting up a wait for a reply"),
    "zbierz_odpowiedzi": _z("Przygotowuję pytanie do osób", "Preparing a question for people"),
    "zbieranie_stan": _z("Sprawdzam, kto odpowiedział", "Checking who has answered"),
    "zbieranie_zakoncz": _z("Kończę zbieranie odpowiedzi", "Closing the collection"),
    "tablica_wystaw": _z("Przygotowuję tablicę", "Preparing the board"),
    "dane_policz": _z("Liczę na listach i plikach", "Working through lists and files"),
    "dane_zmien": _z("Zmieniam listy według reguły", "Updating lists by a rule"),
    "panel_zapisz": _z("Układam panel", "Building the panel"),
    "panel_czytaj": _z("Czytam panel", "Reading the panel"),
    "panel_cofnij": _z("Cofam zmianę na panelu", "Undoing the panel change"),
    "lista_przypominaj": _z("Przygotowuję przypomnienia", "Preparing reminders"),
    "tablica_stan": _z("Sprawdzam tablice", "Checking the boards"),
    "tablica_zamknij": _z("Kończę odświeżanie tablicy", "Stopping the board"),
    "slack_kanal": _z("Ustawiam kanał w Slacku", "Setting up the Slack channel"),
    "slack_kanal_pokaz": _z("Sprawdzam kanał w Slacku", "Checking the Slack channel"),
    "zadanie_przydziel": _z("Przydzielam zadania", "Assigning tasks"),
    "zadanie_stan": _z("Zmieniam stan zadania", "Updating the task"),
    "pomocnicy_zlec": _z("Dzielę pracę na części", "Splitting the work into parts"),
    "pomocnicy_dopisz": _z("Przekazuję zmianę częściom w toku", "Passing the change to the parts in progress"),
    "czesc_zapisz": _z("Zapisuję zebraną część", "Saving what I have so far"),
    "specjalista_oddaj": _z("Oddaję sprawę dalej", "Handing the case over", "komu"),
    "druga_opinia": _z("Proszę o drugą opinię", "Asking for a second opinion"),
}

# Początek nazwy -> zdanie dla narzędzi, których nie ma w tabeli (także dodanych później).
GRUPY: tuple[tuple[str, Zdanie], ...] = (
    ("przegladark", _z("Pracuję w przeglądarce", "Working in the browser")),
    ("ekran_", _KOMPUTER),
    ("mac_", _KOMPUTER),
    ("projekt_", _z("Pracuję nad stroną", "Working on the site")),
    ("kod_", _z("Pracuję nad kodem", "Working on code")),
    ("windows_", _KOMPUTER),
    ("powloka_", _z("Pracuję na swoim komputerze", "Working on my computer")),
    ("poczta_", _z("Pracuję w poczcie", "Working in mail")),
    ("pamiec_", _PAMIEC),
    ("procedur", _z("Zaglądam do umiejętności", "Looking at skills")),
    ("firma_", _z("Zaglądam do danych firmy", "Looking at your company details")),
    ("dysk_", _z("Przeglądam foldery", "Looking through folders")),
    ("plik_", _z("Pracuję nad plikiem", "Working on a file")),
    ("pdf_", _z("Pracuję nad plikiem PDF", "Working on a PDF")),
    ("docx_", _DOKUMENT),
    ("xlsx_", _TABELA),
    ("baza_", _z("Zaglądam do bazy danych", "Looking at the database")),
    ("obsidian_", _z("Zaglądam do notatek", "Looking at notes")),
    ("wiedza_", _z("Szukam w aplikacji", "Searching an app")),
    ("kanal_", _z("Szukam w wiedzy firmy", "Searching company knowledge")),
    ("aplikacj", _z("Sprawdzam aplikacje", "Checking apps")),
    ("rutyn", _z("Sprawdzam stałe zadania", "Checking routines")),
    ("zespol_", _z("Pracuję z zespołem", "Working with the team")),
)

_SIEC = _z("Szukam w sieci", "Searching the web", "query", "queries")
WBUDOWANE: dict[str, Zdanie] = {
    "websearch": _SIEC,
    "web_search": _SIEC,
    "search_web": _SIEC,
    "google_web_search": _SIEC,
    "webfetch": _z("Czytam stronę", "Reading a page", "url"),
    "web_fetch": _z("Czytam stronę", "Reading a page", "url"),
    "read_url_content": _z("Czytam stronę", "Reading a page", "url"),
}

_ADRES = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?((?:[\w-]+\.)+[a-z]{2,}|localhost)(?::\d+)?(?:[/?#]|$)", re.I)
_APLIKACJA = re.compile(r"^\[([^,\]]{1,60})[,\]]")  # „[Allegro, czyta] …” w opisie narzędzia podłączonej aplikacji


def _wartosc(nazwa: str, w: Any) -> str:
    if isinstance(w, (list, tuple)):
        lista = [x for x in (_wartosc(nazwa, y) for y in w[:2]) if x]
        return ", ".join(lista) + (f" (+{len(w) - 2})" if len(w) > 2 else "")
    if not isinstance(w, str):
        return ""
    t = " ".join(w.split())
    if nazwa in ("adres", "url"):  # sama domena: w reszcie adresu bywają klucze i prywatne numery
        m = _ADRES.match(t)
        return m.group(1).lower().removeprefix("www.") if m else ""
    if "://" in t:
        return urlsplit(t).hostname or "" if " " not in t else ""
    if nazwa in ("plik", "pliki", "nazwa", "nazwy", "sciezka", "folder", "nowa"):
        t = sciezki.nazwa(t)
    if nazwa == "usluga":
        t = t[:1].upper() + t[1:]
    return t if len(t) <= MAX_SZCZEGOLU else t[: MAX_SZCZEGOLU - 1].rstrip() + "…"


def _zloz(z: Zdanie, argumenty: Any) -> Czynnosc:
    pl, en, nazwy = z
    a = argumenty if isinstance(argumenty, dict) else {}
    return Czynnosc(pl, en, next((t for n in nazwy if (t := _wartosc(n, a.get(n)))), ""))


def z_narzedzia(nazwa: str, argumenty: Any = None, *, opis: str = "", czyta: bool = True) -> Czynnosc | None:
    """Zdanie dla narzędzia Kamila; None, gdy człowiekowi nic to nie mówi (np. szukanie w katalogu narzędzi).
    `opis` i `czyta`: dla narzędzi podłączonych aplikacji, których nazwy znamy dopiero w trakcie."""
    if (z := NARZEDZIA.get(nazwa)) is not None:
        return _zloz(z, argumenty)
    if m := _APLIKACJA.match(opis):
        if czyta:
            return Czynnosc("Szukam w aplikacji", "Searching an app", m.group(1).strip())
        return Czynnosc("Przygotowuję zmianę w aplikacji", "Preparing a change in an app", m.group(1).strip())
    return next((_zloz(z, argumenty) for poczatek, z in GRUPY if nazwa.startswith(poczatek)), None)


def z_wbudowanego(nazwa: str, argumenty: Any = None) -> Czynnosc | None:
    """Zdanie dla narzędzia wbudowanego w program AI. Tylko sieć: reszta to wewnętrzne sprawy programu."""
    z = WBUDOWANE.get(nazwa.lower())
    return _zloz(z, argumenty) if z is not None else None


def zglos(dokad: Callable[[Czynnosc], None] | None, c: Czynnosc | None) -> None:
    """Podgląd pracy jest pomocniczy: jego usterka nie może zatrzymać narzędzia ani zlecenia."""
    if dokad is None or c is None:
        return
    try:
        dokad(c)
    except Exception:
        log.exception("czynność do pokazania")
