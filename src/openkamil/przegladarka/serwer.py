"""Przeglądarka Kamila na serwerze: Chromium bez ekranu, z trwałym profilem i zdalną pomocą człowieka.

Na serwerze nikt nie widzi okna, więc gdy strona wymaga człowieka (logowanie, kod, captcha), prośba czeka tak samo jak w
aplikacji (uwaga.py), a człowiek ogląda kartę i klika na niej ze swojego urządzenia. Obraz i ruchy idą kanałem telefonu
(telefon.py), szyfrowane kluczem pary od urządzenia człowieka do tego serwera: przekaźnik po drodze widzi tylko
szyfrogram. Tego, co człowiek wpisze, nie dostaje model ani dziennik.

- Logowania przeżywają restart: profil leży w katalogu danych, a Chromium wraca do ostatnich kart, więc zostają też
  ciasteczka „do zamknięcia przeglądarki”.
- Przy braku pamięci system zamyka najpierw stronę na karcie. Karta wczytuje się wtedy od nowa, a Kamil o tym wie.
- Nieużywana przeglądarka zamyka się po kwadransie i oddaje pamięć; karty wracają przy następnym użyciu.
"""

from __future__ import annotations

import atexit
import base64
import functools
import json
import logging
import os
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from openkamil import pamiec_procesow, uwaga
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony, Polaczenie
from openkamil.przegladarka.listy_strony import Listy
from openkamil.przegladarka.okno import PUSTA, BladPrzegladarki, Przegladarka, parametry_zrzutu
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.przegladarka.strona import RUSZA

log = logging.getLogger(__name__)

SZEROKOSC, WYSOKOSC = 1280, 900
WAZNOSC_S = 10 * 60  # tyle prośba czeka na człowieka, tak samo jak w aplikacji
PAMIETAMY_S = 60 * 60  # skończona prośba: Kamil może jeszcze zapytać, jak się skończyła
BEZCZYNNA_S = 15 * 60
TRZYMAMY_S = 24 * 3600  # krok na karcie czeka na zgodę człowieka
JAKOSCI = (70, 45, 25)
# Polecenia, które zmieniają stronę: gdy na karcie pomaga człowiek, Kamil ich nie wykona.
_RUSZAJACE = re.compile(
    r"Input\.|Page\.(navigate|navigateToHistoryEntry|reload|close|handleJavaScriptDialog)$|DOM\.setFileInputFiles$|Emulation\."
)
_KLAWISZE = {  # klawisz z podglądu -> (kod Windows, tekst)
    "Enter": (13, "\r"),
    "Tab": (9, ""),
    "Backspace": (8, ""),
    "Delete": (46, ""),
    "Escape": (27, ""),
    "ArrowLeft": (37, ""),
    "ArrowUp": (38, ""),
    "ArrowRight": (39, ""),
    "ArrowDown": (40, ""),
    "Home": (36, ""),
    "End": (35, ""),
    "PageUp": (33, ""),
    "PageDown": (34, ""),
}
_FORMULARZ = """(() => {
  const widac = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== "hidden"; };
  const jest = (d) => {
    for (const e of d.querySelectorAll("input")) {
      const t = (e.type || "").toLowerCase(), a = (e.autocomplete || "").toLowerCase();
      const n = `${e.name} ${e.id} ${e.placeholder} ${e.getAttribute("aria-label") || ""}`;
      if (!widac(e) || e.disabled) continue;
      if (t === "password" || /username|password|one-time-code/.test(a)) return true;
      if (["text", "email", "tel"].includes(t) && /login|user|e-?mail|phone|telefon|konto|account/i.test(n) &&
        /log ?in|sign ?in|zaloguj|logowanie/i.test(`${d.title} ${location.href} ${(e.form || d.body).innerText}`)) return true;
    }
    for (const r of d.querySelectorAll("iframe")) { try { if (widac(r) && r.contentDocument && jest(r.contentDocument)) return true; } catch { /* inna domena */ } }
    return false;
  };
  return jest(document);
})()"""

PADLA = (
    "zabrakło pamięci na tę stronę i system ją zamknął. Karta wczyta się od nowa przy następnym kroku; gdy to się "
    "powtarza, zamknij inne karty (przegladarka_zamknij_karte) albo otwórz lżejszą wersję strony"
)
ZA_CIEZKA = (
    "strona {} bierze więcej pamięci, niż zostało na serwerze: system zamknął ją drugi raz z rzędu. Karta jest teraz "
    "pusta. Zamknij inne karty (przegladarka_zamknij_karte) i otwórz tę stronę jeszcze raz albo otwórz jej lżejszą "
    "wersję lub weź te dane z innego źródła"
)
Z_RZEDU_S = 120  # padła znowu w tym czasie od wczytania: kolejne wczytanie skończyłoby się tak samo
NIE_RUSZYLA = (
    "przeglądarka na serwerze nie wystartowała. Spróbuj raz jeszcze tym samym narzędziem; gdy znowu się nie uda, napisz "
    "człowiekowi, że opiekun serwera ma sprawdzić ustawienia kontenera z Kamilem, i "
    "podaj ten szczegół: "
)


@dataclass
class Przejecie:
    id: str
    okno: OknoSerwera
    karta: str
    powod: str
    utworzono: float
    stan: str = uwaga.CZEKA

    @property
    def do(self) -> float:
        return self.utworzono + WAZNOSC_S


_przejecia: dict[str, Przejecie] = {}  # wspólne dla wszystkich przeglądarek serwera
_blokada = threading.RLock()


def _przejecie(id_: str) -> Przejecie | None:
    with _blokada:
        teraz = time.time()
        for k, p in list(_przejecia.items()):
            if p.stan == uwaga.CZEKA and teraz > p.do:
                p.stan = uwaga.WYGASLO
            if teraz > p.do + PAMIETAMY_S:
                del _przejecia[k]
        return _przejecia.get(id_)


class OknoSerwera(Przegladarka):
    """Chromium bez ekranu na jednym profilu. Prośby do człowieka mają ten sam kształt co w OknoAplikacji."""

    def __init__(self, binarka: Path, profil: Path, przegladarka: str = GLOWNA, zamek: threading.RLock | None = None):
        super().__init__(binarka, profil)
        self.przegladarka = przegladarka
        self._zamek_narzedzi = zamek or threading.RLock()  # trzyma go narzędzie w trakcie pracy
        self._uzyta = time.monotonic()
        self._trzymane: dict[str, float] = {}
        self._padly: set[str] = set()
        self._podniesione: dict[str, float] = {}  # karta -> kiedy wczytała się po braku pamięci
        self._notatki: dict[str, list[dict]] = {}
        self._czlowiek = threading.local()
        self._pilnuje = False
        self._listy = Listy(lambda ramka: Polaczenie(f"ws://127.0.0.1:{self._port}/devtools/page/{ramka}"))

    # --- start --------------------------------------------------------------------------------------------------------
    def _przedstawia_sie(self) -> list[str]:
        """Bez słowa „Headless” w nazwie przeglądarki: część stron odmawia wtedy nawet zwykłego logowania."""
        try:
            r = subprocess.run(  # noqa: S603 - ta sama przeglądarka i stały argument
                [str(self.binarka), "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        if not (m := re.search(r"(\d+)\.\d+\.\d+", r.stdout)):
            return []
        return [
            f"--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{m[1]}.0.0.0 "
            "Safari/537.36"
        ]

    def argv(self) -> list[str]:
        argv = [
            str(self.binarka),
            f"--user-data-dir={self.profil}",
            "--headless=new",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            f"--window-size={SZEROKOSC},{WYSOKOSC}",
            "--password-store=basic",  # na serwerze nie ma pęku kluczy, a pytanie o niego zatrzymałoby start
            "--disable-gpu",
            "--accept-lang=pl-PL,pl,en-US,en",
            *self._przedstawia_sie(),
            PUSTA,
        ]
        return pamiec_procesow.ustepujace(argv, pamiec_procesow.USTEPUJE_OKNO)

    def uruchom(self) -> None:
        self._uzyta = time.monotonic()
        if self._z_pliku():
            self._pozwol_zapisywac()
            self._pilnuj()
            return
        self.profil.mkdir(parents=True, exist_ok=True)
        self._zdejmij_stary_zamek()
        self._wracaj_do_kart()
        self._padly.clear()
        try:
            super().uruchom()
        except BladPrzegladarki as e:
            raise BladPrzegladarki(NIE_RUSZYLA + self._czemu_nie()) from e
        self._bez_pustych()
        self._pilnuj()

    def _czemu_nie(self) -> str:
        """Ostatnie słowa Chromium przy krótkiej próbie: bez nich opiekun nie wie, czego brakuje. Próba jest na pustym
        profilu, tak jak prawdziwy start; bez profilu Chromium pada wcześniej i na czym innym."""
        try:
            with tempfile.TemporaryDirectory(prefix="chromium-", ignore_cleanup_errors=True) as profil:
                r = subprocess.run(  # noqa: S603 - ta sama przeglądarka i stałe argumenty
                    [
                        str(self.binarka),
                        f"--user-data-dir={profil}",
                        "--headless=new",
                        "--disable-gpu",
                        "--dump-dom",
                        PUSTA,
                    ],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=15,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired) as e:
            return type(e).__name__
        if r.returncode == 0:
            return "sama przeglądarka działa, ale nie rusza na zapisanym profilu"
        linie = [x for x in r.stderr.splitlines() if x.strip() and "dbus" not in x]
        # Kilka, bo ostatnia bywa pusta w treści („Try --help”), a powód stoi nad nią.
        return (" | ".join(linie[-3:]) or f"kod {r.returncode}")[-300:]

    def _zdejmij_stary_zamek(self) -> None:
        """Zamek profilu po poprzednim kontenerze (albo zawieszonym Chromium) nie pozwala wystartować. Profil jest tylko
        nasz, a do działającej przeglądarki dołączylibyśmy przez plik portu."""
        zamek = self.profil / "SingletonLock"
        with suppress(OSError, ValueError):
            komputer, _, pid = os.readlink(zamek).rpartition("-")
            if (
                komputer == socket.gethostname()
                and str(self.profil).encode() in Path(f"/proc/{pid}/cmdline").read_bytes()
            ):
                os.kill(int(pid), signal.SIGKILL)
                time.sleep(0.5)
        for nazwa in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            (self.profil / nazwa).unlink(missing_ok=True)

    def _wracaj_do_kart(self) -> None:
        """Ustawienie „kontynuuj tam, gdzie skończyłeś”: bez niego Chromium przy starcie kasuje ciasteczka sesji."""
        plik = self.profil / "Default" / "Preferences"
        try:
            d = json.loads(plik.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        if not isinstance(d, dict):
            d = {}
        d["session"] = {**(d.get("session") or {}), "restore_on_startup": 1}
        # Po nagłym zatrzymaniu Chromium pytałoby człowieka, czy przywrócić karty; tu nie ma kto odpowiedzieć.
        d["profile"] = {**(d.get("profile") or {}), "exit_type": "Normal", "exited_cleanly": True}
        plik.parent.mkdir(parents=True, exist_ok=True)
        tmp = plik.with_name("Preferences.kamil")
        tmp.write_text(json.dumps(d), "utf-8")
        tmp.replace(plik)

    def _bez_pustych(self) -> None:
        """Start zawsze dokłada pustą kartę; obok przywróconych nie jest potrzebna."""
        with suppress(BladCDP):
            ks = self.karty()
            puste = [k["id"] for k in ks if k["adres"] == PUSTA]
            for k in puste if len(puste) < len(ks) else puste[1:]:
                self._przegladarka("Target.closeTarget", {"targetId": k})

    def _pilnuj(self) -> None:
        with _blokada:
            if self._pilnuje:
                return
            self._pilnuje = True
        atexit.register(self.zamknij)  # zamknięta po ludzku dopisuje ciasteczka na dysk
        threading.Thread(target=self._zamykaj_bezczynna, daemon=True, name="przegladarka-bezczynna").start()

    def _zamykaj_bezczynna(self) -> None:
        while True:
            time.sleep(60)
            with self._zamek_narzedzi:
                if self.bezczynna() and self._z_pliku():
                    log.info("przeglądarka: zamknięta po %d min bez pracy", BEZCZYNNA_S // 60)
                    self.zamknij()

    def bezczynna(self) -> bool:
        if time.monotonic() - self._uzyta < BEZCZYNNA_S:
            return False
        if any(time.time() < do for do in self._trzymane.values()):
            return False
        return not any(p["przegladarka"] == self.przegladarka for p in self.przejecia())

    # --- karty --------------------------------------------------------------------------------------------------------
    def czyja(self, karta: str) -> str | None:
        with _blokada:
            p = next((p for p in _przejecia.values() if p.karta == karta), None)
        if p is not None:
            return p.okno.przegladarka
        return self.przegladarka if self._z_pliku() and self._jest(karta) else None

    def zamknij_karte(self, karta: str) -> None:
        self._wolne(karta)
        super().zamknij_karte(karta)
        self._trzymane.pop(karta, None)

    def _zdarzenie(self, karta: str, m: dict, c: Polaczenie) -> dict | None:
        if m.get("method") == "Inspector.targetCrashed":
            self._padly.add(karta)
            raise BladCDP(PADLA)
        return super()._zdarzenie(karta, m, c)

    def _kanal(self, karta: str) -> Polaczenie:
        c = self._kanaly.get(karta)
        if c is not None:
            with suppress(BladCDP):
                c.odbierz()  # tu dochodzi wiadomość, że system zamknął stronę
        if karta in self._padly:
            self._podnies(karta)
        nowy = self._kanaly.get(karta) is not c or c is None
        k = super()._kanal(karta)
        if nowy or k is not c:
            k.wyslij("Inspector.enable")
            # Strona zachowuje się jak na wierzchu, także gdy Kamil pracuje w tym czasie na innej karcie.
            k.wyslij("Emulation.setFocusEmulationEnabled", {"enabled": True})
        return k

    def _podnies(self, karta: str) -> None:
        adres = next((k["adres"] for k in self.karty() if k["id"] == karta), "")
        if (stare := self._kanaly.pop(karta, None)) is not None:
            stare.zamknij()
        self._rozlaczona_karta(karta)
        za_ciezka = adres not in ("", PUSTA) and time.monotonic() - self._podniesione.pop(karta, -Z_RZEDU_S) < Z_RZEDU_S
        with Polaczenie(f"ws://127.0.0.1:{self._port}/devtools/page/{karta}") as c:
            c.wyslij("Page.navigate", {"url": PUSTA if za_ciezka else adres or PUSTA}, czas=30)
        self._padly.discard(karta)
        if za_ciezka:
            raise BladCDP(ZA_CIEZKA.format(urlsplit(adres).hostname or ""))
        self._podniesione[karta] = time.monotonic()
        self._notatki.setdefault(karta, []).append(
            {"strona": urlsplit(adres).hostname or "", "stan": "wczytana_po_bledzie"}
        )

    def polecenie_karty(
        self, karta: str, metoda: str = "", parametry: dict | None = None, czas: float | None = None
    ) -> dict:
        self._uzyta = time.monotonic()
        if metoda and _RUSZAJACE.match(metoda):
            self._wolne(karta)
        return super().polecenie_karty(karta, metoda, parametry, czas)

    def _pomocnik(self, karta: str, op: str):  # noqa: ANN202
        if op in RUSZA:
            self._wolne(karta)
        return super()._pomocnik(karta, op)

    def _wolne(self, karta: str) -> None:
        if getattr(self._czlowiek, "tak", False):
            return
        with _blokada:
            zajete = [
                p for p in list(_przejecia.values()) if p.okno is self and _przejecie(p.id) and p.stan == uwaga.CZEKA
            ]
        for p in zajete:
            if karta in (p.karta, self._widok(p.karta)):
                raise CzlowiekMaOkno(
                    f"człowiek ma teraz to okno ({uwaga.POWODY.get(p.powod, 'pomoc')}). Nie klikaj i nie pisz tam; "
                    "poczekaj na niego narzędziem przegladarka_czekaj_na_czlowieka"
                )

    # --- prośby do człowieka ------------------------------------------------------------------------------------------
    def przejmij(
        self, karta: str | None, powod: str, opis: str = "", *, pokaz: bool = True, sprawdz: bool = False
    ) -> dict:
        """Jak OknoAplikacji.przejmij; okna nie ma gdzie pokazać, więc człowiek zawsze wchodzi z karty na czacie."""
        del opis, pokaz  # opis trzyma uwaga.py
        karta = karta or self.karta()
        r = {"id": "", "karta": karta, "pokazano": False, "nieobecny": True, "formularz": True}
        if sprawdz and not self._formularz(karta):
            return {**r, "formularz": False}
        with _blokada:
            p = next((p for p in list(_przejecia.values()) if p.karta == karta and _przejecie(p.id)), None)
            if p is not None and p.stan == uwaga.CZEKA:  # ta sama karta: nadal jedna prośba, z nowym powodem i czasem
                p.powod, p.utworzono = powod, time.time()
            else:
                p = Przejecie(f"j{secrets.token_hex(6)}", self, karta, powod, time.time())
                _przejecia[p.id] = p
        return {**r, "id": p.id}

    def _formularz(self, karta: str) -> bool:
        koniec = time.monotonic() + 3  # strona potrafi dorysować formularz chwilę po wczytaniu
        while True:
            r = self.polecenie_karty(karta, "Runtime.evaluate", {"expression": _FORMULARZ, "returnByValue": True})
            if (r.get("result") or {}).get("value"):
                return True
            if time.monotonic() > koniec:
                return False
            time.sleep(0.3)

    def przejecie(self, id_: str) -> dict:
        p = _przejecie(id_)
        if p is None:
            return {"stan": "nie_ma"}
        return {"id": p.id, "karta": p.karta, "powod": p.powod, "stan": p.stan, "koniec": p.do * 1000}

    def stan_przejecia(self, id_: str) -> str:
        return str(self.przejecie(id_)["stan"])

    def zakoncz_przejecie(self, id_: str, stan: str) -> None:
        if (p := _przejecie(id_)) is not None and p.stan == uwaga.CZEKA:
            p.stan = stan
            p.okno._listy.zamknij(id_)  # noqa: SLF001 - ta sama klasa

    def przejecia(self) -> list[dict]:
        with _blokada:
            trwa = [p for p in list(_przejecia.values()) if _przejecie(p.id) and p.stan == uwaga.CZEKA]
        return [{**self.przejecie(p.id), "przegladarka": p.okno.przegladarka} for p in trwa]

    def obecnosc(self) -> dict:
        return {"nieobecny": True, "widac": False}

    def trzymaj(self, karta: str) -> None:
        self._trzymane[karta] = time.time() + TRZYMAMY_S

    def sejf(self, karta: str) -> dict:  # noqa: ARG002 - Hasła Kamila są tylko w aplikacji na komputerze
        return {"strona": "", "wpisy": [], "gdzie_indziej": []}

    def uwagi(self, karta: str | None) -> dict:
        u: dict = super().uwagi(karta)
        u["strona"] = self._notatki.pop(karta or "", []) + u.get("strona", [])
        if p := next((p for p in self.przejecia() if p["karta"] == karta), None):
            u["przejecie"] = p
        return u

    # --- człowiek na karcie -------------------------------------------------------------------------------------------
    def _trwa(self, id_: str) -> Przejecie:
        p = _przejecie(id_)
        if p is None or p.stan != uwaga.CZEKA:
            raise BladPrzegladarki("ta prośba jest już zamknięta")
        return p

    def _widok(self, karta: str) -> str:
        """Karta, którą widzi człowiek: gdy strona otworzyła okienko logowania („Zaloguj przez Google”), to okienko."""
        with suppress(BladCDP):
            cele = [
                c for c in self._przegladarka("Target.getTargets").get("targetInfos") or [] if c.get("type") == "page"
            ]
            for _ in range(5):
                nastepne = [c["targetId"] for c in cele if c.get("openerId") == karta]
                if not nastepne:
                    break
                karta = nastepne[-1]
        return karta

    def _jako_czlowiek(self, karta: str, metoda: str, parametry: dict | None = None, czas: float = 10) -> dict:
        self._czlowiek.tak = True
        try:
            return self.polecenie_karty(karta, metoda, parametry, czas)
        finally:
            self._czlowiek.tak = False

    def klatka_przejecia(self, id_: str, najwyzej: int | None = None) -> dict:
        """Obraz karty prośby (JPEG w base64), tylko dla człowieka. `najwyzej`: tyle bajtów mieści kanał do telefonu."""
        p = self._trwa(id_)
        return p.okno._klatka(p, najwyzej)  # noqa: SLF001 - ta sama klasa

    def _klatka(self, p: Przejecie, najwyzej: int | None) -> dict:
        karta = self._widok(p.karta)
        if lista := self._listy.otwarta(p.id):
            return {"okienko": lista}
        try:
            m = self._jako_czlowiek(karta, "Page.getLayoutMetrics").get("cssVisualViewport") or {}
            w, h = int(m.get("clientWidth") or SZEROKOSC), int(m.get("clientHeight") or WYSOKOSC)
            for jakosc, skala in [*((j, 1.0) for j in JAKOSCI), (JAKOSCI[-1], 0.6)]:
                par: dict = {"format": "jpeg", "quality": jakosc}
                if skala != 1:
                    par["clip"] = {
                        "x": m.get("pageX", 0),
                        "y": m.get("pageY", 0),
                        "width": w,
                        "height": h,
                        "scale": skala,
                    }
                dane = self._jako_czlowiek(karta, "Page.captureScreenshot", par).get("data") or ""
                if not najwyzej or len(dane) * 3 // 4 <= najwyzej:
                    break
        except OkienkoStrony as e:
            return {"okienko": e.okienko}
        k = next((k for k in self.karty() if k["id"] == karta), {"adres": "", "tytul": ""})
        return {
            "dane": dane,
            "szerokosc": w,
            "wysokosc": h,
            "adres": k["adres"],
            "tytul": k["tytul"],
            "do": p.do * 1000,
        }

    def wejscie_przejecia(self, id_: str, ruch: dict) -> None:
        """Ruch człowieka: klik, kółko, tekst, klawisz albo odpowiedź na okienko strony. Treści nigdzie nie zapisujemy."""
        p = self._trwa(id_)
        p.okno._wejscie(p, p.okno._widok(p.karta), ruch)  # noqa: SLF001 - ta sama klasa

    def _wejscie(self, p: Przejecie, karta: str, d: dict) -> None:
        rodzaj = d.get("rodzaj")
        with suppress(OkienkoStrony):  # klik otworzył okienko strony: pokaże je następny obraz
            if rodzaj == "okienko" and self._listy.ma(p.id, str(d.get("okienko"))):
                self._z_listy(p.id, d)
            elif rodzaj == "okienko":
                self._czlowiek.tak = True
                try:
                    self.odpowiedz_okienku(karta, str(d.get("okienko")), d.get("ok") is True, str(d.get("tekst") or ""))
                finally:
                    self._czlowiek.tak = False
            elif rodzaj in ("klik", "kolko"):
                m = self._jako_czlowiek(karta, "Page.getLayoutMetrics").get("cssVisualViewport") or {}
                punkt = {
                    "x": round(float(d["x"]) * (m.get("clientWidth") or SZEROKOSC)),
                    "y": round(float(d["y"]) * (m.get("clientHeight") or WYSOKOSC)),
                }
                if rodzaj == "klik" and self._listy.otworz(
                    p.id, functools.partial(self._jako_czlowiek, karta), punkt["x"], punkt["y"]
                ):
                    return  # rozwiniętej listy nie ma na obrazie: człowiek dostanie jej pozycje
                if rodzaj == "kolko":
                    zdarzenia = [{"type": "mouseWheel", "deltaX": 0, "deltaY": round(float(d.get("dy") or 0))}]
                else:
                    przycisk = {"button": "left", "buttons": 1, "clickCount": 1}
                    zdarzenia = [
                        {"type": "mouseMoved"},
                        *({"type": t, **przycisk} for t in ("mousePressed", "mouseReleased")),
                    ]
                for z in zdarzenia:
                    self._jako_czlowiek(karta, "Input.dispatchMouseEvent", {**z, **punkt})
            elif rodzaj == "tekst":
                self._jako_czlowiek(karta, "Input.insertText", {"text": str(d.get("tekst") or "")})
            elif rodzaj == "klawisz":
                nazwa = str(d.get("klawisz"))
                kod, tekst = _KLAWISZE[nazwa]
                wspolne = {
                    "key": nazwa,
                    "code": nazwa,
                    "windowsVirtualKeyCode": kod,
                    "modifiers": 8 if d.get("shift") else 0,
                }
                dol = {"type": "keyDown", "text": tekst} if tekst else {"type": "rawKeyDown"}
                self._jako_czlowiek(karta, "Input.dispatchKeyEvent", {**dol, **wspolne})
                self._jako_czlowiek(karta, "Input.dispatchKeyEvent", {"type": "keyUp", **wspolne})

    def _z_listy(self, prosba: str, d: dict) -> None:
        co, _, od = (nr := str(d.get("tekst") or "")).partition(":")
        if d.get("ok") is not True:
            self._listy.zamknij(prosba)
        elif co == "od" and od.isdecimal():
            self._listy.pokaz_od(prosba, int(od))
        elif not (nr.isdecimal() and self._listy.wybierz(prosba, str(d.get("okienko")), int(nr))):
            raise BladPrzegladarki("ta lista na stronie zmieniła się w międzyczasie")

    def zrzut(self, karta: str, wycinek: dict | None = None) -> bytes:
        """Bez przełączania: człowiek może w tym czasie pracować na innej karcie."""
        r = self.polecenie_karty(karta, "Page.captureScreenshot", parametry_zrzutu(wycinek), 30)
        self.aktywna = karta
        if not r.get("data"):
            raise BladCDP("przeglądarka nie oddała obrazu")
        return base64.b64decode(r["data"])
