"""Własna przeglądarka człowieka („Mój Chrome”, „Mój Edge”, „Mój Brave”): Kamil pracuje w niej na jego prośbę.

Człowiek włącza w swojej przeglądarce zdalne sterowanie (strona „inspect/#remote-debugging”), a ona sama pyta go
okienkiem o każde nowe połączenie. Dlatego połączenie jest jedno i żyje, dopóki Kamil go używa. Z danych przeglądarki
czytamy tylko plik z numerem portu, nigdy historii, zakładek ani ciasteczek. Kamil ma tu własne okno i własne karty: kart
człowieka nie czyta, nie przełącza i nie zamyka, a jego przeglądarki nie wyłącza.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from openkamil import z_obrazu_dysku
from openkamil.przegladarka.cdp import BladCDP, Polaczenie
from openkamil.przegladarka.okno import PLIK_PORTU, BladPrzegladarki, Przegladarka, _Karta

ZGODA_S = 45  # tyle czekamy, aż człowiek kliknie zgodę w okienku przeglądarki (dostawcy ucinają dłuższe wywołania)
BEZCZYNNOSC_S = 600  # po tylu sekundach bez użycia połączenie się kończy i pasek o sterowaniu znika


@dataclass(frozen=True)
class Program:
    id: str
    nazwa: str  # na liście i na karcie zgody, z punktu widzenia człowieka
    aplikacja: str
    adres: str  # strona, na której człowiek włącza zdalne sterowanie
    mac: str
    windows: str
    linux: str

    def katalog(self) -> Path:
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / self.mac
        if sys.platform == "win32":
            return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / self.windows
        return Path.home() / ".config" / self.linux

    def jest(self) -> bool:
        """Czy ta przeglądarka jest na tym komputerze. Sam katalog danych na Macu zostaje po odinstalowaniu."""
        if sys.platform == "darwin":
            programy = (Path("/Applications"), Path.home() / "Applications")
            if not any((k / f"{self.aplikacja}.app").is_dir() for k in programy):
                return False
        return self.katalog().is_dir()

    def wpis(self) -> dict:
        return {"id": self.id, "nazwa": self.nazwa, "kolor": "szary", "prywatna": True, "wlasna": True}


PROGRAMY = (
    Program(
        "moj-chrome",
        "Mój Chrome",
        "Google Chrome",
        "chrome://inspect/#remote-debugging",
        "Google/Chrome",
        "Google/Chrome/User Data",
        "google-chrome",
    ),
    Program(
        "moj-edge",
        "Mój Edge",
        "Microsoft Edge",
        "edge://inspect/#remote-debugging",
        "Microsoft Edge",
        "Microsoft/Edge/User Data",
        "microsoft-edge",
    ),
    Program(
        "moj-brave",
        "Mój Brave",
        "Brave Browser",
        "brave://inspect/#remote-debugging",
        "BraveSoftware/Brave-Browser",
        "BraveSoftware/Brave-Browser/User Data",
        "BraveSoftware/Brave-Browser",
    ),
)
IDS = frozenset(x.id for x in PROGRAMY)


def program(id_: str) -> Program | None:
    return next((x for x in PROGRAMY if x.id == id_), None)


def lista() -> list[dict]:
    """Własne przeglądarki człowieka na tym komputerze, w kształcie wpisów z listy przeglądarek Kamila."""
    return [x.wpis() for x in PROGRAMY if x.jest()]


class WlasnaPrzegladarka(Przegladarka):
    def __init__(self, prog: Program) -> None:
        super().__init__(Path(prog.aplikacja), prog.katalog())
        self.program = prog
        self.przegladarka = prog.id
        self._polaczenie: Polaczenie | None = None
        self._moje: set[str] = set()  # karty otwarte przez Kamila i te, które z nich wyszły
        self._sesje: dict[str, str] = {}  # karta Kamila -> jej sesja w tym połączeniu
        self._laczenie = threading.Lock()  # jedno okienko z pytaniem naraz
        self._uzyto = 0.0

    # --- zgoda i połączenie -------------------------------------------------------------------------------------------
    def _wylaczona(self) -> str:
        x = self.program
        return (
            f"{x.aplikacja} człowieka nie przyjmuje połączeń, więc nic nie otwarto. Napisz mu, co ma zrobić raz: otworzyć "
            f"{x.aplikacja}, wkleić w pasek adresu {x.adres}, zaznaczyć tam zgodę na zdalne debugowanie i zostawić "
            "przeglądarkę włączoną. Gdy odpisze, że gotowe, wybierz ją jeszcze raz (przegladarki_wybierz). Gdy tego nie "
            "chce albo tej strony nie ma (starsza wersja), zrób zadanie w swojej przeglądarce"
        )

    def _rozlaczona(self) -> str:
        return (
            f"nie masz teraz dostępu do „{self.program.nazwa}”: połączenie się skończyło (po {BEZCZYNNOSC_S // 60} minutach "
            "bez pracy albo gdy człowiek je przerwał lub zamknął przeglądarkę). Wybierz ją jeszcze raz "
            "(przegladarki_wybierz); człowiek zobaczy tam nowe pytanie o zgodę. Otwarte wcześniej karty zostały"
        )

    def _adres(self) -> str:
        try:
            port, sciezka = (self.profil / PLIK_PORTU).read_text().split("\n")[:2]
            return f"ws://127.0.0.1:{int(port)}{sciezka.strip()}"
        except PermissionError as e:
            if (krok := z_obrazu_dysku.krok()) is not None:
                raise BladPrzegladarki(
                    f"system nie pozwala sprawdzić, czy {self.program.aplikacja} przyjmuje połączenia. Człowiek robi "
                    f"najpierw to: „{krok}” Potem wybierz ją jeszcze raz"
                ) from e
            raise BladPrzegladarki(
                f"system nie pozwala sprawdzić, czy {self.program.aplikacja} przyjmuje połączenia. Na Macu człowiek "
                f"włącza to w Ustawieniach systemowych › Prywatność i ochrona › Pliki i foldery: przy programie, w "
                f"którym działa Kamil, zaznacza {self.program.aplikacja}. Potem wybierz ją jeszcze raz"
            ) from e
        except (OSError, ValueError) as e:
            raise BladPrzegladarki(self._wylaczona()) from e

    def polacz(self, czas: float = ZGODA_S) -> None:
        """Prosi przeglądarkę człowieka o dostęp i czeka, aż on kliknie zgodę. Działające połączenie zostaje."""
        with self._laczenie:
            if self.dziala():
                return
            adres = self._adres()
            try:
                c = Polaczenie(adres, otwarcie=czas)
            except BladCDP as e:
                raise BladPrzegladarki(self._bez_zgody(e.__cause__)) from e
            c.na_zdarzenie = self._zdarzenie
            with self._zamek:
                self._polaczenie, self._uzyto = c, time.monotonic()
            self._pilnuj(c)

    def _bez_zgody(self, powod: BaseException | None) -> str:
        if isinstance(powod, TimeoutError):
            return (
                f"{self.program.aplikacja} pyta człowieka o zgodę okienkiem na ekranie komputera, a on jeszcze nie "
                "kliknął. Dokończ to, co od tego nie zależy, potem napisz mu jednym zdaniem, żeby kliknął w nim „Zezwalaj” "
                "i dał znać, i zakończ odpowiedź; potem wybierz tę przeglądarkę jeszcze raz. Gdy jest daleko od komputera, zaproponuj swoją przeglądarkę"
            )
        if isinstance(powod, ConnectionRefusedError):  # plik został po zamkniętej przeglądarce
            return self._wylaczona()
        return (
            f"{self.program.aplikacja} nie dała dostępu: człowiek odmówił w okienku albo je zamknął. Nie proś drugi raz "
            "sam z siebie: napisz mu to i zapytaj, czy zrobić zadanie w Twojej przeglądarce"
        )

    def _pilnuj(self, c: Polaczenie) -> None:
        def sprawdz() -> None:
            with self._zamek:
                if self._polaczenie is not c:
                    return
                zostalo = self._uzyto + BEZCZYNNOSC_S - time.monotonic()
                if zostalo <= 0:
                    self.zamknij()
                    return
            zaplanuj(zostalo)

        def zaplanuj(za: float) -> None:
            t = threading.Timer(za + 0.05, sprawdz)
            t.daemon = True
            t.start()

        zaplanuj(BEZCZYNNOSC_S)

    def dziala(self) -> bool:
        with self._zamek:
            if self._polaczenie is not None and self._polaczenie.urwane:
                self.zamknij()
            return self._polaczenie is not None

    def uruchom(self) -> None:
        """Nie uruchamia przeglądarki człowieka i nie pyta go o zgodę: to robi tylko polacz()."""
        if not self.dziala():
            raise BladPrzegladarki(self._rozlaczona())

    def zamknij(self) -> None:
        """Kończy dostęp Kamila. Przeglądarka człowieka i otwarte karty zostają."""
        with self._zamek:
            c, self._polaczenie = self._polaczenie, None
            sesje, self._sesje = self._sesje, {}
            for karta in sesje:
                self._rozlaczona_karta(karta)
        if c is not None:
            c.zamknij()

    # --- polecenia ----------------------------------------------------------------------------------------------------
    def polecenie(self, metoda: str, parametry: dict | None = None, czas: float | None = None, sesja: str = "") -> dict:
        with self._zamek:
            c = self._polaczenie
            if c is None:
                raise BladPrzegladarki(self._rozlaczona())
            try:
                return c.wyslij(metoda, parametry, czas, sesja)
            except BladCDP as e:
                if not c.urwane:
                    raise
                self.zamknij()
                raise BladPrzegladarki(self._rozlaczona()) from e
            finally:
                self._uzyto = time.monotonic()

    def _przegladarka(self, metoda: str, parametry: dict | None = None) -> dict:
        return self.polecenie(metoda, parametry)

    def _strona(self, karta: str) -> _Karta:
        if karta not in self._moje:
            raise BladPrzegladarki("to karta człowieka, a Kamil pracuje tylko w swoich; zobacz przegladarka_karty")
        return _Karta(self, karta)

    def _zdarzenie(self, m: dict) -> dict | None:
        sesja = str((m.get("params") or {}).get("sessionId") or "")
        if m["method"] == "Target.detachedFromTarget":  # karta zamknięta albo człowiek przerwał sterowanie
            for karta in [k for k, s in self._sesje.items() if s == sesja]:
                del self._sesje[karta]
                self._rozlaczona_karta(karta)
            return None
        sesja = str(m.get("sessionId") or "")
        karta = next((k for k, s in self._sesje.items() if s == sesja), None)
        c = self._polaczenie
        if karta is None or c is None:
            return None
        self.ladowanie.zdarzenie(karta, m)
        self.pobrania.zdarzenie_karty(karta, m)
        return self.okienka.zdarzenie(karta, m, lambda: c.nadaj("Page.handleJavaScriptDialog", {"accept": True}, sesja))

    def _odbierz(self) -> None:
        c = self._polaczenie
        if c is None:
            raise BladPrzegladarki(self._rozlaczona())
        try:
            c.odbierz()
        except BladCDP as e:
            self.zamknij()
            raise BladPrzegladarki(self._rozlaczona()) from e

    def polecenie_karty(
        self, karta: str, metoda: str = "", parametry: dict | None = None, czas: float | None = None
    ) -> dict:
        with self._zamek:
            self._odbierz()
            if karta not in self._sesje:
                r = self.polecenie("Target.attachToTarget", {"targetId": karta, "flatten": True})
                self._sesje[karta] = r["sessionId"]
                self.polecenie("Page.enable", sesja=r["sessionId"])
                for m, par in self._emulacja.get(karta, ()):
                    self.polecenie(m, par, sesja=r["sessionId"])
            if not metoda:
                return {}
            self._sprawdz_okienko(karta, metoda)
            return self.polecenie(metoda, parametry, czas, self._sesje[karta])

    # --- tylko karty Kamila -------------------------------------------------------------------------------------------
    def karty(self) -> list[dict]:
        cele = [c for c in self.polecenie("Target.getTargets").get("targetInfos") or [] if c.get("type") == "page"]
        while nowe := {c["targetId"] for c in cele if c.get("openerId") in self._moje} - self._moje:
            self._moje |= nowe  # link z karty Kamila otworzył się w nowej
        self._moje &= {c["targetId"] for c in cele}
        return [
            {"id": c["targetId"], "tytul": c.get("title") or "", "adres": c.get("url") or ""}
            for c in cele
            if c["targetId"] in self._moje
        ]

    def karta(self) -> str:
        """Aktywna karta Kamila; pierwsza otwiera się w osobnym oknie, w tle, żeby nie przeszkadzać człowiekowi."""
        self.uruchom()
        ids = [k["id"] for k in self.karty()]
        if self.aktywna not in ids:
            if not ids:
                nowa = {"url": "about:blank", "newWindow": True, "background": True}
                ids = [self.polecenie("Target.createTarget", nowa)["targetId"]]
                self._moje.add(ids[0])
            self.aktywna = ids[0]
        return self.aktywna

    def nowa_karta(self, adres: str) -> str:
        """W osobnym oknie, w tle: zwykła nowa karta wpadłaby do okna, w którym człowiek akurat pracuje."""
        self.uruchom()
        nowa = {"url": adres, "newWindow": True, "background": True}
        self.aktywna = self.polecenie("Target.createTarget", nowa)["targetId"]
        self._moje.add(self.aktywna)
        return self.aktywna

    def _zapomnij(self, karta: str) -> None:
        super()._zapomnij(karta)
        with self._zamek:
            self._sesje.pop(karta, None)
            self._moje.discard(karta)

    def przelacz(self, karta: str) -> None:
        """Wyciąga kartę na wierzch tylko, gdy jest schowana za inną: inaczej okno wyskakiwałoby człowiekowi na ekran."""
        with self._strona(karta) as c:
            r = c.wyslij("Runtime.evaluate", {"expression": "document.visibilityState", "returnByValue": True})
        if (r.get("result") or {}).get("value") != "visible":
            self.polecenie("Target.activateTarget", {"targetId": karta})
        self.aktywna = karta
