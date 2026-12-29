"""Usługa z kluczem w programie Kamila: program zna tylko adres na tym komputerze, a klucz dokłada pośrednik.

Kamil uruchamia program i podaje, z których podłączonych aplikacji ma korzystać (`uslugi: ["sklep"]`). Program dostaje
w zmiennej `SKLEP_ADRES` adres `http://127.0.0.1:PORT/<losowy znak>/sklep` (a w `SKLEP_ADRES_USLUGI` prawdziwy, do
zamiany w adresach następnych stron). Zapytanie pod ten adres odbiera pośrednik
internetu tego uruchomienia (`komputer_siec.Posrednik`), składa z niego nowe pod zapisany adres usługi, dokłada klucz
i oddaje odpowiedź. Klucz nie wchodzi do piaskownicy: nie ma go w kodzie, zmiennych, plikach, dzienniku ani w wyniku.

Zasady:
- tylko odczyt: GET, HEAD i rozpoznane wyszukiwanie. O tym, co jest odczytem, decyduje całe zapytanie, nie sama metoda.
  Zmiany, usunięcia i płatności idą narzędziem aplikacji, z jego zgodami,
- jeden host i początek ścieżki; logowanie, ciasteczka i `Host` od programu nie idą dalej, przekierowań nie wykonujemy,
- klucz odesłany przez usługę zamazujemy w treści i nagłówkach, także zakodowany i przecięty granicą porcji,
- dostęp sprawdzamy przy każdym zapytaniu, więc odłączenie aplikacji zatrzymuje też program, który już działa,
- adres przestaje działać razem z programem.
"""

from __future__ import annotations

import base64
import http.client
import json
import logging
import re
import secrets
import socket
import ssl
import threading
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from openkamil import komputer, komputer_siec, komputer_windows
from openkamil.aplikacje import narzedzia_aplikacji, rdzen, rest, skutki, wylaczanie
from openkamil.aplikacje.katalog import BRAK, KLUCZ
from openkamil.wiedza import mcp
from openkamil.wiedza.mcp import BladWiedzy

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

# Opis parametru narzędzi kod_uruchom i powloka_uruchom.
OPIS = (
    'podłączone aplikacje z kluczem do API, z których program czyta, np. ["sklep"] (id z aplikacje_lista). Program '
    "łączy się pod adresem ze zmiennej SKLEP_ADRES + ścieżka z dokumentacji, bez klucza: dokłada się sam. Tylko "
    "odczyt. W adresie następnej strony z odpowiedzi zamień początek SKLEP_ADRES_USLUGI na SKLEP_ADRES"
)
MAX_USLUG = 5
MAX_ZAPYTAN = 2000  # na jedno uruchomienie, razem
MAX_TRESCI = 1024 * 1024  # warunki wyszukiwania albo zapytanie GraphQL
MIN_KLUCZA = 6  # krótszego nie da się zamazać bez psucia zwykłych danych
PORCJA = 64 * 1024
UKRYTY = b"[klucz]"

_POLA_GRAPHQL = frozenset({"query", "variables", "operationName"})
_KUPUJE = frozenset("buy donate withdraw checkout purchase topup".split())
# Nagłówki, które ustala pośrednik albo które dotyczą samego połączenia. Od programu nie idą dalej.
_POLACZENIE = frozenset(
    "host connection keepalive te trailer upgrade expect via forwarded origin referer contentlength contenttype "
    "transferencoding acceptencoding useragent date".split()
)
_LOGOWANIE = re.compile(r"auth|cookie|token|secret|apikey|session|signature|^proxy|^xforwarded|^xrealip")
_INNY_ADRES = frozenset({"xoriginalurl", "xrewriteurl"})
# Nagłówki odpowiedzi, które opisują połączenie z usługą, a nie dane.
_NIE_ODDAJEMY = frozenset(
    "connection keep-alive proxy-authenticate proxy-authorization te trailer transfer-encoding upgrade content-length "
    "content-encoding set-cookie set-cookie2 strict-transport-security alt-svc".split()
)


class Nie(Exception):
    """Zapytanie programu, którego nie wysyłamy albo na które nie ma odpowiedzi. `powod` trafia też do wyniku Kamila:
    to nasze stałe zdanie, bez treści od programu i od usługi."""

    def __init__(self, powod: str, kod: int = 403):
        super().__init__(powod)
        self.powod, self.kod = powod, kod


@dataclass
class Usluga:
    id: str
    nazwa: str
    adres: str
    dostep: Callable[[], tuple[str, dict[str, str] | None]]  # (zapisany adres, klucz), sprawdzane od nowa co zapytanie
    zapytania: int = 0
    powody: dict[str, int] = field(default_factory=dict)

    @property
    def zmienna(self) -> str:
        czysta = re.sub(r"[^A-Z0-9]+", "_", self.id.upper()).strip("_") or "USLUGA"
        return f"USLUGA_{czysta}" if czysta[0].isdigit() else czysta


# --- co program ma dostać ---------------------------------------------------------------------------------------------
def nowy_klucz(id_: str) -> str:
    """Co ma zrobić Kamil, gdy klucza brak albo usługa go odrzuciła."""
    from openkamil import narzedzia

    if any(n.nazwa == "formularz_zadaj" for n in narzedzia.NARZEDZIA):
        return f'poproś właściciela o nowy przez formularz_zadaj (pole „tajne” z aplikacja: "{id_}")'
    return "właściciel wpisuje nowy w OpenKamil → Ustawienia → Aplikacje i poczta"


def znajdz(p: Praca, nazwa: str) -> dict:
    """Podłączona aplikacja, której ta osoba może używać do odczytu. Te same zasady co przy narzędziach aplikacji."""
    r = narzedzia_aplikacji._znajdz(nazwa, p)
    nazwa = str(r.get("nazwa") or r["id"])
    if r.get("rodzaj") != rdzen.API or r.get("logowanie") not in (KLUCZ, BRAK):
        raise BladWiedzy(
            f"{nazwa} ma własne narzędzia, a nie zwykłe API z kluczem, więc w programie nie zadziała. Pobierz dane jej "
            f"narzędziami ({r['id']}{narzedzia_aplikacji.SEP}…, narzedzia_szukaj), a program niech je przeliczy."
        )
    if r.get("wylaczona"):
        raise BladWiedzy(f"{nazwa} jest teraz wyłączona. {wylaczanie.JAK_WLACZYC}")
    if r.get("logowanie") == KLUCZ and not rdzen.gotowa(r):
        raise BladWiedzy(f"{nazwa} czeka na klucz: {nowy_klucz(r['id'])}.")
    if not narzedzia_aplikacji.moze_czytac(r, p):
        raise BladWiedzy(f"{nazwa} jest dostępna tylko dla osoby, która ją podłączyła.")
    return r


def przygotuj(p: Praca, nazwy: object) -> Uslugi | None:
    """Usługi do jednego uruchomienia programu albo None, gdy Kamil żadnej nie podał."""
    if not nazwy:
        return None
    lista = [nazwy] if isinstance(nazwy, str) else nazwy
    if not isinstance(lista, list) or not all(isinstance(x, str) and x.strip() for x in lista):
        raise BladWiedzy('uslugi: lista id podłączonych aplikacji, np. ["sklep"] (aplikacje_lista)')
    wybrane = {r["id"]: r for r in (znajdz(p, x) for x in lista)}
    if len(wybrane) > MAX_USLUG:
        raise BladWiedzy(f"W jednym programie może być najwyżej {MAX_USLUG} usług.")
    if not komputer.internet():
        raise BladWiedzy("Internet dla programów jest wyłączony, więc usługi w programie nie zadziałają.")

    def dostep(id_: str) -> Callable[[], tuple[str, dict[str, str] | None]]:
        def teraz() -> tuple[str, dict[str, str] | None]:
            r = znajdz(p, id_)
            if r["id"] != id_:
                raise BladWiedzy("Tej aplikacji już nie ma na liście.")
            klucz = rdzen._dostep(id_)
            if znajdz(p, id_)["adres"] != r["adres"]:  # klucz nowej aplikacji nie może pójść pod stary adres
                raise BladWiedzy("Adres tej aplikacji właśnie się zmienił.")
            return r["adres"], klucz if isinstance(klucz, dict) else None

        return teraz

    u = Uslugi([Usluga(id_, str(r.get("nazwa") or id_), r["adres"], dostep(id_)) for id_, r in wybrane.items()])
    for x in u.uslugi.values():
        _, klucz = x.dostep()
        sekrety(klucz)
    return u


def zrodla(p: Praca, nazwy: object) -> set[str]:
    """Id aplikacji, z których program weźmie dane (pochodzenie.py): dane z usługi to dalej dane z tej aplikacji."""
    wynik = set()
    for x in [nazwy] if isinstance(nazwy, str) else nazwy if isinstance(nazwy, list) else []:
        try:
            wynik.add(narzedzia_aplikacji._znajdz(str(x), p)["id"].casefold())
        except BladWiedzy:
            wynik.add(str(x).strip().casefold())
    return wynik


# --- zamazywanie klucza -----------------------------------------------------------------------------------------------
def sekrety(dostep: dict[str, str] | None) -> set[str]:
    """Postaci klucza, których program nie może zobaczyć (bez słowa „Bearer” przed nim; z „Basic” także samo hasło)."""
    wynik: set[str] = set()
    for v in (dostep or {}).values():
        przed, _, reszta = v.partition(" ")
        czesci = {reszta.strip() or przed}
        if przed.casefold() not in ("bearer", "token", "basic"):
            czesci.add(v)  # sam klucz ze spacją albo przedrostek, którego nie znamy
        czesci |= set(re.findall(r'(?:^|[\s,;])[A-Za-z_-]+="?([^",;\s]{6,})', reszta))  # Token token="…"
        if przed.casefold() == "basic" and reszta:
            try:
                para = base64.b64decode(reszta, validate=True).decode()
            except ValueError:
                para = ""
            login, _, haslo = para.partition(":")
            if para:
                czesci |= {para, haslo or login}
        if any(len(x) < MIN_KLUCZA for x in czesci):
            raise BladWiedzy(
                "Klucz tej usługi jest za krótki, żeby pewnie ukryć go przed programem. Pobierz dane narzędziem tej "
                "aplikacji (pobierz), a program niech je przeliczy."
            )
        wynik |= czesci
    return wynik


def _znak(c: str) -> str:
    n = ord(c)
    postaci = [re.escape(c), rf"%(?:25){{0,2}}{n:02x}", rf"\\u00{n:02x}", rf"&#(?:0{{0,2}}{n}|x0{{0,2}}{n:x});"]
    postaci += {"/": [r"\\/"], "&": ["&amp;"], '"': [r"\\\"", "&quot;"], "\\": [r"\\\\"], " ": [r"\+"]}.get(c, [])
    postaci += {"<": ["&lt;"], ">": ["&gt;"], "'": ["&apos;"]}.get(c, [])
    return f"(?:{'|'.join(postaci)})"


def _base64(s: bytes) -> Iterator[str]:
    """Środek zapisu base64, który zależy tylko od klucza, dla każdego z trzech położeń klucza w dłuższym tekście."""
    for przed in range(3):
        zapis = base64.b64encode(b"\0" * przed + s).decode()
        srodek = zapis[(przed * 8 + 5) // 6 : (przed + len(s)) * 8 // 6]
        yield from {srodek, srodek.replace("+", "-").replace("/", "_")}


class Zamazywacz:
    """Zamazuje klucz w strumieniu. Trzyma tyle końcówki, ile może zająć najdłuższy zapis klucza, więc klucz przecięty
    granicą dwóch porcji też znajdzie."""

    def __init__(self, tajne: Iterable[str]):
        tajne = sorted(tajne, key=len, reverse=True)
        wzory: list[str] = []
        self._dlugosc = 1
        for s in tajne:
            wzory.append("(?i:" + "".join(_znak(c) for c in s) + ")")
            wzory.append(f"(?i:{s.encode().hex()})")
            wzory += [re.escape(b) for b in _base64(s.encode()) if len(b) >= MIN_KLUCZA]
            self._dlugosc = max(self._dlugosc, 9 * len(s))
        self._wzor = re.compile("|".join(wzory).encode()) if wzory else None
        self._reszta = b""

    def porcja(self, dane: bytes) -> bytes:
        if self._wzor is None:
            return dane
        dane = self._reszta + dane
        granica = max(0, len(dane) - self._dlugosc + 1)  # zapis klucza zaczęty wcześniej jest tu już w całości
        wynik, pozycja = [], 0
        for m in self._wzor.finditer(dane):
            if m.start() >= granica:
                break
            wynik += [dane[pozycja : m.start()], UKRYTY]
            pozycja = m.end()
        wynik.append(dane[pozycja:granica])
        self._reszta = dane[max(pozycja, granica) :]
        return b"".join(wynik)

    def koniec(self) -> bytes:
        dane, self._reszta = self._reszta, b""
        return self.calosc(dane)

    def calosc(self, dane: bytes) -> bytes:
        return self._wzor.sub(UKRYTY, dane) if self._wzor is not None else dane


# --- zapytanie programu -----------------------------------------------------------------------------------------------
ZMIANA = "program może tę usługę tylko czytać; zmianę, usunięcie i płatność zrób narzędziem tej aplikacji"


def _adres(baza: str, sciezka: str, klucz: dict[str, str] | None) -> str:
    """Pełny adres w usłudze. Zawsze pod zapisanym adresem, także po rozwinięciu znaków zapisanych jako %XX."""
    droga, _, pytanie = sciezka.partition("?")
    rozwiniete = droga
    for _ in range(2):  # tyle samo co skutki._sciezka; ścieżki zakodowanej głębiej nie da się ocenić
        rozwiniete = unquote(rozwiniete)
    odcinki = [o.split(";", 1)[0].strip() for o in re.split(r"[/\\]", rozwiniete)]
    if (
        not sciezka.isascii()
        or re.search(r"[\x00-\x20\x7f#]", sciezka)
        or re.search(r"[\x00-\x1f\x7f]", rozwiniete)
        or "://" in droga
        or re.search(r"%[0-9a-fA-F]{2}", rozwiniete)
        or any(o in (".", "..") for o in odcinki)
    ):
        raise Nie("niedozwolona ścieżka: podaj ją po adresie usługi, bez „..”, a znaki specjalne zapisz jako %XX", 400)
    try:
        adres = rest.pelny_adres(baza, droga)
    except BladWiedzy as e:
        raise Nie(str(e), 400) from None
    w_adresie = {k[1:].casefold() for k in klucz or {} if k.startswith("?")}
    pary = [x for x in pytanie.split("&") if x and unquote(x.split("=", 1)[0]).casefold() not in w_adresie]
    return adres + (("&" if urlsplit(adres).query else "?") + "&".join(pary) if pary else "")


def _bez_powtorzen(pary: list[tuple[str, object]]) -> dict:
    d = dict(pary)
    if len(d) != len(pary):  # serwer mógłby wziąć inne z dwóch pól o tej samej nazwie niż my
        raise ValueError("powtórzone pole")
    return d


def _tresc_odczytu(adres: str, tresc: bytes, typ: str) -> bytes:
    """Treść POST, który na pewno tylko czyta, złożona od nowa z tego, co sprawdziliśmy. Wszystko inne to zmiana."""
    nie = Nie(ZMIANA)
    if typ.split(";")[0].strip().casefold() not in ("application/json", ""):
        raise nie
    try:
        d = json.loads(tresc.decode(), object_pairs_hook=_bez_powtorzen)
    except (ValueError, RecursionError):
        raise nie from None
    if not isinstance(d, dict) or not rest._tylko_czyta(adres, d):
        raise nie
    if skutki.graphql(adres):
        if set(d) - _POLA_GRAPHQL:  # np. samo id zapisanej mutacji
            raise nie
    else:
        pola = skutki._pola(d)
        if any(skutki.podmienia_metode(k) for k, _ in pola):
            raise nie
        if any(set(skutki.kolejne_slowa(v)) & skutki.ZMIANA for v in skutki._wartosci_dzialania(pola)):
            raise nie
    return json.dumps(d, ensure_ascii=False).encode()


def _tylko_odczyt(metoda: str, adres: str, tresc: bytes, typ: str) -> bytes | None:
    """Treść do wysłania. Zapytanie, które nie jest na pewno odczytem, kończy się odmową."""
    u = urlsplit(adres)
    pola = [k for k, _ in parse_qsl(u.query.replace(";", "&"), keep_blank_values=True)]
    if (
        any(skutki.podmienia_metode(k) for k in pola)
        or skutki.graphql_w_adresie(adres)
        or skutki.dzialanie_w_adresie(adres)
        or any(set(skutki.kolejne_slowa(o)) & _KUPUJE for o in skutki._sciezka(adres).split("/"))
    ):
        raise Nie(ZMIANA)
    if metoda == "POST":
        return _tresc_odczytu(adres, tresc, typ)
    if metoda not in ("GET", "HEAD") or tresc:
        raise Nie(ZMIANA)
    return None


def _naglowki(linie: list[bytes], klucz: dict[str, str] | None) -> tuple[dict[str, str], str]:
    """(nagłówki do usługi, typ treści). Logowanie wpisane przez program, np. na niby przez bibliotekę, odpada."""
    zajete = {re.sub(r"[^a-z0-9]", "", k.casefold()) for k in klucz or {}}
    wynik, typ = {}, ""
    for linia in linie:
        if not linia:
            continue
        nazwa, _, wartosc = linia.decode("latin-1").partition(":")
        wartosc = wartosc.strip()
        zwarta = re.sub(r"[^a-z0-9]", "", nazwa.casefold())
        if skutki.podmienia_metode(nazwa, naglowek=True) or zwarta in _INNY_ADRES:
            raise Nie(ZMIANA)
        if zwarta == "contenttype":
            typ = wartosc
        if zwarta in _POLACZENIE or zwarta in zajete or _LOGOWANIE.search(zwarta):
            continue
        if re.fullmatch(r"[A-Za-z0-9-]{1,64}", nazwa) and re.fullmatch(r"[\x20-\x7e]{0,1000}", wartosc):
            wynik[nazwa.casefold()] = wartosc
    return wynik, typ


def _tresc_zapytania(klient: socket.socket, linie: list[bytes], reszta: bytes) -> bytes:
    pola = [(n.strip().lower(), w.strip()) for n, _, w in (x.partition(b":") for x in linie if x)]
    dlugosci = [w for n, w in pola if n == b"content-length"]
    if any(n == b"transfer-encoding" for n, _ in pola):
        raise Nie("wyślij treść ze znaną długością (Content-Length)", 411)
    if len(dlugosci) > 1 or not all(d.isdigit() for d in dlugosci):
        raise Nie("niepoprawne nagłówki zapytania", 400)
    ile = int(dlugosci[0]) if dlugosci else 0
    if ile > MAX_TRESCI:
        raise Nie("za duża treść zapytania (do 1 MB)", 413)
    if ile and any(n == b"expect" for n, _ in pola):
        klient.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
    while len(reszta) < ile:
        if not (kawalek := klient.recv(PORCJA)):
            raise ValueError("połączenie zamknięte przed końcem treści")
        reszta += kawalek
    return reszta[:ile]


# --- usługi jednego uruchomienia --------------------------------------------------------------------------------------
class Uslugi:
    def __init__(self, uslugi: list[Usluga]):
        self.uslugi = {u.id: u for u in uslugi}
        if len({u.zmienna for u in uslugi}) != len(uslugi):
            raise BladWiedzy("Dwie z tych usług miałyby w programie tę samą nazwę: podaj je w osobnych uruchomieniach.")
        self._znak = secrets.token_urlsafe(24)
        self._port = 0
        self._wyslane = 0
        self._blokada = threading.Lock()

    def zmienne(self, port: int) -> dict[str, str]:
        """Zmienne środowiska programu. `port` widziany z piaskownicy (na Linuksie inny niż port pośrednika)."""
        self._port = port
        wynik = {}
        for u in self.uslugi.values():
            wynik |= {f"{u.zmienna}_ADRES": self._lokalny(u), f"{u.zmienna}_ADRES_USLUGI": u.adres}
        return wynik

    def _lokalny(self, u: Usluga) -> str:
        return f"http://127.0.0.1:{self._port}/{self._znak}/{u.id}"

    def trasa(self, adres: str) -> tuple[Usluga, str] | None:
        """(usługa, ścieżka z parametrami) dla adresu z naszym losowym znakiem; dla każdego innego None."""
        if not adres.startswith("/"):
            u = urlsplit(adres)
            if u.scheme.lower() != "http" or u.hostname not in ("127.0.0.1", "localhost"):
                return None
            adres = u.path + (f"?{u.query}" if u.query else "")
        droga, pytajnik, pytanie = adres.partition("?")
        czesci = droga.split("/", 3)
        if len(czesci) < 3 or not secrets.compare_digest(czesci[1].encode(), self._znak.encode()):
            return None
        usluga = self.uslugi.get(czesci[2])
        return None if usluga is None else (usluga, "/" + "".join(czesci[3:]) + pytajnik + pytanie)

    def obsluz(
        self,
        p: komputer_siec.Posrednik,
        klient: socket.socket,
        trasa: tuple[Usluga, str],
        metoda: str,
        wersja: str,
        linie: list[bytes],
        reszta: bytes,
    ) -> None:
        """Jedno zapytanie programu: od sprawdzenia do ostatniego bajtu odpowiedzi."""
        u, sciezka = trasa
        kod, zaczete, cel = 0, [False], []
        try:
            with self._blokada:
                self._wyslane += 1
                if self._wyslane > MAX_ZAPYTAN:
                    raise Nie(f"limit {MAX_ZAPYTAN} zapytań w jednym uruchomieniu; resztę pobierz w następnym")
            try:
                baza, klucz = u.dostep()
                tajne = sekrety(klucz)
            except BladWiedzy as e:
                log.info("usługa %s bez dostępu: %s", u.id, e)
                raise Nie(
                    "dostęp do tej usługi skończył się: aplikację odłączono, wyłączono albo zmieniono jej klucz"
                ) from None
            kod = self._wyslij(
                p, klient, u, metoda.upper(), sciezka, wersja, linie, reszta, baza, klucz, tajne, zaczete, cel
            )
        except Nie as e:
            kod = e.kod
            self._zapamietaj(u, e.powod)
            if not zaczete[0]:
                p._odpowiedz(klient, e.kod, f"{u.nazwa}: {e.powod}.")
        except (komputer_siec.Odmowa, BladWiedzy, OSError, ValueError, http.client.HTTPException, zlib.error) as e:
            # Bez treści błędu: mógłby cytować to, co przysłała usługa.
            log.info("usługa %s: %s", u.id, type(e).__name__)
            powod = "połączenie z usługą nie powiodło się albo urwało się w połowie"
            kod = 502
            self._zapamietaj(u, powod)
            if not zaczete[0]:
                p._odpowiedz(klient, 502, f"{u.nazwa}: {powod}.")
        finally:
            for s in cel:
                try:
                    s.close()
                except OSError:
                    pass
                p._zapomnij(s)
            log.info("usługa %s: %s %s -> %s", u.id, metoda[:10], sciezka.split("?")[0][:300], kod)

    def _zapamietaj(self, u: Usluga, powod: str) -> None:
        with self._blokada:
            u.powody[powod] = u.powody.get(powod, 0) + 1

    def _polacz(self, p: komputer_siec.Posrednik, adres: str, cel: list[socket.socket]) -> socket.socket:
        a = urlsplit(adres)
        host, port = a.hostname or "", a.port or 443
        if mcp.LOKALNE_HTTP and a.scheme == "http" and host == "127.0.0.1":  # tylko testy, jak w wiedza/mcp.py
            cel.append(s := p._otwarte_gniazdo(socket.create_connection((host, port), komputer_siec.LACZENIE_S)))
            return s
        if a.scheme != "https":
            raise Nie("z kluczem łączymy się tylko przez https")
        s, firma = p._polacz(host, port, "https")
        cel.append(s)
        if firma is not None:
            p._tunel(s, firma, host, port)
        szyfrowane = ssl.create_default_context().wrap_socket(s, server_hostname=host)
        cel.append(szyfrowane)
        return p._otwarte_gniazdo(szyfrowane, zamiast=s)

    def _wyslij(
        self,
        p: komputer_siec.Posrednik,
        klient: socket.socket,
        u: Usluga,
        metoda: str,
        sciezka: str,
        wersja: str,
        linie: list[bytes],
        reszta: bytes,
        baza: str,
        klucz: dict[str, str] | None,
        tajne: set[str],
        zaczete: list[bool],
        cel: list[socket.socket],
    ) -> int:
        naglowki, typ = _naglowki(linie, klucz)
        adres = _adres(baza, sciezka, klucz)
        tresc = _tylko_odczyt(metoda, adres, _tresc_zapytania(klient, linie, reszta), typ)
        z_kluczem, dodane = rest._z_kluczem(adres, klucz)
        a = urlsplit(z_kluczem)
        naglowki = {"accept": "application/json"} | naglowki
        naglowki |= {"Host": a.netloc, "User-Agent": mcp.KLIENT, "Accept-Encoding": "identity", "Connection": "close"}
        naglowki |= dodane
        if tresc is not None:
            naglowki["Content-Type"] = "application/json"
        polaczenie = http.client.HTTPConnection(a.hostname or "", a.port or 443)
        polaczenie.sock = p.do_czytania(self._polacz(p, z_kluczem, cel))
        p._licz(len(tresc or b"") + len(z_kluczem))
        polaczenie.request(metoda, (a.path or "/") + (f"?{a.query}" if a.query else ""), tresc, naglowki)
        r = polaczenie.getresponse()
        with r:
            if r.status < 200:
                raise ValueError("nieznana odpowiedź")
            # Przed oddaniem odpowiedzi: program może skończyć zaraz po niej, a Kamil od razu czyta `opis`.
            with self._blokada:
                u.zapytania += 1
            if r.status == 401:
                self._zapamietaj(u, f"usługa nie przyjęła klucza; {nowy_klucz(u.id)}")
            self._oddaj(p, klient, u, r, metoda, wersja, baza, adres, Zamazywacz(tajne), zaczete)
        return r.status

    def _tutaj(self, u: Usluga, baza: str, adres: str, cel: str) -> str:
        """Adres z odpowiedzi: gdy prowadzi do tej samej usługi, zamieniony na ten, który zna program."""
        pelny = urljoin(adres, cel)
        b, x = urlsplit(baza), urlsplit(pelny)
        korzen = b.path.rstrip("/")
        if (x.scheme, x.netloc.lower()) != (b.scheme, b.netloc) or not (x.path + "/").startswith(korzen + "/"):
            return pelny
        reszta = x.path[len(korzen) :] + (f"?{x.query}" if x.query else "")
        if self._port == komputer_windows.PORT:  # prawdziwy port zna tylko program, więc adres jest względem niego
            return urlsplit(self._lokalny(u)).path + reszta
        return self._lokalny(u) + reszta

    def _oddaj(
        self,
        p: komputer_siec.Posrednik,
        klient: socket.socket,
        u: Usluga,
        r: http.client.HTTPResponse,
        metoda: str,
        wersja: str,
        baza: str,
        adres: str,
        zamaz: Zamazywacz,
        zaczete: list[bool],
    ) -> None:
        kompresja = (r.headers.get("Content-Encoding") or "").strip().casefold()
        rozpakuj = None
        if kompresja in ("gzip", "x-gzip", "deflate"):
            rozpakuj = zlib.decompressobj(47)  # gzip albo zlib, rozpozna po nagłówku
        elif kompresja not in ("", "identity"):
            raise Nie("usługa odesłała dane w kompresji, w której nie da się sprawdzić, czy nie ma tam klucza", 502)
        if (r.headers.get("Transfer-Encoding") or "chunked").strip().casefold() != "chunked":
            raise Nie("usługa odesłała dane w nieznanej postaci", 502)
        if re.search(r"utf-?(16|32)|ucs-?[24]|utf-?7", r.headers.get("Content-Type") or "", re.IGNORECASE):
            raise Nie("usługa odesłała tekst w kodowaniu, w którym nie da się sprawdzić, czy nie ma tam klucza", 502)
        pusta = metoda == "HEAD" or r.status in (204, 304)
        porcjami = wersja == "HTTP/1.1" and not pusta
        linie = [f"HTTP/1.1 {r.status} {http.client.responses.get(r.status, 'OK')}"]
        for k, v in r.headers.items():
            if k.casefold() in _NIE_ODDAJEMY or not re.fullmatch(r"[A-Za-z0-9-]{1,100}", k):
                continue
            if k.casefold() in ("location", "content-location"):
                v = self._tutaj(u, baza, adres, v)
            elif k.casefold() == "link":
                v = re.sub(r"<([^>]*)>", lambda m: f"<{self._tutaj(u, baza, adres, m.group(1))}>", v)
            linia = zamaz.calosc(f"{k}: {v}".encode("latin-1", "replace")).decode("latin-1")
            linie.append(re.sub(r"[\r\n\x00]+", " ", linia))
        if metoda == "HEAD" and not kompresja and (r.headers.get("Content-Length") or "").isdigit():
            linie.append(f"Content-Length: {r.headers['Content-Length']}")
        linie += ["Connection: close", *(["Transfer-Encoding: chunked"] if porcjami else []), "", ""]
        zaczete[0] = True
        klient.sendall("\r\n".join(linie).encode("latin-1"))
        if pusta:
            return

        def oddaj(dane: bytes) -> None:
            if dane:
                klient.sendall(b"%x\r\n%b\r\n" % (len(dane), dane) if porcjami else dane)

        while dane := r.read1(PORCJA):
            p._licz(len(dane))
            if rozpakuj is None:
                oddaj(zamaz.porcja(dane))
                continue
            while dane:
                jawne = rozpakuj.decompress(dane, PORCJA)
                dane = rozpakuj.unconsumed_tail
                p._licz(len(jawne))
                oddaj(zamaz.porcja(jawne))
                if not jawne and not dane:
                    break
        if r.length not in (None, 0) or (rozpakuj is not None and not rozpakuj.eof):
            raise ValueError("odpowiedź urwana")  # program zobaczy przerwane połączenie, a nie krótszą całość
        oddaj(zamaz.koniec())
        if porcjami:
            klient.sendall(b"0\r\n\r\n")

    def opis(self) -> str:
        """Dla Kamila, po końcu programu: ile zapytań poszło i czemu któreś nie przeszło. Bez treści od usługi."""
        linie = []
        for u in self.uslugi.values():
            nie = "; ".join(f"{powod}" + (f" ({ile} razy)" if ile > 1 else "") for powod, ile in u.powody.items())
            linie.append(f"Usługa {u.nazwa}: zapytań {u.zapytania}" + (f". Nie przeszło: {nie}." if nie else "."))
        return "\n".join(linie)
