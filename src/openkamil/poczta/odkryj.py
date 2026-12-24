"""Serwery poczty z samego adresu: człowiek zna swój adres i hasło, a nie „serwer IMAP, port 993”.

Kolejność: znane skrzynki, plik ustawień, który firma sama wystawia dla programów pocztowych (autoconfig, ten sam,
z którego korzysta Thunderbird), na końcu zwykłe nazwy (imap., mail., poczta.) sprawdzane połączeniem. Pytamy tylko
serwery z domeny adresu, żadnego pośrednika. Bierzemy wyłącznie serwery z ważnym certyfikatem, bo zaraz potem pójdzie
do nich hasło; samo szukanie hasła nie zna.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import smtplib
import socket
import ssl
import threading
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from functools import partial
from xml.etree import ElementTree

from openkamil.pamiec import BladPamieci
from openkamil.poczta.konta import BladSkrzynki

CZAS = 5
MAX_PLIK = 64 * 1024
_DOMENA = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")
_HOST = re.compile(r"^[a-z0-9.-]{1,253}$")


@dataclass(frozen=True)
class Serwery:
    imap_host: str
    imap_port: int
    tls: str
    smtp_host: str
    smtp_port: int
    smtp_tls: str


def _ssl(imap: str, smtp: str) -> Serwery:
    return Serwery(imap, 993, "ssl", smtp, 465, "ssl")


ZNANE = {
    **dict.fromkeys(("gmail.com", "googlemail.com"), _ssl("imap.gmail.com", "smtp.gmail.com")),
    "wp.pl": _ssl("imap.wp.pl", "smtp.wp.pl"),
    **dict.fromkeys(
        ("onet.pl", "op.pl", "vp.pl", "onet.eu", "poczta.onet.pl"), _ssl("imap.poczta.onet.pl", "smtp.poczta.onet.pl")
    ),
    **dict.fromkeys(("interia.pl", "interia.eu", "poczta.fm"), _ssl("poczta.interia.pl", "poczta.interia.pl")),
    **dict.fromkeys(("o2.pl", "tlen.pl", "go2.pl"), _ssl("poczta.o2.pl", "poczta.o2.pl")),
}


def _pierwszy[T](proby: list[tuple[Callable[[], T | None], float]]) -> T | None:
    """Wszystkie próby naraz, wygrywa pierwsza udana w kolejności listy. Każda ma swój limit sekund liczony od startu:
    serwer, który milczy (a bywa pod kilkoma adresami), nie trzyma człowieka. Wątki są „daemon”, więc spóźniona próba
    nie blokuje też zamknięcia Kamila."""

    def biegnij(f: Future[T | None], proba: Callable[[], T | None]) -> None:
        try:
            f.set_result(proba())
        except Exception as e:  # noqa: BLE001 - błąd próby oddajemy temu, kto czeka na wynik
            f.set_exception(e)

    start = time.monotonic()
    wyniki: list[tuple[Future[T | None], float]] = []
    for proba, limit in proby:
        f: Future[T | None] = Future()
        threading.Thread(target=biegnij, args=(f, proba), daemon=True).start()
        wyniki.append((f, limit))
    for f, limit in wyniki:
        try:
            if (wynik := f.result(timeout=max(0.0, start + limit - time.monotonic()))) is not None:
                return wynik
        except TimeoutError:
            continue
    return None


def serwery(adres: str) -> Serwery:
    """Serwery odbioru i wysyłki dla adresu. Gdy ich nie widać: BladSkrzynki z krokiem „serwery” (wpisuje człowiek)."""
    d = adres.strip().lower().rpartition("@")[2]
    if "@" not in adres or not _DOMENA.match(d):
        raise BladPamieci("adres skrzynki: np. biuro@firma.pl")
    if d in ZNANE:
        return ZNANE[d]
    pliki = (
        f"https://autoconfig.{d}/mail/config-v1.1.xml",
        f"https://{d}/.well-known/autoconfig/mail/config-v1.1.xml",
    )
    # Plik firmy ma pierwszeństwo, ale nazwy sprawdzamy już w tym czasie: człowiek patrzy na „Łączę…”.
    s = _pierwszy([(partial(_plik, u), CZAS) for u in pliki] + [(partial(_z_nazw, d), 2 * CZAS + 1)])
    if s:
        return s
    raise BladSkrzynki(
        f"Nie udało się samemu znaleźć serwerów poczty dla {d}. Podaj serwer odbioru i wysyłki: zna je osoba, która "
        "zakładała tę pocztę, są też w panelu firmy, u której jest strona.",
        "serwery",
    )


def sprawdz_z_serwera(s: Serwery) -> None:
    """Kamil na serwerze: zapora puszcza pocztę tylko do publicznych adresów i nie portem 25.
    Mówimy to od razu, zamiast czekać, aż połączenie samo się podda."""
    if s.smtp_port == 25:
        raise BladPamieci(
            "Z serwera Kamila nie da się wysyłać przez port 25. Wpisz port 465 albo 587: ma je prawie każda poczta."
        )
    for host in dict.fromkeys((s.imap_host, s.smtp_host)):
        try:
            adresy = {ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        except (OSError, ValueError):
            continue  # złą nazwę nazwie samo łączenie
        if adresy and all(a.is_private and not a.is_loopback for a in adresy):
            raise BladPamieci(
                f"Serwer poczty {host} działa tylko w sieci Twojej firmy, więc z serwera Kamila go nie widać. Podaj jego "
                "publiczny adres (zna go osoba, która opiekuje się pocztą)."
            )


# --- plik ustawień firmy (autoconfig) ---------------------------------------------------------------------------------
def _pobierz(url: str) -> bytes:
    z = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})  # noqa: S310  (tylko https)
    with urllib.request.urlopen(z, timeout=CZAS) as r:  # noqa: S310
        if not r.url.startswith("https://"):  # przekierowanie na http: ktoś po drodze mógłby podstawić serwer
            return b""
        return r.read(MAX_PLIK + 1)


def _plik(url: str) -> Serwery | None:
    try:
        return z_xml(_pobierz(url))
    except (OSError, ValueError, http.client.HTTPException):  # strona firmy odpowiada bzdurą: próbujemy dalej
        return None


def z_xml(dane: bytes) -> Serwery | None:
    """Autoconfig → serwery z szyfrowaniem. Bez deklaracji DTD (encje) i bez wpisów bez szyfrowania."""
    if not dane or len(dane) > MAX_PLIK or b"<!" in dane.replace(b"<!--", b""):
        return None
    try:
        korzen = ElementTree.fromstring(dane)  # noqa: S314  (bez DTD, sprawdzone wyżej)
    except ElementTree.ParseError:
        return None

    def wez(znacznik: str, typ: str) -> tuple[str, int, str] | None:
        for e in korzen.iter(znacznik):
            host = (e.findtext("hostname") or "").strip().lower()
            port = (e.findtext("port") or "").strip()
            tls = {"SSL": "ssl", "STARTTLS": "starttls"}.get((e.findtext("socketType") or "").strip().upper())
            if e.get("type") == typ and tls and _HOST.match(host) and port.isdigit() and 0 < int(port) < 65536:
                return host, int(port), tls
        return None

    odbior, wysylka = wez("incomingServer", "imap"), wez("outgoingServer", "smtp")
    return Serwery(*odbior, *wysylka) if odbior and wysylka else None


# --- zwykłe nazwy serwerów --------------------------------------------------------------------------------------------
def _odpowiada_ssl(host: str, port: int) -> bool:
    try:
        with (
            socket.create_connection((host, port), timeout=CZAS) as s,
            ssl.create_default_context().wrap_socket(s, server_hostname=host) as t,
        ):
            return bool(t.recv(16))  # serwer poczty wita się pierwszy
    except (OSError, ValueError):
        return False


def _odpowiada_starttls(host: str, port: int) -> bool:
    try:
        with smtplib.SMTP(host, port, timeout=CZAS) as s:
            s.starttls(context=ssl.create_default_context())
            return True
    except (OSError, ValueError, smtplib.SMTPException):
        return False


def _odpowiada(host: str, port: int, tls: str) -> tuple[str, int, str] | None:
    sprawdz = _odpowiada_ssl if tls == "ssl" else _odpowiada_starttls
    return (host, port, tls) if sprawdz(host, port) else None


def _z_nazw(d: str) -> Serwery | None:
    odbior = _pierwszy(
        [(partial(_odpowiada, h, 993, "ssl"), CZAS) for h in (f"imap.{d}", f"mail.{d}", f"poczta.{d}", d)]
    )
    if odbior is None:
        return None
    hosty = dict.fromkeys((f"smtp.{d}", odbior[0], f"mail.{d}", f"poczta.{d}", d))
    porty = ((465, "ssl"), (587, "starttls"))
    wysylka = _pierwszy([(partial(_odpowiada, h, p, tls), CZAS) for p, tls in porty for h in hosty])
    return Serwery(*odbior, *wysylka) if wysylka else None
