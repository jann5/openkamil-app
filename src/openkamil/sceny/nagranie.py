"""Klatki sceny albo własnego programu prosto do pliku MP4, w częściach.

Klatki nie zapisują się na dysku: każda idzie od razu do kodera. Obraz powstaje po kilka sekund, każda część to osobny
mały plik. Gdy praca się przerwie, następne wywołanie z tą samą sceną bierze gotowe części i rysuje tylko resztę. Na
koniec części łączą się bez ponownego kodowania i dostają dźwięk.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import film
from openkamil import film_dzwiek as fd
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.projekty import pliki
from openkamil.sceny import fakty
from openkamil.sceny.silnik import Klatka, Silnik

if TYPE_CHECKING:
    from PIL.Image import Image

CZESC_S = 4
TRZYMAMY_S = 2 * 24 * 3600
FPS = (24, 25, 30, 50, 60)
BITY_NA_PUNKT = 0.17  # drobne szczegóły, ziarno i szybki ruch bez kostek


@dataclass
class Dzwiek:
    plik: Path
    start: float = 0.0
    od: float = 0.0
    do: float | None = None
    glosno: float = 1.0
    rola: str = "efekt"  # mowa: muzyka pod nią cichnie; muzyka: w tle przez cały film


@dataclass
class Scena:
    folder: Path  # to, co scena widzi
    strona: str  # plik HTML względem folderu; pusty: same klatki
    szer: int
    wys: int
    fps: int
    sekundy: float
    zalaczniki: tuple[Path, ...] = ()
    klatki: list[str] = field(default_factory=list)  # gotowe obrazy zamiast strony
    dzwieki: list[Dzwiek] = field(default_factory=list)
    limit: int = 0

    @property
    def ile(self) -> int:
        return max(1, round(self.sekundy * self.fps))


@dataclass
class Nagrane:
    sekundy: float
    arkusz: bytes
    na_arkuszu: str
    fakty: fakty.Fakty
    uwagi: list[str]
    z_poprzednich: int  # ile klatek było gotowych z przerwanej pracy
    trwalo_s: float
    glosnosc: float | None


# --- kadry bez filmu -----------------------------------------------------------------------------------------------------
@dataclass
class Kadry:
    obrazy: list[tuple[float, Image]]
    teksty: list[tuple[float, list[dict[str, Any]]]]
    uwagi: list[str]
    s_na_klatke: float


def kadry(s: Scena, numery: list[int], postep: film.Postep, skala: float = 1.0) -> Kadry:
    """Wybrane klatki sceny, napisy na nich, uwagi strony i średni czas rysowania jednej."""
    postep.krok("otwieram scenę")
    with Silnik(s.folder, s.zalaczniki, postep.stop) as silnik:
        silnik.otworz(s.strona, s.szer, s.wys, skala)
        zegar = time.monotonic()
        wynik: list[tuple[float, Image]] = []
        teksty = []
        # Pierwsza klatka czeka jeszcze na kartę graficzną i kroje, więc sama mówiłaby o filmie dziesięć razy za długo:
        # przy jednym kadrze czas liczy się z następnej klatki.
        jeden = len(numery) == 1 and s.ile > 1
        pary = sorted({numery[0], numery[0] + 1 if numery[0] + 1 < s.ile else numery[0] - 1}) if jeden else numery
        pierwsza = 0.0
        for k in silnik.klatki(pary, s.fps, 1):
            pierwsza = pierwsza or time.monotonic()
            if k.nr in numery:
                postep.krok("rysuję klatki", len(wynik) / len(numery))
                wynik.append((k.nr / s.fps, k.obraz()))
                teksty.append((k.nr / s.fps, k.teksty or []))
        if len(pary) > 1:
            zegar = pierwsza
        krokow = max(1, len(pary) - 1) if silnik.z_czasu else max(1, pary[-1] - pary[0])
        return Kadry(wynik, teksty, silnik.uwagi, (time.monotonic() - zegar) / krokow)


# --- film ----------------------------------------------------------------------------------------------------------------
def nagraj(s: Scena, odcisk: str, cel: Path, tmp: Path, postep: film.Postep) -> Nagrane:
    if s.sekundy > film.MAX_S:
        raise BladPamieci(
            f"film może trwać do {film.MAX_S // 60} min; podziel go na części i połącz je przez film_zloz"
        )
    nazwa, opcje = film.koder((s.szer, s.wys))
    bity = _bity(s)
    czesci = _katalog_czesci(s, odcisk, bity)
    film.miejsce_na_dysku(s.sekundy * (bity / 4 + fd.HZ * 8) + 300 * 1024**2, tmp, cel.parent, czesci)
    na_czesc = CZESC_S * s.fps
    zakresy = [(a, min(s.ile, a + na_czesc)) for a in range(0, s.ile, na_czesc)]
    brak = [i for i, _ in enumerate(zakresy) if not all((czesci / f"{i:04}.{x}").is_file() for x in ("mp4", "json"))]
    gotowe = sum(b - a for i, (a, b) in enumerate(zakresy) if i not in brak)
    uwagi: list[str] = []
    zegar = time.monotonic()
    if brak:
        potrzebne = [n for i in brak for n in range(*zakresy[i])]
        zrodlo = _ze_strony(s, potrzebne, postep, uwagi) if s.strona else _z_plikow(s, potrzebne)
        for i in brak:
            a, b = zakresy[i]
            robocza = czesci / f"{i:04}.robocza"
            teksty = []
            with _Zapis(robocza, s, bity, nazwa, opcje) as z:
                for n in range(a, b):
                    if n % 5 == 0:
                        zrobione = gotowe + n - a + sum(zakresy[j][1] - zakresy[j][0] for j in brak if j < i)
                        postep.krok("rysuję film", 0.02 + 0.93 * zrobione / s.ile)
                    k = next(zrodlo, None)
                    if k is None or k.nr != n:
                        raise BladPamieci(f"brakuje klatki {n} ({n / s.fps:.2f} s). Nagraj jeszcze raz")
                    z.dodaj(k)
                    if k.teksty is not None:
                        teksty.append((n / s.fps, k.teksty))
            (czesci / f"{i:04}.json").write_text(json.dumps(teksty), encoding="utf-8")
            robocza.replace(czesci / f"{i:04}.mp4")
        for _ in zrodlo:  # zamknięcie silnika po ostatniej klatce
            pass
    postep.krok("łączę obraz z dźwiękiem", 0.96)
    roboczy = tmp / "film.mp4"
    glosnosc = _polacz(s, [czesci / f"{i:04}.mp4" for i in range(len(zakresy))], roboczy, tmp, postep)
    trwa = film.dlugosc_wideo(roboczy)
    if abs(trwa - s.ile / s.fps) > 0.2:
        shutil.rmtree(czesci, ignore_errors=True)
        raise BladPamieci(f"film wyszedł za krótki ({trwa:.1f} s zamiast {s.ile / s.fps:.1f} s). Nagraj go jeszcze raz")
    pomiary = [
        (t, x)
        for i in range(len(zakresy))
        for t, x in json.loads((czesci / f"{i:04}.json").read_text(encoding="utf-8"))
    ]
    f = fakty.zmierz(roboczy, trwa, postep, pomiary, s.szer, s.wys)
    arkusz, na_arkuszu = fakty.arkusz(roboczy, trwa, s.ile, f)
    shutil.move(roboczy, cel)
    shutil.rmtree(czesci, ignore_errors=True)
    return Nagrane(trwa, arkusz, na_arkuszu, f, uwagi, gotowe, time.monotonic() - zegar, glosnosc)


def _ze_strony(s: Scena, numery: list[int], postep: film.Postep, uwagi: list[str]) -> Iterator[Klatka]:
    postep.krok("otwieram scenę")
    with Silnik(s.folder, s.zalaczniki, postep.stop) as silnik:
        silnik.otworz(s.strona, s.szer, s.wys)
        yield from silnik.klatki(numery, s.fps, max(1, round(s.fps / fakty.POMIAR_NAPISOW)))
        uwagi += silnik.uwagi


def _z_plikow(s: Scena, numery: list[int]) -> Iterator[Klatka]:
    from PIL import Image as Im
    from PIL import ImageOps

    for n in numery:
        plik = s.klatki[min(n, len(s.klatki) - 1)]
        try:
            with pliki.otworz(s.folder, plik) as f, Im.open(f) as o:
                img = o.convert("RGB")
        except (OSError, ValueError):
            raise BladPamieci(f"„{plik}” nie jest obrazem, który da się odczytać. Zrób tę klatkę jeszcze raz") from None
        if img.size != (s.szer, s.wys):
            img = ImageOps.pad(img, (s.szer, s.wys))
        yield Klatka(n, s.szer, s.wys, bytearray(img.convert("RGBA").tobytes("raw", "BGRA")))


class _Zapis:
    """Jedna część filmu: sam obraz, własna klatka kluczowa na początku."""

    def __init__(self, plik: Path, s: Scena, bity: int, nazwa: str, opcje: dict[str, str]) -> None:
        import av

        self._s, self._nr = s, 0
        self._k = av.open(str(plik), "w", format="mp4")
        self._v = film.strumien(self._k, (s.szer, s.wys), bity, nazwa, opcje, s.fps)
        self._v.codec_context.max_b_frames = 0  # części łączymy bez kodowania, więc kolejność klatek musi być prosta

    def __enter__(self) -> _Zapis:
        return self

    def dodaj(self, k: Klatka) -> None:
        import av
        import numpy as np

        if (k.szer, k.wys) != (self._s.szer, self._s.wys):
            raise BladPamieci(f"klatka ma {k.szer}×{k.wys} zamiast {self._s.szer}×{self._s.wys}. Nagraj jeszcze raz")
        f = av.VideoFrame.from_ndarray(np.frombuffer(k.bgra, np.uint8).reshape(k.wys, k.szer, 4), format="bgra")
        yuv = film.na_yuv(f, self._nr, self._s.fps)
        self._nr += 1
        self._k.mux(self._v.encode(yuv))

    def __exit__(self, blad: object, *_: object) -> None:
        try:
            if blad is None:
                self._k.mux(self._v.encode())
        finally:
            self._k.close()


def _polacz(s: Scena, czesci: list[Path], cel: Path, tmp: Path, postep: film.Postep) -> float | None:
    import av
    import numpy as np

    sciezka = fd.Sciezka(tmp / "dzwiek.raw", s.ile / s.fps)
    muzyka = None
    probki: list[np.ndarray] = []
    try:
        for d in s.dzwieki:
            postep.krok("układam dźwięk", 0.96)
            if d.rola == "muzyka":
                continue
            do = d.do if d.do is not None else d.od + max(0.0, s.sekundy - d.start)
            sciezka.dodaj_plik(d.plik, d.od, do, d.start, d.glosno, mowa=d.rola == "mowa")
        for d in s.dzwieki:
            if d.rola == "muzyka":
                muzyka = fd.Muzyka(d.plik, d.glosno, sciezka)
        with av.open(str(cel), "w", format="mp4", options={"movflags": "+faststart"}) as wy:
            v: Any = None
            a: fd.Zapis | None = None
            przed = 0
            na_sekunde = s.fps
            for i, plik in enumerate(czesci):
                postep.krok("łączę obraz z dźwiękiem", 0.97)
                with av.open(str(plik)) as we:
                    zrodlo = we.streams.video[0]
                    if v is None:
                        v = wy.add_stream_from_template(zrodlo)
                        if sciezka.cos or muzyka is not None:
                            a = fd.Zapis(wy)
                    baza = zrodlo.time_base or Fraction(1, 90000)
                    przesun = round(Fraction(przed, s.fps) / baza)
                    n = 0
                    for p in we.demux(zrodlo):
                        if p.pts is None:
                            continue
                        p.pts += przesun
                        p.dts = p.pts
                        p.time_base = baza
                        p.stream = v
                        wy.mux(p)
                        n += 1
                od, do = przed, przed + n
                przed = do
                if a is not None:
                    for x in range(od, do, na_sekunde):
                        p0, p1 = round(x * fd.HZ / s.fps), round(min(do, x + na_sekunde) * fd.HZ / s.fps)
                        k = sciezka.kawalek(p0, min(sciezka.n, p1))
                        if muzyka is not None:
                            k = k + muzyka.kawalek(p0, p0 + len(k))
                        k = fd.lagodnie(np.asarray(k, np.float32))
                        if i * CZESC_S < 60:
                            probki.append(k)
                        a.dopisz(k)
            if a is not None:
                a.koniec()
    finally:
        sciezka.zamknij()
    return fd.glosnosc(np.concatenate(probki)) if probki else None


def _bity(s: Scena) -> int:
    """Tyle, ile trzeba do ostrego obrazu, ale tak, żeby plik przeszedł tam, dokąd ma iść."""
    chce = s.szer * s.wys * s.fps**0.75 * 30**0.25 * BITY_NA_PUNKT
    miejsce = s.limit * 0.85 * 8 / max(1.0, s.sekundy) - 170_000 if s.limit else chce
    if s.limit and miejsce < film.MIN_BITOW:
        raise BladPamieci(
            f"film trwa {s.sekundy / 60:.0f} min, a miejsce, do którego idzie, przyjmuje pliki do "
            f"{s.limit // 1024**2} MB: obraz byłby nieczytelny. Skróć film albo podziel go na części"
        )
    return int(min(chce, miejsce))


# --- części z przerwanej pracy -------------------------------------------------------------------------------------------
def _katalog_czesci(s: Scena, odcisk: str, bity: int) -> Path:
    """Folder części dla dokładnie tej sceny. Zmieniony kod to inny folder, więc stare klatki nie wejdą do nowego filmu."""
    glowny = ustawienia().katalog_danych / "sceny"
    klucz = json.dumps([odcisk, s.strona, s.szer, s.wys, s.fps, s.ile, bity, CZESC_S])
    k = glowny / hashlib.sha256(klucz.encode()).hexdigest()[:24]
    if glowny.is_dir():
        for x in glowny.iterdir():
            if x != k and time.time() - x.stat().st_mtime > TRZYMAMY_S:
                shutil.rmtree(x, ignore_errors=True)
    k.mkdir(parents=True, exist_ok=True)
    return k
