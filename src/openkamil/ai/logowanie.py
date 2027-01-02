"""Usługa łączenia konta AI: start logowania, kod, status, wylogowanie.

Wszystko robi oficjalne CLI dostawcy na koncie osoby (osobny katalog stanu 0700). Ten kod:
- uruchamia `login` dostawcy w pseudoterminalu i wyciąga z wyjścia adres do otwarcia (oraz jednorazowy kod urządzenia),
- przekazuje kod wpisany przez człowieka prosto do stdin procesu CLI i niczego z nim nie robi: nie zapisuje, nie loguje,
  nie odsyła w odpowiedzi,
- pyta CLI o status i wylogowuje przez CLI. Nie czyta plików z poświadczeniami.

Jedno logowanie naraz na konto, z limitem czasu. Zgodność z warunkami dostawców sprawdza `providers.policy`.

Tryb logowania zależy od tego, GDZIE jest przeglądarka człowieka, a nie od adresu żądania ani od trybu serwera:
- `lokalna`: przeglądarka jest na tym samym komputerze co serwer (tylko `client_runtime`). CLI samo otwiera przeglądarkę
  i kończy po powrocie na adres lokalny. Żadnego kodu.
- `zdalna`: przeglądarka jest gdzie indziej (np. serwer zespołu). Claude: kod wklejony ze strony logowania.
  ChatGPT: domyślnie „adres” (zwykłe `codex login`: człowiek wkleja adres, na który wróciła przeglądarka, a my przekazujemy
  go do lokalnego wywołania zwrotnego tego samego CLI; to ręczna wersja oficjalnego tunelu portu 1455 z dokumentacji
  Codex, nie wymaga żadnych ustawień konta), albo „kod” (`login --device-auth`: kod urządzenia wpisywany na stronie OpenAI;
  wymaga włączenia logowania kodem urządzenia w ustawieniach ChatGPT).
- `zdalna` z metodą „aplikacja” (ChatGPT): przekaźnik „serwer z aplikacją”. CLI na serwerze startuje jak na
  komputerze (adres zwrotny na pętli zwrotnej), a strona otwiera aplikację OpenKamil na komputerze człowieka z jednorazowym
  biletem. Aplikacja pobiera adres logowania, nasłuchuje na tym samym porcie u siebie, otwiera przeglądarkę, a po „Zezwól”
  odsyła samo zapytanie (code i state) szyfrowanym połączeniem do tej sesji. Bilet działa raz i krótko; code i state
  trafiają tylko do CLI tej sesji, niczego nie zapisujemy ani nie logujemy. Patrz `przekaznik_odbior`/`przekaznik_zwrot`.
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from openkamil.ai import instalator, programy
from openkamil.config import ustawienia
from openkamil.jeden import jeden_na_proces
from openkamil.providers import (
    AccountError,
    AccountStore,
    AgyAdapter,
    ClaudeAdapter,
    CodexAdapter,
    CopilotAdapter,
    CursorAdapter,
    GrokAdapter,
    LokalnyAdapter,
    PolicyError,
    ProviderAdapter,
    PtyLogin,
    opisy,
    policy,
    uzycie,
)
from openkamil.providers.accounts import SYSTEM_DOZWOLONY, ZostalyPliki
from openkamil.providers.adres_modelu import ZlyAdres, rozbierz
from openkamil.providers.base import Busy, RunRequest, Status
from openkamil.providers.lokalny import SERWERY, BladLokalny
from openkamil.zdania_serwera import tu

log = logging.getLogger("openkamil.ai")
# Plik w katalogu konta: program dostawcy ostatnio potwierdził logowanie. Pusty, bez żadnych danych.
POLACZONE = "POLACZONE"

# Identyfikator w API -> (dostawca w warstwie providers, nazwa, czy w trybie zdalnym CLI czeka na kod wklejony przez człowieka).
# Codex w trybie zdalnym kończy sam, gdy człowiek wpisze kod na stronie OpenAI.
# Na komputerze lokalnym (client_runtime) wszystkie trzy logują się bez kodu: CLI otwiera przeglądarkę i kończy po powrocie
# na adres lokalny. Claude dopuszcza wtedy kod awaryjny (gdy przeglądarka nie wróci na adres lokalny).
# Jak często odświeżamy zużycie limitu: ChatGPT pytamy za darmo, Claude wymaga krótkiego zadania.
LIMIT_CODEX_S = 120
PONOW_PAKIET_S = 900  # po nieudanym pobraniu pełnej paczki Codex następna próba najwcześniej po 15 min
LIMIT_CLAUDE_S = 3600
DOSTAWCY: dict[str, tuple[str, str, bool]] = {
    "claude": ("claude", "Claude", True),
    "chatgpt": ("codex", "ChatGPT", False),
    "lokalny": ("lokalny", tu("Model na tym komputerze"), False),
}
# Ollama i LM Studio (providers/lokalny.py). Nie ma tu logowania ani planu: „konto” to program z modelem na komputerze
# człowieka, a rozmowę prowadzi Codex. Kont domyślnych nie ma, id konta to klucz z SERWERY.
LOKALNY = "lokalny"
# Dostawcy, których nigdzie nie widać, dopóki nie ma ich w `dodatkowe_ai` (config.py). Aplikacja na komputer włącza
# wszystkich czterech (desktop/main.js), każdego po próbie zamknięcia na prawdziwym programie z podstawionym modelem.
DODATKOWI: dict[str, tuple[str, str, bool]] = {
    "copilot": ("copilot", "GitHub Copilot", False),
    "gemini": ("gemini", "Gemini", True),
    "cursor": ("cursor", "Cursor", False),
    "grok": ("grok", "Grok", False),
}
DOSTAWCY |= {k: v for k, v in DODATKOWI.items() if k in ustawienia().dodatkowe_ai.replace(" ", "").split(",")}
Z_LOGOWANIEM = tuple(d for d in DOSTAWCY if d != LOKALNY)
# Serwer jednej osoby: człowiek loguje się tam do oficjalnego Claude.
NA_SERWERZE = ("claude",)
# Serwer, który człowiek prowadzi sam: decyzja z 24.12.2026. Grok i Copilot dalej czekają. Model lokalny działa tam na
# innym komputerze w sieci właściciela, pod adresem, który on sam poda (`dodaj_adres`).
NA_WLASNYM = (*NA_SERWERZE, "chatgpt", LOKALNY)


def nazwa_wylaczonego(dostawca: str | None) -> str | None:
    """Nazwa dostawcy, którego ta wersja nie włącza, a ktoś wybrał go wcześniej; inaczej None."""
    return DODATKOWI[dostawca][1] if dostawca in DODATKOWI and dostawca not in DOSTAWCY else None


def tylko_wlasciciela(dostawca: str) -> bool:
    """Czy z konta tego dostawcy może korzystać tylko jego właściciel, także gdy sam się zgadza (providers.policy)."""
    return dostawca in DOSTAWCY and policy.tylko_wlasciciel(DOSTAWCY[dostawca][0])


WYLACZONY = "{nazwa} jest w tej wersji Kamila wyłączone. Połącz Claude albo ChatGPT w Ustawieniach › Konta AI."
# Nazwy programów w katalogu Kamila (na Windows z rozszerzeniem .exe).
PROGRAMY = {
    p: n + (".exe" if sys.platform == "win32" else "")
    for p, n in {
        "claude": "claude",
        "codex": "codex",
        "copilot": f"copilot-{instalator.COPILOT_WERSJA}",
        "gemini": f"agy-{instalator.AGY_WERSJA}",
        "cursor": f"cursor-{instalator.CURSOR_WERSJA}",
        "grok": f"grok-{instalator.GROK_WERSJA}",
    }.items()
}
MODELE_S = 300  # jak długo trzymamy katalog modeli konta (s)
MODELE_LOKALNE_S = 10  # model na komputerze człowiek dodaje i usuwa sam, a pytanie nic nie kosztuje
UZYTE_MODELE = "MODELE.json"  # przy koncie: jaki model program uruchomił pod skrótem
_NAZWA_MODELU = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")  # to, co idzie do programu jako argument
KLASY: dict[str, type[ProviderAdapter]] = {
    "claude": ClaudeAdapter,
    "codex": CodexAdapter,
    "copilot": CopilotAdapter,
    "gemini": AgyAdapter,
    "cursor": CursorAdapter,
    "grok": GrokAdapter,
}

MAX_KOD = 4096
ZNAK_WYGASLO = "WYGASLO"  # pusty plik w katalogu konta: dostawca odrzucił to logowanie
PRZEGLADARKI = ("lokalna", "zdalna")
METODY = ("adres", "kod", "aplikacja")
# Przekaźnik aplikacji: dostawcy, których CLI ma adres zwrotny na pętli zwrotnej (ChatGPT :1455).
# Claude w kontenerze pokazuje kod do wklejenia, więc zostaje przy kodzie.
PRZEKAZNIK = ("chatgpt",)
BILET_ODBIOR_S = 120  # tyle aplikacja ma na odebranie biletu po kliknięciu „Połącz” (potem tylko „Nie działa?”)
_BILET = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
_ZAPYTANIE = re.compile(r"^[^\s\"'<>#]+$")
# Adres, na który wraca przeglądarka po zalogowaniu w ChatGPT (strona „nie można połączyć”): bierzemy z niego tylko zapytanie.
BILET_NIEWAZNY = "Ten link logowania jest nieważny. Kliknij „Połącz” na stronie Kamila jeszcze raz."
BILET_UZYTY = "Ten link logowania był już użyty albo wygasł. Kliknij „Połącz” na stronie Kamila jeszcze raz."
_ADRES_ZWROTNY = re.compile(r"(?:https?://)?(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?/auth/callback\?([^\s\"'<>#]+)")
_PETLA_ZWROTNA = {"localhost", "127.0.0.1", "::1"}


def _wywolaj_zwrotke(port: int, sciezka: str, przekierowania: int = 3) -> int:
    """Odtwarza to, co zrobiłaby przeglądarka na pętli zwrotnej: GET na wywołanie zwrotne CLI i przekierowania na TEN
    SAM port (np. `codex login` po wymianie kodu odsyła na własne /success i kończy się dopiero, gdy ta strona się
    wczyta). Poza ten port nie wychodzimy. Zwraca ostatni kod HTTP; treść nie jest zapisywana ani logowana."""
    for _ in range(przekierowania + 1):
        polaczenie = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        try:
            polaczenie.request("GET", sciezka)
            odpowiedz = polaczenie.getresponse()
            kod_http = odpowiedz.status
            cel = odpowiedz.getheader("Location") or ""
            odpowiedz.read(2048)
        finally:
            polaczenie.close()
        if kod_http not in (301, 302, 303, 307, 308) or not cel:
            return kod_http
        u = urlsplit(cel)
        if u.scheme not in ("", "http") or (u.hostname and (u.hostname not in _PETLA_ZWROTNA or u.port != port)):
            return kod_http  # przekierowanie poza CLI (np. strona dostawcy): przeglądarki tu nie ma, kończymy
        sciezka = (u.path or "/") + (f"?{u.query}" if u.query else "")
    return kod_http


def _otworz_strone(adres: str) -> None:
    """Strona logowania w przeglądarce człowieka (tylko Windows, `AccountStore.strone_otwiera_kamil`)."""
    try:
        os.startfile(adres)  # type: ignore[attr-defined]  # noqa: S606
    except OSError as e:  # np. brak domyślnej przeglądarki: okno Kamila dalej pokazuje odnośnik
        log.warning("logowanie: system nie otworzył strony (%s)", type(e).__name__)


def normalizuj_kod_claude(tekst: str) -> str:
    """Claude oczekuje „kod#state”. Ludzie często wklejają zamiast tego cały adres strony z kodem
    (…/oauth/code/callback?code=…&state=…) albo kod ze spacjami czy przełamaniem linii z telefonu.
    Zamieniamy to na postać, którą przyjmuje CLI. Nic nie zapisujemy ani nie logujemy."""
    t = "".join(tekst.split())  # usuwa spacje, tabulatory i przełamania wklejone razem z kodem
    if "code=" in t:
        q = parse_qs(urlsplit(t if "://" in t else "https://x/?" + t.split("?", 1)[-1]).query)
        kod, stan = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
        if kod:
            return f"{kod}#{stan}" if stan else kod
    return t


@dataclass(frozen=True)
class StanKonta:
    """Stan połączenia konta AI jednej osoby u jednego dostawcy. Publiczny kontrakt dla wykonawcy zadań (nie zmieniać bez uprzedzenia).

    dostepny=False oznacza, że tego dostawcy nie wolno albo nie da się użyć (powod: tekst dla człowieka). zalogowany to odpowiedź
    samego CLI dostawcy; Kamil nie czyta poświadczeń. tozsamosc to e-mail lub nazwa, jeśli CLI ją podaje (nigdy token).
    """

    dostawca: str  # id API: claude, chatgpt, gemini…
    osoba: str
    dostepny: bool
    zalogowany: bool
    powod: str | None = None
    tozsamosc: str | None = None
    metoda: str | None = None
    wygasa: str | None = None
    logowanie_w_toku: bool = False
    konto: str = ""  # identyfikator konta osoby u dostawcy (domyślne: identyfikator osoby małymi literami)


MAX_PROB = 5
MAX_KONT = 10  # kont AI na osobę
MAX_ETYKIETA = 60
_KONTO_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


class BladAi(Exception):
    """Błąd z komunikatem dla człowieka i kodem HTTP."""

    def __init__(self, status: int, komunikat: str):
        komunikat = tu(komunikat)
        super().__init__(komunikat)
        self.status, self.komunikat = status, komunikat


@dataclass
class Sesja:
    login: PtyLogin
    start: float
    wklej: str | None  # co człowiek wkleja do Kamila: "kod", "adres" albo nic (None)
    kod_awaryjny: bool = False
    przegladarka: str = "lokalna"
    metoda: str | None = None  # ChatGPT zdalnie: "adres" albo "kod"
    port_zwrotny: int | None = None  # port lokalnego wywołania zwrotnego CLI (metoda „adres”)
    proby: int = 0
    nowe_konto: str | None = None  # (dostawca, konto), jeśli ta sesja założyła konto: sprzątamy je, gdy się nie uda
    z_komputera: tuple[str, bool] | None = None  # (dostawca/konto, czy odrzucone): do teraz logowanie z tego komputera
    # Przekaźnik aplikacji (metoda „aplikacja”): skrót SHA-256 biletu (sam bilet zna tylko strona i aplikacja), termin
    # odbioru, czy aplikacja już go odebrała, oczekiwany state i adres logowania do przekazania aplikacji. Tylko w pamięci.
    bilet_skrot: str | None = None
    bilet_do: float = 0.0
    odebrany: bool = False
    stan_oauth: str | None = field(default=None, repr=False)
    adres_logowania: str | None = field(default=None, repr=False)
    timer: threading.Timer | None = field(default=None, repr=False)


ZOSTALO_PO_KONCIE = (
    "Nie udało się usunąć wszystkich plików konta {}, bo używa ich inny program. "
    "Zamknij programy AI i spróbuj jeszcze raz."
)
NIE_URUCHOMIL_SIE = "Komputer nie uruchomił programu {}. Zamknij niepotrzebne programy i spróbuj jeszcze raz."
NIE_URUCHOMIL_WINDOWS = (
    "Windows nie pozwolił uruchomić programu {}. Zwykle blokuje go antywirus albo zasady firmy: "
    "zezwól na niego i spróbuj jeszcze raz."
)


BRAK_SIECI, NIEZNANY = "sieć", "nieznany"  # powody, które mają własne zdanie w _zapewnij_program
PRZERWANE = "Logowanie zostało przerwane. Zacznij od początku."
_BLEDY_SIECI = (errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH)


def _powod_bledu_instalacji(e: Exception) -> str:
    """Zdanie dla człowieka. Pełny dysk i brak praw to nie kłopot z siecią: ponowne pobieranie nic by nie dało. Winę
    na internet zrzucamy tylko wtedy, gdy to naprawdę sieć: odmowa serwera (HTTPError) nią nie jest."""
    nr = e.errno if isinstance(e, OSError) else None
    if getattr(e, "winerror", None) in (225, 226, 1260):  # antywirus znalazł „wirusa”, usunął plik albo zasady firmy
        return "Antywirus albo zasady firmy zablokowały ten program. Zezwól na niego i spróbuj jeszcze raz."
    if nr in (errno.ENOSPC, errno.EDQUOT):
        return "Na dysku brakuje miejsca. Zwolnij około 1 GB."
    if nr in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "Nie mogę zapisać programu w folderze danych Kamila. Sprawdź prawa do tego folderu."
    if isinstance(e, urllib.error.HTTPError):
        return NIEZNANY
    siec = isinstance(e, urllib.error.URLError | ConnectionError | TimeoutError | http.client.HTTPException)
    return BRAK_SIECI if siec or isinstance(e, socket.gaierror | ssl.SSLError) or nr in _BLEDY_SIECI else NIEZNANY


def _program_w_katalogu(prov: str, katalog_cli: Path) -> Path | None:
    """Program dostawcy pobrany przez Kamila do `katalog_cli`, albo None."""
    kandydat = (instalator.pakiet_codex(katalog_cli) if prov == "codex" else None) or (
        Path(katalog_cli) / "bin" / PROGRAMY[prov]
    )
    return kandydat if kandydat.exists() else None


def zbuduj_adaptery(
    store: AccountStore, katalog_cli: Path | None = None, *, szukaj: bool = False
) -> dict[str, ProviderAdapter]:
    """Adaptery z programami z `katalog_cli/bin` (własna instalacja Kamila) albo z PATH. Z `szukaj` (aplikacja na
    komputer) Kamil sprawdza też typowe miejsca instalacji, żeby nie pobierać programu, który człowiek już ma."""
    out: dict[str, ProviderAdapter] = {}
    for prov, klasa in KLASY.items():
        exe = None
        if katalog_cli is not None:
            kandydat = _program_w_katalogu(prov, katalog_cli)
            if kandydat is not None:
                exe = [str(kandydat)]
        if exe is None and klasa.wlasny_program and katalog_cli is not None:
            exe = [str(Path(katalog_cli) / "bin" / PROGRAMY[prov])]  # jeszcze niepobrany
        if exe is None and szukaj and shutil.which(PROGRAMY[prov]) is None:
            znaleziony = programy.znajdz(PROGRAMY[prov].removesuffix(".exe"))
            if znaleziony is not None:
                exe = [str(znaleziony)]
        out[prov] = klasa(store, executable=exe)
    return out


class LogowanieAi:
    """Konto AI to trójka (osoba, dostawca, konto). Osoba może mieć wiele kont, także kilka u tego samego dostawcy
    (np. Claude firmowe i prywatne). Każde konto ma własny katalog stanu CLI i własne poświadczenia. Bez podanego `konto`
    używane jest konto domyślne osoby (identyfikator = identyfikator osoby małymi literami)."""

    def __init__(
        self,
        store: AccountStore,
        adaptery: dict[str, ProviderAdapter],
        *,
        tryb: str = "client_runtime",
        kontener_dedykowany: bool = False,
        wlasciciel: str = "lokalny",
        limit_s: float = 600,
        katalog_instalacji: Path | None = None,
    ):
        self.store, self.adaptery = store, adaptery
        if "codex" in adaptery and LOKALNY not in adaptery:
            adaptery[LOKALNY] = LokalnyAdapter(store, executable=adaptery["codex"].exe)
        self.tryb, self.kontener_dedykowany, self.wlasciciel, self.limit_s = (
            tryb,
            kontener_dedykowany,
            wlasciciel,
            limit_s,
        )
        self._sesje: dict[str, Sesja] = {}  # klucz: "dostawca/konto"
        self._proba: tuple[str, object] | None = None  # ostatni wybór człowieka: tylko on może otworzyć stronę
        self._bilety: dict[str, str] = {}  # skrót biletu przekaźnika -> klucz sesji
        self._lock = threading.Lock()
        self._lock_limitow = threading.Lock()
        self._proba_claude: dict[str, float] = {}  # ostatnie krótkie sprawdzenie limitu Claude na konto
        # Aplikacja na komputer: brakujący program dostawcy Kamil pobiera sam (instalator.py) do tego katalogu.
        self.katalog_instalacji = katalog_instalacji
        self._instalacje: dict[str, threading.Thread] = {}
        self._lock_dodatkow = threading.Lock()
        self._blad_pakietu = -PONOW_PAKIET_S  # czas ostatniej nieudanej próby (monotonic)
        self._bledy_instalacji: dict[str, str] = {}
        self._postep: dict[str, tuple[int, int | None]] = {}  # pobrane bajty, rozmiar całości
        # Katalog modeli na konto: (czas, modele). CLI pyta dostawcę, więc nie przy każdym otwarciu menu.
        self._modele: dict[str, tuple[float, list[dict]]] = {}
        # Konta, na których dostawca odrzucił logowanie w trakcie zlecenia (token wygasł albo cofnięty), choć pliki
        # logowania wciąż leżą na dysku. Aplikacja pokazuje przy nich „Połącz ponownie”, a praca idzie najpierw na inne
        # konta. Człowiek może jednak zalogować się poza Kamilem (np. w terminalu), więc zlecenie, które nie ma innego
        # konta, pyta dostawcę jeszcze raz (`konto_mimo_odrzucenia`). Klucz: katalog konta. Tu tylko konta
        # z tego komputera; konta z własnym katalogiem mają znacznik na dysku (_zapisz_wygaslo).
        self._wygasle: set[str] = set()
        # Odrzucone konta, na których właśnie idzie ta jedna próba. Dla człowieka dalej są do „Połącz ponownie”: samo
        # próbowanie to jeszcze nie połączenie. Znikają, gdy praca na koncie ruszy (konto_dziala).
        self._w_probie: set[str] = set()
        self._nowe_logowanie: dict[str, float] = {}  # katalog konta -> kiedy (monotonic) człowiek zaczął nowe logowanie

    # --- pomocnicze -----------------------------------------------------------------------------
    @property
    def lokalnie(self) -> bool:
        """Sprzęt należy do osoby, więc nie obowiązują ograniczenia naszego hostingu."""
        return self.tryb == "client_runtime"

    @property
    def na_komputerze(self) -> bool:
        """Osoba siedzi przy tym samym komputerze. Na jej własnym serwerze nie: loguje się z przeglądarki gdzie indziej."""
        return self.lokalnie and not ustawienia().wlasny_serwer

    def _kod(self, dostawca: str, klucz: str | None = None) -> tuple[bool, bool]:
        """(wymaga_kodu, kod_awaryjny): z trwającej sesji, a bez niej według trybu serwera (domyślnie)."""
        s = self._sesje.get(klucz) if klucz else None
        if s is not None:
            return s.wklej is not None, s.kod_awaryjny
        wymaga = DOSTAWCY[dostawca][2]
        if not self.na_komputerze:
            return wymaga, False
        return False, dostawca == "claude"

    def _tryb_logowania(self, dostawca: str, przegladarka: str | None, metoda: str | None) -> tuple[str, str | None]:
        """(przegladarka, metoda) faktycznie użyte. Lokalna przeglądarka możliwa tylko, gdy CLI działa na tym komputerze."""
        if przegladarka is not None and przegladarka not in PRZEGLADARKI:
            raise BladAi(400, "Nieznane położenie przeglądarki: lokalna albo zdalna.")
        if metoda is not None and metoda not in METODY:
            raise BladAi(400, "Nieznana metoda logowania: adres, kod albo aplikacja.")
        gdzie = przegladarka or ("lokalna" if self.na_komputerze else "zdalna")
        if gdzie == "lokalna" and not self.na_komputerze:
            gdzie = "zdalna"  # serwer zespołu nie ma przeglądarki człowieka na tym samym komputerze
        if metoda == "aplikacja":
            if gdzie != "zdalna" or dostawca not in PRZEKAZNIK:
                raise BladAi(400, "Dla tego konta nie ma logowania przez aplikację OpenKamil.")
            return gdzie, metoda
        if gdzie == "zdalna" and not DOSTAWCY[dostawca][2]:  # program sam czeka na koniec logowania na stronie
            return gdzie, (metoda or "adres") if dostawca in PRZEKAZNIK else "kod"
        return gdzie, None

    def _wpis(self, dostawca: str) -> tuple[str, str, bool]:
        if dostawca not in DOSTAWCY:
            raise BladAi(404, f"Nieznany dostawca: {dostawca}")
        return DOSTAWCY[dostawca]

    def _id_konta(self, osoba: str, konto: str | None) -> tuple[str, str]:
        """(identyfikator publiczny, identyfikator katalogu). Katalog zawiera osobę, więc „firmowe” dwóch osób to dwa konta."""
        o = osoba.lower()
        if not konto or konto == o:
            return o, o
        if not _KONTO_ID.match(konto):
            raise BladAi(400, "Niepoprawny identyfikator konta: małe litery, cyfry, „-” i „_”, do 40 znaków.")
        return konto, f"{o}__{konto}"

    def _katalog(self, prov: str, aid: str) -> Path:
        return self.store.base / prov / aid

    def _konta_osoby(self, osoba: str):
        """(id API dostawcy, id konta) dla istniejących kont osoby."""
        wstecz = {v[0]: k for k, v in DOSTAWCY.items()}
        for prov, api_id in wstecz.items():
            katalog = self.store.base / prov
            if not katalog.exists():
                continue
            for d in sorted(katalog.iterdir()):
                znacznik = d / "OWNER"
                if not (znacznik.exists() and znacznik.read_text("utf-8").strip() == osoba):
                    continue
                if d.name == osoba.lower():
                    yield api_id, d.name
                elif d.name.startswith(osoba.lower() + "__"):
                    yield api_id, d.name[len(osoba) + 2 :]

    def _konto(self, dostawca: str, osoba: str | None = None, konto: str | None = None, utworz: bool = True):
        """(adapter, Account albo None, id konta). Bez `utworz` nie zakłada katalogu dla nieistniejącego konta."""
        prov, _, _ = self._wpis(dostawca)
        o = osoba or self.wlasciciel
        kid, aid = self._id_konta(o, konto)
        if not self._katalog(prov, aid).exists():
            if not utworz:
                return self.adaptery[prov], None, kid
            if sum(1 for _ in self._konta_osoby(o)) >= MAX_KONT:
                raise BladAi(400, f"Możesz mieć najwyżej {MAX_KONT} kont AI. Odłącz któreś, żeby dodać nowe.")
        try:
            return self.adaptery[prov], self.store.account(prov, aid, o), kid
        except AccountError as e:
            raise BladAi(403, str(e)) from None

    @staticmethod
    def _etykieta(acct) -> str | None:
        if acct is None:
            return None
        p = acct.root / "NAZWA"
        return p.read_text(encoding="utf-8").strip() or None if p.exists() else None

    @staticmethod
    def _zapisz_etykiete(acct, etykieta: str | None) -> None:
        if not etykieta:
            return
        tekst = "".join(c for c in etykieta if c.isprintable()).strip()[:MAX_ETYKIETA]
        if tekst:
            fd = os.open(acct.root / "NAZWA", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(tekst)

    def _zainstalowany(self, adapter: ProviderAdapter) -> bool:
        if adapter is self.adaptery.get(LOKALNY) and "codex" in self.adaptery:
            jest = self._zainstalowany(self.adaptery["codex"])
            adapter.exe = self.adaptery["codex"].exe  # ten sam program, także po pobraniu nowego
            return jest
        if shutil.which(adapter.exe[0]) is not None:
            return True
        if self.katalog_instalacji is None:
            return False
        # Program mógł pobrać inny proces (na serwerze zespołu: polecenie `openkamil podlacz ai`), gdy ten już działał.
        prov = next((k for k, a in self.adaptery.items() if a is adapter), None)
        program = _program_w_katalogu(prov, self.katalog_instalacji) if prov is not None else None
        if program is None or shutil.which(str(program)) is None:
            return False
        adapter.exe = [str(program)]
        return True

    # --- wygasłe logowanie ----------------------------------------------------------------------
    def _czy_wygaslo(self, acct) -> bool:
        return acct.root.as_posix() in self._wygasle or (not acct.system and (acct.root / ZNAK_WYGASLO).exists())

    def _do_polaczenia(self, acct) -> bool:
        """Co widzi człowiek: konto odrzucone, także w trakcie kolejnej próby, której wyniku jeszcze nie ma."""
        return self._czy_wygaslo(acct) or acct.root.as_posix() in self._w_probie

    def konto_dziala(self, acct) -> None:
        """Praca na koncie ruszyła albo się udała: próba po odrzuceniu skończona dobrze."""
        self._w_probie.discard(acct.root.as_posix())

    def _zapisz_wygaslo(self, acct) -> None:
        """Konto z własnym katalogiem: znacznik na dysku, bo działający serwer i polecenie `openkamil podlacz ai` to dwa
        procesy, a po ponownym uruchomieniu to logowanie dalej nie działa. Konto z tego komputera (logowanie samego
        człowieka, które naprawia on poza Kamilem): tylko w pamięci."""
        if not acct.system:
            try:
                (acct.root / ZNAK_WYGASLO).touch(mode=0o600)
                return
            except OSError:
                log.warning("znacznik wygasłego logowania: nie udało się zapisać, zostaje w pamięci")
        self._wygasle.add(acct.root.as_posix())

    def _usun_wygaslo(self, acct) -> None:
        self._w_probie.discard(acct.root.as_posix())
        self._wygasle.discard(acct.root.as_posix())
        (acct.root / ZNAK_WYGASLO).unlink(missing_ok=True)

    @staticmethod
    def _widoczni(dostawcy: tuple[str, ...]) -> tuple[str, ...]:
        """Na serwerze jednej osoby tylko ci z listy: na naszym NA_SERWERZE, na jej własnym NA_WLASNYM."""
        u = ustawienia()
        if not u.serwer_osoby:
            return dostawcy
        lista = NA_WLASNYM if u.wlasny_serwer else NA_SERWERZE
        return tuple(d for d in dostawcy if d in lista)

    def _powod_niedostepny(self, dostawca: str, osoba: str | None = None) -> str | None:
        prov, nazwa, _ = self._wpis(dostawca)
        o = osoba or self.wlasciciel
        if dostawca not in self._widoczni((dostawca,)):
            return f"{nazwa}: na serwerze jeszcze niedostępne."
        try:
            policy.check(prov, self.tryb, o, o, self.kontener_dedykowany)
        except PolicyError:
            if dostawca == LOKALNY:
                return "Model z komputera działa tylko wtedy, gdy Kamil jest uruchomiony na tym samym komputerze."
            return f"{nazwa}: na tym serwerze niedostępne (warunki dostawcy)."
        if not self._zainstalowany(self.adaptery[prov]) and self.katalog_instalacji is None:
            if dostawca == LOKALNY:
                prov, nazwa = "codex", "Codex"
            return f"Nie znaleziono programu „{PROGRAMY[prov]}”. Zainstaluj oficjalny program {nazwa} i uruchom Kamila ponownie."
        return None

    # --- instalacja programów dostawców (aplikacja na komputer) -------------------------------------
    def _stan_instalacji(self, prov: str) -> str | None:
        """None (program jest), "potrzebna", "trwa" albo "blad"."""
        prov = "codex" if prov == LOKALNY else prov
        if self._zainstalowany(self.adaptery[prov]):
            return None
        t = self._instalacje.get(prov)
        if t is not None and t.is_alive():
            return "trwa"
        return "blad" if prov in self._bledy_instalacji else "potrzebna"

    def _instaluj(self, prov: str) -> None:
        instalator.POSTEP.set(lambda pobrane, calosc: self._postep.__setitem__(prov, (pobrane, calosc)))
        try:
            sciezka = instalator.zainstaluj(prov, PROGRAMY[prov], self.katalog_instalacji)
            self.adaptery[prov] = KLASY[prov](self.store, executable=[str(sciezka)])
        except instalator.BladInstalacji as e:
            self._bledy_instalacji[prov] = str(e)
        except Exception as e:  # noqa: BLE001  (dysk, sieć, serwer dostawcy: człowiek dostaje prosty komunikat)
            log.exception("instalacja programu %s nie powiodła się", prov)
            self._bledy_instalacji[prov] = _powod_bledu_instalacji(e)

    def _stary_codex(self) -> bool:
        """Codex pobrany przez Kamila jako sam plik `bin/codex` (instalacje sprzed pełnej paczki)."""
        if self.katalog_instalacji is None or "codex" not in self.adaptery:
            return False
        exe = shutil.which(self.adaptery["codex"].exe[0])
        return exe is not None and Path(exe).resolve().parent == (Path(self.katalog_instalacji) / "bin").resolve()

    def zapewnij_pelny_program(self, dostawca: str) -> ProviderAdapter | None:
        """Przed zleceniem (`dostawca`: claude, chatgpt albo nazwa programu). Starsza instalacja Codexa (sam plik,
        bez programów obok, więc bez czytania stron i na Windows bez piaskownicy) dostaje pełną oficjalną paczkę, a
        adapter przechodzi na nią. Zwraca aktualny adapter. Błąd nie blokuje zlecenia: Kamil odpowie, tylko bez narzędzi;
        kolejna próba najwcześniej po PONOW_PAKIET_S."""
        prov = DOSTAWCY[dostawca][0] if dostawca in DOSTAWCY else dostawca
        if prov == LOKALNY:
            self.zapewnij_pelny_program("codex")
            self._zainstalowany(self.adaptery[prov])
            return self.adaptery[prov]
        if prov != "codex" or not self._stary_codex():
            return self.adaptery.get(prov)
        with self._lock_dodatkow:
            if self._stary_codex() and time.monotonic() - self._blad_pakietu >= PONOW_PAKIET_S:
                try:
                    sciezka = instalator.zainstaluj_pakiet_codex(self.katalog_instalacji)
                    self.adaptery["codex"] = KLASY["codex"](self.store, executable=[str(sciezka)])
                    log.info("Codex przeniesiony na pełną paczkę (czytanie stron i piaskownica)")
                    for stary in (PROGRAMY["codex"], "codex-code-mode-host", "codex-code-mode-host.exe"):
                        try:
                            (Path(self.katalog_instalacji) / "bin" / stary).unlink(missing_ok=True)
                        except OSError:
                            pass  # Windows: plik uruchomiony w innym zleceniu; paczka i tak ma pierwszeństwo
                except Exception:  # noqa: BLE001 (sieć, GitHub: zlecenie idzie dalej na starym programie)
                    self._blad_pakietu = time.monotonic()
                    log.exception("pełna paczka Codex: pobieranie nie powiodło się, zlecenie bez narzędzi do stron")
        return self.adaptery.get(prov)

    def zapewnij_w_tle(self) -> None:
        """Przy starcie, tylko dla podłączonych kont: brakujący program (np. usunięty albo w nowej wersji) pobiera się od
        razu, a stary Codex przechodzi na pełną paczkę, żeby pierwsze zlecenie na to nie czekało."""
        try:
            podlaczone = {
                DOSTAWCY[d][0]
                for d, kid in self._konta_osoby(self.wlasciciel)
                if self._podlaczone(d, self._konto(d, None, kid, utworz=False)[1])
                and self._powod_niedostepny(d) is None
            }
        except Exception:  # noqa: BLE001  (uszkodzony katalog konta nie może zatrzymać startu Kamila)
            log.exception("programy podłączonych kont: nie udało się sprawdzić")
            return
        for prov in podlaczone:
            self._zapewnij_program(prov, czekaj=False)
        if podlaczone & {"codex", LOKALNY} and self._stary_codex():
            threading.Thread(
                target=self.zapewnij_pelny_program, args=("codex",), daemon=True, name="paczka-codex"
            ).start()

    @staticmethod
    def _podlaczone(dostawca: str, acct) -> bool:
        """Człowiek podłączył to konto i go nie wylogował. Wiadomo to bez programu dostawcy, więc także, gdy go brakuje."""
        return acct is not None and (dostawca == LOKALNY or acct.system or (acct.root / POLACZONE).exists())

    def _zapewnij_program(self, prov: str, czekaj: bool = True) -> None:
        """Gdy programu dostawcy brakuje, a wolno go pobrać: zaczyna pobieranie w tle (raz naraz). Z `czekaj` czeka na
        koniec i zgłasza błąd czytelny dla człowieka. Bez `czekaj` tylko zaczyna. Wołamy to wyłącznie dla dostawcy, którego
        człowiek właśnie wybrał albo ma już podłączonego: to setki MB, więc samo oglądanie listy niczego nie pobiera."""
        nazwa = "Codex" if prov == LOKALNY else next(n for p, n, _ in DOSTAWCY.values() if p == prov)
        prov = "codex" if prov == LOKALNY else prov
        if self.katalog_instalacji is None or self._zainstalowany(self.adaptery[prov]):
            return
        with self._lock:
            t = self._instalacje.get(prov)
            if self._zainstalowany(self.adaptery[prov]):  # skończyło się, zanim doszliśmy do blokady
                return
            if t is None or (not t.is_alive() and czekaj):
                self._bledy_instalacji.pop(prov, None)
                self._postep.pop(prov, None)
                t = threading.Thread(target=self._instaluj, args=(prov,), daemon=True, name=f"instalacja-{prov}")
                self._instalacje[prov] = t
                t.start()
        if not czekaj:
            return
        t.join(timeout=900)
        if (powod := self._bledy_instalacji.get(prov)) is not None:
            if powod == BRAK_SIECI:
                raise BladAi(502, f"Nie udało się pobrać programu {nazwa}. Sprawdź internet.")
            if powod == NIEZNANY:
                raise BladAi(502, f"Nie udało się pobrać programu {nazwa}. Spróbuj jeszcze raz.")
            raise BladAi(502, f"Nie udało się pobrać programu {nazwa}: {powod}")
        if not self._zainstalowany(self.adaptery[prov]):
            raise BladAi(504, f"Pobieranie programu {nazwa} trwa za długo. Spróbuj jeszcze raz za chwilę.")

    def _pobierz_dla_wyboru(self, prov: str, klucz: str) -> tuple[str, object]:
        """Pobiera program, gdy go brakuje, i pilnuje, żeby dalej poszedł tylko ostatni wybór człowieka. Pobieranie trwa
        minutę: kto w tym czasie wybrał co innego, wrócił albo zamknął okno, nie może zobaczyć strony poprzedniego AI."""
        proba = (klucz, object())
        with self._lock:
            self._proba = proba
        self._zapewnij_program(prov)
        if self._proba is not proba:
            raise BladAi(409, PRZERWANE)
        return proba

    def _zakoncz(self, klucz: str, sesja: Sesja | None = None) -> None:
        with self._lock:
            s = self._sesje.get(klucz)
            if s is None or (sesja is not None and s is not sesja):
                return
            del self._sesje[klucz]
            if s.bilet_skrot:
                self._bilety.pop(s.bilet_skrot, None)
            s.bilet_skrot = s.stan_oauth = s.adres_logowania = None
        if s.timer:
            s.timer.cancel()
        s.login.cancel()
        self._sprzatnij_nowe(s)
        self._przywroc_z_komputera(s)

    def _zamknij_dokonczone(self, dostawca: str) -> None:
        """Logowania, które już zrobiły swoje, nie mogą zatrzymać następnego. Okno przestaje pytać o stan, gdy tylko konto
        jest połączone, a program dostawcy potrafi skończyć się chwilę później, więc nikt by ich nie zamknął aż do limitu
        czasu. Trwające logowanie zostaje: jego konto nie jest jeszcze zalogowane."""
        with self._lock:
            sesje = [(k, s) for k, s in self._sesje.items() if k.startswith(f"{dostawca}/")]
        for klucz, s in sesje:
            if not s.login.skonczone():
                ad, acct, _ = self._konto(dostawca, None, klucz.split("/", 1)[1], utworz=False)
                if acct is None or acct.system:
                    continue
                st = self._sprawdz(ad, acct)
                if not (st.sprawdzone and st.logged_in):
                    continue
            self._zakoncz(klucz, s)

    def _przywroc_z_komputera(self, s: Sesja) -> None:
        """Nieudane albo anulowane „Połącz ponownie”: konto dalej bierze logowanie z tego komputera, jak przedtem."""
        if s.z_komputera is None:
            return
        klucz, wygaslo = s.z_komputera
        dostawca, konto = klucz.split("/", 1)
        try:
            ad, acct, _ = self._konto(dostawca, None, konto, utworz=False)
            if acct is None:
                return
            st = self._sprawdz(ad, acct)
            if st.sprawdzone and not st.logged_in:  # bez odpowiedzi nic nie zmieniamy: logowanie mogło się udać
                self.store.mark_system(acct)
                if wygaslo:
                    self._zapisz_wygaslo(acct)
        except Exception:  # noqa: BLE001  (sprzątanie nie może przerwać zakończenia sesji)
            log.exception("przywracanie konta %s nie powiodło się", klucz)

    def _sprzatnij_nowe(self, s: Sesja) -> None:
        """Konto założone przez nieudane lub anulowane logowanie znika, żeby nie wisiało na liście i nie zjadało limitu kont."""
        if not s.nowe_konto:
            return
        dostawca, konto = s.nowe_konto.split("/", 1)
        try:
            ad, acct, _ = self._konto(dostawca, None, konto, utworz=False)
            if acct is not None:
                st = self._sprawdz(ad, acct)
                if st.sprawdzone and not st.logged_in:  # bez odpowiedzi nie kasujemy: logowanie mogło się udać
                    self.store.wipe(acct)
        except Exception:  # noqa: BLE001  (sprzątanie nie może przerwać zakończenia sesji)
            log.exception("sprzątanie konta %s nie powiodło się", s.nowe_konto)

    def _po_limicie(self, klucz: str, sesja: Sesja) -> None:
        log.info("logowanie %s: przekroczono limit czasu, przerywam", klucz)
        self._zakoncz(klucz, sesja)

    def _sprawdz(self, ad: ProviderAdapter, acct) -> Status:
        """Stan logowania według programu dostawcy. Gdy nie odpowiedział (obciążony komputer, padł), bierzemy ostatnią
        pewną odpowiedź: znacznik leży przy koncie, więc działa też po restarcie. `sprawdzone` zostaje wtedy False."""
        st = ad.status(acct)
        znacznik = acct.root / POLACZONE
        if not st.sprawdzone:
            return replace(st, logged_in=znacznik.exists())
        try:
            if st.logged_in:
                znacznik.touch(mode=0o600)
            else:
                znacznik.unlink(missing_ok=True)
        except OSError:
            log.warning("znacznik połączonego konta: nie udało się zapisać", exc_info=True)
        return st

    def _bez_logowania(self, ad: ProviderAdapter, acct) -> bool:
        """Konto na pewno wymaga połączenia: odrzucił je dostawca albo jego program powiedział, że logowania nie ma."""
        if self._czy_wygaslo(acct):
            return True
        st = self._sprawdz(ad, acct)
        return st.sprawdzone and not st.logged_in

    def oznacz_wygasle(self, dostawca: str, acct, konto: str | None = None, od: float | None = None) -> str:
        """Dostawca odrzucił logowanie w trakcie zlecenia. Zwraca id konta w aplikacji („dostawca/konto”) do przycisku
        „Połącz ponownie”. `od`: kiedy (monotonic) ruszyła ta praca. Gdy człowiek zaczął nowe logowanie już po tym,
        odmowa dotyczy starego, więc nowego nie oznaczamy."""
        if od is None or od >= self._nowe_logowanie.get(acct.root.as_posix(), od):
            self._zapisz_wygaslo(acct)
            log.info("konto %s: dostawca odrzucił logowanie, czeka na ponowne połączenie", dostawca)
        return f"{dostawca}/{self._id_konta(self.wlasciciel, konto)[0]}"

    def konto_mimo_odrzucenia(self, dostawca: str | None, konto: str | None = None):
        """Konto odrzucone wcześniej przez dostawcę, którego program znów mówi, że jest zalogowane. Bierze jedną próbę:
        gdy logowanie dalej jest złe, dostawca odrzuci ją, zanim model ruszy, i konto wróci do odrzuconych."""
        w = self.odrzucone_a_zalogowane(dostawca, konto)
        if w is not None:
            self._usun_wygaslo(w[2])
            self._w_probie.add(w[2].root.as_posix())
            log.info("konto %s: było odrzucone, próbuję jeszcze raz", w[0])
        return w

    def odrzucone_a_zalogowane(self, dostawca: str | None, konto: str | None = None):
        """To samo konto, ale samo sprawdzenie: znacznik odrzucenia zostaje."""
        for d in [dostawca] if dostawca is not None else Z_LOGOWANIEM:
            if d not in DOSTAWCY or self._powod_niedostepny(d) is not None:
                continue
            ad, acct, _ = self._konto(d, None, konto if dostawca is not None else None, utworz=False)
            if acct is None or not self._zainstalowany(ad) or not self._czy_wygaslo(acct):
                continue
            if self._sprawdz(ad, acct).logged_in:
                return d, ad, acct
        return None

    def konto_do_ponownego(self, dostawca: str | None = None, konto: str | None = None) -> str | None:
        """Id konta w aplikacji, które istnieje, ale straciło logowanie (do „Połącz ponownie”). Z podanym dostawcą tylko
        to konto; bez niego pierwsze takie konto domyślne w kolejności Claude, ChatGPT."""
        for d in [dostawca] if dostawca is not None else Z_LOGOWANIEM:
            if d not in DOSTAWCY or self._powod_niedostepny(d) is not None:
                continue
            ad, acct, kid = self._konto(d, None, konto if dostawca is not None else None, utworz=False)
            if acct is not None and self._zainstalowany(ad) and self._bez_logowania(ad, acct):
                return f"{d}/{kid}"
        return None

    def konto_dla_innej(
        self, dostawca: str | None, konto: str | None = None
    ) -> tuple[str | None, str | None, str | None] | None:
        """Na czym zrobić prośbę kogoś innego niż właściciel kont. `dostawca`, `konto`: jego wybór (None: pierwsze
        połączone). Zwraca (dostawca, konto, None), gdy wybór zostaje; (inny, konto, nazwa wybranego), gdy z wybranego
        korzysta tylko właściciel, a połączone jest też konto, które na to pozwala; None, gdy takiego nie ma."""
        wybrany = dostawca
        if wybrany is None and any(map(tylko_wlasciciela, DOSTAWCY)):
            wybrany = (self.konto_do_pracy() or (None,))[0]
        if wybrany is None or not tylko_wlasciciela(wybrany):
            return dostawca, konto, None
        for d, kid in self._konta_osoby(self.wlasciciel):
            # Model na komputerze nie zastępuje konta po cichu, tak jak w `konto_do_pracy`: człowiek musi go wybrać sam.
            if d != LOKALNY and not tylko_wlasciciela(d) and self.konto_do_pracy(d, kid) is not None:
                return d, kid, DOSTAWCY[wybrany][1]
        return None

    def _status_dict(self, dostawca: str, konto: str | None = None) -> dict:
        _, nazwa, _ = self._wpis(dostawca)
        powod = self._powod_niedostepny(dostawca)
        ad, acct, aid = self._konto(dostawca, None, konto, utworz=False)
        out = {
            "dostawca": dostawca,
            "nazwa": nazwa,
            "konto": aid,
            "etykieta": self._etykieta(acct),
            "dostepny": powod is None,
            "powod": powod,
            "zalogowany": False,
            "tozsamosc": None,
            "metoda": None,
            "wygasa": None,
            "wygaslo": False,
            "logowanie_w_toku": f"{dostawca}/{aid}" in self._sesje,
            "aplikacja_odebrala": bool(getattr(self._sesje.get(f"{dostawca}/{aid}"), "odebrany", False)),
            "wymaga_kodu": self._kod(dostawca, f"{dostawca}/{aid}")[0],
            "kod_awaryjny": self._kod(dostawca, f"{dostawca}/{aid}")[1],
            "z_komputera": bool(acct is not None and acct.system),
            "instalacja": None,
            "pobrano": None,
            "rozmiar": None,
            "limit": uzycie.stan(acct),
            "wskazowka": None,
            "nauka": policy.nauka_na_ekran(DOSTAWCY[dostawca][0]),
        }
        if powod is None and self.katalog_instalacji is not None:
            prov = DOSTAWCY[dostawca][0]
            out["instalacja"] = self._stan_instalacji(prov)
            if out["instalacja"] is not None:
                if self._podlaczone(dostawca, acct):  # program zniknął, a konto ma dalej działać
                    self._zapewnij_program(prov, czekaj=False)
                    out["instalacja"] = self._stan_instalacji(prov)
                if out["instalacja"] == "trwa":
                    out["pobrano"], out["rozmiar"] = self._postep.get("codex" if prov == LOKALNY else prov, (0, None))
                return out
        if powod is not None or acct is None:
            return out
        st = self._sprawdz(ad, acct)
        wygaslo = self._do_polaczenia(acct)
        out.update(
            zalogowany=st.logged_in and not wygaslo,
            # Konto istnieje, a logowania nie ma: do „Połącz ponownie”. Brak odpowiedzi programu to nie brak logowania.
            wygaslo=wygaslo or (st.sprawdzone and not st.logged_in),
            tozsamosc=st.identity,
            metoda=st.method,
            wygasa=st.expires_at,
            wskazowka=st.detail if dostawca == LOKALNY and not st.sprawdzone else None,
        )
        return out

    # --- API usługi -----------------------------------------------------------------------------
    def stan(self, dostawca: str, osoba: str | None = None, konto: str | None = None) -> StanKonta:
        """Stan konta osoby (domyślnie lokalnego właściciela, konto domyślne). Tylko odczyt statusu u CLI."""
        o = osoba or self.wlasciciel
        prov, _, _ = self._wpis(dostawca)
        powod = self._powod_niedostepny(dostawca, o)
        ad, acct, aid = self._konto(dostawca, o, konto, utworz=False)
        if powod is not None:
            return StanKonta(dostawca, o, False, False, powod, konto=aid)
        if not self._zainstalowany(ad):  # program jeszcze niepobrany: na pewno niezalogowane
            return StanKonta(dostawca, o, True, False, konto=aid)
        w_toku = f"{dostawca}/{aid}" in self._sesje and o == self.wlasciciel
        if acct is None:  # konto jeszcze nie istnieje: nie zakładamy katalogu przy samym odczycie
            return StanKonta(dostawca, o, True, False, konto=aid, logowanie_w_toku=w_toku)
        st = self._sprawdz(ad, acct)
        return StanKonta(
            dostawca, o, True, st.logged_in and not self._do_polaczenia(acct), None, st.identity, st.method, st.expires_at, w_toku, konto=aid
        )  # fmt: skip

    def modele(self, dostawca: str, konto: str | None = None, odswiez: bool = False) -> dict:
        """Modele i poziomy wysiłku dla konta, z katalogu CLI dostawcy (Codex: `codex debug models`). Pusta lista: CLI
        nie ma katalogu, Kamil używa modelu z planu. Wynik trzymamy MODELE_S sekund na konto."""
        prov, _, _ = self._wpis(dostawca)
        powod = self._powod_niedostepny(dostawca)
        if powod is not None:
            raise BladAi(403, powod)
        ad, acct, kid = self._konto(dostawca, None, konto, utworz=False)
        if acct is None:
            raise BladAi(404, "Nie ma takiego konta AI.")
        klucz = f"{dostawca}/{kid}"
        teraz = time.monotonic()
        with self._lock:
            zapis = self._modele.get(klucz)
        if zapis and not odswiez and teraz - zapis[0] < (MODELE_LOKALNE_S if dostawca == LOKALNY else MODELE_S):
            return {"dostawca": dostawca, "konto": kid, "modele": opisy.oznacz(zapis[1], self._uzyte_modele(ad, acct))}
        modele = ad.models(acct) if self._zainstalowany(ad) else None
        if modele is None:
            modele = zapis[1] if zapis else []
        with self._lock:
            self._modele[klucz] = (teraz, modele)
        return {"dostawca": dostawca, "konto": kid, "modele": opisy.oznacz(modele, self._uzyte_modele(ad, acct))}

    # Zapisany skrót („opus”) i „plan” działają dalej, a jaki to model, wie tylko program dostawcy: podaje go w
    # odpowiedzi. Zapamiętujemy to przy koncie, żeby na ekranie stała prawdziwa nazwa. Nowa wersja programu może pod
    # tym samym skrótem uruchomić inny model, więc wtedy zaczynamy od nowa.
    @staticmethod
    def _wersja_programu(ad: ProviderAdapter) -> str:
        program = shutil.which(ad.exe[0])
        if program is None:
            return ""
        try:
            prawdziwy = Path(program).resolve()
            return f"{prawdziwy}|{prawdziwy.stat().st_mtime_ns}"
        except OSError:
            return ""

    def _uzyte_modele(self, ad: ProviderAdapter, acct) -> dict[str, str]:
        try:
            d = json.loads((acct.root / UZYTE_MODELE).read_text(encoding="utf-8"))
            if d["program"] != self._wersja_programu(ad):
                return {}
            return {str(k): str(v) for k, v in d["modele"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def zapamietaj_model(self, ad: ProviderAdapter, acct, wybrany: str | None, prawdziwy: str | None) -> None:
        """Po przebiegu: pod skrótem albo „planem” (None) program uruchomił model `prawdziwy`."""
        wybrany = wybrany or opisy.MODEL_PLANU
        if not prawdziwy or prawdziwy == wybrany or not re.fullmatch(r"[a-z]+", wybrany):
            return
        znane = self._uzyte_modele(ad, acct)
        if znane.get(wybrany) == prawdziwy:
            return
        zapis = {"program": self._wersja_programu(ad), "modele": {**znane, wybrany: prawdziwy}}
        try:
            (acct.root / UZYTE_MODELE).write_text(json.dumps(zapis), encoding="utf-8")
        except OSError:
            log.warning("nie zapisałem nazwy modelu przy koncie")

    def nazwa_modelu(self, dostawca: str | None, konto: str | None, slug: str | None) -> str | None:
        """Nazwa modelu dla człowieka, z katalogu konta. None: model z planu, którego nazwy jeszcze nie znamy."""
        if not dostawca:
            return None
        szukany = slug or opisy.MODEL_PLANU
        try:
            modele = self.modele(dostawca, konto)["modele"]
        except BladAi:
            modele = []
        nazwa = next((m["nazwa"] for m in modele if m["slug"] == szukany), None) or opisy.nazwa_modelu(szukany)
        return None if szukany == opisy.MODEL_PLANU and nazwa.lower() == opisy.MODEL_PLANU else nazwa

    def zna_model(self, dostawca: str, konto: str | None, model: str | None) -> bool:
        """Czy konto ma teraz ten model w katalogu (bez wyboru: tak)."""
        return not model or any(m["slug"] == model for m in self.modele(dostawca, konto)["modele"])

    def zalecane(self, dostawca: str | None, konto: str | None) -> tuple[str | None, str | None]:
        """(model, wysiłek) domyślne, gdy człowiek nic nie wybrał: model zrównoważony z poziomem medium, nie
        najmocniejszy z planu (ten szybko zjada limit subskrypcji). Bez katalogu: (None, None), model z planu."""
        if not dostawca:
            return None, None
        try:
            m = opisy.zalecany(self.modele(dostawca, konto)["modele"])
        except BladAi:
            return None, None
        if m is None:
            return None, None
        return m["slug"], opisy.wysilek_zalecany(m)

    def ustawienia_pracy(self, dostawca: str, konto: str | None, model: str | None, wysilek: str | None):
        """(model, wysiłek) gotowe dla CLI. Modelu wybranego przez człowieka nigdy nie podmieniamy: jeśli zniknął z
        katalogu, idzie do programu pod swoją nazwą, a gdy konto go nie przyjmie, człowiek dowiaduje się, który to
        model (przerwanie.MODEL). Wysiłek, którego model nie ma, pomijamy: zostaje domyślny modelu. „plan”
        (opisy.MODEL_PLANU) daje model None: program dostawcy wybiera sam. Bez modelu i wysiłku: (None, None),
        a domyślny model dobiera wykonawca (LogowanieAi.zalecane)."""
        if (not model and not wysilek) or (model and not _NAZWA_MODELU.fullmatch(model)):
            return None, None
        try:
            modele = self.modele(dostawca, konto)["modele"]
        except BladAi:
            return None, None
        wybrany = next((m for m in modele if m["slug"] == model), None) if model else opisy.zalecany(modele)
        if wybrany is None and model:
            log.info("zlecenie: modelu %s nie ma w katalogu %s, próbuję z nim mimo to", model, dostawca)
        slug = wybrany["slug"] if wybrany else model
        # Model spoza katalogu: poziom idzie, jeśli zna go którykolwiek model tego programu.
        poziomy = {w["id"] for m in ([wybrany] if wybrany else modele) for w in m.get("wysilki") or []}
        return (None if slug == opisy.MODEL_PLANU else slug), (wysilek if wysilek in poziomy else None)

    def konto_do_pracy(
        self, dostawca: str | None = None, konto: str | None = None
    ) -> tuple[str, ProviderAdapter, object] | None:
        """(dostawca, adapter, konto) do zlecenia. Z podanym dostawcą: to konto, jeśli jest zalogowane. Bez niego: pierwsze
        zalogowane konto domyślne osoby w kolejności Claude, ChatGPT. Konto, którego stanu nie udało się sprawdzić, też
        bierze pracę (po pewnych): próbą jest samo zlecenie, a o braku logowania powie wtedy dostawca. Model na tym
        komputerze bierze pracę bez wskazania tylko wtedy, gdy człowiek nie ma żadnego innego konta: jest słabszy, więc
        zamiana po cichu wyglądałaby jak gorszy Kamil."""
        if dostawca is not None:
            if dostawca not in DOSTAWCY or self._powod_niedostepny(dostawca) is not None:
                return None
            ad, acct, _ = self._konto(dostawca, None, konto, utworz=False)
            if acct is None or not self._zainstalowany(ad) or self._bez_logowania(ad, acct):
                return None
            return dostawca, ad, acct
        niepewne = None
        for dostawca in Z_LOGOWANIEM:
            prov = DOSTAWCY[dostawca][0]
            if self._powod_niedostepny(dostawca) is not None or not self._zainstalowany(self.adaptery[prov]):
                continue
            ad, acct, _ = self._konto(dostawca, None, None, utworz=False)
            if acct is None or self._czy_wygaslo(acct):
                continue
            st = self._sprawdz(ad, acct)
            if st.logged_in:
                return dostawca, ad, acct
            if not st.sprawdzone:
                niepewne = niepewne or (dostawca, ad, acct)
        if niepewne is not None:
            return niepewne
        konta = list(self._konta_osoby(self.wlasciciel))
        if any(d != LOKALNY for d, _ in konta):
            return None
        return next((w for d, kid in konta if (w := self.konto_do_pracy(d, kid)) is not None), None)

    def lista(self) -> list[dict]:
        """Konto domyślne osoby u każdego dostawcy."""
        return [self._status_dict(d) for d in self._widoczni(Z_LOGOWANIEM)]

    def konta(self) -> list[dict]:
        """Wszystkie istniejące konta osoby, u wszystkich dostawców."""
        return [self._status_dict(d, aid) for d, aid in self._konta_osoby(self.wlasciciel)]

    def limity(self) -> list[dict]:
        """Zużycie limitów każdego zalogowanego konta właściciela, odświeżone u dostawcy, gdy dane są stare.
        ChatGPT: zapytanie do `codex app-server` (nie zużywa limitu). Claude: dane z ostatniego zadania; gdy ich brak
        albo są starsze niż godzina, jedno bardzo krótkie zadanie najtańszym modelem (najwyżej raz na godzinę).
        Gemini: limitu nie podaje."""
        if not self._lock_limitow.acquire(blocking=False):  # odświeżanie już trwa (drugie okno, drugie zapytanie)
            return [
                {"dostawca": d, "konto": aid, "limit": self._limit_konta(d, aid)}
                for d, aid in self._konta_osoby(self.wlasciciel)
            ]
        try:
            out = []
            for d, aid in self._konta_osoby(self.wlasciciel):
                try:
                    self._odswiez_limit(d, aid)
                except Exception:  # noqa: BLE001  (limit to tylko podpowiedź: błąd odczytu nie psuje listy)
                    log.warning("limit konta %s/%s: nie udało się odczytać", d, aid, exc_info=True)
                out.append({"dostawca": d, "konto": aid, "limit": self._limit_konta(d, aid)})
            return out
        finally:
            self._lock_limitow.release()

    def _limit_konta(self, dostawca: str, konto: str) -> dict | None:
        return uzycie.stan(self._konto(dostawca, None, konto, utworz=False)[1])

    def _odswiez_limit(self, dostawca: str, konto: str) -> None:
        if self._powod_niedostepny(dostawca) is not None:
            return
        ad, acct, kid = self._konto(dostawca, None, konto, utworz=False)
        if acct is None or not self._zainstalowany(ad) or not self._sprawdz(ad, acct).logged_in:
            return
        wiek = uzycie.wiek_s(acct)
        if dostawca == "chatgpt":
            if wiek is None or wiek > LIMIT_CODEX_S:
                okna, plan = uzycie.odczytaj_codex(ad.exe, ad._env(acct))
                uzycie.zapisz(acct, okna, plan)
            return
        if dostawca != "claude":
            if wiek is None or wiek > LIMIT_CODEX_S:
                uzycie.zapisz(acct, ad.okna_limitu(acct) or [])
            return
        klucz = f"{dostawca}/{kid}"
        teraz = time.monotonic()
        if (wiek is not None and wiek < LIMIT_CLAUDE_S) or teraz - self._proba_claude.get(klucz, -1e9) < LIMIT_CLAUDE_S:
            return
        self._proba_claude[klucz] = teraz
        with tempfile.TemporaryDirectory(prefix="kamil-limit-") as tmp:
            req = RunRequest(prompt="Odpowiedz jednym słowem: ok", cwd=tmp, model="haiku", max_seconds=60)
            try:
                for _ in ad.run(acct, req):  # adapter sam zapisuje okna z rate_limit_event
                    pass
            except Busy:  # konto właśnie pracuje: limit przyjdzie z tego zadania
                self._proba_claude.pop(klucz, None)

    def proba(self, dostawca: str, konto: str | None = None) -> str | None:
        """Jedno krótkie zadanie na koncie: czy naprawdę odpowiada, a nie tylko „jest zalogowane”. Zwraca None (działa)
        albo rodzaj błędu z adaptera (auth, rate_limit, billing, overloaded, policy, other). Konto zajęte innym zadaniem uznajemy za działające."""
        wybor = self.konto_do_pracy(dostawca, konto)
        if wybor is None:
            return "auth"
        _, ad, acct = wybor
        od = time.monotonic()
        model = "haiku" if dostawca == "claude" else None
        with tempfile.TemporaryDirectory(prefix="kamil-proba-") as tmp:
            req = RunRequest(prompt="Odpowiedz jednym słowem: ok", cwd=tmp, model=model, max_seconds=60)
            bledy: list[str] = []
            dziala = False
            try:
                for z in ad.run(acct, req):
                    if z.kind == "auth_expired":
                        bledy.append("auth")
                    elif z.kind == "error":
                        bledy.append(z.data.get("category") or "other")
                    elif z.kind == "done" and z.data.get("ok"):
                        dziala = True
            except Busy:
                return None
        blad = bledy[0] if bledy else None if dziala else "other"
        if blad == "auth":
            self.oznacz_wygasle(dostawca, acct, konto, od)
        elif blad is None:
            self.konto_dziala(acct)
        return blad

    def status(self, dostawca: str, konto: str | None = None) -> dict:
        self._wpis(dostawca)
        aid = self._id_konta(self.wlasciciel, konto)[0]
        klucz = f"{dostawca}/{aid}"
        with self._lock:
            s = self._sesje.get(klucz)
        if s is not None and s.login.wait_done(0.2) is not None:  # CLI skończyło samo (przeglądarka lub kod urządzenia)
            self._zakoncz(klucz, s)
        return self._status_dict(dostawca, konto)

    def start(
        self,
        dostawca: str,
        konto: str | None = None,
        etykieta: str | None = None,
        przegladarka: str | None = None,
        metoda: str | None = None,
    ) -> dict:
        prov, nazwa, _ = self._wpis(dostawca)
        if dostawca == LOKALNY:
            raise BladAi(400, tu("Model na tym komputerze nie wymaga logowania. Wybierz go w Ustawieniach › Konta AI."))
        gdzie, met = self._tryb_logowania(dostawca, przegladarka, metoda)
        lokalna = gdzie == "lokalna"
        if lokalna:
            wklej, awaryjny = None, dostawca == "claude"
        elif met == "aplikacja":
            wklej, awaryjny = None, False  # nic nie wklejamy: aplikacja odsyła powrót sama
        elif met is not None:
            wklej, awaryjny = ("adres" if met == "adres" else None), False
        else:
            wklej, awaryjny = "kod", False
        powod = self._powod_niedostepny(dostawca)
        if powod is not None:
            raise BladAi(403 if "warunki" in powod else 503, powod)
        klucz = f"{dostawca}/{self._id_konta(self.wlasciciel, konto)[0]}"
        proba = self._pobierz_dla_wyboru(prov, klucz)
        self._zamknij_dokonczone(dostawca)
        if klucz in self._sesje:  # zanim cokolwiek zmienimy w koncie
            raise BladAi(409, "Logowanie tego konta już trwa. Dokończ je albo anuluj.")
        nowe = not self._katalog(prov, self._id_konta(self.wlasciciel, konto)[1]).exists()
        ad, acct, aid = self._konto(dostawca, None, konto)
        wygaslo = self._do_polaczenia(acct)
        polaczone, z_komputera = self._sprawdz(ad, acct).logged_in, None
        if acct.system and (wygaslo or not polaczone):
            # „Połącz ponownie” przy koncie, które brało logowanie z tego komputera (np. z Claude Code człowieka): dostaje
            # własne. Tamtego nie wylogowujemy. Gdy nowe się nie uda, konto wraca do poprzedniego (_przywroc_z_komputera).
            self.store.unmark_system(acct)
            polaczone, z_komputera = self._sprawdz(ad, acct).logged_in, (klucz, wygaslo)
        if polaczone:
            if not wygaslo:
                raise BladAi(
                    409, f"To konto {nazwa} jest już połączone. Wyloguj je albo dodaj konto o innym identyfikatorze."
                )
            # „Połącz ponownie”: dostawca odrzucił stare logowanie, które wciąż leży na dysku. Czyścimy je przez CLI
            # (jak „Wyloguj”), żeby nowe „Zezwól” zapisało świeże. Nazwa konta i jego ustawienia zostają.
            ad.logout(acct)
        self._nowe_logowanie[acct.root.as_posix()] = time.monotonic()
        self._usun_wygaslo(acct)  # od teraz o stanie konta znowu decyduje dostawca
        (acct.root / POLACZONE).unlink(missing_ok=True)  # „połączone” dopiero po udanym nowym logowaniu
        # „adres” i „aplikacja”: CLI czeka na powrót na pętli zwrotnej tego komputera (ChatGPT zawsze na porcie 1455, więc
        # naraz tylko jedno takie logowanie ChatGPT na komputerze).
        zwrotny = met in ("adres", "aplikacja")
        argv = ad.exe + (ad.login_args_local() if lokalna or zwrotny else ad.login_args())
        env = ad.login_env(acct)
        if met == "aplikacja":
            # Gemini (agy) bez ekranu przechodzi na wklejanie kodu. Przeglądarki na serwerze nie otwieramy (agy tylko
            # zgłosi, że nie umie), adres i tak dostaje aplikacja na komputerze człowieka.
            env = {**env, "DISPLAY": env.get("DISPLAY") or ":0"}
        login = PtyLogin(argv, env, str(acct.home), ad.menu_logowania)
        sesja = Sesja(
            login=login,
            start=time.time(),
            wklej=wklej,
            kod_awaryjny=awaryjny,
            przegladarka=gdzie,
            metoda=met,
            nowe_konto=klucz if nowe else None,
            z_komputera=z_komputera,
        )
        with self._lock:
            if klucz in self._sesje:
                raise BladAi(409, "Logowanie tego konta już trwa. Dokończ je albo anuluj.")
            if (
                dostawca == "chatgpt"
                and zwrotny
                and any(k.startswith("chatgpt/") and x.metoda in ("adres", "aplikacja") for k, x in self._sesje.items())
            ):
                self._przywroc_z_komputera(sesja)
                raise BladAi(409, "Ktoś właśnie łączy konto ChatGPT. Spróbuj za minutę.")
            nowsza = self._proba
            if nowsza is proba:
                self._sesje[klucz] = sesja
        if nowsza is not proba:
            if nowsza is None or nowsza[0] != klucz:  # to samo konto zaczęte od nowa należy już do nowszej próby
                self._sprzatnij_nowe(sesja)
                self._przywroc_z_komputera(sesja)
            raise BladAi(409, PRZERWANE)
        try:
            login.start()
            if self._sesje.get(klucz) is not sesja:  # anulowane, zanim program dostawcy ruszył
                login.cancel()
                raise BladAi(409, PRZERWANE)
            sesja.timer = threading.Timer(self.limit_s, self._po_limicie, args=(klucz, sesja))
            sesja.timer.daemon = True
            sesja.timer.start()
            adres = login.wait_for_url(20)
        except OSError as e:  # system odmówił uruchomienia
            log.warning("logowanie %s: program się nie uruchomił", klucz, exc_info=True)
            self._zakoncz(klucz, sesja)
            zdanie = NIE_URUCHOMIL_WINDOWS if sys.platform == "win32" else NIE_URUCHOMIL_SIE
            raise BladAi(502, zdanie.format(nazwa)) from e
        except Exception:
            self._zakoncz(klucz, sesja)
            raise
        if not adres:
            if self._sesje.get(klucz) is not sesja:
                raise BladAi(409, PRZERWANE)
            tekst = login.safe_tail()
            self._zakoncz(klucz, sesja)
            raise BladAi(502, f"{nazwa} nie podał adresu logowania. Wyjście programu: {tekst.strip() or '(puste)'}")
        bilet = None
        if zwrotny:
            sesja.port_zwrotny = self._port_zwrotny(adres)
            stan = parse_qs(urlsplit(adres).query).get("state", [""])[0]
            if sesja.port_zwrotny is None or (met == "aplikacja" and not stan):
                self._zakoncz(klucz, sesja)
                raise BladAi(502, f"{nazwa} podał nieoczekiwany adres logowania. Użyj metody z kodem.")
            if met == "aplikacja":
                bilet = secrets.token_urlsafe(32)
                with self._lock:
                    if self._sesje.get(klucz) is not sesja:  # sesja zdążyła się skończyć (limit czasu, anulowanie)
                        raise BladAi(409, PRZERWANE)
                    sesja.bilet_skrot = hashlib.sha256(bilet.encode()).hexdigest()
                    sesja.bilet_do = time.monotonic() + BILET_ODBIOR_S
                    sesja.stan_oauth, sesja.adres_logowania = stan, adres
                    self._bilety[sesja.bilet_skrot] = klucz
        self._zapisz_etykiete(acct, etykieta)
        if lokalna and self.store.strone_otwiera_kamil(acct):
            _otworz_strone(adres)
        log.info("logowanie %s: rozpoczęte (przeglądarka %s)", klucz, gdzie)
        return {
            "dostawca": dostawca,
            "konto": aid,
            "adres": adres,
            "kod_urzadzenia": login.device_code() if met == "kod" else None,
            "wymaga_kodu": wklej is not None,
            "kod_awaryjny": awaryjny,
            "limit_s": int(self.limit_s),
            "przegladarka": gdzie,
            "wklej": wklej,
            "metoda": met,
            "bilet": bilet,
        }

    @staticmethod
    def _port_zwrotny(adres: str) -> int | None:
        """Port lokalnego wywołania zwrotnego CLI z parametru redirect_uri w adresie logowania (tylko pętla zwrotna)."""
        try:
            cel = urlsplit(parse_qs(urlsplit(adres).query)["redirect_uri"][0])
            if cel.hostname in ("127.0.0.1", "localhost", "::1") and cel.path == "/auth/callback":
                return cel.port
        except (KeyError, IndexError, ValueError):
            pass
        return None

    def kod(self, dostawca: str, kod: str, konto: str | None = None) -> dict:
        """Przekazuje to, co wkleił człowiek (kod albo adres), do CLI. Nic z tego nie jest zapisywane, logowane ani odsyłane."""
        _, nazwa, _ = self._wpis(dostawca)
        if not isinstance(kod, str) or not kod.strip() or len(kod) > MAX_KOD or "\n" in kod.strip() or "\x00" in kod:
            raise BladAi(400, "Wklej dokładnie to, co jest do skopiowania na stronie logowania (jedna linia).")
        klucz = f"{dostawca}/{self._id_konta(self.wlasciciel, konto)[0]}"
        with self._lock:
            sesja = self._sesje.get(klucz)
        if sesja is None:
            wymaga, awaryjny = self._kod(dostawca)
            if not wymaga and not awaryjny:
                raise BladAi(409, f"{nazwa} nie potrzebuje kodu: zaloguj się w przeglądarce i poczekaj.")
            raise BladAi(409, "Logowanie nie jest rozpoczęte albo wygasło. Zacznij od początku.")
        if sesja.wklej is None and not sesja.kod_awaryjny:
            raise BladAi(409, f"{nazwa} nie potrzebuje kodu: zaloguj się w przeglądarce i poczekaj.")
        if sesja.wklej == "adres":
            return self._adres_zwrotny(dostawca, konto, klucz, sesja, kod)
        if dostawca == "claude":
            kod = normalizuj_kod_claude(kod)
        sesja.login.submit_code(kod)
        del kod
        wynik, rc = sesja.login.wait_result(30)
        if wynik == "odrzucony":  # CLI czeka na kolejny kod: sesja zostaje, ale próby są ograniczone
            self._licz_probe(klucz, sesja)
            raise BladAi(422, "Kod nie został przyjęty. Skopiuj cały kod ze strony logowania i wklej go jeszcze raz.")
        return self._zamknij_po_wyniku(dostawca, konto, klucz, sesja, wynik, rc, nazwa)

    def _licz_probe(self, klucz: str, sesja: Sesja) -> None:
        sesja.proby += 1
        if sesja.proby >= MAX_PROB:
            self._zakoncz(klucz, sesja)
            raise BladAi(422, "Nie przyjęto po kilku próbach. Zacznij logowanie od początku.")

    def _zamknij_po_wyniku(
        self, dostawca: str, konto: str | None, klucz: str, sesja: Sesja, wynik: str, rc: int | None, nazwa: str
    ) -> dict:
        tekst, odrzucony = sesja.login.safe_tail(), sesja.login.kod_odrzucony()
        self._zakoncz(klucz, sesja)
        if wynik == "czas":
            raise BladAi(504, f"{nazwa} nie odpowiedział w 30 sekund. Zacznij logowanie od nowa.")
        wynik_konta = self._status_dict(dostawca, konto)
        if not wynik_konta["zalogowany"] and not wynik_konta["wygaslo"] and rc == 0:
            # Program przyjął logowanie, a na pytanie o stan nie zdążył odpowiedzieć: wierzymy temu pierwszemu.
            ad, acct, _ = self._konto(dostawca, None, konto, utworz=False)
            if acct is not None:
                (acct.root / POLACZONE).touch(mode=0o600)
                wynik_konta["zalogowany"] = True
        if not wynik_konta["zalogowany"]:
            # Przyczyna do diagnostyki, bez adresów i długich ciągów (kody, tokeny nie trafiają do logu).
            powod = re.sub(r"https?://\S+|[A-Za-z0-9_\-#.]{24,}", "<…>", tekst.strip())[-200:]
            log.info("logowanie %s: nieprzyjęte (rc=%s): %s", klucz, rc, powod)
            if odrzucony:
                raise BladAi(
                    422,
                    f"{nazwa} nie przyjął tego kodu. Mógł wygasnąć albo pochodzić z wcześniejszej próby. "
                    "Zacznij od początku.",
                )
            raise BladAi(
                422,
                f"Logowanie nie zostało przyjęte ({tekst.strip()[-200:] or 'brak szczegółów'}). Zacznij od początku.",
            )
        log.info("logowanie %s: zakończone powodzeniem", klucz)
        return wynik_konta

    def _adres_zwrotny(self, dostawca: str, konto: str | None, klucz: str, sesja: Sesja, tekst: str) -> dict:
        """ChatGPT zdalnie: człowiek wkleił adres, na który wróciła jego przeglądarka (strona „nie można połączyć”).
        Przekazujemy samo zapytanie (kod i state) do lokalnego wywołania zwrotnego TEGO SAMEGO procesu CLI na pętli
        zwrotnej; CLI samo wymienia kod na token. Adres nie jest zapisywany, logowany ani odsyłany w błędach."""
        m = _ADRES_ZWROTNY.search(tekst)
        del tekst
        if not m:
            raise BladAi(
                422,
                "To nie jest adres, o który chodzi. Po zalogowaniu strona pokaże komunikat o błędzie: "
                "skopiuj jej adres z paska u góry przeglądarki (cały) i wklej tutaj.",
            )
        zapytanie = m.group(1)
        parametry = parse_qs(zapytanie)
        if "error" in parametry:
            self._zakoncz(klucz, sesja)
            raise BladAi(422, "Dostęp nie został zatwierdzony na stronie logowania. Zacznij od początku.")
        if "code" not in parametry or "state" not in parametry:
            raise BladAi(422, "W tym adresie brakuje danych logowania. Skopiuj cały adres z paska przeglądarki.")
        del parametry
        return self._do_cli(dostawca, konto, klucz, sesja, zapytanie, jednorazowo=False)

    def _do_cli(
        self, dostawca: str, konto: str | None, klucz: str, sesja: Sesja, zapytanie: str, jednorazowo: bool
    ) -> dict:
        """Samo zapytanie powrotu (code, state) do lokalnego wywołania zwrotnego CLI tej sesji, na pętli zwrotnej."""
        nazwa = DOSTAWCY[dostawca][1]
        try:
            kod_http = _wywolaj_zwrotke(sesja.port_zwrotny, "/auth/callback?" + zapytanie)
        except OSError:
            kod_http = None
        del zapytanie
        if kod_http is not None and kod_http >= 400 and jednorazowo:
            self._zakoncz(klucz, sesja)
            raise BladAi(422, f"{nazwa} nie przyjął logowania. Kliknij „Połącz” jeszcze raz.")
        if kod_http is not None and kod_http >= 400:  # CLI odrzuciło adres (np. z innego logowania), nadal czeka
            self._licz_probe(klucz, sesja)
            raise BladAi(
                422,
                "Ten adres nie pasuje do tego logowania. Skopiuj adres z ostatnio otwartej karty "
                "albo zacznij od początku.",
            )
        rc = sesja.login.wait_done(30)
        if rc is None and kod_http is None:
            if jednorazowo:
                self._zakoncz(klucz, sesja)
            raise BladAi(502, f"Nie udało się przekazać adresu do programu {nazwa}. Zacznij od początku.")
        return self._zamknij_po_wyniku(dostawca, konto, klucz, sesja, "czas" if rc is None else "zakonczone", rc, nazwa)

    # --- przekaźnik „serwer z aplikacją” -----------------------------------------------------------
    def _sesja_biletu(self, bilet: str) -> tuple[str, Sesja]:
        if not isinstance(bilet, str) or not _BILET.match(bilet):
            raise BladAi(404, BILET_NIEWAZNY)
        skrot = hashlib.sha256(bilet.encode()).hexdigest()
        with self._lock:
            klucz = self._bilety.get(skrot)
            s = self._sesje.get(klucz) if klucz else None
        if s is None or not s.bilet_skrot or not hmac.compare_digest(s.bilet_skrot, skrot):
            raise BladAi(404, BILET_NIEWAZNY)
        return klucz, s

    def przekaznik_odbior(self, bilet: str) -> dict:
        """Aplikacja na komputerze odbiera bilet (raz, w ciągu BILET_ODBIOR_S): dostaje adres logowania i port, na którym
        ma u siebie czekać na powrót przeglądarki. Od tej chwili strona pokazuje „aplikacja otworzyła logowanie”."""
        klucz, s = self._sesja_biletu(bilet)
        with self._lock:
            if s.odebrany or time.monotonic() > s.bilet_do:
                raise BladAi(410, BILET_UZYTY)
            s.odebrany = True
        dostawca = klucz.split("/", 1)[0]
        cel = urlsplit(parse_qs(urlsplit(s.adres_logowania or "").query)["redirect_uri"][0])
        return {
            "dostawca": dostawca,
            "nazwa": DOSTAWCY[dostawca][1],
            "adres": s.adres_logowania,
            "host": cel.hostname,
            "port": s.port_zwrotny,
            "sciezka": cel.path,
            "limit_s": max(1, int(self.limit_s - (time.time() - s.start))),
        }

    def przekaznik_zwrot(self, bilet: str, zapytanie: str) -> dict:
        """Aplikacja odsyła samo zapytanie powrotu (code i state). Bilet przestaje działać, zanim cokolwiek przekażemy;
        state musi być ten z adresu logowania tej sesji. Zapytanie idzie tylko do CLI tej sesji, nie jest zapisywane,
        logowane ani odsyłane w błędach."""
        klucz, s = self._sesja_biletu(bilet)
        with self._lock:
            if not s.odebrany:
                raise BladAi(409, BILET_NIEWAZNY)
            if s.bilet_skrot:
                self._bilety.pop(s.bilet_skrot, None)
            s.bilet_skrot = None  # jednorazowo
        dostawca, konto = klucz.split("/", 1)
        nazwa = DOSTAWCY[dostawca][1]
        if (
            not isinstance(zapytanie, str)
            or not zapytanie
            or len(zapytanie) > MAX_KOD
            or not _ZAPYTANIE.match(zapytanie)
        ):
            self._zakoncz(klucz, s)
            raise BladAi(400, f"Aplikacja przysłała niepełny powrót z logowania {nazwa}. Kliknij „Połącz” jeszcze raz.")
        parametry = parse_qs(zapytanie)
        if "error" in parametry:
            self._zakoncz(klucz, s)
            raise BladAi(422, "Dostęp nie został zatwierdzony na stronie logowania. Kliknij „Połącz” jeszcze raz.")
        stan = parametry.get("state", [""])[0]
        if not parametry.get("code") or not s.stan_oauth or not hmac.compare_digest(stan, s.stan_oauth):
            self._zakoncz(klucz, s)
            raise BladAi(422, f"Ten powrót nie pasuje do tego logowania {nazwa}. Kliknij „Połącz” jeszcze raz.")
        del parametry, stan
        return self._do_cli(dostawca, konto, klucz, s, zapytanie, jednorazowo=True)

    def komputer(self) -> list[dict]:
        """Konta, które człowiek już ma zalogowane na tym komputerze (np. Claude Code), do użycia jednym kliknięciem.
        Tylko `client_runtime`: na serwerze zespołu to byłoby konto administratora, nie osoby. Pytamy samo CLI o status."""
        if not self.na_komputerze:
            return []
        out = []
        for dostawca, (prov, nazwa, _) in DOSTAWCY.items():
            if prov not in SYSTEM_DOZWOLONY or self._powod_niedostepny(dostawca) is not None:
                continue
            if not self._zainstalowany(self.adaptery[prov]):
                continue
            st = self.adaptery[prov].status_komputera()
            if st.logged_in:
                out.append({"dostawca": dostawca, "nazwa": nazwa, "tozsamosc": st.identity, "metoda": st.method})
        return out

    def lokalne(self) -> list[dict]:
        """Programy z modelami, które działają na tym komputerze (Ollama, LM Studio). Wyłączonych nie pokazujemy, chyba
        że człowiek już je dodał. Na serwerze zespołu pusto: tam „ten komputer” to serwer, a nie komputer osoby."""
        if not self.na_komputerze or LOKALNY not in self.adaptery:
            return []
        dodane = {kid for d, kid in self._konta_osoby(self.wlasciciel) if d == LOKALNY}
        out = []
        for serwer, s in SERWERY.items():
            powod, ile = None, 0
            try:
                ile = len(self.adaptery[LOKALNY].dostepne(serwer))
                if not ile:
                    powod = BladLokalny(s.bez_modelu, s.pobierz).zdanie
            except BladLokalny as e:
                if not e.odpowiada and serwer not in dodane:
                    continue
                powod = e.zdanie
            out.append(
                {"serwer": serwer, "nazwa": s.nazwa, "modele": ile, "polaczony": serwer in dodane, "powod": powod}
            )
        return out

    def dodaj_lokalny(self, serwer: str) -> dict:
        """Model z tego komputera jako konto: bez logowania, jednym kliknięciem."""
        if serwer not in SERWERY:
            raise BladAi(404, "Nie znam takiego programu z modelami. Kamil umie pracować z Ollamą i LM Studio.")
        if (powod := self._powod_niedostepny(LOKALNY)) is not None:
            raise BladAi(503 if self.lokalnie else 403, powod)
        ad = self.adaptery[LOKALNY]
        try:
            if not ad.dostepne(serwer):
                raise BladLokalny(SERWERY[serwer].bez_modelu, SERWERY[serwer].pobierz)
        except BladLokalny as e:
            raise BladAi(409, e.zdanie) from None
        self._pobierz_dla_wyboru(LOKALNY, f"{LOKALNY}/{self._id_konta(self.wlasciciel, serwer)[0]}")
        ad, acct, _ = self._konto(LOKALNY, None, serwer)
        ad.zapisz_serwer(acct, serwer)
        self._zapisz_etykiete(acct, SERWERY[serwer].nazwa)
        log.info("konto lokalny/%s: dodane", serwer)
        return self._status_dict(LOKALNY, serwer)

    def adresy_modeli(self) -> list[dict]:
        """Własny serwer: programy z modelami, których adres podał właściciel."""
        ad = self._adapter_w_sieci()
        return [
            {"serwer": kid, "nazwa": SERWERY[kid].nazwa, "adres": a.url}
            for d, kid in self._konta_osoby(self.wlasciciel)
            if d == LOKALNY and kid in SERWERY and (a := ad.adresy.get(kid)) is not None
        ]

    def dodaj_adres(self, tekst: str) -> dict:
        """Własny serwer: model z komputera w sieci właściciela, pod adresem podanym wprost. Program poznajemy sami.
        Gdy nowy adres nie działa, zostaje poprzedni."""
        ad = self._adapter_w_sieci()
        try:
            serwer, adres = ad.rozpoznaj(rozbierz(tekst))
        except ZlyAdres as e:
            raise BladAi(400, str(e)) from None
        except BladLokalny as e:
            raise BladAi(409, e.zdanie) from None
        poprzedni = ad.adresy.get(serwer)
        ad.adresy.zapisz(serwer, adres)
        try:
            konto = self.dodaj_lokalny(serwer)
        except BaseException:
            ad.adresy.zapisz(serwer, poprzedni)
            raise
        with self._lock:
            self._modele.pop(f"{LOKALNY}/{serwer}", None)  # pod nowym adresem mogą być inne modele
        return konto

    def usun_adres(self, serwer: str) -> dict:
        """Kamil przestaje korzystać z modelu w sieci właściciela i zapomina jego adres."""
        self._adapter_w_sieci()
        if serwer not in SERWERY:
            raise BladAi(404, "Nie znam takiego programu z modelami. Kamil umie pracować z Ollamą i LM Studio.")
        return self.wyloguj(LOKALNY, serwer)

    def _adapter_w_sieci(self) -> LokalnyAdapter:
        if not ustawienia().wlasny_serwer or LOKALNY not in self.adaptery:
            raise BladAi(
                403, "Adres programu z modelem podaje się tylko wtedy, gdy Kamil działa na Twoim własnym serwerze."
            )
        return self.adaptery[LOKALNY]

    def uzyj_komputera(self, dostawca: str, konto: str | None = None, etykieta: str | None = None) -> dict:
        """Konto Kamila wskazuje domyślną konfigurację dostawcy na tym komputerze. Nic nie kopiujemy ani nie czytamy."""
        prov, nazwa, _ = self._wpis(dostawca)
        if not self.na_komputerze:
            raise BladAi(403, "Konta z tego komputera można używać tylko wtedy, gdy Kamil działa na Twoim komputerze.")
        if prov not in SYSTEM_DOZWOLONY:
            raise BladAi(
                400, f"Dla {nazwa} nie ma jeszcze łączenia z kontem z tego komputera. Zaloguj się zwykłą drogą."
            )
        powod = self._powod_niedostepny(dostawca)
        if powod is not None:
            raise BladAi(403 if "warunki" in powod else 503, powod)
        self._pobierz_dla_wyboru(prov, f"{dostawca}/{self._id_konta(self.wlasciciel, konto)[0]}")
        st = self.adaptery[prov].status_komputera()
        if not st.sprawdzone:
            raise BladAi(
                503, f"{nazwa} na tym komputerze nie odpowiada, komputer może być teraz zajęty. Spróbuj za chwilę."
            )
        if not st.logged_in:
            raise BladAi(409, f"Na tym komputerze nie ma zalogowanego programu {nazwa}. Zaloguj się zwykłą drogą.")
        nowe = not self._katalog(prov, self._id_konta(self.wlasciciel, konto)[1]).exists()
        ad, acct, aid = self._konto(dostawca, None, konto)
        self._nowe_logowanie[acct.root.as_posix()] = time.monotonic()
        self._usun_wygaslo(acct)  # nowe „Zezwól”: o stanie konta znowu decyduje dostawca
        if not acct.system and self._sprawdz(ad, acct).logged_in:
            raise BladAi(409, f"To konto {nazwa} jest już połączone. Wyloguj je albo wybierz inny identyfikator konta.")
        self.store.mark_system(acct)
        st = self._sprawdz(ad, acct)
        if (
            st.sprawdzone and not st.logged_in
        ):  # to samo CLI, ale już z naszym kontem: powinno widzieć to samo logowanie
            if nowe:
                self.store.wipe(acct)
            raise BladAi(502, f"Nie udało się użyć konta {nazwa} z tego komputera. Zaloguj się zwykłą drogą.")
        self._zapisz_etykiete(acct, etykieta)
        log.info("konto %s/%s: użyto logowania z tego komputera", dostawca, aid)
        return self._status_dict(dostawca, konto)

    def anuluj(self, dostawca: str, konto: str | None = None) -> None:
        self._wpis(dostawca)
        klucz = f"{dostawca}/{self._id_konta(self.wlasciciel, konto)[0]}"
        with self._lock:
            if self._proba is not None and self._proba[0] == klucz:  # program może się jeszcze pobierać
                self._proba = None
            s = self._sesje.get(klucz)
        if s is not None:
            self._zakoncz(klucz, s)

    def wyloguj(self, dostawca: str, konto: str | None = None, usun: bool = False) -> dict:
        """Wylogowanie przez CLI. Z `usun` konto znika też z listy (katalog konta jest kasowany)."""
        self.anuluj(dostawca, konto)
        ad, acct, aid = self._konto(dostawca, None, konto, utworz=False)
        if acct is not None:
            self._usun_wygaslo(acct)
            (acct.root / POLACZONE).unlink(missing_ok=True)
            try:
                if acct.system:
                    # Konto z tego komputera to własne logowanie człowieka (np. Claude Code): Kamil tylko przestaje z
                    # niego korzystać. Wylogowanie przez CLI wylogowałoby człowieka z jego programu, więc go nie robimy.
                    self.store.wipe(acct)
                else:
                    if self._powod_niedostepny(dostawca) is None:
                        ad.logout(acct)  # wylogowanie zawsze przez CLI
                    if dostawca == LOKALNY:
                        ad.adresy.zapisz(aid, None)
                    if usun or dostawca == LOKALNY:  # bez logowania „wyloguj” znaczy to samo co „usuń”
                        self.store.wipe(acct)
            except ZostalyPliki as e:
                log.warning("wylogowanie %s/%s: zostały pliki", dostawca, aid, exc_info=True)
                raise BladAi(503, ZOSTALO_PO_KONCIE.format(self._wpis(dostawca)[1])) from e
        log.info("wylogowano %s/%s", dostawca, aid)
        return self._status_dict(dostawca, konto)

    def zamknij(self) -> None:
        for k in list(self._sesje):
            with self._lock:
                s = self._sesje.get(k)
            if s is not None:
                self._zakoncz(k, s)


@jeden_na_proces
def domyslna_usluga() -> LogowanieAi:
    """Usługa zbudowana z ustawień serwera (jedna na proces)."""
    u = ustawienia()
    store = AccountStore(u.katalog_danych / "konta")
    usl = LogowanieAi(
        store,
        zbuduj_adaptery(store, u.katalog_cli, szukaj=u.instaluj_programy and u.katalog_cli is not None),
        tryb=u.tryb_dostawcow,
        kontener_dedykowany=u.kontener_dedykowany,
        wlasciciel=u.wlasciciel_lokalny,
        katalog_instalacji=u.katalog_cli if u.instaluj_programy and u.katalog_cli is not None else None,
    )
    usl.zapewnij_w_tle()
    return usl


def status(dostawca: str, osoba: str | None = None, konto: str | None = None) -> StanKonta:
    """Publiczne API modułu dla reszty serwera (wykonawca zadań): czy osoba ma połączone konto u dostawcy.
    Bez `konto` chodzi o konto domyślne osoby."""
    return domyslna_usluga().stan(dostawca, osoba, konto)
