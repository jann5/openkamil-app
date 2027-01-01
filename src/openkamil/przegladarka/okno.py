"""Okno przeglądarki Kamila: start z osobnym profilem, karty i polecenia na stronie (DevTools przez WebSocket).

Zawsze osobny katalog profilu (`<katalog_danych>/przegladarka-profil`), nigdy profil człowieka. Port DevTools wybiera
przeglądarka (--remote-debugging-port=0) i zapisuje go w pliku DevToolsActivePort w profilu.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from openkamil import pamiec_procesow, procesy
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony, Polaczenie
from openkamil.przegladarka.do_pdf_strony import BEZ_OKIENKA_DRUKU, CHCIALA_DRUKOWAC
from openkamil.przegladarka.ladowanie import Ladowanie
from openkamil.przegladarka.okienka import Okienka
from openkamil.przegladarka.pobrania import Pobrania
from openkamil.przegladarka.strona import wyrazenie

log = logging.getLogger(__name__)

PRZEGLADARKI = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
BRAK = (
    "Na tym komputerze nie ma przeglądarki, której Kamil umie używać (Google Chrome, Microsoft Edge, Brave albo "
    "Chromium w folderze Aplikacje). Napisz człowiekowi, że wystarczy zainstalować jedną z nich."
)
PROGRAMY_LINUX = (
    "chromium",
    "chromium-browser",
    "google-chrome-stable",
    "google-chrome",
    "brave-browser",
    "microsoft-edge",
)
BRAK_LINUX = (
    "Na tym serwerze nie ma przeglądarki, której Kamil umie używać. Napisz człowiekowi, że opiekun serwera ma "
    "doinstalować pakiet chromium (w obrazie Kamila jest od razu); potem to samo zadanie zadziała bez zmian. Zwykłe "
    "strony możesz do tego czasu czytać narzędziami internetu."
)
# Windows: instalacja dla wszystkich albo tylko dla tego człowieka. Edge jest tam od razu.
PROGRAMY_WINDOWS = (
    "Google/Chrome/Application/chrome.exe",
    "Microsoft/Edge/Application/msedge.exe",
    "BraveSoftware/Brave-Browser/Application/brave.exe",
    "Chromium/Application/chrome.exe",
)
BRAK_WINDOWS = (
    "Na tym komputerze nie ma przeglądarki, której Kamil umie używać (Google Chrome, Microsoft Edge, Brave albo "
    "Chromium). Napisz człowiekowi, że wystarczy zainstalować jedną z nich."
)
PLIK_PORTU = "DevToolsActivePort"
# Na wolnym komputerze z Windowsem pierwszy start po włączeniu trwa nieraz dłużej niż pół minuty.
CZAS_STARTU_S = 90 if sys.platform == "win32" else 30
PUSTA = "about:blank"
STAN_STRONY = "[document.readyState, location.href]"
NARYSUJ = (
    "new Promise((k) => { if (document.visibilityState !== 'visible') return k(false); "
    "setTimeout(() => k(false), 1500); requestAnimationFrame(() => requestAnimationFrame(() => k(true))); })"
)

# klawisz -> (key, code, kod Windows, tekst)
KLAWISZE: dict[str, tuple[str, str, int, str]] = {
    "enter": ("Enter", "Enter", 13, "\r"),
    "tab": ("Tab", "Tab", 9, ""),
    "esc": ("Escape", "Escape", 27, ""),
    "gora": ("ArrowUp", "ArrowUp", 38, ""),
    "dol": ("ArrowDown", "ArrowDown", 40, ""),
    "lewo": ("ArrowLeft", "ArrowLeft", 37, ""),
    "prawo": ("ArrowRight", "ArrowRight", 39, ""),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "pageup": ("PageUp", "PageUp", 33, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""),
    "home": ("Home", "Home", 36, ""),
    "end": ("End", "End", 35, ""),
}
INNE_NAZWY = {
    "return": "enter",
    "escape": "esc",
    "up": "gora",
    "góra": "gora",
    "down": "dol",
    "dół": "dol",
    "left": "lewo",
    "right": "prawo",
    "arrowup": "gora",
    "arrowdown": "dol",
    "arrowleft": "lewo",
    "arrowright": "prawo",
}


class BladPrzegladarki(Exception):
    """Błąd do pokazania modelowi zwykłym tekstem."""


class StronaNieDziala(BladPrzegladarki):
    """Adres się nie otwiera (`kod` z przeglądarki, np. net::ERR_CONNECTION_REFUSED), a przeglądarka działa."""

    def __init__(self, adres: str, kod: str, tekst: str) -> None:
        super().__init__(tekst)
        self.adres, self.kod = adres, kod

    @property
    def brak_sieci(self) -> bool:
        return "INTERNET_DISCONNECTED" in self.kod


def znajdz(katalogi: list[Path] | None = None) -> Path | None:
    """Pierwsza przeglądarka z rodziny Chromium w /Applications albo ~/Applications, na Windowsie w folderach
    programów, a na Linuksie z PATH."""
    if katalogi is None and procesy.NA_WINDOWS:
        foldery = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        miejsca = (Path(f) / nazwa for nazwa in PROGRAMY_WINDOWS for f in foldery if f)
        return next((p for p in miejsca if p.is_file()), None)
    if katalogi is None and pamiec_procesow.LINUX:
        return next((Path(p) for n in PROGRAMY_LINUX if (p := shutil.which(n))), None)
    for k in katalogi or [Path("/Applications"), Path.home() / "Applications"]:
        for nazwa in PRZEGLADARKI:
            p = k / f"{nazwa}.app" / "Contents" / "MacOS" / nazwa
            if p.is_file():
                return p
    return None


def brak_przegladarki() -> str:
    if procesy.NA_WINDOWS:
        return BRAK_WINDOWS
    return BRAK_LINUX if pamiec_procesow.LINUX else BRAK


def argumenty(binarka: Path, profil: Path, dodatkowe: tuple[str, ...] = ()) -> list[str]:
    return [
        str(binarka),
        f"--user-data-dir={profil}",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        *dodatkowe,
        "about:blank",
    ]


def parametry_zrzutu(wycinek: dict | None) -> dict:
    return {"format": "png"} | ({"clip": wycinek, "captureBeyondViewport": True} if wycinek else {})


def nazwa_klawisza(klawisz: str) -> tuple[str, int]:
    """(nazwa z KLAWISZE, modyfikatory). Shift+Tab: tab z modyfikatorem 8."""
    k = (klawisz or "").strip().lower().replace(" ", "")
    shift = 0
    if k.startswith("shift+"):
        shift, k = 8, k[6:]
    k = INNE_NAZWY.get(k, k)
    if k not in KLAWISZE or (shift and k != "tab"):
        raise BladPrzegladarki(
            f"nie znam klawisza „{klawisz}”; dostępne: {', '.join(KLAWISZE)} i shift+tab. Tekst wpisuje przegladarka_wpisz."
        )
    return k, shift


_bez_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _Karta:
    """Polecenia do jednej karty stałym połączeniem: tylko ono dowiaduje się o okienku strony i może na nie odpowiedzieć."""

    def __init__(self, okno: Przegladarka, karta: str) -> None:
        self._okno, self._karta = okno, karta

    def __enter__(self) -> _Karta:
        self._okno.polecenie_karty(self._karta)
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def wyslij(self, metoda: str, parametry: dict | None = None, czas: float | None = None) -> dict:
        return self._okno.polecenie_karty(self._karta, metoda, parametry, czas)


class Przegladarka:
    def __init__(self, binarka: Path, profil: Path, dodatkowe: tuple[str, ...] = ()) -> None:
        self.binarka = binarka
        self.profil = profil
        self.dodatkowe = dodatkowe
        self.aktywna: str | None = None
        self._proces: subprocess.Popen | None = None
        self._wstaje = False  # uruchomiona, ale jeszcze nie odpowiedziała
        self._port: int | None = None
        self._ws: str | None = None
        self.okienka = Okienka()
        self.ladowanie = Ladowanie()
        self.pobrania = Pobrania()
        self._kanaly: dict[str, Polaczenie] = {}  # karta -> jej stałe połączenie
        self._zamek = threading.RLock()  # polecenia idą po kolei jednym połączeniem
        self._emulacja: dict[str, list[tuple[str, dict]]] = {}  # karta -> widok telefonu i kolory (widok.py)

    # --- start i życie okna -------------------------------------------------------------------------------------------
    def argv(self) -> list[str]:
        return argumenty(self.binarka, self.profil, self.dodatkowe)

    def _z_pliku(self) -> bool:
        """Połącz z przeglądarką, która już działa na tym profilu (np. po restarcie serwera)."""
        try:
            port_tekst, sciezka = (self.profil / PLIK_PORTU).read_text().split("\n")[:2]
            port = int(port_tekst)
            with _bez_proxy.open(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
                ws = json.loads(r.read()).get("webSocketDebuggerUrl") or ""
        except (OSError, ValueError):
            return False
        if not ws.endswith(sciezka.strip()):
            return False  # na tym porcie jest coś innego
        self._port, self._ws = port, f"ws://127.0.0.1:{port}{sciezka.strip()}"
        return True

    def dziala(self) -> bool:
        """Czy okno na tym profilu działa (także uruchomione przed restartem serwera). Niczego nie uruchamia."""
        return self._z_pliku()

    def _zgasla(self, czas: float) -> bool:
        """Czy przeglądarka już nie działa albo przestanie najwyżej za tyle sekund."""
        koniec = time.monotonic() + czas
        while self.dziala():
            if time.monotonic() > koniec:
                return False
            time.sleep(0.05)
        return True

    def _gasnie(self) -> bool:
        """Poza Makiem Chrome kończy się sam po zamknięciu ostatniej karty i jeszcze chwilę odpowiada: nowa karta by
        w nim przepadła, a nowe okno nie ruszy, dopóki stare trzyma profil."""
        if sys.platform == "darwin" or self.karty() or not self._zgasla(3):
            return False
        if self._proces is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._proces.wait(5)
        return True

    def uruchom(self) -> None:
        if self._z_pliku() and not self._gasnie():
            self._pozwol_zapisywac()
            return
        self._ws = self._port = None
        self.aktywna = None
        self._rozlacz_karty()
        # Druga przeglądarka na tym samym profilu oddałaby start pierwszej i zgasła, a bez pliku portu nie byłoby jak się
        # połączyć. Po nieudanym czekaniu czekamy więc dalej na tę samą, jeżeli jeszcze wstaje.
        ponownie = self._wstaje and self._proces is not None and self._proces.poll() is None
        if not ponownie:
            self.profil.mkdir(parents=True, exist_ok=True)
            (self.profil / PLIK_PORTU).unlink(missing_ok=True)
            self._proces = subprocess.Popen(  # noqa: S603 - stała ścieżka przeglądarki i stałe argumenty
                self.argv(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **procesy.opcje(),  # okno zostaje otwarte (z sesją człowieka), gdy serwer się zatrzyma
            )
            self._wstaje = True
        koniec = time.monotonic() + CZAS_STARTU_S
        while not self._z_pliku():
            if time.monotonic() > koniec:
                port = "jest" if (self.profil / PLIK_PORTU).exists() else "brak"
                log.warning(
                    "przeglądarka nie odpowiada po %s s (ponownie: %s, plik portu: %s)", CZAS_STARTU_S, ponownie, port
                )
                if ponownie:  # zawieszona: następna próba ma zacząć od nowa, a nie trafić znów na nią
                    self._porzuc()
                raise BladPrzegladarki(
                    f"przeglądarka nie wystartowała w {CZAS_STARTU_S} s; spróbuj raz jeszcze tym samym narzędziem; gdy znowu się nie uda, napisz człowiekowi dokładnie ten błąd, bez zgadywania przyczyny"
                )
            if self._proces.poll() is not None and not (self.profil / PLIK_PORTU).exists():
                raise BladPrzegladarki(
                    "przeglądarka zamknęła się zaraz po starcie; spróbuj raz jeszcze tym samym narzędziem; gdy znowu się nie uda, napisz człowiekowi dokładnie ten błąd, bez zgadywania przyczyny"
                )
            time.sleep(0.2)
        self._wstaje = False
        self._pozwol_zapisywac()

    def _porzuc(self) -> None:
        """Zamknij naszą przeglądarkę, która nie wstała. Nikt w niej jeszcze nic nie zrobił."""
        if self._proces is not None:
            procesy.zakoncz(self._proces)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._proces.wait(5)
        self._proces, self._wstaje = None, False

    def _pozwol_zapisywac(self) -> None:
        """Plik kliknięty na stronie zapisuje się w Pobrane/Kamil, a Kamil dostaje o nim notatkę (pobrania.py)."""
        with contextlib.suppress(BladCDP):  # samo okno ma działać i bez tego; następny krok spróbuje jeszcze raz
            self.pobrania.wlacz(self._ws or "")

    def uwagi(self, karta: str | None) -> dict:
        """Co Kamil ma wiedzieć poza treścią strony."""
        u = self.pobrania.uwagi(karta, lambda: [k["id"] for k in self.karty()])
        if karta in self._kanaly and (host := self._chciala_drukowac(karta)) is not None:
            u["strona"] = [{"karta": karta, "strona": host, "stan": "drukuj"}]
        return u

    def _chciala_drukowac(self, karta: str) -> str | None:
        """Host strony, która od ostatniego pytania wywołała drukowanie (przycisk „Drukuj potwierdzenie”)."""
        with contextlib.suppress(BladCDP), self._strona(karta) as c:
            r = c.wyslij("Runtime.evaluate", {"expression": CHCIALA_DRUKOWAC, "returnByValue": True}, 5)
            return (r.get("result") or {}).get("value")
        return None

    def zamknij(self) -> None:
        """Zamknij okno (testy i wyłączenie funkcji). Sesja w profilu zostaje na dysku."""
        self._rozlacz_karty()
        if self._ws is not None:
            try:
                self._przegladarka("Browser.close")
            except BladCDP:
                pass
        if self._proces is not None:
            try:
                self._proces.wait(10)
            except subprocess.TimeoutExpired:
                self._proces.kill()
        self.pobrania.wylacz()
        self._ws = self._port = self._proces = self.aktywna = None
        self._wstaje = False

    def _przegladarka(self, metoda: str, parametry: dict | None = None) -> dict:
        if self._ws is None:
            raise BladCDP("przeglądarka nie działa")
        with Polaczenie(self._ws) as c:
            return c.wyslij(metoda, parametry)

    # --- karty --------------------------------------------------------------------------------------------------------
    def karty(self) -> list[dict]:
        """Otwarte karty. Żadnej też wtedy, gdy okna już nie ma: zamknął je człowiek albo zgasło z ostatnią kartą."""
        try:
            cele = self._przegladarka("Target.getTargets").get("targetInfos") or []
        except BladCDP:
            if self._zgasla(1):
                return []
            raise
        return [
            {"id": c["targetId"], "tytul": c.get("title") or "", "adres": c.get("url") or ""}
            for c in cele
            if c.get("type") == "page" and not str(c.get("url") or "").startswith(("devtools:", "chrome-extension:"))
        ]

    def karta(self) -> str:
        """Aktywna karta; uruchamia przeglądarkę, gdy trzeba, i otwiera kartę, gdy żadnej nie ma."""
        self.uruchom()
        ids = [k["id"] for k in self.karty()]
        if self.aktywna not in ids:
            self.aktywna = (
                ids[0] if ids else self._przegladarka("Target.createTarget", {"url": "about:blank"})["targetId"]
            )
        return self.aktywna

    def przelacz(self, karta: str) -> None:
        self._przegladarka("Target.activateTarget", {"targetId": karta})
        self.aktywna = karta

    def nowa_karta(self, adres: str) -> str:
        """Nowa karta Kamila z tym adresem; od teraz to jego aktywna karta."""
        self.uruchom()
        self.aktywna = self._przegladarka("Target.createTarget", {"url": adres})["targetId"]
        return self.aktywna

    def zamknij_karte(self, karta: str) -> None:
        """Zamyka jedną kartę. OkienkoStrony: strona pyta, czy wyjść bez zapisu, i karta czeka na odpowiedź."""
        try:
            with self._strona(karta) as c:
                c.wyslij("Page.close", czas=5)  # jak krzyżyk; Target.closeTarget zamyka bez pytania o niezapisane dane
            for _ in range(15):
                if not self._jest(karta):
                    break
                self.js(karta, "stan")
                time.sleep(0.1)
        except OkienkoStrony:
            raise
        except BladCDP:
            pass  # właśnie się zamyka albo nie odpowiada
        if self._jest(karta):
            with contextlib.suppress(BladCDP):  # zdążyła zamknąć się sama
                self._przegladarka("Target.closeTarget", {"targetId": karta})
            koniec = time.monotonic() + 3  # przeglądarka odpowiada, zanim karta zniknie ze spisu
            while self._jest(karta) and time.monotonic() < koniec:
                time.sleep(0.05)
        self._zapomnij(karta)

    def _jest(self, karta: str) -> bool:
        return karta in {k["id"] for k in self.karty()}

    def _zapomnij(self, karta: str) -> None:
        with self._zamek:
            if (c := self._kanaly.pop(karta, None)) is not None:
                c.zamknij()
            self._rozlaczona_karta(karta)
            self._emulacja.pop(karta, None)
        if self.aktywna == karta:
            self.aktywna = None

    # --- polecenia na stronie -----------------------------------------------------------------------------------------
    def _strona(self, karta: str) -> _Karta:
        if self._port is None:
            raise BladCDP("przeglądarka nie działa")
        return _Karta(self, karta)

    def _kanal(self, karta: str) -> Polaczenie:
        c = self._kanaly.get(karta)
        if c is not None and not c.urwane:
            try:
                c.odbierz()
                return c
            except BladCDP:
                pass  # karta zamknięta i otwarta na nowo albo okno po restarcie: łączymy się jeszcze raz
        if c is not None:
            c.zamknij()
        self._rozlaczona_karta(karta)
        c = Polaczenie(f"ws://127.0.0.1:{self._port}/devtools/page/{karta}")
        c.na_zdarzenie = lambda m: self._zdarzenie(karta, m, c)
        self._kanaly[karta] = c
        c.wyslij("Page.enable")
        c.wyslij("Page.addScriptToEvaluateOnNewDocument", {"source": BEZ_OKIENKA_DRUKU})
        with contextlib.suppress(BladCDP):  # strona, która już jest na karcie
            c.wyslij("Runtime.evaluate", {"expression": BEZ_OKIENKA_DRUKU})
        for metoda, parametry in self._emulacja.get(karta, ()):  # przeglądarka zapomina widok razem z połączeniem
            c.wyslij(metoda, parametry)
        return c

    def emuluj(self, karta: str, polecenia: list[tuple[str, dict]]) -> None:
        """Karta udaje inny ekran albo inne kolory (widok.py), także po zerwaniu i odnowieniu połączenia."""
        with self._strona(karta) as c:
            for metoda, parametry in polecenia:
                c.wyslij(metoda, parametry)
        self._emulacja[karta] = list(polecenia)

    def _zdarzenie(self, karta: str, m: dict, c: Polaczenie) -> dict | None:
        self.ladowanie.zdarzenie(karta, m)
        return self.okienka.zdarzenie(karta, m, lambda: c.nadaj("Page.handleJavaScriptDialog", {"accept": True}))

    def polecenie_karty(
        self, karta: str, metoda: str = "", parametry: dict | None = None, czas: float | None = None
    ) -> dict:
        """Jedno polecenie na karcie. OkienkoStrony: strona pyta w okienku i na nic innego teraz nie odpowie.

        Bez `metoda` tylko sprawdza połączenie z kartą."""
        with self._zamek:
            c = self._kanal(karta)
            if not metoda:
                return {}
            self._sprawdz_okienko(karta, metoda)
            return c.wyslij(metoda, parametry, czas)

    def _sprawdz_okienko(self, karta: str, metoda: str) -> None:
        if (o := self.okienka.otwarte(karta)) and metoda != "Page.handleJavaScriptDialog":
            raise OkienkoStrony(o)

    def _rozlacz_karty(self) -> None:
        with self._zamek:
            kanaly, self._kanaly = self._kanaly, {}
        for karta, c in kanaly.items():
            c.zamknij()
            self._rozlaczona_karta(karta)

    def _rozlaczona_karta(self, karta: str) -> None:
        """Bez połączenia z kartą nie wiemy już nic o jej okienku ani o tym, czy coś się na niej wczytuje."""
        self.okienka.zamkniete(karta)
        self.ladowanie.zapomnij(karta)

    # --- okienka stron ------------------------------------------------------------------------------------------------
    def odpowiedz_okienku(self, karta: str, id_: str, ok: bool, tekst: str = "") -> dict:
        """Odpowiada na okienko o tym id. {"jest": False}: już go nie ma. `powtorz`: strona pozwoli wyjść dopiero przy
        następnej próbie (tak działa okno aplikacji)."""
        with self._strona(karta) as c:
            o = self.okienka.otwarte(karta)
            if o is None or o["id"] != id_:
                return {"jest": False}
            self.okienka.zamkniete(karta)  # przed odpowiedzią: strona może od razu otworzyć następne
            try:
                c.wyslij("Page.handleJavaScriptDialog", {"accept": ok, "promptText": tekst if ok else ""})
            except OkienkoStrony:
                pass  # już następne pytanie: pokaże je odczyt
        return {"jest": True, "powtorz": False}

    def komunikaty(self, karta: str) -> list[str]:
        """Komunikaty strony (alert), które zamknęliśmy od poprzedniego pytania."""
        return self.okienka.komunikaty(karta)

    def _pomocnik(self, karta: str, op: str) -> Any:  # noqa: ANN401, ARG002 - `op` czyta okno aplikacji
        """Połączenie dla jednej operacji pomocnika."""
        return self._strona(karta)

    def js(self, karta: str, op: str, **a: Any) -> Any:  # noqa: ANN401 - wynik pomocnika JS to dowolny JSON
        """Operacja pomocnika ze strona.POMOCNIK. Model nie ma narzędzia do własnego JavaScriptu."""
        with self._pomocnik(karta, op) as c:
            r = c.wyslij("Runtime.evaluate", {"expression": wyrazenie(op, **a), "returnByValue": True})
        if r.get("exceptionDetails"):
            raise BladCDP(str(r["exceptionDetails"].get("text") or "błąd na stronie"))
        return (r.get("result") or {}).get("value")

    def ustaw_pliki(self, karta: str, wyrazenie: str, sciezki: list[str]) -> bool:
        """Pliki w polu wyboru pliku, które zwraca `wyrazenie`. False: na stronie nie ma takiego pola.

        Odczyt elementu i wstawienie plików idą jednym połączeniem: identyfikator elementu ważny jest tylko w nim."""
        with self._strona(karta) as c:
            r = c.wyslij("Runtime.evaluate", {"expression": wyrazenie, "returnByValue": False})
            el = r.get("result") or {}
            if r.get("exceptionDetails") or el.get("subtype") != "node" or not el.get("objectId"):
                return False
            c.wyslij("DOM.setFileInputFiles", {"files": sciezki, "objectId": el["objectId"]})
        return True

    def nawiguj(self, karta: str, adres: str) -> None:
        with self._strona(karta) as c:
            r = c.wyslij("Page.navigate", {"url": adres}, czas=30)
        if r.get("isDownload"):
            raise BladPrzegladarki(
                f"pod {adres} jest plik do pobrania, a nie strona; na karcie nic się nie zmieniło. Weź go przez "
                "przegladarka_pobierz z tym adresem"
            )
        if r.get("errorText"):
            raise StronaNieDziala(
                adres,
                r["errorText"],
                f"nie udało się otworzyć {adres} ({r['errorText']}). Sprawdź adres (literówka, http czy https) i spróbuj "
                "raz jeszcze; gdy strona dalej się nie otwiera, napisz człowiekowi, że nie działa, z tym kodem błędu",
            )
        self.czekaj(karta)

    def historia(self, karta: str, o_ile: int) -> bool:
        """Wstecz (-1) albo dalej (1) w historii karty, z pominięciem pustych stron. False: dalej nic nie ma."""
        with self._strona(karta) as c:
            h = c.wyslij("Page.getNavigationHistory")
            wpisy, i = h.get("entries") or [], int(h.get("currentIndex") or 0) + o_ile
            while 0 <= i < len(wpisy) and wpisy[i].get("url") == PUSTA:
                i += o_ile
            if not 0 <= i < len(wpisy):
                return False
            c.wyslij("Page.navigateToHistoryEntry", {"entryId": wpisy[i]["id"]})
            koniec = time.monotonic() + 10  # do przejścia stara strona dalej mówi, że jest wczytana
            while c.wyslij("Page.getNavigationHistory").get("currentIndex") != i and time.monotonic() < koniec:
                time.sleep(0.1)
        self.czekaj(karta)
        return True

    def odswiez(self, karta: str) -> None:
        """Wczytuje adres karty od nowa. Nie Page.reload: ono wysłałoby drugi raz formularz, którego to jest wynik."""
        adres = next((k["adres"] for k in self.karty() if k["id"] == karta), "")
        if not adres.startswith(("http://", "https://")):
            raise BladPrzegladarki(
                "ta karta jest pusta, więc nie ma czego odświeżać; otwórz stronę (przegladarka_otworz)"
            )
        if "#" in adres:  # sam skok do miejsca na tej samej stronie niczego by nie wczytał
            self.nawiguj(karta, PUSTA)
        self.nawiguj(karta, adres)

    def czekaj(self, karta: str, czas: float = 15.0) -> None:
        """Do pełnego załadowania strony, na którą karta właśnie przechodzi, najwyżej `czas` sekund (potem pracujemy na
        tym, co jest)."""
        time.sleep(0.3)  # klik, Enter albo skrypt strony zdąży zacząć przejście
        koniec = time.monotonic() + czas
        gotowa = False
        while time.monotonic() < koniec:
            try:
                with self._strona(karta) as c:
                    r = c.wyslij("Runtime.evaluate", {"expression": STAN_STRONY, "returnByValue": True}, 5)
                stan, adres = (r.get("result") or {}).get("value") or ("", "")
                byla, gotowa = gotowa, stan == "complete" and not self._w_drodze(karta, adres)
                if gotowa and byla:  # dwa razy: wczytana strona często od razu przenosi na następną
                    self.narysuj(karta)
                    return
            except OkienkoStrony:
                return  # strona czeka na odpowiedź w okienku, nie na sieć
            except BladCDP:
                gotowa = False
                if not self._jest(karta):
                    return  # strona zamknęła swoją kartę
            time.sleep(0.2)

    def _w_drodze(self, karta: str, adres: str) -> bool:
        """Czy karta czeka na odpowiedź serwera, a `adres` to jeszcze poprzednia strona."""
        w = self.ladowanie.w_drodze(karta)
        if w is None and adres == PUSTA:  # nowa karta, a przeglądarka nie powiedziała, że już dokądś idzie
            return next((k["adres"] for k in self.karty() if k["id"] == karta), "") not in ("", PUSTA)
        return bool(w)

    def narysuj(self, karta: str) -> None:
        """Czeka, aż strona się narysuje (najwyżej 1,5 s): dopiero wtedy dostaje wiadomość o przewinięciu i pokazuje
        kolejne wiersze listy. Karta w tle nie rysuje się wcale, więc na nią nie czekamy."""
        try:
            with self._strona(karta) as c:
                c.wyslij("Runtime.evaluate", {"expression": NARYSUJ, "awaitPromise": True, "returnByValue": True}, 5)
        except OkienkoStrony:
            raise
        except BladCDP:
            pass  # strona właśnie się zmienia: następne polecenie i tak trafi już w nową

    def najedz(self, karta: str, x: float, y: float) -> None:
        """Kursor myszy nad punktem strony, bez klikania."""
        with self._strona(karta) as c:
            c.wyslij("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    def mysz(self, karta: str, x: float, y: float) -> None:
        """Jedno prawdziwe kliknięcie lewym przyciskiem w punkt strony."""
        with self._strona(karta) as c:
            c.wyslij("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            for typ in ("mousePressed", "mouseReleased"):
                c.wyslij(
                    "Input.dispatchMouseEvent",
                    {"type": typ, "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1},
                )

    def wstaw(self, karta: str, tekst: str) -> None:
        with self._strona(karta) as c:
            c.wyslij("Input.insertText", {"text": tekst})

    def klawisz(self, karta: str, klawisz: str) -> None:
        nazwa, modyfikatory = nazwa_klawisza(klawisz)
        key, code, kod, tekst = KLAWISZE[nazwa]
        wspolne = {"key": key, "code": code, "windowsVirtualKeyCode": kod, "modifiers": modyfikatory}
        with self._strona(karta) as c:
            c.wyslij("Input.dispatchKeyEvent", {"type": "keyDown", **wspolne, **({"text": tekst} if tekst else {})})
            c.wyslij("Input.dispatchKeyEvent", {"type": "keyUp", **wspolne})

    def zrzut(self, karta: str, wycinek: dict | None = None) -> bytes:
        """PNG tego, co widać; `wycinek`: prostokąt strony, także poza ekranem (clip z DevTools)."""
        self.przelacz(karta)
        with self._strona(karta) as c:
            r = c.wyslij("Page.captureScreenshot", parametry_zrzutu(wycinek), czas=30)
        if not r.get("data"):
            raise BladCDP("przeglądarka nie oddała obrazu")
        return base64.b64decode(r["data"])

    def do_pdf(self, karta: str, parametry: dict, limit: int) -> bytes:
        """Karta jako PDF, taka, jaka jest teraz na ekranie: z jej logowaniem i bez wczytywania od nowa."""
        with self._strona(karta) as c:
            r = c.wyslij("Page.printToPDF", {**parametry, "transferMode": "ReturnAsStream"}, czas=60)
            if not r.get("stream"):  # aplikacja oddaje plik od razu
                return base64.b64decode(r.get("data") or "")
            wynik = bytearray()
            try:
                while True:
                    x = c.wyslij("IO.read", {"handle": r["stream"], "size": 4 * 2**20}, czas=60)
                    dane = x.get("data") or ""
                    wynik += base64.b64decode(dane) if x.get("base64Encoded") else dane.encode("latin-1")
                    if len(wynik) > limit:
                        raise BladPrzegladarki(f"PDF tej strony ma ponad {limit // 2**20} MB")
                    if x.get("eof"):
                        return bytes(wynik)
            finally:
                with contextlib.suppress(BladCDP):
                    c.wyslij("IO.close", {"handle": r["stream"]})

    def pobierz(self, karta: str, adres: str, cel: Path, limit: int) -> dict:
        """Plik spod `adres` siecią przeglądarki (z jej sesją na stronie) prosto do pliku `cel`. Bez paska pobrań
        i bez JavaScriptu na stronie. Zwraca nagłówki odpowiedzi; większy niż `limit` bajtów: BladPrzegladarki."""
        with self._strona(karta) as c:
            ramka = c.wyslij("Page.getFrameTree")["frameTree"]["frame"]["id"]
            r = (
                c.wyslij(
                    "Network.loadNetworkResource",
                    {"frameId": ramka, "url": adres, "options": {"disableCache": False, "includeCredentials": True}},
                    czas=60,
                ).get("resource")
                or {}
            )
            kod = r.get("httpStatusCode")
            if not r.get("success") or not r.get("stream") or (kod and int(kod) >= 400):
                if r.get("stream"):
                    try:
                        c.wyslij("IO.close", {"handle": r["stream"]})
                    except BladCDP:
                        pass
                powod = f"strona odpowiedziała {int(kod)}" if kod else r.get("netErrorName") or "brak odpowiedzi"
                raise BladPrzegladarki(
                    f"nie udało się pobrać {adres} ({powod}). Gdy plik jest za logowaniem, otwórz stronę z nim, kliknij "
                    "jego link (przegladarka_kliknij) i wywołaj przegladarka_pobierz bez nr; gdy adres jest zły, weź link "
                    "z przegladarka_odczyt"
                )
            naglowki = {str(k).lower(): str(v) for k, v in (r.get("headers") or {}).items()}
            zapisano = 0
            try:
                with cel.open("wb") as f:
                    while True:
                        x = c.wyslij("IO.read", {"handle": r["stream"], "size": 4 * 2**20}, czas=60)
                        dane = (
                            base64.b64decode(x.get("data") or "")
                            if x.get("base64Encoded")
                            else str(x.get("data") or "").encode()
                        )
                        zapisano += len(dane)
                        if zapisano > limit:
                            raise BladPrzegladarki(
                                f"plik jest większy niż {limit // 2**20} MB, więc go nie pobieram; podaj człowiekowi "
                                "link do niego"
                            )
                        f.write(dane)
                        if x.get("eof"):
                            break
            except BaseException:
                cel.unlink(missing_ok=True)
                raise
            finally:
                try:
                    c.wyslij("IO.close", {"handle": r["stream"]})
                except BladCDP:
                    pass
        return naglowki
