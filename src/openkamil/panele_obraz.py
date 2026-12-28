"""Obraz panelu do rozmowy: jedna wąska kolumna, którą da się przeczytać na telefonie bez powiększania.

Raport (panele_raport.py) jest szeroki jak kartka, więc na telefonie jego liczby są za małe. Tu te same kafelki stoją
pod sobą, jak w panelu otwartym na telefonie; tylko dwie krótkie liczby mieszczą się obok siebie."""

from __future__ import annotations

import io
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import panele_raport as r
from openkamil.pliki import _czcionki

if TYPE_CHECKING:
    from openkamil.panele import Kafelek, Obraz

SZER = 300.0  # punktów: tyle, ile ma ekran telefonu, więc pismo zostaje tak duże jak w aplikacji
SZER_TABELI = 420.0  # przy szerokiej tabeli pismo jest mniejsze, ale kolumny się nie łamią
MARGINES, ODSTEP = 18.0, 18.0
W_PARZE = 17  # tak duża jest jeszcze liczba, gdy dwie stoją obok siebie
SKALA = 4  # 1200 pikseli: ostre także po powiększeniu palcami
MAX_PIKSELI = 9000  # wysokości; dłuższy obraz robimy w mniejszej skali
WIERSZY = 8  # tabeli i pasków; resztę widać po otwarciu panelu
KOLUMN = 3  # tyle mieści się w zwykłej szerokości


def _krotka(k: Kafelek, w: float, en: bool) -> bool:
    """Sama liczba, która w połowie szerokości dalej jest duża."""
    if k.tresc["rodzaj"] != "liczba" or k.dane is None or k.blad:
        return False
    j, v = k.tresc.get("jednostka", ""), k.dane["wartosc"]
    t = r.liczba(v, en, r._miejsc([v], j))
    return r._szer(t, r.GRUBA, W_PARZE) + (r._szer(f" {j}", r.ZWYKLA, 11) if j else 0) <= w


def _szerokosc(o: Obraz) -> float:
    kolumn = max(
        (len((k.dane or {}).get("kolumny", ())) for k in o.kafelki if k.tresc["rodzaj"] in ("tabela", "widok")),
        default=0,
    )
    return SZER_TABELI if kolumn > KOLUMN else SZER


def _rzedy(o: Obraz, w: float, u: r._Ustawienia) -> list[r.Rzad]:
    rzedy: list[r.Rzad] = [[(0.0, r._naglowek(o, w, u))]]
    pol, i = (w - ODSTEP) / 2, 0
    while i < len(o.kafelki):
        para = o.kafelki[i : i + 2]
        if len(para) == 2 and all(_krotka(k, pol, u.en) for k in para):
            rzedy.append([(nr * (pol + ODSTEP), r._klocki(k, pol, u)) for nr, k in enumerate(para)])
            i += 2
        else:
            rzedy.append([(0.0, r._klocki(o.kafelki[i], w, u))])
            i += 1
    return rzedy


def zapisz(cel: Path, o: Obraz, *, en: bool = False) -> None:
    """Zapisuje obraz `.png`."""
    import pypdfium2
    from reportlab.pdfgen.canvas import Canvas

    _czcionki()
    szer = _szerokosc(o)
    rzedy = _rzedy(o, szer - 2 * MARGINES, r._Ustawienia(en, o.widok.tresc["strefa"], WIERSZY))
    wys = sum(map(r._wysokosc, rzedy)) + ODSTEP * (len(rzedy) - 1) + 2 * MARGINES
    b = io.BytesIO()
    c = Canvas(b, pagesize=(szer, wys))
    y = wys - MARGINES
    for rzad in rzedy:
        for x, klocki in rzad:
            dy = y
            for k in klocki:
                k.rysuj(c, MARGINES + x, dy)
                dy -= k.wysokosc
        y -= r._wysokosc(rzad) + ODSTEP
    c.showPage()
    c.save()
    dokument = pypdfium2.PdfDocument(b.getvalue())
    try:
        skala = min(SKALA, MAX_PIKSELI / wys)
        dokument[0].render(scale=skala).to_pil().save(cel, optimize=True)
    finally:
        dokument.close()
