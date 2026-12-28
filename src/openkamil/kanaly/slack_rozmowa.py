"""Rozmowa prywatna w Slacku pod jej prawdziwym numerem (D…), także gdy znamy tylko numer osoby (U…).

Numer osoby przyjmuje samo `chat.postMessage`. Pliki, edycja, usuwanie, reakcje i czytanie wątku chcą numeru rozmowy, a
otworzyć ją wolno tylko z im:write, którego Kamil zwykle nie ma. Numer poznajemy więc z odpowiedzi na pierwszą wiadomość
albo z tego, co ta osoba sama do Kamila napisała, i pamiętamy go dla tego Kamila w tym Slacku (tabela `meta`)."""

from __future__ import annotations

import logging
import re
from typing import Any

from slack_sdk.errors import SlackApiError
from sqlalchemy import select

from openkamil import przeczytane
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZdarzenieRozmowy
from openkamil.kanaly import slack_nadawca

log = logging.getLogger(__name__)

KLUCZ = "slack_dm:{}:{}"  # numer Kamila w tym Slacku i numer osoby: po podłączeniu innej aplikacji rozmowa jest nowa
_OSOBA = re.compile(r"[UW][A-Z0-9]+")
_PRYWATNA = re.compile(r"D[A-Z0-9]+")


def to_osoba(rozmowa: Any) -> bool:
    return isinstance(rozmowa, str) and _OSOBA.fullmatch(rozmowa) is not None


def prywatna(rozmowa: str) -> bool:
    """Rozmowa jednej osoby z Kamilem: pod swoim numerem albo pod numerem tej osoby. Kanały i grupy to C… i G…."""
    return rozmowa.startswith("D") or to_osoba(rozmowa)


def _klucz(client: Any, osoba: str) -> str | None:
    ja = slack_nadawca._kim(client).osoba
    return KLUCZ.format(ja, osoba) if to_osoba(ja) else None


def _zapisany(client: Any, osoba: str) -> str:
    try:
        if (k := _klucz(client, osoba)) is None:
            return ""
        with sesja() as s:
            w = s.get(Meta, k)
            return w.wartosc if w is not None and _PRYWATNA.fullmatch(w.wartosc) else ""
    except Exception:  # noqa: BLE001  (bez zapisu poznamy numer jeszcze raz)
        log.warning("numer rozmowy prywatnej: odczyt", exc_info=True)
        return ""


def _zapisz(client: Any, osoba: str, numer: str) -> None:
    przeczytane.prywatna_z(numer, osoba)
    try:
        if (k := _klucz(client, osoba)) is not None and _zapisany(client, osoba) != numer:
            with sesja() as s:
                s.merge(Meta(klucz=k, wartosc=numer))
    except Exception:  # noqa: BLE001  (wiadomość już wyszła)
        log.warning("numer rozmowy prywatnej: zapis", exc_info=True)


def zapisany(client: Any, rozmowa: str) -> str:
    """Numer rozmowy, jeśli już go znamy, bez pytania Slacka. W innym razie to, co przyszło."""
    return (to_osoba(rozmowa) and _zapisany(client, rozmowa)) or rozmowa


def poznaj(client: Any, rozmowa: str, odpowiedz: Any) -> None:
    """Po wysłaniu na numer osoby Slack mówi, w której rozmowie stoi wiadomość."""
    if not to_osoba(rozmowa):
        return
    numer = odpowiedz.get("channel") if hasattr(odpowiedz, "get") else None
    if isinstance(numer, str) and _PRYWATNA.fullmatch(numer):
        _zapisz(client, rozmowa, numer)


def _z_dziennika(client: Any, osoba: str) -> str:
    """Rozmowa, w której ta osoba pisała do Kamila. Mogła to być inna aplikacja Kamila, więc Slack ją potwierdza."""
    z = ZdarzenieRozmowy
    try:
        with sesja() as s:
            q = select(z.rozmowa).where(z.kanal == "slack", z.autor == osoba, z.rozmowa.like("D%"))
            numer = s.scalar(q.order_by(z.id.desc()).limit(1))
        if not numer or not _PRYWATNA.fullmatch(numer):
            return ""
        client.conversations_history(channel=numer, limit=1)
    except Exception as e:  # noqa: BLE001  (nie wiadomo, czy to ta rozmowa)
        log.info("rozmowa prywatna z dziennika: %s", type(e).__name__)
        return ""
    return numer


def rozmowa_prywatna(client: Any, osoba: str) -> str:
    """Dokąd napisać prywatnie do tej osoby: numer rozmowy, a gdy nie da się go jeszcze poznać, numer osoby (pierwsza
    wiadomość i tak dojdzie do tej samej rozmowy)."""
    if numer := _zapisany(client, osoba):
        return numer
    try:
        numer = str((client.conversations_open(users=osoba).get("channel") or {}).get("id") or "")
    except SlackApiError as e:
        if e.response.get("error") != "missing_scope":
            raise
        numer = ""
    if numer := numer or _z_dziennika(client, osoba):
        _zapisz(client, osoba, numer)
    return numer or osoba


def numer(client: Any, rozmowa: str) -> str:
    """Numer rozmowy do każdej metody Slacka. Kanał i znana rozmowa wracają bez zmian i bez pytania Slacka."""
    if not to_osoba(rozmowa):
        return rozmowa
    try:
        return rozmowa_prywatna(client, rozmowa)
    except Exception as e:  # noqa: BLE001  (właściwa metoda powie, co jest nie tak)
        log.info("numer rozmowy prywatnej: %s", type(e).__name__)
        return rozmowa


def jej(client: Any, rozmowa: str, osoba: str) -> bool | None:
    """Czy ta rozmowa prywatna (D…) jest rozmową tej osoby. None: nie udało się ustalić, z kim jest."""
    if _zapisany(client, osoba) == rozmowa:
        return True
    z = ZdarzenieRozmowy
    try:
        with sesja() as s:
            q = select(z.autor).where(z.kanal == "slack", z.rozmowa == rozmowa, z.od_kamila.is_(False))
            pisza = {a for a in s.scalars(q.distinct()) if to_osoba(a)}
        if not pisza:  # dziennik wygasa, więc odpowiada Slack
            wiad = client.conversations_history(channel=rozmowa, oldest="0", limit=200).get("messages") or []
            pisza = {m["user"] for m in wiad if m.get("user") and not m.get("bot_id")}
        pisza.discard(slack_nadawca._kim(client).osoba)
        return osoba in pisza if pisza else None
    except Exception as e:  # noqa: BLE001  (nie wiadomo, czyja)
        log.info("czyja rozmowa prywatna: %s", type(e).__name__)
        return None


# Metody, które chcą numeru rozmowy. Przez nie idzie wszystko, co Kamil robi w miejscu zapisanym jako numer osoby.
_NA_ROZMOWIE = frozenset(
    """chat_postMessage chat_postEphemeral chat_update chat_delete chat_getPermalink reactions_add reactions_remove
    conversations_replies conversations_history conversations_info conversations_members files_upload_v2""".split()
)


class Klient:
    """Klient Slacka, dla którego numer osoby i numer jej rozmowy z Kamilem to to samo miejsce. Reszta bez zmian."""

    def __init__(self, client: Any):
        self._client = client

    def __getattr__(self, nazwa: str) -> Any:
        metoda = getattr(self._client, nazwa)
        if nazwa not in _NA_ROZMOWIE:
            return metoda

        def wywolaj(*args: Any, **pola: Any) -> Any:
            rozmowa = pola.get("channel")
            if not to_osoba(rozmowa):
                return metoda(*args, **pola)
            r = metoda(*args, **{**pola, "channel": numer(self._client, rozmowa)})
            if nazwa == "chat_postMessage":
                poznaj(self._client, rozmowa, r)
            return r

        return wywolaj
