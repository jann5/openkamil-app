"""Wiadomości, które Slack sam przysłał Kamilowi: czytamy je stąd, zamiast pobierać drugi raz.

Aplikacji zainstalowanej poza własnym Slackiem i spoza Marketplace Slack pozwala na jedno zapytanie o historię na
minutę i 15 wiadomości w odpowiedzi. Zdarzenia z rozmów, w których jest Kamil, przychodzą bez tego limitu, więc
zostają na krótko na tym komputerze, a z API idą tylko brakujące kawałki.

`Klient` udaje zwykłego klienta Slacka: podmienia tylko conversations_history i conversations_replies, więc korzysta z
tego każde narzędzie. Kto może czytać, sprawdza wołający, jak dotąd; tu sprawdzamy, czy Kamil nadal jest w rozmowie.

Skąd wiadomo, że niczego nie brakuje (`_luki`):
- łączność: od kiedy do kiedy zdarzenia naprawdę dochodziły (sen, brak sieci i wyłączony komputer to dziury),
- początek: od kiedy Kamil jest w tej rozmowie,
- pobrane: jaki przedział pokazało API.
Przy każdej okazji porównujemy z licznikiem odpowiedzi, który podaje Slack. Gdy się nie zgadza, wątek idzie z API.

Zmiany z czasu, gdy komputer był wyłączony albo spał (`zmiany`): przekaźnik pamięta wtedy same numery wiadomości usuniętych
i zmienionych. Dopóki ich nie przerobimy, pliku nikt nie czyta i pytania idą prosto do API.

Slack bez limitu (duże strony) działa jak dotąd, prosto z API, i niczego tu nie zostawia.

W pliku zaszyfrowane są treści oraz numery Slacka i rozmów. Same godziny zostają jawne: według nich baza wybiera wątek,
liczy luki i kasuje to, co wygasło, a bez numeru rozmowy i treści mówią tylko tyle, że coś wtedy przyszło."""

from __future__ import annotations

import ctypes
import json
import logging
import math
import os
import plistlib
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, AESSIV
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from slack_sdk.errors import SlackApiError

from openkamil import przeczytane

log = logging.getLogger(__name__)

FOLDER, PLIK = "slack_odebrane", "wiadomosci.db"
WERSJA = 2  # inny układ pliku: zaczynamy od nowa, to tylko podręczny zapis
DNI = 30  # najdłużej tyle od otrzymania; krótszy okres rozmów w ustawieniach skraca i to
MALA_STRONA = 15  # tyle wiadomości na stronie daje Slack z limitem
CISZA_S = 45.0  # dłuższa przerwa między znakami życia: przekaźnik mógł uznać komputer za wyłączony
MARGINES_S = 5.0  # brzegi łączności: zegary i wiadomości w drodze
ZAPIS_S = 10.0
CZLONEK_S = 60.0
CO_ROZMOWA_S = 3.0  # 20 pytań na minutę: conversations.info ma w Slacku limit ponad 50 i korzystają z niego też inni
PRZERWA_S = 120.0  # krótsza przerwa w łączności nie podważa treści, które już mamy
SWIEZE_S = 600.0  # treść sprzed tylu sekund uznajemy za aktualną także bez zdarzeń
SPRAWDZONE_S = 3600.0
WYGASANIE_S = 600.0
TEMPO_S = 60.0  # Slack z limitem wpuszcza raz na minutę; praca w tle nie sprawdza tego odmowami
PELNA_OD = 100  # kto prosi o tyle wiadomości, chce całości; mniej: kilku najnowszych
DALEJ = "kamil-dalej"  # `next_cursor`: są jeszcze luki
ZNANE = "kamil_znane"  # przy DALEJ: wszystko, co już mamy, także strony, które w tym czasie przyszły komuś innemu
SPRZED_PRZERWY = "_sprzed_przerwy"  # wiadomość znana sprzed przerwy: edycji z tego czasu możemy nie znać
OGRANICZONY, BEZ_LIMITU = "ograniczony", "bez_limitu"
HISTORIA, ODPOWIEDZI = "conversations_history", "conversations_replies"

_UKLAD = """
CREATE TABLE IF NOT EXISTS wiadomosci (
  zespol BLOB, rozmowa BLOB, ts TEXT, watek TEXT, na_kanale INTEGER, kiedy REAL, tresc BLOB,
  PRIMARY KEY (zespol, rozmowa, ts)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS w_watku ON wiadomosci (zespol, rozmowa, watek);
CREATE TABLE IF NOT EXISTS lacznosc (id INTEGER PRIMARY KEY, zespol BLOB, od REAL, do REAL);
CREATE TABLE IF NOT EXISTS poczatki (zespol BLOB, rozmowa BLOB, watek TEXT, od REAL,
  PRIMARY KEY (zespol, rozmowa, watek));
CREATE TABLE IF NOT EXISTS pobrane (zespol BLOB, rozmowa BLOB, watek TEXT, od REAL, do REAL, kiedy REAL);
CREATE INDEX IF NOT EXISTS w_rozmowie ON pobrane (zespol, rozmowa, watek);
CREATE TABLE IF NOT EXISTS limity (zespol BLOB PRIMARY KEY, stan TEXT);
"""
_NIE_WIADOMOSCI = {"message_changed", "message_deleted", "message_replied"}
_TYLKO_W_ZDARZENIU = {"channel", "channel_type", "event_ts"}
_NIE_MA_KAMILA = {"channel_not_found", "not_in_channel"}
_KAMIL_WYSZEDL = {"channel_left", "group_left"}  # „ty” wyszedłeś, czyli bot
_KTOS_WYSZEDL = {"member_left_channel", "channel_leave", "group_leave"}
ZGODA_COFNIETA = {"token_revoked", "account_inactive", "invalid_auth"}
Przedzial = tuple[float, float]

_lock = threading.RLock()
_polaczenie: tuple[Path, sqlite3.Connection] | None = None
_lacze: dict[str, dict[str, float]] = {}  # zespół → trwająca łączność: id wiersza, ostatni znak życia, ostatni zapis
_wlaczone: set[str] = set()
_wygaszono = -math.inf  # zegar ścienny: po śnie komputera też widać, że minęły dni
_czlonek: dict[tuple[str, str], float] = {}
_wolne_od: dict[tuple[str, str], float] = {}  # (zespół, metoda): od kiedy Slack znowu odpowie
# Zespół → do kiedy na pewno znamy usunięcia i edycje. Bez wpisu: starszy przekaźnik, który ich nie pamięta.
_znak: dict[str, float] = {}
_odmowy: dict[tuple[str, str], float] = {}  # (zespół, metoda): kiedy narzędzie ostatnio odeszło z niczym przez limit
_ostatnio: dict[tuple[str, str], float] = {}  # (zespół, metoda): kiedy Slack z limitem ostatnio wpuścił
_w_tle = threading.local()
_sprawdzanie = threading.Lock()
_od_konca = True  # z `latest` Slack oddaje najnowsze odpowiedzi wątku; dokumentacja mówi inaczej, więc sprawdzamy


# --- plik -------------------------------------------------------------------------------------------------------------
def _db() -> sqlite3.Connection:
    global _polaczenie
    from openkamil.config import ustawienia

    plik = Path(ustawienia().katalog_danych) / FOLDER / PLIK
    if _polaczenie is not None and _polaczenie[0] == plik and plik.exists():
        _wygas(_polaczenie[1])
        return _polaczenie[1]
    _zamknij()
    plik.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _poza_kopia_systemu(plik.parent)
    for proba in (1, 2):
        os.close(os.open(plik, os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(plik, check_same_thread=False, isolation_level=None)
        try:
            db.execute("PRAGMA secure_delete=ON")  # usunięta wiadomość nie zostaje w wolnym miejscu pliku
            wersja = db.execute("PRAGMA user_version").fetchone()[0]
            if wersja not in (0, WERSJA):
                raise sqlite3.DatabaseError("inny układ")
            numery = _Numery()
            db.create_function("ukryj", 1, numery.ukryj, deterministic=True)
            db.create_function("odkryj", 1, numery.odkryj, deterministic=True)
            db.executescript(_UKLAD)
            db.execute(f"PRAGMA user_version={WERSJA}")
            db.execute("SELECT odkryj(rozmowa) FROM wiadomosci LIMIT 1").fetchone()  # inny klucz: zapis jest martwy
            break
        except sqlite3.DatabaseError:
            db.close()
            if proba == 2:
                raise
            log.warning("wiadomości ze Slacka: zapisu nie da się użyć, zaczynam od nowa")
            plik.unlink(missing_ok=True)
    try:
        _wygas(db, od_razu=True)
    except Exception:
        db.close()
        raise
    _polaczenie = (plik, db)
    return db


def _poza_kopia_systemu(folder: Path) -> None:
    """Time Machine pomija folder z tym znacznikiem (to samo robi `tmutil addexclusion`). W kopii systemu wiadomości
    przeżyłyby 30 dni i odłączenie Slacka."""
    if sys.platform == "darwin":
        co = plistlib.dumps("com.apple.backupd", fmt=plistlib.FMT_BINARY)
        nazwa = b"com.apple.metadata:com_apple_backup_excludeItem"
        ctypes.CDLL(None).setxattr(os.fsencode(folder), nazwa, co, ctypes.c_size_t(len(co)), ctypes.c_uint32(0), 0)


def _wygas(db: sqlite3.Connection, teraz: float | None = None, dni: int | None = None, od_razu: bool = False) -> None:
    """Termin działa przy każdym użyciu pliku: co wygasło, gdy komputer był wyłączony albo spał, znika, zanim ktoś to
    przeczyta. Gdy usuwanie zawiedzie, zawodzi całe użycie i czytamy z API."""
    global _wygaszono
    if teraz is None:
        teraz = time.time()
        if not od_razu and 0 <= teraz - _wygaszono < WYGASANIE_S:
            return
        from openkamil.przechowywanie import Okresy

        dni = Okresy.z_ustawien().rozmowy_dni
    g = teraz - min(dni or DNI, DNI) * 86400
    db.execute("DELETE FROM wiadomosci WHERE kiedy<?", (g,))
    db.execute("DELETE FROM pobrane WHERE kiedy<?", (g,))
    trwaja = {int(x["id"]) for x in _lacze.values()}
    for (id_,) in list(db.execute("SELECT id FROM lacznosc WHERE do<?", (g,))):
        if id_ not in trwaja:
            db.execute("DELETE FROM lacznosc WHERE id=?", (id_,))
    db.execute("UPDATE lacznosc SET od=? WHERE od<?", (g, g))
    _wygaszono = teraz  # dopiero teraz: nieudane usuwanie powtórzy się przy następnym użyciu


def _zamknij() -> None:
    global _polaczenie
    if _polaczenie is not None:
        _polaczenie[1].close()
    _polaczenie = None
    _lacze.clear()


def _aad(zespol: str, rozmowa: str, ts: str) -> bytes:
    return f"slack-odebrane:{zespol}:{rozmowa}:{ts}".encode()


class _Numery:
    """Numery Slacka i rozmów w pliku. Ten sam numer daje zawsze ten sam zapis, więc baza dalej szuka po nim."""

    def __init__(self) -> None:
        from openkamil.bazy.polaczenia import _klucz

        # Klucz bierzemy raz na otwarcie pliku: baza pyta o numery przy każdym zapytaniu.
        self._szyfr = AESSIV(HKDF(hashes.SHA256(), 64, None, b"slack-odebrane:numery").derive(_klucz()))
        self.ukryj = lru_cache(maxsize=1024)(lambda numer: self._szyfr.encrypt(numer.encode(), None))

    def odkryj(self, b: bytes) -> str:
        return self._szyfr.decrypt(b, None).decode()


def _zaszyfruj(zespol: str, rozmowa: str, m: dict) -> bytes:
    from openkamil.bazy.polaczenia import _klucz

    nonce = secrets.token_bytes(12)
    tresc = json.dumps(m, ensure_ascii=False).encode()
    return nonce + AESGCM(_klucz()).encrypt(nonce, tresc, _aad(zespol, rozmowa, m["ts"]))


def _odszyfruj(zespol: str, rozmowa: str, ts: str, b: bytes) -> dict:
    from openkamil.bazy.polaczenia import _klucz

    return json.loads(AESGCM(_klucz()).decrypt(b[:12], b[12:], _aad(zespol, rozmowa, ts)))


def _bezpiecznie(co: str, praca: Callable[[], Any]) -> Any:
    """Zapis podręczny nigdy nie zatrzymuje Slacka: gdy zawiedzie, czytamy z API jak dotąd."""
    try:
        with _lock:
            return praca()
    except Exception:  # noqa: BLE001
        log.warning("wiadomości ze Slacka: %s", co, exc_info=True)
        return None


# --- łączność ---------------------------------------------------------------------------------------------------------
def slyszy(zespol: str) -> None:
    """Od teraz zdarzenia z całego tego Slacka dochodzą na ten komputer."""

    def praca() -> None:
        if zespol not in _lacze:
            teraz = time.time()
            id_ = (
                _db()
                .execute("INSERT INTO lacznosc (zespol, od, do) VALUES (ukryj(?),?,?)", (zespol, teraz, teraz))
                .lastrowid
            )
            _lacze[zespol] = {"id": float(id_ or 0), "od": teraz, "ostatnio": teraz, "zapis": teraz}

    _bezpiecznie("łączność", praca)


def zyje(zespol: str) -> None:
    """Przyszło cokolwiek od przekaźnika. Po długiej ciszy (sen komputera) zaczyna się nowy przedział."""

    def praca() -> None:
        teraz = time.time()
        if 0 <= teraz - _znak.get(zespol, -math.inf) <= CISZA_S:
            _znak[zespol] = teraz
        if (x := _lacze.get(zespol)) is None:
            return
        if not 0 <= teraz - x["ostatnio"] <= CISZA_S:
            ucichl(zespol)
            slyszy(zespol)
            return
        x["ostatnio"] = teraz
        if teraz - x["zapis"] >= ZAPIS_S:
            x["zapis"] = teraz
            _db().execute("UPDATE lacznosc SET do=? WHERE id=?", (teraz, int(x["id"])))

    _bezpiecznie("łączność", praca)


def ucichl(zespol: str) -> None:
    """Zdarzenia już nie dochodzą. Liczy się ostatni znak życia, a nie chwila, w której to zauważyliśmy."""

    def praca() -> None:
        if (x := _lacze.pop(zespol, None)) is not None:
            _db().execute("UPDATE lacznosc SET do=? WHERE id=?", (x["ostatnio"], int(x["id"])))

    _bezpiecznie("łączność", praca)


def nie_wszystko(zespol: str) -> None:
    """Część zdarzeń idzie gdzie indziej (kolega ma Kamila na własnym komputerze): łączność niczego nie dowodzi."""

    def praca() -> None:
        _lacze.pop(zespol, None)
        _db().execute("DELETE FROM lacznosc WHERE zespol=ukryj(?)", (zespol,))

    _bezpiecznie("łączność", praca)


# --- zmiany z czasu przerwy -------------------------------------------------------------------------------------------
def niepewne(zespol: str) -> None:
    """Aplikacja wstała: zanim przekaźnik powie, co w tym czasie usunięto i zmieniono, z pliku nie czytamy."""
    _znak[zespol] = -math.inf


def zna_zmiany(zespol: str, tak: bool = True) -> None:
    """Czy przekaźnik pamięta usunięcia i edycje z czasu, gdy komputer był wyłączony."""
    if tak:
        _znak.setdefault(zespol, time.time())
    else:
        _znak.pop(zespol, None)


def trzeba_uzgodnic(zespol: str) -> bool:
    """Cisza była dłuższa, niż przekaźnik uznaje za zwykłą: coś mogło nas ominąć."""
    return zespol in _znak and not 0 <= time.time() - _znak[zespol] <= PRZERWA_S


def zmiany(zespol: str, lista: Iterable[Any], wszystkie: bool = False) -> bool:
    """Znaczniki z przekaźnika: [co, zespół, rozmowa, numer wiadomości]. Usunięta znika, a po zmienionej zostaje puste
    miejsce, które przy najbliższym czytaniu uzupełni API. `wszystkie`: to cała lista, więc od teraz nic nas nie ominęło.
    False: nie udało się tego zapisać, przekaźnik ma je pamiętać dalej."""

    def praca() -> bool:
        for co, z, rozmowa, ts in lista:
            if z not in ("", zespol):
                continue
            if co == "wyszedl":
                _czlonek.pop((zespol, rozmowa), None)
            if not _jest_plik():
                continue
            if co == "usuniete":
                _db().execute(
                    "DELETE FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND ts=?", (zespol, rozmowa, ts)
                )
            elif co == "zmienione":
                _db().execute(
                    "UPDATE wiadomosci SET tresc=x'' WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND ts=?",
                    (zespol, rozmowa, ts),
                )
            elif co == "wyszedl":
                _usun_rozmowe(zespol, rozmowa)
            else:  # „wszystko”, „koniec” i to, czego ta wersja jeszcze nie zna
                _usun_zespol(zespol)
        przeczytane.znaczniki([x for x in lista if x[1] in ("", zespol)])
        if wszystkie:
            _znak[zespol] = time.time()
        return True

    return _bezpiecznie("zmiany", praca) is True


def zapomnij_zespol(zespol: str) -> None:
    """Zmiany z tego Slacka idą teraz do innego komputera: tego, co tu zostało, nikt by już nie poprawił."""
    if _jest_plik():
        _bezpiecznie("inny komputer", lambda: _usun_zespol(zespol))


def _zywe(zespol: str) -> list[Przedzial]:
    x = _lacze.get(zespol)
    trwa = x is not None and 0 <= time.time() - x["ostatnio"] <= CISZA_S
    wynik = []
    for id_, od, do in _db().execute("SELECT id, od, do FROM lacznosc WHERE zespol=ukryj(?)", (zespol,)):
        teraz = x is not None and id_ == int(x["id"])
        koniec = math.inf if teraz and trwa else (x["ostatnio"] if teraz and x else do) - MARGINES_S
        if koniec > od + MARGINES_S:
            wynik.append((od + MARGINES_S, koniec))
    return wynik


def _pewne_od(zespol: str) -> float:
    """Wiadomość otrzymana później niż ta chwila ma aktualną treść: o edycji i usunięciu byśmy wiedzieli."""
    if zespol in _znak:
        return -math.inf  # bez uzgodnienia z przekaźnikiem nikt tu nie czyta (_bez_pamieci)
    pewne = math.inf
    for od, do in sorted(_zywe(zespol), reverse=True):
        if do < pewne - PRZERWA_S - 2 * MARGINES_S:
            break
        pewne = od - MARGINES_S
    return min(pewne, time.time() - SWIEZE_S)


# --- zapis wiadomości -------------------------------------------------------------------------------------------------
def _limit(zespol: str) -> str:
    w = _db().execute("SELECT stan FROM limity WHERE zespol=ukryj(?)", (zespol,)).fetchone()
    return w[0] if w else ""


def _wpisz(zespol: str, rozmowa: str, m: dict, kiedy: float) -> None:
    ts, watek = str(m["ts"]), str(m.get("thread_ts") or m["ts"])
    na_kanale = watek == ts or m.get("subtype") == "thread_broadcast"
    _db().execute(
        # Strona z API mogła wyjść ze Slacka przed edycją, o której zdarzenie już dotarło.
        "INSERT INTO wiadomosci VALUES (ukryj(?),ukryj(?),?,?,?,?,?) ON CONFLICT DO UPDATE SET watek=excluded.watek,"
        " na_kanale=excluded.na_kanale, kiedy=excluded.kiedy, tresc=excluded.tresc WHERE kiedy<=excluded.kiedy",
        (zespol, rozmowa, ts, watek, int(na_kanale), kiedy, _zaszyfruj(zespol, rozmowa, m)),
    )


def _poczatek(zespol: str, rozmowa: str, od: float, watek: str = "") -> None:
    _db().execute("INSERT OR REPLACE INTO poczatki VALUES (ukryj(?),ukryj(?),?,?)", (zespol, rozmowa, watek, od))


def _od_kiedy(zespol: str, rozmowa: str, watek: str = "") -> float:
    """Od kiedy zdarzenia z tej rozmowy (i tego wątku) są u nas. Bez wpisu: jeszcze żadne nie przyszło."""
    w = dict(
        _db().execute(
            "SELECT watek, od FROM poczatki WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek IN ('', ?)",
            (zespol, rozmowa, watek),
        )
    )
    return max(w[""], w.get(watek, 0.0)) if "" in w else math.inf


def zdarzenie(zespol: str, event: dict, bot: str = "") -> None:
    """Każde zdarzenie „message” ze Slacka: nowa wiadomość, edycja, usunięcie."""
    rozmowa = str(event.get("channel") or "")
    if event.get("type") != "message" or not rozmowa:
        return

    def praca() -> None:
        if _limit(zespol) == BEZ_LIMITU:
            return
        teraz, podtyp = time.time(), event.get("subtype")
        chwila = float(event.get("event_ts") or event.get("ts") or teraz)
        if podtyp in ("channel_join", "group_join") and bot and event.get("user") == bot:
            _poczatek(zespol, rozmowa, chwila)  # wcześniejszych Slack nie przysyłał, także gdy Kamil już tu kiedyś był
        elif _od_kiedy(zespol, rozmowa) == math.inf:
            _poczatek(zespol, rozmowa, chwila)
        if podtyp == "message_deleted":
            _db().execute(
                "DELETE FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND ts=?",
                (zespol, rozmowa, str(event.get("deleted_ts") or "")),
            )
            return
        m = event.get("message") if podtyp == "message_changed" else None if podtyp in _NIE_WIADOMOSCI else event
        if not isinstance(m, dict) or not m.get("ts") or m.get("subtype") in _NIE_WIADOMOSCI:
            return
        _wpisz(zespol, rozmowa, {k: v for k, v in m.items() if k not in _TYLKO_W_ZDARZENIU}, teraz)

    _bezpiecznie("zdarzenie", praca)


# --- co mamy ----------------------------------------------------------------------------------------------------------
def _luki(
    zespol: str, rozmowa: str, watek: str, od: float, do: float, pobrane_po: float | None = None
) -> list[Przedzial]:
    """Czego nie znamy z przedziału (od, do), od najstarszego. `watek` pusty: sam kanał, bez odpowiedzi w wątkach.
    `pobrane_po`: licz tylko to, co od tej chwili pokazało API."""
    mamy: list[Przedzial] = []
    if pobrane_po is None:
        od_kiedy = _od_kiedy(zespol, rozmowa, watek)
        mamy = [(max(a, od_kiedy), b) for a, b in _zywe(zespol) if b > od_kiedy]
    mamy += _db().execute(
        "SELECT od, do FROM pobrane WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=? AND kiedy>=?",
        (zespol, rozmowa, watek, pobrane_po or 0.0),
    )
    wynik, tu = [], od
    for a, b in sorted(mamy):
        if a > tu + 1e-5 and tu < do:
            wynik.append((tu, min(a, do)))
        tu = max(tu, b)
    if tu < do - 1e-5:
        wynik.append((tu, do))
    warunek, co = ("watek=?", watek) if watek else ("na_kanale=?", 1)
    for (ts,) in _db().execute(  # zmienione w czasie przerwy: miejsce jest, treści nie znamy
        f"SELECT ts FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND {warunek} AND tresc=x''",  # noqa: S608
        (zespol, rozmowa, co),
    ):
        t = float(ts)
        if od - 1e-5 <= t <= do + 1e-5 and not any(a <= t <= b for a, b in wynik):
            wynik.append((t - 2e-5, t + 2e-5))
    return sorted(wynik)


def _znane(zespol: str, rozmowa: str, watek: str, od: float, do: float, wlacznie: bool) -> list[dict]:
    """Zapisane wiadomości z przedziału, od najstarszej. Początek wątku jest zawsze, jak w odpowiedzi Slacka."""
    warunek, co = ("watek=?", watek) if watek else ("na_kanale=?", 1)
    pewne_od, wynik = _pewne_od(zespol), []
    for ts, kiedy, tresc in _db().execute(
        f"SELECT ts, kiedy, tresc FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND {warunek} ORDER BY ts",  # noqa: S608
        (zespol, rozmowa, co),
    ):
        t = float(ts)
        if not tresc:
            continue
        if ts != watek and not (od < t < do or (wlacznie and t in (od, do))):
            continue
        m = _odszyfruj(zespol, rozmowa, ts, tresc)
        if kiedy < pewne_od:
            m[SPRZED_PRZERWY] = True
        wynik.append(_z_licznikiem(zespol, rozmowa, m))
    return wynik


def _odpowiedzi_ts(zespol: str, rozmowa: str, watek: str) -> list[str]:
    return [
        x[0]
        for x in _db().execute(
            "SELECT ts FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=? AND ts<>? ORDER BY ts",
            (zespol, rozmowa, watek, watek),
        )
    ]


def _z_licznikiem(zespol: str, rozmowa: str, m: dict) -> dict:
    """Początek wątku z liczbą odpowiedzi, jak w API: zdarzenia przychodzą osobno, więc zapisany licznik jest stary."""
    if m.get("thread_ts") not in (None, m["ts"]):
        return m
    ile = _odpowiedzi_ts(zespol, rozmowa, m["ts"])
    if not ile:
        return m
    cale = not _luki(zespol, rozmowa, m["ts"], float(m["ts"]), math.inf)
    licznik = len(ile) if cale else max(len(ile), int(m.get("reply_count") or 0))
    return {
        **m,
        "thread_ts": m["ts"],
        "reply_count": licznik,
        "latest_reply": max(ile[-1], str(m.get("latest_reply") or "")),
    }


def _uzgodnij(zespol: str, rozmowa: str, root: dict, t0: float) -> None:
    """Slack podał, ile odpowiedzi ma wątek. Zgadza się: mamy cały. Nie: coś nas ominęło albo coś usunięto."""
    ts = str(root["ts"])
    if root.get("thread_ts") not in (None, ts):
        return
    ile, ostatnia = int(root.get("reply_count") or 0), float(root.get("latest_reply") or 0)
    mamy = [float(x) for x in _odpowiedzi_ts(zespol, rozmowa, ts) if float(x) < max(ostatnia + 1e-5, t0 - MARGINES_S)]
    klucz = (zespol, rozmowa, ts)
    if len(mamy) == ile and (not mamy or mamy[-1] <= ostatnia + 1e-5):
        # Ważne tak długo, jak najstarsza z tych odpowiedzi: wygasają razem.
        q = "SELECT min(kiedy) FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=?"
        _pobrane(*klucz, float(ts), t0, _db().execute(q, klucz).fetchone()[0] or t0)
    elif len(mamy) > ile or not _luki(*klucz, float(ts), ostatnia):
        if not _luki(*klucz, float(ts), ostatnia, t0 - SPRAWDZONE_S):
            return  # cały wątek przed chwilą pokazało API, więc to licznik Slacka się myli
        if len(mamy) > ile:  # nie wiadomo, którą usunięto, więc żadnej nie pokazujemy z pamięci
            _db().execute(
                "DELETE FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=? AND ts<>watek AND kiedy<?",
                (*klucz, t0),
            )
        _db().execute(
            "DELETE FROM pobrane WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=? AND kiedy<?", (*klucz, t0)
        )
        _poczatek(zespol, rozmowa, t0, ts)


def _pobrane(zespol: str, rozmowa: str, watek: str, od: float, do: float, kiedy: float) -> None:
    db, klucz = _db(), (zespol, rozmowa, watek)
    db.execute(
        "DELETE FROM pobrane WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND watek=? AND od>=? AND do<=?",
        (*klucz, od, do),
    )
    db.execute("INSERT INTO pobrane VALUES (ukryj(?),ukryj(?),?,?,?,?)", (*klucz, od, do, kiedy))


def _przyjmij(zespol: str, rozmowa: str, watek: str, wiad: list[dict], od: float, do: float, t0: float) -> None:
    """Strona z API jest prawdą o swoim przedziale: czego w niej nie ma, to usunięto."""
    zostaja = {str(m["ts"]) for m in wiad}
    warunek, co = ("watek=? AND ts<>watek", watek) if watek else ("na_kanale=?", 1)
    for (ts,) in list(
        _db().execute(
            f"SELECT ts FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND {warunek} AND kiedy<?",  # noqa: S608
            (zespol, rozmowa, co, t0),
        )
    ):
        if ts not in zostaja and od < float(ts) < do:
            _db().execute(
                "DELETE FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND ts=?", (zespol, rozmowa, ts)
            )
    for m in wiad:
        _wpisz(zespol, rozmowa, m, t0)
    _pobrane(zespol, rozmowa, watek, od, do, t0)
    if _od_kiedy(zespol, rozmowa) > t0:
        _poczatek(zespol, rozmowa, t0)  # Slack pokazał rozmowę, więc Kamil w niej jest i zdarzenia już dochodzą


# --- klient -----------------------------------------------------------------------------------------------------------
@contextmanager
def bez_pierwszenstwa() -> Iterator[None]:
    """Tak czyta praca w tle: jej odmowy nie liczą się jako ktoś, kto czeka."""
    _w_tle.tak = True
    try:
        yield
    finally:
        _w_tle.tak = False


def ktos_czeka(zespol: str) -> bool:
    """Czy w ostatniej minucie narzędzie odeszło z niczym przez limit: praca w tle zostawia mu następne pytanie."""
    return any(z == zespol and time.monotonic() - t < 60.0 for (z, _), t in _odmowy.items())


class _Przerwa(dict):
    """Odpowiedź „ratelimited” bez pytania Slacka: sam powiedział, ile czekać."""

    def __init__(self, s: float) -> None:
        super().__init__(ok=False, error="ratelimited")
        self.headers, self.status_code, self.data = {"Retry-After": str(max(1, math.ceil(s)))}, 429, self


class Klient:
    """Klient Slacka z pamięcią odebranych wiadomości. Wszystko poza czytaniem rozmów idzie prosto do Slacka."""

    def __init__(self, client: Any, zespol: str) -> None:
        self._client, self._zespol = client, zespol

    @property
    def zespol(self) -> str:
        return self._zespol

    def zapisuje(self) -> bool:
        """Czy strony z API zostają u nas. Slack bez limitu i odłączony: nie."""
        return self._zespol in _wlaczone and _bezpiecznie("limit", lambda: _limit(self._zespol) != BEZ_LIMITU) is True

    def ma_limit(self) -> bool:
        """Czy Slack już pokazał, że wpuszcza tu po trochu. Poznajemy to po stronach i odmowach, nigdy po tym, czyj to
        Slack."""
        return _bezpiecznie("limit", lambda: _limit(self._zespol) == OGRANICZONY) is True

    def __getattr__(self, nazwa: str) -> Any:
        return getattr(self._client, nazwa)

    # --- API ------------------------------------------------------------------------------------------------------
    def _api(self, metoda: str, **pola: Any) -> Any:
        if pola.get("cursor") == DALEJ:
            del pola["cursor"]
        klucz = (self._zespol, metoda)
        wolne_od = _wolne_od.get(klucz, 0.0)
        if getattr(_w_tle, "tak", False) and klucz in _ostatnio:
            wolne_od = max(wolne_od, _ostatnio[klucz] + TEMPO_S)
        if (zostalo := wolne_od - time.monotonic()) > 0:
            self._odmowa(klucz)
            raise SlackApiError("ratelimited", _Przerwa(zostalo))
        try:
            r = getattr(self._client, metoda)(**pola)
        except SlackApiError as e:
            if _kod(e) == "ratelimited" and e.response is not None:
                naglowki = getattr(e.response, "headers", None) or {}
                s = float(naglowki.get("Retry-After") or naglowki.get("retry-after") or 0)
                _wolne_od[klucz] = time.monotonic() + s
                self._odmowa(klucz)
                log.info("Slack prosi o przerwę: %s, %d s", metoda, s)
            self._czy_zgoda(e)
            raise
        ile = len(r.get("messages") or [])
        # Początek wątku Slack dokłada ponad limit strony.
        if ile > MALA_STRONA + 1:
            _bezpiecznie("limit", lambda: self._ustaw_limit(BEZ_LIMITU))
        elif int(pola.get("limit") or 0) > MALA_STRONA + 1 and _wiecej(r):
            _bezpiecznie("limit", lambda: self._ustaw_limit(OGRANICZONY))
        if self.ma_limit():
            _ostatnio[klucz] = time.monotonic()
        return r

    def _odmowa(self, klucz: tuple[str, str]) -> None:
        if not getattr(_w_tle, "tak", False):
            _odmowy[klucz] = time.monotonic()

    def _czy_zgoda(self, e: SlackApiError) -> None:
        """Cofnięta zgoda zwykle przychodzi zdarzeniem. Gdy nie doszło, wychodzi na jaw przy pierwszym pytaniu."""
        if _kod(e) in ZGODA_COFNIETA:
            log.info("wiadomości ze Slacka: zgoda cofnięta (%s), usuwam zapisane", _kod(e))
            zapomnij()

    def _ustaw_limit(self, stan: str) -> None:
        if _limit(self._zespol) == stan:
            return
        _db().execute("INSERT OR REPLACE INTO limity VALUES (ukryj(?),?)", (self._zespol, stan))
        # Tylko stąd wiadomo, czy ten Slack ma limit: w dzienniku zostaje sam wynik, bez numerów i treści.
        log.info("Slack: czytanie rozmów %s", "z limitem" if stan == OGRANICZONY else "bez limitu")
        if stan == BEZ_LIMITU:  # wszystko i tak przychodzi od razu, więc nie trzymamy cudzych słów bez potrzeby
            _usun_zespol(self._zespol)

    def _bez_pamieci(self) -> bool:
        if trzeba_uzgodnic(self._zespol):
            return True
        return _bezpiecznie("limit", lambda: _limit(self._zespol) != BEZ_LIMITU) is not True

    def _w_rozmowie(self, rozmowa: str) -> bool:
        """Czy Kamil nadal tu jest. Po usunięciu z kanału zdarzenia milkną, a pamięć nie może pokazać tego, czego
        Slack już by nie pokazał. Rozmowa prywatna nie ma z czego usunąć."""
        klucz = (self._zespol, rozmowa)
        if rozmowa.startswith("D") or time.monotonic() - _czlonek.get(klucz, -math.inf) < CZLONEK_S:
            return True
        try:
            jest = _jest_w(self.conversations_info(channel=rozmowa))
        except SlackApiError as e:
            jest = _kod(e) == "missing_scope" and rozmowa.startswith("G")
        except Exception:  # noqa: BLE001  (sieć: niech odpowie samo API)
            return False
        if jest:
            _czlonek[klucz] = time.monotonic()
        return jest

    def conversations_info(self, *, channel: str, **pola: Any) -> Any:
        """Zwykłe pytanie o rozmowę. Gdy wychodzi na jaw, że Kamila tam już nie ma, znika i to, co stamtąd pamiętał."""

        def usun() -> None:
            _czlonek.pop((self._zespol, channel), None)
            _bezpiecznie("rozmowa bez Kamila", lambda: _usun_rozmowe(self._zespol, channel))

        try:
            r = self._client.conversations_info(channel=channel, **pola)
        except SlackApiError as e:
            if _kod(e) in _NIE_MA_KAMILA:
                usun()
            self._czy_zgoda(e)
            raise
        if not channel.startswith("D") and not _jest_w(r):
            usun()
        elif not channel.startswith("D"):
            _czlonek[(self._zespol, channel)] = time.monotonic()
        return r

    def sprawdz_rozmowy(self, czekaj: Callable[[float], Any] = lambda _s: None) -> None:
        """Zdarzenie o wyjściu z kanału może nie dojść (Slack bywa, że go nie wysyła), więc co jakiś czas pytamy sami,
        najdawniej sprawdzone najpierw. Kanał bez Kamila znika z pamięci, także gdy nikt o niego nie pyta.
        `czekaj` dzieli pytania w czasie; prawda z niego kończy pracę."""

        def zapisane() -> list[str]:
            q = "SELECT odkryj(rozmowa) FROM (SELECT DISTINCT rozmowa FROM wiadomosci WHERE zespol=ukryj(?))"
            return [r for (r,) in _db().execute(q, (self._zespol,)) if not r.startswith("D")]

        if not _sprawdzanie.acquire(blocking=False):
            return  # poprzednie jeszcze trwa (setki kanałów)
        try:
            rozmowy = _bezpiecznie("rozmowy", zapisane) or []
            rozmowy.sort(key=lambda r: _czlonek.get((self._zespol, r), -math.inf))
            for n, r in enumerate(rozmowy):
                if n and czekaj(CO_ROZMOWA_S):
                    return
                self.conversations_info(channel=r)
        except SlackApiError:
            return  # limit albo cofnięta zgoda: następnym razem
        except Exception:  # noqa: BLE001  (sieć: następnym razem)
            return
        finally:
            _sprawdzanie.release()

    # --- odpowiedzi w wątku ---------------------------------------------------------------------------------------
    def conversations_replies(self, *, channel: str, ts: str, **pola: Any) -> Any:
        def z_api() -> Any:
            return self._api(ODPOWIEDZI, channel=channel, ts=ts, **pola)

        if (pola.get("cursor") or "") not in ("", DALEJ) or self._bez_pamieci():
            return z_api()
        watek = _bezpiecznie("wątek", lambda: self._watek_z(channel, ts)) or ts
        if watek != ts and self._w_rozmowie(channel):  # numer odpowiedzi: Slack oddaje wtedy tylko ją
            znane = _bezpiecznie("wątek", lambda: _znane(self._zespol, channel, watek, 0.0, math.inf, False)) or []
            if jedna := [m for m in znane if m["ts"] == ts]:
                return _odpowiedz(jedna)
        od, do = max(float(ts), float(pola.get("oldest") or 0)), float(pola.get("latest") or math.inf)
        return self._zloz(ODPOWIEDZI, channel, ts, od, do, pola) or z_api()

    def _watek_z(self, rozmowa: str, ts: str) -> str:
        w = _db().execute(
            "SELECT watek FROM wiadomosci WHERE zespol=ukryj(?) AND rozmowa=ukryj(?) AND ts=?",
            (self._zespol, rozmowa, ts),
        )
        return (w.fetchone() or ("",))[0]

    # --- historia kanału ------------------------------------------------------------------------------------------
    def conversations_history(self, *, channel: str, **pola: Any) -> Any:
        def z_api() -> Any:
            return self._api(HISTORIA, channel=channel, **pola)

        if (pola.get("cursor") or "") not in ("", DALEJ) or self._bez_pamieci():
            return z_api()
        od, do = float(pola.get("oldest") or 0), float(pola.get("latest") or math.inf)
        return self._zloz(HISTORIA, channel, "", od, do, pola) or z_api()

    # --- wspólne --------------------------------------------------------------------------------------------------
    def _zloz(self, metoda: str, rozmowa: str, watek: str, od: float, do: float, pola: dict) -> dict | None:
        """To, co mamy, i jedna strona z API, gdy czegoś brakuje (najpierw najnowsze). None: niech odpowie samo API."""
        z, wlacznie = self._zespol, bool(pola.get("inclusive"))
        limit, dalej = int(pola.get("limit") or 100), pola.get("cursor") == DALEJ
        chce_kilku = limit < PELNA_OD

        def znane() -> list[dict]:
            return _znane(z, rozmowa, watek, od, do, wlacznie)

        def luki() -> list[Przedzial]:
            if od == do:  # jedna wskazana wiadomość: albo ją mamy, albo pytamy
                return [] if any(SPRZED_PRZERWY not in m and float(m["ts"]) == od for m in znane()) else [(od, do)]
            if watek and not any(m["ts"] == watek for m in znane()):
                return [(od, do)]  # bez początku wątku nie wiadomo nawet, czy taki wątek jest
            x = _luki(z, rozmowa, watek, od, do)
            if x and chce_kilku and not watek:
                # Kilka najnowszych: starsza luka nie przeszkadza, gdy po niej jest ich dość.
                return x if sum(float(m["ts"]) >= x[-1][1] for m in znane()) < limit else []
            return x

        brak = _bezpiecznie("luki", luki)
        if brak is None or od == do and brak:
            return None
        nowe, t0 = None, time.time()
        if brak:
            try:
                # „Dalej” idzie w starsze luki. Najnowsza otwiera się wciąż od nowa, gdy zdarzenia nie dochodzą.
                starsze = [x for x in brak if x[1] < math.inf] if dalej else []
                nowe = self._dociagnij(metoda, rozmowa, watek, (starsze or brak)[-1 if _od_konca else 0])
            except SlackApiError as e:
                if (
                    _kod(e) != "ratelimited"
                    or not self._w_rozmowie(rozmowa)
                    or not (mamy := _bezpiecznie("znane", znane))
                ):
                    raise
                if dalej:  # przerwa trwa, ale praca w tle mogła już coś dołożyć
                    e.znane = mamy  # type: ignore[attr-defined]
                    raise
        elif not self._w_rozmowie(rozmowa):
            return None
        if watek and nowe and (jedna := [m for m in nowe if m["ts"] == watek != m.get("thread_ts", watek)]):
            return _odpowiedz(jedna)  # to numer odpowiedzi, a nie wątku
        if self._bez_pamieci():  # ta strona pokazała, że limitu nie ma: resztę odda samo API
            return None
        wiad, zostalo = _bezpiecznie("znane", znane), _bezpiecznie("luki", luki)
        if wiad is None or zostalo is None:
            return None
        if nowe is not None:  # to, co przyszło już w trakcie tego pytania, nie jest brakiem
            zostalo = [x for x in zostalo if x[0] < t0]
        mamy = wiad
        if dalej and nowe is not None:
            te = {m["ts"] for m in nowe}
            wiad = [m for m in wiad if m["ts"] in te]
        if not watek:
            wiad.reverse()  # historia: od najnowszej
        if chce_kilku and len(wiad) > limit:
            if watek:
                wiad = [wiad[0], *wiad[1:][-limit:]] if pola.get("latest") else wiad[: limit + 1]
            else:
                wiad = wiad[:limit]
            return _odpowiedz(wiad, wiecej=True)
        return _odpowiedz(wiad, DALEJ if zostalo else "", bool(zostalo)) | ({ZNANE: mamy} if dalej else {})

    def _dociagnij(self, metoda: str, rozmowa: str, watek: str, luka: Przedzial) -> list[dict]:
        """Jedna strona z API: od końca luki w stronę starszych. Zapisuje ją i mówi, co przyszło."""
        global _od_konca
        t0 = time.time()
        pola: dict[str, Any] = {"channel": rozmowa, "limit": 200}
        if watek:
            pola["ts"] = watek
        if _od_konca or not watek:
            pola["latest"] = f"{luka[1] if luka[1] < math.inf else t0 + 60:.6f}"
        else:
            pola["oldest"] = f"{luka[0]:.6f}"
        r = self._api(metoda, **pola)
        _czlonek[(self._zespol, rozmowa)] = time.monotonic()
        # W odpowiedzi o wątek wszystko jest z niego, także gdy Slack nie powtarza przy wiadomości jego numeru.
        wiad = [
            ({"thread_ts": watek} if watek and m["ts"] != watek else {}) | m
            for m in r.get("messages") or []
            if m.get("ts")
        ]
        inne = [float(m["ts"]) for m in wiad if m["ts"] != watek]

        def zapisz() -> None:
            global _od_konca
            root = next((m for m in wiad if m["ts"] == watek), None)
            od = luka[0] if "oldest" in pola else float(watek or 0)
            do = luka[1] if "latest" in pola and luka[1] < math.inf else t0
            if watek and root is not None and root.get("thread_ts", watek) != watek:
                _wpisz(self._zespol, rozmowa, root, t0)
                return
            if _wiecej(r) and inne:
                if watek and luka[1] == math.inf and root is not None and root.get("latest_reply"):
                    # Slack mówi, która odpowiedź jest ostatnia: jest na stronie, więc idzie od najnowszych.
                    _od_konca = max(inne) >= float(root["latest_reply"]) - 1e-5
                if _od_konca or not watek:
                    od = min(inne)
                else:
                    do = max(inne)
            _przyjmij(self._zespol, rozmowa, watek, wiad, od - 1e-6, do, t0)
            for m in wiad:
                _uzgodnij(self._zespol, rozmowa, m, t0)

        if self._bez_pamieci():
            return wiad
        _bezpiecznie("strona", zapisz)
        return wiad


def _kod(e: SlackApiError) -> str:
    return str(e.response.get("error") or "") if e.response is not None else ""


def _jest_w(r: Any) -> bool:
    k = r.get("channel") or {}
    return bool(k.get("is_member") or k.get("is_mpim") or k.get("is_im"))


def _wiecej(r: Any) -> bool:
    return bool(r.get("has_more") or (r.get("response_metadata") or {}).get("next_cursor"))


def _odpowiedz(wiad: Iterable[dict], kursor: str = "", wiecej: bool = False) -> dict:
    return {
        "ok": True,
        "messages": list(wiad),
        "has_more": wiecej,
        "response_metadata": {"next_cursor": kursor},
    }


def uwagi(wiad: list[dict]) -> list[str]:
    """Zdanie dla Kamila, gdy część wiadomości pamiętamy sprzed przerwy (sen, wyłączony komputer)."""
    ile = sum(SPRZED_PRZERWY in m for m in wiad)
    return (
        [
            f"{ile} z tych wiadomości pamiętam sprzed przerwy w połączeniu ze Slackiem (np. komputer był wyłączony). "
            "Gdyby ktoś je w tym czasie zmienił albo usunął, jeszcze o tym nie wiem."
        ]
        if ile
        else []
    )


def wlacz(zespol: str) -> None:
    """Slack z tego zespołu przychodzi przez przekaźnik, więc jego wiadomości mogą tu zostawać. Własna aplikacja klienta
    (Socket Mode) działa w Slacku, w którym powstała, i limitu nie ma."""
    _wlaczone.add(zespol)


def z_pamiecia(client: Any, zespol: str | None) -> Any:
    """Klient tego Slacka razem z pamięcią odebranych wiadomości. Dla tego samego klienta zawsze ten sam obiekt."""
    zespol = zespol or (next(iter(_wlaczone)) if len(_wlaczone) == 1 else "")
    if client is None or isinstance(client, Klient) or zespol not in _wlaczone:
        return client
    k = getattr(client, "_z_pamiecia", None)
    if not isinstance(k, Klient) or k._zespol != zespol:
        k = client._z_pamiecia = Klient(client, zespol)
    return k


def _jest_plik() -> bool:
    from openkamil.config import ustawienia

    return (Path(ustawienia().katalog_danych) / FOLDER / PLIK).exists()


# --- wygasanie i usuwanie ---------------------------------------------------------------------------------------------
_TABELE = ("wiadomosci", "poczatki", "pobrane")


def _usun_rozmowe(zespol: str, rozmowa: str) -> None:
    for t in _TABELE:
        _db().execute(f"DELETE FROM {t} WHERE zespol=ukryj(?) AND rozmowa=ukryj(?)", (zespol, rozmowa))  # noqa: S608


def wyszedl(zespol: str, event: dict, bot: str = "") -> bool:
    """Zdarzenie mówi, że Kamila nie ma już w rozmowie: to, co stamtąd pamiętał, znika od razu."""
    typ, rozmowa = event.get("subtype") or event.get("type"), str(event.get("channel") or "")
    if not rozmowa or not (typ in _KAMIL_WYSZEDL or (typ in _KTOS_WYSZEDL and bot and event.get("user") == bot)):
        return False
    _czlonek.pop((zespol, rozmowa), None)
    if _jest_plik():
        _bezpiecznie("wyjście z rozmowy", lambda: _usun_rozmowe(zespol, rozmowa))
    return True


def _usun_zespol(zespol: str) -> None:
    for t in _TABELE:
        _db().execute(f"DELETE FROM {t} WHERE zespol=ukryj(?)", (zespol,))  # noqa: S608


def zapomnij() -> None:
    """Slack odłączony, inny Slack albo „Usuń moje dane”: znika cały plik."""
    from openkamil.kanaly import slack_w_tle

    slack_w_tle.zapomnij()
    with _lock:
        _zamknij()
        _czlonek.clear()
        _wolne_od.clear()
        _odmowy.clear()
        _ostatnio.clear()
        _wlaczone.clear()
        _znak.clear()
        from openkamil.config import ustawienia

        for p in (Path(ustawienia().katalog_danych) / FOLDER).glob(f"{PLIK}*"):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                log.warning("wiadomości ze Slacka: nie udało się usunąć %s", p.name, exc_info=True)


def porzadki(teraz: float, dni: int | None) -> None:
    """Usuwa, co przyszło dawniej niż `dni` temu (najwyżej DNI), razem z tym, co o tym wiedzieliśmy."""
    if not _jest_plik():
        return

    _bezpiecznie("porządki", lambda: _wygas(_db(), teraz, dni))


def na_start(polaczony: bool) -> None:
    """Zanim Slack ruszy: co wygasło przy wyłączonym komputerze, znika od razu. Bez Slacka nie zostaje nic."""
    if not polaczony:
        zapomnij()
    elif _jest_plik():
        _bezpiecznie("start", _db)
