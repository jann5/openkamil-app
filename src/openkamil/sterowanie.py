"""Sterowanie zleceniem w toku: „Zatrzymaj” i nowsze słowa osoby w trakcie pracy (dopisek, poprawiona lub usunięta wiadomość, dosłany plik).

Kolejka zleceń (a w oknie aplikacji i na telefonie samo zlecenie) daje każdemu zleceniu jeden obiekt `Sterowanie`.
Wykonawca rejestruje w nim procesy programu AI (`przy_starcie`), sprawdza `zatrzymane` między przebiegami i odbiera
zmiany. Zmiana jest „dostarczona” dopiero, gdy model dostał ją jako wiadomość od nas albo od osoby, a przebieg się udał:

1. Na żywo: program AI, który przyjmuje wiadomości w trakcie pracy (Claude Code), dostaje ją od razu na wejście
   i potwierdza, że ją wziął (`potwierdz`).
2. W wyniku narzędzia Kamila (`odbierz`), gdy programu na żywo nie ma. To tylko wczesna informacja: model może takiej
   treści nie zobaczyć (ChatGPT sam wybiera, co z wyniku czyta) albo ją pominąć. Dostarczona jeszcze nie jest.
3. W dalszej turze tej samej sesji (`do_tury`, `po_turze`): wszystko niedostarczone, zanim zlecenie się skończy.

Zanim narzędzie coś wyśle albo zmieni, pyta `przed_wysylka`: nowsze słowa, których model mógł jeszcze nie uwzględnić,
wstrzymują to działanie, a model dostaje je w wyniku i decyduje jeszcze raz.

Kolejka zleceń zapisuje zmiany przy zleceniu (`przy_zmianie`), więc po restarcie (`wczytaj`) żadna nie ginie.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.czynnosci import Czynnosc
    from openkamil.oddawanie import NieOddane
    from openkamil.przerwanie import Przerwanie

log = logging.getLogger(__name__)

# Narzędzia z jednej odpowiedzi modelu idą jedno po drugim w ułamkach sekund, a on widzi wyniki dopiero po wszystkich.
OKNO_SERII_S = 3.0
# Najdłużej tyle praca czeka z wysyłką i z końcem na rozstrzygnięcie, czy nowa wiadomość to poprawka do niej.
CZEKAJ_NA_OCENE_S = 50.0
MAX_CZYNNOSCI = 60
MAX_FORMULARZ = 12000  # znaków danych z formularza dołożonych w trakcie pracy


class Zmiana(str):
    """Nowsze słowa człowieka do zlecenia: napis to treść dla modelu, `slowa` to część, która jest jego słowami (liczy
    się do zgody wprost), a `cofa` to jego wcześniejsza wiadomość, która już nie obowiązuje (poprawiona, usunięta).
    `kiedy`: kiedy przyszły (po restarcie: kiedy praca dostała je od nowa)."""

    slowa: str
    cofa: str
    dostarczona: bool
    kiedy: datetime
    pokazana: float | None  # kiedy pierwszy raz weszła w wynik narzędzia (time.monotonic)
    wstrzymane: set[str]  # działania, które już przez nią stanęły (to samo drugi raz przechodzi)
    obudzila: bool  # przerwała już czekanie na pomocników (`obudz`)
    karta: bool  # odpowiedzi z karty pytań: kliknięcia znaczą to samo co w pracy wznowionej po karcie
    ankieta: str  # numer karty albo formularza, z którego przyszła („”: zwykła wiadomość)
    ile: int  # ile odpowiedzi z tej karty praca ma razem z nią
    zuzyta: bool  # jej „tak” albo wpisane słowa już coś wysłały: drugi raz się nie liczą

    def __new__(
        cls,
        tekst: str,
        slowa: str | None = None,
        cofa: str = "",
        dostarczona: bool = False,
        karta: bool = False,
        ankieta: str = "",
        ile: int = 0,
        zuzyta: bool = False,
    ):
        z = super().__new__(cls, tekst)
        z.slowa = str(tekst) if slowa is None else slowa
        z.cofa, z.dostarczona, z.kiedy = cofa, dostarczona, datetime.now(UTC)
        z.pokazana, z.wstrzymane, z.obudzila, z.karta = None, set(), False, karta
        z.ankieta, z.ile, z.zuzyta = ankieta, ile, zuzyta
        return z

    def zapis(self) -> dict:
        karta = {"karta": True} if self.karta else {}
        if self.ankieta:
            karta |= {"ankieta": self.ankieta, "ile": self.ile, **({"zuzyta": True} if self.zuzyta else {})}
        return {"tekst": str(self), "slowa": self.slowa, "cofa": self.cofa, "dostarczona": self.dostarczona, **karta}


def _bez_wzmianki(t: str) -> str:
    return " ".join(t.replace("@Kamil", " ").split())


def _akapity(t: str) -> list[str]:
    """Akapity wiadomości bez pustych. Dopisek do czekającego zlecenia dochodzi do niego jako osobny akapit."""
    return [a.strip() for a in t.split("\n\n") if _bez_wzmianki(a)]


def _podmien(wiadomosc: str, cofnieta: list[str], nowe: str) -> str | None:
    """`wiadomosc` z `nowe` w miejscu cofniętych akapitów (całych i po kolei). None: nie ma ich tutaj. Fragment się
    nie liczy: cofnięte „ok” nie rusza zdania, które ma te litery w środku."""
    akapity = _akapity(wiadomosc)
    klucze = [_bez_wzmianki(a) for a in akapity]
    n = len(cofnieta)
    for i in range(len(akapity) - n + 1):
        if klucze[i : i + n] == cofnieta:
            return "\n\n".join([*akapity[:i], *([nowe] if nowe else []), *akapity[i + n :]])
    return None


def slowa_po_zmianach(
    slowa: tuple[str, ...], zmiany: list[str], czysc: Callable[[str], str] | None = None
) -> tuple[str, ...]:
    """Słowa osoby do zgody wprost po zmianach. Cofnięta wiadomość przestaje się liczyć (poprawiona zajmuje jej
    miejsce), nowe słowa dochodzą na końcu. Pierwsza pozycja to bieżące zlecenie: gdy nic z niej nie zostaje, zostaje
    pusta, żeby starsza wiadomość nie zaczęła udawać bieżącej.

    `czysc` zostawia z nowszych wiadomości to, co osoba napisała sama: przekazana dalej cudza treść to nie jej zgoda."""
    if czysc is None:
        from openkamil.rozmowa import przytoczone  # tu, bo pakiet rozmowa sam korzysta ze sterowania

        czysc = przytoczone.bez
    wynik = list(slowa)
    for z in zmiany:
        nowe = czysc(str(getattr(z, "slowa", z)))
        if cofnieta := [_bez_wzmianki(a) for a in _akapity(czysc(getattr(z, "cofa", "")))]:
            po, podmienione = [], False
            for i, s in enumerate(wynik):
                zmienione = _podmien(s, cofnieta, "" if podmienione else nowe)
                if zmienione is None:
                    po.append(s)
                    continue
                podmienione = True
                if zmienione or i == 0:
                    po.append(zmienione)
            wynik = po
            if podmienione:
                continue
        if nowe and nowe not in wynik:
            wynik.append(nowe)
    return tuple(wynik)


NOWSZE = "Potem w tym wątku (nowsze, przy różnicy wygrywa):"


def tresc_po_zmianach(tekst: str, zmiany: list[str], czysc: Callable[[str], str] | None = str) -> str:
    """Treść zlecenia w obecnym brzmieniu, dla tego, co czyta ją po pracy (przegląd, pamięć): poprawiona wiadomość
    w miejscu starej, a dopisane później wyraźnie oznaczone jako nowsze. Domyślnie całość, bo to do czytania;
    `czysc=None` zostawia tylko to, co osoba napisała sama."""
    biezace, *nowsze = slowa_po_zmianach((tekst,), zmiany, czysc=czysc)
    return "\n\n".join(x for x in (biezace, *(f"{NOWSZE} {n}" for n in nowsze)) if x)


def zadanie_z_reszty(zmiany: list[str]) -> str:
    """Treść osobnego zadania ze zmian, których nie udało się dać w tej samej sesji. Idą tu tylko słowa, które nadal
    obowiązują: cofniętej wiadomości nie cytujemy, żeby nie liczyła się jako polecenie ani zgoda. Zużyte „tak” z karty
    też nie wraca jako zgoda."""
    from openkamil import pytania  # tu, bo pytania nie muszą wczytywać się z każdym sterowaniem

    czesci = [
        f"{getattr(z, 'slowa', z)}\n(Poprawiłem albo usunąłem wcześniejszą wiadomość w tym wątku.)".strip()
        if getattr(z, "cofa", "")
        else pytania.z_zuzytymi(str(z))
        if getattr(z, "zuzyta", False)
        else str(z)
        for z in zmiany
        if not getattr(z, "cofa", "") or getattr(z, "slowa", "")  # samo usunięcie: nie ma czego robić od nowa
    ]
    return "\n\n".join(czesci)


def slowa_z_reszty(zmiany: list[str]) -> str:
    """Co z `zadanie_z_reszty` napisał sam człowiek i nadal obowiązuje. Bez opisów OpenKamila i cofniętych wiadomości."""
    return "\n\n".join(s for s in slowa_po_zmianach(("",), zmiany) if s)


# (tekst dla modelu, wołane gdy go dostał, wołane gdy już nie dostanie)
_Zawiadomienie = tuple[str, Callable[[], None], Callable[[], None]]


class Sterowanie:
    def __init__(self, id_: int | None = None, *, zatrzymywalne: bool = True):
        self.id = id_
        self.zlecenie_z_okna: int | None = None  # kopia zlecenia z okna w kolejce, gdy praca nie ma `id`
        # Czy osoba ma „Zatrzymaj” (Slack, Teams, telefon). Tylko wtedy praca może trwać dłużej (wykonawca).
        self.zatrzymywalne = zatrzymywalne
        # Kto chce wiedzieć, co Kamil robi w tej chwili (okno, telefon, wiadomość „Kamil pracuje…”).
        self.przy_czynnosci: list[Callable[[Czynnosc], None]] = []
        self.przenies_postep: Callable[[], None] | None = None  # „Kamil pracuje…” pod nową wiadomość (postep.py)
        self._czynnosci: list[Czynnosc] = []  # bez powtórzeń, w kolejności (`zrobione`)
        self.zatrzymane = threading.Event()
        self.wycofane = False  # osoba usunęła swoją prośbę: zatrzymane bez propozycji „Wznów”
        self.wstrzymane = False  # „czekaj”: zatrzymane, żeby potem pójść dalej
        self.na_slowo = False  # zatrzymane przez osobę („stop”, „czekaj”, przycisk), jeszcze może stawać
        self.przy_pauzie: list[str] = []  # programy w tle, które „czekaj” zgasiło w połowie
        self.wznow_po: str | None = None  # „dalej” napisane, zanim praca zdążyła stanąć (z tym, co osoba dodała)
        self.trwa_od = time.monotonic()  # od kiedy praca trwa: miejsce krótkiej prośbie oddaje najpierw najdłuższa
        self.prosby: set[str] = set()  # krótka prośba czeka na miejsce tej pracy: „kolejka” albo „konto”
        self._lock = threading.Lock()
        self._zapis_lock = threading.Lock()
        self._procesy: list[subprocess.Popen] = []
        self._czekajace: list[Zmiana] = []  # model jeszcze ich nie dostał
        self._w_drodze: dict[str, list[Zmiana]] = {}  # wysłane do programu na żywo, jeszcze bez potwierdzenia
        self._pokazane: list[Zmiana] = []  # dołożone do wyniku narzędzia: nadal niedostarczone
        self._dawne: list[Zmiana] = []  # dostarczone w poprzedniej próbie (`wczytaj`)
        self._w_turze: list[Zmiana] = []  # w poleceniu przebiegu, który trwa
        self._na_zywo: Callable[[str, str], None] | None = None  # (id, tekst) na wejście działającego programu AI
        # Wiadomości od OpenKamila (skończył się program w tle), osobno od słów osoby: nie są zgodą ani dopiskiem.
        self._zawiadomienia: list[_Zawiadomienie] = []
        self._zawiadomienia_w_drodze: dict[str, _Zawiadomienie] = {}
        self._nie_doszly: list[Callable[[], None]] = []  # po `zamknij`: czekają, aż zlecenie ma zapisany stan
        self.przyjmij_pliki: Callable[[tuple[Path, ...]], None] | None = None  # pliki programu, który skończył
        # Odpowiedź (i pliki do pokazania) pod pytaniem zadanym w trakcie pracy; zwraca, czemu pliki nie doszły.
        self.odpisz_pod: Callable[[str, tuple], str | None] | None = None
        self.juz_oddane: Callable[[], bool] | None = None  # to zadanie dało już osobie jakiś wynik
        # „Zatrzymaj” dla wszystkiego innego tej osoby w tym wątku (albo w podanym); oddaje, co zatrzymał.
        self.zatrzymaj_w_watku: Callable[..., list[str]] | None = None
        self.inne_watki: Callable[[], list[tuple[str, str]]] | None = None  # jej prace w innych wątkach tej rozmowy
        self.przy_dopisku: Callable[[list[str]], str | None] | None = None  # słowa osoby do zgody wprost (Praca.slowa)
        self.dopiski: list[Zmiana] = []  # wszystkie zmiany tego zlecenia, w kolejności
        self.przy_zmianie: Callable[[list[dict]], None] | None = None  # trwały zapis przy zleceniu (kolejka)
        # Długie zadanie (kolejka): sesja programu AI od pierwszej chwili, żeby po restarcie do niej wrócić, i znak, że
        # praca posunęła się naprzód, żeby próby i czekania sprzed tego kroku nie liczyły się przeciw niej.
        self.przy_sesji: Callable[[object], None] | None = None
        # Formularz (id ankiety) pokazany człowiekowi od razu, a praca idzie dalej (formularz.py). False: nie da się.
        self.przy_formularzu: Callable[[str], bool] | None = None
        # Zapis zlecenia z rozmowy w aplikacji, żeby wrócić do niej po pomocy na stronie (prosby_okna.py):
        self.okno: Callable[[], dict] | None = None
        self.daj_pliki: Callable[[Path], None] | None = None  # pliki z formularza do załączników tej pracy
        # Załączniki rozmowy z aplikacji dla pracy, która zaczęła się bez nich (formularze_okna.py):
        self.przyjmij_katalog: Callable[[Path], None] | None = None
        self.przy_postepie: Callable[[str], None] | None = None
        self.przy_przerwie: Callable[..., None] | None = None  # między przebiegami: oddaje miejsce czekającym
        self.przy_zatrzymaniu: Callable[[], None] | None = None  # „Zatrzymaj” zapisane od razu (kolejka)
        self.dociagnij: Callable[[], object] | None = None  # pobiera dosłane pliki do załączników zlecenia
        self._zamkniete = False  # praca skończona: kolejne dopiski to już nowe zlecenie
        self._w_ocenie = 0  # wiadomości osoby, o których jeszcze nie wiadomo, czy to poprawki do tej pracy
        self._ocenione = threading.Condition(self._lock)
        self.napisano: float | None = (
            None  # kiedy osoba napisała tę wiadomość (sekundy unix); None: to dalszy ciąg pracy
        )
        self.poprzednia: str | None = None  # co Kamil napisał tuż przed tą wiadomością
        self.odlozone = False  # konto AI miało wyczerpany limit, zanim praca ruszyła: kolejka odkłada zlecenie
        self.odloz_do: float | None = None  # kiedy limit się odnowi (sekundy unix), jeśli wiadomo
        self.przerwanie: Przerwanie | None = None  # dlaczego praca stanęła i co jest zrobione (openkamil.przerwanie)
        self.ok: bool | None = None  # wynik pracy według wykonawcy (None: nie wiadomo)
        self.blad: str | None = None  # co poszło nie tak, prostymi słowami (dla alarmu rutyny)
        self.slad: str | None = None  # klucz niedokończonej pracy (slad_pracy.py), gdy zlecenie nie jest z kolejki
        self.ponownie = False  # to kolejna próba przerwanej pracy (powtorki.py)
        # Wraca po zwykłej przerwie (limit, przeciążenie): ponownie tylko wtedy, gdy nie ta sama sesja modelu.
        self.po_czekaniu = False
        self.rutyna: int | None = None  # uruchomienie rutyny: wpis z wynikiem sprawdza zgodę (rutyny.zgody_rutyn)
        self.doszlo = False  # osoba ma już wynik
        self.oddane: str | None = None  # wynik rutyny, który doszedł do osoby (rutyny/przebieg.py)
        self.gotowe_pliki: tuple[Path, ...] = ()  # pliki tego wyniku, dla następnego uruchomienia
        self.zostaja: tuple[Path, ...] = ()  # zrobione w tej pracy i niewysłane człowiekowi (wybor_plikow.py)
        self.cisza: str | None = None  # rutyna skończona bez wiadomości: co sprawdzone
        self.notatka: str | None = None  # notatka Kamila dla następnego uruchomienia rutyny
        # Źródła treści spoza kanału (rutyny/pochodzenie.py), na żywo z pracy. Puste: jeszcze niczego nie czytał, więc
        # komunikat Kamila („konto AI wymaga połączenia”) niczego nie wynosi. None: nie wiadomo.
        self.pochodzenie: set[str] | None = set()
        # Co jest w wyniku według modelu (rutyna_co_w_wyniku): oferta, umowa… None: nie opisał.
        self.opisane: frozenset[str] | None = None
        self.wpis: bool | int = (
            True  # wynik rutyny jest na kanale; numer: czeka na karcie; False: dostała go tylko osoba
        )
        self.przy_odpowiedzi: Callable[[], None] | None = None  # kolejka: po restarcie nie odpisuj drugi raz
        self.pominiete: Callable[[], dict[str, int]] | None = None  # rutyna: ile pór przepadło, według powodu
        self.serwer = False  # rutyna spóźniona przez wyłączony komputer (podpowiedz_serwera.py)
        self.przechowa = False  # kolejka przechowa odpowiedź, której komunikator nie przyjął (oddawanie.py)
        self.nieoddane: NieOddane | None = None
        self.po_oddaniu: Callable[[], None] | None = None  # poprawia wiadomość „Kamil pracuje…”, gdy łącze wróci

    def popros_o_miejsce(self, kto: str) -> None:
        self.prosby.add(kto)

    def odwolaj_prosbe(self, kto: str | None = None) -> None:
        if kto is None:
            self.prosby.clear()
        else:
            self.prosby.discard(kto)

    @property
    def czy_zatrzymane(self) -> bool:
        return self.zatrzymane.is_set()

    def przy_starcie(self, proc: subprocess.Popen) -> None:
        """Program AI ruszył. Gdy zlecenie zatrzymano chwilę wcześniej, kończymy go od razu."""
        with self._lock:
            self._procesy = [p for p in self._procesy if p.poll() is None]
            self._procesy.append(proc)
        if self.zatrzymane.is_set():
            self._zakoncz(proc)

    def zatrzymaj(self) -> None:
        self.zatrzymane.set()
        if self.przy_zatrzymaniu is not None:
            try:
                self.przy_zatrzymaniu()
            except Exception:
                log.exception("zapis zatrzymania")
        with self._lock:
            procesy = list(self._procesy)
            self._ocenione.notify_all()
        for p in procesy:
            self._zakoncz(p)

    @staticmethod
    def _zakoncz(p: subprocess.Popen) -> None:
        from openkamil.providers.base import ProviderAdapter

        try:
            ProviderAdapter.stop_proc(p)
        except Exception:
            log.exception("zatrzymanie programu AI")

    def odloz(self, kiedy: float | None = None, przerwanie: Przerwanie | None = None) -> None:
        """Praca stanęła (limit, płatność, przeciążenie, logowanie, czas, awaria programu) albo nie ruszyła. Kolejka
        mówi osobie dlaczego i wraca do zlecenia sama, a gdy nie może, daje przycisk „Dokończ”."""
        self.odlozone = True
        self.odloz_do = kiedy
        self.przerwanie = przerwanie

    def wynik(self, ok: bool, blad: str | None = None) -> None:
        """Wykonawca skończył: udało się albo nie (np. konto AI bez logowania). Kolejka przekazuje to rutynie."""
        self.ok, self.blad = ok, (blad or "")[:500] or None

    def odpowiedziano(self) -> None:
        """Wynik dotarł do osoby. Kolejka zapisuje to od razu: restart chwilę później nie powtórzy pracy i odpowiedzi."""
        self.doszlo = True
        if self.przy_odpowiedzi is not None:
            try:
                self.przy_odpowiedzi()
            except Exception:
                log.exception("znacznik odpowiedzi w kolejce")

    def czynnosc(self, c: Czynnosc) -> None:
        """Kamil użył narzędzia: mówimy, co teraz robi, każdemu, kto patrzy na tę pracę."""
        if c not in self._czynnosci[-MAX_CZYNNOSCI:]:
            self._czynnosci = [*self._czynnosci[1 - MAX_CZYNNOSCI :], c]
        for pokaz in list(self.przy_czynnosci):
            try:
                pokaz(c)
            except Exception:
                log.exception("czynność do pokazania")

    def zrobione(self, *, szczegol: bool = True) -> tuple[str, ...]:
        """Czynności z tej pracy po kolei, dla tego, co po niej (krok_a_wynik.py)."""
        return tuple(dict.fromkeys(c.tekst(szczegol=szczegol) for c in self._czynnosci))

    def zapisz(self) -> None:
        if self.przy_zmianie is None:
            return
        with self._zapis_lock:  # dwie zmiany naraz: starsza migawka nie może nadpisać nowszej
            with self._lock:
                zapis = [z.zapis() for z in self.dopiski]
            try:
                self.przy_zmianie(zapis)
            except Exception:
                log.exception("zapis dopisków zlecenia")

    def wczytaj(self, zapisane: list[dict]) -> None:
        """Zmiany z poprzedniej próby (restart, „Dokończ”, limit konta). Te, które model już dostał, nie są nowe: wracana
        sesja je ma, a świeżej podajemy je jako wcześniejsze (`dawne`). Reszta czeka jak każda nowa."""
        stare = [
            Zmiana(
                z["tekst"],
                z.get("slowa"),
                z.get("cofa") or "",
                bool(z.get("dostarczona")),
                bool(z.get("karta")),
                z.get("ankieta") or "",
                int(z.get("ile") or 0),
                bool(z.get("zuzyta")),
            )
            for z in zapisane
            if z.get("tekst")
        ]
        with self._lock:
            self.dopiski[:0] = stare
            self._czekajace[:0] = [z for z in stare if not z.dostarczona]
            self._dawne = [z for z in stare if z.dostarczona]
        self.zapisz()

    def dawne(self) -> list[Zmiana]:
        """Zmiany, które model dostał w poprzedniej próbie."""
        with self._lock:
            return list(self._dawne)

    def dopisz(self, tekst: str) -> bool:
        """False: zlecenie zatrzymane albo już skończone, więc zmiana tu nie trafi."""
        z = tekst if isinstance(tekst, Zmiana) else Zmiana(tekst.strip())
        wyslij, id_ = None, ""
        with self._lock:
            if not z or self._zamkniete or self.zatrzymane.is_set():
                return False
            if not self._cofnij_niewidziane(z):
                z.dostarczona, z.kiedy = False, datetime.now(UTC)
                self.dopiski.append(z)
                wyslij = self._na_zywo
                if wyslij is None:
                    self._czekajace.append(z)
                else:
                    id_ = str(uuid.uuid4())
                    self._w_drodze[id_] = [z]
        self.zapisz()
        if wyslij is not None:
            self._wyslij(wyslij, id_, [z])
        return True

    def zawiadom(self, tekst: str, doszlo: Callable[[], None], nie_doszlo: Callable[[], None]) -> bool:
        """Wiadomość OpenKamila dla pracy w toku: na żywo albo w wyniku następnego narzędzia. False: praca już się
        kończy. `nie_doszlo`: przyjęta, ale model jej nie dostał przed końcem."""
        wpis: _Zawiadomienie = (tekst, doszlo, nie_doszlo)
        with self._lock:
            if self._zamkniete or self.zatrzymane.is_set():
                return False
            wyslij, id_ = self._na_zywo, str(uuid.uuid4())
            if wyslij is None:
                self._zawiadomienia.append(wpis)
                return True
            self._zawiadomienia_w_drodze[id_] = wpis
        try:
            wyslij(id_, tekst)
        except Exception:  # noqa: BLE001  (program właśnie się kończy: pójdzie z wynikiem narzędzia albo po końcu)
            with self._lock:
                if wraca := self._zawiadomienia_w_drodze.pop(id_, None):
                    self._zawiadomienia.append(wraca)
        return True

    def odbierz_zawiadomienia(self) -> list[str]:
        with self._lock:
            nowe, self._zawiadomienia = self._zawiadomienia, []
        for _, doszlo, _ in nowe:
            _bez_bledu(doszlo)
        return [tekst for tekst, _, _ in nowe]

    @property
    def skonczone(self) -> bool:
        """Praca skończona: nie przyjmuje już zmian, zostało tylko oddanie wyniku."""
        with self._lock:
            return self._zamkniete

    def domknij(self) -> None:
        """Wynik jest gotowy i zaraz wyjdzie: od teraz wiadomość osoby to nowe zlecenie, a nie dopisek.
        Zmiany przyjęte wcześniej, a nieuwzględnione, nadal odda `zamknij`."""
        with self._lock:
            self._zamkniete = True

    def _cofnij_niewidziane(self, z: Zmiana) -> bool:
        """Usunięta wiadomość, której model jeszcze nie widział: znika, jakby jej nie było (pod blokadą)."""
        if not z.cofa or z.slowa:
            return False
        cofnieta = _bez_wzmianki(z.cofa)
        niewidziane = [d for d in self._czekajace if _bez_wzmianki(d.slowa) == cofnieta]
        for lista in (self._czekajace, self.dopiski):
            lista[:] = [d for d in lista if all(d is not n for n in niewidziane)]
        return bool(niewidziane)

    def _wyslij(self, wyslij: Callable[[str, str], None], id_: str, teksty: list[str]) -> None:
        # Na żywo dopisek omija wynik narzędzia Kamila, który dokłada słowa osoby do zgody wprost, więc robimy to tu,
        # zanim model zdąży z nimi coś zrobić (potwierdzenie przychodzi o włos później).
        dalej = self._przekaz(teksty)
        try:
            wyslij(id_, nota_dopisku(teksty) + dalej)
        except Exception:  # noqa: BLE001  (program właśnie się kończy: dopisek pójdzie inną drogą)
            log.info("dopisek nie wszedł na żywo, czeka na kolejną drogę")
            with self._lock:
                wraca = self._w_drodze.pop(id_, None)
                if wraca:
                    self._czekajace[:0] = wraca

    def _przekaz(self, teksty: list[str]) -> str:
        """Słowa osoby do zgody wprost; wraca to, co model ma przy nich wiedzieć (np. która zgoda właśnie zniknęła)."""
        if self.przy_dopisku is not None and teksty:
            try:
                return self.przy_dopisku(list(teksty)) or ""
            except Exception:
                log.exception("słowa osoby z dopisku")
        return ""

    def odbierz(self) -> list[str]:
        """Do wyniku narzędzia: zmiany, których model jeszcze nie widział (bez tych w drodze na żywo). Zostają
        niedostarczone, więc i tak dostanie je w dalszej turze."""
        with self._lock:
            nowe, self._czekajace = self._czekajace, []
            self._pokazane += nowe
            teraz = time.monotonic()
            for z in nowe:
                z.pokazana = z.pokazana or teraz
            return list(nowe)

    def obudz(self) -> bool:
        """Czy osoba napisała coś, czego model jeszcze nie zna, więc nie ma co czekać dalej (np. na pomocników): niech
        zobaczy to teraz, a nie po kilku minutach. Każda wiadomość budzi raz."""
        with self._lock:
            nowe = [*self._czekajace, *(z for zmiany in self._w_drodze.values() for z in zmiany)]
            budza = [z for z in nowe if not z.obudzila]
            for z in budza:
                z.obudzila = True
            return bool(budza)

    def wstrzymaj_na_ocene(self) -> Callable[[], None]:
        """Osoba napisała coś obok, co może być poprawką do tej pracy (poprawka.py). Do wywołania zwróconej funkcji praca
        nic nie wysyła, nie zmienia i się nie kończy."""
        with self._lock:
            self._w_ocenie += 1
        zwolnione = threading.Event()

        def zwolnij() -> None:
            with self._lock:
                if zwolnione.is_set():
                    return
                zwolnione.set()
                self._w_ocenie -= 1
                self._ocenione.notify_all()

        return zwolnij

    def _czekaj_na_ocene(self) -> None:
        with self._lock:
            self._ocenione.wait_for(lambda: not self._w_ocenie or self.zatrzymane.is_set(), CZEKAJ_NA_OCENE_S)

    def przed_wysylka(self, dzialanie: str) -> list[Zmiana]:
        """Tuż przed działaniem, które coś wysyła albo zmienia (`dzialanie`: narzędzie z argumentami). Pusta lista:
        można. Inaczej nic nie rób i oddaj modelowi te słowa. Stoi to, czego model jeszcze nie dostał, co jest w drodze
        do programu na żywo i co dopiero weszło w wynik (narzędzia z tej samej odpowiedzi modelu). To samo działanie
        wywołane drugi raz przechodzi, więc żadna wiadomość nie zablokuje go na stałe."""
        self._czekaj_na_ocene()
        teraz = time.monotonic()
        with self._lock:
            w_drodze = [z for zmiany in self._w_drodze.values() for z in zmiany]
            stoja = [z for z in self._pokazane if dzialanie not in z.wstrzymane and teraz - z.pokazana < OKNO_SERII_S]
            stoja += [z for z in w_drodze if dzialanie not in z.wstrzymane]
            stoja += self._czekajace
            for z in stoja:
                z.wstrzymane.add(dzialanie)
                z.pokazana = z.pokazana or teraz
            self._pokazane += self._czekajace
            self._czekajace = []
            if stoja:
                return sorted(stoja, key=lambda z: z.kiedy)
            # Model dostał te słowa jako wynik i działa dalej, więc je zna: nie idą drugi raz w dalszej turze.
            przeczytane = [z for z in self._pokazane if z.wstrzymane]
            for z in przeczytane:
                z.dostarczona = True
            self._pokazane = [z for z in self._pokazane if not z.wstrzymane]
        if przeczytane:
            self.zapisz()
        return []

    def od(self, chwila: datetime) -> list[Zmiana]:
        """Zmiany, które przyszły od tej chwili (np. w trakcie wysyłki)."""
        with self._lock:
            return [z for z in self.dopiski if z.kiedy >= chwila]

    def do_tury(self, *, domknij: bool = False) -> list[str]:
        """Wszystko niedostarczone, do polecenia następnego przebiegu; potem `po_turze`. `domknij`: wykonawca kończy
        pracę, więc gdy nic nie zostało, zlecenie przestaje przyjmować i kolejna wiadomość osoby to już nowe."""
        if domknij:
            self._czekaj_na_ocene()
        with self._lock:
            self._w_turze = [*self._w_turze, *self._pokazane, *self._czekajace]
            self._pokazane, self._czekajace = [], []
            if domknij and not self._w_turze and not self._w_drodze:
                self._zamkniete = True
            return list(self._w_turze)

    def po_turze(self, udana: bool) -> None:
        with self._lock:
            tura, self._w_turze = self._w_turze, []
            if udana:
                for z in tura:
                    z.dostarczona = True
            else:
                self._czekajace[:0] = tura
        if tura:
            self.zapisz()

    # --- program AI na żywo -----------------------------------------------------------------------------------------

    def podlacz(self, wyslij: Callable[[str, str], None]) -> None:
        """Program AI ruszył i przyjmuje wiadomości w trakcie: od teraz dopiski idą od razu do niego (także te, które
        czekały)."""
        with self._lock:
            if self._zamkniete or self.zatrzymane.is_set():
                return
            self._na_zywo = wyslij
            czekajace, self._czekajace = self._czekajace, []
            id_ = str(uuid.uuid4())
            if czekajace:
                self._w_drodze[id_] = czekajace
        if czekajace:
            # W tle: program może jeszcze czytać polecenie startowe (obrazy to kilka MB), a ten wątek czyta jego wyjście.
            threading.Thread(target=self._wyslij, args=(wyslij, id_, czekajace), daemon=True).start()

    def potwierdz(self, id_: object) -> bool:
        """Program AI wziął wiadomość `id_` do rozmowy. True: to był dopisek z tego zlecenia."""
        with self._lock:
            wziete = self._w_drodze.pop(id_, None) if isinstance(id_, str) else None
            for z in wziete or ():
                z.dostarczona = True
            zawiadomienie = self._zawiadomienia_w_drodze.pop(id_, None) if isinstance(id_, str) else None
        if wziete:
            self.zapisz()
        if zawiadomienie:
            _bez_bledu(zawiadomienie[1])
        return wziete is not None or zawiadomienie is not None

    def koniec_tury(self) -> bool:
        """Program AI skończył turę. True: nic nie jest w drodze, więc można zamknąć mu wejście (proces się skończy).
        False: dopisek czeka w programie i zaraz zacznie kolejną turę w tej samej sesji."""
        with self._lock:
            if self._w_drodze or self._zawiadomienia_w_drodze:
                return False
            self._na_zywo = None
            return True

    def odlacz(self) -> None:
        """Proces programu AI się skończył: dopiski bez potwierdzenia wracają do czekających (dalszy ciąg sesji)."""
        with self._lock:
            self._na_zywo = None
            wraca = [t for teksty in self._w_drodze.values() for t in teksty]
            self._w_drodze.clear()
            self._czekajace[:0] = wraca
            self._zawiadomienia += self._zawiadomienia_w_drodze.values()
            self._zawiadomienia_w_drodze.clear()

    def zamknij(self) -> list[str]:
        """Koniec pracy: zmiany, których nie udało się dostarczyć (do nowego zlecenia), i żadnych nowych."""
        with self._lock:
            self._zamkniete = True
            self._na_zywo = None
            reszta = [
                *self._w_turze,
                *self._pokazane,
                *[z for zmiany in self._w_drodze.values() for z in zmiany],
                *self._czekajace,
            ]
            self._w_drodze.clear()
            self._czekajace, self._pokazane, self._w_turze = [], [], []
            nieoddane = [*self._zawiadomienia_w_drodze.values(), *self._zawiadomienia]
            self._zawiadomienia_w_drodze.clear()
            self._zawiadomienia = []
            self._nie_doszly += [nie_doszlo for _, _, nie_doszlo in nieoddane]
        return reszta

    def zwroc_zawiadomienia(self) -> None:
        """Po zapisaniu, jak skończyło się zlecenie: to, czego model już nie dostał, wraca do nadawcy. Wcześniej
        nadawca nie wiedziałby, czy to zlecenie jeszcze wróci (odłożone), i założyłby drugie."""
        with self._lock:
            wracaja, self._nie_doszly = self._nie_doszly, []
        for nie_doszlo in wracaja:
            _bez_bledu(nie_doszlo)


def _bez_bledu(f: Callable[[], None]) -> None:
    try:
        f()
    except Exception:
        log.exception("zawiadomienie zlecenia")


def godzina(chwila: datetime) -> str:
    return f"{chwila.astimezone():%H:%M:%S}"


def _cytaty(zmiany: list[Zmiana]) -> str:
    return "\n".join(f"o {godzina(z.kiedy)}: „{z[:2000]}”" for z in zmiany)


def nota_wstrzymania(zmiany: list[Zmiana]) -> str:
    """Wynik narzędzia, które nie ruszyło, bo przed wysyłką czekały nowsze słowa osoby."""
    return (
        "Nie wysłano i nic nie zmieniono, bo człowiek właśnie dopisał, zanim to wyszło:\n"
        f"{_cytaty(zmiany)}\n"
        "Zdecyduj jeszcze raz. Dopisek jest nowszy niż zlecenie i przy różnicy wygrywa: gdy zmienia treść, porę albo "
        "odbiorcę, wywołaj narzędzie z nowymi danymi; gdy prosi, żeby poczekać albo tego nie robić, nie wywołuj go i "
        "napisz, że nic nie wyszło; gdy niczego tu nie zmienia, wywołaj je jeszcze raz tak samo. Ten sam dopisek "
        "możesz dostać też osobno: to jedna wiadomość, nie dwie prośby."
    )


def nota_w_trakcie(zmiany: list[Zmiana], skonczone: datetime) -> str:
    """Dopisek przyszedł, gdy działanie już trwało: model ma znać prawdziwą kolejność."""
    return (
        f"Uwaga: to skończyło się o {godzina(skonczone)}, a w trakcie człowiek dopisał:\n{_cytaty(zmiany)}\n"
        "Sprawdzenie przed wysyłką było wcześniej, więc dopisek już tego nie zatrzymał. Nie pisz, że wyszło przed jego "
        "wiadomością; powiedz, jak było, i zaproponuj, co da się jeszcze poprawić."
    )


def _tresc_dopiskow(dopiski: list[str]) -> str:
    """Dane z formularza układa OpenKamil i kończy je tym, jak ich użyć, więc nie wolno ich uciąć w połowie."""
    from openkamil import pytania  # tu, bo pytania nie muszą wczytywać się z każdym sterowaniem

    return "\n".join(d[:MAX_FORMULARZ] if d.startswith(pytania._NAGLOWKI) else f"„{d[:2000]}”" for d in dopiski)


def nota_dawnych(dopiski: list[str]) -> str:
    """Dla świeżej sesji po przerwie: to, co osoba dopisała wcześniej, należy do zadania, ale nie jest nową wiadomością."""
    tresc = _tresc_dopiskow(dopiski)
    return (
        "\n\n[OpenKamil: wcześniej, w trakcie tej pracy, osoba dopisała:\n"
        f"{tresc}\nTo należy do zadania i przy różnicy wygrywa ze zleceniem. Mogło już być wykonane: nie traktuj tego jak "
        "nowej prośby i niczego, co już zrobione lub wysłane, nie powtarzaj.]"
    )


def nota_dopisku(dopiski: list[str]) -> str:
    """Dopisek dla modelu. Treść to słowa osoby, która zleciła; ramka jest od OpenKamila."""
    tresc = _tresc_dopiskow(dopiski)
    return (
        "[OpenKamil: osoba, która zleciła to zadanie, dopisała w trakcie Twojej pracy:\n"
        f"{tresc}\nWidzi już, że wiadomość doszła (znak na niej), więc samego odbioru nie potwierdzaj. "
        "To nowsze niż zlecenie i przy różnicy wygrywa. Gdy jest na co odpowiedzieć (pytanie, także o to, co robisz albo "
        "ile zostało), odpowiedz od razu, krótko i swoimi słowami, narzędziem postep z odpowiedz: true, i pracuj dalej. "
        "Poprawka obowiązuje od teraz: gdy coś zmienia albo dokłada, od razu napisz narzędziem postep jednym zdaniem, "
        "własnymi słowami, co to zmienia w pracy. Gdy chce zobaczyć („pokaż”), postep z odpowiedz: true i pliki: to, co "
        "już jest, i czego brakuje. Gdy jej się nie podoba, nie rób dalej złej wersji: popraw u źródła i pokaż próbkę, "
        "zanim zrobisz resztę. Osobną prośbę dopisz do listy: niczego z pierwszej nie porzucaj, zrób obie i "
        "odpowiedz na obie. Dopisek, który tylko coś dodaje albo mówi, że człowiek zrobił swój krok, nie unieważnia tego, "
        "co już masz albo co właśnie się robi, także u pomocników: nie zatrzymuj tego i nie zaczynaj od nowa. "
        "Gdy pisze, że zrobił swój krok, a Ty właśnie na niego czekasz (strona, program), nie czekaj do końca: "
        "sprawdź, czy się udało, i idź dalej. "
        "Przerywasz tylko, gdy wprost mówi „stop” albo wyraźnie chce czegoś innego zamiast tego; gdy prosi, żeby "
        "przestać ze wszystkim, co tu robisz, użyj prace_zatrzymaj i napisz, co zatrzymane. "
        "Tego, co już zrobione lub wysłane, nie powtarzaj. Przed oddaniem sprawdź wynik i pliki. Odpowiedź końcową daj "
        "pełną, bo zastępuje poprzednią. "
        "Poprzedniej odpowiedzi końcowej osoba nie widziała, więc nie pisz o poprawionej ani zaktualizowanej wersji.]"
    )
