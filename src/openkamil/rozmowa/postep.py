"""Jedna żywa wiadomość „Kamil pracuje…” w wątku.

Kamil dopisuje do niej krótkie zdania (narzędzie postep): co zrozumiał, od czego zaczyna, każdą zmianę etapu.
Pod zdaniami stoi stan z licznikiem minut, odświeżany co minutę: człowiek widzi, że Kamil żyje, nawet gdy etap
trwa długo, a wątek nie zapełnia się wiadomościami. Wynik przychodzi osobną wiadomością i to ona mówi, że praca jest
skończona: tu zostają wtedy same zrobione kroki, a wiadomość bez żadnego zdania Kamila znika (`po_odpowiedzi`). Gdy
praca kończy się kartą, stan mówi, że czeka na człowieka, a „Gotowe” pojawia się dopiero po wykonaniu (`po_karcie`).

Gdy osoba coś dopisze w trakcie pracy, wiadomość schodzi pod jej słowa (`przenies`): w wątku jest jedna żywa i zawsze
pod ostatnią wiadomością człowieka.

Model widoku (`Widok`) nie zależy od komunikatora: Slack rysuje go Block Kitem, Teams i aplikacja mogą tak samo.
Komunikator bez `pokaz_postep` dostaje każde zdanie jako osobną wiadomość, bez licznika. Bez `usun_postep` pusta
wiadomość zostaje i wskazuje odpowiedź.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from threading import Event, Lock, Thread, Timer
from typing import Self

from openkamil.rozmowa.model import Kanal, Miejsce

log = logging.getLogger(__name__)

ZNAK_ZYCIA_S = 45.0  # po tylu sekundach pracy bez słowa Kamila wiadomość i tak się pojawia
TIK_S = 60.0  # co tyle odświeżamy licznik minut
PRZENIES_PO_S = 2.0  # kilka wiadomości naraz to jedno przeniesienie (bez migania i limitów komunikatora)
PLAN = "📋 "  # linia planu długiego zadania: jedna, na samym dole, każda nowa zastępuje poprzednią
KROK_TERAZ = (" Teraz: ", " Now: ")  # tym zaczyna się w linii planu pierwszy niezrobiony krok


def dopisz_linie(linie: list[str], tekst: str) -> list[str]:
    """Stan planu to jedna bieżąca linia na dole, która się podmienia, a nad nią same zdania Kamila. Plan bez kroku
    do zrobienia ustępuje nowemu zdaniu."""
    zdania = [x for x in linie if not x.startswith(PLAN)]
    if tekst.startswith(PLAN):
        return [*zdania, tekst]
    return [*zdania, tekst, *(x for x in linie if x.startswith(PLAN) and _niedokonczony(x))]


def po_skonczeniu(linie: list[str]) -> list[str]:
    """Skończona praca: w historii same zdania Kamila. Bez żadnego zostaje ślad planu, o ile doszedł do końca (z
    niezrobionym krokiem pod gotową odpowiedzią to licznik, który nie nadążył)."""
    return [x for x in linie if not x.startswith(PLAN)] or [x for x in linie if not _niedokonczony(x)]


def _niedokonczony(linia: str) -> bool:
    return any(t in linia for t in KROK_TERAZ)


class Stan(StrEnum):
    PRACUJE = "pracuje"
    ODPOWIEDZ = "odpowiedz"  # praca skończona, a wynik jest w odpowiedzi pod spodem
    GOTOWE = "gotowe"  # po karcie: to, na co człowiek się zgodził, jest zrobione
    PYTA = "pyta"
    PRZERWANE = "przerwane"
    WSTRZYMANE = "wstrzymane"  # „czekaj”: stoi, aż osoba napisze „dalej”
    ZGODA = "zgoda"  # karta zgody czeka na kliknięcie: nic z niej jeszcze się nie wydarzyło
    POMOC = "pomoc"  # karta prośby czeka, aż człowiek zrobi swój krok
    ODRZUCONE = "odrzucone"
    WYCOFANE = "wycofane"  # karty zniknęły bez kliknięcia: zdjęte na słowa człowieka albo razem z zadaniem
    NIEUDANE = "nieudane"
    KROK = "krok"  # człowiek zrobił swój krok, a praca idzie dalej w nowych wiadomościach
    WYGASLA = "wygasla"  # karty zgody nikt nie kliknął na czas


# Słowa stanu, jedne dla wszystkich komunikatorów: nazwa emoji w Slacku, emoji, napis. Bez ODPOWIEDZ (`po_pracy`).
SLOWA_STANU = {
    Stan.PRACUJE: ("hourglass_flowing_sand", "⏳", "Kamil pracuje"),
    Stan.GOTOWE: ("white_check_mark", "✅", "Gotowe"),
    Stan.PYTA: ("speech_balloon", "💬", "Czekam na Twoje odpowiedzi"),
    Stan.PRZERWANE: ("warning", "⚠️", "Przerwane"),
    Stan.WSTRZYMANE: ("double_vertical_bar", "⏸️", "Wstrzymane"),
    Stan.ZGODA: ("raised_hand", "✋", "Czeka na Twoją zgodę"),
    Stan.POMOC: ("raised_hand", "✋", "Czeka na Twój krok"),
    Stan.ODRZUCONE: ("x", "✖️", "Odrzucone"),
    Stan.WYCOFANE: ("no_entry_sign", "🚫", "Wycofane"),
    Stan.NIEUDANE: ("warning", "⚠️", "Nie udało się"),
    Stan.KROK: ("ballot_box_with_check", "☑️", "Dalszy ciąg niżej"),
    Stan.WYGASLA: ("hourglass", "⌛", "Zgoda wygasła, nic nie zrobione. Napisz „przygotuj jeszcze raz”"),
}

_NIZEJ = {False: "Odpowiedź niżej", True: "The answer is below"}


@dataclass(frozen=True)
class Widok:
    stan: Stan
    minuty: int
    linie: tuple[str, ...]
    zatrzymaj: int | None = None  # numer zlecenia z kolejki: komunikator może pokazać przycisk „Zatrzymaj”
    teraz: str = ""  # co Kamil robi w tej chwili, z użytego narzędzia (czynnosci.py); tylko w trakcie pracy
    en: bool = False  # licznik po angielsku: język osoby, która zlecała

    def tekst(self) -> str:
        """Zwykły tekst wiadomości (powiadomienia, historia): same zdania, bez licznika, żeby tyknięcie zegara nie
        było edycją treści."""
        if self.linie:
            return "\n".join(self.linie)
        if self.stan is Stan.ODPOWIEDZ:
            return _NIZEJ[self.en]
        return "Kamil is working…" if self.en else "Kamil pracuje…"

    def po_pracy(self) -> str:
        """Linijka pod krokami skończonej pracy: ile trwała. Pusta, gdy same kroki mówią wszystko."""
        if self.minuty:
            return f"{self.minuty} min of work" if self.en else f"{self.minuty} min pracy"
        return "" if self.linie else _NIZEJ[self.en]


Zapisz = Callable[[str, str | None], None]  # (identyfikator wiadomości, tekst; None: usunięta) do historii wątku


class Postep:
    def __init__(
        self,
        kanal: Kanal,
        miejsce: Miejsce,
        zapisz: Zapisz | None = None,
        *,
        teraz: Callable[[], float] = time.monotonic,
        znak_zycia_s: float = ZNAK_ZYCIA_S,
        tik_s: float | None = TIK_S,
        utrwal: Callable[[dict], None] | None = None,  # stan wiadomości, żeby restart go nie zgubił
        przenies_po_s: float = PRZENIES_PO_S,  # 0: od razu, w tym samym wątku programu
    ):
        self.kanal = kanal
        self.miejsce = miejsce
        self.zapisz = zapisz
        self.utrwal = utrwal
        self.przedtem = 0.0  # sekundy pracy z wcześniejszych prób tego zlecenia (restart, limit)
        self.teraz = teraz
        self.znak_zycia_s = znak_zycia_s
        self.tik_s = tik_s
        self.przenies_po_s = przenies_po_s
        self._przenosiny: Timer | None = None
        self.linie: list[str] = []
        self.nr: str | None = None
        self.zatrzymaj: int | None = None  # numer zlecenia z kolejki (przycisk „Zatrzymaj”, póki Kamil pracuje)
        self.en = False
        self.stan = Stan.PRACUJE
        self._czynnosc = ""
        self._plan_wyslany = False
        self._start: float | None = None
        self._stop: float | None = None  # koniec pracy: czekanie na kliknięcie nie liczy się do minut
        self._pokazany: Widok | None = None
        self._blokada = Lock()
        self._koniec = Event()
        self._stare: list[str] = []  # przeniesione wiadomości, których nie dało się usunąć ani zamknąć

    @classmethod
    def z_zapisu(cls, kanal: Kanal, miejsce: Miejsce, nr: str, minuty: int, linie: list[str]) -> Self:
        """Pasek skończonej pracy nad kartą zgody, odtworzony po restarcie aplikacji."""
        p = cls(kanal, miejsce)
        p.stan, p.nr, p.linie = Stan.ZGODA, nr, list(linie)
        p._start, p._stop = 0.0, minuty * 60.0
        return p

    def przejmij(self, nr: str, linie: list[str]) -> None:
        """Dalszy ciąg tej samej pracy (restart, przerwa): ta sama wiadomość z tymi samymi krokami, bez drugiej obok
        i bez wiadomości, że coś się wznowiło."""
        if self.zywa:
            with self._blokada:
                self.nr, self.linie = nr, list(linie)

    @property
    def zywa(self) -> bool:
        """Komunikator umie jedną edytowaną wiadomość z licznikiem."""
        return callable(getattr(self.kanal, "pokaz_postep", None))

    def start(self) -> None:
        """Praca naprawdę się zaczęła (po kolejce konta AI): od teraz liczymy minuty i pilnujemy znaku życia."""
        with self._blokada:
            if self._start is not None:
                return
            self._start = self.teraz()
        if self.zywa and self.tik_s:
            Thread(target=self._zegar, name="postep", daemon=True).start()

    def dodaj(self, tekst: str) -> None:
        """Nowe zdanie Kamila o tym, co zrobił i co robi teraz."""
        if not self.zywa:
            # Bez edytowanej wiadomości plan poszedłby nową wiadomością po każdym kroku: tylko pierwszy.
            if tekst.startswith(PLAN):
                if self._plan_wyslany:
                    return
                self._plan_wyslany = True
            nr = self.kanal.odpisz(self.miejsce, tekst, None)
            if nr and self.zapisz is not None:
                self.zapisz(nr, tekst)
            return
        with self._blokada:
            if self._start is None:
                self._start = self.teraz()
            self.linie = dopisz_linie(self.linie, tekst)
            self._pokaz()

    def czynnosc(self, tekst: str) -> None:
        """Co Kamil robi w tej chwili. Sama nie wysyła nic (narzędzi bywa dużo, a komunikator liczy zapytania): widać ją
        przy najbliższym odświeżeniu wiadomości."""
        self._czynnosc = tekst

    def tik(self) -> None:
        """Co minutę: licznik w górę; po chwili ciszy wiadomość pojawia się sama, nawet bez zdania Kamila."""
        with self._blokada:
            if self.stan is not Stan.PRACUJE or self._start is None:
                return
            if self.nr is None and self.teraz() - self._start < self.znak_zycia_s:
                return
            self._pokaz()

    def przenies(self) -> None:
        """Osoba coś dopisała: żywa wiadomość ma stanąć pod jej wiadomością. Jeszcze niepokazana i tak pojawi się niżej."""
        if not self.zywa:
            return
        if self.przenies_po_s <= 0:
            self._przenies()
            return
        with self._blokada:
            if self.nr is None or self.stan is not Stan.PRACUJE or self._przenosiny is not None:
                return
            self._przenosiny = Timer(self.przenies_po_s, self._przenies)
            self._przenosiny.daemon = True
            self._przenosiny.start()

    def _przenies(self) -> None:
        """Nowa wiadomość z tymi samymi krokami, a stara znika. Gdy nowa nie wyjdzie, zostaje stara."""
        with self._blokada:
            self._przenosiny = None
            if self.nr is None or self.stan is not Stan.PRACUJE:
                return
            stary, pokazany, self.nr, self._pokazany = self.nr, self._pokazany, None, None
            self._pokaz()
            if self.nr is None:
                self.nr, self._pokazany = stary, pokazany
                return
            usun = getattr(self.kanal, "usun_postep", None)
            try:
                if usun is not None:
                    usun(self.miejsce, stary)
                    if self.zapisz is not None:
                        self.zapisz(stary, None)
                    return
            except Exception as e:  # noqa: BLE001
                log.warning("usunięcie przeniesionej wiadomości o postępie: %s", e)
            if not self.zamknij_stara(stary, self.linie):  # bez usuwania (Teams): „Dalszy ciąg niżej”, bez przycisku
                self._stare.append(stary)  # brak łącza: spróbujemy przy końcu pracy

    def zakoncz(self, stan: Stan) -> None:
        self._koniec.set()
        with self._blokada:
            if self.stan is not Stan.PRACUJE:
                return
            self.stan = stan
            self._stop = self.teraz()
            if stan is Stan.ODPOWIEDZ:
                self.linie = po_skonczeniu(self.linie)
            if self.nr is not None and not self._do_usuniecia():
                self._pokaz()
            self._stare = [nr for nr in self._stare if not self.zamknij_stara(nr, self.linie)]

    def po_odpowiedzi(self, doszla: bool) -> None:
        """Odpowiedź jest w wątku: wiadomość, w której Kamil nic nie napisał, znika. Gdy odpowiedź nie doszła, praca
        nie wygląda na skończoną."""
        with self._blokada:
            if self.stan is not Stan.ODPOWIEDZ or self.nr is None:
                return
            if not doszla:
                self.stan = Stan.PRZERWANE
            elif self._do_usuniecia() and self._usun(self.nr):
                return
            self._pokaz()

    def dogon(self) -> None:
        """Odpowiedź doszła z opóźnieniem: wiadomość o pracy, której bez łącza nie dało się zmienić, mówi już prawdę."""
        with self._blokada:
            if self.nr is None or (self._do_usuniecia() and self._usun(self.nr)):
                return
            self._pokaz()

    def _do_usuniecia(self) -> bool:
        return self.stan is Stan.ODPOWIEDZ and not self.linie and callable(getattr(self.kanal, "usun_postep", None))

    def _usun(self, nr: str) -> bool:
        try:
            self.kanal.usun_postep(self.miejsce, nr)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001  (postęp jest pomocniczy: wiadomość zostaje i wskazuje odpowiedź)
            log.warning("usunięcie wiadomości o postępie: %s", e)
            return False
        self.nr = None
        if self.utrwal is not None:  # nie ma już czego zamykać ani przejmować po restarcie
            self.utrwal({"nr": nr, "s": int(self._sekundy()), "linie": [], "zywa": False})
        if self.zapisz is not None:
            self.zapisz(nr, None)
        return True

    def po_karcie(self, stan: Stan) -> None:
        """Człowiek rozstrzygnął kartę, na którą czekała skończona praca. W innym stanie nic nie zmienia."""
        with self._blokada:
            if self.stan not in (Stan.ZGODA, Stan.POMOC) or stan is self.stan:
                return
            self.stan = stan
            if self.nr is not None:
                self._pokaz()

    def zamknij_stara(self, nr: str, linie: list[str]) -> bool:
        """Przeniesiona wiadomość, której nie da się usunąć, nie może dalej mówić „pracuje” ani mieć „Zatrzymaj”."""
        if not self.zywa:
            return True
        try:
            w = Widok(Stan.KROK, int(self._sekundy() // 60), tuple(linie), en=self.en)
            self.kanal.pokaz_postep(self.miejsce, w, nr)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            log.warning("zamknięcie starej wiadomości o postępie: %s", e)
            return False
        return True

    def _sekundy(self) -> float:
        teraz = self.teraz() if self._stop is None else self._stop
        return self.przedtem + (0.0 if self._start is None else teraz - self._start)

    def widok(self) -> Widok:
        sekundy = self._sekundy()
        zatrzymaj = self.zatrzymaj if self.stan is Stan.PRACUJE else None
        plan = any(x.startswith(PLAN) for x in self.linie)  # z planem stan mówi tylko jego linia
        co = self._czynnosc if self.stan is Stan.PRACUJE and not plan else ""
        return Widok(self.stan, int(sekundy // 60), tuple(self.linie), zatrzymaj, co, self.en)

    def _zegar(self) -> None:
        # Pierwsze sprawdzenie po znaku życia (wiadomość może się pojawić bez zdania Kamila), potem co minutę.
        odstep = min(self.znak_zycia_s, self.tik_s or self.znak_zycia_s)
        while not self._koniec.wait(odstep):
            try:
                self.tik()
            except Exception:
                log.exception("licznik postępu")
            odstep = self.tik_s or TIK_S

    def _pokaz(self) -> None:
        """Wywołuj z blokadą. Bez zmian w widoku nic nie wysyłamy (limit zapytań komunikatora)."""
        w = self.widok()
        if w == self._pokazany:
            return
        try:
            nr = self.kanal.pokaz_postep(self.miejsce, w, self.nr)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            # Postęp jest pomocniczy; jego usterka nie może zatrzymać zlecenia.
            log.warning("wiadomość o postępie: %s", e)
            if self.utrwal is not None and self.nr and w.stan is not Stan.PRACUJE:
                # Na czacie dalej stoi „pracuje”: zapisujemy, czym to zamknąć, gdy łącze wróci (kolejka_bloki).
                zapis = {"nr": self.nr, "s": int(self._sekundy()), "linie": list(w.linie), "zywa": True}
                self.utrwal({**zapis, "koniec": w.stan.value})
            return
        nowa = self.nr is None and bool(nr)
        self.nr = self.nr or nr
        self._pokazany = w
        if self.utrwal is not None and self.nr:
            zywa = w.stan is Stan.PRACUJE
            self.utrwal({"nr": self.nr, "s": int(self._sekundy()), "linie": list(w.linie), "zywa": zywa})
        if nowa and self.zapisz is not None and self.nr:
            self.zapisz(self.nr, w.tekst())
