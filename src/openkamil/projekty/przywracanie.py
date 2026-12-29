"""Powrót usuniętych wpisów bez ruszania tych, które ludzie dodali później.

Przed usunięciem wpisów powstaje pełna kopia (`wersje.kopia`), a obok niej zapis, co dokładnie zniknęło, także z tabel
powiązanych. Stąd wracają same te wpisy. Kopia sprzed usunięcia czeka 30 dni (`DNI`), jak przy listach.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil.pamiec import BladPamieci
from openkamil.projekty import dane, kopiuj, pliki, rejestr, wersje, zapisy
from openkamil.projekty.rejestr import Projekt

log = logging.getLogger(__name__)

DNI = 30
USUNIETE = "usuniete"  # w opisie kopii: co zniknęło
PRZYWROCONE = "przywrocone"


@dataclass
class Powrot:
    wrocilo: int = 0
    bylo: int = 0  # już są na miejscu
    nowe_numery: int = 0  # numer zajął w międzyczasie inny wpis
    nie_weszly: list[str] = field(default_factory=list)


def zapamietaj(p: Projekt, kopia: str, co: dict[str, Any]) -> None:
    k = wersje._kopie(p) / kopia / "opis.json"
    d = json.loads(k.read_text(encoding="utf-8"))
    tmp = k.with_suffix(".tmp")
    tmp.write_text(json.dumps(d | co, ensure_ascii=False), encoding="utf-8")
    tmp.replace(k)


def usuniecia(p: Projekt) -> list[dict[str, Any]]:
    """Kopie sprzed usunięcia wpisów, od najnowszej, które da się jeszcze przywrócić."""
    return [d for d in wersje.lista_kopii(p) if d.get(USUNIETE) and not d.get(PRZYWROCONE)]


def przywroc(p: Projekt, nazwa: str) -> Powrot:
    with wersje.blokada(p.id):
        k = wersje._folder_kopii(p, nazwa)
        opis = wersje._opis_kopii(k)
        co = opis.get(USUNIETE)
        if not isinstance(co, dict):
            raise BladPamieci(
                f"kopia „{nazwa}” nie powstała przy usuwaniu wpisów. Całe wpisy z tamtej chwili wrócą z co=dane"
            )
        if opis.get(PRZYWROCONE):
            raise BladPamieci(f"wpisy usunięte wtedy (kopia {nazwa}) już wróciły, drugi raz by się powtórzyły")
        if co.get("zbior"):
            w = _do_zbioru(p, k / "wpisy.sqlite", str(co["zbior"]), list(co.get("numery") or []))
        else:
            w = _do_pliku(p, k, co)
        if not w.nie_weszly:
            zapamietaj(p, nazwa, {PRZYWROCONE: time.time()})
        return w


def _do_zbioru(p: Projekt, kopia: Path, zbior: str, numery: list[str]) -> Powrot:
    w = Powrot()
    z = sqlite3.connect(kopia)
    try:
        wiersze = [
            r
            for n in numery
            for r in z.execute(
                "SELECT nr, zbior, id, czas, wersja, dane FROM wpisy WHERE id = ? AND zbior = ?", (n, zbior)
            )
        ]
    finally:
        z.close()
    with dane._baza(p.id) as c:
        for nr, *reszta in sorted(wiersze):
            if c.execute("SELECT 1 FROM wpisy WHERE id = ?", (reszta[1],)).fetchone():
                w.bylo += 1
                continue
            zajety = c.execute("SELECT 1 FROM wpisy WHERE nr = ?", (nr,)).fetchone()
            c.execute(
                "INSERT INTO wpisy (nr, zbior, id, czas, wersja, dane) VALUES (?, ?, ?, ?, ?, ?)",
                (None if zajety else nr, *reszta),
            )
            w.wrocilo += 1
    return w


def _do_pliku(p: Projekt, k: Path, co: dict[str, Any]) -> Powrot:
    z = zapisy.Zrodlo(str(co["plik"]), str(co.get("tabela") or ""), str(co["rodzaj"]))
    x = wersje._u_ludzi(p)
    w_projekcie = z.plik.startswith(f"{p.folder}/")
    stary = f"pliki/{z.plik.removeprefix(f'{p.folder}/')}" if w_projekcie else f"poza/{z.plik}"
    wersje._zmieniane.add(p.id)
    try:
        wersje._zatrzymaj_ludzi(p)
        if not pliki.jest_plik(x.praca, z.plik):
            raise BladPamieci(
                f"obecna wersja trzyma wpisy gdzie indziej niż w {z.plik}. Całość z tamtej chwili wróci z co=wszystko"
            )
        wersje.kopia(p, "przed przywróceniem usuniętych wpisów")
        if z.rodzaj == "sqlite":
            w, tresc = _do_bazy(x.praca, z, k, stary, dict(co.get("znikly") or {}))
        else:
            w, tresc = _do_listy(x.praca, z, k, stary, {str(n) for n in co.get("numery") or []})
        if w.wrocilo:
            pliki.zapisz(x.praca, z.plik, tresc)
            for obok in zapisy.OBOK if z.rodzaj == "sqlite" else ():
                kopiuj.usun(x.praca, z.plik + obok)
        return w
    finally:
        wersje._zmieniane.discard(p.id)


# --- baza SQLite ------------------------------------------------------------------------------------------------------
def _kolejnosc(c: sqlite3.Connection, tabele: list[str]) -> list[str]:
    """Najpierw tabele, na które wskazują inne: nowy numer rodzica musi być znany przed dzieckiem."""
    wynik: list[str] = []

    def dodaj(t: str, droga: tuple[str, ...]) -> None:
        for r in c.execute(f"PRAGMA foreign_key_list({zapisy._n(t)})").fetchall():
            if r[2] in tabele and r[2] not in (*droga, *wynik):
                dodaj(r[2], (*droga, t))
        if t not in wynik:
            wynik.append(t)

    for t in tabele:
        dodaj(t, ())
    return wynik


def _do_bazy(korzen: Path, z: zapisy.Zrodlo, k: Path, stary: str, znikly: dict[str, list]) -> tuple[Powrot, bytes]:
    w = Powrot()
    with zapisy._baza(k, stary) as (s, _), zapisy._baza(korzen, z.plik) as (c, plik):
        sa = zapisy._tabele(c)
        if brak := [t for t in znikly if t not in sa]:
            raise BladPamieci(f"obecna wersja nie ma już tabeli: {', '.join(brak)}. Całość wróci z co=wszystko")
        zle = len(c.execute("PRAGMA foreign_key_check").fetchall())
        numery: dict[tuple[str, Any], Any] = {}  # numer zajęty w międzyczasie → nowy
        for t in _kolejnosc(c, list(znikly)):
            _do_tabeli(s, c, t, znikly[t], numery, w, glowna=t == z.tabela)
        if len(c.execute("PRAGMA foreign_key_check").fetchall()) > zle:
            c.rollback()
            raise BladPamieci(
                "te wpisy wskazują na inne, których już nie ma, więc same nie wrócą. Całe wpisy z tamtej chwili wrócą z "
                "co=dane"
            )
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.close()
        return w, plik.read_bytes()


def _do_tabeli(
    s: sqlite3.Connection,
    c: sqlite3.Connection,
    t: str,
    klucze: list[Any],
    numery: dict[tuple[str, Any], Any],
    w: Powrot,
    *,
    glowna: bool,
) -> None:
    kolumny = [r[1] for r in c.execute(f"PRAGMA table_info({zapisy._n(t)})")]
    obce = [(r[2], r[3]) for r in c.execute(f"PRAGMA foreign_key_list({zapisy._n(t)})")]
    klucz = zapisy._klucz_tabeli(c, t)
    typ = {r[1]: str(r[2]).upper() for r in c.execute(f"PRAGMA table_info({zapisy._n(t)})")}
    licznik = klucz[0] if len(klucz) == 1 and typ.get(klucz[0]) == "INTEGER" else None
    chce = {json.dumps(x, default=str) for x in klucze}
    for _, pola, (_, gdzie) in zapisy._wiersze_bazy(s, t):
        if json.dumps(list(gdzie), default=str) not in chce:
            continue
        nowe = {k: x for k, x in pola.items() if k in kolumny}
        for rodzic, kolumna in obce:
            nowe[kolumna] = numery.get((rodzic, nowe.get(kolumna)), nowe.get(kolumna))
        if klucz and all(k in nowe for k in klucz):
            warunek = " AND ".join(f"{zapisy._n(k)} IS ?" for k in klucz)
            jest = c.execute(
                f"SELECT {', '.join(map(zapisy._n, nowe))} FROM {zapisy._n(t)} WHERE {warunek}",  # noqa: S608
                [nowe[k] for k in klucz],
            ).fetchone()
            if jest is not None and list(jest) == list(nowe.values()):
                w.bylo += glowna
                continue
            if jest is not None and licznik:
                stary = nowe.pop(licznik)
                w.nowe_numery += glowna
            else:
                stary = None
        else:
            stary = None
        try:
            k = c.execute(
                f"INSERT INTO {zapisy._n(t)} ({', '.join(map(zapisy._n, nowe))}) "  # noqa: S608
                f"VALUES ({', '.join('?' * len(nowe))})",
                list(nowe.values()),
            )
        except sqlite3.IntegrityError as e:
            log.info("wpis z %s nie wrócił: %s", t, type(e).__name__)
            w.nie_weszly.append(zapisy._do_opisu(pola.items()) or t)
            continue
        if stary is not None:
            numery[t, stary] = k.lastrowid
        w.wrocilo += glowna


# --- listy: JSON, JSONL, CSV ------------------------------------------------------------------------------------------
def _do_listy(korzen: Path, z: zapisy.Zrodlo, k: Path, stary: str, numery: set[str]) -> tuple[Powrot, bytes]:
    w = Powrot()
    stare = zapisy.Zrodlo(stary, z.tabela, z.rodzaj)
    wracaja = [
        (i, nr, x)
        for i, (nr, x) in enumerate((nr, x) for y, nr, x in zapisy._lista(k, stary, z.rodzaj) if y == stare)
        if nr in numery
    ]
    t = pliki.czytaj(korzen, z.plik, zapisy.MAX_LISTA).decode("utf-8-sig", "replace")
    if z.rodzaj == "csv":
        return _do_csv(t, z, pliki.czytaj(k, stary, zapisy.MAX_LISTA).decode("utf-8-sig", "replace"), numery, w)
    if z.rodzaj == "jsonl":
        sa = [json.loads(x) for x in t.splitlines() if x.strip()]
        nowe = [y for _, _, x in wracaja if (y := _bez_kolizji(x, sa, w)) is not None]
        konce = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in nowe)
        return w, (t + ("" if not t or t.endswith("\n") else "\n") + konce).encode()
    d = json.loads(t)

    def dopisz(gdzie: Any) -> None:  # noqa: ANN401 - lista albo obiekt z pliku człowieka
        for i, nr, x in wracaja:
            if isinstance(gdzie, list):
                if (y := _bez_kolizji(x, gdzie, w)) is not None:
                    gdzie.insert(min(i, len(gdzie)), y)
            elif nr in gdzie:
                w.nie_weszly.append(nr)
            else:
                gdzie[nr] = {a: b for a, b in x.items() if a}
                w.wrocilo += 1

    dopisz(zapisy.w_drodze(d, z.tabela))
    return w, zapisy.zapis_json(d, t)


def _bez_kolizji(x: Any, sa: list[Any], w: Powrot) -> Any | None:  # noqa: ANN401
    """Wpis do wstawienia; gdy jego numer ma już inny, dostaje następny. None: już jest albo nie da się go wstawić."""
    pole = next((k for k in ("id", "_id", "uuid") if isinstance(x, dict) and isinstance(x.get(k), str | int)), None)
    if pole is not None and (ten := [y for y in sa if isinstance(y, dict) and y.get(pole) == x[pole]]):
        if x in ten:
            w.bylo += 1
            return None
        liczby = [y[pole] for y in sa if isinstance(y, dict) and type(y.get(pole)) is int]
        if type(x[pole]) is not int:
            w.nie_weszly.append(str(x[pole]))
            return None
        x = {**x, pole: max(liczby) + 1}
        w.nowe_numery += 1
    w.wrocilo += 1
    return x


def _do_csv(t: str, z: zapisy.Zrodlo, stary: str, numery: set[str], w: Powrot) -> tuple[Powrot, bytes]:
    d = zapisy._rozdziel(z.plik, t)
    bylo = list(csv.reader(io.StringIO(stary), delimiter=zapisy._rozdziel(z.plik, stary)))
    teraz = list(csv.reader(io.StringIO(t), delimiter=d))
    wracaja = [(i, x) for i, x in enumerate(bylo) if f"#{i}" in numery]
    if not teraz or teraz[0] != bylo[0]:
        raise BladPamieci("plik z wpisami ma już inne kolumny. Całe wpisy z tamtej chwili wrócą z co=dane")
    for i, x in wracaja:
        teraz.insert(min(i, len(teraz)), x)
        w.wrocilo += 1
    s = io.StringIO()
    csv.writer(s, delimiter=d, lineterminator="\r\n" if "\r\n" in t else "\n").writerows(teraz)
    return w, s.getvalue().encode()


# --- po 30 dniach -----------------------------------------------------------------------------------------------------
def czeka(d: dict[str, Any], teraz: float | None = None) -> bool:
    """Kopia sprzed usunięcia, którą obiecaliśmy trzymać."""
    wiek = (time.time() if teraz is None else teraz) - float(d.get("czas") or 0)
    return str(d.get("powod") or "").startswith(wersje.PRZED_USUNIECIEM) and wiek < DNI * 86400


def porzadki(teraz: float) -> None:
    """Projekt usunięty ponad 30 dni temu znika razem z kopiami; u pozostałych zostają zwykłe kopie."""
    for p in rejestr.wszystkie():
        try:
            kopie = wersje.lista_kopii(p)
            if wersje.istnieje(p):
                wersje._przytnij_kopie(p, teraz=teraz)
            elif kopie and teraz - max(float(d.get("czas") or 0) for d in kopie) > DNI * 86400:
                wersje.zapomnij(p)
                rejestr.usun(p.id)
        except (OSError, ValueError, sqlite3.Error):
            log.exception("porządki w kopiach projektu %s", p.id)
