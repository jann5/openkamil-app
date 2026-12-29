"""Przyciski pracy w Slacku bez pisania: następny krok pod odpowiedzią (nastepny_krok.py) oraz „Zrób to najpierw”
i „Zatrzymaj” pod wiadomością o kolejce (kolejka.py).

Przyciski dochodzą do wiadomości, która już jest w wątku (`chat_update`), więc nikt nie dostaje drugiego powiadomienia.
Zakresy i manifest bez zmian: kliknięcia przychodzą każdej aplikacji, która wysłała wiadomość."""

from __future__ import annotations

import json
import logging
import re

from slack_bolt import App
from slack_sdk import WebClient

from openkamil import kolejka, nastepny_krok
from openkamil.kanaly import slack, slack_nadawca, slowa_kart
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

AKCJA_KROK = "krok"  # z numerem na końcu: Slack chce różnych nazw przycisków w jednym rzędzie
AKCJA_NAJPIERW = "najpierw"
AKCJA_NIE_ZACZYNAJ = "nie_zaczynaj"
BLOK_KROKI, BLOK_KOLEJKA = "kroki", "kolejka"
BLOK_CALE_KROKI = "kroki_cale"  # pełna treść kroków, które Slack utnie na przycisku
MIESCI_PRZYCISK = 40  # znaków; dłuższy napis Slack w przeglądarce i na telefonie urywa wielokropkiem
MAX_SEKCJI = 3000  # znaków w jednym bloku (Slack)
MAX_BLOKOW = 8  # dłuższa odpowiedź zostaje bez przycisków: byłyby daleko pod tekstem


def sekcje(tresc: str) -> list[dict] | None:
    """Tekst wiadomości jako bloki o tej samej treści; None, gdy podział zepsułby wygląd (kod, bardzo długi tekst)."""
    czesci: list[str] = []
    reszta = tresc
    while len(reszta) > MAX_SEKCJI:
        gdzie = max(reszta.rfind("\n\n", 1, MAX_SEKCJI), 0) or max(reszta.rfind("\n", 1, MAX_SEKCJI), 0)
        if not gdzie:
            return None
        czesci.append(reszta[:gdzie])
        reszta = reszta[gdzie:].lstrip("\n")
    czesci.append(reszta)
    if len(czesci) > MAX_BLOKOW or (len(czesci) > 1 and any(c.count("```") % 2 for c in czesci)):
        return None
    # `expand`: cały tekst od razu, bez „Zobacz więcej”.
    return [{"type": "section", "text": {"type": "mrkdwn", "text": c}, "expand": True} for c in czesci if c.strip()]


def _guzik(akcja: str, etykieta: str, wartosc: str) -> dict:
    tekst = {"type": "plain_text", "text": etykieta[:75], "emoji": False}
    return {"type": "button", "action_id": akcja, "text": tekst, "value": wartosc}


def _tresc(tekst: str, wzmianka: str | None) -> str:
    """To samo, co wysyła `odpisz`."""
    tekst = slack.na_slacka(tekst)
    return f"<@{wzmianka}> {tekst}" if wzmianka else tekst


def pokaz(
    client: WebClient, m: Miejsce, nr: str, tekst: str, wzmianka: str | None, osoba: str, kroki: list[str]
) -> bool:
    tresc = _tresc(slack_nadawca.do_poprawki(client, m, nr, tekst), wzmianka)
    if (bloki := sekcje(tresc)) is None:
        return False
    guziki = [
        _guzik(f"{AKCJA_KROK}:{i}", k, json.dumps({"o": osoba, "k": k}, ensure_ascii=False))
        for i, k in enumerate(kroki)
    ]
    if dlugie := [k for k in kroki if len(k) > MIESCI_PRZYCISK]:  # człowiek ma widzieć całość, zanim kliknie
        cale = {"type": "plain_text", "text": "\n".join(f"• {k}" for k in dlugie), "emoji": False}
        bloki.append({"type": "context", "block_id": BLOK_CALE_KROKI, "elements": [cale]})
    bloki.append({"type": "actions", "block_id": BLOK_KROKI, "elements": guziki})
    client.chat_update(channel=m.rozmowa, ts=nr, text=tresc, blocks=bloki)
    return True


def schowaj(client: WebClient, m: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:
    tresc = _tresc(slack_nadawca.do_poprawki(client, m, nr, tekst), wzmianka)
    if bloki := sekcje(tresc):
        client.chat_update(channel=m.rozmowa, ts=nr, text=tresc, blocks=bloki)


def _bez(client: WebClient, body: dict, zostaw: list[dict] | None = None) -> None:
    """Kliknięta wiadomość bez rzędu przycisków, z tą samą treścią. `zostaw`: co w jego miejsce."""
    rozmowa, ts, _ = slack._gdzie_karta(body)
    w = body.get("message") or {}
    bloki = [b for b in w.get("blocks") or [] if b.get("type") != "actions" and b.get("block_id") != BLOK_CALE_KROKI]
    if not rozmowa or not ts or not bloki:
        return
    try:
        client.chat_update(channel=rozmowa, ts=ts, text=w.get("text") or "", blocks=[*bloki, *(zostaw or [])])
    except Exception as e:  # noqa: BLE001 (zlecenie już ruszyło; drugi klik i tak niczego nie zdubluje)
        log.warning("przyciski zostały pod wiadomością: %s", type(e).__name__)


# --- kolejka ----------------------------------------------------------------------------------------------------------------
def _przyciski_kolejki(id_: int, najpierw: bool, en: bool) -> dict:
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    guziki = [_guzik(AKCJA_NAJPIERW, j("Zrób to najpierw"), f"{id_}:{int(en)}")] if najpierw else []
    guziki.append(_guzik(AKCJA_NIE_ZACZYNAJ, j("Zatrzymaj"), str(id_)))
    return {"type": "actions", "block_id": BLOK_KOLEJKA, "elements": guziki}


def o_kolejce(client: WebClient, m: Miejsce, tekst: str, id_: int, najpierw: bool, en: bool) -> str | None:
    """Wiadomość „jest w kolejce” z przyciskami."""
    tresc = slack.na_slacka(tekst)
    bloki = [*(sekcje(tresc) or []), _przyciski_kolejki(id_, najpierw, en)]
    r = client.chat_postMessage(channel=m.rozmowa, thread_ts=m.watek, text=tresc, blocks=bloki, **slack.BEZ_PODGLADOW)
    return r.get("ts")


def bez_przyciskow(client: WebClient, m: Miejsce, nr: str, tekst: str) -> None:
    """Zlecenie ruszyło: wiadomość „jest w kolejce” traci przyciski."""
    tresc = slack.na_slacka(tekst)
    client.chat_update(channel=m.rozmowa, ts=nr, text=tresc, blocks=sekcje(tresc) or [])


# --- kliknięcia -------------------------------------------------------------------------------------------------------------
def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(re.compile(rf"^{AKCJA_KROK}:\d$"))
    def krok(ack, body, client):  # noqa: ANN001
        ack()
        zespol, osoba, kto = slack._kto(body)
        gdzie, ts, watek = slack._gdzie_karta(body)
        try:
            v = json.loads(slack._wartosc(body))
            czyje, tekst = str(v["o"]), str(v["k"])
        except (ValueError, KeyError, TypeError):
            return
        m = Miejsce(slack.KANAL, zespol, gdzie, watek or ts)
        r = nastepny_krok.kliknij(rozmowa, m, osoba, czyje, ts, tekst)
        if r.ok or r.zniknij:
            _bez(client, body)
        if r.tekst:
            slack._tylko_dla(client, gdzie, kto, watek, r.tekst)

    @app.action(AKCJA_NAJPIERW)
    def najpierw(ack, body, client):  # noqa: ANN001
        ack()
        id_, (_, _, kto), (gdzie, _, watek) = slack._numer(body), slack._kto(body), slack._gdzie_karta(body)
        if id_ is None:
            return
        r = kolejka.kolejka().najpierw(id_, kto)
        if not r.ok:
            slack._tylko_dla(client, gdzie, kto, watek, r.tekst)
            return
        en = slack._wartosc(body).endswith(":1")
        opis = {"type": "context", "elements": [{"type": "mrkdwn", "text": f"_{r.tekst}_"}]}
        _bez(client, body, [opis, _przyciski_kolejki(id_, False, en)])

    @app.action(AKCJA_NIE_ZACZYNAJ)
    def nie_zaczynaj(ack, body, client):  # noqa: ANN001
        ack()
        id_, (_, _, kto), (gdzie, _, watek) = slack._numer(body), slack._kto(body), slack._gdzie_karta(body)
        if id_ is None:
            return
        r = kolejka.kolejka().zatrzymaj_zlecenie(id_, kto)
        if r.ok or r.koniec:
            _bez(client, body)
        if not r.w_watku:
            slack._tylko_dla(client, gdzie, kto, watek, r.tekst)
