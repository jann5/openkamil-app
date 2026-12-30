"""Internet dla komputera Kamila: pośrednik HTTP(S) na 127.0.0.1, jedyna droga programu z piaskownicy na zewnątrz.

Piaskownica pozwala programowi łączyć się tylko z portem pośrednika (osobny pośrednik i port na każde uruchomienie).
Pośrednik sam zamienia nazwę na adres, sprawdza każdy adres i łączy się z tym, który sprawdził, więc podmiana adresu
między sprawdzeniem a połączeniem (DNS rebinding) nic nie da. Odmawia:
- adresów tego komputera i sieci lokalnych (127.0.0.0/8, 10/8, 172.16/12, 192.168/16, ::1, fc00::/7, fe80::/10),
- metadanych chmury i adresów łącza (169.254.0.0/16, fd00:ec2::254), sieci operatora (100.64/10), multicastu,
  adresów zarezerwowanych i dokumentacyjnych; adres IPv4 schowany w IPv6 (::ffff:…, 64:ff9b::…) sprawdzamy jak IPv4,
- portów innych niż strony WWW (80, 443, 8080, 8443).
Wyjątek: adres `nazwa:port` albo całe urządzenie `nazwa:*`, na które właściciel zgodził się kartą (`dozwolone`, tylko w aplikacji na jego
komputerze), może być w sieci lokalnej, na tym komputerze albo na innym porcie. Zgodę czytamy przy każdym połączeniu,
a po cofnięciu zamykamy też połączenia już otwarte, które bez niej by nie przeszły. Metadanych chmury, adresów łącza,
multicastu i portów samego Kamila (`chronione`) nie odblokuje żadna zgoda.
Gdy choć jeden adres nazwy jest wewnętrzny, odmawia całej nazwy. Limity: jednoczesne połączenia, bajty w sumie, czas
bez ruchu. W firmie z własnym pośrednikiem sieciowym (`siec_firmowa`) sprawdzony adres publiczny idzie dalej przez niego,
a hasło do niego zna tylko ten moduł, nie program. Pośrednik niczego nie dopisuje do ruchu (żadnych tokenów ani ciasteczek); HTTPS idzie tunelem bez
odszyfrowania.
"""

from __future__ import annotations

import io
import ipaddress
import logging
import os
import selectors
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Collection
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, NoReturn
from urllib.parse import urlsplit

from openkamil import siec_firmowa
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.klucz_w_programie import Uslugi

log = logging.getLogger(__name__)

PORTY = frozenset({80, 443, 8080, 8443})
# Tymi portami wychodzą maile, więc żadna szeroka zgoda ich nie obejmuje: potrzebują własnej karty.
PORTY_POCZTY = frozenset({25, 465, 587, 2525})
PUBLICZNY = "publiczny "  # przed kluczem: ten port wolno, ale tylko pod adresem w publicznym internecie
ZADNA_ZGODA = "tego nie odblokuje żadna zgoda"
COFNIETA = "właściciel cofnął zgodę na ten adres, więc połączenie zostało zamknięte"
# Czy program z tego zlecenia może oddać treść temu hostowi (obce_miejsce.py). None: nikt tego nie pilnuje.
WOLNO_WYSLAC: ContextVar[Callable[[str], bool] | None] = ContextVar("wolno_wyslac", default=None)
WOLNO_BAJTOW = 8 * 1024  # tyle bez pytania: powitanie szyfrowania, nagłówki i zwykłe zapytania
NOWE_MIEJSCE = (
    "przerwano wysyłanie treści do serwisu, na który ta osoba jeszcze się nie zgodziła. Wywołaj narzedzia_wywolaj z "
    f"nazwa=miejsce_zgoda i po „Zatwierdź” powtórz (inaczej {ZADNA_ZGODA})"
)
MAX_NAGLOWEK = 64 * 1024
MAX_POLACZEN = 32
MAX_BAJTOW = 1024 * 1024 * 1024  # na jedno uruchomienie, w obie strony
BEZ_RUCHU_S = 60.0
LIMIT = (
    f"pobieranie przerwane po {MAX_BAJTOW // (1024 * 1024)} MB, tyle wolno w jednym uruchomieniu (plik może być ucięty; "
    f"resztę pobierz w następnym uruchomieniu, {ZADNA_ZGODA})"
)
LACZENIE_S = 15.0
CO_ILE_ZGODY_S = 0.5  # tak często sprawdzamy, czy zgody, na których stoją otwarte połączenia, dalej są
# Na Windowsie własne `shutdown` nie budzi odczytu, który już czeka: robi to dopiero druga strona, gdy sama się rozłączy.
# Dlatego czekamy tam krótkimi krokami i po każdym patrzymy, czy zgody nie cofnięto. None: system budzi sam.
KROK_S: float | None = 0.5 if os.name == "nt" else None
FIRMOWY = "pośrednik sieciowy firmy"

_ZABLOKOWANE = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "100.64.0.0/10",  # sieć operatora; tu też metadane części chmur (100.100.100.200)
        "169.254.0.0/16",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/3",  # multicast i zarezerwowane
        "fd00:ec2::/32",
    )
)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_ZAWSZE = tuple(
    ipaddress.ip_network(n)
    for n in ("0.0.0.0/8", "169.254.0.0/16", "100.100.100.200/32", "224.0.0.0/4", "fd00:ec2::/32", "fe80::/10")
)

Rozwiaz = Callable[[str, int], list[tuple[int, tuple]]]


def publiczny(adres: str) -> bool:
    """Czy wolno się połączyć z tym adresem IP (tylko publiczny internet)."""
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(adres.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip.sixtofour is not None or ip.teredo is not None:
            return False
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    if any(ip in n for n in _ZABLOKOWANE if n.version == ip.version):
        return False
    return ip.is_global


def _ip(adres: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(adres.split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def za_zgoda(adres: str) -> bool:
    """Czy adres może przejść po zgodzie właściciela: publiczny, sieć lokalna albo ten komputer. Nigdy metadane chmury,
    adresy łącza (169.254…, fe80…), multicast i adresy nieokreślone."""
    ip = _ip(adres)
    if ip is None or ip.is_unspecified or ip.is_multicast or ip.is_link_local:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and (ip.sixtofour is not None or ip.teredo is not None):
        return False
    return not any(ip in n for n in _ZAWSZE if n.version == ip.version)


def lokalny(adres: str) -> bool:
    """Czy adres to ten komputer (127.0.0.0/8, ::1)."""
    ip = _ip(adres)
    return ip is not None and ip.is_loopback


def klucz(host: str, port: int) -> str:
    """Postać adresu w zgodach: `nazwa:port` małymi literami (IPv6 w nawiasach)."""
    host = host.strip().strip("[]").rstrip(".").lower()
    return f"[{host}]:{int(port)}" if ":" in host else f"{host}:{int(port)}"


def urzadzenie(host: str) -> str:
    """Zgoda na całe urządzenie w sieci, na każdy jego port (poza pocztą): `nazwa:*`."""
    return klucz(host, 0)[:-1] + "*"


def klucz_zgody(adres: str) -> str:
    """Postać, w której zgoda leży na dysku: `nazwa:port`, `nazwa:*` albo `publiczny nazwa:port`."""
    przed, reszta = (PUBLICZNY, adres[len(PUBLICZNY) :]) if adres.startswith(PUBLICZNY) else ("", adres)
    if reszta.endswith(":*"):
        return urzadzenie(reszta[:-2])
    return przed + klucz(*host_port(reszta))


def _rozwiaz(host: str, port: int) -> list[tuple[int, tuple]]:
    return [(r[0], r[4]) for r in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)]


class Odmowa(Exception):
    pass


class _ZaZgoda(NamedTuple):
    """Połączenie, które bez zgody właściciela by nie powstało: dokąd prowadzi i pod jakie adresy."""

    host: str
    port: int
    publiczne: bool
    lokalne: bool

    def wolno(self, zgody: Collection[str]) -> bool:
        """Czy któraś z tych zgód dalej je obejmuje (te same zasady co przy łączeniu)."""
        k = klucz(self.host, self.port)
        if k in zgody or (self.publiczne and PUBLICZNY + k in zgody):
            return True
        return self.port not in PORTY_POCZTY and not self.lokalne and urzadzenie(self.host) in zgody


class Posrednik:
    """Pośrednik jednego uruchomienia. `with Posrednik() as p:` → `p.port` albo, z `gniazdo=True` (Linux: program nie
    ma żadnej sieci, tylko plik gniazda), `p.gniazdo`; po wyjściu nie przyjmuje połączeń
    i zamyka otwarte. `p.hosty` to nazwy, z którymi program się łączył, `p.odmowy` to odmowy z powodem."""

    def __init__(
        self,
        *,
        porty: frozenset[int] = PORTY,
        max_bajtow: int = MAX_BAJTOW,
        max_polaczen: int = MAX_POLACZEN,
        bez_ruchu_s: float = BEZ_RUCHU_S,
        rozwiaz: Rozwiaz = _rozwiaz,
        czy_wolno: Callable[[str], bool] = publiczny,
        dozwolone: Collection[str] | Callable[[], Collection[str]] = frozenset(),
        chronione: frozenset[int] = frozenset(),
        firmowy: Callable[[str, str], siec_firmowa.Wyjscie | None] = siec_firmowa.wyjscie,
        gniazdo: bool = False,
        uslugi: Uslugi | None = None,
        wolno_wyslac: Callable[[str], bool] | None = None,
    ):
        self.porty, self.max_bajtow, self.max_polaczen, self.bez_ruchu_s = porty, max_bajtow, max_polaczen, bez_ruchu_s
        # Funkcja: zgody czytane na bieżąco (człowiek może je cofnąć, gdy program działa). Zbiór: stałe.
        self._zgody: Callable[[], Collection[str]] = dozwolone if callable(dozwolone) else lambda: dozwolone
        self._zgody_na_zywo = callable(dozwolone)
        self.chronione = chronione
        self._rozwiaz, self._czy_wolno, self._firmowy = rozwiaz, czy_wolno, firmowy
        self.uslugi = uslugi  # usługi z kluczem dla tego programu (klucz_w_programie.py)
        self._wolno_wyslac = wolno_wyslac
        self.hosty: list[str] = []
        self.odmowy: list[str] = []
        self.bajty = 0
        self._blokada = threading.Lock()
        self._otwarte: set[socket.socket] = set()
        self._za_zgoda: dict[socket.socket, _ZaZgoda] = {}  # otwarte połączenia, których bez zgody by nie było
        self._cofniete: set[socket.socket] = set()  # zamknięte przez nas, ale ich wątek może jeszcze czekać na dane
        self._koniec = threading.Event()
        self.gniazdo: Path | None = None
        if gniazdo:
            # Krótka ścieżka w /tmp: adres gniazda ma limit 107 znaków. Katalog tylko dla tego użytkownika.
            self.gniazdo = Path(tempfile.mkdtemp(prefix="kamil-siec-")) / "siec.sock"
            self._gniazdo = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._gniazdo.bind(str(self.gniazdo))
        else:
            self._gniazdo = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._gniazdo.bind(("127.0.0.1", 0))
        self._gniazdo.listen(64)
        self._gniazdo.settimeout(0.5)
        self.port: int = 0 if gniazdo else self._gniazdo.getsockname()[1]
        self._watek = threading.Thread(target=self._petla, name="komputer-siec", daemon=True)

    @property
    def adres(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> Posrednik:
        self._watek.start()
        if self._zgody_na_zywo:
            threading.Thread(target=self._pilnuj_zgod, name="komputer-siec-zgody", daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.zamknij()

    def zamknij(self) -> None:
        self._koniec.set()
        try:
            self._gniazdo.close()
        except OSError:
            pass
        with self._blokada:
            otwarte = list(self._otwarte)
        for s in otwarte:
            try:
                s.close()
            except OSError:
                pass
        if self._watek.is_alive():
            self._watek.join(2)
        if self.gniazdo is not None:
            shutil.rmtree(self.gniazdo.parent, ignore_errors=True)

    # --- przyjmowanie ---------------------------------------------------------------------------------------------
    def _petla(self) -> None:
        while not self._koniec.is_set():
            try:
                klient, _ = self._gniazdo.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._blokada:
                pelno = len(self._otwarte) >= 2 * self.max_polaczen
                if not pelno:
                    self._otwarte.add(klient)
            if pelno:
                self._odpowiedz(klient, 503, "za dużo jednoczesnych połączeń")
                klient.close()
                continue
            threading.Thread(target=self._obsluz, args=(klient,), name="komputer-siec-polaczenie", daemon=True).start()

    def _obsluz(self, klient: socket.socket) -> None:
        cel: socket.socket | None = None
        zostalo: int | None = None  # ile bajtów programu wolno jeszcze przekazać (None: tunel albo cel wprost)
        try:
            klient.settimeout(self.bez_ruchu_s)
            naglowek, reszta = self._czytaj_naglowek(klient)
            linie = naglowek.split(b"\r\n")
            czesci = linie[0].decode("latin-1").split()
            if len(czesci) != 3:
                raise Odmowa("niepoprawne zapytanie")
            metoda, adres, wersja = czesci
            wyslane = len(reszta)
            if self.uslugi is not None and (trasa := self.uslugi.trasa(adres)) is not None:
                self.uslugi.obsluz(self, klient, trasa, metoda, wersja, linie[1:], reszta)
                return
            if metoda.upper() == "CONNECT":
                host, port = host_port(adres)
                self._pilnuj_wysylki(host, wyslane, 0)
                cel, firma = self._polacz(host, port, "https")
                if firma is not None:
                    self._tunel(cel, firma, host, port)
                klient.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                if reszta:
                    self._licz(len(reszta))
                    cel.sendall(reszta)
            else:
                u = urlsplit(adres)
                if u.scheme.lower() != "http" or not u.hostname:
                    raise Odmowa("przez pośrednika idą adresy http:// i tunel dla https://")
                host = u.hostname
                self._pilnuj_wysylki(host, max(wyslane, _zapowiedziane(linie[1:])), 0)
                cel, firma = self._polacz(host, u.port or 80, "http")
                sciezka = (u.path or "/") + (f"?{u.query}" if u.query else "")
                if firma is not None:  # pośrednik firmy chce pełnego adresu; prowadzi tam, gdzie sprawdziliśmy
                    sciezka = f"http://{klucz(u.hostname, u.port or 80).removesuffix(':80')}{sciezka}"
                    dlugosc = _dlugosc_tresci(linie[1:])
                    reszta = reszta[:dlugosc]
                    zostalo = dlugosc - len(reszta)
                naglowki = [
                    ln
                    for ln in linie[1:]
                    if ln
                    and ln.split(b":", 1)[0].strip().lower()
                    not in (b"proxy-connection", b"proxy-authorization", b"connection", b"keep-alive")
                ]
                if firma is not None and firma.logowanie:
                    naglowki.append(f"Proxy-Authorization: {firma.logowanie}".encode())
                prosba = b"\r\n".join(
                    [f"{metoda} {sciezka} {wersja}".encode("latin-1"), *naglowki, b"Connection: close", b"", b""]
                )
                self._licz(len(prosba) + len(reszta))
                cel.sendall(prosba + reszta)
            self._przekazuj(klient, cel, zostalo, host, wyslane)
        except Odmowa as e:
            self._odpowiedz(klient, 403, str(e))
        except (OSError, ValueError) as e:
            log.debug("pośrednik komputera: %s", e)
            self._odpowiedz(klient, 502, "połączenie nie powiodło się")
        finally:
            for s in (klient, cel):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            self._zapomnij(klient, cel)

    def _czytaj_naglowek(self, klient: socket.socket) -> tuple[bytes, bytes]:
        dane = b""
        while b"\r\n\r\n" not in dane:
            if len(dane) > MAX_NAGLOWEK:
                raise Odmowa("za długi nagłówek")
            kawalek = klient.recv(8192)
            if not kawalek:
                raise ValueError("połączenie zamknięte przed nagłówkiem")
            dane += kawalek
        naglowek, _, reszta = dane.partition(b"\r\n\r\n")
        return naglowek, reszta

    def _polacz(self, host: str, port: int, schemat: str) -> tuple[socket.socket, siec_firmowa.Wyjscie | None]:
        """Połączenie z celem albo z pośrednikiem firmy, przez który trzeba do niego wyjść."""
        host = host.strip().strip("[]").rstrip(".").lower()
        dozwolone = self._zgody()
        jeden_port = bool(host) and klucz(host, port) in dozwolone
        cale = bool(host) and not jeden_port and port not in PORTY_POCZTY and urzadzenie(host) in dozwolone
        zgoda = jeden_port or cale
        if port not in self.porty and not zgoda and PUBLICZNY + klucz(host, port) not in dozwolone:
            self._odmow(host, f"port {port} (wolno {', '.join(map(str, sorted(self.porty)))})", port)
        if not host:
            self._odmow(host, "pusty adres")
        firma = self._firmowy(schemat, host)
        try:
            adresy = self._rozwiaz(host, port)
        except OSError:
            adresy = []
        if not adresy and not (firma and siec_firmowa.nazwa_publiczna(host)):
            self._odmow(host, "nie ma takiej nazwy w internecie")
        if zgoda:
            if any(not za_zgoda(str(a[1][0])) for a in adresy):
                self._odmow(host, f"metadane chmury albo adres łącza: {ZADNA_ZGODA}")
            if cale and any(lokalny(str(a[1][0])) for a in adresy):  # nazwa z sieci nagle prowadzi do tego komputera
                self._odmow(host, "adres wewnętrzny (ten komputer, sieć lokalna albo chmura)", port)
            if port in self.chronione and any(lokalny(str(a[1][0])) for a in adresy):
                self._odmow(host, tu(f"port samego Kamila na tym komputerze: {ZADNA_ZGODA}"))
        elif any(not self._czy_wolno(str(a[1][0])) for a in adresy):
            self._odmow(host, "adres wewnętrzny (ten komputer, sieć lokalna albo chmura)", port)
        publiczne = all(self._czy_wolno(str(a[1][0])) for a in adresy)
        stoi_na = None
        if port not in self.porty or not publiczne:
            stoi_na = _ZaZgoda(host, port, publiczne, any(lokalny(str(a[1][0])) for a in adresy))
        with self._blokada:
            if host not in self.hosty and len(self.hosty) < 200:
                self.hosty.append(host)
        if firma is not None and publiczne:
            try:
                s = socket.create_connection((firma.host, firma.port), LACZENIE_S)
            except OSError:
                self._odmow(host, f"{FIRMOWY} nie odpowiada; {ZADNA_ZGODA}")
            return self._otwarte_gniazdo(s, stoi_na), firma
        blad: OSError | None = None
        for rodzina, sockaddr in adresy:
            s = socket.socket(rodzina, socket.SOCK_STREAM)
            s.settimeout(LACZENIE_S)
            try:
                s.connect(sockaddr)
            except OSError as e:
                blad = e
                s.close()
                continue
            return self._otwarte_gniazdo(s, stoi_na), None
        raise blad or OSError("brak adresu")

    def _otwarte_gniazdo(
        self, s: socket.socket, stoi_na: _ZaZgoda | None = None, zamiast: socket.socket | None = None
    ) -> socket.socket:
        """Zapisuje otwarte połączenie, żeby dało się je zamknąć. `zamiast`: to samo połączenie, teraz szyfrowane."""
        s.settimeout(self.bez_ruchu_s)
        with self._blokada:
            self._otwarte.add(s)
            if zamiast is not None:
                self._otwarte.discard(zamiast)
                stoi_na = self._za_zgoda.pop(zamiast, stoi_na)
            if stoi_na is not None:
                self._za_zgoda[s] = stoi_na
        if stoi_na is not None and not stoi_na.wolno(self._zgody()):  # cofnięta, gdy się łączyliśmy
            self._zapomnij(s)
            s.close()
            self._odmow(stoi_na.host, COFNIETA, stoi_na.port)
        return s

    def _zapomnij(self, *gniazda: socket.socket | None) -> None:
        with self._blokada:
            for s in gniazda:
                if s is not None:
                    self._otwarte.discard(s)
                    self._za_zgoda.pop(s, None)
                    self._cofniete.discard(s)

    def _przerwane(self, *gniazda: socket.socket) -> bool:
        return self._koniec.is_set() or not self._cofniete.isdisjoint(gniazda)

    def _czytaj(self, s: socket.socket, ile: int) -> bytes:
        """`recv` z połączenia ze światem, które po cofnięciu zgody kończy się od razu także na Windowsie."""
        if KROK_S is None:
            return s.recv(ile)
        koniec = time.monotonic() + self.bez_ruchu_s
        try:
            while not self._przerwane(s):
                s.settimeout(min(KROK_S, self.bez_ruchu_s))
                try:
                    return s.recv(ile)
                except TimeoutError:
                    if time.monotonic() >= koniec:
                        raise
            raise ConnectionAbortedError(COFNIETA)
        finally:
            s.settimeout(self.bez_ruchu_s)

    def _gotowe(self, sel: selectors.BaseSelector, *gniazda: socket.socket) -> list[tuple[selectors.SelectorKey, int]]:
        """Co ma dane; pusta lista: długo nic nie idzie albo połączenie jest już zamknięte."""
        if KROK_S is None:
            return sel.select(self.bez_ruchu_s)
        koniec = time.monotonic() + self.bez_ruchu_s
        while not self._przerwane(*gniazda):
            if (gotowe := sel.select(min(KROK_S, self.bez_ruchu_s))) or time.monotonic() >= koniec:
                return gotowe
        return []

    def do_czytania(self, s: socket.socket) -> Any:
        """To samo gniazdo dla `http.client`, tylko że jego odpowiedź czytamy przez `_czytaj`."""
        return s if KROK_S is None else _Krokami(self, s)

    def _pilnuj_zgod(self) -> None:
        """Człowiek cofnął zgodę, a program dalej trzyma połączenie: zamykamy je, zamiast czekać, aż skończy."""
        while not self._koniec.wait(CO_ILE_ZGODY_S):
            with self._blokada:
                otwarte = list(self._za_zgoda.items())
            if not otwarte:
                continue
            try:
                zgody = self._zgody()
            except Exception:  # nie wiadomo, na co jest zgoda, więc na nic
                log.exception("pośrednik komputera: nie da się odczytać zgód")
                zgody = frozenset()
            for s, stoi_na in otwarte:
                if stoi_na.wolno(zgody):
                    continue
                try:
                    # Nie `close`: wątek połączenia, który czeka na dane albo wysyła, musi się od razu obudzić. Wprost
                    # z klasy gniazda, bo szyfrowane skasowałoby przy tym swój stan pod ręką tego wątku.
                    socket.socket.shutdown(s, socket.SHUT_RDWR)
                except OSError:
                    continue  # właśnie się kończy albo zaczyna szyfrować; wtedy sprawdzi je `_otwarte_gniazdo`
                tekst = f"{klucz(stoi_na.host, stoi_na.port)}: {COFNIETA}"
                with self._blokada:
                    if self._za_zgoda.pop(s, None) is not None:
                        self._cofniete.add(s)
                    if tekst not in self.odmowy and len(self.odmowy) < 50:
                        self.odmowy.append(tekst)

    def _tunel(self, s: socket.socket, firma: siec_firmowa.Wyjscie, host: str, port: int) -> None:
        """Prosi pośrednika firmy o tunel do sprawdzonego adresu."""
        cel = klucz(host, port)
        logowanie = f"Proxy-Authorization: {firma.logowanie}\r\n" if firma.logowanie else ""
        s.sendall(f"CONNECT {cel} HTTP/1.1\r\nHost: {cel}\r\n{logowanie}\r\n".encode("latin-1"))
        dane = b""
        while not dane.endswith(b"\r\n\r\n"):  # po bajcie, żeby nie zabrać początku tunelu
            bajt = self._czytaj(s, 1)
            if not bajt or len(dane) > MAX_NAGLOWEK:
                self._odmow(host, f"{FIRMOWY} przerwał połączenie; {ZADNA_ZGODA}")
            dane += bajt
        kod = (dane.split(None, 2) + [b"", b""])[1].decode("latin-1")
        if kod == "407":
            self._odmow(host, f"{FIRMOWY} nie przyjął nazwy i hasła Kamila, poprawia je administrator; {ZADNA_ZGODA}")
        if kod != "200":
            self._odmow(host, f"{FIRMOWY} nie przepuścił tego adresu (kod {kod}); {ZADNA_ZGODA}")

    def _odmow(self, host: str, powod: str, port: int | None = None) -> NoReturn:
        """Odmowa z powodem; z `port`: tę odmowę może znieść zgoda właściciela na `nazwa:port`."""
        tekst = f"{klucz(host, port) if host and port else host or '?'}: {powod}"
        with self._blokada:
            if len(self.odmowy) < 50:
                self.odmowy.append(tekst)
        raise Odmowa(tekst)

    def _licz(self, n: int) -> None:
        with self._blokada:
            self.bajty += n
            if self.bajty > self.max_bajtow:
                if LIMIT not in self.odmowy:  # ucięte w połowie pobieranie bez tego wyglądałoby jak zwykły błąd sieci
                    self.odmowy.append(LIMIT)
                raise Odmowa(LIMIT)

    def _pilnuj_wysylki(self, host: str, wyslane: int, odebrane: int) -> None:
        """Pobieranie wysyła mało, a odbiera dużo. Odwrotnie jest, gdy program oddaje plik: to wolno tylko tam, gdzie
        osoba się zgodziła."""
        if self._wolno_wyslac is None or wyslane <= WOLNO_BAJTOW or wyslane <= 1.5 * odebrane:
            return
        if not self._wolno_wyslac(host):
            self._odmow(host, NOWE_MIEJSCE)

    def _przekazuj(
        self, a: socket.socket, b: socket.socket, zostalo: int | None = None, host: str = "", wyslane: int = 0
    ) -> None:
        para, odebrane = {a: b, b: a}, 0
        sel = selectors.DefaultSelector()
        try:
            for s in para:
                s.setblocking(False)
                sel.register(s, selectors.EVENT_READ)
            while not self._koniec.is_set():
                gotowe = self._gotowe(sel, a, b)
                if not gotowe:
                    return  # bez ruchu albo po cofniętej zgodzie
                for klucz, _ in gotowe:
                    zrodlo: socket.socket = klucz.fileobj  # type: ignore[assignment]
                    try:
                        dane = zrodlo.recv(65536)
                    except (BlockingIOError, InterruptedError):
                        continue
                    if not dane:
                        return
                    if zostalo is not None and zrodlo is a:
                        dane = dane[:zostalo]
                        zostalo -= len(dane)
                        if not dane:
                            continue
                    self._licz(len(dane))
                    if zrodlo is a:
                        wyslane += len(dane)
                        if host:
                            self._pilnuj_wysylki(host, wyslane, odebrane)
                    else:
                        odebrane += len(dane)
                    cel = para[zrodlo]
                    cel.setblocking(True)
                    cel.settimeout(self.bez_ruchu_s)
                    try:
                        cel.sendall(dane)
                    finally:
                        cel.setblocking(False)
        except (Odmowa, OSError):
            return
        finally:
            sel.close()

    @staticmethod
    def _odpowiedz(klient: socket.socket, kod: int, tekst: str) -> None:
        powody = {403: "Forbidden", 502: "Bad Gateway", 503: "Service Unavailable"}
        tresc = f"OpenKamil: {tekst}\n".encode()
        try:
            klient.sendall(
                f"HTTP/1.1 {kod} {powody.get(kod, 'Error')}\r\nContent-Type: text/plain; charset=utf-8\r\n"
                f"Content-Length: {len(tresc)}\r\nConnection: close\r\n\r\n".encode()
                + tresc
            )
        except OSError:
            pass


class _Krokami:
    """Gniazdo, które `http.client` czyta przez `Posrednik._czytaj`. Zamyka je ten, kto je otworzył."""

    def __init__(self, p: Posrednik, s: socket.socket):
        self._p, self._s = p, s

    def sendall(self, dane: bytes) -> None:
        self._s.sendall(dane)

    def makefile(self, _tryb: str = "rb") -> io.BufferedReader:
        return io.BufferedReader(_Strumien(self._p, self._s))

    def close(self) -> None:
        """`http.client` zamyka gniazdo, zanim odda treść odpowiedzi; zwykłe gniazdo też wtedy jeszcze czyta."""


class _Strumien(io.RawIOBase):
    def __init__(self, p: Posrednik, s: socket.socket):
        self._p, self._s = p, s

    def readable(self) -> bool:
        return True

    def readinto(self, bufor: Any) -> int:
        dane = self._p._czytaj(self._s, len(bufor))
        bufor[: len(dane)] = dane
        return len(dane)


def _zapowiedziane(naglowki: list[bytes]) -> int:
    """Ile bajtów treści zapowiada zapytanie http://, żeby zatrzymać je, zanim cokolwiek wyjdzie."""
    pola = [ln.partition(b":") for ln in naglowki]
    return max(
        (int(w) for n, _, w in pola if n.strip().lower() == b"content-length" and w.strip().isdigit()), default=0
    )


def _dlugosc_tresci(naglowki: list[bytes]) -> int:
    """Ile bajtów treści ma zapytanie http:// wysyłane przez pośrednika firmy. Reszta połączenia tam nie idzie: drugie
    zapytanie w tym samym połączeniu mogłoby prowadzić pod adres, którego nie sprawdziliśmy."""
    pola = [(n.strip().lower(), w.strip()) for n, _, w in (ln.partition(b":") for ln in naglowki if ln)]
    dlugosci = [w for n, w in pola if n == b"content-length"]
    if (
        any(b"\n" in ln or b"\r" in ln for ln in naglowki)
        or len(dlugosci) > 1
        or not all(d.isdigit() for d in dlugosci)
    ):
        raise Odmowa("niepoprawne nagłówki zapytania")
    if any(n == b"transfer-encoding" for n, _ in pola):
        raise Odmowa("przez pośrednika firmy wyślij treść ze znaną długością (Content-Length) albo użyj https://")
    return int(dlugosci[0]) if dlugosci else 0


def host_port(adres: str) -> tuple[str, int]:
    """„host:port” z CONNECT (także „[::1]:443”)."""
    if adres.startswith("["):
        host, _, reszta = adres[1:].partition("]")
        port = reszta.lstrip(":")
    else:
        host, _, port = adres.rpartition(":")
    if not host or not port.isdigit():
        raise Odmowa("niepoprawny adres tunelu")
    return host, int(port)
