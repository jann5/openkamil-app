"""Co Kamil naprawdę robił: kroki każdego zlecenia i każde uruchomienie stałego zadania, z wynikiem i powodem błędu.

Zapis powstaje w chwili pracy, z tego, co zrobił program, a nie z tego, co model o tym powiedział. Pytanie „co zrobiłeś w
tej sprawie?” albo „czemu wczoraj nie przyszło?” dostaje odpowiedź stąd (historia_narzedzie.py).

- zlecenie: kto, w której rozmowie, kiedy, jak się skończyło i jakie pliki oddało. Ponowiona próba z kolejki to nadal to
  samo zlecenie, a następna wiadomość w tym samym wątku to już następne;
- krok: zdanie, które człowiek widzi przy pracy, bezpieczny opis (bez haseł, `narzedzia._co_robi`) i czy się udał;
- uruchomienie stałego zadania: na kiedy było ustawione, kiedy ruszyło i co z niego wyszło, także gdy nie ruszyło wcale
  (przerwa, poprzednie jeszcze trwa, komunikator niepodłączony).

Osobny plik na tym komputerze, poza kopią systemu. Osoby, rozmowy i treść są w nim zaszyfrowane, jawne zostają tylko
godziny, numery i stany. Znika tak jak dziennik rozmów (`przechowuj_rozmowy_dni`), z „Usuń moje dane” i razem z usuniętą
rozmową. Zapis jest pomocniczy: jego awaria nigdy nie zatrzymuje pracy."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

FOLDER, PLIK, WERSJA = "historia", "praca.db", 1

TRWA, GOTOWE, BLAD, ZATRZYMANE = "trwa", "gotowe", "blad", "zatrzymane"
# Uruchomienia stałych zadań: oprócz powyższych także to, czemu zadanie nie ruszyło albo milczy.
CICHO, W_DRODZE = "cicho", "w_drodze"
BEZ_POLACZENIA, POPRZEDNIE_TRWA, PRZERWA, AWARIA = "bez_polaczenia", "poprzednie_trwa", "przerwa", "awaria"
POWTARZALNE = (CICHO, BEZ_POLACZENIA, POPRZEDNIE_TRWA, PRZERWA, AWARIA)  # to samo pod rząd to jeden wpis z licznikiem

MAX_KROKOW, PIERWSZE = 400, 100  # dłuższe zlecenie zachowuje początek i koniec
MAX_TYTULU, MAX_OPISU, MAX_POWODU = 300, 300, 400
KATALOG_NARZEDZI = "narzedzia_"  # szukanie w spisie narzędzi to nie krok pracy

_UKLAD = """
CREATE TABLE IF NOT EXISTS prace (
  id INTEGER PRIMARY KEY AUTOINCREMENT, klucz BLOB, ciag BLOB, nr INTEGER, kto BLOB, rozmowa BLOB, rutyna INTEGER,
  start REAL, koniec REAL, stan TEXT, dane BLOB);
CREATE INDEX IF NOT EXISTS prace_klucz ON prace (klucz);
CREATE INDEX IF NOT EXISTS prace_kto ON prace (kto, start);
CREATE INDEX IF NOT EXISTS prace_rozmowa ON prace (rozmowa, start);
CREATE TABLE IF NOT EXISTS kroki (id INTEGER PRIMARY KEY AUTOINCREMENT, praca INTEGER, kiedy REAL, dane BLOB);
CREATE INDEX IF NOT EXISTS kroki_praca ON kroki (praca, id);
CREATE TABLE IF NOT EXISTS biegi (
  id INTEGER PRIMARY KEY AUTOINCREMENT, rutyna INTEGER, kto BLOB, rozmowa BLOB, plan REAL, kiedy REAL, koniec REAL,
  stan TEXT, ile INTEGER, nr INTEGER, dane BLOB);
CREATE INDEX IF NOT EXISTS biegi_rutyna ON biegi (rutyna, id);
CREATE TABLE IF NOT EXISTS zmiany_listy (
  id INTEGER PRIMARY KEY AUTOINCREMENT, grupa INTEGER, kto BLOB, rozmowa BLOB, skad BLOB, kiedy REAL, dane BLOB);
CREATE TABLE IF NOT EXISTS poczatek (od REAL);
"""

_lock = threading.RLock()
_polaczenie: tuple[Path, sqlite3.Connection] | None = None
start_programu = time.time()  # zlecenie sprzed startu, które dalej „trwa”, przerwało zamknięcie programu


@dataclass(frozen=True)
class Krok:
    kiedy: float
    pl: str
    opis: str = ""  # narzędzie i argumenty bez haseł: tylko dla osoby, która zleciła
    wynik: str = ""  # pierwsze zdanie wyniku narzędzia, które coś zmienia
    blad: str = ""
    pomocnik: bool = False


@dataclass(frozen=True)
class Zlecone:
    id: int
    nr: int | None  # numer w kolejce
    kto: str
    rozmowa: str
    rutyna: int | None
    start: float
    koniec: float | None
    stan: str
    dane: dict = field(default_factory=dict)  # tytul, watek, ciag, prywatna, pliki, powod


@dataclass(frozen=True)
class Bieg:
    id: int
    rutyna: int
    kto: str
    rozmowa: str
    plan: float | None
    kiedy: float  # kiedy ruszyło albo kiedy zegar o nim zdecydował
    koniec: float | None
    stan: str
    ile: int
    nr: int | None
    dane: dict = field(default_factory=dict)  # nazwa, powod, prywatna


# --- plik -------------------------------------------------------------------------------------------------------------
def _sciezka() -> Path:
    from openkamil.config import ustawienia

    return Path(ustawienia().katalog_danych) / FOLDER / PLIK


def _db() -> sqlite3.Connection:
    global _polaczenie
    from openkamil.kanaly.slack_odebrane import _Numery, _poza_kopia_systemu

    plik = _sciezka()
    if _polaczenie is not None and _polaczenie[0] == plik and plik.exists():
        return _polaczenie[1]
    _zamknij()
    plik.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _poza_kopia_systemu(plik.parent)
    for proba in (1, 2):
        os.close(os.open(plik, os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(plik, check_same_thread=False, isolation_level=None)
        try:
            db.execute("PRAGMA secure_delete=ON")
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, WERSJA):
                raise sqlite3.DatabaseError("inny układ")
            numery = _Numery()
            db.create_function("ukryj", 1, numery.ukryj, deterministic=True)
            db.create_function("odkryj", 1, numery.odkryj, deterministic=True)
            db.executescript(_UKLAD)
            db.execute(f"PRAGMA user_version={WERSJA}")
            db.execute("SELECT odkryj(kto) FROM prace LIMIT 1").fetchone()  # inny klucz: zapis jest martwy
            if db.execute("SELECT 1 FROM poczatek").fetchone() is None:
                db.execute("INSERT INTO poczatek VALUES (?)", (time.time(),))
            break
        except sqlite3.DatabaseError:
            db.close()
            if proba == 2:
                raise
            log.warning("historia pracy: zapisu nie da się użyć, zaczynam od nowa")
            plik.unlink(missing_ok=True)
    _polaczenie = (plik, db)
    return db


def _zamknij() -> None:
    global _polaczenie
    if _polaczenie is not None:
        _polaczenie[1].close()
    _polaczenie = None


def _bezpiecznie[R](co: str, praca: Callable[[], R], inaczej: R) -> R:
    try:
        with _lock:
            return praca()
    except Exception:  # noqa: BLE001
        log.warning("historia pracy: %s", co, exc_info=True)
        return inaczej


def _zaszyfruj(d: dict) -> bytes:
    from openkamil.bazy.polaczenia import _klucz

    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_klucz()).encrypt(nonce, json.dumps(d, ensure_ascii=False).encode(), b"historia-pracy")


def _odszyfruj(b: bytes) -> dict:
    from openkamil.bazy.polaczenia import _klucz

    return json.loads(AESGCM(_klucz()).decrypt(b[:12], b[12:], b"historia-pracy"))


def _krotko(t: Any, ile: int) -> str:
    t = " ".join(str(t or "").split())
    return t if len(t) <= ile else t[: ile - 1].rstrip() + "…"


# --- zlecenie ---------------------------------------------------------------------------------------------------------
def rozmowa(p: Praca) -> str:
    """W której rozmowie padła prośba: „kanał:zespół:rozmowa” albo „aplikacja:numer wątku”."""
    return z_miejsca(p.miejsce) if p.miejsce is not None else z_okna(p.aplikacja)


def z_miejsca(m: Any) -> str:
    return z_okna(m.rozmowa) if m.kanal == "aplikacja" else f"{m.kanal}:{m.zespol}:{m.rozmowa}"


def z_okna(watek: str | None) -> str:
    return f"aplikacja:{watek or ''}"


def kto(p: Praca) -> str:
    """Czyja to prośba. Zlecenie innej osoby, które właściciel zatwierdził, zostaje jej, nie jego."""
    if p.od_innej and p.miejsce is not None:
        return f"{p.miejsce.kanal}:{p.miejsce.zespol}:{p.od_innej}"
    return p.zlecajacy


def _nr_z_klucza(kl: str) -> int | None:
    """`slad_pracy.klucz`: „kolejka|numer|osoba|miejsce” dla zleceń z kolejki."""
    czesci = kl.split("|", 2)
    return int(czesci[1]) if czesci[0] == "kolejka" and len(czesci) > 1 and czesci[1].isdigit() else None


def _zlecenie(p: Praca) -> int | None:
    """Wpis tego zlecenia; pierwszy krok go zakłada. Pomocnik dopisuje się do zlecenia, które go wysłało."""
    if p.historia:
        return p.historia
    kl = p.dziennik or p.slad or p.zlecenie
    if not kl or p.przeglad:
        return None
    nr = _nr_z_klucza(kl)
    db = _db()
    ostatnie = db.execute("SELECT id, stan FROM prace WHERE klucz=ukryj(?) ORDER BY id DESC LIMIT 1", (kl,)).fetchone()
    if ostatnie is None and nr is not None and p.zlecenie:
        # Zlecenie z okna, które po zamknięciu programu podniosła kolejka: ta sama praca, tylko z nowym kluczem.
        ostatnie = db.execute(
            "SELECT id, stan FROM prace WHERE ciag=ukryj(?) AND stan=? ORDER BY id DESC LIMIT 1", (p.zlecenie, TRWA)
        ).fetchone()
        if ostatnie is not None:
            db.execute("UPDATE prace SET klucz=ukryj(?), nr=? WHERE id=?", (kl, nr, ostatnie[0]))
    # Okno ma jeden klucz na wątek: następna wiadomość to następne zlecenie. Numer z kolejki to zawsze jedno zlecenie.
    if ostatnie is not None and (nr is not None or (ostatnie[1] == TRWA and p.pomocnik)):
        p.historia = ostatnie[0]
        if not p.pomocnik:
            db.execute("UPDATE prace SET stan=?, koniec=NULL WHERE id=?", (TRWA, p.historia))
        return p.historia
    dane = {
        "tytul": _krotko(p.slowa[0] if p.slowa else p.zadanie, MAX_TYTULU),
        "watek": (p.miejsce.watek if p.miejsce is not None else p.aplikacja) or "",
        "ciag": p.zlecenie or "",
        "prywatna": p.gdzie.tylko_osoba(),
    }
    if ostatnie is not None and ostatnie[1] == TRWA:  # program zginął w połowie poprzedniego
        db.execute("UPDATE prace SET stan=? WHERE id=?", (AWARIA, ostatnie[0]))
    p.historia = db.execute(
        "INSERT INTO prace (klucz, ciag, nr, kto, rozmowa, rutyna, start, stan, dane) "
        "VALUES (ukryj(?),ukryj(?),?,ukryj(?),ukryj(?),?,?,?,?)",
        (kl, p.zlecenie or "", nr, kto(p), rozmowa(p), p.rutyna, time.time(), TRWA, _zaszyfruj(dane)),
    ).lastrowid
    return p.historia


def _dopisz_krok(p: Praca, k: Krok) -> None:
    if (id_ := _zlecenie(p)) is None:
        return
    db = _db()
    dane = {x: w for x, w in vars(k).items() if x != "kiedy" and w}
    db.execute("INSERT INTO kroki (praca, kiedy, dane) VALUES (?,?,?)", (id_, k.kiedy, _zaszyfruj(dane)))
    ile = db.execute("SELECT count(*) FROM kroki WHERE praca=?", (id_,)).fetchone()[0]
    if ile > MAX_KROKOW:
        db.execute(
            "DELETE FROM kroki WHERE id=(SELECT id FROM kroki WHERE praca=? ORDER BY id LIMIT 1 OFFSET ?)",
            (id_, PIERWSZE),
        )


def zapisuje(f: Callable[[Praca, Narzedzie, Any], Any]) -> Callable[[Praca, Narzedzie, Any], Any]:
    """Wywołanie narzędzia staje się krokiem zlecenia, udanym albo z powodem, czemu nie wyszło."""

    @wraps(f)
    def g(p: Praca, n: Narzedzie, argumenty: Any) -> Any:  # noqa: ANN401
        if p.przeglad or n.nazwa.startswith(KATALOG_NARZEDZI):
            return f(p, n, argumenty)
        kiedy = time.time()
        try:
            wynik = f(p, n, argumenty)
        except Exception as e:
            _krok(p, n, argumenty, kiedy, blad=str(e) or type(e).__name__)
            raise
        _krok(p, n, argumenty, kiedy, wynik=wynik)
        return wynik

    return g


def _krok(p: Praca, n: Narzedzie, argumenty: Any, kiedy: float, *, wynik: Any = None, blad: str = "") -> None:
    from openkamil import czynnosci, narzedzia, powtorki

    def zapis() -> None:
        a = argumenty if isinstance(argumenty, dict) else {}
        co = czynnosci.z_narzedzia(n.nazwa, a, opis=n.opis, czyta=n.podglad is None)
        tekst = wynik[0] if isinstance(wynik, tuple) else wynik
        _dopisz_krok(
            p,
            Krok(
                kiedy,
                co.pl if co is not None else _krotko(n.skrot or n.opis.split(". ")[0], 80),
                _krotko(narzedzia._co_robi(p, n, a), MAX_OPISU),
                # Wynik czytania to treść cudzych maili i stron: w historii wystarczy, co Kamil czytał.
                powtorki.krotko(tekst) if isinstance(tekst, str) and not n.czyta else "",
                _krotko(blad, MAX_POWODU),
                p.pomocnik,
            ),
        )

    _bezpiecznie("krok", zapis, None)


def zamykane(p: Praca) -> None:
    """Koniec sesji narzędzi: zlecenie bez ani jednego kroku też zostaje w historii."""
    if not p.pomocnik and not p.przeglad and (p.slad or p.zlecenie):
        _bezpiecznie("koniec sesji", lambda: _zlecenie(p), None)


def koniec(kl: str | None, stan: str, pliki: bool | Iterable[str] = ()) -> None:
    """Wynik próby. Zatrzymanie przez człowieka zapisane wcześniej zostaje zatrzymaniem."""
    if kl is None:
        return
    nazwy = [str(x) for x in pliki] if not isinstance(pliki, bool) else []

    def zapis() -> None:
        db = _db()
        w = db.execute(
            "SELECT id, dane FROM prace WHERE klucz=ukryj(?) AND stan=? ORDER BY id DESC LIMIT 1", (kl, TRWA)
        ).fetchone()
        if w is None:
            return
        d = _odszyfruj(w[1])
        if nazwy:
            d["pliki"] = list(dict.fromkeys([*(d.get("pliki") or []), *nazwy]))[:20]
        db.execute("UPDATE prace SET stan=?, koniec=?, dane=? WHERE id=?", (stan, time.time(), _zaszyfruj(d), w[0]))

    _bezpiecznie("koniec zlecenia", zapis, None)


def powod(kl: str | None, tekst: str) -> None:
    """Czemu ostatnia praca z tym kluczem nie wyszła, słowami, które dostał człowiek (okno i telefon). Zlecenie z
    kolejki ma swój powód w niej."""

    def zapis() -> None:
        db = _db()
        w = db.execute("SELECT id, dane FROM prace WHERE klucz=ukryj(?) ORDER BY id DESC LIMIT 1", (kl,)).fetchone()
        if w is not None:
            d = _odszyfruj(w[1]) | {"powod": _krotko(tekst, MAX_POWODU)}
            db.execute("UPDATE prace SET dane=? WHERE id=?", (_zaszyfruj(d), w[0]))

    if kl:
        _bezpiecznie("powód", zapis, None)


# --- stałe zadania ----------------------------------------------------------------------------------------------------
def _wiersz_rutyny(id_: int) -> dict | None:
    from openkamil.db import sesja
    from openkamil.db.modele import Rutyna
    from openkamil.rutyny import _kto, _utc

    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None:
            return None
        return {
            "kto": _kto(r),
            "rozmowa": z_miejsca(r),
            "nastepna": d.timestamp() if (d := _utc(r.nastepna)) else None,
            "ostatnio": d.timestamp() if (d := _utc(r.ostatnio)) else None,
            "aktywna": bool(r.aktywna),
            "wynik": r.wynik,
            "nazwa": r.nazwa,
            "prywatna": bool(r.prywatna) or bool(r.mail),
            "kanal": r.kanal,
        }


def _numer_uruchomienia(id_: int) -> int | None:
    from sqlalchemy import select

    from openkamil.db import sesja
    from openkamil.db.modele import ZlecenieWKolejce

    with sesja() as s:
        q = select(ZlecenieWKolejce.id).where(ZlecenieWKolejce.rutyna_id == id_)
        return s.scalar(q.order_by(ZlecenieWKolejce.id.desc()).limit(1))


def _dopisz_bieg(id_: int, r: dict, stan: str, plan: float | None, kiedy: float, **pola: Any) -> None:
    db = _db()
    powod = _krotko(pola.get("powod"), MAX_POWODU)
    if stan in POWTARZALNE:
        w = db.execute("SELECT id, stan, dane FROM biegi WHERE rutyna=? ORDER BY id DESC LIMIT 1", (id_,)).fetchone()
        if w is not None and w[1] == stan and _odszyfruj(w[2]).get("powod", "") == powod:
            db.execute("UPDATE biegi SET ile=ile+1, koniec=? WHERE id=?", (kiedy, w[0]))
            return
    dane = {"nazwa": r["nazwa"], "prywatna": r["prywatna"], **({"powod": powod} if powod else {})}
    db.execute(
        "INSERT INTO biegi (rutyna, kto, rozmowa, plan, kiedy, koniec, stan, ile, nr, dane) "
        "VALUES (?,ukryj(?),ukryj(?),?,?,?,?,1,?,?)",
        (id_, r["kto"], r["rozmowa"], plan, kiedy, None if stan == TRWA else kiedy, stan, pola.get("nr"), _zaszyfruj(dane)),
    )  # fmt: skip


def _otwarty(id_: int) -> tuple[int, dict] | None:
    w = _db().execute(
        "SELECT id, dane FROM biegi WHERE rutyna=? AND stan IN (?,?) ORDER BY id DESC LIMIT 1", (id_, TRWA, W_DRODZE)
    ).fetchone()  # fmt: skip
    return (w[0], _odszyfruj(w[1])) if w is not None else None


@contextmanager
def pora(id_: int, teraz: datetime, polaczony: Callable[[str], bool]) -> Iterator[None]:
    """Zegar obsługuje porę tego zadania. Co z tego wyszło, widać po samym zadaniu przed i po, więc historia nie zależy
    od tego, którą drogą poszedł zegar."""
    przed = _bezpiecznie("stałe zadanie", lambda: _wiersz_rutyny(id_), None)
    ostatni = _bezpiecznie("ostatnie uruchomienie", lambda: _ostatni_bieg(id_), 0)
    try:
        yield
    except Exception as e:
        if przed is not None:
            t, czemu = teraz.timestamp(), type(e).__name__
            _bezpiecznie(
                "awaria zegara",
                lambda: _dopisz_bieg(id_, przed, AWARIA, przed["nastepna"], t, powod=czemu),
                None,
            )
        raise
    if przed is None or not przed["aktywna"]:
        return

    def zapis() -> None:
        if _ostatni_bieg(id_) != ostatni:
            return  # `wynik_zadania` zapisał je już po drodze (np. nieczytelny warunek)
        po = _wiersz_rutyny(id_)
        if po is None:
            return
        t, plan = teraz.timestamp(), przed["nastepna"]
        if po["ostatnio"] != przed["ostatnio"]:
            if po["wynik"] == "bez_zmian" and po["ostatnio"] == t and (_numer_swiezy(id_, t) is None):
                _dopisz_bieg(id_, przed, CICHO, plan, t)
            elif (nr := _numer_swiezy(id_, t)) is not None:
                _dopisz_bieg(id_, przed, TRWA, plan, t, nr=nr)
            else:  # przypomnienie i inne, które program robi sam, bez zlecenia dla Kamila
                _dopisz_bieg(id_, przed, BLAD if po["wynik"] == "blad" else GOTOWE, plan, t)
        elif po["nastepna"] == plan and po["aktywna"]:
            if not polaczony(przed["kanal"]):
                _dopisz_bieg(id_, przed, BEZ_POLACZENIA, plan, t)
        elif po["aktywna"]:
            _dopisz_bieg(id_, przed, POPRZEDNIE_TRWA if _w_toku(id_) else PRZERWA, plan, t)

    _bezpiecznie("uruchomienie stałego zadania", zapis, None)


def _ostatni_bieg(id_: int) -> int:
    w = _db().execute("SELECT max(id), sum(ile) FROM biegi WHERE rutyna=?", (id_,)).fetchone()
    return hash((w[0] or 0, w[1] or 0))


def _w_toku(id_: int) -> bool:
    from openkamil.db import sesja
    from openkamil.rutyny import _w_toku as trwa

    with sesja() as s:
        return trwa(s, id_)


def _numer_swiezy(id_: int, t: float) -> int | None:
    """Zlecenie, które ta pora właśnie dodała do kolejki: jeszcze żadne uruchomienie go nie ma."""
    nr = _numer_uruchomienia(id_)
    if nr is None:
        return None
    znane = _db().execute("SELECT 1 FROM biegi WHERE rutyna=? AND nr=?", (id_, nr)).fetchone()
    return None if znane else nr


def wynik_zadania(id_: int, *, ok: bool, blad: str | None = None, cicho: bool = False, w_drodze: bool = False) -> None:
    """Uruchomienie stałego zadania skończone (harmonogram.po_uruchomieniu)."""

    def zapis() -> None:
        stan = W_DRODZE if ok and w_drodze else CICHO if ok and cicho else GOTOWE if ok else BLAD
        t, powod = time.time(), _krotko(blad, MAX_POWODU) if not ok else ""
        if (o := _otwarty(id_)) is not None:
            dane = {k: v for k, v in o[1].items() if k != "powod"} | ({"powod": powod} if powod else {})
            _db().execute("UPDATE biegi SET stan=?, koniec=?, dane=? WHERE id=?", (stan, t, _zaszyfruj(dane), o[0]))
        elif (r := _wiersz_rutyny(id_)) is not None:  # uruchomione poza zegarem albo zanim powstał zapis
            _dopisz_bieg(id_, r, stan, None, t, powod=powod, nr=_numer_swiezy(id_, t))

    _bezpiecznie("wynik stałego zadania", zapis, None)


# --- czytanie ---------------------------------------------------------------------------------------------------------
_POLA_PRACY = "id, nr, odkryj(kto), odkryj(rozmowa), rutyna, start, koniec, stan, dane"
_POLA_BIEGU = "id, rutyna, odkryj(kto), odkryj(rozmowa), plan, kiedy, koniec, stan, ile, nr, dane"


def od_kiedy() -> float:
    """Od kiedy jest zapis: wcześniejszej pracy historia nie zna i mówi to wprost."""
    return _bezpiecznie("początek", lambda: _db().execute("SELECT od FROM poczatek").fetchone()[0], time.time())


def _czyje(osoby: Iterable[str] | None, rozmowa_: str | None) -> tuple[str, list]:
    if osoby is not None:
        osoby = list(osoby)
        return f"kto IN ({','.join(['ukryj(?)'] * len(osoby)) or 'NULL'})", osoby
    return "rozmowa=ukryj(?)", [rozmowa_ or ""]


def prace(*, osoby: Iterable[str] | None = None, rozmowa: str | None = None, id_: int | None = None) -> list[Zlecone]:
    """Zlecenia tych osób albo tej jednej rozmowy, od najnowszego."""

    def czytaj() -> list[Zlecone]:
        gdzie, pola = _czyje(osoby, rozmowa)
        if id_ is not None:
            gdzie, pola = f"{gdzie} AND id=?", [*pola, id_]
        wiersze = _db().execute(f"SELECT {_POLA_PRACY} FROM prace WHERE {gdzie} ORDER BY id DESC", pola).fetchall()  # noqa: S608
        return [Zlecone(*w[:-1], _odszyfruj(w[-1])) for w in wiersze]

    return _bezpiecznie("czytanie zleceń", czytaj, [])


def kroki(id_: int) -> list[Krok]:
    def czytaj() -> list[Krok]:
        wiersze = _db().execute("SELECT kiedy, dane FROM kroki WHERE praca=? ORDER BY kiedy, id", (id_,)).fetchall()
        return [Krok(kiedy=w[0], **{"pl": "", **_odszyfruj(w[1])}) for w in wiersze]

    return _bezpiecznie("czytanie kroków", czytaj, [])


def ile_krokow(ids: Iterable[int]) -> dict[int, int]:
    ids = list(ids)

    def czytaj() -> dict[int, int]:
        znaki = ",".join("?" * len(ids))
        return dict(_db().execute(f"SELECT praca, count(*) FROM kroki WHERE praca IN ({znaki}) GROUP BY praca", ids))  # noqa: S608

    return _bezpiecznie("liczba kroków", czytaj, {}) if ids else {}


def biegi(*, osoby: Iterable[str] | None = None, rozmowa: str | None = None, rutyna: int | None = None) -> list[Bieg]:
    def czytaj() -> list[Bieg]:
        gdzie, pola = _czyje(osoby, rozmowa)
        if rutyna is not None:
            gdzie, pola = f"{gdzie} AND rutyna=?", [*pola, rutyna]
        wiersze = _db().execute(f"SELECT {_POLA_BIEGU} FROM biegi WHERE {gdzie} ORDER BY id DESC", pola).fetchall()  # noqa: S608
        return [Bieg(*w[:-1], _odszyfruj(w[-1])) for w in wiersze]

    return _bezpiecznie("czytanie uruchomień", czytaj, [])


# --- zmiany na liście zleceń, do cofnięcia (lista_zlecen.py) ----------------------------------------------------------
@dataclass
class Zmiana:
    rozmowa: str  # czego dotyczy: razem z tą rozmową znika
    dane: dict
    co: str = ""
    id: int = 0


def zapisz_zmiany(kto_: str, skad: str, co: str, lista: list[Zmiana]) -> int:
    """Jedna prośba to jedna grupa: cofa się w całości. Zwraca jej numer; 0: nie dało się zapisać."""

    def zapis() -> int:
        db, nr = _db(), 0
        for x in lista:
            w = (kto_, x.rozmowa, skad, time.time(), _zaszyfruj({**x.dane, "co": co}))
            id_ = db.execute(
                "INSERT INTO zmiany_listy (kto, rozmowa, skad, kiedy, dane) VALUES (ukryj(?),ukryj(?),ukryj(?),?,?)", w
            ).lastrowid
            nr = nr or id_ or 0
            db.execute("UPDATE zmiany_listy SET grupa=? WHERE id=?", (nr, id_))
        return nr

    return _bezpiecznie("zapis zmian na liście", zapis, 0)


def zmiany(osoby: Iterable[str], *, skad: str | None = None, nr: int | None = None) -> list[Zmiana]:
    """Zmiany z jednej prośby tych osób: wskazanej albo ostatniej. `skad`: tylko zrobione w tej rozmowie."""

    def czytaj() -> list[Zmiana]:
        gdzie, pola = _czyje(osoby, None)
        if skad is not None:
            gdzie, pola = f"{gdzie} AND skad=ukryj(?)", [*pola, skad]
        q = f"SELECT id, odkryj(rozmowa), dane FROM zmiany_listy WHERE {gdzie} AND grupa="  # noqa: S608
        if nr is None:
            q += f"(SELECT max(grupa) FROM zmiany_listy WHERE {gdzie})"  # noqa: S608
            pola = [*pola, *pola]
        else:
            q, pola = q + "?", [*pola, nr]
        wynik = []
        for id_, rozmowa_, dane in _db().execute(q + " ORDER BY id", pola).fetchall():
            d = _odszyfruj(dane)
            wynik.append(Zmiana(rozmowa_, d, d.pop("co", ""), id_))
        return wynik

    return _bezpiecznie("czytanie zmian na liście", czytaj, [])


def do_cofniecia(
    osoby: Iterable[str], *, skad: str | None = None, ile: int = 5
) -> list[tuple[int, float, list[Zmiana]]]:
    """Ostatnie zmiany tych osób, których nie cofnięto: (numer, kiedy, co się zmieniło), od najnowszej."""

    def czytaj() -> list[tuple[int, float]]:
        gdzie, pola = _czyje(osoby, None)
        if skad is not None:
            gdzie, pola = f"{gdzie} AND skad=ukryj(?)", [*pola, skad]
        q = f"SELECT grupa, max(kiedy) FROM zmiany_listy WHERE {gdzie} GROUP BY grupa ORDER BY grupa DESC LIMIT ?"  # noqa: S608
        return _db().execute(q, [*pola, ile]).fetchall()

    osoby = list(osoby)
    grupy = _bezpiecznie("lista zmian do cofnięcia", czytaj, [])
    return [(nr, kiedy, z) for nr, kiedy in grupy if (z := zmiany(osoby, skad=skad, nr=nr))]


def usun_zmiane(id_: int) -> None:
    _bezpiecznie("zmiana cofnięta", lambda: _db().execute("DELETE FROM zmiany_listy WHERE id=?", (id_,)), None)


# --- porządki ---------------------------------------------------------------------------------------------------------
def porzadki(teraz: float, dni: int) -> None:
    if dni <= 0 or not _sciezka().exists():
        return

    def usun() -> None:
        db, granica = _db(), teraz - dni * 24 * 3600
        db.execute("DELETE FROM prace WHERE coalesce(koniec, start) < ?", (granica,))
        db.execute("DELETE FROM kroki WHERE praca NOT IN (SELECT id FROM prace)")
        db.execute("DELETE FROM biegi WHERE coalesce(koniec, kiedy) < ?", (granica,))
        db.execute("DELETE FROM zmiany_listy WHERE kiedy < ?", (granica,))

    _bezpiecznie("porządki", usun, None)


def zapomnij(rozmowa: str | None = None) -> None:
    """Cała historia („Usuń moje dane”) albo jedna rozmowa, którą człowiek usunął."""
    if not _sciezka().exists():
        return

    def usun() -> None:
        if rozmowa is None:
            _zamknij()
            _sciezka().unlink(missing_ok=True)
            return
        _db().execute("DELETE FROM kroki WHERE praca IN (SELECT id FROM prace WHERE rozmowa=ukryj(?))", (rozmowa,))
        _db().execute("DELETE FROM prace WHERE rozmowa=ukryj(?)", (rozmowa,))
        _db().execute("DELETE FROM zmiany_listy WHERE rozmowa=ukryj(?)", (rozmowa,))

    _bezpiecznie("usuwanie", usun, None)
