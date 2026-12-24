"""Bazy danych podłączone przez człowieka w aplikacji.

Zasady:
- Bazę dodaje tylko człowiek w oknie aplikacji (adres, użytkownik, hasło albo adres połączenia). Model zna tylko nazwę,
  rodzaj i opis bazy; adresu, użytkownika ani hasła nie dostaje nigdy, także w komunikatach o błędach.
- Dane połączenia leżą w `bazy.json` zaszyfrowane AES-256-GCM. Klucz daje aplikacja z pęku kluczy systemu
  (OPENKAMIL_KLUCZ_DANYCH); bez niego Kamil tworzy własny klucz w pliku dostępnym tylko dla tego użytkownika.
  Na naszym serwerze klucz jest poza katalogiem danych (klucz_serwera.py).
- Łączymy się tylko z adresem, który podał człowiek, i nigdy z adresami metadanych chmury ani link-local.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil import klucz_serwera
from openkamil.config import ustawienia
from openkamil.czego_brakuje import INNA_BAZA
from openkamil.pamiec import WLASCICIEL, BladPamieci

PLIK = "bazy.json"
PLIK_KLUCZA = "klucz-danych"
TYPY = ("postgres", "mysql", "sqlite")
NAZWA_TYPU = {"postgres": "PostgreSQL", "mysql": "MySQL/MariaDB", "sqlite": "SQLite"}
PORTY = {"postgres": 5432, "mysql": 3306}
SSL = ("", "disable", "prefer", "require", "verify-ca", "verify-full")
MAX_BAZ = 50
NAZWA = re.compile(r"^[\w][\w .\-]{0,59}$")

# Adresy metadanych chmury (AWS, GCP, Azure, Alibaba, Oracle) i nazwy, pod którymi się kryją.
METADANE = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("fd00:ec2::254"),
}
NAZWY_METADANYCH = re.compile(r"(^|\.)(metadata\.google\.internal|metadata\.azure\.com|metadata)$", re.I)


class BladBazy(BladPamieci):
    """Błąd z gotowym zdaniem dla człowieka albo modelu, bez adresu, użytkownika i hasła."""


@dataclass(frozen=True)
class Dane:
    """Dane połączenia. Tylko w pamięci serwera; na dysku zaszyfrowane."""

    host: str = ""
    port: int | None = None
    baza: str = ""
    uzytkownik: str = ""
    haslo: str = field(default="", repr=False)
    ssl: str = ""
    plik: str = ""  # SQLite: pełna ścieżka pliku bazy

    def __repr__(self) -> str:  # nigdy hasła w logach ani w wyjątkach
        return f"Dane(host={'…' if self.host else ''}, plik={'…' if self.plik else ''})"

    def tajne(self) -> list[str]:
        """Teksty, których nie może zobaczyć model (do wymazania z komunikatów błędów)."""
        return [t for t in (self.haslo, self.uzytkownik, self.host, self.plik) if t and len(t) >= 3]


@dataclass(frozen=True)
class Polaczenie:
    id: str
    nazwa: str
    typ: str
    opis: str = ""
    zespol: bool = False  # True: także inne osoby z zespołu mogą czytać (zapis zawsze tylko właściciel)
    tylko_odczyt: bool = False  # True: Kamil nie przygotuje nawet szkicu zmiany
    usuwanie_tabel: bool = False  # True: DROP, TRUNCATE i DELETE bez WHERE dozwolone (nadal przez kartę)
    dane: Dane = field(default_factory=Dane, repr=False)

    def dla_modelu(self) -> dict:
        """To, co wolno zobaczyć modelowi: bez adresu, użytkownika i hasła."""
        return {
            "baza": self.nazwa,
            "rodzaj": NAZWA_TYPU[self.typ],
            "opis": self.opis or None,
            "zapis": "nie (tylko odczyt)" if self.tylko_odczyt else "przez kartę zgody",
        }

    def dla_aplikacji(self) -> dict:
        """To, co widzi okno aplikacji: bez hasła."""
        d = self.dane
        return {
            "id": self.id,
            "nazwa": self.nazwa,
            "typ": self.typ,
            "opis": self.opis,
            "zespol": self.zespol,
            "tylko_odczyt": self.tylko_odczyt,
            "usuwanie_tabel": self.usuwanie_tabel,
            "host": d.host,
            "port": d.port,
            "baza": d.baza,
            "uzytkownik": d.uzytkownik,
            "ssl": d.ssl,
            "plik": d.plik,
            "haslo_zapisane": bool(d.haslo),
        }


# --- klucz i szyfr ----------------------------------------------------------------------------------------------------
def _klucz() -> bytes:
    if (k := klucz_serwera.klucz()) is not None:
        return k
    u = ustawienia()
    if u.klucz_danych is not None:
        try:
            k = base64.b64decode(u.klucz_danych.get_secret_value(), validate=True)
        except ValueError:
            k = b""
        if len(k) != 32:
            raise BladBazy("klucz danych z aplikacji ma zły format")
        return k
    plik = u.katalog_danych / PLIK_KLUCZA
    try:
        return base64.b64decode(plik.read_bytes())
    except FileNotFoundError:
        pass
    plik.parent.mkdir(parents=True, exist_ok=True)
    k = secrets.token_bytes(32)
    try:
        fd = os.open(plik, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # inny wątek właśnie go utworzył
        return base64.b64decode(plik.read_bytes())
    with os.fdopen(fd, "wb") as f:
        f.write(base64.b64encode(k))
    return k


def _szyfruj(id_: str, d: Dane) -> str:
    nonce = secrets.token_bytes(12)
    tresc = json.dumps(asdict(d)).encode()
    return base64.b64encode(nonce + AESGCM(_klucz()).encrypt(nonce, tresc, f"openkamil-baza:{id_}".encode())).decode()


def _odszyfruj(id_: str, s: str) -> Dane:
    try:
        surowe = base64.b64decode(s)
        d = json.loads(AESGCM(_klucz()).decrypt(surowe[:12], surowe[12:], f"openkamil-baza:{id_}".encode()))
        return Dane(**{k: v for k, v in d.items() if k in Dane.__dataclass_fields__})
    except (InvalidTag, ValueError, TypeError):
        return Dane()  # inny klucz (np. nowy pęk kluczy): baza zostaje na liście, człowiek wpisze dane ponownie


# --- adresy -----------------------------------------------------------------------------------------------------------
def sprawdz_adres(host: str, port: int) -> str:
    """Adres IP, z którym wolno się połączyć (pierwszy z DNS). Bez metadanych chmury, link-local i adresów specjalnych.
    Adresy prywatne i ten komputer są dozwolone: to człowiek wskazał bazę, np. serwer w biurze."""
    h = (host or "").strip().strip("[]")
    if not h or len(h) > 253 or any(c in h for c in "/\\@ ?#") or NAZWY_METADANYCH.search(h.rstrip(".")):
        raise BladBazy("Ten adres bazy jest niedozwolony.")
    try:
        adresy = socket.getaddrinfo(h, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise BladBazy("Nie znaleziono serwera bazy pod tym adresem.") from None
    ipy = []
    for *_, sa in adresy:
        ip = ipaddress.ip_address(sa[0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if ip in METADANE or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            raise BladBazy("Ten adres bazy jest niedozwolony (adres specjalny albo metadane chmury).")
        ipy.append(str(ip))
    if not ipy:
        raise BladBazy("Nie znaleziono serwera bazy pod tym adresem.")
    return ipy[0]


def z_adresu(adres: str) -> tuple[str, Dane]:
    """„postgresql://user:hasło@host:5432/baza?sslmode=require” albo „mysql://…” → (typ, Dane)."""
    try:
        u = urlsplit((adres or "").strip())
        port = u.port
    except ValueError:
        raise BladBazy("Adres połączenia ma zły format.") from None
    schemat = u.scheme.lower().split("+")[0]
    typ = {"postgres": "postgres", "postgresql": "postgres", "mysql": "mysql", "mariadb": "mysql"}.get(schemat)
    if typ is None or not u.hostname:
        raise BladBazy("Adres połączenia zaczyna się od postgresql://, mysql:// albo mariadb://.")
    q = parse_qs(u.query)
    ssl = (q.get("sslmode") or q.get("ssl-mode") or [""])[0].lower().replace("_", "-")
    ssl = {"required": "require", "true": "require", "1": "require", "verify-identity": "verify-full"}.get(ssl, ssl)
    return typ, Dane(
        host=u.hostname,
        port=port,
        baza=unquote(u.path.lstrip("/")),
        uzytkownik=unquote(u.username or ""),
        haslo=unquote(u.password or ""),
        ssl=ssl if ssl in SSL else "",
    )


def sprawdz_dane(typ: str, d: Dane) -> Dane:
    if typ not in TYPY:
        raise BladBazy("Rodzaj bazy: PostgreSQL, MySQL/MariaDB albo SQLite.")
    if typ == "sqlite":
        p = Path(d.plik or "").expanduser()
        if not p.is_absolute() or not p.is_file() or p.is_symlink():
            raise BladBazy("Wskaż istniejący plik bazy SQLite (pełna ścieżka).")
        if p.resolve().is_relative_to(ustawienia().katalog_danych.resolve()):
            raise BladBazy("To plik samego OpenKamil, nie bazy firmy.")
        with p.open("rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                raise BladBazy("Ten plik nie jest bazą SQLite.")
        return Dane(plik=str(p.resolve()))
    port = d.port or PORTY[typ]
    if not 0 < int(port) < 65536:
        raise BladBazy("Port: liczba od 1 do 65535.")
    if not d.uzytkownik.strip():
        raise BladBazy("Podaj użytkownika bazy.")
    if d.ssl not in SSL:
        raise BladBazy("Szyfrowanie: disable, prefer, require, verify-ca albo verify-full.")
    sprawdz_adres(d.host, int(port))
    return replace(
        d, host=d.host.strip().strip("[]"), port=int(port), baza=d.baza.strip(), uzytkownik=d.uzytkownik.strip()
    )


# --- magazyn ----------------------------------------------------------------------------------------------------------
class Bazy:
    def __init__(self, katalog: Path):
        self.plik = katalog / PLIK
        self._blokada = threading.Lock()

    def _czytaj(self) -> list[dict]:
        try:
            d = json.loads(self.plik.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [x for x in d.get("bazy", []) if isinstance(x, dict)] if isinstance(d, dict) else []

    def _zapisz(self, lista: list[dict]) -> None:
        self.plik.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.plik.with_name(f".{PLIK}.{secrets.token_hex(4)}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"bazy": lista}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.plik)

    @staticmethod
    def _z_wpisu(x: dict) -> Polaczenie | None:
        if x.get("typ") not in TYPY or not isinstance(x.get("id"), str):
            return None
        return Polaczenie(
            id=x["id"],
            nazwa=str(x.get("nazwa") or x["id"]),
            typ=x["typ"],
            opis=str(x.get("opis") or ""),
            zespol=bool(x.get("zespol")),
            tylko_odczyt=bool(x.get("tylko_odczyt")),
            usuwanie_tabel=bool(x.get("usuwanie_tabel")),
            dane=_odszyfruj(x["id"], str(x.get("tajne") or "")),
        )

    @staticmethod
    def _wpis(p: Polaczenie) -> dict:
        return {
            "id": p.id,
            "nazwa": p.nazwa,
            "typ": p.typ,
            "opis": p.opis,
            "zespol": p.zespol,
            "tylko_odczyt": p.tylko_odczyt,
            "usuwanie_tabel": p.usuwanie_tabel,
            "tajne": _szyfruj(p.id, p.dane),
        }

    def lista(self) -> list[Polaczenie]:
        with self._blokada:
            return [p for x in self._czytaj() if (p := self._z_wpisu(x))]

    def dla(self, osoba: str) -> list[Polaczenie]:
        """Bazy, które widzi ta osoba: właściciel wszystkie, inni tylko udostępnione zespołowi."""
        return [p for p in self.lista() if osoba == WLASCICIEL or p.zespol]

    def daj(self, id_: str) -> Polaczenie:
        p = next((p for p in self.lista() if p.id == id_), None)
        if p is None:
            raise BladBazy("Nie ma takiej bazy.", brak=INNA_BAZA)
        return p

    def po_nazwie(self, nazwa: str, osoba: str) -> Polaczenie:
        n = " ".join(str(nazwa or "").split()).casefold()
        widoczne = self.dla(osoba)
        p = next((p for p in widoczne if p.nazwa.casefold() == n), None)
        if p is None:
            nazwy = ", ".join(x.nazwa for x in widoczne) or "żadnej"
            raise BladBazy(f"Nie ma bazy „{nazwa}”. Podłączone: {nazwy}.", brak=INNA_BAZA)
        return p

    @staticmethod
    def _sprawdz_nazwe(nazwa: str, inne: list[Polaczenie]) -> str:
        n = " ".join(str(nazwa or "").split())
        if not NAZWA.match(n):
            raise BladBazy("Nazwa bazy: od 1 do 60 znaków (litery, cyfry, spacja, kropka, myślnik).")
        if any(p.nazwa.casefold() == n.casefold() for p in inne):
            raise BladBazy("Baza o tej nazwie już jest. Wybierz inną nazwę.")
        return n

    def dodaj(self, nazwa: str, typ: str, dane: Dane, **opcje: object) -> Polaczenie:
        dane = sprawdz_dane(typ, dane)
        with self._blokada:
            lista = self._czytaj()
            obecne = [p for x in lista if (p := self._z_wpisu(x))]
            if len(obecne) >= MAX_BAZ:
                raise BladBazy(f"Najwyżej {MAX_BAZ} baz.")
            p = Polaczenie(
                id="b" + secrets.token_hex(6),
                nazwa=self._sprawdz_nazwe(nazwa, obecne),
                typ=typ,
                opis=str(opcje.get("opis") or "").strip()[:500],
                zespol=bool(opcje.get("zespol")),
                tylko_odczyt=bool(opcje.get("tylko_odczyt")),
                usuwanie_tabel=bool(opcje.get("usuwanie_tabel")),
                dane=dane,
            )
            lista.append(self._wpis(p))
            self._zapisz(lista)
            return p

    def zmien(self, id_: str, *, dane: Dane | None = None, **opcje: object) -> Polaczenie:
        with self._blokada:
            lista = self._czytaj()
            obecne = [p for x in lista if (p := self._z_wpisu(x))]
            stary = next((p for p in obecne if p.id == id_), None)
            if stary is None:
                raise BladBazy("Nie ma takiej bazy.")
            zmiany: dict = {}
            if opcje.get("nazwa") is not None:
                zmiany["nazwa"] = self._sprawdz_nazwe(str(opcje["nazwa"]), [p for p in obecne if p.id != id_])
            if opcje.get("opis") is not None:
                zmiany["opis"] = str(opcje["opis"]).strip()[:500]
            for k in ("zespol", "tylko_odczyt", "usuwanie_tabel"):
                if opcje.get(k) is not None:
                    zmiany[k] = bool(opcje[k])
            if dane is not None:
                # Puste hasło w formularzu: zostaje stare (okno aplikacji go nie zna).
                zmiany["dane"] = sprawdz_dane(stary.typ, replace(dane, haslo=dane.haslo or stary.dane.haslo))
            nowy = replace(stary, **zmiany)
            lista = [self._wpis(nowy) if x.get("id") == id_ else x for x in lista]
            self._zapisz(lista)
            return nowy

    def usun(self, id_: str) -> bool:
        with self._blokada:
            lista = self._czytaj()
            nowa = [x for x in lista if x.get("id") != id_]
            if len(nowa) == len(lista):
                return False
            self._zapisz(nowa)
            return True


_bazy: dict[Path, Bazy] = {}
_blokada = threading.Lock()


def bazy() -> Bazy:
    k = ustawienia().katalog_danych
    with _blokada:
        if k not in _bazy:
            _bazy[k] = Bazy(k)
        return _bazy[k]
