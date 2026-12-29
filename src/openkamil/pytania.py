"""Pytania Kamila do człowieka: karta z pytaniami, jedno po drugim, z odpowiedziami do kliknięcia.

Kamil pyta narzędziem pytania_zadaj, gdy bez decyzji człowieka nie zrobi zlecenia dobrze. Każde pytanie ma 2–4 krótkie
odpowiedzi do kliknięcia, a OpenKamil dokłada zawsze „Nie wiem”, „Zdecyduj sam” i pole na własną odpowiedź. Karta
pokazuje jedno pytanie naraz; po ostatniej odpowiedzi Kamil dostaje wszystkie odpowiedzi i dokańcza zlecenie w tej samej
sesji programu dostawcy (gdy się da) albo od nowa z historią wątku.

Model danych nie zależy od komunikatora: Slack rysuje go blokami Block Kit, a Teams i aplikacja dostaną ten sam słownik
(`slownik`) do kart Adaptive Cards. Odpowiada tylko osoba, która zleciła zadanie (ta sama zasada co przy szkicach).

Kilka danych naraz (nazwa, termin, kwota) to formularz (`formularz.py`): ta sama ankieta z tytułem i rodzajami pól,
wypełniana w jednym oknie i wysyłana raz (`wyslij`).

Zamiast klikać, osoba może po prostu napisać w wątku (`odpowiedz_wiadomoscia`): wiadomość zamyka kartę, a Kamil
dostaje ją dosłownie i sam ocenia, na które pytania odpowiada i co jest dopiskiem do zlecenia.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import wlasne_slowa

if TYPE_CHECKING:
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

NIE_WIEM = "Nie wiem"
ZDECYDUJ = "Zdecyduj sam"
STALE = (NIE_WIEM, ZDECYDUJ)
MAX_PYTAN = 4
MIN_OPCJI, MAX_OPCJI = 2, 4
MAX_PYTANIE = 300
MAX_OPCJA = 75  # tyle mieści przycisk w Slacku
MAX_WLASNA = 1000
MAX_LISTA = 5  # tyle najnowszych pytań z innych wątków dostaje Kamil przy nowej wiadomości
CZEKA, GOTOWE, WYGASLO = "czeka", "gotowe", "wygaslo"
WAZNOSC_S = 7 * 24 * 3600  # pytanie z piątku działa jeszcze w poniedziałek (tyle samo czeka karta zgody)
NIE_MA = "Ta karta z pytaniami już nie działa. Napisz mi odpowiedź w tym wątku, a dokończę zadanie."
NIE_DOSZLO = "Nie udało mi się teraz przyjąć tych danych. Wyślij formularz jeszcze raz za chwilę."
NAGLOWEK = "Człowiek odpowiedział na Twoje pytania z karty:"
# Osobny nagłówek, bo wpisana dana nie jest odpowiedzią „tak”: czytają ją tylko te funkcje, które szukają danych.
NAGLOWEK_FORMULARZA = "Dane z Twojego formularza:"
_NAGLOWKI = (NAGLOWEK, NAGLOWEK_FORMULARZA)
ZLECENIE = "\nZlecenie: "
# Gdy karta wisi, człowiek ma z ostatniej wiadomości wiedzieć, co dostał i na co Kamil czeka; po odpowiedzi nie dostaje
# drugi raz tego samego.
KONIEC_GDY_CZEKASZ = "co jest gotowe i na co czekasz, wprost i słowami tego zadania"
JUZ_UZYTE = "Z odpowiedzi oznaczonych „•” już skorzystałeś: tego, co po nich wysłane, nie powtarzaj."
TYLKO_ZMIANY = (
    "W wiadomości końcowej podaj tylko to, co się zmieniło albo doszło od Twojej poprzedniej: tego, co w niej już jest, "
    "nie przepisuj, chyba że odpowiedź zmienia całość."
)
W_WIADOMOSCI = "(odpowiedź w wiadomości w wątku)"
CISZA = "(bez odpowiedzi, Kamil wybiera sam)"
CISZA_S = 10 * 60  # tyle praca czeka na odpowiedź; potem idzie dalej z wyborem, który łatwo cofnąć
WYPELNIA_S = 60 * 60  # osoba otworzyła formularz: praca nie rusza jej spod ręki po 10 minutach
PO_STARCIE_S = 2 * 60  # po ponownym uruchomieniu komunikator musi się najpierw podłączyć
CZEKAM = "(bez odpowiedzi, Kamil czeka na tę daną)"
PUSTE = "(pole zostało puste)"
# Pole tajne: hasła tu nigdy nie ma, jest tylko to, czy osoba je zapisała (tajne_pole.py).
ZAPISANE = "zapisane w Hasłach Kamila"
ODMOWA = "(hasło nie zapisane)"
KLUCZ_ZAPISANY = "klucz zapisany i sprawdzony"
BEZ_KLUCZA = "(klucz nie zapisany)"
ZAPISANO, NIE_ZAPISANO = (ZAPISANE, KLUCZ_ZAPISANY), (ODMOWA, BEZ_KLUCZA)
ZATRZYMANO = "(zadanie zatrzymane)"
BEZ_WYBORU = (*STALE, CISZA, CZEKAM, PUSTE, W_WIADOMOSCI, ZATRZYMANO, *NIE_ZAPISANO)
NAPISAL = (
    "Zamiast kliknąć, człowiek napisał w wątku (to jego własne słowa). Potraktuj je jako odpowiedź na pytania, "
    "których dotyczą, a resztę jako dopisek do zlecenia:"
)


class BladPytan(ValueError):
    """Złe pytania od modelu: wraca do niego jako tekst, żeby poprawił wywołanie."""


@dataclass(frozen=True)
class Pytanie:
    tekst: str
    opcje: tuple[str, ...]
    # Tylko pole formularza (formularz.py):
    rodzaj: str = ""  # tekst, data, kwota…
    propozycja: str = ""  # wpisana z góry przez Kamila
    na_zewnatrz: bool = False  # od tej danej zależy skutek na zewnątrz (adresat, kwota…): ciszą się nie wypełnia
    cel: str = ""  # tylko pole tajne: do czego jest hasło albo klucz (tajne_pole.py)

    def po_ciszy(self) -> str:
        return CZEKAM if self.na_zewnatrz else CISZA


@dataclass(frozen=True)
class Wznowienie:
    """Sesja programu dostawcy, w której Kamil zadał pytania: po odpowiedziach pracuje dalej w niej."""

    dostawca: str
    sesja: str
    katalog: Path
    konto_ai: str | None = None
    zewnetrzna: bool = False  # sesja bez wiedzy zespołu (kanaly/zewnetrzne.py)
    specjalista: int = 0  # kto w niej pracował (specjalisci.py); 0: Kamil bez specjalizacji


@dataclass
class Ankieta:
    id: str
    pytania: tuple[Pytanie, ...]
    kto: str  # kto zlecił („slack:T1:U1”); tylko on odpowiada
    osoba: str  # osoba z pamięci zlecenia (ta sama zasada co przy szkicach)
    utworzono: float
    odpowiedzi: list[str] = field(default_factory=list)
    stan: str = CZEKA
    napisal: str = ""  # wiadomość osoby w wątku zamiast kliknięcia (odpowiedz_wiadomoscia)
    en: bool = False  # karta po angielsku: język osoby, która zlecała
    tytul: str = ""  # tylko formularz: czego dotyczy
    zlecenie: int | None = None  # numer pracy w kolejce, do której trafią dane, gdy jeszcze trwa
    pokazana: bool = False  # karta jest już na czacie, więc koniec pracy nie pokazuje jej drugi raz
    na_kanale: bool = False  # kartę widzą też inni: propozycji i odpowiedzi na niej nie ma
    pliki: Path | None = None  # pliki dołączone w formularzu, dla pracy, która go dostanie
    # Ustawia warstwa rozmowy, gdy ankieta ma kartę na czacie:
    miejsce: Miejsce | None = None
    zadanie: str = ""
    wiadomosc: str | None = None  # karta na czacie (w Slacku ts wiadomości)
    wznowienie: Wznowienie | None = None
    wznow: Callable[[Ankieta], None] | None = None  # po ostatniej odpowiedzi: Kamil dokańcza zadanie
    odswiez: Callable[[Ankieta], None] | None = None  # karta pokazuje następne pytanie albo komplet odpowiedzi
    zapis: Callable[[], None] | None = None  # stan karty przy zleceniu, żeby przetrwała restart (karty_po_restarcie.py)
    budzik: threading.Timer | None = None  # po CISZA_S bez odpowiedzi praca idzie dalej
    w_toku: bool = False  # praca, która pytała, jeszcze robi resztę: cisza liczy się dopiero od jej końca
    cierpliwie_do: float = 0.0  # osoba otworzyła formularz: przed tą chwilą cisza niczego nie posuwa
    przekazane: int = 0  # ile odpowiedzi trwająca praca już dostała
    zuzyte: int = 0  # na tylu pierwszych odpowiedziach coś już wyszło bez karty: drugi raz nie są zgodą
    dostawa: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)  # po kolei do pracy

    @property
    def nr(self) -> int:
        """Indeks bieżącego pytania (0…); równy liczbie pytań, gdy wszystkie mają odpowiedź."""
        return len(self.odpowiedzi)

    @property
    def biezace(self) -> Pytanie | None:
        return self.pytania[self.nr] if self.nr < len(self.pytania) else None

    @property
    def formularz(self) -> bool:
        """Wszystkie pola widać naraz i wysyła się je jednym przyciskiem."""
        return any(p.rodzaj for p in self.pytania)

    @property
    def czeka_bez_konca(self) -> bool:
        """Zostały same dane, których Kamil nie wybierze za człowieka: cisza niczego tu nie posuwa."""
        return self.formularz and all(p.na_zewnatrz for p in self.pytania[self.nr :])

    @property
    def prywatne(self) -> bool:
        """Kartę widzą też inni, a wpisane dane tylko osoba, której Kamil pyta."""
        return self.formularz and self.na_kanale

    def slownik(self) -> dict:
        """Wspólny model karty dla każdego komunikatora (Slack, Teams, aplikacja)."""
        return {
            "id": self.id,
            "stan": self.stan,
            "biezace": self.nr,
            "tytul": self.tytul,
            "stale": list(STALE),
            "pytania": [
                {
                    "tekst": p.tekst,
                    "opcje": list(p.opcje),
                    "odpowiedz": self.odpowiedzi[i] if i < len(self.odpowiedzi) else None,
                    **({"rodzaj": p.rodzaj, "propozycja": p.propozycja} if p.rodzaj else {}),
                }
                for i, p in enumerate(self.pytania)
            ],
        }


@dataclass(frozen=True)
class Wynik:
    ok: bool
    tekst: str
    ankieta: Ankieta | None = None


_ankiety: dict[str, Ankieta] = {}
_blokada = threading.Lock()


def _czysty(t: object, limit: int) -> str:
    return " ".join(str(t or "").split())[:limit].strip()


def sprawdz(surowe: object) -> tuple[Pytanie, ...]:
    """Pytania z wywołania narzędzia: 1–4 pytania, każde z 2–4 różnymi odpowiedziami (bez „Nie wiem”, ją dokładamy)."""
    if not isinstance(surowe, list) or not surowe:
        raise BladPytan("podaj listę pytań (1–4)")
    if len(surowe) > MAX_PYTAN:
        raise BladPytan(f"najwyżej {MAX_PYTAN} pytania naraz; zapytaj o najważniejsze")
    wynik: list[Pytanie] = []
    for i, p in enumerate(surowe, 1):
        if not isinstance(p, dict):
            raise BladPytan(f"pytanie {i}: obiekt z polami pytanie i opcje")
        tekst = _czysty(p.get("pytanie"), MAX_PYTANIE)
        if not tekst:
            raise BladPytan(f"pytanie {i}: brak treści")
        opcje: list[str] = []
        for o in p.get("opcje") or []:
            o = _czysty(o, MAX_OPCJA)
            if o and o.casefold() not in {x.casefold() for x in (*opcje, *STALE)}:
                opcje.append(o)
        if not MIN_OPCJI <= len(opcje) <= MAX_OPCJI:
            raise BladPytan(
                f"pytanie {i}: podaj {MIN_OPCJI}–{MAX_OPCJI} różne krótkie odpowiedzi do kliknięcia "
                "(„Nie wiem”, „Zdecyduj sam” i pole na własną odpowiedź dodaje OpenKamil)"
            )
        wynik.append(Pytanie(tekst, tuple(opcje)))
    return tuple(wynik)


def zapisz(
    pytania: tuple[Pytanie, ...],
    kto: str,
    osoba: str,
    en: bool = False,
    tytul: str = "",
    zlecenie: int | None = None,
    w_toku: bool = False,
) -> Ankieta:
    with _blokada:
        _sprzataj()
        a = Ankieta(secrets.token_hex(4), pytania, kto, osoba, time.time(), en=en, tytul=tytul, zlecenie=zlecenie)
        a.w_toku = w_toku
        _ankiety[a.id] = a
        return a


def przywroc(a: Ankieta) -> None:
    """Karta sprzed ponownego uruchomienia (karty_po_restarcie.py)."""
    with _blokada:
        a = _ankiety.setdefault(a.id, a)
        if a.wznow is not None:
            _nastaw(a, max(PO_STARCIE_S, a.utworzono + CISZA_S - time.time()))


def ankieta(id_: str) -> Ankieta | None:
    with _blokada:
        return _ankiety.get(id_)


def czekajace(ids: list[str] | tuple[str, ...]) -> list[Ankieta]:
    with _blokada:
        return [a for i in dict.fromkeys(ids) if (a := _ankiety.get(i)) is not None and a.stan == CZEKA]


def karty_pracy(zlecenie: int | None) -> list[Ankieta]:
    """Karty z pytaniami i formularze tej pracy, które czekają na człowieka (także sprzed ponownego uruchomienia)."""
    if zlecenie is None:
        return []
    with _blokada:
        return [a for a in _ankiety.values() if a.stan == CZEKA and a.zlecenie == zlecenie]


def formularze_pracy(zlecenie: int | None) -> list[Ankieta]:
    return [a for a in karty_pracy(zlecenie) if a.formularz]


def dolacz(zlecenie: int | None, nowe: tuple[Pytanie, ...]) -> tuple[Ankieta, int, list[tuple[str, str]]] | None:
    """Kolejne pytania tej pracy trafiają na kartę, która już czeka: (karta, ile doszło, pytania, na które jest już
    odpowiedź). None: żadna karta z pytaniami nie czeka. Odpowiedzi i przyciski przy wcześniejszych pytaniach zostają."""
    with _blokada:
        a = next((x for x in _ankiety.values() if x.stan == CZEKA and not x.formularz and x.zlecenie == zlecenie), None)
        if zlecenie is None or a is None:
            return None
        znane = {p.tekst.casefold(): i for i, p in enumerate(a.pytania)}
        swieze = tuple({p.tekst.casefold(): p for p in nowe if p.tekst.casefold() not in znane}.values())
        juz = [(p.tekst, a.odpowiedzi[i]) for p in nowe if (i := znane.get(p.tekst.casefold(), a.nr)) < a.nr]
        if len(a.pytania) + len(swieze) > MAX_PYTAN:
            wolne = MAX_PYTAN - len(a.pytania)
            raise BladPytan(
                f"na karcie, która czeka, jest już {len(a.pytania)} z {MAX_PYTAN} pytań, więc "
                + (f"dołożysz najwyżej {wolne}: zostaw najważniejsze" if wolne else "więcej się nie zmieści")
                + ". Resztę załóż rozsądnie sam i napisz to w wyniku, a tego, czego nie da się cofnąć, nie rób"
            )
        a.pytania += swieze
        return a, len(swieze), juz


def koniec_pracy(zlecenie: int | None, *, zatrzymana: bool = False) -> None:
    """Praca, która pytała, się skończyła: od teraz liczy się cisza. Zatrzymanej karty gasną i niczego nie wznawiają."""
    with _blokada:
        karty = [
            a
            for a in _ankiety.values()
            if zlecenie is not None and a.zlecenie == zlecenie and a.stan == CZEKA and (a.w_toku or zatrzymana)
        ]
        for a in karty:
            _po_pracy(a, zatrzymana)
    for a in karty:
        _po_zmianie_pracy(a, zatrzymana)


def zatrzymaj_w_miejscu(miejsce: Miejsce, kto: str) -> int:
    """„Stop” w wątku karty, gdy praca już się skończyła: Kamil nie wraca do niej po ciszy. Ile kart zgasło."""
    with _blokada:
        karty = [
            a
            for a in _ankiety.values()
            if a.stan == CZEKA
            and a.miejsce is not None
            and kto in (a.kto, a.osoba)
            and _rozmowa(a.miejsce) == _rozmowa(miejsce)
            and _w_tym_miejscu(a, miejsce)
        ]
        for a in karty:
            _po_pracy(a, zatrzymana=True)
    for a in karty:
        _po_zmianie_pracy(a, zatrzymana=True)
    return len(karty)


def _po_pracy(a: Ankieta, zatrzymana: bool) -> None:
    """Pod blokadą."""
    a.w_toku = False
    if zatrzymana:
        a.odpowiedzi.extend([ZATRZYMANO] * (len(a.pytania) - a.nr))
        a.stan = GOTOWE
    _nastaw(a, max(CISZA_S, a.cierpliwie_do - time.time()))


def _po_zmianie_pracy(a: Ankieta, zatrzymana: bool) -> None:
    if zatrzymana:
        zwolnij(a)
    _po_odpowiedzi(a, koniec=False)


def odpowiedziany(miejsce: Miejsce | None, zlecenie: int | None) -> bool:
    """Czy osoba dopiero co odpowiedziała na formularz w tej pracy albo w tym wątku: o resztę już nie pytamy."""
    granica = time.time() - WYPELNIA_S
    with _blokada:
        return any(
            a.formularz
            and a.stan == GOTOWE
            and a.utworzono > granica
            and ((zlecenie is not None and a.zlecenie == zlecenie) or (miejsce is not None and a.miejsce == miejsce))
            for a in _ankiety.values()
        )


def wycofaj(id_: str) -> None:
    """Kartę zadano, ale nie dało się jej pokazać: znika bez śladu."""
    with _blokada:
        if (a := _ankiety.pop(id_, None)) is not None and a.budzik is not None:
            a.budzik.cancel()


def czekajace_na(kto: str) -> list[Ankieta]:
    """Pytania, na które czeka odpowiedź tej osoby (Biurko)."""
    with _blokada:
        return [a for a in _ankiety.values() if a.stan == CZEKA and kto in (a.kto, a.osoba)]


def odcisk() -> tuple:
    """Zmienia się z każdym pytaniem i odpowiedzią (biurko.puls)."""
    with _blokada:
        return tuple((a.id, a.nr, len(a.pytania), a.w_toku, a.wiadomosc) for a in _ankiety.values() if a.stan == CZEKA)


def zapamietaj_sesje(id_: str, w: Wznowienie) -> None:
    with _blokada:
        if (a := _ankiety.get(id_)) is not None:
            a.wznowienie = w
    if a is not None and a.zapis is not None:
        a.zapis()


def przypisz(
    id_: str,
    *,
    miejsce: Miejsce,
    zadanie: str,
    wznow: Callable[[Ankieta], None],
    odswiez: Callable[[Ankieta], None] | None,
    na_kanale: bool = False,
) -> Ankieta | None:
    """Ankieta dostała kartę na czacie: od teraz odpowiedzi idą przez `odpowiedz`."""
    with _blokada:
        a = _ankiety.get(id_)
        if a is None or a.stan != CZEKA:
            return None
        a.miejsce, a.zadanie, a.wznow, a.odswiez = miejsce, zadanie, wznow, odswiez
        a.na_kanale = na_kanale
        _nastaw(a)
        return a


def _nastaw(a: Ankieta, za: float | None = None) -> None:
    """Czas na odpowiedź liczy się od pokazania karty i od każdej odpowiedzi. Woła to ten, kto trzyma blokadę."""
    if a.budzik is not None:
        a.budzik.cancel()
        a.budzik = None
    if a.stan == CZEKA and not a.czeka_bez_konca and not a.w_toku:
        a.budzik = threading.Timer(CISZA_S if za is None else za, bez_odpowiedzi, (a.id, a.nr))
        a.budzik.daemon = True
        a.budzik.start()


def wypelnia(id_: str) -> None:
    """Osoba właśnie wypełnia formularz, więc cisza liczy się dłużej."""
    with _blokada:
        if (a := _ankiety.get(id_)) is not None and a.stan == CZEKA:
            a.cierpliwie_do = time.time() + WYPELNIA_S
            _nastaw(a, WYPELNIA_S)


def bez_odpowiedzi(id_: str, nr: int) -> bool:
    """Nikt nie odpowiedział w porę: Kamil dokańcza zlecenie bez tej odpowiedzi. Zgody z ciszy nie ma (mówi to
    `polecenie_wznowienia`, a pilnuje `zgody.ocen`: cisza nie dokłada żadnych słów osoby)."""
    with _blokada:
        a = _ankiety.get(id_)
        if a is None or a.stan != CZEKA or a.nr != nr or a.wznow is None or a.w_toku:
            return False  # `w_toku`: praca trwa, więc cisza liczy się dopiero od jej końca
        a.odpowiedzi.extend(p.po_ciszy() for p in a.pytania[nr:])
        a.stan, a.budzik = GOTOWE, None
    try:
        a.wznow(a)
    except Exception:  # komunikator jeszcze się nie podłączył: pytanie zostaje, a próba będzie później
        log.exception("wznowienie bez odpowiedzi %s", a.id)
        with _blokada:
            del a.odpowiedzi[nr:]
            a.stan = CZEKA
            _nastaw(a)
        return False
    _po_odpowiedzi(a, koniec=False)
    return True


def dlaczego_nie(a: Ankieta | None, kto: str) -> str | None:
    """Czemu ta osoba nie może teraz odpowiedzieć na kartę; None: może."""
    if a is None:
        return NIE_MA
    if kto not in (a.kto, a.osoba):
        return "Na te pytania odpowiada osoba, która zleciła zadanie."
    return None if a.stan == CZEKA else "Na te pytania już odpowiedziano."


def odpowiedz(id_: str, nr: int, tresc: str, kto: str) -> Wynik:
    """Jedna odpowiedź na pytanie `nr` (kliknięta albo wpisana). Działa raz na pytanie i tylko dla zlecającego.

    Po ostatniej odpowiedzi karta pokazuje komplet, a Kamil dokańcza zadanie."""
    tresc = _czysty(tresc, MAX_WLASNA)
    with _blokada:
        a = _ankiety.get(id_)
        if (odmowa := dlaczego_nie(a, kto)) is not None:
            return Wynik(False, odmowa, a)
        if a.formularz:
            return Wynik(False, NIE_MA, a)  # stary przycisk: formularz wysyła się w całości (`wyslij`)
        if nr != a.nr:
            return Wynik(False, "To pytanie ma już odpowiedź.", a)
        if not tresc:
            return Wynik(False, "Wpisz odpowiedź albo kliknij jedną z propozycji.", a)
        a.odpowiedzi.append(tresc)
        koniec = a.nr >= len(a.pytania)
        if koniec:
            a.stan = GOTOWE
        _nastaw(a)
    if a.w_toku and not koniec:
        _doslij(a)
    _po_odpowiedzi(a, koniec)
    return Wynik(True, "Dzięki.", a)


def _doslij(a: Ankieta) -> None:
    """Praca, która pytała, jeszcze trwa: każda odpowiedź trafia do niej od razu, nie dopiero z kompletem."""
    from openkamil import formularze_w_toku  # tu, bo tamten moduł korzysta z tego

    try:
        formularze_w_toku.dopisz(a)
    except Exception:
        log.exception("odpowiedź do trwającej pracy %s", a.id)


def zuzyj(numery: dict[str, int], zlecenie: int | None) -> None:
    """Praca wysłała coś bez karty. Odpowiedzi, które od tych kart dostała (`numery`: ile z której) albo które miała w
    zleceniu (`zlecenie`), już swoje zrobiły: po wznowieniu, w dalszym ciągu i po restarcie nie są drugą zgodą."""
    zmienione = []
    with _blokada:
        for a in _ankiety.values():
            ile = numery.get(a.id, 0)
            if zlecenie is not None and a.zlecenie == zlecenie and a.stan == CZEKA:
                ile = max(ile, a.przekazane)
            if ile > a.zuzyte:
                a.zuzyte = ile
                zmienione.append(a)
    for a in zmienione:
        if a.zapis is not None:
            a.zapis()


def przenies(z: int, na: int) -> list[Ankieta]:
    """Praca `z` skończyła się, a jej dalszy ciąg to zlecenie `na`: karty, które czekają, idą z nim. Odpowiedzi trafiają
    do niego, „stop” je gasi, a cisza liczy się dopiero od jego końca. Oddaje przeniesione karty."""
    with _blokada:
        karty = [a for a in _ankiety.values() if a.stan == CZEKA and a.zlecenie == z]
        for a in karty:
            a.zlecenie, a.w_toku = na, True
            _nastaw(a)
    return karty


def wyslij(id_: str, odpowiedzi: list[str], kto: str, pliki: Path | None = None) -> Wynik:
    """Cały formularz naraz (wartości sprawdza `formularz.wyslij`). Tak jak karta: raz i tylko od zlecającego.

    Gdy praca nie może teraz ruszyć, formularz czeka dalej, a osoba o tym wie: wpisane dane nie przepadają po cichu."""
    with _blokada:
        a = _ankiety.get(id_)
        if (odmowa := dlaczego_nie(a, kto)) is not None:
            return Wynik(False, odmowa, a)
        a.odpowiedzi, a.stan = [_czysty(o, MAX_WLASNA) or PUSTE for o in odpowiedzi], GOTOWE
        a.pliki = pliki
        _nastaw(a)
    if a.wznow is not None:
        try:
            a.wznow(a)
        except Exception:
            log.exception("wznowienie po formularzu %s", a.id)
            with _blokada:
                a.odpowiedzi, a.stan, a.pliki = [], CZEKA, None
                _nastaw(a)
            return Wynik(False, NIE_DOSZLO, a)
    _po_odpowiedzi(a, koniec=False)
    return Wynik(True, "Dzięki.", a)


def _rozmowa(m: Miejsce) -> tuple[str, str, str]:
    return (m.kanal, m.zespol, m.rozmowa)


def odpowiedz_wiadomoscia(
    miejsce: Miejsce, kto: str, tresc: str, *, karta: str = "", wznow: bool = True
) -> Ankieta | None:
    """Słowa zlecającego zamykają jego kartę pytań jak komplet odpowiedzi.

    Którą, rozstrzyga miejsce: karta z tego wątku albo ta, na której wiadomość ktoś wprost odpowiedział. `karta`: tę
    jedną kartę z tej rozmowy wskazał Kamil (pytania_odpowiedz). Z samej treści program niczego nie zgaduje: osobna
    prośba wzięta za odpowiedź przepada, a jej słowa stają się czymś, na co osoba się nie zgodziła.
    Pytania bez kliknięcia dostają „odpowiedź w wiadomości”, a Kamil dostaje słowa dosłownie. `wznow=False`: pracę
    zaczyna ten, kto przyjął wiadomość (okno, telefon). None: nie ma takiej karty, wiadomość idzie dalej jak zwykle."""
    tresc = (tresc or "").strip()[: MAX_WLASNA * 4]
    if not tresc:
        return None
    with _blokada:
        _sprzataj()
        pasuje = [
            a
            for a in _ankiety.values()
            if a.stan == CZEKA
            and a.wznow is not None
            and a.miejsce is not None
            and kto in (a.kto, a.osoba)
            and _rozmowa(a.miejsce) == _rozmowa(miejsce)
            and (a.id == karta if karta else _w_tym_miejscu(a, miejsce))
        ]
        if not pasuje:
            return None
        a = max(pasuje, key=lambda x: x.utworzono)
        a.odpowiedzi.extend([W_WIADOMOSCI] * (len(a.pytania) - a.nr))
        a.napisal, a.stan = tresc, GOTOWE
        _nastaw(a)
    _po_odpowiedzi(a, wznow)
    return a


def _w_tym_miejscu(a: Ankieta, miejsce: Miejsce) -> bool:
    return a.miejsce == miejsce or bool(a.wiadomosc and miejsce.watek == a.wiadomosc)


def czekaja_w_rozmowie(miejsce: Miejsce, kto: str) -> tuple[Ankieta, ...]:
    """Pytania do tej osoby, które czekają w innych wątkach tej samej rozmowy, od najstarszego. Nowa wiadomość może być
    odpowiedzią na jedno z nich albo osobną sprawą: rozstrzyga Kamil (karta_slowem.lista_pytan)."""
    with _blokada:
        _sprzataj()
        pasuje = [
            a
            for a in _ankiety.values()
            if a.stan == CZEKA
            and a.wznow is not None
            and a.miejsce is not None
            and kto in (a.kto, a.osoba)
            and _rozmowa(a.miejsce) == _rozmowa(miejsce)
            and not _w_tym_miejscu(a, miejsce)
        ]
    return tuple(sorted(pasuje, key=lambda x: x.utworzono)[-MAX_LISTA:])


def opis(a: Ankieta) -> str:
    """O co Kamil jeszcze pyta na karcie, z propozycjami i zadaniem, którego to dotyczy. Dla modelu."""
    czeka = " ".join(f"„{p.tekst}” (propozycje: {', '.join(p.opcje)})" for p in a.pytania[a.nr :])
    zadanie = " ".join(" ".join(bez_pytan(a.zadanie)).split())
    return f"{czeka} Zadanie: „{zadanie[:300]}”" if zadanie else czeka


def _po_odpowiedzi(a: Ankieta, koniec: bool) -> None:
    if a.odswiez is not None:
        try:
            a.odswiez(a)
        except Exception:
            log.exception("karta pytań %s", a.id)
    if koniec and a.wznow is not None:
        try:
            a.wznow(a)
        except Exception:
            log.exception("wznowienie po pytaniach %s", a.id)
    if a.zapis is not None:
        a.zapis()  # po wznowieniu: praca jest już w kolejce, zanim karta zniknie z zapisu


def _jak_klikniecie(a: Ankieta, p: Pytanie, odpowiedz: str) -> str:
    """Wpisane „tak” albo „nie” znaczy to samo co kliknięcie odpowiedzi, która się od niego zaczyna. Wiadomość w wątku
    liczy się tak tylko przy jednym pytaniu: przy kilku nie wiadomo, którego dotyczy."""
    if odpowiedz in p.opcje or odpowiedz in (*STALE, CISZA, CZEKAM, PUSTE):
        return odpowiedz
    if odpowiedz == W_WIADOMOSCI:
        return (wlasne_slowa.ta_odpowiedz(a.napisal, p.opcje) if len(a.pytania) == 1 else None) or odpowiedz
    return wlasne_slowa.ta_odpowiedz(odpowiedz, p.opcje) or odpowiedz


def polecenie_wznowienia(a: Ankieta, w_toku: bool = False) -> str:
    """Odpowiedzi dla Kamila: każde pytanie z odpowiedzią i co znaczą „Nie wiem” i „Zdecyduj sam”. `w_toku`: praca
    jeszcze trwa i zna swoje zlecenie."""
    linie = [NAGLOWEK_FORMULARZA if a.formularz else NAGLOWEK]
    od = a.przekazane if w_toku else 0  # trwająca praca wcześniejsze odpowiedzi już ma
    for i, (p, o) in list(enumerate(zip(a.pytania, a.odpowiedzi, strict=False)))[od:]:
        if a.formularz:
            linie.append(f"- {p.tekst} → {o}")
        else:  # „•”: pokazana Kamilowi, ale nie czytana jako zgoda (`_pary`, `z_karty`)
            linie.append(f"{'•' if i < a.zuzyte else '-'} {p.tekst} → {_jak_klikniecie(a, p, o)}")
    if not a.formularz and any(w.startswith("• ") for w in linie):
        linie.append(JUZ_UZYTE)
    if a.napisal:
        linie.append(f"{NAPISAL}\n„{a.napisal}”")
    if a.formularz:
        linie += _o_formularzu(a)
    elif w_toku and a.stan == CZEKA:
        linie.append(
            "Na resztę pytań z karty człowiek jeszcze nie odpowiedział: odpowiedzi przyjdą same. "
            f"„{NIE_WIEM}” znaczy, że tego nie wie, a „{ZDECYDUJ}”, że wybierasz sam."
        )
    else:
        linie.append(
            f"„{NIE_WIEM}” znaczy, że człowiek tego nie wie: przyjmij rozsądne założenie i napisz je jednym zdaniem. "
            f"„{ZDECYDUJ}” znaczy, że wybierasz sam. Teraz dokończ całe zlecenie bez kolejnych pytań, chyba że bez "
            "odpowiedzi naprawdę nie da się go zrobić."
        )
    if CISZA in a.odpowiedzi:
        linie.append(
            f"„{CISZA}” znaczy, że nikt nie odpowiedział w {CISZA_S // 60} minut. Wybierz to, co najłatwiej potem zmienić, "
            "i w wyniku napisz jednym zdaniem, co założyłeś. Cisza nie jest zgodą: tego, na co trzeba zgody albo danych, "
            "które zna tylko człowiek, nie rób i nie obchodź innym narzędziem. Zrób całą resztę i powiedz, czego brakuje."
        )
    if PUSTE in a.odpowiedzi:
        linie.append(
            f"„{PUSTE}”: osoba widziała to pole i zostawiła je puste, więc nie proś o nie drugim formularzem ani listą "
            "pytań. Danych, które zna tylko ona (firma, osoba, adres, numer, kwota, adresat), nie zgaduj: zostaw na nie "
            "miejsce i napisz jednym zdaniem, czego brakuje i że wystarczy to odpisać. Resztę pustych pól wypełnij "
            "rozsądnie sam i napisz jednym zdaniem, co przyjąłeś."
        )
    if CZEKAM in a.odpowiedzi:
        linie.append(
            f"„{CZEKAM}”: od tej danej zależy coś na zewnątrz albo czego nie da się cofnąć, więc nie zgaduj. Zrób całą "
            "resztę zlecenia, a na końcu poproś jednym formularzem tylko o te brakujące dane."
        )
    if not w_toku:
        linie.append(TYLKO_ZMIANY)
    if a.zadanie and not w_toku:
        return "\n".join(linie) + ZLECENIE + a.zadanie[:3000]
    return "\n".join(linie)


def z_zuzytymi(polecenie: str) -> str:
    """Odpowiedzi z karty, na których coś już wyszło, z „•” jak po wznowieniu: w dalszym ciągu pracy nie są zgodą.
    To, co osoba napisała pod odpowiedziami, zostaje bez zmian."""
    if not polecenie.startswith(NAGLOWEK):
        return polecenie
    karta, znak, napisane = polecenie.partition(f"\n{NAPISAL}\n")
    wiersze = karta.split("\n")
    odpowiedzi = [i for i, w in enumerate(wiersze) if w.startswith("- ") and " → " in w]
    if not odpowiedzi:
        return polecenie
    for i in odpowiedzi:
        wiersze[i] = f"•{wiersze[i][1:]}"
    if JUZ_UZYTE not in wiersze:
        wiersze.insert(odpowiedzi[-1] + 1, JUZ_UZYTE)
    return "\n".join(wiersze) + znak + napisane


def _o_formularzu(a: Ankieta) -> list[str]:
    linie = [
        "To dane do zlecenia, a nie zgoda: o wysłanie, płatność i usunięcie narzędzie zapyta osobno. Dokończ teraz całe "
        "zlecenie z tymi danymi, bez dopytywania o resztę."
    ]
    if a.napisal:
        linie.append(f"„{W_WIADOMOSCI}” znaczy: weź tę daną z wiadomości, a czego w niej nie ma, to pole puste.")
    if ZDECYDUJ in a.odpowiedzi:
        linie.append(f"„{ZDECYDUJ}” znaczy, że wybierasz sam i w wyniku piszesz jednym zdaniem, co przyjąłeś.")
    moje = [
        f"{p.tekst}: {p.propozycja}"
        for p, o in zip(a.pytania, a.odpowiedzi, strict=False)
        if p.propozycja and (o == CISZA or (o == W_WIADOMOSCI and not p.na_zewnatrz))
    ]
    if moje:
        linie.append(f"Twoje propozycje z formularza, do użycia tam, gdzie brakuje odpowiedzi: {'; '.join(moje)}.")
    if any(p.rodzaj == "plik" and o not in BEZ_WYBORU for p, o in zip(a.pytania, a.odpowiedzi, strict=False)):
        linie.append("Dołączone pliki masz w plikach tego zlecenia (plik_czytaj).")
    tajne = {o for p, o in zip(a.pytania, a.odpowiedzi, strict=False) if p.cel}
    if ZAPISANE in tajne:
        linie.append(
            f"„{ZAPISANE}”: zaloguj się teraz przez przegladarka_zaloguj. Hasła nie zobaczysz i o nie nie pytasz."
        )
    if ODMOWA in tajne:
        linie.append(
            f"„{ODMOWA}”: osoba nie chce albo nie może go teraz podać. Nie proś o nie drugi raz. Zrób resztę, a w wyniku "
            "powiedz, co czeka na logowanie i że hasło może dodać w każdej chwili w Hasłach Kamila."
        )
    if KLUCZ_ZAPISANY in tajne:
        linie.append(
            f"„{KLUCZ_ZAPISANY}”: usługa już działa, użyj jej teraz. Klucza nie zobaczysz i o niego nie pytasz."
        )
    if BEZ_KLUCZA in tajne:
        linie.append(
            f"„{BEZ_KLUCZA}”: osoba nie chce albo nie może go teraz podać. Nie proś o niego drugi raz. Zrób resztę, a w "
            "wyniku powiedz, co czeka na klucz i że można go wpisać w Ustawienia → Aplikacje i poczta."
        )
    if W_WIADOMOSCI in tajne:
        linie.append(
            "O hasło ani klucz nie pytaj w rozmowie i nie powtarzaj go, gdyby był w wiadomości: poradź wtedy ją usunąć. "
            "Czy hasło jest już w Hasłach Kamila, pokaże przegladarka_zaloguj, a czy działa klucz: aplikacja_testuj."
        )
    if a.na_kanale:
        linie.append(
            "Formularz jest prywatny: inni na kanale nie widzą tych danych. Na kanał przepisz tylko to, co jest częścią "
            "wyniku, o który człowiek prosił."
        )
    return linie


def slowa_czlowieka(a: Ankieta, zadanie: str, od: int = 0) -> str:
    """Co po odpowiedziach napisał sam człowiek: wpisane odpowiedzi, wiadomość zamiast kliknięcia i słowa zlecenia.
    Pytania i propozycje ułożył Kamil, więc kliknięta propozycja prowadzi pracę dalej, ale nie jest zgodą. Pole
    formularza to dana (ktoś wpisze w nim „tak” albo „wyślij do Ani” jako treść), więc też nią nie jest.

    `od`: tyle pierwszych odpowiedzi trwająca praca już ma. Wpisane, na których coś już wyszło, też się nie liczą."""
    from openkamil.rozmowa import przytoczone  # tu, bo rozmowa sama korzysta z pytań

    if a.formularz:
        return "\n".join(przytoczone.slowa((a.napisal, zadanie)))

    wpisane = [
        o
        for p, o in list(zip(a.pytania, a.odpowiedzi, strict=False))[max(od, a.zuzyte) :]
        if o not in (*p.opcje, p.propozycja) and o not in BEZ_WYBORU
    ]
    return "\n".join(przytoczone.slowa((*wpisane, a.napisal, zadanie)))


def wybrane(polecenie: str) -> tuple[str, ...]:
    """Odpowiedzi z karty albo formularza w poleceniu po nich. To wybór człowieka (pora, miejsce wyniku), ale nie jego
    zgoda."""
    if not polecenie.startswith(_NAGLOWKI):
        return ()
    wiersze = polecenie.split(ZLECENIE, 1)[0].split("\n")
    odpowiedzi = (w.rsplit(" → ", 1)[1].strip() for w in wiersze if w.startswith("- ") and " → " in w)
    return tuple(o for o in odpowiedzi if o not in BEZ_WYBORU)


def pary(polecenie: str) -> tuple[tuple[str, str], ...]:
    """Pytania z karty z odpowiedzią człowieka, bez „Nie wiem” i „Zdecyduj sam”. Wiadomość napisana zamiast kliknięcia
    nie wchodzi: to zwykłe słowa osoby. Pól formularza tu nie ma: z tych par czyta się zgodę."""
    return _pary(polecenie) if polecenie.startswith(NAGLOWEK) else ()


def klikniete(polecenie: str) -> tuple[str, ...]:
    """Odpowiedzi z karty bez danych z formularza: tylko one mogą znaczyć „tak, zrób to”."""
    return tuple(o for _, o in pary(polecenie))


def _pary(polecenie: str) -> tuple[tuple[str, str], ...]:
    karta = polecenie.split(ZLECENIE, 1)[0].split(f"\n{NAPISAL}\n", 1)[0]
    wiersze = (w[2:].rsplit(" → ", 1) for w in karta.split("\n") if w.startswith("- ") and " → " in w)
    return tuple((p.strip(), o.strip()) for p, o in wiersze if o.strip() not in BEZ_WYBORU)


def wszystkie_pary(polecenie: str) -> tuple[tuple[str, str], ...]:
    """`pary` ze wszystkich kart tego zlecenia, od pierwszej: po drugiej karcie w poleceniu jest też poprzednia."""
    wynik: tuple[tuple[str, str], ...] = ()
    while polecenie.startswith(_NAGLOWKI):
        wynik = pary(polecenie) + wynik
        if (dalej := zadanie_z(polecenie)) == polecenie:
            break
        polecenie = dalej
    return wynik


def bez_pytan(polecenie: str) -> tuple[str, ...]:
    """Polecenie po karcie bez pytań Kamila: zlecenie, odpowiedzi i to, co osoba napisała. Pytanie ułożył Kamil, więc
    nie czytamy go jako jej prośby. Danych z formularza też nie. Inny tekst bez zmian."""
    if not polecenie.startswith(_NAGLOWKI):
        return (polecenie,)
    zlecenie = polecenie
    while (dalej := zadanie_z(zlecenie)) != zlecenie:
        zlecenie = dalej
    odpowiedzi = [o for _, o in wszystkie_pary(polecenie)]
    napisane = dict.fromkeys(n for _, _, n in z_karty(polecenie) if n)
    if n := napisane_zamiast(polecenie):
        napisane[n] = None
    return (*([] if zlecenie.startswith(_NAGLOWKI) else [zlecenie]), *odpowiedzi, *napisane)


def napisane_zamiast(polecenie: str) -> str:
    """Co osoba napisała w wątku, zamiast wypełnić formularz."""
    if not polecenie.startswith(NAGLOWEK_FORMULARZA):
        return ""
    return polecenie.split(ZLECENIE, 1)[0].partition(f"\n{NAPISAL}\n„")[2].partition("”\nTo dane do zlecenia")[0]


def z_karty(polecenie: str) -> tuple[tuple[str, str, str], ...]:
    """(pytanie, odpowiedź, co osoba napisała zamiast kliknąć) dla każdego pytania z karty z odpowiedzią."""
    if not polecenie.startswith(NAGLOWEK):
        return ()
    karta, _, napisane = polecenie.split(ZLECENIE, 1)[0].partition(f"\n{NAPISAL}\n„")
    napisane = napisane.rpartition("”\n")[0]
    wiersze = [w for w in karta.split("\n") if w.startswith(("- ", "• "))]
    wolne = [w[2:].rpartition(" → ") for w in wiersze if w.startswith("- ")]  # „•”: już wykorzystane (`zuzyj`)
    if napisane and len(wiersze) != 1:
        return tuple((p, o, "") for p, _, o in wolne if o not in BEZ_WYBORU)
    return tuple((p, o, napisane) for p, _, o in wolne if o not in (*STALE, CISZA, CZEKAM, PUSTE))


def slowa_z_wyborem(slowa: tuple[str, ...], polecenie: str) -> tuple[str, ...]:
    """Słowa osoby razem z tym, co kliknęła na karcie: tam, gdzie chodzi o jej wybór (pora, miejsce, osoba, dane), a nie
    o zgodę. Bez słów osoby w ogóle (`()`: zleca ktoś inny albo stałe zadanie) nic nie dodaje."""
    klik = wybrane(polecenie)
    if not klik or not slowa:
        return slowa
    return ("\n".join(t for t in (*klik, slowa[0]) if t), *slowa[1:])


def o_co_prosi(tekst: str) -> str:
    """Treść zlecenia bez poleceń programu: samo zadanie i to, co już ustalono na kartach. Dla oceny, czy nowa wiadomość
    to zmiana do niego (poprawka.py): z instrukcją po karcie model nie widzi, czego zadanie dotyczy."""
    from openkamil import uwaga

    ustalone: list[str] = []
    while (tekst := uwaga.zadanie_z(tekst)).startswith(_NAGLOWKI) and ZLECENIE in tekst:
        karta, reszta = tekst.split(ZLECENIE, 1)
        napisane = karta.partition(f"\n{NAPISAL}\n„")[2].rpartition("”\n")[0]
        ustalone += [f"{p} → {o}" for p, o in _pary(tekst)] + ([napisane] if napisane else [])
        tekst = reszta
    return f"{tekst} (już ustalone: {'; '.join(ustalone)})" if ustalone else tekst


def zadanie_z(tekst: str) -> str:
    """Oryginalne zlecenie z polecenia po odpowiedziach (kolejna runda pytań dotyczy tego samego zadania)."""
    if tekst.startswith(_NAGLOWKI) and ZLECENIE in tekst:
        return tekst.split(ZLECENIE, 1)[1]
    return tekst


def zwolnij(a: Ankieta) -> None:
    """Katalog sesji nie jest już potrzebny (Kamil dokończył albo ankieta wygasła)."""
    if a.wznowienie is not None:
        shutil.rmtree(a.wznowienie.katalog, ignore_errors=True)
    if a.pliki is not None:
        shutil.rmtree(a.pliki, ignore_errors=True)


def _sprzataj() -> None:
    granica = time.time() - WAZNOSC_S
    for k in [k for k, a in _ankiety.items() if a.utworzono < granica]:
        a = _ankiety.pop(k)
        a.stan = WYGASLO if a.stan == CZEKA else a.stan
        zwolnij(a)
