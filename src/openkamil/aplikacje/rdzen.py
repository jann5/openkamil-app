"""Podłączone aplikacje (zdalne serwery MCP): zapis, logowanie, test połączenia i wywołania.

- Połączenia leżą w `aplikacje.json` w katalogu danych (plik tylko dla tego użytkownika komputera). Tokeny, klucze
  i dane klienta OAuth są zaszyfrowane kluczem danych OpenKamil; model ich nie widzi, idą tylko w nagłówku do serwera.
- Adres musi być HTTPS i prowadzić do internetu (nie do sieci lokalnej). To samo dotyczy serwera logowania.
- Klucz sprawdzamy przed zapisem: serwer, który go odrzuca, nie trafia na listę.
- Odświeżenie tokenu po jednym naraz; chwilowa awaria (sieć, błąd serwera) nie kasuje połączenia, tylko odmowa
  serwera logowania (token cofnięty albo nieważny).
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil import czego_brakuje, dostepy, naprawy
from openkamil.aplikacje import katalog, rest
from openkamil.aplikacje.katalog import BRAK, KLUCZ, OAUTH, OAUTH_KLIENT
from openkamil.bazy.polaczenia import _klucz
from openkamil.config import ustawienia
from openkamil.pamiec import WLASCICIEL
from openkamil.wiedza import mcp
from openkamil.wiedza.mcp import BladHTTP, BladWiedzy, BrakDostepu
from openkamil.zdania_serwera import tu

PLIK = "aplikacje.json"
MCP, API = "mcp", "api"  # rodzaj aplikacji: serwer MCP albo zwykłe API z kluczem (rest.py)
MAX_OPISU_API = 400
SCIEZKA_POWROTU = "/ai/aplikacje/oauth/powrot"
HOSTY = (mcp.PUBLICZNY,)
MAX_APLIKACJI = 30
MAX_NARZEDZI = 100  # na jedną aplikację
MAX_OPISU = 1000
WAZNOSC_LOGOWANIA = 600  # s na dokończenie logowania w przeglądarce
MAX_LOGOWAN = 10
MAX_WYNIKU = 40_000
ODSWIEZ_LISTE = 24 * 3600  # s: lista narzędzi aplikacji odświeża się przy wywołaniu raz na dobę

# Nagłówki, którymi serwisy chroniące się przed botami oznaczają odmowę (Cloudflare, Vercel).
OCHRONA = ("cf-mitigated", "x-vercel-mitigated", "x-amzn-waf-action")


# --- zapis na dysku ---------------------------------------------------------------------------------------------------
_blokada_pliku = threading.Lock()


def _plik() -> Path:
    return ustawienia().katalog_danych / PLIK


def _wczytaj() -> dict:
    try:
        d = json.loads(_plik().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _zapisz(d: dict) -> None:
    plik = _plik()
    plik.parent.mkdir(parents=True, exist_ok=True)
    tmp = plik.with_name(f".{PLIK}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, plik)


def _zmien(id_: str, **pola) -> dict:
    with _blokada_pliku:
        d = _wczytaj()
        if id_ not in d:
            raise BladWiedzy("Tej aplikacji już nie ma na liście.")
        rek = {**d[id_], **pola}
        d[id_] = {k: v for k, v in rek.items() if v is not None}
        _zapisz(d)
        return d[id_]


def _aad(id_: str, pole: str) -> bytes:
    return f"openkamil-aplikacje:{id_}:{pole}".encode()


def _szyfruj(id_: str, pole: str, dane: dict) -> str:
    nonce = secrets.token_bytes(12)
    return base64.b64encode(
        nonce + AESGCM(_klucz()).encrypt(nonce, json.dumps(dane).encode(), _aad(id_, pole))
    ).decode()


def _odszyfruj(id_: str, pole: str, s: str | None) -> dict | None:
    if not s:
        return None
    try:
        surowe = base64.b64decode(s)
        d = json.loads(AESGCM(_klucz()).decrypt(surowe[:12], surowe[12:], _aad(id_, pole)))
    except (InvalidTag, ValueError, TypeError):
        return None  # inny klucz danych: człowiek połączy ponownie
    return d if isinstance(d, dict) else None


def _teraz() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def rekord(id_: str) -> dict | None:
    return _wczytaj().get(id_)


def rekordy() -> dict[str, dict]:
    return _wczytaj()


def gotowa(r: dict) -> bool:
    """Czy Kamil może teraz korzystać z aplikacji: połączona i niewyłączona przez człowieka (wylaczanie.py)."""
    return polaczona(r) and not r.get("wylaczona")


def polaczona(r: dict) -> bool:
    """Czy połączenie działa: serwer publiczny, zapisany klucz albo ważne logowanie."""
    if r.get("wygaslo"):
        return False
    if r.get("logowanie") == BRAK:
        return True
    if r.get("logowanie") == KLUCZ:
        return bool(r.get("klucz"))
    return bool(r.get("tokeny"))


def widok(r: dict) -> dict:
    """Stan aplikacji do pokazania człowiekowi (bez sekretów)."""
    return {
        "id": r["id"],
        "nazwa": r.get("nazwa") or r["id"],
        "adres": r.get("adres", ""),
        "rodzaj": r.get("rodzaj") or MCP,
        "logowanie": r.get("logowanie", BRAK),
        "polaczona": polaczona(r),
        "wylaczona": bool(r.get("wylaczona")),
        "wygaslo": bool(r.get("wygaslo")),
        "zespol": bool(r.get("zespol")),
        "dodano": r.get("dodano"),
        "polaczono": r.get("polaczono"),
        "narzedzi": len(r.get("narzedzia") or []),
        "test": r.get("test"),
        "katalog": r.get("katalog"),
        "cudza": cudza(r),
        "kto": podlaczyl(r) if cudza(r) else None,
    }


def cudza(r: dict) -> bool:
    """Czy aplikację podłączył ktoś z zespołu, a nie właściciel Kamila (osoba przy tym komputerze)."""
    return r.get("osoba") != WLASCICIEL


def podlaczyl(r: dict) -> str:
    """Kto podłączył, po ludzku. Imię z pamięci zespołu, bez sieci; gdy go nie ma, identyfikator z komunikatora."""
    from openkamil.zespol import zespol

    czesci = str(r.get("kto") or r.get("osoba") or "").split(":", 2)
    nazwa = None
    if len(czesci) == 3:
        try:
            nazwa = zespol().nazwa(*czesci)
        except Exception:  # noqa: BLE001  (bez imienia lista aplikacji i tak ma się pokazać)
            nazwa = None
    return nazwa or f"ktoś z zespołu ({czesci[-1] or 'nie wiadomo kto'})"


def _moze_na_cudza(r: dict, potwierdzam: bool) -> None:
    """Dostęp wpisany przy cudzej aplikacji działa dla tamtej osoby, więc właściciel musi to wiedzieć i potwierdzić."""
    if cudza(r) and not potwierdzam:
        raise CudzaAplikacja(
            f"{r.get('nazwa')} podłączyła inna osoba: {podlaczyl(r)}. Klucz albo logowanie, które tu dodasz, będzie "
            "działać dla niej, nie dla Ciebie. Jeśli chcesz używać tej usługi sam, dodaj ją osobno u siebie."
        )


class CudzaAplikacja(BladWiedzy):
    """Potrzebne wyraźne potwierdzenie, że dostęp ma działać dla innej osoby."""


def lista() -> list[dict]:
    return [widok(r) for r in sorted(_wczytaj().values(), key=lambda r: str(r.get("nazwa") or "").casefold())]


# --- adres i rozpoznanie serwera --------------------------------------------------------------------------------------
def adres(tekst: str) -> str:
    """Adres serwera MCP od człowieka: HTTPS, bez loginu i hasła w adresie, host w internecie."""
    t = (tekst or "").strip()
    if not t:
        raise BladWiedzy("Podaj adres serwera aplikacji, np. https://mcp.example.com/mcp.")
    if "://" not in t:
        t = "https://" + t
    try:
        u = urlsplit(t)
    except ValueError:
        raise BladWiedzy("To nie wygląda na adres serwera.") from None
    if u.scheme == "http" and not mcp.LOKALNE_HTTP:
        raise BladWiedzy("Adres musi zaczynać się od https:// (połączenie szyfrowane).")
    if len(t) > 500 or u.fragment:
        raise BladWiedzy("To nie wygląda na adres serwera aplikacji.")
    t = urlunsplit((u.scheme, u.netloc.lower(), u.path, u.query, ""))
    mcp.sprawdz_adres(t, HOSTY)
    return t


class BladPolaczenia(BladWiedzy):
    """Aplikacja nie działa albo nie da się jej podłączyć. `krok` mówi, co to naprawi (patrz `krok_naprawy`): okno
    pokazuje wtedy swoje zdanie w języku człowieka i jeden przycisk."""

    def __init__(self, tekst: str, krok: str, brak: czego_brakuje.Brak | None = None) -> None:
        super().__init__(tekst, brak=brak)
        self.krok = krok


@dataclass
class Diagnoza:
    """Wynik próby połączenia. `stan`: ok, logowanie, logowanie_klient, klucz, odrzucony, ochrona, brak_uprawnien,
    zly_adres, nie_mcp, awaria, tempo, niedostepny."""

    stan: str
    tekst: str
    narzedzia: list[dict] | None = None
    serwer: str | None = None  # nazwa serwera z odpowiedzi na initialize


TEKSTY = {
    "ok": "Połączenie działa.",
    "logowanie": "Serwer wymaga zalogowania. Kliknij „Zaloguj”, a strona logowania otworzy się w przeglądarce.",
    "logowanie_klient": (
        "Ta usługa nie pozwala zalogować się jednym przyciskiem. Wpisz identyfikator (i sekret, jeśli jest) "
        "połączenia założonego u dostawcy albo użyj klucza dostępu."
    ),
    "klucz": tu("Serwer wymaga klucza dostępu. Wpisz go w aplikacji OpenKamil (trafi do sejfu)."),
    "odrzucony": "Serwer odrzucił dostęp (zły albo wygasły klucz lub logowanie).",
    "ochrona": (
        "Ta usługa nie wpuszcza programów (ochrona przed robotami). Kamil może z niej korzystać inaczej: przez swoją "
        "przeglądarkę, po zalogowaniu się na jej stronie."
    ),
    "brak_uprawnien": "Serwer nie pozwala temu kontu na dostęp (brak uprawnień).",
    "zly_adres": "Pod tym adresem nie ma serwera aplikacji (404). Sprawdź adres w dokumentacji usługi.",
    "nie_mcp": "Pod tym adresem jest coś innego niż serwer aplikacji. Sprawdź adres (często kończy się na /mcp). "
    "API z kluczem dodaje się osobno: OpenKamil → Ustawienia → Aplikacje i poczta → Podłącz aplikację → Mam adres albo klucz.",
    "awaria": "Serwer usługi ma problem po swojej stronie. Spróbuj za chwilę.",
    "tempo": "Serwer prosi o wolniejsze tempo. Spróbuj za chwilę.",
    "niedostepny": "Brak połączenia z serwerem.",
}


def krok_naprawy(stan: str, logowanie: str | None = None) -> str | None:
    """Co człowiek może zrobić, gdy próba połączenia dała `stan`; None, gdy działa. Jedno miejsce dla całego okna:
    zaloguj, klucz, dane (identyfikator od usługi), konto (to konto nie ma dostępu), adres, poczekaj albo
    inaczej (usługa nie wpuszcza programów: Kamil może z niej korzystać przez swoją przeglądarkę)."""
    if stan == "ok":
        return None
    if stan == "odrzucony":
        return "klucz" if logowanie == KLUCZ else "zaloguj"
    return {
        "logowanie": "zaloguj",
        "logowanie_klient": "dane",
        "klucz": "klucz",
        "brak_uprawnien": "konto",
        "zly_adres": "adres",
        "nie_mcp": "adres",
        "ochrona": "inaczej",
    }.get(stan, "poczekaj")


def _diagnoza(stan: str, tekst: str | None = None, **reszta) -> Diagnoza:
    return Diagnoza(stan, tekst or TEKSTY[stan], **reszta)


def _skrot_narzedzia(n: dict) -> dict:
    schemat = n.get("inputSchema") if isinstance(n.get("inputSchema"), dict) else {}
    adnotacje = n.get("annotations") if isinstance(n.get("annotations"), dict) else {}
    return {
        "name": str(n["name"])[:128],
        "title": str(n.get("title") or adnotacje.get("title") or "")[:200],
        "description": str(n.get("description") or "")[:MAX_OPISU],
        "inputSchema": schemat,
        "annotations": {k: v for k, v in adnotacje.items() if k.endswith("Hint") and isinstance(v, bool)},
    }


def _pobierz_liste(k: mcp.KlientMCP, dostep: mcp.Dostep) -> list[dict]:
    narzedzia: list[dict] = []
    kursor = None
    for _ in range(10):
        w = k.wywolaj(dostep, "tools/list", {"cursor": kursor} if kursor else None)
        narzedzia += [_skrot_narzedzia(n) for n in w.get("tools") or [] if isinstance(n, dict) and n.get("name")]
        kursor = w.get("nextCursor")
        if not kursor or len(narzedzia) >= MAX_NARZEDZI:
            break
    return narzedzia[:MAX_NARZEDZI]


def _po_odmowie(adres_: str) -> Diagnoza:
    """Serwer chce logowania: czy da się zalogować jednym przyciskiem, czy trzeba klucza albo własnego klienta."""
    try:
        s = mcp.odkryj(adres_, HOSTY)
    except BladWiedzy:
        return _diagnoza("klucz")
    return _diagnoza("logowanie" if s.rejestracja else "logowanie_klient")


def rozpoznaj(adres_: str, dostep: mcp.Dostep = None) -> Diagnoza:
    """Jedna próba połączenia z serwerem: co działa, a jeśli nie, to dlaczego (po ludzku)."""
    k = mcp.KlientMCP(adres_, HOSTY)
    try:
        narzedzia = _pobierz_liste(k, dostep)
    except BrakDostepu:
        return _diagnoza("odrzucony") if dostep else _po_odmowie(adres_)
    except BladHTTP as e:
        if e.status in (403, 429) and any(h in e.naglowki for h in OCHRONA):
            return _diagnoza("ochrona")
        if e.status == 403:
            if dostep:
                return _diagnoza("brak_uprawnien")
            d = _po_odmowie(adres_)  # część serwerów odpowiada 403 zamiast 401, a i tak proponuje logowanie
            return d if d.stan != "klucz" else _diagnoza("brak_uprawnien")
        if e.status in (404, 410):
            return _diagnoza("zly_adres")
        if e.status in (400, 405, 406, 415):
            return _diagnoza("nie_mcp")
        if e.status == 429:
            return _diagnoza("tempo")
        if e.status >= 500:
            return _diagnoza("awaria")
        return _diagnoza("niedostepny", str(e))
    except BladWiedzy as e:
        if "nieczytelnie" in str(e):
            return _diagnoza("nie_mcp")
        return _diagnoza("niedostepny", str(e))
    info = k.info.get("serverInfo") if isinstance(k.info.get("serverInfo"), dict) else {}
    return _diagnoza("ok", narzedzia=narzedzia, serwer=str(info.get("name") or "")[:80] or None)


# --- dodawanie, ustawienia, odłączanie --------------------------------------------------------------------------------
def _nowe_id(nazwa: str, zajete: set[str]) -> str:
    t = unicodedata.normalize("NFKD", nazwa.replace("ł", "l").replace("Ł", "L")).encode("ascii", "ignore").decode()
    baza = re.sub(r"[^a-z0-9]+", "_", t.casefold()).strip("_")[:20] or "aplikacja"
    id_, i = baza, 2
    while id_ in zajete:
        id_, i = f"{baza}_{i}", i + 1
    return id_


def naglowek_klucza(naglowek: str | None, *, api: bool = False) -> tuple[str, str]:
    """(nazwa, przedrostek) z zapisu „X-API-Key” albo „Authorization: Token”. Domyślnie „Authorization: Bearer”.

    Zwykłe API może chcieć klucza w adresie: „?appid” znaczy parametr o tej nazwie (rest.py)."""
    if (naglowek or "").strip().startswith("?"):
        parametr = naglowek.strip()
        if not api or not re.fullmatch(r"\?[A-Za-z0-9_.-]{1,64}", parametr):
            raise BladWiedzy("Klucz w adresie działa tylko przy zwykłym API; zapisz go jak „?appid”.")
        return parametr, ""
    nazwa, _, przed = (naglowek or "Authorization").partition(":")
    nazwa, przed = nazwa.strip(), przed.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", nazwa) or nazwa.casefold() in ("host", "cookie", "content-type"):
        raise BladWiedzy("Nazwa nagłówka może mieć tylko litery, cyfry i myślniki (np. Authorization albo X-API-Key).")
    if przed and not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", przed):
        raise BladWiedzy("Po dwukropku podaj jedno słowo, które stoi przed kluczem (np. Authorization: Token).")
    return nazwa, przed or ("Bearer" if nazwa.casefold() == "authorization" else "")


def naglowki_klucza(klucz: str, naglowek: str | None = None, *, api: bool = False) -> dict[str, str]:
    """Nagłówek z kluczem. Domyślnie „Authorization: Bearer …” (jak większość serwerów MCP z tokenem)."""
    klucz = (klucz or "").strip()
    if not klucz or not klucz.isascii() or re.search(r"[\x00-\x1f\x7f]", klucz) or len(klucz) > 4000:
        raise BladWiedzy("Klucz jest pusty albo ma niedozwolone znaki.")
    nazwa, przed = naglowek_klucza(naglowek, api=api)
    if przed.casefold() == "basic" and ":" in klucz:  # „login:hasło” wpisane wprost
        klucz = base64.b64encode(klucz.encode()).decode()
    if przed and " " not in klucz:
        klucz = f"{przed} {klucz}"
    return {nazwa: klucz}


def _czeka_na_klucz(r: dict) -> bool:
    return r.get("logowanie") == KLUCZ and not r.get("klucz")


def dodaj(
    nazwa: str | None,
    adres_: str,
    *,
    osoba: str,
    kto: str,
    zespol: bool = False,
    klucz: str | None = None,
    naglowek: str | None = None,
    klient_id: str | None = None,
    klient_sekret: str | None = None,
    katalog_id: str | None = None,
    rodzaj: str = MCP,
    opis: str | None = None,
    sprawdz: str | None = None,
    bez_klucza: bool = False,
) -> tuple[dict, Diagnoza]:
    """Nowa aplikacja. Najpierw próba połączenia: zapisujemy tylko to, co da się dokończyć (klucz musi działać).

    `rodzaj` „api”: zwykłe API; `opis` mówi Kamilowi, co tam jest, a `sprawdz` to ścieżka do próby odczytu.
    `bez_klucza`: Kamil przygotował połączenie, a klucz człowiek wpisze sam w aplikacji (`wpisz_klucz`)."""
    poz = katalog.pozycja(katalog_id) if katalog_id else None
    try:
        a = adres(adres_ or (poz.adres if poz else ""))
    except BladWiedzy as e:
        raise BladPolaczenia(str(e), "adres") from None
    nazwa = (nazwa or (poz.nazwa if poz else "") or urlsplit(a).hostname or "Aplikacja").strip()[:60]
    istniejace = _wczytaj()
    moja = next((r for r in istniejace.values() if r.get("adres") == a and r.get("osoba") == osoba), None)
    if moja is not None and _czeka_na_klucz(moja):  # Kamil źle przepisał nagłówek albo ścieżkę: poprawka w miejscu
        poprawiana = moja["id"]
    elif moja is None:
        poprawiana = None
    else:
        raise BladPolaczenia("Ta aplikacja jest już na liście. Przy niej widać, czy działa.", "jest")
    if len(istniejace) >= MAX_APLIKACJI and not poprawiana:
        raise BladWiedzy(f"Można podłączyć najwyżej {MAX_APLIKACJI} aplikacji. Odłącz którąś nieużywaną.")
    api = rodzaj == API
    naglowki = naglowki_klucza(klucz, naglowek, api=api) if klucz else None
    if api:
        rest.bez_klucza_w_adresie(a)
        rest.pelny_adres(a, sprawdz or "")
    if naglowek:
        naglowek_klucza(naglowek, api=api)
    if bez_klucza:
        d = _diagnoza("klucz")
    else:
        d = rest.rozpoznaj(a, naglowki, sprawdz) if api else rozpoznaj(a, naglowki)
    if bez_klucza:
        logowanie = KLUCZ
    elif naglowki is not None:
        if d.stan != "ok":
            raise _klucz_nie_dziala(d)
        logowanie = KLUCZ
    elif d.stan == "ok":
        logowanie = BRAK
    elif d.stan == "logowanie":
        logowanie = OAUTH
    elif d.stan == "logowanie_klient" and klient_id:
        logowanie = OAUTH_KLIENT
    else:
        raise BladPolaczenia(d.tekst, krok_naprawy(d.stan) or "poczekaj")
    teraz = _teraz()
    with _blokada_pliku:
        dane = _wczytaj()
        if poprawiana and not _czeka_na_klucz(dane.get(poprawiana) or {}):
            raise BladWiedzy("Ta aplikacja właśnie się zmieniła. Spróbuj jeszcze raz.")
        id_ = poprawiana or _nowe_id(nazwa, set(dane))
        r: dict = {
            "id": id_,
            "nazwa": nazwa,
            "adres": a,
            "logowanie": logowanie,
            "osoba": osoba,
            "kto": kto,
            "zespol": bool(zespol),
            "dodano": teraz,
            "katalog": poz.id if poz else None,
            "rodzaj": API if api else None,
            "opis": re.sub(r"\s+", " ", opis or "").strip()[:MAX_OPISU_API] or None,
            "sprawdz": (sprawdz or "").strip()[:300] or None if api else None,
            "naglowek": (naglowek or "").strip() or None if logowanie == KLUCZ else None,
        }
        if naglowki is not None:
            r["klucz"] = _szyfruj(id_, "klucz", naglowki)
        if logowanie == OAUTH_KLIENT:
            sekret = (klient_sekret or "").strip() or None
            r["klient"] = _szyfruj(
                id_, "klient", {"client_id": klient_id.strip(), "client_secret": sekret, "wlasny": 1}
            )
        if logowanie in (BRAK, KLUCZ) and not bez_klucza:
            r |= {"polaczono": teraz, "narzedzia": d.narzedzia or [], "narzedzia_od": time.time()}
            r["test"] = {"ok": True, "tekst": d.tekst, "kiedy": teraz}
        dane[id_] = {k: v for k, v in r.items() if v is not None}
        _zapisz(dane)
    return widok(dane[id_]), d


def _klucz_nie_dziala(d: Diagnoza) -> BladPolaczenia:
    tekst = f"Nie zapisałem klucza, bo połączenie nie działa: {d.tekst}"
    return BladPolaczenia(tekst, krok_naprawy(d.stan, KLUCZ) or "poczekaj")


def wpisz_klucz(id_: str, klucz: str, *, dla_innej_osoby: bool = False) -> tuple[dict, Diagnoza]:
    """Pierwszy albo nowy klucz do aplikacji. Zapis dopiero, gdy połączenie z nim działa; stary zostaje do tego czasu."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    if r.get("logowanie") != KLUCZ:
        raise BladWiedzy("Ta aplikacja nie używa klucza.")
    _moze_na_cudza(r, dla_innej_osoby)
    naglowek = r.get("naglowek")
    if not naglowek and r.get("klucz"):  # zapis sprzed pola „naglowek”: bierzemy nazwę ze starego klucza
        naglowek = next(iter(_odszyfruj(id_, "klucz", r["klucz"]) or {}), None)
    naglowki = naglowki_klucza(klucz, naglowek, api=r.get("rodzaj") == API)
    if r.get("rodzaj") == API:
        d = rest.rozpoznaj(r["adres"], naglowki, r.get("sprawdz"))
    else:
        d = rozpoznaj(r["adres"], naglowki)
    if d.stan != "ok":
        raise _klucz_nie_dziala(d)
    teraz = _teraz()
    r = _zmien(
        id_,
        klucz=_szyfruj(id_, "klucz", naglowki),
        naglowek=naglowek,
        wygaslo=None,
        wylaczona=None,
        polaczono=teraz,
        narzedzia=d.narzedzia or [],
        narzedzia_od=time.time(),
        test={"ok": True, "tekst": d.tekst, "kiedy": teraz},
    )
    _sesje.pop(id_, None)
    return widok(r), d


def ustaw(id_: str, *, zespol: bool | None = None, nazwa: str | None = None, wlaczona: bool | None = None) -> dict:
    pola: dict = {}
    if wlaczona is not None:
        pola["wylaczona"] = None if wlaczona else True
    if zespol is not None:
        pola["zespol"] = bool(zespol)
    if nazwa is not None and nazwa.strip():
        pola["nazwa"] = nazwa.strip()[:60]
    return widok(_zmien(id_, **pola))


def odlacz(id_: str) -> str:
    """Usuwa aplikację z listy (z tokenami i kluczem). Najpierw prosi serwer logowania o cofnięcie dostępu."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    t = _odszyfruj(id_, "tokeny", r.get("tokeny"))
    s, klient = _serwer(r), _odszyfruj(id_, "klient", r.get("klient"))
    if t and s and klient:
        mcp.uniewaznij(s, klient, t.get("refresh_token") or t["access_token"], HOSTY)
    with _blokada_pliku:
        d = _wczytaj()
        d.pop(id_, None)
        _zapisz(d)
    _sesje.pop(id_, None)
    return str(r.get("nazwa") or id_)


# --- logowanie OAuth --------------------------------------------------------------------------------------------------
@dataclass
class _Logowanie:
    aplikacja: str
    weryfikator: str
    serwer: mcp.Serwer
    klient: dict
    od: float


_logowania: dict[str, _Logowanie] = {}
_blokada_logowan = threading.Lock()


def _serwer(r: dict) -> mcp.Serwer | None:
    s = r.get("serwer")
    if not isinstance(s, dict):
        return None
    try:
        return mcp.Serwer(**{k: (tuple(v) if k in ("zakresy", "metody") else v) for k, v in s.items()})
    except TypeError:
        return None


def _zakresy(s: mcp.Serwer) -> str | None:
    return " ".join(s.zakresy) or None


def zacznij_logowanie(id_: str, powrot: str, *, dla_innej_osoby: bool = False) -> str:
    """Adres strony logowania dostawcy (aplikacja otwiera go w zwykłej przeglądarce na tym komputerze)."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    if r.get("logowanie") not in (OAUTH, OAUTH_KLIENT):
        raise BladWiedzy("Ta aplikacja nie używa logowania przez przeglądarkę.")
    _moze_na_cudza(r, dla_innej_osoby)
    s = mcp.odkryj(r["adres"], HOSTY)
    klient = _odszyfruj(id_, "klient", r.get("klient"))
    if r["logowanie"] == OAUTH_KLIENT:
        if not klient:
            raise BladWiedzy("Brak identyfikatora połączenia u dostawcy. Odłącz aplikację i dodaj ją jeszcze raz.")
        klient = {**klient, "powrot": powrot, "metoda": "client_secret_post" if klient.get("client_secret") else "none"}
    elif not klient or klient.get("powrot") != powrot or r.get("wydawca") != s.wydawca:
        # Nowa rejestracja tylko przy zmianie serwera logowania albo adresu powrotu (każda osieroca wcześniejsze zgody).
        klient = mcp.zarejestruj(s, powrot, _zakresy(s), HOSTY)
        _zmien(id_, klient=_szyfruj(id_, "klient", klient), wydawca=s.wydawca)
    weryfikator, wyzwanie = mcp.pkce()
    stan = secrets.token_urlsafe(32)
    teraz = time.monotonic()
    with _blokada_logowan:
        for k in [k for k, v in _logowania.items() if teraz - v.od > WAZNOSC_LOGOWANIA]:
            del _logowania[k]
        while len(_logowania) >= MAX_LOGOWAN:
            del _logowania[min(_logowania, key=lambda k: _logowania[k].od)]
        _logowania[stan] = _Logowanie(id_, weryfikator, s, klient, teraz)
    return mcp.adres_logowania(s, klient, stan, wyzwanie, _zakresy(s))


def czeka_na_powrot(stan_: str) -> bool:
    """Czy to logowanie zaczęto tutaj i jeszcze nikt go nie skończył."""
    with _blokada_logowan:
        return stan_ in _logowania


def dokoncz_logowanie(stan: str, kod: str | None, wydawca: str | None = None, blad: str | None = None) -> str:
    """Powrót z przeglądarki: kod na tokeny, potem lista narzędzi. Zwraca nazwę aplikacji."""
    with _blokada_logowan:
        lg = _logowania.pop(stan or "", None)
    if lg is None or time.monotonic() - lg.od > WAZNOSC_LOGOWANIA:
        raise BladWiedzy("To logowanie wygasło albo już zostało użyte. Kliknij „Zaloguj” jeszcze raz.")
    r = rekord(lg.aplikacja)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    nazwa = str(r.get("nazwa") or lg.aplikacja)
    if blad:
        raise BladWiedzy(f"{nazwa} nie dał dostępu ({blad[:60]}). Możesz spróbować jeszcze raz.")
    if wydawca and wydawca.rstrip("/") != lg.serwer.wydawca.rstrip("/"):
        raise BladWiedzy("Odpowiedź przyszła od innego serwera logowania niż oczekiwany. Przerwano.")
    if not kod:
        raise BladWiedzy("Brak kodu logowania w odpowiedzi.")
    t = mcp.wymien_kod(lg.serwer, lg.klient, kod, lg.weryfikator, HOSTY)
    _zapisz_tokeny(lg.aplikacja, t, None)
    if r.get("logowanie") == OAUTH_KLIENT:  # metoda ustalona przy logowaniu: ta sama przy odświeżaniu
        _zmien(lg.aplikacja, klient=_szyfruj(lg.aplikacja, "klient", {**lg.klient, "wlasny": 1}))
    _zmien(lg.aplikacja, serwer=asdict(lg.serwer), wygaslo=False, wylaczona=None, polaczono=_teraz())
    dostepy.dziala(f"aplikacja:{lg.aplikacja}", nazwa)
    _sesje.pop(lg.aplikacja, None)
    try:
        testuj(lg.aplikacja)  # od razu lista narzędzi (błąd pokaże się przy aplikacji, logowanie i tak się udało)
    except BladWiedzy:
        pass
    return nazwa


def _zapisz_tokeny(id_: str, t: dict, stary_odswiezajacy: str | None) -> dict:
    wygasa = str(t.get("expires_in", "")).strip()
    tokeny = {
        "access_token": str(t["access_token"]),
        "refresh_token": t.get("refresh_token") or stary_odswiezajacy,
        "wygasa": time.time() + int(wygasa) if wygasa.isdigit() else None,
    }
    _zmien(id_, tokeny=_szyfruj(id_, "tokeny", tokeny))
    return tokeny


# --- dostęp i wywołania -----------------------------------------------------------------------------------------------
_blokady: dict[str, threading.Lock] = {}
_blokada_blokad = threading.Lock()
_sesje: dict[str, mcp.KlientMCP] = {}


def _blokada(id_: str) -> threading.Lock:
    with _blokada_blokad:
        return _blokady.setdefault(id_, threading.Lock())


def _wygaslo(id_: str, nazwa: str) -> BladPolaczenia:
    _zmien(id_, wygaslo=True, tokeny=None)
    _sesje.pop(id_, None)
    naprawy.zepsute(f"aplikacja:{id_}")
    return BladPolaczenia(
        f"Logowanie do {nazwa} wygasło albo zostało cofnięte. Właściciel musi zalogować się ponownie "
        "(aplikacja OpenKamil → Ustawienia → Aplikacje i poczta → Zaloguj).",
        "zaloguj",
        czego_brakuje.logowania(nazwa),
    )


def _dostep(id_: str, *, wymus: bool = False) -> mcp.Dostep:
    """Klucz, token (odświeżony, gdy za minutę wygaśnie) albo nic dla serwera publicznego."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    nazwa = str(r.get("nazwa") or id_)
    if r.get("logowanie") == BRAK:
        return None
    if r.get("logowanie") == KLUCZ:
        k = _odszyfruj(id_, "klucz", r.get("klucz"))
        if not k:
            raise BladPolaczenia(
                f"{nazwa} czeka na klucz. Właściciel wpisuje go w aplikacji OpenKamil (Ustawienia → Aplikacje i poczta → "
                "Wpisz klucz).",
                "klucz",
                czego_brakuje.logowania(nazwa, klucz=True),
            )
        return {str(a): str(b) for a, b in k.items()}
    t = _odszyfruj(id_, "tokeny", r.get("tokeny"))
    if not t or r.get("wygaslo"):
        if r.get("wygaslo"):
            naprawy.zepsute(f"aplikacja:{id_}")
        raise BladPolaczenia(
            f"{nazwa} czeka na zalogowanie (aplikacja OpenKamil → Ustawienia → Aplikacje i poczta → Zaloguj).",
            "zaloguj",
            czego_brakuje.logowania(nazwa),
        )
    if not wymus and (t.get("wygasa") is None or t["wygasa"] - 60 > time.time()):
        return t["access_token"]
    s, klient = _serwer(r), _odszyfruj(id_, "klient", r.get("klient"))
    if not t.get("refresh_token") or not s or not klient:
        raise _wygaslo(id_, nazwa)
    try:
        nowe = mcp.odswiez(s, klient, t["refresh_token"], HOSTY)
    except BrakDostepu:
        raise _wygaslo(id_, nazwa) from None  # chwilowe awarie (BladWiedzy) przechodzą dalej i nie kasują logowania
    return _zapisz_tokeny(id_, nowe, t["refresh_token"])["access_token"]


def _wywolaj(id_: str, metoda: str, params: dict | None, nazwa: str | None = None) -> dict:
    """Jedno żądanie MCP; po odmowie raz odświeżamy token i próbujemy ponownie."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    with _blokada(id_):  # jedna sesja na aplikację, odświeżanie tokenu po jednym naraz
        k = _sesje.get(id_)
        if k is None or k.adres != r["adres"]:
            k = _sesje[id_] = mcp.KlientMCP(r["adres"], HOSTY)
        try:
            return k.wywolaj(_dostep(id_), metoda, params, nazwa=nazwa)
        except BrakDostepu:
            if r.get("logowanie") not in (OAUTH, OAUTH_KLIENT):
                raise BladWiedzy(f"{r.get('nazwa')}: {TEKSTY['odrzucony']}") from None
            try:
                return k.wywolaj(_dostep(id_, wymus=True), metoda, params, nazwa=nazwa)
            except BrakDostepu:
                raise _wygaslo(id_, str(r.get("nazwa") or id_)) from None


def _bez_dostepu(e: BladWiedzy) -> Diagnoza:
    """Nie ma czym się zalogować (naprawia to człowiek) albo serwer logowania chwilowo milczy (minie samo)."""
    return Diagnoza("odrzucony" if isinstance(e, BladPolaczenia) else "niedostepny", str(e))


def testuj(id_: str) -> Diagnoza:
    """Test połączenia: lista narzędzi z serwera (zapisana do katalogu) i wynik do pokazania przy aplikacji."""
    r = rekord(id_)
    if r is None:
        raise BladWiedzy("Tej aplikacji już nie ma na liście.")
    _sesje.pop(id_, None)  # test zawsze od nowej sesji
    try:
        with _blokada(id_):
            dostep = _dostep(id_)
    except BladWiedzy as e:
        d = _bez_dostepu(e)
    else:
        api = r.get("rodzaj") == API
        d = rest.rozpoznaj(r["adres"], dostep, r.get("sprawdz")) if api else rozpoznaj(r["adres"], dostep)
        if d.stan == "odrzucony" and r.get("logowanie") in (OAUTH, OAUTH_KLIENT):
            try:  # token mógł właśnie stracić ważność: jedno odświeżenie i druga próba
                with _blokada(id_):
                    dostep = _dostep(id_, wymus=True)
                d = rozpoznaj(r["adres"], dostep)
            except BladWiedzy as e:
                d = _bez_dostepu(e)
    krok = krok_naprawy(d.stan, r.get("logowanie"))
    pola: dict = {"test": {"ok": d.stan == "ok", "tekst": d.tekst, "kiedy": _teraz(), "krok": krok}}
    if d.narzedzia is not None:
        pola |= {"narzedzia": d.narzedzia, "narzedzia_od": time.time(), "wygaslo": False}
        dostepy.dziala(f"aplikacja:{id_}", str(r.get("nazwa") or ""))
    _zmien(id_, **pola)
    return d


def narzedzia(id_: str, *, odswiez: bool = False) -> list[dict]:
    """Narzędzia aplikacji z zapisanej listy; lista odświeża się z serwera raz na dobę albo na żądanie."""
    r = rekord(id_) or {}
    if odswiez or time.time() - float(r.get("narzedzia_od") or 0) > ODSWIEZ_LISTE:
        try:
            lista_ = _pobierz_liste_aplikacji(id_)
            _zmien(id_, narzedzia=lista_, narzedzia_od=time.time())
            return lista_
        except BladWiedzy:
            if odswiez:
                raise
    return list(r.get("narzedzia") or [])


def _pobierz_liste_aplikacji(id_: str) -> list[dict]:
    if (rekord(id_) or {}).get("rodzaj") == API:
        return list(rest.NARZEDZIA)
    wynik: list[dict] = []
    kursor = None
    for _ in range(10):
        w = _wywolaj(id_, "tools/list", {"cursor": kursor} if kursor else None)
        wynik += [_skrot_narzedzia(n) for n in w.get("tools") or [] if isinstance(n, dict) and n.get("name")]
        kursor = w.get("nextCursor")
        if not kursor or len(wynik) >= MAX_NARZEDZI:
            break
    return wynik[:MAX_NARZEDZI]


def tekst_wyniku(w: dict) -> str:
    """Treść odpowiedzi narzędzia jako tekst (obrazy i dźwięk pomijamy)."""
    czesci = []
    for c in w.get("content") or []:
        if not isinstance(c, dict):
            continue
        if c.get("type") == "text":
            czesci.append(str(c.get("text", "")))
        elif c.get("type") == "resource" and isinstance(c.get("resource"), dict):
            z = c["resource"]
            czesci.append(str(z["text"]) if "text" in z else f"[plik {str(z.get('uri', ''))[:200]} pominięty]")
        elif c.get("type") == "resource_link":
            czesci.append(f"[link: {str(c.get('name') or '')[:100]} {str(c.get('uri') or '')[:300]}]")
        elif c.get("type") in ("image", "audio"):
            czesci.append(f"[{c['type']} pominięty]")
    if not czesci and w.get("structuredContent") is not None:
        czesci.append(json.dumps(w["structuredContent"], ensure_ascii=False))
    return "\n".join(czesci)


def wywolaj_narzedzie(id_: str, narzedzie: str, argumenty: dict) -> tuple[str, bool]:
    """(tekst, czy błąd narzędzia). Tekst ucięty do MAX_WYNIKU."""
    r = rekord(id_)
    if r is not None and r.get("rodzaj") == API:
        return rest.wywolaj(r["adres"], _dostep(id_), narzedzie, argumenty, MAX_WYNIKU)
    w = _wywolaj(id_, "tools/call", {"name": narzedzie, "arguments": argumenty}, narzedzie)
    tekst = tekst_wyniku(w)
    if len(tekst) > MAX_WYNIKU:
        tekst = tekst[:MAX_WYNIKU] + "\n… (ucięte; poproś o węższy wynik)"
    return tekst or "(pusto)", bool(w.get("isError"))
