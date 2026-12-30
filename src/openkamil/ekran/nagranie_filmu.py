"""Nagranie okna albo ekranu do filmu MP4: H.264, 30 klatek na sekundę, dłuższy bok do 1920 px, bez dźwięku.

Dwa wątki. Jeden robi zdjęcia i zapisuje film, drugi co chwilę szuka pól haseł. Klatka trafia do pliku dopiero wtedy, gdy
pola były sprawdzone przed nią i po niej, więc hasło jest zasłonięte także w chwili, gdy pole dopiero się pokazało.

Długie przerwy bez zmian (Kamil myśli, program liczy) skracają się do chwili. Czas w filmie jest więc inny niż na
zegarze, a kroki obok filmu (`…kroki.json`) mają już czas z filmu:
  {"wersja": 1, "szer": …, "wys": …, "kroki": [{"czas_s", "co", "x", "y", "szer", "wys"}]}
Miejsce jest w pikselach filmu; krok bez miejsca (klawisz, menu) ma tam null. W „co” nie ma wpisywanego tekstu.
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
import logging
import shutil
import tempfile
import threading
import time
import zlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from PIL.Image import Image

log = logging.getLogger(__name__)
Ramka = tuple[float, float, float, float]

# Czas klatek i sprawdzeń haseł liczy perf_counter: monotonic na Windowsie stoi w miejscu po kilkanaście milisekund.
FPS = 30
ZDJEC_S = 12  # tyle razy na sekundę patrzymy na ekran; film i tak ma stałe 30 klatek
MAX_BOK = 1920
PRZERWA_S = 1.5  # dłuższe przerwy bez zmian skracamy do tylu
POWTORKA_S = 3.0  # obraz, który wraca częściej, to miganie albo kręcące się kółko, a nie coś nowego
MAX_FILM_S, MAX_ZEGAR_S = 600.0, 1800.0
HASLA_CO_S = 0.4
MAX_CZEKA = 40  # klatek czekających na sprawdzenie haseł, zanim zwolnimy
BRAK_OKNA_S = 3.0  # tyle okna może nie być (zwinięcie, przebudowa), zanim nagranie się skończy
KLIK_S = 0.6  # tak długo widać kółko w miejscu kliknięcia
KODERY = (("h264_videotoolbox", {"allow_sw": "1"}), ("h264_mf", {}))  # tylko z systemu: Mac i Windows
BEZ_KODERA = (
    "ten komputer nie ma systemowego kodera wideo H.264, więc filmu tu nie nagram. Zamiast tego zrób ekran_zrzut po "
    "każdym ważnym kroku i oddaj obrazy albo prezentację"
)


@dataclass(frozen=True)
class Zrodlo:
    """Co nagrywamy: `obraz` oddaje zdjęcie i część ekranu, którą ono pokazuje; `hasla` pola do zasłonięcia."""

    opis: str
    obraz: Callable[[], tuple[Image, Ramka]]
    hasla: Callable[[], list[Ramka]]
    kursor: Callable[[], tuple[float, float] | None]
    pula: Callable[[], Any] = contextlib.nullcontext


def ekranu(w: Any, e: Any) -> Zrodlo:
    return Zrodlo(
        f"ekran {e.nr}",
        lambda: (w.obraz_ekranu(e), e.ramka),
        w.pola_hasel,
        w.kursor,
        getattr(w, "pula", contextlib.nullcontext),
    )


def okna(w: Any, o: Any) -> Zrodlo:
    def obraz() -> tuple[Image, Ramka]:
        teraz = w.odswiez(o)
        return w.obraz_okna(teraz), teraz.ramka

    def kursor() -> tuple[float, float] | None:  # nad zasłoniętym oknem kursor należy do innego programu
        return w.kursor() if w.z_przodu()[0] == o.pid else None

    return Zrodlo(
        f"okno „{o.tytul or o.program}”",
        obraz,
        lambda: w.pola_hasel(o),
        kursor,
        getattr(w, "pula", contextlib.nullcontext),
    )


# --- koder -------------------------------------------------------------------------------------------------------------
def _strumien(kontener: Any, nazwa: str, opcje: dict, szer: int, wys: int) -> Any:  # noqa: ANN401
    s = kontener.add_stream(nazwa, rate=FPS, options=dict(opcje))
    s.width, s.height, s.pix_fmt = szer, wys, "yuv420p"
    s.bit_rate = min(max(int(szer * wys * FPS * 0.05), 800_000), 6_000_000)
    c = s.codec_context
    c.gop_size = 2 * FPS
    c.color_range = c.color_primaries = c.color_trc = c.colorspace = 1  # BT.709, zakres telewizyjny
    return s


def _na_klatke(ob: Image) -> Any:  # noqa: ANN401
    import av

    return av.VideoFrame.from_image(ob).reformat(
        format="yuv420p",
        src_colorspace="ITU709",
        dst_colorspace="ITU709",
        src_color_range="JPEG",
        dst_color_range="MPEG",
    )


@functools.lru_cache(maxsize=1)
def _koder() -> tuple[str, dict] | None:
    """Pierwszy koder, który naprawdę zapisuje: sama nazwa na liście niczego nie gwarantuje."""
    import av
    from PIL import Image as Im

    for nazwa, opcje in KODERY:
        try:
            with av.open(io.BytesIO(), "w", format="mp4") as k:
                s = _strumien(k, nazwa, opcje, 320, 240)
                for i in range(3):
                    f = _na_klatke(Im.new("RGB", (320, 240), "white"))
                    f.pts, f.time_base = i, Fraction(1, FPS)
                    k.mux(s.encode(f))
                k.mux(s.encode())
            return nazwa, opcje
        except (av.FFmpegError, ValueError, OSError):
            log.info("koder %s tu nie działa", nazwa)
    return None


class _Plik:
    """Film na dysku: stałe 30 klatek, zapis klatka po klatce."""

    def __init__(self, sciezka: Path, szer: int, wys: int) -> None:
        import av

        if (k := _koder()) is None:
            raise BladPamieci(BEZ_KODERA)
        self.klatek = 0
        self._kontener = av.open(str(sciezka), "w", format="mp4", options={"movflags": "+faststart"})
        self._strumien = _strumien(self._kontener, *k, szer, wys)

    def dopisz(self, ob: Image, razy: int) -> None:
        for _ in range(razy):
            f = _na_klatke(ob)
            f.pts, f.time_base = self.klatek, Fraction(1, FPS)
            self._kontener.mux(self._strumien.encode(f))
            self.klatek += 1

    def zamknij(self) -> None:
        if self.klatek:
            self._kontener.mux(self._strumien.encode())
        self._kontener.close()


# --- klatki ------------------------------------------------------------------------------------------------------------
@dataclass
class _Klatka:
    kiedy: float
    obraz: Image  # już w rozmiarze filmu, jeszcze bez zasłoniętych haseł
    ramka: Ramka
    skala: float
    x0: float
    y0: float
    kursor: tuple[float, float] | None
    odcisk: int

    def punkt(self, x: float, y: float) -> tuple[float, float]:
        return self.x0 + (x - self.ramka[0]) * self.skala, self.y0 + (y - self.ramka[1]) * self.skala


@dataclass
class _Hasla:
    od: float
    do: float
    ramki: list[Ramka] = field(default_factory=list)


def _wymiary(ramka: Ramka) -> tuple[int, int]:
    k = min(1.0, MAX_BOK / max(ramka[2], ramka[3], 1))
    return max(int(ramka[2] * k) // 2 * 2, 2), max(int(ramka[3] * k) // 2 * 2, 2)


def _odcisk(ob: Image) -> int:
    """Obraz z grubsza: drobne różnice jasności (migający kursor tekstu) dają po chwili te same wartości."""
    return zlib.crc32(ob.convert("L").reduce(2).point(lambda v: v >> 5).tobytes())


def _strzalka(rys: Any, x: float, y: float) -> None:
    ksztalt = ((0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12))
    rys.polygon([(x + a, y + b) for a, b in ksztalt], fill="black", outline="white")


class Nagranie:
    """Jedno nagranie. Kto je zaczął, ten je kończy; porzucone kasuje się samo razem ze zleceniem."""

    def __init__(self, zrodlo: Zrodlo, *, przerwy: bool = False, max_s: float = 300.0) -> None:
        self.zrodlo, self.przerwy, self.max_s = zrodlo, przerwy, min(max_s, MAX_FILM_S)
        self.uwaga = ""  # czemu skończyło się samo
        self._katalog = Path(tempfile.mkdtemp(prefix="openkamil-film-"))
        self.plik = self._katalog / "film.mp4"
        self._stop = threading.Event()
        self._zamek = threading.Lock()
        self._czeka: deque[_Klatka] = deque()
        self._hasla: list[_Hasla] = []
        self._kroki: list[tuple[float, str, Ramka | None]] = []
        self._zapisane: list[tuple[float, float, _Klatka]] = []  # (zegar, czas filmu, klatka bez obrazu)
        self._widziane: dict[int, float] = {}  # obraz -> kiedy ostatnio
        self._nowe = 0.0  # kiedy ostatnio coś się zmieniło
        self._film_s = 0.0
        self._ostatnia: _Klatka | None = None
        self._blad: Exception | None = None
        try:
            with zrodlo.pula():
                self._sprawdz_hasla()
                pierwsza, ramka = zrodlo.obraz()
            self.szer, self.wys = _wymiary(ramka)
            del pierwsza
            self._film = _Plik(self.plik, self.szer, self.wys)
        except BaseException:
            shutil.rmtree(self._katalog, ignore_errors=True)
            raise
        self.start = time.perf_counter()
        self._watki = [
            threading.Thread(target=f, name=f"nagranie-{i}", daemon=True)
            for i, f in enumerate((self._nagrywaj, self._pilnuj_hasel))
        ]
        for t in self._watki:
            t.start()

    # --- z zewnątrz ---
    @property
    def trwa(self) -> bool:
        return self._watki[0].is_alive()

    @property
    def sekundy(self) -> float:
        return self._film.klatek / FPS

    def krok(self, co: str, ramka: Any = None) -> None:
        """Kamil właśnie coś robi. Wołane tuż przed działaniem."""
        with self._zamek:
            self._kroki.append((time.perf_counter(), co, tuple(map(float, ramka)) if ramka is not None else None))

    def zakoncz(self) -> dict:
        """Kończy i oddaje kroki z czasem z filmu. Film leży w `plik`, dopóki ktoś nie zawoła `posprzataj`."""
        self._stop.set()
        for t in self._watki:
            t.join(30)
        if self._blad is not None:
            raise self._blad
        if not self._film.klatek:
            raise BladPamieci("nagranie nie ma ani jednej klatki: okno zniknęło, zanim się zaczęło")
        return self._opis_krokow()

    def posprzataj(self) -> None:
        self._stop.set()
        for t in self._watki:
            if t is not threading.current_thread():
                t.join(10)
        shutil.rmtree(self._katalog, ignore_errors=True)

    # --- hasła ---
    def _sprawdz_hasla(self) -> None:
        od = time.perf_counter()
        try:
            ramki = [tuple(map(float, r)) for r in self.zrodlo.hasla()]
        except Exception:  # program zajęty: zostaje to, co wiemy
            log.debug("pola haseł do nagrania", exc_info=True)
            ramki = self._hasla[-1].ramki if self._hasla else []
        with self._zamek:
            self._hasla.append(_Hasla(od, time.perf_counter(), ramki))

    def _pilnuj_hasel(self) -> None:
        while not self._stop.is_set():
            od = time.perf_counter()
            with self.zrodlo.pula():
                self._sprawdz_hasla()
            self._stop.wait(max(HASLA_CO_S, time.perf_counter() - od))

    def _do_zasloniecia(self, k: _Klatka) -> list[Ramka] | None:
        """Pola z ostatniego sprawdzenia przed klatką, z pierwszego po niej i z każdego pomiędzy. None: jeszcze czekamy."""
        with self._zamek:
            if not any(h.od >= k.kiedy for h in self._hasla):
                return None
            przed = max((i for i, h in enumerate(self._hasla) if h.do <= k.kiedy), default=0)
            po = next(i for i, h in enumerate(self._hasla) if h.od >= k.kiedy)
            # Przy równych czasach „po” bywa wcześniej na liście niż „przed”: pusty wycinek odsłoniłby hasło.
            ramki = [r for h in self._hasla[min(przed, po) : max(przed, po) + 1] for r in h.ramki]
            del self._hasla[:przed]
        return ramki

    # --- obraz ---
    def _zdjecie(self) -> _Klatka:
        from PIL import Image as Im
        from PIL import ImageChops

        kiedy = time.perf_counter()
        ob, ramka = self.zrodlo.obraz()
        k = min(self.szer / max(ramka[2], 1), self.wys / max(ramka[3], 1), MAX_BOK / max(ramka[2], ramka[3], 1), 1.0)
        nowy = (min(max(round(ramka[2] * k), 1), self.szer), min(max(round(ramka[3] * k), 1), self.wys))
        x0, y0 = (self.szer - nowy[0]) // 2, (self.wys - nowy[1]) // 2
        ob = ob.convert("RGB")
        if ob.size != nowy:
            ob = ob.resize(nowy)
        if nowy != (self.szer, self.wys):  # okno zmieniło rozmiar w trakcie: film zostaje taki, jaki był
            tlo = Im.new("RGB", (self.szer, self.wys), (32, 32, 34))
            tlo.paste(ob, (x0, y0))
            ob = tlo
        dawna = self._czeka[-1] if self._czeka else self._ostatnia
        if dawna is not None and dawna.obraz is not None and ImageChops.difference(dawna.obraz, ob).getbbox() is None:
            ob, odcisk = dawna.obraz, dawna.odcisk  # ten sam obraz, więc nie trzymamy go drugi raz
        else:
            odcisk = _odcisk(ob)
        return _Klatka(kiedy, ob, ramka, k, x0, y0, self.zrodlo.kursor(), odcisk)

    def _cos_nowego(self, k: _Klatka) -> bool:
        ostatnia = self._ostatnia
        self._widziane = {o: t for o, t in self._widziane.items() if k.kiedy - t <= POWTORKA_S}
        nowe = k.odcisk not in self._widziane or ostatnia is None or k.kursor != ostatnia.kursor
        self._widziane[k.odcisk] = k.kiedy
        return nowe or self._klikniecie(k) is not None

    def _klikniecie(self, k: _Klatka) -> tuple[float, float] | None:
        with self._zamek:
            for kiedy, co, ramka in reversed(self._kroki):
                if ramka is not None and co.startswith("klik") and 0 <= k.kiedy - kiedy <= KLIK_S:
                    return k.punkt(ramka[0] + ramka[2] / 2, ramka[1] + ramka[3] / 2)
                if kiedy < k.kiedy - KLIK_S:
                    break
        return None

    def _gotowa(self, k: _Klatka, hasla: list[Ramka]) -> Image:
        from PIL import ImageDraw

        klik = self._klikniecie(k)
        if not hasla and k.kursor is None and klik is None:
            return k.obraz
        ob = k.obraz.copy()
        rys = ImageDraw.Draw(ob)
        for x, y, sz, wy in hasla:
            (a, b), (c, d) = k.punkt(x, y), k.punkt(x + sz, y + wy)
            if c > 0 and d > 0 and a < self.szer and b < self.wys:
                rys.rectangle((a - 3, b - 3, c + 3, d + 3), fill="black")
        if klik is not None:
            rys.ellipse((klik[0] - 16, klik[1] - 16, klik[0] + 16, klik[1] + 16), outline=(255, 149, 0), width=4)
        if k.kursor is not None:
            x, y = k.punkt(*k.kursor)
            if 0 <= x < self.szer and 0 <= y < self.wys:
                _strzalka(rys, x, y)
        return ob

    def _wypisz(self) -> None:
        """Klatki, przy których wiadomo już, gdzie są hasła."""
        while self._czeka:
            k = self._czeka[0]
            if (hasla := self._do_zasloniecia(k)) is None:
                return
            self._czeka.popleft()
            if self._cos_nowego(k):
                self._nowe = k.kiedy
            stoi = not self.przerwy and k.kiedy - self._nowe > PRZERWA_S
            if self._ostatnia is not None and not stoi:
                self._film_s += k.kiedy - self._ostatnia.kiedy
            self._ostatnia = k
            if stoi:
                continue
            razy = int(self._film_s * FPS) + 1 - self._film.klatek
            self._zapisane.append(
                (k.kiedy, self._film_s, _Klatka(k.kiedy, None, k.ramka, k.skala, k.x0, k.y0, None, 0))
            )
            if razy > 0:
                self._film.dopisz(self._gotowa(k, hasla), razy)

    def _nagrywaj(self) -> None:
        bez_obrazu: float | None = None
        try:
            while not self._stop.is_set():
                od = time.perf_counter()
                with self.zrodlo.pula():
                    try:
                        if len(self._czeka) < MAX_CZEKA:
                            self._czeka.append(self._zdjecie())
                        bez_obrazu = None
                    except RuntimeError as e:  # BladEkranu: okna w tej chwili nie ma
                        bez_obrazu = bez_obrazu or od
                        if od - bez_obrazu > BRAK_OKNA_S:
                            self.uwaga = f"Nagranie skończyło się samo: {e}."
                            break
                    self._wypisz()
                if self._film_s >= self.max_s:
                    self.uwaga = f"Nagranie doszło do limitu {self.max_s / 60:.0f} min i skończyło się samo."
                    break
                if od - self.start > MAX_ZEGAR_S:
                    self.uwaga = "Nagranie trwało pół godziny i skończyło się samo."
                    break
                self._stop.wait(max(0.0, 1 / ZDJEC_S - (time.perf_counter() - od)))
            with self.zrodlo.pula():
                self._sprawdz_hasla()
                self._wypisz()
        except Exception as e:
            log.warning("nagranie ekranu", exc_info=True)
            self._blad = e
        finally:
            self._stop.set()
            try:
                self._film.zamknij()
            except Exception as e:
                self._blad = self._blad or e

    # --- kroki ---
    def _opis_krokow(self) -> dict:
        kroki = []
        for kiedy, co, ramka in self._kroki:
            zegar, czas, k = next((z for z in self._zapisane if z[0] >= kiedy), self._zapisane[-1])
            miejsce: tuple = (None, None, None, None)
            if ramka is not None:
                x, y = k.punkt(ramka[0], ramka[1])
                sz, wy = ramka[2] * k.skala, ramka[3] * k.skala
                if not (-sz <= x <= self.szer and -wy <= y <= self.wys):
                    continue  # działo się poza nagrywanym oknem
                miejsce = tuple(round(v) for v in (x, y, sz, wy))
            wpis = {"czas_s": round(czas, 2), "co": co}
            kroki.append(wpis | dict(zip(("x", "y", "szer", "wys"), miejsce, strict=True)))
        return {"wersja": 1, "szer": self.szer, "wys": self.wys, "kroki": kroki}


def zapisz(nagranie: Nagranie, folder: Path, nazwa: str) -> tuple[Path, dict]:
    """Film i kroki w folderze wyników. Kroki zostają w folderze: to materiał do montażu, nie dla człowieka."""
    try:
        kroki = nagranie.zakoncz()
        folder.mkdir(parents=True, exist_ok=True)
        cel, n = folder / f"{nazwa}.mp4", 2
        while cel.exists():
            cel, n = folder / f"{nazwa} ({n}).mp4", n + 1
        shutil.move(nagranie.plik, cel)
        cel.with_suffix(".kroki.json").write_text(json.dumps(kroki, ensure_ascii=False, indent=1), encoding="utf-8")
        return cel, kroki
    finally:
        nagranie.posprzataj()


def podglad(film: Path, ile: int = 6) -> tuple[bytes, float]:
    """Kilka klatek z gotowego pliku na jednym obrazie i długość filmu: czytamy to, co naprawdę się zapisało."""
    import av
    from PIL import Image as Im

    with av.open(str(film)) as k:
        s = k.streams.video[0]
        dlugosc = float(s.duration * s.time_base) if s.duration else float(k.duration or 0) / 1_000_000
        male = []
        for i in range(ile):
            k.seek(int(dlugosc * (i + 0.5) / ile / s.time_base), stream=s)
            chwila = dlugosc * (i + 0.5) / ile
            for f in k.decode(s):
                if f.time is None or f.time >= chwila - 1 / FPS:
                    ob = f.to_image()
                    ob.thumbnail((420, 420))
                    male.append(ob)
                    break
    if not male:
        raise BladPamieci("zapisany film nie daje się odczytać")
    sz, wy = male[0].size
    arkusz = Im.new("RGB", (sz * 3 + 16, (wy + 8) * ((len(male) + 2) // 3)), "white")
    for i, ob in enumerate(male):
        arkusz.paste(ob, (i % 3 * (sz + 8), i // 3 * (wy + 8)))
    b = io.BytesIO()
    arkusz.save(b, "PNG")
    return b.getvalue(), dlugosc
