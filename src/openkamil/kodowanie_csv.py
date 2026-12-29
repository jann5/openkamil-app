"""Kodowanie plików CSV, które robi Kamil: jedno, więc polskie litery widać wszędzie tak samo.

Kamil pisze CSV własnym programem i ten sam plik wychodził raz w UTF-8, raz w Windows-1250, a po dopisaniu wierszy w
obu naraz. Pilnuje tego narzędzie, nie polecenie dla Kamila:
- nowy plik: UTF-8 ze znacznikiem na początku (z nim polskie litery pokazuje też Excel),
- plik człowieka, do którego Kamil dopisuje albo z którego robi nową wersję: kodowanie zostaje takie, jakie było.

Zmienia się samo kodowanie: wartości, końce linii i znak między polami zostają. Pliku, którego nie da się odczytać bez
zgadywania, nie ruszamy. Na Windowsie program zapisuje zwykły tekst z innym końcem linii (CRLF), więc plik człowieka,
który miał sam LF, dostaje swój z powrotem: inaczej po dopisaniu jednego wiersza zmieniłby się każdy.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from openkamil import rodzaje_plikow, zapis_danych

log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"
NOWY = "utf-8-sig"
MAX = 50 * 1024 * 1024
_ZNACZNIKI = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}


def to_csv(p: Path) -> bool:
    return p.suffix.lower() in zapis_danych.CSV


def _linia(dane: bytes, kod: str) -> str:
    """Linia z pliku, w którym są dwa kodowania. „ÓŻ” w Windows-1250 też jest poprawnym UTF-8, tylko czyta się jako
    inna litera, więc wygrywa odczyt, który bardziej wygląda na polski tekst."""
    try:
        t = dane.decode("utf-8")
    except UnicodeDecodeError:
        return dane.decode(kod)
    if t.isascii():
        return t
    stary = dane.decode(kod, errors="replace")
    return stary if rodzaje_plikow.ocena(stary) > rodzaje_plikow.ocena(t) else t


def odczytaj(dane: bytes) -> str:
    """Tekst bez znacznika. UnicodeError, gdy nie da się go odczytać w całości albo na pewno."""
    kod = rodzaje_plikow.kodowanie(dane)
    if kod == "utf-8" or kod in _ZNACZNIKI:
        return dane.decode(kod).removeprefix("\ufeff")
    if kod == NOWY:
        try:
            return dane.decode(kod)
        except UnicodeDecodeError:  # znacznik jest, a dopisane linie są w starym kodowaniu
            dane = dane.removeprefix(b"\xef\xbb\xbf")
            kod = rodzaje_plikow.kodowanie(b"\n".join(x for x in dane.split(b"\n") if not _utf8(x)))
    tekst = "\n".join(_linia(x, kod) for x in dane.split(b"\n"))
    litery = [z for z in tekst if z.isalpha() or not z.isascii()]
    if rodzaje_plikow.ocena(tekst) < 0 and sum(not z.isascii() for z in litery) * 2 > len(litery):
        raise UnicodeError("inny alfabet w starym kodowaniu, którego nie znamy")  # np. cyrylica: wyszłyby krzaczki
    return tekst


def _utf8(dane: bytes) -> bool:
    try:
        dane.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _docelowe(wzor: Path | None) -> str:
    """Kodowanie, w którym ma być plik; „ascii”, gdy w pliku człowieka nie ma ani jednej polskiej litery."""
    if wzor is None or wzor.stat().st_size > MAX:
        return NOWY
    dane = wzor.read_bytes()
    return "ascii" if dane.isascii() else rodzaje_plikow.kodowanie(dane)


def _sam_lf(wzor: Path | None) -> bool:
    """Czy w pliku człowieka każda linia kończy się samym LF."""
    if wzor is None or wzor.stat().st_size > MAX:
        return False
    try:
        tekst = odczytaj(wzor.read_bytes())
    except UnicodeError:
        return False
    return "\n" in tekst and "\r" not in tekst


def wzor(plik: Path, wejscie: list[Path]) -> Path | None:
    """Plik człowieka, którego nową wersją jest `plik`: o tej samej nazwie albo z tą samą tabelą."""
    pliki = [x for x in wejscie if to_csv(x) and x != plik and x.is_file() and x.stat().st_size <= MAX]
    if (ten := next((x for x in pliki if x.name == plik.name), None)) is not None:
        return ten
    # Porównanie tabel ma sens tylko tam, gdzie od wyniku coś zależy.
    pliki = [x for x in pliki if x.stat().st_size <= zapis_danych.MAX_CSV and _docelowe(x) != NOWY]
    if not pliki or plik.stat().st_size > zapis_danych.MAX_CSV:
        return None
    return next((x for x in pliki[: zapis_danych.MAX_WZOROW] if zapis_danych.ta_sama_tabela(plik, x)), None)


def ujednolic(plik: Path, wzor: Path | None = None) -> bool:
    """Zapisz `plik` w kodowaniu pliku `wzor`, a bez niego jako nowy. True, gdy coś się zmieniło."""
    try:
        if plik.stat().st_size > MAX:
            return False
        dane = plik.read_bytes()
        if not dane or (b"\x00" in dane and rodzaje_plikow.kodowanie(dane) not in _ZNACZNIKI):
            return False
        tekst, kod = odczytaj(dane), _docelowe(wzor)
        if WINDOWS and "\r\n" in tekst and _sam_lf(wzor):
            tekst = tekst.replace("\r\n", "\n")
        try:
            nowe = _ZNACZNIKI.get(kod, b"") + tekst.encode(kod)
        except UnicodeEncodeError:  # doszedł znak, którego stare kodowanie nie zna
            nowe = tekst.encode(NOWY)
        if nowe == dane:
            return False
        nr, obok = tempfile.mkstemp(dir=plik.parent, prefix=".csv-")
        try:
            with os.fdopen(nr, "wb") as f:
                f.write(nowe)
            os.chmod(obok, plik.stat().st_mode & 0o777)
            os.replace(obok, plik)
        except BaseException:
            Path(obok).unlink(missing_ok=True)
            raise
        return True
    except (OSError, UnicodeError):
        log.warning("kodowanie pliku CSV zostaje bez zmian", exc_info=True)
        return False
