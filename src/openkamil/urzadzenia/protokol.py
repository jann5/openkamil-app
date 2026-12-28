"""Wymiana kluczy między nowym urządzeniem a komputerem z Kamilem. Sama kryptografia: bez sieci, dysku i zegara.

Druga strona jest w `web/aplikacja/src/onboarding/urzadzeniaProtokol.ts`. Wszystko działa w WebCrypto: ECDH i ECDSA P-256,
HKDF i skróty SHA-256, AES-GCM.

Kod QR. Zawiera pokój, jednorazowy sekret i odcisk stałego klucza komputera. Sekret wchodzi do uzgadniania klucza, więc
bez kodu nie da się ani wejść, ani udawać komputera. Urządzenie sprawdza odcisk.

Cyfry. Tu urządzenie zna klucz komputera tylko od konta, a konto mogłoby podać swój. Dlatego:
1. urządzenie losuje tajną wartość i wysyła zobowiązanie: skrót tej wartości, obu kluczy, numeru prośby i ról;
2. dopiero wtedy komputer wysyła swoją świeżą wartość, jedną na prośbę;
3. urządzenie odsłania swoją, a komputer sprawdza zobowiązanie;
4. z kluczy i obu wartości wychodzą cztery cyfry. Pośrednik, który podstawia swoje klucze, musiał wybrać je przed poznaniem
   cudzych wartości, więc trafia raz na 10 000 próśb, a komputer przyjmuje ich najwyżej kilka na godzinę."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import unicodedata
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

WERSJA = 1
KRZYWA = ec.SECP256R1()
DL_KLUCZA = 65  # punkt P-256 bez kompresji
DL_LOSU = 32
MAX_NAZWA = 60


class Zle(ValueError):
    """Wiadomość, której nie przyjmujemy: zły kształt, klucz, podpis albo zobowiązanie."""


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def z_b64(s: object, dlugosc: int | None = None) -> bytes:
    if not isinstance(s, str) or len(s) > 8000:
        raise Zle("tekst")
    try:
        b = base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)
    except ValueError:
        raise Zle("base64") from None
    if (dlugosc is not None and len(b) != dlugosc) or b64(b) != s:  # jeden zapis tej samej wartości
        raise Zle("długość")
    return b


def rama(*czesci: bytes | str) -> bytes:
    """Części z długościami, żeby dwie różne listy nigdy nie dały tych samych bajtów."""
    out = b""
    for c in czesci:
        b = c.encode() if isinstance(c, str) else c
        out += len(b).to_bytes(4, "big") + b
    return out


def skrot(*czesci: bytes | str) -> bytes:
    return hashlib.sha256(rama(*czesci)).digest()


# --- klucze ---------------------------------------------------------------------------------------
def nowy_klucz() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(KRZYWA)


def publiczny(k: ec.EllipticCurvePrivateKey | ec.EllipticCurvePublicKey) -> bytes:
    p = k.public_key() if isinstance(k, ec.EllipticCurvePrivateKey) else k
    return p.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def z_publicznego(b: bytes) -> ec.EllipticCurvePublicKey:
    if len(b) != DL_KLUCZA:
        raise Zle("klucz")
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(KRZYWA, b)  # sprawdza, czy punkt leży na krzywej
    except ValueError:
        raise Zle("klucz") from None


def zapisz_prywatny(k: ec.EllipticCurvePrivateKey) -> str:
    return b64(k.private_numbers().private_value.to_bytes(32, "big"))


def z_prywatnego(s: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(z_b64(s, 32), "big"), KRZYWA)


def odcisk(klucz_komputera: bytes) -> bytes:
    return skrot("openkamil-komputer", klucz_komputera)


def _wspolne(nasz: ec.EllipticCurvePrivateKey, ich: bytes) -> bytes:
    return nasz.exchange(ec.ECDH(), z_publicznego(ich))


def _hkdf(material: bytes, sol: bytes, info: bytes) -> bytes:
    return HKDF(SHA256(), 32, salt=sol, info=info).derive(material)


# --- szyfrowane wiadomości poczekalni ---------------------------------------------------------------
DO_KOMPUTERA, DO_URZADZENIA = "u2k", "k2u"


def zamknij(klucz: bytes, kierunek: str, tresc: dict) -> str:
    nonce = os.urandom(12)
    return b64(
        nonce + AESGCM(klucz).encrypt(nonce, json.dumps(tresc).encode(), f"openkamil-poczekalnia|{kierunek}".encode())
    )


def otworz(klucz: bytes, kierunek: str, dane: object) -> dict:
    b = z_b64(dane)
    try:
        t = json.loads(AESGCM(klucz).decrypt(b[:12], b[12:], f"openkamil-poczekalnia|{kierunek}".encode()))
    except (InvalidTag, ValueError):
        raise Zle("szyfrogram") from None
    if not isinstance(t, dict):
        raise Zle("treść")
    return t


# --- kto prosi --------------------------------------------------------------------------------------
def czysta_nazwa(nazwa: object) -> str:
    """Nazwa dla człowieka, który decyduje: bez znaków sterujących i odwracających kierunek tekstu."""
    znaki = (" " if z.isspace() else "" if unicodedata.category(z)[0] == "C" else z for z in str(nazwa or ""))
    return " ".join("".join(znaki).split())


@dataclass(frozen=True)
class Gosc:
    """Co nowe urządzenie mówi o sobie. Wszystko to wchodzi do skrótu rozmowy, więc nikt nie podmieni tego po drodze."""

    chwilowy: bytes  # klucz ECDH na tę jedną prośbę
    podpis: bytes  # klucz publiczny, którym urządzenie podpisuje później decyzje
    nazwa: str
    jezyk: str = "pl"

    @classmethod
    def z(cls, t: dict) -> Gosc:
        chwilowy, podpis = z_b64(t.get("klucz"), DL_KLUCZA), z_b64(t.get("podpis"), DL_KLUCZA)
        z_publicznego(chwilowy), z_publicznego(podpis)
        nazwa = t.get("nazwa")
        if not isinstance(nazwa, str) or len(nazwa) > MAX_NAZWA:
            raise Zle("nazwa")
        return cls(chwilowy, podpis, nazwa, "en" if t.get("jezyk") == "en" else "pl")

    def pola(self) -> dict:
        return {"klucz": b64(self.chwilowy), "podpis": b64(self.podpis), "nazwa": self.nazwa, "jezyk": self.jezyk}

    def skrot(self) -> bytes:
        return skrot("openkamil-gosc", self.chwilowy, self.podpis, self.nazwa, self.jezyk)


# --- kod QR -----------------------------------------------------------------------------------------
def klucz_kodu(sekret: bytes, pokoj: str) -> bytes:
    """Klucz powitania: ma go tylko ten, kto zobaczył kod."""
    return _hkdf(sekret, b"", rama("openkamil-kod", str(WERSJA), pokoj))


def _rozmowa_kodu(pokoj: str, gosc: Gosc, komputer: bytes, chwilowy_komputera: bytes) -> bytes:
    return skrot("openkamil-kod-sesja", str(WERSJA), pokoj, gosc.skrot(), komputer, chwilowy_komputera)


def sesja_kodu(
    sekret: bytes, pokoj: str, gosc: Gosc, komputer: ec.EllipticCurvePrivateKey, chwilowy: ec.EllipticCurvePrivateKey
) -> bytes:
    material = _wspolne(komputer, gosc.chwilowy) + _wspolne(chwilowy, gosc.chwilowy)
    return _hkdf(material, sekret, _rozmowa_kodu(pokoj, gosc, publiczny(komputer), publiczny(chwilowy)))


def sesja_kodu_urzadzenia(
    sekret: bytes, pokoj: str, gosc: Gosc, nasz: ec.EllipticCurvePrivateKey, komputer: bytes, chwilowy: bytes
) -> bytes:
    """To samo po stronie urządzenia (przeglądarka liczy to w WebCrypto; tu dla testów i drugiego Kamila)."""
    material = _wspolne(nasz, komputer) + _wspolne(nasz, chwilowy)
    return _hkdf(material, sekret, _rozmowa_kodu(pokoj, gosc, komputer, chwilowy))


# --- cztery cyfry -----------------------------------------------------------------------------------
def zobowiazanie(nr: str, id_komputera: str, komputer: bytes, gosc: Gosc, los: bytes) -> bytes:
    """Role, wersja, numer prośby, komputer, oba klucze i tajna wartość urządzenia."""
    return skrot(
        "openkamil-prosba", str(WERSJA), "urzadzenie", nr, "komputer", id_komputera, komputer, gosc.skrot(), los
    )


@dataclass(frozen=True)
class Uzgodnione:
    sesja: bytes
    cyfry: str


def _uzgodnij(
    material: bytes,
    nr: str,
    id_komputera: str,
    komputer: bytes,
    chwilowy: bytes,
    gosc: Gosc,
    los_u: bytes,
    los_k: bytes,
) -> Uzgodnione:
    zob = zobowiazanie(nr, id_komputera, komputer, gosc, los_u)
    rozmowa = skrot("openkamil-prosba-sesja", str(WERSJA), nr, id_komputera, komputer, chwilowy, gosc.skrot(), zob)
    sol = los_u + los_k
    liczba = int.from_bytes(_hkdf(material, sol, rama("cyfry", rozmowa))[:8], "big")
    return Uzgodnione(_hkdf(material, sol, rama("sesja", rozmowa)), f"{liczba % 10_000:04d}")


def uzgodnij_na_komputerze(
    nr: str,
    id_komputera: str,
    gosc: Gosc,
    los_u: bytes,
    los_k: bytes,
    komputer: ec.EllipticCurvePrivateKey,
    chwilowy: ec.EllipticCurvePrivateKey,
) -> Uzgodnione:
    material = _wspolne(komputer, gosc.chwilowy) + _wspolne(chwilowy, gosc.chwilowy)
    return _uzgodnij(material, nr, id_komputera, publiczny(komputer), publiczny(chwilowy), gosc, los_u, los_k)


def uzgodnij_na_urzadzeniu(
    nr: str,
    id_komputera: str,
    gosc: Gosc,
    los_u: bytes,
    los_k: bytes,
    nasz: ec.EllipticCurvePrivateKey,
    komputer: bytes,
    chwilowy: bytes,
) -> Uzgodnione:
    material = _wspolne(nasz, komputer) + _wspolne(nasz, chwilowy)
    return _uzgodnij(material, nr, id_komputera, komputer, chwilowy, gosc, los_u, los_k)


# --- decyzje podpisane przez zaufane urządzenie -------------------------------------------------------
_DO_PODPISU = "openkamil-decyzja|1|"


def _podpis(klucz: ec.EllipticCurvePrivateKey, tekst: str) -> str:
    r, s = decode_dss_signature(klucz.sign(tekst.encode(), ec.ECDSA(SHA256())))
    return b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def podpisz_dla_konta(klucz: ec.EllipticCurvePrivateKey, co: str, urzadzenie: str, numer: str, mail: str) -> str:
    """Zgoda człowieka przy tym komputerze na usunięcie konta albo zmianę maila. Sprawdza ją `web/konto-worker/zmiany.js`."""
    return _podpis(klucz, f"openkamil-konto|1|{co}|{urzadzenie}|{numer}|{mail}")


def podpisz_zyje(klucz: ec.EllipticCurvePrivateKey, numer: str, decyzja: str, konto: str, od: str) -> str:
    """„Ten komputer jeszcze jest”, a przy prośbie o usunięcie konta także decyzja człowieka przy nim."""
    return _podpis(klucz, f"openkamil-zyje|1|{numer}|{decyzja}|{konto}|{od}")


def podpisz(klucz: ec.EllipticCurvePrivateKey, decyzja: dict) -> str:
    """Tekst w alfabecie, który konto przekazuje bez zmian: `1.<treść>.<podpis>`."""
    tresc = b64(json.dumps(decyzja, separators=(",", ":"), ensure_ascii=False).encode())
    return f"1.{tresc}.{_podpis(klucz, _DO_PODPISU + tresc)}"


def przeczytaj_decyzje(tekst: object) -> tuple[dict, str, bytes]:
    """Treść bez sprawdzenia podpisu: z niej wiadomo, czyim kluczem sprawdzić (`sprawdz_podpis`)."""
    czesci = tekst.split(".") if isinstance(tekst, str) and len(tekst) <= 4000 else []
    if len(czesci) != 3 or czesci[0] != "1":
        raise Zle("decyzja")
    try:
        d = json.loads(z_b64(czesci[1]))
    except ValueError:
        raise Zle("decyzja") from None
    if not isinstance(d, dict):
        raise Zle("decyzja")
    return d, czesci[1], z_b64(czesci[2], 64)


def podpis_pasuje(klucz: bytes, tresc: str, podpis: bytes) -> bool:
    r, s = int.from_bytes(podpis[:32], "big"), int.from_bytes(podpis[32:], "big")
    try:
        z_publicznego(klucz).verify(encode_dss_signature(r, s), (_DO_PODPISU + tresc).encode(), ec.ECDSA(SHA256()))
    except (InvalidSignature, Zle):
        return False
    return True
