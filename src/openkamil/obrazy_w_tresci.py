"""Treść obrazów wstawionych do dokumentu: skan wklejony do Worda, zrzut tabeli na slajdzie, zdjęcie paragonu w arkuszu.

Czytnik pliku stawia w tekście znak w miejscu obrazu (`Zbior.znak`), a `rozwin` zamienia go na `[obraz N]` i pod tą samą
linią dopisuje tekst odczytany z obrazu na tym Macu (tekst_skanu). Obrazy czytają się dopiero, gdy przychodzi na nie
kolej, więc długi plik idzie po kawałku, a znaki liczą się tak samo w każdym wywołaniu. Zdjęcia bez druku odpadają po
jednym szybkim spojrzeniu. Tam, gdzie obrazu nie da się odczytać (serwer zespołu na Linuksie, dziwny format), wynik mówi,
że jest i jak go zobaczyć: treść nie znika po cichu.
"""

from __future__ import annotations

import io
import logging
import re
import tempfile
import threading
import time
import zipfile
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import obrazy, tekst_skanu
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

MIN_BOK, MIN_PIKSELI = 16, 5000  # mniejsze to ikony i kreski
MIN_ZNAKOW = 3  # liter i cyfr; mniej to nie tekst, tylko wzorek na zdjęciu
KROTKI = 80  # znaków; tekst w jednej linii (napis na logo) stoi od razu w nawiasie
NARAZ = 8  # obrazów w jednym szybkim spojrzeniu
MAX_ZNANYCH = 3000
MAX_MIEJSC = 25
_BOK = 5000  # najdłuższy bok, jaki czyta tekst_skanu
_ZNAK = re.compile("\ufdd0(\\d+)\ufdd1")  # tych znaków nie ma w żadnym piśmie, są do użytku programu


class BrakCzasu(Exception):
    """Reszta w następnym wywołaniu."""


@dataclass(frozen=True)
class Obrazek:
    klucz: Hashable  # ten sam obraz w pliku ma ten sam klucz, więc logo z każdego slajdu czytam raz
    zapisz: Callable[[Path], None]  # kładzie obraz jako PNG w szarości
    gdzie: str = ""  # „na stronie 2”; puste: miejsce widać z treści
    margines: bool = False  # papier firmowy: gdy go nie odczytam, nie ma o czym ostrzegać
    dopisek: str = ""


# --- odczyt -------------------------------------------------------------------------------------------------------------
_znane: OrderedDict[Hashable, str | None] = (
    OrderedDict()
)  # klucz -> odcisk obrazu, "" bez druku, None nie do odczytania
_blokada = threading.Lock()


def _zapamietaj(klucz: Hashable, co: str | None) -> None:
    with _blokada:
        _znane[klucz] = co
        while len(_znane) > MAX_ZNANYCH:
            _znane.popitem(last=False)


def znany(o: Obrazek) -> bool:
    return o.klucz in _znane


def _druk(s: tekst_skanu.Strona) -> bool:
    return sum(z.isalnum() for z in s.tekst) >= MIN_ZNAKOW


class Czytnik:
    """Czyta obrazy po kolei. Po czasie nie zaczyna następnych, ale choć jedną porcję czyta zawsze."""

    def __init__(self, katalog: Path, koniec: float):
        self.katalog, self.koniec = katalog, koniec
        self.pliki: dict[Hashable, Path] = {}
        self.czytal = False

    def strona(self, o: Obrazek, dalsze: Iterable[Obrazek] = ()) -> tekst_skanu.Strona | None:
        """None: na obrazie nie ma druku. BladPamieci: nie umiem go odczytać."""
        if o.klucz not in _znane:
            self._czas()
            nowe = {x.klucz: x for x in (o, *dalsze) if x.klucz not in _znane}
            self._spojrz(list(nowe.values())[:NARAZ])
        odcisk = _znane[o.klucz]
        if odcisk is None:
            raise BladPamieci("tego obrazu nie umiem odczytać")
        if not odcisk:
            return None
        if (s := tekst_skanu.pamietana(odcisk)) is None:
            self._czas()
            if (plik := self.pliki.pop(o.klucz, None)) is None:
                o.zapisz(plik := self.katalog / "jeden.png")
            s = tekst_skanu.obraz(plik)
            plik.unlink()
            self.czytal = True
        return s if _druk(s) else None

    def _czas(self) -> None:
        if self.czytal and time.monotonic() > self.koniec:
            raise BrakCzasu

    def _spojrz(self, nowe: list[Obrazek]) -> None:
        """Które z tych obrazów mają druk. Jedno wspólne spojrzenie jest kilka razy szybsze niż dokładny odczyt."""
        gotowe = []
        for o in nowe:
            plik = self.katalog / f"{len(self.pliki)}-{abs(hash(o.klucz))}.png"
            try:
                o.zapisz(plik)
            except (BladPamieci, OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
                log.info("obraz w dokumencie: %s", e)
                _zapamietaj(o.klucz, None)
            else:
                gotowe.append((o, plik))
        for (o, plik), jest in zip(gotowe, tekst_skanu.jest_druk([p for _, p in gotowe]), strict=True):
            _zapamietaj(o.klucz, tekst_skanu.odcisk(plik) if jest else "")
            if jest:
                self.pliki[o.klucz] = plik
            else:
                plik.unlink()
        self.czytal = True


# --- wynik --------------------------------------------------------------------------------------------------------------
@dataclass
class Odczytane:
    """Co wyszło z obrazów w tym pliku; numery takie, jak w `[obraz N]`."""

    obrazy: dict[int, tuple[int, int, tekst_skanu.Strona]] = field(
        default_factory=dict
    )  # numer -> od, do znaku, odczyt
    bez_tresci: list[int] = field(default_factory=list)  # te trzeba obejrzeć

    def uwagi(self, od: int, do: int) -> str:
        """Na początek wyniku z kawałkiem treści od znaku `od` do `do`."""
        linie = []
        tu = {nr: s for nr, (a, b, s) in self.obrazy.items() if a < do and b > od}
        if tu:
            linia = (
                f"UWAGA: część treści jest na obrazach wstawionych do pliku ({_ktore(tu)}). Stoi przy nich tekst odczytany "
                f"z obrazu {tekst_skanu.gdzie()}, dwa razy, „|” rozdziela kolumny."
            )
            if any(not s.po_polsku for s in tu.values()):
                linia += " Ten system nie zna polskiego, więc polskie litery mogą być złe."
            miejsca = [f"obraz {nr}: {x}" for nr, s in tu.items() for x in tekst_skanu.watpliwosci(s)]
            if miejsca:
                linia += (
                    f" Niepewne miejsca ({len(miejsca)}): {'; '.join(miejsca[:MAX_MIEJSC])}"
                    + ("; i dalsze, oznaczone w tekście" if len(miejsca) > MAX_MIEJSC else "")
                    + ". Obejrzyj te obrazy w powiększeniu (plik_podglad, jedna strona naraz), a czego dalej nie widać na "
                    "pewno, pokaż człowiekowi. Nie wybieraj cyfry po cichu."
                )
            linie.append(linia)
        if self.bez_tresci:
            linie.append(
                f"UWAGA: w pliku są obrazy, których treści tu nie ma ({_ktore(self.bez_tresci)}). Obejrzyj je: "
                "plik_podglad, jedna strona naraz (plik z dysku najpierw zaimportuj: dysk_otworz z importuj). Jeśli to skan, "
                "zrzut ekranu albo tabela, należą do treści; nieczytelne miejsca pokaż człowiekowi, zamiast zgadywać."
            )
        return "".join(x + "\n" for x in linie)


def _ktore(numery: Iterable[int]) -> str:
    from openkamil.tresc_pdf import zakresy

    return f"obraz {zakresy(sorted(numery))}"


def opisz(nr: int, o: Obrazek, s: tekst_skanu.Strona) -> tuple[str, str]:
    """(co zamiast `[obraz N]`, co pod tą linią)"""
    znak = f"obraz {nr}" + (f" {o.gdzie}" if o.gdzie else "")
    if len(s.tekst) <= KROTKI and "\n" not in s.tekst and not s.watpliwe:
        return f"[{znak}: „{s.tekst}”]", ""
    return f"[{znak}]", f"[tekst z obrazu {nr}{o.dopisek}]\n{s.tekst}\n[koniec obrazu {nr}]"


# --- obrazy w plikach Office i OpenDocument -------------------------------------------------------------------------------
class Zbior:
    """Obrazy napotkane przy czytaniu jednego pliku, w kolejności."""

    def __init__(self, plik: Path):
        self.plik = plik
        self.obrazki: list[Obrazek] = []
        self._numery: dict[Hashable, int] = {}
        try:
            with zipfile.ZipFile(plik) as z:
                self._czesci = {i.filename: i for i in z.infolist()}
        except zipfile.BadZipFile:
            from openkamil import rodzaje_plikow

            raise BladPamieci(rodzaje_plikow.HASLO.format(nazwa=plik.name)) from None

    def znak(
        self, czesc: str, wyciecie: Sequence[float] = (0, 0, 0, 0), *, gdzie: str = "", margines: bool = False
    ) -> str:
        """Znak do wstawienia w tekst; pusty, gdy to ikona. `wyciecie`: ile obrazu ukryto z lewej, góry, prawej i dołu."""
        i = self._czesci.get(czesc)
        if i is None or not self._duzy(czesc):
            return ""
        klucz = ("czesc", i.CRC, i.file_size, tuple(wyciecie))
        nr = self._numery.get(klucz)
        if nr is None:
            nr = self._numery[klucz] = len(self.obrazki)
            self.obrazki.append(
                Obrazek(klucz, lambda cel: self._zapisz(czesc, wyciecie, cel), gdzie=gdzie, margines=margines)
            )
        return f"\ufdd0{nr}\ufdd1"

    def _dane(self, czesc: str) -> bytes:
        with zipfile.ZipFile(self.plik) as z:
            return z.read(czesc)

    def _duzy(self, czesc: str) -> bool:
        from PIL import Image

        if self._czesci[czesc].file_size > obrazy.MAX_ROZMIAR_PLIKU:
            return True
        try:
            with Image.open(io.BytesIO(self._dane(czesc))) as img:
                return min(img.size) >= MIN_BOK and img.width * img.height >= MIN_PIKSELI
        except Exception:  # nieznany format: nie wiem, co na nim jest, więc trzeba go obejrzeć
            return True

    def _zapisz(self, czesc: str, wyciecie: Sequence[float], cel: Path) -> None:
        if self._czesci[czesc].file_size > 3 * obrazy.MAX_ROZMIAR_PLIKU:
            raise BladPamieci("obraz jest za duży")
        surowy = cel.with_suffix(".obraz")
        surowy.write_bytes(self._dane(czesc))
        try:
            img = obrazy.do_odczytu(surowy, _BOK)
        finally:
            surowy.unlink()
        lewo, g, p, d = (min(max(x, 0.0), 1.0) for x in wyciecie)
        if lewo + p >= 1 or g + d >= 1:
            raise BladPamieci("z obrazu nic nie widać")
        if any((lewo, g, p, d)):
            img = img.crop(
                (
                    round(lewo * img.width),
                    round(g * img.height),
                    round((1 - p) * img.width),
                    round((1 - d) * img.height),
                )
            )
        img.save(cel, "PNG", compress_level=1)


def z_xml(el: Any) -> tuple[str, tuple[float, float, float, float]] | None:
    """Obraz z elementu `blip` (Word, PowerPoint, Excel) albo `imagedata` (stary Word): (id powiązania, wycięcie)."""

    def pole(x: Any, nazwa: str) -> str:
        return next((v for k, v in x.attrib.items() if k.rpartition("}")[2] == nazwa), "")

    if not isinstance(el.tag, str):
        return None
    rodzaj = el.tag.rpartition("}")[2]
    if rodzaj == "imagedata":
        boki = [pole(el, f"crop{x}") for x in ("left", "top", "right", "bottom")]
        ile = [_ulamek(x[:-1], 65536) if x.endswith("f") else _ulamek(x, 1) for x in boki]
        return (pole(el, "id"), (ile[0], ile[1], ile[2], ile[3])) if pole(el, "id") else None
    if rodzaj != "blip" or not pole(el, "embed"):
        return None
    for x in el.itersiblings():
        if isinstance(x.tag, str) and x.tag.rpartition("}")[2] == "srcRect":
            return pole(el, "embed"), tuple(_ulamek(x.get(b, "0").rstrip("%"), 100000) for b in "ltrb")  # type: ignore[return-value]
    return pole(el, "embed"), (0, 0, 0, 0)


def _ulamek(t: str, z: int) -> float:
    try:
        return round(float(t) / z, 5)
    except ValueError:
        return 0.0


def rozwin(tekst: str, zbior: Zbior, do_znaku: int, czas_s: float) -> tuple[str, bool, Odczytane]:
    """Tekst z treścią obrazów na swoich miejscach, od początku co najmniej do `do_znaku`; czy to całość; co odczytane."""
    wynik = Odczytane()
    lista = zbior.obrazki
    linie = tekst.split("\n")
    if not lista:
        return tekst, True, wynik
    czytac, dlugosc = tekst_skanu.mozna(), 0
    gotowe: list[str] = []
    opisane: set[int] = set()
    with tempfile.TemporaryDirectory(prefix="obrazy-") as katalog:
        czytnik = Czytnik(Path(katalog), time.monotonic() + czas_s)
        for linia in linie:
            pod: list[tuple[int, str, tekst_skanu.Strona]] = []
            nowe: dict[int, str] = {}
            for i in dict.fromkeys(int(m[1]) for m in _ZNAK.finditer(linia)):
                if i >= len(lista):
                    continue
                nowe[i] = f"[obraz {i + 1}]"
                if i in opisane:
                    continue
                o = lista[i]
                s = None
                if czytac:
                    try:
                        if dlugosc > do_znaku and not znany(o):
                            raise BrakCzasu
                        s = czytnik.strona(o, lista[i + 1 :])
                    except BrakCzasu:
                        return "\n".join(gotowe), False, wynik
                    except tekst_skanu.BladOdczytu as e:  # system nie czyta: dalej już nie próbuję
                        log.warning("obrazy w %s: %s", zbior.plik.suffix, e)
                        czytac = False
                    except BladPamieci:
                        if not o.margines:
                            wynik.bez_tresci.append(i + 1)
                    else:
                        if s is None:
                            nowe[i] = f"[obraz {i + 1}, bez tekstu]"
                if not czytac and not o.margines:
                    wynik.bez_tresci.append(i + 1)
                opisane.add(i)
                if s is not None:
                    nowe[i], tresc = opisz(i + 1, o, s)
                    pod.append((i + 1, tresc, s))
            linia = _ZNAK.sub(lambda m, n=nowe: n.get(int(m[1]), m[0]), linia)
            start = dlugosc
            gotowe.append(linia)
            dlugosc += len(linia) + 1
            for nr, tresc, s in pod:
                if tresc:
                    start = dlugosc
                    gotowe.append(tresc)
                    dlugosc += len(tresc) + 1
                wynik.obrazy[nr] = (start, dlugosc, s)
    return "\n".join(gotowe), True, wynik
