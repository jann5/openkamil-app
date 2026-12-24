"""Nowe funkcje, które włącza człowiek: Ustawienia › Komunikatory › „Nowości do wypróbowania”.

Jedno miejsce na nazwę, opis i wartość początkową. Po udanej próbie funkcja staje się domyślna przez zmianę jednego
`False` na `True` w tabeli `NOWOSCI`; kto wcześniej sam coś ustawił, zachowuje swój wybór, bo stoi on w tabeli Meta.

Wyłączona funkcja sama nic nie wysyła i nie pokazuje. To, co zaczęto przed wyłączeniem, da się dokończyć albo
zakończyć, a dane zostają. Kamil nie odpowiada „nie mogę”: narzędzie wyłączonej funkcji zostaje na liście, ale jego opis
i wynik mówią, jak zrobić to samo zwykłą drogą (`opis`, `zamiast`) i gdzie włączyć wygodniejszą.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from openkamil.czego_brakuje import Brak
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk_okna import dwa, wersja
from openkamil.zdania_serwera import tu

GDZIE = "Ustawienia › Komunikatory › Nowości do wypróbowania"


@dataclass(frozen=True)
class Nowosc:
    id: str
    domyslnie: bool
    nazwa: str
    opis: str  # jedno zdanie dla człowieka
    droga: str = ""  # dla Kamila: jak zrobić to samo narzędziami, które działają zawsze
    klucz: str = ""  # w tabeli Meta; puste: „nowosc:<id>”
    program: str = ""  # rodzaj stałych zadań (warunek), które ta funkcja prowadzi sama
    # Karta wysyła jedną wiadomość, którą człowiek przeczytał i sam zatwierdza, więc czekająca działa też po wyłączeniu.
    karta_dziala: bool = False

    @property
    def zapis(self) -> str:
        return self.klucz or f"nowosc:{self.id}"


NOWOSCI: tuple[Nowosc, ...] = (
    Nowosc(
        "zbieranie",
        False,
        "Zbierz od ludzi",
        "Kamil pyta kilka osób prywatnie o to samo, przypomina i oddaje jedno podsumowanie.",
        "do każdej osoby osobna wiadomość przez slack_napisz (idzie po zgodzie), odpowiedzi odbierasz przez "
        "czekaj_na_odpowiedz i sam składasz podsumowanie. Gdy ma się to powtarzać, załóż rutyna_zaloz z całym tym "
        "poleceniem.",
        program="zbieranie",
    ),
    Nowosc(
        "przypomnienia",
        False,
        "Przypomnienia z listy",
        "Każda osoba dostaje prywatnie swoje zadania z listy, gdy zbliża się termin.",
        "rutyna_zaloz o tej samej porze z poleceniem: przeczytaj listę (lista_czytaj), wybierz niezrobione zadania z "
        "bliskim terminem i napisz o nich do osób (slack_napisz). Jedno przypomnienie dla samej osoby to "
        "przypomnienie_ustaw.",
        program="zadania_z_listy",
    ),
    Nowosc(
        "tablica",
        False,
        "Żywa tablica",
        "Jedna wiadomość na kanale, która sama pokazuje aktualną listę.",
        "przeczytaj listę (lista_czytaj) i wyślij jej stan jedną wiadomością (slack_napisz). Po zmianie listy popraw tę "
        "samą wiadomość przez wpis_popraw. Gdy stan ma przychodzić regularnie, załóż rutyna_zaloz.",
    ),
    Nowosc(
        "ominelo",
        False,
        "Co mnie ominęło",
        "Po urlopie albo chorobie jeden krótki spis tego, co na Ciebie czeka.",
        "przejrzyj rozmowy z tych dni (rozmowa_szukaj, rozmowa_cala), ustalenia (ustalenia_z_rozmowy) i pocztę, gdy jest "
        "podłączona (poczta_przeglad), i sam złóż krótki spis z linkami: kto czeka na odpowiedź, co postanowiono, co się "
        "zmieniło.",
    ),
    Nowosc(
        "przekazanie",
        False,
        "Przekazanie spraw",
        "Przed urlopem Kamil zbiera Twoje otwarte sprawy i po Twojej zgodzie wysyła je zastępcy.",
        "zbierz otwarte sprawy osoby z rozmów i list (rozmowa_szukaj, rutyny_lista, lista_czytaj), pokaż jej spis, a "
        "wybrane wyślij zastępcy jedną wiadomością prywatną (slack_napisz albo teams_napisz, po zgodzie).",
        karta_dziala=True,
    ),
    Nowosc(
        "nowa_osoba",
        False,
        "Strona dla nowej osoby",
        "Nowa osoba dostaje prywatnie jedną stronę na start: ludzie, zasady i miejsca.",
        "zbierz to z pamięci, rozmów i list, do których ta osoba ma dostęp (pamiec_szukaj, rozmowa_szukaj, "
        "lista_czytaj), złóż jedną krótką stronę z linkami, a dla innej osoby wyślij ją wiadomością prywatną "
        "(slack_napisz albo teams_napisz, po zgodzie).",
        karta_dziala=True,
    ),
    Nowosc(
        "biurko",
        False,
        "Biurko Kamila",
        "Widać, co czeka na Ciebie i co Kamil robi: w Slacku w zakładce Home, a w Teams po napisaniu „biurko”.",
    ),
    Nowosc(
        "menu",
        False,
        "„Oddaj Kamilowi” w menu wiadomości",
        "Trzy kropki przy dowolnej wiadomości w Slacku i Kamil się nią zajmuje.",
    ),
    Nowosc(
        "krok",
        True,
        "Następny krok",
        "Krótkie przyciski pod odpowiedzią Kamila i przy zadaniu, które czeka w kolejce.",
        klucz="kroki:slack",  # to ustawienie było wcześniej: czyjś wybór zostaje
    ),
    Nowosc(
        "pierwsze_zadanie",
        True,
        "Pierwsze zadanie",
        "Na powitanie Kamil pyta, czym się zajmujesz, i pokazuje 3 zadania, które może zrobić od razu.",
    ),
    Nowosc(
        "wazny_mail",
        False,
        "Ważny mail",
        "Gdy przyjdzie mail, który uznasz za ważny, dostajesz prywatnie kartę z przyciskiem „Przygotuj odpowiedź”.",
        "napisz osobie zwykłą wiadomość: od kogo jest mail i jednym zdaniem o co chodzi, i zaproponuj przygotowanie "
        "odpowiedzi. Gdy o nią poprosi, przygotuj ją w otwartym mailu (przegladarka_otworz, przegladarka_wpisz) i wyślij "
        "po jej zgodzie.",
    ),
)
_PO_ID = {n.id: n for n in NOWOSCI}
SKROT = "{} Teraz wyłączone: zwykłą drogę masz w opisie."
_WLACZ = dwa(
    tu("Otwórz w aplikacji OpenKamil Ustawienia › Komunikatory i włącz to w części „Nowości do wypróbowania”.")
)


def _zapisane() -> dict[str, str]:
    """Co człowiek sam ustawił. Zawsze z bazy, więc przełącznik działa od razu."""
    with sesja() as s:
        return dict(s.execute(select(Meta.klucz, Meta.wartosc).where(Meta.klucz.in_([n.zapis for n in NOWOSCI]))).all())


def wylaczone() -> frozenset[str]:
    """Wszystkie wyłączone naraz, jednym odczytem."""
    zapisane = _zapisane()
    return frozenset(n.id for n in NOWOSCI if not (zapisane[n.zapis] != "0" if n.zapis in zapisane else n.domyslnie))


def wlaczona(id_: str) -> bool:
    return _PO_ID[id_].id not in wylaczone()


def stoi(program: str | None) -> str | None:
    """Wyłączona funkcja, która prowadzi stałe zadanie tego rodzaju: zadanie jest, ale o swojej porze nic nie wyśle."""
    id_ = next((n.id for n in NOWOSCI if n.program and n.program == program), None)
    return id_ if id_ is not None and not wlaczona(id_) else None


def ustaw(id_: str, wl: bool) -> bool:
    with sesja() as s:
        s.merge(Meta(klucz=_PO_ID[id_].zapis, wartosc="1" if wl else "0"))
    return wl


# --- co mówi narzędzie wyłączonej funkcji -----------------------------------------------------------------------------
def opis(id_: str, skrot: str) -> str:
    """Opis narzędzia na liście i w wyszukiwarce: do czego jest i jak zrobić to teraz bez niego."""
    return f"{skrot} Teraz wyłączone, ale to samo zrobisz zwykłą drogą: {_PO_ID[id_].droga}"


def zamiast(id_: str, wlasciciel: bool, en: bool = False) -> str:
    """Wynik wywołania: to nie błąd, tylko inna droga. Kamil ma zrobić zadanie, a nie odesłać człowieka do ustawień."""
    n = _PO_ID[id_]
    kto = "ta osoba włączy go sama" if wlasciciel else "włącza go właściciel Kamila"
    return tu(
        f"„{wersja(dwa(n.nazwa), en)}” jest teraz wyłączone i nic jeszcze nie zostało zrobione. Zrób to teraz zwykłą "
        f"drogą: {n.droga}\nNie odmawiaj z tego powodu i nie czekaj na włączenie. W odpowiedzi dodaj jedno zdanie, że "
        f"jest na to wygodniejszy sposób i {kto} w aplikacji OpenKamil: {GDZIE}."
    )


def brak(id_: str) -> Brak | None:
    """Karta sprzed wyłączenia: czemu teraz nic nie robi. None: funkcja działa albo ta karta dalej działa."""
    n = _PO_ID[id_]
    if n.karta_dziala or wlaczona(id_):
        return None
    return Brak(dwa("„{}” jest teraz wyłączone.", dwa(n.nazwa)), _WLACZ)


def przerwa(id_: str) -> str:
    """Dopisek do stanu rzeczy zaczętej przed wyłączeniem, dla Kamila."""
    if wlaczona(id_):
        return ""
    return f" Teraz stoi, bo „{_PO_ID[id_].nazwa}” jest wyłączone ({GDZIE})."
