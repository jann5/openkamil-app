"""Obrazy na stronach PDF-a, które mają też zwykły tekst: gdzie leżą i jak je wyciąć tak, jak widzi je człowiek.

Skan bywa pocięty na paski, a tabela sklejona z kafelków, więc obrazy, które się stykają, to jedno miejsce. Wycinam je z
narysowanej strony bez jej zwykłego tekstu: tego, co zasłonięte (np. czarnym paskiem), nie widać i tu, a tekst strony
nie wraca drugi raz.
"""

from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import tekst_skanu
from openkamil.obrazy_w_tresci import Obrazek
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

MIN_BOK_PKT, MIN_POLE_PKT = 12.0, 2500.0  # w punktach; mniejsze to ikony, kreski i małe logo
STYK = 3.0  # punktów; paski jednego skanu leżą obok siebie
MAX_OBRAZOW = 300  # na stronie; więcej to kafelki jednego rysunku
_DPI, _BOK = 300, 5000
_GLEBOKO = 3  # obraz bywa w środku wstawionego fragmentu strony

Pole = tuple[float, float, float, float]  # lewo, dół, prawo, góra


@dataclass
class Miejsce:
    pole: Pole
    klucz: tuple  # z samych obrazów, więc to samo tło na każdej stronie czytam raz
    warstwa: bool = False  # leży na nim niewidoczny tekst z programu skanera


@dataclass
class Strona:
    obraz: bool = False  # obraz na ponad pół kartki
    widac: bool = False  # na tym obrazie (albo gdzieś, gdy go nie ma) widać zapisany tekst
    miejsca: list[Miejsce] = field(default_factory=list)


def przejrzyj(p: Path, numery: list[int]) -> dict[int, Strona]:
    """Strony (od 1), na których są obrazy."""
    import pypdfium2 as pdfium

    from openkamil import podglad_plikow

    wynik: dict[int, Strona] = {}
    if not numery:
        return wynik
    try:
        with podglad_plikow._PDFIUM:
            dok = podglad_plikow._otworz_pdf(p)
            try:
                for nr in numery:
                    strona = dok[nr - 1]
                    try:
                        if (s := _strona(strona)).miejsca or s.obraz:
                            wynik[nr] = s
                    finally:
                        strona.close()
            finally:
                dok.close()
    except (pdfium.PdfiumError, BladPamieci):  # tekst już mamy, więc brak tej wiedzy nic nie zabiera
        log.warning("obrazy na stronach PDF", exc_info=True)
    return wynik


def _strona(strona: Any) -> Strona:
    import pypdfium2.raw as raw

    szer, wys = strona.get_size()
    kartka = strona.get_cropbox()
    s = Strona()
    obrazy: list[tuple[Pole, Any]] = []
    niewidoczne: list[Pole] = []
    for o in strona.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_TEXT), max_depth=_GLEBOKO):
        if o.type == raw.FPDF_PAGEOBJ_TEXT:
            if raw.FPDFTextObj_GetTextRenderMode(o) != raw.FPDF_TEXTRENDERMODE_INVISIBLE:
                s.widac = True
            elif len(niewidoczne) < 200:
                niewidoczne.append(o.get_bounds())
            continue
        x0, y0, x1, y1 = o.get_bounds()
        if (x1 - x0) * (y1 - y0) > 0.5 * szer * wys:
            s.obraz, s.widac = True, False  # co narysowane wcześniej, jest teraz pod obrazem
        pole = max(x0, kartka[0]), max(y0, kartka[1]), min(x1, kartka[2]), min(y1, kartka[3])
        if pole[0] < pole[2] and pole[1] < pole[3]:
            obrazy.append((pole, o))
    for grupa in _razem([pole for pole, _ in obrazy]):
        pole = _suma([obrazy[i][0] for i in grupa])
        szer, wys = pole[2] - pole[0], pole[3] - pole[1]
        if min(szer, wys) < MIN_BOK_PKT or szer * wys < MIN_POLE_PKT:
            continue
        srodki = [((a + c) / 2, (b + d) / 2) for a, b, c, d in niewidoczne]
        pod = sum(pole[0] <= x <= pole[2] and pole[1] <= y <= pole[3] for x, y in srodki)
        s.miejsca.append(Miejsce(pole, tuple(_odcisk(obrazy[i][1]) for i in grupa), pod > 0))
    s.miejsca.sort(key=lambda m: (-m.pole[3], m.pole[0]))
    return s


def _odcisk(o: Any) -> tuple[int, int, int]:
    dane = o.get_data()
    return (*o.get_px_size(), zlib.crc32(dane))


def _suma(pola: list[Pole]) -> Pole:
    return min(p[0] for p in pola), min(p[1] for p in pola), max(p[2] for p in pola), max(p[3] for p in pola)


def _razem(pola: list[Pole]) -> list[list[int]]:
    """Numery obrazów, które się stykają albo nachodzą na siebie."""
    if len(pola) > MAX_OBRAZOW:
        return [list(range(len(pola)))]
    grupy: list[tuple[Pole, list[int]]] = []
    for i, p in enumerate(pola):
        nowa, czlonkowie = p, [i]
        while stykaja := [g for g in grupy if _styk(g[0], nowa)]:  # większa grupa sięga dalej, więc od nowa
            grupy = [g for g in grupy if g not in stykaja]
            nowa = _suma([nowa, *(g[0] for g in stykaja)])
            czlonkowie = sorted({*czlonkowie, *(x for g in stykaja for x in g[1])})
        grupy.append((nowa, czlonkowie))
    return [g[1] for g in grupy]


def _styk(a: Pole, b: Pole) -> bool:
    return a[0] <= b[2] + STYK and b[0] <= a[2] + STYK and a[1] <= b[3] + STYK and b[1] <= a[3] + STYK


def obrazek(p: Path, nr: int, m: Miejsce) -> Obrazek:
    dopisek = (
        "; program skanera zapisał go też w tekście strony, przy różnicy liczy się to, co na obrazie"
        if m.warstwa
        else ""
    )
    return Obrazek(("pdf", *m.klucz), lambda cel: _wytnij(p, nr, m.pole, cel), f"na stronie {nr}", dopisek=dopisek)


def _wytnij(p: Path, nr: int, pole: Pole, cel: Path) -> None:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    from openkamil import podglad_plikow

    try:
        with podglad_plikow._PDFIUM:
            dok = podglad_plikow._otworz_pdf(p)
            try:
                strona = dok[nr - 1]
                for o in strona.get_objects(filter=(raw.FPDF_PAGEOBJ_TEXT,), max_depth=_GLEBOKO):
                    raw.FPDFTextObj_SetTextRenderMode(o, raw.FPDF_TEXTRENDERMODE_INVISIBLE)
                mapa = strona.render(scale=min(_DPI / 72, _BOK / max(*strona.get_size(), 1)), grayscale=True)
                miejsce = mapa.get_posconv(strona)
                rogi = [miejsce.to_bitmap(x, y) for x in (pole[0], pole[2]) for y in (pole[1], pole[3])]
                x, y = [r[0] for r in rogi], [r[1] for r in rogi]
                img = mapa.to_pil()
                img.crop((max(min(x), 0), max(min(y), 0), min(max(x), img.width), min(max(y), img.height))).save(
                    cel, "PNG", compress_level=1
                )
                strona.close()
            finally:
                dok.close()
    except pdfium.PdfiumError as e:
        raise tekst_skanu.BladPamieci(f"strony {nr} nie udało się narysować") from e
