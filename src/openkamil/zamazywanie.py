"""Trwałe zamazanie danych w PDF przed wysłaniem dalej.

Czarny prostokąt narysowany na stronie niczego nie ukrywa: tekst pod nim da się zaznaczyć i skopiować. Dlatego strona z
zamazanym miejscem staje się obrazem, a z pliku znikają też autor, historia, komentarze, załączniki i zakładki. Na koniec
sprawdzamy gotowy plik: gdy szukany tekst nadal gdzieś jest, pliku nie oddajemy. Dane na skanie, na zdjęciu i na obrazku
wstawionym do PDF-a znajduje zamazywanie_skanow.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import obrazy, podglad_plikow, strony_pdf, tekst_skanu, zamazywanie_skanow
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

DPI = 200
MAX_STRON = 500
MAX_OBSZAROW = 200
_POMIJANE = re.compile(r"[\s\u00ad\u200b\ufeff\ufffe\u2010-\u2015\-]")  # odstępy i łączniki, też przy łamaniu wiersza


_NADAL = (
    "po zamazaniu {gdzie} nadal da się znaleźć: {co}. Pliku nie oddałem, żeby nic nie wyciekło. Podaj te strony jako "
    "obszary (cała strona: 0, 0, 100, 100)"
)


def _pesel(c: str) -> bool:
    suma = sum(int(x) * w for x, w in zip(c, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3), strict=False))
    return 1 <= int(c[2:4]) % 20 <= 12 and 1 <= int(c[4:6]) <= 31 and (10 - suma % 10) % 10 == int(c[10])


def _konto(c: str) -> bool:
    return int(c[2:] + "2521" + c[:2]) % 97 == 1


# rodzaj danych: (wzór w tekście, sprawdzenie samych cyfr)
RODZAJE: dict[str, tuple[re.Pattern[str], Callable[[str], bool] | None]] = {
    "PESEL": (re.compile(r"(?<!\d)\d{11}(?!\d)"), _pesel),
    "numer konta": (re.compile(r"(?<!\d)(?:PL\s?)?\d{2}(?:[ \-\n]{0,2}\d{4}){6}(?!\d)"), _konto),
    "e-mail": (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), None),
    "telefon": (
        re.compile(
            r"(?<![\d.,-])(?<!\d[ \-])(?:(?:\+|00)48[ \-]?)?(?:\d{3}[ \-]\d{3}[ \-]\d{3}|[4-8]\d{8})(?!\d|,\d|[ \-]\d)"
        ),
        None,
    ),
}


@dataclass
class Wynik:
    znalezione: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)
    strony: list[int] = field(default_factory=list)  # od 1


def _znajdz(tekst: str, frazy: dict[str, str], rodzaje: list[str]) -> list[tuple[str, int, int]]:
    """[(czego szukano, od, do)] miejsc w tekście. Odstępy, myślniki i podział na wiersze nie mają znaczenia."""
    znaki, skad = [], []
    for i, z in enumerate(tekst):
        if not _POMIJANE.match(z):
            for x in z.casefold():
                znaki.append(x)
                skad.append(i)
    gladki, wynik = "".join(znaki), []
    for fraza, szukana in frazy.items():
        od = 0
        while (k := gladki.find(szukana, od)) >= 0:
            od = k + 1
            a, b = skad[k], skad[k + len(szukana) - 1]
            if tekst[a].isalnum() and a and tekst[a - 1].isalnum():
                continue  # „Anna” w środku „Joanna”
            if fraza.endswith("*"):
                while b + 1 < len(tekst) and tekst[b + 1].isalnum():
                    b += 1
            elif tekst[b].isalnum() and b + 1 < len(tekst) and tekst[b + 1].isalnum():
                continue
            wynik.append((fraza, a, b + 1))
    for nazwa in rodzaje:
        wzor, dobre = RODZAJE[nazwa]
        for m in wzor.finditer(tekst):
            if dobre is None or dobre(re.sub(r"\D", "", m[0])):
                wynik.append((nazwa, m.start(), m.end()))
    return wynik


def _tekst_strony(tp: Any) -> str:
    import pypdfium2.raw as raw

    kody = (raw.FPDFText_GetUnicode(tp, i) for i in range(tp.count_chars()))
    return "".join(chr(k) if 31 < k < 0x110000 and not 0xD800 <= k < 0xE000 else "\n" for k in kody)


def _napisy(o: Any, glebokosc: int = 0) -> str:
    """Wszystkie teksty z komentarza albo pola: treść, autor, podpowiedź, wartość."""
    from pypdf.generic import DictionaryObject, TextStringObject

    o = o.get_object() if hasattr(o, "get_object") else o
    if isinstance(o, TextStringObject):
        return str(o)
    if glebokosc > 3:
        return ""
    if isinstance(o, DictionaryObject):
        return "\n".join(
            _napisy(v, glebokosc + 1) for k, v in dict.items(o) if k not in ("/P", "/Parent", "/Popup", "/AP")
        )
    if isinstance(o, list):
        return "\n".join(_napisy(v, glebokosc + 1) for v in o)
    return ""


def _wartosc_pola(w: Any) -> str:
    czesci = []
    for _ in range(16):
        czesci += [_napisy(w[k]) for k in ("/V", "/DV", "/TU") if k in w]
        if "/Parent" not in w:
            break
        w = w["/Parent"].get_object()
    return "\n".join(czesci)


def _prostokat(poz: Any, x0: float, y0: float, x1: float, y1: float, zapas: float) -> tuple[int, int, int, int]:
    a, b = poz.to_bitmap(x0 - zapas, y0 - zapas), poz.to_bitmap(x1 + zapas, y1 + zapas)
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def _wiersze(boki: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    """Ramki znaków sklejone w paski: jeden czarny pasek na kawałek wiersza, bez prześwitów między literami."""
    paski: list[list[float]] = []
    for x0, y0, x1, y1 in boki:
        if x1 <= x0 and y1 <= y0:
            continue
        p = paski[-1] if paski else None
        if p and min(y1, p[3]) - max(y0, p[1]) > 0.5 * min(y1 - y0, p[3] - p[1]) and x0 - p[2] < 2 * (y1 - y0):
            p[:] = [min(p[0], x0), min(p[1], y0), max(p[2], x1), max(p[3], y1)]
        else:
            paski.append([x0, y0, x1, y1])
    return [tuple(p) for p in paski]  # type: ignore[misc]


def _obszary(obszary: list[dict], ile: int) -> dict[int, list[tuple[float, float, float, float]]]:
    wynik: dict[int, list[tuple[float, float, float, float]]] = {}
    if len(obszary) > MAX_OBSZAROW:
        raise BladPamieci(f"najwięcej {MAX_OBSZAROW} obszarów naraz")
    for o in obszary:
        try:
            nr = int(o.get("strona") or 1)
            x, y, s, w = (
                float(str(o[k]).rstrip("% ").replace(",", ".")) for k in ("lewo", "gora", "szerokosc", "wysokosc")
            )
        except (KeyError, TypeError, ValueError):
            raise BladPamieci(
                "obszar: strona oraz lewo, gora, szerokosc i wysokosc w procentach strony, od lewego górnego rogu"
            ) from None
        if not 1 <= nr <= ile:
            raise BladPamieci(f"obszar na stronie {nr}: plik ma strony od 1 do {ile}")
        if not (0 <= x < 100 and 0 <= y < 100 and 0 < s <= 100 and 0 < w <= 100):
            raise BladPamieci("obszar: lewo, gora, szerokosc i wysokosc to procenty strony, od 0 do 100")
        wynik.setdefault(nr - 1, []).append((x / 100, y / 100, min(x + s, 100) / 100, min(y + w, 100) / 100))
    return wynik


def _gladkie(teksty: list[str]) -> dict[str, str]:
    frazy = {}
    for t in teksty:
        gladka = _POMIJANE.sub("", t.rstrip("*").casefold())
        if len(gladka) < 2:
            raise BladPamieci(f"tekst „{t}” jest za krótki: podaj co najmniej 2 znaki albo obszar na stronie")
        frazy[t] = gladka
    return frazy


def zamaz(plik: Path, cel: Path, teksty: list[str], rodzaje: list[str], obszary: list[dict]) -> Wynik:
    import pypdfium2 as pdfium
    from PIL import ImageDraw
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, NameObject

    wynik = Wynik()
    frazy = _gladkie(teksty)
    r = strony_pdf.otworz(plik, wynik.uwagi, zmiana="MODIFY")
    ile = len(r.pages)
    if ile > MAX_STRON:
        raise BladPamieci(f"plik ma {ile} stron, a naraz zamazuję do {MAX_STRON}. Podziel go najpierw (pdf_strony)")
    reczne = _obszary(obszary, ile)
    skany = zamazywanie_skanow.przeczytaj(plik, frazy, rodzaje)
    sprawdzone = 0
    licznik: Counter[str] = Counter()
    gdzie: dict[str, set[int]] = {}
    bez_tekstu: list[int] = []
    w = PdfWriter()
    with podglad_plikow._PDFIUM:
        dok = pdfium.PdfDocument(plik)
        dok.init_forms()
    try:
        for nr in range(ile):
            img = None
            with podglad_plikow._PDFIUM:  # na stronę, bo między stronami czytam gotowy obraz, a to trwa
                strona = dok[nr]
                tp = strona.get_textpage()
                tekst = _tekst_strony(tp)
                if len(tekst.strip()) < 5:
                    bez_tekstu.append(nr + 1)
                ramki: list[tuple[float, float, float, float]] = []
                for co, od, do in _znajdz(tekst, frazy, rodzaje):
                    licznik[co] += 1
                    gdzie.setdefault(co, set()).add(nr + 1)
                    ramki += _wiersze([tp.get_charbox(i, loose=True) for i in range(od, do)])
                w_tekscie = Counter(co for co, _, _ in _znajdz(tekst, frazy, rodzaje))
                na_obrazie = skany.zapisz(licznik, gdzie, nr + 1, w_tekscie)
                komentarze = False
                for a in r.pages[nr].get("/Annots") or []:
                    a = a.get_object()
                    if a is None or a.get("/Subtype") == "/Link" and not _znajdz(_napisy(a), frazy, rodzaje):
                        continue
                    napisy = _napisy(a) + "\n" + (_wartosc_pola(a) if a.get("/Subtype") == "/Widget" else "")
                    if a.get("/Subtype") != "/Widget":
                        komentarze = True
                    if trafione := {x for x, _, _ in _znajdz(napisy, frazy, rodzaje)}:
                        for co in trafione:
                            licznik[co] += 1
                            gdzie.setdefault(co, set()).add(nr + 1)
                        ramki.append(tuple(float(x) for x in a["/Rect"]))  # type: ignore[arg-type]
                if ramki or na_obrazie or nr in reczne:
                    wynik.strony.append(nr + 1)
                    szer, wys = strona.get_size()
                    skala = min(DPI / 72, 5000 / max(szer, wys, 1))
                    bitmapa = strona.render(scale=skala)
                    poz = bitmapa.get_posconv(strona)
                    img = bitmapa.to_pil().convert("RGB")
                    rys = ImageDraw.Draw(img)
                    for x0, y0, x1, y1 in ramki:
                        rys.rectangle(_prostokat(poz, x0, y0, x1, y1, 0.8), fill=(0, 0, 0))
                    for x0, y0, x1, y1 in reczne.get(nr, []):
                        rys.rectangle(
                            (x0 * img.width, y0 * img.height, x1 * img.width, y1 * img.height), fill=(0, 0, 0)
                        )
                    zamazywanie_skanow.zakryj(rys, na_obrazie, img.width, img.height)
            if img is not None:
                if na_obrazie:
                    zostalo = zamazywanie_skanow.dokoncz(img, frazy, rodzaje, skany.koniec)
                    if zostalo is None:
                        raise zamazywanie_skanow.za_malo_czasu(
                            f"przeczytałem wszystkie strony, a po zamazaniu sprawdziłem {sprawdzone}"
                        )
                    if zostalo:
                        raise BladPamieci(_NADAL.format(gdzie=f"na stronie {nr + 1}", co=", ".join(zostalo)))
                    sprawdzone += 1
                strony_pdf.strona_z_obrazem(w, img, (szer, wys), (0, 0, szer, wys), 82)
                continue
            w.append(r, pages=[nr], import_outline=False)
            nowa = w.pages[-1]
            for k in ("/Metadata", "/PieceInfo", "/AA", "/Thumb"):
                nowa.pop(k, None)
            if komentarze:
                zostaja = [a for a in nowa["/Annots"] if a.get_object().get("/Subtype") in ("/Link", "/Widget")]
                nowa[NameObject("/Annots")] = ArrayObject(zostaja)
    finally:
        with podglad_plikow._PDFIUM:
            dok.close()
    if not wynik.strony:
        rada = [*skany.uwagi, *skany.podobne, *skany.czego_nie_widze(bez_tekstu, [])]
        if len(skany.nieczytane) < ile:
            rada.insert(0, "Przeczytaj plik (plik_czytaj) i podaj tekst tak, jak w nim jest, w każdej odmianie.")
        raise BladPamieci(f"w „{plik.name}” nic nie znalazłem, więc nic nie zamazałem. {' '.join(rada)}")
    for k in ("/Names", "/Metadata", "/OpenAction", "/StructTreeRoot"):
        w.root_object.pop(k, None)
    w.metadata = None
    w.compress_identical_objects()
    with tempfile.NamedTemporaryFile(dir=cel.parent, prefix=".zamazany-", suffix=".pdf", delete=False) as f:
        tymczasowy = Path(f.name)
    try:
        w.write(tymczasowy)
        if zostalo := _zostalo(tymczasowy, frazy, rodzaje):
            raise BladPamieci(_NADAL.format(gdzie="w pliku", co=", ".join(zostalo)))
        tymczasowy.chmod(0o644)
        os.replace(tymczasowy, cel)
    finally:
        tymczasowy.unlink(missing_ok=True)
    wynik.znalezione = [
        f"„{skrot(co, 60)}” {n}× (str. {zamazywanie_skanow.zakresy(sorted(gdzie[co]))})" for co, n in licznik.items()
    ]
    if reczne:
        wynik.znalezione.append(
            f"obszary: {sum(map(len, reczne.values()))} (str. {zamazywanie_skanow.zakresy([i + 1 for i in sorted(reczne)])})"
        )
    if brak := [x for x in [*frazy, *rodzaje] if x not in licznik]:
        wynik.uwagi.append(
            f"Nie ma w tekście: {', '.join(brak)}. Sprawdź pisownię i odmianę („Nowak*” łapie „Nowaka”)."
        )
    if not (frazy or rodzaje):  # same obszary: niczego na obrazach nie szukałem
        skany.nieczytane = bez_tekstu
    wynik.uwagi += skany.uwagi + skany.podobne + skany.czego_nie_widze(bez_tekstu, [i + 1 for i in reczne])
    return wynik


def zamaz_zdjecie(
    plik: Path, cel: Path, obszary: list[dict], teksty: list[str] | None = None, rodzaje: list[str] | None = None
) -> Wynik:
    """Zdjęcie albo zrzut ekranu z czarnymi prostokątami i bez ukrytych danych (miejsce, aparat, miniatura)."""
    from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

    reczne, frazy, rodzaje = _obszary(obszary, 1), _gladkie(teksty or []), rodzaje or []
    obejrzyj = "obejrzyj go (plik_czytaj) i podaj obszary, czyli lewo, gora, szerokosc i wysokosc w procentach obrazu"
    if not reczne and not tekst_skanu.mozna():
        raise BladPamieci(f"„{plik.name}” to obraz: {obejrzyj}")
    try:
        img = obrazy._heic(plik) if plik.suffix.lower() in obrazy.HEIC else Image.open(plik)
        if img.width * img.height > obrazy.MAX_PIKSELI:
            raise BladPamieci(f"„{plik.name}” jest za duży. Poproś o mniejsze zdjęcie")
        if img.format == "TIFF" and getattr(img, "n_frames", 1) > 1:
            raise BladPamieci(
                f"„{plik.name}” ma {img.n_frames} stron: zrób z niego PDF przez pdf_strony i zamaż dane w tym PDF-ie"
            )
        czyste = obrazy.osiem_bitow(ImageOps.exif_transpose(img)).convert("RGB")
    except BladPamieci:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise BladPamieci(f"zdjęcia „{plik.name}” nie da się otworzyć. Poproś o nie jeszcze raz jako JPG") from e
    skany = zamazywanie_skanow.przeczytaj(plik, frazy, rodzaje, zdjecie=True)
    licznik: Counter[str] = Counter()
    na_obrazie = skany.zapisz(licznik, {}, 1, Counter())
    if not (reczne or na_obrazie):
        rada = " ".join(skany.uwagi + skany.podobne)
        raise BladPamieci(f"na „{plik.name}” nic nie znalazłem, więc nic nie zamazałem. {rada} Teraz {obejrzyj}")
    rys = ImageDraw.Draw(czyste)
    zamazywanie_skanow.zakryj(rys, na_obrazie, czyste.width, czyste.height)
    for x0, y0, x1, y1 in reczne.get(0, []):
        rys.rectangle((x0 * czyste.width, y0 * czyste.height, x1 * czyste.width, y1 * czyste.height), fill=(0, 0, 0))
    if na_obrazie:
        zostalo = zamazywanie_skanow.dokoncz(czyste, frazy, rodzaje, float("inf"))
        if zostalo:
            raise BladPamieci(_NADAL.format(gdzie="na zdjęciu", co=", ".join(zostalo)))
    czyste.info.clear()
    czyste.save(cel, "PNG" if cel.suffix == ".png" else "JPEG", quality=90)
    uwagi = skany.uwagi + skany.podobne
    if brak := [x for x in [*frazy, *rodzaje] if x not in licznik]:
        uwagi.append(f"Tego na zdjęciu nie znalazłem: {', '.join(brak)}. Obejrzyj je i to, co widać, podaj w obszary.")
    znalezione = [f"„{skrot(co, 60)}” {n}×" for co, n in licznik.items()]
    return Wynik(znalezione + ([f"obszary: {len(reczne[0])}"] if reczne else []), uwagi, [1])


def _zostalo(plik: Path, frazy: dict[str, str], rodzaje: list[str]) -> list[str]:
    """Czego z ukrywanych rzeczy nadal da się dokopać: w tekście stron, w komentarzach, polach i opisie pliku."""
    import pypdfium2 as pdfium
    from pypdf import PdfReader

    teksty = []
    with podglad_plikow._PDFIUM:
        dok = pdfium.PdfDocument(plik)
        try:
            for i in range(len(dok)):
                teksty.append(_tekst_strony(dok[i].get_textpage()))
        finally:
            dok.close()
    r = PdfReader(plik)
    teksty.append("\n".join(str(v) for v in (r.metadata or {}).values()))
    for strona in r.pages:
        teksty += [_napisy(a) + "\n" + _wartosc_pola(a.get_object()) for a in strona.get("/Annots") or []]
    if "/AcroForm" in r.root_object:
        teksty.append(_napisy(r.root_object["/AcroForm"]))
    return sorted({co for t in teksty for co, _, _ in _znajdz(t, frazy, rodzaje)})
