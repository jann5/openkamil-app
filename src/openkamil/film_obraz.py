"""Obraz filmu: każde ujęcie (zdjęcie, slajd, klip, plansza z tekstem) umie podać klatkę dla dowolnej chwili.

Klatki powstają po jednej, więc w pamięci są najwyżej dwa ujęcia naraz: bieżące i to, z którego film przechodzi.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import obrazy
from openkamil.film_napisy import Napis
from openkamil.pamiec import BladPamieci
from openkamil.pliki import CZCIONKI

if TYPE_CHECKING:
    from PIL.Image import Image

FPS = 30
FORMATY = {"poziom": (1920, 1080), "pion": (1080, 1920), "kwadrat": (1080, 1080)}
NAJAZD = 1.09  # tyle zbliżenia w trakcie ujęcia ze zdjęciem
MAX_UCIECIE = 0.28  # zdjęcie traci najwyżej tyle, żeby wypełnić kadr; więcej: całe na rozmytym tle
WIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".3gp", ".mpg", ".mpeg", ".wmv", ".mts", ".m2ts"}
KODEK = (
    "nie umiem odczytać obrazu z „{}”{}. Zapisz film jako MP4 (H.264): na Macu QuickTime, Plik, Eksportuj jako; na "
    "stronach z filmami wybierz MP4 przy pobieraniu"
)


def czcionka(rozmiar: float, gruba: bool = True):  # noqa: ANN201 - ImageFont
    from PIL import ImageFont

    return ImageFont.truetype(str(CZCIONKI / f"DejaVuSans{'-Bold' if gruba else ''}.ttf"), max(8, round(rozmiar)))


def otworz_obraz(p: Path, bok: int) -> Image:
    """Zdjęcie w kolorze, obrócone tak, jak je widać, z dłuższym bokiem do `bok`."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with p.open("rb") as f:
            heic = obrazy.rozszerzenie(f.read(16)) == ".heic"
        img = obrazy._heic(p) if heic or p.suffix.lower() in obrazy.HEIC else Image.open(p)  # noqa: SLF001
        if img.width * img.height > obrazy.MAX_PIKSELI:
            raise BladPamieci(f"obraz „{p.name}” ma {img.width}×{img.height} px, za dużo, żeby go otworzyć")
        if img.format == "JPEG":
            img.draft("RGB", (bok, bok))
        if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        img = obrazy.osiem_bitow(ImageOps.exif_transpose(img)).convert("RGB")
        img.thumbnail((bok, bok), Image.Resampling.LANCZOS)
        return img
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BladPamieci(
            f"obrazu „{p.name}” nie udało się otworzyć (może jest uszkodzony); {obrazy.INNY_FORMAT}"
        ) from None


def strony(plik: Path, numery: list[int] | None, rozmiar: tuple[int, int], tmp: Path) -> tuple[list[Path], int]:
    """Strony PDF, prezentacji albo dokumentu jako obrazy PNG; (pliki po kolei, ile stron ma całość)."""
    from openkamil import na_pdf, podglad_plikow

    k = Path(tempfile.mkdtemp(prefix="strony-", dir=tmp))
    zrodlo = plik
    if plik.suffix.lower() != ".pdf":
        try:
            zrodlo = na_pdf.zamien([plik], k, do_wgladu=True).pliki[plik]
        except BladPamieci:
            if plik.suffix.lower() != ".pptx":
                raise
            return _slajdy(plik, numery, k)
    with podglad_plikow._PDFIUM:  # noqa: SLF001
        pdf = podglad_plikow._otworz_pdf(zrodlo)  # noqa: SLF001
        try:
            pdf.init_forms()
            n = len(pdf)
            wynik = []
            for nr in _wybrane(plik, numery, n):
                s = pdf[nr - 1]
                szer, wys = s.get_size()
                skala = min(rozmiar[0] / max(szer, 1), rozmiar[1] / max(wys, 1))
                cel = k / f"strona{nr}.png"
                s.render(scale=skala).to_pil().convert("RGB").save(cel, compress_level=1)
                s.close()
                wynik.append(cel)
            return wynik, n
        finally:
            pdf.close()


def _wybrane(plik: Path, numery: list[int] | None, n: int) -> list[int]:
    if zle := [x for x in numery or [] if not 1 <= x <= n]:
        raise BladPamieci(f"„{plik.name}” nie ma strony {zle[0]}: ma ich {n}")
    return numery or list(range(1, n + 1))


def _slajdy(plik: Path, numery: list[int] | None, k: Path) -> tuple[list[Path], int]:
    """Prezentacja na Macu bez programu biurowego: slajdy rysuje system, po sześć naraz."""
    from openkamil import podglad_plikow

    if not podglad_plikow.umie(plik):
        raise BladPamieci(
            f"na tym komputerze nie ma czym narysować „{plik.name}”. Zapisz ją jako PDF i podaj PDF, slajdy będą te same"
        )
    n = podglad_plikow._slajdy_mac(plik, [1], Path(tempfile.mkdtemp(dir=k)), 200).wszystkich or 1  # noqa: SLF001
    ktore = _wybrane(plik, numery, n)
    wynik: dict[int, Path] = {}
    for i in range(0, len(ktore), podglad_plikow.NA_ARKUSZU):
        r = podglad_plikow._slajdy_mac(  # noqa: SLF001
            plik, ktore[i : i + podglad_plikow.NA_ARKUSZU], Path(tempfile.mkdtemp(dir=k)), 1920
        )
        for nr, img in zip(r.numery, r.obrazy, strict=True):
            wynik[nr] = k / f"strona{nr}.png"
            img.convert("RGB").save(wynik[nr], compress_level=1)
    return [wynik[nr] for nr in ktore], n


# --- kadr ----------------------------------------------------------------------------------------------------------------
def wypelnia(szer: float, wys: float, cel: tuple[int, int]) -> bool:
    """Czy obraz może wypełnić kadr, tracąc najwyżej `MAX_UCIECIE` swojej treści."""
    a, b = szer / max(wys, 1), cel[0] / cel[1]
    return 1 - min(a, b) / max(a, b) <= MAX_UCIECIE


def wypelnij(img: Image, cel: tuple[int, int]) -> Image:
    from PIL import Image as Im
    from PIL import ImageOps

    # Przycinamy raczej dół niż górę: tam są twarze.
    return ImageOps.fit(img, cel, Im.Resampling.LANCZOS, centering=(0.5, 0.38))


def na_tle(img: Image, cel: tuple[int, int]) -> Image:
    """Cały obraz w kadrze, a wokół jego własne rozmyte tło zamiast czarnych pasów."""
    from PIL import ImageOps

    kadr = tlo(img, cel)
    caly = ImageOps.contain(img, cel)
    kadr.paste(caly, ((cel[0] - caly.width) // 2, (cel[1] - caly.height) // 2))
    return kadr


def tlo(img: Image, cel: tuple[int, int]) -> Image:
    from PIL import ImageEnhance, ImageFilter, ImageOps

    male = ImageOps.fit(img, (max(16, cel[0] // 12), max(16, cel[1] // 12)))
    male = ImageEnhance.Brightness(male.filter(ImageFilter.GaussianBlur(6))).enhance(0.6)
    return male.resize(cel)


# --- ujęcia --------------------------------------------------------------------------------------------------------------
class Nieruchome:
    """Zdjęcie, slajd albo plansza. `ruch`: 1 zbliżenie, −1 oddalenie, 0 bez ruchu."""

    def __init__(self, img: Image, cel: tuple[int, int], sekundy: float, *, ruch: int = 0, caly: bool = False) -> None:
        wypelni = not caly and wypelnia(*img.size, cel)
        self._cel, self._ruch, self._s = cel, ruch if wypelni else 0, max(sekundy, 0.1)
        wiekszy = (round(cel[0] * NAJAZD), round(cel[1] * NAJAZD))
        self._img = wypelnij(img, wiekszy if self._ruch else cel) if wypelni else na_tle(img, cel)

    def klatka(self, t: float) -> Image:
        if not self._ruch:
            return self._img
        from PIL import Image as Im

        u = min(1.0, max(0.0, t / self._s))
        if self._ruch < 0:
            u = 1 - u
        w, h = self._img.size
        dx, dy = u * (w - self._cel[0]) / 2, u * (h - self._cel[1]) / 2
        return self._img.resize(self._cel, Im.Resampling.BILINEAR, box=(dx, dy, w - dx, h - dy))

    def zamknij(self) -> None:
        pass


class Klip:
    """Film źródłowy od sekundy `od` do `do`. Gdy ujęcie trwa dłużej, zostaje ostatnia klatka tego kawałka."""

    def __init__(
        self, plik: Path, cel: tuple[int, int], od: float = 0.0, do: float | None = None, *, caly: bool = False
    ) -> None:
        import av

        self._cel, self._od, self._do, self._caly = cel, od, do, caly
        try:
            self._k = av.open(str(plik), metadata_errors="ignore")
            self._s = self._k.streams.video[0]
        except Exception:  # noqa: BLE001
            raise BladPamieci(KODEK.format(plik.name, "")) from None
        self._s.thread_type = "AUTO"
        if od > 0.5 and self._s.time_base:
            self._k.seek(int(od / self._s.time_base) + (self._s.start_time or 0), stream=self._s)
        self._poczatek = float((self._s.start_time or 0) * self._s.time_base) if self._s.time_base else 0.0
        self._ramki = self._k.decode(self._s)
        self._teraz: Image | None = None
        self._surowa: Any = None
        self._nastepna: Any = self._wez()
        self._tlo: Image | None = None
        if self._nastepna is None:
            self.zamknij()
            raise BladPamieci(KODEK.format(plik.name, f" (kodek {self._s.codec_context.name})"))

    def _wez(self) -> Any:
        try:
            return next(self._ramki)
        except StopIteration:
            return None
        except Exception:  # noqa: BLE001 - urwany plik: zostaje ostatnia dobra klatka
            return None

    def klatka(self, t: float) -> Image:
        szukany = self._od + t + 0.5 / FPS
        if self._do is not None:
            szukany = min(szukany, max(self._od, self._do - 0.5 / FPS))
        while self._nastepna is not None:
            kiedy = (self._nastepna.time or 0.0) - self._poczatek
            if kiedy > szukany and self._surowa is not None:
                break
            self._surowa, self._teraz = self._nastepna, None
            self._nastepna = self._wez()
            if kiedy > szukany:
                break
        if self._teraz is None:
            self._teraz = self._kadr(self._surowa)
        return self._teraz

    def _kadr(self, f: Any) -> Image:
        szer, wys = wymiary(self._s, f)
        obrot = obrocony(f)
        w, h = (wys, szer) if obrot in (90, 270) else (szer, wys)  # tak, jak widać na ekranie
        pelny = not self._caly and wypelnia(w, h, self._cel)
        skala = (max if pelny else min)(self._cel[0] / w, self._cel[1] / h)
        nw, nh = max(2, round(w * skala)), max(2, round(h * skala))
        a, b = (nh, nw) if obrot in (90, 270) else (nw, nh)
        img = f.reformat(width=a, height=b, format="rgb24").to_image()
        if obrot:
            img = img.rotate(obrot, expand=True)
        if pelny:
            x, y = (img.width - self._cel[0]) // 2, (img.height - self._cel[1]) // 2
            return img.crop((x, y, x + self._cel[0], y + self._cel[1]))
        if self._tlo is None:
            self._tlo = tlo(img, self._cel)
        kadr = self._tlo.copy()
        kadr.paste(img, ((self._cel[0] - img.width) // 2, (self._cel[1] - img.height) // 2))
        return kadr

    def zamknij(self) -> None:
        self._ramki = iter(())
        self._k.close()


def obrocony(f: Any) -> int:
    """O ile stopni w lewo obrócić klatkę z telefonu, żeby stała prosto."""
    return int(round((getattr(f, "rotation", 0) or 0) / 90) * 90) % 360


def wymiary(s: Any, f: Any) -> tuple[int, int]:
    """Wymiary klatki po uwzględnieniu niekwadratowych pikseli (stare kamery, nagrania z telewizji)."""
    sar = s.codec_context.sample_aspect_ratio
    return (round(f.width * float(sar)) if sar and 0.2 < float(sar) < 5 else f.width), f.height


# --- tekst ---------------------------------------------------------------------------------------------------------------
def lam(tekst: str, font: Any, szer: float) -> list[str]:
    """Wiersze podobnej długości, żeby pod spodem nie zostawało jedno słowo."""
    wiersze = _lam(tekst, font, szer)
    if len(wiersze) < 2:
        return wiersze
    malo, duzo = szer * 0.4, szer
    while duzo - malo > szer * 0.02:
        srodek = (malo + duzo) / 2
        proba = _lam(tekst, font, srodek)
        if len(proba) == len(wiersze):
            wiersze, duzo = proba, srodek
        else:
            malo = srodek
    return wiersze


def _slowa(akapit: str) -> list[str]:
    """Jednoliterowe „i”, „w”, „z” trzymają się następnego słowa."""
    wynik: list[str] = []
    for s in akapit.split():
        if wynik and len(wynik[-1].rpartition(" ")[2]) == 1 and wynik[-1][-1].isalpha():
            wynik[-1] += f" {s}"
        else:
            wynik.append(s)
    return wynik


def _lam(tekst: str, font: Any, szer: float) -> list[str]:
    wiersze: list[str] = []
    for akapit in tekst.split("\n"):
        biezacy = ""
        for s in _slowa(akapit):
            while font.getlength(s) > szer and len(s) > 1:  # słowo szersze niż ekran, np. adres strony
                ile = next(i for i in range(len(s), 0, -1) if i == 1 or font.getlength(s[:i]) <= szer)
                if biezacy:
                    wiersze.append(biezacy)
                    biezacy = ""
                wiersze.append(s[:ile])
                s = s[ile:]
            proba = f"{biezacy} {s}".strip()
            if biezacy and font.getlength(proba) > szer:
                wiersze.append(biezacy)
                biezacy = s
            else:
                biezacy = proba
        wiersze.append(biezacy)
    return wiersze


def _zmiesc(tekst: str, rozmiar: float, szer: float, wys: float, gruba: bool) -> tuple[Any, list[str], float]:
    """Największa czcionka do `rozmiar`, przy której tekst mieści się w polu."""
    while True:
        f = czcionka(rozmiar, gruba)
        wiersze, wiersz = lam(tekst, f, szer), rozmiar * 1.28
        if len(wiersze) * wiersz <= wys or rozmiar <= 20:
            return f, wiersze, wiersz
        rozmiar *= 0.92


def kolor(x: str, domyslny: str) -> tuple[int, int, int]:
    from PIL import ImageColor

    try:
        return ImageColor.getrgb(x or domyslny)[:3]
    except ValueError:
        raise BladPamieci(f"kolor „{x}”: podaj np. #0B7A4B") from None


def plansza(tekst: str, cel: tuple[int, int], tlo_koloru: str = "") -> Image:
    """Tekst na jednolitym tle: pierwszy wiersz to tytuł, dalsze są mniejsze."""
    from PIL import Image as Im
    from PIL import ImageDraw

    barwa = kolor(tlo_koloru, "#14213D")
    jasne = (barwa[0] * 299 + barwa[1] * 587 + barwa[2] * 114) / 1000 > 150
    pismo = (20, 24, 33) if jasne else (255, 255, 255)
    img = Im.new("RGB", cel, barwa)
    rys = ImageDraw.Draw(img)
    tytul, _, reszta = tekst.strip().partition("\n")
    podstawa, szer = min(cel), cel[0] * 0.82
    ft, wt, ht = _zmiesc(tytul, podstawa * 0.083, szer, cel[1] * (0.4 if reszta.strip() else 0.75), True)
    fr, wr, hr = _zmiesc(reszta.strip(), podstawa * 0.046, szer, cel[1] * 0.42, False)
    if not reszta.strip():
        wr = []
    odstep = podstawa * 0.035 if wr else 0
    y = (cel[1] - (len(wt) * ht + odstep + len(wr) * hr)) / 2
    for wiersze, font, wys in ((wt, ft, ht), (wr, fr, hr)):
        for w in wiersze:
            rys.text((cel[0] / 2, y + wys / 2), w, font=font, fill=pismo, anchor="mm")
            y += wys
        y += odstep
    return img


class Nakladki:
    """Podpis ujęcia i napisy lektora, rysowane raz i wklejane w kolejne klatki."""

    def __init__(self, cel: tuple[int, int], napisy: list[Napis]) -> None:
        self._cel, self._napisy, self._nr = cel, napisy, 0
        self._gotowe: tuple[str, Any] | None = None
        self._podpisy: tuple[str, Any] | None = None

    def napis(self, t: float) -> str:
        while self._nr < len(self._napisy) and self._napisy[self._nr].do <= t:
            self._nr += 1
        if self._nr < len(self._napisy) and self._napisy[self._nr].od <= t:
            return self._napisy[self._nr].tekst
        return ""

    def naloz(self, img: Image, napis: str, podpis: str) -> Image:
        if not napis and not podpis:
            return img
        img = img.copy()
        dol = self._cel[1] * (0.955 if self._cel[0] >= self._cel[1] else 0.86)  # w pionie dół zasłaniają przyciski
        if napis:
            if self._gotowe is None or self._gotowe[0] != napis:
                self._gotowe = (napis, self._pasek(napis, 0.043, False))
            p = self._gotowe[1]
            img.paste(p, ((self._cel[0] - p.width) // 2, round(dol) - p.height), p)
        if podpis:
            if self._podpisy is None or self._podpisy[0] != podpis:
                self._podpisy = (podpis, self._pasek(podpis, 0.056, True))
            p = self._podpisy[1]
            img.paste(p, ((self._cel[0] - p.width) // 2, round(self._cel[1] * 0.07)), p)
        return img

    def _pasek(self, tekst: str, wielkosc: float, tytul: bool) -> Any:
        from PIL import Image as Im
        from PIL import ImageDraw

        rozmiar = min(self._cel) * wielkosc
        szer = self._cel[0] * (0.8 if self._cel[0] >= self._cel[1] else 0.86)
        f, wiersze, wys = _zmiesc(tekst, rozmiar, szer, self._cel[1] * 0.25, True)
        margines = round(rozmiar * 0.5)
        w = round(max(f.getlength(x) for x in wiersze)) + 2 * margines
        h = round(len(wiersze) * wys + margines)
        img = Im.new("RGBA", (w, h), (0, 0, 0, 0))
        rys = ImageDraw.Draw(img)
        rys.rounded_rectangle((0, 0, w - 1, h - 1), rozmiar * 0.35, fill=(12, 16, 26, 200 if tytul else 175))
        for i, x in enumerate(wiersze):
            rys.text((w / 2, margines / 2 + (i + 0.5) * wys), x, font=f, fill="white", anchor="mm")
        return img


def bez_znakow(tekst: str) -> str:
    """Znaki, których czcionka filmu nie ma (np. część emoji): zamiast nich widać by było puste kwadraty."""
    f = czcionka(20)
    pusty = f.getmask("\U0010ffff")
    brak = {
        c
        for c in set(tekst)
        if not c.isspace() and f.getmask(c).size == pusty.size and bytes(f.getmask(c)) == bytes(pusty)
    }
    return "".join(sorted(brak))
