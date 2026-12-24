"""Telegram w aplikacji na komputer: własny bot firmy, połączony jednym tokenem z @BotFather.

Jak to wygląda dla człowieka:
1. W aplikacji „Połącz Telegram” otwiera rozmowę z @BotFather; człowiek zakłada bota (/newbot) i wkleja token.
2. Aplikacja sprawdza token w Telegramie i od razu daje przycisk „Otwórz rozmowę z Kamilem”: link z jednorazowym
   kodem. Kto kliknie „Start” w tej rozmowie, zostaje właścicielem (na jego koncie AI pracuje Kamil).
3. „Dodaj do grupy” otwiera wybór grupy w Telegramie. Grupę przyjmuje tylko wtedy, gdy doda ją właściciel.

Kamil pyta Telegram o nowe wiadomości sam (long polling), więc komputer nie potrzebuje publicznego adresu ani
przekaźnika. Do Kamila pisać mogą: właściciel, osoby z grup zespołu (w grupie i prywatnie). Ktoś spoza zespołu dostaje
raz krótką informację i nic więcej; jego wiadomości nie trafiają do Kamila.

Token jest zaszyfrowany kluczem danych aplikacji (jak hasła baz i usług), plik ma prawa tylko dla właściciela (0600)
i token nigdy nie wraca w odpowiedzi API ani do logu.
"""

from __future__ import annotations

import base64
import logging
import secrets
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil.config import Ustawienia
from openkamil.kanaly import karty_tekstowe, pamiec_plikow
from openkamil.kanaly.naprawa import BLEDY_SIECI, BladPolaczenia, Krok, krok_z_kodu
from openkamil.kanaly.telegram import KANAL, TelegramKanal, obsluz_klik, obsluz_wiadomosc, prywatny
from openkamil.kanaly.telegram_api import ADRES, BladTelegrama, Telegram
from openkamil.kanaly.zapis_lokalny import MAX_OSOB, DaneKanalu, polaczone
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.obsluga import Rozmowa, Uruchom, Wykonawca, wykonawca_tymczasowy
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)
PLIK = "telegram.json"
AAD = b"openkamil-kanal:telegram"
ZDARZENIA = ["message", "edited_message", "callback_query", "my_chat_member"]
CZEKANIE_S = 50  # long polling: Telegram trzyma pytanie do 50 s, gdy nic nie przychodzi
LINK_BOTFATHER = "https://t.me/BotFather"
# Album (kilka zdjęć wysłanych razem) przychodzi jako osobne wiadomości, czasem w dwóch turach: tyle czekamy na resztę.
ALBUM_S = 1.5
ALBUM_PROBY = 5
ZACIECIE = (
    "Odbiór wiadomości z Telegrama się zaciął. Kamil próbuje dalej sam; gdy to nie minie, połącz Telegram jeszcze raz."
)

OBCY = (
    "Cześć, jestem Kamil, pracownik AI zespołu. Pracuję tylko dla osób z grup, do których dodała mnie osoba, "
    "która mnie podłączyła. Jeśli jesteś w tym zespole, napisz do mnie najpierw w Waszej grupie (oznacz mnie @{bot})."
)
INNY_WLASCICIEL = tu(
    "Ten Kamil jest już połączony z inną osobą. Jeśli to Twój komputer, odłącz Telegram w aplikacji OpenKamil "
    "(Ustawienia › Komunikatory) i połącz go jeszcze raz."
)
TYLKO_WLASCICIEL = tu(
    "Do grupy dodać mnie może tylko osoba, która podłączyła Kamila w aplikacji OpenKamil. Wychodzę z tej grupy."
)
NAJPIERW_ROZMOWA = tu(
    "Najpierw otwórz rozmowę ze mną z aplikacji OpenKamil (przycisk „Otwórz rozmowę z Kamilem”), potem dodaj mnie "
    "do grupy. Wychodzę z tej grupy."
)
W_GRUPIE = (
    "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Oznacz mnie @{bot} albo odpowiedz na moją wiadomość, gdy "
    "czegoś potrzebujecie. Zanim cokolwiek wyślę albo zmienię, pokażę szkic i zapytam o zgodę."
)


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
        log.warning("telegram: zapisanego tokenu nie da się odczytać (inny klucz danych)")
        return None


def _z_albumu(u: dict) -> tuple[str, str] | None:
    m = u.get("message") or {}
    return (str((m.get("chat") or {}).get("id")), str(m["media_group_id"])) if m.get("media_group_id") else None


def zloz_albumy(zdarzenia: list[dict]) -> list[dict]:
    """Zdjęcia i pliki wysłane razem to dla człowieka jedna wiadomość: jedno zlecenie ze wszystkimi plikami naraz.
    Główna jest część z podpisem (do niej wraca też późniejsza poprawka podpisu), reszta jedzie w polu `album`."""
    grupy: dict[tuple[str, str], list[dict]] = {}
    for u in zdarzenia:
        if k := _z_albumu(u):
            grupy.setdefault(k, []).append(u)
    wynik = []
    for u in zdarzenia:
        k = _z_albumu(u)
        if k is None:
            wynik.append(u)
        elif czesci := grupy.pop(k, None):
            glowna = next((c for c in czesci if c["message"].get("caption")), czesci[0])
            reszta = [c["message"] for c in czesci if c is not glowna]
            wynik.append({**glowna, "message": {**glowna["message"], "album": reszta}})
    return wynik


class TelegramNaKomputerze(DaneKanalu):
    def __init__(
        self,
        u: Ustawienia,
        wykonawca: Wykonawca = wykonawca_tymczasowy,
        adres: str = ADRES,
        uruchom: Uruchom | None = None,  # testy: zlecenie od razu, bez kolejki serwera
    ):
        self.u, self.wykonawca, self.adres, self.uruchom = u, wykonawca, adres, uruchom
        self.plik = Path(u.katalog_danych) / PLIK
        self._lock = threading.RLock()
        self._dane: dict = self._wczytaj()
        self._kanal: TelegramKanal | None = None
        self._rozmowa: Rozmowa | None = None
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None
        self.krok: Krok | None = None  # co naprawi `blad` (naprawa.py)

    # --- połączenie ------------------------------------------------------------------------------------------
    def polacz(self, token: str) -> dict:
        """Sprawdza token w Telegramie (BladPolaczenia z komunikatem dla człowieka), zapisuje go i uruchamia Kamila."""
        token = "".join((token or "").split())
        if ":" not in token or len(token) < 20:
            raise BladPolaczenia(
                "To nie wygląda na token bota. W rozmowie z @BotFather skopiuj całą linię spod „Use this token to "
                "access the HTTP API” (cyfry, dwukropek i litery) i wklej ją tutaj.",
                "wyglad",
            )
        api = Telegram(token, self.adres)
        try:
            bot = api.wywolaj("getMe")
            # Kamil odbiera wiadomości sam; webhook ustawiony wcześniej (inny program) blokowałby odbiór.
            api.wywolaj("deleteWebhook", drop_pending_updates=False)
        except BladTelegrama as e:
            raise BladPolaczenia(str(e), krok_z_kodu(e.kod)) from None
        if not isinstance(bot, dict) or not bot.get("is_bot") or not bot.get("username"):
            raise BladPolaczenia(
                "Telegram nie potwierdził, że to token bota. Skopiuj go jeszcze raz z @BotFather.", "wyglad"
            )
        self.zamknij()
        with self._lock:
            stary = self._dane.get("bot", {}).get("id")
            nowy = {
                "token": _szyfruj(token),
                "bot": {k: bot.get(k) for k in ("id", "username", "first_name", "can_join_groups")},
                "kod": secrets.token_urlsafe(12),
            }
            if stary == bot["id"]:  # ten sam bot: właściciel, grupy i osoby zostają
                for k in ("wlasciciel", "grupy", "osoby", "wyjasnione", "offset"):
                    if k in self._dane:
                        nowy[k] = self._dane[k]
            self._dane = nowy
            self._uruchom(api, bot)
            self._zachowaj()  # pełny dysk: bot działa, a aplikacja mówi, że po restarcie trzeba go połączyć znowu
        log.info("Telegram podłączony w aplikacji (bot @%s)", bot.get("username"))
        return self.stan()

    def start(self) -> bool:
        """Przy starcie serwera: zapisany bot wraca do pracy. Zwraca, czy Telegram działa."""
        with self._lock:
            token = _odszyfruj(self._dane.get("token"))
            bot = self._dane.get("bot")
            if not token or not bot:
                return False
            self._uruchom(Telegram(token, self.adres), bot)
        return True

    def _uruchom(self, api: Telegram, bot: dict) -> None:
        from openkamil import kolejka

        kanal = TelegramKanal(api, bot)
        self._kanal, self._rozmowa = kanal, Rozmowa(kanal, self.wykonawca, self.uruchom)
        karty_tekstowe.zarejestruj(KANAL, kanal)  # decyzja w aplikacji zdejmuje przyciski z karty w Telegramie
        if self.uruchom is None:
            kolejka.kolejka().zarejestruj(self._rozmowa)  # podejmie zlecenia z bazy po restarcie
        self._stop = threading.Event()
        self.blad, self.krok, self.blad_zapisu, self.odbiera = None, None, None, True
        self._watek = threading.Thread(target=self._petla, args=(api, self._stop), name="telegram", daemon=True)
        self._watek.start()

    def zamknij(self) -> None:
        with self._lock:
            self._stop.set()
            if self._kanal is not None:
                karty_tekstowe.zarejestruj(KANAL, None)
            self._kanal = None
        w = self._watek
        if w is not None and w is not threading.current_thread():
            w.join(timeout=2)

    def odlacz(self) -> None:
        """Zapomina bota na tym komputerze (sam bot zostaje w Telegramie; usuwa się go w @BotFather)."""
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
        nazwa = bot.get("username")
        wl = d.get("wlasciciel")
        imie = None
        if wl and self._kanal is not None:
            imie = self._kanal.nazwa_osoby(str(wl))
        return {
            "polaczony": self._kanal is not None and not self._stop.is_set() and self.odbiera,
            "bot": nazwa,
            "nazwa": bot.get("first_name"),
            "wlasciciel": imie or (wl and "połączony") or None,
            "link_rozmowy": f"https://t.me/{nazwa}?start={d.get('kod')}" if nazwa and d.get("kod") else None,
            "link_grupy": f"https://t.me/{nazwa}?startgroup={d.get('kod')}" if nazwa and d.get("kod") else None,
            "grupy": sorted((d.get("grupy") or {}).values()),
            "dolaczanie_do_grup": bot.get("can_join_groups") is not False,
            "link_botfather": LINK_BOTFATHER,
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

    def kanal(self) -> TelegramKanal | None:
        return self._kanal

    def grupy(self) -> dict[str, str]:
        """Grupy zespołu z Kamilem: numer czatu → nazwa."""
        with self._lock:
            return dict(self._dane.get("grupy") or {})

    # --- odbiór ----------------------------------------------------------------------------------------------
    def _pobierz(self, api: Telegram, stop: threading.Event) -> list[dict]:
        """Nowe zdarzenia. Gdy jest wśród nich album, pytamy jeszcze raz od tego samego miejsca, aż przestanie rosnąć:
        Telegram oddaje niepotwierdzone zdarzenia ponownie, więc nic nie ginie, także gdy aplikacja się teraz zamknie."""

        def pytaj(czekanie: int) -> list[dict]:
            z = api.wywolaj(
                "getUpdates",
                czas=czekanie + 15,
                offset=self._dane.get("offset"),
                timeout=czekanie,
                allowed_updates=ZDARZENIA,
            )
            return [u for u in z or [] if isinstance(u, dict)]

        zdarzenia = pytaj(CZEKANIE_S)
        for _ in range(ALBUM_PROBY):
            czesci = sum(_z_albumu(u) is not None for u in zdarzenia)
            if not czesci or stop.wait(ALBUM_S):
                break
            try:
                nowe = pytaj(0)
            except BladTelegrama:
                break  # mamy już to, co przyszło; o błąd połączenia zapyta następna tura
            if len(nowe) < len(zdarzenia):
                break
            zdarzenia = nowe
            if sum(_z_albumu(u) is not None for u in nowe) <= czesci:
                break
        return zdarzenia

    def _petla(self, api: Telegram, stop: threading.Event) -> None:
        przerwa, sieci = 1.0, 0
        while not stop.is_set():
            try:
                zdarzenia = self._pobierz(api, stop)
                przerwa, sieci, self.blad, self.krok = 1.0, 0, None, None
            except BladTelegrama as e:
                # Pojedynczy zerwany pakiet (reset połączenia) to nie awaria: błąd sieci pokazujemy dopiero po kilku
                # nieudanych próbach z rzędu, żeby „Sprawdź internet” nie wisiało w aplikacji przez całe czekanie.
                sieci = sieci + 1 if e.kod is None else 0
                if e.kod is not None or sieci >= BLEDY_SIECI:
                    self.blad, self.krok = str(e), krok_z_kodu(e.kod)
                if e.kod == 401:  # token odwołany w @BotFather: bez sensu pytać dalej
                    log.warning("telegram: token odrzucony, odbiór zatrzymany")
                    self.odbiera = False
                    return
                log.warning("telegram: %s %s", e.kod, e.opis)
                stop.wait(30 if e.kod == 409 else przerwa)
                przerwa = min(przerwa * 2, 60)
                continue
            except Exception:  # odbiór nie może umrzeć po cichu, gdy aplikacja pokazuje „połączony”
                log.exception("telegram: odbiór")
                self.blad, self.krok = ZACIECIE, "poczekaj"
                stop.wait(przerwa)
                przerwa = min(przerwa * 2, 60)
                continue
            if not zdarzenia:
                continue
            for u in zloz_albumy(zdarzenia):
                if stop.is_set():
                    return
                with self._lock:
                    self._dane["offset"] = max(self._dane.get("offset") or 0, int(u.get("update_id", 0)) + 1)
                try:
                    self.obsluz(u)
                except Exception:
                    log.exception("telegram: zdarzenie %s", u.get("update_id"))
            with self._lock:
                self._dane["offset"] = int(zdarzenia[-1].get("update_id", 0)) + 1
            self._zachowaj()

    def obsluz(self, u: dict) -> str:
        """Jedno zdarzenie z Telegrama. Zwraca, co z nim zrobiono (do logu i testów)."""
        kanal, rozmowa = self._kanal, self._rozmowa
        if kanal is None or rozmowa is None:
            return "pomin"
        if cq := u.get("callback_query"):
            chat = ((cq.get("message") or {}).get("chat")) or {}
            if not self._dostep(chat, cq.get("from") or {}):
                return "obcy"
            threading.Thread(target=obsluz_klik, args=(cq, kanal), name="telegram-klik", daemon=True).start()
            return "klik"
        if cm := u.get("my_chat_member"):
            return self._czlonkostwo(cm, kanal)
        m, edycja = (u.get("message"), False) if u.get("message") else (u.get("edited_message"), True)
        if not m or not m.get("chat"):
            return "pomin"
        chat, osoba = m["chat"], m.get("from") or {}
        if chat.get("type") == "channel":
            return "pomin"
        if nowy := m.get("migrate_to_chat_id"):  # grupa stała się supergrupą: nowy numer rozmowy
            self._przenies_grupe(str(chat["id"]), str(nowy), chat.get("title"))
            return "przeniesiona"
        tekst = (m.get("text") or "").strip()
        if not edycja and tekst.startswith("/start"):
            if (w := self._start(m, tekst, kanal, rozmowa)) is not None:
                return w
        if not self._dostep(chat, osoba):
            if prywatny(chat) and not edycja:
                self._wyjasnij(str(chat["id"]), kanal)
            return "obcy"
        if wyszla := m.get("left_chat_member"):  # poza grupą nie ma już dostępu do Kamila, także prywatnie
            self._zapomnij_osobe(str(chat["id"]), str(wyszla.get("id")))
            return "wyszla"
        if not prywatny(chat) and osoba.get("id") is not None and not osoba.get("is_bot"):
            self._dodaj_osobe(str(chat["id"]), str(osoba["id"]))
        # Telegram trzyma wiadomości dla wyłączonego komputera do doby i oddaje je po włączeniu.
        od = None if edycja else spoznienie.spoznione_od(m.get("date"))
        return obsluz_wiadomosc(m, rozmowa, kanal, edycja, od)

    # --- kto może pisać ----------------------------------------------------------------------------------------
    def _dostep(self, chat: dict, osoba: dict) -> bool:
        if prywatny(chat):
            return self._nadal(str(osoba.get("id") or ""))
        with self._lock:
            return str(chat.get("id")) in (self._dane.get("grupy") or {})

    def _w_grupie(self, grupa: str, osoba: str, czas: float) -> bool | None:
        """Telegram odpowiada na pewno, gdy Kamil jest administratorem; w zwykłej grupie bywa, że odmawia (None)."""
        return None if self._kanal is None else self._kanal.w_grupie(grupa, osoba, czas)

    def ma_dostep(self, rozmowa: str, osoba: str) -> bool:
        """Czy ta osoba nadal może zlecać w tej rozmowie: prywatnie znana, w grupie zespołu nadal w tej grupie."""
        if not rozmowa.startswith("-"):
            return self._nadal(osoba)
        with self._lock:
            osoby = (self._dane.get("osoby") or {}).get(rozmowa) or []
            if rozmowa not in (self._dane.get("grupy") or {}) or osoba not in osoby:
                return False
        return self._nadal(osoba, rozmowa)

    def _wyjasnij(self, rozmowa: str, kanal: TelegramKanal) -> None:
        """Ktoś spoza zespołu pisze prywatnie: jedna krótka informacja na osobę, potem cisza."""
        with self._lock:
            wyjasnione = self._dane.setdefault("wyjasnione", [])
            if rozmowa in wyjasnione:
                return
            wyjasnione.append(rozmowa)
            del wyjasnione[:-MAX_OSOB]
            self._zachowaj()
        try:
            kanal.napisz(rozmowa, OBCY.format(bot=kanal.uzytkownik))
        except Exception as e:  # noqa: BLE001
            log.debug("telegram: informacja dla osoby spoza zespołu: %s", e)

    def _start(self, m: dict, tekst: str, kanal: TelegramKanal, rozmowa: Rozmowa) -> str | None:
        """/start z linku w aplikacji (z kodem): właściciel w rozmowie prywatnej albo grupa dodana przez właściciela.
        None: zwykłe /start bez kodu, obsłużone dalej jak wiadomość."""
        czesci = tekst.split(maxsplit=1)
        polecenie = czesci[0].split("@", 1)
        if polecenie[0] != "/start" or (len(polecenie) > 1 and polecenie[1].lower() != kanal.uzytkownik.lower()):
            return None
        kod = czesci[1].strip() if len(czesci) > 1 else ""
        chat, osoba = m["chat"], str((m.get("from") or {}).get("id") or "")
        with self._lock:
            dobry = bool(kod) and secrets.compare_digest(kod, str(self._dane.get("kod") or ""))
            wl = str(self._dane.get("wlasciciel") or "")
        if prywatny(chat):
            if dobry and not wl:
                with self._lock:
                    self._dane["wlasciciel"] = osoba
                    self._zachowaj()
                kanal.zapamietaj_osobe(m.get("from") or {})
                log.info("telegram: właściciel połączony")
                kanal.napisz(str(chat["id"]), polaczone())
                rozmowa.powitaj(kanal.zespol, osoba, str(chat["id"]))
                return "wlasciciel"
            if dobry and wl != osoba:
                kanal.napisz(str(chat["id"]), INNY_WLASCICIEL)
                return "inny-wlasciciel"
            if self._dostep(chat, m.get("from") or {}):
                if not rozmowa.powitaj(kanal.zespol, osoba, str(chat["id"])):
                    kanal.napisz(str(chat["id"]), "Jestem. Napisz, co mam zrobić.")
                return "powitanie"
            return None  # dalej: osoba spoza zespołu dostanie informację
        if dobry and wl and osoba == wl:
            self._dodaj_grupe(chat, kanal)
            return "grupa"
        return None

    def _czlonkostwo(self, cm: dict, kanal: TelegramKanal) -> str:
        """Kamil dodany do grupy albo z niej usunięty."""
        chat, kto = cm.get("chat") or {}, str((cm.get("from") or {}).get("id") or "")
        stan = (cm.get("new_chat_member") or {}).get("status")
        if prywatny(chat) or chat.get("type") == "channel":
            return "pomin"
        rozmowa = str(chat.get("id"))
        if stan in ("left", "kicked"):
            self._zapomnij_grupe("grupy", rozmowa)
            return "usuniety"
        if stan not in ("member", "administrator", "restricted"):
            return "pomin"
        with self._lock:
            wl = str(self._dane.get("wlasciciel") or "")
            juz = rozmowa in (self._dane.get("grupy") or {})
        if juz:
            return "pomin"
        if wl and kto == wl:
            self._dodaj_grupe(chat, kanal)
            return "grupa"
        try:
            kanal.napisz(rozmowa, TYLKO_WLASCICIEL if wl else NAJPIERW_ROZMOWA)
            kanal.api.wywolaj("leaveChat", chat_id=rozmowa)
        except Exception as e:  # noqa: BLE001
            log.debug("telegram: wyjście z obcej grupy: %s", e)
        return "obca-grupa"

    def _dodaj_grupe(self, chat: dict, kanal: TelegramKanal) -> None:
        rozmowa = str(chat["id"])
        with self._lock:
            grupy = self._dane.setdefault("grupy", {})
            nowa = rozmowa not in grupy
            grupy[rozmowa] = str(chat.get("title") or "grupa")[:100]
            self._zachowaj()
        if nowa:
            log.info("telegram: grupa zespołu dodana")
            try:
                kanal.napisz(rozmowa, W_GRUPIE.format(bot=kanal.uzytkownik))
            except Exception as e:  # noqa: BLE001
                log.debug("telegram: powitanie w grupie: %s", e)

    def _przenies_grupe(self, stary: str, nowy: str, tytul: str | None) -> None:
        with self._lock:
            grupy = self._dane.get("grupy") or {}
            if stary in grupy:
                grupy[nowy] = grupy.pop(stary) or str(tytul or "grupa")
                osoby = self._dane.get("osoby") or {}
                if stary in osoby:
                    osoby[nowy] = osoby.pop(stary)
                self._zachowaj()


_menedzer: TelegramNaKomputerze | None = None


def menedzer() -> TelegramNaKomputerze:
    """Jeden na proces serwera (start w `openkamil serwer`, podłączanie przez API /ai/telegram)."""
    global _menedzer
    if _menedzer is None:
        from openkamil.config import ustawienia
        from openkamil.wykonawca import wykonawca
        from openkamil.zespol import zespol

        u = ustawienia()
        _menedzer = TelegramNaKomputerze(u, wykonawca(Path(u.katalog_danych) / "praca", bramka=zespol()))
    return _menedzer


def _ustaw(m: TelegramNaKomputerze | None) -> None:
    """Dla testów: podmiana menedżera procesu."""
    global _menedzer
    _menedzer = m
