"""Formularze PDF: odczyt i wypełnianie pól oraz dopisywanie tekstu na gotowej stronie.

Dwa rodzaje druków, jedna droga dla Kamila:
- PDF z polami: wartość trafia do pola i dostaje własny wygląd, więc widać ją w każdym programie, a polskie litery nie
  giną (czcionki w obcych formularzach zwykle ich nie mają). Człowiek może ją potem poprawić.
- PDF bez pól (wydruk, skan): tekst staje na kropkach, na linii, w kratce albo w podanym miejscu strony.

Treści, która już jest na stronie, nie zmieniamy. Podpisany plik i podpis zostają dla człowieka.
"""

from __future__ import annotations

import ctypes
import io
import itertools
import math
import os
import re
import tempfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import oznaczenia_pdf, podglad_plikow, rodzaje_plikow
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import PUSTE, Wzorzec, podobne, skrot

# Bity /Ff ze specyfikacji PDF.
_ZABLOKOWANE, _WIELE_LINII, _HASLO = 1 << 0, 1 << 12, 1 << 13
_RADIO, _PRZYCISK, _EDYCJA, _WIELE_WARTOSCI, _KRATKI = 1 << 15, 1 << 16, 1 << 18, 1 << 21, 1 << 24
_MIN_CZCIONKA = 6.0
_TAK = {"tak", "true", "1", "x", "yes", "on", "zaznacz", "zaznaczone"}
_NIE = {"", "nie", "false", "0", "no", "off", "odznacz", "puste"}
_KRATKA_ZNAK = "☐□❏❑▢◻⬜○◯"
_WYKROPKOWANE = re.compile(r"[.…](?:\s?[.…]){3,}|…{2,}|_(?:\s?_){3,}")
GDZIE = ("obok", "pod", "nad", "kratka")


# --- pola --------------------------------------------------------------------------------------------------------------


@dataclass
class Pole:
    nazwa: str
    obiekt: Any
    rodzaj: str  # tekst, zaznaczenie, wybor, lista, podpis
    flagi: int
    miejsca: list[tuple[int, Any]] = field(default_factory=list)  # (numer strony od 0, widget)
    opis: str = ""
    pelna: str = ""

    def cecha(self, klucz: str, widget: Any = None) -> Any:
        return _dziedziczone(widget if widget is not None else self.obiekt, klucz)

    @property
    def liczone(self) -> bool:
        aa = self.cecha("/AA")
        return aa is not None and "/C" in aa.get_object()

    @property
    def strona(self) -> int:
        return self.miejsca[0][0] + 1


def _dziedziczone(o: Any, klucz: str) -> Any:
    for _ in range(32):
        if klucz in o:
            return o[klucz].get_object()
        if "/Parent" not in o:
            return None
        o = o["/Parent"].get_object()
    return None


def _klucz(o: Any) -> Any:
    ref = getattr(o, "indirect_reference", None)
    return ref.idnum if ref is not None else id(o)


def _widgety(dok: Any) -> Iterator[tuple[int, Any]]:
    for nr, strona in enumerate(dok.pages):
        for a in strona.get("/Annots", None) or []:
            w = a.get_object()
            if w is not None and hasattr(w, "get") and w.get("/Subtype") == "/Widget":
                yield nr, w


def _pola(dok: Any) -> list[Pole]:
    """Pola w kolejności ze stron. Idziemy od tego, co widać na kartce, a nie od spisu pól: spis bywa niepełny."""
    pola: dict[Any, Pole] = {}
    for nr, w in _widgety(dok):
        o = w
        while "/T" not in o and "/Parent" in o:
            o = o["/Parent"].get_object()
        k = _klucz(o)
        if k not in pola:
            czesci, x = [], o
            for _ in range(32):
                if "/T" in x:
                    czesci.append(str(x["/T"]))
                if "/Parent" not in x:
                    break
                x = x["/Parent"].get_object()
            flagi = int(_dziedziczone(o, "/Ff") or 0)
            typ = _dziedziczone(o, "/FT") or _dziedziczone(w, "/FT")
            if typ == "/Btn":
                rodzaj = "" if flagi & _PRZYCISK else "wybor" if flagi & _RADIO else "zaznaczenie"
            else:
                rodzaj = {"/Tx": "tekst", "/Ch": "lista", "/Sig": "podpis"}.get(typ, "")
            if not rodzaj:
                continue
            pola[k] = Pole(".".join(reversed(czesci)) or f"pole {len(pola) + 1}", o, rodzaj, flagi)
        pola[k].miejsca.append((nr, w))
    wynik = list(pola.values())
    konce = Counter(p.nazwa.rpartition(".")[2] for p in wynik)
    for p in wynik:  # „formularz[0].strona1[0].adres[0]”: ostatni człon wystarcza, gdy jest jeden taki
        if konce[krotka := p.nazwa.rpartition(".")[2]] == 1 and krotka:
            p.pelna, p.nazwa = p.nazwa, krotka
    return wynik


def _wlaczone_stany(p: Pole) -> list[tuple[str, Any]]:
    """(nazwa stanu „zaznaczone”, widget) dla każdej kratki pola."""
    wynik = []
    for _, w in p.miejsca:
        n = (w.get("/AP") or {}).get("/N") if "/AP" in w else None
        n = n.get_object() if n is not None else {}
        stany = [str(s)[1:] for s in n if s != "/Off"] if not hasattr(n, "get_data") else []
        wynik.append((stany[0] if stany else "", w))
    return wynik


def _opcje(p: Pole) -> list[tuple[str, str]]:
    """(wartość w pliku, tekst dla człowieka)."""
    opt = [o.get_object() for o in (p.cecha("/Opt") or [])]
    if p.rodzaj == "lista":
        return [(str(o[0]), str(o[1])) if isinstance(o, list) and len(o) > 1 else (str(o), str(o)) for o in opt]
    stany = _wlaczone_stany(p)
    wynik = []
    for i, (stan, w) in enumerate(stany):
        tekst = str(opt[i]) if len(opt) == len(stany) and not isinstance(opt[i], list) else str(w.get("/TU") or "")
        if stan and stan not in [s for s, _ in wynik]:
            wynik.append((stan, tekst or stan))
    return wynik


def _wartosc(p: Pole) -> str:
    v = p.cecha("/V")
    if v is None:
        return ""
    if p.rodzaj in ("zaznaczenie", "wybor"):
        return "" if v == "/Off" else str(v)[1:] if str(v).startswith("/") else str(v)
    if hasattr(v, "get_data"):
        return v.get_data().decode("utf-8", "replace")
    teksty = dict(_opcje(p)) if p.rodzaj == "lista" else {}
    if isinstance(v, list):
        return "; ".join(teksty.get(str(x), str(x)) for x in v)
    return teksty.get(str(v), str(v))


def _prostokat(w: Any) -> tuple[float, float, float, float]:
    a, b, c, d = (float(x.get_object()) for x in w["/Rect"])
    return min(a, c), min(b, d), max(a, c), max(b, d)


def _koniec(t: str, ile: int = 70) -> str:
    return t if len(t) <= ile else "…" + t[-ile:].partition(" ")[2]


def _podpisz_miejscami(plik: Path, pola: list[Pole]) -> None:
    """Opis pola: podpowiedź autora albo tekst, który stoi przy polu. Nazwy w plikach bywają w stylu „Text12”."""
    import pypdfium2 as pdfium

    strony: dict[int, list[tuple[float, float, float, float]]] = {}
    for p in pola:
        for nr, w in p.miejsca:
            strony.setdefault(nr, []).append(_prostokat(w))
    with podglad_plikow._PDFIUM:
        try:
            dok = pdfium.PdfDocument(plik)
        except pdfium.PdfiumError:
            return
        try:
            teksty: dict[int, Any] = {}

            def tekst(nr: int, x0: float, y0: float, x1: float, y1: float) -> list[str]:
                if x1 - x0 < 2:
                    return []
                if nr not in teksty:
                    teksty[nr] = dok[nr].get_textpage()
                t = teksty[nr].get_text_bounded(x0, y0, x1, y1)
                return [skrot(PUSTE.sub(" ", x), 200) for x in t.splitlines() if re.search(r"\w", x)]

            def przy(nr: int, w: Any, w_prawo: bool) -> str:
                x0, y0, x1, y1 = _prostokat(w)
                rzad = [r for r in strony[nr] if r[1] < y1 and r[3] > y0]
                lewo = max([r[2] for r in rzad if r[2] <= x0 + 1] + [x0 - 260])
                prawo = min([r[0] for r in rzad if r[0] >= x1 - 1] + [x1 + 260])
                srodek = (y0 + y1) / 2
                pas = min((y1 - y0) / 2, 9)
                boki = [
                    [_koniec(x) for x in tekst(nr, lewo, srodek - pas, x0, srodek + pas)[-1:]],
                    [x[:70] for x in tekst(nr, x1, srodek - pas, prawo, srodek + pas)[:1]],
                ]
                for t in (boki[1], boki[0]) if w_prawo else (boki[0],):
                    if t:
                        return t[0]
                nad = tekst(nr, x0 - 2, y1, x1 + 2, y1 + 16)
                dluzsze = [x for x in nad if len(re.findall(r"\w", x)) > 2] or nad
                return dluzsze[-1][:70] if dluzsze else boki[1][0] if boki[1] else ""

            for p in pola:
                p.opis = skrot(str(p.cecha("/TU") or ""), 90)
                if p.rodzaj == "wybor":
                    for _, w in p.miejsca:
                        w.opis_kamila = str(w.get("/TU") or "") or przy(_, w, True)
                elif not p.opis:
                    p.opis = przy(*p.miejsca[0], p.rodzaj == "zaznaczenie")
        except pdfium.PdfiumError:
            return
        finally:
            dok.close()


def _nazwy_wyboru(p: Pole) -> list[tuple[str, str]]:
    """Opcje wyboru z tekstem, który człowiek widzi obok kółka."""
    opisy = {s: getattr(w, "opis_kamila", "") for s, w in _wlaczone_stany(p) if s}
    return [(s, opisy.get(s) or t) for s, t in _opcje(p)]


def _format(p: Pole) -> str:
    """Format, którego pilnuje druk, np. dd.mm.yyyy: skrypt w pliku, którego sami nie uruchamiamy."""
    aa = p.cecha("/AA")
    skrypt = aa.get_object().get("/F") if aa is not None else None
    js = str((skrypt.get_object().get("/JS") if skrypt is not None else "") or "")
    m = re.search(r"AF(?:Date|Time)_\w+\(\s*[\"']([^\"']{2,30})[\"']", js)
    return m[1] if m else ""


def _linia_pola(p: Pole) -> str:
    v = _wartosc(p)
    dodatki = []
    if p.rodzaj == "tekst":
        rodzaj = "tekst"
        if (n := p.cecha("/MaxLen")) is not None:
            dodatki.append(f"do {int(n)} znaków")
        if f := _format(p):
            dodatki.append(f"format {f}")
        if p.flagi & _WIELE_LINII:
            dodatki.append("kilka linii")
        wartosc = f"„{v}”" if v else "puste"
    elif p.rodzaj == "zaznaczenie":
        opcje = [s for s, _ in _opcje(p)]
        rodzaj, wartosc = "kratka: tak albo nie", "zaznaczona" if v else "niezaznaczona"
        if len(opcje) > 1:
            rodzaj = "jedna z kratek: " + ", ".join(f"„{t}”" for _, t in _nazwy_wyboru(p))
            wartosc = f"„{v}”" if v else "nic nie wybrano"
    elif p.rodzaj == "podpis":
        rodzaj, wartosc = "podpis elektroniczny, dla człowieka", "podpisane" if p.cecha("/V") is not None else "puste"
    else:
        nazwy = _nazwy_wyboru(p) if p.rodzaj == "wybor" else _opcje(p)
        teksty = [f"„{t}”" + (f" (wartosc {s})" if t != s and p.rodzaj == "wybor" else "") for s, t in nazwy]
        reszta = f" i {len(teksty) - 40} innych" if len(teksty) > 40 else ""
        rodzaj = "do wyboru: " + ", ".join(teksty[:40]) + reszta
        if p.flagi & _EDYCJA and p.rodzaj == "lista":
            dodatki.append("albo własny tekst")
        wartosc = f"„{dict(nazwy).get(v, v)}”" if v else "nic nie wybrano"
    if p.liczone:
        dodatki.append("liczone z innych pól: policz i podaj sam")
    elif p.flagi & _ZABLOKOWANE:
        dodatki.append("zablokowane przez autora")
    opis = f", przy „{p.opis}”" if p.opis and p.opis != p.nazwa else ""
    return f"- „{p.nazwa}”{opis} ({'; '.join([rodzaj, *dodatki])}; strona {p.strona}): {wartosc}"


def _formularz_xfa(dok: Any) -> bool:
    af = dok.root_object.get("/AcroForm") if hasattr(dok, "root_object") else dok._root_object.get("/AcroForm")
    return af is not None and "/XFA" in af.get_object()


_XFA = (
    "to formularz, który działa tylko w programie Adobe Reader (treść strony i pola tworzy sam program). Poproś o zwykły "
    "PDF, Worda albo wersję na stronie internetowej urzędu. Gdy człowiek ma tylko ten plik, niech otworzy go w Adobe "
    "Reader i zapisze przez Drukuj, Zapisz jako PDF: taki plik wypełnisz"
)


def opis_pol(plik: Path, dok: Any) -> str:
    """Pola formularza z wartościami, do treści PDF. Tekst strony ich nie zawiera, więc bez tego wypełniony przez
    człowieka druk wyglądałby na pusty."""
    pola = _pola(dok)
    if not pola:
        return f"UWAGA: {_XFA}.\n" if _formularz_xfa(dok) else ""
    _podpisz_miejscami(plik, pola)
    return (
        f"Formularz PDF, pól: {len(pola)} (wypełnisz je przez plik_zmien: pole i wartosc):\n"
        + "\n".join(map(_linia_pola, pola))
        + "\n\nTreść stron:\n"
    )


# --- rysowanie ---------------------------------------------------------------------------------------------------------


def _szerokosc(t: str, rozmiar: float, czcionka: str = "Kamil") -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(t, czcionka, rozmiar)


def _znaki(t: str) -> str:
    """Tekst gotowy do narysowania; znak spoza czcionki dałby puste pudełko na druku."""
    from reportlab.pdfbase import pdfmetrics

    pl._czcionki()
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    jest = pdfmetrics.getFont("Kamil").face.charToGlyph
    if brak := sorted({c for c in t if c != "\n" and ord(c) not in jest}):
        raise BladPamieci(f"tych znaków nie da się wydrukować w PDF: {' '.join(brak[:10])}. Zapisz je inaczej")
    return t


def _zawin(t: str, szer: float, rozmiar: float) -> list[str]:
    from reportlab.lib.utils import simpleSplit

    return [x for linia in t.split("\n") for x in (simpleSplit(linia, "Kamil", rozmiar, szer) or [""])]


def _kolor(liczby: list[float]) -> Any:
    from reportlab.lib import colors

    if len(liczby) == 1:
        return colors.Color(*liczby * 3)
    if len(liczby) == 3:
        return colors.Color(*liczby)
    return colors.CMYKColor(*liczby) if len(liczby) == 4 else None


def _z_da(da: str) -> tuple[float, Any]:
    """(rozmiar czcionki, kolor) z ustawień pola; rozmiar 0: dobierz do pola."""
    m = re.search(r"([\d.]+)\s+Tf", da)
    k = re.search(r"((?:[\d.]+\s+){1,4})(?:g|rg|k)\b", re.sub(r"/\S+\s+[\d.]+\s+Tf", " ", da))
    return float(m[1]) if m else 0.0, _kolor([float(x) for x in k[1].split()]) if k else _kolor([0.0])


class _Nakladka:
    """Jedna kartka na każdy wygląd pola i na każdą stronę z dopisanym tekstem, wspólne czcionki."""

    def __init__(self) -> None:
        from reportlab.pdfgen import canvas

        pl._czcionki()
        self._b = io.BytesIO()
        self.c = canvas.Canvas(self._b, pageCompression=1)
        self.ile = 0

    def kartka(self, szer: float, wys: float) -> Any:
        self.c.setPageSize((max(szer, 1), max(wys, 1)))
        return self.c

    def koniec_kartki(self) -> int:
        self.c.showPage()
        self.ile += 1
        return self.ile - 1

    def strony(self) -> Any:
        from pypdf import PdfReader

        self.c.save()
        return PdfReader(io.BytesIO(self._b.getvalue())).pages


def _rysuj_tekst_pola(c: Any, p: Pole, w: Any, tekst: str, szer: float, wys: float) -> None:
    rozmiar, kolor = _z_da(str(p.cecha("/DA", w) or ""))
    c.setFillColor(kolor)
    margines = 2.0
    pole = max(szer - 2 * margines, 1)
    ile = p.cecha("/MaxLen")
    if p.flagi & _KRATKI and ile:
        krok = szer / int(ile)
        r = min(rozmiar or 12, wys * 0.75, krok * 1.3)
        c.setFont("Kamil", r)
        for i, znak in enumerate(tekst):
            c.drawCentredString((i + 0.5) * krok, (wys - r * 0.72) / 2, znak)
        return
    if p.flagi & _WIELE_LINII:
        r = rozmiar or 10.0
        while len(linie := _zawin(tekst, pole, r)) * r * 1.2 > wys - margines or any(
            _szerokosc(x, r) > pole for x in linie
        ):
            r -= 0.5
            if r < _MIN_CZCIONKA:
                miesci = int(pole / _szerokosc("a", _MIN_CZCIONKA)) * max(int(wys / _MIN_CZCIONKA / 1.2), 1)
                raise BladPamieci(
                    f"tekst nie mieści się w polu „{p.nazwa}”: jest miejsce na około {miesci} znaków, a podajesz "
                    f"{len(tekst)}. Skróć go albo napisz „w załączniku” i zrób załącznik (pdf_dokument)"
                )
        c.setFont("Kamil", r)
        for i, linia in enumerate(linie):
            c.drawString(margines, wys - margines - r * (0.9 + 1.2 * i), linia)
        return
    linia = " ".join(tekst.split("\n"))
    r = min(rozmiar or 12, wys * 0.78)
    if (s := _szerokosc(linia, r)) > pole:
        r *= pole / s
    if r < min(_MIN_CZCIONKA, wys * 0.78):
        raise BladPamieci(
            f"tekst nie mieści się w polu „{p.nazwa}”: jest miejsce na około "
            f"{int(pole / _szerokosc('a', _MIN_CZCIONKA))} znaków, a podajesz {len(linia)}. Skróć go"
        )
    c.setFont("Kamil", r)
    y = (wys - r * 0.72) / 2
    q = int(p.cecha("/Q", w) or 0)
    if q == 1:
        c.drawCentredString(szer / 2, y, linia)
    elif q == 2:
        c.drawRightString(szer - margines, y, linia)
    else:
        c.drawString(margines, y, linia)


# --- tekst na stronie --------------------------------------------------------------------------------------------------


@dataclass
class _Znaki:
    """Strona rozłożona na znaki z miejscem każdego z nich oraz linie i ramki narysowane na stronie."""

    tekst: str = ""
    boki: list[tuple[float, float, float, float]] = field(default_factory=list)  # lewo, dół, prawo, góra
    baza: list[float] = field(default_factory=list)
    rozmiar: list[float] = field(default_factory=list)
    poziome: list[tuple[float, float, float]] = field(default_factory=list)  # od, do, wysokość
    pionowe: list[tuple[float, float, float]] = field(default_factory=list)  # miejsce, dół, góra
    ramki: list[tuple[float, float, float, float]] = field(default_factory=list)
    obszar: tuple[float, float, float, float] = (0, 0, 595, 842)
    uzyte: list[tuple[float, float, float]] = field(default_factory=list)  # (od, do, wysokość) zajętych miejsc


def _kreski(z: _Znaki, o: Any) -> None:
    """Linie i ramki z jednego kształtu. Punkty zamiast obrysu: jeden kształt bywa całą tabelą, a obrys linii jest
    grubszy od niej."""
    import pypdfium2.raw as raw

    m = o.get_matrix()
    x, y = ctypes.c_float(), ctypes.c_float()
    czesci: list[list[tuple[float, float]]] = []
    for i in range(raw.FPDFPath_CountSegments(o)):
        s = raw.FPDFPath_GetPathSegment(o, i)
        if not raw.FPDFPathSegment_GetPoint(s, x, y):
            continue
        punkt = (m.a * x.value + m.c * y.value + m.e, m.b * x.value + m.d * y.value + m.f)
        if raw.FPDFPathSegment_GetType(s) == raw.FPDF_SEGMENT_MOVETO or not czesci:
            czesci.append([])
        czesci[-1].append(punkt)
        if raw.FPDFPathSegment_GetClose(s) and len(czesci[-1]) > 1:
            czesci[-1].append(czesci[-1][0])
    for c in czesci:
        for (x0, y0), (x1, y1) in itertools.pairwise(c):
            if abs(y1 - y0) < 1 and abs(x1 - x0) > 15:
                z.poziome.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2))
            elif abs(x1 - x0) < 1 and abs(y1 - y0) > 4:
                z.pionowe.append((x0, min(y0, y1), max(y0, y1)))
        xs, ys = [q[0] for q in c], [q[1] for q in c]
        if len(c) > 3:
            z.ramki.append((min(xs), min(ys), max(xs), max(ys)))


def _rozloz(plik: Path, numery: set[int] | None) -> dict[int, _Znaki]:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    wynik = {}
    with podglad_plikow._PDFIUM:
        dok = pdfium.PdfDocument(plik)
        try:
            for nr in range(len(dok)):
                if numery is not None and nr not in numery:
                    continue
                strona = dok[nr]
                tp = strona.get_textpage()
                z = wynik[nr] = _Znaki(obszar=strona.get_cropbox())
                litery = []
                x, y, m = ctypes.c_double(), ctypes.c_double(), raw.FS_MATRIX()
                for i in range(tp.count_chars()):
                    kod = raw.FPDFText_GetUnicode(tp, i)
                    litery.append(chr(kod) if 31 < kod < 0x110000 and not 0xD800 <= kod < 0xE000 else "\n")
                    z.boki.append(tp.get_charbox(i, loose=True))
                    raw.FPDFText_GetCharOrigin(tp, i, x, y)
                    z.baza.append(y.value)
                    skala = math.hypot(m.c, m.d) if raw.FPDFText_GetMatrix(tp, i, m) else 1
                    z.rozmiar.append(raw.FPDFText_GetFontSize(tp, i) * skala)
                z.tekst = "".join(litery)
                for o in strona.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=1):
                    _kreski(z, o)
        finally:
            dok.close()
    return wynik


@dataclass
class _Miejsce:
    x: float
    y: float
    szer: float
    rozmiar: float
    srodek: bool = False


def _luki(z: _Znaki) -> list[tuple[float, float, float, bool]]:
    """Miejsca do wpisania: wykropkowane i linie. (od, do, wysokość linii, czy kropki)."""
    wynik = []
    for m in _WYKROPKOWANE.finditer(z.tekst):
        od = m.start()
        for i in range(m.start(), m.end() + 1):  # wykropkowanie przez kilka linii to osobne miejsca
            if i == m.end() or abs(z.baza[i] - z.baza[od]) > 2:
                b = [z.boki[j] for j in range(od, i) if z.tekst[j] in ".…_"]
                if len(b) > 1:
                    wynik.append((min(x[0] for x in b), max(x[2] for x in b), z.baza[od], True))
                od = i
    wynik += [(od, do, y, False) for od, do, y in z.poziome]
    return wynik


def _wolne_do(z: _Znaki, x: float, y: float, rozmiar: float) -> float:
    """Dokąd można pisać w prawo: do następnego tekstu, ramki albo marginesu."""
    granice = [z.obszar[2] - 20]
    granice += [
        b[0] - 2
        for t, b in zip(z.tekst, z.boki, strict=True)
        if t.strip() and b[0] >= x and b[1] < y + rozmiar * 0.6 and b[3] > y + 1
    ]
    granice += [k - 2 for k, dol, gora in z.pionowe if k > x and dol < y + rozmiar * 0.5 < gora]
    return min(granice)


def _miejsce(z: _Znaki, od: int, do: int, gdzie: str) -> _Miejsce:
    widoczne = [i for i in range(od, do) if z.tekst[i].strip()]
    pierwszy, ostatni = widoczne[0], widoczne[-1]
    rozmiar = min(max(z.rozmiar[ostatni], 8.0 if gdzie == "obok" else 9.0), 13.0)
    lewo, baza = z.boki[pierwszy][0], z.baza[ostatni]
    prawo = z.boki[ostatni][2]
    if gdzie == "kratka":
        return _kratka(z, pierwszy, ostatni, rozmiar)
    luki = _luki(z)
    if gdzie == "obok":
        # Kropki mogą być w szukanym tekście albo zaraz za nim; pisze się od ich początku.
        w_linii = [k for k in luki if -6 < k[2] - baza < 3 and k[1] > (prawo if not k[3] else lewo)]
        if w_linii:
            a, b, y, kropki = min(w_linii, key=lambda k: max(k[0], lewo))
            miedzy = [
                i
                for i in range(ostatni + 1, len(z.tekst))
                if z.tekst[i].strip()
                and z.tekst[i] not in ".…_:"
                and abs(z.baza[i] - baza) < 3
                and prawo <= z.boki[i][0] < a
            ]
            if not miedzy:
                x = max(a, prawo + 2) if not kropki else a
                return _Miejsce(x + 1, y + (2.0 if kropki else 2.5), b - x - 2, rozmiar)
        x = prawo + rozmiar * 0.35
        return _Miejsce(x, baza, _wolne_do(z, x, baza, rozmiar) - x, rozmiar)
    znak = -1 if gdzie == "pod" else 1
    blisko = [k for k in luki if 3 < znak * (k[2] - baza) < 45 and k[0] < prawo + 5 and k[1] > lewo - 5]
    if blisko:
        a, b, y, kropki = min(blisko, key=lambda k: abs(k[2] - baza))
        # Linia tuż pod nagłówkiem to ramka tabeli: pisze się pod nią, a nie na niej.
        if not (gdzie == "pod" and not kropki and abs(y - baza) < rozmiar * 1.1):
            return _Miejsce(a + 1, y + 2.0, b - a - 2, rozmiar)
        baza = y
        return _Miejsce(lewo, baza - rozmiar * 1.15, _wolne_do(z, lewo, baza - rozmiar * 1.15, rozmiar) - lewo, rozmiar)
    y = baza + znak * rozmiar * 1.35
    return _Miejsce(lewo, y, _wolne_do(z, lewo, y, rozmiar) - lewo, rozmiar)


def _kratka(z: _Znaki, pierwszy: int, ostatni: int, rozmiar: float) -> _Miejsce:
    lewo, prawo, baza = z.boki[pierwszy][0], z.boki[ostatni][2], z.baza[pierwszy]
    kratki = [z.boki[i] for i, t in enumerate(z.tekst) if t in _KRATKA_ZNAK and abs(z.baza[i] - baza) < rozmiar]
    kratki += [
        k for k in z.ramki if 5 <= k[2] - k[0] <= 26 and 5 <= k[3] - k[1] <= 26 and k[1] - rozmiar < baza < k[3] + 2
    ]
    if not kratki:
        raise BladPamieci(
            "przy tym tekście nie widać kratki. Obejrzyj stronę (plik_podglad) i podaj strona, x i y miejsca"
        )

    def odleglosc(k: tuple[float, float, float, float]) -> float:
        if k[2] <= lewo + 3:
            return lewo - k[2]
        return max(k[0] - prawo, 0) + 1  # kratka zwykle stoi przed tekstem

    k = min(kratki, key=odleglosc)
    bok = min(k[2] - k[0], k[3] - k[1])
    r = min(max(bok * 1.05, 7), 20)
    return _Miejsce((k[0] + k[2]) / 2, (k[1] + k[3]) / 2 - r * 0.36, bok * 3, r, srodek=True)


class _Dokument:
    def __init__(self, plik: Path):
        from pypdf import PdfReader, PdfWriter
        from pypdf.constants import UserAccessPermissions as U
        from pypdf.errors import PyPdfError

        self.plik = plik
        self.uwagi: list[str] = []
        try:
            r = PdfReader(plik)
            if r.is_encrypted:
                if not r.decrypt(""):
                    raise BladPamieci(rodzaje_plikow.HASLO_PDF.format(nazwa=plik.name))
                wolno = r.user_access_permissions
                if wolno is not None and not wolno & (U.MODIFY | U.FILL_FORM_FIELDS | U.ADD_OR_MODIFY):
                    raise BladPamieci(
                        f"autor zablokował zmiany w „{plik.name}”. Poproś o wersję bez blokady albo o plik Word"
                    )
                self.uwagi.append("Plik miał blokadę zmian, w nowym jej nie ma")
            self.w = PdfWriter(clone_from=r)
            self.pola = _pola(self.w)
        except BladPamieci:
            raise
        except (PyPdfError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise BladPamieci(f"„{plik.name}” nie da się otworzyć: jest uszkodzony. Poproś o niego jeszcze raz") from e
        if any(p.rodzaj == "podpis" and p.cecha("/V") is not None for p in self.pola):
            raise BladPamieci(
                f"„{plik.name}” jest podpisany elektronicznie, a każda zmiana unieważnia podpis. Poproś o wersję sprzed "
                "podpisu albo zrób osobny dokument, np. aneks (docx_dokument albo pdf_dokument)"
            )
        if not self.pola and _formularz_xfa(self.w):
            raise BladPamieci(f"„{plik.name}”: {_XFA}")
        self._opisane = False
        self.nakladka = _Nakladka()
        self.wyglady: list[tuple[int, Any, float, float, int]] = []  # (kartka, widget, szerokość, wysokość, obrót)
        self.napisy: dict[int, list[tuple[_Miejsce, list[str], bool]]] = {}
        self.strony: dict[int, _Znaki] = {}
        self.wszystkie = False
        self.zmienione: set[int] = set()
        self.wypelniany = False  # czy cokolwiek wpisano; same zaznaczenia nie ruszają pól ani pytań o puste miejsca

    # --- pola

    def _pole(self, nazwa: str) -> Pole:
        if not self.pola:
            raise BladPamieci(
                "ten PDF nie ma pól do wypełnienia: dopisz tekst na stronie, czyli po (tekst przy wolnym miejscu) i wstaw"
            )
        cel = " ".join(nazwa.split()).casefold()
        proby = [
            [p for p in self.pola if nazwa in (p.nazwa, p.pelna)],
            [p for p in self.pola if " ".join(p.nazwa.split()).casefold() == cel],
            [p for p in self.pola if p.nazwa.rpartition(".")[2].casefold() == cel],
        ]
        for p in proby:
            if len(p) == 1:
                return p[0]
        if not self._opisane:
            _podpisz_miejscami(self.plik, self.pola)
            self._opisane = True
        po_opisie = [p for p in self.pola if p.opis and p.opis.strip(" :*").casefold() == cel.strip(" :*")]
        if len(po_opisie) == 1:
            return po_opisie[0]
        kilka = next((p for p in [*proby, po_opisie] if p), None)
        if kilka:
            raise BladPamieci(
                f"„{nazwa}” pasuje do kilku pól: {', '.join(f'„{p.nazwa}”' for p in kilka[:6])}. Podaj pełną nazwę"
            )
        raise BladPamieci(
            f"nie ma pola „{skrot(nazwa)}”.{podobne(nazwa, [x for p in self.pola for x in (p.nazwa, p.opis) if x])}"
        )

    def wypelnij(self, nazwa: str, wartosc: Any) -> str:
        from pypdf.generic import ArrayObject, NameObject, TextStringObject

        p = self._pole(nazwa)
        if p.rodzaj == "podpis":
            raise BladPamieci(
                f"„{p.nazwa}” to miejsce na podpis: zostaw je puste i powiedz człowiekowi, gdzie podpisać"
            )
        if p.flagi & _ZABLOKOWANE and not p.liczone:
            raise BladPamieci(f"pole „{p.nazwa}” zablokował autor formularza; pomiń je")
        if isinstance(wartosc, bool):
            tekst = "tak" if wartosc else "nie"
        elif isinstance(wartosc, float) and wartosc.is_integer():
            tekst = str(int(wartosc))
        else:
            tekst = "" if wartosc is None else str(wartosc)
        self.zmienione |= {nr for nr, _ in p.miejsca}
        if p.rodzaj in ("zaznaczenie", "wybor"):
            return self._zaznacz(p, tekst.strip())
        tekst = _znaki(tekst).strip("\n")
        zapis: Any = TextStringObject(tekst)
        if p.rodzaj == "lista" and tekst:
            opcje = _opcje(p)
            podane = [x.strip() for x in tekst.split(";")] if p.flagi & _WIELE_WARTOSCI else [tekst]
            wybrane = [
                next((o for o in opcje if x.casefold() in (o[0].casefold(), o[1].casefold())), None) for x in podane
            ]
            if all(wybrane):
                tekst = "; ".join(o[1] for o in wybrane if o)
                kody = [TextStringObject(o[0]) for o in wybrane if o]
                zapis = ArrayObject(kody) if len(kody) > 1 else kody[0]
            elif not p.flagi & _EDYCJA:
                raise BladPamieci(
                    f"pole „{p.nazwa}” ma listę do wyboru, bez „{skrot(tekst)}”: "
                    + ", ".join(f"„{t}”" for _, t in opcje[:40])
                )
        ile = p.cecha("/MaxLen")
        if p.rodzaj == "tekst" and ile and len(tekst) > int(ile):
            raise BladPamieci(
                f"pole „{p.nazwa}” mieści najwyżej {int(ile)} znaków, a „{skrot(tekst, 40)}” ma {len(tekst)}. Skróć; numery "
                "wpisuj bez odstępów i kresek"
            )
        p.obiekt[NameObject("/V")] = zapis
        for klucz in ("/RV", "/I"):
            if klucz in p.obiekt:
                del p.obiekt[klucz]
        for _, w in p.miejsca:
            self._wyglad(p, w, "*" * len(tekst) if p.flagi & _HASLO else tekst)
        return f"„{p.nazwa}”: „{skrot(tekst, 60)}”" if tekst else f"„{p.nazwa}”: wyczyszczone"

    def _wyglad(self, p: Pole, w: Any, tekst: str) -> None:
        x0, y0, x1, y1 = _prostokat(w)
        szer, wys = x1 - x0, y1 - y0
        mk = w["/MK"].get_object() if "/MK" in w else {}
        obrot = int(mk.get("/R", 0)) % 360
        if obrot in (90, 270):
            szer, wys = wys, szer
        c = self.nakladka.kartka(szer, wys)
        tlo = _kolor([float(x) for x in mk.get("/BG", [])])
        ramka = _kolor([float(x) for x in mk.get("/BC", [])])
        if tlo is not None:
            c.setFillColor(tlo)
            c.rect(0, 0, szer, wys, stroke=0, fill=1)
        if ramka is not None:
            c.setStrokeColor(ramka)
            c.setLineWidth(1)
            c.rect(0.5, 0.5, szer - 1, wys - 1, stroke=1, fill=0)
        _rysuj_tekst_pola(c, p, w, tekst, szer, wys)
        self.wyglady.append((self.nakladka.koniec_kartki(), w, szer, wys, obrot))

    def _zaznacz(self, p: Pole, tekst: str) -> str:
        from pypdf.generic import NameObject

        stany = _wlaczone_stany(p)
        rozne = list(dict.fromkeys(s for s, _ in stany if s))
        maly = tekst.casefold()
        if p.rodzaj == "wybor" or len(rozne) > 1:
            if not self._opisane:
                _podpisz_miejscami(self.plik, self.pola)
                self._opisane = True
            nazwy = _nazwy_wyboru(p)
            stan = next((s for s, _ in nazwy if s.casefold() == maly), None) or next(
                (s for s, t in nazwy if t.casefold().strip(" .:") == maly.strip(" .:")), None
            )
            if stan is None and maly not in _NIE:
                raise BladPamieci(
                    f"pole „{p.nazwa}” ma do wyboru: "
                    + ", ".join(f"„{t}”" + (f" (wartosc {s})" if s != t else "") for s, t in nazwy)
                )
            opis = dict(nazwy).get(stan or "", "nic")
        elif maly in _TAK or (rozne and maly == rozne[0].casefold()):
            stan, opis = rozne[0] if rozne else "Tak", "zaznaczone"
        elif maly in _NIE:
            stan, opis = None, "odznaczone"
        else:
            raise BladPamieci(f"pole „{p.nazwa}” to kratka: wartosc tak albo nie")
        p.obiekt[NameObject("/V")] = NameObject(f"/{stan or 'Off'}")
        for s, w in stany:
            if not s and stan and len(stany) == 1:  # kratka bez wyglądu w pliku: krzyżyk rysujemy sami
                x0, y0, x1, y1 = _prostokat(w)
                r = min(x1 - x0, y1 - y0)
                c = self.nakladka.kartka(x1 - x0, y1 - y0)
                c.setFont("Kamil-B", r * 0.9)
                c.drawCentredString((x1 - x0) / 2, (y1 - y0) / 2 - r * 0.33, "X")
                self.wyglady.append((self.nakladka.koniec_kartki(), w, x1 - x0, y1 - y0, 0))
                s = stan
            w[NameObject("/AS")] = NameObject(f"/{stan}" if stan and s == stan else "/Off")
        return f"„{p.nazwa}”: {opis}"

    # --- tekst na stronie

    def _przygotuj(self, nr: int | None) -> dict[int, _Znaki]:
        ile = len(self.w.pages)
        if nr is not None and not 1 <= nr <= ile:
            raise BladPamieci(f"ten PDF ma strony od 1 do {ile}")
        brak = None if nr is None else {nr - 1} - set(self.strony)
        if (nr is None and not self.wszystkie) or brak:
            for k, z in _rozloz(self.plik, brak).items():
                self.strony.setdefault(k, z)
            self.wszystkie = self.wszystkie or nr is None
        return {k: z for k, z in sorted(self.strony.items()) if nr is None or k == nr - 1}

    def dopisz(self, z: dict) -> str:
        tekst = _znaki(str(z.get("wstaw") or "")).strip("\n")
        gdzie = str(z.get("gdzie") or "obok").strip().lower()
        if gdzie not in GDZIE:
            raise BladPamieci(f"gdzie: {', '.join(GDZIE)}")
        if not tekst.strip():
            if gdzie != "kratka":
                raise BladPamieci("wstaw: tekst do wpisania na stronie")
            tekst = "X"
        if z.get("x") is not None or z.get("y") is not None:
            nr, x, y = self.punkt(z)
            m = _Miejsce(x, y, _wolne_do(self.strony[nr], x, y, 10) - x, 10)
            return self._napisz(nr, m, tekst, f"strona {nr + 1}")
        szukane = str(z.get("po") or "")
        k, s, od, do = self.jedno(self.szukaj(szukane, z.get("strona")), szukane, z.get("ktore"))
        return self._napisz(k, _miejsce(s, od, do, gdzie), tekst, f"strona {k + 1}, przy „{skrot(szukane, 40)}”")

    def punkt(self, z: dict) -> tuple[int, float, float]:
        """(numer strony od 0, x, y) z miejsca podanego w procentach strony od lewej i góry."""
        nr = z.get("strona")
        if nr is None or z.get("x") is None or z.get("y") is None:
            raise BladPamieci(
                "miejsce na stronie to razem: strona, x i y (procent szerokości i wysokości od lewej i góry)"
            )
        if not (0 <= z["x"] <= 100 and 0 <= z["y"] <= 100):
            raise BladPamieci("x i y: procent strony, od 0 do 100")
        a, b, c, d = self._przygotuj(nr)[nr - 1].obszar
        return nr - 1, a + (c - a) * z["x"] / 100, d - (d - b) * z["y"] / 100

    def szukaj(self, szukane: str, nr: int | None) -> list[tuple[int, _Znaki, int, int]]:
        """Wszystkie miejsca tekstu: (numer strony od 0, strona, od, do)."""
        wzor = Wzorzec(szukane)
        strony = self._przygotuj(nr)
        trafienia = [(k, s, od, do) for k, s in strony.items() for od, do in wzor.znajdz(s.tekst)]
        if trafienia:
            return trafienia
        if not any(s.tekst.strip() for s in strony.values()):
            raise BladPamieci(
                "na stronie nie ma tekstu, w którym można szukać (to skan). Obejrzyj ją (plik_podglad) i "
                "podaj miejsce: strona, x i y"
            )
        linie = [x for s in strony.values() for x in s.tekst.splitlines()]
        raise BladPamieci(f"nie ma na stronie tekstu „{skrot(szukane)}”.{podobne(szukane, linie)}")

    @staticmethod
    def jedno(
        trafienia: list[tuple[int, _Znaki, int, int]], szukane: str, ktore: int | None
    ) -> tuple[int, _Znaki, int, int]:
        if ktore is None and len(trafienia) > 1:
            raise BladPamieci(
                f"„{skrot(szukane)}” jest w {len(trafienia)} miejscach: "
                + "; ".join(
                    f"{i}. strona {k + 1}, „{skrot(s.tekst[max(0, od - 30) : do + 30], 70)}”"
                    for i, (k, s, od, do) in enumerate(trafienia[:6], 1)
                )
                + ". Podaj ktore albo dłuższy tekst"
            )
        if ktore is not None and not 1 <= ktore <= len(trafienia):
            raise BladPamieci(f"„{skrot(szukane)}” jest w {len(trafienia)} miejscach; ktore={ktore} nie ma")
        return trafienia[(ktore or 1) - 1]

    def _napisz(self, nr: int, m: _Miejsce, tekst: str, opis: str) -> str:
        linie = tekst.split("\n")
        r = m.rozmiar
        if not m.srodek:
            najszersza = max(_szerokosc(x, r) for x in linie)
            if m.szer <= 0 or r * m.szer / max(najszersza, 0.1) < _MIN_CZCIONKA:
                miesci = max(int(m.szer / _szerokosc("a", _MIN_CZCIONKA)), 0)
                raise BladPamieci(
                    f"„{skrot(tekst, 50)}” nie mieści się w tym miejscu ({opis}): wejdzie około {miesci} znaków w linii. "
                    "Skróć, podziel na linie albo wybierz inne miejsce (gdzie: pod, nad)"
                )
            r = min(r, r * m.szer / max(najszersza, 0.1))
        self.napisy.setdefault(nr, []).append((_Miejsce(m.x, m.y, m.szer, r, m.srodek), linie, m.srodek))
        self.strony[nr].uzyte.append((m.x, m.x + max(_szerokosc(x, r) for x in linie), m.y))
        self.zmienione.add(nr)
        return f"„{skrot(tekst, 50)}” ({opis})"

    # --- zapis

    def zapisz(self, cel: Path) -> None:
        from pypdf.generic import (
            ArrayObject,
            DictionaryObject,
            FloatObject,
            NameObject,
            RectangleObject,
            StreamObject,
        )

        napisane = []
        for nr, napisy in self.napisy.items():
            c = self.nakladka.kartka(100, 100)
            for m, linie, srodek in napisy:
                c.setFont("Kamil-B" if srodek else "Kamil", m.rozmiar)
                for i, linia in enumerate(linie):
                    (c.drawCentredString if srodek else c.drawString)(m.x, m.y - i * m.rozmiar * 1.25, linia)
            napisane.append((nr, self.nakladka.koniec_kartki()))
        kartki = self.nakladka.strony() if self.nakladka.ile else []
        for k, w, szer, wys, obrot in self.wyglady:
            s = StreamObject()
            s.set_data(kartki[k].get_contents().get_data())
            s.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Form"),
                    NameObject("/BBox"): ArrayObject([FloatObject(x) for x in (0, 0, szer, wys)]),
                    NameObject("/Resources"): kartki[k]["/Resources"].clone(self.w),
                }
            )
            if obrot:
                macierz = {90: (0, 1, -1, 0, wys, 0), 180: (-1, 0, 0, -1, szer, wys), 270: (0, -1, 1, 0, 0, szer)}
                s[NameObject("/Matrix")] = ArrayObject([FloatObject(x) for x in macierz.get(obrot, (1, 0, 0, 1, 0, 0))])
            ref = self.w._add_object(s.flate_encode())
            stan = w.get("/AS")
            wyglad = DictionaryObject({NameObject(stan): ref}) if stan and stan != "/Off" else ref
            w[NameObject("/AP")] = DictionaryObject({NameObject("/N"): wyglad})
        for nr, k in napisane:
            strona = self.w.pages[nr]
            nowa = kartki[k]
            nowa[NameObject("/MediaBox")] = RectangleObject([float(x) for x in strona.mediabox])
            strona.merge_page(nowa)
        korzen = self.w.root_object
        if self.pola and self.wypelniany:
            af = korzen["/AcroForm"].get_object() if "/AcroForm" in korzen else DictionaryObject()
            for klucz in ("/XFA", "/NeedAppearances"):  # XFA pokazałby w Adobe Reader stare, puste wartości
                if klucz in af:
                    del af[klucz]
            if "/AcroForm" not in korzen:
                af[NameObject("/Fields")] = ArrayObject([p.obiekt.indirect_reference for p in self.pola])
                korzen[NameObject("/AcroForm")] = self.w._add_object(af)
        if "/Perms" in korzen:  # uprawnienia Adobe dotyczą starej treści; zostawione dałyby ostrzeżenie przy otwarciu
            del korzen["/Perms"]
        uchwyt, tymczasowy = tempfile.mkstemp(dir=cel.parent, prefix=".zmieniany-", suffix=".pdf")
        try:
            with os.fdopen(uchwyt, "wb") as f:
                self.w.write(f)
            os.chmod(tymczasowy, self.plik.stat().st_mode & 0o777)
            os.replace(tymczasowy, cel)
        finally:
            Path(tymczasowy).unlink(missing_ok=True)

    def zostalo(self) -> str:
        """Miejsca, które zostały puste: żeby druk nie poszedł do człowieka z dziurami bez słowa."""
        czesci = []
        puste = [
            p
            for p in self.pola
            if p.rodzaj in ("tekst", "lista", "wybor") and not _wartosc(p) and (not p.flagi & _ZABLOKOWANE or p.liczone)
        ]
        if puste:
            if not self._opisane:
                _podpisz_miejscami(self.plik, self.pola)
            nazwy = [
                f"„{p.nazwa}”" + (f" ({skrot(p.opis, 40)})" if p.opis and p.opis != p.nazwa else "") for p in puste
            ]
            reszta = f" i {len(nazwy) - 15} innych" if len(nazwy) > 15 else ""
            czesci.append(
                f"Puste pola: {', '.join(nazwy[:15])}{reszta}. Wypełnij te, do których masz dane, o resztę zapytaj"
            )
        if any(p.rodzaj == "podpis" for p in self.pola):
            czesci.append("Podpis zostaje dla człowieka")
        luki = []
        for nr, z in self.strony.items():
            for m in _WYKROPKOWANE.finditer(z.tekst):
                b, y = z.boki[m.start()], z.baza[m.start()]
                k = z.boki[m.end() - 1]
                if not any(od < max(k[2], b[2]) and do > b[0] and abs(w - y) < 6 for od, do, w in z.uzyte):
                    przed = z.tekst[max(0, m.start() - 40) : m.start()].rpartition("\n")[2].strip()
                    luki.append(f"„{przed or 'wykropkowane miejsce'}” (strona {nr + 1})")
        if luki:
            reszta = f" i {len(luki) - 10} innych" if len(luki) > 10 else ""
            czesci.append(f"Niewypełnione miejsca na stronach: {', '.join(luki[:10])}{reszta}")
        return ". ".join(czesci)


def _bez_obrotu(plik: Path, zmiany: list[dict]) -> Path | None:
    """Kopia, w której strony obrócone w ustawieniach są obrócone naprawdę: dopisany tekst staje wtedy tak, jak się czyta."""
    from pypdf import PdfReader, PdfWriter

    if not any({"wstaw", "kolor", "komentarz"} & z.keys() or z.get("gdzie") == "kratka" for z in zmiany):
        return None
    r = PdfReader(plik)
    if r.is_encrypted and not r.decrypt(""):
        return None
    if not any(s.rotation % 360 and not s.get("/Annots") for s in r.pages):
        return None
    w = PdfWriter(clone_from=r)
    for s in w.pages:
        if s.rotation % 360 and not s.get("/Annots"):
            s.transfer_rotation_to_content()
    uchwyt, kopia = tempfile.mkstemp(prefix="pdf-", suffix=".pdf")
    with os.fdopen(uchwyt, "wb") as f:
        w.write(f)
    return Path(kopia)


def zmien(plik: Path, cel: Path, zmiany: list[dict]) -> tuple[list[str], list[str], list[int]]:
    """(opisy zmian, uwagi, zmienione strony od 1)."""
    kopia = None
    if not any(z.get("pole") for z in zmiany):
        try:
            kopia = _bez_obrotu(plik, zmiany)
        except Exception:  # uszkodzony plik: czytelny błąd da otwarcie niżej
            kopia = None
    try:
        d = _Dokument(kopia or plik)
        opisy = []
        for i, z in enumerate(zmiany, 1):
            try:
                opisy.append(_jedna(d, z))
            except BladPamieci as e:
                raise BladPamieci(
                    f"zmiana {i}: {e}. Pliku nie zapisałem: popraw ją i podaj wszystkie jeszcze raz"
                ) from e
        d.zapisz(cel)
        uwagi = [*d.uwagi, *([x] if d.wypelniany and (x := d.zostalo()) else [])]
    finally:
        if kopia:
            kopia.unlink(missing_ok=True)
    return opisy, [f"{u.rstrip('.')}." for u in uwagi], sorted(n + 1 for n in d.zmienione)


def _jedna(d: _Dokument, z: dict) -> str:
    pola = {k for k, v in z.items() if v is not None}
    if "pole" in pola:
        if obce := pola - {"pole", "wartosc"}:
            raise BladPamieci(f"pole formularza to pole i wartosc, bez: {', '.join(sorted(obce))}")
        d.wypelniany = True
        return d.wypelnij(str(z["pole"]), z.get("wartosc"))
    if ("wstaw" in pola or z.get("gdzie") == "kratka") and ("po" in pola or {"x", "y"} & pola):
        if obce := pola - {"po", "wstaw", "gdzie", "ktore", "strona", "x", "y"}:
            raise BladPamieci(f"dopisanie na stronie to po i wstaw, bez: {', '.join(sorted(obce))}")
        d.wypelniany = True
        return d.dopisz(z)
    if pola & {"kolor", "komentarz"}:
        if obce := pola - {"znajdz", "kolor", "komentarz", "ktore", "strona", "x", "y"}:
            raise BladPamieci(
                f"zaznaczenie w PDF to znajdz i kolor albo komentarz (na skanie: strona, x, y i komentarz), bez: "
                f"{', '.join(sorted(obce))}"
            )
        return oznaczenia_pdf.oznacz(d, z)
    if "recenzje" in pola:
        return oznaczenia_pdf.recenzje(d, z["recenzje"], z.get("autor"))
    raise BladPamieci(
        "w PDF wypełnisz pole (pole i wartosc), dopiszesz tekst w wolnym miejscu (po i wstaw) albo zaznaczysz i "
        "skomentujesz tekst (znajdz i kolor, znajdz i komentarz). Tekstu, który już jest "
        "na stronie, nie da się podmienić: poproś o plik Word albo Excel, z którego powstał, albo zrób poprawiony dokument "
        "od nowa (docx_dokument albo pdf_dokument)"
    )
