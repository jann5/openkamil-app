"""Zdjęcia i obrazy od ludzi (zrzuty ekranu, faktury, paragony, wykresy, tablice) w postaci, którą model widzi.

Obraz dochodzi do modelu na dwa sposoby, oba po tej samej obróbce (`przygotuj`):
- Na start zlecenia obrazy z wiadomości idą razem z poleceniem (`na_start`). Codex dostaje ścieżki kopii w katalogu pracy
  (`codex exec --image=<plik>`), a Claude Code bloki obrazu w treści wiadomości (`--input-format stream-json`). Inny
  dostawca dostaje tylko dopisek z nazwami i otwiera obraz narzędziem.
- W trakcie pracy `plik_czytaj` oddaje obraz w wyniku narzędzia (MCP, blok `image`), np. obraz z wcześniejszej
  wiadomości albo taki, który nie zmieścił się na start.

Obróbka: obrót według EXIF, pierwsza klatka animacji (GIF, WEBP), HEIC na JPG, dłuższy bok najwyżej 2000 px i plik
najwyżej 3,5 MB (API przyjmuje 5 MB po base64). JPG i PNG, które już mieszczą się w tych granicach, idą bez zmian.
"""

from __future__ import annotations

import io
import shutil
import subprocess  # noqa: S404 - tylko sips na macOS, stałe argv
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from openkamil import nazwy_plikow, pliki_rozmowy
from openkamil.pamiec import BladPamieci

OBRAZY = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif", ".tif", ".tiff", ".bmp"}
HEIC = {".heic", ".heif"}
MAX_BOK = 2000
MAX_BAJTOW = 3_500_000
MAX_PIKSELI = 60_000_000  # 48 Mpx z aparatu telefonu jeszcze tak; więcej to zwykle nie zdjęcie, tylko pułapka na RAM
MAX_ROZMIAR_PLIKU = 20 * 1024 * 1024
NA_START = 4  # tyle obrazów z wiadomości idzie od razu z poleceniem; resztę model otwiera przez plik_czytaj
KATALOG = "obrazy"  # kopie dla CLI w katalogu pracy zlecenia
_BRANDY_HEIC = (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1")
INNY_FORMAT = "poproś o JPG albo PNG (wystarczy zrzut ekranu tego obrazu)"


def obraz(p: Path | str) -> bool:
    return Path(p).suffix.lower() in OBRAZY


def rozszerzenie(dane: bytes) -> str | None:
    """Rozszerzenie po pierwszych bajtach pliku (Teams wysyła obrazy z wiadomości bez nazwy)."""
    if dane[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if dane[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if dane[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if dane[:4] == b"RIFF" and dane[8:12] == b"WEBP":
        return ".webp"
    if dane[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tiff"
    if dane[:2] == b"BM" and dane[6:10] == bytes(4):
        return ".bmp"
    if dane[4:8] == b"ftyp" and dane[8:12] in _BRANDY_HEIC:
        return ".heic"
    return None


@dataclass(frozen=True)
class Obraz:
    nazwa: str
    dane: bytes
    mime: str
    szer: int
    wys: int
    oryg_szer: int
    oryg_wys: int
    zmiany: tuple[str, ...] = ()

    @property
    def rozszerzenie(self) -> str:
        return ".png" if self.mime == "image/png" else ".jpg"

    def opis(self) -> str:
        t = f"{self.nazwa}, {self.szer}×{self.wys} px"
        if max(self.szer, self.wys) < max(self.oryg_szer, self.oryg_wys):
            t += f", pomniejszony z {self.oryg_szer}×{self.oryg_wys} px"
        return t + (f"; {', '.join(self.zmiany)}" if self.zmiany else "")


def osiem_bitow(img):  # noqa: ANN001, ANN201 - obraz Pillow
    """Szarość 16-bitowa (skaner, zdjęcie medyczne) w zwykłych 8 bitach. Samo `convert` robi z niej prawie białą kartkę."""
    if not img.mode.startswith("I;16"):
        return img
    return img.convert("I").point(lambda x: x / 256).convert("L")


def _heic(p: Path):  # noqa: ANN202 - obraz Pillow
    from PIL import Image

    try:
        from pillow_heif import register_heif_opener
    except ImportError:
        pass
    else:
        register_heif_opener()
        return Image.open(p)
    sips = shutil.which("sips") if sys.platform == "darwin" else None
    if sips is None:
        raise BladPamieci(f"zdjęcia HEIC „{p.name}” nie umiem tu zamienić na JPG; {INNY_FORMAT}")
    with tempfile.TemporaryDirectory(prefix="heic-") as tmp:
        cel = Path(tmp) / "obraz.jpg"
        try:
            subprocess.run(  # noqa: S603 - stałe argv, ścieżki z katalogu zlecenia
                [sips, "-s", "format", "jpeg", str(p), "--out", str(cel)],
                capture_output=True,
                timeout=60,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            raise BladPamieci(f"zdjęcia HEIC „{p.name}” nie udało się zamienić na JPG; {INNY_FORMAT}") from None
        img = Image.open(io.BytesIO(cel.read_bytes()))
        img.load()
        return img


def _zakoduj(img, przezroczysty: bool) -> tuple[bytes, str]:  # noqa: ANN001
    from PIL import Image

    if przezroczysty:
        b = io.BytesIO()
        img.save(b, "PNG", optimize=True)
        if b.tell() <= MAX_BAJTOW:
            return b.getvalue(), "image/png"
        tlo = Image.new("RGB", img.size, (255, 255, 255))
        tlo.paste(img, mask=img.getchannel("A"))
        img = tlo
    elif img.mode != "RGB":
        img = img.convert("RGB")
    while True:
        for jakosc in (85, 72, 60):
            b = io.BytesIO()
            img.save(b, "JPEG", quality=jakosc, optimize=True)
            if b.tell() <= MAX_BAJTOW:
                return b.getvalue(), "image/jpeg"
        if max(img.size) <= 500:
            return b.getvalue(), "image/jpeg"
        img = img.resize((max(1, img.width * 3 // 4), max(1, img.height * 3 // 4)), Image.Resampling.LANCZOS)


def zrzut_dla_modelu(dane: bytes) -> tuple[bytes, str]:
    """Zrzut PNG (np. karty na ekranie Retina, 2560 px i więcej) w granicach obrazu dla modelu: dłuższy bok najwyżej
    MAX_BOK, plik najwyżej MAX_BAJTOW. Mieszczący się albo nieczytelny zrzut idzie bez zmian (PNG)."""
    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(dane))
        if max(img.size) <= MAX_BOK and len(dane) <= MAX_BAJTOW:
            return dane, "image/png"
        img.load()
        img = img.convert("RGB")
        if max(img.size) > MAX_BOK:
            img.thumbnail((MAX_BOK, MAX_BOK), Image.Resampling.LANCZOS)
        b = io.BytesIO()
        img.save(b, "PNG", optimize=True)
        if b.tell() <= MAX_BAJTOW:
            return b.getvalue(), "image/png"
        return _zakoduj(img, False)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return dane, "image/png"


def do_odczytu(p: Path, bok: int):  # noqa: ANN201 - obraz Pillow
    """Cały obraz w szarości, tak jak widzi go człowiek, z dłuższym bokiem do `bok`: do rozpoznawania tekstu."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with p.open("rb") as f:
            heic = rozszerzenie(f.read(16)) == ".heic"
        img = _heic(p) if heic or p.suffix.lower() in HEIC else Image.open(p)
        if img.width * img.height > MAX_PIKSELI:
            raise BladPamieci(f"obraz „{p.name}” ma {img.width}×{img.height} px, za dużo, żeby go otworzyć")
        if img.format == "JPEG":
            img.draft("L", (bok, bok))
        if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:  # przezroczyste tło to biała kartka
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        img = osiem_bitow(ImageOps.exif_transpose(img)).convert("L")
        img.thumbnail((bok, bok), Image.Resampling.LANCZOS)
        return img
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BladPamieci(f"obrazu „{p.name}” nie udało się otworzyć (może jest uszkodzony); {INNY_FORMAT}") from None


def przygotuj(p: Path) -> Obraz:
    """Obraz gotowy dla modelu (JPG albo PNG w granicach). Błąd mówi po ludzku, co nie tak i co dalej."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    roz = p.suffix.lower()
    if roz not in OBRAZY:
        raise BladPamieci(f"„{p.name}” to nie obraz; obrazy to {', '.join(sorted(OBRAZY))}")
    rozmiar = p.stat().st_size
    if rozmiar > MAX_ROZMIAR_PLIKU:
        raise BladPamieci(f"obraz „{p.name}” ma ponad 20 MB; poproś o mniejszy plik")
    zmiany: list[str] = []
    try:
        with p.open("rb") as f:
            poczatek = f.read(16)
        if roz in HEIC or rozszerzenie(poczatek) == ".heic":
            img = _heic(p)
            zmiany.append("HEIC zamieniony na JPG")
        else:
            img = Image.open(p)
        if img.width * img.height > MAX_PIKSELI:
            raise BladPamieci(
                f"obraz „{p.name}” ma {img.width}×{img.height} px, za dużo, żeby go otworzyć; poproś o mniejszy"
            )
        oryg = img.size
        format_ = img.format
        klatki = getattr(img, "n_frames", 1)
        orientacja = img.getexif().get(0x0112, 1)
        if (
            format_ in ("JPEG", "PNG")
            and klatki == 1
            and orientacja == 1
            and max(oryg) <= MAX_BOK
            and rozmiar <= MAX_BAJTOW
            and not zmiany
        ):
            mime = "image/jpeg" if format_ == "JPEG" else "image/png"
            return Obraz(p.name, p.read_bytes(), mime, *oryg, *oryg)
        if klatki > 1:
            img.seek(0)
            zmiany.append(
                f"strona 1 z {klatki}; wszystkie obejrzysz, gdy zrobisz z niego PDF przez pdf_strony"
                if format_ == "TIFF"
                else f"pierwsza klatka z {klatki}"
            )
        if format_ == "JPEG":
            img.draft("RGB", (MAX_BOK, MAX_BOK))  # dekodowanie od razu w mniejszej skali: mniej RAM przy 48 Mpx
        img.load()
        if orientacja != 1:
            img = ImageOps.exif_transpose(img)
            zmiany.append("obrócony według EXIF")
        przezroczysty = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
        img = osiem_bitow(img).convert("RGBA" if przezroczysty else "RGB")
        if max(img.size) > MAX_BOK:
            img.thumbnail((MAX_BOK, MAX_BOK), Image.Resampling.LANCZOS)
        dane, mime = _zakoduj(img, przezroczysty)
    except BladPamieci:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BladPamieci(f"obrazu „{p.name}” nie udało się otworzyć (może jest uszkodzony); {INNY_FORMAT}") from None
    return Obraz(p.name, dane, mime, img.width, img.height, *oryg, tuple(zmiany))


@dataclass
class NaStart:
    """Obrazy z wiadomości dołączone do polecenia (kopie w katalogu pracy) i to, czego nie dołączono."""

    dolaczone: list[tuple[Path, Obraz]] = field(default_factory=list)
    pozostale: list[str] = field(default_factory=list)  # obrazy ponad NA_START: model otworzy je przez plik_czytaj
    bledy: list[str] = field(default_factory=list)
    wczesniejsze: frozenset[str] = frozenset()  # obrazy z wcześniejszych wiadomości, nie z tej

    @property
    def sciezki(self) -> tuple[str, ...]:
        return tuple(str(s) for s, _ in self.dolaczone)

    def dopisek(self, *, dolaczone_widac: bool, narzedzia: bool) -> str:
        """Dopisek do polecenia: które obrazy model widzi, gdzie leżą kopie i jak otworzyć resztę."""
        linie = []
        if self.dolaczone and dolaczone_widac:
            nowe = [o.opis() for _, o in self.dolaczone if o.nazwa not in self.wczesniejsze]
            dawne = [o.opis() for _, o in self.dolaczone if o.nazwa in self.wczesniejsze]
            if nowe:
                linie.append("Obrazy z tej wiadomości są dołączone do niej i widzisz je: " + "; ".join(nowe) + ".")
            if dawne:
                linie.append(
                    ("Po nich widzisz" if nowe else "Widzisz")
                    + " obrazy z wcześniejszych wiadomości tej rozmowy: "
                    + "; ".join(dawne)
                    + "."
                )
            linie[-1] += f" Kopie leżą w katalogu pracy w folderze {KATALOG}/."
        reszta = ([o.nazwa for _, o in self.dolaczone] if not dolaczone_widac else []) + self.pozostale
        if reszta and narzedzia:
            linie.append(f"Obrazy {', '.join(reszta)}: otwórz je plik_czytaj z nazwą pliku, obraz przyjdzie w wyniku.")
        linie += self.bledy
        return ("\n\n" + "\n".join(linie)) if linie else ""


def na_start(wejscie: Path | None, cwd: Path, ile: int = NA_START) -> NaStart:
    """Obrazy z katalogu wejścia zlecenia (z tej wiadomości, potem od najnowszego) jako gotowe kopie w `cwd/obrazy/`."""
    w = NaStart()
    if wejscie is None or not wejscie.is_dir():
        return w
    if (podzial := pliki_rozmowy.podziel(wejscie)) is not None:
        w.wczesniejsze = frozenset(n for n, _ in podzial.wczesniejsze)
    pliki = sorted(
        (p for p in wejscie.iterdir() if p.is_file() and not p.is_symlink() and obraz(p)),
        key=lambda p: (p.name in w.wczesniejsze, -p.stat().st_mtime, p.name),
    )
    zajete: set[str] = set()
    for p in pliki:
        if len(w.dolaczone) >= ile:
            w.pozostale.append(p.name)
            continue
        try:
            o = przygotuj(p)
        except BladPamieci as e:
            w.bledy.append(f"Nie otworzyłem obrazu: {e}.")
            continue
        nazwa, nr = p.stem + o.rozszerzenie, 2
        while nazwy_plikow.klucz(nazwa) in zajete:
            nazwa, nr = f"{p.stem}-{nr}{o.rozszerzenie}", nr + 1
        zajete.add(nazwy_plikow.klucz(nazwa))
        cel = cwd / KATALOG / nazwa
        cel.parent.mkdir(parents=True, exist_ok=True)
        cel.write_bytes(o.dane)
        w.dolaczone.append((cel, o))
    return w
