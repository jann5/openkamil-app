"""Zaproszenie zespołu: właściciel wskazuje osoby, a Kamil pisze do każdej prywatnie wiadomość z jednym przyciskiem.

Wysyła tylko kliknięcie właściciela (Biurko w Slacku albo Ustawienia › Zespół w aplikacji), nigdy model. Przycisk
prowadzi do strony startowej z zaproszeniem (zespol.adres_zaproszenia): kolega łączy własne konto AI i ma Kamila na
swoim komputerze, z osobną pamięcią. Goście i osoby z innych firm nie dostają zaproszeń.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openkamil import biurko_start
from openkamil.jezyk_okna import dwa, wersja
from openkamil.kanaly import slack_wpis
from openkamil.zespol import PRZYCISK, zespol

if TYPE_CHECKING:
    from slack_sdk import WebClient

log = logging.getLogger(__name__)

KANAL = "slack"
MAX_NARAZ = 30  # tyle osób w jednym kliknięciu; następne można zaprosić od razu potem
NARAZ_WATKOW = 4

ZAPRASZA = (
    "Cześć, <@{}> zaprasza Cię do Kamila. To ja: pracownik AI. Piszesz mi na Slacku, co mam zrobić, a ja to robię "
    "i wracam z wynikiem."
)
JAK = (
    "Kliknij „Połącz swoje AI”. Otworzy się strona, która krok po kroku włączy mnie na Twoim komputerze i na Twoim "
    "koncie Claude albo ChatGPT. Będę mieć osobną pamięć tylko dla Ciebie."
)


@dataclass
class Wynik:
    wyslane: list[str] = field(default_factory=list)
    wczesniej: list[str] = field(default_factory=list)  # zaproszone w ostatniej dobie: drugi raz nie piszemy
    spoza: list[str] = field(default_factory=list)  # gość, bot, konto wyłączone albo osoba z innej firmy
    nie_wyszlo: list[str] = field(default_factory=list)


def _nazwa(u: dict) -> str:
    return next(iter(slack_wpis._imiona(u)), u["id"])[:80]


def ludzie(client: WebClient, team: str, wlasciciel: str) -> list[dict] | None:
    """Kogo można zaprosić: zespół bez gości, botów i samego właściciela. None: Slack nie pokazuje listy osób."""
    from openkamil.kanaly.zewnetrzne import _z_zespolu

    lista = slack_wpis._lista_ludzi(client)
    if lista is None:
        return None
    maja, zaproszone = _maja_kamila(), zespol().zaproszone(KANAL, team)
    osoby = [
        {
            "id": u["id"],
            "nazwa": _nazwa(u),
            "stan": "ma_kamila" if u["id"] in maja else "zaproszona" if u["id"] in zaproszone else "nowa",
        }
        for u in lista
        if u["id"] != wlasciciel and _z_zespolu(u, team)
    ]
    return sorted(osoby, key=lambda o: o["nazwa"].casefold())


def _maja_kamila() -> set[str]:
    """Kto w zespole ma już własnego Kamila (wie to centrala). Bez odpowiedzi: nikt, zaproszenie i tak nie szkodzi."""
    from openkamil import kamile

    try:
        k = kamile.biezace()
        return {o["osoba"] for o in k.katalog_zespolu()} if k is not None else set()
    except Exception:  # noqa: BLE001
        log.info("zaproszenia: nie wiem, kto ma już Kamila", exc_info=True)
        return set()


def zapros(client: WebClient, team: str, wlasciciel: str, osoby: Iterable[str]) -> Wynik:
    """Jedna prywatna wiadomość na osobę. Podwójne kliknięcie i ponowienie w tej samej dobie nie piszą drugi raz."""
    wynik = Wynik()
    wybrane = [o for o in dict.fromkeys(osoby) if o and o != wlasciciel][:MAX_NARAZ]
    adres = zespol().adres_zaproszenia(team)

    def jedna(osoba: str) -> list[str]:
        try:
            u = client.users_info(user=osoba, include_locale=True).get("user") or {}
        except Exception:  # noqa: BLE001  (nie wiemy, kto to: nie piszemy, człowiek może ponowić)
            log.warning("zaproszenia: nie sprawdziłem osoby", exc_info=True)
            return wynik.nie_wyszlo
        u = {**u, "id": osoba}
        if not _zaprosimy(u, team):
            return wynik.spoza
        if not zespol().zajmij_zaproszenie(KANAL, team, osoba):
            return wynik.wczesniej
        try:
            _wyslij(client, team, wlasciciel, u, adres)
        except Exception:  # noqa: BLE001  (Slack nie przyjął wiadomości: tę osobę można zaprosić jeszcze raz)
            log.warning("zaproszenia: Slack nie przyjął wiadomości", exc_info=True)
            zespol().cofnij_zaproszenie(KANAL, team, osoba)
            return wynik.nie_wyszlo
        zespol().zapamietaj_nazwe(KANAL, team, osoba, _nazwa(u))
        return wynik.wyslane

    with ThreadPoolExecutor(NARAZ_WATKOW) as pula:
        for osoba, dokad in zip(wybrane, pula.map(jedna, wybrane), strict=True):
            dokad.append(osoba)
    return wynik


def _zaprosimy(u: dict, team: str) -> bool:
    from openkamil.kanaly.zewnetrzne import _z_zespolu

    return _z_zespolu(u, team) and not u.get("is_bot") and not u.get("deleted") and u["id"] != "USLACKBOT"


def _wyslij(client: WebClient, team: str, wlasciciel: str, u: dict, adres: str) -> None:
    from openkamil.kanaly.slack import AKCJA_PRZYCISKU, BEZ_PODGLADOW, rozmowa_prywatna
    from openkamil.kanaly.slack_biurko import po_angielsku_z_profilu

    en = biurko_start.po_angielsku(KANAL, team, u["id"])
    en = bool(po_angielsku_z_profilu(u) if en is None else en)
    zaprasza, jak, przycisk = (str(wersja(x, en)) for x in (dwa(ZAPRASZA, wlasciciel), dwa(JAK), dwa(PRZYCISK)))
    guzik: dict[str, Any] = {
        "type": "button",
        "action_id": AKCJA_PRZYCISKU,
        "style": "primary",
        "text": {"type": "plain_text", "text": przycisk},
        "url": adres,
    }
    client.chat_postMessage(
        channel=rozmowa_prywatna(client, u["id"]),
        text=f"{zaprasza}\n{jak}",
        blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": f"{zaprasza}\n\n{jak}"}},
            {"type": "actions", "elements": [guzik]},
        ],
        **BEZ_PODGLADOW,
    )
