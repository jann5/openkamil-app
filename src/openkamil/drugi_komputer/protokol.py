"""Wspólny język obu komputerów: kod parowania, klucze, cyfry na ekranach i zamknięta lista wiadomości.

Parowanie. Dom robi kod (pokój, numer pary, sekret; 10 minut, raz). Kod sam nic nie daje: obie strony wymieniają klucze
X25519 i pokazują 6 cyfr policzonych z całej wymiany. Dom najpierw podaje skrót swojego klucza i losowej liczby, a
odkrywa je dopiero po dostaniu klucza laptopa, więc ktoś pośrodku nie dobierze klucza do cyfr. Kod przejęty z ekranu
kończy się innymi cyframi albo brakiem kliknięcia w domu.

Wiadomości. Każda ma typ i pola z listy. Nieznany typ albo pole to odmowa, nigdy domysł: starsza strona nie może więc
pominąć czegoś, co nowsza uznaje za warunek (np. potwierdzenia systemem)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROTOKOL = 1
UMIE = ("zlecenia", "pliki", "karty")

# Kierunki wchodzą do danych powiązanych szyfrogramu. Inne niż telefonu („t2k”, „k2t”), więc wiadomości nie da się
# przenieść między telefonem a komputerem ani odbić do nadawcy.
Z_LAPTOPA, Z_DOMU = "d2k", "k2d"
PARA_Z_LAPTOPA, PARA_Z_DOMU = "d2k-para", "k2d-para"

PRZEDROSTEK = "OK2-"
WAZNOSC_KODU_S = 10 * 60
MAX_ZLYCH_KODOW = 5
MAX_NAZWA = 40

MINUTA_MS = 60 * 1000
GODZINA_MS = 60 * MINUTA_MS
WAZNOSC_DECYZJI_MS = 10 * MINUTA_MS
WAZNOSC_ZLECENIA_MS = 2 * GODZINA_MS
MAX_WAZNOSC_ZLECENIA_MS = 24 * GODZINA_MS
ROZNICA_ZEGAROW_MS = 5 * MINUTA_MS

MAX_TEKST = 12_000
MAX_SLOW = 12
MAX_PLIK = 50 * 1024 * 1024
KAWALEK = 96 * 1024  # w base64 i jako szyfrogram mieści się w limicie przekaźnika
MAX_PLIKOW = 20
MAX_TRESC = 170 * 1024  # tyle samo, liczone przed szyfrowaniem

_NUMER = re.compile(r"^[0-9a-f]{16}$")


class BladKodu(ValueError):
    """Zdanie dla człowieka, który wkleił kod."""


class NieznanaWiadomosc(ValueError):
    """Wiadomość spoza listy: strona, która ją wysłała, ma inną wersję."""


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def z_b64(s: str) -> bytes:
    return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)


def teraz_ms() -> int:
    return int(time.time() * 1000)


def nowy_numer() -> str:
    return secrets.token_hex(8)


def to_numer(x: object) -> bool:
    return isinstance(x, str) and bool(_NUMER.match(x))


def zmiesci_sie(tresc: dict) -> bool:
    return len(json.dumps(tresc)) <= MAX_TRESC


def nazwa(x: object, domyslna: str) -> str:
    """Nazwa komputera trafia na ekrany i do treści dla Kamila: jedna linia, bez znaków sterujących i cudzysłowów."""
    czysta = "".join(z for z in str(x or "") if z.isprintable() and z not in '„”"«»[]<>')
    return " ".join(czysta.split())[:MAX_NAZWA] or domyslna


# --- kod parowania -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Kod:
    pokoj: str
    urz: str
    sekret: bytes

    def tekst(self) -> str:
        tresc = bytes.fromhex(self.pokoj) + bytes.fromhex(self.urz) + self.sekret
        return PRZEDROSTEK + b64(tresc + _suma(tresc))

    def klucz(self) -> bytes:
        """Klucz tylko do wymiany kluczy: szyfruje parowanie, nigdy zwykłe wiadomości."""
        return _hkdf(self.sekret, f"{self.pokoj}|{self.urz}".encode(), b"openkamil|drugi-komputer|para")


def _suma(tresc: bytes) -> bytes:
    return hashlib.sha256(b"openkamil|kod|" + tresc).digest()[:3]


def nowy_kod(pokoj: str) -> Kod:
    return Kod(pokoj, secrets.token_hex(8), secrets.token_bytes(16))


def odczytaj_kod(tekst: object) -> Kod:
    zwarty = "".join(str(tekst or "").split())
    if not zwarty.startswith(PRZEDROSTEK):
        raise BladKodu("To nie jest kod drugiego komputera. Skopiuj cały kod, zaczyna się od OK2-.")
    try:
        b = z_b64(zwarty[len(PRZEDROSTEK) :])
    except ValueError:
        b = b""
    if len(b) != 43 or not hmac.compare_digest(_suma(b[:40]), b[40:]):
        raise BladKodu("Kod jest niepełny albo ma literówkę. Skopiuj go jeszcze raz w całości.")
    return Kod(b[:16].hex(), b[16:24].hex(), b[24:40])


def _hkdf(material: bytes, sol: bytes, cel: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=sol, info=cel).derive(material)


# --- wymiana kluczy ------------------------------------------------------------------------------


@dataclass
class Strona:
    """Jednorazowy klucz jednej strony na czas parowania."""

    prywatny: X25519PrivateKey = field(default_factory=X25519PrivateKey.generate)
    losowa: bytes = field(default_factory=lambda: secrets.token_bytes(16))

    @property
    def publiczny(self) -> bytes:
        return self.prywatny.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def skrot(publiczny: bytes, losowa: bytes) -> bytes:
    return hashlib.sha256(b"openkamil|skrot|" + publiczny + losowa).digest()


@dataclass(frozen=True)
class Uzgodnione:
    cyfry: str
    klucz: bytes


def uzgodnij(kod: Kod, moja: Strona, *, dom: tuple[bytes, bytes, str], laptop: tuple[bytes, bytes, str]) -> Uzgodnione:
    """`dom` i `laptop`: (klucz publiczny, losowa, nazwa) tak, jak widzi je ta strona. Cyfry i klucz zależą od wszystkiego,
    co obie strony powiedziały, więc podmiana czegokolwiek po drodze daje inne cyfry."""
    for publiczny, losowa, _n in (dom, laptop):
        if len(publiczny) != 32 or len(losowa) != 16:
            raise ValueError("zły klucz parowania")
    przebieg = json.dumps(
        [PROTOKOL, kod.pokoj, kod.urz, *(x for p, lo, n in (dom, laptop) for x in (b64(p), b64(lo), n))]
    ).encode()
    drugi = laptop[0] if moja.publiczny == dom[0] else dom[0]
    wspolny = moja.prywatny.exchange(X25519PublicKey.from_public_bytes(drugi))
    s = hashlib.sha256(przebieg).digest()
    liczba = int.from_bytes(hashlib.sha256(b"openkamil|cyfry|" + przebieg).digest()[:8], "big")
    return Uzgodnione(
        f"{liczba % 1_000_000:06d}", _hkdf(wspolny + kod.sekret, s, b"openkamil|drugi-komputer|wiadomosci")
    )


# --- wiadomości ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pole:
    typ: type | tuple[type, ...]
    wymagane: bool = True
    max: int = 0  # znaki, elementy albo wartość; 0 = bez limitu


_N = Pole(str, max=16)
_LICZBA = Pole(int, max=2**53)

PARUJACE = {
    "para_hej": {"nazwa": Pole(str, max=200), "protokol": _LICZBA},
    "para_klucz": {"publiczny": Pole(str, max=64), "losowa": Pole(str, max=64)},
    "para_nie": {"powod": Pole(str, max=300)},
}
PARUJACE_Z_DOMU = {
    "para_skrot": {"skrot": Pole(str, max=64), "nazwa": Pole(str, max=200), "protokol": _LICZBA},
    "para_odkrycie": {"publiczny": Pole(str, max=64), "losowa": Pole(str, max=64)},
    "para_nie": {"powod": Pole(str, max=300)},
}
# Laptop -> dom. Czas ważności: po nim dom wiadomości nie wykona, choćby przeleżała w przekaźniku.
DO_DOMU: dict[str, tuple[dict[str, Pole], int]] = {
    "stan": ({"numer": Pole(str, False, 16)}, 2 * MINUTA_MS),
    "zlecenie": (
        {
            "numer": _N,
            "tekst": Pole(str, max=MAX_TEKST),
            "slowa": Pole(list, max=MAX_SLOW),
            "wazne_do": _LICZBA,
            "ciag": Pole(str, False, 16),
            "pliki": Pole(list, False, MAX_PLIKOW),
        },
        MAX_WAZNOSC_ZLECENIA_MS,
    ),
    "zatrzymaj": ({"numer": _N}, MAX_WAZNOSC_ZLECENIA_MS),
    "plik": (
        {
            "numer": _N,
            "nazwa": Pole(str, max=200),
            "rozmiar": Pole(int, max=MAX_PLIK),
            "od": Pole(int, max=MAX_PLIK),
            "dane": Pole(str, max=KAWALEK * 4 // 3 + 4),
        },
        10 * MINUTA_MS,
    ),
    "pobierz": ({"numer": _N, "plik": Pole(int, max=1000), "od": Pole(int, max=MAX_PLIK)}, 2 * MINUTA_MS),
    "decyzja": (
        {"numer": _N, "karta": _LICZBA, "tak": Pole(bool), "potwierdzone_systemem": Pole(bool)},
        WAZNOSC_DECYZJI_MS,
    ),
    "odlacz": ({}, 30 * 24 * GODZINA_MS),
}
# Dom -> laptop. `odpowiedz` ma numer pytania w `na`, `zdarzenie` przychodzi samo.
Z_DOMU_TYPY = {
    "para_gotowe": {},
    "odpowiedz": {
        "na": Pole(str, max=64),
        "ok": Pole(bool),
        "blad": Pole(str, False, 1000),
        "kod": Pole(str, False, 40),
        "dane": Pole(dict, False),
    },
    "zdarzenie": {"dane": Pole(dict)},
}


def wiadomosc(typ: str, **pola: object) -> dict:
    return {"id": secrets.token_urlsafe(9), "czas": teraz_ms(), "protokol": PROTOKOL, "typ": typ, **pola}


def sprawdz(tresc: object, pola: dict[str, Pole]) -> dict:
    """Pola wiadomości bez koperty. Brak wymaganego, zły typ, za długie albo nieznane pole: odmowa."""
    if not isinstance(tresc, dict):
        raise NieznanaWiadomosc("to nie jest wiadomość")
    wlasne = {k: v for k, v in tresc.items() if k not in ("id", "czas", "typ") and (k != "protokol" or k in pola)}
    if obce := set(wlasne) - set(pola):
        raise NieznanaWiadomosc(f"nieznane pole: {sorted(obce)[0][:40]}")
    for klucz, p in pola.items():
        if klucz not in wlasne:
            if p.wymagane:
                raise NieznanaWiadomosc(f"brak pola: {klucz}")
            continue
        w = wlasne[klucz]
        if not isinstance(w, p.typ) or (isinstance(w, bool) and p.typ is int):
            raise NieznanaWiadomosc(f"zły typ pola: {klucz}")
        ile = w if isinstance(w, int) else len(w) if isinstance(w, (str, list)) else 0
        if ile < 0 or (p.max and ile > p.max):
            raise NieznanaWiadomosc(f"pole poza zakresem: {klucz}")
    return wlasne


def koperta(tresc: object) -> tuple[str, int, str]:
    """(id, czas, typ) albo odmowa."""
    if not isinstance(tresc, dict):
        raise NieznanaWiadomosc("to nie jest wiadomość")
    mid, czas, typ = tresc.get("id"), tresc.get("czas"), tresc.get("typ")
    dobre = isinstance(mid, str) and 0 < len(mid) <= 64 and type(czas) is int and isinstance(typ, str)
    if not dobre:
        raise NieznanaWiadomosc("wiadomość bez koperty")
    return mid, czas, typ
