"""`/api/dane/<zbiór>`: strona bez własnego serwera zapisuje i czyta wpisy, tak samo tu i w wersji pod linkiem.

Zbiory opisuje `projekt.json`. Wpisy leżą w bazie SQLite w danych OpenKamil, jedna na projekt, poza folderem projektu:
program z piaskownicy mógłby podmienić plik bazy na dowiązanie. Kto co może:
- skrzynka: strona tylko dodaje, a czyta właściciel przez Kamila (zapisy, zamówienia, dane osób);
- tablica: strona dodaje i czyta;
- wspolna: strona dodaje, czyta, zmienia i usuwa.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from openkamil.config import ustawienia

DROGA = "/api/dane"
MAX_WPIS = 16 * 1024
MAX_POL = 60
MAX_NA_STRONE = 100
MAX_BAZA = 50 * 1024 * 1024  # na projekt
_POLE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,59}")
_blokada = threading.RLock()


class Blad(Exception):
    def __init__(self, stan: int, kod: str, komunikat: str) -> None:
        super().__init__(komunikat)
        self.stan, self.kod, self.komunikat = stan, kod, komunikat


def plik(id_projektu: str) -> Path:
    return ustawienia().katalog_danych / "projekty" / f"{id_projektu}.sqlite"


@contextmanager
def _baza(id_projektu: str) -> Iterator[sqlite3.Connection]:
    p = plik(id_projektu)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _blokada:
        c = sqlite3.connect(p, timeout=10)
        try:
            c.execute(
                "CREATE TABLE IF NOT EXISTS wpisy (nr INTEGER PRIMARY KEY AUTOINCREMENT, zbior TEXT NOT NULL, "
                "id TEXT NOT NULL UNIQUE, czas TEXT NOT NULL, wersja INTEGER NOT NULL, dane TEXT NOT NULL)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS wpisy_zbior ON wpisy (zbior, nr)")
            with c:
                yield c
        finally:
            c.close()


def zapisz_kopie(id_projektu: str, cel: Path) -> bool:
    """Spójna kopia wpisów w pliku `cel`; False: projekt nie ma jeszcze żadnych (`cel` wtedy nie istnieje)."""
    cel.unlink(missing_ok=True)
    if not plik(id_projektu).exists():
        return False
    with _baza(id_projektu) as c:
        d = sqlite3.connect(cel)
        try:
            c.backup(d)
        finally:
            d.close()
    return True


def przywroc(id_projektu: str, kopia: Path) -> None:
    """Wpisy z pliku kopii zamiast obecnych; bez pliku: projekt zostaje bez wpisów."""
    with _blokada:
        if not kopia.exists():
            return usun_baze(id_projektu)
        with _baza(id_projektu) as c:
            z = sqlite3.connect(kopia)
            try:
                z.backup(c)
            finally:
                z.close()


def usun_baze(id_projektu: str) -> None:
    with _blokada:
        for k in ("", "-journal", "-wal", "-shm"):
            Path(f"{plik(id_projektu)}{k}").unlink(missing_ok=True)


def _teraz() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _sprawdz(dane: Any, zbior: dict[str, Any]) -> str:  # noqa: ANN401 - treść z sieci
    """Wpis zgodny z opisem zbioru jako JSON; Blad mówi stronie, co poprawić."""
    if not isinstance(dane, dict) or not dane or len(dane) > MAX_POL:
        raise Blad(400, "zly_wpis", f"Wpis to obiekt JSON z polami (od 1 do {MAX_POL}).")
    for k, w in dane.items():
        if not _POLE.fullmatch(k):
            raise Blad(400, "zle_pole", f"Pole „{k[:60]}”: nazwa z liter bez polskich znaków, cyfr, _ i -.")
        if not (w is None or isinstance(w, str | bool | int | float)) or (
            isinstance(w, float) and not math.isfinite(w)
        ):
            raise Blad(400, "zle_pole", f"Pole „{k}”: tylko tekst, liczba, prawda/fałsz albo null.")
    pola = zbior.get("pola")
    if pola:
        for k in dane:
            if k not in pola:
                raise Blad(400, "nieznane_pole", f"Tego zbioru nie opisuje pole „{k}”. Pola: {', '.join(pola)}.")
        for k, opis in pola.items():
            w = dane.get(k)
            if w is None or w == "":
                if opis.get("wymagane"):
                    raise Blad(400, "brak_pola", f"Brakuje pola „{k}”.")
                continue
            dobry = {
                "tekst": isinstance(w, str),
                "liczba": isinstance(w, int | float) and not isinstance(w, bool),
                "tak_nie": isinstance(w, bool),
            }[opis["typ"]]
            if not dobry:
                raise Blad(400, "zly_typ", f"Pole „{k}” ma mieć typ {opis['typ']}.")
    tekst = json.dumps(dane, ensure_ascii=False)
    if len(tekst.encode()) > MAX_WPIS:
        raise Blad(413, "za_duzy", f"Wpis może mieć do {MAX_WPIS // 1024} KB.")
    return tekst


def _miejsce(id_projektu: str) -> None:
    try:
        zajete = plik(id_projektu).stat().st_size
    except OSError:
        return
    if zajete > MAX_BAZA:
        raise Blad(507, "pelna_baza", "Skończyło się miejsce na wpisy tej strony.")


def dodaj(id_projektu: str, nazwa: str, zbior: dict[str, Any], dane: Any) -> dict[str, Any]:  # noqa: ANN401
    tekst = _sprawdz(dane, zbior)
    _miejsce(id_projektu)
    id_, czas = secrets.token_urlsafe(12), _teraz()
    with _baza(id_projektu) as c:
        c.execute("INSERT INTO wpisy (zbior, id, czas, wersja, dane) VALUES (?, ?, ?, 1, ?)", (nazwa, id_, czas, tekst))
    return {"id": id_, "czas": czas, "wersja": 1}


def lista(id_projektu: str, nazwa: str, ile: int = 50, po: str | None = None) -> dict[str, Any]:
    ile = max(1, min(ile, MAX_NA_STRONE))
    if not plik(id_projektu).exists():
        return {"wpisy": [], "nastepny": None}
    with _baza(id_projektu) as c:
        granica = None
        if po:
            w = c.execute("SELECT nr FROM wpisy WHERE id = ? AND zbior = ?", (po, nazwa)).fetchone()
            # Wpis, od którego strona liczyła, ktoś już usunął: zaczyna od początku, zamiast dostać pustą listę.
            granica = w[0] if w else None
        wiersze = c.execute(
            "SELECT id, czas, wersja, dane FROM wpisy WHERE zbior = ? AND nr < ? ORDER BY nr DESC LIMIT ?",
            (nazwa, granica if granica is not None else 2**62, ile + 1),
        ).fetchall()
    wpisy = [{"id": i, "czas": t, "wersja": v, "dane": json.loads(d)} for i, t, v, d in wiersze[:ile]]
    return {"wpisy": wpisy, "nastepny": wpisy[-1]["id"] if len(wiersze) > ile else None}


def ile(id_projektu: str) -> dict[str, int]:
    """Zbiór → liczba wpisów."""
    if not plik(id_projektu).exists():
        return {}
    with _baza(id_projektu) as c:
        return dict(c.execute("SELECT zbior, count(*) FROM wpisy GROUP BY zbior").fetchall())


def zmien(
    id_projektu: str,
    nazwa: str,
    zbior: dict[str, Any],
    id_: str,
    dane: Any,  # noqa: ANN401 - treść z sieci
    wersja: Any,  # noqa: ANN401
) -> dict[str, Any]:
    tekst = _sprawdz(dane, zbior)
    if not isinstance(wersja, int) or isinstance(wersja, bool):
        raise Blad(400, "brak_wersji", "Podaj „wersja”, którą strona ostatnio odczytała.")
    _miejsce(id_projektu)
    czas = _teraz()
    with _baza(id_projektu) as c:
        w = c.execute("SELECT wersja FROM wpisy WHERE id = ? AND zbior = ?", (id_, nazwa)).fetchone()
        if w is None:
            raise Blad(404, "nie_ma", "Nie ma takiego wpisu.")
        if w[0] != wersja:
            raise Blad(409, "zmieniony", "Ktoś zmienił ten wpis przed chwilą. Odczytaj go jeszcze raz.")
        c.execute("UPDATE wpisy SET dane = ?, czas = ?, wersja = ? WHERE id = ?", (tekst, czas, wersja + 1, id_))
    return {"id": id_, "czas": czas, "wersja": wersja + 1}


def usun(id_projektu: str, nazwa: str, id_: str) -> None:
    with _baza(id_projektu) as c:
        if not c.execute("DELETE FROM wpisy WHERE id = ? AND zbior = ?", (id_, nazwa)).rowcount:
            raise Blad(404, "nie_ma", "Nie ma takiego wpisu.")


def obsluz(
    id_projektu: str,
    zbiory: dict[str, dict[str, Any]],
    metoda: str,
    sciezka: str,
    zapytanie: str,
    typ: str,
    tresc: bytes,
) -> tuple[int, dict[str, Any] | None]:
    """Jedno zapytanie strony → (stan HTTP, JSON). `sciezka` zaczyna się od DROGA."""
    try:
        czesci = [c for c in sciezka[len(DROGA) :].split("/") if c]
        if not czesci or len(czesci) > 2 or (zbior := zbiory.get(czesci[0])) is None:
            jakie = ", ".join(zbiory) or "żadnego"
            raise Blad(404, "nie_ma_zbioru", f"projekt.json nie opisuje takiego zbioru. Opisuje: {jakie}.")
        nazwa, dostep = czesci[0], zbior["dostep"]
        wolno = {"POST": True, "GET": dostep != "skrzynka"}.get(metoda, dostep == "wspolna")
        if (len(czesci) == 1) != (metoda in ("GET", "POST")) or metoda not in ("GET", "POST", "PUT", "DELETE"):
            raise Blad(405, "zla_metoda", "POST i GET idą na zbiór, a PUT i DELETE na wpis.")
        if not wolno:
            raise Blad(403, "zamkniety", f"Zbiór „{nazwa}” ma dostęp „{dostep}”, który na to nie pozwala.")
        if metoda == "GET":
            q = parse_qs(zapytanie)
            chce = (q.get("ile") or ["50"])[0]
            return 200, lista(id_projektu, nazwa, int(chce) if chce.isdigit() else 50, (q.get("po") or [None])[0])
        if metoda == "DELETE":
            usun(id_projektu, nazwa, czesci[1])
            return 204, None
        if typ.split(";")[0].strip().lower() != "application/json":
            raise Blad(400, "nie_json", "Wyślij JSON z nagłówkiem Content-Type: application/json.")
        try:
            d = json.loads(tresc)
        except (ValueError, RecursionError):
            raise Blad(400, "nie_json", "Treść zapytania nie jest poprawnym JSON-em.") from None
        if metoda == "POST":
            return 201, dodaj(id_projektu, nazwa, zbior, d)
        if not isinstance(d, dict):
            raise Blad(400, "zly_wpis", 'Wyślij {"dane": {…}, "wersja": numer}.')
        return 200, zmien(id_projektu, nazwa, zbior, czesci[1], d.get("dane"), d.get("wersja"))
    except Blad as e:
        return e.stan, {"blad": e.kod, "komunikat": e.komunikat}
