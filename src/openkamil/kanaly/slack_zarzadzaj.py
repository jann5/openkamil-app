"""Prowadzenie kanału w Slacku: wejście Kamila, założenie, ludzie, nazwa, temat, opis i przypięcia.

Każdy krok działa osobno i każdy umie powiedzieć, czego mu zabrakło. Gdy Slack nie dał Kamilowi uprawnienia, wynik mówi,
gdzie kliknąć: w aplikacji OpenKamil, jeśli ta wersja już o nie prosi, a w Slacku ręcznie, jeśli jeszcze nie prosi."""

from __future__ import annotations

import functools
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from slack_sdk.errors import SlackApiError

from openkamil.kanaly import slack_wpis
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANALY, KANALY_PRYWATNE, PRZYPIECIA, CZYTA_PRZYPIECIA = "channels:manage", "groups:write", "pins:write", "pins:read"
MAX_NAZWA, MAX_TEMAT = 80, 250
WEJDZ_ZAKRES = "channels:join"
PROWADZENIE = (WEJDZ_ZAKRES, KANALY, KANALY_PRYWATNE, CZYTA_PRZYPIECIA, PRZYPIECIA)


@dataclass(frozen=True)
class Krok:
    """Co robi (początek zdania w wyniku) i jak człowiek zrobi to sam. Polecenia z ukośnikiem działają w każdym
    języku Slacka."""

    co: str
    recznie: str
    zakres: tuple[str, str] = (KANALY, KANALY_PRYWATNE)  # kanał publiczny, kanał prywatny


ZALOZ = Krok("założenie kanału", "obok „Kanały” na pasku Slacka kliknąć plus i wpisać nazwę, a potem /invite @{kamil}")
WEJDZ = Krok("wejście na kanał", "napisać na kanale /invite @{kamil}", (WEJDZ_ZAKRES,) * 2)
DODAJ = Krok("dodanie osób", "napisać na kanale /invite @imię")
USUN = Krok("usunięcie osób z kanału", "napisać na kanale /remove @imię")
NAZWA = Krok("zmiana nazwy", "napisać na kanale /rename nowa-nazwa")
TEMAT = Krok("zmiana tematu", "napisać na kanale /topic nowy temat")
OPIS = Krok("zmiana opisu", "kliknąć nazwę kanału u góry i wpisać opis w szczegółach kanału")
PRZYPNIJ = Krok("przypięcie wiadomości", "przy wiadomości kliknąć trzy kropki i „Pin to channel”", (PRZYPIECIA,) * 2)
ODEPNIJ = Krok("odpięcie wiadomości", "przy wiadomości kliknąć trzy kropki i „Un-pin from channel”", (PRZYPIECIA,) * 2)
PRZYPIETE = Krok("lista przypiętych wiadomości", "kliknąć nazwę kanału u góry i przypięte", (CZYTA_PRZYPIECIA,) * 2)

_ZA_CO = {  # kod Slacka → co dalej; reszta dostaje zdanie ogólne z kodem
    "name_taken": "Kanał o tej nazwie już jest, może prywatny albo zarchiwizowany. Podaj inną nazwę",
    "invalid_name": "Slack nie przyjął tej nazwy. Podaj inną, z samych liter, cyfr i myślników",
    "invalid_name_specials": "Slack nie przyjął tej nazwy. Podaj inną, z samych liter, cyfr i myślników",
    "restricted_action": "Ustawienia tego Slacka pozwalają na to tylko wybranym osobom. Poproś administratora Slacka",
    "user_is_restricted": "Ustawienia tego Slacka nie pozwalają na to dla gościa. Zrobi to administrator Slacka",
    "ura_max_channels": "Ten gość może być tylko na jednym kanale. Zmieni to administrator Slacka",
    "not_authorized": "Slack pozwala zmienić nazwę tylko temu, kto kanał założył, albo administratorowi",
    "is_archived": "Ten kanał jest zarchiwizowany. Najpierw niech ktoś go przywróci: ustawienia kanału w Slacku",
    "cant_kick_self": "Sam siebie z kanału nie usunę. Człowiek napisze tam /remove @{kamil}",
    "cant_kick_from_general": "Z głównego kanału Slack nikogo nie usuwa",
    "cant_invite_self": "Kamil już jest na tym kanale",
    "method_not_supported_for_channel_type": "Na kanał prywatny nie wejdę sam. Osoba z tego kanału napisze tam "
    "/invite @{kamil}",
    "user_not_found": "Slack nie zna tej osoby",
    "cant_invite": "Slack nie pozwala dodać tej osoby do tego kanału",
    "not_pinnable": "Tej wiadomości Slack nie pozwala przypiąć",
    "too_many_pins": "Na kanale jest już najwięcej przypięć, ile Slack przyjmuje. Najpierw odepnij którąś",
    "message_not_found": "Nie ma już takiej wiadomości na tym kanale. Sprawdź link",
    "bad_timestamp": "Nie ma takiej wiadomości na tym kanale. Sprawdź link",
    "ratelimited": "Slack prosi o chwilę przerwy. Spróbuj jeszcze raz za minutę",
}


class Nie(Exception):  # noqa: N818  (po polsku, jak reszta: krok się nie udał)
    """Jeden krok się nie udał. `str(...)` mówi, czego nie ma i co kliknąć. `kod`: błąd Slacka."""

    def __init__(self, kod: str, tekst: str):
        super().__init__(tekst)
        self.kod = kod


@functools.cache
def _manifest() -> str:
    from openkamil.podlaczenie import MANIFEST

    return MANIFEST.read_text(encoding="utf-8")


def prosi_o(zakres: str) -> bool:
    """Czy ta wersja Kamila prosi Slacka o to uprawnienie. Bez tego ponowne dodanie do Slacka nic nie zmienia."""
    return re.search(rf"^\s*-\s*{re.escape(zakres)}\s*(?:#.*)?$", _manifest(), re.M) is not None


def brakuje(client: Any) -> list[str]:
    """Czego Kamilowi brak w tym Slacku do prowadzenia kanałów. Pyta Slacka za każdym razem, bo po „Allow” odpowiedź ma być
    od razu nowa, i tę samą odpowiedź zapisuje dla narzędzi. Pusto także wtedy, gdy Slack nie odpowie albo ta wersja
    Kamila o to nie prosi: nie ma czego klikać."""
    from openkamil.kanaly import slack_nadawca

    try:
        ma = slack_nadawca.zakresy(r := client.auth_test())
        slack_nadawca.przyjmij(client, r)
    except Exception as e:  # noqa: BLE001  (podpowiedź w ustawieniach; Kamil działa i bez niej)
        log.info("uprawnienia Kamila do kanałów: %s", type(e).__name__)
        return []
    return [z for z in PROWADZENIE if z not in ma and prosi_o(z)] if ma else []


def _imie_kamila(client: Any) -> str:
    from openkamil.kanaly.slack_szukaj import _kim

    try:
        return _kim(client).nazwa
    except Exception:  # noqa: BLE001  (samo imię do polecenia /invite)
        return "Kamil"


def brak_zakresu(client: Any, krok: Krok, prywatny: bool) -> str:
    zakres = krok.zakres[prywatny]
    recznie = krok.recznie.format(kamil=_imie_kamila(client))
    poczatek = f"Slack nie dał Kamilowi uprawnienia {zakres}. "
    if prosi_o(zakres):
        return (
            poczatek
            + tu(
                "Administrator Slacka może je dać: w aplikacji OpenKamil dodaj Kamila do Slacka ponownie i kliknij "
                "„Zezwól”."
            )
            + f" Od razu może to zrobić sama osoba: {recznie}"
        )
    return (
        f"{poczatek}Ta wersja Kamila jeszcze o nie nie prosi, więc ponowne dodanie go do Slacka tego nie zmieni. "
        f"Powiedz osobie, jak zrobi to sama: {recznie}"
    )


def _nie(client: Any, krok: Krok, prywatny: bool, e: Exception) -> Nie:
    if not isinstance(e, SlackApiError):
        log.warning("kanał w Slacku: nie wiadomo, czy przeszło: %s", krok.co, exc_info=e)
        return Nie("", "Slack nie odpowiedział, więc nie wiadomo, czy to przeszło. Sprawdź przez slack_kanal_pokaz")
    kod = slack_wpis._kod(e)
    log.info("kanał w Slacku: nie przeszło: %s: %s", krok.co, kod)
    if kod in ("missing_scope", "no_permission", "not_allowed_token_type"):
        return Nie(kod, brak_zakresu(client, krok, prywatny))
    if kod in ("not_in_channel", "channel_not_found"):
        kamil = _imie_kamila(client)
        return Nie(kod, f"Kamila nie ma na tym kanale. Niech osoba napisze tam /invite @{kamil} i poprosi jeszcze raz")
    if kod in ("invalid_auth", "token_revoked", "account_inactive"):
        return Nie(kod, tu("Połączenie Kamila ze Slackiem wygasło. Dodaj go do Slacka ponownie w aplikacji OpenKamil"))
    if zdanie := _ZA_CO.get(kod):
        return Nie(kod, zdanie.format(kamil=_imie_kamila(client)))
    recznie = krok.recznie.format(kamil=_imie_kamila(client))
    return Nie(kod, f"Slack na to nie pozwolił (błąd: {kod or 'nieznany'}). Osoba może zrobić to sama: {recznie}")


def _zrob(client: Any, krok: Krok, prywatny: bool, metoda: str, dobrze: tuple[str, ...] = (), **pola: Any) -> Any:
    """`dobrze`: kody, które znaczą, że to, o co prosimy, już tak jest."""
    try:
        return getattr(client, metoda)(**pola)
    except Exception as e:
        if isinstance(e, SlackApiError) and slack_wpis._kod(e) in dobrze:
            return None
        raise _nie(client, krok, prywatny, e) from e


def czysta_nazwa(nazwa: str) -> str:
    """„Marketing i Social” → „marketing-i-social”: tak nazywa kanały sam Slack."""
    n = unicodedata.normalize("NFC", nazwa).strip().lstrip("#").lower()
    n = re.sub(r"-{2,}", "-", re.sub(r"[^\w-]+", "-", n)).strip("-")
    if not n:
        raise BladPamieci("nazwa kanału: podaj litery albo cyfry, np. „targi-berlin”")
    if len(n) > MAX_NAZWA:
        raise BladPamieci(f"nazwa kanału: najwyżej {MAX_NAZWA} znaków, a jest {len(n)}")
    return n


def _pamietaj_nazwe(client: Any, id_: str, nazwa: str) -> None:
    slack_wpis._nazwy[id_] = nazwa
    slack_wpis._listy.pop(id(client), None)  # następne „#nazwa” ma już trafić w nową


def zaloz(client: Any, nazwa: str, prywatny: bool) -> tuple[str, str]:
    """(numer, nazwa, jaką nadał Slack)."""
    r = _zrob(client, ZALOZ, prywatny, "conversations_create", name=nazwa, is_private=prywatny)
    k = r.get("channel") or {}
    _pamietaj_nazwe(client, k["id"], k.get("name") or nazwa)
    return k["id"], k.get("name") or nazwa


def wejdz(client: Any, kanal: str) -> None:
    from openkamil.kanaly import slack_dostep

    _zrob(client, WEJDZ, False, "conversations_join", ("already_in_channel",), channel=kanal)
    slack_dostep.po_wejsciu(client)


def dodaj(client: Any, kanal: str, prywatny: bool, osoby: dict[str, str]) -> tuple[list[str], dict[str, Nie]]:
    """`osoby`: numer → imię. (kto jest na kanale, kto nie i czemu). Slack odrzuca całą grupę przez jedną osobę, więc
    po odmowie próbujemy każdej osobno."""

    def zapros(numery: list[str]) -> None:
        _zrob(
            client,
            DODAJ,
            prywatny,
            "conversations_invite",
            ("already_in_channel",) if len(numery) == 1 else (),
            channel=kanal,
            users=",".join(numery),
        )

    return _po_jednym(osoby, zapros, razem=True)


def usun(client: Any, kanal: str, prywatny: bool, osoby: dict[str, str]) -> tuple[list[str], dict[str, Nie]]:
    def wypros(numery: list[str]) -> None:
        _zrob(client, USUN, prywatny, "conversations_kick", ("not_in_channel",), channel=kanal, user=numery[0])

    return _po_jednym(osoby, wypros, razem=False)


def _po_jednym(osoby: dict[str, str], zrob: Any, *, razem: bool) -> tuple[list[str], dict[str, Nie]]:
    if razem and len(osoby) > 1:
        try:
            zrob(list(osoby))
        except Nie as e:
            if e.kod in ("missing_scope", "no_permission", "not_in_channel", "channel_not_found", "is_archived", ""):
                return [], dict.fromkeys(osoby.values(), e)
        else:
            return list(osoby.values()), {}
    sa, nie = [], {}
    for id_, imie in osoby.items():
        try:
            zrob([id_])
        except Nie as e:
            nie[imie] = e
        else:
            sa.append(imie)
    return sa, nie


def nazwij(client: Any, kanal: str, prywatny: bool, nazwa: str) -> str:
    r = _zrob(client, NAZWA, prywatny, "conversations_rename", channel=kanal, name=nazwa)
    nowa = ((r or {}).get("channel") or {}).get("name") or nazwa
    _pamietaj_nazwe(client, kanal, nowa)
    return nowa


def temat(client: Any, kanal: str, prywatny: bool, tekst: str) -> None:
    _zrob(client, TEMAT, prywatny, "conversations_setTopic", channel=kanal, topic=tekst)


def opis(client: Any, kanal: str, prywatny: bool, tekst: str) -> None:
    _zrob(client, OPIS, prywatny, "conversations_setPurpose", channel=kanal, purpose=tekst)


def przypnij(client: Any, kanal: str, ts: str) -> None:
    _zrob(client, PRZYPNIJ, False, "pins_add", ("already_pinned",), channel=kanal, timestamp=ts)


def odepnij(client: Any, kanal: str, ts: str) -> None:
    _zrob(client, ODEPNIJ, False, "pins_remove", ("no_pin", "not_pinned"), channel=kanal, timestamp=ts)


def przypiete(client: Any, kanal: str) -> list[dict]:
    r = _zrob(client, PRZYPIETE, False, "pins_list", channel=kanal)
    return [x["message"] for x in r.get("items") or [] if x.get("message")]
