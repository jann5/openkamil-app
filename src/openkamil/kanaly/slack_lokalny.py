"""Slack w aplikacji na komputer: tokeny wklejone w oknie aplikacji, zapisane w katalogu danych, bot startuje od razu.

Na serwerze zespołu tokeny są w .env (kreator `openkamil podlacz slack`). W aplikacji człowiek nie ma .env ani
Terminala: ekran „Dodaj do Slacka” otwiera Slacka z gotowym manifestem Kamila, a dwa tokeny wkleja w aplikacji.
Plik z tokenami jest czytelny tylko dla właściciela (0600) i nigdy nie wraca w odpowiedzi API.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from pydantic import SecretStr

from openkamil import klucz_serwera
from openkamil.config import Ustawienia
from openkamil.kanaly import slack_uprawnienia
from openkamil.podlaczenie import Polaczenie, link_nowej_aplikacji, sprawdz_tokeny
from openkamil.rozmowa.obsluga import Wykonawca, wykonawca_tymczasowy

log = logging.getLogger(__name__)
PLIK = "slack.json"


class SlackNaKomputerze:
    def __init__(self, u: Ustawienia, wykonawca: Wykonawca = wykonawca_tymczasowy):
        self.u, self.wykonawca = u, wykonawca
        self.plik = Path(u.katalog_danych) / PLIK
        self._lock = threading.Lock()
        self._handler = None
        self._info: dict | None = None

    # --- zapis --------------------------------------------------------------------------------------
    def _zapisane(self) -> dict | None:
        try:
            d = json.loads(klucz_serwera.czytaj(self.plik))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) and d.get("token_bota") and d.get("token_aplikacji") else None

    def _zapisz(self, token_bota: str, token_aplikacji: str, p: Polaczenie) -> None:
        dane = {
            "token_bota": token_bota,
            "token_aplikacji": token_aplikacji,
            "zespol": p.zespol,
            "nazwa_zespolu": p.nazwa_zespolu,
            "link_rozmowy": p.link_rozmowy,
        }
        klucz_serwera.zapisz(self.plik, json.dumps(dane).encode())

    # --- bot ----------------------------------------------------------------------------------------
    def _uruchom(self, token_bota: str, token_aplikacji: str) -> None:
        from slack_bolt.adapter.socket_mode import SocketModeHandler

        from openkamil.bot import utworz_bota

        u = self.u.model_copy(
            update={"slack_bot_token": SecretStr(token_bota), "slack_app_token": SecretStr(token_aplikacji)}
        )
        bot = utworz_bota(u, self.wykonawca)
        handler = SocketModeHandler(bot, token_aplikacji)
        handler.connect()  # w tle; połączenie samo wraca po zerwaniu
        slack_uprawnienia.nowe_polaczenie((self._info or {}).get("zespol") or "", bot.client)
        stary, self._handler = self._handler, handler
        if stary is not None:
            try:
                stary.close()
            except Exception:  # noqa: BLE001  (stare połączenie i tak jest zastępowane)
                log.exception("nie udało się zamknąć poprzedniego połączenia ze Slackiem")

    def start(self) -> bool:
        """Przy starcie serwera: tokeny z .env (serwer zespołu) albo zapisane w aplikacji. Zwraca, czy Slack działa."""
        with self._lock:
            if self.u.slack_wlaczony:
                tb, ta = self.u.slack_bot_token.get_secret_value(), self.u.slack_app_token.get_secret_value()
            elif (d := self._zapisane()) is not None:
                tb, ta = d["token_bota"], d["token_aplikacji"]
                self._info = {k: d.get(k) for k in ("zespol", "nazwa_zespolu", "link_rozmowy")}
            else:
                return False
            try:
                self._uruchom(tb, ta)
            except Exception:  # noqa: BLE001  (serwer działa dalej bez Slacka; przyczyna w logu)
                log.exception("Slack nie wystartował")
                return False
            return True

    def polacz(self, token_bota: str, token_aplikacji: str, adres_api: str | None = None) -> dict:
        """Sprawdza tokeny w Slacku (BladPolaczenia z komunikatem dla człowieka), zapisuje je i uruchamia bota."""
        p = sprawdz_tokeny(token_bota.strip(), token_aplikacji.strip(), adres_api)
        with self._lock:
            self._zapisz(token_bota.strip(), token_aplikacji.strip(), p)
            self._info = {"zespol": p.zespol, "nazwa_zespolu": p.nazwa_zespolu, "link_rozmowy": p.link_rozmowy}
            self._uruchom(token_bota.strip(), token_aplikacji.strip())
        log.info("Slack podłączony w aplikacji (workspace %s)", p.zespol)
        return self.stan()

    def stan(self) -> dict:
        info = self._poznaj() or {}
        return {
            "polaczony": self._handler is not None,
            "nazwa_zespolu": info.get("nazwa_zespolu"),
            "link_rozmowy": info.get("link_rozmowy"),
            "link_nowej_aplikacji": link_nowej_aplikacji(),
        }

    def zespol(self) -> str | None:
        """team_id workspace'u ze ścieżki z tokenami (None: Slack nie jest podłączony)."""
        return (self._poznaj() or {}).get("zespol") or None

    def _poznaj(self) -> dict | None:
        """Workspace bota. Tokeny z .env (serwer zespołu) nie mówią, z którego są, więc pytamy Slacka raz. Bez tego
        prywatne wiadomości do właściciela (prośby zespołu do zgody) nie miałyby dokąd pójść."""
        if self._info is None and (klient := self.klient()) is not None:
            try:
                kto = klient.auth_test()
                self._info = {"zespol": kto["team_id"], "nazwa_zespolu": kto.get("team"), "link_rozmowy": None}
            except Exception:  # noqa: BLE001  (Slack chwilowo nie odpowiada: zapytamy przy następnej potrzebie)
                log.warning("Slack nie podał, z którego jest workspace", exc_info=True)
        return self._info

    def klient(self):
        """Klient Slack Web API bota albo None, gdy Slack nie działa."""
        h = self._handler
        return h.app.client if h is not None else None

    def zamknij(self) -> None:
        with self._lock:
            if self._handler is not None:
                self._handler.close()
                self._handler = None

    def odlacz(self) -> None:
        """Zapomina tokeny wklejone w aplikacji (Slack z .env serwera zespołu zostaje: tym rządzi plik .env)."""
        if self.u.slack_wlaczony:
            return
        self.zamknij()
        with self._lock:
            self.plik.unlink(missing_ok=True)
            self._info = None


_menedzer: SlackNaKomputerze | None = None


def menedzer() -> SlackNaKomputerze:
    """Jeden na proces serwera (start w `openkamil serwer`, podłączanie przez API /ai/slack)."""
    global _menedzer
    if _menedzer is None:
        from openkamil.config import ustawienia
        from openkamil.wykonawca import wykonawca
        from openkamil.zespol import zespol

        u = ustawienia()
        # Jedno konto AI, jedna osoba, także na serwerze zespołu (tokeny w .env) i w kontenerze: zlecenia idą na konto
        # osoby, która podłączyła Kamila. Inni dostają odpowiedź z przyciskiem, żeby połączyć własne konto AI.
        _menedzer = SlackNaKomputerze(u, wykonawca(Path(u.katalog_danych) / "praca", bramka=zespol()))
    return _menedzer
