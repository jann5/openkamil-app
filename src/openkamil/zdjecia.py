"""Wiele zdjęć naraz: wymiar, kwadrat, logo albo napis, format, waga pliku i nazwy z datą zrobienia.

Zdjęcia od człowieka zostają bez zmian. Jedno uszkodzone zdjęcie nie zatrzymuje reszty: jest w pominiętych z powodem.
"""

from __future__ import annotations

import fnmatch
import io
import math
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import nazwy_plikow, obrazy, rodzaje_plikow, seria, strony_pdf
from openkamil import pliki as pl
from openkamil.pamiec import BladPamieci

RODZAJE = obrazy.OBRAZY
MAX_ZDJEC = 300
MAX_BOK = 10_000
MAX_LOGO = 1600  # dłuższy bok logo w pamięci; większe i tak jest zmniejszane
FORMATY = {"jpg": ("JPEG", ".jpg"), "png": ("PNG", ".png"), "webp": ("WEBP", ".webp")}
JAK = ("całe z tłem", "przytnij", "bez tła")
MIEJSCA = {
    "góra lewo": (0.0, 0.0),
    "góra środek": (0.5, 0.0),
    "góra prawo": (1.0, 0.0),
    "środek": (0.5, 0.5),
    "dół lewo": (0.0, 1.0),
    "dół środek": (0.5, 1.0),
    "dół prawo": (1.0, 1.0),
}
WSZEDZIE = "wszędzie"
KADRY = {"środek": (0.5, 0.5), "góra": (0.5, 0.0), "dół": (0.5, 1.0), "lewo": (0.0, 0.5), "prawo": (1.0, 0.5)}
KOLORY = {
    "biały": (255, 255, 255),
    "czarny": (0, 0, 0),
    "szary": (128, 128, 128),
    "jasnoszary": (240, 240, 240),
    "kremowy": (255, 250, 235),
    "beżowy": (238, 226, 204),
    "czerwony": (200, 30, 30),
    "zielony": (30, 130, 60),
    "niebieski": (30, 80, 180),
    "granatowy": (20, 35, 80),
    "żółty": (250, 205, 40),
    "różowy": (245, 170, 195),
}
PRZEZROCZYSTE = "przezroczyste"
JAKOSCI = (90, 85, 80, 74, 67, 60, 52, 45)
_DATA_W_NAZWIE = re.compile(r"(?<!\d)(20[0-4]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)")
_POLE = re.compile(r"\{([^{}]*)\}")
POLA = ("nazwa", "nr", "data", "godzina")


@dataclass(frozen=True)
class Znak:
    """Logo z pliku albo napis na zdjęciu."""

    logo: Path | None = None
    napis: str = ""
    gdzie: str = "dół prawo"
    szerokosc: float = 20  # procent szerokości zdjęcia
    krycie: float = 100
    bez_tla: bool = False


@dataclass(frozen=True)
class Zmiana:
    szer: int | None = None
    wys: int | None = None
    jak: str = JAK[0]
    kadr: str = "środek"
    tlo: str = "biały"
    obrot: int = 0
    znak: Znak | None = None
    format: str = ""
    limit: int = 0  # bajty
    bez_danych: bool = False

    @property
    def rusza_obraz(self) -> bool:
        return bool(self.szer or self.wys or self.obrot or self.znak or self.format or self.limit or self.bez_danych)


@dataclass
class Zdjecie:
    plik: Path
    zrodlo: str
    szer: int
    wys: int


@dataclass
class Wynik:
    zdjecia: list[Zdjecie] = field(default_factory=list)
    pominiete: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)
    paczka: Path | None = None


def kolor(opis: str) -> tuple[int, int, int] | None:
    """Kolor po polsku, po angielsku albo #RRGGBB; None to przezroczyste."""
    from PIL import ImageColor

    t = opis.strip().casefold()
    if t.startswith("przezrocz"):
        return None
    for nazwa, rgb in KOLORY.items():
        if t.rstrip("yiea") == nazwa.rstrip("yiea"):  # biały, białe, biała; niebieski, niebieskie
            return rgb
    try:
        return ImageColor.getrgb(t if not re.fullmatch(r"[0-9a-f]{6}", t) else f"#{t}")[:3]
    except ValueError:
        raise BladPamieci(f"tlo: {', '.join(KOLORY)}, {PRZEZROCZYSTE} albo kod, np. #F5F5F5") from None


# --- które zdjęcia -----------------------------------------------------------------------------------------------------


def wybierz(nazwy: list[str], katalogi: list[Path], wyniki: Path | None, poloz: Any) -> list[Path]:
    """Zdjęcia po nazwie, wzorze („*”, „*.heic”) albo z paczki ZIP. Wzór bierze zdjęcia od człowieka; własne gotowe pliki
    tylko wtedy, gdy innych nie ma, żeby drugi raz nie dokładać logo do zdjęcia, które już je ma."""
    wybrane: list[Path] = []
    for nazwa in nazwy:
        nazwa = str(nazwa or "").strip()
        if "*" in nazwa:
            pasuja = _wzor(nazwa, [k for k in katalogi if k != wyniki]) or _wzor(nazwa, katalogi)
            if not pasuja:
                raise BladPamieci(
                    f"żadne zdjęcie nie pasuje do „{nazwa}”; są: {', '.join(pl.lista(katalogi)[:40]) or 'brak plików'}"
                )
            wybrane += pasuja
            continue
        plik = pl.znajdz(nazwa, katalogi)
        if rodzaje_plikow.rodzaj(plik) == ".zip":
            wybrane += _z_paczki(plik, poloz)
        elif _zdjecie(plik):
            wybrane.append(plik)
        else:
            raise BladPamieci(f"„{plik.name}” to nie zdjęcie. Umiem JPG, PNG, WEBP, HEIC, GIF, TIFF i BMP")
    bez_powtorzen = list(dict.fromkeys(wybrane))
    if len(bez_powtorzen) > MAX_ZDJEC:
        raise BladPamieci(
            f"zdjęć jest {len(bez_powtorzen)}, a naraz robię do {MAX_ZDJEC}. Podaj je w częściach, np. wzorem „IMG_1*”"
        )
    return bez_powtorzen


def _zdjecie(p: Path) -> bool:
    return p.suffix.lower() in RODZAJE or rodzaje_plikow.rodzaj(p) in RODZAJE


def _wzor(wzor: str, katalogi: list[Path]) -> list[Path]:
    pasuja = [
        n for n in pl.lista(katalogi) if not n.startswith(".") and fnmatch.fnmatchcase(n.casefold(), wzor.casefold())
    ]
    znalezione = (pl.znajdz(n, katalogi) for n in sorted(pasuja, key=strony_pdf._naturalnie))
    return [p for p in znalezione if _zdjecie(p)]


def _z_paczki(plik: Path, poloz: Any) -> list[Path]:
    polozone: list[Path] = []

    def zapisz(nazwa: str, dane: bytes) -> str:
        nowa, folder = poloz(nazwa, dane)
        polozone.append(folder / nowa)
        return nowa

    opis = rodzaje_plikow.paczka(plik, zapisz)
    zdjecia = sorted((p for p in polozone if _zdjecie(p)), key=lambda p: strony_pdf._naturalnie(p.name))
    if not zdjecia:
        raise BladPamieci(f"w „{plik.name}” nie ma zdjęć. {opis[:300]}")
    return zdjecia


# --- jedno zdjęcie -----------------------------------------------------------------------------------------------------


def _otworz(plik: Path, bok: int | None = None) -> Any:
    """Zdjęcie postawione prosto, w zwykłych kolorach (sRGB), RGB albo RGBA. Duży JPG otwiera się od razu mniejszy."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with plik.open("rb") as f:
            poczatek = f.read(16)
        heic = plik.suffix.lower() in obrazy.HEIC or obrazy.rozszerzenie(poczatek) == ".heic"
        img = obrazy._heic(plik) if heic else Image.open(plik)
        if img.width * img.height > obrazy.MAX_PIKSELI:
            raise BladPamieci(f"ma {img.width}×{img.height} px, za dużo; poproś o mniejsze")
        if bok and img.format == "JPEG":
            img.draft("RGB", (bok, bok))
        profil = img.info.get("icc_profile")
        img = _srgb(img, profil)
        img.load()
        ImageOps.exif_transpose(img, in_place=True)  # bez kopii: 48 Mpx to 140 MB
        przezroczysty = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        img = obrazy.osiem_bitow(img)
        if img.mode != (tryb := "RGBA" if przezroczysty else "RGB"):
            img = img.convert(tryb)
        img.info.clear()  # miejsce, aparat, miniatura
        return img
    except BladPamieci:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise BladPamieci("nie da się otworzyć, plik jest uszkodzony; poproś o nie jeszcze raz") from e


def _srgb(img: Any, profil: bytes | None) -> Any:
    """Zdjęcia z telefonu mają szersze kolory (Display P3), a z drukarni CMYK: bez przeliczenia w sklepie są wyblakłe."""
    from PIL import ImageCms

    if not profil or img.mode not in ("RGB", "RGBA", "CMYK"):
        return img
    try:
        zrodlo = ImageCms.ImageCmsProfile(io.BytesIO(profil))
        if "srgb" in ImageCms.getProfileDescription(zrodlo).casefold():
            return img
        cel = "RGBA" if img.mode == "RGBA" else "RGB"
        exif = img.getexif()
        img = ImageCms.profileToProfile(img, zrodlo, ImageCms.createProfile("sRGB"), outputMode=cel)
        img.info["exif"] = exif.tobytes()  # obrót z EXIF jest jeszcze potrzebny
    except (ImageCms.PyCMSError, OSError, ValueError):
        pass
    return img


def _wymiar(img: Any, z: Zmiana) -> tuple[Any, bool]:
    """Zdjęcie w podanym wymiarze i czy trzeba było je powiększyć."""
    from PIL import Image

    if not (z.szer or z.wys):
        return img, False
    if not (z.szer and z.wys) or z.jak == "bez tła":
        skala = min((z.szer or math.inf) / img.width, (z.wys or math.inf) / img.height)
        if skala < 1:
            img = img.resize(
                (max(round(img.width * skala), 1), max(round(img.height * skala), 1)), Image.Resampling.LANCZOS
            )
        return img, False
    cel = (z.szer, z.wys)
    if z.jak == "przytnij":
        skala = max(z.szer / img.width, z.wys / img.height)
        w, h = z.szer / skala, z.wys / skala
        kx, ky = KADRY[z.kadr]
        x, y = (img.width - w) * kx, (img.height - h) * ky
        return img.resize(cel, Image.Resampling.LANCZOS, box=(x, y, x + w, y + h)), skala > 1.25
    skala = min(z.szer / img.width, z.wys / img.height)
    img = img.resize((max(round(img.width * skala), 1), max(round(img.height * skala), 1)), Image.Resampling.LANCZOS)
    rgb = kolor(z.tlo)
    plotno = Image.new("RGBA", cel, (0, 0, 0, 0)) if rgb is None else Image.new("RGB", cel, rgb)
    x, y = (z.szer - img.width) // 2, (z.wys - img.height) // 2
    plotno.paste(img, (x, y), img if img.mode == "RGBA" and rgb is not None else None)
    return plotno, skala > 1.25


def _bez_tla(img: Any) -> Any:
    """Logo bez jednolitego tła: znika tylko tło połączone z brzegiem, więc białe litery w środku znaku zostają."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    rgb = img.convert("RGB")
    rog = rgb.getpixel((0, 0))
    roznica = ImageChops.difference(rgb, Image.new("RGB", rgb.size, rog))
    r, g, b = roznica.split()
    odstep = ImageChops.lighter(ImageChops.lighter(r, g), b)
    tlo = odstep.point(lambda x: 255 if x <= 40 else 0)
    pole = Image.new("L", (rgb.width + 2, rgb.height + 2), 255)  # ramka łączy wszystkie brzegi w jedno tło
    pole.paste(tlo, (1, 1))
    ImageDraw.floodfill(pole, (0, 0), 128)
    maska = pole.crop((1, 1, rgb.width + 1, rgb.height + 1)).point(lambda x: 0 if x == 128 else 255)
    wynik = rgb.convert("RGBA")
    wynik.putalpha(maska.filter(ImageFilter.GaussianBlur(0.6)))
    return wynik


def _logo(znak: Znak, uwagi: list[str]) -> Any:
    """Logo gotowe do nakładania: bez pustych brzegów, żeby stało tam, gdzie ma stać."""
    from PIL import Image

    try:
        img = _otworz(znak.logo)
    except BladPamieci as e:
        raise BladPamieci(f"logo „{znak.logo.name}”: {e}") from e
    img.thumbnail((MAX_LOGO, MAX_LOGO), Image.Resampling.LANCZOS)
    if znak.bez_tla and (img.mode == "RGB" or img.getchannel("A").getextrema()[0] == 255):
        img = _bez_tla(img)
    elif img.mode == "RGB":
        uwagi.append(
            "Logo ma własne tło, więc na zdjęciu będzie prostokątem. Gdy to przeszkadza, zrób jeszcze raz z bez_tla."
        )
    img = img.convert("RGBA")
    ramka = img.getchannel("A").getbbox()
    if ramka is None:
        raise BladPamieci(f"logo „{znak.logo.name}” jest całe przezroczyste; poproś o inny plik")
    return img.crop(ramka)


def _napis(tekst: str, szer: int) -> Any:
    """Napis o podanej szerokości, biały z ciemną obwódką: czytelny na jasnym i ciemnym zdjęciu."""
    from PIL import Image, ImageDraw, ImageFont

    czcionka = str(pl.CZCIONKI / "DejaVuSans-Bold.ttf")
    proba = ImageFont.truetype(czcionka, 100)
    rozmiar = max(round(100 * szer / max(proba.getlength(tekst), 1)), 9)
    font, obwodka = ImageFont.truetype(czcionka, rozmiar), max(rozmiar // 18, 1)
    x0, y0, x1, y1 = font.getbbox(tekst, stroke_width=obwodka)
    img = Image.new("RGBA", (math.ceil(x1 - x0), math.ceil(y1 - y0)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text(
        (-x0, -y0), tekst, font=font, fill=(255, 255, 255, 255), stroke_width=obwodka, stroke_fill=(0, 0, 0, 170)
    )
    return img


def _naloz(img: Any, znak: Znak, logo: Any) -> Any:
    from PIL import Image

    szer = max(round(img.width * znak.szerokosc / 100), 8)
    if logo is not None:
        skala = min(szer / logo.width, img.height * 0.9 / logo.height)
        nakladka = logo.resize(
            (max(round(logo.width * skala), 1), max(round(logo.height * skala), 1)), Image.Resampling.LANCZOS
        )
    else:
        nakladka = _napis(znak.napis, szer)
    if znak.krycie < 100:
        nakladka.putalpha(nakladka.getchannel("A").point(lambda x: round(x * znak.krycie / 100)))
    if znak.gdzie == WSZEDZIE:
        nakladka = nakladka.rotate(30, Image.Resampling.BICUBIC, expand=True)
        krok_x, krok_y = max(round(nakladka.width * 1.25), 8), max(round(nakladka.height * 1.25), 8)
        for i, y in enumerate(range(-krok_y // 3, img.height, krok_y)):
            for x in range(-krok_x // 3 - (krok_x // 2 if i % 2 else 0), img.width, krok_x):
                _przyloz(img, nakladka, x, y)
    else:
        kx, ky = MIEJSCA[znak.gdzie]
        margines = round(min(img.size) * 0.03)
        x = margines + (img.width - 2 * margines - nakladka.width) * kx
        y = margines + (img.height - 2 * margines - nakladka.height) * ky
        _przyloz(img, nakladka, max(round(x), 0), max(round(y), 0))
    return img


def _przyloz(img: Any, nakladka: Any, x: int, y: int) -> None:
    """Nakładka tylko na swoim kawałku: kopia całego dużego zdjęcia zajęłaby setki MB."""
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + nakladka.width, img.width), min(y + nakladka.height, img.height)
    if x0 >= x1 or y0 >= y1:
        return
    kawalek = img.crop((x0, y0, x1, y1)).convert("RGBA")
    kawalek.alpha_composite(nakladka.crop((x0 - x, y0 - y, x1 - x, y1 - y)))
    img.paste(kawalek.convert(img.mode), (x0, y0))


def _zakoduj(img: Any, format_: str, jakosc: int) -> bytes:
    b = io.BytesIO()
    if format_ == "PNG":
        img.save(b, "PNG", optimize=True)
    elif format_ == "WEBP":
        img.save(b, "WEBP", quality=jakosc, method=4)
    else:
        duze = img.width * img.height > 16_000_000  # przy 48 Mpx lepsze pakowanie bierze kilkaset MB pamięci
        img.save(b, "JPEG", quality=jakosc, optimize=not duze, progressive=not duze)
    return b.getvalue()


def _do_limitu(img: Any, format_: str, z: Zmiana) -> tuple[bytes, Any]:
    """Zdjęcie w podanej wadze: najpierw mocniejsze pakowanie, a mniejszy wymiar tylko wtedy, gdy człowiek go nie podał."""
    from PIL import Image

    dane = _zakoduj(img, format_, JAKOSCI[0])
    if not z.limit or len(dane) <= z.limit:
        return dane, img
    staly = bool(z.szer and z.wys)
    while True:
        if format_ == "PNG":
            dane = _zakoduj(img.quantize(256, Image.Quantize.FASTOCTREE), format_, 0)
        else:
            for jakosc in JAKOSCI[1:]:
                dane = _zakoduj(img, format_, jakosc)
                if len(dane) <= z.limit or (not staly and jakosc < 65):
                    break
        if len(dane) <= z.limit or staly or max(img.size) <= 200:
            return dane, img
        skala = max(min(math.sqrt(z.limit / len(dane)) * 0.97, 0.92), 0.3)
        img = img.resize(
            (max(round(img.width * skala), 1), max(round(img.height * skala), 1)), Image.Resampling.LANCZOS
        )


def _format(plik: Path, z: Zmiana) -> tuple[str, str]:
    if z.format:
        return FORMATY[z.format]
    if z.tlo.casefold().startswith("przezrocz") and z.szer and z.wys and z.jak == JAK[0]:
        return FORMATY["png"]
    roz = obrazy.rozszerzenie(plik.read_bytes()[:16]) or plik.suffix.lower()
    return FORMATY.get(roz.lstrip("."), FORMATY["png"] if roz == ".gif" else FORMATY["jpg"])


def _zrob_jedno(plik: Path, folder: Path, nr: int, z: Zmiana, logo: Any) -> tuple[Path, int, int, bool]:
    from PIL import Image

    format_, koncowka = _format(plik, z)
    bok = max(z.szer or 0, z.wys or 0) or None  # JPG otwiera się wtedy mniejszy, ale oba boki mają co najmniej tyle
    img = _otworz(plik, bok)
    if z.obrot:
        img = img.rotate(-z.obrot, expand=True)
    img, powiekszone = _wymiar(img, z)
    if z.znak:
        img = _naloz(img, z.znak, logo)
    if format_ == "JPEG" and img.mode == "RGBA":
        spod = Image.new("RGB", img.size, kolor(z.tlo) or (255, 255, 255))
        spod.paste(img, mask=img.getchannel("A"))
        img = spod
    dane, img = _do_limitu(img, format_, z)
    cel = folder / f"{nr}{koncowka}"
    cel.write_bytes(dane)
    return cel, img.width, img.height, powiekszone


# --- nazwy -------------------------------------------------------------------------------------------------------------


def _kiedy(plik: Path) -> tuple[str, str] | None:
    """Data i godzina zrobienia: z aparatu, a gdy komunikator ją usunął, z nazwy pliku (IMG_20260512_101500)."""
    from PIL import Image

    try:
        with plik.open("rb") as f:
            poczatek = f.read(16)
        heic = plik.suffix.lower() in obrazy.HEIC or obrazy.rozszerzenie(poczatek) == ".heic"
        exif = (obrazy._heic(plik) if heic else Image.open(plik)).getexif()
        surowa = str(exif.get_ifd(0x8769).get(36867) or exif.get(306) or "")
    except Exception:  # noqa: BLE001 - popsute dane aparatu nie zatrzymują zdjęcia
        surowa = ""
    if (m := re.match(r"(\d{4}):(\d\d):(\d\d)[ T](\d\d):(\d\d)", surowa)) and m[1] > "1990":
        return f"{m[1]}-{m[2]}-{m[3]}", f"{m[4]}.{m[5]}"
    if m := _DATA_W_NAZWIE.search(plik.stem):
        godzina = re.match(r"\D{1,4}([01]\d|2[0-3])[.:_-]?([0-5]\d)", plik.stem[m.end() :])
        return f"{m[1]}-{m[2]}-{m[3]}", f"{godzina[1]}.{godzina[2]}" if godzina else ""
    return None


def sprawdz_szablon(szablon: str) -> str:
    if obce := [x for x in _POLE.findall(szablon) if x not in POLA]:
        raise BladPamieci(f"nazwy: nie znam {{{obce[0]}}}; są {', '.join('{' + x + '}' for x in POLA)}")
    return szablon.strip()


def _podstawy(pliki: list[Path], szablon: str, od: int, wynik: Wynik) -> tuple[list[Path], list[str]]:
    """Kolejność zdjęć i ich nowe nazwy bez końcówki. Z datą w nazwie numery idą od najstarszego."""
    if not szablon:
        return pliki, [seria._nazwa_pliku(p.stem) or f"zdjęcie {i}" for i, p in enumerate(pliki, 1)]
    if "{" not in szablon:
        szablon += " {nr}"
    daty: dict[Path, tuple[str, str] | None] = {}
    if "{data}" in szablon or "{godzina}" in szablon:
        daty = {p: _kiedy(p) for p in pliki}
        pliki = sorted(pliki, key=lambda p: daty[p] or ("9999", ""))
        if bez := [p.name for p in pliki if daty[p] is None]:
            wynik.uwagi.append(
                f"Bez daty zrobienia ({len(bez)}): {', '.join(bez[:10])}. Komunikatory ją usuwają; w nazwie jest „bez "
                "daty”. Datę zna plik wysłany prosto z telefonu albo dysku."
            )
    cyfr = max(len(str(od + len(pliki) - 1)), 2)
    nazwy = []
    for i, p in enumerate(pliki):
        data, godzina = daty.get(p) or ("bez daty", "")
        pola = {"nazwa": p.stem, "nr": f"{od + i:0{cyfr}d}", "data": data, "godzina": godzina}
        nazwy.append(seria._nazwa_pliku(_POLE.sub(lambda m: pola[m[1]], szablon)) or f"zdjęcie {i + 1}")  # noqa: B023
    return pliki, nazwy


def _wolna(podstawa: str, koncowka: str, zajete: set[str], dopisek: str = "") -> str:
    nazwa, n = f"{podstawa}{dopisek}{koncowka}", 2
    while nazwy_plikow.klucz(nazwa) in zajete:
        nazwa, n = f"{podstawa}{dopisek} ({n}){koncowka}", n + 1
    zajete.add(nazwy_plikow.klucz(nazwa))
    return nazwa


# --- całość ------------------------------------------------------------------------------------------------------------


def zrob(
    pliki: list[Path], folder: Path, z: Zmiana, *, nazwy: str, nr_od: int, obce: set[str], paczka: str, luzem: int
) -> Wynik:
    """`obce` to nazwy plików człowieka: gotowe zdjęcie nigdy nie nazywa się tak samo, bo nie byłoby wiadomo, które jest
    które. W paczce ZIP nazwy są czyste, takie jak w sklepie albo na dysku."""
    import tempfile

    if z.znak and z.znak.logo:
        pliki = [p for p in pliki if p != z.znak.logo]
    if not pliki:
        raise BladPamieci("pliki: podaj zdjęcia, np. „*” to wszystkie")
    wynik = Wynik()
    logo = _logo(z.znak, wynik.uwagi) if z.znak and z.znak.logo else None
    pliki, podstawy = _podstawy(pliki, nazwy, nr_od, wynik)
    male, ciezkie = [], []
    with tempfile.TemporaryDirectory(dir=folder, prefix=".zdjecia-") as t:
        gotowe: list[tuple[Path, str, Path, int, int]] = []
        for i, (plik, podstawa) in enumerate(zip(pliki, podstawy, strict=True)):
            try:
                if z.rusza_obraz:
                    robocze, szer, wys, powiekszone = _zrob_jedno(plik, Path(t), i, z, logo)
                    if powiekszone:
                        male.append(plik.name)
                    if z.limit and robocze.stat().st_size > z.limit:
                        ciezkie.append(f"{plik.name} ({strony_pdf.mb(robocze.stat().st_size)})")
                else:
                    robocze = Path(t) / f"{i}{plik.suffix.lower()}"
                    shutil.copyfile(plik, robocze)
                    szer = wys = 0
            except BladPamieci as e:
                wynik.pominiete.append(f"{plik.name}: {e}")
                continue
            gotowe.append((robocze, podstawa, plik, szer, wys))
        if not gotowe:
            raise BladPamieci(f"żadnego zdjęcia nie dało się zrobić. {'; '.join(wynik.pominiete[:10])}")
        zajete, w_paczce, nazwy_w_paczce = set(obce), set(), []
        for robocze, podstawa, plik, szer, wys in gotowe:
            koncowka = robocze.suffix
            czysta = nazwy_plikow.klucz(f"{podstawa}{koncowka}")
            nazwa = _wolna(podstawa, koncowka, zajete, " - gotowe" if czysta in obce else "")
            nazwy_w_paczce.append(_wolna(podstawa, koncowka, w_paczce))
            robocze.replace(folder / nazwa)
            wynik.zdjecia.append(Zdjecie(folder / nazwa, plik.name, szer, wys))
    if len(gotowe) > luzem:
        wynik.paczka = seria.spakuj(
            [x.plik for x in wynik.zdjecia],
            folder / pl.nazwa_pliku(paczka or f"Zdjęcia - {len(gotowe)} szt", ".zip"),
            nazwy_w_paczce,
        )
    if male:
        wynik.uwagi.append(
            f"Mniejsze niż podany wymiar, więc po powiększeniu mogą być nieostre: {', '.join(male[:15])}. Powiedz o tym "
            "człowiekowi; pomoże większy oryginał."
        )
    if ciezkie:
        wynik.uwagi.append(
            f"W tym wymiarze nie zeszły do podanej wagi: {', '.join(ciezkie[:15])}. Pomoże mniejszy wymiar albo format JPG."
        )
    return wynik


def arkusz(zdjecia: list[Zdjecie], ile: int = 24) -> bytes | None:
    """Jeden obraz z miniaturami i nazwami gotowych zdjęć: widać od razu wszystkie, a nie tylko pierwsze."""
    from PIL import Image, ImageDraw, ImageFont

    # Z długiej listy równo z całości, żeby złe zdjęcie z końca też miało szansę się pokazać.
    pokaz = zdjecia if len(zdjecia) <= ile else [zdjecia[i * len(zdjecia) // ile] for i in range(ile)]
    kolumn = 1 if len(pokaz) == 1 else 2 if len(pokaz) <= 4 else 3 if len(pokaz) <= 9 else 4 if len(pokaz) <= 16 else 6
    bok, podpis = 1560 // kolumn, 26
    wierszy = math.ceil(len(pokaz) / kolumn)
    img = Image.new("RGB", (kolumn * bok, wierszy * (bok + podpis)), (205, 210, 216))
    rys, font = ImageDraw.Draw(img), ImageFont.truetype(str(pl.CZCIONKI / "DejaVuSans.ttf"), 14)
    zrobione = 0
    for i, x in enumerate(pokaz):
        lewo, gora = i % kolumn * bok, i // kolumn * (bok + podpis)
        try:
            m = _otworz(x.plik, bok * 2)
        except BladPamieci:
            continue
        m.thumbnail((bok - 16, bok - 16), Image.Resampling.LANCZOS)
        img.paste(m, (lewo + (bok - m.width) // 2, gora + (bok - m.height) // 2), m if m.mode == "RGBA" else None)
        tekst = x.plik.name
        while font.getlength(tekst) > bok - 12 and len(tekst) > 8:
            tekst = tekst[: len(tekst) - 5].rstrip("…") + "…"
        rys.text((lewo + 8, gora + bok), tekst, font=font, fill=(30, 35, 40))
        zrobione += 1
    if not zrobione:
        return None
    b = io.BytesIO()
    img.save(b, "JPEG", quality=85)
    return b.getvalue()
