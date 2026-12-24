"""Co się zmienia w pliku: krótko i zwykłymi słowami, dla człowieka, który ma kliknąć „Zatwierdź”."""

from __future__ import annotations

import difflib
import re
import shutil
import tempfile
from pathlib import Path

from openkamil import pliki
from openkamil.jezyk_okna import dwa

MAX_BAJTOW = 2 * 1024**2  # większych plików nie porównuję przy każdej karcie
MAX_LINII = 3000  # tyle różnych linii po obu stronach porównuję dokładnie
MAX_ZNAKOW = 160  # jedna linia na karcie
_NR_WIERSZA = re.compile(r"^\d+: |^(Arkusz „.*”), \d+ wierszy \(.*")
DOKUMENTY = {".docx", ".xlsx", ".xlsm"}


def _tekst(f: Path, roz: str) -> list[str] | None:
    """Treść pliku liniami; None, gdy to nie tekst albo jest za długi."""
    if f.stat().st_size > MAX_BAJTOW:
        return None
    if roz in DOKUMENTY:
        with tempfile.TemporaryDirectory() as tmp:
            kopia = Path(tmp) / f"plik{roz}"
            shutil.copyfile(f, kopia)
            t = pliki.docx_tekst(kopia, do_porownania=True) if roz == ".docx" else pliki.czytaj(kopia, skany=False)
        if len(t) >= pliki.MAX_TEKST:
            return None
        linie = [x.replace(f" {pliki.BEZ_WARTOSCI}", "") for x in t.splitlines() if not x.startswith("UWAGA: ")]
        # Numer wiersza i liczba wierszy arkusza odpadają: po wstawieniu jednego wiersza każdy następny wyglądałby na zmieniony.
        return linie if roz == ".docx" else [_NR_WIERSZA.sub(lambda m: m[1] or "", x) for x in linie]
    surowe = f.read_bytes()
    if b"\0" in surowe:
        return None
    try:
        t = surowe.decode("utf-8-sig")
    except UnicodeDecodeError:
        t = surowe.decode("cp1250", errors="replace")  # pliki ze starszych polskich programów
    return t.splitlines()


def _skroc(t: str) -> str:
    t = " ".join(t.split())
    return t if len(t) <= MAX_ZNAKOW else t[: MAX_ZNAKOW - 1].rstrip() + "…"


def _para(a: str, b: str) -> str:
    """Zmieniona linia. W długim akapicie widać miejsce zmiany, a nie jego początek."""
    a, b = " ".join(a.split()), " ".join(b.split())
    if max(len(a), len(b)) > MAX_ZNAKOW:
        krotsza = min(len(a), len(b))
        od = next((i for i in range(krotsza) if a[i] != b[i]), krotsza)
        do = next((i for i in range(krotsza - od) if a[-1 - i] != b[-1 - i]), krotsza - od)
        od, do = max(0, od - 30), max(0, do - 30)
        a, b = (("…" if od else "") + x[od : len(x) - do] + ("…" if do else "") for x in (a, b))
    return dwa("zmienia się: „{}” → „{}”", _skroc(a), _skroc(b))


def opis(stary: Path, nowy: Path, limit: int) -> list[str]:
    """Najwyżej `limit` linii o tym, co dochodzi, znika i się zmienia. Pusta lista: tego pliku nie da się tak pokazać."""
    roz = stary.suffix.lower()
    try:
        a, b = _tekst(stary, roz), _tekst(nowy, roz)
    except Exception:  # uszkodzony albo zaszyfrowany dokument: karta powstaje bez porównania
        return []
    if a is None or b is None:
        return []
    od = 0
    while od < min(len(a), len(b)) and a[od] == b[od]:
        od += 1
    do = 0
    while do < min(len(a), len(b)) - od and a[-1 - do] == b[-1 - do]:
        do += 1
    a, b = a[od : len(a) - do], b[od : len(b) - do]
    if len(a) + len(b) > MAX_LINII:
        return [dwa("zmienia się duża część pliku (linii teraz: {}, po zmianie: {})", len(a), len(b))]
    wynik: list[str] = []
    for co, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if co == "equal":
            continue
        ubylo, doszlo = ([x for x in y if x.strip()] for y in (a[i1:i2], b[j1:j2]))
        if len(ubylo) == len(doszlo):
            wynik += [_para(x, y) for x, y in zip(ubylo, doszlo, strict=True) if x.split() != y.split()]
        else:
            wynik += [dwa("znika: „{}”", _skroc(x)) for x in ubylo]
            wynik += [dwa("dochodzi: „{}”", _skroc(x)) for x in doszlo]
    if not wynik:
        return [] if roz in DOKUMENTY else [dwa("zmieniają się tylko odstępy albo puste linie")] * bool(a or b)
    if len(wynik) > limit:
        reszta = len(wynik) - limit + 1
        wynik = [*wynik[: limit - 1], dwa("…i jeszcze {} takich miejsc", reszta)]
    return wynik
