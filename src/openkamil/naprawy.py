"""Przycisk „Napraw”: co się rozłączyło i jedna wspólna droga naprawy dla Slacka, innych komunikatorów i aplikacji.

Rozłączyć może się konto AI, komunikator, skrzynka, aplikacja, Notion albo Confluence i przeglądarka. Każda z tych rzeczy
ma krótki `cel` (np. `ai:claude/default`, `poczta:ab12`, `aplikacja:github`, `slack`), a kliknięcie „Napraw” zawsze
robi to samo: najpierw próbujemy bez człowieka, a gdy trzeba się zalogować, na komputerze Kamila otwiera się okno od razu
w tym miejscu. Przycisku nie ma tam, gdzie nie ma okna aplikacji (serwer zespołu): zostaje instrukcja słowami."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from openkamil import dostepy
from openkamil.config import ustawienia
from openkamil.rozmowa.model import AKCJA_NAPRAW, Przycisk
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

NAPRAW = "Napraw"
KOMUNIKATORY = {"slack": "Slack", "teams": "Teams", "telegram": "Telegram", "discord": "Discord"}
USLUGI = {"notion": "Notion", "confluence": "Confluence"}
MIEJSCA = {**KOMUNIKATORY, **USLUGI, "ai": "konto AI", "poczta": "poczta", "przegladarka": "przeglądarka Kamila"}
PROGRAMY = "programy"  # tylko na własnym serwerze: jego system nie pozwala Kamilowi uruchamiać programów
_ADRES = re.compile(r"[^\s@<>()„”,;:]+@[^\s@<>()„”,;:]+")  # adres skrzynki w nazwie albo w zdaniu serwera
_DZIALA_MIMO = ("tresc", "zapis")  # komunikator działa, brakuje jednej zgody albo zapisu na dysku

_lock = threading.Lock()
_nie_dziala: set[str] = set()  # skrzynki, których dostawca nie przyjął: reszta ma swój stan zapisany u siebie
_w_zadaniu: ContextVar[list[str] | None] = ContextVar("kamil_do_naprawy", default=None)


@dataclass(frozen=True)
class Stan:
    """Jedna rozłączona rzecz: `cel` do przycisku, nazwa i zdanie dla człowieka."""

    cel: str
    nazwa: str
    opis: str


@dataclass(frozen=True)
class WynikNaprawy:
    """`dziala`: naprawione, przycisk może zniknąć. Inaczej zostaje, bo człowiek może kliknąć jeszcze raz."""

    dziala: bool
    tekst: str


# -- co się rozłączyło
def zepsute(cel: str) -> None:
    """Dostawca nie przyjął logowania. W trakcie zadania zapamiętuje to też zadanie, żeby dać przycisk pod odpowiedzią."""
    with _lock:
        _nie_dziala.add(cel)
    lista = _w_zadaniu.get()
    if lista is not None and cel not in lista:
        lista.append(cel)
    dostepy.zglos(cel, dostepy.Stan.ODMAWIA)


def sprawne(cel: str) -> None:
    with _lock:
        _nie_dziala.discard(cel)
    dostepy.dziala(cel)


@contextmanager
def pilnuj(cel: str) -> Iterator[None]:
    """Logowanie do `cel`: udane kasuje znacznik, odrzucone go stawia, a chwilowa awaria niczego nie zmienia."""
    try:
        yield
    except Exception as e:
        if getattr(e, "krok", None) == "zaloguj":
            zepsute(cel)
        raise
    sprawne(cel)


@contextmanager
def zbieraj(lista: list[str]) -> Iterator[None]:
    """W tym bloku rzeczy, które się rozłączyły, trafiają też do `lista` (zadania Kamila)."""
    znak = _w_zadaniu.set(lista)
    try:
        yield
    finally:
        _w_zadaniu.reset(znak)


def cel_ai(dostawca: str | None = None, konto: str | None = None) -> str:
    """Konto, które ma wrócić: to samo do ponownego logowania albo „ai”, gdy trzeba połączyć dowolne."""
    from openkamil.ai.logowanie import domyslna_usluga

    try:
        kid = domyslna_usluga().konto_do_ponownego(dostawca, konto)
    except Exception:  # noqa: BLE001  (okno i tak pokaże wszystkie konta)
        log.warning("konto AI do ponownego połączenia", exc_info=True)
        kid = None
    return f"ai:{kid}" if kid else "ai"


def _ai() -> Iterator[Stan]:
    from openkamil.ai.logowanie import domyslna_usluga

    if domyslna_usluga().konto_do_pracy() is not None:
        return
    cel = cel_ai()
    if cel == "ai":
        yield Stan(cel, nazwa(cel), "Nie mam połączonego konta AI.")
    else:
        yield Stan(cel, nazwa(cel), f"Połączenie z kontem {nazwa(cel)} wygasło.")


def _slack() -> Iterator[Stan]:
    from openkamil.kanaly.slack_centrala import centrala

    if problem := centrala().stan().get("problem"):
        opis = "Slack kieruje wiadomości do innego komputera." if problem == "inny_komputer" else _nie_dochodzi("Slack")
        yield Stan("slack", "Slack", opis)


def _teams() -> Iterator[Stan]:
    from openkamil.kanaly.teams_centrala import teams_centrala

    if teams_centrala().stan().get("problem"):
        yield Stan("teams", "Teams", _nie_dochodzi("Teams"))


def _boty() -> Iterator[Stan]:
    from openkamil.kanaly import discord_lokalny, telegram_lokalny

    for cel, m in (("telegram", telegram_lokalny.menedzer()), ("discord", discord_lokalny.menedzer())):
        s = m.stan()
        if s.get("bot") and s.get("blad") and s.get("krok") not in _DZIALA_MIMO:
            yield Stan(cel, KOMUNIKATORY[cel], _nie_dochodzi(KOMUNIKATORY[cel]))


def _nie_dochodzi(komunikator: str) -> str:
    return f"{komunikator} jest rozłączony, więc wiadomości do mnie nie dochodzą."


def _poczta() -> Iterator[Stan]:
    from openkamil.poczta import konta

    with _lock:
        zle = {c for c in _nie_dziala if c.startswith("poczta:")}
    for k in konta.lista() if zle else ():
        if f"poczta:{k.id}" in zle:
            yield Stan(f"poczta:{k.id}", k.adres, f"Poczta {k.adres} czeka na ponowne zalogowanie.")


def _aplikacje() -> Iterator[Stan]:
    from openkamil.aplikacje import rdzen

    for id_, r in rdzen.rekordy().items():
        if r.get("wygaslo"):
            n = str(r.get("nazwa") or id_)
            yield Stan(f"aplikacja:{id_}", n, f"Połączenie z {n} wygasło.")


def _uslugi() -> Iterator[Stan]:
    from openkamil.wiedza import uslugi

    for u in uslugi.stan():
        if u["wygaslo"] and u["id"] in USLUGI:
            yield Stan(u["id"], u["nazwa"], f"Połączenie z {u['nazwa']} wygasło.")


def _programy() -> Iterator[Stan]:
    if ustawienia().wlasny_serwer and _bez_programow():
        yield Stan(
            PROGRAMY,
            "Programy i strony",
            "Kamil nie uruchamia tu programów i nie otwiera stron, bo nie pozwala na to system Twojego serwera. Co zrobić, "
            "powie na serwerze polecenie: sudo openkamil status. Przy Docker Compose jest to opisane w pliku compose.yml.",
        )


def _bez_programow() -> bool:
    from openkamil import komputer

    return bool(getattr(ustawienia(), "komputer", True)) and not komputer.dostepny()


ZRODLA: dict[str, Callable[[], Iterator[Stan]]] = {
    "ai": _ai,
    "slack": _slack,
    "teams": _teams,
    "telegram": _boty,
    "discord": _boty,
    "poczta": _poczta,
    "aplikacja": _aplikacje,
    "notion": _uslugi,
    "confluence": _uslugi,
    PROGRAMY: _programy,
}


def _ze_zrodla(zrodlo: Callable[[], Iterator[Stan]]) -> list[Stan]:
    try:
        return list(zrodlo())
    except Exception:  # noqa: BLE001  (jedno chore źródło nie zabiera reszty listy)
        log.warning("stan połączeń: %s", zrodlo.__name__, exc_info=True)
        return []


def stany() -> list[Stan]:
    """Wszystko, co było połączone i teraz nie działa. Bez pytania dostawców przez sieć, więc można wołać często."""
    return [s for z in dict.fromkeys(ZRODLA.values()) for s in _ze_zrodla(z)]


def rozlaczona(cel: str) -> bool:
    """Czy ta rzecz była połączona i przestała działać (sam rodzaj, np. „poczta”: którakolwiek z nich)."""
    zrodlo = ZRODLA.get(cel.partition(":")[0])
    return zrodlo is not None and any(s.cel == cel or s.cel.partition(":")[0] == cel for s in _ze_zrodla(zrodlo))


def nazwa(cel: str, prywatnie: bool = True) -> str:
    """Jak człowiek nazywa tę rzecz: „ChatGPT”, adres skrzynki, nazwa aplikacji. We wspólnej rozmowie bez adresu, także
    takiego, który ktoś wpisał w nazwę aplikacji."""
    n = _nazwa(cel)
    return n if prywatnie or not _ADRES.search(n) else MIEJSCA.get(cel.partition(":")[0], "to połączenie")


def _bez_adresu(zdanie: str) -> str:
    """Powód od serwera poczty bez adresu skrzynki: „Skrzynka pocztowa ma…”, „dostępu do tej skrzynki…”."""
    return _ADRES.sub("tej skrzynki", re.sub(rf"\b([Ss]krzynka) {_ADRES.pattern}", r"\1 pocztowa", zdanie))


def _nazwa(cel: str) -> str:
    rodzaj, _, id_ = cel.partition(":")
    try:
        if rodzaj == "ai" and id_:
            from openkamil.ai.logowanie import DOSTAWCY

            return DOSTAWCY[id_.partition("/")[0]][1]
        if rodzaj == "poczta" and id_:
            from openkamil.poczta import konta

            return next(k.adres for k in konta.lista() if k.id == id_)
        if rodzaj == "aplikacja":
            from openkamil.aplikacje import rdzen

            return str((rdzen.rekord(id_) or {})["nazwa"])
    except (KeyError, StopIteration):
        pass
    return MIEJSCA.get(rodzaj, "to połączenie")


# -- przycisk i kliknięcie
def mozna() -> bool:
    """Czy Kamil pracuje w aplikacji na komputerze, więc ma okno, które może otworzyć."""
    u = ustawienia()
    return bool(u.przegladarka_most and u.przegladarka_klucz.get_secret_value())


def przycisk(cel: str) -> Przycisk | None:
    """„Napraw” do wiadomości w komunikatorze; None na serwerze bez okna aplikacji."""
    return Przycisk(NAPRAW, akcja=AKCJA_NAPRAW, wartosc=cel) if mozna() else None


def _most(metoda: str, sciezka: str, dane: dict | None = None) -> dict:
    from openkamil.przegladarka.aplikacja import zapytanie

    u = ustawienia()
    return zapytanie(u.przegladarka_most, u.przegladarka_klucz.get_secret_value(), metoda, sciezka, dane, czas=3)


def otworz(cel: str) -> bool:
    """Okno aplikacji na komputerze Kamila od razu w miejscu naprawy, z zaczętym logowaniem. False: nie dało się."""
    if not mozna():
        return False
    try:
        return _most("POST", "/napraw", {"co": cel}).get("ok") is True
    except Exception:  # noqa: BLE001  (aplikacja zamknięta albo zajęta: człowiek dostaje następny krok słowami)
        log.warning("okno naprawy %s nie otworzyło się", cel.partition(":")[0], exc_info=True)
        return False


def _nieobecny() -> bool:
    try:
        return _most("GET", "/obecnosc").get("nieobecny") is True
    except Exception:  # noqa: BLE001
        return False


def _samo(cel: str) -> tuple[bool, str | None]:
    """Naprawa bez człowieka: (czy działa, powód, gdy logowanie nic nie da). Sprawdza naprawdę, nie po znaczniku."""
    rodzaj, _, id_ = cel.partition(":")
    if rodzaj == "ai":
        from openkamil.ai.logowanie import domyslna_usluga

        dostawca, _, konto = id_.partition("/")
        return domyslna_usluga().konto_do_pracy(dostawca or None, konto or None) is not None, None
    if rodzaj in ("slack", "teams"):
        from openkamil.kanaly.slack_centrala import centrala
        from openkamil.kanaly.teams_centrala import teams_centrala

        s = (centrala() if rodzaj == "slack" else teams_centrala()).stan()
        if s.get("problem") == "przekaznik":  # logowanie jest dobre, brakuje internetu: nowe logowanie nic nie da
            centrala().polacz()
            return False, (
                tu(
                    f"Łączę się od nowa: {MIEJSCA[rodzaj]}. Jeśli za minutę dalej nie działa, sprawdź internet na komputerze "
                    "Kamila."
                )
            )
        return bool(s.get("polaczony") and not s.get("problem")), None
    if rodzaj in ("telegram", "discord"):
        from openkamil.kanaly import discord_lokalny, telegram_lokalny

        s = (telegram_lokalny if rodzaj == "telegram" else discord_lokalny).menedzer().stan()
        return bool(s.get("polaczony")), None
    if rodzaj == "poczta" and id_:
        from openkamil.poczta import imap, konta

        k = next((k for k in konta.lista() if k.id == id_), None)
        if k is None:
            return True, None
        try:
            with imap.Skrzynka(k, czas=10):
                return True, None
        except konta.BladSkrzynki as e:
            return False, str(e) if e.krok in ("poczekaj", "wlacz") else None
    if rodzaj == "aplikacja":
        from openkamil.aplikacje import rdzen

        if not id_:  # przycisk z Telegrama, na którym długie id się nie zmieściło
            return not rozlaczona(rodzaj), None
        if rdzen.rekord(id_) is None:
            return True, None
        d = rdzen.testuj(id_)
        return d.stan == "ok", None
    if rodzaj in USLUGI:
        return not rozlaczona(rodzaj), None
    if rodzaj == PROGRAMY:  # tu nie ma się do czego logować, więc zawsze z następnym krokiem
        return (
            (False, "Dalej nie działa. Na serwerze wpisz: sudo openkamil status.") if _bez_programow() else (True, None)
        )
    if rodzaj == "przegladarka":
        try:
            _most("GET", "/obecnosc")
            return True, None
        except Exception:  # noqa: BLE001
            return False, None
    return False, None


def _ruszaj() -> None:
    """Zlecenia, które czekają na konto AI, sprawdzają je teraz, a nie przy następnym obiegu."""
    from openkamil.kolejka import kolejka

    kolejka().sprawdz_konta_teraz()


def sprobuj(cel: str) -> tuple[bool, str | None]:
    """Naprawa bez człowieka: (czy już działa, co się dzieje, gdy nowe logowanie nic nie da). (False, None): trzeba się
    zalogować. Udana rusza zlecenia, które na to czekały."""
    try:
        dziala, powod = _samo(cel)
    except Exception:  # noqa: BLE001  (sprawdzenie się nie udało: okno pokaże, co jest nie tak)
        log.warning("sprawdzenie przed naprawą: %s", cel.partition(":")[0], exc_info=True)
        return False, None
    if dziala and cel.partition(":")[0] == "ai":
        _ruszaj()
    return dziala, powod


def napraw(cel: str, kto: str, prywatnie: bool = False) -> WynikNaprawy:
    """Kliknięcie „Napraw” przez `kto` (klucz „kanal:zespol:osoba” albo „wlasciciel” z aplikacji). Adres skrzynki jest w
    tekście tylko w rozmowie prywatnej: na kanale wynik zastępuje wiadomość, którą widzą wszyscy."""
    from openkamil.zgody import _jest_wlascicielem

    if cel.partition(":")[0] not in {*MIEJSCA, "aplikacja"}:
        return WynikNaprawy(False, "Ten przycisk jest już nieaktualny.")
    if not _jest_wlascicielem(kto):
        return WynikNaprawy(False, "To może naprawić tylko właściciel Kamila, bo trzeba zalogować się na jego konto.")
    dziala, powod = sprobuj(cel)
    co = nazwa(cel, prywatnie)
    if dziala:
        return WynikNaprawy(True, f"Już działa: {co}.")
    if powod:
        return WynikNaprawy(False, powod if prywatnie else _bez_adresu(powod))
    if not otworz(cel):
        return WynikNaprawy(
            False,
            tu(
                "Nie mogę otworzyć okna na komputerze Kamila. Otwórz tam aplikację OpenKamil i kliknij „Napraw” jeszcze raz."
            ),
        )
    tekst = tu(f"Otworzyłem na komputerze Kamila okno: {co}. Dokończ tam połączenie.")
    if cel.partition(":")[0] == "ai":
        tekst += " Gdy konto będzie połączone, wrócę do zleceń sam."
    if _nieobecny():
        tekst += " Okno poczeka, aż wrócisz do komputera."
    return WynikNaprawy(False, tekst)
