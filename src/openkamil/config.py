"""Ustawienia serwera zespołu. Wartości z ENV z prefiksem OPENKAMIL_ albo z pliku .env (nigdy w repo)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Darmowy serwer dróg stowarzyszenia FOSSGIS włączamy dla wszystkich dopiero po ich zgodzie. Wtedy wystarczy wpisać tu:
# "https://routing.openstreetmap.de/routed-{rodzaj}". Limity i podpis map są już w trasa.py.
SERWER_DROG = ""


class Ustawienia(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENKAMIL_", env_file=".env", extra="ignore")

    # Trwały wolumin zespołu: baza, pamięć (.md w git), pliki zadań.
    katalog_danych: Path = Path("./dane")
    # Kamil na ekranie Maca właściciela: otwiera programy, czyta okna, klika i pisze; zapis i wysłanie tylko po
    # „Zatwierdź”. Zgody macOS (Dostępność, Nagrywanie ekranu) Kamil sam prosi właściciela. Nie działa na naszym hostingu
    # ani w kontenerze. OPENKAMIL_EKRAN=0 wyłącza.
    ekran: bool = True
    # Katalogi (oddzielone dwukropkiem), z których Kamil może otwierać i czytać pliki na ekranie; puste: katalog domowy.
    ekran_katalogi: str = ""
    dysk_foldery: str = ""  # lokalne foldery właściciela, rozdzielone dwukropkiem
    # Aplikacja na Maca sama prowadzi przez Dostępność i Nagrywanie ekranu: otwiera Ustawienia, a obok okienko z ikoną
    # OpenKamil do przeciągnięcia na listę. Włącza to aplikacja przy starcie Kamila.
    zgody_w_aplikacji: bool = False
    # Aplikacja na Maca działa prosto z pobranego obrazu dysku: zgody by przepadły, więc zamiast o nie Kamil prosi
    # o przeniesienie jej do folderu Aplikacje (z_obrazu_dysku.py). Też włącza to aplikacja.
    z_obrazu_dysku: bool = False
    # Klucz (base64, 32 bajty) do danych logowania baz firmy. Aplikacja na komputer trzyma go w pęku kluczy systemu
    # i podaje przy starcie; bez niego Kamil używa własnego klucza z pliku w katalogu danych.
    klucz_danych: SecretStr | None = None
    # Nasz serwer: plik z tym kluczem (32 bajty) poza katalogiem danych. Gdy ścieżka jest podana, plik musi istnieć
    # (klucz_serwera.py). Na komputerze człowieka puste.
    plik_klucza_danych: Path | None = None
    # Komputer Kamila (macOS): Python i powłoka w zamkniętym folderze zespołu (bez reszty dysku), np. wykresy.
    komputer: bool = True
    # Internet na komputerze Kamila: tylko adresy publiczne przez pośrednika (bez 127.0.0.1, sieci lokalnych i chmury).
    komputer_internet: bool = True
    # Najwięcej miejsca na folder zespołu na komputerze Kamila (z pakietami pip i npm), w MB.
    komputer_miejsce_mb: int = 2048
    # Najwięcej pamięci na jeden program Kamila (z jego potomkami), w MB. 0: ćwierć pamięci komputera (1,5-8 GB).
    komputer_pamiec_mb: int = 0
    # Przeglądarka Kamila na tym komputerze (tylko macOS, praca lokalna): osobne okno z osobnym profilem, człowiek loguje
    # się w nim sam. Ostateczne kliknięcia (wyślij, zapłać, usuń…) tylko po „Zatwierdź”.
    przegladarka: bool = True
    # Przeglądarka w ukrytym oknie aplikacji OpenKamil (ustawia aplikacja na komputerze): adres lokalnego mostu i klucz.
    # Bez nich (np. `kamil serwer` z wiersza poleceń na Macu) Kamil używa osobnego okna Chrome, Edge albo Brave.
    przegladarka_most: str = ""
    przegladarka_klucz: SecretStr | None = None
    # Sceny filmów pisane kodem (sceny/): program, który je rysuje. Podaje go aplikacja (to ona sama, w osobnym procesie);
    # `rysowanie_scen_kod` to folder jej kodu, gdy działa z repozytorium.
    rysowanie_scen: Path | None = None
    rysowanie_scen_kod: Path | None = None
    # Dyktowanie w aplikacji: otwarty model Whisper na tym komputerze (pobierany raz, przy pierwszym nagraniu).
    mowa_model: str = "large-v3-turbo"
    # Na serwerze zespołu PostgreSQL (postgresql+psycopg://..., ustawia compose).
    # Bez adresu: plik SQLite w katalogu danych, do pracy lokalnej i szybkich testów.
    baza_url: str | None = None
    # Slack (Socket Mode). Bez tokenów bot się nie uruchamia, reszta serwera działa.
    slack_bot_token: SecretStr | None = Field(default=None, validation_alias="SLACK_BOT_TOKEN")
    slack_app_token: SecretStr | None = Field(default=None, validation_alias="SLACK_APP_TOKEN")
    # Teams na emulatorze (Microsoft 365 Agents Playground, Bot Framework Emulator): adres /api/messages przyjmuje
    # aktywności tylko z tego komputera i odpowiada tylko na localhost. Do budowy i testów, przed rejestracją bota.
    teams_emulator: bool = False

    # Łączenie konta AI (src/openkamil/ai). tryb: client_runtime (u siebie) albo kamil_hosted (nasz hosting; wtedy Codex i
    # Gemini tylko w kontenerze dedykowanym osobie, patrz providers/policy.py).
    tryb_dostawcow: str = "client_runtime"
    kontener_dedykowany: bool = False
    # Kamil na maszynie samego człowieka (mały Mac, homelab, wynajęty serwer), bez aplikacji obok: ustawia instalator z
    # deploy/wlasny. Tryb zostaje client_runtime, bo to jego sprzęt, a nie nasz hosting.
    wlasny_serwer: bool = False
    wlasciciel_lokalny: str = "lokalny"
    # Katalog z bin/claude, bin/codex, bin/agy, gdy programy nie są w PATH.
    katalog_cli: Path | None = None
    # Aplikacja na komputer: brakujący program dostawcy Kamil pobiera sam z oficjalnego źródła do katalog_cli/bin.
    instaluj_programy: bool = False
    # Dodatkowe konta AI, id po przecinku (dziś: copilot, gemini, cursor, grok). Działają tylko na komputerze właściciela
    # konta, więc włącza je aplikacja (desktop/main.js), a serwery ich nie mają. Czego tu nie ma, jest niewidoczne.
    dodatkowe_ai: str = ""
    # Serwer zespołu (bez aplikacji na komputerze): polecenie, które łączy konto AI. Kamil podaje je w wiadomościach, gdy
    # konta brakuje albo logowanie wygasło. Bez niego wiadomości odsyłają do ustawień w aplikacji.
    polecenie_ai: str | None = None
    # Aplikacja na komputer: katalog ze zbudowanym ekranem konfiguracji (aplikacja/dist), podawany pod adresem serwera.
    katalog_ui: Path | None = None
    # Hosting (kontener na osobę za bramką): API /ai przyjmuje wtedy tylko żądania z bramki z tym sekretem, zamiast
    # żądań z localhost. Bez sekretu działa jak dotąd (tylko localhost). Ustawia bramka przy tworzeniu kontenera.
    brama_sekret: SecretStr | None = None
    # Strony OpenKamil, które mogą tylko sprawdzić, czy Kamil działa na tym komputerze (GET /ai/obecnosc na stronie
    # pobierania). Sterować Kamilem nie mogą: to robi tylko okno aplikacji. Dokładne adresy (schemat + host), bez ukośnika.
    zaufane_strony: list[str] = ["https://openkamil.com", "https://www.openkamil.com"]
    # Telefon jako pilot (aplikacja na komputer): przekaźnik w UE, z którym komputer łączy się wychodząco, i strona, którą
    # telefon otwiera po zeskanowaniu kodu QR. Treść wiadomości jest szyfrowana kluczem telefonu; przekaźnik jej nie widzi.
    przekaznik_url: str = "wss://openkamil.com/przekaznik"
    strona_telefonu: str = "https://openkamil.com/start/"
    # Zadanie z laptopa wykonane przez Kamila na komputerze w domu (drugi_komputer/). Wyłączone do sprawdzenia na dwóch
    # prawdziwych komputerach.
    drugi_komputer: bool = False
    # Nowe urządzenie dostaje dostęp kodem QR albo mailem i czterema cyframi (urzadzenia/). Wyłączone do zgody na
    # konto OpenKamil i do przeglądu; działa tylko na Macu z oknem aplikacji.
    laczenie_urzadzen: bool = False
    konto_url: str = "https://openkamil.com/konto/"
    # Link „Zaproś zespół”: strona startowa, która prowadzi kolegę przez jego konto AI i „Dodaj do Slacka” w trybie osoby.
    strona_zaproszenia: str = "https://openkamil.com/start/"
    # Slack jednym przyciskiem (aplikacja na komputer): centrala z aplikacją Kamil w Slacku. Zgoda „Zezwól” idzie przez nią,
    # a wiadomości ze Slacka trafiają przez przekaźnik do tego komputera. Pracę wykonuje ten komputer.
    centrala_url: str = "https://openkamil.com"
    # Poczta przez OAuth (poczta/oauth.py): identyfikatory klienta z rejestracji aplikacji u Google i Microsoftu.
    # Niejawne (klient na komputerze), ale nie w repo. Bez nich poczta działa przez hasło do aplikacji.
    google_client_id: str = ""
    google_client_secret: SecretStr | None = None
    microsoft_client_id: str = ""
    # Serwer OSRM z czasami przejazdu (układanie trasy); {rodzaj} to car, bike albo foot. Puste: czasy w linii prostej.
    trasa_serwer: str = SERWER_DROG
    # Jak długo trzymamy surowe zapisy (przechowywanie.py). Pamięć Kamila nie wygasa nigdy. Dni; 0 wyłącza wygasanie.
    przechowuj_rozmowy_dni: int = 30  # dziennik rozmów Slacka i Teams (od ostatniej wiadomości wątku), historia Teams
    przechowuj_zlecenia_dni: int = 7  # zakończone zlecenia z kolejki (z treścią rozmowy w aplikacji)
    przechowuj_pliki_dni: int = 30  # pliki dołączone do zleceń i gotowe pliki Kamila
    przechowuj_wiadomosci_dni: int = 30  # odebrane wiadomości Kamila w aplikacji (wyniki stałych zadań)

    @property
    def url_bazy(self) -> str:
        return self.baza_url or f"sqlite:///{self.katalog_danych / 'openkamil.db'}"

    @property
    def serwer_osoby(self) -> bool:
        """Kamil jednej osoby bez aplikacji na komputerze i bez bramki gości: u nas albo jej własny
        (deploy/wlasny). Obsługuje się go tylko z przeglądarki i telefonu, przez parowanie."""
        return (self.wlasny_serwer or self.nasz_hosting) and self.brama_sekret is None

    @property
    def pelny_kamil(self) -> bool:
        """Czyja to maszyna i co Kamil może: na komputerze człowieka i na serwerze jednej osoby ma wszystkie narzędzia,
        pamięć, pliki i internet. Wspólny serwer wielu osób (brama) ich nie daje. Osobne pytanie, czy człowiek siedzi
        przy tym komputerze: `LogowanieAi.na_komputerze`, `dysk.wlaczone`, `spoznienie.na_komputerze`."""
        return self.tryb_dostawcow == "client_runtime" or self.serwer_osoby

    @property
    def nasz_hosting(self) -> bool:
        """Maszyna jest nasza: nasza zapora, warunki dostawców dla hostingu i ekran „Twój serwer” na stronie."""
        return self.tryb_dostawcow == "kamil_hosted" and self.kontener_dedykowany and not self.wlasny_serwer

    @property
    def slack_wlaczony(self) -> bool:
        return bool(self.slack_bot_token and self.slack_app_token)


@lru_cache
def ustawienia() -> Ustawienia:
    return Ustawienia()
