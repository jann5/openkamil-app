"""Odczyt arkusza .ods bez dodatkowych bibliotek (zip + XML), do sprawdzenia wyniku po wykonaniu procedury."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}
MAX_POWTORZEN = 50  # puste wiersze/kolumny na końcu arkusza są zapisane jako jedno powtórzenie (np. 1048000 razy)


def _q(prefix: str, nazwa: str) -> str:
    return f"{{{NS[prefix]}}}{nazwa}"


def _wartosc(c: ET.Element) -> str | float | None:
    typ = c.get(_q("office", "value-type"))
    if typ in ("float", "currency", "percentage"):
        return float(c.get(_q("office", "value")))
    if typ == "date":
        return c.get(_q("office", "date-value"))
    tekst = "\n".join("".join(p.itertext()) for p in c.findall("text:p", NS))
    return tekst or None


def wiersze(sciezka: str | Path, arkusz: int = 0) -> list[list[str | float | None]]:
    """Wiersze pierwszego arkusza jako listy wartości (liczby jako float). Puste wiersze na końcu pominięte."""
    with zipfile.ZipFile(sciezka) as z:
        root = ET.fromstring(z.read("content.xml"))  # noqa: S314 - plik z katalogu udostępnionego przez człowieka; expat w Pythonie ≥3.12 blokuje rozdmuchane encje
    tabele = root.findall(".//table:table", NS)
    wynik: list[list[str | float | None]] = []
    for w in tabele[arkusz].iter(_q("table", "table-row")):
        ile_w = min(int(w.get(_q("table", "number-rows-repeated"), "1")), MAX_POWTORZEN)
        komorki: list[str | float | None] = []
        for c in w:
            if c.tag not in (_q("table", "table-cell"), _q("table", "covered-table-cell")):
                continue
            ile_k = min(int(c.get(_q("table", "number-columns-repeated"), "1")), MAX_POWTORZEN)
            komorki += [_wartosc(c)] * ile_k
        while komorki and komorki[-1] is None:
            komorki.pop()
        wynik += [list(komorki) for _ in range(ile_w)]
    while wynik and not wynik[-1]:
        wynik.pop()
    return wynik
