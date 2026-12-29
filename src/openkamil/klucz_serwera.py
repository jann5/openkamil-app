"""Klucz do haseł na serwerze: leży na maszynie, ale poza danymi Kamila, więc same dane (dysk, kopia) nic nie zdradzą.

Plik zakłada opiekun serwera i podaje kontenerowi tylko do odczytu, a ścieżkę w OPENKAMIL_PLIK_KLUCZA_DANYCH. Tym kluczem
Kamil szyfruje hasła i tokeny skrzynek, baz i aplikacji oraz całe pliki z `PLIKI` (tokeny Slacka, klucze urządzeń).

Na komputerze człowieka tej ścieżki nie ma: pliki mają tę samą treść co zawsze, a klucz daje pęk kluczy albo plik obok."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from openkamil.config import ustawienia

# Pliki z katalogu danych, w których token albo klucz stoi wprost w treści. Na serwerze szyfrowane w całości.
PLIKI = (
    "slack.json",
    "slack_centrala.json",
    "teams_centrala.json",
    "telefon.json",
    "urzadzenia.json",
    "drugie_komputery.json",
    "moje_komputery.json",
    "vapid.pem",
    "zaczep.json",
    "kalendarze.json",  # tajne adresy kalendarzy (kalendarz_adres.py)
)
KONTROLNY = "klucz-kontrolny"  # po nim widać, że podano inny klucz niż ten, którym zaszyfrowano dane
_ZNAK = b"OKS1"

_NIE_TWORZE = (
    "Kamil nie tworzy nowego klucza, bo stare hasła i tokeny byłyby nie do odczytania. Co dalej: przywróć ten plik z kopii "
    "klucza tego serwera i uruchom Kamila jeszcze raz."
)


class BladKlucza(RuntimeError):
    """Zdanie dla opiekuna serwera. Celowo nie ValueError: kto czyta plik, bierze ValueError za „nie ma jeszcze danych”
    i zacząłby od nowa, z nowym pokojem i bez sparowanych urządzeń."""

    kod = 77  # kod wyjścia serwera, obok tych z przyczyna_startu.KODY


def klucz() -> bytes | None:
    """32 bajty z pliku od opiekuna. None: to nie jest serwer z takim plikiem."""
    p = ustawienia().plik_klucza_danych
    if p is None:
        return None
    try:
        k = p.read_bytes()
    except FileNotFoundError:
        raise BladKlucza(f"Brakuje pliku z kluczem do haseł: {p}. {_NIE_TWORZE}") from None
    except OSError as e:
        raise BladKlucza(
            f"Nie mogę odczytać pliku z kluczem do haseł: {p} ({e.strerror}). Co dalej: sprawdź, czy to zwykły plik i czy "
            "może go czytać użytkownik, na którym działa Kamil, i uruchom Kamila jeszcze raz."
        ) from None
    if len(k) != 32:
        raise BladKlucza(f"Plik z kluczem do haseł {p} jest uszkodzony: ma {len(k)} bajtów zamiast 32. {_NIE_TWORZE}")
    return k


def _aad(nazwa: str) -> bytes:
    return f"openkamil-plik:{nazwa}".encode()


def _zaszyfruj(k: bytes, nazwa: str, dane: bytes) -> bytes:
    nonce = os.urandom(12)
    return _ZNAK + nonce + AESGCM(k).encrypt(nonce, dane, _aad(nazwa))


def _odszyfruj(k: bytes, plik: Path, dane: bytes) -> bytes:
    poczatek = len(_ZNAK)
    try:
        return AESGCM(k).decrypt(dane[poczatek : poczatek + 12], dane[poczatek + 12 :], _aad(plik.name))
    except (InvalidTag, ValueError):
        raise BladKlucza(
            f"Klucz do haseł nie pasuje do danych Kamila: nie otwiera pliku {plik.name}. Danych nie zmieniam. Co dalej: "
            "podaj klucz, który był na tym serwerze, gdy powstały te dane, albo przywróć dane i klucz z tej samej kopii."
        ) from None


def czytaj(plik: Path) -> bytes:
    """Treść pliku z `PLIKI`. Brak pliku to zwykły OSError."""
    dane = plik.read_bytes()
    k = klucz()
    return _odszyfruj(k, plik, dane) if k is not None and dane.startswith(_ZNAK) else dane


def zapisz(plik: Path, dane: bytes) -> None:
    """Cały plik naraz, z prawami tylko dla konta, na którym działa Kamil."""
    k = klucz()
    if k is not None:
        dane = _zaszyfruj(k, plik.name, dane)
    plik.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=plik.parent, prefix=f".{plik.stem}-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dane)
        os.chmod(tmp, 0o600)
        os.replace(tmp, plik)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def przy_starcie() -> None:
    """Zanim cokolwiek ruszy: klucz jest i pasuje do danych, a tajne pliki sprzed klucza są już zaszyfrowane."""
    if klucz() is None:
        return
    katalog = ustawienia().katalog_danych
    obecne = [p for n in PLIKI if (p := katalog / n).is_file()]
    kontrolny = katalog / KONTROLNY
    # Najpierw samo sprawdzanie wszystkiego: zły klucz niczego nie zmienia.
    tresci = {p: czytaj(p) for p in obecne}
    if kontrolny.exists():
        czytaj(kontrolny)
    else:
        zapisz(kontrolny, b"")
    for p, tresc in tresci.items():
        if not p.read_bytes().startswith(_ZNAK):
            zapisz(p, tresc)
