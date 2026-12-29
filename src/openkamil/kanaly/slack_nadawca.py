"""Specjalista jako nadawca w Slacku: przy jego wiadomości widać „Księgowość (Kamil)” i ikonę.

Działa, gdy Kamil ma w tym Slacku zakres `chat:write.customize`. Bez zakresu, przy błędzie i zawsze wtedy, gdy nie ma
pewności, wiadomość idzie jak dotąd: od Kamila, z nazwą specjalisty w treści.

Zasady:
- „(Kamil)” stoi w nazwie zawsze: to program, nie człowiek.
- Nazwa podobna do imienia albo nazwiska kogoś z tego Slacka zostaje w treści, a nadawcą jest Kamil.
- Prywatny specjalista poza swoją rozmową nie pokazuje nazwy ani w nadawcy, ani w treści.
- Slack nie pozwala zmienić nadawcy przy edycji (`chat.update`) ani usunąć wiadomości z własnym nadawcą
  (`chat.delete`), dlatego postęp pracy i miejsce w kolejce pisze sam Kamil.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import Any

from slack_sdk.errors import SlackApiError

from openkamil import przeczytane, seria
from openkamil.rozmowa.model import Miejsce, Nadawca

log = logging.getLogger(__name__)

ZAKRES = "chat:write.customize"
DOPISEK = " (Kamil)"
WAZNE_S = 600
WAZNE_BLAD_S = 60
SWIEZE_S = 30  # „nie ma uprawnienia” sprzed dłuższej chwili sprawdzamy jeszcze raz: ktoś mógł je właśnie dać
MAX_WIADOMOSCI = 2000
# Slack nic nie wysłał, bo nie zna albo nie przyjmuje własnego nadawcy. Inne błędy nie są powodem do ponowienia.
ODMOWY = frozenset(
    {"missing_scope", "no_permission", "invalid_arguments", "invalid_arg_name", "not_allowed_token_type"}
)
_ETYKIETA = re.compile(r"\*\*([^*\n]{2,40}):\*\*\s*")
_OPIS_PRZY_IMIENIU = re.compile(r"\s[-–—/]\s|[(\[|,]")


@dataclass(frozen=True)
class Podpis:
    pola: dict[str, str] = field(default_factory=dict)  # username i icon_emoji; puste: pisze Kamil
    nazwa: str = ""  # do zdjęcia z treści, bo widać ją przy wiadomości albo nie wolno jej tu pokazać

    def tekst(self, tekst: str) -> str:
        return bez_nazwy(tekst, self.nazwa)


ZWYKLY = Podpis()


@dataclass(frozen=True)
class _Kim:
    osoba: str = ""
    bot: str = ""
    zakresy: frozenset[str] = frozenset()


_blokada = threading.Lock()
_kim_: dict[tuple, tuple[float, _Kim, float]] = {}  # (ważne do, kto, kiedy czytane)
_odmowy: dict[tuple, float] = {}
_wyslane: OrderedDict[tuple, str] = OrderedDict()  # wiadomość -> nazwa zdjęta z jej treści


def bez_nazwy(tekst: str, nazwa: str) -> str:
    """Treść bez „**Księgowość:**”; słowa programu przed nazwą („Używam konta zapasowego.”) zostają."""
    if not nazwa:
        return tekst
    m = re.search(rf"\*\*{re.escape(nazwa)}:\*\*(\s*)", tekst)
    if m is None:
        return tekst
    return tekst[: m.start()] + ("\n\n" if m.start() and "\n" in m[1] else "") + tekst[m.end() :]


def _klucz(client: Any) -> tuple:
    return (str(getattr(client, "base_url", "")), str(getattr(client, "token", "") or id(client)))


def zakresy(r: Any) -> frozenset[str]:
    """Uprawnienia, które Slack podaje przy każdej odpowiedzi."""
    naglowki = {str(n).lower(): v for n, v in (getattr(r, "headers", None) or {}).items()}
    v = naglowki.get("x-oauth-scopes") or ""
    v = ",".join(v) if isinstance(v, list | tuple) else str(v)
    return frozenset(x.strip() for x in v.split(",") if x.strip())


def _kim(client: Any) -> _Kim:
    """Kim jest Kamil w tym Slacku i na co mu pozwolono (nagłówek `x-oauth-scopes` przy auth.test)."""
    with _blokada:
        if (z := _kim_.get(_klucz(client))) and z[0] > time.monotonic():
            return z[1]
    return _czytaj(client)


def _czytaj(client: Any) -> _Kim:
    try:
        return przyjmij(client, client.auth_test())
    except Exception as e:  # noqa: BLE001 (własny nadawca to wygląd; bez niego wiadomość i tak idzie)
        log.info("uprawnienia Kamila w Slacku: %s", type(e).__name__)
    k, teraz = _klucz(client), time.monotonic()
    with _blokada:  # chwilowy błąd nie zabiera uprawnień, o których już wiemy
        kim = _kim_[k][1] if k in _kim_ else _Kim()
        _kim_[k] = (teraz + WAZNE_BLAD_S, kim, teraz)
    return kim


def przyjmij(client: Any, r: Any) -> _Kim:
    """Zapisuje odpowiedź auth.test, także tę, o którą ktoś zapytał z innego powodu."""
    return _zapisz_kim(client, _Kim(str(r.get("user_id") or ""), str(r.get("bot_id") or ""), zakresy(r)))


def nowe_zakresy(client: Any, ma: frozenset[str]) -> None:
    """Uprawnienia podane przez Slacka przy innej odpowiedzi. Kogo dotyczą, wiemy z auth.test, więc bez niego czekamy."""
    with _blokada:
        z = _kim_.get(_klucz(client))
    if ma and z is not None and z[1].osoba:
        _zapisz_kim(client, replace(z[1], zakresy=ma))


def _zapisz_kim(client: Any, kim: _Kim) -> _Kim:
    k, teraz = _klucz(client), time.monotonic()
    with _blokada:
        dawne = _kim_[k][1].zakresy if k in _kim_ else None
        if not kim.zakresy and dawne:
            kim = replace(kim, zakresy=dawne)  # odpowiedź bez nagłówka nic nie mówi o uprawnieniach
        _kim_[k] = (teraz + WAZNE_S, kim, teraz)
        zmiana = dawne is not None and dawne != kim.zakresy
        if zmiana:
            _odmowy.pop(k, None)
    if zmiana:
        from openkamil.kanaly import slack_uprawnienia

        log.info("uprawnienia Kamila w Slacku zmieniły się")
        slack_uprawnienia.zapomnij_skutki()
    return kim


def swieze(client: Any) -> _Kim:
    """Jak `_kim`, ale z odpowiedzi Slacka nie starszej niż SWIEZE_S. Do pytań, na które zapis odpowiada „nie ma”."""
    with _blokada:
        if (z := _kim_.get(_klucz(client))) and time.monotonic() - z[2] < SWIEZE_S:
            return z[1]
    return _czytaj(client)


def ma(client: Any, zakres: str) -> bool:
    """Czy Kamil ma to uprawnienie. „Tak” z zapisu, „nie” dopiero po sprawdzeniu w Slacku."""
    return zakres in _kim(client).zakresy or zakres in swieze(client).zakresy


def zapomnij() -> None:
    with _blokada:
        _kim_.clear()
        _odmowy.clear()


def _wstrzymany(client: Any) -> bool:
    with _blokada:
        return _odmowy.get(_klucz(client), 0) > time.monotonic()


def ma_zakres(client: Any) -> bool:
    if _wstrzymany(client):
        swieze(client)  # nowe uprawnienia zdejmują zapisaną odmowę
    return not _wstrzymany(client) and ma(client, ZAKRES)


# --- podobieństwo do ludzi --------------------------------------------------------------------------------------------
def _slowa(t: str) -> list[str]:
    return [x for x in re.split(r"[\W_]+", seria.klucz(t)) if len(x) >= 3]


def _podobne(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.85)


def jak_osoba(nazwa: str, imiona: Iterable[str]) -> bool:
    """Czy nazwę specjalisty można wziąć za kogoś z tych osób. Dopisek przy imieniu („Ania – Księgowość”) to nie imię."""
    moje = _slowa(nazwa)
    razem = "".join(moje)
    for i in imiona:
        czyjes = _slowa(_OPIS_PRZY_IMIENIU.split(i, maxsplit=1)[0])
        if any(_podobne(a, b) for a in moje for b in czyjes):
            return True
        if len(czyjes) > 1 and _podobne(razem, "".join(czyjes)):
            return True
    return False


def _mieszane_pisma(nazwa: str) -> bool:
    """„Аnna” z rosyjskim „А” wygląda jak imię, a porównanie liter tego nie złapie."""
    return len({unicodedata.name(z, "?").split()[0] for z in nazwa if z.isalpha()}) > 1


def przeszkoda(client: Any, nazwa: str) -> str | None:
    """Czemu wiadomości tego specjalisty nie pójdą pod jego nazwą: "zakres", "osoba" (podobna nazwa) albo
    "nie wiadomo" (Slack nie pokazał listy osób). None: pójdą."""
    from openkamil.kanaly import slack_wpis

    if not ma_zakres(client):
        return "zakres"
    if _mieszane_pisma(nazwa):
        return "osoba"
    if (ludzie := slack_wpis._lista_ludzi(client)) is None:
        return "nie wiadomo"
    return "osoba" if jak_osoba(nazwa, (i for o in ludzie for i in slack_wpis._imiona(o))) else None


# --- wysyłanie --------------------------------------------------------------------------------------------------------
def ustal(client: Any, m: Miejsce) -> Podpis:
    n: Nadawca | None = getattr(m, "nadawca", None)
    if n is None:
        return ZWYKLY
    if n.tylko_w is not None and n.tylko_w != m.rozmowa:
        return Podpis({}, n.nazwa)
    try:
        if przeszkoda(client, n.nazwa) is not None:
            return ZWYKLY
    except Exception:
        log.warning("własny nadawca w Slacku", exc_info=True)
        return ZWYKLY
    pola = {"username": n.nazwa + DOPISEK}
    if n.ikona:
        pola["icon_emoji"] = f":{n.ikona}:"
    return Podpis(pola, n.nazwa)


def nadaj[R](client: Any, m: Miejsce, wyslij: Callable[[Podpis], R], tekst: str | None = None) -> R:
    """Wysyła pod nazwą specjalisty, a gdy Slack odmówi takiego nadawcy, jeszcze raz jako Kamil. `tekst`: treść, w
    której stoi nazwa; bez niej w treści podpisujemy Kamilem, bo to słowa programu."""
    p = ustal(client, m)
    if p.pola and tekst is not None and bez_nazwy(tekst, p.nazwa) == tekst:
        p = ZWYKLY
    if not p.pola:
        return wyslij(p)
    try:
        return wyslij(p)
    except SlackApiError as e:
        kod = e.response.get("error") if e.response is not None else None
        if kod not in ODMOWY:
            raise
        log.warning("Slack nie przyjął własnego nadawcy (%s), piszę jako Kamil", kod)
        wynik = wyslij(ZWYKLY)
        with _blokada:
            _odmowy[_klucz(client)] = time.monotonic() + WAZNE_S
        return wynik


def wyslij_tekst(client: Any, m: Miejsce, tekst: str, wyslij: Callable[[Podpis], Any]) -> str | None:
    """Wiadomość z treścią: zwraca jej numer i pamięta, co zdjęto z treści, dla późniejszych poprawek."""
    uzyty = [ZWYKLY]

    def raz(p: Podpis) -> Any:
        uzyty[0] = p
        return wyslij(p)

    r = nadaj(client, m, raz, tekst)
    przeczytane.prywatna_z(r.get("channel"), m.rozmowa)  # wpis do osoby: Slack podaje, która to rozmowa
    ts = r.get("ts")
    if ts and _ETYKIETA.search(tekst):
        _zapamietaj(client, m.rozmowa, ts, uzyty[0].nazwa)
    return ts


def _zapamietaj(client: Any, rozmowa: str, ts: str, nazwa: str) -> None:
    with _blokada:
        _wyslane[(_klucz(client), rozmowa, ts)] = nazwa
        while len(_wyslane) > MAX_WIADOMOSCI:
            _wyslane.popitem(last=False)


def do_poprawki(client: Any, m: Miejsce, ts: str, tekst: str) -> str:
    """Treść z dziennika (z nazwą) do edycji wysłanej wiadomości: bez nazwy, jeśli w wiadomości też jej nie ma."""
    if (e := _ETYKIETA.search(tekst)) is None:
        return tekst
    with _blokada:
        nazwa = _wyslane.get((_klucz(client), m.rozmowa, ts))
    if nazwa is None:  # po restarcie: patrzymy, co jest w Slacku
        try:
            r = client.conversations_replies(
                channel=m.rozmowa, ts=m.watek or ts, oldest=ts, latest=ts, inclusive=True, limit=2
            )
            w = next((x for x in r.get("messages") or [] if x.get("ts") == ts), None)
        except Exception as b:  # noqa: BLE001 (nazwa dwa razy to mniejszy kłopot niż brak poprawki)
            log.info("wiadomość do poprawki w Slacku: %s", type(b).__name__)
            return tekst
        if w is None:
            return tekst
        nazwa = "" if f"*{e[1]}:*" in str(w.get("text") or "") else e[1]
        _zapamietaj(client, m.rozmowa, ts, nazwa)
    return bez_nazwy(tekst, nazwa)


# --- czytanie rozmowy -------------------------------------------------------------------------------------------------
def z_autorem(client: Any, wiadomosci: list[dict]) -> list[dict]:
    """Wiadomość z własnym nadawcą nie ma w Slacku pola `user`, tylko numer bota. Uzupełniamy je, żeby Kamil w historii
    rozpoznał swoje słowa."""
    if not any(w.get("bot_id") and not w.get("user") for w in wiadomosci):
        return wiadomosci
    ja = _kim(client)
    if not (ja.osoba and ja.bot):
        return wiadomosci
    return [{**w, "user": ja.osoba} if w.get("bot_id") == ja.bot and not w.get("user") else w for w in wiadomosci]


def specjalista(w: dict) -> str:
    """Nazwa specjalisty, pod którą Kamil wysłał tę wiadomość; pusto, gdy pisał jako Kamil."""
    n = str(w.get("username") or "")
    return n.removesuffix(DOPISEK) if n.endswith(DOPISEK) else ""
