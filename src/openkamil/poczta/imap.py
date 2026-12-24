"""Skrzynka przez IMAP: foldery, szukanie, wiadomość, wątek i załączniki. Tylko odczyt: nic nie oznacza jako
przeczytane (BODY.PEEK) i niczego nie przenosi. Wysyłka i etykiety są w osobnym kroku (P2), przez model zgód.

Hasło bierze z `konta.haslo` tylko na czas logowania. Błędy serwera wracają jako `BladPamieci` z prostym opisem,
bez hasła i bez surowej odpowiedzi serwera.
"""

from __future__ import annotations

import base64
import email
import email.policy
import imaplib
import logging
import re
import socket
import ssl
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import unquote

from openkamil import naprawy
from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta, oauth
from openkamil.poczta.konta import BladSkrzynki, Konto

log = logging.getLogger(__name__)

MAX_WYNIKOW = 50
MAX_WATEK = 30
MAX_TEKST = 20000
MAX_ZALACZNIK = 25 * 1024 * 1024
MAX_MAIL = 40 * 1024 * 1024  # większego maila do Kamila nie ściągamy; bierzemy z niego tylko nagłówki
CZAS = 30


# --- nazwy folderów (IMAP modified UTF-7, RFC 3501 5.1.3) -------------------------------------------------------------
def z_utf7(nazwa: str) -> str:
    """„Wys&AUI-ane” → „Wysłane”."""

    def dekoduj(m: re.Match) -> str:
        s = m.group(1)
        if not s:
            return "&"
        b = s.replace(",", "/")
        b += "=" * (-len(b) % 4)
        return base64.b64decode(b).decode("utf-16-be")

    return re.sub(r"&([^-]*)-", dekoduj, nazwa)


def do_utf7(nazwa: str) -> str:
    """„Wysłane” → „Wys&AUI-ane”."""
    wynik, bufor = [], []

    def wypchnij() -> None:
        if bufor:
            b = base64.b64encode("".join(bufor).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            wynik.append(f"&{b}-")
            bufor.clear()

    for z in nazwa:
        if 0x20 <= ord(z) <= 0x7E:
            wypchnij()
            wynik.append("&-" if z == "&" else z)
        else:
            bufor.append(z)
    wypchnij()
    return "".join(wynik)


_MIESIACE = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def imap_data(d: date) -> str:
    """„21-Dec-2026”: IMAP zna tylko angielskie miesiące, a strftime zależy od języka systemu."""
    return f"{d.day:02d}-{_MIESIACE[d.month - 1]}-{d.year}"


def _cytuj(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# --- tekst z HTML -----------------------------------------------------------------------------------------------------
class _Tekst(HTMLParser):
    BLOKI = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.czesci: list[str] = []
        self._pomin = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._pomin += 1
        elif tag in self.BLOKI:
            self.czesci.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._pomin:
            self._pomin -= 1
        elif tag in self.BLOKI:
            self.czesci.append("\n")

    def handle_data(self, data):
        if not self._pomin:
            self.czesci.append(data)


def tekst_z_html(html: str) -> str:
    p = _Tekst()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001  (zepsuty HTML: tyle, ile się dało)
        log.debug("HTML maila", exc_info=True)
    t = "".join(p.czesci)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", t).strip()


# --- wiadomości -------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Folder:
    nazwa: str  # do wyświetlenia (UTF-8)
    surowa: str  # jak na serwerze (modified UTF-7)
    rola: str | None  # sent, drafts, trash, junk, archive, all, inbox


@dataclass(frozen=True)
class Zalacznik:
    nr: int
    nazwa: str
    typ: str
    rozmiar: int


@dataclass
class Mail:
    uid: str
    folder: str
    od: str
    do: tuple[str, ...]
    kopia: tuple[str, ...]
    temat: str
    data: datetime | None
    message_id: str
    in_reply_to: str
    references: tuple[str, ...]
    przeczytana: bool = True
    tekst: str = ""
    zalaczniki: tuple[Zalacznik, ...] = field(default_factory=tuple)
    moze_zalaczniki: bool = False  # z samych nagłówków (multipart/mixed); lista dopiero w pełnej wiadomości
    automat: bool = False  # newsletter, powiadomienie z systemu, autoodpowiedź
    lista: str = ""  # List-Id: lista mailingowa albo wspólna skrzynka firmy (grupa)
    pilna: bool = False  # nadawca oznaczył jako ważną
    gwiazdka: bool = False
    odpisana: bool = False  # serwer pamięta, że z tej skrzynki poszła odpowiedź

    @property
    def adres_od(self) -> str:
        return (getaddresses([self.od])[0][1] or self.od).lower()


def _adresy(wartosc: str | None) -> tuple[str, ...]:
    return tuple(f"{n} <{a}>" if n else a for n, a in getaddresses([wartosc or ""]) if a)


def _data(wartosc: str | None) -> datetime | None:
    try:
        return parsedate_to_datetime(wartosc) if wartosc else None
    except (TypeError, ValueError):
        return None


def _identyfikatory(wartosc: str | None) -> tuple[str, ...]:
    return tuple(re.findall(r"<[^<>\s]+>", wartosc or ""))


_NADAWCA_AUTOMAT = re.compile(
    r"^(?:no-?_?\.?reply|do-?not-?reply|nie-?odpowiadaj|mailer-daemon|postmaster|bounces?|newsletter|notifications?|"
    r"powiadomienia|alerts?)(?:[+._-].*)?@|[._+-]no-?reply@",
    re.I,
)


def _automat(m: EmailMessage) -> bool:
    """Mail wysłany przez system, nie przez człowieka: po nagłówkach, nigdy po treści."""
    auto = str(m.get("Auto-Submitted", "")).strip().lower()
    return bool(
        (auto and not auto.startswith("no"))
        or m.get("X-Autoreply")
        or m.get("List-Unsubscribe")
        or m.get("List-Id")
        or str(m.get("Precedence", "")).strip().lower() in ("bulk", "list", "junk", "auto_reply")
        or _NADAWCA_AUTOMAT.search((getaddresses([str(m.get("From", ""))]) or [("", "")])[0][1])
    )


def _pilna(m: EmailMessage) -> bool:
    return str(m.get("Importance", "")).strip().lower() == "high" or str(m.get("X-Priority", "")).strip()[:1] in (
        "1",
        "2",
    )


def liscie(m: EmailMessage) -> Iterator[EmailMessage]:
    """Wszystkie części maila, które nie są zestawem innych. Dołączony mail to jedna część, bez zaglądania do środka."""
    if m.get_content_maintype() != "multipart" or not isinstance(m.get_payload(), list):
        yield m
        return
    for c in m.get_payload():
        yield from liscie(c)


def cid(c: EmailMessage) -> str:
    return str(c.get("Content-ID") or "").strip().strip("<>")


def wstawione(m: EmailMessage) -> set[str]:
    """Numery obrazków, które treść HTML pokazuje w środku (logo w podpisie, zrzut ekranu)."""
    wynik: set[str] = set()
    for c in liscie(m):
        if c.get_content_type() == "text/html" and not c.is_attachment():
            strona = (c.get_payload(decode=True) or b"").decode("utf-8", "replace")
            wynik |= {unquote(unescape(x)) for x in re.findall(r"\bcid:([^\"'\s)>]+)", strona, re.I)}
    return wynik


def bajty(c: EmailMessage) -> bytes:
    if c.get_content_maintype() == "message" and c.is_multipart():  # mail dołączony do maila
        return c.get_payload(0).as_bytes()
    return c.get_payload(decode=True) or b""


def _bez_nazwy(c: EmailMessage, nr: int) -> str:
    return f"zalacznik-{nr}" + (".eml" if c.get_content_maintype() == "message" else "")


def czesci_zalacznikow(m: EmailMessage) -> list[EmailMessage]:
    """Załączniki, także te głębiej: Poczta na Macu wkłada je w środek treści, a podpisany mail ma je w swojej kopercie."""
    wprost = [c for c in m.iter_attachments() if c.get_content_maintype() != "multipart"]
    w_tresci = wstawione(m)
    # Treść też bywa nazwana (text/html; name=…), a obrazek z podpisu nie jest załącznikiem.
    znane = [*wprost, m, *(m.get_body(preferencelist=(x,)) for x in ("plain", "html"))]
    glebiej = [
        c
        for c in liscie(m)
        if (c.is_attachment() or c.get_filename())
        and not any(c is x for x in znane)
        and not (cid(c) and cid(c) in w_tresci)
    ]
    return wprost + glebiej


def tekst_maila(m: EmailMessage) -> str:
    cialo = m.get_body(preferencelist=("plain", "html"))
    if cialo is None:
        return ""
    try:
        t = cialo.get_content()
    except (LookupError, ValueError):
        t = (cialo.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if cialo.get_content_subtype() == "html":
        t = tekst_z_html(t)
    return t.replace("\r\n", "\n").strip()


class _Wyrozumiala(email.policy.EmailPolicy):
    """Nagłówek, na którym czytnik Pythona się wywraca (np. „To: undisclosed-recipients:; <a@b.pl>”), zostaje zwykłym
    tekstem. Inaczej jeden taki mail zatrzymuje przegląd całej skrzynki."""

    def header_fetch_parse(self, name: str, value: str) -> str:
        try:
            return super().header_fetch_parse(name, value)
        except Exception:  # noqa: BLE001  (różne błędy w środku biblioteki)
            log.debug("nieczytelny nagłówek %s", name, exc_info=True)
            zastepczy = {"content-type": "application/octet-stream", "content-disposition": "attachment"}
            if (z := zastepczy.get(name.lower())) is not None:
                return self.header_factory(name, z)
            return " ".join(value.encode("utf-8", "replace").decode("utf-8").replace("\0", "").split())


_POLITYKA = _Wyrozumiala()


def parsuj(surowe: bytes) -> EmailMessage:
    m = email.message_from_bytes(surowe, policy=_POLITYKA)
    if not isinstance(m, EmailMessage):  # z policy.default zawsze EmailMessage; to tylko dla typów
        raise BladPamieci("Nie umiem odczytać tej wiadomości.")
    return m


def mail_z_bajtow(surowe: bytes, uid: str = "", folder: str = "", przeczytana: bool = True) -> Mail:
    return mail_z_wiadomosci(parsuj(surowe), uid, folder, przeczytana)


def mail_z_wiadomosci(m: EmailMessage, uid: str = "", folder: str = "", przeczytana: bool = True) -> Mail:
    zal = []
    for i, c in enumerate(czesci_zalacznikow(m), 1):
        zal.append(Zalacznik(i, c.get_filename() or _bez_nazwy(c, i), c.get_content_type(), len(bajty(c))))
    return Mail(
        uid=uid,
        folder=folder,
        od=str(m.get("From", "")),
        do=_adresy(m.get("To")),
        kopia=_adresy(m.get("Cc")),
        temat=str(m.get("Subject", "")),
        data=_data(m.get("Date")),
        message_id=(_identyfikatory(m.get("Message-ID")) or ("",))[0],
        in_reply_to=(_identyfikatory(m.get("In-Reply-To")) or ("",))[0],
        references=_identyfikatory(m.get("References")),
        przeczytana=przeczytana,
        tekst=tekst_maila(m)[:MAX_TEKST],
        zalaczniki=tuple(zal),
        moze_zalaczniki=bool(zal) or m.get_content_type() == "multipart/mixed",
        automat=_automat(m),
        lista=str(m.get("List-Id", "")).strip().lower(),
        pilna=_pilna(m),
    )


# --- połączenie -------------------------------------------------------------------------------------------------------
_FLAGI_ROL = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash", "\\junk": "junk", "\\archive": "archive",
              "\\all": "all"}  # fmt: skip
_NAZWY_ROL = {"sent": ("sent", "wysłane", "sent items", "sent mail", "elementy wysłane", "[gmail]/sent mail"),
              "drafts": ("drafts", "szkice", "kopie robocze"), "trash": ("trash", "kosz", "deleted items"),
              "junk": ("junk", "spam", "wiadomości-śmieci"), "archive": ("archive", "archiwum")}  # fmt: skip
_LIST = re.compile(rb'\((?P<flagi>[^)]*)\) (?P<sep>"[^"]*"|NIL) (?P<nazwa>.+)$')
_UID = re.compile(rb"UID (\d+)")
_FLAGS = re.compile(rb"FLAGS \(([^)]*)\)")


class NowyMail(NamedTuple):
    uid: str
    surowe: bytes  # cały mail, a gdy `za_duzy`, same nagłówki
    za_duzy: bool = False


class Skrzynka:
    """`with Skrzynka(konto) as s: s.szukaj(...)`. Jedno połączenie na jedno użycie narzędzia."""

    def __init__(self, k: Konto, *, czas: float = CZAS, haslo: str | None = None) -> None:
        self.k = k
        self.czas = czas
        self._haslo = haslo  # tylko przy sprawdzaniu nowej skrzynki, zanim trafi do konta
        self._m: imaplib.IMAP4 | None = None
        self._foldery: list[Folder] | None = None

    # -- łączenie
    def __enter__(self) -> Skrzynka:
        if self._haslo is not None:  # próba nowej skrzynki: nic się jeszcze nie rozłączyło
            return self._zaloguj()
        with naprawy.pilnuj(f"poczta:{self.k.id}"):
            return self._zaloguj()

    def _zaloguj(self) -> Skrzynka:
        try:
            if self.k.tls == "ssl":
                m: imaplib.IMAP4 = imaplib.IMAP4_SSL(
                    self.k.imap_host, self.k.imap_port, ssl_context=ssl.create_default_context(), timeout=self.czas
                )
            else:
                m = imaplib.IMAP4(self.k.imap_host, self.k.imap_port, timeout=self.czas)
                if self.k.tls == "starttls":
                    m.starttls(ssl.create_default_context())
        except (OSError, imaplib.IMAP4.error, ssl.SSLError) as e:
            raise BladSkrzynki(
                f"Nie łączę się z serwerem poczty {self.k.imap_host}: {_powod(e)}.", "poczekaj"
            ) from None
        try:
            if self.k.auth == "haslo":
                m.login(self.k.login, self._haslo if self._haslo is not None else konta.haslo(self.k))
            else:  # Gmail/Outlook przez OAuth: token zamiast hasła (XOAUTH2)
                token = oauth.token_dostepu(self.k, self._haslo)
                m.authenticate("XOAUTH2", oauth.odpowiedz_imap(self.k.login, token))
        except BladPamieci:
            _zamknij(m)
            raise
        except (OSError, imaplib.IMAP4.abort) as e:  # serwer zamilkł albo rozłączył: hasło może być dobre
            _zamknij(m)
            raise BladSkrzynki(
                f"Serwer poczty {self.k.imap_host} przerwał logowanie: {_powod(e)}. Spróbuj za chwilę.", "poczekaj"
            ) from None
        except imaplib.IMAP4.error as e:
            _zamknij(m)
            if "[UNAVAILABLE]" in str(e).upper():  # RFC 5530: chwilowy kłopot serwera, nie złe hasło
                raise BladSkrzynki(
                    f"Serwer poczty {self.k.imap_host} chwilowo nie loguje. Spróbuj za chwilę.", "poczekaj"
                ) from None
            if konta.dostep_wylaczony(e):
                raise BladSkrzynki(
                    f"Skrzynka {self.k.adres} ma wyłączony dostęp dla innych programów, więc Kamil jej nie czyta. "
                    "Włącza się go w ustawieniach poczty na jej stronie, a w firmie robi to osoba, która ją prowadzi.",
                    "wlacz",
                ) from None
            co = "loginu albo hasła do aplikacji" if self.k.auth == "haslo" else "dostępu (token OAuth)"
            raise BladSkrzynki(
                f"Serwer {self.k.imap_host} nie przyjął {co} dla {self.k.adres}. "
                "Połącz skrzynkę jeszcze raz w aplikacji: Ustawienia → Aplikacje i poczta.",
                "zaloguj",
            ) from None
        self._m = m
        return self

    def __exit__(self, *_exc) -> None:
        if self._m is not None:
            _zamknij(self._m)
            self._m = None

    @property
    def m(self) -> imaplib.IMAP4:
        if self._m is None:
            raise RuntimeError("Skrzynka bez połączenia: użyj with")
        return self._m

    def _ok(self, typ: str, dane: list, co: str) -> list:
        if typ != "OK":
            tekst = b" ".join(x for x in dane if isinstance(x, bytes)).decode("utf-8", "replace")[:200]
            raise BladPamieci(f"Serwer poczty odmówił ({co}): {tekst or typ}")
        return dane

    # -- foldery
    def foldery(self) -> list[Folder]:
        if self._foldery is not None:
            return self._foldery
        wynik = []
        for linia in self._ok(*self.m.list(), "lista folderów"):
            if not isinstance(linia, bytes) or not (m := _LIST.match(linia)):
                continue
            surowa = m.group("nazwa").decode("utf-8", "replace").strip()
            if surowa.startswith('"') and surowa.endswith('"'):
                surowa = surowa[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            flagi = m.group("flagi").decode().lower().split()
            if "\\noselect" in flagi:
                continue
            nazwa = z_utf7(surowa)
            rola = next((_FLAGI_ROL[f] for f in flagi if f in _FLAGI_ROL), None)
            if rola is None and nazwa.upper() == "INBOX":
                rola = "inbox"
            if rola is None:
                rola = next((r for r, nazwy in _NAZWY_ROL.items() if nazwa.lower() in nazwy), None)
            wynik.append(Folder(nazwa, surowa, rola))
        self._foldery = wynik
        return wynik

    def folder(self, nazwa: str | None) -> Folder:
        """Folder po nazwie albo roli („wysłane”, „sent”, „kosz”); brak nazwy: odebrane."""
        f = self.foldery()
        w = (nazwa or "INBOX").strip()
        role = {"odebrane": "inbox", "inbox": "inbox", "wysłane": "sent", "wyslane": "sent", "sent": "sent",
                "szkice": "drafts", "kosz": "trash", "spam": "junk", "archiwum": "archive"}  # fmt: skip
        for x in f:
            if x.nazwa.lower() == w.lower() or x.surowa.lower() == w.lower():
                return x
        if (r := role.get(w.lower())) is not None:
            for x in f:
                if x.rola == r:
                    return x
        raise BladPamieci(f"Nie ma folderu „{w}”. Foldery: " + ", ".join(x.nazwa for x in f[:30]))

    def folder_kosza(self) -> Folder:
        """Kosz skrzynki. Gdy serwer go nie ma, mówi, co zrobić zamiast (przeniesienie do wskazanego folderu)."""
        try:
            return self.folder("kosz")
        except BladPamieci as e:
            raise BladPamieci(
                "Ta skrzynka nie ma folderu Kosz, więc „usun” nie ma dokąd przenieść. Użyj akcji „przenies” z cel "
                "ustawionym na folder z listy (poczta_skrzynki). " + str(e)
            ) from e

    def folder_archiwum(self) -> Folder:
        """Archiwum skrzynki: folder Archive, w Gmailu „Wszystkie”. Gdy go nie ma, zakłada „Archive”."""
        for rola in ("archive", "all"):
            for x in self.foldery():
                if x.rola == rola:
                    return x
        self._ok(*self.m.create(_cytuj("Archive")), "nowy folder Archive")
        self._foldery = None
        return next((x for x in self.foldery() if x.surowa == "Archive"), Folder("Archive", "Archive", "archive"))

    def folder_albo_nowy(self, rola: str) -> Folder:
        """Folder wysłanych albo szkiców; gdy serwer go nie ma (zdarza się na małych serwerach), zakłada go."""
        for x in self.foldery():
            if x.rola == rola:
                return x
        nazwa = {"sent": "Sent", "drafts": "Drafts"}[rola]
        self._ok(*self.m.create(_cytuj(nazwa)), f"nowy folder {nazwa}")
        self._foldery = None
        return next((x for x in self.foldery() if x.surowa == nazwa), Folder(nazwa, nazwa, rola))

    def _wybierz(self, f: Folder, *, zapis: bool = False) -> None:
        self._ok(*self.m.select(_cytuj(f.surowa), readonly=not zapis), f"folder {f.nazwa}")

    # -- porządki (po zgodzie: narzędzie poczta_porzadkuj)
    def porzadkuj(self, folder: str | None, uidy: list[str], akcja: str, cel: str | None = None) -> str:
        """akcja: przenies (do folderu `cel`), archiwizuj (do archiwum), usun (do kosza; maile można stamtąd odzyskać),
        przeczytane, nieprzeczytane, oznacz, odznacz. Zwraca opis zmiany."""
        if not uidy or not all(u.isdigit() for u in uidy):
            raise BladPamieci("uid: liczby z wyniku poczta_szukaj")
        f = self.folder(folder)
        zbior = ",".join(uidy[:200])
        if akcja in ("przenies", "archiwizuj", "usun"):
            docel = (
                self.folder_archiwum()
                if akcja == "archiwizuj"
                else self.folder_kosza()
                if akcja == "usun"
                else self.folder(cel)
            )
            if docel == f:
                return f"Wiadomości już są w {f.nazwa}."
            self._wybierz(f, zapis=True)
            if "MOVE" in self.m.capabilities:
                self._ok(*self.m.uid("MOVE", zbior, _cytuj(docel.surowa)), "przeniesienie")
            else:
                self._ok(*self.m.uid("COPY", zbior, _cytuj(docel.surowa)), "kopia do folderu")
                self._ok(*self.m.uid("STORE", zbior, "+FLAGS.SILENT", "(\\Deleted)"), "oznaczenie do usunięcia")
                if "UIDPLUS" in self.m.capabilities:  # bez UIDPLUS nie czyścimy: EXPUNGE ruszyłby cudze wiadomości
                    self._ok(*self.m.uid("EXPUNGE", zbior), "porządki")
            if akcja == "archiwizuj":
                return f"Zarchiwizowano {len(uidy[:200])} wiadomości z {f.nazwa} (są w {docel.nazwa})."
            if akcja == "usun":
                return f"Przeniesiono {len(uidy[:200])} wiadomości z {f.nazwa} do {docel.nazwa}; można je stamtąd odzyskać."
            return f"Przeniesiono {len(uidy[:200])} wiadomości z {f.nazwa} do {docel.nazwa}."
        flagi = {"przeczytane": ("+FLAGS.SILENT", "(\\Seen)"), "nieprzeczytane": ("-FLAGS.SILENT", "(\\Seen)"),
                 "oznacz": ("+FLAGS.SILENT", "(\\Flagged)"), "odznacz": ("-FLAGS.SILENT", "(\\Flagged)")}  # fmt: skip
        if akcja not in flagi:
            raise BladPamieci("akcja: przenies, archiwizuj, usun, przeczytane, nieprzeczytane, oznacz albo odznacz")
        self._wybierz(f, zapis=True)
        self._ok(*self.m.uid("STORE", zbior, *flagi[akcja]), "zmiana oznaczenia")
        co = {"przeczytane": "jako przeczytane", "nieprzeczytane": "jako nieprzeczytane", "oznacz": "gwiazdką",
              "odznacz": "bez gwiazdki"}[akcja]  # fmt: skip
        return f"Oznaczono {len(uidy[:200])} wiadomości w {f.nazwa} {co}."

    # -- szukanie
    def szukaj(
        self,
        folder: str | None = None,
        *,
        tekst: str | None = None,
        od: str | None = None,
        temat: str | None = None,
        od_dnia: date | None = None,
        nieprzeczytane: bool = False,
        ile: int = 20,
    ) -> list[Mail]:
        """Najnowsze pierwsze, same nagłówki (bez treści i bez oznaczania jako przeczytane)."""
        f = self.folder(folder)
        self._wybierz(f)
        kryteria: list[str] = []
        literal: tuple[str, str] | None = None
        na_kliencie: list[tuple[str, str]] = []
        if od_dnia:
            kryteria += ["SINCE", imap_data(od_dnia)]
        if nieprzeczytane:
            kryteria.append("UNSEEN")
        # „HEADER From” zamiast „FROM”: część serwerów porównuje FROM z całym adresem, HEADER zawsze szuka fragmentu
        for klucz, wartosc in (("HEADER From", od), ("SUBJECT", temat), ("TEXT", tekst)):
            if not (wartosc or "").strip():
                continue
            wartosc = " ".join(wartosc.split())[:200]
            if wartosc.isascii():
                kryteria += [*klucz.split(), _cytuj(wartosc)]
            elif literal is None or klucz == "TEXT":
                if literal is not None:
                    na_kliencie.append(literal)
                literal = (klucz, wartosc)
            else:
                na_kliencie.append((klucz, wartosc))
        if literal is not None:
            kryteria += literal[0].split()
            self.m.literal = literal[1].encode()
            typ, dane = self.m.uid("SEARCH", "CHARSET", "UTF-8", *kryteria)
        else:
            typ, dane = self.m.uid("SEARCH", *(kryteria or ["ALL"]))
        uidy = (self._ok(typ, dane, "szukanie")[0] or b"").split()
        uidy = uidy[::-1][: max(1, min(ile, MAX_WYNIKOW)) * (3 if na_kliencie else 1)]
        maile = self._naglowki(f, uidy)
        for klucz, wartosc in na_kliencie:
            w = wartosc.casefold()
            maile = [m for m in maile if w in (m.od if klucz.startswith("HEADER") else m.temat).casefold()]
        return maile[: max(1, min(ile, MAX_WYNIKOW))]

    def _naglowki(self, f: Folder, uidy: list[bytes]) -> list[Mail]:
        if not uidy:
            return []
        pola = (
            "FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES CONTENT-TYPE AUTO-SUBMITTED X-AUTOREPLY "
            "PRECEDENCE LIST-ID LIST-UNSUBSCRIBE IMPORTANCE X-PRIORITY"
        )
        typ, dane = self.m.uid("FETCH", b",".join(uidy).decode(), f"(UID FLAGS BODY.PEEK[HEADER.FIELDS ({pola})])")
        wynik = []
        for x in self._ok(typ, dane, "nagłówki"):
            if not isinstance(x, tuple):
                continue
            opis, surowe = x
            uid = _UID.search(opis)
            flagi = (z.group(1) if (z := _FLAGS.search(opis)) else b"").lower()
            m = mail_z_bajtow(surowe, uid.group(1).decode() if uid else "", f.nazwa, b"\\seen" in flagi)
            m.gwiazdka, m.odpisana = b"\\flagged" in flagi, b"\\answered" in flagi
            wynik.append(m)
        kolejnosc = {u.decode(): i for i, u in enumerate(uidy)}
        return sorted(wynik, key=lambda m: kolejnosc.get(m.uid, 1 << 30))

    # -- przegląd (porzadek.py): dużo nagłówków naraz i początki treści
    def od_dnia(self, f: Folder, dzien: date, najwiecej: int) -> tuple[list[Mail], bool]:
        """Nagłówki wiadomości z folderu od danego dnia, najnowsze pierwsze. Drugi element: czy coś ucięto."""
        self._wybierz(f)
        dane = self._ok(*self.m.uid("SEARCH", "SINCE", imap_data(dzien)), "szukanie")
        uidy = (dane[0] or b"").split()[::-1]
        wynik: list[Mail] = []
        for i in range(0, min(len(uidy), najwiecej), 200):
            wynik += self._naglowki(f, uidy[i : min(i + 200, najwiecej)])
        return wynik, len(uidy) > najwiecej

    def poczatki(self, f: Folder, uidy: list[str], bajtow: int = 40_000) -> dict[str, str]:
        """Tekst z pierwszych `bajtow` każdej wiadomości (bez ściągania załączników), po uid."""
        if not uidy:
            return {}
        self._wybierz(f)
        wynik = {}
        for x in self._ok(
            *self.m.uid("FETCH", ",".join(uidy), f"(UID BODY.PEEK[]<0.{bajtow}>)"), "początki wiadomości"
        ):
            if isinstance(x, tuple) and (u := _UID.search(x[0])):
                wynik[u.group(1).decode()] = tekst_maila(parsuj(x[1]))
        return wynik

    def z_naglowkiem(self, f: Folder, message_id: str) -> list[Mail]:
        """Wiadomości z folderu, które odpowiadają na `message_id` (References albo In-Reply-To)."""
        self._wybierz(f)
        id_ = _cytuj(message_id)
        dane = self._ok(
            *self.m.uid("SEARCH", "OR", "HEADER", "References", id_, "HEADER", "In-Reply-To", id_), "odpowiedzi"
        )
        return self._naglowki(f, (dane[0] or b"").split()[-MAX_WATEK:])

    # -- wiadomość, wątek, załącznik
    def _surowe(self, f: Folder, uid: str) -> tuple[bytes, bool]:
        if not uid.isdigit():
            raise BladPamieci("numer wiadomości (uid) to liczba z wyniku poczta_szukaj")
        self._wybierz(f)
        typ, dane = self.m.uid("FETCH", uid, "(UID FLAGS BODY.PEEK[])")
        for x in self._ok(typ, dane, "wiadomość"):
            if isinstance(x, tuple):
                flagi = _FLAGS.search(x[0])
                return x[1], b"\\Seen" in (flagi.group(1) if flagi else b"")
        raise BladPamieci(f"Nie ma wiadomości {uid} w folderze {f.nazwa}.")

    def nowe(self, ile: int = 20, najwiecej: int = MAX_MAIL) -> list[NowyMail]:
        """Nieprzeczytane z odebranych, od najstarszej (do `ile`). Z maila większego niż `najwiecej` bajtów są same
        nagłówki (kto pisze i w jakiej sprawie), bo trzeba mu odpisać. Niczego nie oznacza; po obsłudze: `przeczytane`."""
        f = self.folder(None)
        self._wybierz(f, zapis=True)
        dane = self._ok(*self.m.uid("SEARCH", None, "UNSEEN"), "szukanie nowych wiadomości")
        wynik: list[NowyMail] = []
        for u in (dane[0] or b"").split()[:ile]:
            uid = u.decode()
            odp = self._ok(*self.m.uid("FETCH", uid, "(RFC822.SIZE)"), "rozmiar wiadomości")
            rozmiar = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x for x in odp if isinstance(x, bytes)))
            za_duzy = bool(rozmiar and int(rozmiar.group(1)) > najwiecej)
            co = "(BODY.PEEK[HEADER])" if za_duzy else "(BODY.PEEK[])"
            for x in self._ok(*self.m.uid("FETCH", uid, co), "wiadomość"):
                if isinstance(x, tuple):
                    wynik.append(NowyMail(uid, x[1], za_duzy))
                    break
        return wynik

    def przeczytane(self, uid: str) -> None:
        """Oznacza wiadomość z odebranych jako przeczytaną (po obsłudze, żeby nie wróciła przy następnym sprawdzeniu)."""
        if not uid.isdigit():
            raise BladPamieci("numer wiadomości (uid) to liczba")
        self._wybierz(self.folder(None), zapis=True)
        self._ok(*self.m.uid("STORE", uid, "+FLAGS.SILENT", "(\\Seen)"), "oznaczenie jako przeczytana")

    def surowa(self, folder: str | None, uid: str) -> bytes:
        """Cały mail tak, jak przyszedł. Nie oznacza go jako przeczytany."""
        return self._surowe(self.folder(folder), uid)[0]

    def wiadomosc(self, folder: str | None, uid: str) -> Mail:
        f = self.folder(folder)
        surowe, przeczytana = self._surowe(f, uid)
        return mail_z_bajtow(surowe, uid, f.nazwa, przeczytana)

    def watek(self, folder: str | None, uid: str) -> list[Mail]:
        """Cała rozmowa: wiadomości z tym samym początkiem (References/In-Reply-To) w folderze i w wysłanych."""
        start = self.wiadomosc(folder, uid)
        korzen = start.references[0] if start.references else start.in_reply_to or start.message_id
        if not korzen:
            return [start]
        widziane: dict[str, Mail] = {start.message_id or f"uid:{start.uid}": start}
        foldery = [self.folder(folder)] + [x for x in self.foldery() if x.rola == "sent"]
        for f in dict.fromkeys(foldery):
            self._wybierz(f)
            id_ = _cytuj(korzen)
            typ, dane = self.m.uid(
                "SEARCH",
                "OR",
                "OR",
                "HEADER",
                "Message-ID",
                id_,
                "HEADER",
                "References",
                id_,
                "HEADER",
                "In-Reply-To",
                id_,
            )
            uidy = (self._ok(typ, dane, "wątek")[0] or b"").split()[-MAX_WATEK:]
            for u in uidy:
                surowe, przeczytana = self._surowe(f, u.decode())
                m = mail_z_bajtow(surowe, u.decode(), f.nazwa, przeczytana)
                widziane.setdefault(m.message_id or f"{f.nazwa}:{m.uid}", m)
        return sorted(widziane.values(), key=lambda m: m.data.timestamp() if m.data else 0)[-MAX_WATEK:]

    def zalacznik(self, folder: str | None, uid: str, nr: int) -> tuple[str, bytes]:
        f = self.folder(folder)
        surowe, _ = self._surowe(f, uid)
        m = parsuj(surowe)
        czesci = czesci_zalacznikow(m)
        if not 1 <= nr <= len(czesci):
            raise BladPamieci(f"Wiadomość ma {len(czesci)} załączników; numer od 1 do {len(czesci)}.")
        c = czesci[nr - 1]
        dane = bajty(c)
        if len(dane) > MAX_ZALACZNIK:
            raise BladPamieci("Załącznik ma ponad 25 MB.")
        return c.get_filename() or _bez_nazwy(c, nr), dane


def sprawdz_polaczenie(k: Konto, haslo: str) -> list[Folder]:
    """Logowanie i lista folderów przed zapisaniem skrzynki: złe hasło albo serwer wychodzą od razu w aplikacji."""
    konta.sprawdz(k)
    with Skrzynka(k, haslo=haslo, czas=15) as s:
        return s.foldery()


def _zamknij(m: imaplib.IMAP4) -> None:
    try:
        m.logout()
    except Exception:  # noqa: BLE001  (zamykamy i tak)
        log.debug("wylogowanie IMAP", exc_info=True)


def _powod(e: BaseException) -> str:
    if isinstance(e, socket.timeout | TimeoutError):
        return "serwer nie odpowiada"
    if isinstance(e, ssl.SSLError):
        return "błąd szyfrowania (zły port albo certyfikat)"
    if isinstance(e, ConnectionRefusedError):
        return "serwer odmówił połączenia (zły port?)"
    if isinstance(e, socket.gaierror):
        return "nie ma takiego serwera"
    return "błąd połączenia"
