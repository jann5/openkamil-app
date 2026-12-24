"""Zbieranie odpowiedzi w Slacku: pytanie w rozmowie prywatnej, przyciski, przypomnienie i podsumowanie.

Tu jest tylko rysowanie i wysyłanie; kogo i kiedy pytać, co jest odpowiedzią i co po restarcie, wie `zbieranie.py`.
Każda wiadomość ma znacznik (block_id), po którym po restarcie widać, czy już poszła."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from openkamil import zbieranie, zbieranie_slowa
from openkamil.db.modele import OdpowiedzZbierania, RundaZbierania, Zbieranie
from openkamil.kanaly import slack_wpis
from openkamil.kanaly.slack_format import na_slacka
from openkamil.kanaly.slowa_kart import Lista, Slowa, po_angielsku_tu, w_jezyku
from openkamil.rozmowa.model import Miejsce
from openkamil.zbieranie_slowa import skrot

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

OPCJA, ODMOW, CICHO = "kamil_zbieranie_opcja", "kamil_zbieranie_odmow", "kamil_zbieranie_cicho"
TAK, NIE = "kamil_zbieranie_tak", "kamil_zbieranie_nie"
BLOK = 2900  # Slack przyjmuje 3000 znaków w sekcji

BEZ_PRZYPOMNIEN = "Dobrze, nie będę o tym przypominać. Odpowiedzieć możesz nadal."
PLIK_NIE_IDZIE = "Zbieram tylko słowa, więc pliku nie przekażę. Napisz odpowiedź tutaj zwykłym zdaniem."
PO_CZASIE = "Zapisałem. Termin już minął, więc dopisuję Twoją odpowiedź do gotowego podsumowania."
ODWOLANE = "To pytanie jest już nieaktualne, więc nic nie zapisałem. Jeśli czegoś potrzebujesz, napisz nową wiadomość."
NIE_TWOJE = "To pytanie jest do innej osoby."
ZAPISANE = "Zapisałem Twoją odpowiedź."
ZAPISANE_NA_BIURKU = "Zapisałem Twoją odpowiedź. Zmienisz ją pod tym pytaniem w zakładce Messages."
BEZ_ODPOWIEDZI = "Nie odpowiadasz na to pytanie. Możesz jeszcze zmienić zdanie."
CZY_ODPOWIEDZ = "Czy to odpowiedź na pytanie „{}”?"
KTORE = "Na które pytanie to odpowiedź?"
ZAPISALEM = "Zapisałem to jako odpowiedź na pytanie „{}”."
INACZEJ = "Dobrze, to nie odpowiedź na pytanie. Zajmuję się Twoją wiadomością."
PRZYPOMINAM = "Przypominam: {} czeka na Twoją odpowiedź do: {}. Kliknij ją pod pytaniem albo napisz tutaj."
MIALO_BYC = "To podsumowanie miało pójść na {}, ale nie mam pewności, że nadal wolno. Dlatego pokazuję je tylko Tobie."
POMINIETE = "Nie zadałem pytania „{}”, bo Kamil był wtedy wyłączony. Następne zadam o zwykłej porze."
POMINIETE_RAZ = (
    "Nie zadałem pytania „{}”, bo Kamil był wtedy wyłączony i termin minął. Jeśli jest nadal potrzebne, "
    "poproś mnie o nie jeszcze raz."
)
NIE_MA_KOGO = "Nie mam już kogo zapytać o „{}”, więc kończę to pytanie; jeśli jest nadal potrzebne, napisz mi, kogo teraz zapytać."

_NA_BIURKU = {OPCJA: ZAPISANE_NA_BIURKU, ODMOW: BEZ_ODPOWIEDZI, CICHO: BEZ_PRZYPOMNIEN}
_NIE_DO_OSOBY = {
    "user_not_found": "nie ma już tego konta w Slacku",
    "users_not_found": "nie ma już tego konta w Slacku",
    "user_disabled": "to konto jest wyłączone",
    "cannot_dm_bot": "to bot",
    "user_not_visible": "nie mogę do tej osoby pisać",
    "restricted_action": "ustawienia Slacka nie pozwalają pisać do tej osoby",
    "channel_not_found": "nie mogę do tej osoby pisać",
    "messages_tab_disabled": "nie mogę do tej osoby pisać",
}
_BEZ_HISTORII = {"missing_scope", "channel_not_found", "not_in_channel", "access_denied", "no_permission"}


def _klient(zespol: str) -> WebClient:
    if (client := slack_wpis.klient(zespol)) is None:
        raise RuntimeError("Slack nie jest teraz połączony")
    return client


def _kod(e: SlackApiError) -> str:
    return str(e.response.get("error") if e.response is not None else "")


def _osoba(kto: str) -> str:
    return kto.split(":", 2)[-1]


def _tekst(t: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": t[:3000]}}


def _drobne(t: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": t[:3000]}]}


def _przycisk(akcja: str, wartosc: str, napis: str, styl: str | None = None) -> dict:
    b = {"type": "button", "action_id": akcja, "value": wartosc, "text": {"type": "plain_text", "text": napis[:75]}}
    return {**b, "style": styl} if styl else b


def _cudze(t: str) -> str:
    """Słowa ludzi: bez wołania całego kanału i bez formatowania, które udawałoby słowa Kamila."""
    return slack_wpis._GLOSNE.sub(lambda m: f"@{m.group(1) or (m.group(2) or 'grupa').lstrip('@')}", t)


def _data(j: Slowa, chwila: datetime, strefa: str) -> str:
    from openkamil.rutyny.narzedzia_rutyn import _kiedy

    return j(_kiedy(zbieranie._utc(chwila).isoformat(), strefa))


def znacznik_pytania(id_: int) -> str:
    return f"kamil_zb:{id_}"


def znacznik_podsumowania(id_: int) -> str:
    return f"kamil_zbw:{id_}"


def znajdz(z: Zbieranie, rozmowa: str, znacznik: str, od: datetime, watek: str | None = None) -> str | None:
    """Numer wiadomości z tym znacznikiem. NieWiadomo: Slack nie pokaże historii tej rozmowy."""
    client, kursor = _klient(z.zespol), None
    od_ts = f"{od.timestamp() - 60:.6f}"
    for _ in range(5):
        pola = {"channel": rozmowa, "oldest": od_ts, "limit": 200, **({"cursor": kursor} if kursor else {})}
        try:
            r = client.conversations_replies(ts=watek, **pola) if watek else client.conversations_history(**pola)
        except SlackApiError as e:
            if _kod(e) in _BEZ_HISTORII:
                raise zbieranie.NieWiadomo from e
            raise
        for m in r.get("messages") or []:
            if any(b.get("block_id") == znacznik for b in m.get("blocks") or []):
                return str(m["ts"])
        kursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not kursor:
            return None
    raise zbieranie.NieWiadomo


# --- pytanie w rozmowie prywatnej ---------------------------------------------------------------------------------
def _do_osoby(praca: Callable[[], Any]) -> Any:
    try:
        return praca()
    except SlackApiError as e:
        if powod := _NIE_DO_OSOBY.get(_kod(e)):
            raise zbieranie.NieDojdzie(powod) from e
        raise


def poznaj(z: Zbieranie, o: OdpowiedzZbierania) -> tuple[str, str | None, bool]:
    """(rozmowa prywatna, strefa czasowa, czy pisze po angielsku)."""
    from openkamil.kanaly.slack import rozmowa_prywatna
    from openkamil.rutyny.pora import strefa_tz

    client = _klient(z.zespol)
    rozmowa = _do_osoby(lambda: rozmowa_prywatna(client, o.osoba))
    strefa = None
    try:
        strefa = (client.users_info(user=o.osoba).get("user") or {}).get("tz") or None
        if strefa:
            strefa_tz(strefa)
    except Exception:  # noqa: BLE001  (bez strefy obowiązuje polska)
        log.debug("strefa osoby", exc_info=True)
        strefa = None
    pisala = _pisala(z.zespol, rozmowa, o.osoba)
    return rozmowa, strefa, z.en if pisala is None else pisala


def _pisala(zespol: str, rozmowa: str, osoba: str) -> bool | None:
    """Czy ta osoba pisze z Kamilem po angielsku albo tak wybrała. None: jeszcze nie pisała."""
    from openkamil import jezyk_wybrany
    from openkamil.db import sesja
    from openkamil.jezyk import pisze_po_angielsku
    from openkamil.rozmowa import dziennik

    if (wybrany := jezyk_wybrany.wybrany(f"slack:{zespol}:{osoba}")) is not None:
        return wybrany
    with sesja() as s:
        slowa = dziennik.slowa_osoby(s, Miejsce("slack", zespol, rozmowa, ""), osoba, prywatna=True)
    return pisze_po_angielsku(slowa) if slowa else None


def _kto_zobaczy(z: Zbieranie, j: Slowa) -> str:
    pyta, zgodzil = f"<@{_osoba(z.pyta)}>", f"<@{_osoba(z.kto)}>"
    cel = json.loads(z.cel)
    if cel.get("rozmowa"):
        return j("Twoją odpowiedź z imieniem zobaczą wszyscy na {}.", f"<#{cel['rozmowa']}>")
    if pyta != zgodzil:
        return j("Twoją odpowiedź z imieniem zobaczą tylko {} i {}.", pyta, zgodzil)
    return j("Twoją odpowiedź z imieniem zobaczy tylko {}.", pyta)


def bloki_pytania(
    z: Zbieranie, r: RundaZbierania, o: OdpowiedzZbierania, na_biurku: Callable[[Slowa], str] | None = None
) -> list[dict]:
    """`na_biurku`: link do rozmowy z pytaniem, bo w zakładce głównej nie ma wątku, w którym dałoby się odpisać."""
    from openkamil.rutyny.pora import POLSKA

    j = w_jezyku(Lista(o.en))
    kto = j("{} pyta przez Kamila:", f"<@{_osoba(z.pyta)}>")
    pytanie = na_slacka(_cudze(z.pytanie))
    pytanie = pytanie if "\n" in pytanie or "*" in pytanie else f"*{pytanie}*"
    bloki = [{**_tekst(f"{kto}\n{pytanie}"), "block_id": znacznik_pytania(o.id)}]
    if o.stan == zbieranie.ODPOWIEDZ:
        moje = "\n".join(x for x in (o.wybor, zbieranie.slowa(o)) if x)
        bloki.append(_tekst(f"{j('Twoja odpowiedź:')} {skrot(_cudze(moje), 2500)}"))
    elif o.stan == zbieranie.ODMOWA:
        bloki.append(_tekst(j(BEZ_ODPOWIEDZI)))
    przyciski = [
        _przycisk(f"{OPCJA}_{i}", f"{o.id}:{i}", opcja, "primary" if o.wybor == opcja else None)
        for i, opcja in enumerate(zbieranie.opcje(z))
    ]
    if o.stan != zbieranie.ODMOWA:
        przyciski.append(_przycisk(ODMOW, str(o.id), j("Nie odpowiem")))
    if o.stan in (zbieranie.NOWA, zbieranie.PYTAM, zbieranie.CZEKA) and z.przypomnien and not o.cisza:
        przyciski.append(_przycisk(CICHO, str(o.id), j("Nie przypominaj")))
    if przyciski:
        bloki.append({"type": "actions", "elements": przyciski})
    do = _data(j, r.termin, o.strefa or POLSKA)
    jak = (
        "Czekam do: {}. Kliknij albo odpisz w tym wątku zwykłym zdaniem."
        if zbieranie.opcje(z)
        else "Czekam do: {}. Odpisz w tym wątku zwykłym zdaniem."
    )
    if o.stan == zbieranie.ODPOWIEDZ:
        jak = "Do: {} możesz ją zmienić: kliknij inną albo popraw swoją wiadomość."
    if na_biurku is not None:
        jak = "Czekam do: {}."
    cisza = f" {j('Nie będę przypominać.')}" if o.cisza and o.stan == zbieranie.CZEKA else ""
    link = f" {na_biurku(j)}" if na_biurku is not None else ""
    bloki.append(_drobne(f"{_kto_zobaczy(z, j)} {j(jak, do)}{cisza}{link}".rstrip()))
    return bloki


def _powiadomienie(z: Zbieranie, o: OdpowiedzZbierania) -> str:
    return w_jezyku(Lista(o.en))("Pytanie do Ciebie: {}", skrot(_cudze(z.pytanie), 300))


def zapytaj(z: Zbieranie, r: RundaZbierania, o: OdpowiedzZbierania) -> tuple[str, str]:
    from openkamil.kanaly.slack import BEZ_PODGLADOW

    client = _klient(z.zespol)
    tresc = {"text": _powiadomienie(z, o), "blocks": bloki_pytania(z, r, o)}
    w = _do_osoby(lambda: client.chat_postMessage(channel=o.rozmowa, **tresc, **BEZ_PODGLADOW))
    return str(w.get("channel") or o.rozmowa), str(w["ts"])


def przypomnij(z: Zbieranie, r: RundaZbierania, o: OdpowiedzZbierania) -> None:
    from openkamil.rutyny.pora import POLSKA

    j = w_jezyku(Lista(o.en))
    tekst = j(PRZYPOMINAM, f"<@{_osoba(z.pyta)}>", _data(j, r.termin, o.strefa or POLSKA))
    watek = {"thread_ts": o.wiadomosc, "reply_broadcast": True} if o.wiadomosc else {}
    _klient(z.zespol).chat_postMessage(channel=o.rozmowa, text=tekst, **watek)


def odswiez_karte(z: Zbieranie, r: RundaZbierania, o: OdpowiedzZbierania) -> None:
    if o.rozmowa and o.wiadomosc:
        _klient(z.zespol).chat_update(
            channel=o.rozmowa, ts=o.wiadomosc, text=_powiadomienie(z, o), blocks=bloki_pytania(z, r, o)
        )


# --- odpowiedź zwykłym zdaniem ------------------------------------------------------------------------------------
def _jezyk(m: Miejsce, osoba: str) -> Slowa:
    return w_jezyku(Lista(po_angielsku_tu(m, osoba)))


def potwierdz(m: Miejsce, wiadomosc: str, osoba: str, zdanie: str, _id: int) -> None:
    """Znak pod wiadomością, a gdy jest co powiedzieć (albo znaku nie wolno), jedno zdanie w wątku."""
    try:
        client = _klient(m.zespol)
        if not zdanie:
            try:
                client.reactions_add(channel=m.rozmowa, timestamp=wiadomosc, name="white_check_mark")
                return
            except SlackApiError as e:
                if _kod(e) == "already_reacted":
                    return
        client.chat_postMessage(channel=m.rozmowa, thread_ts=m.watek, text=_jezyk(m, osoba)(zdanie or ZAPISANE))
    except Exception:  # noqa: BLE001  (odpowiedź jest zapisana, a karta ją pokazuje)
        log.warning("zbieranie: nie potwierdziłem odpowiedzi", exc_info=True)


def _pytanie(tekst: str) -> str:
    return skrot(" ".join(_cudze(tekst).split()), 200)


def zapytaj_czy_odpowiedz(m: Miejsce, osoba: str, klucz: str, pytania: Sequence[tuple[int, str]]) -> None:
    j, pytania = _jezyk(m, osoba), pytania[-4:]
    if len(pytania) == 1:
        tekst = j(CZY_ODPOWIEDZ, _pytanie(pytania[0][1]))
        tak = [_przycisk(f"{TAK}_0", f"{pytania[0][0]}|{klucz}", j("Tak, zapisz"), "primary")]
    else:
        tekst = j(KTORE)
        tak = [_przycisk(f"{TAK}_{i}", f"{id_}|{klucz}", skrot(_pytanie(p), 75)) for i, (id_, p) in enumerate(pytania)]
    nie = _przycisk(NIE, klucz, j("Nie, to coś innego"))
    _klient(m.zespol).chat_postMessage(
        channel=m.rozmowa,
        thread_ts=m.watek,
        text=tekst,
        blocks=[_tekst(tekst), {"type": "actions", "elements": [*tak, nie]}],
    )


def zapisalem(m: Miejsce, osoba: str, klucz: str, id_: int) -> None:
    j, dane = _jezyk(m, osoba), zbieranie.wczytaj(id_)
    tekst = j(ZAPISALEM, _pytanie(dane[0].pytanie if dane else ""))
    try:
        _klient(m.zespol).chat_postMessage(
            channel=m.rozmowa,
            thread_ts=m.watek,
            text=tekst,
            blocks=[
                _tekst(tekst),
                {"type": "actions", "elements": [_przycisk(NIE, klucz, j("To nie była odpowiedź"))]},
            ],
        )
    except Exception:  # noqa: BLE001  (odpowiedź jest zapisana, a karta ją pokazuje)
        log.warning("zbieranie: nie potwierdziłem odpowiedzi", exc_info=True)


# --- podsumowanie -------------------------------------------------------------------------------------------------
def _wolno_na_kanal(client: WebClient, z: Zbieranie, cel: dict) -> bool:
    """Od zgody mogło minąć pół roku: osoba, która pytała, ma nadal być na kanale, a obcy nie mogli dojść."""
    from openkamil.kanaly.slack_szukaj import _czlonek
    from openkamil.kanaly.zewnetrzne import _slack_obcy

    osoba = _osoba(z.pyta)
    try:
        if not _czlonek(client, cel["rozmowa"], osoba):
            return False
        return bool(cel.get("obcy")) or not _slack_obcy(
            Miejsce("slack", z.zespol, cel["rozmowa"], ""), osoba, znana=True
        )
    except SlackApiError as e:
        if _kod(e) in ("ratelimited", "internal_error", "fatal_error", "service_unavailable", "request_timeout"):
            raise
        return False


def do_pytajacej(z: Zbieranie) -> str:
    from openkamil.kanaly.slack import rozmowa_prywatna

    client = _klient(z.zespol)
    return _do_osoby(lambda: rozmowa_prywatna(client, _osoba(z.pyta)))


def dokad(z: Zbieranie) -> Miejsce:
    client, cel = _klient(z.zespol), json.loads(z.cel)
    if cel.get("rozmowa") and _wolno_na_kanal(client, z, cel):
        return Miejsce("slack", z.zespol, cel["rozmowa"], cel.get("watek") or "")
    return Miejsce("slack", z.zespol, do_pytajacej(z), "")


def _sekcje(z: Zbieranie, r: RundaZbierania, osoby: Sequence[OdpowiedzZbierania], gdzie: str) -> list[str]:
    def czysty(t: str) -> str:
        return _cudze(slack_wpis.czytelny(z.pyta, t))

    czesci = [na_slacka(c) for c in zbieranie_slowa.czesci(z, r, osoby, czysty)]
    kanal = json.loads(z.cel).get("rozmowa")
    if kanal and gdzie != kanal:
        czesci.insert(0, w_jezyku(Lista(z.en))(MIALO_BYC, f"<#{kanal}>"))
    return czesci


def _bloki_podsumowania(r: RundaZbierania, czesci: Sequence[str]) -> list[dict]:
    zebrane: list[str] = []
    for c in czesci:
        for kawalek in [c[i : i + BLOK] for i in range(0, len(c), BLOK)]:
            if len(zebrane) > 1 and len(zebrane[-1]) + len(kawalek) + 2 <= BLOK:
                zebrane[-1] += f"\n\n{kawalek}"
            else:
                zebrane.append(kawalek)
    bloki = [_tekst(t) for t in zebrane[:49]]
    return [{**bloki[0], "block_id": znacznik_podsumowania(r.id)}, *bloki[1:]]


def podsumuj(
    z: Zbieranie, r: RundaZbierania, osoby: Sequence[OdpowiedzZbierania], cel: Miejsce
) -> tuple[str, str, str]:
    """(rozmowa, numer wiadomości, tekst)."""
    from openkamil.kanaly.slack import BEZ_PODGLADOW

    czesci = _sekcje(z, r, osoby, cel.rozmowa)
    w = _do_osoby(
        lambda: _klient(z.zespol).chat_postMessage(
            channel=cel.rozmowa,
            text=skrot(czesci[0], 500),
            blocks=_bloki_podsumowania(r, czesci),
            **({"thread_ts": cel.watek} if cel.watek else {}),
            **BEZ_PODGLADOW,
        )
    )
    return str(w.get("channel") or cel.rozmowa), str(w["ts"]), "\n\n".join(czesci)


def nadal_wolno(z: Zbieranie, r: RundaZbierania) -> bool:
    """Czy pod podsumowanie, które już stoi, można dopisać spóźnioną odpowiedź."""
    cel = json.loads(z.cel)
    return not cel.get("rozmowa") or r.gdzie != cel["rozmowa"] or _wolno_na_kanal(_klient(z.zespol), z, cel)


def podsumuj_prywatnie(z: Zbieranie, r: RundaZbierania, osoby: Sequence[OdpowiedzZbierania]) -> None:
    """Jedna wiadomość do osoby, która pytała; następna spóźniona odpowiedź poprawia tę samą."""
    client, rozmowa = _klient(z.zespol), do_pytajacej(z)
    try:
        ts = znajdz(z, rozmowa, znacznik_podsumowania(r.id), zbieranie._utc(r.poczatek))
    except zbieranie.NieWiadomo:
        ts = None
    if ts is None:
        podsumuj(z, r, osoby, Miejsce("slack", z.zespol, rozmowa, ""))
        return
    czesci = _sekcje(z, r, osoby, rozmowa)
    client.chat_update(channel=rozmowa, ts=ts, text=skrot(czesci[0], 500), blocks=_bloki_podsumowania(r, czesci))


def popraw_podsumowanie(z: Zbieranie, r: RundaZbierania, osoby: Sequence[OdpowiedzZbierania]) -> None:
    czesci = _sekcje(z, r, osoby, r.gdzie or "")
    _klient(z.zespol).chat_update(
        channel=r.gdzie, ts=r.wiadomosc, text=skrot(czesci[0], 500), blocks=_bloki_podsumowania(r, czesci)
    )


def pominieta(z: Zbieranie) -> None:
    from openkamil.kanaly.slack import rozmowa_prywatna
    from openkamil.rutyny import jedna

    client, j = _klient(z.zespol), w_jezyku(Lista(z.en))
    raz = (jedna(z.rutyna) or {}).get("jednorazowe")
    client.chat_postMessage(
        channel=rozmowa_prywatna(client, _osoba(z.pyta)),
        text=j(POMINIETE_RAZ if raz else POMINIETE, _pytanie(z.pytanie)),
    )


def nie_ma_kogo(z: Zbieranie, rozmowa: str) -> None:
    """Bez słowa o tym, kto zniknął z listy i dlaczego."""
    client, tekst = _klient(z.zespol), w_jezyku(Lista(z.en))(NIE_MA_KOGO, _pytanie(z.pytanie))
    _do_osoby(lambda: client.chat_postMessage(channel=rozmowa, text=tekst))


# --- przyciski ----------------------------------------------------------------------------------------------------
def klik(rozmowa: Rozmowa, body: dict, client: Any, akcja: str) -> bool:
    """Przycisk pod pytaniem. Drugi klik w to samo nic nie zmienia. True: zapisane."""
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _tylko_dla, _wartosc

    zespol, osoba, kto = _kto(body)
    gdzie, _, watek = _gdzie_karta(body)
    nr, _, opcja = _wartosc(body).partition(":")
    if not nr.isdigit():
        return False
    if akcja == OPCJA:
        p = zbieranie.wybierz(int(nr), zespol, osoba, int(opcja) if opcja.isdigit() else -1)
    elif akcja == ODMOW:
        p = zbieranie.odmow(int(nr), zespol, osoba)
    else:
        p = zbieranie.bez_przypomnien(int(nr), zespol, osoba)
    if p.los != "zapisane":
        _tylko_dla(client, gdzie, kto, watek, NIE_TWOJE if p.los == "obca" else ODWOLANE)
        return False
    zbieranie.po_odpowiedzi(rozmowa, int(nr), p)
    if p.po_czasie and akcja != CICHO:
        _tylko_dla(client, gdzie, kto, watek, PO_CZASIE)
    elif not gdzie:  # kliknięcie na Biurku: pytanie z niego znika, więc jedno zdanie mówi, co się stało
        _tylko_dla(client, gdzie, kto, watek, _NA_BIURKU[akcja])
    return True


def klik_czy_odpowiedz(rozmowa: Rozmowa, body: dict, client: Any, tak: bool) -> bool:
    from openkamil.kanaly.slack import _gdzie_karta, _kto, _wartosc

    zespol, osoba, _ = _kto(body)
    gdzie, ts, watek = _gdzie_karta(body)
    if tak:
        nr, _, klucz = _wartosc(body).partition("|")
        p = zbieranie.tak_to_odpowiedz(rozmowa, klucz, int(nr), zespol, osoba)
        if p is None or p.los == "obca":
            return False  # drugi klik: pierwszy już wszystko zrobił
        zdanie = ODWOLANE if p.los == "odwolane" else PO_CZASIE if p.po_czasie else ZAPISANE
    else:
        if not zbieranie.to_nie_odpowiedz(rozmowa, _wartosc(body), zespol, osoba):
            return False
        zdanie = INACZEJ
    tekst = _jezyk(Miejsce("slack", zespol, gdzie, watek or ""), osoba)(zdanie)
    try:
        client.chat_update(channel=gdzie, ts=ts, text=tekst, blocks=[_tekst(tekst)])
    except Exception:  # noqa: BLE001  (zmiana już jest; stare przyciski nic drugi raz nie zrobią)
        log.warning("zbieranie: karta się nie odświeżyła", exc_info=True)
    return True


def zarejestruj(app: Any, rozmowa: Rozmowa) -> None:
    def obsluga(praca: Callable[..., bool], co: Any) -> Callable:
        def obsluz(ack, body, client):  # noqa: ANN001, ANN202  (Slack Bolt podaje argumenty po nazwach)
            ack()  # najpierw potwierdzenie (Slack czeka 3 s)
            praca(rozmowa, body, client, co)

        return obsluz

    app.action(re.compile(rf"^{OPCJA}_\d+$"))(obsluga(klik, OPCJA))
    app.action(ODMOW)(obsluga(klik, ODMOW))
    app.action(CICHO)(obsluga(klik, CICHO))
    app.action(re.compile(rf"^{TAK}_\d+$"))(obsluga(klik_czy_odpowiedz, True))
    app.action(NIE)(obsluga(klik_czy_odpowiedz, False))
