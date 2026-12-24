"""Discord w aplikacji na komputer: własny, prywatny bot firmy, połączony jednym tokenem z Discord Developer Portal.

Jak to wygląda dla człowieka:
1. W aplikacji „Połącz Discord” otwiera Developer Portal; człowiek zakłada aplikację, w zakładce Bot wyłącza
   „Public Bot”, włącza „Message Content Intent” i kopiuje token (Reset Token). Wkleja go w aplikacji.
2. Aplikacja sprawdza token w Discordzie i daje przycisk „Dodaj na serwer”. Właścicielem jest właściciel aplikacji
   w Discordzie (na jego koncie AI pracuje Kamil); prywatnego bota na serwer dodać może tylko on.
3. Po dodaniu na serwer Kamil wita się na serwerze i pisze do właściciela prywatnie.

Kamil łączy się z Discordem sam (Gateway, WebSocket), więc komputer nie potrzebuje publicznego adresu ani przekaźnika.
Do Kamila pisać mogą: osoby na serwerach zespołu (tam, gdzie go dodano) i prywatnie właściciel oraz osoby, które
pisały na tych serwerach. Ktoś inny dostaje raz krótką informację i nic więcej.
To, co napisali przy wyłączonym komputerze, Kamil nadrabia po połączeniu (discord_zaleglosci.py).

Token jest zaszyfrowany kluczem danych aplikacji (jak hasła baz i usług), plik ma prawa tylko dla właściciela (0600)
i token nigdy nie wraca w odpowiedzi API ani do logu.
"""

from __future__ import annotations

import base64
import logging
import queue
import secrets
import threading
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil.config import Ustawienia
from openkamil.kanaly import karty_tekstowe, pamiec_plikow
from openkamil.kanaly.discord import DM, KANAL, DiscordKanal, obsluz_interakcje, obsluz_usuniecie, obsluz_wiadomosc
from openkamil.kanaly.discord_api import (
    ADRES,
    DIRECT_MESSAGES,
    GUILD_MESSAGES,
    GUILDS,
    KONIEC,
    MESSAGE_CONTENT,
    TRESC_WLACZONA,
    UPRAWNIENIA,
    BladDiscorda,
    Brama,
    Discord,
    Zamknieta,
)
from openkamil.kanaly.discord_zaleglosci import Zaleglosci, czas_numeru
from openkamil.kanaly.naprawa import BLEDY_SIECI, BladPolaczenia, Krok, krok_z_kodu
from openkamil.kanaly.zapis_lokalny import MAX_OSOB, DaneKanalu, polaczone
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.obsluga import Rozmowa, Uruchom, Wykonawca, wykonawca_tymczasowy
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)
PLIK = "discord.json"
AAD = b"openkamil-kanal:discord"
BRAMA = "wss://gateway.discord.gg"
LINK_PORTALU = "https://discord.com/developers/applications"

OBCY = (
    "Cześć, jestem Kamil, pracownik AI zespołu. Pracuję tylko dla osób z serwerów, na które dodała mnie osoba, która "
    "mnie podłączyła. Jeśli jesteś w tym zespole, napisz do mnie najpierw na Waszym serwerze (oznacz mnie @{bot})."
)
OBCY_KLIK = "Ten Kamil pracuje dla innego zespołu."
NA_SERWERZE = (
    "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Oznacz mnie @{bot} albo odpowiedz na moją wiadomość, gdy "
    "czegoś potrzebujecie; odpowiem w wątku. Zanim cokolwiek wyślę albo zmienię, pokażę szkic i zapytam o zgodę."
)
PUBLICZNY = (
    "Ten bot jest publiczny: każdy mógłby dodać go na swój serwer i pisać do Kamila. W Developer Portal, w zakładce "
    "Installation, ustaw „Install Link” na „None” i zapisz. Potem w zakładce Bot wyłącz „Public Bot”, zapisz i połącz "
    "jeszcze raz."
)
KOD_OAUTH = (
    "Ten bot wymaga dodatkowego logowania przy dodawaniu na serwer. W Developer Portal, w zakładce Bot, wyłącz "
    "„Requires OAuth2 Code Grant”, zapisz i połącz jeszcze raz."
)
BEZ_TRESCI = (
    "Kamil widzi tylko wiadomości, w których ktoś go oznaczy, i wiadomości prywatne. Żeby w wątku dało się pisać do "
    "niego bez oznaczania, w Developer Portal, w zakładce Bot, włącz „Message Content Intent” i połącz jeszcze raz."
)
ZAMIARY = {
    4004: "Discord nie przyjął tokenu bota. W Developer Portal, w zakładce Bot, kliknij „Reset Token”, skopiuj nowy "
    "token i połącz jeszcze raz.",
}

KLIK_S = 1.5  # na kliknięcie trzeba odpowiedzieć w 3 sekundy, więc pytanie o osobę nie może trwać dłużej
NIE_MA_OSOBY = (10007, 10013)  # nie ma jej na serwerze; nie ma takiego konta
USUNIECIA = ("MESSAGE_DELETE", "MESSAGE_DELETE_BULK")


def _szyfruj(tekst: str) -> str:
    from openkamil.bazy.polaczenia import _klucz

    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(_klucz()).encrypt(nonce, tekst.encode(), AAD)).decode()


def _odszyfruj(s: str | None) -> str | None:
    from openkamil.bazy.polaczenia import _klucz

    if not s:
        return None
    try:
        surowe = base64.b64decode(s)
        return AESGCM(_klucz()).decrypt(surowe[:12], surowe[12:], AAD).decode()
    except (ValueError, InvalidTag):
        log.warning("discord: zapisanego tokenu nie da się odczytać (inny klucz danych)")
        return None


def _wlasciciel(app: dict) -> tuple[str, str | None]:
    """Właściciel aplikacji w Discordzie: osoba albo właściciel zespołu deweloperów."""
    team = app.get("team") or {}
    if team.get("owner_user_id"):
        wl = str(team["owner_user_id"])
        for c in team.get("members") or []:
            u = c.get("user") or {}
            if str(u.get("id")) == wl:
                return wl, u.get("global_name") or u.get("username")
        return wl, None
    o = app.get("owner") or {}
    return str(o.get("id") or ""), o.get("global_name") or o.get("username")


class DiscordNaKomputerze(Zaleglosci, DaneKanalu):
    def __init__(
        self,
        u: Ustawienia,
        wykonawca: Wykonawca = wykonawca_tymczasowy,
        adres: str = ADRES,
        uruchom: Uruchom | None = None,  # testy: zlecenie od razu, bez kolejki serwera
        polacz_ws=None,  # noqa: ANN001  (testy: atrapa Gateway)
    ):
        self.u, self.wykonawca, self.adres, self.uruchom = u, wykonawca, adres, uruchom
        self.polacz_ws = polacz_ws
        self.plik = Path(u.katalog_danych) / PLIK
        self._lock = threading.RLock()
        self._dane: dict = self._wczytaj()
        self._kanal: DiscordKanal | None = None
        self._rozmowa: Rozmowa | None = None
        self._brama: Brama | None = None
        self._stop = threading.Event()
        self._watki: list[threading.Thread] = []
        self._kolejka: queue.Queue = queue.Queue()
        self.krok: Krok | None = None  # co naprawi `blad` (naprawa.py)
        self._proby = 0  # nieudane połączenia z rzędu
        self.gotowy = threading.Event()  # Gateway przysłał READY

    # --- połączenie ------------------------------------------------------------------------------------------
    def _sprawdz(self, api: Discord) -> tuple[dict, dict, str]:
        """Aplikacja, bot i adres Gateway. BladPolaczenia z komunikatem dla człowieka."""
        try:
            app = api.wywolaj("GET", "/applications/@me")
            bot = api.wywolaj("GET", "/users/@me")
        except BladDiscorda as e:
            raise BladPolaczenia(str(e), krok_z_kodu(e.kod)) from None
        if not isinstance(app, dict) or not isinstance(bot, dict) or not bot.get("bot") or not bot.get("id"):
            raise BladPolaczenia(
                "Discord nie potwierdził, że to token bota. Skopiuj go jeszcze raz z zakładki Bot.", "wyglad"
            )
        if app.get("bot_public"):
            raise BladPolaczenia(PUBLICZNY, "publiczny")
        if app.get("bot_require_code_grant"):
            raise BladPolaczenia(KOD_OAUTH, "kod_oauth")
        try:
            brama = str((api.wywolaj("GET", "/gateway/bot") or {}).get("url") or BRAMA)
        except BladDiscorda:
            brama = BRAMA
        return app, bot, brama

    def polacz(self, token: str) -> dict:
        """Sprawdza token w Discordzie (BladPolaczenia z komunikatem dla człowieka), zapisuje go i uruchamia Kamila."""
        token = "".join((token or "").split()).removeprefix("Bot").strip()
        if token.count(".") != 2 or len(token) < 50:
            raise BladPolaczenia(
                "To nie wygląda na token bota. W Discord Developer Portal, w zakładce Bot, kliknij „Reset Token”, "
                "skopiuj cały token (trzy części oddzielone kropkami) i wklej go tutaj.",
                "wyglad",
            )
        api = Discord(token, self.adres)
        app, bot, brama = self._sprawdz(api)
        wl, wl_nazwa = _wlasciciel(app)
        if not wl:
            raise BladPolaczenia(
                "Discord nie podał właściciela tej aplikacji. Spróbuj jeszcze raz za chwilę.", "poczekaj"
            )
        self.zamknij()
        with self._lock:
            stary = (self._dane.get("bot") or {}).get("id")
            nowy = {
                "token": _szyfruj(token),
                "bot": {k: bot.get(k) for k in ("id", "username", "global_name")},
                "aplikacja": {"id": str(app.get("id") or ""), "nazwa": app.get("name")},
                "wlasciciel": wl,
                "wlasciciel_nazwa": wl_nazwa,
                "tresc": bool(int(app.get("flags") or 0) & TRESC_WLACZONA),
                "brama": brama,
            }
            if stary == bot["id"]:  # ten sam bot: serwery i osoby zostają
                for k in ("serwery", "osoby", "wyjasnione", "przywitany", "widziane", "zalegle", "prywatne"):
                    if k in self._dane:
                        nowy[k] = self._dane[k]
            self._dane = nowy
            self._uruchom(api, token)
            self._zachowaj()  # pełny dysk: bot działa, a aplikacja mówi, że po restarcie trzeba go połączyć znowu
        log.info("Discord podłączony w aplikacji (bot %s)", bot.get("username"))
        return self.stan()

    def start(self) -> bool:
        """Przy starcie serwera: zapisany bot wraca do pracy. Zwraca, czy Discord działa."""
        with self._lock:
            token = _odszyfruj(self._dane.get("token"))
            if not token or not self._dane.get("bot"):
                return False
            api = Discord(token, self.adres)
        try:  # bot mógł w międzyczasie stać się publiczny
            app = api.wywolaj("GET", "/applications/@me")
            if isinstance(app, dict) and (app.get("bot_public") or app.get("bot_require_code_grant")):
                publiczny = bool(app.get("bot_public"))
                self.blad = PUBLICZNY if publiczny else KOD_OAUTH
                self.krok = "publiczny" if publiczny else "kod_oauth"
                log.warning("discord: bot jest publiczny, nie uruchamiam")
                return False
            if isinstance(app, dict):
                with self._lock:
                    self._dane["tresc"] = bool(int(app.get("flags") or 0) & TRESC_WLACZONA)
        except BladDiscorda as e:
            if e.kod == 401:
                self.blad, self.krok = str(e), "klucz"
                return False
            log.info("discord: sprawdzenie przy starcie: %s", e.kod)  # bez internetu: Gateway spróbuje sam
        with self._lock:
            self._uruchom(api, token)
        return True

    def ponow(self) -> dict:
        """Człowiek zmienił ustawienie bota u siebie w Discordzie: ten sam bot łączy się od nowa, bez wklejania kodu."""
        self.zamknij()
        self.start()
        return self.stan()

    def _uruchom(self, api: Discord, token: str) -> None:
        from openkamil import kolejka

        d = self._dane
        kanal = DiscordKanal(api, d["bot"], str((d.get("aplikacja") or {}).get("id") or ""), bool(d.get("tresc")))
        self._kanal, self._rozmowa = kanal, Rozmowa(kanal, self.wykonawca, self.uruchom)
        karty_tekstowe.zarejestruj(KANAL, kanal)  # decyzja w aplikacji zdejmuje przyciski z karty w Discordzie
        if self.uruchom is None:
            kolejka.kolejka().zarejestruj(self._rozmowa)  # podejmie zlecenia z bazy po restarcie
        zamiary = GUILDS | GUILD_MESSAGES | DIRECT_MESSAGES | (MESSAGE_CONTENT if d.get("tresc") else 0)
        self._brama = Brama(token, zamiary, self._zdarzenie, polacz=self.polacz_ws)
        self._stop = threading.Event()
        self._kolejka = queue.Queue()
        self.blad, self.krok, self.blad_zapisu, self.odbiera, self._proby = None, None, None, True, 0
        self.gotowy.clear()
        self._polaczono()
        stop = self._stop
        self._watki = [
            threading.Thread(target=self._petla, args=(self._brama, stop), name="discord", daemon=True),
            threading.Thread(target=self._wiadomosci, args=(self._kolejka, stop), name="discord-wiad", daemon=True),
        ]
        for w in self._watki:
            w.start()

    def zamknij(self) -> None:
        with self._lock:
            self._stop.set()
            if self._kanal is not None:
                karty_tekstowe.zarejestruj(KANAL, None)
            self._kanal = None
            brama = self._brama
        if brama is not None:
            brama.zamknij()
        for w in self._watki:
            if w is not threading.current_thread():
                w.join(timeout=3)
        self._zapisz_widziane()

    def odlacz(self) -> None:
        """Zapomina bota na tym komputerze (sama aplikacja zostaje w Discordzie; usuwa się ją w Developer Portal)."""
        self.zamknij()
        pamiec_plikow.zapomnij_kanal(KANAL)
        with self._lock:
            self._dane = {}
            self.plik.unlink(missing_ok=True)

    # --- stan ------------------------------------------------------------------------------------------------
    def stan(self) -> dict:
        with self._lock:
            d = dict(self._dane)
        bot = d.get("bot") or {}
        app = str((d.get("aplikacja") or {}).get("id") or "")
        dodaj = (
            f"https://discord.com/oauth2/authorize?client_id={app}&scope=bot&permissions={UPRAWNIENIA}"
            "&integration_type=0"
        )
        return {
            "polaczony": self._kanal is not None and not self._stop.is_set() and self.odbiera,
            "bot": bot.get("username"),
            "nazwa": (d.get("aplikacja") or {}).get("nazwa") or bot.get("global_name"),
            "wlasciciel": d.get("wlasciciel_nazwa") or (d.get("wlasciciel") and "połączony") or None,
            "link_dodania": dodaj if app else None,
            "link_portalu": f"{LINK_PORTALU}/{app}/bot" if app else LINK_PORTALU,
            "link_rozmowy": f"https://discord.com/users/{bot['id']}" if bot.get("id") else None,
            "serwery": sorted((d.get("serwery") or {}).values()),
            "tresc_wiadomosci": bool(d.get("tresc")),
            "blad": self.blad or self.blad_zapisu,
            "krok": self.krok if self.blad else "zapis" if self.blad_zapisu else None,
        }

    def wlasciciel(self, zespol: str) -> str | None:
        with self._lock:
            bot = (self._dane.get("bot") or {}).get("id")
            wl = self._dane.get("wlasciciel")
        return str(wl) if wl and str(bot) == zespol else None

    def tozsamosc(self) -> tuple[str, str] | None:
        """(numer bota, właściciel), gdy połączenie działa."""
        with self._lock:
            bot, wl = (self._dane.get("bot") or {}).get("id"), self._dane.get("wlasciciel")
        return (str(bot), str(wl)) if self._kanal is not None and bot and wl else None

    def kanal(self) -> DiscordKanal | None:
        return self._kanal

    def serwery(self) -> dict[str, str]:
        """Serwery zespołu z Kamilem: numer → nazwa."""
        with self._lock:
            return dict(self._dane.get("serwery") or {})

    # --- odbiór ----------------------------------------------------------------------------------------------
    def _petla(self, brama: Brama, stop: threading.Event) -> None:
        przerwa = 1.0
        while not stop.is_set():
            poczatek = time.monotonic()
            try:
                brama.sesja(str(self._dane.get("brama") or BRAMA), stop)
                continue  # koniec przez zamknięcie
            except Zamknieta as e:
                if stop.is_set():
                    return
                if e.kod in (4013, 4014) and brama.zamiary & MESSAGE_CONTENT:
                    # „Message Content Intent” wyłączony w Developer Portal: dalej bez treści zwykłych wiadomości.
                    brama.zamiary &= ~MESSAGE_CONTENT
                    with self._lock:
                        self._dane["tresc"] = False
                        self._zachowaj()
                    if self._kanal is not None:
                        self._kanal.tresc = False
                    self.blad, self.krok = BEZ_TRESCI, "tresc"
                    continue
                if e.kod in KONIEC:
                    self.blad = ZAMIARY.get(e.kod) or "Discord wymaga nowszej wersji OpenKamil. Zaktualizuj aplikację."
                    self.krok = "klucz" if e.kod in ZAMIARY else "aktualizacja"
                    log.warning("discord: połączenie zamknięte na stałe (%s)", e.kod)
                    self.odbiera = False
                    return
                log.info("discord: Gateway: %s %s", e.kod, e)
            except Exception as e:  # noqa: BLE001  (sieć: następna próba za chwilę)
                if stop.is_set():
                    return
                log.warning("discord: Gateway: %s", type(e).__name__)
            # Discord sam co jakiś czas prosi o ponowne połączenie, a pojedyncza przerwa to nie awaria: mówimy o niej
            # dopiero po kilku nieudanych próbach z rzędu.
            self._proby += 1
            if self._proby >= BLEDY_SIECI:
                self.blad = tu("Nie mogę połączyć się z Discordem. Sprawdź internet na tym komputerze.")
                self.krok = "siec"
            if time.monotonic() - poczatek > 60:
                przerwa = 1.0
            stop.wait(przerwa)
            przerwa = min(przerwa * 2, 60)

    def _wiadomosci(self, q: queue.Queue, stop: threading.Event) -> None:
        """Wiadomości po kolei (jak przyszły), poza wątkiem Gateway, żeby heartbeat nie czekał na bazę."""
        while not stop.is_set():
            try:
                t, d = q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self.obsluz(t, d)
            except Exception:
                log.exception("discord: zdarzenie %s", t)
            if t == "MESSAGE_CREATE":
                self._obsluzona(d)

    def _zdarzenie(self, t: str, d) -> None:  # noqa: ANN001
        """Z wątku Gateway: porządki od razu, wiadomości do kolejki, kliknięcia w osobnym wątku (3 sekundy)."""
        kanal = self._kanal
        if kanal is None:
            return
        if t in ("READY", "RESUMED"):  # połączenie działa, nowe albo wznowione: stary błąd sieci znika
            self._proby = 0
            if self.krok != "tresc":
                self.blad = self.krok = None
            self.gotowy.set()
        if not isinstance(d, dict):
            return
        if t in ("READY", "RESUMED"):  # RESUMED: ta sama sesja po przerwie w sieci
            if u := d.get("user"):
                kanal.bot.update({k: u.get(k) for k in ("username", "global_name") if u.get(k)})
            if isinstance(d.get("guilds"), list):  # serwery, z których Kamila usunięto, gdy aplikacja była zamknięta
                obecne = {str(g.get("id")) for g in d["guilds"]}
                for sid in [s for s in self._dane.get("serwery") or {} if s not in obecne]:
                    self._zapomnij_grupe("serwery", sid)
            if t == "READY":  # nowa sesja: Discord nie powtórzy tego, co przyszło w przerwie
                self._polaczono()
                self._zalegle_prywatne()
                self._kolejka.put(("PRYWATNE", {}))
        elif t in ("GUILD_CREATE", "GUILD_UPDATE"):
            if d.get("unavailable"):
                return
            for c in [*(d.get("channels") or []), *(d.get("threads") or [])]:
                kanal.zapamietaj_kanal(c, str(d["id"]))
            kanal.zapamietaj_role(str(d["id"]), d.get("roles") or [])
            if t == "GUILD_CREATE":
                self._kolejka.put(("SERWER", d))
                self._zalegle_na_serwerze(d)
            else:
                self._nazwa_serwera(str(d["id"]), d.get("name"))
        elif t == "GUILD_DELETE" and not d.get("unavailable"):
            self._zapomnij_grupe("serwery", str(d.get("id")))
        elif t in ("CHANNEL_CREATE", "CHANNEL_UPDATE", "THREAD_CREATE", "THREAD_UPDATE"):
            kanal.zapamietaj_kanal(d)
        elif t in ("CHANNEL_DELETE", "THREAD_DELETE"):
            kanal.zapomnij_kanal(str(d.get("id")))
        elif t == "THREAD_LIST_SYNC":
            for c in d.get("threads") or []:
                kanal.zapamietaj_kanal(c, str(d.get("guild_id") or ""))
        elif t in ("GUILD_ROLE_CREATE", "GUILD_ROLE_UPDATE"):
            kanal.zapamietaj_role(str(d.get("guild_id") or ""), [d.get("role") or {}])
        elif t in ("MESSAGE_CREATE", "MESSAGE_UPDATE", *USUNIECIA):
            self._kolejka.put((t, d))
        elif t == "INTERACTION_CREATE":
            threading.Thread(target=self._obsluz_bez_bledu, args=(t, d), name="discord-klik", daemon=True).start()

    def _obsluz_bez_bledu(self, t: str, d: dict) -> None:
        try:
            self.obsluz(t, d)
        except Exception:
            log.exception("discord: kliknięcie")

    def obsluz(self, t: str, d: dict) -> str:
        """Jedno zdarzenie z Discorda. Zwraca, co z nim zrobiono (do logu i testów)."""
        kanal, rozmowa = self._kanal, self._rozmowa
        if kanal is None or rozmowa is None:
            return "pomin"
        if t == "SERWER":
            return self._serwer(d, kanal, rozmowa)
        if t == "PRYWATNE":
            self._otworz_prywatne(kanal)
            return "prywatne"
        if t == "ZALEGLE":
            return f"zalegle: {self._nadrob(d['miejsca'], d['proba'], kanal)}"
        if t == "INTERACTION_CREATE":
            osoba = str(((d.get("member") or {}).get("user") or d.get("user") or {}).get("id") or "")
            if not d.get("guild_id") and not self._nadal(osoba, czas=KLIK_S):
                kanal.odpowiedz(d, 4, {"content": OBCY_KLIK, "flags": 64})
                return "obcy"
            return obsluz_interakcje(d, rozmowa, kanal)
        if t in USUNIECIA:
            return obsluz_usuniecie(d, rozmowa, kanal)
        if t not in ("MESSAGE_CREATE", "MESSAGE_UPDATE"):
            return "pomin"
        edycja = t == "MESSAGE_UPDATE"
        autor = d.get("author") or {}
        if str(autor.get("id")) == kanal.zespol:
            return "pomin"  # własne wiadomości Kamil zapisuje sam, gdy je wysyła
        if edycja and "content" not in d:
            return "pomin"  # tylko podgląd linku albo inna zmiana bez treści
        osoba = str(autor.get("id") or "")
        if not d.get("guild_id"):
            if autor.get("bot"):
                return "pomin"
            if not self._nadal(osoba):
                if not edycja:
                    self._wyjasnij(str(d.get("channel_id") or ""), kanal)
                return "obcy"
        elif osoba and not autor.get("bot") and not d.get("webhook_id"):
            self._dodaj_osobe(str(d["guild_id"]), osoba)
        od = None if edycja else spoznienie.spoznione_od(czas_numeru(d.get("id")))
        return obsluz_wiadomosc(d, rozmowa, kanal, edycja, od)

    # --- kto może pisać ----------------------------------------------------------------------------------------
    def _w_grupie(self, grupa: str, osoba: str, czas: float) -> bool | None:
        """Discord nie mówi, że ktoś wyszedł (bez dodatkowego uprawnienia bota), ale zapytany o jedną osobę odpowiada."""
        kanal = self._kanal
        if kanal is None:
            return None
        try:
            kanal.api.wywolaj("GET", f"/guilds/{grupa}/members/{osoba}", czas=czas)
        except BladDiscorda as e:
            if e.kod is None or e.kod == 429 or e.kod >= 500:
                raise
            return False if e.kod_discorda in NIE_MA_OSOBY else None
        return True

    def ma_dostep(self, rozmowa: str, osoba: str) -> bool:  # noqa: ARG002  (wystarczy dowolny serwer zespołu)
        """Czy ta osoba nadal może zlecać: właściciel albo ktoś z serwerów zespołu."""
        return self._nadal(osoba)

    def _wyjasnij(self, rozmowa: str, kanal: DiscordKanal) -> None:
        """Ktoś spoza zespołu pisze prywatnie: jedna krótka informacja na osobę, potem cisza."""
        if not rozmowa:
            return
        with self._lock:
            wyjasnione = self._dane.setdefault("wyjasnione", [])
            if rozmowa in wyjasnione:
                return
            wyjasnione.append(rozmowa)
            del wyjasnione[:-MAX_OSOB]
            self._zachowaj()
        try:
            kanal.napisz(DM + rozmowa, OBCY.format(bot=kanal.uzytkownik))
        except Exception as e:  # noqa: BLE001
            log.debug("discord: informacja dla osoby spoza zespołu: %s", e)

    def _nazwa_serwera(self, serwer: str, nazwa: str | None) -> None:
        with self._lock:
            serwery = self._dane.get("serwery") or {}
            if serwer in serwery and nazwa and serwery[serwer] != nazwa:
                serwery[serwer] = str(nazwa)[:100]
                self._zachowaj()

    def _serwer(self, g: dict, kanal: DiscordKanal, rozmowa: Rozmowa) -> str:
        """Kamil na serwerze (po starcie albo nowo dodany). Nowy serwer: powitanie na serwerze i u właściciela."""
        serwer = str(g["id"])
        with self._lock:
            serwery = self._dane.setdefault("serwery", {})
            nowy = serwer not in serwery
            serwery[serwer] = str(g.get("name") or "serwer")[:100]
            przywitany = bool(self._dane.get("przywitany"))
            wl = str(self._dane.get("wlasciciel") or "")
            self._zachowaj()
        if not nowy:
            return "znany"
        log.info("discord: serwer zespołu dodany")
        if kod := g.get("system_channel_id"):
            try:
                kanal.napisz(str(kod), NA_SERWERZE.format(bot=kanal.uzytkownik))
            except Exception as e:  # noqa: BLE001
                log.debug("discord: powitanie na serwerze: %s", e)
        if przywitany or not wl:
            return "serwer"
        # Pierwszy serwer: właściciel jest teraz na wspólnym serwerze z Kamilem, więc da się do niego napisać.
        dm = kanal.rozmowa_prywatna(wl)
        if dm is None:
            return "serwer"
        try:
            kanal.napisz(dm, polaczone())
            rozmowa.powitaj(kanal.zespol, wl, dm)
        except Exception as e:  # noqa: BLE001
            log.info("discord: powitanie właściciela: %s", e)
            return "serwer"
        with self._lock:
            self._dane["przywitany"] = True
            self._zachowaj()
        return "serwer-i-wlasciciel"


_menedzer: DiscordNaKomputerze | None = None


def menedzer() -> DiscordNaKomputerze:
    """Jeden na proces serwera (start w `openkamil serwer`, podłączanie przez API /ai/discord)."""
    global _menedzer
    if _menedzer is None:
        from openkamil.config import ustawienia
        from openkamil.wykonawca import wykonawca
        from openkamil.zespol import zespol

        u = ustawienia()
        _menedzer = DiscordNaKomputerze(u, wykonawca(Path(u.katalog_danych) / "praca", bramka=zespol()))
    return _menedzer


def _ustaw(m: DiscordNaKomputerze | None) -> None:
    """Dla testów: podmiana menedżera procesu."""
    global _menedzer
    _menedzer = m
