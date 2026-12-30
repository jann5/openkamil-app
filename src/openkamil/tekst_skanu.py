"""Tekst ze skanu i ze zdjęcia dokumentu, odczytany na tym komputerze: na Macu rozpoznawaniem tekstu z macOS, na
Windowsie jego wbudowanym rozpoznawaniem (`tekst_skanu_windows`), na serwerze Tesseractem w piaskownicy (`tesseract`).

Nic nie wychodzi z komputera. Odczyt z obrazu bywa błędny, a pewność, którą podaje system, tego
nie pokazuje. Dlatego każda strona jest czytana dwa razy, w dwóch wielkościach i na dwa sposoby, a liczby, które wyszły
inaczej, jeszcze dwa razy z samego wycinka. Pewne jest to, co wyszło tak samo w różnych odczytach i czemu nic nie
przeczy; reszta dostaje wszystkie odczyty i numer strony. Program nie wybiera za człowieka i nie zgaduje.

Gdy komputer nie ma czym czytać, `mozna()` mówi „nie”, a strony ogląda model (plik_podglad).
"""

from __future__ import annotations

import difflib
import hashlib
import itertools
import json
import logging
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from collections import Counter, OrderedDict
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from openkamil import tekst_skanu_windows, tesseract
from openkamil.jezyk_okna import z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

OSASCRIPT = "/usr/bin/osascript"
NARAZ = 3  # stron w jednym uruchomieniu; każda to dwa obrazy na chwilę na dysku
LIMIT_S = 180  # pierwszy odczyt po starcie Maca wczytuje model i trwa nawet pół minuty
MAX_W_PAMIECI = 300  # stron; spakowana strona to kilka KB
MAX_ODCZYTOW = 1200  # surowych: najdłuższy PDF do zamazania ma 500 stron, a każda czyta się przed i po
_SZER, _WYS = 595.0, 842.0  # A4 w punktach: do tej wielkości sprowadzam zdjęcia
_BOKI = 3600, 5000  # najdłuższy bok obrazu w pierwszym i drugim odczycie: wielki plan nie zajmie całej pamięci
_DPI = 200, 300
_SPOJRZENIE = 1600  # najdłuższy bok, gdy pytam tylko, czy na obrazie jest druk
_POLE = 0.9  # odstęp w wielkościach pisma, od którego to osobne pole w wierszu
# Błąd z systemu zostaje null, nie Ref(): z Ref() osascript zamykał się w połowie drugiego obrazu.
_SKRYPT = r"""
ObjC.import('Vision'); ObjC.import('Foundation');
function run(argv) {
  const strony = []; let jezyki = [];
  argv.forEach((sciezka, nr) => {
    const prosba = $.VNRecognizeTextRequest.alloc.init;
    prosba.recognitionLevel = 0;
    prosba.usesLanguageCorrection = nr % 2 == 0;
    try {
      const sa = ObjC.deepUnwrap(prosba.supportedRecognitionLanguagesAndReturnError(null)) || [];
      jezyki = ['pl-PL', 'en-US'].filter(j => sa.includes(j));
      if (jezyki.length) prosba.recognitionLanguages = $(jezyki);
    } catch (e) {}
    const obraz = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(sciezka), $({}));
    if (!obraz.performRequestsError($([prosba]), null)) { strony.push(null); return; }
    const wynik = [];
    for (let i = 0; i < prosba.results.count; i++) {
      const linia = prosba.results.objectAtIndex(i).topCandidates(1).objectAtIndex(0);
      const tekst = ObjC.unwrap(linia.string), slowa = [], szukaj = /\S+/g; let m;
      while (m = szukaj.exec(tekst)) {
        const r = linia.boundingBoxForRangeError($.NSMakeRange(m.index, m[0].length), null);
        slowa.push([m[0], ...[r.bottomLeft, r.bottomRight, r.topLeft].flatMap(p => [p.x, p.y])]);
      }
      if (slowa.length) wynik.push([linia.confidence, slowa]);
    }
    strony.push(wynik);
  });
  return JSON.stringify({jezyki, strony});
}
"""


class BladOdczytu(BladPamieci):
    """System nie odczytał tekstu: strony trzeba obejrzeć."""


@dataclass
class Slowo:
    lewo: float
    prawo: float
    y: float  # linia pisma, w dół
    pismo: float
    tekst: str
    watpliwe: int = -1  # numer w Strona.watpliwe


@dataclass
class Strona:
    nr: int  # od 1
    wysokosc: float
    linie: list[list[Slowo]]
    watpliwe: list[tuple[str, str]] = field(default_factory=list)  # wstawiony odczyt, inne odczyty
    po_polsku: bool = True
    poziome: list[tuple[float, float, float]] = field(default_factory=list)  # narysowane linie: wysokość, od, do
    pionowe: list[tuple[float, float, float]] = field(default_factory=list)  # miejsce, góra, dół

    @property
    def tekst(self) -> str:
        return "\n".join(_linia_tekstem(x, self.watpliwe) for x in self.linie)

    def czyste_linie(self) -> list[str]:
        """Same słowa, bez dopisków o niepewnych miejscach; te są w `watpliwe`."""
        return [_linia_tekstem([replace(s, watpliwe=-1) for s in x], []) for x in self.linie]


def mozna() -> bool:
    if tekst_skanu_windows.jest():
        return tekst_skanu_windows.mozna()
    if sys.platform == "darwin":
        return os.access(OSASCRIPT, os.X_OK)
    return tesseract.mozna()


def gdzie() -> str:
    if tekst_skanu_windows.jest():
        return tu("na tym komputerze")
    return "na tym Macu" if sys.platform == "darwin" else "na tym serwerze"


# --- pamięć ostatnich odczytów ------------------------------------------------------------------------------------------
# Długi skan czyta się kawałkami, a po tekście często idą z niego tabele: ta sama strona nie jest rozpoznawana drugi raz.
_pamiec: OrderedDict[tuple[str, int], bytes] = OrderedDict()
_odczyty: OrderedDict[tuple[str, int], bytes] = OrderedDict()  # surowe, z miejscem każdego słowa (gdzie_slowa)
_blokada = threading.Lock()
_praca = threading.Lock()  # jeden odczyt naraz: dwa zajęłyby dwa razy tyle pamięci, a nie skończyłyby wcześniej


def odcisk(plik: Path) -> str:
    with plik.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pamietana(odcisk_obrazu: str) -> Strona | None:
    """Odczyt obrazu z tego uruchomienia programu."""
    return _z_pamieci((odcisk_obrazu, 0))


def _z_pamieci(klucz: tuple[str, int]) -> Strona | None:
    with _blokada:
        dane = _pamiec.get(klucz)
        if dane is None:
            return None
        _pamiec.move_to_end(klucz)
    d = json.loads(zlib.decompress(dane))
    d["linie"] = [[Slowo(**s) for s in x] for x in d["linie"]]
    for pole in ("watpliwe", "poziome", "pionowe"):
        d[pole] = [tuple(x) for x in d[pole]]
    return Strona(**d)


def _do_pamieci(klucz: tuple[str, int], s: Strona) -> None:
    dane = zlib.compress(json.dumps(asdict(s), ensure_ascii=False).encode())
    with _blokada:
        _pamiec[klucz] = dane
        while len(_pamiec) > MAX_W_PAMIECI:
            _pamiec.popitem(last=False)


# --- czytanie -----------------------------------------------------------------------------------------------------------


def _rozpoznaj(obrazy: list[Path], *, wiersze: bool = False) -> tuple[list[list | None], bool]:
    """Linie słów z każdego obrazu i czy system zna polski. Obraz, na którym system się potknął, idzie jeszcze raz.
    `wiersze`: na obrazie jest jedna kolumna krótkich wierszy, a nie strona."""
    strony, po_polsku = _uruchom(obrazy, wiersze=wiersze)
    if brak := [i for i, s in enumerate(strony) if s is None]:
        log.info("rozpoznawanie tekstu: %d obrazów jeszcze raz", len(brak))
        for i, s in zip(brak, _uruchom([obrazy[i] for i in brak], wiersze=wiersze)[0], strict=True):
            strony[i] = s
    return strony, po_polsku


def _uruchom(obrazy: list[Path], *, wiersze: bool = False) -> tuple[list[list | None], bool]:
    """Osobny proces: po pracy oddaje całą pamięć."""
    if tekst_skanu_windows.jest():
        try:
            return tekst_skanu_windows.czytaj(obrazy, wiersze=wiersze)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
            log.warning("rozpoznawanie tekstu: %s %s", type(e).__name__, (getattr(e, "stderr", b"") or b"")[:600])
            raise BladOdczytu(
                z_przekladem(
                    "rozpoznawanie tekstu Windows teraz nie zadziałało",
                    "Windows text recognition did not work just now",
                )
            ) from e
    if sys.platform != "darwin":
        return tesseract.czytaj(obrazy, wiersze=wiersze)
    try:
        r = subprocess.run(  # noqa: S603 - stałe argv i pliki z naszego katalogu na chwilę
            [OSASCRIPT, "-l", "JavaScript", "-", *map(str, obrazy)],
            input=_SKRYPT.encode(),
            capture_output=True,
            timeout=LIMIT_S,
            check=True,
        )
        d = json.loads(r.stdout)
        return d["strony"], "pl-PL" in d["jezyki"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
        log.warning("rozpoznawanie tekstu: %s %s", type(e).__name__, (getattr(e, "stderr", b"") or b"")[:300])
        raise BladOdczytu("rozpoznawanie tekstu macOS teraz nie zadziałało") from e


def _zapisz(img: Any, cel: Path) -> None:
    img.save(cel, compress_level=1)


def _strony_pdf(plik: Path, numery: list[int], tmp: Path) -> list[tuple[float, float]]:
    """Strony (od 0) narysowane po kolei, w dwóch wielkościach; wymiary w punktach."""
    from openkamil import podglad_plikow

    wymiary = []
    for i, nr in enumerate(numery):
        with podglad_plikow._PDFIUM:
            dok = podglad_plikow._otworz_pdf(plik)
            try:
                strona = dok[nr]
                szer, wys = strona.get_size()
                for j in (0, 1):
                    skala = min(_DPI[j] / 72, _BOKI[j] / max(szer, wys, 1))
                    _zapisz(strona.render(scale=skala, grayscale=True).to_pil(), tmp / f"{i}-{j}.png")
                strona.close()
            finally:
                dok.close()
        wymiary.append((szer, wys))
    return wymiary


def _strona_obrazu(plik: Path, tmp: Path) -> list[tuple[float, float]]:
    from PIL import Image

    from openkamil import obrazy

    img = obrazy.do_odczytu(plik, _BOKI[1]).convert("L")
    dluzszy = max(img.size)
    pierwszy = min(_BOKI[0], max(dluzszy, 1600))
    drugi = min(_BOKI[1], round(pierwszy * 1.4))
    for j, bok in enumerate((pierwszy, drugi)):
        k = bok / dluzszy
        rozmiar = max(1, round(img.width * k)), max(1, round(img.height * k))
        _zapisz(img if rozmiar == img.size else img.resize(rozmiar, Image.Resampling.LANCZOS), tmp / f"0-{j}.png")
    k = min(_SZER / min(img.size), _WYS / dluzszy)
    return [(img.width * k, img.height * k)]


def _odczytaj(plik: Path, numery: list[int] | None, tmp: Path) -> list[Strona]:
    wymiary = _strona_obrazu(plik, tmp) if numery is None else _strony_pdf(plik, numery, tmp)
    linie, po_polsku = _rozpoznaj([tmp / f"{i}-{j}.png" for i in range(len(wymiary)) for j in (0, 1)])
    porownane = []
    wycinki: list[tuple[Path, list[_Spor], tuple[str, str]]] = []
    for i, (szer, wys) in enumerate(wymiary):
        a, b = linie[2 * i], linie[2 * i + 1]
        nr = numery[i] + 1 if numery else 1
        if a is None and b is None:
            raise BladOdczytu(f"strony {nr} system nie umiał odczytać")
        kat = _dokladny_kat(tmp / f"{i}-1.png", _kat(a or b or [], szer, wys))
        s = _dwa_odczyty(nr, szer, wys, kat, a or [], b or [])
        porownane.append(s)
        prosty = _prosty(tmp / f"{i}-1.png", s.kat)
        skala = prosty.height / s.wysokosc
        s.poziome, s.pionowe = _kreski(prosty, skala)
        _wyrownaj(prosty, skala, s.kawalki + [x.drugie for x in s.spory if not x.pierwsze])
        if len(s.spory) <= MAX_SPOROW:
            slady = _slady(prosty, skala, s.kawalki + [x.drugie for x in s.spory if not x.pierwsze])
            s.spory += slady if len(s.spory) + len(slady) <= MAX_SPOROW else []
            for j in range(0, len(s.spory), NA_WYCINKACH):
                cele = [tmp / f"w{i}-{j}-{k}.png" for k in range(len(_WYSOKOSCI))]
                _wycinki(prosty, skala, s.spory[j : j + NA_WYCINKACH], cele)
                wycinki += [(c, s.spory[j : j + NA_WYCINKACH], x) for c, x in zip(cele, _SASIEDZI, strict=True)]
        del prosty
    if wycinki:
        for (_, spory, sasiedzi), odczyt in zip(
            wycinki, _rozpoznaj([c for c, *_ in wycinki], wiersze=True)[0], strict=True
        ):
            _z_wycinkow(odczyt, spory, sasiedzi)
    return [s.gotowa(po_polsku) for s in porownane]


def strony(plik: Path, numery: Iterable[int] | None = None, koniec: float | None = None) -> Iterator[Strona]:
    """Odczytane strony PDF-a (`numery` od 1) po kolei albo jedna strona zdjęcia. Po czasie `koniec` (monotonic) już nie
    zaczyna następnych, ale choć jedną porcję czyta zawsze, żeby powtórzone wywołanie szło dalej."""
    czytane = False
    klucz = odcisk(plik)
    czekaja = [0] if numery is None else [n - 1 for n in numery]
    while czekaja:
        if (s := _z_pamieci((klucz, czekaja[0]))) is not None:
            czekaja.pop(0)
            yield s
            continue
        if czytane and koniec is not None and time.monotonic() > koniec:
            return
        porcja = []
        for n in czekaja[:NARAZ]:
            if (klucz, n) in _pamiec:
                break
            porcja.append(n)
        with _praca, tempfile.TemporaryDirectory(prefix="skan-") as katalog:
            gotowe = _odczytaj(plik, None if numery is None else porcja, Path(katalog))
        for n, s in zip(porcja, gotowe, strict=True):
            _do_pamieci((klucz, n), s)
        czytane = True
        del czekaja[: len(gotowe)]
        yield from gotowe


def obraz(plik: Path) -> Strona:
    return next(strony(plik))


def jest_druk(pliki: list[Path]) -> list[bool]:
    """Na których obrazach widać jakikolwiek tekst: jedno szybkie spojrzenie na wszystkie naraz, bez czytania."""
    from PIL import Image

    if not pliki:
        return []
    with _praca, tempfile.TemporaryDirectory(prefix="skan-") as katalog:
        male = []
        for i, p in enumerate(pliki):
            with Image.open(p) as img:
                img.thumbnail((_SPOJRZENIE, _SPOJRZENIE))
                _zapisz(img, cel := Path(katalog) / f"{i}.png")
            male.append(cel)
        linie = _rozpoznaj(male)[0]
    # None: system się potknął, więc rozstrzygnie dokładny odczyt
    return [x is None or sum(z.isalnum() for _, slowa in x for t, *_ in slowa for z in t) >= 3 for x in linie]


@dataclass
class Odczyty:
    """Strona tak, jak widzi ją system: w każdym odczycie linie słów z rogami w ułamkach obrazu, od lewego dolnego rogu:
    [[pewność, [[słowo, x i y lewego dołu, prawego dołu, lewej góry], …]], …]."""

    nr: int
    szer: float
    wys: float
    odczyty: list[list]


def _pamietaj_odczyty(klucz: tuple[str, int], o: Odczyty) -> None:
    dane = zlib.compress(json.dumps(asdict(o), ensure_ascii=False).encode())
    with _blokada:
        _odczyty[klucz] = dane
        while len(_odczyty) > MAX_ODCZYTOW:
            _odczyty.popitem(last=False)


def _pamietane_odczyty(klucz: tuple[str, int]) -> Odczyty | None:
    with _blokada:
        dane = _odczyty.get(klucz)
    return Odczyty(**json.loads(zlib.decompress(dane))) if dane else None


def gdzie_slowa(plik: Path, numery: list[int] | None = None, koniec: float | None = None) -> Iterator[Odczyty]:
    """Dwa odczyty każdej strony PDF-a (`numery` od 1) albo zdjęcia, z miejscem słów. Czas liczy się jak w `strony`."""
    czytane, klucz = False, odcisk(plik)
    wszystkie = [1] if numery is None else numery
    for i, nr in enumerate(wszystkie):
        if (o := _pamietane_odczyty((klucz, nr))) is None:
            if czytane and koniec is not None and time.monotonic() > koniec:
                return
            naraz = [n for n in wszystkie[i : i + NARAZ] if _pamietane_odczyty((klucz, n)) is None]
            with _praca, tempfile.TemporaryDirectory(prefix="skan-") as katalog:
                tmp = Path(katalog)
                wymiary = (
                    _strona_obrazu(plik, tmp) if numery is None else _strony_pdf(plik, [n - 1 for n in naraz], tmp)
                )
                linie = _rozpoznaj([tmp / f"{k}-{j}.png" for k in range(len(naraz)) for j in (0, 1)])[0]
            for k, (n, (szer, wys)) in enumerate(zip(naraz, wymiary, strict=True)):
                a, b = linie[2 * k : 2 * k + 2]
                if a is None and b is None:
                    raise BladOdczytu(f"strony {n} system nie umiał odczytać")
                _pamietaj_odczyty((klucz, n), Odczyty(n, szer, wys, [a or [], b or []]))
            czytane, o = True, _pamietane_odczyty((klucz, nr))
        if o is not None:
            yield o


def gdzie_slowa_na(img: Any, koniec: float | None = None) -> Odczyty | None:
    """To samo, jednym odczytem, z obrazu w pamięci: do sprawdzenia tego, co program właśnie zrobił. None: po czasie."""
    szary = img.convert("L")
    szary.thumbnail((_BOKI[0], _BOKI[0]))
    klucz = hashlib.sha256(f"{szary.size}".encode() + szary.tobytes()).hexdigest()
    if (o := _pamietane_odczyty((klucz, 0))) is None:
        if koniec is not None and time.monotonic() > koniec:
            return None
        with _praca, tempfile.TemporaryDirectory(prefix="skan-") as katalog:
            _zapisz(szary, Path(katalog) / "gotowe.png")
            [linie] = _rozpoznaj([Path(katalog) / "gotowe.png"])[0]
        if linie is None:
            raise BladOdczytu("gotowej strony system nie umiał odczytać")
        o = Odczyty(0, float(szary.width), float(szary.height), [linie])
        _pamietaj_odczyty((klucz, 0), o)
    return o


# --- z odczytu na linie -------------------------------------------------------------------------------------------------


def _kat(linie: list, szer: float, wys: float) -> float:
    """Kierunek pisma na kartce, w radianach: skan bywa krzywy, bokiem albo do góry nogami."""
    glosy: Counter[int] = Counter()
    dokladne: dict[int, list[tuple[float, int]]] = {}
    for _, slowa in linie:
        a, b = slowa[0], slowa[-1]
        ile = sum(len(s[0]) for s in slowa)
        dx, dy = (b[3] - a[1]) * szer, (a[2] - b[4]) * wys
        if ile < 3 or math.hypot(dx, dy) < 5:
            continue
        kat = math.atan2(dy, dx)
        k = round(math.degrees(kat) / 10) % 36
        glosy[k] += ile
        dokladne.setdefault(k, []).append((kat, ile))
    if not glosy:
        return 0.0
    najwiecej = max(glosy, key=lambda k: glosy[k] + glosy[(k + 1) % 36] + glosy[(k - 1) % 36])
    katy = sorted(x for d in (-1, 0, 1) for x in dokladne.get((najwiecej + d) % 36, []))
    if katy[-1][0] - katy[0][0] > math.pi:  # dookoła 180 stopni
        katy = sorted((k % (2 * math.pi), n) for k, n in katy)
    dlugie = sorted(katy, key=lambda x: -x[1])[: max(3, len(katy) // 2)]
    return statistics.median(k for k, _ in dlugie)


def _kawalki(linie: list, szer: float, wys: float, kat: float) -> tuple[list[list[Slowo]], list[str], float]:
    """Kawałki linii w punktach prostej kartki, teksty pisane w innym kierunku i dół kartki."""
    c, s = math.cos(-kat), math.sin(-kat)
    rogi = [(x * c - y * s, x * s + y * c) for x in (0, szer) for y in (0, wys)]
    x0, y0 = min(x for x, _ in rogi), min(y for _, y in rogi)

    def punkt(x: float, y: float) -> tuple[float, float]:
        x, y = x * szer, (1 - y) * wys
        return x * c - y * s - x0, x * s + y * c - y0

    kawalki, inne = [], []
    for _, slowa in linie:
        kawalek = []
        for t, *q in slowa:
            (ax, ay), (bx, by), (gx, gy) = punkt(q[0], q[1]), punkt(q[2], q[3]), punkt(q[4], q[5])
            wysokosc = math.hypot(ax - gx, ay - gy)
            kawalek.append((bx - ax, by - ay, Slowo(ax, bx, (ay + by) / 2 - 0.2 * wysokosc, 0.85 * wysokosc, t)))
        dx, dy = kawalek[-1][2].prawo - kawalek[0][2].lewo, kawalek[-1][2].y - kawalek[0][2].y
        if dx <= 0 or abs(dy) > 0.4 * dx + 2:
            inne.append(" ".join(t for t, *_ in slowa))
            continue
        pismo = statistics.median(x.pismo for *_, x in kawalek)
        for *_, x in kawalek:
            x.pismo = pismo
        kawalki.append([x for *_, x in kawalek])
    return kawalki, inne, max(y for _, y in rogi) - y0


def _wiersze(kawalki: list[list[Slowo]]) -> list[list[Slowo]]:
    """Kawałki stojące obok siebie jako jedna linia. Porównuję z sąsiadem, a nie z początkiem: kartka na zdjęciu się
    wygina."""
    wiersze: list[list[Slowo]] = []
    for k in sorted(kawalki, key=lambda k: k[0].lewo):
        najblizszy, roznica = None, 1e9
        for w in wiersze:
            o = w[-1]
            d = abs(o.y - k[0].y)
            if d < 0.45 * min(o.pismo, k[0].pismo) and k[0].lewo > o.prawo - 0.5 * o.pismo and d < roznica:
                najblizszy, roznica = w, d
        if najblizszy is None:
            wiersze.append(list(k))
        else:
            najblizszy += k
    for w in wiersze:
        y = statistics.median(s.y for s in w)
        for s in w:
            s.y = y
    return sorted(wiersze, key=lambda w: w[0].y)


# --- dwa odczyty obok siebie ----------------------------------------------------------------------------------------------


def cyfry(t: str) -> str:
    """Liczby z tekstu bez odstępów i kropek od tysięcy: „1 230,50 zł” i „1.230,50” to to samo, „123,050” już nie."""
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)
    t = re.sub(r"(?<=\d)[ \u00a0\u202f'’](?=\d)", "", t)
    t = re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", t)
    czesci = re.findall(r"(?:(?<![\w)])-\s?)?\d(?:[\d.,:/-]*\d)?", t)
    return " ".join(x.replace(",", ".").replace("- ", "-") for x in czesci)


_JEDNOSTKI = r"(?:zł|z[lł]|pln|eur|usd|gbp|chf|czk|kg|g|dag|mg|t|km|m|cm|mm|m2|m²|m3|m³|ha|ml|h|godz|min|szt|x|kwh|w|kw|v|r|gb|mb)"


def _czyste(t: str) -> bool:
    return re.fullmatch(r"[-+(]?\d[\d.,:/ -]*[)%]?", t) is not None


def _bez_smieci(t: str) -> str:
    """„12 727,7šŘŚ” jako „12 727,7?”: widać, że końcówki nikt nie odczytał."""
    return re.sub(r"(?<=[\d.,])[^\W\d_][^\s\d]*", "?", t)


def _smiec(t: str) -> bool:
    """Liczba, której końcówkę system odczytał jako litery („29 658,4łîŚ”): cyfry pod nią są nieznane."""
    for x in t.split():
        if not re.search(r"\d", x):
            continue
        if re.search(r"\d[.,]\d(?:zł|z[lł])", x, re.IGNORECASE):  # 233,3zł to zwykle 233,32 bez ostatniej cyfry
            return True
        x = re.sub(rf"(?<=\d){_JEDNOSTKI}[.,;)]*$", "", x, flags=re.IGNORECASE)
        if re.search(r"\d[.,]\d+[^\W\d_]|\d[^\W\d_a-zA-Z²³]|[^\W\d_a-zA-Z]\d", x):
            return True
    return False


_ZNAKI_PL = dict(zip("ąćęłńóśźż", ("a", "c", "e", "ltf", "n", "o", "s", "z", "z"), strict=True))


def _litery(a: str, b: str) -> str | None:
    """Jedno słowo z dwóch odczytów, które różnią się tylko polskimi znakami albo odstępem: kreskę i ogonek system gubi,
    a nie dodaje („Sruba” i „Śruba”, „pom iedzy” i „pomiędzy”). None: to nie jest to samo słowo."""
    x, y = a.replace(" ", ""), b.replace(" ", "")
    if len(x) != len(y):
        return None
    znaki = []
    for p, q in zip(x, y, strict=True):
        if p == q or p.lower() in _ZNAKI_PL.get(q.lower(), ""):
            znaki.append(q)
        elif q.lower() in _ZNAKI_PL.get(p.lower(), "") or {p.lower(), q.lower()} == {"ż", "ź"}:
            znaki.append(p)
        else:
            return None
    po_kolei = iter(znaki)
    return "".join(z if z == " " else next(po_kolei) for z in (a if a.count(" ") <= b.count(" ") else b))


def _adres(t: str) -> bool:
    """Adres maila albo strony: jedna zła litera i nie działa, więc sprawdzam go tak jak liczbę."""
    return re.search(r"\S@|@\S|(?i:www\.|https?:)", t) is not None


@dataclass
class _Spor:
    """Liczba, której dwa odczyty strony nie potwierdziły, albo ślad pisma, którego nie zobaczyły wcale. Czyta ją jeszcze
    dwa razy wycinek z samą liczbą."""

    linia: list[Slowo]
    pierwsze: list[Slowo]
    drugie: list[Slowo]
    slad: Slowo | None = None
    wycinki: list[str] = field(default_factory=list)
    adres: bool = False

    @property
    def strony(self) -> list[str]:
        return [t for t in (_razem(self.pierwsze), _razem(self.drugie)) if t]

    @property
    def miejsce(self) -> tuple[float, float, float, float]:
        slowa = [self.slad] if self.slad else self.pierwsze + self.drugie
        h = max(s.pismo for s in slowa)
        y = statistics.median(s.y for s in slowa)
        return min(s.lewo for s in slowa) - 0.25 * h, y - 1.2 * h, max(s.prawo for s in slowa) + 0.25 * h, y + 0.5 * h


def _razem(slowa: list[Slowo]) -> str:
    return " ".join(s.tekst for s in sorted(slowa, key=lambda s: s.lewo))


def _porownaj(a: list[list[Slowo]], b: list[list[Slowo]]) -> list[_Spor]:
    """Liczby, w których dwa odczyty widzą co innego albo oba widzą litery zamiast końcówki."""
    spory: list[_Spor] = []
    drugie = [w for k in b for w in k]
    uzyte: set[int] = set()
    for linia in list(a):
        blisko = [w for w in drugie if abs(w.y - linia[0].y) < 6 * linia[0].pismo]
        grupy: list[tuple[list[Slowo], list[Slowo]]] = []
        for s in linia:
            moje = [
                w
                for w in blisko
                if abs(w.y - s.y) < 0.6 * max(s.pismo, w.pismo)
                and min(s.prawo, w.prawo) - max(s.lewo, w.lewo) > 0.35 * min(s.prawo - s.lewo, w.prawo - w.lewo)
            ]
            razem = grupy and (
                any(w is x for w in moje for x in grupy[-1][1])
                or (  # „12 152,77” to jedna liczba z dwóch słów
                    s.lewo - grupy[-1][0][-1].prawo < _POLE * s.pismo
                    and _czyste(grupy[-1][0][-1].tekst)
                    and re.match(r"\d", s.tekst)
                )
            )
            if razem:
                grupy[-1][0].append(s)
                grupy[-1][1].extend(w for w in moje if all(w is not x for x in grupy[-1][1]))
            else:
                grupy.append(([s], moje))
        for g1, g2 in grupy:
            uzyte.update(map(id, g2))
            t1, t2 = _razem(g1), _razem(g2)
            if t1 != t2 and (_adres(t1) or _adres(t2)):
                spory.append(_Spor(linia, g1, g2, adres=True))
            elif cyfry(t1) != cyfry(t2) or _smiec(t1) or _smiec(t2):
                spory.append(_Spor(linia, g1, g2))
            elif t1 != t2 and (t := _litery(t1, t2)):
                if len(t.split()) == len(g1):
                    for s, x in zip(g1, t.split(), strict=True):
                        s.tekst = x
                elif len(t.split()) == 1:
                    g1[0].tekst, g1[0].prawo = t, g1[-1].prawo
                    linia[:] = [s for s in linia if all(s is not x for x in g1[1:])]
    for k in b:  # to, czego pierwszy odczyt nie zobaczył wcale
        for w in k:
            if id(w) in uzyte:
                continue
            if re.search(r"\d", w.tekst) or _adres(w.tekst):
                spory.append(_Spor([], [], [w], adres=_adres(w.tekst)))
            elif re.search(r"[^\W_]", w.tekst):
                a.append([w])
    return spory


def _rozstrzygnij(s: _Spor) -> tuple[str, bool]:
    """Tekst i czy jest pewny. Pewny jest ten, który widać w odczycie strony i jeszcze raz gdzie indziej, a inne odczyty
    najwyżej urwały mu kawałek. Dwa odczyty tego samego wycinka starczą, gdy strona widziała tylko początek."""
    strony, wycinki = s.strony, [t for t in s.wycinki if t]
    if s.slad:
        if len(wycinki) == 2 and cyfry(wycinki[0]) == cyfry(wycinki[1]) and not _smiec(wycinki[0]):
            if re.search(r"\d", wycinki[0]) or wycinki[0] == wycinki[1]:
                return wycinki[0], True
            if t := _litery(*wycinki):
                return t, True
            # różne słowa z tego samego miejsca pokazuję oba; bazgroły (podpis, znak firmy) nie są do siebie podobne
            podobne = difflib.SequenceMatcher(None, *(t.casefold() for t in wycinki)).ratio() > 0.6
            return (wycinki[1], False) if podobne and len(wycinki[1]) > 3 else ("", True)
        return next((_bez_smieci(t) for t in wycinki if re.search(r"\d", t)), ""), False
    if s.adres:
        ile = Counter("".join(t.split()) for t in strony + wycinki)
        ze_strony = "".join(strony[-1].split())  # drugi odczyt jest w większej rozdzielczości
        naj = max(ile, key=lambda t: (ile[t], t == ze_strony))
        return naj, ile[naj] > 1
    dobre = [t for t in strony + wycinki if not _smiec(t)]
    if not dobre:
        return _bez_smieci(strony[0]), False
    glosy = Counter(cyfry(t) for t in dobre)
    na_stronie = {cyfry(t) for t in strony if not _smiec(t)}
    wygrywa = max(glosy, key=lambda c: (glosy[c], c in na_stronie, len(c)))
    if wygrywa not in na_stronie:  # wycinek uciął początek, który strona widziała
        wygrywa = max((c for c in na_stronie if wygrywa and wygrywa in c), key=len, default=wygrywa)
    tekst = next((t for t in dobre if cyfry(t) == wygrywa and _czyste(t)), None) or next(
        t for t in dobre if cyfry(t) == wygrywa
    )
    if not wygrywa:
        return tekst, glosy[wygrywa] > 1
    if na_stronie:
        potwierdzone = wygrywa in na_stronie
    else:
        potwierdzone = all(wygrywa.startswith(cyfry(re.sub(r"[^\W\d_]\S*", "", t)).rstrip(".")) for t in strony)
    return tekst, glosy[wygrywa] > 1 and potwierdzone and all(c in wygrywa for c in glosy)


def _wstaw(kawalki: list[list[Slowo]], spory: list[_Spor]) -> list[tuple[str, str]]:
    """Rozstrzygnięte liczby na swoje miejsca; zwraca te, które zostają niepewne, z innymi odczytami."""
    pary = []
    for s in spory:
        tekst, pewny = _rozstrzygnij(s)
        odczyty = [t for t in (*s.strony, *s.wycinki) if t]
        if s.slad and len(tekst) < 2 and not re.search(r"\d", tekst):
            continue
        if s.pierwsze:
            g = s.pierwsze
            if tekst != _razem(g):
                g[0].tekst, g[0].prawo = tekst, g[-1].prawo
                for x in g[1:]:
                    s.linia.remove(x)
                g = g[:1]
        else:
            w = s.slad or s.drugie[0]
            if not re.search(r"\d", tekst) and not s.slad and not s.adres:
                continue
            g = [Slowo(w.lewo, w.prawo, w.y, w.pismo, tekst)]
            kawalki.append(g)
        if not pewny:
            for x in g:
                x.watpliwe = len(pary)
            pary.append((tekst, "” albo „".join(dict.fromkeys(t for t in odczyty if t != tekst))))
    return pary


# --- wycinki ------------------------------------------------------------------------------------------------------------


NA_WYCINKACH = 40  # liczb na jednym obrazie do trzeciego odczytu
MAX_SPOROW = 120  # na stronie; więcej to strona nieczytelna i trzeba ją obejrzeć
_WIERSZ = 110  # pikseli na wycinek
# Samotnej cyfry („3” w kolumnie Lp.) system nie zauważa, a między słowami czyta ją dobrze. Wycinek stoi więc między dwoma
# znanymi słowami, które potem odcinam. Dwa odczyty: inna wielkość i inne słowa.
_SASIEDZI = (("Nr", "szt."), ("Lp.", "razem"))
_WYSOKOSCI = 60, 76


def _dokladny_kat(obraz: Path, kat: float) -> float:
    """Pola słów dają kierunek z błędem do pół stopnia, a to na szerokości kartki pół wiersza tabeli. Przy dobrym kącie
    linie pisma i przerwy między nimi najmocniej się różnią."""
    from PIL import Image, ImageFilter

    maly = _prosty(obraz, kat)
    maly.thumbnail((1400, 1400))
    maly = maly.filter(ImageFilter.GaussianBlur(1.5))  # bez tego nieobrócony obraz wygrywa samą ostrością
    pole = round(0.04 * maly.width), 0, round(0.96 * maly.width), maly.height  # bez cienia na brzegach

    def ostrosc(stopnie: float) -> float:
        img = maly.rotate(stopnie, fillcolor=255, resample=Image.Resampling.BILINEAR) if stopnie else maly
        rzedy = memoryview(img.crop(pole).convert("F").resize((1, img.height), Image.Resampling.BOX).tobytes()).cast(
            "f"
        )
        return sum((a - b) ** 2 for a, b in itertools.pairwise(rzedy))

    wynik = {i: ostrosc(i / 20) for i in range(-30, 31, 5)}
    blisko = max(wynik, key=lambda i: (wynik[i], -abs(i)))
    wynik |= {i: ostrosc(i / 20) for i in range(blisko - 4, blisko + 5) if i not in wynik}
    najlepszy = max(wynik, key=lambda i: (wynik[i], -abs(i)))
    return kat + math.radians(najlepszy / 20) if wynik[najlepszy] > 1.05 * wynik[0] else kat


def _prosty(obraz: Path, kat: float) -> Any:
    from PIL import Image

    with Image.open(obraz) as img:
        szary = img.convert("L")
    if abs(kat) < 1e-4:
        return szary
    return szary.rotate(math.degrees(kat), expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)


def _wyrownaj(prosty: Any, skala: float, kawalki: list[list[Slowo]]) -> None:
    """Dokładna linia pisma z obrazu. System podaje pola słów z błędem do kilku punktów, a wtedy numer i nazwa z jednego
    wiersza tabeli wyglądają jak dwa wiersze."""
    from PIL import Image

    for k in kawalki:
        h = k[0].pismo
        y = statistics.median(s.y for s in k)
        gora, dol = round((y - 1.1 * h) * skala), round((y + 0.4 * h) * skala)
        pole = max(0, round(k[0].lewo * skala)), max(0, gora), round(k[-1].prawo * skala), min(prosty.height, dol)
        if pole[2] - pole[0] < 3 or pole[3] - pole[1] < 5:
            continue
        # średnia ciemność każdego rzędu pikseli: pod linią pisma są już tylko ogonki
        wycinek = prosty.crop(pole)
        rzedy = wycinek.resize((1, pole[3] - pole[1]), Image.Resampling.BOX).tobytes()
        jasno = sorted(rzedy)[int(0.85 * len(rzedy))]
        ciemnosc = [max(0, jasno - v) for v in rzedy]
        srodek = round((y - 0.45 * h) * skala) - pole[1]  # rząd na pewno w środku liter
        if not 0 <= srodek < len(ciemnosc):
            continue
        prog = 0.35 * max(ciemnosc[max(0, srodek - 3) : srodek + 4])
        i = j = srodek
        while j < len(ciemnosc) and j - i <= 0.2 * h * skala:  # w „5” jest pod daszkiem jasny pasek
            i = j if ciemnosc[j] >= prog else i
            j += 1
        i += 1
        if prog > 3 and abs((pole[1] + i) / skala - y) <= 0.35 * h:
            for s in k:
                s.y = (pole[1] + i) / skala


_BLOK = 12  # pikseli: tyle linii uśredniam wzdłuż, więc kawałek litery znika, a kreska zostaje
_CIEMNIEJ, _PELNE = 20, 180  # o tyle kreska jest ciemniejsza od kartki i tyle z 255 jej kawałka musi takie być
MAX_KRESEK = 3000  # na stronie; więcej to zdjęcie albo rysunek


def _kreski(prosty: Any, skala: float) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Linie narysowane na kartce, w punktach: ramki i kratki tabel. Kreska jest ciemniejsza od tego, co ma po obu
    stronach, więc tło nagłówka i cień na brzegu kartki nią nie są."""
    from PIL import Image, ImageChops

    wynik = []
    for pion, najkrotsza in ((False, 25), (True, 9)):  # punktów; pionowa kreska ma choć wysokość wiersza
        img = prosty.transpose(Image.Transpose.TRANSPOSE) if pion else prosty
        ciemne = Image.new("L", img.size)
        for grubosc in (1.3, 3.0):  # cienka linia i gruba: z bliska gruba nie ma jasnych boków
            d = max(3, round(grubosc * skala))
            obok = ImageChops.darker(ImageChops.offset(img, 0, d), ImageChops.offset(img, 0, -d))
            ciemne = ImageChops.lighter(
                ciemne, ImageChops.subtract(obok, img).point(lambda v: 255 if v > _CIEMNIEJ else 0)
            )
        ciemne = ciemne.resize((max(1, img.width // _BLOK), img.height), Image.Resampling.BOX)
        szer = ciemne.width
        blok = img.width / szer / skala
        mapa = ciemne.point(lambda v: 1 if v > _PELNE else 0).tobytes()
        razem = max(3, round(najkrotsza / blok))
        szukaj = re.compile(rb"\x01{%d,}(?:\x00\x01{%d,})*" % (razem, razem))
        otwarte: list[list[float]] = []  # od, do, suma wysokości, ile, ostatni wiersz i jego od, do
        gotowe: list[list[float]] = []
        for y in range(ciemne.height):
            for m in szukaj.finditer(mapa, y * szer, (y + 1) * szer):
                od, do = m.start() - y * szer, m.end() - y * szer
                for o in otwarte:  # lekko krzywa linia schodzi z wiersza na wiersz
                    if y - o[4] <= 2 and od <= o[6] + 2 and do >= o[5] - 2:
                        o[:] = min(o[0], od), max(o[1], do), o[2] + y, o[3] + 1, y, od, do
                        break
                else:
                    otwarte.append([od, do, y, 1, y, od, do])
            gotowe += [o for o in otwarte if y - o[4] > 2]
            otwarte = [o for o in otwarte if y - o[4] <= 2]
        kreski = [
            (o[2] / o[3] / skala, (o[0] - 0.7) * blok, (o[1] + 0.7) * blok)  # skrajny kawałek jest niepełny
            for o in gotowe + otwarte
        ]
        wynik.append(kreski if len(kreski) <= MAX_KRESEK else [])
    return wynik[0], _bez_liter(wynik[0], wynik[1])


def _bez_liter(poziome: list[tuple[float, float, float]], pionowe: list[tuple[float, float, float]]) -> list:
    """Pionowe linie bez trzonków liter, które stanęły jeden pod drugim. Krótka kreska dzieli komórki, gdy sięga od
    linii do linii albo jest kawałkiem dłuższej."""
    dlugie = [x for x, a, b in pionowe if b - a >= 30]

    def dotyka(x: float, y: float) -> bool:
        return any(abs(y - h) <= 1.6 and od - 3 <= x <= do + 3 for h, od, do in poziome)

    return [
        (x, a, b)
        for x, a, b in pionowe
        if b - a >= 30 or any(abs(x - d) <= 1.5 for d in dlugie) or (dotyka(x, a) and dotyka(x, b))
    ]


def _slady(prosty: Any, skala: float, kawalki: list[list[Slowo]]) -> list[_Spor]:
    """Pismo, którego żaden odczyt nie zauważył: system pomija pojedyncze cyfry stojące osobno (Lp., ilość w tabeli)."""
    from PIL import Image, ImageDraw

    if not kawalki:
        return []
    pismo = statistics.median(k[0].pismo for k in kawalki)
    img = prosty.copy()
    rysuj = ImageDraw.Draw(img)
    for s in (s for k in kawalki for s in k):
        m = 0.15 * s.pismo
        pole = s.lewo - m, s.y - 1.15 * s.pismo, s.prawo + m, s.y + 0.5 * s.pismo
        rysuj.rectangle([x * skala for x in pole], fill=255)
    male = img.resize((max(1, round(img.width / skala)), max(1, round(img.height / skala))), Image.Resampling.BOX)
    szer, wys = male.size
    mapa = bytearray(male.point(lambda v: 1 if v < 215 else 0).tobytes())
    plamy = []
    i = mapa.find(1)
    while i >= 0:
        stos, x0, x1, y0, y1, ile = [i], i % szer, i % szer, i // szer, i // szer, 0
        mapa[i] = 0
        while stos:
            y, x = divmod(stos.pop(), szer)
            ile += 1
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for yy in range(max(y - 1, 0), min(y + 2, wys)):
                for xx in range(max(x - 1, 0), min(x + 2, szer)):
                    if mapa[k := yy * szer + xx]:
                        mapa[k] = 0
                        stos.append(k)
        if 0.4 * pismo <= y1 - y0 + 1 <= 1.6 * pismo and x1 - x0 < 15 * pismo and ile >= 0.5 * pismo:
            plamy.append((x0, y0, x1 + 1, y1 + 1))
        i = mapa.find(1, i)
    razem: list[list[int]] = []
    for x0, y0, x1, y1 in sorted(plamy):
        for r in razem:
            if x0 - r[2] < 0.5 * pismo and min(y1, r[3]) - max(y0, r[1]) > 0.5 * min(y1 - y0, r[3] - r[1]):
                r[1], r[2], r[3] = min(y0, r[1]), max(x1, r[2]), max(y1, r[3])
                break
        else:
            razem.append([x0, y0, x1, y1])
    return [
        _Spor([], [], [], Slowo(x0, x1, y1, max(pismo, (y1 - y0) * 1.0), ""))
        for x0, y0, x1, y1 in razem
        if x1 - x0 < 15 * pismo
    ]


def _wycinki(prosty: Any, skala: float, spory: list[_Spor], cele: list[Path]) -> None:
    """Sporne liczby jedna pod drugą na białej kartce, każda między dwoma znanymi słowami."""
    from PIL import Image, ImageDraw, ImageFont

    for cel, wysokosc, (przed, po) in zip(cele, _WYSOKOSCI, _SASIEDZI, strict=True):
        kartka = Image.new("L", (1900, _WIERSZ * len(spory) + 40), 255)
        rysuj, pismo = ImageDraw.Draw(kartka), ImageFont.load_default(wysokosc)
        for i, s in enumerate(spory):
            pole = [round(x * skala) for x in s.miejsce]
            w = prosty.crop((max(pole[0], 0), max(pole[1], 0), min(pole[2], prosty.width), min(pole[3], prosty.height)))
            k = min(wysokosc / max(w.height, 1), 1300 / max(w.width, 1))
            w = w.resize((max(1, round(w.width * k)), max(1, round(w.height * k))), Image.Resampling.LANCZOS)
            y = 20 + i * _WIERSZ + (_WIERSZ - wysokosc) // 2
            x = 100 + round(rysuj.textlength(przed, font=pismo)) + 12
            rysuj.text((100, y - wysokosc // 10), przed, font=pismo, fill=30)
            kartka.paste(w, (x, y + (wysokosc - w.height) // 2))
            rysuj.text((x + w.width + 12, y - wysokosc // 10), po, font=pismo, fill=30)
        _zapisz(kartka, cel)


def _z_wycinkow(linie: list | None, spory: list[_Spor], sasiedzi: tuple[str, str]) -> None:
    wysokosc = _WIERSZ * len(spory) + 40
    wiersze: dict[int, list[tuple[float, str]]] = {}
    for _, slowa in linie or []:
        for t, x, y, *_, gy in slowa:
            i = int(((1 - (y + gy) / 2) * wysokosc - 20) // _WIERSZ)
            wiersze.setdefault(i, []).append((x, t))
    przed, po = (re.escape(x.rstrip(".")) for x in sasiedzi)
    for i, s in enumerate(spory):
        t = " ".join(t for _, t in sorted(wiersze.get(i, [])))
        m = re.fullmatch(rf"{przed}[.,:]?\s*(.*?)\s*{po}\.?", t, re.IGNORECASE)
        slowa = m[1].split() if m else []
        znane = {x for t in s.strony for x in t.split()}
        if len(slowa) > 1 and len(slowa[0]) == 1 and slowa[0] not in znane:  # skrawek sąsiedniej litery na brzegu
            slowa = slowa[1:]
        if len(slowa) > 1 and len(slowa[-1]) == 1 and slowa[-1] not in znane:
            slowa = slowa[:-1]
        s.wycinki.append(" ".join(slowa))


@dataclass
class _Porownana:
    nr: int
    wysokosc: float
    kat: float
    kawalki: list[list[Slowo]]
    inne: list[str]
    spory: list[_Spor]
    poziome: list[tuple[float, float, float]] = field(default_factory=list)
    pionowe: list[tuple[float, float, float]] = field(default_factory=list)

    def gotowa(self, po_polsku: bool) -> Strona:
        pary = _wstaw(self.kawalki, self.spory)
        linie = _wiersze(self.kawalki)
        y = linie[-1][0].y if linie else 0.0
        for t in self.inne:  # pieczątka bokiem, napis na marginesie: na końcu, żeby nie rozcinał zdań
            y += 30
            linie.append([Slowo(0, 100, y, 10, t)])
        return Strona(self.nr, max(self.wysokosc, y + 10), linie, pary, po_polsku, self.poziome, self.pionowe)


def _dwa_odczyty(nr: int, szer: float, wys: float, kat: float, a: list, b: list) -> _Porownana:
    pierwszy, inne, dol = _kawalki(a, szer, wys, kat)
    drugi, _, _ = _kawalki(b, szer, wys, kat)
    return _Porownana(nr, dol, kat, pierwszy, inne, _porownaj(pierwszy, drugi))


# --- tekst dla modelu -----------------------------------------------------------------------------------------------------


def _linia_tekstem(linia: list[Slowo], pary: list[tuple[str, str]]) -> str:
    wynik = ""
    for i, s in enumerate(linia):
        if i:
            wynik += " | " if s.lewo - linia[i - 1].prawo > max(_POLE, 1.2) * s.pismo else " "
        wynik += s.tekst
        if s.watpliwe >= 0 and (i + 1 == len(linia) or linia[i + 1].watpliwe != s.watpliwe):
            inne = pary[s.watpliwe][1]
            wynik += f" [NIEPEWNE, {f'może „{inne}”' if inne else 'widać słabo'}]"
    return wynik


def _dzien_jest(d: str, m: str, r: str) -> bool:
    for dd, mm in ((d, m), (m, d)):
        try:
            date(int(r), int(mm), int(dd))
        except ValueError:
            continue
        return True
    return False


def bledne_numery(t: str) -> list[str]:
    """Numery z cyfrą kontrolną, które jej nie spełniają, i daty, których nie ma w kalendarzu."""
    from openkamil import pamiec_firma

    zle = []
    for m in re.finditer(
        r"(?i)\bNIP\b[^\d\n]{0,12}?(?:(?<![A-Z]{2})|(?<=NIP))(?:PL)?[ :]*((?:\d[ -]?){8,11}\d)(?!\d)", t
    ):
        if not pamiec_firma._nip_ok(m[1]):
            zle.append(f"NIP {m[1].strip()} nie ma dobrej cyfry kontrolnej")
    for m in re.finditer(r"(?i)\bPESEL\b[^\d\n]{0,12}(\d{11})(?!\d)", t):
        if sum(int(c) * w for c, w in zip(m[1], (1, 3, 7, 9, 1, 3, 7, 9, 1, 3, 1), strict=True)) % 10:
            zle.append(f"PESEL {m[1]} nie ma dobrej cyfry kontrolnej")
    for m in re.finditer(r"(?<![\d.,])(?:PL ?)?\d{2}(?: ?\d{4}){6}(?![\d.,]*\d)", t):
        if pamiec_firma._iban_ok(m[0]) is False:
            zle.append(f"numer konta {m[0]} nie ma dobrej cyfry kontrolnej")
    for m in re.finditer(r"(?<![\d./-])(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d\d)(?!\d)", t):
        if not _dzien_jest(m[1], m[2], m[3]):
            zle.append(f"daty {m[0]} nie ma w kalendarzu")
    return list(dict.fromkeys(zle))


def watpliwosci(s: Strona) -> list[str]:
    """Miejsca na stronie do sprawdzenia przez człowieka."""
    wynik = [f"„{a}” albo „{b}”" if b else f"„{a}” (widać słabo)" for a, b in s.watpliwe]
    czysty = "\n".join(" ".join(x.tekst for x in linia) for linia in s.linie)
    return wynik + [f"{x} (zły odczyt albo błąd w dokumencie)" for x in bledne_numery(czysty)]


def do_sprawdzenia(odczytane: Iterable[Strona]) -> list[str]:
    """Niepewne miejsca z numerami stron; to samo na wielu stronach (numer konta w stopce) jest jeden raz."""
    gdzie: dict[str, list[int]] = {}
    for s in odczytane:
        for x in watpliwosci(s):
            if s.nr not in gdzie.setdefault(x, []):
                gdzie[x].append(s.nr)
    return [f"strona {', '.join(map(str, n))}: {x}" for x, n in gdzie.items()]
