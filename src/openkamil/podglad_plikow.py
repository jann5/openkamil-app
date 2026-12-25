"""Podgląd pliku jako obraz: Kamil ogląda prezentację, PDF, dokument albo wykres tak, jak zobaczy go człowiek.

- PDF rysuje pdfium (pypdfium2), tak samo na każdym systemie.
- Word, Excel i prezentacja najpierw stają się PDF-em (`na_pdf`: LibreOffice, sam macOS albo, na Windowsie, Office i
  biblioteki z paczki), więc Kamil widzi wszystkie
  strony, karty i kolumny, a nie sam początek.
- Prezentację na Macu bez LibreOffice rysuje systemowy podgląd (`qlmanage`, ten sam, co po naciśnięciu spacji w Finderze).
  Pokazuje tylko pierwszą stronę, więc powstają kopie z kolejnymi slajdami na początku, i źle rysuje wykresy (kołowych
  wcale), więc w kopiach zastępuje je obraz narysowany z tych samych danych.

Strony wracają jako jeden obraz: jedna duża albo do sześciu obok siebie z numerami.
"""

from __future__ import annotations

import io
import logging
import re
import subprocess  # noqa: S404 - tylko qlmanage i LibreOffice, stałe argv
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from openkamil import cudze_pliki, obrazy, wykresy
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

ARKUSZE = {".xlsx", ".xlsm", ".xls", ".ods"}
BIURO = ARKUSZE | {".pptx", ".ppt", ".docx", ".doc", ".rtf", ".odt"}
OGLADANE = BIURO | {".pdf"} | obrazy.OBRAZY
NA_ARKUSZU = 6
_TYPY_WYKRESOW = (
    ("COLUMN_STACKED", wykresy.SKUMULOWANE),
    ("COLUMN", wykresy.SLUPKI),
    ("BAR_CLUSTERED", wykresy.POZIOME),
    ("LINE", wykresy.LINIA),
    ("AREA", wykresy.OBSZAR),
    ("PIE", wykresy.KOLO),
    ("DOUGHNUT", wykresy.KOLO),
    ("XY_SCATTER", wykresy.PUNKTY),
)
BOK_DUZY, BOK_MALY = 1600, 980
LIMIT_S = 90
MAX_ROZMIAR = 100 * 1024 * 1024
_PDFIUM = threading.Lock()  # pdfium nie działa w kilku wątkach naraz


class BrakPodgladu(BladPamieci):
    """Na tym komputerze nie ma czym narysować tego pliku."""


@dataclass(frozen=True)
class Podglad:
    dane: bytes
    mime: str
    pokazane: tuple[int, ...]  # numery stron albo slajdów na obrazie
    wszystkich: int | None  # None: system pokazuje tylko pierwszą stronę i nie podaje, ile ich jest
    karty: tuple[tuple[str, int], ...] = ()  # karty arkusza i strona, od której każda się zaczyna
    inny_podzial: bool = False  # strony narysował macOS: treść ta sama, ale u człowieka mogą się łamać gdzie indziej
    urwane: tuple[str, ...] = ()  # karty arkusza pokazane nie do końca
    ciecia: tuple[str, ...] = ()  # ile weszło z ilu (prosty PDF na Windowsie)


@dataclass
class _Rysunek:
    obrazy: list  # Pillow
    numery: list[int]
    wszystkich: int | None
    karty: tuple[tuple[str, int], ...] = ()
    inny_podzial: bool = False
    urwane: tuple[str, ...] = ()
    ciecia: tuple[str, ...] = ()  # ile weszło z ilu (prosty PDF na Windowsie)


def umie(plik: Path) -> bool:
    """Czy ten komputer ma czym narysować plik."""
    roz = plik.suffix.lower()
    return roz == ".pdf" or roz in obrazy.OBRAZY or (roz in BIURO and (sys.platform == "darwin" or ma_czym(roz)))


def wierny(roz: str) -> bool:
    """PDF z takiego pliku ma układ jak w oryginale: LibreOffice albo, na Windowsie, właściwy program Office."""
    if _soffice():
        return True
    if sys.platform != "win32":
        return False
    from openkamil import na_pdf_windows

    return na_pdf_windows.program(roz) is not None


def ma_czym(roz: str) -> bool:
    """Bez podglądu macOS: czy da się tu zrobić strony z pliku. Na Windowsie także prostszym sposobem."""
    if wierny(roz):
        return True
    if sys.platform != "win32":
        return False
    from openkamil import na_pdf_prosty

    return na_pdf_prosty.umie(roz)


def _soffice() -> str | None:
    return cudze_pliki.soffice()


def _uruchom(argv: list[str], limit: int = LIMIT_S) -> None:
    try:
        subprocess.run(argv, capture_output=True, timeout=limit, check=False)  # noqa: S603 - stałe argv
    except (OSError, subprocess.SubprocessError) as e:
        raise BrakPodgladu(f"podgląd się nie udał ({type(e).__name__}); spróbuj jeszcze raz") from None


def _otworz_pdf(plik: Path):  # noqa: ANN202 - PdfDocument
    import pypdfium2 as pdfium

    try:
        return pdfium.PdfDocument(str(plik))
    except pdfium.PdfiumError:
        raise BladPamieci(f"„{plik.name}” się nie otwiera: plik jest uszkodzony albo zabezpieczony hasłem") from None


def strony_pdf(plik: Path) -> tuple[int, float]:
    """(liczba stron, szerokość do wysokości pierwszej strony)"""
    import pypdfium2 as pdfium

    with _PDFIUM:
        pdf = _otworz_pdf(plik)
        try:
            szer, wys = pdf.get_page_size(0)
            return len(pdf), szer / max(wys, 1)
        except (pdfium.PdfiumError, IndexError):
            raise BladPamieci(f"„{plik.name}” nie ma stron, które da się pokazać") from None
        finally:
            pdf.close()


def _z_pdf(plik: Path, strony: list[int] | None, *, arkusz_z_kartami: bool = False) -> _Rysunek:
    with _PDFIUM:
        pdf = _otworz_pdf(plik)
        try:
            pdf.init_forms()  # bez tego pola formularza są niewidoczne, więc wypełniony druk wygląda na pusty
            n = len(pdf)
            karty = _zakladki(pdf) if arkusz_z_kartami else ()
            numery = _numery(strony, n, [nr for _, nr in karty])
            bok = _bok(numery)
            wynik = []
            for i in numery:
                strona = pdf[i - 1]
                szer, wys = strona.get_size()
                wynik.append(strona.render(scale=bok / max(szer, wys, 1)).to_pil().convert("RGB"))
                strona.close()
            return _Rysunek(wynik, numery, n, karty)
        finally:
            pdf.close()


def _zakladki(pdf) -> tuple[tuple[str, int], ...]:  # noqa: ANN001 - PdfDocument
    """Karty arkusza z zakładek PDF-a, który z niego powstał."""
    wynik = []
    for z in pdf.get_toc(max_depth=1):
        cel = z.get_dest()
        nr = cel.get_index() if cel else None
        if nr is not None:
            wynik.append((z.get_title(), nr + 1))
    return tuple(wynik)


def _bok(numery: list[int]) -> int:
    return BOK_DUZY if len(numery) == 1 else BOK_MALY


def _na_bialym(img):  # noqa: ANN001, ANN202 - obraz Pillow; przezroczyste tło bez tego robi się czarne
    from PIL import Image

    if img.mode not in ("RGBA", "LA"):
        return img.convert("RGB")
    tlo = Image.new("RGB", img.size, "white")
    tlo.paste(img, mask=img.getchannel("A"))
    return tlo


def _numery(strony: list[int] | None, n: int, poczatki: list[int] | None = None) -> list[int]:
    """Bez wyboru: pierwsze strony, a gdy plik ma części (`poczatki`), najpierw początek każdej."""
    if n < 1:
        raise BladPamieci("plik nie ma żadnej strony")
    if not strony:
        kolejno = dict.fromkeys([*(poczatki or []), *range(1, min(n, NA_ARKUSZU) + 1)])
        return sorted(list(kolejno)[:NA_ARKUSZU])
    zle = [s for s in strony if not 1 <= s <= n]
    if zle:
        raise BladPamieci(f"nie ma strony {zle[0]}: plik ma {n}")
    return sorted(set(strony))[:NA_ARKUSZU]


def _quicklook(pliki: list[Path], tmp: Path, bok: int):  # noqa: ANN202
    from PIL import Image

    cel = tmp / "ql"
    cel.mkdir()
    _uruchom(["/usr/bin/qlmanage", "-t", "-s", str(bok), "-o", str(cel), *map(str, pliki)], 30)
    wynik = []
    for p in pliki:
        png = cel / f"{p.name}.png"
        if not png.is_file():
            raise BrakPodgladu("systemowy podgląd nie narysował tego pliku: prawdopodobnie jest uszkodzony")
        wynik.append(_na_bialym(Image.open(io.BytesIO(png.read_bytes()))))
    return wynik


def _slajdy_mac(plik: Path, strony: list[int] | None, tmp: Path, bok: int | None = None) -> _Rysunek:
    from pptx import Presentation

    from openkamil.prezentacje import wzorzec_notatek

    prez = Presentation(str(plik))
    wzorzec_notatek(prez)  # bez tego QuickLook wisi na cudzym pliku z notatkami zrobionym przez python-pptx
    lista = prez.slides._sldIdLst  # noqa: SLF001 - python-pptx nie ma zmiany kolejności slajdów
    kolejnosc = list(lista)
    numery = _numery(strony, len(kolejnosc))
    for nr in numery:
        _wykresy_na_obrazy(prez.slides[nr - 1])
    kopie = []
    for nr in numery:
        for el in list(lista):
            lista.remove(el)
        wybrany = kolejnosc[nr - 1]
        for el in (wybrany, *(e for e in kolejnosc if e is not wybrany)):
            lista.append(el)
        kopia = tmp / f"slajd{nr}.pptx"
        prez.save(str(kopia))
        kopie.append(kopia)
    return _Rysunek(_quicklook(kopie, tmp, bok or _bok(numery)), numery, len(kolejnosc))


def _wykresy_na_obrazy(slajd) -> None:  # noqa: ANN001
    for k in list(slajd.shapes):
        if not getattr(k, "has_chart", False):
            continue
        try:
            d = _dane_wykresu(k.chart)
            b = io.BytesIO()
            wykresy.png(d, b, tytul="", wymiar=(max(2.5, k.width / 914400), max(2.0, k.height / 914400)))
        except Exception:  # noqa: BLE001, S112 - nietypowy wykres (radar, bąbelki): zostaje taki, jak rysuje go system
            continue
        b.seek(0)
        slajd.shapes.add_picture(b, k.left, k.top, k.width, k.height)
        k._element.getparent().remove(k._element)  # noqa: SLF001


def _dane_wykresu(wykres) -> wykresy.Dane:  # noqa: ANN001
    from pptx.oxml.ns import qn

    typ = next(t for poczatek, t in _TYPY_WYKRESOW if wykres.chart_type.name.startswith(poczatek))
    p = wykres.plots[0]
    serie = list(p.series)
    if typ == wykresy.PUNKTY:
        kategorie = [f"{float(pt.text):g}" for pt in serie[0]._element.findall(".//" + qn("c:xVal") + "//" + qn("c:v"))]  # noqa: SLF001
    else:
        kategorie = [str(k) for k in p.categories]
    jednostka = re.search(
        r'"\s*([^"]*)"',
        "".join(serie[0]._element.xpath(".//c:val//c:formatCode/text()|.//c:yVal//c:formatCode/text()")),
    )  # noqa: SLF001
    szare = serie[0]._element.xpath(f'./c:dPt[.//a:srgbClr/@val="{wykresy.SZARY}"]/c:idx/@val')  # noqa: SLF001
    wyrozniona = [k for i, k in enumerate(kategorie) if str(i) not in szare] if szare else []
    return wykresy.dane(
        {
            "typ": typ,
            "kategorie": kategorie,
            "serie": [{"nazwa": s.name, "wartosci": list(s.values)} for s in serie],
            "jednostka": jednostka.group(1) if jednostka else "",
            "wyroznij": wyrozniona[0] if len(wyrozniona) == 1 else "",
        }
    )


def _z_biura(plik: Path, strony: list[int] | None, tmp: Path) -> _Rysunek:
    from openkamil import na_pdf

    mac, program = sys.platform == "darwin", _soffice()
    roz = plik.suffix.lower()
    if program is None and not mac and not (sys.platform == "win32" and ma_czym(roz)):
        czym = (
            "potrzebny jest Office albo LibreOffice" if sys.platform == "win32" else "działa na Macu albo z LibreOffice"
        )
        raise BrakPodgladu(
            tu(
                f"na tym komputerze nie ma czym narysować pliku {roz} ({czym}). "
                "Treść sprawdź przez plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś"
            )
        )
    if program is None and mac and roz == ".pptx":
        return _slajdy_mac(plik, strony, tmp)
    try:
        w = na_pdf.zamien([plik], tmp, do_wgladu=True)
    except cudze_pliki.NieOtwarty as e:
        raise BrakPodgladu(
            f"{e} Treść sprawdź przez plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś"
        ) from None
    except BladPamieci as e:
        if mac and roz == ".pptx":
            return _slajdy_mac(plik, strony, tmp)
        if mac and strony in (None, [1]):
            return _Rysunek(_quicklook([plik], tmp, BOK_DUZY), [1], None)
        if sys.platform == "win32":  # tu błąd niesie prawdziwy powód, więc go nie zastępujemy
            raise BrakPodgladu(
                f"{e}. Treść sprawdź przez plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś"
            ) from None
        raise BrakPodgladu(
            f"„{plik.name}” nie dał się narysować: jest uszkodzony, ma hasło albo jest bardzo duży. Treść sprawdź przez "
            "plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś"
        ) from None
    r = _z_pdf(w.pliki[plik], strony, arkusz_z_kartami=roz in ARKUSZE)
    r.inny_podzial, r.urwane, r.ciecia = w.prosty, tuple(w.urwane), tuple(w.ciecia)
    return r


def _narysuj(plik: Path, strony: list[int] | None) -> _Rysunek:
    if plik.suffix.lower() == ".pdf":
        return _z_pdf(plik, strony)
    with tempfile.TemporaryDirectory(prefix="podglad-") as t:
        return _z_biura(plik, strony, Path(t))


def arkusz(obrazy_stron: list, numery: list[int]) -> bytes:
    """Do sześciu stron na jednym obrazie, każda z numerem w rogu."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    from openkamil.pliki import CZCIONKI

    ile = len(obrazy_stron)
    if ile == 1:
        wynik = obrazy_stron[0]
    else:
        pionowe = obrazy_stron[0].height > obrazy_stron[0].width
        kolumn = min(ile, 3 if pionowe else 2)
        szer = (obrazy.MAX_BOK - 12 * (kolumn + 1)) // kolumn
        # Miejsce ma kształt pierwszej strony, a strona ułożona inaczej wchodzi w nie cała: jedna pionowa kartka między
        # poziomymi nie rozciąga obrazu tak, że na pozostałych nie da się nic przeczytać.
        pole = (szer, max(1, obrazy_stron[0].height * szer // obrazy_stron[0].width))
        male = [ImageOps.contain(o, pole) for o in obrazy_stron]
        wys = pole[1]
        rzedow = -(-ile // kolumn)
        wynik = Image.new("RGB", (obrazy.MAX_BOK, 12 + rzedow * (wys + 12)), "#8A93A3")
        rys = ImageDraw.Draw(wynik)
        font = ImageFont.truetype(str(CZCIONKI / "DejaVuSans-Bold.ttf"), 22)
        for i, o in enumerate(male):
            x, y = 12 + (i % kolumn) * (szer + 12), 12 + (i // kolumn) * (wys + 12)
            wynik.paste(o, (x, y))
            rys.rectangle((x, y, x + 46, y + 34), fill="#1B2333")
            rys.text((x + 23, y + 17), str(numery[i]), font=font, fill="white", anchor="mm")
        wynik.thumbnail((obrazy.MAX_BOK, obrazy.MAX_BOK))
    b = io.BytesIO()
    wynik.save(b, "JPEG", quality=88, optimize=True)
    return b.getvalue()


def podglad(plik: Path, strony: list[int] | None = None) -> Podglad:
    roz = plik.suffix.lower()
    if roz not in OGLADANE:
        raise BladPamieci(
            f"plików {roz or 'bez rozszerzenia'} nie pokażę jako obraz (umiem: {', '.join(sorted(OGLADANE))}); treść "
            "przeczytasz przez plik_czytaj, a stronę HTML otworzysz w przeglądarce"
        )
    if plik.stat().st_size > MAX_ROZMIAR:
        raise BladPamieci("plik jest większy niż 100 MB: zrób mniejszą kopię albo podziel go programem w kod_uruchom")
    if roz in obrazy.OBRAZY:
        o = obrazy.przygotuj(plik)
        return Podglad(o.dane, o.mime, (1,), 1)
    try:
        r = _narysuj(plik, strony)
    except BladPamieci:
        raise
    except Exception as e:  # noqa: BLE001 - uszkodzony plik z zewnątrz: różne wyjątki bibliotek
        raise BladPamieci(
            f"„{plik.name}” się nie otwiera ({type(e).__name__}): plik jest prawdopodobnie uszkodzony"
        ) from e
    return Podglad(
        arkusz(r.obrazy, r.numery),
        "image/jpeg",
        tuple(r.numery),
        r.wszystkich,
        r.karty,
        r.inny_podzial,
        r.urwane,
        r.ciecia,
    )


def opis(plik: Path, g: Podglad) -> str:
    """Co widać na obrazie i jak zobaczyć resztę."""
    if g.wszystkich is None:
        if plik.suffix.lower() in ARKUSZE:
            return "na obrazie lewy górny róg arkusza (dalsze kolumny i wiersze przeczytasz przez plik_czytaj)."
        return "na obrazie pierwsza strona (system pokazuje tylko ją; całą treść przeczytasz przez plik_czytaj)."
    if len(g.pokazane) >= g.wszystkich:
        tekst = "na obrazie całość." if g.wszystkich == 1 else f"na obrazie wszystkie strony (1 do {g.wszystkich})."
    else:
        tekst = (
            f"na obrazie {', '.join(map(str, g.pokazane))} z {g.wszystkich}. Pozostałe albo jedną stronę w dużym "
            "powiększeniu pokaże plik_podglad z polem strony."
        )
    if len(g.karty) > 1:
        konce = [nr - 1 for _, nr in g.karty[1:]] + [g.wszystkich]
        spis = [
            f"„{nazwa}” {od if od >= do else f'{od} do {do}'}" for (nazwa, od), do in zip(g.karty, konce, strict=True)
        ]
        tekst += (
            f" Karty i ich strony: {', '.join(spis[:20])}{f' i {len(spis) - 20} dalszych' if len(spis) > 20 else ''}."
        )
    if g.ciecia:
        tekst += f" Na obrazach nie ma wszystkiego ({'; '.join(g.ciecia[:5])}), resztę przeczytasz przez plik_czytaj."
    elif g.urwane:
        tekst += f" {', '.join(g.urwane[:5])}: na obrazach są tylko pierwsze 4096 wierszy, dalsze przeczytasz przez plik_czytaj."
    if g.inny_podzial and g.wszystkich > 1 and plik.suffix.lower() not in ARKUSZE:
        tekst += " U człowieka strony mogą się łamać w innych miejscach, więc nie podawaj mu ich liczby ani numerów."
    return tekst


def dolacz(tekst: str, pliki: list[Path], strony: list[int] | None = None) -> str | tuple[str, bytes, str]:
    """Wynik narzędzia z obrazem gotowych plików: Kamil widzi to, co dostanie człowiek, zanim odpowie. Jeden plik pokazuje
    do sześciu stron (`strony`: te, w których coś się zmieniło), kilka plików: początek każdego. Pliki już powstały, więc
    brak obrazu nie jest błędem."""
    ogladane = [p for p in pliki if umie(p)][:NA_ARKUSZU]
    if not ogladane:
        return tekst
    try:
        if len(ogladane) == 1:
            g = podglad(ogladane[0], strony)
            return f"{tekst} Podgląd {ogladane[0].name}, tylko dla Ciebie: {opis(ogladane[0], g)}", g.dane, g.mime
        return _poczatki(tekst, ogladane)
    except BladPamieci as e:
        return f"{tekst} Obraz podglądu nie powstał: {str(e).rstrip('.')}."
    except Exception:
        log.exception("podgląd gotowego pliku")
        return tekst


def _poczatki(tekst: str, pliki: list[Path]) -> str | tuple[str, bytes, str]:
    from PIL import Image

    obrazki, nazwy, bez = [], [], []
    for p in pliki:
        try:
            obrazki.append(Image.open(io.BytesIO(podglad(p, [1]).dane)).convert("RGB"))
            nazwy.append(p.name)
        except BladPamieci as e:
            bez.append(f"{p.name}: {str(e).rstrip('.')}")
    if bez:
        tekst += " Bez podglądu: " + "; ".join(bez) + "."
    if not obrazki:
        return tekst
    spis = ", ".join(f"{i}. {n}" for i, n in enumerate(nazwy, 1))
    tekst += f" Podgląd początku plików, tylko dla Ciebie: {spis}. Cały plik pokaże plik_podglad."
    return tekst, arkusz(obrazki, list(range(1, len(obrazki) + 1))), "image/jpeg"
