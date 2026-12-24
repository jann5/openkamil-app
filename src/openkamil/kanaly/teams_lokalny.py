"""Teams na emulatorze: Kamil przyjmuje aktywności Bot Framework pod `/api/messages` na tym komputerze.

Do budowy i testów przed rejestracją bota w Microsoft. Emulator (Microsoft 365 Agents Playground albo Bot Framework
Emulator) wysyła aktywności bez tokenu, więc:
- adres działa tylko z ustawieniem `OPENKAMIL_TEAMS_EMULATOR=1`,
- przyjmuje wyłącznie połączenia z tego komputera,
- odpowiada wyłącznie na `serviceUrl` na localhost (adres emulatora).
Prawdziwe Teams przychodzą przez centralę, która sprawdza podpis Microsoftu (osobny moduł).

Uruchomienie: `OPENKAMIL_TEAMS_EMULATOR=1 openkamil serwer --port 3978`, potem `agentsplayground` (domyślnie łączy się
z http://localhost:3978/api/messages).
"""

from __future__ import annotations

import ipaddress
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from openkamil.kanaly.teams import Konektor, TeamsKanal, adres_dozwolony, obsluz, obsluz_akcje, zarejestruj_kanal
from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)
router = APIRouter(include_in_schema=False)

_rozmowa: tuple[Rozmowa, TeamsKanal] | None = None


def rozmowa_emulatora() -> tuple[Rozmowa, TeamsKanal]:
    """Jedna na proces: ten sam wykonawca i bramka kont AI co Slack w aplikacji na komputer."""
    global _rozmowa
    if _rozmowa is None:
        from openkamil.config import ustawienia
        from openkamil.wykonawca import wykonawca
        from openkamil.zespol import zespol

        u = ustawienia()
        kanal = TeamsKanal(Konektor(emulator=True))
        _rozmowa = (Rozmowa(kanal, wykonawca(Path(u.katalog_danych) / "praca", bramka=zespol())), kanal)
        zarejestruj_kanal(kanal)  # decyzja w aplikacji zdejmuje przyciski z karty w Teams
    return _rozmowa


def _z_tego_komputera(req: Request) -> bool:
    host = req.client.host if req.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "testclient"  # klient testowy FastAPI


@router.post("/api/messages")
async def wiadomosci(req: Request) -> dict:
    if not _z_tego_komputera(req):
        raise HTTPException(403, "Teams na emulatorze przyjmuje tylko połączenia z tego komputera.")
    try:
        a = await req.json()
    except ValueError as e:
        raise HTTPException(400, "To nie jest aktywność Bot Framework.") from e
    if not isinstance(a, dict) or not adres_dozwolony(a.get("serviceUrl") or "", emulator=True):
        raise HTTPException(403, "Emulator musi mieć adres na tym komputerze.")
    rozmowa, kanal = rozmowa_emulatora()
    if a.get("type") == "invoke":
        # Kliknięcie w karcie (odpowiedź podmienia kartę albo pokazuje komunikat tylko klikającemu) albo „Zezwól”
        # na karcie pliku.
        kanal.zapamietaj(a)
        tresc = await run_in_threadpool(obsluz_akcje, a, rozmowa, kanal)
        log.info("teams (emulator): invoke %s", a.get("name"))
        return tresc
    wynik = await run_in_threadpool(obsluz, a, rozmowa, kanal)  # zapis w bazie bez blokowania serwera
    log.info("teams (emulator): %s → %s", a.get("type"), wynik)
    return {}
