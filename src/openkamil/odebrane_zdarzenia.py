"""Zdarzenia z przekaźnika, które Kamil już ma u siebie: najpierw zapis, potem potwierdzenie, na końcu praca.

Przekaźnik trzyma zdarzenie, aż dostanie `odebrane` z jego numerem, a po zerwanym połączeniu wysyła je jeszcze raz
(deploy/przekaznik/przekaznik.js). Tutaj:
- potwierdzamy dopiero to, co jest na dysku. Gdy zapis się nie uda, nic nie rusza, a zdarzenie czeka w przekaźniku;
- numer zostaje na dysku dłużej, niż trwa kolejka przekaźnika, więc powtórka po restarcie też nic nie robi drugi raz;
- treść jest zaszyfrowana i znika, gdy tylko Kamil zdarzenie przerobi;
- aplikacja zamknięta w połowie dokańcza przy następnym połączeniu to, czego nie zaczęła. To, co zaczęła, powtarza tylko
  wtedy, gdy powtórka niczego nie zrobi dwa razy (`powtarzalne`: wiadomości, które dziennik rozmowy zna po numerze).
  Kliknięcia, zgody i polecenia nie ruszają drugi raz.

Starszy przekaźnik nie nadaje numerów: takie zdarzenie idzie do pracy od razu, jak dotąd.
Osobny plik na tym komputerze, poza kopią systemu, jak odebrane wiadomości ze Slacka."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger(__name__)

FOLDER, PLIK, WERSJA = "odebrane_zdarzenia", "zdarzenia.db", 1
UMIE = "potwierdzenia"  # tak aplikacja mówi przekaźnikowi (`umie=`), że potwierdza odbiór
ZAPISANA = "openkamil_zapisana"  # klucz w kontekście Bolta: co zawołać, gdy wiadomość jest już w dzienniku rozmowy
NUMERY_S = 32 * 24 * 3600  # prośba czeka w przekaźniku do 30 dni
TRESC_S = 3 * 24 * 3600  # niedokończone zdarzenie starsze niż tyle przepada, jak w kolejce przekaźnika
PROB = 3  # tyle razy zaczynamy zdarzenie, przy którym aplikacja się zamyka
PORZADKI_S = 3600.0
MAX_NUMER, MAX_ULOTNYCH = 64, 2000
CZEKA, W_TOKU, GOTOWE = 0, 1, 2

_UKLAD = """
CREATE TABLE IF NOT EXISTS zdarzenia (
  nr TEXT PRIMARY KEY, skad TEXT, stan INTEGER, powtarzalne INTEGER, proby INTEGER, kiedy REAL, tresc BLOB);
CREATE INDEX IF NOT EXISTS zdarzenia_stan ON zdarzenia (skad, stan);
"""

_lock = threading.RLock()
_pliki: dict[Path, sqlite3.Connection] = {}
_porzadki: dict[Path, float] = {}


def _db(plik: Path) -> sqlite3.Connection:
    from openkamil.kanaly.slack_odebrane import _poza_kopia_systemu

    if (db := _pliki.get(plik)) is not None:
        if plik.exists():
            _posprzataj(plik, db)
            return db
        _zamknij(plik)
    plik.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _poza_kopia_systemu(plik.parent)
    for proba in (1, 2):
        os.close(os.open(plik, os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(plik, check_same_thread=False, isolation_level=None)
        try:
            db.execute("PRAGMA secure_delete=ON")  # przerobiona treść nie zostaje w wolnym miejscu pliku
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, WERSJA):
                raise sqlite3.DatabaseError("inny układ")
            db.executescript(_UKLAD)
            db.execute(f"PRAGMA user_version={WERSJA}")
            break
        except sqlite3.OperationalError:  # brak miejsca, zajęty plik: numerów nie wolno zgubić
            db.close()
            raise
        except sqlite3.DatabaseError:
            db.close()
            if proba == 2:
                raise
            log.warning("zdarzenia z przekaźnika: zapisu nie da się użyć, zaczynam od nowa")
            plik.unlink(missing_ok=True)
    _pliki[plik] = db
    _porzadki.pop(plik, None)
    _posprzataj(plik, db)
    return db


def _zamknij(plik: Path) -> None:
    if (db := _pliki.pop(plik, None)) is not None:
        db.close()


def _posprzataj(plik: Path, db: sqlite3.Connection) -> None:
    teraz = time.time()
    if 0 <= teraz - _porzadki.get(plik, 0.0) < PORZADKI_S:
        return
    _porzadki[plik] = teraz
    db.execute("DELETE FROM zdarzenia WHERE kiedy < ?", (teraz - NUMERY_S,))
    db.execute("UPDATE zdarzenia SET stan=?, tresc=NULL WHERE stan<>? AND kiedy < ?", (GOTOWE, GOTOWE, teraz - TRESC_S))


def _zaszyfruj(nr: str, m: dict) -> bytes:
    from openkamil.bazy.polaczenia import _klucz

    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_klucz()).encrypt(
        nonce, json.dumps(m, ensure_ascii=False).encode(), f"zdarzenie:{nr}".encode()
    )


def _odszyfruj(nr: str, b: bytes) -> dict:
    from openkamil.bazy.polaczenia import _klucz

    return json.loads(AESGCM(_klucz()).decrypt(b[:12], b[12:], f"zdarzenie:{nr}".encode()))


def numer(m: dict) -> str | None:
    """Trwały numer zdarzenia z przekaźnika. None: starszy przekaźnik albo aplikacja, która nie potwierdza."""
    nr = m.get("nr")
    return nr if isinstance(nr, str) and 0 < len(nr) <= MAX_NUMER else None


class Odebrane:
    """Zdarzenia jednego połączenia z przekaźnikiem (`skad`: slack, teams, zaczep albo telefon).
    `wyslij`: oddaje wiadomość przekaźnikowi. Niewysłane potwierdzenie nic nie psuje: zdarzenie przyjdzie jeszcze raz."""

    def __init__(self, katalog: Path | str, skad: str, wyslij: Callable[[dict], object]):
        self.plik = Path(katalog) / FOLDER / PLIK
        self.skad, self._wyslij = skad, wyslij
        self._ulotne: OrderedDict[str, None] = OrderedDict()
        self._wznowione = False

    def przyjmij(self, m: dict, *, powtarzalne: bool = False, ulotne: bool = False, tresc: bool = True) -> bool:
        """Zapisuje i potwierdza zdarzenie. True: jest nowe, więc wołający robi je teraz, a na końcu woła `koniec`.

        `ulotne`: pytanie o stan albo ruch w oknie na żywo, po restarcie bez znaczenia: numer tylko w pamięci.
        `tresc=False`: zdarzenie już przerobione, zostaje sam numer (instalacja niesie token bota)."""
        nr = numer(m)
        if nr is None:
            return True
        if ulotne:
            nowe = nr not in self._ulotne
            self._ulotne[nr] = None
            while len(self._ulotne) > MAX_ULOTNYCH:
                self._ulotne.popitem(last=False)
            self._potwierdz(nr)
            return nowe
        try:
            with _lock:
                nowe = self._zapisz(nr, m if tresc else None, powtarzalne)
        except Exception:  # noqa: BLE001  (dysk): bez potwierdzenia zdarzenie zostaje w przekaźniku
            log.warning("zdarzenia z przekaźnika (%s): nie zapisałem, czeka dalej", self.skad, exc_info=True)
            return False
        self._potwierdz(nr)
        return nowe and tresc and self._zacznij(nr)

    def _potwierdz(self, nr: str) -> None:
        self._wyslij({"typ": "odebrane", "nr": nr})

    def _zapisz(self, nr: str, m: dict | None, powtarzalne: bool) -> bool:
        wiersz = (
            nr,
            self.skad,
            GOTOWE if m is None else CZEKA,
            int(powtarzalne),
            time.time(),
            None if m is None else _zaszyfruj(nr, m),
        )
        return (
            _db(self.plik)
            .execute(
                "INSERT INTO zdarzenia (nr, skad, stan, powtarzalne, proby, kiedy, tresc) VALUES (?,?,?,?,0,?,?) "
                "ON CONFLICT (nr) DO NOTHING",
                wiersz,
            )
            .rowcount
            == 1
        )

    def _zacznij(self, nr: str) -> bool:
        """Zapis „zaczęte” jest przed pracą, więc po nagłym zamknięciu wiadomo, czego nie wolno powtórzyć."""
        try:
            with _lock:
                _db(self.plik).execute("UPDATE zdarzenia SET stan=?, proby=proby+1 WHERE nr=?", (W_TOKU, nr))
            return True
        except Exception:  # noqa: BLE001
            log.warning("zdarzenia z przekaźnika (%s): ruszy po restarcie", self.skad, exc_info=True)
            return False

    def koniec(self, m: dict) -> None:
        """Zdarzenie przerobione: treść znika, numer zostaje."""
        if (nr := numer(m)) is None or nr in self._ulotne:
            return
        self._bezpiecznie("UPDATE zdarzenia SET stan=?, tresc=NULL WHERE nr=?", (GOTOWE, nr))

    def do_wznowienia(self) -> Iterator[dict]:
        """Raz na uruchomienie aplikacji: zdarzenia sprzed zamknięcia, w kolejności przyjścia. Każde jest oznaczone jako
        zaczęte dopiero wtedy, gdy na nie pora."""
        if self._wznowione:
            return
        self._wznowione = True
        try:
            with _lock:
                db = _db(self.plik)
                db.execute(
                    "UPDATE zdarzenia SET stan=?, tresc=NULL WHERE skad=? AND stan=? AND (powtarzalne=0 OR proby>=?)",
                    (GOTOWE, self.skad, W_TOKU, PROB),
                )
                q = "SELECT nr, tresc FROM zdarzenia WHERE skad=? AND stan<>? ORDER BY rowid"
                wiersze = db.execute(q, (self.skad, GOTOWE)).fetchall()
        except Exception:  # noqa: BLE001
            log.warning("zdarzenia z przekaźnika (%s): nie wznowiłem", self.skad, exc_info=True)
            return
        if wiersze:
            log.info("zdarzenia z przekaźnika (%s): dokańczam %d sprzed zamknięcia", self.skad, len(wiersze))
        for nr, b in wiersze:
            try:
                m = _odszyfruj(nr, b)
            except (InvalidTag, ValueError, TypeError):  # inny klucz: treści już nikt nie przeczyta
                self.koniec({"nr": nr})
                continue
            if self._zacznij(nr):
                yield {**m, "z_kolejki": True}

    def porzuc(self) -> None:
        """Slack odłączony albo zgoda cofnięta: niedokończonych zdarzeń nikt już nie zrobi. Numery zostają."""
        if self.plik.exists():
            self._bezpiecznie(
                "UPDATE zdarzenia SET stan=?, tresc=NULL WHERE skad=? AND stan<>?", (GOTOWE, self.skad, GOTOWE)
            )

    def _bezpiecznie(self, sql: str, dane: tuple) -> None:
        try:
            with _lock:
                _db(self.plik).execute(sql, dane)
        except Exception:  # noqa: BLE001  (treść zniknie przy porządkach)
            log.warning("zdarzenia z przekaźnika (%s)", self.skad, exc_info=True)


def zapomnij() -> None:
    """„Usuń moje dane”: znika każda treść. Same numery (losowe) zostają, żeby nic nie zadziałało drugi raz."""
    from openkamil.config import ustawienia

    plik = Path(ustawienia().katalog_danych) / FOLDER / PLIK
    if not plik.exists():
        return
    with _lock:
        try:
            _db(plik).execute("UPDATE zdarzenia SET stan=?, tresc=NULL WHERE stan<>?", (GOTOWE, GOTOWE))
        except Exception:  # noqa: BLE001
            log.warning("zdarzenia z przekaźnika: usuwam cały plik", exc_info=True)
            _zamknij(plik)
            for p in plik.parent.glob(f"{PLIK}*"):
                p.unlink(missing_ok=True)
