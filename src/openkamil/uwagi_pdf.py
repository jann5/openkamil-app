"""Uwagi naniesione na PDF: notatki, zaznaczenia, skreślenia, dopiski. Tekst strony ich nie zawiera, więc „popraw według
uwag klienta” bez nich nie miałoby według czego.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openkamil import podglad_plikow
from openkamil.oznaczenia import nazwa_koloru
from openkamil.zmiany_wspolne import skrot

MAX_UWAG = 80
RODZAJE = {
    "/Text": "notatka",
    "/FreeText": "dopisany tekst",
    "/Highlight": "zaznaczone",
    "/Underline": "podkreślone",
    "/Squiggly": "podkreślone falką",
    "/StrikeOut": "skreślone",
    "/Caret": "wstaw tutaj",
    "/Stamp": "pieczątka",
    "/Square": "ramka",
    "/Circle": "kółko",
    "/Line": "linia",
    "/Polygon": "obrys",
    "/PolyLine": "linia",
    "/Ink": "odręcznie",
    "/FileAttachment": "załącznik",
}
_NA_TEKSCIE = {"/Highlight", "/Underline", "/Squiggly", "/StrikeOut"}


def _napis(a: Any, klucz: str) -> str:
    v = a.get(klucz)
    v = v.get_object() if hasattr(v, "get_object") else v
    return " ".join(v.replace("\r", "\n").split()) if isinstance(v, str) else ""


def _tresc(a: Any) -> str:
    if t := _napis(a, "/Contents"):
        return t
    return " ".join(re.sub(r"<[^>]+>", " ", _napis(a, "/RC")).split())


def liczby(a: Any, klucz: str) -> list[float]:
    try:
        return [float(x) for x in a.get(klucz) or ()]
    except (TypeError, ValueError):
        return []


def pola_linii(a: Any) -> list[tuple[float, float, float, float]]:
    """Prostokąt na każdą linię zakreślonego tekstu; gdy program ich nie zapisał, pusta lista."""
    q = liczby(a, "/QuadPoints")
    return [(min(q[i : i + 8 : 2]), min(q[i + 1 : i + 8 : 2]), max(q[i : i + 8 : 2]), max(q[i + 1 : i + 8 : 2]))
            for i in range(0, len(q) - 7, 8)]  # fmt: skip


def _pola_tekstu(a: Any, rodzaj: str) -> list[tuple[float, float, float, float]]:
    """Prostokąty, pod którymi jest tekst, którego uwaga dotyczy."""
    pola = pola_linii(a) if rodzaj in _NA_TEKSCIE else []
    if not pola and len(r := liczby(a, "/Rect")) == 4:
        x0, y0, x1, y1 = min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
        if rodzaj in _NA_TEKSCIE or rodzaj in ("/Square", "/Circle", "/Polygon"):
            return [(x0, y0, x1, y1)]
        if rodzaj in ("/Text", "/Caret"):  # ikonka na marginesie albo w wierszu: tekst całego wiersza obok
            srodek = (y0 + y1) / 2
            return [(0, srodek - 6, 10_000, srodek + 6)]
        return []
    # Zaznaczenie sięga sąsiednich linii, więc bierzemy jego środek (na obróconej stronie linia biegnie w pionie).
    return [
        (x0 + (x1 - x0) * 0.25, y0, x1 - (x1 - x0) * 0.25, y1)
        if y1 - y0 > 1.5 * (x1 - x0)
        else (x0, y0 + (y1 - y0) * 0.25, x1, y1 - (y1 - y0) * 0.25)
        for x0, y0, x1, y1 in pola
    ]


def opis(plik: Path, dok: Any) -> str:
    """Uwagi ze wszystkich stron do treści PDF; pusty tekst, gdy ich nie ma."""
    uwagi: list[tuple[int, str, Any]] = []
    reczne: list[int] = []
    for nr, strona in enumerate(dok.pages, 1):
        for x in strona.get("/Annots", None) or []:
            a = x.get_object()
            if a is None or not hasattr(a, "get") or a.get("/StateModel"):
                continue
            rodzaj = str(a.get("/Subtype") or "")
            if rodzaj == "/Ink" and not _tresc(a):
                reczne.append(nr)
            elif rodzaj in RODZAJE and (_tresc(a) or rodzaj in _NA_TEKSCIE or rodzaj == "/FileAttachment"):
                uwagi.append((nr, rodzaj, a))
    if not uwagi and not reczne:
        return ""
    linie = [f"Uwagi naniesione na PDF: {len(uwagi)}"] if uwagi else []
    miejsca = _miejsca(plik, uwagi[:MAX_UWAG])
    for (nr, rodzaj, a), przy in zip(uwagi, miejsca, strict=False):
        autor = _napis(a, "/T")
        co = "odpowiedź" if a.get("/IRT") is not None and rodzaj == "/Text" else RODZAJE[rodzaj]
        tresc = _tresc(a)
        if rodzaj == "/FileAttachment" and (fs := a.get("/FS")) is not None:
            tresc = " ".join(filter(None, [_napis(fs.get_object(), "/UF") or _napis(fs.get_object(), "/F"), tresc]))
        barwa = (
            nazwa_koloru("".join(f"{round(x * 255):02X}" for x in liczby(a, "/C"))) if rodzaj == "/Highlight" else ""
        )
        linia = f"- strona {nr}, {co}{f' na kolor {barwa}' if barwa else ''}{f' ({autor})' if autor else ''}"
        linia += f" przy „{skrot(przy, 200)}”" if przy and przy != tresc else ""
        linie.append(linia + (f": {skrot(tresc, 600)}" if tresc and tresc != przy else ""))
    if len(uwagi) > MAX_UWAG:
        linie.append(f"i {len(uwagi) - MAX_UWAG} dalszych uwag")
    if reczne:
        strony = ", ".join(map(str, sorted(set(reczne))))
        linie.append(f"Odręczne znaki na stronach: {strony} (zobaczysz je przez plik_podglad)")
    return "\n".join(linie) + "\n\n"


def _miejsca(plik: Path, uwagi: list[tuple[int, str, Any]]) -> list[str]:
    """Tekst strony, którego dotyczy każda uwaga."""
    import pypdfium2 as pdfium

    wynik = [""] * len(uwagi)
    with podglad_plikow._PDFIUM:
        try:
            dok = pdfium.PdfDocument(plik)
        except pdfium.PdfiumError:
            return wynik
        try:
            strony: dict[int, Any] = {}
            for i, (nr, rodzaj, a) in enumerate(uwagi):
                if rodzaj == "/FreeText" or (a.get("/IRT") is not None and rodzaj == "/Text"):
                    continue
                if not (pola := _pola_tekstu(a, rodzaj)):
                    continue
                if nr not in strony:
                    strony[nr] = dok[nr - 1].get_textpage()
                wynik[i] = " ".join(" ".join(strony[nr].get_text_bounded(*p) for p in pola).split())
        finally:
            for t in strony.values():
                t.close()
            dok.close()
    return wynik
