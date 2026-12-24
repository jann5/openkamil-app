"""Tekst z obrazu na serwerze: Tesseract w piaskownicy, ten sam wynik co z macOS (`tekst_skanu._uruchom`).

Czytany jest zawsze gotowy obraz strony, nie plik człowieka. Co drugi obraz idzie bez słownika, bo dwa odczyty mają się
od siebie różnić: słownik chętnie zamienia nazwisko albo kod na podobne słowo.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import cudze_pliki

log = logging.getLogger(__name__)

LIMIT_S = 90  # na jeden obraz
MIN_PEWNOSC = 30  # średnia w linii; niżej są plamy i wzory na zdjęciu, które udają litery
_DANE = Path("/usr/share")
_BEZ_SLOWNIKA = ("-c", "load_system_dawg=0", "-c", "load_freq_dawg=0")
_KRESKI = "|¦_[]{}\\~"  # linie tabeli i brzeg kartki odczytane jako znaki


def _program() -> str | None:
    """Tylko program z systemu serwera: piaskownica widzi /usr i nic więcej."""
    return shutil.which("tesseract", path="/usr/bin:/usr/local/bin") if cudze_pliki.LINUX else None


def _jezyki() -> list[str]:
    return [j for j in ("pol", "eng") if any(_DANE.glob(f"tesseract-ocr/*/tessdata/{j}.traineddata"))]


def mozna() -> bool:
    if _program() is None or not _jezyki():
        return False
    from openkamil import komputer

    return komputer.dostepny()


def czytaj(obrazy: list[Path], *, wiersze: bool = False) -> tuple[list[list | None], bool]:
    """Linie słów z każdego obrazu (None: ten się nie udał) i czy zna polski."""
    program, jezyki = _program(), _jezyki()
    if program is None or not jezyki:
        from openkamil.tekst_skanu import BladOdczytu

        raise BladOdczytu(
            "na tym serwerze nie ma programu do czytania obrazów; opiekun serwera instaluje tesseract-ocr-pol"
        )

    def jeden(nr: int, obraz: Path) -> list | None:
        # psm 1: sam wykrywa kolumny i to, że kartka leży bokiem; psm 6: jedna kolumna wierszy
        argv = [program, str(obraz), "stdout", "-l", "+".join(jezyki), "--psm", "6" if wiersze else "1"]
        argv += [*(_BEZ_SLOWNIKA if nr % 2 else ()), "hocr"]
        w = cudze_pliki.uruchom(argv, obraz.parent, LIMIT_S, naraz=True)
        if w.kod != 0:
            log.warning("tesseract: kod %s %s", w.kod, w.powod)
            return None
        return linie(w.wyjscie)

    with ThreadPoolExecutor(min(2, os.cpu_count() or 1)) as razem:
        return list(razem.map(jeden, range(len(obrazy)), obrazy)), "pol" in jezyki


def _liczby(tytul: str, nazwa: str) -> list[float]:
    m = re.search(rf"(?:^|;)\s*{nazwa}((?:\s+-?[\d.]+)+)", tytul)
    return [float(x) for x in m[1].split()] if m else []


def linie(hocr: bytes) -> list | None:
    """hOCR jako [[pewność, [[słowo, x i y lewego dołu, prawego dołu, lewej góry], …]], …] w ułamkach obrazu, od lewego
    dolnego rogu."""
    parser = etree.XMLParser(recover=True, resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)
    korzen = etree.fromstring(hocr, parser)
    if korzen is None:
        return None
    strona = korzen.find(".//{*}div[@class='ocr_page']")
    if strona is None:
        return None
    _, _, szer, wys = _liczby(strona.get("title", ""), "bbox")
    wynik: list = []
    for linia in korzen.iter("{*}span"):
        if linia.get("class") not in ("ocr_line", "ocr_header", "ocr_caption", "ocr_textfloat"):
            continue
        for kawalek in _kawalki(linia):
            pewnosc = sum(p for _, p, _ in kawalek) / len(kawalek)
            if pewnosc >= MIN_PEWNOSC:
                slowa = [[t, *(v for x, y in rogi for v in (x / szer, 1 - y / wys))] for t, _, rogi in kawalek]
                wynik.append([pewnosc / 100, slowa])
    return wynik


def _kawalki(linia: Any) -> list[list[tuple[str, float, list[tuple[float, float]]]]]:
    """Słowa jednej linii (słowo, pewność, rogi w pikselach). Duży odstęp zaczyna nowy kawałek: to inna kolumna."""
    tytul = linia.get("title", "")
    x0, y0, x1, y1 = _liczby(tytul, "bbox")
    kat = int((_liczby(tytul, "textangle") or [0])[0]) % 360
    nachylenie, dol = _liczby(tytul, "baseline") or (0.0, 0.0)
    if kat:
        h = x1 - x0 if kat in (90, 270) else y1 - y0
    else:
        h = (_liczby(tytul, "x_size") or [y1 - y0])[0]
    kawalki: list[list[tuple[str, float, list[tuple[float, float]]]]] = []
    poprzedni = None
    for s in linia.iter("{*}span"):
        if s.get("class") != "ocrx_word":
            continue
        t = re.sub(r"\s+", "", "".join(s.itertext())).strip(_KRESKI)
        a0, b0, a1, b1 = _liczby(s.get("title", ""), "bbox")
        if not t:
            continue
        if kat == 90:
            rogi, od, do = [(x1, b1), (x1, b0), (x0, b1)], -b1, -b0
        elif kat == 180:
            rogi, od, do = [(a1, y0), (a0, y0), (a1, y1)], -a1, -a0
        elif kat == 270:
            rogi, od, do = [(x0, b0), (x0, b1), (x1, b0)], b0, b1
        else:
            # Linia pisma, a pod nią miejsce na ogonki, tak jak podaje je macOS (tekst_skanu._kawalki).
            lewy, prawy = (y1 + dol + nachylenie * (x - x0) + 0.2 * h for x in (a0, a1))
            rogi, od, do = [(a0, lewy), (a1, prawy), (a0, lewy - h)], a0, a1
        if poprzedni is None or od - poprzedni > h:
            kawalki.append([])
        kawalki[-1].append((t, (_liczby(s.get("title", ""), "x_wconf") or [0])[0], rogi))
        poprzedni = do
    return kawalki
