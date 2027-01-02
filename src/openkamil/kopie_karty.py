"""Ta sama karta zgody pokazana w kilku miejscach: po decyzji każda kopia traci przyciski.

Gdy osoba prosi o coś, na co karta już czeka gdzie indziej, dostaje tę samą kartę także tutaj. Decyzja jest jedna, więc
kliknięcie „Odrzuć” na jednej kopii kończy wszystkie, także w innym wątku i w innym komunikatorze. Kopia, której nie udało
się zmienić (brak sieci), zostaje na liście i zmienia się przy następnym kliknięciu."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from slack_sdk.errors import SlackApiError

from openkamil import szkice, zgoda

if TYPE_CHECKING:
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

KLIKNIETA = ("", "")  # kanał sam zmieni klikniętą wiadomość, ale nie mówi, która to


def zgas(
    sz: WidokSzkicu,
    kto: str | None,
    uwaga: str | None = None,
    *,
    poza: tuple[str, str] | None = None,
    slack: Any = None,
) -> None:
    """Pokazuje wynik na pozostałych kopiach. `poza`: kopia, która już go pokazuje."""
    if sz.stan not in szkice.BEZ_PRZYCISKOW or not (kopie := zgoda.wez_kopie(sz.id)):
        return
    if poza == KLIKNIETA and len(kopie) == 1:
        return
    zostaja = []
    for kanal, rozmowa, wiadomosc in kopie:
        if (rozmowa, wiadomosc) == poza:
            continue
        try:
            _pokaz(kanal, rozmowa, wiadomosc, sz, kto, uwaga, slack)
        except Exception:  # noqa: BLE001  (decyzja jest zapisana, a klik w starą kopię niczego nie zrobi)
            log.warning("kopia karty %s w %s", sz.id, kanal, exc_info=True)
            zostaja.append((kanal, rozmowa, wiadomosc))
    zgoda.oddaj_kopie(sz.id, zostaja)
    zgoda.zamknij_karte(sz.id)


def zgas_reszte(id_: int, kto: str | None, uwaga: str | None = None) -> None:
    """Decyzja zapadła poza komunikatorem, a kopia mogła stanąć w innym niż ten, z którego przyszła prośba."""
    if zgoda.ma_kopie(id_) and (sz := szkice.szkic(id_)) is not None:
        zgas(sz, kto, uwaga)


def _pokaz(
    kanal: str, rozmowa: str, wiadomosc: str, sz: WidokSzkicu, kto: str | None, uwaga: str | None, slack: Any
) -> None:
    from openkamil.kanaly import karty_tekstowe, teams
    from openkamil.kanaly import slack as kanal_slacka

    if kanal == kanal_slacka.KANAL:
        from openkamil.ai.api import _klient_slacka

        if (client := slack or _klient_slacka()) is None:
            raise ConnectionError("Slack nie jest podłączony")
        try:
            kanal_slacka.pokaz_rozstrzygniete(client, rozmowa, wiadomosc, sz, kto, uwaga)
        except SlackApiError as e:
            if e.response.get("error") not in kanal_slacka.NIE_DO_ZMIANY:  # usuniętej wiadomości nie ma już co zmieniać
                raise
    elif kanal == teams.KANAL:
        if (t := teams.aktywny_kanal()) is None:
            raise ConnectionError("Teams nie jest podłączony")
        t.pokaz_rozstrzygniete(rozmowa, wiadomosc, sz, kto, uwaga)
    else:
        karty_tekstowe.pokaz_rozstrzygniete(kanal, rozmowa, wiadomosc, sz, kto, uwaga)
