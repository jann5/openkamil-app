"""Cała rozmowa ze Slacka (wątek albo kanał z wybranego okresu) do ustaleń: `ustalenia.Rozmowa`.

rozmowa_szukaj pokazuje trafienia i skróty; tu potrzebna jest całość, razem z odpowiedziami w wątkach, bo zdanie „to
jednak w środę” potrafi zmienić ustalenie z góry. Czyta się tylko to, do czego osoba ma dostęp (slack_szukaj.gdzie).
Czego nie udało się przeczytać, stoi w uwagach: Kamil nie udaje, że zna całość. Gdy Slack wpuszcza po trochu, resztę
dociąga praca w tle (`slack_w_tle`), a `Rozmowa.ciag_dalszy` bierze to, co już przyszło."""

from __future__ import annotations

import html
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from slack_sdk.errors import SlackApiError

from openkamil.kanaly import slack_nadawca, slack_odebrane, slack_szukaj, slack_w_tle, slack_wpis
from openkamil.kanaly.brak import PRZERWA, Brak
from openkamil.pamiec import BladPamieci
from openkamil.ustalenia import Rozmowa, Wiadomosc

log = logging.getLogger(__name__)

MAX_WIADOMOSCI = 3000  # z jednej rozmowy; dłuższy okres trzeba podzielić
MAX_WATKOW = 300
WCZESNIEJ = timedelta(days=14)  # wątek zaczęty przed okresem, a dokończony w nim
# Slack prosi o przerwę: tyle czekamy przy pierwszym czytaniu (człowiek szybko widzi początek) i przy „dalej”.
CZEKAJ_S = 30
CZEKAJ_DALEJ_S = 70  # programy AI mają limit czasu na narzędzie
BEZ_SIECI_S, BEZ_SIECI_RAZY = 60, 30  # w tle zerwane połączenie to jeszcze nie koniec
DUZA_STRONA = 200
CZAS_S = 80  # po tylu sekundach nie zaczynamy następnej strony; resztę weźmie „dalej”
HISTORIA, ODPOWIEDZI = "conversations_history", "conversations_replies"
_ADRES = re.compile(r"<((?:https?|mailto|tel):[^|>]+)(?:\|([^>]*))?>")
_WOLANIE = re.compile(r"<!(channel|here|everyone)(?:\|[^>]*)?>")
_GRUPA = re.compile(r"<!(?:subteam|date)\^[^|>]*(?:\|([^>]*))?>")


@dataclass
class Okres:
    od: datetime
    do: datetime
    opis: str


@dataclass
class _Krok:
    """Jedna lista stron: historia kanału albo jeden wątek. `kursor` mówi, od której strony czytać dalej."""

    metoda: str
    pola: dict[str, Any]
    po_co: str = ""  # OKRES, STARSZE albo WATEK
    kursor: str | None = None
    zaczety: bool = False
    pierwsza: dict | None = None  # wiadomość sprzed okresu, od której zaczyna się wątek
    ile: int = 0  # ile wiadomości ma wątek według Slacka
    mamy: int = 0  # ile z nich już przyszło


OKRES, STARSZE, WATEK = "okres", "starsze", "watek"


class Czytanie:
    """Rozmowa ze Slacka strona po stronie, z możliwością dokończenia.

    Slack daje małym aplikacjom po 15 wiadomości na minutę, a dużym po kilkaset naraz, i sam mówi, kiedy pytać znowu
    (Retry-After). Dlatego czytanie to kolejka kroków: co przyszło, zostaje, a `dalej` bierze następne kroki, gdy
    Slack już pozwala. Limity są osobne dla historii i dla wątków, więc przerwa w jednym nie zatrzymuje drugiego.

    `Klient` sam pilnuje limitu i część rozmów zna, więc jego pytamy o każdy krok osobno: przerwa dotyczy wtedy tylko
    tego, czego jeszcze nie mamy."""

    def __init__(self, client: Any, kanal: str, od: float = 0.0, do: float = 0.0, watki: bool = True) -> None:
        self.client, self.kanal, self.od, self.do = client, kanal, od, do
        self.kolejka: list[_Krok] = []
        self.wiad: list[dict] = []
        self._oddane = 0
        self.znane: set[str] = set()
        self.wolne_od: dict[Any, float] = {}
        self.pamiec = isinstance(client, slack_odebrane.Klient)
        self.z_watkami = watki
        self.watki: set[str] = set()
        self.w_tle = False  # nikt nie patrzy: po zerwanym połączeniu próbujemy dalej
        self.bez_sieci = 0
        self.przerwa = 0  # o ile sekund Slack prosił ostatnio
        self.dociagane = False  # resztę czyta też praca w tle
        self.bez_watkow = 0  # wątki, których Slack nie pokazał
        self.uciete = False  # historia okresu nie jest cała i już nie będzie
        self.watek_uciety = False
        self.bez_starszych = False
        self.w_watku = 0  # ile wiadomości ma cały wątek, gdy Slack to powiedział
        self.ostatnia = 0.0  # numer najnowszej odpowiedzi w wątku, gdy Slack to powiedział

    @property
    def koniec(self) -> bool:
        return not self.kolejka

    def nowe(self) -> list[dict]:
        """Wiadomości, które doszły od poprzedniego razu."""
        n, self._oddane = self.wiad[self._oddane :], len(self.wiad)
        return n

    def _co_czeka(self, krok: _Krok) -> Any:
        return id(krok) if self.pamiec else krok.metoda

    def dalej(self, czekaj: float) -> None:
        """Następna część. Najpierw to, co praca w tle już przyniosła; dopiero gdy nie ma nic nowego, czekamy."""
        if self.pamiec:
            self.wolne_od.clear()  # czy Slack już pozwala, wie `Klient`
            mam = len(self.wiad)
            self.czytaj(0)
            if len(self.wiad) > mam:
                return
        self.czytaj(czekaj)

    def czytaj(self, czekaj: float) -> None:
        """Czyta do końca albo do chwili, gdy Slack prosi o przerwę dłuższą niż `czekaj` sekund (w sumie). Błąd
        pierwszej strony pierwszego kroku idzie dalej: nie mamy jeszcze nic."""
        zaczete, czekane = time.monotonic(), 0.0
        while self.kolejka and time.monotonic() - zaczete < CZAS_S:
            teraz = time.monotonic()
            krok = min(self.kolejka, key=lambda k: max(0.0, self.wolne_od.get(self._co_czeka(k), 0.0) - teraz))
            ile = self.wolne_od.pop(self._co_czeka(krok), 0.0) - teraz
            if ile > 0:
                if czekane + ile > czekaj or teraz - zaczete + ile > CZAS_S:
                    self.wolne_od[self._co_czeka(krok)] = teraz + ile
                    return
                czekane += ile
                time.sleep(ile)
            self._strona(krok)

    def _strona(self, krok: _Krok) -> None:
        pola = {**krok.pola, **({"cursor": krok.kursor} if krok.kursor else {})}
        try:
            r = getattr(self.client, krok.metoda)(channel=self.kanal, limit=200, **pola)
        except SlackApiError as e:
            if slack_szukaj._kod(e) == "ratelimited":
                naglowki = getattr(e.response, "headers", None) or {}
                self.przerwa = int(naglowki.get("Retry-After") or naglowki.get("retry-after") or 5)
                self.wolne_od[self._co_czeka(krok)] = time.monotonic() + self.przerwa
                if znane := getattr(e, "znane", None):
                    self._przyjmij(krok, slack_nadawca.z_autorem(self.client, znane))
                return
            self._nie_udalo_sie(krok, e)
            return
        except Exception as e:  # noqa: BLE001  (zerwane połączenie: zostaje to, co już przeczytane)
            self.bez_sieci += 1
            if self.w_tle and self.bez_sieci <= BEZ_SIECI_RAZY:
                self.wolne_od[self._co_czeka(krok)] = time.monotonic() + BEZ_SIECI_S
                return
            self._nie_udalo_sie(krok, e)
            return
        self.bez_sieci = 0
        wiad = slack_nadawca.z_autorem(self.client, r.get(slack_odebrane.ZNANE) or r.get("messages") or [])
        krok.zaczety, krok.kursor = True, (r.get("response_metadata") or {}).get("next_cursor") or None
        self._przyjmij(krok, wiad)
        if len(self.wiad) >= MAX_WIADOMOSCI and (krok.kursor or len(self.kolejka) > 1):
            self._za_duzo()
        elif not krok.kursor and krok in self.kolejka:
            self.kolejka.remove(krok)

    def _nie_udalo_sie(self, krok: _Krok, e: Exception) -> None:
        if not krok.zaczety and not self.wiad and krok.po_co != STARSZE:
            self.kolejka.clear()
            raise e
        log.warning("dalsza część rozmowy w Slacku (%s)", krok.po_co, exc_info=e)
        self.kolejka.remove(krok)
        self._brak(krok)

    def _brak(self, krok: _Krok) -> None:
        if krok.po_co == OKRES:
            self.uciete = True
        elif krok.po_co == STARSZE:
            self.bez_starszych = True
        elif self.do:
            self.bez_watkow += 1
        else:
            self.watek_uciety = True

    def _za_duzo(self) -> None:
        for krok in self.kolejka:
            self._brak(krok)
        self.kolejka.clear()

    def _przyjmij(self, krok: _Krok, wiad: list[dict]) -> None:
        krok.mamy = len(wiad) if self.pamiec else krok.mamy + len(wiad)
        if krok.po_co == WATEK and not self.do:
            self.w_watku = max(self.w_watku, *(int(m.get("reply_count") or -1) + 1 for m in wiad), 0)
            self.ostatnia = max(self.ostatnia, *(float(m.get("latest_reply") or 0) for m in wiad), 0.0)
        if krok.po_co == WATEK and self.do:
            wiad = [m for m in wiad if m.get("ts") and self.od <= float(m["ts"]) <= self.do]
            if wiad and krok.pierwsza is not None:
                wiad = [krok.pierwsza, *wiad]  # pierwsza wiadomość wątku mówi, o czym jest rozmowa
        if krok.po_co == STARSZE:
            self._dodaj_watki([m for m in wiad if float(m.get("latest_reply") or 0) >= self.od], sprzed=True)
            return
        for m in wiad:
            if m.get("ts") and m["ts"] not in self.znane:
                self.znane.add(m["ts"])
                self.wiad.append(m)
        if krok.po_co == OKRES:
            self._dodaj_watki(wiad)

    def _dodaj_watki(self, wiad: list[dict], sprzed: bool = False) -> None:
        for m in wiad:
            if int(m.get("reply_count") or 0) <= 0 or m["ts"] in self.watki or not self.z_watkami:
                continue
            self.watki.add(m["ts"])
            if sum(k.po_co == WATEK for k in self.kolejka) >= MAX_WATKOW:
                self.bez_watkow += 1
                continue
            self.kolejka.append(_Krok(ODPOWIEDZI, {"ts": m["ts"]}, WATEK, pierwsza=m if sprzed else None, ile=int(m["reply_count"]) + 1))  # fmt: skip

    def czeka(self) -> int:
        """Ile sekund, zanim Slack znowu odpowie. 0: już można."""
        teraz = time.monotonic()
        return max(0, round(min((self.wolne_od.get(self._co_czeka(k), 0.0) - teraz for k in self.kolejka), default=0)))

    def potrwa(self) -> str:
        """Ile zajmie reszta przy tempie, na które pozwala Slack: „ok. 6 min”. Pusty: Slack nie każe czekać."""
        if self.koniec or not self.czeka():
            return ""
        maly = self.pamiec and self.client.ma_limit()
        strona, co_ile = (slack_odebrane.MALA_STRONA, 60) if maly else (DUZA_STRONA, max(1, self.przerwa))
        pytan, wiadomo = {HISTORIA: 0, ODPOWIEDZI: 0}, True
        for k in self.kolejka:
            brakuje = (k.ile or self.w_watku) - k.mamy if k.po_co == WATEK else 0
            wiadomo = wiadomo and brakuje > 0
            pytan[k.metoda] += max(1, math.ceil(brakuje / strona))
        s = max(pytan.values()) * co_ile  # historia i wątki mają osobne limity, więc idą obok siebie
        ile = f"{s} s" if s < 60 else f"{math.ceil(s / 60)} min" if s < 5400 else f"{math.ceil(s / 3600)} godz."
        return f"{'ok.' if wiadomo else 'co najmniej'} {ile}"

    def uwagi(self, tz: Any) -> list[str]:
        """Czego jeszcze nie ma albo już nie będzie."""
        wynik = []
        w_okresie = [float(m["ts"]) for m in self.wiad if float(m["ts"]) >= self.od]
        historia = any(k.po_co == OKRES for k in self.kolejka)
        if (self.uciete or historia) and w_okresie:
            najstarsza = datetime.fromtimestamp(min(w_okresie), tz)
            wynik.append(
                f"Kanał jest większy niż to, co przeczytałem: mam wiadomości od {najstarsza:%d.%m.%Y %H:%M}, starszych "
                "z tego okresu nie" + (". Zrób krótszy okres (od, do)." if self.uciete else " (jeszcze).")
            )
        if self.do:
            watki = sum(k.po_co == WATEK for k in self.kolejka)
            if self.bez_watkow:
                wynik.append(
                    f"Nie przeczytałem odpowiedzi w {self.bez_watkow} wątkach (ich pierwsze wiadomości mam). Krótszy "
                    "okres albo link do wątku pokaże je w całości."
                )
            if watki:
                wynik.append(f"Nie przeczytałem jeszcze odpowiedzi w {watki} wątkach.")
            if self.bez_starszych:
                wynik.append("Nie sprawdziłem, czy ktoś w tym okresie odpowiadał w starszych wątkach.")
        elif self.watek_uciety or self.kolejka:
            z_ilu = f" z {self.w_watku}" if self.w_watku > len(self.wiad) else ""
            najnowsze = self.ostatnia and max((float(m["ts"]) for m in self.wiad), default=0.0) >= self.ostatnia - 1e-5
            ktore = ", od najnowszej," if najnowsze else " od początku,"
            wynik.append(
                f"Wątek jest dłuższy: przeczytałem {len(self.wiad)}{z_ilu} wiadomości{ktore} reszty "
                + ("nie." if self.watek_uciety else "jeszcze nie.")
            )
        if self.kolejka:
            wynik.append(self._reszta())
        return wynik + slack_odebrane.uwagi(self.wiad)

    def _reszta(self) -> str:
        """Czego się trzymać, gdy to jeszcze nie wszystko: praca na tym, co jest, i ile potrwa reszta."""
        if not (ile := self.potrwa()):
            return "Dalszą część doczyta rozmowa_cala z dalej=true."
        if self.dociagane:
            return (
                f"Slack wpuszcza tu Kamila po trochu, więc resztę dociągam w tle: {ile}. Nie czekaj na nią. Pracuj na "
                "tym, co już jest, a w odpowiedzi powiedz osobie, czego brakuje i ile to potrwa. Gdy bez całości nie da "
                "się odpowiedzieć, następną część daje rozmowa_cala z dalej=true, a później wszystko naraz ten sam link "
                "albo okres."
            )
        return (
            f"Slack wpuszcza tu Kamila po trochu: na resztę trzeba czekać {ile}. Pracuj na tym, co już jest, a w "
            "odpowiedzi powiedz osobie, czego brakuje i ile to potrwa. Dalszą część doczyta rozmowa_cala z dalej=true."
        )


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
    t = _ADRES.sub(
        lambda x: x.group(2) or x.group(1).removeprefix("mailto:").removeprefix("tel:"), slack_szukaj._tresc(m)
    )
    t = _GRUPA.sub(lambda x: x.group(1) or "", _WOLANIE.sub(r"@\1", t))
    t = html.unescape(slack_wpis.czytelny(f"slack:{zespol}:x", t))
    nazwy = [
        f"{n} ({f['id']})" if f.get("id") else n for f in m.get("files") or [] if (n := f.get("name") or f.get("title"))
    ]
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


def _rozmowa(c: Czytanie, opis: str, zespol: str, kim: slack_szukaj.Kim, strefa: str) -> Rozmowa:
    from openkamil.rutyny.pora import strefa_tz

    tz = strefa_tz(strefa)

    def zloz() -> list[Wiadomosc]:
        return _zloz(c.client, zespol, c.kanal, kim, c.nowe())

    def dalej(r: Rozmowa) -> None:
        stale = [u for u in r.uwagi if u not in biezace]
        c.dalej(CZEKAJ_DALEJ_S)
        r.dolacz(zloz())
        r.pliki.update(slack_szukaj.pliki_z(c.wiad))
        biezace[:] = c.uwagi(tz)
        r.uwagi = [*stale, *biezace]
        r.ciag_dalszy = None if c.koniec else dalej

    biezace = c.uwagi(tz)
    return Rozmowa(
        opis,
        zloz(),
        list(biezace),
        strefa,
        ciag_dalszy=None if c.koniec else dalej,
        pliki=slack_szukaj.pliki_z(c.wiad),
    )


def watek(client: Any, zespol: str, kanal: str, ts: str, kim: slack_szukaj.Kim, strefa: str) -> Rozmowa:
    c = Czytanie(client, kanal)
    c.kolejka = [_Krok(ODPOWIEDZI, {"ts": ts}, WATEK)]
    try:
        c.czytaj(CZEKAJ_S)
        root = next((m.get("thread_ts") for m in c.wiad if m.get("thread_ts")), None)
        if root and root != ts and root not in c.znane:  # link do odpowiedzi w wątku
            c = Czytanie(client, kanal)
            c.kolejka = [_Krok(ODPOWIEDZI, {"ts": root}, WATEK)]
            c.czytaj(CZEKAJ_S)
    except SlackApiError as e:
        raise BladPamieci(slack_szukaj._co_dalej(e, kim, "tego wątku")) from e
    _reszta_w_tle(c, root or ts)
    _bez_niczego(c, "tego wątku")
    return _rozmowa(c, "wątek", zespol, kim, strefa)


def kanal_z_okresu(client: Any, zespol: str, kanal: str, okres: Okres, kim: slack_szukaj.Kim, strefa: str) -> Rozmowa:
    od, do = okres.od.timestamp(), okres.do.timestamp()
    c = _okres(client, kanal, od, do)
    try:
        c.czytaj(CZEKAJ_S)
    except SlackApiError as e:
        raise BladPamieci(slack_szukaj._co_dalej(e, kim, "historii tego kanału")) from e
    _reszta_w_tle(c)
    _bez_niczego(c, "historii tego kanału")
    nazwa = slack_wpis.czytelny(f"slack:{zespol}:x", f"<#{kanal}>")
    opis = f"{nazwa if nazwa.startswith('#') else 'ta rozmowa'}, {okres.opis}"
    return _rozmowa(c, opis, zespol, kim, strefa)


def _okres(client: Any, kanal: str, od: float, do: float, watki: bool = True) -> Czytanie:
    c = Czytanie(client, kanal, od, do, watki)
    c.kolejka = [_Krok(HISTORIA, {"oldest": f"{od:.6f}", "latest": f"{do:.6f}"}, OKRES)]
    if watki:
        wczesniej = od - WCZESNIEJ.total_seconds()
        c.kolejka.append(_Krok(HISTORIA, {"oldest": f"{wczesniej:.6f}", "latest": f"{od:.6f}"}, STARSZE))
    return c


def _reszta_w_tle(c: Czytanie, watek: str = "") -> None:
    """Resztę dociąga praca w tle własnym czytaniem. To, co przyniesie, `Klient` da i temu, i następnym."""
    if c.koniec or not c.czeka():
        return
    if watek:
        nowe = Czytanie(c.client, c.kanal)
        nowe.kolejka = [_Krok(ODPOWIEDZI, {"ts": watek}, WATEK)]
    else:
        nowe = _okres(c.client, c.kanal, c.od, c.do, c.z_watkami)
    c.dociagane = slack_w_tle.dociagaj(c.client, (c.kanal, watek, int(c.od // 3600), c.z_watkami), nowe)


def dociagnij(client: Any, kanal: str, *, watek: str = "", od: float = 0.0, watki: bool = True) -> str:
    """Dla narzędzi, które pokazują tylko część: reszta idzie w tle. Zwraca, ile to potrwa. Pusty: tu się nie da."""
    if not slack_w_tle.mozna(client):
        return ""
    if watek:
        c = Czytanie(client, kanal)
        c.kolejka = [_Krok(ODPOWIEDZI, {"ts": watek}, WATEK)]
    else:
        c = _okres(client, kanal, od, time.time(), watki)
    try:
        c.czytaj(0)
    except SlackApiError:
        return ""
    _reszta_w_tle(c, watek)
    return c.potrwa() if c.dociagane else ""


def _bez_niczego(c: Czytanie, co: str) -> None:
    """Slack od razu poprosił o długą przerwę: nie ma czego pokazać, a „pusta rozmowa” byłaby nieprawdą."""
    if c.kolejka and not c.wiad and not any(k.zaczety for k in c.kolejka):
        raise BladPamieci(
            Brak(
                f"Slack prosi o przerwę, więc nie przeczytałem teraz {co}. "
                + ("Czytam to w tle. " if c.dociagane else "")
                + f"Spróbuj za {max(5, c.czeka())} s",
                PRZERWA,
            )
        )
