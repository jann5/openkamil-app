"""Microsoft Teams: tłumaczy aktywności Bot Framework na zdarzenia rozmowy i wykonuje odpowiedzi rdzenia.

Ten sam rdzeń co w Slacku (`openkamil.rozmowa`): reguły, dziennik wątku, kolejka i postęp są wspólne. Tu jest tylko
to, co inne w Teams:
- rozmowa prywatna (`personal`): każda wiadomość do Kamila zaczyna osobny wątek, jak w Slacku poza wątkiem,
- kanał (`channel`): Kamil słyszy tylko oznaczenie @Kamil; odpowiada w wątku posta, w którym go oznaczono
  (identyfikator rozmowy kanału z `;messageid=<post>`),
- czat grupowy (`groupChat`): tylko po oznaczeniu, odpowiedź w tym samym czacie,
- znak „pracuję” to wskaźnik pisania (Teams nie ma reakcji bota na cudzej wiadomości),
- pliki: z rozmowy prywatnej Kamil pobiera je z adresu, który daje Teams; swoje wysyła przez kartę zgody na plik
  (FileConsent, człowiek klika „Zezwól”). Pliki na kanałach wymagają Microsoft Graph (zgoda administratora),
- karty zgody, prośby i pytań to Adaptive Cards z Action.Execute: kliknięcie wraca jako `invoke`, odpowiedź na nie
  podmienia kartę, a komunikat „tylko dla Ciebie” (np. gdy klika ktoś inny niż zlecający) widzi tylko klikający.

Odpowiedzi idą przez Bot Connector (REST) na adres `serviceUrl` z aktywności. Adres zapamiętujemy na rozmowę, żeby
odpisać także później (postęp, karta, rutyna). Nie wysyłamy tokenu na adres spoza Microsoftu: lista dozwolonych
hostów jest twarda, a tryb emulatora pozwala wyłącznie na localhost.
"""

from __future__ import annotations

import hashlib
import html
import http.client
import json
import logging
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy.exc import IntegrityError

from openkamil import (
    kopie_karty,
    nagrania,
    nazwy_plikow,
    nowosci,
    obrazy,
    po_zgodzie,
    pytania,
    szkice,
    wysylka_plikow,
    zgoda,
)
from openkamil import pliki as pl
from openkamil import pliki_rozmowy as pr
from openkamil import uwaga as prosby
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk_okna import Dwujezyczny, z_przekladem
from openkamil.kanaly import slowa_kart, teams_formularz, teams_jezyk
from openkamil.kanaly import teams_historia as historia
from openkamil.kanaly.pamiec_plikow import PamiecPlikow
from openkamil.pamiec import NieWiadomo
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import AKCJA_DOKONCZ as AKCJA_DOKONCZ_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_NAPRAW as AKCJA_NAPRAW_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_PANEL as AKCJA_PANEL_PRZYCISKU
from openkamil.rozmowa.model import AKCJA_PROJEKT as AKCJA_PROJEKT_PRZYCISKU
from openkamil.rozmowa.model import Kontekst, Miejsce, Nagranie, Przycisk, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.rozmowa.postep import SLOWA_STANU, Stan, Widok
from openkamil.rozmowa.reguly import Decyzja
from openkamil.siec import bez_sieci, moglo_dojsc
from openkamil.szkice import BLAD, WYBOR, ZATWIERDZONY, Rozstrzygniecie, WidokSzkicu
from openkamil.wazny_mail import Mail
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

KANAL = "teams"
# Podpis „Wygenerowane przez AI” przy wiadomości. Wymaga go sklep Teams.
OD_AI = {
    "type": "https://schema.org/Message",
    "@type": "Message",
    "@context": "https://schema.org",
    "@id": "",
    "additionalType": ["AIGeneratedContent"],
}
POWITANIE = z_przekladem(
    "Cześć, jestem Kamil, pracownik AI Waszego zespołu. Napisz mi tutaj, co mam zrobić, na przykład: "
    "„Zrób listę faktur z tego miesiąca, które nie są jeszcze opłacone”.\n"
    "Na kanale dodaj mnie do zespołu (Aplikacje → Kamil → Dodaj do zespołu) i oznacz mnie @Kamil, gdy czegoś "
    "potrzebujesz. Zanim cokolwiek wyślę albo zmienię, pokażę szkic i zapytam o zgodę.",
    "Hi, I’m Kamil, your team’s AI worker. Tell me here what to do, for example: "
    "“List this month’s invoices that haven’t been paid yet”.\n"
    "To use me in a channel, add me to the team (Apps → Kamil → Add to a team) and mention @Kamil when you need "
    "something. Before I send or change anything, I’ll show you a draft and ask for your approval.",
)
O_BIURKU = z_przekladem(
    "\nNapisz „biurko”, żeby zobaczyć swoje sprawy i gotowe zadania na jedno kliknięcie.",
    "\nWrite “desk” to see what’s going on and ready-made tasks you can start with one click.",
)
STANY_POSTEPU = {s: f"{emoji} **{napis}**" for s, (_, emoji, napis) in SLOWA_STANU.items()}
# Wątki na kanałach: Teams daje Kamilowi każdą wiadomość kanału dzięki uprawnieniu RSC z manifestu (bez Microsoft
# Graph i bez historii). Kamil trzyma je chwilę w pamięci, żeby po „@Kamil” znać cały wątek, jak w Slacku.
TLO_KANALU_S = 24 * 3600
TLO_KANALU = 20
MAX_TEKST = 28_000  # Teams przyjmuje ok. 28 KB treści w jednej wiadomości
_MESSAGEID = re.compile(r";messageid=(\d+)$")
_AT = re.compile(r"<at[^>]*>(.*?)</at>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_NOWA_LINIA_HTML = re.compile(r"<\s*(br\s*/?|/p|/div|/li)\s*>", re.I)
_PUNKT = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_WIERSZ_TABELI = re.compile(r"^\s*\|.*\|\s*$")
_CYTAT_ZABEZPIECZONY = re.compile(r"^&gt;(?=\s|$)", re.M)
_BLOK_KODU = re.compile(r"```.*?```", re.S)
# Hosty Bot Connectora Microsoftu (publiczna chmura i regiony). Na inne adresy nie wysyłamy tokenu.
_HOSTY_MICROSOFTU = ("smba.trafficmanager.net", ".botframework.com", ".teams.microsoft.com")
_HOSTY_LOKALNE = ("localhost", "127.0.0.1", "::1")
TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"  # noqa: S105  (adres, nie hasło)
TOKEN_ZAKRES = "https://api.botframework.com/.default"  # noqa: S105  (zakres, nie hasło)
# Pliki: Teams daje plik z rozmowy prywatnej jako link do OneDrive/SharePoint z podpisem (bez tokenu bota).
PLIK_DO_POBRANIA = "application/vnd.microsoft.teams.file.download.info"
ZGODA_NA_PLIK = "application/vnd.microsoft.teams.card.file.consent"
PLIK_WYSLANY = "application/vnd.microsoft.teams.card.file.info"
_HOSTY_PLIKOW = (".sharepoint.com", ".sharepoint-df.com", ".sharepoint.us", ".sharepoint.de")
MAX_PLIKOW = 30  # jak w Slacku; resztę człowiek da w kolejnej wiadomości albo w ZIP-ie
MAX_RAZEM = 300 * 1024 * 1024
MAX_WYSYLKA = 50 * 1024 * 1024  # jeden plik od Kamila (jedna porcja sesji wysyłki OneDrive)
WSTECZ_S = 30 * 60  # w rozmowie prywatnej plik bywa osobną wiadomością tuż przed prośbą
# Link do pliku z Teams działa krótko, więc plik z rozmowy prywatnej bierzemy od razu, gdy przychodzi wiadomość, i
# trzymamy tydzień, jak listę plików w Slacku („porównaj z wczorajszym”).
PAMIEC_PLIKOW_S = 7 * 24 * 3600
MAX_KOPIE = 1024**3
LINK_WYGASL = "link z Teams już nie działa"
WAZNOSC_ZGODY_S = 24 * 3600  # plik czeka na „Zezwól” najwyżej dobę
PLIK_W_PRYWATNEJ = (
    "Teams pozwala botom dodawać pliki na kanałach dopiero po zgodzie administratora, więc wysłałem go Tobie "
    "w rozmowie prywatnej ze mną"
)
KANAL_BEZ_PLIKOW = (
    "na kanałach i w czatach grupowych Teams pozwala botom wysyłać pliki dopiero po zgodzie administratora na dostęp "
    "do plików (Microsoft Graph); w rozmowie prywatnej ze mną to działa"
)


SIEC = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError)


class BladTeams(Exception):
    """Bot Connector nie przyjął wiadomości (kod HTTP w `kod`)."""

    def __init__(self, kod: int, tekst: str = ""):
        super().__init__(f"Teams odpowiedział {kod}: {tekst[:200]}")
        self.kod = kod


class BrakLacza(BladTeams):
    """Kamil nie ma teraz drogi do Teams, więc wiadomość na pewno nie wyszła."""


# --- aktywności → zdarzenia rozmowy ------------------------------------------------------------------------------------
def baza_rozmowy(id_rozmowy: str) -> str:
    """Kanał bez wskazania posta: `19:…@thread.tacv2;messageid=123` → `19:…@thread.tacv2`."""
    return _MESSAGEID.sub("", id_rozmowy or "")


def _watek_z_rozmowy(id_rozmowy: str) -> str | None:
    m = _MESSAGEID.search(id_rozmowy or "")
    return m.group(1) if m else None


def zespol_z(a: dict) -> str:
    """Tenant (organizacja M365) z aktywności: odpowiednik workspace w Slacku."""
    cd = a.get("channelData") or {}
    return (cd.get("tenant") or {}).get("id") or (a.get("conversation") or {}).get("tenantId") or ""


def _rodzaj_rozmowy(a: dict) -> str:
    return (a.get("conversation") or {}).get("conversationType") or "personal"


def _zamknieta(a: dict) -> bool:
    """Czy tę rozmowę widzi tylko część zespołu: czat grupowy, kanał prywatny albo współdzielony. Gdy Teams nie poda
    typu kanału, uznajemy go za zamknięty. Kanał główny (ten sam identyfikator co zespół) jest zawsze zwykły."""
    rodzaj = _rodzaj_rozmowy(a)
    if rodzaj != "channel":
        return rodzaj != "personal"
    cd = a.get("channelData") or {}
    kanal, druzyna = cd.get("channel") or {}, (cd.get("team") or {}).get("id")
    if typ := kanal.get("channelType") or kanal.get("type"):
        return str(typ).lower() != "standard"
    id_ = kanal.get("id") or baza_rozmowy((a.get("conversation") or {}).get("id") or "")
    return not druzyna or id_ != druzyna


def _wzmianki(a: dict) -> list[dict]:
    return [e for e in a.get("entities") or [] if e.get("type") == "mention"]


def tekst_z_aktywnosci(a: dict) -> tuple[str, bool]:
    """Czytelny tekst wiadomości i czy oznaczono w niej Kamila. `<at>Kamil</at>` zapisujemy jako @Kamil, inne
    wzmianki jako @Imię, a resztę HTML z Teams zamieniamy na zwykły tekst."""
    bot = (a.get("recipient") or {}).get("id")
    t = a.get("text") or ""
    wzmianka = False
    for e in _wzmianki(a):
        kto = e.get("mentioned") or {}
        znacznik = e.get("text") or ""
        if bot and kto.get("id") == bot:
            wzmianka = True
            if znacznik:
                t = t.replace(znacznik, "@Kamil")
    t = _AT.sub(lambda m: "@" + _TAG.sub("", m.group(1)).strip(), t)
    t = _NOWA_LINIA_HTML.sub("\n", t)
    t = html.unescape(_TAG.sub("", t))
    return re.sub(r"\n{3,}", "\n\n", t).strip(), wzmianka


def _miejsce_z(a: dict) -> tuple[str, str | None, bool]:
    """(rozmowa, wątek, prywatna) dla nowej wiadomości."""
    rodzaj = _rodzaj_rozmowy(a)
    id_rozmowy = (a.get("conversation") or {}).get("id") or ""
    if rodzaj == "channel":
        return baza_rozmowy(id_rozmowy), _watek_z_rozmowy(id_rozmowy) or a.get("id"), False
    return id_rozmowy, a.get("id"), rodzaj == "personal"


def zdarzenie_z_aktywnosci(a: dict) -> Zdarzenie | None:
    """Wiadomość, edycja, usunięcie albo reakcja. Inne aktywności (instalacja, członkowie) obsługuje `obsluz`."""
    typ = a.get("type")
    zespol = zespol_z(a)
    if not zespol or (typ == "message" and not a.get("id")):
        return None
    rozmowa, watek, prywatna = _miejsce_z(a)
    autor_ = a.get("from") or {}
    bot = (a.get("recipient") or {}).get("id")
    autor = autor_.get("id")
    if typ == "message":
        tekst, wzmianka = tekst_z_aktywnosci(a)
        od_kamila = bool(bot) and autor == bot
        return Zdarzenie(
            kanal=KANAL,
            zespol=zespol,
            rozmowa=rozmowa,
            watek=watek,
            rodzaj=Rodzaj.WIADOMOSC,
            wiadomosc=str(a["id"]),
            autor=autor,
            tekst=tekst,
            prywatna=prywatna,
            wzmianka=wzmianka,
            od_kamila=od_kamila,
            od_bota=not od_kamila and autor_.get("role") == "bot",
            nagrania=tuple(Nagranie(z.nazwa) for z in zalaczniki_z(a) if nagrania.dzwiek(z.nazwa)),
            zamknieta=_zamknieta(a),
            pliki=tuple(z.nazwa for z in zalaczniki_z(a)),
        )
    zdarzenie = ((a.get("channelData") or {}).get("eventType") or "").lower()
    if typ == "messageUpdate" and zdarzenie in ("editmessage", ""):
        tekst, _ = tekst_z_aktywnosci(a)
        return Zdarzenie(
            KANAL, zespol, rozmowa, _watek_z_rozmowy((a.get("conversation") or {}).get("id") or ""),
            Rodzaj.EDYCJA, str(a.get("id")), autor=autor, tekst=tekst, prywatna=prywatna,
        )  # fmt: skip
    if typ == "messageDelete":
        return Zdarzenie(
            KANAL, zespol, rozmowa, _watek_z_rozmowy((a.get("conversation") or {}).get("id") or ""),
            Rodzaj.USUNIECIE, str(a.get("id")), autor=autor, prywatna=prywatna,
        )  # fmt: skip
    if typ == "messageReaction" and a.get("replyToId"):
        dodane, usuniete = a.get("reactionsAdded") or [], a.get("reactionsRemoved") or []
        r = (dodane or usuniete or [{}])[0].get("type")
        return Zdarzenie(
            KANAL,
            zespol,
            rozmowa,
            None,  # wątek dopasuje dziennik po wiadomości
            Rodzaj.REAKCJA_DODANA if dodane else Rodzaj.REAKCJA_USUNIETA,
            str(a["replyToId"]),
            autor=autor,
            reakcja=r,
        )
    return None


def _nazwy_miejsc(a: dict) -> None:
    """Nazwy zespołu, kanału i czatu, gdy Teams je podał (instalacja, nowy albo przemianowany kanał, temat czatu).
    Zwykła wiadomość ich zwykle nie ma: wtedy miejsce zostaje z tym, co już znamy."""
    zespol = zespol_z(a)
    if not zespol:
        return
    cd = a.get("channelData") or {}
    druzyna, kanal = cd.get("team") or {}, cd.get("channel") or {}
    if druzyna.get("id") and druzyna.get("name"):
        historia.nazwij_zespol(str(druzyna["id"]), zespol, str(druzyna["name"]))
    rodzaj = _rodzaj_rozmowy(a)
    if rodzaj == "channel" and kanal.get("id"):
        nazwa = kanal.get("name") or ("General" if kanal["id"] == druzyna.get("id") else None)
        nazwa_zespolu = historia.nazwa_zespolu(str(druzyna["id"])) if druzyna.get("id") else None
        pelna = " › ".join(n for n in (nazwa_zespolu, nazwa) if n) if nazwa else None
        historia.oznacz_miejsce(str(kanal["id"]), zespol, rodzaj, pelna)
    elif rodzaj == "groupChat" and (temat := (a.get("conversation") or {}).get("name")):
        historia.oznacz_miejsce((a.get("conversation") or {}).get("id") or "", zespol, rodzaj, str(temat))


# --- pliki z wiadomości ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Zalacznik:
    """Plik z wiadomości w Teams, zapamiętany do chwili, gdy Kamil weźmie zlecenie z tego wątku."""

    czas: float
    autor: str
    rozmowa: str
    watek: str | None
    nazwa: str
    rodzaj: str  # contentType z Teams
    adres: str
    wiadomosc: str = ""  # numer wiadomości, w której przyszedł
    przepustka: str = field(default="", repr=False)  # od centrali: pobierze ten plik, gdy sam link nie wystarczy

    @property
    def skad(self) -> pr.Pochodzenie:
        return pr.Pochodzenie(self.adres, self.nazwa, self.czas, self.autor, self.wiadomosc)


def zalaczniki_z(a: dict, teraz: float | None = None) -> list[Zalacznik]:
    """Pliki z aktywności. Pomija kopię treści wiadomości (text/html) i karty."""
    if a.get("type") != "message":
        return []
    rozmowa, watek, _ = _miejsce_z(a)
    autor = (a.get("from") or {}).get("id") or ""
    wynik = []
    for z in a.get("attachments") or []:
        rodzaj = str(z.get("contentType") or "")
        if rodzaj in ("text/html", ADAPTIVE) or rodzaj.startswith("application/vnd.microsoft.card"):
            continue
        tresc = z.get("content") if isinstance(z.get("content"), dict) else {}
        adres = (tresc.get("downloadUrl") if rodzaj == PLIK_DO_POBRANIA else None) or z.get("contentUrl") or ""
        nazwa = str(z.get("name") or "").strip() or ("obraz" if rodzaj.startswith("image/") else "plik")
        if adres:
            wynik.append(
                Zalacznik(
                    teraz or time.time(),
                    autor,
                    rozmowa,
                    watek,
                    nazwa,
                    rodzaj,
                    str(adres),
                    str(a.get("id") or ""),
                    str(z.get("przepustka") or ""),
                )  # fmt: skip
            )
    return wynik


def adres_pliku_dozwolony(adres: str, emulator: bool = False) -> bool:
    """Pliki z Teams pobieramy i wysyłamy tylko na OneDrive/SharePoint po https (emulator: localhost)."""
    try:
        u = urllib.parse.urlparse(adres)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if emulator and host in _HOSTY_LOKALNE and u.scheme in ("http", "https"):
        return True
    return u.scheme == "https" and any(host.endswith(h) for h in _HOSTY_PLIKOW)


class _TylkoPliki(urllib.request.HTTPRedirectHandler):
    emulator = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201, N802
        if not adres_pliku_dozwolony(newurl, self.emulator):
            raise PermissionError("przekierowanie poza OneDrive/SharePoint")  # zwykle strona logowania
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _pobierz_http(adres: str, limit: int, emulator: bool = False) -> bytes:
    if not adres_pliku_dozwolony(adres, emulator):
        raise OSError("adres pliku spoza OneDrive/SharePoint")
    przekierowania = type("_Przekierowania", (_TylkoPliki,), {"emulator": emulator})
    req = urllib.request.Request(adres)  # noqa: S310  (adres sprawdzony wyżej)
    try:
        with urllib.request.build_opener(przekierowania).open(req, timeout=60) as r:
            tresc = r.read(limit + 1)
            if "text/html" in (r.headers.get("Content-Type") or ""):
                raise PermissionError("Teams zwrócił stronę logowania zamiast pliku")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404, 410):
            raise PermissionError(f"link do pliku nie działa ({e.code})") from e
        raise
    if len(tresc) > limit:
        raise OSError("plik większy niż pozwala limit")
    return tresc


def _wyslij_http(adres: str, tresc: bytes, emulator: bool = False) -> None:
    """Plik na adres sesji wysyłki OneDrive z karty zgody (jedną porcją)."""
    if not adres_pliku_dozwolony(adres, emulator):
        raise OSError("adres wysyłki spoza OneDrive/SharePoint")
    n = len(tresc)
    req = urllib.request.Request(adres, data=tresc, method="PUT")  # noqa: S310  (adres sprawdzony wyżej)
    req.add_header("Content-Length", str(n))
    req.add_header("Content-Range", f"bytes 0-{max(n - 1, 0)}/{n}")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
            r.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise PermissionError(f"OneDrive nie przyjął pliku bez tokenu ({e.code})") from e
        raise


def _plik_mogl_dojsc(e: Exception) -> bool:
    """Cisza po wysłaniu albo błąd po stronie usługi (5xx): plik może już być w OneDrive. Odmowa to pewne „nie”."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500
    return isinstance(e, TimeoutError | ConnectionError | http.client.HTTPException)


def _plik_w(folder: Path) -> Path | None:
    try:
        return next((f for f in folder.iterdir() if f.is_file()), None)
    except OSError:
        return None


_ZLY_ZNAK = re.compile(r"[^\w ąćęłńóśźżĄĆĘŁŃÓŚŹŻ.,()-]")


def _bezpieczna_nazwa(nazwa: str, zajete: set[str]) -> str:
    n = _ZLY_ZNAK.sub("_", nazwy_plikow.nfc(Path(nazwa or "plik").name)).strip(" .") or "plik"
    rdzen, roz = Path(n).stem[:90] or "plik", Path(n).suffix.lower()
    kandydat, i = f"{rdzen}{roz}", 2
    while nazwy_plikow.klucz(kandydat) in zajete:
        kandydat, i = f"{rdzen} ({i}){roz}", i + 1
    zajete.add(nazwy_plikow.klucz(kandydat))
    return kandydat


# --- wychodzące: Bot Connector --------------------------------------------------------------------------------------
def adres_dozwolony(service_url: str, emulator: bool = False) -> bool:
    """Czy wolno tam wysłać wiadomość (z tokenem bota). Microsoft: tylko https na hostach Bot Connectora. Emulator:
    tylko localhost."""
    try:
        u = urllib.parse.urlparse(service_url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if emulator:  # emulator nie ma tokenu Microsoftu, więc nigdy nie wysyła poza ten komputer
        return host in _HOSTY_LOKALNE and u.scheme in ("http", "https")
    return u.scheme == "https" and any(host == h.lstrip(".") or host.endswith(h) for h in _HOSTY_MICROSOFTU)


MAX_STRON_OSOB = 20  # po 500 osób


class Lacze(Protocol):
    """Jak wiadomość dociera do Teams: wprost do Bot Connectora (emulator, własny bot) albo przez centralę."""

    def wyslij(self, service_url: str, rozmowa: str, aktywnosc: dict) -> str | None: ...

    def zmien(self, service_url: str, rozmowa: str, id_: str, aktywnosc: dict) -> None: ...

    def usun(self, service_url: str, rozmowa: str, id_: str) -> None: ...

    def obcy(self, service_url: str, rozmowa: str, zespol: str) -> bool: ...


def obca_osoba(osoba: dict, zespol: str, *, pewnie: bool = True) -> bool:
    """Czy uczestnik rozmowy jest spoza organizacji: gość, inna organizacja albo (`pewnie`) nie wiadomo, skąd jest."""
    rola = str(osoba.get("userRole") or "").lower()
    if rola in ("guest", "anonymous") or "#ext#" in str(osoba.get("userPrincipalName") or "").lower():
        return True
    organizacja = osoba.get("tenantId")
    return organizacja != zespol if organizacja or pewnie else False


Otworz = Callable[[urllib.request.Request, float], object]


def _otworz(req: urllib.request.Request, czas: float):  # noqa: ANN202
    return urllib.request.urlopen(req, timeout=czas)  # noqa: S310  (adres sprawdzony w adres_dozwolony)


@dataclass
class Konektor:
    """Bot Connector REST. Bez `app_id` (emulator) wiadomości idą bez tokenu i tylko na localhost."""

    app_id: str | None = None
    haslo: str | None = None
    tenant: str = "botframework.com"
    emulator: bool = False
    otworz: Otworz = _otworz
    token_url: str = TOKEN_URL

    def __post_init__(self) -> None:
        self._token: tuple[str, float] | None = None
        self._blokada = threading.Lock()

    def _naglowki(self) -> dict[str, str]:
        n = {"Content-Type": "application/json; charset=utf-8"}
        if self.app_id and self.haslo:
            n["Authorization"] = f"Bearer {self.token()}"
        return n

    def token(self) -> str:
        """Token aplikacji bota (client credentials), odświeżany 5 minut przed wygaśnięciem."""
        with self._blokada:
            if self._token and self._token[1] - 300 > time.time():
                return self._token[0]
            dane = urllib.parse.urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": self.app_id or "",
                    "client_secret": self.haslo or "",
                    "scope": TOKEN_ZAKRES,
                }
            ).encode()
            req = urllib.request.Request(self.token_url.format(tenant=self.tenant), data=dane, method="POST")  # noqa: S310
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
            with self.otworz(req, 15) as r:  # type: ignore[attr-defined]
                d = json.loads(r.read())
            self._token = (d["access_token"], time.time() + float(d.get("expires_in", 3600)))
            return self._token[0]

    def _zapytanie(self, metoda: str, service_url: str, sciezka: str, aktywnosc: dict | None = None) -> dict:
        if not adres_dozwolony(service_url, self.emulator):
            raise BladTeams(0, f"niedozwolony adres Teams: {service_url[:80]}")
        adres = service_url.rstrip("/") + sciezka
        dane = json.dumps(aktywnosc).encode() if aktywnosc is not None else None
        req = urllib.request.Request(adres, data=dane, method=metoda)  # noqa: S310
        for k, v in self._naglowki().items():
            req.add_header(k, v)
        try:
            with self.otworz(req, 20) as r:  # type: ignore[attr-defined]
                tresc = r.read()
        except urllib.error.HTTPError as e:
            raise BladTeams(e.code, e.read().decode(errors="replace")) from e
        try:
            return json.loads(tresc) if tresc else {}
        except ValueError:
            return {}

    def wyslij(self, service_url: str, rozmowa: str, aktywnosc: dict) -> str | None:
        r = self._zapytanie(
            "POST", service_url, f"/v3/conversations/{urllib.parse.quote(rozmowa, safe='')}/activities", aktywnosc
        )
        return r.get("id")

    def zmien(self, service_url: str, rozmowa: str, id_: str, aktywnosc: dict) -> None:
        sciezka = (
            f"/v3/conversations/{urllib.parse.quote(rozmowa, safe='')}/activities/{urllib.parse.quote(id_, safe='')}"
        )
        self._zapytanie("PUT", service_url, sciezka, {**aktywnosc, "id": id_})

    def usun(self, service_url: str, rozmowa: str, id_: str) -> None:
        sciezka = (
            f"/v3/conversations/{urllib.parse.quote(rozmowa, safe='')}/activities/{urllib.parse.quote(id_, safe='')}"
        )
        self._zapytanie("DELETE", service_url, sciezka)

    def obcy(self, service_url: str, rozmowa: str, zespol: str) -> bool:
        """Czy w rozmowie jest ktoś spoza organizacji `zespol`. Listy, której nie da się doczytać, nie zgadujemy."""
        sciezka = f"/v3/conversations/{urllib.parse.quote(rozmowa, safe='')}/pagedmembers?pageSize=500"
        dalej = ""
        for _ in range(MAX_STRON_OSOB):
            d = self._zapytanie("GET", service_url, sciezka + dalej)
            osoby = d.get("members")
            if not isinstance(osoby, list) or (not osoby and not dalej):
                return True
            if any(obca_osoba(o, zespol, pewnie=not self.emulator) for o in osoby):
                return True
            if not (znak := d.get("continuationToken")):
                return False
            dalej = f"&continuationToken={urllib.parse.quote(str(znak), safe='')}"
        return True

    def pobierz_zalacznik(self, adres: str, limit: int) -> bytes:
        """Obraz wklejony do rozmowy prywatnej: leży w Bot Connectorze i wymaga tokenu bota. Token idzie tylko pod
        sprawdzony adres Microsoftu (nagłówek bez przekierowań), nigdy dalej."""
        if not adres_dozwolony(adres, self.emulator) or "/attachments/" not in urllib.parse.urlparse(adres).path:
            raise OSError("adres obrazu spoza Bot Connectora")
        req = urllib.request.Request(adres)  # noqa: S310  (adres sprawdzony wyżej)
        if self.app_id and self.haslo:
            req.add_unredirected_header("Authorization", f"Bearer {self.token()}")
        with self.otworz(req, 60) as r:  # type: ignore[attr-defined]
            tresc = r.read(limit + 1)
        if len(tresc) > limit:
            raise OSError("plik większy niż pozwala limit")
        return tresc


# --- format ------------------------------------------------------------------------------------------------------------
def na_teams(tekst: str) -> str:
    """Markdown modelu w formacie wiadomości Teams.

    Teams pokazuje Markdown, ale pojedynczy znak nowej linii zlewa wiersze w jeden akapit. Zwykłe wiersze rozdzielamy
    więc pustą linią; listy i bloki kodu zostają, jak są. Znaki < i > zabezpieczamy, żeby tekst od modelu nie stał się
    znacznikiem (<at>, HTML); „>” na początku wiersza zostaje, bo to cytat (np. treść maila do sprawdzenia)."""
    kody: list[str] = []

    def schowaj(m: re.Match) -> str:
        kody.append(m.group(0))
        return f"\x00{len(kody) - 1}\x00"

    t = _BLOK_KODU.sub(schowaj, tekst or "")
    t = _CYTAT_ZABEZPIECZONY.sub(">", t.replace("<", "&lt;").replace(">", "&gt;"))
    wiersze = t.split("\n")
    wynik: list[str] = []
    for i, w in enumerate(wiersze):
        wynik.append(w)
        nast = wiersze[i + 1] if i + 1 < len(wiersze) else None
        if nast is None or not w.strip() or not nast.strip():
            continue
        if (_PUNKT.match(w) and _PUNKT.match(nast)) or (_WIERSZ_TABELI.match(w) and _WIERSZ_TABELI.match(nast)):
            continue
        if w.startswith(">") and nast.startswith(">"):  # akapity jednego cytatu zostają razem
            if w.strip() != ">" and nast.strip() != ">":
                wynik.append(">")
            continue
        wynik.append("")
    t = "\n".join(wynik)
    t = re.sub(r"\x00(\d+)\x00", lambda m: kody[int(m.group(1))], t)
    return t[:MAX_TEKST]


def tekst_postepu(w: Widok) -> str:
    """Żywa wiadomość „Kamil pracuje…”: zdania (zrobione ✓, bieżące ▸), a pod nimi stan i minuty."""
    j = slowa_kart.w_jezyku(w)
    zrobione, biezace = list(w.linie), None
    if zrobione and w.stan in (Stan.PRACUJE, Stan.PRZERWANE, Stan.WSTRZYMANE):  # ▸: ten krok nie jest skończony
        biezace = zrobione.pop()
    if w.stan in (Stan.ODPOWIEDZ, Stan.GOTOWE, Stan.PYTA):  # praca skończona: teraz liczy się wynik pod spodem
        zrobione = slowa_kart.kroki_po_pracy(zrobione, j)
    linie = [f"✓ {na_teams(t)}" for t in zrobione]
    if biezace is not None:
        linie.append(f"▸ {na_teams(biezace)}")
    co = f" · {na_teams(w.teraz)}" if w.teraz else ""
    if w.stan is not Stan.ODPOWIEDZ:
        linie.append(slowa_kart.stan_pracy(j, STANY_POSTEPU[w.stan]) + (f" · {w.minuty} min" if w.minuty else "") + co)
    elif stan := w.po_pracy():
        linie.append(stan)
    return "\n\n".join(linie)[-MAX_TEKST:]


def karta_z_przyciskiem(przycisk: Przycisk) -> dict:
    """Przycisk pod odpowiedzią: „Połącz swoje AI” (Action.OpenUrl) albo „Dokończ” (Action.Execute, akcja w Kamilu)."""
    if przycisk.akcja == AKCJA_DOKONCZ_PRZYCISKU:
        akcja = _wykonaj(przycisk.etykieta[:60], DOKONCZ, {"id": przycisk.wartosc}, "positive")
    elif przycisk.akcja == AKCJA_NAPRAW_PRZYCISKU:
        akcja = _wykonaj(przycisk.etykieta[:60], NAPRAW, {"cel": przycisk.wartosc}, "positive")
    elif przycisk.akcja == AKCJA_PROJEKT_PRZYCISKU:
        akcja = _wykonaj(przycisk.etykieta[:60], PROJEKT, {"id": przycisk.wartosc}, "positive")
    elif przycisk.akcja == AKCJA_PANEL_PRZYCISKU:
        akcja = _wykonaj(przycisk.etykieta[:60], PANEL, {"panel": przycisk.wartosc}, "positive")
    else:
        akcja = {"type": "Action.OpenUrl", "title": przycisk.etykieta[:60], "url": przycisk.adres}
    return {
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {
            "type": "AdaptiveCard",
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "version": "1.5",
            "body": [],
            "actions": [akcja],
        },
    }


# --- karty (Adaptive Cards) ----------------------------------------------------------------------------------------------
ADAPTIVE = "application/vnd.microsoft.card.adaptive"
ODPOWIEDZ_KARTA = ADAPTIVE
ODPOWIEDZ_TEKST = "application/vnd.microsoft.activity.message"
CZASOWNIK = "kamil."  # przedrostek czasowników Action.Execute Kamila
ZATWIERDZ, ODRZUC, POPRAW = "kamil.zatwierdz", "kamil.odrzuc", "kamil.popraw"
PROSBA, PYTANIE, RUTYNA = "kamil.prosba", "kamil.pytanie", "kamil.rutyna"
APLIKACJA = "kamil.aplikacja"  # Sprawdź i Odłącz na karcie „Aplikacje Kamila”
DOKONCZ = "kamil.dokoncz"  # „Dokończ” pod komunikatem o przerwanym zleceniu; dane: numer zlecenia
PANEL = "kamil.panel"  # „Otwórz panel” pod odpowiedzią; dane: numer panelu
NAPRAW = "kamil.napraw"  # „Napraw” przy tym, co się rozłączyło; dane: cel z naprawy.py
PROJEKT = "kamil.projekt"  # „Otwórz na komputerze: …” na kanale; dane: id projektu
ZADANIE = "kamil.zadanie"  # „Zmień” i „Zatrzymaj” pod zgodą na całe zadanie; dane: numer zgody, akcja
WAZNY = "kamil.wazny"  # karta „Ważny mail”; dane: wazny_mail.Mail i co zrobić
START = "kamil.start"  # trzy zadania na powitanie (teams_start.py); dane: zadania i numer klikniętego
POLE_UWAGI, POLE_ODPOWIEDZI = "uwaga", "odpowiedz"


def _karta(body: list[dict], actions: list[dict] | None = None) -> dict:
    return {
        "contentType": ADAPTIVE,
        "content": {
            "type": "AdaptiveCard",
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "version": "1.5",
            "msteams": {"width": "Full"},
            "body": body,
            "actions": actions or [],
        },
    }


def _naglowek(tekst: str) -> dict:
    """Nasze stałe słowa (bez tekstu od modelu), więc mogą mieć pogrubienie Markdown."""
    return {"type": "TextBlock", "text": tekst, "wrap": True}


def _drobny(tekst: str) -> dict:
    return {"type": "TextBlock", "text": tekst, "wrap": True, "size": "Small", "isSubtle": True}


def _surowy(*czesci: tuple[str, bool] | str, maly: bool = False) -> dict:
    """Tekst od modelu albo człowieka: TextRun nie czyta Markdownu, więc nie da się w nim ukryć linku-pułapki."""
    runy = []
    for c in czesci:
        tekst, grube = (c, False) if isinstance(c, str) else c
        r: dict = {"type": "TextRun", "text": tekst}
        if grube:
            r["weight"] = "Bolder"
        if maly:
            r["size"] = "Small"
            r["isSubtle"] = True
        runy.append(r)
    return {"type": "RichTextBlock", "inlines": runy}


def _wykonaj(tytul: str, czasownik: str, dane: dict, styl: str | None = None) -> dict:
    a = {"type": "Action.Execute", "title": tytul, "verb": czasownik, "data": dane}
    if styl:
        a["style"] = styl
    return a


def kto_po_ludzku(
    kto: str | None, nazwa: Callable[[str], str | None] | None = None, j: slowa_kart.Slowa = slowa_kart._po_polsku
) -> str:
    """„teams:<tenant>:<osoba>” → imię osoby (gdy znane); właściciel w aplikacji → „w aplikacji OpenKamil”."""
    if kto and kto.startswith(f"{KANAL}:") and kto.count(":") >= 2:
        osoba = kto.split(":", 2)[2]
        return (nazwa(osoba) if nazwa else None) or j("osoba, która zleciła")
    return j("w aplikacji OpenKamil")


def karta_zgody(sz: WidokSzkicu, uwaga: str = "") -> dict:
    """Co, komu, gdzie, podgląd i Zatwierdź / Odrzuć / Popraw (Popraw rozwija pole „Co zmienić?”). `uwaga`: czemu po
    kliknięciu karta dalej czeka."""
    o, j = slowa_kart.opis(sz), slowa_kart.w_jezyku(sz)
    pola = [_surowy(o.co)]
    if o.komu:
        pola.append(_surowy((f"{j('Komu')}: ", True), o.komu))
    if o.gdzie:
        pola.append(_surowy((f"{j('Gdzie')}: ", True), o.gdzie))
    podglad = slowa_kart.podglad(sz)
    dane = {"id": sz.id}
    popraw = {
        "type": "Action.ShowCard",
        "title": j("Popraw"),
        "card": {
            "type": "AdaptiveCard",
            "body": [
                {
                    "type": "Input.Text",
                    "id": POLE_UWAGI,
                    "label": j("Co zmienić?"),
                    "isMultiline": True,
                    "maxLength": 2000,
                    "placeholder": j("np. rabat 15% zamiast 10%, termin do piątku"),
                }
            ],
            "actions": [_wykonaj(j("Wyślij poprawkę"), POPRAW, dane)],
        },
    }
    przyciski = [
        _wykonaj(j("Zatwierdź"), ZATWIERDZ, dane, "positive"),
        _wykonaj(j("Odrzuć"), ODRZUC, dane),
        popraw,
    ]
    if sz.wybory:  # karta z wyborem: każda możliwość ma swój przycisk; własna odmowa: nie ma czego poprawiać
        mozliwosci = [_wykonaj(napis, ZATWIERDZ, {**dane, WYBOR: klucz}) for klucz, napis in sz.wybory]
        przyciski = [*mozliwosci, _wykonaj(sz.odmowa or j("Odrzuć"), ODRZUC, dane), *([] if sz.odmowa else [popraw])]
    return _karta(
        [
            _naglowek(f"✋ **{j('Czeka na Twoją zgodę')}**"),
            *([_surowy(f"⚠️ {uwaga}")] if uwaga else []),
            *pola,
            *(
                [
                    {
                        "type": "Container",
                        "style": "emphasis",
                        "items": [_surowy(*slowa_kart.z_pogrubieniem(sz, podglad))],
                    }
                ]
                if podglad
                else []
            ),
            *([_surowy(sz.dopisek)] if sz.dopisek else []),
            _drobny(slowa_kart.podpis(sz)),
        ],
        przyciski,
    )


def karta_rozstrzygnieta(sz: WidokSzkicu, kto: str | None, uwaga: str | None = None, nazwa=None) -> dict:  # noqa: ANN001
    """Karta po kliknięciu: bez przycisków, najpierw wynik, a drobnym drukiem czego dotyczył i kto zdecydował."""
    d, j = slowa_kart.po_decyzji(sz, uwaga), slowa_kart.w_jezyku(sz)
    decyzja = "" if kto == "" else f"{j('decyzja:')} {kto_po_ludzku(kto, nazwa, j)} · "
    return _karta(
        [
            _surowy((f"{d.emoji} {d.glowa} ", True), d.reszta[:2000]),
            _surowy(f"{slowa_kart.tytul(sz)} · {decyzja}{j('szkic nr {}', sz.id)}", maly=True),
        ]
    )


def karta_prosby(p: prosby.Prosba) -> dict:
    j = slowa_kart.w_jezyku(p)
    akcje: list[dict] = []
    if okno := slowa_kart.okno_prosby(p):
        akcje.append({"type": "Action.OpenUrl", "title": okno[0], "url": okno[1], "style": "positive"})
    if telefon := slowa_kart.telefon_prosby(p):
        akcje.append({"type": "Action.OpenUrl", "title": telefon[0], "url": telefon[1]})
    akcje += [
        _wykonaj(j("Gotowe"), PROSBA, {"id": p.id, "stan": prosby.ZROBIONE}),
        _wykonaj(j("Anuluj"), PROSBA, {"id": p.id, "stan": prosby.ANULOWANE}),
    ]
    body = [_naglowek(f"✋ **{j('Wymaga uwagi.')}**"), _surowy(slowa_kart.tytul(p))]
    if p.opis:
        body.append(_surowy(p.opis))
    body.append(_drobny(slowa_kart.wskazowka_prosby(p, okno=bool(okno))))
    return _karta(body, akcje)


def karta_prosby_zamknietej(p: prosby.Prosba, nazwa=None) -> dict:  # noqa: ANN001
    znak = {prosby.ZROBIONE: "✅", prosby.ANULOWANE: "❌"}.get(p.stan, "⌛")
    j = slowa_kart.w_jezyku(p)
    stan = j(prosby.STAN_PO_LUDZKU.get(p.stan, p.stan))
    przez = f" ({kto_po_ludzku(p.rozstrzygnal, nazwa, j)})" if p.rozstrzygnal else ""
    dalej = f" {j('Kamil dokańcza zadanie.')}" if p.stan == prosby.ZROBIONE else ""
    return _karta([_surowy((f"{znak} {stan}{przez}.", True), dalej), _surowy(slowa_kart.tytul(p)[:300], maly=True)])


def tekst_pytan(a: pytania.Ankieta) -> str:
    p, j = a.biezace, slowa_kart.w_jezyku(a)
    return " ".join(slowa_kart.koniec_pytan(a)) if p is None else f"{j('Kamil pyta:')} {p.tekst}"


def karta_pytan(a: pytania.Ankieta) -> dict:
    """Jedno pytanie naraz: odpowiedzi do kliknięcia, „Nie wiem”, „Zdecyduj sam” i własne słowa. Wyżej drobnym drukiem
    pytania z odpowiedziami; po ostatnim komplet bez przycisków."""
    p, j = a.biezace, slowa_kart.w_jezyku(a)
    if a.formularz and p is not None:
        return teams_formularz.karta(a)
    body: list[dict] = []
    if p is None:
        poczatek, dalej = slowa_kart.koniec_pytan(a)
        body.append(_naglowek(f"✅ **{poczatek}** {dalej}"))
    else:
        body.append(_drobny("💬 " + slowa_kart.licznik_pytan(a)))
        body.append(_surowy((p.tekst, True)))
    for q, o in slowa_kart.odpowiedzi_na_karcie(a):
        body.append(_surowy(f"✔ {q[:200]} ", (o[:300], True), maly=True))
    if p is None:
        return _karta(body)
    dane = {"a": a.id, "n": a.nr}
    przyciski = [
        _wykonaj(slowa_kart.odpowiedz_na_karcie(a, o)[: pytania.MAX_OPCJA], PYTANIE, {**dane, "o": o})
        for o in (*p.opcje, *pytania.STALE)
    ]
    body.append({"type": "ActionSet", "actions": przyciski})
    body.append(
        {
            "type": "Input.Text",
            "id": POLE_ODPOWIEDZI,
            "label": j("Albo odpowiedz własnymi słowami"),
            "maxLength": pytania.MAX_WLASNA,
            "placeholder": j("Wpisz odpowiedź"),
        }
    )
    body.append({"type": "ActionSet", "actions": [_wykonaj(j("Wyślij odpowiedź"), PYTANIE, dane)]})
    return _karta(body)


def _wygrany(r: Rozstrzygniecie) -> bool:
    """Czy to kliknięcie rozstrzygnęło szkic (także zatwierdzenie, po którym wykonanie się nie udało)."""
    return r.ok or (r.stan == BLAD and r.szkic is not None and not r.tekst.startswith("Nic nie zrobiłem"))


# --- adresy rozmów -----------------------------------------------------------------------------------------------------
def _klucz_prywatnej(osoba: str) -> str:
    return "prywatna:" + osoba


def _klucz_adresu(rozmowa: str) -> str:
    return "teams:adres:" + hashlib.sha256(rozmowa.encode()).hexdigest()[:40]


class TeamsKanal:
    nazwa = KANAL

    def __init__(self, lacze: Lacze):
        self.lacze = lacze
        self._adresy: dict[str, str] = {}
        self._nazwy: dict[str, str] = {}  # osoba (29:…) → imię, do wzmianki w odpowiedzi
        self._po_angielsku: dict[str, bool] = {}  # osoba → język z jej ostatniej aktywności, która go zdradza
        # Pliki z ostatnich wiadomości (Teams nie daje historii bez Graph).
        self.zalaczniki = PamiecPlikow(
            "teams-emulator" if self._emulator else "teams", Zalacznik, PAMIEC_PLIKOW_S, 200, MAX_KOPIE
        )
        self._pobierane: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()  # adres → blokada
        self._wygasle: set[str] = set()
        self._naraz = threading.Semaphore(2)
        self.w_tle: Callable[[Callable[[], None]], None] = lambda f: threading.Thread(target=f, daemon=True).start()
        self._blokada = threading.Lock()
        self.pobierz: Callable[[str, int, bool], bytes] = _pobierz_http
        self.wyslij_plik: Callable[[str, bytes, bool], None] = _wyslij_http
        self.katalog_plikow: Path | None = None  # pliki czekające na „Zezwól”; None: katalog danych OpenKamil

    @property
    def powitanie(self) -> Dwujezyczny:
        if not nowosci.wlaczona("biurko"):
            return POWITANIE
        return z_przekladem(POWITANIE + O_BIURKU, POWITANIE.en + O_BIURKU.en)

    def jezyk_osoby(self, zespol: str, osoba: str) -> bool:  # noqa: ARG002  (identyfikator osoby w Teams jest jeden)
        """Czy po angielsku, zanim ta osoba cokolwiek zleciła (powitanie)."""
        return self._po_angielsku.get(osoba, False)

    # Adres Bot Connectora i imiona przychodzą z każdą aktywnością; potrzebne do odpowiedzi także po restarcie.
    def zapamietaj(self, a: dict) -> None:
        rozmowa = (a.get("conversation") or {}).get("id") or ""
        service_url = a.get("serviceUrl") or ""
        if rozmowa and service_url:
            self._zapisz_adres(baza_rozmowy(rozmowa), service_url)
        kto = a.get("from") or {}
        if kto.get("id") and kto.get("name"):
            with self._blokada:
                self._nazwy[kto["id"]] = str(kto["name"])[:80]
        if kto.get("id") and (en := teams_jezyk.z_aktywnosci(a)) is not None:
            self._po_angielsku[kto["id"]] = en
        nowe = zalaczniki_z(a)
        self.zalaczniki.dodaj(nowe)
        if a.get("type") == "messageDelete":
            miejsce, nr = _miejsce_z(a)[0], str(a.get("id") or "")
            self.zalaczniki.usun(lambda z: z.rozmowa == miejsce and z.wiadomosc == nr)
        if _rodzaj_rozmowy(a) == "personal" and rozmowa and kto.get("id") and a.get("type") in ("message", "invoke"):
            self._zapisz_adres(_klucz_prywatnej(kto["id"]), rozmowa)
        try:
            _nazwy_miejsc(a)
            self._zapamietaj_wiadomosc(a, nowe)
        except Exception:  # noqa: BLE001  (historia to dodatek; zlecenie idzie dalej)
            log.warning("teams: nie zapisałem wiadomości w historii", exc_info=True)

    def _prywatna_z(self, osoba: str) -> str | None:
        """Rozmowa prywatna tej osoby z Kamilem (zapamiętana z jej wiadomości), także po restarcie."""
        try:
            return self.adres(_klucz_prywatnej(osoba))
        except BladTeams:
            return None

    def _zapamietaj_wiadomosc(self, a: dict, pliki: list[Zalacznik]) -> None:
        """Wiadomość (także bez „@Kamil”), jej edycja albo usunięcie do historii w bazie: kontekst wątku i
        rozmowa_szukaj działają po restarcie. Wiadomości Kamila tu nie ma (są w dzienniku rozmowy)."""
        if a.get("type") not in ("message", "messageUpdate", "messageDelete") or not a.get("id"):
            return
        kto = a.get("from") or {}
        if kto.get("id") and kto.get("id") == (a.get("recipient") or {}).get("id"):
            return
        rozmowa, watek, _ = _miejsce_z(a)
        id_ = str(a["id"])
        if a["type"] == "messageDelete":
            historia.zmien(rozmowa, id_, kto.get("id"), None)
            return
        tekst, _ = tekst_z_aktywnosci(a)
        if a["type"] == "messageUpdate":
            historia.zmien(rozmowa, id_, kto.get("id"), tekst)
            return
        if not kto.get("id"):
            return
        historia.zapisz(
            zespol=zespol_z(a),
            rozmowa=rozmowa,
            watek=watek or id_,
            wiadomosc=id_,
            autor=kto["id"],
            imie=kto.get("name"),
            tekst=tekst,
            pliki=[z.nazwa for z in pliki],
            rodzaj=_rodzaj_rozmowy(a),
        )

    def kontekst(self, miejsce: Miejsce, prywatna: bool) -> Kontekst:
        """Wątek z kanału (także wiadomości sprzed „@Kamil”) i ostatnie posty kanału przed nim, z historii tego, co
        Teams dał Kamilowi (zapis w bazie, więc także po restarcie). W rozmowie prywatnej tło bierze rdzeń rozmowy
        z dziennika."""
        if prywatna:
            return Kontekst()
        od = datetime.now(UTC) - timedelta(seconds=TLO_KANALU_S)
        tu = historia.rozmowa(miejsce.rozmowa)
        watek = tuple(z.wpis() for z in tu if z.watek == miejsce.watek)
        kanal = "@thread.tacv2" in miejsce.rozmowa  # kanał: posty to początki wątków; czat grupowy: każda wiadomość
        tlo = [
            z.wpis()
            for z in tu
            if z.watek != miejsce.watek and z.czas >= od and not z.usunieta and (not kanal or z.watek == z.wiadomosc)
        ]
        return Kontekst(watek=watek, tlo=tuple(tlo[-TLO_KANALU:]))

    def _zapisz_adres(self, rozmowa: str, service_url: str) -> None:
        with self._blokada:
            if self._adresy.get(rozmowa) == service_url:
                return
            self._adresy[rozmowa] = service_url
        klucz = _klucz_adresu(rozmowa)
        try:
            with sesja() as s:
                m = s.get(Meta, klucz)
                if m is None:
                    s.add(Meta(klucz=klucz, wartosc=service_url[:512]))
                else:
                    m.wartosc = service_url[:512]
        except IntegrityError:
            log.debug("teams: adres rozmowy zapisany równolegle")

    def adres(self, rozmowa: str) -> str:
        with self._blokada:
            if a := self._adresy.get(rozmowa):
                return a
        with sesja() as s:
            m = s.get(Meta, _klucz_adresu(rozmowa))
        if m is None:
            raise BladTeams(0, "nie znam adresu tej rozmowy w Teams (Kamil nie dostał z niej jeszcze wiadomości)")
        with self._blokada:
            self._adresy[rozmowa] = m.wartosc
        return m.wartosc

    def nazwa_osoby(self, osoba: str) -> str | None:
        with self._blokada:
            return self._nazwy.get(osoba)

    # --- wysyłka ----------------------------------------------------------------------------------------------------
    @staticmethod
    def _rozmowa_watku(miejsce: Miejsce) -> str:
        """Odpowiedź w wątku kanału idzie do rozmowy `kanał;messageid=<post>`. Rozmowa prywatna i czat nie mają wątków."""
        if miejsce.rozmowa.endswith("@thread.tacv2") or miejsce.rozmowa.endswith("@thread.skype"):
            if miejsce.watek and miejsce.watek.isdigit():
                return f"{miejsce.rozmowa};messageid={miejsce.watek}"
        return miejsce.rozmowa

    def _wyslij(self, miejsce: Miejsce, aktywnosc: dict) -> str | None:
        rozmowa = self._rozmowa_watku(miejsce)
        return self.lacze.wyslij(self.adres(miejsce.rozmowa), rozmowa, aktywnosc)

    def wiadomosc(self, tekst: str, wzmianka: str | None = None) -> dict:
        tresc = na_teams(tekst)
        a: dict = {"type": "message", "textFormat": "markdown", "text": tresc, "entities": [OD_AI]}
        if wzmianka and (imie := self.nazwa_osoby(wzmianka)):
            znacznik = f"<at>{html.escape(imie)}</at>"
            # cytat, lista, tabela, nagłówek i kod działają tylko od początku wiersza
            blok = _PUNKT.match(tresc) or tresc.lstrip().startswith((">", "|", "#", "```"))
            a["text"] = f"{znacznik}\n\n{tresc}" if blok else f"{znacznik} {tresc}"
            a["entities"].append({"type": "mention", "text": znacznik, "mentioned": {"id": wzmianka, "name": imie}})
        return a

    def znak_pracy(self, miejsce: Miejsce, wiadomosc: str, wlacz: bool) -> None:
        """Wskaźnik pisania. Teams gasi go sam po kilku sekundach albo przy następnej wiadomości Kamila."""
        if not wlacz:
            return
        try:
            self._wyslij(miejsce, {"type": "typing"})
        except Exception as e:  # noqa: BLE001  (znak pracy jest pomocniczy)
            log.warning("znak pracy w Teams: %s", e)

    def odpisz(
        self, miejsce: Miejsce, tekst: str, wzmianka: str | None, przycisk: Przycisk | None = None
    ) -> str | None:
        a = self.wiadomosc(tekst, wzmianka)
        if przycisk is not None:
            a["attachments"] = [karta_z_przyciskiem(przycisk)]
        return self._wyslij(miejsce, a)

    def zdejmij_przycisk(self, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None) -> None:
        a = self.wiadomosc(tekst, wzmianka)  # bez załącznika z przyciskiem
        self.lacze.zmien(self.adres(miejsce.rozmowa), self._rozmowa_watku(miejsce), nr, a)

    def napisz(self, rozmowa: str, tekst: str, przycisk: Przycisk | None = None) -> str | None:
        a = self.wiadomosc(tekst)
        if przycisk is not None:
            a["attachments"] = [karta_z_przyciskiem(przycisk)]
        return self.lacze.wyslij(self.adres(baza_rozmowy(rozmowa)), rozmowa, a)

    def zmien_tekst(self, rozmowa: str, nr: str, tekst: str) -> None:
        self.lacze.zmien(self.adres(baza_rozmowy(rozmowa)), rozmowa, nr, self.wiadomosc(tekst))

    def usun_wiadomosc(self, rozmowa: str, nr: str) -> None:
        self.lacze.usun(self.adres(baza_rozmowy(rozmowa)), rozmowa, nr)

    def obcy(self, rozmowa: str, zespol: str) -> bool:
        """Czy rozmowę czyta ktoś spoza organizacji (gość, kanał współdzielony z inną firmą)."""
        baza = baza_rozmowy(rozmowa)
        return self.lacze.obcy(self.adres(baza), baza, zespol)

    # --- pliki ---------------------------------------------------------------------------------------------------------
    @property
    def _emulator(self) -> bool:
        return bool(getattr(self.lacze, "emulator", False))

    def _zalaczniki_zlecenia(self, miejsce: Miejsce, zlecajacy: str, prywatna: bool) -> list[Zalacznik]:
        wynik, widziane = [], set()
        for z in reversed(self.zalaczniki.lista()):  # ten sam plik przysłany ponownie liczy się z nowszej wiadomości
            if z.rozmowa != miejsce.rozmowa:
                continue
            # Rozmowa prywatna: każda wiadomość to osobny wątek, a plik bywa wysłany chwilę przed prośbą.
            if not (z.watek == miejsce.watek or (prywatna and z.autor == zlecajacy)):
                continue
            if z.adres not in widziane:
                widziane.add(z.adres)
                wynik.append(z)
        return wynik[::-1]

    def _pobierz(self, z: Zalacznik) -> bytes:
        """Plik z OneDrive/SharePointa (link z podpisem) albo obraz wklejony do rozmowy (Bot Connector, token bota).
        Od 1 marca 2027 link do pliku działa tylko z tokenem, a ten ma centrala: gdy Microsoft odmówi, prosimy ją."""
        if adres_pliku_dozwolony(z.adres, self._emulator) or not z.rodzaj.startswith("image/"):
            try:
                return self.pobierz(z.adres, pl.MAX_Z_ROZMOWY, self._emulator)
            except PermissionError:
                przez_centrale = getattr(self.lacze, "pobierz_plik", None)
                if przez_centrale is None or not z.przepustka:
                    raise
                return przez_centrale(z.adres, z.przepustka, pl.MAX_Z_ROZMOWY)
        pobierz_zalacznik = getattr(self.lacze, "pobierz_zalacznik", None)
        if pobierz_zalacznik is None:  # przez centralę: token bota jest tylko tam, więc obraz bierze ona
            przez_centrale = getattr(self.lacze, "pobierz_plik", None)
            if przez_centrale is None or not z.przepustka:  # starsza centrala
                raise NotImplementedError
            return przez_centrale(z.adres, z.przepustka, pl.MAX_Z_ROZMOWY)
        return pobierz_zalacznik(z.adres, pl.MAX_Z_ROZMOWY)

    def _tresc(self, z: Zalacznik) -> bytes:
        """Odłożona kopia albo plik z Teams (i jego kopia na później). Jeden plik pobiera naraz jeden wątek."""
        with self._blokada:
            blokada = self._pobierane.get(z.adres) or threading.Lock()
            self._pobierane[z.adres] = blokada
        with blokada:
            if (kopia := self.zalaczniki.kopia(z.adres)) is not None:
                return kopia.read_bytes()
            if z.adres in self._wygasle:
                raise PermissionError(LINK_WYGASL)
            try:
                tresc = self._pobierz(z)
                if Path(z.nazwa).suffix.lower() not in (".txt", ".md", ".csv", ".html", ".htm") and tresc[
                    :15
                ].lstrip().lower().startswith((b"<!doctype html", b"<html")):
                    raise PermissionError("strona logowania zamiast pliku")
            except PermissionError:
                self._wygasle.add(z.adres)
                raise
            self.zalaczniki.zapisz_kopie(z.adres, tresc)
            return tresc

    def pobierz_od_razu(self, a: dict) -> None:
        """Pliki z tej wiadomości prywatnej w tle: prośba o nie może przyjść jutro, a link działa krótko."""
        if _rodzaj_rozmowy(a) != "personal":
            return
        pliki = [z for z in zalaczniki_z(a) if z.rodzaj == PLIK_DO_POBRANIA or z.rodzaj.startswith("image/")]

        def pobierz() -> None:
            with self._naraz:
                for z in pliki:
                    try:
                        self._tresc(z)
                    except NotImplementedError:
                        pass  # obraz wklejony, a token bota jest w centrali: powie o tym zlecenie
                    except Exception as e:  # noqa: BLE001  (zlecenie spróbuje jeszcze raz i powie, co dalej)
                        log.warning("plik z Teams od razu po wiadomości: %s", e)

        if pliki:
            self.w_tle(pobierz)

    def pobierz_pliki(self, miejsce: Miejsce, katalog: Path, zlecajacy: str, prywatna: bool) -> list[str]:
        """Pliki z wiadomości wątku (i, w rozmowie prywatnej, z wiadomości tuż przed nią) do `katalog`.
        Każdy rodzaj pliku trafia do pracy (czego plik_czytaj nie przeczyta, otworzy kod_uruchom). Zwraca uwagi
        o plikach, których nie udało się pobrać, prostymi słowami i z drogą dalej. O dawniejszych plikach człowiek nie
        dostaje uwag przy każdej prośbie: Kamil ma je na liście i odzywa się, gdy któryś jest potrzebny."""
        uwagi: list[str] = []
        zajete = pr.zajete(katalog)
        razem = 0
        pominiete: list[str] = []
        utracone: list[tuple[pr.Pochodzenie, str]] = []
        granica = time.time() - WSTECZ_S
        mb = 1024 * 1024
        for z in pr.po_kolei(katalog, self._zalaczniki_zlecenia(miejsce, zlecajacy, prywatna), lambda z: z.skad):
            if pr.mam(katalog, z.adres):
                continue
            dawny = z.czas < granica and not pr.z_tej(katalog, z.skad)

            def brak(uwaga: str, powod: str, z: Zalacznik = z, dawny: bool = dawny) -> None:
                if dawny:
                    utracone.append((z.skad, powod))
                else:
                    uwagi.append(uwaga)

            def za_duzo(z: Zalacznik = z, dawny: bool = dawny) -> None:
                if dawny:
                    utracone.append((z.skad, "nie zmieścił się obok nowszych plików"))
                else:
                    pominiete.append(z.nazwa)

            roz = Path(z.nazwa).suffix.lower()
            if z.rodzaj != PLIK_DO_POBRANIA and not z.rodzaj.startswith("image/"):  # „reference”: link do SharePointa
                link = f" Link: {z.adres}" if z.adres.startswith("https://") else ""
                brak(
                    f"Pliku {z.nazwa} nie pobiorę prosto z Teams: na kanałach i w czatach grupowych Teams daje botom "
                    "pliki dopiero po zgodzie administratora (Microsoft Graph). Wyślij mi go w rozmowie prywatnej "
                    f"albo otworzę link w przeglądarce, gdy dasz mi do niego dostęp.{link}",
                    "Teams nie daje botom plików z kanałów i czatów grupowych, da się go wziąć z rozmowy prywatnej",
                )
                continue
            # Obraz wklejony do czatu Teams bywa bez nazwy i rozszerzenia; rodzaj poznamy po bajtach.
            bez_rozszerzenia = z.rodzaj.startswith("image/") and roz not in obrazy.OBRAZY
            if len(zajete) >= MAX_PLIKOW:
                za_duzo()
                continue
            try:
                tresc = self._tresc(z)
            except NotImplementedError:
                brak(
                    f"Obrazu {z.nazwa} wklejonego do wiadomości jeszcze nie pobiorę. Wyślij go jako plik "
                    "(spinacz, „Prześlij z tego urządzenia”).",
                    "obraz wklejony do wiadomości da się wziąć tylko wtedy, gdy przyjdzie jako plik (spinacz)",
                )
                continue
            except PermissionError:
                brak(
                    f"Teams nie dał mi pobrać pliku {z.nazwa}. Wyślij go jeszcze raz w rozmowie prywatnej.", LINK_WYGASL
                )
                continue
            except Exception as e:  # noqa: BLE001  sieć, limit, adres spoza SharePointa
                log.warning("pobieranie pliku z Teams: %s", e)
                brak(
                    f"Nie udało mi się pobrać pliku {z.nazwa} z Teams (może jest większy niż {pl.MAX_Z_ROZMOWY // mb} "
                    "MB). Podziel go albo wrzuć do folderu, który mi udostępniasz.",
                    f"nie udało się go pobrać (może jest większy niż {pl.MAX_Z_ROZMOWY // mb} MB)",
                )
                continue
            if razem + len(tresc) > MAX_RAZEM:
                za_duzo()
                continue
            nazwa = z.nazwa
            if bez_rozszerzenia:
                wykryte = obrazy.rozszerzenie(tresc)
                if wykryte is None:
                    brak(f"Obrazu {z.nazwa} nie rozpoznałem: {obrazy.INNY_FORMAT}.", "nie rozpoznałem formatu obrazu")
                    continue
                nazwa = (Path(z.nazwa).stem or "obraz") + wykryte
            razem += len(tresc)
            cel = katalog / _bezpieczna_nazwa(nazwa, zajete)
            cel.write_bytes(tresc)
            pr.dopisz(cel, z.skad)
        if pominiete:
            uwagi.append(
                f"Wziąłem {len(zajete)} plików z wątku (do {MAX_PLIKOW} plików i {MAX_RAZEM // mb} MB naraz); nie "
                f"pobrałem: {', '.join(pominiete[:10])}{' i innych' if len(pominiete) > 10 else ''}. Wyślij je w "
                "kolejnej wiadomości albo spakuj do ZIP-a."
            )
        pr.utracone(katalog, utracone)
        return uwagi

    def _katalog_zgod(self) -> Path:
        if self.katalog_plikow is None:
            from openkamil.config import ustawienia

            self.katalog_plikow = Path(ustawienia().katalog_danych) / "teams-pliki"
        return self.katalog_plikow

    def _sprzatnij_zgody(self, katalog: Path) -> None:
        granica = time.time() - WAZNOSC_ZGODY_S
        for d in katalog.iterdir() if katalog.is_dir() else ():
            try:
                if d.is_dir() and d.stat().st_mtime < granica:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue

    def wyslij_pliki(self, miejsce: Miejsce, pliki: tuple[Path, ...]) -> wysylka_plikow.NieDoszly | str | None:
        """Gotowe pliki Kamila. Teams pozwala botowi wysłać plik tylko w rozmowie prywatnej i tylko po „Zezwól”
        na karcie zgody na plik (plik trafia wtedy do OneDrive tej osoby). None: karty są w rozmowie."""
        if "@thread" in miejsce.rozmowa:  # kanał albo czat grupowy: plik idzie do rozmowy prywatnej zlecającego
            with sesja() as s:
                osoba = dziennik.zlecajacy(s, miejsce)
            prywatna = self._prywatna_z(osoba) if osoba else None
            if prywatna is None:
                return KANAL_BEZ_PLIKOW
            tam = Miejsce(KANAL, miejsce.zespol, prywatna, None)
            try:
                zdanie = "Plik z wątku na kanale (Teams nie pozwala mi dodać go w wątku):"
                self._wyslij(tam, self.wiadomosc(slowa_kart.do_osoby(zdanie, miejsce, osoba)))
            except Exception as e:  # noqa: BLE001
                log.warning("plik z kanału do rozmowy prywatnej: %s", e)
                return KANAL_BEZ_PLIKOW
            wynik = self.wyslij_pliki(tam, pliki) or wysylka_plikow.NieDoszly.z("Teams", "", poszly=pliki)
            wynik.prywatnie = PLIK_W_PRYWATNEJ
            return wynik
        katalog = self._katalog_zgod()
        self._sprzatnij_zgody(katalog)
        with sesja() as s:
            osoba = dziennik.zlecajacy(s, miejsce)

        def jeden(p: Path) -> str | None:
            try:
                rozmiar = p.stat().st_size
            except OSError as e:
                log.warning("plik do Teams: %s", e)
                return tu("pliku nie dało się odczytać na tym komputerze")
            if rozmiar > MAX_WYSYLKA:
                return f"plik {p.name} jest większy niż 50 MB"
            token = secrets.token_urlsafe(12)
            kopia = katalog / token / p.name
            kopia.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, kopia)
            opis = slowa_kart.do_osoby(f"Plik od Kamila: {p.name}", miejsce, osoba or "")
            karta = {
                "contentType": ZGODA_NA_PLIK,
                "name": p.name,
                "content": {
                    "description": opis,
                    "sizeInBytes": rozmiar,
                    "acceptContext": {"plik": token},
                    "declineContext": {"plik": token},
                },
            }
            try:
                self._wyslij(miejsce, {"type": "message", "summary": opis, "attachments": [karta]})
            except Exception as e:  # noqa: BLE001
                log.warning("karta zgody na plik w Teams: %s", e)
                pewne = isinstance(e, BrakLacza)
                if not pewne and isinstance(e, (BladTeams, *SIEC)) and moglo_dojsc(e):
                    raise NieWiadomo(str(e)) from None  # kopia zostaje, żeby „Zezwól” na karcie zadziałało
                shutil.rmtree(kopia.parent, ignore_errors=True)
                if pewne or bez_sieci(e):
                    raise wysylka_plikow.BrakLacza from None
                return "Teams nie przyjął pliku"
            return None

        return wysylka_plikow.po_kolei("Teams", pliki, jeden)

    def zgoda_na_plik(self, a: dict) -> dict:
        """Kliknięcie „Zezwól” albo „Odrzuć” na karcie pliku (invoke `fileConsent/invoke`). Odpowiedź: 200 bez treści."""
        v = a.get("value") or {}
        kontekst = v.get("context") or {}
        token = str(kontekst.get("plik") or "") if isinstance(kontekst, dict) else ""
        rozmowa = (a.get("conversation") or {}).get("id") or ""
        if not token or not re.fullmatch(r"[\w-]{8,64}", token):
            return {}
        folder = self._katalog_zgod() / token
        w_drodze, wyslany = folder.with_name(f"{token}.w-drodze"), folder.with_name(f"{token}.wyslany")
        plik = _plik_w(folder)
        osoba = (a.get("from") or {}).get("id") or ""
        m = Miejsce(KANAL, zespol_z(a) or "", baza_rozmowy(rozmowa), "")

        def odpisz(tekst: str) -> None:
            self._napisz_cicho(rozmowa, slowa_kart.do_osoby(tekst, m, osoba))

        if plik is None:
            if jest := _plik_w(wyslany):
                odpisz(f"Plik {jest.name} już wysłałem, jest w Twoim OneDrive.")
                return {}
            if idzie := _plik_w(w_drodze):
                odpisz(
                    f"Plik {idzie.name} już wysyłałem, więc nie wysyłam go drugi raz. Jeśli za chwilę nie będzie go w "
                    "Twoim OneDrive, poproś mnie o niego jeszcze raz.",
                )
                return {}
            odpisz("Tego pliku już nie mam (czekał na zgodę ponad dobę). Poproś mnie o niego jeszcze raz.")
            return {}
        if v.get("action") != "accept":
            shutil.rmtree(folder, ignore_errors=True)
            odpisz(f"Dobrze, nie wysłałem pliku {plik.name}.")
            return {}
        info = v.get("uploadInfo") or {}
        try:
            folder.rename(w_drodze)  # drugie kliknięcie w tej samej chwili już go nie wyśle
        except OSError:
            return {}
        plik = w_drodze / plik.name
        try:
            self._do_onedrive(info, plik.read_bytes())
        except Exception as e:  # noqa: BLE001
            log.warning("wysyłka pliku do OneDrive (Teams): %s", e)
            if _plik_mogl_dojsc(e):
                link = str(info.get("contentUrl") or "")
                gdzie = f" Sprawdź tutaj: {link}" if link.startswith("https://") else " Sprawdź w swoim OneDrive."
                odpisz(
                    f"Nie wiem, czy plik {plik.name} doszedł, bo OneDrive tego nie potwierdził. Nie wysyłam go drugi "
                    f"raz, żeby nie było dwóch.{gdzie}\n\nJeśli go tam nie ma, poproś mnie o niego jeszcze raz.",
                )
                return {}
            w_drodze.rename(folder)  # na pewno nie doszedł: „Zezwól” może spróbować znowu
            odpisz(
                tu(
                    f"Nie udało mi się wysłać pliku {plik.name}. Plik jest zapisany w OpenKamil na komputerze, na którym pracuję."
                ),
            )
            return {}
        plik.write_bytes(b"")  # zostaje sama nazwa, żeby następne kliknięcie dostało prawdziwą odpowiedź
        w_drodze.rename(wyslany)
        zalacznik = {
            "contentType": PLIK_WYSLANY,
            "contentUrl": info.get("contentUrl"),
            "name": info.get("name") or plik.name,
            "content": {"uniqueId": info.get("uniqueId"), "fileType": info.get("fileType") or plik.suffix.lstrip(".")},
        }
        try:
            self.lacze.wyslij(
                self.adres(baza_rozmowy(rozmowa)), rozmowa, {"type": "message", "attachments": [zalacznik]}
            )
        except Exception as e:  # noqa: BLE001  plik jest już w OneDrive
            log.warning("karta pliku w Teams: %s", e)
        return {}

    def _do_onedrive(self, info: dict, tresc: bytes) -> None:
        """Od 1 marca 2027 OneDrive przyjmie plik tylko z tokenem, a ten ma centrala: gdy odmówi, wysyła ona."""
        adres = str(info.get("uploadUrl") or "")
        try:
            self.wyslij_plik(adres, tresc, self._emulator)
        except PermissionError:
            przez_centrale = getattr(self.lacze, "oddaj_plik", None)
            if przez_centrale is None or not info.get("przepustka"):
                raise
            przez_centrale(adres, str(info["przepustka"]), tresc)

    def _napisz_cicho(self, rozmowa: str, tekst: str) -> None:
        try:
            self.napisz(rozmowa, tekst)
        except Exception as e:  # noqa: BLE001
            log.warning("wiadomość o pliku w Teams: %s", e)

    # --- karty ---------------------------------------------------------------------------------------------------------
    def _wyslij_karte(self, miejsce: Miejsce, karta: dict, streszczenie: str) -> str | None:
        return self._wyslij(miejsce, {"type": "message", "summary": streszczenie[:200], "attachments": [karta]})

    def zmien_karte(self, rozmowa: str, nr: str, karta: dict, streszczenie: str = "") -> None:
        """Ta sama wiadomość z nową kartą, dla wszystkich w rozmowie. `rozmowa` jak przy wysyłce (z `;messageid=`)."""
        a = {"type": "message", "summary": streszczenie[:200], "attachments": [karta]}
        self.lacze.zmien(self.adres(baza_rozmowy(rozmowa)), rozmowa, nr, a)

    def karta(self, miejsce: Miejsce, id_: int) -> str | None:
        """Karta zgody szkicu w wątku. Miejsce karty zapamiętujemy, żeby zdjąć przyciski po decyzji w aplikacji."""
        sz = szkice.szkic(id_)
        if sz is None:
            return None
        j = slowa_kart.w_jezyku(sz)
        nr = self._wyslij_karte(miejsce, karta_zgody(sz), f"{j('Czeka na Twoją zgodę:')} {slowa_kart.tytul(sz)}")
        if nr:
            zgoda.zapamietaj_karte(id_, self._rozmowa_watku(miejsce), nr, KANAL)
        return nr

    def karta_prosby(self, miejsce: Miejsce, p: prosby.Prosba) -> str | None:
        j = slowa_kart.w_jezyku(p)
        return self._wyslij_karte(miejsce, karta_prosby(p), f"{j('Wymaga uwagi:')} {slowa_kart.tytul(p)}")

    def karta_pytan(self, miejsce: Miejsce, a: pytania.Ankieta) -> str | None:
        return self._wyslij_karte(miejsce, karta_pytan(a), tekst_pytan(a))

    def odswiez_pytania(self, a: pytania.Ankieta) -> None:
        """Po odpowiedzi: ta sama karta pokazuje następne pytanie albo komplet odpowiedzi."""
        if a.miejsce is None or not a.wiadomosc:
            return
        try:
            self.zmien_karte(self._rozmowa_watku(a.miejsce), a.wiadomosc, karta_pytan(a), tekst_pytan(a))
        except Exception as e:  # noqa: BLE001  (karta jest pomocnicza; odpowiedź już zapisana)
            log.warning("karta pytań w Teams: %s", e)

    def odswiez_prosbe(self, p: prosby.Prosba) -> None:
        """Prośba zamknięta (na czacie, w pasku okna albo po 10 minutach): karta traci przyciski."""
        if p.miejsce is None or not p.wiadomosc:
            return
        try:
            karta = karta_prosby_zamknietej(p, self.nazwa_osoby)
            self.zmien_karte(self._rozmowa_watku(p.miejsce), p.wiadomosc, karta, slowa_kart.tytul(p))
        except Exception as e:  # noqa: BLE001
            log.warning("karta prośby w Teams: %s", e)

    def karta_rutyn(self, miejsce: Miejsce, moje: list[dict], en: bool = False) -> str | None:
        """Karta „Twoje stałe zadania” w wątku, z przyciskami Wstrzymaj albo Wznów i Usuń przy każdej."""
        from openkamil.rutyny import teams_rutyn

        return self._wyslij_karte(miejsce, teams_rutyn.karta(moje, en=en), teams_rutyn.streszczenie(moje, en))

    def karta_zadania(self, miejsce: Miejsce, id_: int, zdanie: str, en: bool = False) -> str | None:
        """„Od teraz sam będę…” w wątku, z przyciskami Zmień i Zatrzymaj (zgoda na całe zadanie)."""
        from openkamil import zakres_przyciski

        return self._wyslij_karte(miejsce, zakres_przyciski.teams_karta(id_, zdanie, en), zdanie)

    def karta_aplikacji(self, miejsce: Miejsce, aplikacje: list[dict], en: bool = False) -> str | None:
        """Karta „Aplikacje Kamila” w wątku, z przyciskami Sprawdź i Odłącz przy każdej."""
        from openkamil.aplikacje import teams_aplikacji

        karta = teams_aplikacji.karta(aplikacje, en=en)
        return self._wyslij_karte(miejsce, karta, teams_aplikacji.streszczenie(aplikacje, en))

    def rozmowa_prywatna(self, osoba: str) -> str | None:
        """Rozmowa prywatna tej osoby z Kamilem; None, gdy jeszcze do niego nie pisała (bot nie zacznie jej sam)."""
        return self._prywatna_z(osoba)

    def pokaz_wazny(self, zespol: str, rozmowa: str, mail: Mail) -> tuple[str, str] | None:
        from openkamil import wazny_mail
        from openkamil.kanaly import teams_wazny

        nr = self._wyslij_karte(Miejsce(KANAL, zespol, rozmowa, ""), teams_wazny.karta(mail), wazny_mail.tresc(mail))
        return (rozmowa, nr) if nr else None

    def zawolaj(self, osoba: str) -> str:
        """Samo imię do powitania. Puste, gdy go nie znamy albo firma zapisuje osoby jako „Nowak, Ania”."""
        imie = self.nazwa_osoby(osoba) or ""
        return "" if "," in imie else next(iter(imie.split()), "")

    def pokaz_zadania(
        self, rozmowa: str, watek: str | None, osoba: str, zadania: tuple, en: bool, powitanie: bool = False
    ) -> str | None:
        from openkamil.kanaly import teams_start

        kogo = self.zawolaj(osoba)
        karta = teams_start.karta(osoba, kogo, zadania, en, powitanie)
        gdzie = Miejsce(KANAL, "", rozmowa, watek or "")
        return self._wyslij_karte(gdzie, karta, teams_start.streszczenie(kogo, en, powitanie))

    def pokaz_rozstrzygniecie(self, sz: WidokSzkicu, kto: str | None, uwaga: str | None = None) -> dict | None:
        """Karta zgody po decyzji (w Teams albo w aplikacji): bez przycisków, z wynikiem. Zwraca nową kartę."""
        gdzie = zgoda.karta(sz.id)
        karta = karta_rozstrzygnieta(sz, kto, uwaga, self.nazwa_osoby)
        if gdzie is None:
            return karta
        try:
            self.pokaz_rozstrzygniete(*gdzie, sz, kto, uwaga)
        except Exception as e:  # noqa: BLE001  (decyzja już zapisana)
            log.warning("karta zgody w Teams: %s", e)
            kopie_karty.zgas(sz, kto, uwaga)
            return karta
        if sz.stan in szkice.BEZ_PRZYCISKOW:
            zgoda.zamknij_karte(sz.id)
            kopie_karty.zgas(sz, kto, uwaga, poza=gdzie)
        return karta

    def pokaz_rozstrzygniete(
        self, rozmowa: str, nr: str, sz: WidokSzkicu, kto: str | None, uwaga: str | None = None
    ) -> None:
        """Jedna wiadomość z kartą: wynik zamiast przycisków."""
        karta, j = karta_rozstrzygnieta(sz, kto, uwaga, self.nazwa_osoby), slowa_kart.w_jezyku(sz)
        self.zmien_karte(rozmowa, nr, karta, f"{j(zgoda.stan_karty(sz))}: {slowa_kart.tytul(sz)}")

    def pokaz_postep(self, miejsce: Miejsce, w: Widok, nr: str | None) -> str | None:
        """Jedna wiadomość „Kamil pracuje…”: pierwsza w wątku, potem edytowana w miejscu. Usuwania nie ma: przekaźnik
        centrali zna tylko wysyłkę i zmianę."""
        a = {"type": "message", "textFormat": "markdown", "text": tekst_postepu(w)}
        if nr is None:
            return self._wyslij(miejsce, a)
        self.lacze.zmien(self.adres(miejsce.rozmowa), self._rozmowa_watku(miejsce), nr, a)
        return nr


# --- kliknięcia w kartach (invoke adaptiveCard/action) -----------------------------------------------------------------
_aktywny: TeamsKanal | None = None


def zarejestruj_kanal(kanal: TeamsKanal | None) -> None:
    """Kanał Teams tego procesu: przez niego aplikacja zdejmuje przyciski z karty po decyzji poza Teams."""
    global _aktywny
    _aktywny = kanal


def aktywny_kanal() -> TeamsKanal | None:
    return _aktywny


def odswiez_karte(id_: int, kto: str | None, uwaga: str | None = None) -> None:
    """Szkic z Teams rozstrzygnięty poza Teams (w aplikacji, zgodą w słowach): karta pokazuje wynik."""
    sz = szkice.szkic(id_)
    if _aktywny is None or sz is None or sz.kanal != KANAL:
        return
    _aktywny.pokaz_rozstrzygniecie(sz, kto, uwaga)


def odpowiedz_tekstem(tekst: str) -> dict:
    """Komunikat widoczny tylko dla klikającego; karta zostaje bez zmian."""
    return {"statusCode": 200, "type": ODPOWIEDZ_TEKST, "value": tekst}


def odpowiedz_karta(karta: dict) -> dict:
    return {"statusCode": 200, "type": ODPOWIEDZ_KARTA, "value": karta["content"]}


def jezyk_przycisku(en: bool) -> dict:
    """Dopisek w danych przycisku karty z listą: Teams nie odsyła treści klikniętej karty, a język ma zostać."""
    return {"en": True} if en else {}


def _karta_kliknieta(czasownik: str, dane: dict) -> object | None:
    """Karta, z której przyszło kliknięcie: od niej zależy język odpowiedzi."""
    if czasownik in (ZATWIERDZ, ODRZUC, POPRAW):
        return szkice.szkic(int(dane["id"])) if str(dane.get("id")).isdigit() else None
    if czasownik == PROSBA:
        return prosby.prosba(str(dane.get("id") or ""))
    if czasownik == ZADANIE:
        from openkamil import zakres_przyciski

        return zakres_przyciski.jezyk(dane.get("id"))
    if czasownik in (RUTYNA, APLIKACJA, WAZNY, START):
        return slowa_kart.Lista(bool(dane.get("en")))
    return pytania.ankieta(str(dane.get("a") or "")) if czasownik == PYTANIE else None


def obsluz_akcje(a: dict, rozmowa: Rozmowa, kanal: TeamsKanal) -> dict:
    from openkamil.kanaly import teams_biurko

    odp = teams_biurko.klik(a, rozmowa, kanal, lambda b: _odpowiedz_na_klik(b, rozmowa, kanal))
    return _odpowiedz_na_klik(a, rozmowa, kanal) if odp is None else odp


def _odpowiedz_na_klik(a: dict, rozmowa: Rozmowa, kanal: TeamsKanal) -> dict:
    """Kliknięcie Action.Execute w karcie Kamila. Zwraca treść odpowiedzi na `invoke` (Universal Actions); komunikat
    dla klikającego jest w języku karty, a bez karty w języku jego wiadomości."""
    odp = _obsluz_akcje(a, rozmowa, kanal)
    if odp.get("type") != ODPOWIEDZ_TEKST:
        return odp
    akcja = (a.get("value") or {}).get("action") or {}
    m = Miejsce(KANAL, zespol_z(a) or "", baza_rozmowy((a.get("conversation") or {}).get("id") or ""), "")
    karta = _karta_kliknieta(str(akcja.get("verb") or ""), akcja.get("data") or {})
    return {**odp, "value": slowa_kart.do_osoby(odp["value"], m, (a.get("from") or {}).get("id") or "", karta)}


def _obsluz_akcje(a: dict, rozmowa: Rozmowa, kanal: TeamsKanal) -> dict:
    if a.get("name") == "fileConsent/invoke":
        return kanal.zgoda_na_plik(a)
    v = a.get("value") or {}
    akcja = v.get("action") or {}
    czasownik = str(akcja.get("verb") or "")
    if a.get("name") != "adaptiveCard/action" or not czasownik.startswith(CZASOWNIK):
        return odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    dane = akcja.get("data") or {}
    zespol, osoba = zespol_z(a), (a.get("from") or {}).get("id") or ""
    if not zespol or not osoba:
        return odpowiedz_tekstem("Nie wiem, kto kliknął.")
    kto = f"{KANAL}:{zespol}:{osoba}"
    if czasownik in (ZATWIERDZ, ODRZUC, POPRAW):
        return _klik_szkicu(czasownik, dane, kto, osoba, zespol, a, rozmowa, kanal)
    if czasownik == PROSBA:
        r = prosby.rozstrzygnij(str(dane.get("id") or ""), str(dane.get("stan") or ""), kto)
        if not r.ok or r.prosba is None:
            return odpowiedz_tekstem(r.tekst)
        return odpowiedz_karta(karta_prosby_zamknietej(r.prosba, kanal.nazwa_osoby))
    if czasownik == PYTANIE and (f := pytania.ankieta(str(dane.get("a") or ""))) is not None and f.formularz:
        r = teams_formularz.klik(f, dane, kto)
        return odpowiedz_karta(karta_pytan(f)) if r.ok else odpowiedz_tekstem(r.tekst)
    if czasownik == PYTANIE:
        tresc = dane.get("o") or dane.get(POLE_ODPOWIEDZI) or ""
        try:
            nr = int(dane.get("n"))
        except (TypeError, ValueError):
            return odpowiedz_tekstem("Tego pytania już nie ma.")
        r = pytania.odpowiedz(str(dane.get("a") or ""), nr, str(tresc), kto)
        if not r.ok or r.ankieta is None:
            return odpowiedz_tekstem(r.tekst)
        return odpowiedz_karta(karta_pytan(r.ankieta))
    if czasownik == DOKONCZ:
        from openkamil import kolejka

        try:
            id_ = int(dane.get("id"))
        except (TypeError, ValueError):
            return odpowiedz_tekstem("Tego zlecenia już nie ma.")
        r = kolejka.kolejka().dokoncz_zlecenie(id_, kto)
        if not r.ok:
            return odpowiedz_tekstem(r.tekst)
        # Zlecenie ruszyło: karta traci przycisk (kolejne kliknięcie nie dokończy go drugi raz).
        return odpowiedz_karta(_karta([_naglowek(r.tekst)]))
    if czasownik == NAPRAW:
        prywatnie = (a.get("conversation") or {}).get("conversationType") == "personal"  # bez typu: jak na kanale
        return _napraw(str(dane.get("cel") or ""), kto, prywatnie)
    if czasownik == PROJEKT:
        from openkamil.projekty import dla_innych

        id_rozmowy = (a.get("conversation") or {}).get("id") or ""
        m = Miejsce(KANAL, zespol, baza_rozmowy(id_rozmowy), _watek_z_rozmowy(id_rozmowy) or a.get("replyToId"))
        return odpowiedz_tekstem(dla_innych.klik(str(dane.get("id") or ""), kto, slowa_kart.po_angielsku_tu(m, osoba)))
    if czasownik == PANEL:
        from openkamil import panele_rozmowa

        return odpowiedz_tekstem(panele_rozmowa.otworz(str(dane.get("panel") or ""), kto))
    if czasownik == RUTYNA:
        from openkamil.rutyny import teams_rutyn

        return teams_rutyn.klik(dane, kto)
    if czasownik == ZADANIE:
        from openkamil import zakres_przyciski

        id_rozmowy = (a.get("conversation") or {}).get("id") or ""
        watek = _watek_z_rozmowy(id_rozmowy) or a.get("replyToId")
        m = Miejsce(KANAL, zespol, baza_rozmowy(id_rozmowy), watek)
        return zakres_przyciski.teams_klik(dane, kto, m, _rodzaj_rozmowy(a) == "personal", rozmowa)
    if czasownik == WAZNY:
        from openkamil.kanaly import teams_wazny

        rozm = str((a.get("conversation") or {}).get("id") or "")
        return teams_wazny.klik(dane, zespol, osoba, rozm, str(a.get("replyToId") or ""), rozmowa)
    if czasownik == START:
        from openkamil.kanaly import teams_start

        rozm = str((a.get("conversation") or {}).get("id") or "")
        return teams_start.klik(dane, zespol, osoba, rozm, str(a.get("replyToId") or ""), rozmowa, kanal)
    if czasownik == APLIKACJA:
        from openkamil.aplikacje import teams_aplikacji

        rozm, nr = str((a.get("conversation") or {}).get("id") or ""), str(a.get("replyToId") or "")
        return teams_aplikacji.klik(dane, kto, lambda karta, opis: kanal.zmien_karte(rozm, nr, karta, opis))
    return odpowiedz_tekstem("Tego przycisku już nie obsługuję.")


def _napraw(cel: str, kto: str, prywatnie: bool) -> dict:
    """„Napraw”: sprawdzenie skrzynki albo aplikacji bywa dłuższe, niż Teams czeka, a okno otworzy się i tak."""
    from openkamil import naprawy

    wynik: list[naprawy.WynikNaprawy] = []
    praca = lambda: wynik.append(naprawy.napraw(cel, kto, prywatnie=prywatnie))  # noqa: E731
    t = threading.Thread(target=praca, name="teams-napraw", daemon=True)
    t.start()
    t.join(CZAS_ODPOWIEDZI_S)
    if not wynik:
        return odpowiedz_tekstem(
            tu("Sprawdzam to połączenie. Jeśli trzeba się zalogować, za chwilę otworzę okno na komputerze Kamila.")
        )
    if wynik[0].dziala:  # karta traci przycisk
        return odpowiedz_karta(_karta([_naglowek(wynik[0].tekst)]))
    return odpowiedz_tekstem(wynik[0].tekst)


CZAS_ODPOWIEDZI_S = 4.0  # Teams czeka na odpowiedź na kliknięcie kilka sekund; dłuższe wykonanie kończy się w tle


def _zatwierdz_na_czas(id_: int, kto: str, kanal: TeamsKanal, wybor: str | None = None) -> Rozstrzygniecie | None:
    """Zatwierdzenie wykonuje działanie (np. wysyła maila). Gdy trwa dłużej niż `CZAS_ODPOWIEDZI_S`, zwraca None,
    a po skończeniu karta dostaje wynik osobną edycją."""
    from openkamil.kanaly import teams_biurko

    wynik: list[Rozstrzygniecie] = []
    blokada = threading.Lock()
    spoznione = threading.Event()

    def praca() -> None:
        r = szkice.zatwierdz(id_, kto, wybor=wybor)
        with blokada:
            wynik.append(r)
            po_czasie = spoznione.is_set()
        if po_czasie and _wygrany(r) and r.szkic is not None:
            kanal.pokaz_rozstrzygniecie(r.szkic, kto)
            teams_biurko.po_decyzji(kanal, r.szkic, kto)
        elif po_czasie and r.brak and r.szkic is not None and (gdzie := zgoda.karta(id_)):
            # Teams pokazuje już „wykonuję”, a nic nie ruszyło: przyciski wracają razem z tym, co podłączyć.
            kanal.zmien_karte(*gdzie, karta_zgody(r.szkic, r.tekst), r.tekst)

    t = threading.Thread(target=praca, name=f"teams-szkic-{id_}", daemon=True)
    t.start()
    t.join(CZAS_ODPOWIEDZI_S)
    with blokada:
        if wynik:
            return wynik[0]
        spoznione.set()
    return None


def _klik_szkicu(
    czasownik: str, dane: dict, kto: str, osoba: str, zespol: str, a: dict, rozmowa: Rozmowa, kanal: TeamsKanal
) -> dict:
    try:
        id_ = int(dane.get("id"))
    except (TypeError, ValueError):
        return odpowiedz_tekstem(szkice.NIE_MA)
    uwaga = str(dane.get(POLE_UWAGI) or "").strip() if czasownik == POPRAW else ""
    if czasownik == POPRAW and not uwaga:
        return odpowiedz_tekstem("Napisz, co zmienić, i kliknij „Wyślij poprawkę”.")
    if czasownik == ZATWIERDZ:
        r = _zatwierdz_na_czas(id_, kto, kanal, str(dane.get(WYBOR) or "") or None)
        if r is None:  # wykonanie trwa dłużej, niż Teams czeka na odpowiedź: karta „wykonuję”, wynik dojdzie edycją
            sz = szkice.szkic(id_)
            if sz is None:
                return odpowiedz_tekstem("Zatwierdzone, wykonuję.")
            return odpowiedz_karta(karta_rozstrzygnieta(replace(sz, stan=ZATWIERDZONY), kto, None, kanal.nazwa_osoby))
    else:
        r = szkice.odrzuc(id_, kto, uwaga)
    if not _wygrany(r) or r.szkic is None:
        sz = r.szkic
        # Szkic rozstrzygnięty gdzie indziej (np. w aplikacji), a karta jeszcze z przyciskami: pokaż jego stan.
        if (
            sz is not None
            and kto in (sz.kto, sz.osoba)
            and sz.stan in szkice.BEZ_PRZYCISKOW
            and (not zgoda.karta_zamknieta(sz.id) or zgoda.ma_kopie(sz.id))
        ):
            kanal.pokaz_rozstrzygniecie(sz, None)
        return odpowiedz_tekstem(r.tekst)
    sz = r.szkic
    karta = kanal.pokaz_rozstrzygniecie(sz, kto, uwaga or None) or karta_rozstrzygnieta(sz, kto, uwaga or None)
    if uwaga:
        baza = baza_rozmowy((a.get("conversation") or {}).get("id") or "")
        watek = sz.watek or _watek_z_rozmowy((a.get("conversation") or {}).get("id") or "") or a.get("replyToId")
        m = Miejsce(KANAL, zespol, sz.rozmowa or baza, watek)
        czyja = po_zgodzie.do_poprawki(sz, _rodzaj_rozmowy(a) == "personal")
        rozmowa.popraw(m, osoba, zgoda.polecenie_poprawki(sz, uwaga), uwaga, **czyja)
    return odpowiedz_karta(karta)


# --- wejście -----------------------------------------------------------------------------------------------------------
def _dodano_kamila(a: dict) -> bool:
    """Kamil dodany do rozmowy prywatnej: instalacja aplikacji albo Kamil wśród nowych członków."""
    bot = (a.get("recipient") or {}).get("id")
    if a.get("type") == "installationUpdate":
        return (a.get("action") or "").startswith("add")
    if a.get("type") == "conversationUpdate":
        return any(m.get("id") == bot for m in a.get("membersAdded") or [])
    return False


def obsluz(
    a: dict, rozmowa: Rozmowa, kanal: TeamsKanal, spoznione_od: float | None = None, nota: str | None = None
) -> str:
    """Jedna aktywność z Teams. Zwraca, co z nią zrobiono (do logu i testów).
    `spoznione_od`: czekała w przekaźniku, bo komputer był wyłączony od tej chwili (odpowiedź dostaje dopisek).
    `nota`: co o tej prośbie wie program, np. że czekała na połączenie komputera."""
    if not isinstance(a, dict):
        return "pomin"
    kanal.zapamietaj(a)
    if _dodano_kamila(a):
        if _rodzaj_rozmowy(a) != "personal":
            return "dodany"
        osoba = (a.get("from") or {}).get("id") or ""
        id_rozmowy = (a.get("conversation") or {}).get("id") or ""
        if osoba and id_rozmowy and zespol_z(a):
            return "powitanie" if rozmowa.powitaj(zespol_z(a), osoba, id_rozmowy) else "dodany"
        return "dodany"
    z = zdarzenie_z_aktywnosci(a)
    if z is None:
        return "pomin"
    if spoznione_od:
        z = replace(z, spoznione_od=spoznione_od)
    if nota:
        z = replace(z, nota=nota)
    if z.rodzaj is Rodzaj.WIADOMOSC and z.autor and (imie := kanal.nazwa_osoby(z.autor)):
        try:
            from openkamil.zespol import zespol

            zespol().zapamietaj_nazwe(KANAL, z.zespol, z.autor, imie)
        except Exception:  # noqa: BLE001  (imię jest pomocnicze)
            log.debug("teams: nie zapisałem imienia", exc_info=True)
    from openkamil.kanaly import teams_biurko

    if (biurko := teams_biurko.wiadomosc(a, kanal)) is not None:
        return biurko
    wynik = rozmowa.przyjmij(z)
    if wynik is not Decyzja.POMIN:
        kanal.pobierz_od_razu(a)
    return str(wynik)
