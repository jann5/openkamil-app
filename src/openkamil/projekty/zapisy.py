"""Wpisy, które programy projektów trzymają we własnych plikach: bazy SQLite, listy JSON i CSV, wysłane pliki.

Program pisze Kamil, więc układ danych za każdym razem jest inny. Dlatego nie zgadujemy, co znaczy która kolumna:
- `wczytaj` rozkłada każdy wpis na wartości (imię, telefon, data…), bez nazw pól;
- `porownaj` sprawdza, czy wpisy ludzi są w danych po zmianie, choćby pod inną nazwą kolumny, tabeli albo w innym pliku.
  Tak widać zarówno skasowany wpis, jak i nową wersję programu, która założyła pustą bazę obok starej;
- `wiersze` i `usun` pokazują i usuwają konkretne wpisy, gdy prosi o to człowiek.

Plik bazy pisał program z piaskownicy, więc czytamy jego kopię, bez zaufania do zapisanego w niej kodu SQL.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil.projekty import pliki

NAGLOWEK = b"SQLite format 3\0"
OBOK = ("-wal", "-shm", "-journal")  # pliki, które SQLite trzyma obok bazy
LISTY = {"json": "json", "jsonl": "jsonl", "ndjson": "jsonl", "csv": "csv", "tsv": "csv"}
MAX_BAZA = 500 * 1024 * 1024
MAX_LISTA = 20 * 1024 * 1024
MAX_WIERSZY = 200_000
MAX_GLEBOKO = 4
PRZYKLADOW = 3
# Tego program pilnuje sam i ma prawo to czyścić: wygasłe sesje nie są wpisami ludzi.
_NIE_WPISY = re.compile(
    r"(?:^|[_./])(?:sess(?:ion|je|ja)?s?|sesje?|tokens?|tokeny|cache|logs?|migra\w*|tmp|sqlite_\w*)(?:$|[_.])", re.I
)
_TAJNE = re.compile(r"has[lł]o|passw|hash|salt|\bsol\b|token|secret|sekret", re.I)


@dataclass(frozen=True)
class Zrodlo:
    """Tabela w bazie albo lista w pliku."""

    plik: str  # względem folderu, w którym pracuje program
    tabela: str = ""
    rodzaj: str = "sqlite"


@dataclass(frozen=True)
class Wpis:
    zrodlo: Zrodlo
    wartosci: frozenset[str]
    opis: str


@dataclass
class Zapisy:
    pliki: dict[str, int] = field(default_factory=dict)  # wszystkie pliki danych: ścieżka i rozmiar
    ile: dict[Zrodlo, int] = field(default_factory=dict)
    wpisy: list[Wpis] = field(default_factory=list)

    def razem(self) -> int:
        return sum(self.ile.values())


def glowny(wzgledna: str) -> str:
    """„baza.db-wal” → „baza.db”; inne bez zmian."""
    return next((wzgledna.removesuffix(k) for k in OBOK if wzgledna.endswith(k)), wzgledna)


def rodzaj(korzen: Path, wzgledna: str) -> str:
    """„sqlite”, „json”, „jsonl”, „csv” albo „” (zwykły plik)."""
    if (r := LISTY.get(wzgledna.rpartition(".")[2].lower())) is not None:
        return r
    try:
        with pliki.otworz(korzen, wzgledna) as f:
            return "sqlite" if f.read(len(NAGLOWEK)) == NAGLOWEK else ""
    except OSError:
        return ""


# --- czytanie ---------------------------------------------------------------------------------------------------------
def _stan(korzen: Path, wzgledna: str) -> tuple:
    wynik = []
    for k in ("", "-wal"):
        try:
            with pliki.otworz(korzen, wzgledna + k) as f:
                st = os.fstat(f.fileno())
                wynik.append((st.st_size, st.st_mtime_ns))
        except OSError:
            wynik.append(None)
    return tuple(wynik)


def przepisz_baze(korzen: Path, wzgledna: str, cel: Path) -> None:
    """Baza (z dziennikiem zapisu) skopiowana tak, żeby była spójna, choć program może właśnie do niej pisać."""
    for _ in range(6):
        przed = _stan(korzen, wzgledna)
        for k in ("", "-wal", "-journal"):
            try:
                with pliki.otworz(korzen, wzgledna + k) as f, open(f"{cel}{k}", "wb") as g:
                    shutil.copyfileobj(f, g, 1 << 20)
            except FileNotFoundError:
                if not k:
                    raise
                Path(f"{cel}{k}").unlink(missing_ok=True)
        if _stan(korzen, wzgledna) == przed:
            return
        time.sleep(0.1)


@contextmanager
def _baza(korzen: Path, wzgledna: str) -> Iterator[tuple[sqlite3.Connection, Path]]:
    with tempfile.TemporaryDirectory(prefix="kamil-baza-") as tmp:
        p = Path(tmp) / "baza"
        przepisz_baze(korzen, wzgledna, p)
        if p.stat().st_size > MAX_BAZA:
            raise sqlite3.DatabaseError("za duża baza")
        c = sqlite3.connect(p, timeout=5)
        try:
            c.execute("PRAGMA trusted_schema=OFF")
            c.text_factory = lambda b: b.decode("utf-8", "replace")
            yield c, p
        finally:
            c.close()


def _n(nazwa: str) -> str:
    return '"' + nazwa.replace('"', '""') + '"'


def _tabele(c: sqlite3.Connection) -> list[str]:
    wszystkie = c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall()
    wirtualne = tuple(n for n, sql in wszystkie if re.match(r"\s*CREATE\s+VIRTUAL", str(sql or ""), re.I))
    return [
        n
        for n, _ in wszystkie
        if not n.startswith("sqlite_") and n not in wirtualne and not n.startswith(tuple(f"{w}_" for w in wirtualne))
    ]


def czy_wpisy(tabela: str) -> bool:
    return not _NIE_WPISY.search(tabela)


def _wartosc(w: Any) -> Iterator[str]:  # noqa: ANN401 - wartość z cudzej bazy
    if w is None or isinstance(w, bool):
        return
    if isinstance(w, int | float):
        if abs(w) >= 1000:
            yield str(int(w)) if float(w).is_integer() else str(w)
    elif isinstance(w, bytes):
        if len(w) >= 8:
            yield hashlib.sha256(w).hexdigest()
    elif isinstance(w, dict):
        for k, x in w.items():
            yield from _wartosc(str(k)) if isinstance(x, dict) else ()
            yield from _wartosc(x)
    elif isinstance(w, list):
        for x in w:
            yield from _wartosc(x)
    else:
        t = str(w)
        if t[:1] in ("{", "["):
            try:
                yield from _wartosc(json.loads(t))
                return
            except (ValueError, RecursionError):
                pass
        t = "".join(z for z in t.casefold() if z.isalnum())
        if len(t) >= 3:
            yield t if len(t) <= 120 else hashlib.sha256(t.encode("utf-8", "replace")).hexdigest()


def _do_opisu(pary: Iterable[tuple[str, Any]]) -> str:
    """Kilka pierwszych wartości, po których człowiek pozna wpis; bez haseł i numerów technicznych."""
    wynik: list[str] = []
    for k, w in pary:
        if w is None or isinstance(w, bool | bytes | dict | list) or w == "" or str(k).lower() in ("id", "uuid"):
            continue
        if _TAJNE.search(str(k)):
            continue
        wynik.append(" ".join(str(w).split())[:60])
        if len(wynik) == 4:
            break
    return ", ".join(wynik)


def _z_json(d: Any, plik: str, rodzaj_: str) -> Iterator[tuple[Zrodlo, str, Any]]:  # noqa: ANN401
    """(lista, klucz wpisu, wpis) dla każdego wpisu w dokumencie JSON."""

    def idz(w: Any, droga: str, gleboko: int) -> Iterator[tuple[Zrodlo, str, Any]]:  # noqa: ANN401
        z = Zrodlo(plik, droga, rodzaj_)
        if isinstance(w, list):
            for i, x in enumerate(w, 1):
                yield z, _klucz(x, i), x
            return
        if not isinstance(w, dict):
            return
        proste = {}
        for k, x in w.items():
            if isinstance(x, list) and gleboko < MAX_GLEBOKO:
                yield from idz(x, f"{droga}.{k}".lstrip("."), gleboko + 1)
            elif isinstance(x, dict) and gleboko < MAX_GLEBOKO and any(isinstance(y, dict | list) for y in x.values()):
                yield from idz(x, f"{droga}.{k}".lstrip("."), gleboko + 1)
            elif isinstance(x, dict):
                yield z, str(k), {"": k, **x}
            else:
                proste[k] = x
        if proste:
            yield z, "", proste

    yield from idz(d, "", 0)


def _klucz(x: Any, nr: int) -> str:  # noqa: ANN401
    if isinstance(x, dict):
        for k in ("id", "_id", "uuid"):
            if isinstance(x.get(k), str | int) and not isinstance(x.get(k), bool):
                return str(x[k])
    return f"#{nr}"


def _lista(korzen: Path, wzgledna: str, r: str) -> list[tuple[Zrodlo, str, Any]]:
    t = pliki.czytaj(korzen, wzgledna, MAX_LISTA).decode("utf-8-sig", "replace")
    if r == "json":
        return list(_z_json(json.loads(t), wzgledna, r))
    z = Zrodlo(wzgledna, "", r)
    if r == "jsonl":
        wiersze = [json.loads(x) for x in t.splitlines() if x.strip()]
        return [(z, _klucz(x, i), x) for i, x in enumerate(wiersze, 1)]
    tabela = list(csv.reader(io.StringIO(t), delimiter=_rozdziel(wzgledna, t)))
    if not tabela:
        return []
    glowka = tabela[0]
    return [
        (z, f"#{i}", dict(zip([k or str(n) for n, k in enumerate(glowka)], w, strict=False)))
        for i, w in enumerate(tabela[1:], 1)
        if any(w)
    ]


def _rozdziel(wzgledna: str, t: str) -> str:
    if wzgledna.lower().endswith(".tsv"):
        return "\t"
    pierwsza = t.split("\n", 1)[0]
    return max(",;\t", key=pierwsza.count)


def wczytaj(korzen: Path, lista: Iterable[tuple[str, int]]) -> Zapisy:
    """Wpisy ze wszystkich podanych plików (ścieżka, rozmiar). Uszkodzony albo nieznany plik liczy się jako plik."""
    wynik = Zapisy()
    for wzgledna, rozmiar in lista:
        if wzgledna != glowny(wzgledna):
            continue
        wynik.pliki[wzgledna] = rozmiar
        r = rodzaj(korzen, wzgledna)
        try:
            if r == "sqlite":
                _wczytaj_baze(korzen, wzgledna, wynik)
            elif r:
                for z, _, x in _lista(korzen, wzgledna, r):
                    if not czy_wpisy(z.tabela or Path(z.plik).stem):
                        continue
                    wynik.ile[z] = wynik.ile.get(z, 0) + 1
                    pary = x.items() if isinstance(x, dict) else [("", x)]
                    wynik.wpisy.append(Wpis(z, frozenset(_wartosc(x)), _do_opisu(pary)))
        except (OSError, ValueError, RecursionError, sqlite3.Error, csv.Error):
            continue
    return wynik


def _wczytaj_baze(korzen: Path, wzgledna: str, wynik: Zapisy) -> None:
    with _baza(korzen, wzgledna) as (c, _):
        for t in _tabele(c):
            if not czy_wpisy(t):
                continue
            z = Zrodlo(wzgledna, t)
            wynik.ile[z] = c.execute(f"SELECT count(*) FROM {_n(t)}").fetchone()[0]  # noqa: S608
            if wynik.ile[z] > MAX_WIERSZY:
                continue
            k = c.execute(f"SELECT * FROM {_n(t)}")  # noqa: S608
            nazwy = [o[0] for o in k.description]
            for w in k:
                wartosci = frozenset(v for x in w for v in _wartosc(x))
                wynik.wpisy.append(Wpis(z, wartosci, _do_opisu(zip(nazwy, w, strict=True))))


# --- czy wpisy ludzi zostały ------------------------------------------------------------------------------------------
def nazwa(z: Zrodlo, folder: str = "") -> str:
    """„rezerwacje (baza.db)” dla człowieka i Kamila."""
    p = z.plik.removeprefix(f"{folder}/") if folder else z.plik
    return f"{z.tabela} ({p})" if z.tabela else p


def _brakujace(stare: list[Wpis], nowe: Iterable[Wpis], mniej: bool) -> list[Wpis]:
    """Wpisy, z których w nowych danych nie została nawet połowa wartości. Każda wartość liczy się tyle razy, ile razy
    jest, więc jeden zachowany „Jan” nie udaje dwóch."""
    sa = Counter(v for w in nowe for v in w.wartosci)
    brak = []
    for w in stare:
        if not w.wartosci:
            continue
        trafione = [v for v in w.wartosci if sa[v] > 0]
        if len(trafione) * 2 > len(w.wartosci) or (len(trafione) * 2 == len(w.wartosci) and not mniej):
            sa.subtract(trafione)
        else:
            brak.append(w)
    return brak


def porownaj(stare: Zapisy, nowe: Zapisy, folder: str = "") -> list[str]:
    """Czego z danych ludzi nie ma po zmianie, po jednym zdaniu na tabelę albo plik. Pusta lista: wszystko zostało."""
    brak = _brakujace(stare.wpisy, nowe.wpisy, nowe.razem() < stare.razem())
    wg_zrodla: dict[Zrodlo, list[Wpis]] = {}
    for w in brak:
        wg_zrodla.setdefault(w.zrodlo, []).append(w)
    przybylo = sum(max(0, n - stare.ile.get(z, 0)) for z, n in nowe.ile.items())
    wynik = []
    for z, ile in stare.ile.items():
        znikly = wg_zrodla.get(z, [])
        mniej = ile - nowe.ile[z] if z in nowe.ile else 0
        if not znikly and mniej <= przybylo:  # przeniesione do innej tabeli, a stara zostaje pusta
            mniej = 0
        ubylo = max(len(znikly), mniej)
        if ubylo > 0:
            np = "; ".join(w.opis for w in znikly[:PRZYKLADOW] if w.opis)
            wynik.append(f"{nazwa(z, folder)}: {ubylo} z {ile} wpisów" + (f", np. {np}" if np else ""))
            continue
        # Nowy plik z tą samą tabelą: program czyta teraz z niego, a wpisy ludzi leżą w starym.
        for n in nowe.ile:
            if z.tabela and n.tabela == z.tabela and n.plik not in stare.pliki and ile:
                swoje = [w for w in stare.wpisy if w.zrodlo == z]
                tam = [w for w in nowe.wpisy if w.zrodlo == n]
                if nowe.ile[n] < ile or _brakujace(swoje, tam, mniej=True):
                    wynik.append(
                        f"{nazwa(z, folder)}: program założył nowy plik {nazwa(n, folder)} i nie widzi w nim {ile} wpisów"
                    )
                    break
    nazwy = Counter((Path(p).name, r) for p, r in nowe.pliki.items())
    for p, r in stare.pliki.items():
        if p in {z.plik for z in stare.ile} or r == 0 or p.lower().endswith((".log", ".pid", ".lock", ".tmp")):
            continue
        jest = nowe.pliki.get(p)
        if jest is None and nazwy[Path(p).name, r] == 0:
            wynik.append(f"plik {p.removeprefix(f'{folder}/')}")
        elif jest is not None and jest * 2 < r and rodzaj_z_nazwy(p) == "":
            wynik.append(f"plik {p.removeprefix(f'{folder}/')} skurczył się z {r} do {jest} bajtów")
    return wynik


def rodzaj_z_nazwy(p: str) -> str:
    return LISTY.get(p.rpartition(".")[2].lower(), "")


# --- konkretne wpisy --------------------------------------------------------------------------------------------------
def _klucz_tabeli(c: sqlite3.Connection, t: str) -> list[str]:
    """Kolumny klucza głównego; pusta lista: tylko numer wiersza."""
    return [w[1] for w in sorted(c.execute(f"PRAGMA table_info({_n(t)})"), key=lambda w: w[5]) if w[5]]


def _ma_numer(c: sqlite3.Connection, t: str) -> bool:
    try:
        c.execute(f"SELECT rowid FROM {_n(t)} LIMIT 1")  # noqa: S608
        return True
    except sqlite3.OperationalError:
        return False


def _numer_wpisu(w: dict[str, Any], klucze: list[str], rowid: Any) -> str:  # noqa: ANN401
    if len(klucze) == 1:
        return str(w[klucze[0]])
    if rowid is not None:
        return str(rowid)
    return "|".join(str(w[k]) for k in klucze)


def _wiersze_bazy(c: sqlite3.Connection, t: str) -> list[tuple[str, dict[str, Any], tuple]]:
    """(numer dla Kamila, pola, warunek usunięcia)."""
    klucze, numer = _klucz_tabeli(c, t), _ma_numer(c, t)
    k = c.execute(f"SELECT {'rowid, ' if numer else 'NULL, '}* FROM {_n(t)}")  # noqa: S608
    nazwy = [o[0] for o in k.description][1:]
    wynik = []
    for rowid, *w in k.fetchmany(MAX_WIERSZY):
        pola = dict(zip(nazwy, w, strict=True))
        gdzie = (
            ("rowid = ?", [rowid])
            if numer
            else (" AND ".join(f"{_n(x)} = ?" for x in klucze), [pola[x] for x in klucze])
        )
        wynik.append((_numer_wpisu(pola, klucze, rowid), pola, gdzie))
    return wynik


def _bez_hasel(w: Any) -> Any:  # noqa: ANN401
    if isinstance(w, dict):
        return {k: "(ukryte)" if _TAJNE.search(str(k)) and x else _bez_hasel(x) for k, x in w.items()}
    if isinstance(w, list):
        return [_bez_hasel(x) for x in w]
    if isinstance(w, bytes):
        return f"({len(w)} bajtów)"
    return w


def wiersze(korzen: Path, z: Zrodlo) -> list[tuple[str, Any]]:
    """(numer wpisu, treść bez haseł), najnowsze na początku."""
    if z.rodzaj == "sqlite":
        with _baza(korzen, z.plik) as (c, _):
            wynik = [(nr, _bez_hasel(w)) for nr, w, _ in _wiersze_bazy(c, z.tabela)]
    else:
        wynik = [(k, _bez_hasel(x)) for y, k, x in _lista(korzen, z.plik, z.rodzaj) if y == z]
    return wynik[::-1]


@dataclass
class Usuniete:
    wpisy: list[Any]
    nie_ma: list[str]
    przy_okazji: dict[str, int]  # inne tabele, z których baza usuwa powiązane wiersze
    tresc: bytes = b""
    znikly: dict[str, list[Any]] = field(default_factory=dict)  # tabela → klucze wierszy, dla `przywracanie`


def bez_wpisow(korzen: Path, z: Zrodlo, numery: Iterable[str]) -> Usuniete:
    """Plik bez tych wpisów. Niczego jeszcze nie zapisuje: to samo idzie na kartę zgody i do prawdziwego usunięcia."""
    chce = list(dict.fromkeys(str(n).strip() for n in numery))
    if z.rodzaj == "sqlite":
        return _bez_wierszy(korzen, z, chce)
    wszystkie = [(k, x) for y, k, x in _lista(korzen, z.plik, z.rodzaj) if y == z]
    trafione = [(k, x) for k, x in wszystkie if k in chce and k]
    wynik = Usuniete([_bez_hasel(x) for _, x in trafione], [n for n in chce if n not in {k for k, _ in trafione}], {})
    if not trafione:
        return wynik
    t = pliki.czytaj(korzen, z.plik, MAX_LISTA).decode("utf-8-sig", "replace")
    if z.rodzaj == "json":
        wynik.tresc = _json_bez(t, z.tabela, {k for k, _ in trafione})
    elif z.rodzaj == "jsonl":
        linie = [x for x in t.splitlines() if x.strip()]
        zostaja = [x for i, x in enumerate(linie, 1) if _klucz(json.loads(x), i) not in chce]
        wynik.tresc = "".join(f"{x}\n" for x in zostaja).encode()
    else:
        d = _rozdziel(z.plik, t)
        tabela = list(csv.reader(io.StringIO(t), delimiter=d))
        bez = {int(k[1:]) for k, _ in trafione}
        s = io.StringIO()
        csv.writer(s, delimiter=d, lineterminator="\r\n" if "\r\n" in t else "\n").writerows(
            w for i, w in enumerate(tabela) if i not in bez
        )
        wynik.tresc = s.getvalue().encode()
    return wynik


def _json_bez(t: str, tabela: str, klucze: set[str]) -> bytes:
    d = json.loads(t)

    def bez(w: Any) -> Any:  # noqa: ANN401
        if isinstance(w, list):
            return [x for i, x in enumerate(w, 1) if _klucz(x, i) not in klucze]
        return {k: x for k, x in w.items() if not (isinstance(x, dict) and str(k) in klucze)}

    if not tabela:
        d = bez(d)
    else:
        gdzie, k = _nad(d, tabela)
        gdzie[k] = bez(gdzie[k])
    return zapis_json(d, t)


def _nad(d: Any, tabela: str) -> tuple[Any, Any]:  # noqa: ANN401
    """(obiekt, klucz) listy o tej drodze."""
    gdzie, reszta = d, tabela
    # Klucze mogą mieć kropki w środku, więc dopasowujemy najdłuższy pasujący.
    while True:
        k = max((k for k in gdzie if reszta == str(k) or reszta.startswith(f"{k}.")), key=lambda k: len(str(k)))
        if reszta == str(k):
            return gdzie, k
        gdzie, reszta = gdzie[k], reszta[len(str(k)) + 1 :]


def w_drodze(d: Any, tabela: str) -> Any:  # noqa: ANN401
    """Lista (albo obiekt z wpisami pod kluczami) o tej drodze w dokumencie."""
    if not tabela:
        return d
    gdzie, k = _nad(d, tabela)
    return gdzie[k]


def zapis_json(d: Any, t: str) -> bytes:  # noqa: ANN401
    """Dokument z takimi wcięciami, jakie miał w `t`."""
    m = re.search(r"\n([ \t]+)\S", t)
    wciecie = None if m is None else ("\t" if m[1][0] == "\t" else len(m[1]))
    return (json.dumps(d, ensure_ascii=False, indent=wciecie) + ("\n" if t.endswith("\n") else "")).encode()


def _klucze_wierszy(c: sqlite3.Connection, t: str) -> list[tuple]:
    co = "rowid" if _ma_numer(c, t) else ", ".join(map(_n, _klucz_tabeli(c, t)))
    return [tuple(w) for w in c.execute(f"SELECT {co} FROM {_n(t)}")]  # noqa: S608


def _bez_wierszy(korzen: Path, z: Zrodlo, chce: list[str]) -> Usuniete:
    with _baza(korzen, z.plik) as (c, p):
        if z.tabela not in _tabele(c):
            return Usuniete([], chce, {})
        c.execute("PRAGMA foreign_keys=ON")
        trafione = [(nr, w, g) for nr, w, g in _wiersze_bazy(c, z.tabela) if nr in chce]
        wynik = Usuniete(
            [_bez_hasel(w) for _, w, _ in trafione], [n for n in chce if n not in {t[0] for t in trafione}], {}
        )
        if not trafione:
            return wynik
        przed = {t: _klucze_wierszy(c, t) for t in _tabele(c)}
        with c:
            for _, _, (warunek, wartosci) in trafione:
                c.execute(f"DELETE FROM {_n(z.tabela)} WHERE {warunek}", wartosci)  # noqa: S608
        for t, bylo in przed.items():
            zostaly = set(_klucze_wierszy(c, t))
            if not (ubylo := [k for k in bylo if k not in zostaly]):
                continue
            wynik.znikly[t] = [list(k) for k in ubylo]
            if (n := len(ubylo) - (len(trafione) if t == z.tabela else 0)) > 0:
                wynik.przy_okazji[t] = n
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.close()
        wynik.tresc = p.read_bytes()
        return wynik
