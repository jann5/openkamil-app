"""Które sparowane telefony mają teraz otwartą aplikację i dostają zmiany w rozmowach od razu (zmiany_rozmow.py).

Otwarta strona mówi `slucham` po połączeniu, przy zmianie otwartej rozmowy i co minutę; bez tego po WAZNE_S komputer
przestaje jej cokolwiek wysyłać. Zmiany idą tylko do połączonych (przekaźnik ich nie odkłada), więc mogą przepaść.
Dlatego każda ma kolejny numer w serii, a odpowiedź na `slucham` podaje ostatni wysłany: gdy numer się nie zgadza,
telefon pyta o zwykły spis i niczego nie zgaduje."""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from openkamil.zmiany_rozmow import Pisze, Zmiana, opisz

UMIE = "na_zywo"
WAZNE_S = 150.0  # strona odnawia co 60 s, więc jedna zgubiona wiadomość jeszcze nic nie przerywa
SPOZNIONE_MS = 2 * 60 * 1000  # `slucham`, które przeleżało w skrzynce przekaźnika: tej strony już może nie być
MAKS_KART = 8  # kart z tą samą stroną na jednym urządzeniu
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass
class _Karta:
    do_kiedy: float
    rozmowa: str | None  # otwarta na ekranie: tylko do niej idzie to, co Kamil robi teraz


@dataclass
class _Nasluch:
    seria: str = field(default_factory=lambda: secrets.token_hex(4))
    nr: int = 0
    karty: dict[str, _Karta] = field(default_factory=dict)


class NaZywo:
    def __init__(self, wyslij: Callable[[str, dict], None], maks_znakow: int):
        self._wyslij, self._maks = wyslij, maks_znakow
        self._lock = threading.Lock()  # numer i wysyłka razem: numery wychodzą po kolei
        self._urz: dict[str, _Nasluch] = {}

    def slucham(self, urz: str, t: dict) -> None:
        karta, rozmowa = t.get("karta"), t.get("rozmowa")
        if not isinstance(karta, str) or not _ID.match(karta) or time.time() * 1000 - t["czas"] > SPOZNIONE_MS:
            return
        with self._lock:
            self._sprzataj()
            if t.get("koniec"):
                if (n := self._urz.get(urz)) is not None:
                    n.karty.pop(karta, None)
                    self._sprzataj()
                return
            n = self._urz.setdefault(urz, _Nasluch())
            n.karty.pop(karta, None)
            otwarta = rozmowa if isinstance(rozmowa, str) and _ID.match(rozmowa) else None
            n.karty[karta] = _Karta(time.monotonic() + WAZNE_S, otwarta)
            for stara in list(n.karty)[:-MAKS_KART]:
                del n.karty[stara]
            self._wyslij(urz, {"id": str(t["id"]), "typ": "slucham", "seria": n.seria, "nr": n.nr})

    def odlacz(self, urz: str) -> None:
        with self._lock:
            self._urz.pop(urz, None)

    def _sprzataj(self) -> None:
        teraz = time.monotonic()
        for urz, n in list(self._urz.items()):
            n.karty = {k: v for k, v in n.karty.items() if v.do_kiedy > teraz}
            if not n.karty:
                del self._urz[urz]

    # --- zmiany_rozmow.Sluchacz -------------------------------------------------------------------
    def slucha(self) -> bool:
        return bool(self._urz)  # bez blokady: pyta o to zapis rozmowy, a wysyłka do telefonu może trwać

    def zmiany(self, zmiany: list[Zmiana] | None, epoka: str) -> None:
        from openkamil.rozmowy_aplikacji import _dla_czlowieka

        if zmiany is None:
            tresci = [{"typ": "zmiana", "rozmowa": "", "przed": None, "po": None, "epoka": epoka}]
        else:
            tresci = [self._mieszczaca_sie(opisz(z, epoka, _dla_czlowieka)) for z in zmiany]
        with self._lock:
            self._sprzataj()
            for urz, n in self._urz.items():
                for t in tresci:
                    n.nr += 1
                    self._wyslij(urz, {**t, "id": secrets.token_urlsafe(9), "seria": n.seria, "nr": n.nr})

    def _mieszczaca_sie(self, t: dict) -> dict:
        """Za długa na jedną wiadomość idzie bez treści, a telefon pobiera rozmowę zwykłą drogą."""
        if len(json.dumps(t)) <= self._maks - 1000:
            return t
        return {k: t[k] for k in ("typ", "rozmowa", "przed", "po", "epoka")}

    def pisze(self, p: Pisze) -> None:
        t = {"typ": "pisze", "rozmowa": p.rozmowa, "wiadomosc": p.wiadomosc, "tekst": p.tekst, "teraz": p.teraz}
        with self._lock:
            self._sprzataj()
            for urz, n in self._urz.items():
                if any(k.rozmowa == p.rozmowa for k in n.karty.values()):
                    self._wyslij(urz, {**t, "id": secrets.token_urlsafe(9)})
