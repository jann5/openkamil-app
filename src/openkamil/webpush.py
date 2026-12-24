"""Powiadomienia na telefon (Web Push): komputer wysyła je wprost do usługi push przeglądarki telefonu.

- Przekaźnik OpenKamil w ogóle w tym nie uczestniczy. Komputer ma własny klucz VAPID (RFC 8292), a telefon przy włączaniu
  powiadomień dostaje jego klucz publiczny i przysyła zaszyfrowaną wiadomością od Kamila własną subskrypcję.
- Treść powiadomienia jest szyfrowana kluczami z subskrypcji telefonu (RFC 8291, aes128gcm), więc usługa push (Google,
  Apple, Mozilla, Microsoft) widzi tylko, że do tego telefonu coś przyszło. W treści jest tylko „Kamil skończył” albo
  „Kamil czeka na Twoją zgodę”; szczegóły telefon pokazuje po otwarciu, już przez zaszyfrowany przekaźnik.
- Klucz prywatny VAPID leży tylko w katalogu danych tego komputera (plik z uprawnieniami 0600), nigdy w repozytorium.
- Adres subskrypcji pochodzi od telefonu, więc przyjmujemy tylko HTTPS do znanych usług push (bez przekierowań):
  telefon nie może kazać komputerowi łączyć się z dowolnym adresem.
Bez nowych zależności: wystarcza `cryptography`.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from openkamil import klucz_serwera

log = logging.getLogger(__name__)

PLIK_KLUCZA = "vapid.pem"
KONTAKT_VAPID = "https://openkamil.com"  # „sub” w VAPID: kontakt dla usługi push (adres strony, bez danych osoby)
# Usługi push przeglądarek: Chrome i Edge na Androidzie (FCM), Firefox, Safari na iOS i macOS, Edge na Windows.
USLUGI_PUSH = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)
MAX_TRESC_PUSH = 2000  # usługi push biorą do ok. 4 KB; nasza treść to jedno zdanie
WAZNOSC_S = 24 * 3600  # jak długo usługa push trzyma powiadomienie dla wyłączonego telefonu
CZAS_VAPID_S = 12 * 3600  # ważność tokenu VAPID (najwyżej 24 h)
LIMIT_CZASU_S = 10


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _z_b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _punkt(klucz: ec.EllipticCurvePublicKey) -> bytes:
    return klucz.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def adres_dozwolony(endpoint: object) -> bool:
    """Tylko HTTPS (domyślny port) do znanej usługi push i jej subdomen."""
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    try:
        u = urlsplit(endpoint)
        host = (u.hostname or "").lower()
        port = u.port
    except ValueError:
        return False
    if u.scheme != "https" or u.username or u.password or port not in (None, 443):
        return False
    return any(host == s or host.endswith("." + s) for s in USLUGI_PUSH)


def czysta_subskrypcja(s: object) -> dict | None:
    """Subskrypcja z niezaufanego źródła (telefon): adres + dwa klucze w poprawnym kształcie, albo None."""
    if not isinstance(s, dict) or not adres_dozwolony(s.get("endpoint")):
        return None
    klucze = s.get("keys")
    if not isinstance(klucze, dict):
        return None
    try:
        p256dh, auth = _z_b64(str(klucze.get("p256dh", ""))), _z_b64(str(klucze.get("auth", "")))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)  # musi leżeć na krzywej P-256
    except ValueError:
        return None
    if len(p256dh) != 65 or len(auth) != 16:
        return None
    return {"endpoint": s["endpoint"], "p256dh": _b64(p256dh), "auth": _b64(auth)}


def zaszyfruj(
    tresc: bytes,
    p256dh: bytes,
    auth: bytes,
    *,
    efemeryczny: ec.EllipticCurvePrivateKey | None = None,
    sol: bytes | None = None,
) -> bytes:
    """Treść w formacie aes128gcm z RFC 8291 (jeden rekord): nagłówek (sól, rozmiar rekordu, klucz serwera) i szyfrogram.
    Klucz efemeryczny i sól są losowe; parametry służą tylko testowi z przykładu z RFC."""
    if len(tresc) > MAX_TRESC_PUSH:
        raise ValueError("Treść powiadomienia jest za długa.")
    klucz = efemeryczny or ec.generate_private_key(ec.SECP256R1())
    sol = sol or os.urandom(16)
    ua = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    wspolny = klucz.exchange(ec.ECDH(), ua)
    publiczny = _punkt(klucz.public_key())
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + p256dh + publiczny).derive(wspolny)
    cek = HKDF(hashes.SHA256(), 16, sol, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, sol, b"Content-Encoding: nonce\x00").derive(ikm)
    szyfrogram = AESGCM(cek).encrypt(nonce, tresc + b"\x02", None)  # 0x02: koniec ostatniego rekordu
    return sol + (4096).to_bytes(4, "big") + bytes([len(publiczny)]) + publiczny + szyfrogram


class WebPush:
    """Klucz VAPID tego komputera i wysyłka powiadomień. Błąd sieci nie przerywa pracy Kamila: wysyłka jest „jak się uda”."""

    def __init__(self, katalog: Path):
        self.plik = Path(katalog) / PLIK_KLUCZA
        self._klucz: ec.EllipticCurvePrivateKey | None = None

    def _wczytaj(self) -> ec.EllipticCurvePrivateKey:
        if self._klucz is None:
            try:
                k = serialization.load_pem_private_key(klucz_serwera.czytaj(self.plik), None)
                if not isinstance(k, ec.EllipticCurvePrivateKey) or k.curve.name != "secp256r1":
                    raise ValueError("zły rodzaj klucza")
            except (OSError, ValueError):
                k = ec.generate_private_key(ec.SECP256R1())
                self._zapisz(k)
            self._klucz = k
        return self._klucz

    def _zapisz(self, k: ec.EllipticCurvePrivateKey) -> None:
        pem = k.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        klucz_serwera.zapisz(self.plik, pem)

    def klucz_publiczny(self) -> str:
        """Klucz serwera aplikacji (applicationServerKey) dla telefonu: punkt P-256, base64url."""
        return _b64(_punkt(self._wczytaj().public_key()))

    def _naglowek_vapid(self, endpoint: str, teraz: float | None = None) -> str:
        u = urlsplit(endpoint)
        naglowek = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        tresc = _b64(
            json.dumps(
                {
                    "aud": f"{u.scheme}://{u.netloc}",
                    "exp": int((teraz or time.time()) + CZAS_VAPID_S),
                    "sub": KONTAKT_VAPID,
                },
                separators=(",", ":"),
            ).encode()
        )
        r, s = decode_dss_signature(self._wczytaj().sign(f"{naglowek}.{tresc}".encode(), ec.ECDSA(hashes.SHA256())))
        token = f"{naglowek}.{tresc}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        return f"vapid t={token}, k={self.klucz_publiczny()}"

    def wyslij(self, sub: dict, tresc: dict, *, pilne: bool = False) -> str:
        """Wysyła powiadomienie. Zwraca: „ok”, „wygasla” (usługa push mówi, że telefon już go nie chce: subskrypcję
        trzeba usunąć) albo „blad” (chwilowy kłopot, subskrypcja zostaje)."""
        s = czysta_subskrypcja(
            {"endpoint": sub.get("endpoint"), "keys": {"p256dh": sub.get("p256dh"), "auth": sub.get("auth")}}
        )
        if s is None:
            return "wygasla"
        dane = zaszyfruj(json.dumps(tresc, ensure_ascii=False).encode(), _z_b64(s["p256dh"]), _z_b64(s["auth"]))
        req = urllib.request.Request(  # noqa: S310 (HTTPS do znanych usług push, sprawdzone wyżej)
            s["endpoint"],
            data=dane,
            method="POST",
            headers={
                "Authorization": self._naglowek_vapid(s["endpoint"]),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(WAZNOSC_S),
                "Urgency": "high" if pilne else "normal",
            },
        )
        try:
            with _otwieracz.open(req, timeout=LIMIT_CZASU_S) as r:
                return "ok" if 200 <= r.status < 300 else "blad"
        except urllib.error.HTTPError as e:
            log.info("webpush: usługa push odpowiedziała %s", e.code)
            return "wygasla" if e.code in (404, 410) else "blad"
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.info("webpush: brak połączenia z usługą push (%s)", type(e).__name__)
            return "blad"


class _BezPrzekierowan(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # noqa: ANN002, ANN003
        return None


_otwieracz = urllib.request.build_opener(_BezPrzekierowan)
