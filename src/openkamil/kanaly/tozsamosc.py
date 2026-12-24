"""Kim jest właściciel Kamila w podłączonych komunikatorach.

Właściciel zleca z aplikacji, z poczty albo z jednego komunikatora, a wiadomość ma pójść innym („napisz na kanale
#marketing”, „wyślij to na naszą grupę w Telegramie”). Tu jest jego numer w tym drugim miejscu, żeby działały te same
granice co wtedy, gdy pisze stamtąd. Osoby z zespołu tego nie mają: Kamil nie wie, kim są gdzie indziej.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

KOMUNIKATORY = ("slack", "teams", "telegram", "discord")
NAZWY = {"slack": "Slack", "teams": "Teams", "telegram": "Telegram", "discord": "Discord"}


def _slack() -> tuple[str, str] | None:
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.zespol import zespol

    for zrodlo in (centrala(), menedzer()):
        z = zrodlo.zespol()
        if z and zrodlo.klient() is not None and (o := zespol().wlasciciel("slack", z)):
            return z, o
    return None


def _teams() -> tuple[str, str] | None:
    from openkamil.kanaly import teams
    from openkamil.kanaly.teams_centrala import teams_centrala

    return teams_centrala().tozsamosc() if teams._aktywny is not None else None


def _telegram() -> tuple[str, str] | None:
    from openkamil.kanaly.telegram_lokalny import menedzer

    return menedzer().tozsamosc()


def _discord() -> tuple[str, str] | None:
    from openkamil.kanaly.discord_lokalny import menedzer

    return menedzer().tozsamosc()


_SKAD = {"slack": _slack, "teams": _teams, "telegram": _telegram, "discord": _discord}


def wlasciciel_w(kanal: str) -> tuple[str, str] | None:
    """(zespół, osoba) właściciela w tym komunikatorze. None: komunikator nie działa albo nie wiadomo, kto to."""
    try:
        return _SKAD[kanal]()
    except Exception:  # noqa: BLE001  (bez połączenia narzędzie jest niedostępne i mówi, jak je włączyć)
        log.debug("właściciel w %s", kanal, exc_info=True)
        return None


def klucze() -> set[str]:
    """Własne adresy właściciela („slack:T1:U1”) we wszystkich podłączonych komunikatorach."""
    return {f"{k}:{t[0]}:{t[1]}" for k in KOMUNIKATORY if (t := wlasciciel_w(k)) is not None}


def slack_nie_wie_kto() -> bool:
    """Slack działa, tylko nie wiadomo, które konto jest tam właściciela (własny bot firmy, starsza instalacja)."""
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    try:
        return wlasciciel_w("slack") is None and any(
            z.klient() is not None and z.zespol() for z in (centrala(), menedzer())
        )
    except Exception:  # noqa: BLE001
        log.debug("czy Slack działa", exc_info=True)
        return False
