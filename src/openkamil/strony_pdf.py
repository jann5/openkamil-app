"""Strony PDF: łączenie, dzielenie, kolejność, obracanie, numery stron, znak wodny i mniejszy plik.

Źródłem może być też zdjęcie albo skan (JPG, PNG, HEIC, TIFF), który staje się stroną A4, oraz gotowy Word, Excel i
prezentacja (na_pdf). Pliki od człowieka zostają bez zmian,
a gotowe pojawiają się dopiero, gdy uda się wszystko.
"""

from __future__ import annotations

import fnmatch
import io
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import na_pdf, nazwy_plikow, obrazy, podglad_plikow, rodzaje_plikow
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_pdf import _Nakladka

MAX_WEJSCIE = 200 * 1024 * 1024
MAX_STRON = 3000
MAX_CZESCI = 500
A4 = (595.28, 841.89)
SKANY = obrazy.OBRAZY
DPI_ZDJECIA = 200  # drobny druk na zdjęciu dokumentu jest czytelny, a strona waży kilkaset KB
# Od najlżejszego do najmocniejszego zmniejszania: (punkty na cal, jakość JPG).
KROKI = ((200, 82), (170, 80), (150, 78), (135, 75), (120, 72), (110, 68), (100, 64), (90, 60), (80, 55), (72, 50))
GDZIE_NUMER = ("dół środek", "dół prawo", "dół lewo", "góra środek", "góra prawo", "góra lewo")
_MYSLNIKI = str.maketrans("–—−‐‑", "-----")


@dataclass
class Czesc:
    plik: Path
    stron: int
    opis: str


@dataclass
class Wynik:
    pliki: list[Czesc] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)
    strona: int = 1  # którą stronę pierwszego pliku warto obejrzeć


@dataclass(frozen=True)
class _Strona:
    zrodlo: int
    nr: int  # od 0
    obrot: int


def mb(bajty: float) -> str:
    if bajty < 1024 * 1024:
        return f"{max(bajty / 1024, 1):.0f} KB"
    return f"{bajty / 1024 / 1024:.1f} MB".replace(".", ",")


def numery(opis: str, ile: int, nazwa: str) -> list[int]:
    """Strony (od 0) z opisu: „1-3, 5, 8-”, „bez 4”, „5-1” (od tyłu), „ostatnia”. Kolejność zostaje."""
    t = re.sub(r"\b(strony|strona|stron|str\.?)", " ", str(opis or "").casefold().translate(_MYSLNIKI))
    t = re.sub(r"\b(ostatnia|ostatnią|ostatniej|końca|konca|koniec)\b", str(ile), t)
    t = re.sub(r"\s*(?:-|\bdo\b)\s*", "-", t).strip(" .,;")
    if not t or t in ("wszystkie", "wszystko", "all"):
        return list(range(ile))
    bez = re.match(r"(bez|oprócz|oprocz|poza)\b", t)
    if bez:
        t = t[bez.end() :]
    wybrane: list[int] = []
    for x in re.split(r"[,;\s]+|\bi\b", t):
        if not x:
            continue
        m = re.fullmatch(r"(\d*)(-?)(\d*)", x)
        if not m or not (m[1] or m[3]):
            raise BladPamieci(f"strony „{opis}”: podaj numery i zakresy, np. 1-3, 5, 8- albo bez 4")
        od = int(m[1] or 1)
        do = int(m[3] or ile) if m[2] else od
        if not (1 <= od <= ile and 1 <= do <= ile):
            raise BladPamieci(f"„{nazwa}” ma strony od 1 do {ile}, a prosisz o {x}")
        wybrane += range(od - 1, do) if od <= do else range(od - 1, do - 2, -1)
    if bez:
        zbior = set(wybrane)
        wybrane = [i for i in range(ile) if i not in zbior]
    if not wybrane:
        raise BladPamieci(f"z „{nazwa}” nie zostaje żadna strona ({opis})")
    return wybrane


def _naturalnie(nazwa: str) -> list[Any]:
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", nazwa.casefold()) if x]


def znajdz(nazwa: str, katalogi: list[Path]) -> list[Path]:
    """Jeden plik albo wszystkie pasujące do „*.pdf”, po kolei: skan 2 przed skan 10."""
    if "*" not in nazwa:
        return [pl.znajdz(nazwa, katalogi)]
    wzor = nazwa.strip().casefold()
    pasuja = sorted((n for n in pl.lista(katalogi) if fnmatch.fnmatchcase(n.casefold(), wzor)), key=_naturalnie)
    if not pasuja:
        raise BladPamieci(f"żaden plik nie pasuje do „{nazwa}”; są: {', '.join(pl.lista(katalogi)) or 'brak plików'}")
    return [pl.znajdz(n, katalogi) for n in pasuja]


# --- źródła ------------------------------------------------------------------------------------------------------------


def otworz(plik: Path, uwagi: list[str], *, zmiana: str = "ASSEMBLE_DOC") -> Any:
    from pypdf import PdfReader
    from pypdf.constants import UserAccessPermissions as U
    from pypdf.errors import PyPdfError

    try:
        r = PdfReader(plik)
        if r.is_encrypted:
            if not r.decrypt(""):
                raise BladPamieci(rodzaje_plikow.HASLO_PDF.format(nazwa=plik.name))
            wolno = r.user_access_permissions
            if wolno is not None and not wolno & (U.MODIFY | U[zmiana]):
                raise BladPamieci(f"autor zablokował zmiany w „{plik.name}”. Poproś o wersję bez blokady")
            uwagi.append(f"„{plik.name}” miał blokadę zmian, w nowym pliku jej nie ma.")
        if not len(r.pages):
            raise BladPamieci(f"„{plik.name}” nie ma żadnej strony. Poproś o niego jeszcze raz")
    except BladPamieci:
        raise
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise BladPamieci(f"„{plik.name}” nie da się otworzyć: jest uszkodzony. Poproś o niego jeszcze raz") from e
    return r


def podpisany(r: Any) -> bool:
    try:
        return any(p.get("/FT") == "/Sig" and p.get("/V") is not None for p in (r.get_fields() or {}).values())
    except Exception:  # noqa: BLE001 - uszkodzony spis pól to nie powód, żeby nie połączyć stron
        return False


def obraz_pdf(img: Any, jakosc: int) -> Any:
    """Obraz Pillow jako obiekt PDF: skan czarno-biały bez strat, reszta jako JPG."""
    import zlib

    from pypdf.generic import NameObject, NumberObject, StreamObject

    if img.mode == "1":
        dane, filtr, bity, kolor = zlib.compress(img.tobytes(), 9), "/FlateDecode", 1, "/DeviceGray"
    else:
        if img.mode != "L":
            img = img.convert("RGB")
        b = io.BytesIO()
        img.save(b, "JPEG", quality=jakosc, optimize=True)
        dane, filtr, bity = b.getvalue(), "/DCTDecode", 8
        kolor = "/DeviceGray" if img.mode == "L" else "/DeviceRGB"
    s = StreamObject()
    s._data = dane
    s.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(img.width),
            NameObject("/Height"): NumberObject(img.height),
            NameObject("/BitsPerComponent"): NumberObject(bity),
            NameObject("/ColorSpace"): NameObject(kolor),
            NameObject("/Filter"): NameObject(filtr),
        }
    )
    return s


def strona_z_obrazem(w: Any, img: Any, kartka: tuple[float, float], ramka: tuple, jakosc: int) -> None:
    """Nowa strona `kartka` (szerokość, wysokość) z obrazem w ramce (x, y, szerokość, wysokość)."""
    from pypdf.generic import DictionaryObject, NameObject, StreamObject

    strona = w.add_blank_page(*kartka)
    ref = w._add_object(obraz_pdf(img, jakosc))
    x, y, szer, wys = ramka
    s = StreamObject()
    s.set_data(f"q {szer:.3f} 0 0 {wys:.3f} {x:.3f} {y:.3f} cm /Im0 Do Q".encode())
    strona[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): ref})}
    )
    strona[NameObject("/Contents")] = w._add_object(s)


def _ze_zdjecia(plik: Path) -> Any:
    """Zdjęcie albo skan jako PDF ze stronami A4; TIFF ze skanera bywa wielostronicowy."""
    from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter()
    try:
        with plik.open("rb") as f:
            poczatek = f.read(16)
        heic = plik.suffix.lower() in obrazy.HEIC or obrazy.rozszerzenie(poczatek) == ".heic"
        img = obrazy._heic(plik) if heic else Image.open(plik)
        klatki = ImageSequence.Iterator(img) if img.format == "TIFF" else [img]
        for klatka in klatki:
            if klatka.width * klatka.height > obrazy.MAX_PIKSELI:
                raise BladPamieci(f"„{plik.name}” ma {klatka.width}×{klatka.height} px, za dużo. Poproś o mniejszy")
            lezy = klatka.width > klatka.height
            if klatka.format == "JPEG":
                klatka.draft("RGB", (int(A4[1] / 72 * DPI_ZDJECIA),) * 2)
            k = ImageOps.exif_transpose(klatka)
            lezy = k.width > k.height
            szer, wys = (A4[1], A4[0]) if lezy else A4
            margines = 0 if abs(k.width / k.height / (szer / wys) - 1) < 0.04 else 14
            skala = min((szer - 2 * margines) / k.width, (wys - 2 * margines) / k.height)
            s, h = k.width * skala, k.height * skala
            if k.mode in ("RGBA", "LA", "PA") or "transparency" in k.info:
                k = k.convert("RGBA")
                tlo = Image.new("RGB", k.size, (255, 255, 255))
                tlo.paste(k, mask=k.getchannel("A"))
                k = tlo
            if k.mode != "1":
                k = obrazy.osiem_bitow(k)
                k = k.convert("L" if k.mode == "L" else "RGB")
                k.thumbnail((round(s / 72 * DPI_ZDJECIA), round(h / 72 * DPI_ZDJECIA)), Image.Resampling.LANCZOS)
            strona_z_obrazem(w, k, (szer, wys), ((szer - s) / 2, (wys - h) / 2, s, h), 85)
    except BladPamieci:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise BladPamieci(f"zdjęcia „{plik.name}” nie da się otworzyć. Poproś o nie jeszcze raz jako JPG") from e
    b = io.BytesIO()
    w.write(b)
    return PdfReader(b)


def _zrodlo(plik: Path, uwagi: list[str]) -> Any:
    roz = rodzaje_plikow.rodzaj(plik)
    if roz == ".pdf":
        return otworz(plik, uwagi)
    if roz in SKANY:
        return _ze_zdjecia(plik)
    if roz == ".zaszyfrowany":
        raise BladPamieci(rodzaje_plikow.HASLO.format(nazwa=plik.name))
    raise BladPamieci(
        f"„{plik.name}”: takiego pliku nie zamienię na PDF. Biorę PDF, zdjęcia, Worda, Excela i prezentacje. Tekst albo "
        f"tabelę z niego przeczytaj i zrób z niej dokument (pdf_dokument). {na_pdf.RECZNIE}"
    )


def _puste(plik: Path, sprawdz: set[int]) -> set[int]:
    """Strony bez tekstu i bez śladu treści, np. białe odwrocia ze skanera. Brzeg kartki pomijamy: skaner zostawia tam
    cień."""
    import pypdfium2 as pdfium

    puste = set()
    with podglad_plikow._PDFIUM:
        dok = pdfium.PdfDocument(plik)
        try:
            dok.init_forms()
            for nr in sprawdz:
                strona = dok[nr]
                if strona.get_textpage().get_text_range().strip():
                    continue
                img = strona.render(scale=600 / max(*strona.get_size(), 1), grayscale=True).to_pil().convert("L")
                x, y = img.width // 25, img.height // 25
                img = img.crop((x, y, img.width - x, img.height - y))
                slupki = img.histogram()
                tlo = max(range(128, 256), key=lambda i: slupki[i])  # papier na skanie bywa szary
                if sum(slupki[: max(tlo - 60, 1)]) < img.width * img.height * 0.0001:
                    puste.add(nr)
        finally:
            dok.close()
    return puste


# --- składanie ---------------------------------------------------------------------------------------------------------


def _pola_dokumentu(w: Any) -> list[Any]:
    af = w.root_object.get("/AcroForm")
    pola = af.get_object().get("/Fields") if af is not None else None
    return list(pola.get_object()) if pola is not None else []


def _zloz_czesc(strony: list[_Strona], zrodla: list[Any], nazwy: list[str]) -> Any:
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, TextStringObject

    w = PdfWriter()
    grupy: list[list[_Strona]] = []
    for s in strony:
        if grupy and grupy[-1][0].zrodlo == s.zrodlo and all(x.nr != s.nr for x in grupy[-1]):
            grupy[-1].append(s)
        else:
            grupy.append([s])
    wiele = len({s.zrodlo for s in strony}) > 1
    zajete: set[str] = set()
    for g in grupy:
        r, przed = zrodla[g[0].zrodlo], len(w.pages)
        juz = {getattr(p, "idnum", id(p)) for p in _pola_dokumentu(w)}
        w.append(
            r,
            outline_item=nazwy[g[0].zrodlo] if wiele else None,
            pages=[s.nr for s in g],
            import_outline=True,
        )
        # Dwa druki z polem „Imię”: bez zmiany nazwy wpis w jednym zmieniałby też drugi.
        nowe = [p.get_object() for p in _pola_dokumentu(w) if getattr(p, "idnum", id(p)) not in juz]
        for pole in nowe:
            t = str(pole.get("/T", ""))
            n, k = t, 2
            while n in zajete:
                n, k = f"{t} ({k})", k + 1
            if n != t:
                pole[NameObject("/T")] = TextStringObject(n)
            zajete.add(n)
        for i, s in enumerate(g):
            if s.obrot:
                w.pages[przed + i].rotate(s.obrot)
    return w


def _widok(strona: Any) -> tuple[float, float, tuple[float, ...]]:
    """(szerokość, wysokość, macierz) strony tak, jak ją widzi człowiek: po obrocie i przycięciu."""
    k = strona.cropbox
    x, y, w, h = float(k.left), float(k.bottom), float(k.width), float(k.height)
    obrot = strona.rotation % 360
    if obrot == 90:
        return h, w, (0, 1, -1, 0, x + w, y)
    if obrot == 180:
        return w, h, (-1, 0, 0, -1, x + w, y + h)
    if obrot == 270:
        return h, w, (0, -1, 1, 0, x, y + h)
    return w, h, (1, 0, 0, 1, x, y)


def _dorysuj(w: Any, numeracja: dict | None, znak: str) -> int:
    """Numery stron i znak wodny. Oddaje numer pierwszej strony, na której coś doszło."""
    from pypdf import Transformation
    from reportlab.pdfbase.pdfmetrics import stringWidth

    n, ile, pierwsza = _Nakladka(), len(w.pages), 0
    od_strony = int((numeracja or {}).get("od_strony") or 1)
    od_numeru = int((numeracja or {}).get("od_numeru") or 1)
    if numeracja and not 1 <= od_strony <= ile:
        raise BladPamieci(f"numeracja od strony {od_strony}: plik ma {ile} stron")
    do_zrobienia = []
    for i, strona in enumerate(w.pages):
        ma_numer = numeracja is not None and i + 1 >= od_strony
        if not (ma_numer or znak):
            continue
        szer, wys, macierz = _widok(strona)
        c = n.kartka(szer, wys)
        if znak:
            c.saveState()
            przekatna = math.hypot(szer, wys)
            r = min(przekatna * 0.7 / max(stringWidth(znak, "Kamil-B", 1), 0.1), min(szer, wys) * 0.2)
            c.translate(szer / 2, wys / 2)
            c.rotate(math.degrees(math.atan2(wys, szer)))
            c.setFillColorRGB(0.45, 0.45, 0.45)
            c.setFillAlpha(0.22)
            c.setFont("Kamil-B", r)
            c.drawCentredString(0, -r * 0.35, znak)
            c.restoreState()
        if ma_numer:
            nr = i + 1 - od_strony + od_numeru
            napis = numeracja["tekst"].replace("{n}", str(nr)).replace("{z}", str(ile - od_strony + od_numeru))
            r = max(min(szer, wys) / 66, 7)
            pion, _, poziom = numeracja["gdzie"].partition(" ")
            y = r * 2.2 if pion == "dół" else wys - r * 3
            c.setFont("Kamil", r)
            if poziom == "prawo":
                c.drawRightString(szer - r * 4, y, napis)
            elif poziom == "lewo":
                c.drawString(r * 4, y, napis)
            else:
                c.drawCentredString(szer / 2, y, napis)
        n.koniec_kartki()
        do_zrobienia.append((strona, macierz))
        pierwsza = pierwsza or i + 1
    if do_zrobienia:
        for (strona, macierz), kartka in zip(do_zrobienia, n.strony(), strict=True):
            strona.merge_transformed_page(kartka, Transformation(macierz), expand=False)
    return pierwsza or 1


# --- mniejszy plik -----------------------------------------------------------------------------------------------------


_BEZ_STRAT = {"/FlateDecode", "/LZWDecode", "/ASCII85Decode", "/ASCIIHexDecode", "/RunLengthDecode"}


def _jpg(o: Any) -> bool | None:
    """True: JPG (czasem opakowany jeszcze raz), False: zapis bez strat, None: inny (faks, JPEG 2000)."""
    f = o.get("/Filter")
    f = f.get_object() if f is not None else []
    f = [str(x) for x in f] if isinstance(f, list) else [str(f)]
    jpg = bool(f) and f[-1] == "/DCTDecode"
    return jpg if set(f[:-1] if jpg else f) <= _BEZ_STRAT else None


def _obrazy(w: Any) -> list[tuple[int, Any]]:
    """(miejsce w spisie obiektów, obraz) dla zdjęć i skanów, które da się zapisać lżej."""
    from pypdf.generic import StreamObject

    wszystkie = [
        (i, o) for i, o in enumerate(w._objects) if isinstance(o, StreamObject) and o.get("/Subtype") == "/Image"
    ]
    maski = {o.raw_get("/SMask").idnum - 1 for _, o in wszystkie if hasattr(dict.get(o, "/SMask"), "idnum")}
    wynik = []
    for i, o in wszystkie:
        maska = o.get("/Mask")
        if (
            i in maski
            or len(o._data) < 8 * 1024
            or bool(o.get("/ImageMask", False))
            or int(o.get("/BitsPerComponent", 8)) != 8
            or "/Decode" in o
            or isinstance(maska, list)
            or ("/SMask" in o and "/Matte" in o["/SMask"])
            or _jpg(o) is None
        ):
            continue
        wynik.append((i, o))
    return wynik


def _rozpakuj(o: Any) -> bytes:
    """Jak get_data(), ale bez zapamiętania wyniku w obiekcie: jeden skan A4 to po rozpakowaniu 26 MB."""
    from pypdf.filters import decode_stream_data

    dane = decode_stream_data(o)
    return dane if isinstance(dane, bytes) else dane.encode("latin-1")


def _obraz(o: Any, bok: int) -> tuple[Any, str] | None:
    """(obraz Pillow o dłuższym boku najwyżej `bok`, nowa przestrzeń barw albo „”). None: tego obrazu nie ruszamy."""
    from PIL import Image

    try:
        kolor = o.get("/ColorSpace")
        kolor = kolor.get_object() if kolor is not None else None
        rodzaj = str(kolor[0]) if isinstance(kolor, list) else str(kolor)
        if rodzaj not in ("/DeviceRGB", "/DeviceGray", "/CalRGB", "/CalGray", "/ICCBased", "/Indexed"):
            return None
        nowy_kolor = ""
        if _jpg(o):
            img = Image.open(io.BytesIO(_rozpakuj(o)))
            if img.mode not in ("L", "RGB") or rodzaj == "/Indexed":
                return None
            img.draft(img.mode, (bok, bok))
            img.load()
        elif rodzaj == "/Indexed":
            img = o.decode_as_image().convert("RGB")
            nowy_kolor = "/DeviceRGB"
        else:
            szer, wys, dane = int(o["/Width"]), int(o["/Height"]), _rozpakuj(o)
            ile = len(dane) // max(szer * wys, 1)
            if ile not in (1, 3):
                return None
            img = Image.frombytes("L" if ile == 1 else "RGB", (szer, wys), dane[: szer * wys * ile])
        return _pomniejsz(img, bok), nowy_kolor
    except Exception:  # noqa: BLE001 - nietypowy albo uszkodzony obraz zostaje taki, jaki był
        return None


def _pomniejsz(img: Any, bok: int) -> Any:
    from PIL import Image

    if max(img.size) <= bok:
        return img
    skala = bok / max(img.size)
    return img.resize((max(round(img.width * skala), 1), max(round(img.height * skala), 1)), Image.Resampling.LANCZOS)


def _na_jpg(img: Any, jakosc: int) -> bytes:
    b = io.BytesIO()
    img.save(b, "JPEG", quality=jakosc, optimize=True)
    return b.getvalue()


def _podmien(w: Any, i: int, dane: bytes, img: Any, kolor: str) -> None:
    from pypdf.generic import NameObject, NumberObject, StreamObject

    stary = w._objects[i]
    s = StreamObject()
    s._data = dane
    for k, v in dict.items(stary):
        if k not in ("/Filter", "/DecodeParms", "/Length", "/Width", "/Height", "/Metadata"):
            s[NameObject(k)] = v
    s[NameObject("/Filter")] = NameObject("/DCTDecode")
    s[NameObject("/Width")] = NumberObject(img.width)
    s[NameObject("/Height")] = NumberObject(img.height)
    if kolor:
        s[NameObject("/ColorSpace")] = NameObject(kolor)
    s.indirect_reference = stary.indirect_reference
    w._objects[i] = s


def _porzadki(w: Any) -> None:
    from pypdf.errors import PyPdfError

    try:
        w.compress_identical_objects()
        for strona in w.pages:
            strona.compress_content_streams()
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError):
        pass  # to tylko oszczędność miejsca


def zmniejsz(plik: Path, limit: int) -> str:
    """Zmniejsza plik na miejscu tak, żeby zmieścił się w `limit` bajtów, z możliwie najlepszą jakością.

    Pracuje na pliku z dysku i nie trzyma dwóch jego kopii naraz: skany całej teczki to setki MB."""
    from pypdf import PdfWriter

    przed = plik.stat().st_size
    if przed <= limit:
        return f"i tak ma {mb(przed)}, więc jakość bez zmian"
    robocze = plik.with_name(plik.name + ".mniejszy")
    w = PdfWriter(clone_from=str(plik))
    _porzadki(w)
    w.write(robocze)
    if robocze.stat().st_size < przed:
        os.replace(robocze, plik)
    rozmiar, uzyty = plik.stat().st_size, 0
    if rozmiar > limit:
        cale = max((max(float(s.mediabox.width), float(s.mediabox.height)) / 72 for s in w.pages), default=11.7)
        od = _od_ktorego_kroku(_obrazy(w), rozmiar, limit, cale)
        for dpi, jakosc in KROKI[od:] if od is not None else ():
            del w
            w = PdfWriter(clone_from=str(plik))
            for i, o in _obrazy(w):
                if (x := _obraz(o, round(cale * dpi))) and len(dane := _na_jpg(x[0], jakosc)) < len(o._data) * 0.9:
                    _podmien(w, i, dane, *x)
            w.write(robocze)
            uzyty, rozmiar = dpi, robocze.stat().st_size
            if rozmiar <= limit:
                break
        if uzyty and rozmiar < plik.stat().st_size:
            os.replace(robocze, plik)
    robocze.unlink(missing_ok=True)
    po = plik.stat().st_size
    opis = f"zmniejszony z {mb(przed)} do {mb(po)}"
    if 0 < uzyty <= 100:
        opis += ", zdjęcia i skany mocno, więc sprawdź, czy drobny druk da się czytać"
    if po > limit:
        opis += (
            f"; mniej się nie da bez utraty treści, a miało być {mb(limit)}: podziel plik na "
            f"{math.ceil(po / limit * 1.1)} części (podziel_na albo podziel_co)"
        )
    return opis


def _od_ktorego_kroku(lista: list[tuple[int, Any]], rozmiar: int, limit: int, cale: float) -> int | None:
    """Próba na kilku obrazach zamiast na wszystkich: przy stu skanach każdy krok to wiele sekund."""
    if not lista:
        return None
    razem = sum(len(o._data) for _, o in lista)
    probka = [o for _, o in lista[:: max(len(lista) // 5, 1)][:6]]
    po = [0] * len(KROKI)
    for o in probka:
        x = _obraz(o, round(cale * KROKI[0][0]))
        for k, (dpi, jakosc) in enumerate(KROKI):
            dlugosc = len(_na_jpg(_pomniejsz(x[0], round(cale * dpi)), jakosc)) if x else len(o._data)
            po[k] += dlugosc if dlugosc < len(o._data) * 0.9 else len(o._data)
    wazy = sum(len(o._data) for o in probka)
    for k, ile in enumerate(po):
        if rozmiar - razem + razem * ile / wazy <= limit * 0.97:
            return k
    return len(KROKI) - 1


# --- całość ------------------------------------------------------------------------------------------------------------


def _podzial(podziel: Any, ile: int, nazwa: str) -> list[tuple[str, list[int]]]:
    """[(nazwa pliku bez końcówki, strony od 0)]"""
    if not podziel:
        return [(nazwa, list(range(ile)))]
    if isinstance(podziel, list):
        czesci = []
        for i, x in enumerate(podziel):
            if not isinstance(x, dict) or not str(x.get("strony") or "").strip():
                raise BladPamieci('podziel na: lista części, każda ze strony, np. {"strony": "1-3", "nazwa": "Umowa"}')
            czesci.append(((x.get("nazwa") or "").strip() or f"{nazwa} {i + 1}", numery(x["strony"], ile, nazwa)))
        return czesci
    po = int(podziel)
    if po < 1:
        raise BladPamieci("podziel co: liczba stron w jednym pliku, od 1")
    czesci = []
    zer = len(str(ile))
    for od in range(0, ile, po):
        do = min(od + po, ile)
        ktore = f"{od + 1:0{zer}}" if do == od + 1 else f"{od + 1:0{zer}}-{do:0{zer}}"
        czesci.append((f"{nazwa} strona {ktore}" if do == od + 1 else f"{nazwa} strony {ktore}", list(range(od, do))))
    return czesci


def _wolna_nazwa(nazwa: str, zajete: set[str]) -> str:
    podstawa, n, k = pl.nazwa_pliku(nazwa, ".pdf")[:-4], pl.nazwa_pliku(nazwa, ".pdf"), 2
    while nazwy_plikow.klucz(n) in zajete:
        n, k = f"{podstawa} ({k}).pdf", k + 1
    zajete.add(nazwy_plikow.klucz(n))
    return n


def zrob(
    wejscie: list[tuple[Path, str, int]],
    folder: Path,
    nazwa: str,
    *,
    podziel: Any = None,
    numeracja: dict | None = None,
    znak: str = "",
    limit: int = 0,
    bez_pustych: bool = False,
    osobno: bool = False,
    przyjmij_zmiany: bool = False,
) -> Wynik:
    """`wejscie`: (plik, opis stron, obrót w prawo). `podziel`: co ile stron albo lista części. `osobno`: każdy plik z
    wejścia jako własny PDF pod swoją nazwą."""
    wynik = Wynik()
    if sum(p.stat().st_size for p in {p for p, _, _ in wejscie}) > MAX_WEJSCIE:
        raise BladPamieci(f"pliki mają razem ponad {mb(MAX_WEJSCIE)}. Zrób to w dwóch turach albo z mniejszych plików")
    sciezki: list[Path] = []
    zrodla: list[Any] = []
    strony: list[_Strona] = []
    skad: list[str] = []
    pominiete: list[str] = []
    wlasne: list[tuple[str, list[int]]] = []
    with tempfile.TemporaryDirectory(dir=folder, prefix=".na-pdf-") as robocze:
        biurowe = [p for p in dict.fromkeys(p for p, _, _ in wejscie) if na_pdf.umie(p)]
        jako_pdf = {}
        if biurowe:
            z = na_pdf.zamien(biurowe, Path(robocze), przyjmij_zmiany=przyjmij_zmiany)
            jako_pdf = z.pliki
            wynik.uwagi += z.uwagi
        for plik, opis, obrot in wejscie:
            pdf = jako_pdf.get(plik, plik)
            jest_pdf = rodzaje_plikow.rodzaj(pdf) == ".pdf"
            if plik not in sciezki:
                sciezki.append(plik)
                zrodla.append(_zrodlo(pdf, wynik.uwagi))
                if jest_pdf and podpisany(zrodla[-1]):
                    wynik.uwagi.append(
                        f"„{plik.name}” ma podpis elektroniczny: w nowym pliku jest nieważny. Do urzędu i kontrahenta "
                        "wysyłaj oryginał."
                    )
            k = sciezki.index(plik)
            ktore = numery(opis, len(zrodla[k].pages), plik.name)
            if bez_pustych and jest_pdf and (puste := _puste(pdf, set(ktore))):
                ktore = [i for i in ktore if i not in puste]
                pominiete.append(f"{plik.name}: {', '.join(str(i + 1) for i in sorted(puste))}")
            if ktore:
                skad.append(f"{plik.name} ({len(ktore)} str.)")
                wlasne.append((plik.stem, list(range(len(strony), len(strony) + len(ktore)))))
            strony += [_Strona(k, i, obrot) for i in ktore]
    if bez_pustych:
        wynik.uwagi.append(
            f"Usunięte puste strony: {'; '.join(pominiete)}." if pominiete else "Pustych stron nie było."
        )
    if not strony:
        raise BladPamieci("wszystkie strony są puste, więc nie ma czego oddać. Sprawdź, czy to dobry plik")
    if len(strony) > MAX_STRON:
        raise BladPamieci(f"to {len(strony)} stron, a naraz robię do {MAX_STRON}. Zrób to w częściach")
    czesci = wlasne if osobno else _podzial(podziel, len(strony), nazwa)
    if len(czesci) > MAX_CZESCI:
        raise BladPamieci(f"wyszłoby {len(czesci)} plików, a naraz robię do {MAX_CZESCI}. Weź więcej stron na plik")
    if isinstance(podziel, list):
        uzyte = {i for _, n in czesci for i in n}
        if reszta := [str(i + 1) for i in range(len(strony)) if i not in uzyte]:
            wynik.uwagi.append(
                f"Strony w żadnej części: {', '.join(reszta[:30])}{' i dalsze' if len(reszta) > 30 else ''}."
            )
    zajete: set[str] = set()
    nazwy = [p.stem for p in sciezki]
    with tempfile.TemporaryDirectory(dir=folder, prefix=".strony-") as tmp:
        gotowe = []
        for i, (jego, ktore) in enumerate(czesci):
            cel = _wolna_nazwa(jego, zajete)
            w = _zloz_czesc([strony[j] for j in ktore], zrodla, nazwy)
            if numeracja or znak:
                pierwsza = _dorysuj(w, numeracja, znak)
                wynik.strona = pierwsza if i == 0 else wynik.strona
            if len(czesci) > 1 or len(strony) > 1:
                _porzadki(w)
            w.add_metadata({"/Title": cel[:-4]})
            plik = Path(tmp) / f"{i}.pdf"
            w.write(plik)
            del w
            if i == len(czesci) - 1:
                zrodla.clear()  # wszystko już złożone; zmniejszanie potrzebuje tej pamięci
            opis = zmniejsz(plik, limit) if limit else ""
            rozmiar = plik.stat().st_size
            gotowe.append((plik, cel, len(ktore), opis or mb(rozmiar)))
        for plik, cel, ile, opis in gotowe:
            plik.chmod(0o644)
            os.replace(plik, folder / cel)
            wynik.pliki.append(Czesc(folder / cel, ile, opis))
    if len(sciezki) > 1 and not osobno:
        wynik.uwagi.insert(0, f"Kolejność: {', '.join(skad[:40])}{' i dalsze' if len(skad) > 40 else ''}.")
    return wynik
