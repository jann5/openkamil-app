"""Trzy zadania na jedno kliknięcie w Slacku: na powitanie i po opisie pracy (pierwsze_zadanie.py).

Każde zadanie to osobny wiersz z przyciskiem „Zrób to”. Kliknięte traci przycisk, reszta zostaje: można zlecić wszystkie.
Zakresy i manifest bez zmian."""

from __future__ import annotations

import json
import logging
import re

from slack_bolt import App
from slack_sdk import WebClient

from openkamil import pierwsze_zadanie as pz
from openkamil.kanaly import slack, slowa_kart
from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

AKCJA = "pierwsze_zadanie"  # z numerem na końcu
BLOK = "pierwsze_zadanie:"


def _tekst(z: pz.Zadanie) -> str:
    from openkamil.kanaly.slack_biurko import _czysty

    return f"*{_czysty(z.nazwa)}*\n{_czysty(z.wynik)}"


def pokaz(
    client: WebClient,
    rozmowa: str,
    watek: str | None,
    osoba: str,
    zadania: tuple[pz.Zadanie, ...],
    en: bool,
    powitanie: bool = False,
) -> str | None:
    from openkamil.kanaly.slack_biurko import _drobne, _guzik, _sekcja

    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    wstep = pz.wstep(f"<@{osoba}>", en) if powitanie else j(pz.WSTEP)
    bloki = [_sekcja(wstep)]
    for i, z in enumerate(zadania):
        wartosc = json.dumps({"o": osoba, "n": z.nazwa, "p": z.polecenie, "e": int(en)}, ensure_ascii=False)
        bloki.append({**_sekcja(_tekst(z), _guzik(f"{AKCJA}:{i}", j(pz.ZROB), wartosc)), "block_id": f"{BLOK}{i}"})
    bloki.append(_drobne(j(pz.STOPKA_POWITANIA if powitanie else pz.STOPKA)))
    # Sam tekst widać w powiadomieniu i u czytnika ekranu.
    tekst = "\n".join([wstep, *(f"• {_tekst(z).replace(chr(10), ': ')}" for z in zadania)])
    pola = {"thread_ts": watek} if watek else {}
    r = client.chat_postMessage(channel=rozmowa, text=tekst, blocks=bloki, **pola, **slack.BEZ_PODGLADOW)
    return r.get("ts")


def _bez(client: WebClient, body: dict, zlecone: tuple[int, ...] | None, en: bool) -> None:
    """Zlecone zadania tracą przycisk; `zlecone` None: tracą go wszystkie, bo propozycje są nieaktualne."""
    rozmowa, ts, _ = slack._gdzie_karta(body)
    w = body.get("message") or {}
    if not rozmowa or not ts or not w.get("blocks"):
        return
    bloki = []
    for b in w["blocks"]:
        nr = str(b.get("block_id") or "").removeprefix(BLOK)
        if b.get("accessory") and nr.isdigit() and (zlecone is None or int(nr) in zlecone):
            b = {k: v for k, v in b.items() if k != "accessory"}
            if zlecone is not None:
                dopisek = slowa_kart.w_jezyku(slowa_kart.Lista(en))(pz.ZLECONE)
                b["text"] = {**b["text"], "text": f"{b['text']['text']}\n:white_check_mark: _{dopisek}_"}
        bloki.append(b)
    try:
        client.chat_update(channel=rozmowa, ts=ts, text=w.get("text") or "", blocks=bloki)
    except Exception as e:  # noqa: BLE001 (zlecenie już ruszyło; drugi klik i tak niczego nie zdubluje)
        log.warning("przycisk zadania został: %s", type(e).__name__)


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(re.compile(rf"^{AKCJA}:\d$"))
    def zrob(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        zespol, osoba, kto = slack._kto(body)
        gdzie, _, watek = slack._gdzie_karta(body)
        try:
            v = json.loads(slack._wartosc(body))
            nr = int(str(body["actions"][0]["action_id"]).rpartition(":")[2])
            czyje, z, en = str(v["o"]), pz.Zadanie(str(v["n"]), "", str(v["p"])), bool(v.get("e"))
        except (ValueError, KeyError, TypeError, IndexError):
            return
        r = pz.kliknij(rozmowa, zespol, gdzie, osoba, czyje, nr, z, en)
        if r.zlecone or r.zniknij:
            _bez(client, body, None if r.zniknij else r.zlecone, en)
        if r.tekst:
            slack._tylko_dla(client, gdzie, kto, watek, r.tekst, slowa_kart.Lista(en))
