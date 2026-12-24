"""Gmail i Outlook bez hasła do aplikacji: logowanie OAuth w przeglądarce, potem IMAP/SMTP z tokenem (XOAUTH2).

Ten sam kod skrzynki (imap.py, smtp.py), te same narzędzia i zgody; zmienia się tylko sposób logowania na serwer.

- Logowanie: kod autoryzacji z PKCE (bez sekretu serwera), powrót na adres tej aplikacji na 127.0.0.1/localhost.
  Stan logowania jest jednorazowy i ważny 10 minut.
- Token odświeżania leży zaszyfrowany w `konta.json` tak jak hasło (konta.py). Token dostępu tylko w pamięci procesu
  bramki. Żaden z nich nie trafia do modelu, wyniku narzędzia ani odpowiedzi API.
- Identyfikatory klienta (niejawne) z ustawień: OPENKAMIL_GOOGLE_CLIENT_ID, OPENKAMIL_GOOGLE_CLIENT_SECRET (klient
  „Desktop app” Google; Google sam uznaje go za niejawny), OPENKAMIL_MICROSOFT_CLIENT_ID. Bez nich przyciski
  „Połącz z Gmailem / Outlookiem” się nie pokazują, a poczta działa przez hasło do aplikacji.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta

log = logging.getLogger(__name__)

SCIEZKA_POWROTU = "/ai/poczta/oauth/powrot"
WAZNOSC_STANU = 600  # s


@dataclass(frozen=True)
class Dostawca:
    nazwa: str  # "google" | "microsoft"
    etykieta: str
    autoryzacja: str
    token: str
    zakresy: tuple[str, ...]
    imap: tuple[str, int, str]
    smtp: tuple[str, int, str]
    host_powrotu: str  # Google: 127.0.0.1; Microsoft: localhost (rejestracja przyjmuje localhost z dowolnym portem)
    dodatkowe: dict[str, str] = field(default_factory=dict)


DOSTAWCY: dict[str, Dostawca] = {
    "google": Dostawca(
        "google",
        "Gmail",
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        ("openid", "email", "https://mail.google.com/"),
        ("imap.gmail.com", 993, "ssl"),
        ("smtp.gmail.com", 465, "ssl"),
        "127.0.0.1",
        {"access_type": "offline", "prompt": "consent"},
    ),
    "microsoft": Dostawca(
        "microsoft",
        "Outlook",
        "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        (
            "offline_access",
            "openid",
            "email",
            "https://outlook.office.com/IMAP.AccessAsUser.All",
            "https://outlook.office.com/SMTP.Send",
        ),
        ("outlook.office365.com", 993, "ssl"),
        ("smtp.office365.com", 587, "starttls"),
        "localhost",
        {"prompt": "select_account"},
    ),
}


def _klient(d: Dostawca) -> tuple[str, str]:
    u = ustawienia()
    if d.nazwa == "google":
        tajny = u.google_client_secret.get_secret_value() if u.google_client_secret else ""
        return u.google_client_id, tajny
    return u.microsoft_client_id, ""


def dostepni() -> dict[str, bool]:
    """Którzy dostawcy mają wpisany identyfikator klienta (po rejestracji aplikacji)."""
    return {n: bool(_klient(d)[0]) for n, d in DOSTAWCY.items()}


def dostawca(nazwa: str) -> Dostawca:
    d = DOSTAWCY.get(nazwa)
    if d is None:
        raise BladPamieci("dostawca: google albo microsoft")
    if not _klient(d)[0]:
        raise BladPamieci(
            f"Logowanie {d.etykieta} nie jest jeszcze włączone w tej wersji OpenKamil. Dodaj skrzynkę hasłem do aplikacji."
        )
    return d


# --- logowanie w przeglądarce -----------------------------------------------------------------------------------------
@dataclass
class _Stan:
    dostawca: str
    weryfikator: str
    powrot: str
    nazwa: str
    podpis: str
    od: float


_stany: dict[str, _Stan] = {}
_blokada = threading.Lock()


def adres_powrotu(d: Dostawca, port: int) -> str:
    return f"http://{d.host_powrotu}:{port}{SCIEZKA_POWROTU}"


def zacznij(nazwa_dostawcy: str, port: int, *, nazwa: str = "", podpis: str = "") -> str:
    """Adres strony logowania u dostawcy. Aplikacja otwiera go w zwykłej przeglądarce."""
    d = dostawca(nazwa_dostawcy)
    weryfikator = secrets.token_urlsafe(48)
    wyzwanie = base64.urlsafe_b64encode(hashlib.sha256(weryfikator.encode()).digest()).rstrip(b"=").decode()
    stan = secrets.token_urlsafe(24)
    powrot = adres_powrotu(d, port)
    teraz = time.time()
    with _blokada:
        for s in [s for s, w in _stany.items() if teraz - w.od > WAZNOSC_STANU]:
            del _stany[s]
        _stany[stan] = _Stan(d.nazwa, weryfikator, powrot, nazwa.strip()[:120], podpis.strip()[:2000], teraz)
    parametry = {
        "client_id": _klient(d)[0],
        "response_type": "code",
        "redirect_uri": powrot,
        "scope": " ".join(d.zakresy),
        "state": stan,
        "code_challenge": wyzwanie,
        "code_challenge_method": "S256",
        **d.dodatkowe,
    }
    return f"{d.autoryzacja}?{urllib.parse.urlencode(parametry)}"


def _wez_stan(stan: str) -> _Stan:
    with _blokada:
        s = _stany.pop(stan or "", None)  # jednorazowy: drugi powrót z tym samym stanem nie przejdzie
    if s is None or time.time() - s.od > WAZNOSC_STANU:
        raise BladPamieci("Logowanie wygasło albo zaczęło się gdzie indziej. Kliknij „Połącz” jeszcze raz.")
    return s


def porzuc(stan: str) -> None:
    """Człowiek anulował logowanie u dostawcy: stan do kosza."""
    with _blokada:
        _stany.pop(stan or "", None)


def _post(url: str, dane: dict[str, str]) -> dict:
    """Wymiana kodu albo odświeżenie tokenu. Błąd dostawcy: BladPamieci z jego kodem, bez treści tokenów."""
    if not url.startswith("https://"):
        raise BladPamieci("serwer logowania musi mieć adres https")
    zadanie = urllib.request.Request(  # noqa: S310  (tylko https, adresy z DOSTAWCY)
        url,
        data=urllib.parse.urlencode(dane).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(zadanie, timeout=20) as r:  # noqa: S310  (stałe adresy https dostawców)
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            kod = json.loads(e.read()).get("error", "")
        except ValueError:
            kod = ""
        raise BladPamieci(f"dostawca odrzucił logowanie ({kod or e.code})") from None
    except (OSError, ValueError) as e:
        raise konta.BladSkrzynki(f"nie łączę się z serwerem logowania: {type(e).__name__}", "poczekaj") from None


def _adres_z_id_tokenu(id_token: str) -> str:
    """Adres z id_token. Token przyszedł prosto z serwera dostawcy przez HTTPS w odpowiedzi na nasz kod (OpenID
    Connect, przepływ z kodem), więc podpisu nie trzeba sprawdzać osobno."""
    try:
        cialo = id_token.split(".")[1]
        dane = json.loads(base64.urlsafe_b64decode(cialo + "=" * (-len(cialo) % 4)))
    except (IndexError, ValueError):
        raise BladPamieci("dostawca nie podał adresu skrzynki") from None
    if dane.get("email_verified") is False:
        raise BladPamieci("adres tego konta nie jest potwierdzony u dostawcy")
    adres = str(dane.get("email") or dane.get("preferred_username") or "").strip()
    if "@" not in adres:
        raise BladPamieci("dostawca nie podał adresu skrzynki")
    return adres


def dokoncz(stan: str, kod: str) -> tuple[konta.Konto, str]:
    """Powrót z przeglądarki: kod → tokeny → konto (bez zapisu). Zwraca konto i sekret do konta.dodaj."""
    s = _wez_stan(stan)
    d = dostawca(s.dostawca)
    if not kod:
        raise BladPamieci("dostawca nie oddał kodu logowania")
    client_id, tajny = _klient(d)
    dane = {
        "grant_type": "authorization_code",
        "code": kod,
        "redirect_uri": s.powrot,
        "client_id": client_id,
        "code_verifier": s.weryfikator,
    }
    if tajny:
        dane["client_secret"] = tajny
    t = _post(d.token, dane)
    if not t.get("refresh_token"):
        raise BladPamieci("dostawca nie dał stałego dostępu (brak tokenu odświeżania); połącz jeszcze raz")
    adres = _adres_z_id_tokenu(str(t.get("id_token") or ""))
    k = konta.Konto(
        id=konta.nowe_id(adres),
        adres=adres,
        nazwa=s.nazwa,
        imap_host=d.imap[0],
        imap_port=d.imap[1],
        smtp_host=d.smtp[0],
        smtp_port=d.smtp[1],
        login=adres,
        tls=d.imap[2],
        smtp_tls=d.smtp[2],
        podpis=s.podpis,
        auth=d.nazwa,
    )
    sekret = json.dumps({"refresh_token": t["refresh_token"]})
    _zapamietaj(sekret, t)
    return k, sekret


# --- token dostępu ----------------------------------------------------------------------------------------------------
_dostep: dict[str, tuple[str, float]] = {}  # skrót sekretu -> (token dostępu, ważny do)


def _klucz(sekret: str) -> str:
    return hashlib.sha256(sekret.encode()).hexdigest()


def _zapamietaj(sekret: str, t: dict) -> None:
    if t.get("access_token"):
        with _blokada:
            _dostep[_klucz(sekret)] = (str(t["access_token"]), time.time() + int(t.get("expires_in") or 3600) - 120)


def token_dostepu(k: konta.Konto, sekret: str | None = None) -> str:
    """Ważny token dostępu dla skrzynki; odświeża, gdy wygasa. Tylko dla imap.py i smtp.py."""
    d = DOSTAWCY.get(k.auth)
    if d is None:
        raise BladPamieci(f"skrzynka {k.adres} loguje się hasłem, nie tokenem")
    sekret = sekret if sekret is not None else konta.haslo(k)
    with _blokada:
        zapis = _dostep.get(_klucz(sekret))
    if zapis is not None and zapis[1] > time.time():
        return zapis[0]
    try:
        odswiezanie = json.loads(sekret)["refresh_token"]
    except (ValueError, KeyError, TypeError):
        raise konta.BladSkrzynki(
            f"Dostęp do {k.adres} jest uszkodzony. Połącz skrzynkę jeszcze raz w aplikacji: Ustawienia → Aplikacje i poczta.",
            "zaloguj",
        ) from None
    client_id, tajny = _klient(d)
    dane = {"grant_type": "refresh_token", "refresh_token": odswiezanie, "client_id": client_id}
    if tajny:
        dane["client_secret"] = tajny
    try:
        t = _post(d.token, dane)
    except konta.BladSkrzynki as e:  # sieć albo serwer logowania: dostęp dalej jest ważny
        raise konta.BladSkrzynki(f"Nie sprawdzę teraz dostępu do {k.adres}: {e}. Spróbuj za chwilę.", e.krok) from None
    except BladPamieci as e:
        raise konta.BladSkrzynki(
            f"{d.etykieta} nie daje już dostępu do {k.adres} ({e}). Połącz skrzynkę jeszcze raz w aplikacji: Ustawienia → Aplikacje i poczta.",
            "zaloguj",
        ) from None
    if not t.get("access_token"):
        raise konta.BladSkrzynki(
            f"{d.etykieta} nie dał dostępu do {k.adres}. Połącz skrzynkę jeszcze raz w aplikacji: Ustawienia → Aplikacje i poczta.",
            "zaloguj",
        )
    nowy = t.get("refresh_token")
    if nowy and nowy != odswiezanie:  # Microsoft wymienia token odświeżania: zapisz nowy, stary przestanie działać
        nowy_sekret = json.dumps({"refresh_token": nowy})
        try:
            konta.ustaw_sekret(k, nowy_sekret)
        except BladPamieci:
            log.warning("nie zapisano nowego tokenu odświeżania dla %s", k.id)
        _zapamietaj(nowy_sekret, t)
    _zapamietaj(sekret, t)
    return str(t["access_token"])


def xoauth2(adres: str, token: str) -> str:
    """Tekst mechanizmu XOAUTH2 (Google i Microsoft) przed kodowaniem base64."""
    return f"user={adres}\x01auth=Bearer {token}\x01\x01"


def odpowiedz_imap(adres: str, token: str):
    """Dla imaplib.authenticate: najpierw dane logowania, potem pusta odpowiedź na opis błędu od serwera."""
    wyslane = []

    def odpowiedz(_wyzwanie: bytes) -> bytes:
        if wyslane:
            return b""
        wyslane.append(1)
        return xoauth2(adres, token).encode()

    return odpowiedz


def odpowiedz_smtp(adres: str, token: str):
    """Dla smtplib.SMTP.auth: bez wyzwania dane logowania, z wyzwaniem (opis błędu) pusta odpowiedź."""

    def odpowiedz(wyzwanie: bytes | None = None) -> str:
        return "" if wyzwanie is not None else xoauth2(adres, token)

    return odpowiedz
