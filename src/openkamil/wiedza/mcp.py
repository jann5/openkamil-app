"""Klient oficjalnych serwerów MCP (Notion, Confluence): OAuth 2.1 z PKCE i rozmowa JSON-RPC przez HTTP.

Tylko biblioteka standardowa. Zasady:
- łączymy się wyłącznie przez HTTPS i tylko z hostami dostawcy (lista sufiksów usługi), także gdy adresy logowania
  przychodzą z metadanych serwera; przekierowań HTTP nie wykonujemy,
- tokeny idą tylko w nagłówku Authorization; nie trafiają do wyjątków, logów ani do modelu,
- odpowiedzi czytamy z limitem rozmiaru.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import secrets
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

WERSJA_MCP = "2026-07-28"  # nowsze serwery (Notion) chcą nagłówków Mcp-Method/Mcp-Name; starsze je ignorują
MAX_ODPOWIEDZI = 8 * 1024 * 1024
CZAS = 30
KLIENT = "OpenKamil"

WERSJA_STARSZA = "2025-06-18"  # gdy serwer odrzuca nowszą wersję protokołu przy otwarciu sesji

# Tylko testy: pozwala na http://127.0.0.1 (atrapa serwera). W aplikacji zawsze False.
LOKALNE_HTTP = False

# W krotce hostów: dowolny host, byle publiczny (aplikacje, które człowiek podłączył sam, i ich serwery logowania).
# Adres prywatny, lokalny albo w sieci firmy jest wtedy odrzucany, żeby adres z internetu nie sięgnął do środka sieci.
PUBLICZNY = "*"


class BladWiedzy(BladPamieci):
    """Błąd z gotowym zdaniem dla człowieka albo modelu, bez tokenów."""


class BrakOdpowiedzi(BladWiedzy):
    """Żądanie mogło dojść, ale nie wiemy, z jakim skutkiem (cisza albo przerwana odpowiedź)."""


class BrakDostepu(BladWiedzy):
    """Serwer odrzucił token (401)."""


class BrakSesji(BladWiedzy):
    """Serwer zapomniał sesję MCP (404)."""


class BladRpc(BladWiedzy):
    """Serwer MCP odpowiedział błędem JSON-RPC (kod w `kod`)."""

    def __init__(self, tekst: str, kod: object = None):
        super().__init__(tekst)
        self.kod = kod


class BladHTTP(BladWiedzy):
    """Serwer MCP odpowiedział błędem HTTP (status w `status`)."""

    def __init__(self, tekst: str, status: int, naglowki: dict[str, str] | None = None):
        super().__init__(tekst)
        self.status = status
        self.naglowki = naglowki or {}


# --- HTTP -------------------------------------------------------------------------------------------------------------
class _BezPrzekierowan(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: ANN002, ANN003
        return None


_otwieracz = urllib.request.build_opener(_BezPrzekierowan)


def _publiczny(host: str) -> None:
    """Każdy adres IP hosta musi być publiczny (nie 127.0.0.1, nie 10.x, nie 192.168.x, nie metadane chmury)."""
    try:
        adresy = {a[4][0] for a in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError):
        raise BladWiedzy(f"Nie znam adresu {host} (sprawdź pisownię).") from None
    for a in adresy:
        ip = ipaddress.ip_address(a.split("%", 1)[0])
        if not ip.is_global or ip.is_multicast:
            raise BladWiedzy(f"{host} prowadzi do sieci lokalnej albo prywatnej. Kamil łączy się tylko z internetem.")


def sprawdz_adres(url: str, hosty: tuple[str, ...]) -> str:
    """Adres dostawcy: HTTPS i host z listy usługi (np. „notion.com” obejmuje „mcp.notion.com”).
    `PUBLICZNY` w liście: dowolny host z publicznym adresem IP."""
    try:
        u = urlsplit(url)
    except ValueError:
        raise BladWiedzy("Serwer podał zły adres.") from None
    host = (u.hostname or "").lower().rstrip(".")
    lokalny = LOKALNE_HTTP and u.scheme == "http" and host == "127.0.0.1"
    if (u.scheme != "https" and not lokalny) or u.username or u.password or not host:
        raise BladWiedzy("Serwer podał adres bez HTTPS.")
    if PUBLICZNY in hosty:
        if not lokalny:
            _publiczny(host)
        return url
    if not any(host == h or host.endswith("." + h) for h in hosty):
        raise BladWiedzy(f"Serwer kieruje do obcego adresu ({host}), przerywam.")
    return url


@dataclass
class Odpowiedz:
    status: int
    naglowki: dict[str, str]
    tresc: bytes = b""
    strumien: object | None = field(default=None, repr=False)  # otwarta odpowiedź SSE (czytana przez wywołującego)

    def json(self) -> dict:
        try:
            d = json.loads(self.tresc)
        except ValueError:
            raise BladWiedzy(f"Serwer odpowiedział nieczytelnie (HTTP {self.status}).") from None
        if not isinstance(d, dict):
            raise BladWiedzy("Serwer odpowiedział nieczytelnie.")
        return d


def zadanie(
    metoda: str,
    url: str,
    hosty: tuple[str, ...],
    *,
    formularz: dict | None = None,
    json_: object | None = None,
    naglowki: dict[str, str] | None = None,
    strumien: bool = False,
) -> Odpowiedz:
    sprawdz_adres(url, hosty)
    dane = None
    h = {"User-Agent": KLIENT, "Accept": "application/json", **(naglowki or {})}
    if formularz is not None:
        dane = urlencode({k: v for k, v in formularz.items() if v is not None}).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_ is not None:
        dane = json.dumps(json_, ensure_ascii=False).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=dane, method=metoda, headers=h)  # noqa: S310 (HTTPS sprawdzone wyżej)
    try:
        r = _otwieracz.open(req, timeout=CZAS)
    except urllib.error.HTTPError as e:
        try:
            tresc = e.read(MAX_ODPOWIEDZI)
        finally:
            e.close()
        return Odpowiedz(e.code, {k.lower(): v for k, v in e.headers.items()}, tresc)
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            raise BladWiedzy(
                tu(
                    f"Komputer nie ufa certyfikatowi bezpieczeństwa {urlsplit(url).hostname}. Sprawdź adres albo "
                    "poproś dostawcę o poprawny certyfikat."
                )
            ) from None
        if isinstance(e.reason, ConnectionRefusedError | socket.gaierror):  # żądanie na pewno nie wyszło
            raise BladWiedzy("Brak połączenia z serwerem usługi. Spróbuj za chwilę.") from None
        raise BrakOdpowiedzi("Brak połączenia z serwerem usługi. Spróbuj za chwilę.") from None
    except (TimeoutError, OSError, ValueError):
        raise BrakOdpowiedzi("Brak połączenia z serwerem usługi. Spróbuj za chwilę.") from None
    nag = {k.lower(): v for k, v in r.headers.items()}
    if strumien and nag.get("content-type", "").startswith("text/event-stream"):
        return Odpowiedz(r.status, nag, strumien=r)
    try:
        tresc = r.read(MAX_ODPOWIEDZI + 1)
    except (TimeoutError, OSError):
        raise BrakOdpowiedzi("Serwer usługi przerwał odpowiedź.") from None
    finally:
        r.close()
    if len(tresc) > MAX_ODPOWIEDZI:
        raise BrakOdpowiedzi("Odpowiedź serwera jest za duża.")
    return Odpowiedz(r.status, nag, tresc)


# --- OAuth: odkrywanie, rejestracja klienta, PKCE ---------------------------------------------------------------------
@dataclass(frozen=True)
class Serwer:
    """Metadane serwera logowania (RFC 8414) i zasobu MCP (RFC 9728)."""

    zasob: str
    wydawca: str
    autoryzacja: str
    token: str
    rejestracja: str | None = None
    cofniecie: str | None = None
    zakresy: tuple[str, ...] = ()
    metody: tuple[str, ...] = ()  # jak klient podaje sekret przy wymianie kodu (token_endpoint_auth_methods_supported)


def _wellknown(url: str, nazwa: str) -> list[str]:
    """Adresy metadanych dla adresu z ścieżką: najpierw wstawione przed ścieżkę, potem w katalogu głównym."""
    u = urlsplit(url)
    sciezka = u.path.rstrip("/")
    adresy = []
    if sciezka:
        adresy.append(urlunsplit((u.scheme, u.netloc, f"/.well-known/{nazwa}{sciezka}", "", "")))
    adresy.append(urlunsplit((u.scheme, u.netloc, f"/.well-known/{nazwa}", "", "")))
    return adresy


def _z_naglowka(www: str) -> str | None:
    for kawalek in www.replace(",", " ").split():
        if kawalek.startswith("resource_metadata="):
            return kawalek.split("=", 1)[1].strip('"')
    return None


def odkryj(mcp: str, hosty: tuple[str, ...]) -> Serwer:
    """Skąd brać tokeny dla serwera MCP. Najpierw nagłówek WWW-Authenticate z odpowiedzi 401, potem adresy well-known."""
    adresy = []
    r = zadanie("POST", mcp, hosty, json_={"jsonrpc": "2.0", "id": 0, "method": "ping"}, naglowki=_naglowki_mcp())
    if r.status == 401:
        z = _z_naglowka(r.naglowki.get("www-authenticate", ""))
        if z:
            adresy.append(z)
    adresy += _wellknown(mcp.split("?", 1)[0], "oauth-protected-resource")
    zasob = None
    for a in adresy:
        r = zadanie("GET", a, hosty)
        if r.status == 200:
            zasob = _obiekt(r)
            if zasob is not None:
                break
    if not zasob or not zasob.get("authorization_servers"):
        # Starsze serwery: bez opisu zasobu, a serwer logowania pod tym samym adresem co MCP.
        u = urlsplit(mcp)
        zasob = {"resource": mcp.split("?", 1)[0], "authorization_servers": [f"{u.scheme}://{u.netloc}"]}
    wydawca = str(zasob["authorization_servers"][0])
    meta = None
    for a in [
        *_wellknown(wydawca, "oauth-authorization-server"),
        *_wellknown(wydawca, "openid-configuration"),
        wydawca.rstrip("/") + "/.well-known/openid-configuration",
    ]:
        r = zadanie("GET", a, hosty)
        if r.status == 200:
            meta = _obiekt(r)  # strona HTML zamiast JSON: próbujemy następnego adresu
            if meta is not None:
                break
    if not meta:
        raise BladWiedzy(
            "Ta usługa nie podała strony logowania. Sprawdź jej adres, a jeśli jest dobry, poproś Kamila, żeby skorzystał z "
            "niej w swojej przeglądarce."
        )
    if str(meta.get("issuer", "")).rstrip("/") != wydawca.rstrip("/"):
        raise BladWiedzy(
            "Strona logowania tej usługi podaje niezgodne dane, więc dla bezpieczeństwa przerywam. Poproś Kamila, żeby "
            "skorzystał z tej usługi w swojej przeglądarce."
        )
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise BladWiedzy(
            "Ta usługa nie ma bezpiecznego logowania dla aplikacji. Poproś Kamila, żeby skorzystał z niej w swojej "
            "przeglądarce."
        )
    for k in ("authorization_endpoint", "token_endpoint"):
        sprawdz_adres(str(meta.get(k) or ""), hosty)
    for k in ("registration_endpoint", "revocation_endpoint"):
        if meta.get(k):
            sprawdz_adres(str(meta[k]), hosty)
    return Serwer(
        zasob=str(zasob.get("resource") or mcp.split("?", 1)[0]),
        wydawca=wydawca,
        autoryzacja=meta["authorization_endpoint"],
        token=meta["token_endpoint"],
        rejestracja=meta.get("registration_endpoint"),
        cofniecie=meta.get("revocation_endpoint"),
        zakresy=tuple(str(z) for z in zasob.get("scopes_supported") or ()),
        metody=tuple(str(m) for m in meta.get("token_endpoint_auth_methods_supported") or ()),
    )


def _obiekt(r: Odpowiedz) -> dict | None:
    try:
        d = json.loads(r.tresc)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _metoda(s: Serwer) -> str:
    """Najprostsza metoda, którą serwer logowania przyjmuje: bez sekretu, potem sekret w treści, potem w nagłówku."""
    for m in ("none", "client_secret_post", "client_secret_basic"):
        if not s.metody or m in s.metody:
            return m
    return "none"


def zarejestruj(s: Serwer, powrot: str, zakresy: str | None, hosty: tuple[str, ...]) -> dict:
    """Rejestracja klienta publicznego (RFC 7591): bez konta dewelopera, osobno dla każdej instalacji."""
    if not s.rejestracja:
        raise BladWiedzy(
            "Ta usługa nie pozwala połączyć się jednym przyciskiem. Dodaj ją z kluczem dostępu albo poproś Kamila, żeby "
            "skorzystał z niej w swojej przeglądarce."
        )
    metoda = _metoda(s)
    body = {
        "client_name": KLIENT,
        "redirect_uris": [powrot],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": metoda,
        # „native” to powrót na 127.0.0.1; ze stroną https (Kamil na serwerze) część dostawców go odrzuca.
        "application_type": "web" if powrot.startswith("https://") else "native",
    }
    if zakresy:
        body["scope"] = zakresy
    r = zadanie("POST", s.rejestracja, hosty, json_=body)
    if r.status not in (200, 201):
        raise BladWiedzy(
            f"Usługa odmówiła połączenia (HTTP {r.status}). Spróbuj za chwilę, a jeśli to się powtórzy, poproś Kamila, "
            "żeby skorzystał z niej w swojej przeglądarce."
        )
    d = {k: v for k, v in r.json().items() if v is not None}  # niektóre serwery odsyłają puste pola jako null
    if not d.get("client_id"):
        raise BladWiedzy("Usługa nie dokończyła łączenia. Spróbuj jeszcze raz.")
    sekret = d.get("client_secret") or None
    metoda = str(d.get("token_endpoint_auth_method") or metoda)
    if sekret and metoda == "none":  # serwer dał sekret mimo prośby o klienta publicznego: używamy go
        metoda = "client_secret_post"
    return {"client_id": str(d["client_id"]), "client_secret": sekret, "powrot": powrot, "metoda": metoda}


def pkce() -> tuple[str, str]:
    weryfikator = secrets.token_urlsafe(48)
    wyzwanie = base64.urlsafe_b64encode(hashlib.sha256(weryfikator.encode()).digest()).rstrip(b"=").decode()
    return weryfikator, wyzwanie


def adres_logowania(s: Serwer, klient: dict, stan: str, wyzwanie: str, zakresy: str | None) -> str:
    q = {
        "response_type": "code",
        "client_id": klient["client_id"],
        "redirect_uri": klient["powrot"],
        "code_challenge": wyzwanie,
        "code_challenge_method": "S256",
        "state": stan,
        "resource": s.zasob,
        "prompt": "consent",
    }
    if zakresy:
        q["scope"] = zakresy
    return s.autoryzacja + ("&" if "?" in s.autoryzacja else "?") + urlencode(q)


def _uwierzytelnienie(klient: dict) -> tuple[dict, dict[str, str]]:
    """Pola formularza i nagłówki z danymi klienta, zależnie od metody z rejestracji."""
    sekret = klient.get("client_secret")
    if sekret and klient.get("metoda") == "client_secret_basic":
        para = f"{quote(klient['client_id'], safe='')}:{quote(sekret, safe='')}".encode()
        return {}, {"Authorization": "Basic " + base64.b64encode(para).decode()}
    return {"client_id": klient["client_id"], "client_secret": sekret}, {}


def _token(s: Serwer, klient: dict, hosty: tuple[str, ...], **pola: str) -> dict:
    dane, naglowki = _uwierzytelnienie(klient)
    r = zadanie(
        "POST",
        s.token,
        hosty,
        formularz={**pola, **dane, "client_id": klient["client_id"], "resource": s.zasob},
        naglowki=naglowki,
    )
    try:
        d = json.loads(r.tresc or b"{}")
    except ValueError:  # niektóre serwery odpowiadają formularzem zamiast JSON
        d = {k: v[0] for k, v in parse_qs(r.tresc.decode("utf-8", "replace")).items()}
    if r.status != 200 or not isinstance(d, dict) or not d.get("access_token"):
        kod = d.get("error") if isinstance(d, dict) else None
        if kod in ("invalid_grant", "invalid_client", "unauthorized_client"):
            raise BrakDostepu("Połączenie wygasło albo zostało cofnięte.")
        raise BladWiedzy(f"Usługa nie wydała dostępu (HTTP {r.status}{', ' + str(kod)[:40] if kod else ''}).")
    if str(d.get("token_type", "bearer")).lower() != "bearer":
        raise BladWiedzy(
            "Usługa dała dostęp, którego Kamil nie umie użyć. Poproś Kamila, żeby skorzystał z niej w swojej przeglądarce."
        )
    return d


def wymien_kod(s: Serwer, klient: dict, kod: str, weryfikator: str, hosty: tuple[str, ...]) -> dict:
    return _token(
        s,
        klient,
        hosty,
        grant_type="authorization_code",
        code=kod,
        redirect_uri=klient["powrot"],
        code_verifier=weryfikator,
    )


def odswiez(s: Serwer, klient: dict, odswiezajacy: str, hosty: tuple[str, ...]) -> dict:
    return _token(s, klient, hosty, grant_type="refresh_token", refresh_token=odswiezajacy)


def uniewaznij(s: Serwer, klient: dict, token: str, hosty: tuple[str, ...]) -> None:
    """Przy odłączeniu: prosimy usługę o cofnięcie dostępu. Błąd nie blokuje odłączenia."""
    if not s.cofniecie:
        return
    dane, naglowki = _uwierzytelnienie(klient)
    try:
        zadanie(
            "POST",
            s.cofniecie,
            hosty,
            formularz={"token": token, **dane, "client_id": klient["client_id"]},
            naglowki=naglowki,
        )
    except BladWiedzy:
        pass


# --- MCP: Streamable HTTP ---------------------------------------------------------------------------------------------
def _naglowki_mcp(metoda: str = "ping", nazwa: str | None = None) -> dict[str, str]:
    h = {"Accept": "application/json, text/event-stream", "Mcp-Method": metoda}
    if nazwa:
        h["Mcp-Name"] = nazwa
    return h


def _czytaj_sse(strumien, id_: int) -> dict:
    """Zdarzenia SSE aż do odpowiedzi na nasze żądanie (powiadomienia serwera pomijamy)."""
    dane: list[str] = []
    przeczytane = 0
    try:
        for surowa in strumien:
            przeczytane += len(surowa)
            if przeczytane > MAX_ODPOWIEDZI:
                raise BrakOdpowiedzi("Odpowiedź serwera jest za duża.")
            linia = surowa.decode("utf-8", "replace").rstrip("\r\n")
            if linia.startswith("data:"):
                dane.append(linia[5:].removeprefix(" "))
            elif linia == "" and dane:
                try:
                    w = json.loads("\n".join(dane))
                except ValueError:
                    w = None
                dane = []
                if isinstance(w, dict) and w.get("id") == id_ and ("result" in w or "error" in w):
                    return w
    except (TimeoutError, OSError):
        raise BrakOdpowiedzi("Serwer usługi przerwał odpowiedź.") from None
    finally:
        strumien.close()
    raise BrakOdpowiedzi("Serwer usługi nie odpowiedział na żądanie.")


Dostep = str | dict[str, str] | None  # token OAuth, gotowe nagłówki (klucz w sejfie) albo nic (serwer publiczny)


class KlientMCP:
    """Jedna sesja MCP z serwerem usługi. Dostęp podaje wywołujący przy każdym żądaniu."""

    def __init__(self, adres: str, hosty: tuple[str, ...]):
        self.adres, self.hosty = adres, hosty
        self.sesja: str | None = None
        self.wersja: str | None = None
        self.info: dict = {}  # odpowiedź na initialize (nazwa serwera, instrukcje)
        self._id = 0

    def _wyslij(
        self, token: Dostep, metoda: str, params: dict | None, *, nazwa: str | None = None, powiadomienie: bool = False
    ) -> dict | None:
        self._id += 1
        body: dict = {"jsonrpc": "2.0", "method": metoda}
        if params is not None:
            body["params"] = params
        if not powiadomienie:
            body["id"] = self._id
        h = _naglowki_mcp(metoda, nazwa)
        if isinstance(token, dict):
            h.update(token)
        elif token:
            h["Authorization"] = f"Bearer {token}"
        if self.wersja:
            h["MCP-Protocol-Version"] = self.wersja
        if self.sesja:
            h["Mcp-Session-Id"] = self.sesja
        r = zadanie("POST", self.adres, self.hosty, json_=body, naglowki=h, strumien=True)
        if r.status == 401:
            raise BrakDostepu("Usługa odrzuciła dostęp.")
        if r.status == 404 and self.sesja:
            self.sesja = None
            raise BrakSesji("Sesja wygasła.")
        if r.status == 429:
            raise BladHTTP("Usługa prosi o wolniejsze tempo. Spróbuj za chwilę.", 429, r.naglowki)
        if r.status == 403:
            raise BladHTTP("Usługa nie pozwala na to temu kontu (brak uprawnień).", 403, r.naglowki)
        if r.status >= 400:
            raise BladHTTP(f"Serwer usługi zwrócił błąd HTTP {r.status}.", r.status, r.naglowki)
        if r.naglowki.get("mcp-session-id"):
            self.sesja = r.naglowki["mcp-session-id"]
        if powiadomienie:
            if r.strumien is not None:
                r.strumien.close()
            return None
        w = _czytaj_sse(r.strumien, body["id"]) if r.strumien is not None else r.json()
        if "error" in w:
            e = w["error"] if isinstance(w["error"], dict) else {}
            raise BladRpc(f"Usługa: {str(e.get('message') or 'błąd')[:300]}", e.get("code"))
        wynik = w.get("result")
        return wynik if isinstance(wynik, dict) else {}

    def _otworz(self, token: Dostep) -> None:
        def otworz(wersja: str) -> dict:
            params = {"protocolVersion": wersja, "capabilities": {}, "clientInfo": {"name": KLIENT, "version": "1"}}
            return self._wyslij(token, "initialize", params) or {}

        try:
            w = otworz(WERSJA_MCP)
        except (BladHTTP, BladRpc) as e:
            # Serwer nie zna nowszej wersji protokołu: HTTP 400, 422 (Stripe) albo błąd JSON-RPC.
            if isinstance(e, BladHTTP) and e.status not in (400, 422):
                raise
            self.sesja = None
            w = otworz(WERSJA_STARSZA)
        self.wersja = str(w.get("protocolVersion") or WERSJA_MCP)
        self.info = w
        self._wyslij(token, "notifications/initialized", None, powiadomienie=True)

    def wywolaj(self, token: Dostep, metoda: str, params: dict | None = None, *, nazwa: str | None = None) -> dict:
        if self.wersja is None:
            self._otworz(token)
        try:
            return self._wyslij(token, metoda, params, nazwa=nazwa) or {}
        except BrakSesji:
            self.wersja = None
            self._otworz(token)
            return self._wyslij(token, metoda, params, nazwa=nazwa) or {}
