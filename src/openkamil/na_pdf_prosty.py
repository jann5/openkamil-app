"""PDF z dokumentu samymi bibliotekami z paczki, gdy na komputerze nie ma ani Office, ani LibreOffice (Windows).

Treść jest cała: akapity z numeracją, tabele i obrazy z Worda, karty arkusza jako tabele, slajdy z tekstem, obrazami,
tabelami i wykresami. Wygląd jest prostszy niż w oryginale i tak trzeba to człowiekowi powiedzieć. Starych formatów
.doc i .ppt nie czytamy: to zamknięte pliki binarne, do których potrzebny jest program.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import posixpath
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from lxml import etree

from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

ARKUSZOWE = {".xlsx", ".xlsm", ".xls", ".ods", ".csv", ".html"}
UMIE = ARKUSZOWE | {".docx", ".pptx", ".odt", ".txt"}
MAX_PLIK = 30 * 1024 * 1024
MAX_ARKUSZ = 10 * 1024 * 1024  # xlsx otwieramy dwa razy (wyniki i wzory), więc ma mniejszy limit
MAX_WIERSZY = 4096  # na kartę, tak jak w podglądzie na Macu
MAX_KOLUMN = 1000
MAX_KOMOREK = MAX_WIERSZY * 200  # razem na kartę: długi arkusz ma do 200 kolumn, krótki może być dużo szerszy
MAX_LINII = 100_000  # zwykłego tekstu
MIN_KOLUMNY = 30.0  # punkty; węższej nie ściskamy, tylko przenosimy ją na kolejną stronę
_A4 = (595.28, 841.89)
_BRZEG = 36.0
_ZNAK_OBRAZU = re.compile("\ufdd0(\\d+)\ufdd1")


@dataclass
class _Stan:
    urwane: list[str] = field(default_factory=list)  # karty pokazane nie do końca
    brak: list[str] = field(default_factory=list)  # czego z pliku nie ma w PDF-ie
    ciecia: list[str] = field(default_factory=list)  # ile weszło z ilu, po jednym zdaniu

    def nie_ma(self, co: str) -> None:
        if co not in self.brak:
            self.brak.append(co)

    def uciete(self, nazwa: str, weszlo: int, z_ilu: int, czego: str) -> None:
        if weszlo >= z_ilu:
            return
        if nazwa not in self.urwane:
            self.urwane.append(nazwa)
        self.ciecia.append(f"{nazwa}: weszło {weszlo} z {z_ilu} {czego}")


@dataclass
class _Karta:
    nazwa: str
    wiersze: list[list[str]]
    szerokosci: list[float] | None = None  # punkty; None: z długości tekstu
    liczby: set[tuple[int, int]] = field(default_factory=set)  # (wiersz, kolumna) do prawej
    grube: set[tuple[int, int]] = field(default_factory=set)
    tla: dict[tuple[int, int], str] = field(default_factory=dict)
    scalone: list[tuple[int, int, int, int]] = field(default_factory=list)  # (w1, k1, w2, k2)
    naglowek: int = 0  # ile górnych wierszy powtarzać na każdej stronie


def umie(roz: str) -> bool:
    return roz.lower() in UMIE


class NieUlozony(Exception):
    """Plik się przeczytał, ale nie wyszło rozłożenie go na strony."""


def zrob(plik: Path, cel: Path) -> tuple[list[str], list[str], list[str]]:
    """PDF w `cel`. Wynik: (karty pokazane nie do końca, czego w PDF-ie nie ma, ile weszło z ilu). Uszkodzony plik daje
    wyjątek, a `NieUlozony` znaczy, że plik jest czytelny, tylko nie mieści się na stronach."""
    roz = plik.suffix.lower()
    limit = MAX_ARKUSZ if roz in (".xlsx", ".xlsm") else MAX_PLIK
    if plik.stat().st_size > limit:
        raise BladPamieci(
            f"„{plik.name}” jest za duży na prostszy sposób (ponad {limit // 1024 // 1024} MB). Zrób mniejszą kopię albo "
            "otwórz go w swoim programie i zapisz jako PDF"
        )
    from openkamil.pliki import _czcionki

    _czcionki()
    cel.parent.mkdir(parents=True, exist_ok=True)
    stan = _Stan()
    if roz == ".docx":
        _word(plik, cel, stan)
    elif roz == ".pptx":
        _prezentacja(plik, cel, stan)
    elif roz == ".odt":
        _odt(plik, cel, stan)
    elif roz == ".txt":
        _sam_tekst(plik, cel, stan)
    else:
        czytaj = {".xls": _stary_excel, ".ods": _ods, ".csv": _csv, ".html": _html}.get(roz, _excel)
        karty = czytaj(plik, stan)
        try:
            _arkusz(karty, cel)
        except NieUlozony:
            if not any(k.naglowek for k in karty):
                raise
            for k in karty:  # zamrożony nagłówek wyższy niż strona: bez powtarzania go wszystko się mieści
                k.naglowek = 0
            _arkusz(karty, cel)
    return stan.urwane, stan.brak, stan.ciecia


# --- wspólne -----------------------------------------------------------------------------------------------------------


def _styl(rozmiar: float = 10, gruby: bool = False, **inne: Any) -> Any:
    from reportlab.lib.styles import ParagraphStyle

    return ParagraphStyle(
        "p",
        fontName="Kamil-B" if gruby else "Kamil",
        fontSize=rozmiar,
        leading=rozmiar * 1.35,
        splitLongWords=1,
        **inne,
    )


def _znaczniki(tekst: str) -> str:
    """Tekst jako treść akapitu reportlab: bez znaków, które udają znaczniki, z zachowanymi wierszami i odstępami."""
    t = escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufdd0\ufdd1]", "", tekst))
    t = t.replace("\t", "&nbsp;" * 4).replace("  ", "&nbsp; ")
    return t.replace("\n", "<br/>")


def _akapit(tekst: str, styl: Any) -> Any:
    from reportlab.platypus import Paragraph

    return Paragraph(_znaczniki(tekst), styl)


def _zbuduj(doc: Any, tresc: list[Any], **strony: Any) -> None:
    try:
        doc.build(tresc, **strony)
    except (OSError, MemoryError):
        raise
    except Exception as e:  # noqa: BLE001 - błędy układu z reportlab mają różne typy
        log.info("układ PDF: %s", type(e).__name__)
        raise NieUlozony(type(e).__name__) from e


def _porcje(szerokosci: list[float], miejsce: float) -> list[range]:
    """Kolumny dzielone tak, żeby każda porcja zmieściła się na szerokość strony."""
    porcje: list[range] = []
    od, suma = 0, 0.0
    for k, s in enumerate(szerokosci):
        if k > od and suma + s > miejsce + 0.5:
            porcje.append(range(od, k))
            od, suma = k, 0.0
        suma += s
    porcje.append(range(od, len(szerokosci)))
    return porcje


def _ile_kolumn(wierszy: int, kolumn: int) -> int:
    return min(kolumn, MAX_KOLUMN, max(200, MAX_KOMOREK // max(wierszy, 1)))


def _szerokosci_z_tekstu(wiersze: list[list[str]], miejsce: float) -> list[float]:
    kolumn = max(map(len, wiersze))
    dlugie = [4] * kolumn
    for w in wiersze[:300]:
        for i, x in enumerate(w):
            dlugie[i] = max(dlugie[i], min(60, max(map(len, x.split("\n")), default=0)))
    szer = [d * 5.5 + 10 for d in dlugie]
    if sum(szer) > miejsce:
        # Wąskie kolumny zostają, a miejsce, które po nich zostało, dzielą między siebie szerokie.
        rowno = miejsce / kolumn
        nad = sum(max(0.0, s - rowno) for s in szer)
        wolne = miejsce - sum(min(s, rowno) for s in szer)
        szer = [max(min(s, rowno) + max(0.0, s - rowno) / nad * wolne, MIN_KOLUMNY) for s in szer]
    return szer


def _zmiesc_liczby(karta: _Karta, szerokosci: list[float]) -> list[float]:
    """Liczba i data nie łamią się w pół: za wąska kolumna się poszerza."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    for r, k in karta.liczby:
        if r < len(karta.wiersze) and k < len(szerokosci):
            czcionka = "Kamil-B" if (r, k) in karta.grube else "Kamil"
            szerokosci[k] = max(szerokosci[k], stringWidth(karta.wiersze[r][k], czcionka, 9) + 8)
    return szerokosci


def _tabela(karta: _Karta, szerokosci: list[float], kolumny: range, rozmiar: float, komorka: Any = None) -> Any:
    """Tabela z kolumnami `kolumny` tej karty. `komorka(tekst, styl, szerokosc)` wstawia obrazy (Word)."""
    from reportlab.lib import colors
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import LongTable, TableStyle

    zwykly, gruby = _styl(rozmiar), _styl(rozmiar, True)
    od = kolumny.start
    dane, polecenia = (
        [],
        [
            ("FONTNAME", (0, 0), (-1, -1), "Kamil"),
            ("FONTSIZE", (0, 0), (-1, -1), rozmiar),
            ("LEADING", (0, 0), (-1, -1), rozmiar * 1.35),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#9aa0aa")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ],
    )
    for r, wiersz in enumerate(karta.wiersze):
        linia = []
        for i, k in enumerate(kolumny):
            x = wiersz[k] if k < len(wiersz) else ""
            szer = szerokosci[i]
            czy_gruby = (r, k) in karta.grube
            if komorka is not None and "\ufdd0" in x:
                linia.append(komorka(x, gruby if czy_gruby else zwykly, szer - 6))
                continue
            if x and ("\n" in x or stringWidth(x, "Kamil-B" if czy_gruby else "Kamil", rozmiar) > szer - 6):
                st = gruby if czy_gruby else zwykly
                if (r, k) in karta.liczby:
                    st = _styl(rozmiar, czy_gruby, alignment=2)
                linia.append(_akapit(x, st))
                continue
            linia.append(x)
            if czy_gruby:
                polecenia.append(("FONTNAME", (i, r), (i, r), "Kamil-B"))
            if (r, k) in karta.liczby:
                polecenia.append(("ALIGN", (i, r), (i, r), "RIGHT"))
        for i, k in enumerate(kolumny):
            if tlo := karta.tla.get((r, k)):
                polecenia.append(("BACKGROUND", (i, r), (i, r), colors.HexColor(tlo)))
        dane.append(linia)
    for w1, k1, w2, k2 in karta.scalone:
        if k1 >= od and k2 < kolumny.stop and w2 < len(dane):
            polecenia.append(("SPAN", (k1 - od, w1), (k2 - od, w2)))
    t = LongTable(dane, colWidths=szerokosci, repeatRows=karta.naglowek, splitByRow=1, splitInRow=1, hAlign="LEFT")
    t.setStyle(TableStyle(polecenia))
    return t


def _numer_strony(canvas: Any, doc: Any) -> None:
    canvas.setFont("Kamil", 7.5)
    canvas.drawCentredString(doc.pagesize[0] / 2, 18, str(doc.page))


# --- arkusze -----------------------------------------------------------------------------------------------------------


def _arkusz(karty: list[_Karta], cel: Path) -> None:
    from reportlab.platypus import BaseDocTemplate, Flowable, Frame, NextPageTemplate, PageBreak, PageTemplate, Spacer

    class Zakladka(Flowable):
        def __init__(self, nazwa: str, klucz: str) -> None:
            super().__init__()
            self.nazwa, self.klucz = nazwa, klucz

        def draw(self) -> None:
            self.canv.bookmarkPage(self.klucz)
            self.canv.addOutlineEntry(self.nazwa, self.klucz, 0)

    def szablon(nazwa: str, rozmiar: tuple[float, float]) -> PageTemplate:
        ramka = Frame(_BRZEG, _BRZEG, rozmiar[0] - 2 * _BRZEG, rozmiar[1] - 2 * _BRZEG, 0, 0, 0, 0)
        return PageTemplate(nazwa, [ramka], onPage=_numer_strony, pagesize=rozmiar)

    if not karty:
        raise BladPamieci("plik nie ma żadnej karty z danymi")
    pion, poziom = _A4, (_A4[1], _A4[0])
    tresc: list[Any] = []
    pierwszy = "pion"
    for nr, karta in enumerate(karty):
        szer = karta.szerokosci or (
            _szerokosci_z_tekstu(karta.wiersze, poziom[0] - 2 * _BRZEG) if karta.wiersze else []
        )
        szer = _zmiesc_liczby(karta, list(szer))
        razem = sum(szer)
        uklad = "poziom" if razem > pion[0] - 2 * _BRZEG else "pion"
        miejsce = (poziom if uklad == "poziom" else pion)[0] - 2 * _BRZEG
        if nr:
            tresc += [NextPageTemplate(uklad), PageBreak()]
        else:
            pierwszy = uklad
        if len(karty) > 1:
            tresc += [Zakladka(karta.nazwa, f"k{nr}"), _akapit(karta.nazwa, _styl(12, True)), Spacer(1, 6)]
        if not karta.wiersze:
            tresc.append(_akapit("(pusta karta)", _styl(9)))
            continue
        # Trochę za szeroka: mniejszy druk. Dużo za szeroka: kolumny idą porcjami na kolejne strony.
        skala = max(0.65, min(1.0, miejsce / max(razem, 1)))
        # Zmniejszanie nie schodzi poniżej szerokości, przy której krótkie słowo jeszcze stoi w jednym wierszu.
        szer = [min(max(s * skala, min(s, MIN_KOLUMNY), 14.0), miejsce) for s in szer]
        for i, p in enumerate(_porcje(szer, miejsce)):
            if i:
                tresc.append(Spacer(1, 12))
            tresc.append(_tabela(karta, szer[p.start : p.stop], p, max(5.5, 9 * skala)))
    pierwszy_szablon, drugi = (pion, poziom) if pierwszy == "pion" else (poziom, pion)
    doc = BaseDocTemplate(str(cel), pagesize=pierwszy_szablon)
    doc.addPageTemplates(
        [szablon(pierwszy, pierwszy_szablon), szablon("poziom" if pierwszy == "pion" else "pion", drugi)]
    )
    _zbuduj(doc, tresc)


def _liczba(x: float, wzor: str) -> str:
    """Liczba tak, jak pokazałby ją polski Excel przy tym formacie komórki (najczęstsze przypadki)."""
    wzor = (wzor or "General").split(";")[0]
    czysty = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.', "", wzor)
    waluta = next((w for w in ("zł", "PLN", "€", "EUR", "$", "USD", "£") if w in wzor), "")
    if wzor == "General" or not re.search(r"[0#]", czysty):
        if float(x).is_integer() and abs(x) < 1e15:
            return str(int(x))
        return f"{x:.10g}".replace(".", ",")
    miejsca = len(m[1]) if (m := re.search(r"\.([0#]+)", czysty)) else 0
    if "%" in czysty:
        return f"{x * 100:.{miejsca}f}".replace(".", ",") + "%"
    if re.search(r"[#0],[#0]", czysty):
        t = f"{x:,.{miejsca}f}".replace(",", "\xa0").replace(".", ",")
    else:
        t = f"{x:.{miejsca}f}".replace(".", ",")
    return f"{t} {waluta}" if waluta else t


def _wartosc(x: Any, wzor: str = "General") -> tuple[str, bool]:
    """(tekst komórki, czy to liczba)."""
    if x is None:
        return "", False
    if isinstance(x, bool):
        return ("PRAWDA" if x else "FAŁSZ"), False
    if isinstance(x, (int, float)):
        return _liczba(x, wzor), True
    if isinstance(x, dt.datetime):
        godzina = f" {x:%H:%M}" if (x.hour, x.minute) != (0, 0) else ""
        return f"{x:%d.%m.%Y}{godzina}", True
    if isinstance(x, dt.date):
        return f"{x:%d.%m.%Y}", True
    if isinstance(x, dt.time):
        return f"{x:%H:%M}", True
    if isinstance(x, dt.timedelta):
        minuty = int(x.total_seconds() // 60)
        return f"{minuty // 60}:{minuty % 60:02d}", True
    return str(x), False


def _przytnij(karta: _Karta) -> None:
    """Puste wiersze i kolumny na końcu (często samo formatowanie) nie dają pustych stron."""
    while karta.wiersze and not any(karta.wiersze[-1]):
        karta.wiersze.pop()
    ile = max((max((i + 1 for i, x in enumerate(w) if x), default=0) for w in karta.wiersze), default=0)
    for w in karta.wiersze:
        del w[ile:]
        w.extend([""] * (ile - len(w)))
    if karta.szerokosci is not None:
        karta.szerokosci = karta.szerokosci[:ile]
    karta.scalone = [s for s in karta.scalone if s[2] < len(karta.wiersze) and s[3] < ile]


def _excel(plik: Path, stan: _Stan) -> list[_Karta]:
    import openpyxl
    from openpyxl.utils import get_column_letter

    wyniki = openpyxl.load_workbook(plik, data_only=True)
    wzory = openpyxl.load_workbook(plik)
    karty = []
    for ws in wyniki.worksheets:
        if ws.sheet_state != "visible":
            continue
        if ws._charts or ws._images or wzory[ws.title]._images:  # noqa: SLF001
            stan.nie_ma("wykresów i obrazów z arkusza")
        # Samo formatowanie potrafi sięgać do końca arkusza, więc liczą się komórki z treścią.
        z_trescia = [k for k, c in wzory[ws.title]._cells.items() if c.value is not None]  # noqa: SLF001
        wierszy = max((w for w, _ in z_trescia), default=0)
        kolumn = max((k for _, k in z_trescia), default=0)
        ostatni = max(min(wierszy, MAX_WIERSZY), 1)
        ile_kolumn = max(_ile_kolumn(ostatni, kolumn), 1)
        stan.uciete(f"„{ws.title}”", min(wierszy, ostatni), wierszy, "wierszy")
        stan.uciete(f"„{ws.title}”", min(kolumn, ile_kolumn), kolumn, "kolumn")
        ukryte: set[int] = set()
        szer = [9.14] * ile_kolumn
        for d in ws.column_dimensions.values():
            for k in range((d.min or 1) - 1, min(d.max or d.min or 1, ile_kolumn)):
                if d.hidden:
                    ukryte.add(k)
                elif d.width:
                    szer[k] = float(d.width)
        widoczne = [k for k in range(ile_kolumn) if k not in ukryte]
        karta = _Karta(ws.title, [], [szer[k] * 5.6 + 6 for k in widoczne])
        numery: dict[int, int] = {}  # wiersz arkusza -> wiersz tabeli
        for wiersz in ws.iter_rows(max_row=ostatni, max_col=ile_kolumn):
            nr = wiersz[0].row
            if ws.row_dimensions[nr].hidden:
                continue
            numery[nr - 1] = r = len(karta.wiersze)
            linia = []
            for i, k in enumerate(widoczne):
                c = wiersz[k]
                tekst, liczba = _wartosc(c.value, c.number_format)
                if c.value is None:
                    wzor = wzory[ws.title][f"{get_column_letter(k + 1)}{nr}"].value
                    if isinstance(wzor, str) and wzor.startswith("="):
                        tekst = wzor  # plik nie ma zapisanego wyniku: lepszy wzór niż puste pole
                        stan.nie_ma("wyników części wzorów (w ich miejscu stoi sam wzór)")
                linia.append(tekst)
                if liczba:
                    karta.liczby.add((r, i))
                if tekst and c.font is not None and c.font.b:
                    karta.grube.add((r, i))
                kolor = c.fill.fgColor if c.fill is not None and c.fill.fill_type == "solid" else None
                if kolor is not None and kolor.type == "rgb" and re.fullmatch(r"[0-9A-Fa-f]{8}", kolor.rgb or ""):
                    karta.tla[(r, i)] = f"#{kolor.rgb[2:]}"
            karta.wiersze.append(linia)
        na_tabele = {k: i for i, k in enumerate(widoczne)}
        for z in ws.merged_cells.ranges:
            a, b, c2, d2 = z.min_row - 1, z.min_col - 1, z.max_row - 1, z.max_col - 1
            if all(x in numery for x in (a, c2)) and b in na_tabele and d2 in na_tabele:
                karta.scalone.append((numery[a], na_tabele[b], numery[c2], na_tabele[d2]))
        zamrozone = ws.freeze_panes
        if zamrozone and (m := re.fullmatch(r"[A-Z]+(\d+)", zamrozone)) and 1 < int(m[1]) <= 11:
            karta.naglowek = sum(1 for nr in numery if nr < int(m[1]) - 1)
        _przytnij(karta)
        karty.append(karta)
    return karty


def _stary_excel(plik: Path, stan: _Stan) -> list[_Karta]:
    import xlrd

    wb = xlrd.open_workbook(str(plik), formatting_info=True)
    karty = []
    for s in wb.sheets():
        if s.visibility:
            continue
        wierszy = s.nrows
        while wierszy and all(x == "" for x in s.row_values(wierszy - 1)):
            wierszy -= 1
        kolumn = max(
            (
                next((k + 1 for k in range(len(w) - 1, -1, -1) if w[k] != ""), 0)
                for w in map(s.row_values, range(wierszy))
            ),
            default=0,
        )
        ostatni = min(wierszy, MAX_WIERSZY)
        ile = _ile_kolumn(ostatni, kolumn)
        stan.uciete(f"„{s.name}”", ostatni, wierszy, "wierszy")
        stan.uciete(f"„{s.name}”", ile, kolumn, "kolumn")
        szer = [(s.colinfo_map[k].width / 256 if k in s.colinfo_map else 9.14) * 5.6 + 6 for k in range(ile)]
        karta = _Karta(s.name, [], szer)
        for r in range(ostatni):
            linia = []
            for k in range(ile):
                c = s.cell(r, k)
                wzor = "General"
                if c.xf_index is not None:
                    xf = wb.xf_list[c.xf_index]
                    wzor = f.format_str if (f := wb.format_map.get(xf.format_key)) else "General"
                    if c.value != "" and wb.font_list[xf.font_index].bold:
                        karta.grube.add((r, k))
                x: Any = c.value
                if c.ctype == xlrd.XL_CELL_DATE:
                    x = xlrd.xldate_as_datetime(c.value, wb.datemode)
                elif c.ctype == xlrd.XL_CELL_BOOLEAN:
                    x = bool(c.value)
                elif c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
                    x = None
                tekst, liczba = _wartosc(x, wzor)
                linia.append(tekst)
                if liczba:
                    karta.liczby.add((r, k))
            karta.wiersze.append(linia)
        karta.scalone = [
            (r1, k1, r2 - 1, k2 - 1) for r1, r2, k1, k2 in s.merged_cells if r2 <= MAX_WIERSZY and k2 <= ile
        ]
        _przytnij(karta)
        karty.append(karta)
    return karty


def _csv(plik: Path, stan: _Stan) -> list[_Karta]:
    from openkamil import rodzaje_plikow

    tekst = rodzaje_plikow.dekoduj(plik.read_bytes())
    karta = _Karta(plik.stem, [])
    wierszy = kolumn = 0
    for nr, w in enumerate(csv.reader(io.StringIO(tekst), **_dialekt_csv(tekst)), 1):
        if ile := next((k + 1 for k in range(len(w) - 1, -1, -1) if w[k]), 0):
            wierszy, kolumn = nr, max(kolumn, ile)
        if nr <= MAX_WIERSZY:
            karta.wiersze.append(w[:MAX_KOLUMN])
    _ogranicz(karta, wierszy, kolumn, stan)
    return [karta]


def _dialekt_csv(tekst: str) -> dict[str, Any]:
    """Jak rozdzielone są pola. Rozpoznawanie dostaje tylko całe wiersze: urwany w połowie je myli."""
    probka = tekst[:4096]
    if len(tekst) > len(probka):
        probka = probka[: probka.rfind("\n") + 1]
    try:
        if probka:
            return {"dialect": csv.Sniffer().sniff(probka, delimiters=",;\t")}
    except csv.Error:
        pass
    # Pierwszy wiersz jest dłuższy niż próbka albo nierówny: wygrywa znak, którego jest w nim najwięcej.
    pierwszy = tekst.split("\n", 1)[0]
    znak = max(";\t,", key=pierwszy.count)
    return {"dialect": csv.excel, "delimiter": znak if znak in pierwszy else ","}


def _ogranicz(karta: _Karta, wierszy: int, kolumn: int, stan: _Stan) -> None:
    """Obcina kartę do limitu i zapisuje, ile weszło z ilu."""
    ostatni = min(wierszy, MAX_WIERSZY)
    ile = _ile_kolumn(ostatni, kolumn)
    stan.uciete(f"„{karta.nazwa}”", ostatni, wierszy, "wierszy")
    stan.uciete(f"„{karta.nazwa}”", ile, kolumn, "kolumn")
    del karta.wiersze[ostatni:]
    for w in karta.wiersze:
        del w[ile:]
    _przytnij(karta)


def _bez_tabel(el: Any) -> str:
    """Tekst elementu bez tego, co siedzi w tabelach wewnątrz niego."""
    czesci = [el.text or ""]
    for x in el:
        if isinstance(x.tag, str) and x.tag != "table":
            czesci.append(_bez_tabel(x))
        czesci.append(x.tail or "")
    return "".join(czesci)


def _html(plik: Path, stan: _Stan) -> list[_Karta]:
    """Tabela z banku albo programu księgowego zapisana jako „.xls”, a w środku HTML."""
    import lxml.html

    from openkamil import rodzaje_plikow

    dane: bytes | str = plik.read_bytes()
    if not re.search(rb"charset\s*=|<\?xml[^>]*encoding", dane[:4096], re.I):
        # Bez zapisanego kodowania parser brałby polskie litery za łacińskie krzaczki.
        dane = rodzaje_plikow.dekoduj(dane)
    drzewo = lxml.html.fromstring(dane, parser=lxml.html.HTMLParser(no_network=True))
    for x in drzewo.iter("script", "style", "title"):
        x.text = ""
    karty: list[_Karta] = []
    for tabela in drzewo.iter("table"):
        karta = _Karta(f"Tabela {len(karty) + 1}", [])
        # Tylko własne wiersze: tabela w komórce jest osobną kartą.
        trs = [tr for tr in tabela.iter("tr") if next(tr.iterancestors("table")) is tabela]
        pola = [[x for x in tr if x.tag in ("td", "th")] for tr in trs]
        karta.wiersze = [[" ".join(_bez_tabel(x).split()) for x in p] for p in pola]
        if not any(x for w in karta.wiersze for x in w):
            continue
        wierszy = max(i + 1 for i, w in enumerate(karta.wiersze) if any(w))
        kolumn = max(i + 1 for w in karta.wiersze for i, x in enumerate(w) if x)
        _ogranicz(karta, wierszy, kolumn, stan)
        karty.append(karta)
    # Bez tabel cały tekst, a przy tabelach to, co stoi poza nimi (np. numer konta i okres nad wyciągiem).
    reszta = drzewo.text_content() if not karty else "" if drzewo.tag == "table" else _bez_tabel(drzewo)
    linie = [t.strip() for t in reszta.splitlines() if t.strip()]
    if linie or not karty:
        karta = _Karta("Poza tabelami" if karty else plik.stem, [[t] for t in linie])
        _ogranicz(karta, len(linie), 1 if linie else 0, stan)
        karty.insert(0, karta)
    return karty


# --- Word --------------------------------------------------------------------------------------------------------------


class _Obrazy:
    """Zbiera obrazy napotkane przy czytaniu Worda (ten sam styk, co `obrazy_w_tresci.Zbior`)."""

    def __init__(self) -> None:
        self.obrazki: list[tuple[str, tuple[float, ...]]] = []

    def znak(self, czesc: str, wyciecie: Any = (0, 0, 0, 0), *, gdzie: str = "", margines: bool = False) -> str:
        if not czesc:
            return ""
        self.obrazki.append((czesc, tuple(wyciecie)))
        return f"\ufdd0{len(self.obrazki) - 1}\ufdd1"


def _rozmiary_obrazow(plik: Path) -> dict[str, float]:
    """Część paczki z obrazem -> szerokość w punktach, jaką ma w Wordzie."""
    wynik: dict[str, float] = {}
    with zipfile.ZipFile(plik) as z:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        for nazwa in z.namelist():
            if not re.fullmatch(r"word/(document|header\d*|footer\d*)\.xml", nazwa):
                continue
            rel = f"word/_rels/{posixpath.basename(nazwa)}.rels"
            if rel not in z.namelist():
                continue
            cele = {
                r.get("Id"): posixpath.normpath(posixpath.join("word", r.get("Target", "")))
                for r in etree.fromstring(z.read(rel), parser)
            }
            for rysunek in etree.fromstring(z.read(nazwa), parser).iter("{*}inline", "{*}anchor"):
                wymiar = rysunek.find("{*}extent")
                for blip in rysunek.iter("{*}blip"):
                    rid = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), "")
                    if wymiar is not None and rid in cele:
                        wynik[cele[rid]] = int(wymiar.get("cx", "0")) / 12700
    return wynik


def _obraz(dane: bytes, wyciecie: tuple[float, ...]) -> tuple[io.BytesIO, int, int] | None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(dane)) as img:
            img.load()
            lewo, gora, prawo, dol = (min(max(x, 0.0), 1.0) for x in wyciecie)
            if any((lewo, gora, prawo, dol)) and lewo + prawo < 1 and gora + dol < 1:
                w, h = img.size
                img = img.crop((round(lewo * w), round(gora * h), round((1 - prawo) * w), round((1 - dol) * h)))
            if img.mode not in ("RGB", "RGBA", "L"):
                img = img.convert("RGBA")
            img.thumbnail((2000, 2000))
            b = io.BytesIO()
            img.save(b, "PNG")
            b.seek(0)
            return b, img.width, img.height
    except Exception:  # noqa: BLE001 - np. EMF z Worda, którego Pillow nie rysuje
        return None


def _wyroznione(plik: Path) -> tuple[dict[str, tuple[float, int]], tuple[float, float], list[float]]:
    """(akapity wyróżnione w Wordzie: tekst -> (rozmiar, wyrównanie), rozmiar kartki, marginesy l/g/p/d)."""
    import docx

    strona, brzegi = _A4, [56.0, 56.0, 56.0, 56.0]
    wynik: dict[str, tuple[float, int]] = {}
    try:
        d = docx.Document(str(plik))
        s = d.sections[0]
        if s.page_width and s.page_height:
            strona = (s.page_width.pt, s.page_height.pt)
        boki = (s.left_margin, s.top_margin, s.right_margin, s.bottom_margin)
        brzegi = [min(max(x.pt, 18.0), 120.0) if x is not None else 56.0 for x in boki]
        for p in d.paragraphs:
            tekst = p.text.strip()
            if not tekst:
                continue
            styl = (p.style.name or "") if p.style is not None else ""
            naglowek = styl.startswith(("Heading", "Nagłówek", "Title", "Tytuł"))
            gruby = bool(p.runs) and all(r.bold for r in p.runs if r.text.strip())
            wyrownanie = {1: 1, 2: 2, 3: 4}.get(int(p.alignment), 0) if p.alignment is not None else 0
            if naglowek or gruby or wyrownanie:
                rozmiar = 15.0 if styl.startswith(("Title", "Tytuł", "Heading 1")) else 12.0 if naglowek else 10.0
                wynik[tekst] = (rozmiar if naglowek or gruby else -rozmiar, wyrownanie)
    except Exception as e:  # noqa: BLE001 - sam wygląd; bez niego treść i tak się narysuje
        log.info("wygląd dokumentu: %s", type(e).__name__)
    return wynik, strona, brzegi


def _word(plik: Path, cel: Path, stan: _Stan) -> None:
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, SimpleDocTemplate, Spacer

    from openkamil import tresc_word

    zbior = _Obrazy()
    t = tresc_word.czytaj(plik, obrazy=zbior)
    wyglad, strona, (lewy, gorny, prawy, dolny) = _wyroznione(plik)
    szerokosci = _rozmiary_obrazow(plik)
    miejsce, wysokosc = strona[0] - lewy - prawy, strona[1] - gorny - dolny
    with zipfile.ZipFile(plik) as z:
        czesci = {n: z.read(n) for n, _ in zbior.obrazki if n in z.namelist() and z.getinfo(n).file_size < MAX_PLIK}
        if any(n.startswith(("word/charts/", "word/diagrams/")) for n in z.namelist()):
            stan.nie_ma("wykresów i diagramów z dokumentu")

    def rysunek(nr: int, max_szer: float) -> Any:
        czesc, wyciecie = zbior.obrazki[nr]
        o = _obraz(czesci[czesc], wyciecie) if czesc in czesci else None
        if o is None:
            stan.nie_ma("części obrazów (rzadki format albo za duże)")
            return None
        dane, w, h = o
        szer = min(szerokosci.get(czesc) or w * 0.75, max_szer)
        if szer * h / w > wysokosc - 12:
            szer = (wysokosc - 12) * w / h
        return Image(dane, width=szer, height=szer * h / w)

    def kawalki(tekst: str, styl: Any, max_szer: float) -> list[Any]:
        wynik = []
        for i, x in enumerate(_ZNAK_OBRAZU.split(tekst)):
            if i % 2:
                if obraz := rysunek(int(x), max_szer):
                    wynik.append(obraz)
            elif x.strip():
                wynik.append(_akapit(x.strip("\n"), styl))
        return wynik

    tresc: list[Any] = []
    for blok in t.bloki:
        if isinstance(blok, tresc_word.Tabela):
            if not blok.wiersze:
                continue
            ile = max(map(len, blok.wiersze))
            if not ile:
                continue
            wiersze = [[*w, *[""] * (ile - len(w))] for w in blok.wiersze]
            czyste = [[_ZNAK_OBRAZU.sub("", x) for x in w] for w in wiersze]
            karta = _Karta("", wiersze)
            szer = _szerokosci_z_tekstu(czyste, miejsce)
            tresc.append(Spacer(1, 4))
            for p in _porcje(szer, miejsce):
                tresc += [_tabela(karta, szer[p.start : p.stop], p, 9, kawalki), Spacer(1, 8)]
            continue
        numer = "•" if blok.numer == "-" else blok.numer
        rozmiar, wyrownanie = wyglad.get(_ZNAK_OBRAZU.sub("", blok.tekst).strip(), (-10.0, 0))
        styl = _styl(abs(rozmiar), rozmiar > 0, alignment=wyrownanie, spaceAfter=5, leftIndent=18 if numer else 0)
        tekst = f"{numer} {blok.tekst}".strip() if numer else blok.tekst
        tresc += kawalki(tekst, styl, miejsce)
    for znak, x in t.przypisy:
        tresc += kawalki(f"{znak} {x}", _styl(8), miejsce)
    if not tresc:
        tresc = [Spacer(1, 1)]

    naglowek = " / ".join(" ".join(_ZNAK_OBRAZU.sub("", x).split()) for x in t.naglowki).strip(" /")
    stopka = " / ".join(" ".join(_ZNAK_OBRAZU.sub("", x).split()) for x in t.stopki).strip(" /")
    # Na marginesie mieści się jedna linia. Dłuższy nagłówek albo stopka idą w całości do treści.
    from reportlab.pdfbase.pdfmetrics import stringWidth

    if stringWidth(naglowek, "Kamil", 8) > miejsce:
        tresc.insert(0, _akapit(naglowek, _styl(8, spaceAfter=8)))
        naglowek = ""
    if stringWidth(stopka, "Kamil", 8) > miejsce:
        tresc.append(_akapit(stopka, _styl(8, spaceBefore=8)))
        stopka = ""
    logo = None
    znaki = _ZNAK_OBRAZU.findall(" ".join(t.naglowki))
    if len(znaki) > 1 or _ZNAK_OBRAZU.search(" ".join(t.stopki)):
        stan.nie_ma("części obrazów z nagłówka i stopki")
    if znaki:
        czesc, wyciecie = zbior.obrazki[int(znaki[0])]
        if czesc in czesci and (o := _obraz(czesci[czesc], wyciecie)):
            logo = (ImageReader(o[0]), o[1], o[2], min(szerokosci.get(czesc) or o[1] * 0.75, miejsce))

    def margines(canvas: Any, doc: Any) -> None:
        canvas.setFont("Kamil", 8)
        if naglowek:
            canvas.drawString(lewy, strona[1] - max(14, gorny / 2), naglowek)
        if stopka:
            canvas.drawString(lewy, max(24, dolny / 2), stopka)
        canvas.drawRightString(strona[0] - prawy, max(12, dolny / 2 - 12), str(doc.page))
        if logo:
            obraz, w, h, szer = logo
            wys = min(szer * h / w, max(gorny - 14, 18))
            canvas.drawImage(obraz, strona[0] - prawy - wys * w / h, strona[1] - wys - 6, wys * w / h, wys, mask="auto")

    doc = SimpleDocTemplate(
        str(cel), pagesize=strona, leftMargin=lewy, rightMargin=prawy, topMargin=gorny, bottomMargin=dolny
    )
    _zbuduj(doc, tresc, onFirstPage=margines, onLaterPages=margines)


# --- OpenDocument i zwykły tekst ---------------------------------------------------------------------------------------

_ODF = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
}


def _o(przestrzen: str, nazwa: str) -> str:
    return f"{{{_ODF[przestrzen]}}}{nazwa}"


def _odf_cialo(plik: Path, rodzaj: str) -> Any:
    with zipfile.ZipFile(plik) as z:
        if z.getinfo("content.xml").file_size > MAX_PLIK:
            raise BladPamieci(f"„{plik.name}” jest za duży na prostszy sposób")
        korzen = etree.fromstring(z.read("content.xml"), etree.XMLParser(resolve_entities=False, no_network=True))
    cialo = korzen.find(f"{_o('office', 'body')}/{_o('office', rodzaj)}")
    if cialo is None:
        raise BladPamieci(f"„{plik.name}” nie ma treści, którą umiem odczytać")
    return cialo


def _odf_tekst(el: Any) -> str:
    wynik = [el.text or ""]
    for x in el:
        if x.tag == _o("text", "s"):
            wynik.append(" " * min(int(x.get(_o("text", "c"), "1")), 100))
        elif x.tag == _o("text", "tab"):
            wynik.append("\t")
        elif x.tag == _o("text", "line-break"):
            wynik.append("\n")
        elif x.tag != _o("office", "annotation"):
            wynik.append(_odf_tekst(x))
        wynik.append(x.tail or "")
    return "".join(wynik)


def _odf_akapity(el: Any) -> Iterator[str]:
    """Akapity komórki, także te z list w środku. Komentarze nie są treścią."""
    for x in el:
        if x.tag in (_o("text", "p"), _o("text", "h")):
            yield _odf_tekst(x)
        elif x.tag not in (_o("office", "annotation"), _o("table", "table")):
            yield from _odf_akapity(x)


def _odf_wiersze(tabela: Any, nazwa: str, stan: _Stan) -> list[list[str]]:
    wiersze: list[list[str]] = []
    puste = 0  # puste wiersze czekają: na końcu arkusza bywa ich milion
    wierszy = kolumn = 0  # ile ich jest naprawdę, z tymi ponad limit
    for tr in tabela.iter(_o("table", "table-row")):
        linia: list[str] = []
        k = 0
        for c in tr:
            if c.tag not in (_o("table", "table-cell"), _o("table", "covered-table-cell")):
                continue
            tekst = "\n".join(_odf_akapity(c))
            ile = int(c.get(_o("table", "number-columns-repeated"), "1"))
            linia += [tekst] * max(0, min(ile, MAX_KOLUMN - len(linia)))
            k += ile
            if tekst:
                kolumn = max(kolumn, k)
        ile = int(tr.get(_o("table", "number-rows-repeated"), "1"))
        if not any(linia):
            puste += ile
            continue
        wierszy += puste + ile
        wiersze += [[] for _ in range(min(puste, MAX_WIERSZY - len(wiersze)))]
        wiersze += [list(linia) for _ in range(min(ile, MAX_WIERSZY - len(wiersze)))]
        puste = 0
    karta = _Karta(nazwa, wiersze)
    _ogranicz(karta, wierszy, kolumn, stan)
    return karta.wiersze


def _ods(plik: Path, stan: _Stan) -> list[_Karta]:
    karty = []
    for tabela in _odf_cialo(plik, "spreadsheet").findall(_o("table", "table")):
        nazwa = tabela.get(_o("table", "name"), f"Arkusz {len(karty) + 1}")
        karty.append(_Karta(nazwa, _odf_wiersze(tabela, nazwa, stan)))
    with zipfile.ZipFile(plik) as z:
        if any(n.startswith(("Pictures/", "Object ")) for n in z.namelist()):
            stan.nie_ma("wykresów i obrazów z arkusza")
    return karty


def _odf_bloki(el: Any, punkt: str = "") -> Iterator[tuple[str, Any]]:
    for x in el:
        if x.tag == _o("text", "h"):
            yield "naglowek", _odf_tekst(x)
        elif x.tag == _o("text", "p"):
            yield "tekst", punkt + _odf_tekst(x)
        elif x.tag == _o("table", "table"):
            yield "tabela", x
        elif x.tag in (_o("text", "list"), _o("text", "list-item")):
            yield from _odf_bloki(x, "• ")
        elif x.tag not in (_o("text", "tracked-changes"), _o("office", "annotation")):
            yield from _odf_bloki(x, punkt)  # sekcje, spisy, ramki z tekstem


def _odt(plik: Path, cel: Path, stan: _Stan) -> None:
    from reportlab.platypus import SimpleDocTemplate, Spacer

    miejsce = _A4[0] - 112
    tresc: list[Any] = []
    for rodzaj, co in _odf_bloki(_odf_cialo(plik, "text")):
        if rodzaj == "tabela":
            nazwa = co.get(_o("table", "name"), "Tabela")
            karta = _Karta("", _odf_wiersze(co, nazwa, stan))
            if karta.wiersze:
                szer = _szerokosci_z_tekstu(karta.wiersze, miejsce)
                for p in _porcje(szer, miejsce):
                    tresc += [_tabela(karta, szer[p.start : p.stop], p, 9), Spacer(1, 8)]
        elif co.strip():
            styl = _styl(12, True, spaceAfter=6) if rodzaj == "naglowek" else _styl(10, spaceAfter=5)
            tresc.append(_akapit(co, styl))
    with zipfile.ZipFile(plik) as z:
        if any(n.startswith("Pictures/") for n in z.namelist()):
            stan.nie_ma("obrazów")
        if any(n.startswith("Object ") for n in z.namelist()):
            stan.nie_ma("wykresów i wstawionych obiektów")
        if "styles.xml" in z.namelist():
            styles = z.read("styles.xml")
            if re.search(
                rb"<style:(header|footer)(-first|-left)?[ >](?:(?!</style:(header|footer)).)*?<text:", styles, re.S
            ):
                stan.nie_ma("nagłówka i stopki")
    doc = SimpleDocTemplate(str(cel), pagesize=_A4, leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=56)
    _zbuduj(doc, tresc or [Spacer(1, 1)], onFirstPage=_numer_strony, onLaterPages=_numer_strony)


def _sam_tekst(plik: Path, cel: Path, stan: _Stan) -> None:
    from reportlab.platypus import SimpleDocTemplate, Spacer

    from openkamil import rodzaje_plikow

    linie = rodzaje_plikow.dekoduj(plik.read_bytes()).splitlines()
    stan.uciete(f"„{plik.stem}”", min(len(linie), MAX_LINII), len(linie), "wierszy tekstu")
    del linie[MAX_LINII:]
    styl = _styl(9.5)
    tresc = [_akapit(x, styl) if x.strip() else Spacer(1, 9) for x in linie]
    doc = SimpleDocTemplate(str(cel), pagesize=_A4, leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=56)
    _zbuduj(doc, tresc or [Spacer(1, 1)], onFirstPage=_numer_strony, onLaterPages=_numer_strony)


# --- prezentacja -------------------------------------------------------------------------------------------------------


def _ksztalty(ksztalty: Any, przesuniecie: tuple[float, float, float, float]) -> Iterator[tuple[Any, tuple]]:
    """(kształt, (x, y, szerokość, wysokość) w punktach od lewego górnego rogu slajdu), także z grup."""
    dx, dy, sx, sy = przesuniecie
    for k in ksztalty:
        if None in (k.left, k.top, k.width, k.height):
            continue
        ramka = (dx + k.left * sx, dy + k.top * sy, k.width * sx, k.height * sy)
        if hasattr(k, "shapes"):  # grupa: dzieci mają własny układ współrzędnych
            od = k._element.find("{*}grpSpPr/{*}xfrm/{*}chOff")  # noqa: SLF001
            ile = k._element.find("{*}grpSpPr/{*}xfrm/{*}chExt")  # noqa: SLF001
            if od is None or ile is None:
                continue
            nsx = ramka[2] / max(int(ile.get("cx")), 1)
            nsy = ramka[3] / max(int(ile.get("cy")), 1)
            yield from _ksztalty(
                k.shapes, (ramka[0] - int(od.get("x")) * nsx, ramka[1] - int(od.get("y")) * nsy, nsx, nsy)
            )
        else:
            yield k, ramka


def _tlo(slajd: Any) -> str:
    for czesc in (slajd, slajd.slide_layout, slajd.slide_layout.slide_master):
        if (bg := czesc._element.find("{*}cSld/{*}bg")) is not None:  # noqa: SLF001
            kolor = bg.find(".//{*}solidFill/{*}srgbClr")
            if kolor is None:
                kolor = bg.find(".//{*}srgbClr")
            return f"#{kolor.get('val')}" if kolor is not None else "#FFFFFF"
    return "#FFFFFF"


def _jasnosc(kolor: str) -> float:
    r, g, b = (int(kolor[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def _rgb(format_: Any) -> str | None:
    try:
        return f"#{format_.rgb}" if format_.type == 1 else None  # 1: kolor zapisany wprost
    except (AttributeError, TypeError):
        return None


def _wypelnienie(k: Any) -> str | None:
    try:
        return _rgb(k.fill.fore_color) if k.fill.type == 1 else None
    except (AttributeError, TypeError, NotImplementedError):
        return None


def _tekst_slajdu(plotno: Any, k: Any, ramka: tuple, wys: float, podloze: str) -> bool:
    """Czy tekst zmieścił się na slajdzie."""
    from reportlab.lib import colors

    x, y, szer, wysokosc = ramka
    rodzaj = int(k.placeholder_format.type or 0) if k.is_placeholder else 0
    tytul = rodzaj in (1, 3, 5)  # tytuł, tytuł na środku, tytuł pionowy
    lista = rodzaj in (2, 7)  # treść
    domyslny = 32.0 if tytul else 18.0
    domyslny_kolor = "#FFFFFF" if _jasnosc(podloze) < 0.4 else "#111111"
    opisy = []
    for p in k.text_frame.paragraphs:
        tekst = p.text  # razem z łamaniem wiersza (Shift+Enter)
        pierwszy = p.runs[0].font if p.runs else p.font
        rozmiar = (pierwszy.size or p.font.size).pt if (pierwszy.size or p.font.size) else domyslny
        kolor = _rgb(pierwszy.color) if pierwszy.color is not None else None
        if kolor is None or abs(_jasnosc(kolor) - _jasnosc(podloze)) < 0.15:
            kolor = domyslny_kolor
        punkt = "• " if lista and tekst.strip() else ""
        wyrownanie = {2: 1, 3: 2, 4: 4}.get(int(p.alignment), 0) if p.alignment is not None else 0
        opisy.append((punkt + tekst.replace("\x0b", "\n"), rozmiar, bool(pierwszy.bold), kolor, wyrownanie, p.level))
    if not any(o[0].strip() for o in opisy):
        return True
    wewnatrz = max(szer - 14, 20)
    for skala in (1.0, 0.85, 0.7, 0.55, 0.45, 0.35):
        akapity = []
        for tekst, rozmiar, gruby, kolor, wyrownanie, poziom in opisy:
            styl = _styl(
                rozmiar * skala,
                gruby,
                textColor=colors.HexColor(kolor),
                alignment=wyrownanie,
                leftIndent=poziom * 18 * skala,
            )
            a = _akapit(tekst or " ", styl)
            akapity.append((a, a.wrap(wewnatrz, 10_000)[1]))
        razem = sum(h for _, h in akapity)
        if razem <= wysokosc - 7:
            break
    kotwica = k.text_frame.vertical_anchor
    wolne = max(wysokosc - 7 - razem, 0)
    gora = y + 3.6 + (wolne / 2 if kotwica == 3 else wolne if kotwica == 4 else 0)
    for a, h in akapity:
        a.drawOn(plotno, x + 7, wys - gora - h)
        gora += h
    return gora <= wys + 1


def _prezentacja(plik: Path, cel: Path, stan: _Stan) -> None:
    from pptx import Presentation
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    from openkamil import wykresy
    from openkamil.podglad_plikow import _dane_wykresu

    prez = Presentation(str(plik))
    szer, wys = prez.slide_width / 12700, prez.slide_height / 12700
    if not len(prez.slides):
        raise BladPamieci(f"„{plik.name}” nie ma żadnego slajdu")
    plotno = canvas.Canvas(str(cel), pagesize=(szer, wys))
    for slajd in prez.slides:
        if slajd._element.get("show") == "0":  # noqa: SLF001 - ukryty slajd nie idzie do PDF-a, tak jak z PowerPointa
            continue
        tlo = _tlo(slajd)
        plotno.setFillColor(colors.HexColor(tlo))
        plotno.rect(0, 0, szer, wys, stroke=0, fill=1)
        jednostka = (0.0, 0.0, 1 / 12700, 1 / 12700)
        wzorce = [
            (k, r)
            for zrodlo in (slajd.slide_layout.slide_master, slajd.slide_layout)
            for k, r in _ksztalty(zrodlo.shapes, jednostka)
            if not k.is_placeholder
        ]
        for k, ramka in [*wzorce, *_ksztalty(slajd.shapes, jednostka)]:
            x, y, w, h = ramka
            dol = wys - y - h
            try:
                if hasattr(k, "image"):
                    o = _obraz(k.image.blob, (k.crop_left, k.crop_top, k.crop_right, k.crop_bottom))
                    if o is None:
                        stan.nie_ma("części obrazów (rzadki format)")
                    else:
                        plotno.drawImage(ImageReader(o[0]), x, dol, w, h, mask="auto")
                    continue
                if getattr(k, "has_chart", False):
                    if len(k.chart.plots) > 1:
                        stan.nie_ma("części serii z wykresów łączonych")
                    b = io.BytesIO()
                    wymiar = (max(2.5, w / 72), max(2.0, h / 72))
                    wykresy.png(_dane_wykresu(k.chart), b, tytul="", wymiar=wymiar)
                    b.seek(0)
                    plotno.drawImage(ImageReader(b), x, dol, w, h, preserveAspectRatio=True, mask="auto")
                    continue
                if getattr(k, "has_table", False):
                    kolumny = [c.width / 12700 for c in k.table.columns]
                    karta = _Karta("", [[c.text for c in r.cells] for r in k.table.rows])
                    # Białe pola: na ciemnym slajdzie czarny tekst tabeli byłby niewidoczny.
                    karta.tla = {(r, c): "#FFFFFF" for r in range(len(karta.wiersze)) for c in range(len(kolumny))}
                    t = _tabela(karta, kolumny, range(len(kolumny)), 12)
                    szeroka, wysoka = t.wrapOn(plotno, w, h)
                    t.drawOn(plotno, x, wys - y - wysoka)
                    if y + wysoka > wys + 1 or x + szeroka > szer + 1:
                        stan.nie_ma("części dużych tabel, które wystają poza slajd")
                    continue
                if k._element.tag.endswith("}graphicFrame"):  # noqa: SLF001
                    stan.nie_ma("diagramów i wstawionych obiektów ze slajdów")
                    continue
                wypelnienie = _wypelnienie(k)
                if wypelnienie:
                    plotno.setFillColor(colors.HexColor(wypelnienie))
                    plotno.rect(x, dol, w, h, stroke=0, fill=1)
                if k.has_text_frame and not _tekst_slajdu(plotno, k, ramka, wys, wypelnienie or tlo):
                    stan.nie_ma("końca bardzo długiego tekstu ze slajdów")
            except Exception as e:  # noqa: BLE001 - jeden nietypowy kształt nie psuje całej prezentacji
                log.info("slajd: %s", e)
                stan.nie_ma("części elementów ze slajdów")
        plotno.showPage()
    plotno.save()
