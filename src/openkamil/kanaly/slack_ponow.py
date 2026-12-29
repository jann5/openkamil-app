"""„Wyślij plik jeszcze raz” w Slacku: pod wiadomością, której załącznik nie doszedł (rozmowa/ponow_pliki.py)."""

from __future__ import annotations

import logging
from typing import Any

from slack_bolt import App

from openkamil.kanaly import slack, slack_krok, slack_nadawca, slowa_kart
from openkamil.rozmowa import ponow_pliki
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

AKCJA_PONOW = "plik_jeszcze_raz"
BLOK_PONOW = "plik"
JEDEN, KILKA = "Wyślij plik jeszcze raz", "Wyślij pliki jeszcze raz"
JEST = "Plik jest już w wątku."


def pokaz(
    client: Any,
    m: Miejsce,
    nr: str,
    poczatek: str,
    tekst: str,
    wzmianka: str | None,
    znak: str | None,
    ile: int,
    en: bool,
) -> bool:
    """Wiadomość `nr` dostaje na początku prawdę o pliku i przycisk. Bardzo długa dostaje samą prawdę, a przycisk stoi
    w jej wątku."""
    tresc = f"{slack.na_slacka(poczatek)}\n\n{_tresc(client, m, nr, tekst, wzmianka)}"
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    guzik = slack_krok._guzik(AKCJA_PONOW, j(JEDEN if ile == 1 else KILKA), znak or "")
    rzad = [{"type": "actions", "block_id": BLOK_PONOW, "elements": [guzik]}] if znak else []
    if (bloki := slack_krok.sekcje(tresc)) is not None:
        client.chat_update(channel=m.rozmowa, ts=nr, text=tresc, blocks=[*bloki, *rzad])
        return True
    client.chat_update(channel=m.rozmowa, ts=nr, text=tresc)
    if rzad:
        t = slack.na_slacka(poczatek)
        client.chat_postMessage(
            channel=m.rozmowa,
            thread_ts=m.watek or nr,
            text=t,
            blocks=[*(slack_krok.sekcje(t) or []), *rzad],
            **slack.BEZ_PODGLADOW,
        )
    return True


def _tresc(client: Any, m: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> str:
    return slack_krok._tresc(slack_nadawca.do_poprawki(client, m, nr, tekst), wzmianka)


def _po_wyslaniu(client: Any, z: ponow_pliki.Zapis, klikniete: str, uwaga: str) -> None:
    """Załącznik jest w wątku, więc wiadomość wraca do pierwotnej treści, bez przycisku."""
    tresc = _tresc(client, z.m, z.nr, z.tekst, z.wzmianka)
    if uwaga:  # Slack nie potwierdził: wiadomość dalej nie może obiecywać załącznika
        tresc = f"{slack.na_slacka(uwaga)}\n\n{tresc}"
    client.chat_update(channel=z.m.rozmowa, ts=z.nr, text=tresc, blocks=slack_krok.sekcje(tresc) or [])
    if klikniete and klikniete != z.nr:
        t = uwaga or slowa_kart.w_jezyku(slowa_kart.Lista(z.en))(JEST)
        client.chat_update(channel=z.m.rozmowa, ts=klikniete, text=t, blocks=slack_krok.sekcje(t) or [])


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(AKCJA_PONOW)
    def jeszcze_raz(ack, body, client):  # noqa: ANN001
        ack()
        (_, osoba, kto), (gdzie, ts, watek) = slack._kto(body), slack._gdzie_karta(body)
        r = ponow_pliki.wyslij(rozmowa, slack._wartosc(body), osoba)
        if r.zapis is None:
            slack._tylko_dla(client, gdzie, kto, watek, r.tekst)
            return
        try:
            _po_wyslaniu(client, r.zapis, ts, r.tekst)
        except Exception as e:  # noqa: BLE001  (plik już jest w wątku)
            log.warning("wiadomość po wysłaniu pliku: %s", type(e).__name__)
