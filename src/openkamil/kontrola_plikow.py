"""Kontrola gotowego pliku, zanim zobaczy go człowiek: to, co widać dopiero z boku, a Kamil łatwo przeoczy.

- Z dokumentu zrobionego na podstawie pliku człowieka zniknął fragment, a nikt o tym nie powiedział.
- W kalendarzu dni roboczych święto jest wpisane jak zwykły dzień.
- Kwota w arkuszu jest wpisana, choć wynika z liczb obok, więc po zmianie nic się nie przeliczy (wzory_kolumn.py).
- Daty, liczby, znak rozdzielający albo kodowanie są zapisane inaczej niż w pliku człowieka (zapis_danych.py).
- W PDF linia kończy się w środku kwoty: „4 975” i dopiero niżej „zł” (lamanie.py).
- Wykres w prezentacji albo arkuszu jest obrazkiem, więc człowiek nie poprawi w nim ani jednej liczby.

Każda uwaga mówi, co dalej, i trafia tylko do modelu. Decyduje on: człowiek mógł o to właśnie prosić. Kontrola nie zna
żadnych słów z zadań, porównuje tylko pliki."""

from __future__ import annotations

import hashlib
import logging
import re
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from openkamil import lamanie, wolna_pora, wzory_kolumn, zapis_danych
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

POROWNYWANE = {".docx", ".pdf", ".odt", ".rtf", ".txt", ".md", ".pptx", ".xlsx"}  # tekst, który da się porównać
MAX_ROZMIAR = 5 * 1024 * 1024
MAX_TEKST = 400_000
MAX_PAR = 6
MAX_POKAZ = 8
JEST, BRAK, PODOBNY = 0.6, 0.34, 0.55
OKNO = 2  # zdanie z jednego akapitu bywa w PDF rozbite na kilka linii

SWIETA = {
    (1, 1): "Nowy Rok",
    (1, 6): "Trzech Króli",
    (5, 1): "Święto Pracy",
    (5, 3): "Święto Konstytucji 3 Maja",
    (8, 15): "Wniebowzięcie NMP",
    (11, 1): "Wszystkich Świętych",
    (11, 11): "Święto Niepodległości",
    (12, 24): "Wigilia",
    (12, 25): "Boże Narodzenie",
    (12, 26): "drugi dzień świąt",
}


def uwagi(
    gotowe: list[Path], wejscie: list[Path], *, zgubione: bool = True, zapis: bool = True, wzory: bool = True
) -> list[str]:
    """Uwagi do gotowych plików. `wejscie`: pliki od człowieka; `zgubione`: szukaj w nich fragmentów, których brakuje
    (nie po narzędziu, które samo mówi, co usunęło); `zapis`: porównaj zapis dat i liczb (nie zaraz po przywróceniu);
    `wzory`: szukaj liczb wpisanych tam, gdzie powinien być wzór."""
    wynik: list[str] = []
    dodatkowe = [*([zapis_danych.uwagi] if zapis else []), *([wzory_kolumn.uwagi] if wzory else [])]
    for p in gotowe[:MAX_PAR]:
        for kontrola in (_wykresy_obrazki, _swieta, _lamanie, *dodatkowe):
            try:
                wynik += kontrola(p, wejscie)
            except Exception:  # plik już powstał: kontrola nie może zabrać go człowiekowi
                log.warning("kontrola gotowego pliku", exc_info=True)
    if zgubione:
        try:
            wynik += _zgubione(gotowe, wejscie)
        except Exception:
            log.warning("porównanie gotowego pliku z plikiem człowieka", exc_info=True)
    return wynik


# --- wykresy jako obrazki ---------------------------------------------------------------------------------------------
def _media(p: Path) -> dict[str, bytes]:
    if not zipfile.is_zipfile(p):
        return {}
    with zipfile.ZipFile(p) as z:
        return {n: z.read(n) for n in z.namelist() if "/media/" in n and n.lower().endswith(".png")}


def _wykresy_obrazki(p: Path, wejscie: list[Path]) -> list[str]:
    if p.suffix.lower() not in (".pptx", ".xlsx"):
        return []
    # matplotlib podpisuje swoje obrazy, więc zdjęć, logo i zrzutów to nie dotyczy
    rysunki = [d for d in _media(p).values() if b"Software\0Matplotlib" in d[:400]]
    if rysunki:
        cudze = {_skrot(d) for x in wejscie if x.suffix.lower() == p.suffix.lower() for d in _media(x).values()}
        rysunki = [d for d in rysunki if _skrot(d) not in cudze]
    if not rysunki:
        return []
    jak = (
        "prezentacja_utworz robi go z samych liczb, a w programie: slide.shapes.add_chart i CategoryChartData"
        if p.suffix.lower() == ".pptx"
        else "w programie: openpyxl.chart z odwołaniem do komórek, wtedy zmieni się razem z liczbami"
    )
    ile = "wykres jest obrazkiem" if len(rysunki) == 1 else f"wykresy ({len(rysunki)}) są obrazkami"
    return [
        f"{p.name}: {ile}, więc człowiek nie poprawi w nim liczb ani kolorów. Wstaw prawdziwy wykres ({jak}). Obrazek "
        "zostaw tylko przy rodzaju wykresu, którego ten program nie ma."
    ]


# --- kwota złamana na dwie linie --------------------------------------------------------------------------------------
def _lamanie(p: Path, wejscie: list[Path]) -> list[str]:
    if p.suffix.lower() != ".pdf" or not (miejsca := lamanie.rozdzielone(_tekst(p) or "")):
        return []
    czyjes = {m for x in wejscie[:MAX_PAR] if x.suffix.lower() == ".pdf" for m in lamanie.rozdzielone(_tekst(x) or "")}
    miejsca = [m for m in miejsca if m not in czyjes]
    if not miejsca:
        return []
    return [
        f"{p.name}: linia kończy się w środku kwoty: {'; '.join(f'„{m}”' for m in miejsca[:MAX_POKAZ])}. W programie "
        "wstaw między cyfry i przed jednostkę twardą spację (\\u00a0) we wszystkich kwotach w tekście i zapisz plik "
        "jeszcze raz. pdf_dokument robi to sam."
    ]


def _skrot(d: bytes) -> str:
    return hashlib.sha256(d).hexdigest()


# --- święto jak zwykły dzień --------------------------------------------------------------------------------------------
def _dzien(v: object) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and (
        m := re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b|\b(20\d{2})-(\d\d)-(\d\d)\b", v)
    ):
        d, mi, r = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
        try:
            return date(int(r), int(mi), int(d))
        except ValueError:
            return None
    return None


def _swieta(p: Path, _wejscie: list[Path]) -> list[str]:
    if p.suffix.lower() != ".xlsx" or p.stat().st_size > MAX_ROZMIAR:
        return []
    from openpyxl import load_workbook

    wynik = []
    wb = load_workbook(p, data_only=True, read_only=True)
    try:
        for ws in wb.worksheets:
            wiersze = [list(w) for w in ws.iter_rows(max_row=800, max_col=80, values_only=True)]
            for uklad in (wiersze, [list(k) for k in zip(*wiersze, strict=False)]):  # dni w wierszach albo w kolumnach
                if dni := _zajete_swieta(uklad):
                    lista = ", ".join(f"{d.day}.{d.month:02}.{d.year} ({_nazwa(d)})" for d in dni[:MAX_POKAZ])
                    wynik.append(
                        f"{p.name}, arkusz „{ws.title}”: dzień ustawowo wolny ma wpisy jak zwykły dzień roboczy: "
                        f"{lista}. Gdy człowiek nie pisał, że wtedy pracują, zrób te dni wolne w tym arkuszu (bez "
                        "drugiego wariantu obok) i powiedz mu o tym jednym zdaniem."
                    )
                    break
    finally:
        wb.close()
    return wynik


def _nazwa(d: date) -> str:
    if n := SWIETA.get((d.month, d.day)):
        return n
    return {0: "Poniedziałek Wielkanocny", 3: "Boże Ciało"}.get(d.weekday(), "święto")


def _zajete_swieta(wiersze: list[list]) -> list[date]:
    """Święta, w które jest wpisane to samo, co w zwykłe dni. Tylko gdy plik jest kalendarzem dni roboczych: ma prawie
    każdy dzień od poniedziałku do piątku, a w weekendy nic albo wcale ich nie ma."""
    dni: dict[date, set[str]] = {}
    for w in wiersze:
        if len(daty := [d for v in w if (d := _dzien(v))]) == 1:
            dni.setdefault(daty[0], set()).update(
                t for v in w if isinstance(v, str) and _dzien(v) is None and (t := " ".join(v.split()).casefold())
            )
    robocze = [d for d in dni if d.weekday() < 5]
    if len(robocze) < 10:
        return []
    pierwszy, ostatni = min(robocze), max(robocze)
    wszystkie = sum((pierwszy + timedelta(i)).weekday() < 5 for i in range((ostatni - pierwszy).days + 1))
    if len(robocze) < 0.8 * wszystkie:
        return []
    zwykle = Counter(t for d in robocze if not wolna_pora.swieto(d) for t in dni[d] if not _nazwa_dnia(t))
    praca = {t for t, ile in zwykle.items() if ile >= 2}
    if any(dni[d] & praca for d in dni if d.weekday() >= 5):
        return []  # tu pracuje się też w dni wolne
    return sorted(d for d in robocze if wolna_pora.swieto(d) and dni[d] & praca)


def _nazwa_dnia(t: str) -> bool:
    return (
        re.fullmatch(r"(pon|wt|śr|sr|czw|pt|pią|pia|sob|sb|nie|nd|mon|tue|wed|thu|fri|sat|sun)[a-ząćęłńóśźż]*\.?", t)
        is not None
    )


# --- fragmenty, które zniknęły ------------------------------------------------------------------------------------------
def _slowa(t: str) -> set[str]:
    """Rdzenie słów bez liczb i miejsc do wypełnienia ([KWOTA], ……, {{klient}}): te mają się zmienić."""
    t = re.sub(r"\[[^\]]{1,40}\]|\{\{[^}]{1,40}\}\}|<<[^>]{1,40}>>", " ", t)
    return {s[:5] for s in re.findall(r"[^\W\d_]{4,}", t.casefold())}


def _tekst(p: Path) -> str | None:
    if p.suffix.lower() not in POROWNYWANE or p.stat().st_size > MAX_ROZMIAR:
        return None
    try:
        return pl.czytaj(p, ile=MAX_TEKST, skany=False)
    except BladPamieci:
        return None


def _zdania(t: str) -> list[str]:
    zdania = [
        z.strip() for linia in t.splitlines() for z in re.split(r"(?<=[^\d§\s][.!?;])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ§\d])", linia)
    ]
    return [z for z in zdania if len(_slowa(z)) >= 3]


def brakujace(wzor: str, wynik: str) -> list[str]:
    """Zdania wzoru, których nie ma w wyniku. Pusta lista, gdy wynik nie powstał z tego wzoru."""
    zdania = _zdania(wzor)
    if len(zdania) < 4:
        return []
    gdzie: dict[str, set[int]] = {}
    for i, linia in enumerate(x for x in wynik.splitlines() if x.strip()):
        for s in _slowa(linia):
            gdzie.setdefault(s, set()).update(range(i - OKNO, i + OKNO + 1))
    oceny = []
    for z in zdania:
        slowa = _slowa(z)
        trafienia = Counter(i for s in slowa for i in gdzie.get(s, ()))
        oceny.append(max(trafienia.values(), default=0) / len(slowa))
    if sum(o >= JEST for o in oceny) < PODOBNY * len(oceny):
        return []
    return [z for z, o in zip(zdania, oceny, strict=True) if o <= BRAK]


def _zgubione(gotowe: list[Path], wejscie: list[Path]) -> list[str]:
    wzory = [(x, t) for x in wejscie[:MAX_PAR] if (t := _tekst(x))]
    if not wzory:
        return []
    wynik = []
    for p in gotowe[:MAX_PAR]:
        if not (tekst := _tekst(p)):
            continue
        for x, wzor in wzory:
            if zdania := brakujace(wzor, tekst):
                lista = "; ".join(f"„{z if len(z) <= 160 else z[:160] + '…'}”" for z in zdania[:MAX_POKAZ])
                reszta = f" i {len(zdania) - MAX_POKAZ} dalszych" if len(zdania) > MAX_POKAZ else ""
                wynik.append(
                    f"{p.name}: z pliku „{x.name}” nie ma tu: {lista}{reszta}. Jeśli człowiek nie prosił o ich "
                    "usunięcie, przywróć je (najpewniej zmień jego plik przez plik_zmien zamiast robić nowy). Jeśli "
                    "nie pasują do tego zlecenia, napisz mu wprost, co usunąłeś i dlaczego."
                )
    return wynik
