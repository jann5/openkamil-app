"""Pytania Kamila do człowieka: karta z pytaniami, jedno po drugim, z odpowiedziami do kliknięcia.

Kamil pyta narzędziem pytania_zadaj, gdy bez decyzji człowieka nie zrobi zlecenia dobrze. Każde pytanie ma 2–4 krótkie
odpowiedzi do kliknięcia, a OpenKamil dokłada zawsze „Nie wiem”, „Zdecyduj sam” i pole na własną odpowiedź. Karta
pokazuje jedno pytanie naraz; po ostatniej odpowiedzi Kamil dostaje wszystkie odpowiedzi i dokańcza zlecenie w tej samej
sesji programu dostawcy (gdy się da) albo od nowa z historią wątku.

Model danych nie zależy od komunikatora: Slack rysuje go blokami Block Kit, a Teams i aplikacja dostaną ten sam słownik
(`slownik`) do kart Adaptive Cards. Odpowiada tylko osoba, która zleciła zadanie (ta sama zasada co przy szkicach).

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
MAX_OBOK = 400  # znaków wiadomości spoza wątku karty na jedno czekające pytanie
MAX_WLASNA = 1000
CZEKA, GOTOWE, WYGASLO = "czeka", "gotowe", "wygaslo"
WAZNOSC_S = 7 * 24 * 3600  # pytanie z piątku działa jeszcze w poniedziałek (tyle samo czeka karta zgody)
BEZ_WATKU_S = 24 * 3600  # tak długo zwykła wiadomość w rozmowie prywatnej, poza wątkiem karty, jest odpowiedzią na nią
NIE_MA = "Ta karta z pytaniami już nie działa. Napisz mi odpowiedź w tym wątku, a dokończę zadanie."
NAGLOWEK = "Człowiek odpowiedział na Twoje pytania z karty:"
ZLECENIE = "\nZlecenie: "
W_WIADOMOSCI = "(odpowiedź w wiadomości w wątku)"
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
    # Ustawia warstwa rozmowy, gdy ankieta ma kartę na czacie:
    miejsce: Miejsce | None = None
    zadanie: str = ""
    wiadomosc: str | None = None  # karta na czacie (w Slacku ts wiadomości)
    wznowienie: Wznowienie | None = None
    wznow: Callable[[Ankieta], None] | None = None  # po ostatniej odpowiedzi: Kamil dokańcza zadanie
    odswiez: Callable[[Ankieta], None] | None = None  # karta pokazuje następne pytanie albo komplet odpowiedzi
    zapis: Callable[[], None] | None = None  # stan karty przy zleceniu, żeby przetrwała restart (karty_po_restarcie.py)

    @property
    def nr(self) -> int:
        """Indeks bieżącego pytania (0…); równy liczbie pytań, gdy wszystkie mają odpowiedź."""
        return len(self.odpowiedzi)

    @property
    def biezace(self) -> Pytanie | None:
        return self.pytania[self.nr] if self.nr < len(self.pytania) else None

    def slownik(self) -> dict:
        """Wspólny model karty dla każdego komunikatora (Slack, Teams, aplikacja)."""
        return {
            "id": self.id,
            "stan": self.stan,
            "biezace": self.nr,
            "stale": list(STALE),
            "pytania": [
                {
                    "tekst": p.tekst,
                    "opcje": list(p.opcje),
                    "odpowiedz": self.odpowiedzi[i] if i < len(self.odpowiedzi) else None,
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


def zapisz(pytania: tuple[Pytanie, ...], kto: str, osoba: str, en: bool = False) -> Ankieta:
    with _blokada:
        _sprzataj()
        a = Ankieta(secrets.token_hex(4), pytania, kto, osoba, time.time(), en=en)
        _ankiety[a.id] = a
        return a


def przywroc(a: Ankieta) -> None:
    """Karta sprzed ponownego uruchomienia (karty_po_restarcie.py)."""
    with _blokada:
        _ankiety.setdefault(a.id, a)


def ankieta(id_: str) -> Ankieta | None:
    with _blokada:
        return _ankiety.get(id_)


def czekajace(ids: list[str] | tuple[str, ...]) -> list[Ankieta]:
    with _blokada:
        return [a for i in dict.fromkeys(ids) if (a := _ankiety.get(i)) is not None and a.stan == CZEKA]


def czekajace_na(kto: str) -> list[Ankieta]:
    """Pytania, na które czeka odpowiedź tej osoby (Biurko)."""
    with _blokada:
        return [a for a in _ankiety.values() if a.stan == CZEKA and kto in (a.kto, a.osoba)]


def odcisk() -> tuple:
    """Zmienia się z każdym pytaniem i odpowiedzią (biurko.puls)."""
    with _blokada:
        return tuple((a.id, a.nr, a.wiadomosc) for a in _ankiety.values() if a.stan == CZEKA)


def zapamietaj_sesje(id_: str, w: Wznowienie) -> None:
    with _blokada:
        if (a := _ankiety.get(id_)) is not None:
            a.wznowienie = w


def przypisz(
    id_: str,
    *,
    miejsce: Miejsce,
    zadanie: str,
    wznow: Callable[[Ankieta], None],
    odswiez: Callable[[Ankieta], None] | None,
) -> Ankieta | None:
    """Ankieta dostała kartę na czacie: od teraz odpowiedzi idą przez `odpowiedz`."""
    with _blokada:
        a = _ankiety.get(id_)
        if a is None or a.stan != CZEKA:
            return None
        a.miejsce, a.zadanie, a.wznow, a.odswiez = miejsce, zadanie, wznow, odswiez
        return a


def odpowiedz(id_: str, nr: int, tresc: str, kto: str) -> Wynik:
    """Jedna odpowiedź na pytanie `nr` (kliknięta albo wpisana). Działa raz na pytanie i tylko dla zlecającego.

    Po ostatniej odpowiedzi karta pokazuje komplet, a Kamil dokańcza zadanie."""
    tresc = _czysty(tresc, MAX_WLASNA)
    with _blokada:
        a = _ankiety.get(id_)
        if a is None:
            return Wynik(False, NIE_MA)
        if kto not in (a.kto, a.osoba):
            return Wynik(False, "Na te pytania odpowiada osoba, która zleciła zadanie.", a)
        if a.stan != CZEKA:
            return Wynik(False, "Na te pytania już odpowiedziano.", a)
        if nr != a.nr:
            return Wynik(False, "To pytanie ma już odpowiedź.", a)
        if not tresc:
            return Wynik(False, "Wpisz odpowiedź albo kliknij jedną z propozycji.", a)
        a.odpowiedzi.append(tresc)
        koniec = a.nr >= len(a.pytania)
        if koniec:
            a.stan = GOTOWE
    _po_odpowiedzi(a, koniec)
    return Wynik(True, "Dzięki.", a)


def _rozmowa(m: Miejsce) -> tuple[str, str, str]:
    return (m.kanal, m.zespol, m.rozmowa)


def krotka_obok(a: Ankieta, slowa: str) -> bool:
    """O tym, czy wiadomość spoza wątku to odpowiedź, rozstrzyga model, także długa: prawdziwe odpowiedzi mają często
    paragraf, a pomyłkę widać pod wiadomością. Ta zapora łapie tylko całe opisy spraw (na każde czekające pytanie)."""
    return len(" ".join((slowa or "").split())) <= MAX_OBOK * max(1, len(a.pytania) - a.nr)


def odpowiedz_wiadomoscia(
    miejsce: Miejsce, kto: str, tresc: str, *, cala_rozmowa: bool = False, karta: str = ""
) -> Ankieta | None:
    """Wiadomość zlecającego w wątku, w którym czeka jego karta pytań: zamyka kartę jak komplet odpowiedzi.

    Pytania bez kliknięcia dostają „odpowiedź w wiadomości”, a Kamil dostaje całą wiadomość dosłownie (bez zgadywania
    po naszej stronie, na które pytanie odpowiada). `cala_rozmowa`: karta w dowolnym wątku tej rozmowy (rozmowa
    prywatna, w której każda wiadomość zaczyna nowy wątek). `karta`: tylko ta (oceniona, a nie nowsza, która doszła
    w czasie oceny). None: nie ma takiej karty, wiadomość idzie dalej jak zwykle."""
    tresc = (tresc or "").strip()[: MAX_WLASNA * 4]
    if not tresc:
        return None
    swieze = time.time() - BEZ_WATKU_S
    with _blokada:
        _sprzataj()
        pasuje = [
            a
            for a in _ankiety.values()
            if a.stan == CZEKA
            and a.wznow is not None
            and a.miejsce is not None
            and kto in (a.kto, a.osoba)
            and (not karta or a.id == karta)
            and (
                a.miejsce == miejsce
                or (cala_rozmowa and a.utworzono > swieze and _rozmowa(a.miejsce) == _rozmowa(miejsce))
            )
        ]
        if not pasuje:
            return None
        a = max(pasuje, key=lambda x: x.utworzono)
        a.odpowiedzi.extend([W_WIADOMOSCI] * (len(a.pytania) - a.nr))
        a.napisal, a.stan = tresc, GOTOWE
    _po_odpowiedzi(a, True)
    return a


def czeka_w_rozmowie(miejsce: Miejsce, kto: str) -> Ankieta | None:
    """Najnowsza świeża karta pytań tej osoby z innego wątku tej rozmowy: zwykła wiadomość prywatna może na nią
    odpowiadać, ale może też być osobną sprawą (poprawka.py)."""
    swieze = time.time() - BEZ_WATKU_S
    with _blokada:
        _sprzataj()
        pasuje = [
            a
            for a in _ankiety.values()
            if a.stan == CZEKA
            and a.wznow is not None
            and a.miejsce is not None
            and kto in (a.kto, a.osoba)
            and a.miejsce != miejsce
            and a.utworzono > swieze
            and _rozmowa(a.miejsce) == _rozmowa(miejsce)
        ]
        return max(pasuje, key=lambda x: x.utworzono, default=None)


def opis_dla_oceny(a: Ankieta) -> str:
    """Karta na liście otwartych zleceń dla modelu (poprawka.py)."""
    pytania = " ".join(f"„{p.tekst[:200]}”" for p in a.pytania[a.nr :])
    return f"{a.zadanie[:300]} (Kamil czeka na odpowiedź na pytania: {pytania})"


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
    if odpowiedz in p.opcje or odpowiedz in STALE:
        return odpowiedz
    if odpowiedz == W_WIADOMOSCI:
        return (wlasne_slowa.ta_odpowiedz(a.napisal, p.opcje) if len(a.pytania) == 1 else None) or odpowiedz
    return wlasne_slowa.ta_odpowiedz(odpowiedz, p.opcje) or odpowiedz


def polecenie_wznowienia(a: Ankieta) -> str:
    """Odpowiedzi dla Kamila: każde pytanie z odpowiedzią i co znaczą „Nie wiem” i „Zdecyduj sam”."""
    linie = [NAGLOWEK]
    for p, o in zip(a.pytania, a.odpowiedzi, strict=False):
        linie.append(f"- {p.tekst} → {_jak_klikniecie(a, p, o)}")
    if a.napisal:
        linie.append(f"{NAPISAL}\n„{a.napisal}”")
    linie.append(
        f"„{NIE_WIEM}” znaczy, że człowiek tego nie wie: przyjmij rozsądne założenie i napisz je jednym zdaniem. "
        f"„{ZDECYDUJ}” znaczy, że wybierasz sam. Teraz dokończ całe zlecenie bez kolejnych pytań, chyba że bez "
        "odpowiedzi naprawdę nie da się go zrobić."
    )
    if a.zadanie:
        return "\n".join(linie) + ZLECENIE + a.zadanie[:3000]
    return "\n".join(linie)


def slowa_czlowieka(a: Ankieta, zadanie: str) -> str:
    """Co po odpowiedziach napisał sam człowiek: wpisane odpowiedzi, wiadomość zamiast kliknięcia i słowa zlecenia.
    Pytania i propozycje ułożył Kamil, więc kliknięta propozycja prowadzi pracę dalej, ale nie jest zgodą."""
    from openkamil.rozmowa import przytoczone  # tu, bo rozmowa sama korzysta z pytań

    wpisane = [
        o
        for p, o in zip(a.pytania, a.odpowiedzi, strict=False)
        if o not in p.opcje and o not in STALE and o != W_WIADOMOSCI
    ]
    return "\n".join(przytoczone.slowa((*wpisane, a.napisal, zadanie)))


def wybrane(polecenie: str) -> tuple[str, ...]:
    """Odpowiedzi z karty w poleceniu po niej. To wybór człowieka (pora, miejsce wyniku), ale nie jego zgoda."""
    if not polecenie.startswith(NAGLOWEK):
        return ()
    wiersze = polecenie.split(ZLECENIE, 1)[0].split("\n")
    odpowiedzi = (w.rsplit(" → ", 1)[1].strip() for w in wiersze if w.startswith("- ") and " → " in w)
    return tuple(o for o in odpowiedzi if o not in (*STALE, W_WIADOMOSCI))


def pary(polecenie: str) -> tuple[tuple[str, str], ...]:
    """Pytania z karty z odpowiedzią człowieka, bez „Nie wiem” i „Zdecyduj sam”. Wiadomość napisana zamiast kliknięcia
    nie wchodzi: to zwykłe słowa osoby."""
    if not polecenie.startswith(NAGLOWEK):
        return ()
    karta = polecenie.split(ZLECENIE, 1)[0].split(f"\n{NAPISAL}\n", 1)[0]
    wiersze = (w[2:].rsplit(" → ", 1) for w in karta.split("\n") if w.startswith("- ") and " → " in w)
    return tuple((p.strip(), o.strip()) for p, o in wiersze if o.strip() not in (*STALE, W_WIADOMOSCI))


def wszystkie_pary(polecenie: str) -> tuple[tuple[str, str], ...]:
    """`pary` ze wszystkich kart tego zlecenia, od pierwszej: po drugiej karcie w poleceniu jest też poprzednia."""
    wynik: tuple[tuple[str, str], ...] = ()
    while polecenie.startswith(NAGLOWEK):
        wynik = pary(polecenie) + wynik
        if (dalej := zadanie_z(polecenie)) == polecenie:
            break
        polecenie = dalej
    return wynik


def bez_pytan(polecenie: str) -> tuple[str, ...]:
    """Polecenie po karcie bez pytań Kamila: zlecenie, odpowiedzi i to, co osoba napisała. Pytanie ułożył Kamil, więc
    nie czytamy go jako jej prośby. Inny tekst bez zmian."""
    if not polecenie.startswith(NAGLOWEK):
        return (polecenie,)
    zlecenie = polecenie
    while (dalej := zadanie_z(zlecenie)) != zlecenie:
        zlecenie = dalej
    odpowiedzi = [o for _, o in wszystkie_pary(polecenie)]
    napisane = dict.fromkeys(n for _, _, n in z_karty(polecenie) if n)
    return (*([] if zlecenie.startswith(NAGLOWEK) else [zlecenie]), *odpowiedzi, *napisane)


def z_karty(polecenie: str) -> tuple[tuple[str, str, str], ...]:
    """(pytanie, odpowiedź, co osoba napisała zamiast kliknąć) dla każdego pytania z karty z odpowiedzią."""
    if not polecenie.startswith(NAGLOWEK):
        return ()
    karta, _, napisane = polecenie.split(ZLECENIE, 1)[0].partition(f"\n{NAPISAL}\n„")
    napisane = napisane.rpartition("”\n")[0]
    wiersze = [w[2:].rpartition(" → ") for w in karta.split("\n") if w.startswith("- ")]
    if napisane and len(wiersze) != 1:
        return tuple((p, o, "") for p, _, o in wiersze if o not in (*STALE, W_WIADOMOSCI))
    return tuple((p, o, napisane) for p, _, o in wiersze if o not in STALE)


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
    while (tekst := uwaga.zadanie_z(tekst)).startswith(NAGLOWEK) and ZLECENIE in tekst:
        karta, reszta = tekst.split(ZLECENIE, 1)
        napisane = karta.partition(f"\n{NAPISAL}\n„")[2].rpartition("”\n")[0]
        ustalone += [f"{p} → {o}" for p, o in pary(tekst)] + ([napisane] if napisane else [])
        tekst = reszta
    return f"{tekst} (już ustalone: {'; '.join(ustalone)})" if ustalone else tekst


def zadanie_z(tekst: str) -> str:
    """Oryginalne zlecenie z polecenia po odpowiedziach (kolejna runda pytań dotyczy tego samego zadania)."""
    if tekst.startswith(NAGLOWEK) and ZLECENIE in tekst:
        return tekst.split(ZLECENIE, 1)[1]
    return tekst


def zwolnij(a: Ankieta) -> None:
    """Katalog sesji nie jest już potrzebny (Kamil dokończył albo ankieta wygasła)."""
    if a.wznowienie is not None:
        shutil.rmtree(a.wznowienie.katalog, ignore_errors=True)


def _sprzataj() -> None:
    granica = time.time() - WAZNOSC_S
    for k in [k for k, a in _ankiety.items() if a.utworzono < granica]:
        a = _ankiety.pop(k)
        a.stan = WYGASLO if a.stan == CZEKA else a.stan
        zwolnij(a)
