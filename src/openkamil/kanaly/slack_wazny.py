"""Karta „Ważny mail” w Slacku (wazny_mail.py). Zakresy i manifest bez zmian."""

from __future__ import annotations

import logging
import re

from slack_bolt import App
from slack_sdk import WebClient

from openkamil import wazny_mail as wm
from openkamil.kanaly import slack, slowa_kart
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

AKCJA = "wazny_mail"  # po dwukropku: co zrobić
BLOK = "wazny_mail"


def _bloki(m: wm.Mail, wynik: str = "") -> list[dict]:
    """`wynik`: co stoi na karcie po kliknięciu, zamiast przycisków."""
    from openkamil.kanaly.slack_biurko import _czysty, _drobne, _guzik, _sekcja

    j = slowa_kart.w_jezyku(slowa_kart.Lista(m.en))
    gora = _sekcja(f":email: *{j(wm.TYTUL)}*\n*{_czysty(m.od)}*: {_czysty(m.temat)}\n{_czysty(m.zdanie)}")
    if wynik:
        return [gora, _drobne(j(wynik))]
    zapis = m.zapis()
    guziki = [
        _guzik(f"{AKCJA}:{wm.ODPOWIEDZ}", j(wm.PRZYGOTUJ), zapis, style="primary"),
        _guzik(f"{AKCJA}:{wm.POMIN}", j(wm.POMIN_NAPIS), zapis),
    ]
    return [gora, {"type": "actions", "block_id": BLOK, "elements": guziki}, _drobne(j(wm.STOPKA))]


def _tekst(m: wm.Mail) -> str:
    from openkamil.kanaly.slack_biurko import _czysty

    return _czysty(wm.tresc(m))


def pokaz(client: WebClient, rozmowa: str, m: wm.Mail) -> tuple[str, str] | None:
    """(rozmowa, wiadomość). Slack sam otwiera rozmowę, gdy dostał identyfikator osoby, i zwraca prawdziwą."""
    r = client.chat_postMessage(channel=rozmowa, text=_tekst(m), blocks=_bloki(m), **slack.BEZ_PODGLADOW)
    return (str(r.get("channel") or rozmowa), str(r["ts"])) if r.get("ts") else None


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.action(re.compile(rf"^{AKCJA}:({wm.ODPOWIEDZ}|{wm.POMIN})$"))
    def klik(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        zespol, osoba, kto = slack._kto(body)
        gdzie, ts, _ = slack._gdzie_karta(body)
        m = wm.z_przycisku(slack._wartosc(body))
        if m is None or not gdzie or not ts:
            return
        co = str(body["actions"][0]["action_id"]).rpartition(":")[2]
        r = wm.kliknij(rozmowa, Miejsce(slack.KANAL, zespol, gdzie, ts), osoba, m, co)
        if r.ok or r.zniknij:
            try:
                client.chat_update(channel=gdzie, ts=ts, text=_tekst(m), blocks=_bloki(m, r.tekst))
            except Exception as e:  # noqa: BLE001 (decyzja już zapisana; drugi klik niczego nie zdubluje)
                log.warning("karta ważnego maila bez zmiany: %s", type(e).__name__)
        else:
            slack._tylko_dla(client, gdzie, kto, ts, r.tekst, slowa_kart.Lista(m.en))
