"""Rozmowa z kontem OpenKamil (`web/konto-worker`). Konto jest książką adresową: samo nikogo tu nie wpuszcza ani nie usuwa."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

CZAS_S = 10
MAX_ODPOWIEDZ = 512 * 1024


class BladKonta(Exception):
    """Konto odmówiło (`status`, `kod`, `tekst` dla człowieka) albo nie odpowiada (`status` 0). `odlaczony`: założył je ten
    komputer, ale ktoś go odłączył, więc została mu tylko możliwość usunięcia konta."""

    def __init__(self, status: int, kod: str, tekst: str = "", odlaczony: bool = False):
        super().__init__(kod)
        self.status, self.kod, self.tekst, self.odlaczony = status, kod, tekst, odlaczony


class _BezPrzekierowan(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # klucz sesji nie pojedzie pod inny adres
        return None


class Konto:
    def __init__(self, adres: str, otworz=None):
        self.adres = adres.rstrip("/") + "/"
        self._otworz = otworz or urllib.request.build_opener(_BezPrzekierowan()).open

    def zapytaj(
        self, metoda: str, sciezka: str, cialo: dict | None = None, *, sesja: str = "", jezyk: str = "pl"
    ) -> dict:
        n = {"Accept": "application/json", "User-Agent": "OpenKamil", "X-OpenKamil": "1"}
        if sesja:
            n["Authorization"] = f"Bearer {sesja}"
        if cialo is not None:
            n["Content-Type"] = "application/json"
        z = urllib.request.Request(  # noqa: S310  (adres z ustawień, nie od obcych)
            f"{self.adres}{sciezka}?jezyk={'en' if jezyk == 'en' else 'pl'}",
            method=metoda,
            data=json.dumps(cialo).encode() if cialo is not None else None,
            headers=n,
        )
        try:
            with self._otworz(z, timeout=CZAS_S) as r:
                d = json.loads(r.read(MAX_ODPOWIEDZ))
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read(MAX_ODPOWIEDZ))
                raise BladKonta(
                    e.code, str(d.get("kod", "")), str(d.get("detail", "")), d.get("odlaczony") is True
                ) from None
            except (ValueError, AttributeError):
                raise BladKonta(e.code, "awaria") from None
        except (OSError, ValueError):
            raise BladKonta(0, "siec") from None
        if not isinstance(d, dict):
            raise BladKonta(0, "siec")
        return d
