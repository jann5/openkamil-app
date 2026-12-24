"""Sprawdzanie, czy źródło naprawdę mówi to, na co Kamil się powołuje (narzędzie zrodla_sprawdz).

Kamil podaje twierdzenia z adresem strony albo nazwą pliku i dosłownym cytatem. Program sam otwiera źródła (kilka naraz),
szuka w nich cytatów i mówi przy każdym: potwierdzone, inna treść (z najbliższym fragmentem), nie ma, źródło niedostępne.
Twierdzenia z tym samym pytaniem zestawia: ile jest niezależnych stron i czy podają te same liczby.

Tylko czytanie: zwykłe pobranie strony, bez logowania, ciasteczek i JavaScriptu; nic nie idzie do wątku. Łączymy się
wyłącznie z publicznym internetem: adres IP sprawdzamy (`komputer_siec.publiczny`) i łączymy się z tym sprawdzonym, także
po każdym przekierowaniu.
"""

from __future__ import annotations

import contextlib
import gzip
import http.client
import io
import json
import logging
import re
import socket
import ssl
import tempfile
import time
import unicodedata
import zlib
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, urljoin, urlsplit

import truststore

from openkamil import komputer_siec, tekst_skanu, tresc_pdf
from openkamil import pliki as pl
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from collections.abc import Iterator

log = logging.getLogger(__name__)

NARAZ = 6
NA_STRONE_S = 15.0
CALOSC_S = 60.0
MAX_TWIERDZEN = 40
MAX_PRZEKIEROWAN = 5
MAX_STRONA = 5 * 1024 * 1024
MAX_PDF = 15 * 1024 * 1024
MAX_STRON_PDF = 150
MALO_TEKSTU = 400  # strona, która treść dokłada dopiero w przeglądarce, ma w HTML-u prawie nic
PODOBNE = 0.6
NAGLOWKI = {
    "User-Agent": "Mozilla/5.0 (compatible; OpenKamil)",
    "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9,*/*;q=0.5",
    "Accept-Language": "pl,en;q=0.8",
    "Accept-Encoding": "gzip",
}
W_PRZEGLADARCE = "otwórz ją przez przegladarka_otworz i sprawdź cytat w odczycie albo weź inne źródło"


class Niedostepne(Exception):
    """Źródła nie da się przeczytać; treść mówi czemu i co dalej."""


@dataclass
class Zrodlo:
    tekst: str
    data: str = ""
    adres: str = ""  # po przekierowaniach; pusty przy pliku
    uwaga: str = ""  # przeczytane tylko częściowo


@dataclass
class Twierdzenie:
    nr: int
    twierdzenie: str
    adres: str
    cytat: str
    pytanie: str = ""
    stan: str = ""  # potwierdzone | inne | brak | niedostepne
    szczegol: str = ""
    zrodlo: Zrodlo | None = field(default=None, repr=False)


# --- pobieranie -------------------------------------------------------------------------------------------------------
def _polacz(host: str, port: int, koniec: float) -> socket.socket:
    """Połączenie z adresem IP, który sami sprawdziliśmy (nazwa nie jest zamieniana na adres drugi raz)."""
    try:
        adresy = komputer_siec._rozwiaz(host, port)
    except OSError as e:
        raise Niedostepne("nie ma takiej strony (nazwa nie prowadzi do żadnego adresu); sprawdź pisownię adresu") from e
    if not adresy or any(not komputer_siec.publiczny(a[1][0]) for a in adresy):
        raise Niedostepne("to adres w sieci lokalnej, a sprawdzam tylko strony z publicznego internetu")
    blad: OSError | None = None
    for rodzina, cel in adresy[:3]:
        s = socket.socket(rodzina, socket.SOCK_STREAM)
        s.settimeout(max(0.1, min(8.0, koniec - time.monotonic())))
        try:
            s.connect(cel)
            return s
        except OSError as e:
            s.close()
            blad = e
    raise Niedostepne(f"strona nie odpowiada; {W_PRZEGLADARCE}") from blad


def _tls() -> ssl.SSLContext:
    """Certyfikat sprawdza magazyn kluczy systemu, jak w przeglądarce: zestaw Pythona nie zna części wystawców (np. stron
    rządowych) i odrzucałby poprawne strony."""
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _adres_do_zapytania(adres: str) -> tuple[str, str, int, str]:
    try:
        u = urlsplit(adres.strip())
        port = u.port
        host = (u.hostname or "").encode("idna").decode()
    except ValueError as e:
        raise Niedostepne("to nie jest poprawny adres strony (https://…)") from e
    if u.scheme not in ("http", "https") or not host or u.username:
        raise Niedostepne("to nie jest zwykły adres strony (https://…)")
    port = port or (443 if u.scheme == "https" else 80)
    if port not in komputer_siec.PORTY:
        raise Niedostepne(f"port {port} nie jest portem strony WWW")
    sciezka = quote(u.path or "/", safe="/%:@!$&'()*+,;=~-._") + (
        "?" + quote(u.query, safe="/%:@!$&'()*+,;=~-._?[]") if u.query else ""
    )
    return u.scheme, host, port, sciezka


def _jedno(adres: str, koniec: float, najwiecej: int = 0) -> tuple[int, http.client.HTTPMessage, bytes]:
    schemat, host, port, sciezka = _adres_do_zapytania(adres)
    gniazdo = _polacz(host, port, koniec)
    c = http.client.HTTPConnection(host, port)
    try:
        if schemat == "https":
            gniazdo = _tls().wrap_socket(gniazdo, server_hostname=host)
        c.sock = gniazdo
        domyslny = port == (443 if schemat == "https" else 80)
        c.request("GET", sciezka, headers={**NAGLOWKI, "Host": host if domyslny else f"{host}:{port}"})
        r = c.getresponse()
        limit = najwiecej or (MAX_PDF if "pdf" in (r.getheader("content-type") or "").lower() else MAX_STRONA)
        czesci, razem = [], 0
        while razem <= limit and not r.isclosed():  # po ostatnim bajcie gniazdo jest już zamknięte
            zostalo = koniec - time.monotonic()
            if zostalo <= 0:
                raise Niedostepne(f"strona nie zdążyła się wczytać; {W_PRZEGLADARCE}")
            gniazdo.settimeout(zostalo)
            b = r.read1(65536)
            if not b:
                break
            czesci.append(b)
            razem += len(b)
        if razem > limit:
            raise Niedostepne(f"plik pod tym adresem jest większy niż {limit // 1024 // 1024} MB; {W_PRZEGLADARCE}")
        return r.status, r.headers, b"".join(czesci)
    except ssl.SSLError as e:
        if not isinstance(e, ssl.SSLCertVerificationError):
            raise Niedostepne(f"nie udało się połączyć szyfrowanym łączem; {W_PRZEGLADARCE}") from e
        raise Niedostepne("strona ma niepoprawny certyfikat, więc jej nie ufam; weź inne źródło") from e
    except (OSError, http.client.HTTPException) as e:
        raise Niedostepne(f"strona przerwała połączenie; {W_PRZEGLADARCE}") from e
    finally:
        gniazdo.close()
        c.close()


def _rozpakuj(dane: bytes, kodowanie: str) -> bytes:
    if "gzip" not in kodowanie.lower():
        return dane
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(dane)) as g:
            tresc = g.read(MAX_PDF + 1)  # nie więcej: mała paczka może się rozpakować do gigabajtów
    except (OSError, EOFError, zlib.error) as e:
        raise Niedostepne(f"strona przyszła uszkodzona; {W_PRZEGLADARCE}") from e
    if len(tresc) > MAX_PDF:
        raise Niedostepne(f"strona jest za duża; {W_PRZEGLADARCE}")
    return tresc


def pobierz(adres: str, koniec: float) -> Zrodlo:
    """Treść strony albo PDF-a spod adresu jako tekst. Czego się nie da: `Niedostepne` z powodem i następnym krokiem."""
    koniec = min(koniec, time.monotonic() + NA_STRONE_S)
    for _ in range(MAX_PRZEKIEROWAN + 1):
        kod, nagl, dane = _jedno(adres, koniec)
        if kod in (301, 302, 303, 307, 308) and nagl.get("location"):
            adres = urljoin(adres, nagl["location"])
            continue
        if kod in (401, 403, 429, 451) or kod >= 500:
            raise Niedostepne(f"strona nie wpuszcza programów albo ma awarię (kod {kod}); {W_PRZEGLADARCE}")
        if kod >= 400:
            raise Niedostepne(f"pod tym adresem nic nie ma (kod {kod}); znajdź właściwy adres")
        return _na_tekst(_rozpakuj(dane, nagl.get("content-encoding") or ""), nagl, adres, koniec)
    raise Niedostepne(f"strona w kółko przekierowuje; {W_PRZEGLADARCE}")


def _na_tekst(dane: bytes, nagl: http.client.HTTPMessage, adres: str, koniec: float) -> Zrodlo:
    typ = (nagl.get("content-type") or "").lower()
    try:
        zmieniona = parsedate_to_datetime(nagl.get("last-modified") or "").date().isoformat()
    except ValueError:
        zmieniona = ""
    if dane.startswith(b"%PDF"):
        z = _pdf(io.BytesIO(dane), koniec)
        z.adres = adres
        return z
    if typ and not re.search(r"text/|html|xml|json", typ):
        raise Niedostepne(f"to plik ({typ.split(';')[0]}), nie strona: pobierz go i podaj w adres jego nazwę")
    tekst = _odkoduj(dane, typ)
    if "html" in typ or re.search(r"<(html|body|p|div)\b", tekst[:5000], re.I):
        s = _Strona()
        try:
            s.feed(tekst)
            s.close()
        except Exception:  # noqa: BLE001  (zepsuty HTML: tyle, ile się dało)
            log.debug("HTML źródła", exc_info=True)
        return Zrodlo(s.tekst(), s.data or zmieniona, adres)
    return Zrodlo(tekst, zmieniona, adres)


def _odkoduj(dane: bytes, typ: str) -> str:
    m = re.search(r"charset=[\"']?([\w-]+)", typ) or re.search(
        r"charset=[\"']?([\w-]+)", dane[:4096].decode("ascii", "ignore"), re.I
    )
    for kod in (m[1] if m else "utf-8", "utf-8", "cp1250"):
        try:
            return dane.decode(kod)
        except (UnicodeDecodeError, LookupError):
            continue
    return dane.decode("utf-8", "replace")


class _Strona(HTMLParser):
    POMIN = frozenset({"script", "style", "noscript", "template", "svg"})
    W_LINII = frozenset(
        "a abbr b bdi bdo cite code data del dfn em font i ins kbd mark q s samp small span strong sub sup time u var "
        "wbr".split()
    )
    DATY = ("article:modified_time", "article:published_time", "datemodified", "datepublished", "date", "dc.date")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._czesci: list[str] = []
        self._pomin = 0
        self._json = False
        self._daty: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag in self.POMIN:
            self._pomin += 1
            self._json = tag == "script" and "ld+json" in a.get("type", "")
        elif tag == "meta":
            nazwa = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if nazwa in self.DATY and a.get("content"):
                self._daty.setdefault(nazwa, a["content"])
        elif tag == "time" and a.get("datetime"):
            self._daty.setdefault("time", a["datetime"])
        if tag not in self.W_LINII:
            self._czesci.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.POMIN:  # <svg/> niczego nie otwiera
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.POMIN and self._pomin:
            self._pomin -= 1
            self._json = False
        if tag not in self.W_LINII:
            self._czesci.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._pomin:
            self._czesci.append(data)
        elif self._json:
            for k in ("dateModified", "datePublished"):
                if m := re.search(rf'"{k}"\s*:\s*"([^"]+)"', data):
                    self._daty.setdefault(k.lower(), m[1])

    def tekst(self) -> str:
        t = re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(self._czesci))
        return re.sub(r" ?\n[ \n]*", "\n", t).strip()

    @property
    def data(self) -> str:
        return next((self._daty[k][:10] for k in (*self.DATY, "time") if k in self._daty), "")


@contextlib.contextmanager
def _na_dysku(plik: io.BytesIO | Path) -> Iterator[Path]:
    if isinstance(plik, Path):
        yield plik
        return
    with tempfile.TemporaryDirectory() as tmp:
        (kopia := Path(tmp) / "zrodlo.pdf").write_bytes(plik.getvalue())
        yield kopia


def _ze_skanu(plik: io.BytesIO | Path, ile: int, koniec: float) -> list[str]:
    """Tekst stron skanu odczytany na tym Macu; pusta lista, gdy ten komputer tego nie umie."""
    if not tekst_skanu.mozna():
        return []
    with _na_dysku(plik) as plik:
        strony = []
        try:
            for s in tekst_skanu.strony(plik, range(1, min(ile, MAX_STRON_PDF) + 1), koniec):
                strony.append("\n".join(" ".join(x.tekst for x in linia) for linia in s.linie))
        except BladPamieci:
            log.warning("skan jako źródło", exc_info=True)
        return strony if len("".join(strony)) >= 5 else []


def _pdf(plik: io.BytesIO | Path, koniec: float) -> Zrodlo:
    from pypdf import PdfReader

    try:
        r = PdfReader(plik)
        strony, uwaga = [], ""
        for i, s in enumerate(r.pages):
            if i >= MAX_STRON_PDF or time.monotonic() > koniec:
                uwaga = f"przeczytane strony 1–{i} z {len(r.pages)}"
                break
            strony.append(s.extract_text() or "")
        data = str((r.metadata or {}).get("/ModDate") or (r.metadata or {}).get("/CreationDate") or "")
    except Exception as e:  # noqa: BLE001  (pypdf zgłasza wiele rodzajów błędów)
        raise Niedostepne("tego PDF-a nie da się przeczytać (uszkodzony albo na hasło)") from e
    if len("".join(strony).strip()) < 5:
        if not (strony := _ze_skanu(plik, len(r.pages), koniec)):
            raise Niedostepne("ten PDF to skan bez tekstu: obejrzyj go jako obraz i porównaj sam")
        uwaga = "tekst odczytany ze skanu, w liczbach może być błąd odczytu" + (
            f"; przeczytane strony 1–{len(strony)} z {len(r.pages)}" if len(strony) < len(r.pages) else ""
        )
    else:
        with _na_dysku(plik) as p:
            z_programu = tresc_pdf.strony_obrazu(p, dict(enumerate(strony, 1)))[1]
        if z_programu:
            uwaga += ("; " if uwaga else "") + (
                f"strony {tresc_pdf.zakresy(z_programu)} to skan z tekstem z programu skanera, w liczbach może być błąd "
                "odczytu"
            )
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})", data)
    return Zrodlo("\n".join(strony), "-".join(m.groups()) if m else "", uwaga=uwaga)


def _z_pliku(nazwa: str, katalogi: list[Path], koniec: float) -> Zrodlo:
    try:
        p = pl.znajdz(nazwa, katalogi)
        if p.suffix.lower() == ".pdf":
            return _pdf(p, koniec)
        tekst = pl.czytaj(p)
    except BladPamieci as e:
        raise Niedostepne(str(e)) from e
    return Zrodlo(tekst, uwaga="plik jest długi i przeczytałem tylko początek" if "(…ucięte" in tekst else "")


# --- porównanie -------------------------------------------------------------------------------------------------------
_ZNAKI = str.maketrans({**dict.fromkeys("„”“‟«»‘’‚`´", '"'), "'": '"', **dict.fromkeys("‐‑‒–—−", "-"), "\u00ad": None})
_SLOWO = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
_LICZBA = re.compile(r"(?<![\w.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)*")
_OPUSZCZONE = re.compile(r"\s*(?:\[\s*)?(?:…|\.{3})(?:\s*\])?\s*")


_PRZYPIS = re.compile(r"\[(?:przypis |note )?\d{1,3}\]", re.I)  # „1 863 056[2]” w encyklopediach
_PRZENIESIENIE = re.compile(r"(?<=[^\W\d_])[-‐\u00ad][ \t]*\r?\n\s*(?=[^\W\d_])")


def _norm(t: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", t).translate(_ZNAKI).casefold().split())


def _wersje(tekst: str) -> Iterator[str]:
    """Tekst źródła do szukania cytatu. Słowo przeniesione do nowej linii („zatrud-/nienie”) sklejamy, raz bez kreski,
    raz z nią („polsko-/niemiecki”)."""
    tekst = _PRZYPIS.sub("", tekst)
    yield _norm(tekst)
    if _PRZENIESIENIE.search(tekst):
        yield _norm(_PRZENIESIENIE.sub("", tekst))
        yield _norm(_PRZENIESIENIE.sub("-", tekst))


def _wzor(kawalek: str) -> re.Pattern[str]:
    """Kawałek cytatu jako całe słowa i całe liczby: „5 mln zł” to nie „15 mln zł”, a „kosztuje 12” to nie „12,50”
    ani „12 000”."""
    przed = po = ""
    if m := re.match(r"\d+", kawalek):
        przed = r"(?<!\d)(?<!\d[.,])"
        if len(m[0]) == 3:  # „234 zł” w „1 234 zł”
            przed += r"(?<!\D\d )(?<!\D\d\d )(?<!\D\d\d\d )"
    elif kawalek[0].isalpha():
        przed = r"(?<![^\W\d_])"
    if m := re.search(r"\d+$", kawalek):
        po = r"(?![.,]?\d)" + (r"(?! \d{3}(?!\d))" if len(m[0]) <= 3 else "")
    elif kawalek[-1].isalpha():
        po = r"(?![^\W\d_])"
    return re.compile(przed + re.escape(kawalek) + po)


def _jest(kawalki: list[re.Pattern[str]], tekst: str) -> bool:
    """„początek […] koniec”: kawałki muszą iść po kolei."""
    od = 0
    for w in kawalki:
        if not (m := w.search(tekst, od)):
            return False
        od = m.end()
    return True


def liczby(t: str) -> set[str]:
    """Liczby z tekstu w jednym zapisie: „1 234,50”, „1234.5” i „1.234,50” to ta sama liczba."""
    wynik = set()
    for m in _LICZBA.findall(unicodedata.normalize("NFKC", t)):
        s = re.sub(r"\s", "", m)
        ostatni = max(s.rfind(","), s.rfind("."))
        if ostatni >= 0:
            calosc, reszta = re.sub(r"[.,]", "", s[:ostatni]), s[ostatni + 1 :]
            grupy = re.fullmatch(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*", s)
            # „1.234” i „1,234” bywa tysiącem albo ułamkiem; przy kilku grupach to na pewno tysiące.
            tysiace = grupy and (s.count(".") + s.count(",") > 1)
            s = calosc + reszta if tysiace else f"{calosc}.{reszta}".rstrip("0").rstrip(".")
        wynik.add(s.lstrip("0") or "0")
    return wynik


def _najblizszy(cytat: str, tekst: str) -> tuple[float, str]:
    """Fragment tekstu najbardziej podobny do cytatu i to, jak bardzo (0–1). Okno słów, więc szybkie także na długich."""
    szukane = [s.casefold() for s in _SLOWO.findall(cytat)]
    slowa = [(m.start(), m.end(), m.group().casefold()) for m in _SLOWO.finditer(tekst)]
    if not szukane or not slowa:
        return 0.0, ""
    n, chce = min(len(szukane), len(slowa)), Counter(szukane)
    okno: Counter[str] = Counter()
    trafione, najlepsze, gdzie = 0, -1, 0
    for i, (_, _, s) in enumerate(slowa):
        okno[s] += 1
        trafione += okno[s] <= chce[s]
        if i >= n:
            stare = slowa[i - n][2]
            trafione -= okno[stare] <= chce[stare]
            okno[stare] -= 1
        if trafione > najlepsze:
            najlepsze, gdzie = trafione, max(0, i - n + 1)
    a, b = slowa[gdzie][0], slowa[min(gdzie + n, len(slowa)) - 1][1]
    fragment = tekst[a:b]
    podobne = SequenceMatcher(None, szukane, [s for _, _, s in slowa[gdzie : gdzie + n]], autojunk=False).ratio()
    return podobne, " ".join(tekst[max(0, a - 30) : b + 60].split()) if fragment else ""


def porownaj(cytat: str, z: Zrodlo) -> tuple[str, str]:
    """(stan, szczegół) dla jednego cytatu."""
    kawalki = [_norm(k).strip('" .,;:') for k in _OPUSZCZONE.split(_PRZYPIS.sub("", cytat))]
    wzory = [_wzor(k) for k in kawalki if k]
    if wzory and any(_jest(wzory, t) for t in _wersje(z.tekst)):
        return "potwierdzone", ""
    podobne, fragment = _najblizszy(cytat, z.tekst)
    if podobne >= PODOBNE:
        obce = sorted(liczby(cytat) - liczby(fragment))
        opis = f"w źródle jest: „{fragment}”"
        return "inne", opis + (f". Liczb z cytatu tam nie ma: {', '.join(obce)}" if obce else "")
    if z.adres and len(z.tekst) < MALO_TEKSTU:
        return "niedostepne", f"strona pokazuje treść dopiero w przeglądarce; {W_PRZEGLADARCE}"
    return "brak", f"{z.uwaga}, dalej nie sprawdzałem" if z.uwaga else ""


_DRUGI_CZLON = frozenset({"com", "co", "org", "net", "gov", "edu", "ac", "info", "biz", "waw", "gmina"})


def domena(adres: str) -> str:
    """Strona, do której należy adres: „https://www.stat.gov.pl/x” → „stat.gov.pl”. Plik: jego nazwa."""
    host = urlsplit(adres).hostname if "://" in adres else None
    if not host:
        return adres.strip()
    czlony = host.removeprefix("www.").split(".")
    ile = 3 if len(czlony) > 2 and len(czlony[-1]) == 2 and czlony[-2] in _DRUGI_CZLON else 2
    return ".".join(czlony[-ile:])


def wlaczone() -> bool:
    """Kamil czyta internet tylko na komputerze człowieka (tak jak wyszukiwanie w wykonawcy)."""
    return ustawienia().tryb_dostawcow == "client_runtime"


# --- narzędzie --------------------------------------------------------------------------------------------------------
def _pozycje(lista: object) -> list[Twierdzenie]:
    if not isinstance(lista, list) or not lista:
        raise BladPamieci("twierdzenia: lista obiektów {twierdzenie, adres, cytat}")
    if len(lista) > MAX_TWIERDZEN:
        raise BladPamieci(
            f"naraz sprawdzam {MAX_TWIERDZEN} twierdzeń, a jest {len(lista)}: podziel je na dwa wywołania"
        )
    wynik = []
    for i, t in enumerate(lista, 1):
        pola = {
            k: str((t.get(k) if isinstance(t, dict) else "") or "").strip() for k in ("twierdzenie", "adres", "cytat")
        }
        if brak := [k for k, v in pola.items() if not v]:
            raise BladPamieci(f"twierdzenie {i}: brakuje {', '.join(brak)}")
        if len(_SLOWO.findall(pola["cytat"])) < 2:
            raise BladPamieci(
                f"twierdzenie {i}: cytat to co najmniej kilka słów przepisanych ze źródła, nie sama liczba"
            )
        wynik.append(Twierdzenie(i, **pola, pytanie=str(t.get("pytanie") or "").strip()))
    return wynik


def sprawdz(lista: object, katalogi: list[Path]) -> str:
    poz = _pozycje(lista)
    koniec = time.monotonic() + CALOSC_S
    adresy = list(dict.fromkeys(t.adres for t in poz))

    def otworz(adres: str) -> Zrodlo:
        if time.monotonic() > koniec:
            raise Niedostepne("zabrakło czasu; sprawdź to osobnym wywołaniem")
        return pobierz(adres, koniec) if "://" in adres else _z_pliku(adres, katalogi, koniec)

    pula = ThreadPoolExecutor(NARAZ, thread_name_prefix="zrodla")
    try:
        prace = {a: pula.submit(otworz, a) for a in adresy}
        wait(prace.values(), timeout=CALOSC_S + 5)
        for t in poz:
            f = prace[t.adres]
            try:
                if not f.done():
                    raise Niedostepne("zabrakło czasu; sprawdź to osobnym wywołaniem")
                t.zrodlo = f.result()
                t.stan, t.szczegol = porownaj(t.cytat, t.zrodlo)
            except Niedostepne as e:
                t.stan, t.szczegol = "niedostepne", str(e)
            except Exception:
                log.exception("sprawdzanie źródła")
                t.stan, t.szczegol = "niedostepne", W_PRZEGLADARCE
    finally:
        pula.shutdown(wait=False, cancel_futures=True)
    return _raport(poz)


NAZWY = {
    "potwierdzone": "POTWIERDZONE",
    "inne": "INNA TREŚĆ",
    "brak": "NIE MA W ŹRÓDLE",
    "niedostepne": "NIE SPRAWDZONE",
}


def _raport(poz: list[Twierdzenie]) -> str:
    ile = Counter(t.stan for t in poz)
    wiersze = ["Sprawdzone cytaty: " + ", ".join(f"{NAZWY[s].lower()} {ile[s]}" for s in NAZWY if ile[s]) + "."]
    for t in poz:
        data = f", data: {t.zrodlo.data}" if t.zrodlo and t.zrodlo.data else ""
        w = f"{t.nr}. {NAZWY[t.stan]} ({domena(t.adres)}{data}): {t.twierdzenie}"
        if t.szczegol:
            w += f"\n   {t.szczegol}"
        if t.stan == "potwierdzone" and (obce := sorted(liczby(t.twierdzenie) - liczby(t.cytat))):
            w += f"\n   Cytat jest w źródle, ale nie ma w nim liczb z twierdzenia: {', '.join(obce)}. Policzone czy pomylone?"
        wiersze.append(w)
    wiersze += _zestawienie(poz)
    if ile["potwierdzone"] < len(poz):
        wiersze.append(
            "Dalej: inną treść popraw według źródła, do brakującej znajdź źródło, które to mówi, a czego nie da się "
            "potwierdzić, oddaj z dopiskiem, że niepotwierdzone, albo pomiń."
        )
    return "\n".join(wiersze)


def _zestawienie(poz: list[Twierdzenie]) -> list[str]:
    """Twierdzenia o tym samym: ile niezależnych stron i czy liczby się zgadzają."""
    grupy: dict[str, list[Twierdzenie]] = {}
    for t in poz:
        if t.pytanie:
            grupy.setdefault(_norm(t.pytanie), []).append(t)
    wynik = []
    for g in grupy.values():
        pewne = [t for t in g if t.stan == "potwierdzone"]
        strony = sorted({domena(t.zrodlo.adres if t.zrodlo and t.zrodlo.adres else t.adres) for t in pewne})
        w = f"„{g[0].pytanie}”: potwierdza {len(strony)} niezależnych źródeł" + (
            f" ({', '.join(strony)})" if strony else ""
        )
        if len(strony) > 1 and len({_norm(t.cytat) for t in pewne}) == 1:
            w += "; wszędzie ten sam tekst, więc to może być jeden przedruk"
        zestawy = {t.nr: liczby(t.twierdzenie) for t in pewne if liczby(t.twierdzenie)}
        # Rok albo zakres podany tylko w jednym zdaniu to nie sprzeczność: każde musi mieć liczbę, której nie ma drugie.
        if any(a - b and b - a for a in zestawy.values() for b in zestawy.values()):
            rozne = "; ".join(f"{t.nr}: {t.twierdzenie} ({domena(t.adres)})" for t in pewne if t.nr in zestawy)
            w += f". ŹRÓDŁA PODAJĄ RÓŻNE LICZBY: {rozne}. Sprawdź, czy mówią o tym samym okresie i zakresie, i napisz o różnicy"
        wynik.append(w + ".")
    return ["Zestawienie:", *wynik] if wynik else []


def z_argumentow(p, a: dict) -> str:  # noqa: ANN001  (Praca; import w drugą stronę)
    lista = a.get("twierdzenia")
    if isinstance(lista, str):
        try:
            lista = json.loads(lista)
        except ValueError as e:
            raise BladPamieci("twierdzenia: lista obiektów {twierdzenie, adres, cytat}") from e
    return sprawdz(lista, p.katalogi())
