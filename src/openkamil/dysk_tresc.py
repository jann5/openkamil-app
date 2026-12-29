"""Gdzie w plikach z udostępnionych folderów pada ta nazwa: wiersze tabel i zdania notatek, nie tylko nazwy plików.

Dla „Co z klientem X?”: jego dane zwykle leżą w pliku o innej nazwie (klienci.csv, faktury 2026.xlsx, notatki.txt). Czytamy
tylko zwykłe tabele i teksty, najnowsze najpierw, w limicie czasu i tą samą drogą co inne narzędzia dysku (kopia, sprawdzona
ścieżka). Pliku, którego treść jest tylko w chmurze, nie pobieramy.
"""

from __future__ import annotations

import csv
import io
import logging
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from openkamil import dysk, pamiec_tekst, pliki
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

TABELE = {".csv", ".tsv", ".xlsx", ".xlsm"}
TEKSTY = {".txt", ".md", ".docx"}
MAX_ROZMIAR = 5 * 1024**2
MAX_WIERSZY = 20_000  # w jednej karcie arkusza
MAX_TRAFIEN = 5  # z jednego pliku
MAX_ZNAKOW = 320  # jedno trafienie
SF_DATALESS = 0x40000000  # macOS: plik jest tylko w iCloud albo OneDrive, odczyt by go pobrał


@dataclass(frozen=True)
class Trafienia:
    plik: Path
    linie: list[str]  # ostatnie z pliku: w rejestrach nowe wiersze stoją na dole
    razem: int
    tabela: bool


def czytelny(f: Path) -> bool:
    if f.suffix.lower() not in TABELE | TEKSTY or f.name.startswith("~$"):
        return False
    try:
        st = f.lstat()
    except OSError:
        return False
    return 0 < st.st_size <= MAX_ROZMIAR and not getattr(st, "st_flags", 0) & SF_DATALESS


def _sito(nazwy: Iterable[str]) -> tuple[str, ...]:
    """Początki najdłuższych słów: tani test przed odmianą. Bez niego duży rejestr zjadłby cały czas."""
    slowa = (max(pamiec_tekst.slowa(n), key=len, default="") for n in nazwy)
    return tuple({pamiec_tekst.bez_ogonkow(s)[:3] for s in slowa if s})


def _odczyt(kopia: Path) -> str:
    dane = kopia.read_bytes()
    try:
        return dane.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dane.decode("cp1250", errors="replace")  # eksporty z polskich programów


def _wiersze(kopia: Path) -> Iterator[list[list[object]]]:
    """Karty pliku, każda jako wiersze."""
    if kopia.suffix.lower() in {".csv", ".tsv"}:
        tekst = _odczyt(kopia)
        try:
            znak = csv.Sniffer().sniff(tekst[:4096], delimiters=";,\t|").delimiter
        except csv.Error:
            znak = ";"
        yield [
            list(w) for w, _ in zip(csv.reader(io.StringIO(tekst), delimiter=znak), range(MAX_WIERSZY), strict=False)
        ]
        return
    import openpyxl

    wb = openpyxl.load_workbook(kopia, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            if ws.sheet_state == "visible":
                yield [list(w) for w in ws.iter_rows(max_row=MAX_WIERSZY, values_only=True)]
    finally:
        wb.close()


def _pole(v: object) -> str:
    t = v.date().isoformat() if hasattr(v, "date") and hasattr(v, "hour") else "" if v is None else str(v)
    return " ".join(t.split())


def _z_tabeli(kopia: Path, pasuje: Callable[[str], bool]) -> list[str]:
    linie = []
    for wiersze in _wiersze(kopia):
        naglowek: list[str] | None = None
        for w in wiersze:
            pola = [_pole(v) for v in w]
            if naglowek is None:
                naglowek = pola if sum(map(bool, pola)) > 1 else None  # tytuł nad tabelą to jeszcze nie nagłówek
                continue
            if pasuje(" | ".join(pola)):
                nazwy = naglowek + [""] * (len(pola) - len(naglowek))
                linie.append(", ".join(f"{n}: {v}" if n else v for n, v in zip(nazwy, pola, strict=False) if v))
    return linie


def _z_tekstu(kopia: Path, pasuje: Callable[[str], bool]) -> list[str]:
    """Akapity z tą nazwą. Akapit kończy pusta linia, bo pod nagłówkiem z nazwą stoi to, co o kliencie zapisano."""
    tekst = pliki.docx_tekst(kopia) if kopia.suffix.lower() == ".docx" else _odczyt(kopia)
    akapity = (" ".join(a.split()) for a in tekst.replace("\r\n", "\n").split("\n\n"))
    return [a for a in akapity if a and pasuje(a)]


def szukaj(kandydaci: Iterable[Path], nazwy: Iterable[str], w: Callable[[str], bool], koniec: float) -> Iterator:
    """Trafienia z kolejnych plików; `None` na końcu, gdy zabrakło czasu. `w`: czy nazwa pada w tekście."""
    sito = _sito(nazwy)

    def pasuje(t: str) -> bool:
        prosty = pamiec_tekst.bez_ogonkow(t)
        return any(s in prosty for s in sito) and w(t)

    for f in kandydaci:
        if time.monotonic() > koniec:
            yield None
            return
        tabela = f.suffix.lower() in TABELE
        try:
            linie = dysk.na_kopii(str(f), lambda k, t=tabela: (_z_tabeli if t else _z_tekstu)(k, pasuje))
        except BladPamieci:
            continue  # zmienia się w trakcie albo jest poza dostępem
        except Exception as e:  # noqa: BLE001  (uszkodzony plik nie zabiera odpowiedzi z pozostałych)
            log.info("nie czytam pliku %s: %s", f.suffix, type(e).__name__)
            continue
        if linie:
            yield Trafienia(f, [_skrot(x) for x in linie[-MAX_TRAFIEN:]], len(linie), tabela)


def _skrot(t: str) -> str:
    return t if len(t) <= MAX_ZNAKOW else t[: MAX_ZNAKOW - 1].rsplit(" ", 1)[0] + "…"
