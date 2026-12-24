"""Discord dla Kamila: REST API v10 przez zwykłe HTTPS i Gateway (WebSocket) przez bibliotekę `websockets`.

Kamil łączy się z Discordem sam (Gateway), więc komputer nie potrzebuje publicznego adresu ani przekaźnika. Token bota
zna tylko ten moduł; nie trafia do logów ani do komunikatów błędów.
"""

from __future__ import annotations

import http.client
import json
import logging
import mimetypes
import random
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

ADRES = "https://discord.com/api/v10"
KLIENT = "DiscordBot (https://openkamil.com, 1.0)"  # Discord wymaga takiej postaci nagłówka User-Agent
MAX_WYSYLKA = 25 * 1024 * 1024  # więcej Discord nie przyjmie od bota na zwykłym serwerze (zwykle mniej: odpowie 413)
MAX_POBRANIE = 50 * 1024 * 1024
# Każdy sposób, w jaki może się urwać połączenie. `HTTPException` (np. odpowiedź przerwana w połowie) nie jest OSError.
SIEC = (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError)

# Zamiary (intents) Gateway: serwery i kanały, wiadomości na serwerach, wiadomości prywatne, treść wiadomości.
GUILDS, GUILD_MESSAGES, DIRECT_MESSAGES, MESSAGE_CONTENT = 1 << 0, 1 << 9, 1 << 12, 1 << 15
# Flagi aplikacji: włączony „Message Content Intent” w Developer Portal (dla botów na mniej niż 100 serwerach: LIMITED).
TRESC_WLACZONA = (1 << 18) | (1 << 19)
# Uprawnienia z linku „Dodaj na serwer”: widzieć kanały, pisać, reagować, pliki, historia, wątki.
UPRAWNIENIA = (1 << 6) | (1 << 10) | (1 << 11) | (1 << 15) | (1 << 16) | (1 << 35) | (1 << 38)


class BladDiscorda(Exception):
    """Błąd z Discorda z komunikatem dla człowieka. `kod`: kod HTTP; `kod_discorda`: JSON error code Discorda."""

    def __init__(self, tekst: str, kod: int | None = None, opis: str = "", kod_discorda: int | None = None):
        super().__init__(tu(tekst))
        self.kod = kod
        self.opis = opis  # oryginalny opis Discorda (do logu, bez tokenu)
        self.kod_discorda = kod_discorda


def po_ludzku(kod: int | None, opis: str, kod_discorda: int | None = None) -> str:
    o = (opis or "").lower()
    if kod == 401:
        return (
            "Discord nie przyjął tokenu bota. W Discord Developer Portal, w zakładce Bot, kliknij „Reset Token”, "
            "skopiuj nowy token i wklej go tutaj."
        )
    if kod_discorda == 50007:
        return "Ta osoba nie przyjmuje wiadomości prywatnych od botów (ustawienia prywatności w Discordzie)."
    if kod == 403 or kod_discorda in (50001, 50013):
        return (
            "Discord nie pozwolił Kamilowi tu pisać (brak uprawnień na tym kanale albo Kamila nie ma już na serwerze)."
        )
    if kod == 429:
        return "Discord prosi o chwilę przerwy (za dużo wiadomości naraz). Kamil spróbuje ponownie."
    if kod == 413 or kod_discorda == 40005 or "too large" in o:
        return "Plik jest za duży, żeby bot wysłał go na Discordzie."
    if kod_discorda in (10003, 10008):
        return "Tej rozmowy albo wiadomości nie ma już na Discordzie."
    return "Discord nie przyjął tego polecenia" + (f" ({opis[:200]})" if opis else "") + "."


class Discord:
    """REST API v10. `wywolaj("POST", "/channels/1/messages", tresc=…)`."""

    def __init__(self, token: str, adres: str = ADRES):
        self._token = token.strip()
        self.adres = adres.rstrip("/")

    def _czysty(self, t: str) -> str:
        return t.replace(self._token, "<token>") if self._token else t

    def _naglowki(self, typ: str | None = "application/json") -> dict[str, str]:
        h = {"Authorization": f"Bot {self._token}", "User-Agent": KLIENT}
        if typ:
            h["Content-Type"] = typ
        return h

    def _wyslij(self, req: urllib.request.Request, czas: float) -> Any:
        try:
            with urllib.request.urlopen(req, timeout=czas) as r:  # noqa: S310  (adres https Discorda)
                surowe = r.read()
                return json.loads(surowe) if surowe else None
        except urllib.error.HTTPError as e:
            try:
                dane = json.loads(e.read() or b"{}")
            except (ValueError, *SIEC):
                dane = {}
            dane = dane if isinstance(dane, dict) else {}
            opis = self._czysty(str(dane.get("message") or e.reason or ""))
            kd = dane.get("code") if isinstance(dane.get("code"), int) else None
            blad = BladDiscorda(po_ludzku(e.code, opis, kd), e.code, opis, kd)
            blad.czekaj = dane.get("retry_after")  # type: ignore[attr-defined]
            raise blad from None
        except SIEC as e:
            powod = self._czysty(str(getattr(e, "reason", e)))
            raise BladDiscorda(
                "Nie mogę połączyć się z Discordem. Sprawdź internet na tym komputerze.", None, powod
            ) from None
        except ValueError:
            raise BladDiscorda("Discord odpowiedział czymś, czego nie rozumiem.") from None

    def _z_ponowieniem(self, zrob: Callable[[], urllib.request.Request], czas: float) -> Any:
        for proba in range(2):
            try:
                return self._wyslij(zrob(), czas)
            except BladDiscorda as e:
                czekaj = getattr(e, "czekaj", None)
                if e.kod == 429 and proba == 0 and isinstance(czekaj, int | float) and czekaj <= 30:
                    time.sleep(float(czekaj) + 0.3)
                    continue
                raise
        raise AssertionError("nieosiągalne")

    def wywolaj(self, metoda: str, sciezka: str, czas: float = 30.0, **pola: Any) -> Any:
        """Jedno polecenie REST (JSON). Przy „za dużo naraz” czeka raz, ile prosi Discord (do 30 s)."""
        body = json.dumps({k: v for k, v in pola.items() if v is not None}).encode() if pola else None

        def zrob() -> urllib.request.Request:
            return urllib.request.Request(  # noqa: S310  (adres https Discorda)
                self.adres + sciezka,
                data=body if metoda not in ("GET", "DELETE") else None,
                headers=self._naglowki("application/json" if body is not None else None),
                method=metoda,
            )

        return self._z_ponowieniem(zrob, czas)

    def reakcja(self, kanal: str, wiadomosc: str, emoji: str, dodaj: bool) -> None:
        sciezka = f"/channels/{kanal}/messages/{wiadomosc}/reactions/{quote(emoji)}/@me"
        self.wywolaj("PUT" if dodaj else "DELETE", sciezka)

    def wyslij_plik(self, kanal: str, sciezka: Path, czas: float = 120.0, **pola: Any) -> Any:
        """Wiadomość z jednym plikiem: multipart/form-data (payload_json + files[0])."""
        granica = "----openkamil" + secrets.token_hex(12)
        nazwa = sciezka.name.replace('"', "'").replace("\r", " ").replace("\n", " ")
        dane = {k: v for k, v in pola.items() if v is not None}
        dane["attachments"] = [{"id": 0, "filename": nazwa}]
        typ = mimetypes.guess_type(nazwa)[0] or "application/octet-stream"
        body = (
            f'--{granica}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
            "Content-Type: application/json\r\n\r\n".encode()
            + json.dumps(dane).encode()
            + f'\r\n--{granica}\r\nContent-Disposition: form-data; name="files[0]"; filename="{nazwa}"\r\n'
            f"Content-Type: {typ}\r\n\r\n".encode()
            + sciezka.read_bytes()
            + f"\r\n--{granica}--\r\n".encode()
        )

        def zrob() -> urllib.request.Request:
            return urllib.request.Request(  # noqa: S310
                f"{self.adres}/channels/{kanal}/messages",
                data=body,
                headers=self._naglowki(f"multipart/form-data; boundary={granica}"),
                method="POST",
            )

        return self._z_ponowieniem(zrob, czas)

    def pobierz(self, url: str, limit: int = MAX_POBRANIE) -> bytes:
        """Załącznik z CDN Discorda (adres podpisany, bez tokenu). Powyżej `limit` bajtów: BladDiscorda."""
        req = urllib.request.Request(url, headers={"User-Agent": KLIENT})  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
                dane = r.read(limit + 1)
        except SIEC as e:
            raise BladDiscorda("Nie udało się pobrać pliku z Discorda.", None, self._czysty(str(e))) from None
        if len(dane) > limit:
            raise BladDiscorda(po_ludzku(413, "too large"), 413)
        return dane


# --- Gateway ------------------------------------------------------------------------------------------------------------
# Kody zamknięcia, po których nie ma sensu łączyć się dalej tak samo (zły token, zamiary, wersja).
KONIEC = {4004: "token", 4010: "shard", 4011: "shard", 4012: "wersja", 4013: "zamiary", 4014: "zamiary"}
OD_NOWA = {4007, 4009}  # sesji nie da się wznowić: nowa identyfikacja


class Zamknieta(Exception):
    """Sesja Gateway skończona. `kod`: kod zamknięcia WebSocket (None: Discord poprosił o ponowne połączenie)."""

    def __init__(self, kod: int | None = None, powod: str = ""):
        super().__init__(powod or str(kod))
        self.kod = kod


class Brama:
    """Jedno połączenie z Gateway naraz: Hello, Identify albo Resume, heartbeat, zdarzenia do `na_zdarzenie`.
    `sesja()` wraca wyjątkiem Zamknieta; następna `sesja()` wznawia, jeśli się da (Resume)."""

    def __init__(self, token: str, zamiary: int, na_zdarzenie: Callable[[str, Any], None], polacz=None):  # noqa: ANN001
        self._token = token
        self.zamiary = zamiary
        self.na_zdarzenie = na_zdarzenie
        self._polacz = polacz
        self.sesja_id: str | None = None
        self.seq: int | None = None
        self.adres_wznowienia: str | None = None
        self._ws = None
        self._blokada = threading.Lock()

    def _otworz(self, adres: str):  # noqa: ANN202
        if self._polacz is not None:
            return self._polacz(adres)
        from websockets.sync.client import connect

        return connect(
            adres, open_timeout=20, close_timeout=3, max_size=2**24, user_agent_header=KLIENT, compression=None
        )

    def _wyslij(self, ws, op: int, d: Any) -> None:  # noqa: ANN001
        with self._blokada:
            ws.send(json.dumps({"op": op, "d": d}))

    def zamknij(self) -> None:
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                log.debug("discord: zamykanie Gateway", exc_info=True)

    def sesja(self, adres: str, stop: threading.Event) -> None:
        from websockets.exceptions import ConnectionClosed

        wznow = bool(self.sesja_id and self.seq is not None)
        baza = (self.adres_wznowienia if wznow and self.adres_wznowienia else adres).rstrip("/")
        ws = self._otworz(baza + "/?v=10&encoding=json")
        self._ws = ws
        try:
            hello = json.loads(ws.recv(timeout=20))
            if hello.get("op") != 10:
                raise Zamknieta(None, "brak powitania")
            co = float(hello["d"]["heartbeat_interval"]) / 1000
            if wznow:
                self._wyslij(ws, 6, {"token": self._token, "session_id": self.sesja_id, "seq": self.seq})
            else:
                wlasciwosci = {"os": "macos", "browser": "openkamil", "device": "openkamil"}
                self._wyslij(ws, 2, {"token": self._token, "intents": self.zamiary, "properties": wlasciwosci})
            nastepny = time.monotonic() + co * random.random()  # noqa: S311  (rozrzut, nie kryptografia)
            potwierdzony = True
            while not stop.is_set():
                czekaj = max(0.05, min(nastepny - time.monotonic(), 1.0))
                try:
                    surowe = ws.recv(timeout=czekaj)
                except TimeoutError:
                    if time.monotonic() >= nastepny:
                        if not potwierdzony:  # Discord nie odpowiedział na poprzedni heartbeat: połączenie martwe
                            raise Zamknieta(None, "brak odpowiedzi na heartbeat") from None
                        self._wyslij(ws, 1, self.seq)
                        potwierdzony, nastepny = False, time.monotonic() + co
                    continue
                p = json.loads(surowe)
                if p.get("s") is not None:
                    self.seq = p["s"]
                op = p.get("op")
                if op == 0:
                    t, d = p.get("t"), p.get("d")
                    if t == "READY":
                        self.sesja_id = d.get("session_id")
                        self.adres_wznowienia = d.get("resume_gateway_url")
                    try:
                        self.na_zdarzenie(str(t), d)
                    except Exception:
                        log.exception("discord: zdarzenie %s", t)
                elif op == 1:
                    self._wyslij(ws, 1, self.seq)
                elif op == 11:
                    potwierdzony = True
                elif op == 7:
                    raise Zamknieta(None, "Discord prosi o ponowne połączenie")
                elif op == 9:
                    if not p.get("d"):
                        self.sesja_id, self.seq = None, None
                    raise Zamknieta(None, "sesja nieważna")
        except ConnectionClosed as e:
            kod = e.rcvd.code if e.rcvd is not None else None
            if kod in OD_NOWA:
                self.sesja_id, self.seq = None, None
            raise Zamknieta(kod, e.rcvd.reason if e.rcvd is not None else "") from None
        finally:
            self._ws = None
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                log.debug("discord: zamykanie Gateway", exc_info=True)
