"""Czy kanał Slacka, na który Kamil ma pisać, naprawdę jest: istnieje, Kamil na nim jest i ta osoba może o nim wiedzieć.

Zgoda na wpisy i stałe zadanie sprawdzają to, zanim coś zapiszą (kanal_zadania.py), a szkic wpisu, zanim powstanie karta
(slack_wpis.sprawdz_kanal). Nazwy kanału zamkniętego, na którym tej osoby nie ma, nie zdradzamy: ani na liście
podobnych, ani tym, że taki kanał jest."""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

from openkamil.kanaly import slack_wpis

if TYPE_CHECKING:
    from slack_sdk import WebClient

log = logging.getLogger(__name__)

JEST, BRAK, BEZ_KAMILA, NIE_WIADOMO = "jest", "brak", "bez_kamila", "nie_wiadomo"
SWIEZE_S = 5  # „nie ma” z listy starszej niż tyle sprawdzamy jeszcze raz: ktoś mógł właśnie dodać Kamila
MAX_PODOBNYCH = 5
PROG_PODOBIENSTWA = 0.6

_wspolne: dict[tuple[int, str], tuple[float, frozenset[str]]] = {}  # (klient, osoba) -> kanały wspólne z Kamilem
_goscie: dict[tuple[int, str], bool] = {}


@dataclass(frozen=True)
class Stan:
    co: str
    cel: slack_wpis.Cel
    kanaly: tuple[dict, ...] = ()  # te, które ta osoba widzi: tylko z nich wolno coś podpowiedzieć


# --- co widzi osoba ---------------------------------------------------------------------------------------------------
def _wspolne_z(client: WebClient, osoba: str, wazne_s: int = slack_wpis.KANALY_WAZNE_S) -> frozenset[str] | None:
    """Kanały, na których są i ta osoba, i Kamil. None: Slack tego nie powie, więc nie zgadujemy."""
    teraz, klucz = time.monotonic(), (id(client), osoba)
    if not osoba:
        return None
    if (z := _wspolne.get(klucz)) and teraz - z[0] < wazne_s:
        return z[1]
    wynik, kursor = set(), None
    try:
        for _ in range(10):
            r = client.users_conversations(
                user=osoba, types="public_channel,private_channel", exclude_archived=True, limit=1000, cursor=kursor
            )
            wynik |= {k["id"] for k in r.get("channels") or [] if k.get("id")}
            kursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not kursor:
                break
    except Exception:  # noqa: BLE001  (bez tej wiedzy nie podamy nazw zamkniętych kanałów)
        log.warning("wspólne kanały z osobą w Slacku", exc_info=True)
        return None
    _wspolne[klucz] = (teraz, frozenset(wynik))
    return _wspolne[klucz][1]


def _gosc(client: WebClient, osoba: str) -> bool:
    """Gość widzi w Slacku tylko kanały, na które go dodano, także spośród publicznych."""
    klucz = (id(client), osoba)
    if osoba and klucz not in _goscie:
        try:
            u = client.users_info(user=osoba).get("user") or {}
        except Exception:  # noqa: BLE001
            log.warning("rodzaj konta w Slacku", exc_info=True)
            return False
        _goscie[klucz] = any(u.get(k) for k in ("is_restricted", "is_ultra_restricted", "is_stranger"))
    return _goscie.get(klucz, False)


def widoczne(client: WebClient, osoba: str, kanaly: list[dict]) -> list[dict]:
    """Kanały, o których wolno tej osobie powiedzieć: publiczne i zamknięte, na których sama jest."""
    gosc = _gosc(client, osoba)
    if not gosc and not any(k.get("is_private") for k in kanaly):
        return kanaly
    jej = _wspolne_z(client, osoba) or frozenset()
    return [k for k in kanaly if k["id"] in jej or not (gosc or k.get("is_private"))]


# --- podobne nazwy ----------------------------------------------------------------------------------------------------
def _slowa(nazwa: str) -> list[str]:
    t = unicodedata.normalize("NFKD", nazwa.casefold().replace("ł", "l"))
    return [s for s in re.split(r"[\W_]+", "".join(z for z in t if not unicodedata.combining(z))) if s]


def _podobienstwo(a: str, b: str) -> float:
    x, y = _slowa(a), _slowa(b)
    if not x or not y:
        return 0.0
    wspolne = any(len(s) >= 3 and (s.startswith(t) or t.startswith(s)) for s in x for t in y if len(t) >= 3)
    return SequenceMatcher(None, "".join(x), "".join(y)).ratio() + (0.5 if wspolne else 0.0)


def podobne(nazwa: str, kanaly: list[dict] | tuple[dict, ...]) -> list[dict]:
    """Kanały o nazwie bliskiej podanej, od najbliższej; przy remisie najpierw te, na których Kamil już jest."""
    ocenione = [(_podobienstwo(nazwa, k["name"]), bool(k.get("is_member")), k["name"], k) for k in kanaly]
    dobre = sorted((o for o in ocenione if o[0] >= PROG_PODOBIENSTWA), key=lambda o: (-o[0], not o[1], o[2]))
    return [o[3] for o in dobre[:MAX_PODOBNYCH]]


def _wypisz(kanaly: list[dict]) -> str:
    return ", ".join(f"#{k['name']}" + ("" if k.get("is_member") else " (bez Kamila)") for k in kanaly)


def podpowiedz(nazwa: str, kanaly: list[dict] | tuple[dict, ...]) -> str:
    """Zdania dla modelu: kanały o podobnej nazwie, a po nich pozostałe, najpierw te z Kamilem."""
    blisko = podobne(nazwa, kanaly)
    reszta = sorted((k for k in kanaly if k not in blisko), key=lambda k: (not k.get("is_member"), k["name"]))
    pokaz = reszta[: slack_wpis.MAX_KANALOW_W_WYNIKU]
    ile = len(reszta) - len(pokaz)
    t = f"Podobna nazwa: {_wypisz(blisko)}. " if blisko else ""
    if not pokaz:
        return t.strip() or "Innych kanałów, które ta osoba widzi, nie ma."
    return (
        f"{t}{'Inne kanały' if blisko else 'Kanały, które są'}: {_wypisz(pokaz)}{f' i jeszcze {ile}' if ile else ''}."
    )


# --- stan jednego kanału ----------------------------------------------------------------------------------------------
def _na_liscie(c: slack_wpis.Cel, kanaly: list[dict]) -> dict | None:
    if slack_wpis._ID.match(c.adres):
        return next((k for k in kanaly if k["id"] == c.adres), None)
    return next((k for k in kanaly if k["name"] == c.adres.lstrip("#")), None)


def stan(client: WebClient | None, osoba: str, c: slack_wpis.Cel) -> Stan:
    """Czy na ten kanał Kamil będzie mógł pisać. NIE_WIADOMO: Slacka nie da się o to zapytać."""
    if client is None:
        return Stan(NIE_WIADOMO, c)
    kanaly = slack_wpis._kanaly(client)
    k = _na_liscie(c, kanaly) if kanaly is not None else None
    if kanaly is not None and not (k and k.get("is_member")) and slack_wpis.wiek_listy(client) > SWIEZE_S:
        kanaly = slack_wpis._kanaly(client, swieze=True) or kanaly
        k = _na_liscie(c, kanaly)
    if k is None:
        return _spoza_listy(client, osoba, c, kanaly)
    if k.get("is_private"):
        _wspolne_z(client, osoba, SWIEZE_S)  # tę osobę też ktoś mógł dodać przed chwilą
    znane = tuple(widoczne(client, osoba, kanaly))
    if k not in znane:
        # Nazwy z numeru nie zdradzamy; podaną przez osobę powtarzamy tak, jak ją napisała.
        etykieta = f"kanał {k['id']}" if slack_wpis._ID.match(c.adres) else c.etykieta
        if k.get("is_private") and _wspolne_z(client, osoba) is None:
            return Stan(NIE_WIADOMO, slack_wpis.Cel(k["id"], etykieta), znane)
        return Stan(BRAK, slack_wpis.Cel(c.adres, etykieta), znane)
    return Stan(JEST if k.get("is_member") else BEZ_KAMILA, slack_wpis._kanal(k["id"]), znane)


def _spoza_listy(client: WebClient, osoba: str, c: slack_wpis.Cel, kanaly: list[dict] | None) -> Stan:
    znane = tuple(widoczne(client, osoba, kanaly)) if kanaly else ()
    if slack_wpis._ID.match(c.adres):  # numer z wiadomości: Slack powie wprost, czy Kamil tam jest
        kod = slack_wpis.odmowa_kanalu(client, c.adres)
        if kod in ("not_in_channel", "channel_not_found"):
            return Stan(BEZ_KAMILA, c, znane)
        return Stan(JEST if kod is None else NIE_WIADOMO, slack_wpis._kanal(c.adres), znane)
    if kanaly is None or slack_wpis.lista_niepelna(client):  # może być zamknięty, a tych Slack nam nie pokazuje
        return Stan(NIE_WIADOMO, c, znane)
    return Stan(BRAK, c, znane)
