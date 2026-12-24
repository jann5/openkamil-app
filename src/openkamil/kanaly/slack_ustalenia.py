"""Cała rozmowa ze Slacka (wątek albo kanał z wybranego okresu) do ustaleń: `ustalenia.Rozmowa`.

rozmowa_szukaj pokazuje trafienia i skróty; tu potrzebna jest całość, razem z odpowiedziami w wątkach, bo zdanie „to
jednak w środę” potrafi zmienić ustalenie z góry. Czyta się tylko to, do czego osoba ma dostęp (slack_szukaj.gdzie).
Czego nie udało się przeczytać, stoi w uwagach: Kamil nie udaje, że zna całość."""

from __future__ import annotations

import html
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from slack_sdk.errors import SlackApiError

from openkamil.kanaly import slack_nadawca, slack_szukaj, slack_wpis
from openkamil.pamiec import BladPamieci
from openkamil.ustalenia import Rozmowa, Wiadomosc

log = logging.getLogger(__name__)

STRONY_KANALU = 10  # po 200 wiadomości
STRONY_WATKU = 5
STRONY_WCZESNIEJ = 3
MAX_WATKOW = 60
WCZESNIEJ = timedelta(days=14)  # wątek zaczęty przed okresem, a dokończony w nim
CZEKAJ_S = 30  # Slack prosi o przerwę: tyle najdłużej czekamy naraz
MAX_CZEKANIA = 3
_ADRES = re.compile(r"<((?:https?|mailto|tel):[^|>]+)(?:\|([^>]*))?>")
_WOLANIE = re.compile(r"<!(channel|here|everyone)(?:\|[^>]*)?>")
_GRUPA = re.compile(r"<!(?:subteam|date)\^[^|>]*(?:\|([^>]*))?>")


@dataclass
class Okres:
    od: datetime
    do: datetime
    opis: str


class _Odczyt:
    """Strony ze Slacka: przerwa, o którą prosi Slack, nie kończy pracy, a błąd w połowie nie gubi tego, co już jest."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.czekania = 0

    def _strona(self, metoda: str, **pola: Any) -> Any:
        while True:
            try:
                return getattr(self.client, metoda)(**{k: v for k, v in pola.items() if v is not None})
            except SlackApiError as e:
                if slack_szukaj._kod(e) != "ratelimited" or self.czekania >= MAX_CZEKANIA:
                    raise
                naglowki = getattr(e.response, "headers", None) or {}
                ile = int(naglowki.get("Retry-After") or naglowki.get("retry-after") or 5)
                if ile > CZEKAJ_S:
                    raise
                self.czekania += 1
                time.sleep(ile)

    def strony(self, metoda: str, ile: int, **pola: Any) -> tuple[list[dict], bool]:
        """(wiadomości, czy to wszystkie). Błąd na pierwszej stronie idzie dalej, na następnej: mamy część."""
        wynik: list[dict] = []
        kursor = None
        for nr in range(ile):
            try:
                r = self._strona(metoda, limit=200, cursor=kursor, **pola)
            except Exception:
                if nr == 0:
                    raise
                log.warning("dalsza część rozmowy w Slacku", exc_info=True)
                return wynik, False
            wynik += slack_nadawca.z_autorem(self.client, r.get("messages") or [])
            kursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not kursor:
                return wynik, True
        return wynik, False


def kanal_z_nazwy(client: Any, kanal: str) -> str:
    """„#marketing” → „C0123…”. Inne zapisy (<#C…|nazwa>, numer) zostają, sprawdzi je slack_szukaj.gdzie."""
    if not (m := slack_wpis._NAZWA.match(kanal.strip().lower())) or slack_wpis._ID.match(kanal.strip()):
        return kanal
    znane = slack_wpis._kanaly(client)
    k = next((k for k in znane or [] if k["name"] == m.group(1)), None)
    if k is None:
        raise BladPamieci(
            f"nie widzę w tym Slacku kanału #{m.group(1)}. Sprawdź nazwę albo poproś osobę, żeby oznaczyła kanał w "
            "wiadomości i dodała na niego Kamila (/invite @Kamil)"
        )
    return k["id"]


def _imiona(client: Any, wiad: list[dict], kamil: str | None) -> dict[str, str]:
    """Imię każdego autora. Dwie osoby o tym samym imieniu dostają pełne nazwiska, żeby zadanie nie trafiło do złej."""
    ludzie = {o["id"]: slack_wpis._imiona(o) for o in slack_wpis._lista_ludzi(client) or []}
    for id_, imiona in ludzie.items():
        if imiona:
            slack_wpis._osoby.setdefault(id_, imiona[0])
    wynik: dict[str, str] = {}
    for m in wiad:
        id_ = m.get("user") or m.get("bot_id") or ""
        if id_ in wynik:
            continue
        if id_ == kamil:
            wynik[id_] = "Kamil"
        elif m.get("user") and m.get("subtype") != "bot_message":
            slack_wpis._nazwa_osoby(client, id_)
            wynik[id_] = slack_wpis._osoby.get(id_) or f"osoba {id_}"
        else:
            wynik[id_] = m.get("username") or (m.get("bot_profile") or {}).get("name") or "automat"
    ile: dict[str, int] = {}
    for imie in wynik.values():
        ile[imie] = ile.get(imie, 0) + 1
    for id_, imie in wynik.items():
        if ile[imie] > 1:
            inne = [n for n in ludzie.get(id_, []) if n != imie]
            wynik[id_] = f"{imie} ({inne[0] if inne else id_})"
    return wynik


def _tekst(zespol: str, m: dict) -> str:
    t = _ADRES.sub(lambda x: x.group(2) or x.group(1).removeprefix("mailto:").removeprefix("tel:"), m.get("text") or "")
    t = _GRUPA.sub(lambda x: x.group(1) or "", _WOLANIE.sub(r"@\1", t))
    t = html.unescape(slack_wpis.czytelny(f"slack:{zespol}:x", t))
    nazwy = [n for f in m.get("files") or [] if (n := f.get("name") or f.get("title"))]
    return (t + (f" [pliki: {', '.join(nazwy)}]" if nazwy else "")).strip()


def _liczy_sie(m: dict) -> bool:
    from openkamil.kanaly.slack import _NOWA

    return bool(m.get("ts")) and (m.get("subtype") in _NOWA or m.get("subtype") == "bot_message")


def _zloz(client: Any, zespol: str, kanal: str, kim: slack_szukaj.Kim, wiad: list[dict]) -> list[Wiadomosc]:
    rozne = {m["ts"]: m for m in reversed(wiad) if _liczy_sie(m)}
    # Wątek stoi w całości pod swoją pierwszą wiadomością, a wątki idą od najstarszego.
    po_kolei = sorted(rozne.values(), key=lambda m: (float(m.get("thread_ts") or m["ts"]), float(m["ts"])))
    imiona = _imiona(client, po_kolei, kim.id)
    wynik = []
    for m in po_kolei:
        if not (t := _tekst(zespol, m)):
            continue
        id_, watek = m.get("user") or m.get("bot_id") or "", m.get("thread_ts") or m["ts"]
        wynik.append(
            Wiadomosc(
                autor=imiona[id_],
                kiedy=datetime.fromtimestamp(float(m["ts"]), UTC),
                tekst=t,
                link=slack_szukaj.link_do(kim, kanal, m),
                watek=watek,
                odpowiedz=watek != m["ts"],
                kamil=bool(kim.id) and m.get("user") == kim.id,
            )
        )
    return wynik


def watek(client: Any, zespol: str, kanal: str, ts: str, kim: slack_szukaj.Kim, strefa: str) -> Rozmowa:
    try:
        wiad, calosc = _Odczyt(client).strony("conversations_replies", STRONY_WATKU, channel=kanal, ts=ts)
        root = next((m.get("thread_ts") for m in wiad if m.get("thread_ts")), None)
        if root and root != ts and not any(m.get("ts") == root for m in wiad):  # link do odpowiedzi w wątku
            wiad, calosc = _Odczyt(client).strony("conversations_replies", STRONY_WATKU, channel=kanal, ts=root)
    except SlackApiError as e:
        raise BladPamieci(slack_szukaj._co_dalej(e, kim, "tego wątku")) from e
    r = Rozmowa("wątek", _zloz(client, zespol, kanal, kim, wiad), strefa=strefa)
    if not calosc:
        r.uwagi.append(f"Wątek jest dłuższy: przeczytałem {len(r.wiadomosci)} wiadomości od początku, reszty nie.")
    return r


def kanal_z_okresu(client: Any, zespol: str, kanal: str, okres: Okres, kim: slack_szukaj.Kim, strefa: str) -> Rozmowa:
    od, do = okres.od.timestamp(), okres.do.timestamp()
    odczyt, uwagi = _Odczyt(client), []
    try:
        wiad, calosc = odczyt.strony(
            "conversations_history", STRONY_KANALU, channel=kanal, oldest=f"{od:.6f}", latest=f"{do:.6f}"
        )
    except SlackApiError as e:
        raise BladPamieci(slack_szukaj._co_dalej(e, kim, "historii tego kanału")) from e
    if not calosc and wiad:
        najstarsza = datetime.fromtimestamp(min(float(m["ts"]) for m in wiad), okres.od.tzinfo)
        uwagi.append(
            f"Kanał jest większy niż to, co przeczytałem: mam wiadomości od {najstarsza:%d.%m.%Y %H:%M}, starszych z "
            "tego okresu nie. Zrób krótszy okres (od, do)."
        )
    try:
        wczesniej, _ = odczyt.strony(
            "conversations_history",
            STRONY_WCZESNIEJ,
            channel=kanal,
            oldest=f"{(okres.od - WCZESNIEJ).timestamp():.6f}",
            latest=f"{od:.6f}",
        )
    except Exception:
        log.warning("wątki sprzed okresu w Slacku", exc_info=True)
        wczesniej = []
        uwagi.append("Nie sprawdziłem, czy ktoś w tym okresie odpowiadał w starszych wątkach.")
    zaczete = [m for m in wczesniej if float(m.get("latest_reply") or 0) >= od]
    watki = [m for m in [*wiad, *zaczete] if int(m.get("reply_count") or 0) > 0]
    watki.sort(key=lambda m: float(m.get("latest_reply") or m["ts"]), reverse=True)
    pominiete = max(0, len(watki) - MAX_WATKOW)
    for nr, m in enumerate(watki[:MAX_WATKOW]):
        try:
            odpowiedzi, _ = odczyt.strony("conversations_replies", STRONY_WATKU, channel=kanal, ts=m["ts"])
        except SlackApiError as e:
            pominiete += 1
            if slack_szukaj._kod(e) == "ratelimited":
                pominiete += min(len(watki), MAX_WATKOW) - nr - 1
                break
            continue
        except Exception:
            log.warning("wątek w Slacku", exc_info=True)
            pominiete += 1
            continue
        w_okresie = [x for x in odpowiedzi if x.get("ts") and od <= float(x["ts"]) <= do]
        wiad += w_okresie
        if w_okresie and m in zaczete:
            wiad.append(m)  # pierwsza wiadomość wątku mówi, o czym jest rozmowa
    if pominiete:
        uwagi.append(
            f"Nie przeczytałem odpowiedzi w {pominiete} wątkach (ich pierwsze wiadomości mam). Krótszy okres albo link "
            "do wątku pokaże je w całości."
        )
    nazwa = slack_wpis.czytelny(f"slack:{zespol}:x", f"<#{kanal}>")
    opis = f"{nazwa if nazwa.startswith('#') else 'ta rozmowa'}, {okres.opis}"
    return Rozmowa(opis, _zloz(client, zespol, kanal, kim, wiad), uwagi, strefa)
