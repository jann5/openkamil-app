"""Co telefon może robić na ekranach aplikacji: ta sama treść co w oknie na komputerze, ale tylko z zamkniętej listy.

Telefon pokazuje te same ekrany co okno aplikacji (rozmowy, Pliki, Zaplanowane, Panele i karta klienta, Pamięć, Firma,
Umiejętności, Zgody). Żądanie ekranu jedzie zaszyfrowane przez przekaźnik (telefon.py), a komputer pyta o nie sam siebie
pod własnym lokalnym adresem. Dzięki temu sprawdzanie danych, błędy i język są takie same jak w oknie.

Lista jest zamknięta: czego na niej nie ma, tego telefon nie zrobi. Nie ma na niej logowania kont AI, tokenów
komunikatorów, haseł, poczty, parowania telefonów, wylogowania, „Usuń moje dane” ani zmiany swobody Kamila.

Na serwerze jednej osoby nie ma okna aplikacji, więc urządzenie właściciela sparowane przez jego konto na
stronie dostaje jeszcze DOZWOLONE_NA_SERWERZE: połączenie konta AI (na własnym serwerze także adres modelu w jego sieci), Slacka, Teams, Telegrama i Discorda, pocztę (skrzynki
właściciela, skrzynkę Kamila, logowanie na stronie poczty), kalendarz, przełączniki „bez pytania”, podłączane aplikacje,
Notion i Confluence, bazy danych oraz listę urządzeń z odłączaniem. Kod bota i hasło aplikacji jadą zaszyfrowane kluczem tej pary, a serwer zapisuje je od razu zaszyfrowane.
Nowego urządzenia z tej listy dodać się nie da: parowanie idzie tylko przez konto na stronie. Nie ma też na niej logowania
do poczty przez OAuth: wraca ono pod adres tego samego komputera, którego przy serwerze nie ma."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from openkamil.config import ustawienia
from openkamil.jezyk_okna import po_angielsku
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

CZAS_ODPOWIEDZI_S = 40  # telefon czeka 45 s, więc zdąży dostać zdanie o błędzie zamiast ciszy
MAX_SCIEZKA = 2000
MAX_ODPOWIEDZ = 8 * 1024 * 1024  # większej odpowiedzi telefon nie dostanie (jest w aplikacji na komputerze)
NA_KOMPUTERZE = "na_komputerze"  # X-Krok: okno Kamila z innego komputera mówi wtedy, na którym to zrobić
TYLKO_NA_KOMPUTERZE = tu("To zrobisz w aplikacji OpenKamil na komputerze.")
NIE_NA_SERWERZE = "Tego nie da się jeszcze zrobić na serwerze."
ZA_DUZA = tu("Odpowiedź jest za duża dla telefonu. Zobacz ją w aplikacji OpenKamil na komputerze.")
ZA_DUZA_SERWER = "Jest tego za dużo, żeby pokazać tutaj. Napisz do Kamila, czego szukasz, a wybierze to dla Ciebie."
MILCZY = "Kamil nie odpowiedział. Spróbuj jeszcze raz za chwilę."

_NR = r"[0-9]{1,12}"
_ROZMOWA = r"[A-Za-z0-9_-]{1,64}"
_FORMULARZ = "/formularze/[A-Za-z0-9_-]{1,40}"
_KOMPUTER = "/drugi-komputer/przyjmuje/[0-9a-f]{16}"
# metoda -> dozwolone ścieżki pod /ai (całe, bez parametrów po „?”)
DOZWOLONE: dict[str, tuple[str, ...]] = {
    "GET": (
        "/limity",
        "/pliki",
        "/podpowiedz-serwera",
        "/rutyny",
        "/rutyny/kanaly",
        "/pamiec",
        f"/pamiec/fakty/{_NR}/historia",
        "/pamiec/procedury/historia",
        "/pamiec/pliki",
        "/pamiec/kopia",
        "/firma",
        "/firma/historia",
        "/umiejetnosci",
        "/umiejetnosci/gotowe",
        "/specjalisci/gotowi",
        "/specjalisci/prowadzi",  # sama nazwa przy rozmowie z tej aplikacji
        "/zgody",
        "/zgody/swoboda",
        "/zgody/dziennik",
        "/zlecenia/przerwane",
        "/dane/konto",
        "/rozmowy/(spis|tresc)",
        f"/zlecenie/{_ROZMOWA}/postep",
        f"/zadania/{_NR}",
        f"/panele(/{_NR}(/raport)?)?",
        "/klienci(/karta)?",
        _FORMULARZ,  # także „osoby”
        "/drugi-komputer",
    ),
    "POST": (
        f"{_FORMULARZ}(/wypelniam)?",
        "/podpowiedz-serwera",
        "/rozmowy",
        f"/zlecenie/{_ROZMOWA}/zatrzymaj",
        f"/zlecenia/{_ROZMOWA}/dopisek",
        "/rutyny",
        f"/rutyny/{_NR}/(wstrzymaj|wznow|zmien|pliki/do-zlecenia)",
        "/pamiec/fakty",
        f"/pamiec/fakty/{_NR}(/(zapomnij|cofnij|zakres|zrobione|przypnij))?",
        "/pamiec/procedury(/przywroc)?",
        "/pamiec/pliki(/cofnij)?",
        "/pamiec/kopia/(wczytaj|odswiez)",
        "/firma(/cofnij)?",
        "/firma/cennik(/cofnij)?",
        f"/firma/cennik/{_NR}/przywroc",
        "/umiejetnosci(/import)?",
        "/umiejetnosci/gotowe/[a-z0-9-]{1,80}",
        f"/umiejetnosci/{_NR}/wlaczona",
        "/specjalisci/gotowi/[a-z0-9-]{1,80}",
        f"/zgody/{_NR}/cofnij",
        f"/zadania/{_NR}/(zatrzymaj|zmien)",
        f"/zlecenia/{_NR}/dokoncz",
        f"/panele/{_NR}/(odswiez|usun|przywroc|cofnij)",
        f"/listy/{_NR}/(wiersz|cofnij)",  # odhaczenie kroku na karcie klienta; samego ekranu list telefon nie ma
        f"{_KOMPUTER}/potwierdz",
        "/drugi-komputer/zadania/zatrzymaj",
    ),
    "PUT": ("/dane/konto",),
    "DELETE": (
        f"/rutyny/{_NR}",
        f"/pamiec/fakty/{_NR}",
        f"/firma/cennik/{_NR}",
        f"/umiejetnosci/{_NR}",
        "/specjalisci/gotowi/[a-z0-9-]{1,80}",
        f"/rozmowy/{_ROZMOWA}",
        _KOMPUTER,
    ),
}
_AI = "(claude|chatgpt|copilot|gemini|cursor|grok)"
_KOM = "(slack|teams|telegram|discord)"
_SKRZYNKA = "(?!(?:oauth|przegladarka)$)[a-z0-9-]{1,80}"  # tak wygląda id z poczta.konta.nowe_id
_STRONA_POCZTY = "/poczta/przegladarka/(gmail|outlook)"
_APLIKACJA = "[a-z0-9_]{1,40}"  # id z aplikacje.rdzen._nowe_id
_USLUGA_WIEDZY = "/wiedza/uslugi/(notion|confluence)"
_BAZA = "/bazy/b[0-9a-f]{12}"  # id z bazy.polaczenia
_PROSBA = "/prosby/[A-Za-z0-9_-]{1,40}"
DOZWOLONE_NA_SERWERZE: dict[str, tuple[str, ...]] = {
    "GET": (
        "",
        "/konta",
        f"/({_AI}|lokalny)/(status|modele)",
        "/lokalne/adres",
        "/slack(/uprawnienia)?",
        "/teams",
        "/telegram",
        "/discord",
        f"/komunikatory/{_KOM}",
        "/oddaj/slack",
        "/zespol",
        "/telefon",
        "/poczta",
        "/poczta/przegladarka",
        f"/poczta/{_SKRZYNKA}/(stan|podpis)",
        "/email",
        "/kalendarz",
        "/naprawy",
        "/aplikacje",
        "/wiedza/uslugi",
        "/bazy",
        f"/listy(/{_NR}(/plik)?)?",
        f"/rutyny/{_NR}/(przypominanie|odpowiedzi)",
    ),
    "POST": (
        f"/{_AI}/(logowanie|kod)",
        "/lokalne/adres",
        "/slack/dodaj",
        "/pokaz(/[A-Za-z0-9_-]{32}/(strona|obraz|ruch|koniec))?",
        "/teams/dodaj",
        "/telegram",
        "/discord(/ponow)?",
        "/zespol/wlasciciel",
        "/poczta",
        _STRONA_POCZTY,
        "/email/(skrzynka|wylacz)",
        "/kalendarz",
        "/naprawy",
        "/aplikacje(/powrot)?",
        f"/aplikacje/{_APLIKACJA}/(zaloguj|testuj)",
        f"{_USLUGA_WIEDZY}/polacz",
        "/bazy(/sprawdz)?",
        f"{_BAZA}/sprawdz",
        f"{_PROSBA}/(polacz|wznow)",
        f"/listy/{_NR}/(wiersz(/usun)?|usun|przywroc|cofnij)",
        f"/rutyny/{_NR}/odpowiedzi/zakoncz",
    ),
    "PUT": (
        f"/komunikatory/{_KOM}",
        "/oddaj/slack",
        "/zgody/swoboda",
        "/email",
        f"/aplikacje/{_APLIKACJA}(/klucz)?",
        _USLUGA_WIEDZY,
    ),
    "PATCH": (f"/poczta/{_SKRZYNKA}", _BAZA),
    "DELETE": (
        f"/{_AI}/logowanie",
        "/lokalne/adres/[a-z]{1,20}",
        "/slack",
        "/teams",
        "/telegram",
        "/discord",
        "/telefon/[0-9a-f]{16}",
        f"/poczta/{_SKRZYNKA}",
        _STRONA_POCZTY,
        "/email/skrzynka",
        "/kalendarz/[0-9a-f]{12}",
        f"/aplikacje/{_APLIKACJA}",
        _USLUGA_WIEDZY,
        _BAZA,
    ),
}
# Tylko gdy Kamil działa na serwerze: tam prośby o pomoc na stronie nie ma gdzie indziej dokończyć (zdalnie.py).
NA_SERWERZE: dict[str, tuple[str, ...]] = {
    "GET": (r"/prosby/[A-Za-z0-9_-]{1,40}",),
    "POST": (r"/prosby/[A-Za-z0-9_-]{1,40}/(koniec|wznow)",),
}


def _wzory(lista: dict[str, tuple[str, ...]]) -> dict[str, re.Pattern[str]]:
    return {m: re.compile("|".join(f"(?:{s})" for s in sciezki)) for m, sciezki in lista.items()}


_WZORY, _WZORY_WLASCICIELA, _WZORY_SERWERA = _wzory(DOZWOLONE), _wzory(DOZWOLONE_NA_SERWERZE), _wzory(NA_SERWERZE)
_PARAMETRY = re.compile(r"[A-Za-z0-9%_.~+=&*!'()-]*")


@dataclass(frozen=True)
class Odpowiedz:
    status: int
    tresc: bytes = b""
    krok: str | None = None


# (metoda, ścieżka z parametrami, ciało JSON albo None, język) -> odpowiedź serwera Kamila
Api = Callable[[str, str, object, str], Odpowiedz]


def dozwolone(metoda: object, sciezka: object, wlasciciel_serwera: bool = False) -> bool:
    """Czy telefon może wysłać takie żądanie. Porównujemy całą ścieżkę, więc `..`, `%2f` i dopiski odpadają."""
    if not isinstance(metoda, str) or not isinstance(sciezka, str) or len(sciezka) > MAX_SCIEZKA:
        return False
    droga, _, parametry = sciezka.partition("?")
    if not _PARAMETRY.fullmatch(parametry):
        return False

    def pasuje(lista: dict[str, re.Pattern[str]]) -> bool:
        return bool((w := lista.get(metoda)) and w.fullmatch(droga))

    if pasuje(_WZORY) or (wlasciciel_serwera and pasuje(_WZORY_WLASCICIELA)):
        return True
    return pasuje(_WZORY_SERWERA) and _zdalna_przegladarka()


def _zdalna_przegladarka() -> bool:
    from openkamil.przegladarka import zdalnie

    return zdalnie.dziala()


def zapytaj_siebie(metoda: str, sciezka: str, cialo: object, jezyk: str) -> Odpowiedz:
    """To samo żądanie, które wysłałoby okno aplikacji, tylko z tego komputera na jego własny lokalny adres."""
    import httpx2

    from openkamil import narzedzia

    baza = narzedzia.adres_serwera()
    if baza is None:
        return blad(503, MILCZY, jezyk)
    naglowki = {"X-OpenKamil": "1", "Accept-Language": "en" if jezyk == "en" else "pl"}
    try:
        with httpx2.Client(timeout=CZAS_ODPOWIEDZI_S, trust_env=False, follow_redirects=False) as klient:
            r = klient.request(
                metoda, f"{baza}/ai{sciezka}", headers=naglowki, **({} if cialo is None else {"json": cialo})
            )
    except httpx2.HTTPError as e:
        log.info("telefon: serwer Kamila nie odpowiedział na %s (%s)", metoda, type(e).__name__)
        return blad(503, MILCZY, jezyk)
    if len(r.content) > MAX_ODPOWIEDZ:
        if ustawienia().serwer_osoby:
            return blad(413, ZA_DUZA_SERWER, jezyk)
        return blad(413, ZA_DUZA, jezyk, NA_KOMPUTERZE)
    return Odpowiedz(r.status_code, r.content, r.headers.get("X-Krok"))


def blad(status: int, zdanie: str, jezyk: str = "pl", krok: str | None = None) -> Odpowiedz:
    """Odmowa w tym samym kształcie co błąd serwera, więc ekran pokaże ją tak samo."""
    return Odpowiedz(status, json.dumps({"detail": w_jezyku(zdanie, jezyk)}).encode(), krok)


def w_jezyku(zdanie: str, jezyk: object) -> str:
    return po_angielsku(zdanie) if jezyk == "en" else zdanie
