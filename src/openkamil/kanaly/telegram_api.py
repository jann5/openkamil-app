"""Bot API Telegrama przez zwykłe HTTPS (bez dodatkowych bibliotek).

Kamil pyta Telegrama o nowe wiadomości sam (long polling, `getUpdates`), więc komputer nie potrzebuje publicznego
adresu ani przekaźnika. Token bota zna tylko ten moduł; nie trafia do logów ani do komunikatów błędów.
"""

from __future__ import annotations

import http.client
import json
import logging
import mimetypes
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

ADRES = "https://api.telegram.org"
MAX_POBRANIE = 20 * 1024 * 1024  # tyle bot może pobrać z Telegrama (getFile)
MAX_WYSYLKA = 50 * 1024 * 1024  # tyle bot może wysłać w jednym pliku
# Każdy sposób, w jaki może się urwać połączenie. `HTTPException` (np. odpowiedź przerwana w połowie) nie jest OSError.
SIEC = (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError)


class BladTelegrama(Exception):
    """Błąd z Telegrama z komunikatem dla człowieka. `kod`: kod HTTP albo error_code Telegrama."""

    def __init__(self, tekst: str, kod: int | None = None, opis: str = ""):
        super().__init__(tu(tekst))
        self.kod = kod
        self.opis = opis  # oryginalny opis Telegrama (do logu, bez tokenu)


def po_ludzku(kod: int | None, opis: str) -> str:
    o = (opis or "").lower()
    if kod == 401 or "unauthorized" in o:
        return (
            "Telegram nie przyjął tokenu bota. Skopiuj go jeszcze raz z rozmowy z @BotFather (cała linia z dwukropkiem) "
            "i wklej tutaj."
        )
    if kod == 409 or "conflict" in o:
        return (
            "Ten bot jest już podłączony gdzie indziej (inny komputer albo program odbiera jego wiadomości). Odłącz go "
            "tam albo w @BotFather wygeneruj nowy token (/revoke) i wklej go tutaj."
        )
    if kod == 403 or "forbidden" in o or "blocked" in o:
        return "Telegram nie pozwolił Kamilowi tu pisać (bot usunięty z grupy albo zablokowany przez osobę)."
    if kod == 429:
        return "Telegram prosi o chwilę przerwy (za dużo wiadomości naraz). Kamil spróbuje ponownie."
    if kod == 413 or "too big" in o or "too large" in o:
        return "Plik jest za duży dla bota Telegrama (bot pobiera do 20 MB i wysyła do 50 MB)."
    return "Telegram nie przyjął tego polecenia" + (f" ({opis[:200]})" if opis else "") + "."


class Telegram:
    def __init__(self, token: str, adres: str = ADRES):
        self._token = token.strip()
        self.adres = adres.rstrip("/")

    def _url(self, metoda: str) -> str:
        return f"{self.adres}/bot{self._token}/{metoda}"

    def _czysty(self, t: str) -> str:
        return t.replace(self._token, "<token>") if self._token else t

    def _wyslij(self, req: urllib.request.Request, czas: float) -> Any:
        try:
            with urllib.request.urlopen(req, timeout=czas) as r:  # noqa: S310  (adres https Telegrama)
                dane = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                dane = json.loads(e.read() or b"{}")
            except (ValueError, *SIEC):
                dane = {"ok": False, "error_code": e.code, "description": e.reason}
        except SIEC as e:
            powod = self._czysty(str(getattr(e, "reason", e)))
            raise BladTelegrama(
                "Nie mogę połączyć się z Telegramem. Sprawdź internet na tym komputerze.", None, powod
            ) from None
        except ValueError:
            raise BladTelegrama("Telegram odpowiedział czymś, czego nie rozumiem.") from None
        if not isinstance(dane, dict) or not dane.get("ok"):
            kod = dane.get("error_code") if isinstance(dane, dict) else None
            opis = self._czysty(str((dane or {}).get("description") or ""))
            blad = BladTelegrama(po_ludzku(kod, opis), kod, opis)
            blad.czekaj = ((dane or {}).get("parameters") or {}).get("retry_after")  # type: ignore[attr-defined]
            raise blad
        return dane.get("result")

    def wywolaj(self, metoda: str, czas: float = 30.0, **pola: Any) -> Any:
        """Jedno polecenie Bot API (JSON). Przy „za dużo naraz” czeka raz, ile prosi Telegram (do 30 s)."""
        body = json.dumps({k: v for k, v in pola.items() if v is not None}).encode()
        for proba in range(2):
            req = urllib.request.Request(  # noqa: S310  (adres https Telegrama)
                self._url(metoda), data=body, headers={"Content-Type": "application/json"}, method="POST"
            )
            try:
                return self._wyslij(req, czas)
            except BladTelegrama as e:
                czekaj = getattr(e, "czekaj", None)
                if e.kod == 429 and proba == 0 and isinstance(czekaj, int) and czekaj <= 30:
                    time.sleep(czekaj + 0.5)
                    continue
                raise
        raise AssertionError("nieosiągalne")

    def wyslij_plik(self, metoda: str, pole: str, sciezka: Path, czas: float = 120.0, **pola: Any) -> Any:
        """sendDocument i podobne: multipart/form-data z jednym plikiem."""
        granica = "----openkamil" + secrets.token_hex(12)
        czesci: list[bytes] = []
        for k, v in pola.items():
            if v is None:
                continue
            wartosc = v if isinstance(v, str) else json.dumps(v)
            czesci.append(f'--{granica}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{wartosc}\r\n'.encode())
        nazwa = sciezka.name.replace('"', "'").replace("\r", " ").replace("\n", " ")
        typ = mimetypes.guess_type(nazwa)[0] or "application/octet-stream"
        czesci.append(
            f'--{granica}\r\nContent-Disposition: form-data; name="{pole}"; filename="{nazwa}"\r\n'
            f"Content-Type: {typ}\r\n\r\n".encode()
            + sciezka.read_bytes()
            + b"\r\n"
        )
        czesci.append(f"--{granica}--\r\n".encode())
        req = urllib.request.Request(  # noqa: S310  (adres https Telegrama)
            self._url(metoda),
            data=b"".join(czesci),
            headers={"Content-Type": f"multipart/form-data; boundary={granica}"},
            method="POST",
        )
        return self._wyslij(req, czas)

    def pobierz(self, sciezka_pliku: str, limit: int = MAX_POBRANIE) -> bytes:
        """Treść pliku z `getFile` (file_path). Powyżej `limit` bajtów: BladTelegrama."""
        url = f"{self.adres}/file/bot{self._token}/{sciezka_pliku.lstrip('/')}"
        try:
            with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310
                dane = r.read(limit + 1)
        except SIEC as e:
            raise BladTelegrama("Nie udało się pobrać pliku z Telegrama.", None, self._czysty(str(e))) from None
        if len(dane) > limit:
            raise BladTelegrama(po_ludzku(413, "too big"), 413)
        return dane
