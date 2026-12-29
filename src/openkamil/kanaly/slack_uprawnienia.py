"""Świeże uprawnienia Kamila w Slacku.

Token bota nie zmienia się po „Odśwież w Slacku” → „Allow”, więc wszystko, co pamiętamy pod tokenem albo klientem, mówiłoby
dalej o dawnych uprawnieniach. Trzy drogi, na których stara wiedza znika:
- nowe połączenie na tym komputerze (przycisk albo tokeny): zapominamy od razu,
- zgoda dana gdzie indziej: gdy zapis mówi „brak”, pytamy Slacka jeszcze raz, najwyżej raz na `slack_nadawca.SWIEZE_S`,
- odmowa `missing_scope`: Slack podaje przy niej uprawnienia z tej chwili, więc bierzemy je bez osobnego pytania."""

from __future__ import annotations

import logging
from typing import Any

from slack_sdk.http_retry.handler import RetryHandler

log = logging.getLogger(__name__)


def zapomnij_skutki() -> None:
    """To, co zależało od uprawnień: listy kanałów, osób i grup oraz zapisane odmowy. Slack poda je na nowo, gdy będą
    potrzebne."""
    from openkamil.kanaly import slack_dostep, slack_kanal, slack_wpis

    for x in (
        slack_wpis._bez_nazw,
        slack_wpis._niepelne,
        slack_wpis._listy,
        slack_wpis._ludzie,
        slack_dostep._grupy,
        slack_kanal._wspolne,
    ):
        x.clear()


def nowe_polaczenie(zespol: str, client: Any) -> None:
    """Po każdym udanym połączeniu Slacka, także ponownym: nic sprzed zgody nie zostaje, a praca w toku dostaje nowego
    klienta (po usunięciu i dodaniu aplikacji dawny token już nie działa)."""
    from openkamil.kanaly import slack_biurko, slack_nadawca, slack_wpis

    slack_nadawca.zapomnij()
    zapomnij_skutki()
    slack_biurko._wylaczone.discard(zespol)
    slack_wpis.zapamietaj(zespol, client)


class PoOdmowie(RetryHandler):
    """Przy `missing_scope` zapisuje uprawnienia z odpowiedzi Slacka. Gdy jest wśród nich to, czego przed chwilą
    brakowało, powtarza wywołanie raz: odmówione na pewno niczego nie zrobiło."""

    def __init__(self, client: Any) -> None:
        super().__init__(max_retry_count=1)
        self._client = client

    def _can_retry(self, *, state: Any, request: Any, response: Any = None, error: Exception | None = None) -> bool:
        from openkamil.kanaly import slack_nadawca

        dane = response.body if response is not None else None
        if not isinstance(dane, dict) or dane.get("error") != "missing_scope":
            return False
        ma = slack_nadawca.zakresy(response)
        slack_nadawca.nowe_zakresy(self._client, ma)
        trzeba = {z.strip() for z in str(dane.get("needed") or "").split(",")} - {""}
        return bool(trzeba) and trzeba <= ma


def pilnuj(client: Any) -> None:
    """Bolt daje każdemu zdarzeniu kopię klienta razem z tą listą, więc wystarczy raz na połączenie."""
    lista = getattr(client, "retry_handlers", None)
    if isinstance(lista, list) and not any(isinstance(h, PoOdmowie) for h in lista):
        lista.append(PoOdmowie(client))
