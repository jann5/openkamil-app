"""Przerwana praca: co człowiek czyta, kiedy Kamil wraca i co wie po powrocie.

Program AI może stanąć w każdej chwili: limit planu, płatność, przeciążenie, wygasłe logowanie, przekroczony czas albo
nagły koniec procesu. Wykonawca opisuje to jednym obiektem `Przerwanie`, niezależnie od dostawcy, a dalej:

- kolejka zleceń (Slack, Teams, rutyny) odkłada zlecenie i sama je wznawia, mówiąc kiedy (`odstep_s`, `tekst`);
- bez kolejki (okno aplikacji, telefon) człowiek dostaje ten sam opis z drogą dalej (`tekst_bez_kolejki`).

Zapowiedź („Sprawdzę foldery…”) nigdy nie jest odpowiedzią: jako etap, na którym praca stanęła, trafia do notatki dla
modelu."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from openkamil.config import ustawienia
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.pytania import Wznowienie

LIMIT, PLATNOSC, PRZECIAZENIE = "limit", "platnosc", "przeciazenie"
LOGOWANIE, CZAS, AWARIA = "logowanie", "czas", "awaria"
LOKALNY = "lokalny"  # model na komputerze człowieka (Ollama, LM Studio) nie może teraz pracować
MODEL = "model"  # konto albo plan nie przyjmuje wybranego modelu: człowiek wybiera inny, Kamil sam go nie podmienia
FIRMA = "firma"  # firma człowieka nie pozwala na to konto AI: zmienia to jej administrator, nie Kamil
TRESC = "tresc"  # dostawca odrzucił treść tej prośby: konto działa, ale ta sama treść nie przejdzie drugi raz
NARZEDZIA = "narzedzia"  # program AI nie wczytał narzędzi Kamila: odpowiedź modelu bez nich nie jest wynikiem
BRAK_KONTA = "brak_konta"  # konta AI jeszcze nikt nie połączył
KONTO = (LOGOWANIE, BRAK_KONTA)  # kolejka sama widzi, że konto wróciło, i od razu rusza
DO_NAPRAWY = (PLATNOSC, MODEL, FIRMA, TRESC, *KONTO)  # człowiek ma coś zmienić, zanim praca ruszy dalej

# Kategorie błędów dostawców (providers.events) -> powód przerwania. Reszta to awaria programu.
_Z_KATEGORII = {
    "rate_limit": LIMIT,
    "billing": PLATNOSC,
    "overloaded": PRZECIAZENIE,
    "auth": LOGOWANIE,
    "model": MODEL,
    "policy": FIRMA,
    "content": TRESC,
    "lokalny": LOKALNY,
    "narzedzia": NARZEDZIA,
}

# Po ilu minutach kolejka próbuje sama, gdy dostawca nie podał godziny (kolejne próby; ostatnia liczba się powtarza).
# Próba przy limicie, płatności i logowaniu nic nie kosztuje: dostawca odrzuca ją, zanim model ruszy.
_ODSTEPY_MIN: dict[str, tuple[int, ...]] = {
    LIMIT: (15,),
    PLATNOSC: (15, 30, 60, 120, 240),
    LOGOWANIE: (5, 10, 20, 40, 60),
    BRAK_KONTA: (5, 10, 20, 40, 60),
    PRZECIAZENIE: (2, 5, 10, 20, 40, 60),
    LOKALNY: (2, 5, 10, 20, 40, 60),  # sprawdzenie, czy program już działa, nic nie kosztuje
    AWARIA: (1, 5),
    CZAS: (),
    MODEL: (),
    FIRMA: (),
    TRESC: (),
    NARZEDZIA: (),
}
_BEZ_POWTARZANIA = {AWARIA}  # po wyczerpaniu listy koniec prób: program, który ciągle pada, nie naprawi się sam

MAX_DZIALAN = 3  # tyle zrobionych rzeczy człowiek czyta w wiadomości o przerwaniu
MAX_ETAP = 300  # dłuższy tekst sprzed przerwania to już część wyniku, a nie zapowiedź


def powod_z_kategorii(kategoria: str | None) -> str:
    return _Z_KATEGORII.get(kategoria or "", AWARIA)


@dataclass(frozen=True)
class Przerwanie:
    powod: str
    konto: str  # nazwa dla człowieka: Claude, ChatGPT
    kiedy: float | None = None  # sekundy unix: kiedy limit się odnowi, jeśli dostawca to podał
    ruszyla: bool = False  # praca coś już zrobiła (narzędzie, plik, karta, tekst)
    czesc: str = ""  # gotowa część odpowiedzi, do pokazania w całości
    etap: str = ""  # ostatnia zapowiedź, na której praca stanęła
    brakuje: str = ""  # czego brakuje, jeśli wiadomo (sprawdzenie końca, nieuwzględniony dopisek)
    pliki: tuple[str, ...] = ()  # nazwy plików, które osoba już dostaje
    dzialania: tuple[str, ...] = ()  # co już wysłane, zapisane albo zmienione, z zapisu działań (powtorki.zrobione)
    karty: int = 0  # szkice czekające na zgodę
    narzedzia: tuple[str, ...] = ()  # czego Kamil użył przed przerwaniem
    minuty: int = 0
    czesci: tuple[int, int] = (0, 0)  # (gotowe, wszystkie) części rozdane pomocnikom; gotowe czekają na powrót
    sama: bool = True  # False: osoba wybrała w ustawieniach, że przy limicie Kamil nie czeka sam
    model: str = ""  # nazwa wybranego modelu dla człowieka
    administrator: str = ""  # co ma włączyć administrator firmy (ProviderAdapter.zgoda_administratora)
    wznowienie: Wznowienie | None = None  # sesja programu AI, w której praca stanęła
    szczegol: str = ""  # co dokładnie się stało, gdy wie to sam program (model na komputerze człowieka); bez kropki
    krok: str = ""  # i co człowiek ma zrobić, całe zdanie
    zapas: str = ""  # konto zapasowe też nie mogło pracować: dlaczego i co zrobić

    # --- kiedy z powrotem -------------------------------------------------------------------------------------------

    def odstep_s(self, ktory: int) -> int | None:
        """Za ile sekund kolejna próba, `ktory` raz z rzędu (od 1). None: bez dalszych prób."""
        minuty = _ODSTEPY_MIN.get(self.powod, ())
        if not self.sama or not minuty or (self.powod in _BEZ_POWTARZANIA and ktory > len(minuty)):
            return None
        return minuty[min(ktory, len(minuty)) - 1] * 60

    # --- dla człowieka ----------------------------------------------------------------------------------------------

    def dlaczego(self) -> str:
        return {
            LIMIT: f"skończył się limit planu {self.konto}",
            PLATNOSC: f"{self.konto} odrzucił pracę z powodu planu lub płatności",
            PRZECIAZENIE: f"{self.konto} jest teraz przeciążony albo chwilowo nie odpowiada",
            LOGOWANIE: f"połączenie z kontem {self.konto} wygasło",
            BRAK_KONTA: f"konto {self.konto} nie jest połączone" if self.konto else "nie mam połączonego konta AI",
            MODEL: f"{self.konto} nie przyjął modelu {self.model} na tym koncie"
            if self.model
            else f"{self.konto} nie przyjął wybranego modelu na tym koncie",
            FIRMA: f"Twoja firma nie pozwala mi pracować na koncie {self.konto}",
            TRESC: f"{self.konto} nie przyjął treści tej prośby",
            NARZEDZIA: f"{self.konto} nie miał teraz dostępu do moich narzędzi",
            CZAS: f"pracowałem {max(self.minuty, 1)} min i to za długo na jeden raz",
            LOKALNY: self.szczegol or tu("model na tym komputerze nie odpowiada"),
        }.get(self.powod, f"program {self.konto} nagle przestał działać")

    def _wstep(self) -> str:
        """Dwa krótkie zdania: nie skończyłem i dlaczego."""
        powod = self.dlaczego()
        zaczete = "Nie skończyłem" if self.ruszyla else "Nie zacząłem"
        return f"{zaczete} jeszcze tego zlecenia. {powod[0].upper()}{powod[1:]}."

    def _stan(self) -> str:
        """Tylko konkrety: co osoba już ma i czego brakuje. Gdy ich nie ma, nic nie dopisujemy."""
        zdania = []
        if self.pliki:
            zdania.append(f"Już masz: {', '.join(self.pliki)}.")
        if self.dzialania:
            reszta = len(self.dzialania) - MAX_DZIALAN
            wiecej = f"; i jeszcze {reszta}" if reszta > 0 else ""
            zdania.append(f"Już zrobione: {'; '.join(self.dzialania[:MAX_DZIALAN])}{wiecej}.")
        gotowe, wszystkie = self.czesci
        if gotowe and wszystkie > 1:
            zdania.append(f"Gotowe {gotowe} z {wszystkie} części, nie zrobię ich drugi raz.")
        if self.karty:
            jedna = self.karty == 1
            zdania.append("Karta do zatwierdzenia czeka wyżej." if jedna else "Karty do zatwierdzenia czekają wyżej.")
        if zrobione := konkret(self.etap):
            zdania.append(f"Do tej pory: „{zrobione}”")
        if self.brakuje:
            zdania.append(f"Brakuje jeszcze: {self.brakuje.rstrip('.')}.")
        if self.zapas:
            zdania.append(f"Konto zapasowe też nie ruszyło: {self.zapas}")
        return " ".join(zdania)

    def _napraw(self, potem: str, naprawa: bool = False) -> str:
        """Płatność, model, zgoda firmy, treść i konto: jedno zdanie o tym, co kliknąć i co zrobić potem. `naprawa`: pod wiadomością jest
        przycisk „Napraw”, który otwiera okno logowania."""
        if self.powod == PLATNOSC:
            return f"Sprawdź płatność w ustawieniach planu {self.konto}, {potem}."
        if self.powod == MODEL:
            return tu(f"W aplikacji OpenKamil wybierz inny model, {potem}.")
        if self.powod == FIRMA:
            return f"{self.administrator}, {potem}."
        if self.powod == TRESC:
            return tu(f"Napisz tę prośbę inaczej. Albo w aplikacji OpenKamil wybierz inne konto AI, {potem}.")
        if naprawa:
            co = "zaloguj się" if self.powod == LOGOWANIE else "połącz konto"
            return tu(f"Kliknij „Napraw” i {co} w oknie, które otworzę na komputerze Kamila, {potem}.")
        if polecenie := ustawienia().polecenie_ai:  # serwer zespołu nie ma okna aplikacji
            return f"Na serwerze, w folderze OpenKamil, wpisz `{polecenie}`, {potem}."
        co = "kliknij „Połącz ponownie”" if self.powod == LOGOWANIE else "połącz konto"
        return tu(f"W aplikacji OpenKamil, w Ustawienia → Konta AI, {co}, {potem}.")

    def _inne_konto(self) -> str:
        return tu("Jeśli to się powtórzy, w aplikacji OpenKamil wybierz inne konto AI.")

    def nadal_czeka(self, naprawa: bool = False) -> str:
        """Osoba pisze w wątku zlecenia, które czeka na konto AI, a konta dalej nie ma: co się dzieje i co kliknąć.
        Całość w wątku, bo pytanie „jak?” też jest w wątku, a prywatną wiadomość łatwo przeoczyć."""
        powod = self.dlaczego()
        dalej = self._napraw("a wrócę do tego sam („stop” anuluje)", naprawa)
        return f"Dalej nie mogę nad tym pracować. {powod[0].upper()}{powod[1:]}. {dalej}"

    def do_wlasciciela(self, naprawa: bool = False) -> str:
        """Prywatna wiadomość, gdy zlecenia czekają w kanale na konto AI. `naprawa`: z przyciskiem „Napraw”."""
        powod = self.dlaczego()
        dalej = self._napraw("a Twoje zlecenia ruszą same", naprawa)
        return f"{powod[0].upper()}{powod[1:]}, więc nie mogę pracować. {dalej}"

    def tekst(
        self,
        kiedy: str | None,
        *,
        przycisk: bool = True,
        pewna: bool = False,
        dlugo: bool = False,
        prywatnie: bool = False,
        naprawa: bool = False,
    ) -> str:
        """Wiadomość w wątku: nie skończyłem, dlaczego, co dalej. `kiedy`: „około 0:53”, gdy kolejka wróci sama; None:
        czeka na człowieka. `przycisk`: pod wiadomością jest „Dokończ” (rutyna go nie ma). `pewna`: godzinę podał
        dostawca, więc to nie kolejna próba w ciemno. `dlugo`: czekanie trwa ponad dobę, więc podpowiadamy konto
        zapasowe. `prywatnie`: co zrobić z kontem AI, właściciel dostał już w prywatnej wiadomości. `naprawa`: pod
        wiadomością jest przycisk „Napraw”."""
        zdania = [self._wstep(), self._stan(), self.krok]
        if self.powod == NARZEDZIA and przycisk:
            zdania.append(f"Kliknij „Dokończ”, a spróbuję jeszcze raz. {self._inne_konto()}")
        elif kiedy is None and not przycisk:
            if self.powod in DO_NAPRAWY:
                zdania.append(self._napraw("a potem uruchom to stałe zadanie jeszcze raz"))
            else:
                zdania.append("Uruchom to stałe zadanie jeszcze raz z listy albo poczekaj na kolejną porę.")
                if self.powod == NARZEDZIA:
                    zdania.append(self._inne_konto())
        elif kiedy is not None and self.powod in KONTO:
            zdania.append(
                "Wysłałem Ci prywatnie, co zrobić. Gdy konto będzie połączone, wrócę do tego sam („stop” anuluje)."
                if prywatnie
                else self._napraw("a wrócę do tego sam („stop” anuluje)", naprawa)
            )
        elif self.powod in DO_NAPRAWY:
            zdania.append(
                self._napraw("a potem kliknij tutaj „Dokończ”" if przycisk else f"a wrócę do tego sam {kiedy}")
            )
        elif kiedy is None:
            odnowa = f" ({godzina(self.kiedy)})" if self.kiedy else ""
            zdania.append(
                f"Gdy limit się odnowi{odnowa}, kliknij „Dokończ”."
                if self.powod == LIMIT
                else "Kliknij „Dokończ”, a wrócę do tego."
            )
        elif pewna:
            zdania.append(f"Wrócę do tego sam {kiedy} („stop” anuluje).")
            if dlugo:
                zdania.append(tu("Szybciej będzie z kontem zapasowym: Ustawienia → Konta AI w aplikacji OpenKamil."))
        else:
            zdania.append(f"Będę próbować sam, pierwszy raz {kiedy} („stop” anuluje).")
        return " ".join(z for z in zdania if z)

    def tekst_bez_kolejki(self, kiedy: str | None = None, *, okno_wroci: bool = True) -> str:
        """Okno aplikacji i telefon: po połączeniu konta okno samo wraca do zlecenia, resztę trzeba wznowić słowem.
        `okno_wroci`: False, gdy wynik nie trafia do rozmowy w oknie, więc nikt nie wróci do zlecenia sam."""
        if self.powod in KONTO and okno_wroci and not ustawienia().polecenie_ai:
            dalej = self._napraw("a wrócę do tego sam")
        elif self.powod in DO_NAPRAWY:
            dalej = self._napraw("a potem napisz „dokończ”")
        elif self.powod == LIMIT:
            dalej = f"Gdy limit się odnowi{f' ({kiedy})' if kiedy else ''}, napisz „dokończ”."
        elif self.powod == PRZECIAZENIE:
            dalej = "Za kilka minut napisz „dokończ”, a wrócę do tego."
        elif self.powod == LOKALNY and self.krok:
            dalej = "Potem napisz „dokończ”, a wrócę do tego."
        elif self.powod == NARZEDZIA:
            dalej = f"Napisz „dokończ”, a spróbuję jeszcze raz. {self._inne_konto()}"
        else:
            dalej = "Napisz „dokończ”, a wrócę do tego."
        opis = " ".join(z for z in (self._wstep(), self._stan(), self.krok, dalej) if z)
        return f"{self.czesc_dla_czlowieka()}\n\n{opis}".strip()

    def czesc_dla_czlowieka(self) -> str:
        return f"Na razie mam tyle (to jeszcze nie całość):\n\n{self.czesc}" if self.czesc else ""

    # --- dla modelu -------------------------------------------------------------------------------------------------

    def nota(self, *, z_czescia: bool = False) -> str:
        """Notatka na powrót do pracy. `z_czescia`: nowa sesja nie zna gotowej części, więc dostaje ją w treści."""
        zdania = [
            f"Poprzednia próba tego zlecenia stanęła w połowie: {self.dlaczego()}. Pracuj dalej od tego miejsca.",
            "Najpierw sprawdź, co już zrobiono. Nie rób drugi raz niczego, co coś wysłało, zapisało, usunęło albo "
            "zmieniło.",
        ]
        if self.powod == NARZEDZIA:
            zdania.append(
                "Twoja ostatnia odpowiedź powstała bez narzędzi Kamila, a osoba jej nie dostała: nic, co w niej napisano, "
                "nie jest zrobione. Zrób to teraz narzędziami."
            )
        if self.narzedzia:
            zdania.append(f"Narzędzia użyte przed przerwaniem: {', '.join(self.narzedzia)}.")
        if self.pliki:
            zdania.append(f"Pliki, które osoba już dostała: {', '.join(self.pliki)}.")
        if self.dzialania:
            zdania.append(
                f"Zapisane działania z tego zlecenia: {'; '.join(self.dzialania)}. Są gotowe, nie powtarzaj ich."
            )
        if self.karty:
            zdania.append(f"Karty czekające na zgodę osoby: {self.karty}. Nie twórz ich ponownie.")
        if self.etap:
            zdania.append(f"Ostatni etap: „{self.etap}”")
        if self.brakuje:
            zdania.append(f"Brakuje: {self.brakuje}")
        zdania.append("Odpowiedź końcową podaj w całości, z tym, co było gotowe wcześniej.")
        nota = " ".join(zdania)
        return f"{nota}\nGotowa część odpowiedzi:\n{self.czesc[:12000]}" if z_czescia and self.czesc else nota


_ZROBIONE = re.compile(r"\b(mam|jest|są|gotowe|zrobione|\w+(?:łem|łam))\b", re.I)


def konkret(etap: str) -> str:
    """Zdania z ostatniego tekstu Kamila, które mówią, co już jest, z liczbą („Sprawdziłem 12 z 20 umów.”). Sama
    zapowiedź („Sprawdzę foldery”) nic człowiekowi nie daje; dostaje ją tylko model w `nota`."""
    zdania = re.split(r"(?<=[.!?…])\s+", etap)
    return " ".join(z for z in zdania if re.search(r"\d", z) and _ZROBIONE.search(z))


def podziel(odpowiedz: str, ostatni: str, *, zapowiedz: bool) -> tuple[str, str]:
    """(gotowa część, etap) z tego, co model napisał przed przerwaniem. `odpowiedz`: ostatnia pełna odpowiedź przebiegu
    bez błędu (`zapowiedz`: kończy się zapowiedzią dalszej pracy), `ostatni`: ostatni tekst przerwanego przebiegu."""
    odpowiedz, ostatni = (odpowiedz or "").strip(), (ostatni or "").strip()
    czesc = "" if zapowiedz and len(odpowiedz) <= MAX_ETAP else odpowiedz
    etap = ostatni or ("" if czesc else odpowiedz)
    if len(etap) > MAX_ETAP:  # przerwany przebieg zdążył oddać długi tekst: to treść, nie zapowiedź
        return "\n\n".join(x for x in (czesc, etap) if x), ""
    return czesc, " ".join(etap.split())


def okno_nie_wroci(w: object) -> None:
    """Wynik `w` nie trafia do rozmowy w oknie, więc po połączeniu konta nikt sam do niego nie wróci: zamiast „wrócę do
    tego sam” człowiek czyta, że ma napisać „dokończ”."""
    p = getattr(w, "przerwanie", None)
    if p is not None and p.powod in KONTO:
        w.tekst = p.tekst_bez_kolejki(okno_wroci=False)


def polacz(glowne: Przerwanie, zapas: Przerwanie) -> Przerwanie:
    """Stanęło i na głównym koncie, i na zapasowym: jeden opis. Wracamy na główne konto (jego sesja), a godzina to
    wcześniejsza ze znanych."""
    godziny = [k for k in (glowne.kiedy, zapas.kiedy) if k]
    return replace(
        glowne,
        kiedy=min(godziny) if godziny else None,
        ruszyla=glowne.ruszyla or zapas.ruszyla,
        czesc=zapas.czesc or glowne.czesc,
        etap=zapas.etap or glowne.etap,
        brakuje=zapas.brakuje or glowne.brakuje,
        pliki=lista((*glowne.pliki, *zapas.pliki)),
        dzialania=lista((*glowne.dzialania, *zapas.dzialania)),
        karty=glowne.karty + zapas.karty,
        czesci=max(glowne.czesci, zapas.czesci),
        narzedzia=lista((*glowne.narzedzia, *zapas.narzedzia)),
        zapas=f"{zapas.szczegol}. {zapas.krok}".strip() if zapas.powod == LOKALNY and zapas.szczegol else "",
    )


def godzina(chwila: datetime | float, teraz: datetime | None = None) -> str:
    """„około 14:30”, „jutro około 9:05” albo „18.12 około 9:05”, w czasie tego komputera."""
    if not isinstance(chwila, datetime):
        chwila = datetime.fromtimestamp(chwila, UTC)
    teraz = (teraz or datetime.now(UTC)).astimezone()
    lok = chwila.astimezone()
    zegar = f"{lok.hour}:{lok.minute:02d}"
    if lok.date() == teraz.date():
        return f"około {zegar}"
    if lok.date() == (teraz + timedelta(days=1)).date():
        return f"jutro około {zegar}"
    return f"{lok.day}.{lok.month:02d} około {zegar}"


def lista(nazwy: Iterable[str], ile: int = 12) -> tuple[str, ...]:
    """Bez powtórzeń, w kolejności użycia."""
    return tuple(dict.fromkeys(nazwy))[:ile]
