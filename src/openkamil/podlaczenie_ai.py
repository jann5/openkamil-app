"""`openkamil podlacz ai`: konto AI i właściciel Kamila na serwerze zespołu, gdzie nie ma aplikacji na komputer.

Polecenie działa obok włączonego serwera, na tych samych danych: łączy konto Claude albo ChatGPT (loguje oficjalny
program dostawcy, Kamil nie widzi hasła), wybiera komunikatorom działające konto, pyta, kto jest właścicielem, i na
koniec sprawdza konto jednym krótkim zadaniem. Każdy błąd mówi, co się stało i co wpisać dalej. Serwer sam zauważa
nowe konto, więc zlecenia, które na nie czekały, ruszają bez ponownego uruchamiania.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from getpass import getpass
from pathlib import Path

from openkamil.ai.komunikatory import UstawieniaKanalu, WyborPracy, wczytaj, zapisz
from openkamil.ai.logowanie import DOSTAWCY, BladAi, LogowanieAi, domyslna_usluga
from openkamil.config import ustawienia
from openkamil.zespol import Zespol, zespol

W_DOCKERZE = "docker compose exec kamil openkamil podlacz ai"
KOMUNIKATORY = {"slack": "Slack", "teams": "Teams"}
KONTA = ("claude", "chatgpt")  # te konta łączy się na serwerze; reszta tylko w aplikacji na komputerze osoby
CO_ILE_S = 3.0  # jak często pytamy program ChatGPT, czy człowiek już się zalogował


class _Kreator:
    def __init__(
        self,
        usluga: LogowanieAi,
        zespol_: Zespol,
        katalog: Path,
        pisz: Callable[[str], None],
        pytaj: Callable[[str], str],
        pytaj_o_sekret: Callable[[str], str],
        czekaj: Callable[[float], None],
    ):
        self.usl, self.zespol, self.katalog = usluga, zespol_, katalog
        self.pisz, self.pytaj, self.pytaj_o_sekret, self.czekaj = pisz, pytaj, pytaj_o_sekret, czekaj
        self.w_toku: tuple[str, str | None] | None = None  # logowanie do anulowania, gdy człowiek przerwie

    def wybierz(self, pytanie: str, ile: int, domyslnie: int | None = None) -> int:
        """Numer z listy od 1 do `ile`. Enter bierze domyślny."""
        while True:
            t = self.pytaj(pytanie).strip()
            if not t and domyslnie is not None:
                return domyslnie
            if t.isdecimal() and 1 <= int(t) <= ile:
                return int(t)
            self.pisz(f"  Wpisz numer od 1 do {ile} i naciśnij Enter.")

    # --- konto AI -----------------------------------------------------------------------------------
    def konto(self) -> tuple[str, str, bool]:
        """(dostawca, konto, czy połączone teraz)."""
        self.pisz("Krok 1 z 3. Konto AI, na którym pracuje Kamil.")
        wpisy = [k for k in self.usl.konta() if not k["z_komputera"] and k["dostawca"] in KONTA]
        maja = {k["dostawca"] for k in wpisy}
        nowe = [{"dostawca": d, "konto": None, "zalogowany": False} for d in KONTA if d not in maja]
        wpisy = sorted(wpisy + nowe, key=lambda k: KONTA.index(k["dostawca"]))
        for i, k in enumerate(wpisy, 1):
            stan = "połączone" if k["zalogowany"] else "połączenie wygasło" if k["konto"] else "niepołączone"
            kto = " ".join(x for x in (k.get("etykieta"), k.get("tozsamosc") and f"({k['tozsamosc']})") if x)
            self.pisz(f"  {i}. {' '.join(x for x in (DOSTAWCY[k['dostawca']][1], kto) if x)}: {stan}")
        wygasle = [i for i, k in enumerate(wpisy, 1) if k["konto"] and not k["zalogowany"]]
        gotowe = [i for i, k in enumerate(wpisy, 1) if k["zalogowany"]]
        domyslnie = (wygasle + gotowe + [1])[0]
        nr = self.wybierz(f"  Które konto? Wpisz numer (Enter: {domyslnie}): ", len(wpisy), domyslnie)
        k = wpisy[nr - 1]
        d, nazwa = k["dostawca"], DOSTAWCY[k["dostawca"]][1]
        if k["zalogowany"]:
            self.pisz(f"  Konto {nazwa} jest już połączone.\n")
            return d, k["konto"], False
        self.pisz(f"  Przygotowuję logowanie {nazwa}. Za pierwszym razem pobieram program {nazwa}, to może potrwać…")
        self.w_toku = (d, k["konto"])
        wynik = self._claude(k["konto"]) if d == "claude" else self._chatgpt(k["konto"])
        self.w_toku = None
        self.pisz(f"  Połączone: {nazwa}{' (' + wynik['tozsamosc'] + ')' if wynik.get('tozsamosc') else ''}.\n")
        return d, wynik["konto"], True

    def _claude(self, konto: str | None) -> dict:
        s = self.usl.start("claude", konto, przegladarka="zdalna")
        self.pisz("  1. Otwórz ten adres w przeglądarce na swoim komputerze, zaloguj się i kliknij „Authorize”:")
        self.pisz(f"\n{s['adres']}\n")
        self.pisz("  2. Strona pokaże kod. Skopiuj go i wklej tutaj.")
        while True:
            kod = self.pytaj_o_sekret("  Wklej kod i naciśnij Enter (kod nie będzie widoczny): ")
            if not kod.strip():
                self.pisz("  Kod jest pusty. Skopiuj kod ze strony i wklej go tutaj.")
                continue
            try:
                return self.usl.kod("claude", kod, s["konto"])
            except BladAi as e:
                if not self.usl.status("claude", s["konto"])["logowanie_w_toku"]:
                    raise
                self.pisz(f"  {e.komunikat}")

    def _chatgpt(self, konto: str | None) -> dict:
        s = self.usl.start("chatgpt", konto, przegladarka="zdalna", metoda="kod")
        self.pisz("  1. Otwórz ten adres w przeglądarce na swoim komputerze i zaloguj się:")
        self.pisz(f"\n{s['adres']}\n")
        self.pisz(f"  2. Wpisz tam ten kod: {s['kod_urzadzenia'] or '(jest na stronie logowania)'}")
        self.pisz("  Jeśli strona odmawia, włącz logowanie kodem urządzenia w ChatGPT: Ustawienia › Bezpieczeństwo.")
        self.pisz("  W planach firmowych włącza je administrator. Czekam, aż skończysz…")
        while True:
            stan = self.usl.status("chatgpt", s["konto"])
            if stan["zalogowany"]:
                return stan
            if not stan["logowanie_w_toku"]:
                raise BladAi(504, "ChatGPT nie potwierdził logowania: kod wygasł albo strona odmówiła.")
            self.czekaj(CO_ILE_S)

    # --- które konto bierze komunikator -----------------------------------------------------------------
    def wybor_komunikatorow(self, dostawca: str, konto: str, nowe: bool) -> None:
        """Komunikator mógł wskazywać konto, które już nie działa: wtedy samo połączenie innego nic by nie dało."""
        nazwa = DOSTAWCY[dostawca][1]
        zapytano: bool | None = None
        for kanal, jak in KOMUNIKATORY.items():
            u = wczytaj(self.katalog, kanal)
            uzywane = self.usl.konto_do_pracy(*((u.wybor.dostawca, u.wybor.konto) if u else (None, None)))
            if uzywane is not None:
                wybrane = self.usl.konto_do_pracy(dostawca, konto)
                if not nowe or wybrane is None or uzywane[2].root == wybrane[2].root:
                    continue
                if zapytano is None:
                    t = self.pytaj(
                        f"  Kamil pracuje teraz na {DOSTAWCY[uzywane[0]][1]}. Przełączyć na {nazwa}? (t/n): "
                    )
                    zapytano = t.strip().lower() in ("t", "tak")
                if not zapytano:
                    continue
            elif self.usl.konto_do_pracy(dostawca, konto) is None:
                continue
            zapisz(self.katalog, kanal, UstawieniaKanalu(wybor=WyborPracy(dostawca=dostawca, konto=konto)))
            self.pisz(f"  Zlecenia z {jak} idą od teraz na konto {nazwa}.")

    # --- właściciel ------------------------------------------------------------------------------------
    def wlasciciel(self) -> bool:
        """Zleca właściciel; prośby innych czekają na jego zgodę. True: każdy zespół ma właściciela."""
        self.pisz(
            "Krok 2 z 3. Właściciel: osoba, od której Kamil przyjmuje zlecenia. Prośby innych czekają na jej zgodę."
        )
        self.zespol.uzupelnij_nazwy()
        zespoly: dict[tuple[str, str], list[dict]] = {}
        for o in self.zespol.osoby():
            if o["kanal"] in KOMUNIKATORY:
                zespoly.setdefault((o["kanal"], o["zespol"]), []).append(o)
        if not zespoly:
            self.pisz(
                "  Nikt jeszcze nie napisał do Kamila, więc nie ma kogo wybrać. Napisz do niego w Slacku „cześć”."
            )
            self.pisz(f"  Gdy odpowie, że nie zna właściciela, wpisz jeszcze raz: {polecenie()}\n")
            return False
        for (kanal, team), osoby in zespoly.items():
            jak = KOMUNIKATORY[kanal]
            imie = lambda o: o["nazwa"] or o["id"]  # noqa: E731
            if wl := self.zespol.wlasciciel(kanal, team):
                self.pisz(f"  {jak}: {self.zespol.nazwa(kanal, team, wl) or wl}.")
                continue
            self.pisz(f"  {jak}: do Kamila pisali:")
            for i, o in enumerate(osoby, 1):
                self.pisz(f"  {i}. {imie(o)}")
            wybrana = osoby[self.wybierz("  Kto jest właścicielem? Wpisz numer: ", len(osoby)) - 1]
            self._zapisz_wlasciciela(kanal, team, wybrana["id"])
            self.pisz(f"  Właściciel: {imie(wybrana)}. Napisz do Kamila jeszcze raz, jeśli czekasz na jakieś zlecenie.")
        self.pisz("")
        return True

    def _zapisz_wlasciciela(self, kanal: str, team: str, osoba: str) -> None:
        # Działający serwer zapisuje ten sam plik (kto pisał), więc sprawdzamy, czy wybór się utrzymał.
        for _ in range(3):
            self.zespol.ustaw_wlasciciela(kanal, team, osoba)
            self.czekaj(1.0)
            if self.zespol.wlasciciel(kanal, team) == osoba:
                return
        raise BladAi(500, "Nie udało się zapisać właściciela. Spróbuj jeszcze raz.")

    # --- próba -----------------------------------------------------------------------------------------
    def proba(self, dostawca: str, konto: str) -> bool:
        nazwa = DOSTAWCY[dostawca][1]
        self.pisz(f"Krok 3 z 3. Sprawdzam konto {nazwa} jednym krótkim zadaniem…")
        blad = self.usl.proba(dostawca, konto)
        if blad is None:
            self.pisz("  Działa.")
            return True
        if blad == "rate_limit":
            self.pisz(f"  Konto jest połączone, ale plan {nazwa} ma teraz wyczerpany limit. Nic nie musisz robić:")
            self.pisz("  zlecenia poczekają i ruszą same, gdy limit się odnowi.")
            return True
        self.pisz(
            {
                "auth": f"  {nazwa} odrzucił to logowanie. Połącz konto jeszcze raz.",
                "billing": f"  Konto jest połączone, ale {nazwa} nie pozwala na nim pracować: sprawdź na stronie {nazwa}, "
                "czy plan jest opłacony. Możesz też połączyć inne konto.",
            }.get(blad, f"  Konto jest połączone, ale {nazwa} teraz nie odpowiada. Sprawdź jeszcze raz za kilka minut.")
        )
        self.pisz(f"  Wpisz: {polecenie()}")
        return False


def polecenie() -> str:
    return ustawienia().polecenie_ai or "openkamil podlacz ai"


def podlacz_ai(
    pisz: Callable[[str], None] = print,
    pytaj: Callable[[str], str] = input,
    pytaj_o_sekret: Callable[[str], str] = getpass,
    czekaj: Callable[[float], None] = time.sleep,
    usluga: LogowanieAi | None = None,
    zespol_: Zespol | None = None,
) -> bool:
    """True: Kamil może pracować (konto działa i jest właściciel)."""
    # Bez tego Python wypisuje ślad błędu (np. brak sieci) prosto w okno. Człowiek dostaje zdanie z przyczyną.
    logging.getLogger("openkamil").addHandler(logging.NullHandler())
    u = ustawienia()
    pisz("Łączę Kamila z kontem AI. To zajmie około 3 minut. Przerwiesz klawiszami Ctrl+C.")
    if not u.polecenie_ai:
        pisz(f"Dane Kamila: {Path(u.katalog_danych).resolve()}")
        pisz(f"Jeśli Kamil działa w Dockerze, przerwij i wpisz: {W_DOCKERZE}")
    pisz("")
    k = None
    try:
        u.katalog_danych.mkdir(parents=True, exist_ok=True)
        k = _Kreator(
            usluga or domyslna_usluga(),
            zespol_ or zespol(),
            Path(u.katalog_danych),
            pisz,
            pytaj,
            pytaj_o_sekret,
            czekaj,
        )
        dostawca, konto, nowe = k.konto()
        k.wybor_komunikatorow(dostawca, konto, nowe)
        jest_wlasciciel = k.wlasciciel()
        dziala = k.proba(dostawca, konto)
    except (KeyboardInterrupt, EOFError) as e:
        if isinstance(e, EOFError):
            pisz("\nTo okno nie przyjmuje odpowiedzi. Uruchom polecenie w zwykłym terminalu, bez opcji -T.")
        else:
            pisz("\nPrzerwane.")
        pisz(f"Żeby dokończyć, wpisz: {polecenie()}")
        return False
    except (BladAi, ValueError) as e:
        pisz(f"\nNie udało się. {getattr(e, 'komunikat', None) or e}")
        pisz(f"Spróbuj jeszcze raz, wpisz: {polecenie()}")
        return False
    except OSError as e:
        pisz(f"\nNie udało się zapisać danych w {u.katalog_danych}: {e.strerror or e}.")
        pisz(f"Sprawdź wolne miejsce i prawa do tego folderu, potem wpisz: {polecenie()}")
        return False
    finally:
        if k is not None and k.w_toku is not None:
            k.usl.anuluj(*k.w_toku)
    if dziala and jest_wlasciciel:
        pisz("\nGotowe. Zlecenia, które czekały na konto AI, ruszą same w ciągu minuty.")
    elif dziala:
        pisz("\nKonto AI jest gotowe. Brakuje jeszcze właściciela, patrz krok 2.")
    return dziala and jest_wlasciciel
