"""Skrzynki pocztowe właściciela: adres, serwery IMAP/SMTP i hasło do aplikacji albo token OAuth (oauth.py).

Plik `poczta/konta.json` w katalogu danych (prawa 0600). Hasło jest w nim zaszyfrowane AES-256-GCM kluczem z pliku
`poczta/klucz` (też 0600), z adresem skrzynki jako danymi powiązanymi, więc hasła nie da się przenieść do innego
wpisu. Na naszym serwerze klucz jest poza katalogiem danych (klucz_serwera.py). Hasło czyta tylko `imap.py` przy łączeniu; `Konto` go nie zawiera, więc nie trafi do modelu ani do API.

Skrzynka należy do właściciela konta Kamila: narzędzia poczty działają tylko w jego zleceniach (aplikacja albo
jego wiadomości w Slacku/Teams), nigdy dla innych osób z zespołu.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil import klucz_serwera
from openkamil.config import ustawienia
from openkamil.czego_brakuje import INNA_SKRZYNKA, POCZTA
from openkamil.pamiec import WLASCICIEL, BladPamieci

AUTH = ("haslo", "google", "microsoft")
OSOBA_KAMILA = "kamil"  # skrzynka samego Kamila: przychodzą na nią zlecenia (kanaly/email_kanal.py)
TLS = ("ssl", "starttls", "brak")  # „brak” tylko dla serwera na tym komputerze (testy, mostek pocztowy)
LOKALNE = {"127.0.0.1", "localhost", "::1"}
_ADRES = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z0-9-]{2,63}$|^[^@\s<>\"']{1,64}@localhost$")
_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^::1$")

_blokada = threading.Lock()


class BladSkrzynki(BladPamieci):
    """Skrzynka nie działa. `krok` mówi, kto to naprawi: „zaloguj” (człowiek, jeszcze raz),
    „wlacz” (dostęp dla innych programów jest wyłączony, ponowne logowanie nic nie da),
    „poczekaj” (serwer albo sieć), „serwery” (nie znamy adresów serwerów). `stan` to samo, co jest nie tak ze
    skrzynką, bez losu wysyłanego maila: na ekran ustawień."""

    def __init__(self, tekst: str, krok: str, stan: str | None = None) -> None:
        super().__init__(tekst, nie_ruszylo=True)  # powstaje przy łączeniu i logowaniu, zanim cokolwiek wyjdzie
        self.krok = krok
        self.stan = stan or tekst
        # Kiedy warto spróbować znowu (siec.za_ile). Po złym haśle rzadziej, bo częste próby blokują konto.
        self.czekaj = 60 if krok == "poczekaj" else 300


_WYLACZONY = re.compile(
    r"\b(?:is|been|are) disabled\b|\bnot enabled\b|\bcontact your (?:domain )?administrator\b", re.I
)


def dostep_wylaczony(odpowiedz: object) -> bool:
    """Serwer odmówił, bo dostęp dla programów jest wyłączony w ustawieniach poczty, a nie przez złe hasło.
    Np. Microsoft 365 „535 5.7.139 … SmtpClientAuthentication is disabled for the Tenant”, Gmail „not enabled for
    IMAP use”."""
    return bool(_WYLACZONY.search(str(odpowiedz)))


@dataclass(frozen=True)
class Konto:
    """Skrzynka bez hasła: to można pokazać w aplikacji i modelowi."""

    id: str
    adres: str
    nazwa: str  # imię i nazwisko w polu „Od”
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    login: str
    tls: str = "ssl"  # IMAP: ssl (993) albo starttls (143)
    osoba: str = WLASCICIEL
    podpis: str = ""
    smtp_tls: str = ""  # SMTP: ssl (465) albo starttls (587); puste: jak IMAP
    auth: str = (
        "haslo"  # haslo (hasło do aplikacji) | google | microsoft (OAuth, oauth.py; sekret to token odświeżania)
    )

    @property
    def tls_smtp(self) -> str:
        return self.smtp_tls or self.tls

    def opis(self) -> str:
        return f"{self.adres} ({self.imap_host})"


def _katalog() -> Path:
    k = ustawienia().katalog_danych / "poczta"
    k.mkdir(parents=True, exist_ok=True)
    return k


def _zapisz_plik(sciezka: Path, dane: bytes) -> None:
    tmp = sciezka.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(dane)
    os.chmod(tmp, 0o600)
    os.replace(tmp, sciezka)


def _klucz() -> bytes:
    if (k := klucz_serwera.klucz()) is not None:
        return k
    p = _katalog() / "klucz"
    if p.exists():
        k = p.read_bytes()
        if len(k) == 32:
            return k
    k = AESGCM.generate_key(bit_length=256)
    _zapisz_plik(p, k)
    return k


def _szyfruj(adres: str, haslo: str) -> str:
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(_klucz()).encrypt(nonce, haslo.encode(), adres.encode())).decode()


def _odszyfruj(adres: str, dane: str) -> str:
    surowe = base64.b64decode(dane)
    try:
        return AESGCM(_klucz()).decrypt(surowe[:12], surowe[12:], adres.encode()).decode()
    except InvalidTag:
        raise BladSkrzynki(
            f"Hasło do skrzynki {adres} nie daje się odczytać (zmieniony klucz). Dodaj skrzynkę jeszcze raz.", "zaloguj"
        ) from None


def _wczytaj() -> dict:
    p = _katalog() / "konta.json"
    if not p.exists():
        return {"konta": []}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {"konta": []}
    return d if isinstance(d.get("konta"), list) else {"konta": []}


def _zapisz(d: dict) -> None:
    _zapisz_plik(_katalog() / "konta.json", json.dumps(d, ensure_ascii=False, indent=1).encode())


def _konto(w: dict) -> Konto:
    pola = {k: w[k] for k in Konto.__dataclass_fields__ if k in w}
    return Konto(**pola)


def sprawdz(k: Konto) -> None:
    """Dane skrzynki bez łączenia: adres, hosty, porty, szyfrowanie."""
    if not _ADRES.match(k.adres):
        raise BladPamieci("adres skrzynki: np. biuro@firma.pl")
    for host, port in ((k.imap_host, k.imap_port), (k.smtp_host, k.smtp_port)):
        if not _HOST.match(host or ""):
            raise BladPamieci(f"serwer: sama nazwa, np. imap.firma.pl (jest „{host}”)")
        if not 0 < int(port) < 65536:
            raise BladPamieci(f"port {port}: liczba od 1 do 65535")
    if k.tls not in TLS or k.tls_smtp not in TLS:
        raise BladPamieci("szyfrowanie: ssl, starttls albo brak")
    if (k.tls == "brak" and k.imap_host not in LOKALNE) or (k.tls_smtp == "brak" and k.smtp_host not in LOKALNE):
        raise BladPamieci("bez szyfrowania tylko serwer na tym komputerze; hasło nie pójdzie jawnie przez sieć")
    if k.auth not in AUTH:
        raise BladPamieci("logowanie: haslo, google albo microsoft")
    if not k.login.strip():
        raise BladPamieci("login: zwykle cały adres e-mail")


def nowe_id(adres: str) -> str:
    baza = re.sub(r"[^a-z0-9]+", "-", adres.lower()).strip("-")[:40] or "skrzynka"
    return f"{baza}-{secrets.token_hex(3)}"


def dodaj(k: Konto, haslo: str) -> Konto:
    """Zapisuje skrzynkę. Ten sam adres tej samej osoby: nowe logowanie do jej skrzynki. Ten sam adres innej osoby (np.
    wspólne biuro@): osobne podłączenie, każda ma własne hasło, podpis i id. Hasła nie zwraca i nie loguje."""
    sprawdz(k)
    if not haslo or len(haslo) > (1000 if k.auth == "haslo" else 8000):
        raise BladPamieci("hasło do aplikacji: od 1 do 1000 znaków")
    with _blokada:
        d = _wczytaj()
        czyje = {_konto(w).osoba: w for w in d["konta"] if w["adres"].lower() == k.adres.lower()}
        if k.osoba == WLASCICIEL and OSOBA_KAMILA in czyje:
            raise BladPamieci(
                "To jest skrzynka Kamila, na którą przychodzą zlecenia. Podłącz inną albo najpierw usuń tę w „Skrzynka Kamila”."
            )
        stare = czyje.get(k.osoba)
        if stare is not None:
            # Ponowne logowanie podaje tylko adres i hasło: podpis i nazwa nadawcy zostają takie, jak były.
            zostaje = {p: stare.get(p) or "" for p in ("podpis", "nazwa") if not getattr(k, p)}
            k = Konto(**{**asdict(k), **zostaje, "id": stare["id"]})
            d["konta"].remove(stare)
        d["konta"].append({**asdict(k), "haslo": _szyfruj(k.adres, haslo)})
        _zapisz(d)
    return k


def usun(id_: str, osoba: str | None = None) -> bool:
    """Z `osoba`: tylko jej skrzynka. Cudza zostaje i odpowiedź jest taka, jakby jej nie było."""
    with _blokada:
        d = _wczytaj()
        zostaja = [w for w in d["konta"] if w["id"] != id_ or osoba not in (None, _konto(w).osoba)]
        if len(zostaja) == len(d["konta"]):
            return False
        _zapisz({**d, "konta": zostaja})
        return True


def lista(osoba: str | None = WLASCICIEL) -> list[Konto]:
    with _blokada:
        konta = [_konto(w) for w in _wczytaj()["konta"]]
    return [k for k in konta if osoba is None or k.osoba == osoba]


def konto(id_or_adres: str | None, osoba: str = WLASCICIEL) -> Konto:
    """Skrzynka po id, adresie albo nazwie firmy; bez wskazania jedyna (albo pierwsza) skrzynka osoby."""
    konta = lista(osoba)
    if not konta:
        raise BladPamieci(
            "Nie ma podłączonej skrzynki. Właściciel doda ją w aplikacji: Ustawienia → Aplikacje i poczta.",
            brak=POCZTA,
        )
    if not id_or_adres:
        return konta[0]
    w = id_or_adres.strip().lower()
    for k in konta:
        if w in (k.id.lower(), k.adres.lower()):
            return k
    from openkamil.poczta import ktora

    if k := ktora.po_nazwie(konta, id_or_adres):  # „Firma A” zamiast adresu
        return k
    raise BladPamieci("Nie ma takiej skrzynki. Podłączone: " + ", ".join(k.adres for k in konta), brak=INNA_SKRZYNKA)


def haslo(k: Konto) -> str:
    """Tylko dla połączenia z serwerem (imap.py). Nigdy do wyniku narzędzia ani odpowiedzi API."""
    with _blokada:
        w = next((w for w in _wczytaj()["konta"] if w["id"] == k.id), None)
    if w is None:
        raise BladPamieci("Skrzynka została usunięta.", brak=INNA_SKRZYNKA)
    return _odszyfruj(w["adres"], w["haslo"])


def ustaw_sekret(k: Konto, sekret: str) -> None:
    """Nowy token odświeżania (Microsoft wymienia go przy odświeżeniu). Reszta skrzynki bez zmian."""
    with _blokada:
        d = _wczytaj()
        w = next((w for w in d["konta"] if w["id"] == k.id), None)
        if w is None:
            raise BladPamieci("Skrzynka została usunięta.", brak=INNA_SKRZYNKA)
        w["haslo"] = _szyfruj(w["adres"], sekret)
        _zapisz(d)


def zmien(id_: str, *, podpis: str | None = None, nazwa: str | None = None, domyslna: bool = False) -> Konto:
    """Podpis pod mailami albo nazwa nadawcy w polu „Od”. None: bez zmian, pusty: usuwa. Hasła nie rusza. `domyslna`:
    skrzynka idzie na początek, a pierwszą bierze program, gdy nikt żadnej nie wskazał (wyniki stałych zadań). W rozmowie
    Kamil przy kilku skrzynkach dalej pyta."""
    from openkamil.poczta import podpis as podpisy

    nowe = {}
    if podpis is not None:
        nowe["podpis"] = podpisy.czysty(podpis)
    if nazwa is not None:
        nowe["nazwa"] = " ".join(nazwa.split())[:120]
    with _blokada:
        d = _wczytaj()
        w = next((w for w in d["konta"] if w["id"] == id_), None)
        if w is None:
            raise BladPamieci("Skrzynka została usunięta.")
        w.update(nowe)
        if domyslna:
            d["konta"] = [w, *(x for x in d["konta"] if x is not w)]
        _zapisz(d)
        return _konto(w)


def adresy(osoba: str = WLASCICIEL) -> set[str]:
    return {k.adres.lower() for k in lista(osoba)}
