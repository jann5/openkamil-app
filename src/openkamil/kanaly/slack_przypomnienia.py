"""Przypomnienie o zadaniach z listy w Slacku: jedna prywatna wiadomość z polami do odhaczenia i przyciskiem, który
wyłącza przypominanie. Komu, kiedy i o czym, wie `przypomnienia_listy.py`; pola rysuje kod żywej tablicy."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from openkamil import przypomnienia_listy as pl
from openkamil.kanaly import slack_tablica, slack_zbieranie
from openkamil.kanaly.slack_format import _ucieknij
from openkamil.kanaly.slack_tablica import NIE_SPRAWDZE  # noqa: F401  (bierze je przypomnienia_listy)
from openkamil.kanaly.slack_zbieranie import _cudze, _do_osoby, _drobne, _klient, _przycisk, _tekst
from openkamil.kanaly.slowa_kart import Lista, Slowa, w_jezyku
from openkamil.przypomnienia_listy import Kartka, Wiadomosc
from openkamil.tablica import Obraz, Pozycja

log = logging.getLogger(__name__)

ODHACZ, CICHO = "kamil_przypomnienie_odhacz", "kamil_przypomnienie_cicho"
POLA, GORA = "kamil_pr", "kamil_pr0"
SEKCJI_Z_OPISEM = 12

KONIEC = "Zatrzymałem stałe zadanie „{}”. Powód: {}. Jeśli mam przypominać dalej, napisz mi, o czym i komu."
POWODY = {
    "lista": "tej listy już nie ma",
    "zakres": "ta lista nie jest już dostępna tam, gdzie była, gdy dawano zgodę",
    "kolumny": "na liście nie ma już kolumny z terminem, osobą albo odhaczaniem",
    "osoby": "nie została żadna osoba, której miałem przypominać",
}
CISZA = "{} nie chce już dostawać wiadomości ze stałego zadania „{}”. Pozostałym przypominam dalej."


# --- wygląd -------------------------------------------------------------------------------------------------------
def _gora(w: Kartka) -> str:
    return f"{GORA}:{w.id}:{w.dzien}"


def _dopowiedz(w: Kartka, o: Obraz, pozycje: list[Pozycja], j: Slowa) -> list[dict]:
    """Pole wyboru mieści 75 znaków i nie ma w nim linków, więc dłuższe zadania są pod spodem w całości."""
    ile = slack_tablica.NAPIS
    dlugie = [
        p
        for p in pozycje
        if slack_tablica._linki(w, o, p)  # type: ignore[arg-type]
        or len(slack_tablica._nazwa(w, p, j)) > ile  # type: ignore[arg-type]
        or len(" · ".join(slack_tablica._przy_niej(w, o, p, j))) > ile  # type: ignore[arg-type]
    ]
    if not dlugie:
        return []
    linie = [slack_tablica._linia(w, o, p, j) for p in dlugie]  # type: ignore[arg-type]
    return [_tekst(f"*{j('W całości')}*"), *slack_tablica._sekcje(linie)[:SEKCJI_Z_OPISEM]]


def bloki(w: Kartka, o: Obraz, uwagi: list[list[str]]) -> list[dict]:
    j = w_jezyku(Lista(w.en))
    lista = _ucieknij(_cudze(o.lista))
    wynik = [_tekst(f"*{j('Zadania z listy „{}”', lista)}*") | {"block_id": _gora(w)}]
    widac: list[Pozycja] = []

    def pola(pozycje: list[Pozycja]) -> list[dict]:
        widac.extend(pozycje)
        return slack_tablica._pola(w, o, pozycje, j, ODHACZ, POLA)  # type: ignore[arg-type]

    for nazwa, ile, pozycje in o.grupy(pl.W_WIADOMOSCI):
        wynik += [_tekst(f"*{j(nazwa)}* ({ile})"), *pola(pozycje)]
    if o.pozycje and not o.otwarte:
        wynik.append(_tekst(j(slack_tablica.WSZYSTKO)))
    if o.zrobione:
        wynik += [_tekst(f"*{j('Zrobione')}* ({len(o.zrobione)})"), *pola(o.zrobione[: pl.W_WIADOMOSCI])]
    if len(o.otwarte) > pl.W_WIADOMOSCI:
        wynik.append(_drobne(j("Tu widać {} najpilniejszych z {}.", pl.W_WIADOMOSCI, len(o.otwarte))))
    wynik += _dopowiedz(w, o, widac, j)
    wynik += [_tekst(j(zdanie, _ucieknij(_cudze(co))) if co else j(zdanie)) for zdanie, co in uwagi]
    if w.cudze:
        wynik.append(_drobne(j("Są tu też zadania, przy których nie ma osoby, do której piszę.")))
    if w.sobie:
        stopka = j("Przypominam na Twoją prośbę. Odhaczenie zmienia listę.")
    else:
        stopka = j("Przypominam na prośbę {}. Odhaczenie zmienia listę.", f"<@{w.kto.split(':', 2)[-1]}>")
    wynik.append(_drobne(f"{stopka} {j('Przypomnienia dla Ciebie są wyłączone.')}" if w.cisza else stopka))
    napis = j("Przypominaj znowu" if w.cisza else "Nie przypominaj")
    wynik.append({"type": "actions", "elements": [_przycisk(CICHO, f"{w.id}:{w.start}", napis)]})
    return wynik


def _tresc(w: Kartka, o: Obraz, uwagi: list[list[str]]) -> dict:
    j = w_jezyku(Lista(w.en))
    tekst = j("Zadania z listy „{}”: {}", _ucieknij(_cudze(o.lista)), len(o.otwarte))
    return {"text": tekst, "blocks": bloki(w, o, uwagi)}


# --- wysyłanie ----------------------------------------------------------------------------------------------------
def konto(zespol: str, osoba: str) -> str:
    """Dlaczego do tej osoby nie wolno pisać; puste: wolno. Brak odpowiedzi Slacka to wyjątek, a nie zgoda."""
    from openkamil.kanaly.zewnetrzne import _z_zespolu

    u = _do_osoby(lambda: _klient(zespol).users_info(user=osoba)).get("user") or {}
    if u.get("is_bot") or osoba == "USLACKBOT":
        return slack_zbieranie._NIE_DO_OSOBY["cannot_dm_bot"]
    if u.get("deleted"):
        return slack_zbieranie._NIE_DO_OSOBY["user_disabled"]
    return "" if _z_zespolu(u, zespol) else "to osoba spoza firmy"


def w_rozmowie(dostep: tuple[str, str], osoba: str) -> str:
    """Lista zamkniętej rozmowy jest tylko dla osób, które w niej są."""
    from slack_sdk.errors import SlackApiError

    from openkamil.kanaly.slack_szukaj import _czlonek

    zakres, klucz = dostep
    _, zespol, rozmowa = (*klucz.split(":", 2), "", "")[:3]
    if zakres != "rozmowa" or rozmowa.startswith("D"):
        return ""
    nie = "nie ma jej w rozmowie, do której należy lista"
    try:
        return "" if _czlonek(_klient(zespol), rozmowa, osoba) else nie
    except SlackApiError as e:
        if slack_zbieranie._kod(e) in ("channel_not_found", "not_in_channel", "is_archived"):
            return nie
        raise


def poznaj(zespol: str, osoba: str, en: bool) -> tuple[str, str | None, bool]:
    """(rozmowa prywatna, strefa czasowa, czy pisać po angielsku)"""
    return slack_zbieranie.poznaj(SimpleNamespace(zespol=zespol, en=en), SimpleNamespace(osoba=osoba))  # type: ignore[arg-type]


def wyslij(w: Kartka, o: Obraz, uwagi: list[list[str]]) -> str:
    from openkamil.kanaly.slack import BEZ_PODGLADOW

    pola = {"channel": w.rozmowa, **_tresc(w, o, uwagi), **BEZ_PODGLADOW}
    return str(_do_osoby(lambda: _klient(w.zespol).chat_postMessage(**pola))["ts"])


def popraw(w: Kartka, o: Obraz, uwagi: list[list[str]], ts: str) -> None:
    _klient(w.zespol).chat_update(channel=w.rozmowa, ts=ts, **_tresc(w, o, uwagi))


def znajdz(w: Kartka, od: datetime) -> str | None:
    return slack_zbieranie.znajdz(w, w.rozmowa, _gora(w), od)  # type: ignore[arg-type]


def _powiedz(zespol: str, osoba: str, tekst: str) -> None:
    from openkamil.kanaly.slack import rozmowa_prywatna

    client = _klient(zespol)
    _do_osoby(lambda: client.chat_postMessage(channel=rozmowa_prywatna(client, osoba), text=tekst))


def powiedz_koniec(zespol: str, osoba: str, nazwa: str, powod: str, jezyk: dict, en: bool) -> None:
    j = w_jezyku(Lista(bool(jezyk.get(osoba, en))))
    _powiedz(zespol, osoba, j(KONIEC, _ucieknij(_cudze(nazwa)), j(POWODY[powod])))


def powiedz_cisza(zespol: str, osoba: str, nazwa: str, kto: str, en: bool) -> None:
    try:
        _powiedz(zespol, osoba, w_jezyku(Lista(en))(CISZA, _ucieknij(kto), _ucieknij(_cudze(nazwa))))
    except Exception:  # noqa: BLE001  (przypominanie i tak jest wyłączone)
        log.warning("przypomnienia: %s nie dowie się o wyłączeniu", osoba, exc_info=True)


# --- kliknięcia ---------------------------------------------------------------------------------------------------
def _wiadomosc(body: dict, gdzie: str, ts: str) -> Wiadomosc:
    znaczniki = [str(b.get("block_id") or "") for b in (body.get("message") or {}).get("blocks") or []]
    numery = [nr for x in znaczniki if (z := slack_tablica._ze_znacznika(x, POLA)) for nr in z[2]]
    dzien = next((x.rsplit(":", 1)[1] for x in znaczniki if x.startswith(f"{GORA}:")), "")
    return Wiadomosc(gdzie, ts, dzien, tuple(numery))


def odhacz(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla

    zespol, osoba, kto = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    a = (body.get("actions") or [{}])[0]
    z = slack_tablica._ze_znacznika(blok := str(a.get("block_id") or ""), POLA)
    if z is None or not gdzie.startswith("D"):  # wiadomość przekazana na kanał to tylko odbitka
        _tylko_dla(client, gdzie, kto, watek, pl.NIEAKTUALNE)
        return
    wybrane = frozenset(int(x["value"]) for x in a.get("selected_options") or [] if str(x.get("value")).isdigit())
    w, kiedy = _wiadomosc(body, gdzie, ts), float(a.get("action_ts") or 0)
    if zdanie := pl.klik(z[0], z[1], zespol, osoba, blok, z[2], wybrane, kiedy, w):
        _tylko_dla(client, gdzie, kto, watek, zdanie)


def cicho(body: dict, client: Any) -> None:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, _wartosc

    zespol, osoba, kto = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    m = re.fullmatch(r"(\d+):(\d+)", _wartosc(body))
    zdanie = pl.NIEAKTUALNE
    if m is not None and gdzie.startswith("D"):
        zdanie = pl.przelacz(int(m[1]), int(m[2]), zespol, osoba, _wiadomosc(body, gdzie, ts))
    _tylko_dla(client, gdzie, kto, watek, zdanie)


def zarejestruj(app: Any) -> None:
    @app.action(ODHACZ)
    def _odhacz(ack, body, client):  # noqa: ANN001, ANN202  (Slack Bolt podaje argumenty po nazwach)
        ack()
        odhacz(body, client)

    @app.action(CICHO)
    def _cicho(ack, body, client):  # noqa: ANN001, ANN202
        ack()
        cicho(body, client)
