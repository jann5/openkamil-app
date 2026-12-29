"""Dźwięk filmu: czytanie nagrań, wyrównanie głośności, muzyka cichnąca pod mową i zapis do AAC.

Ścieżka całego filmu leży w pliku tymczasowym, a muzyka jest czytana po kawałku dopiero przy zapisie, więc pamięć nie
rośnie z długością filmu. Kodek to AAC wbudowany w FFmpeg: jest w każdej paczce OpenKamil i nie wymaga bibliotek GPL.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    import numpy as np

HZ = 48_000
OKNO = HZ // 20  # 50 ms: z taką dokładnością muzyka wie, że ktoś mówi
GLOS_RMS = 0.11  # ok. −19 dB: tak samo głośne nagranie z telefonu, studia i głosu systemu
MUZYKA_RMS = 0.09
POD_MOWA = 0.22
SUFIT = 0.94
NIE_CZYTAM = "nie mogę odczytać dźwięku z „{}”: plik jest uszkodzony albo w nietypowym formacie. Potrzebne jest MP3, M4A albo WAV"


def ma_dzwiek(plik: Path) -> bool:
    import av

    try:
        with av.open(str(plik), metadata_errors="ignore") as k:
            return bool(k.streams.audio)
    except Exception:  # noqa: BLE001 - zepsuty plik zgłosi czytanie, z drogą dalej
        return False


def kawalki(plik: Path, od: float = 0.0, do: float | None = None, kanaly: int = 2) -> Iterator[np.ndarray]:
    """Próbki [n, kanały] 48 kHz od sekundy `od` do `do`."""
    import av
    import numpy as np

    uklad = "stereo" if kanaly == 2 else "mono"
    try:
        k = av.open(str(plik), metadata_errors="ignore")
    except Exception:  # noqa: BLE001
        raise BladPamieci(NIE_CZYTAM.format(plik.name)) from None
    with k:
        if not k.streams.audio:
            raise BladPamieci(f"w „{plik.name}” nie ma dźwięku. Podaj nagranie z dźwiękiem albo pomiń to pole")
        s = k.streams.audio[0]
        if od > 1 and s.time_base:
            k.seek(int((od - 0.5) / s.time_base), stream=s)
        proba = av.AudioResampler(format="flt", layout=uklad, rate=HZ)
        pozycja: int | None = None  # numer próbki początku następnego kawałka
        start, stop = round(od * HZ), None if do is None else round(do * HZ)
        ramki = k.decode(s)
        bylo = False
        while True:
            try:
                ramka: Any = next(ramki)
            except StopIteration:
                ramka = None
            except Exception:  # noqa: BLE001 - nagranie urwane w środku: bierzemy to, co da się odczytać
                if not bylo:
                    raise BladPamieci(NIE_CZYTAM.format(plik.name)) from None
                ramka = None
            if ramka is not None and pozycja is None:
                pozycja = max(0, round((ramka.time or 0.0) * HZ))
                if (brak := min(pozycja, stop or pozycja) - start) > HZ // 10:  # dźwięk rusza później niż obraz
                    yield np.zeros((brak, kanaly), np.float32)
            if ramka is not None:
                bylo = True
                ramka.pts = None
            for r in proba.resample(ramka):
                x = r.to_ndarray().reshape(-1, kanaly)
                a = pozycja or 0
                pozycja = a + len(x)
                if stop is not None and a >= stop:
                    return
                x = x[max(0, start - a) : None if stop is None else max(0, stop - a)]
                if len(x):
                    yield x
            if ramka is None:
                return


def wczytaj(plik: Path, od: float = 0.0, do: float | None = None, kanaly: int = 1) -> np.ndarray:
    import numpy as np

    czesci = list(kawalki(plik, od, do, kanaly))
    return np.concatenate(czesci) if czesci else np.zeros((0, kanaly), np.float32)


def dlugosc(plik: Path) -> float:
    """Długość dźwięku w sekundach. Nagłówek bywa pusty albo błędny (nagranie z przeglądarki), wtedy liczymy próbki."""
    import av

    try:
        with av.open(str(plik), metadata_errors="ignore") as k:
            if k.streams.audio and k.duration and k.format.name not in ("matroska,webm", "mp3", "aac"):
                return k.duration / 1_000_000
    except Exception:  # noqa: BLE001
        raise BladPamieci(NIE_CZYTAM.format(plik.name)) from None
    return sum(len(x) for x in kawalki(plik, kanaly=1)) / HZ


def glosnosc(x: np.ndarray) -> float:
    """Średnia głośność miejsc, w których coś słychać (cisza między zdaniami jej nie zaniża)."""
    import numpy as np

    n = len(x) // OKNO
    if not n:
        return 0.0
    moc = np.sqrt((x[: n * OKNO].reshape(n, -1).astype(np.float32) ** 2).mean(axis=1))
    slychac = moc[moc > max(float(moc.max()) * 0.1, 1e-4)]
    return float(np.sqrt((slychac**2).mean())) if len(slychac) else 0.0


def w_db(x: float) -> float:
    import math

    return 20 * math.log10(max(x, 1e-5))


def wzmocnienie(x: np.ndarray, cel: float) -> float:
    g = glosnosc(x)
    return min(6.0, max(0.15, cel / g)) if g > 1e-4 else 1.0


def lagodnie(x: np.ndarray) -> np.ndarray:
    """Szczyty ponad sufitem są zaokrąglane, a nie ucinane: głośne miejsce nie trzeszczy."""
    import numpy as np

    prog = 0.8
    m = np.abs(x)
    if not len(x) or float(m.max()) <= prog:
        return x
    y = prog + (SUFIT - prog) * np.tanh((m - prog) / (SUFIT - prog))
    return np.where(m > prog, np.sign(x) * y, x).astype(np.float32)


class Sciezka:
    """Mowa i dźwięk klipów całego filmu w pliku tymczasowym oraz informacja, kiedy ktoś mówi."""

    def __init__(self, plik: Path, sekundy: float) -> None:
        import numpy as np

        self.n = max(OKNO, round(sekundy * HZ))
        self._x = np.memmap(plik, np.float32, "w+", shape=(self.n, 2))
        self.mowa = np.zeros(-(-self.n // OKNO), np.float32)
        self.cos = False

    def dodaj_plik(self, plik: Path, od: float, do: float, start: float, glosno: float, *, mowa: bool) -> None:
        """Dźwięk klipu prosto z pliku na ścieżkę, bez trzymania go w pamięci."""
        razem = 0
        ostatni: np.ndarray | None = None
        for x in (*kawalki(plik, od, do), None):
            if ostatni is not None:
                brzegi = (razem == 0, x is None)
                self.dodaj(ostatni, start + razem / HZ, glosno, mowa=mowa, brzegi=brzegi)
                razem += len(ostatni)
            ostatni = x

    def dodaj(
        self,
        x: np.ndarray,
        od: float,
        glosno: float = 1.0,
        *,
        mowa: bool = False,
        brzegi: tuple[bool, bool] = (True, True),
    ) -> None:
        import numpy as np

        a = round(od * HZ)
        x = x[: max(0, self.n - a)]
        if not len(x):
            return
        self.cos = True
        krawedz = min(len(x) // 2, HZ // 100)  # 10 ms na wejściu i wyjściu: bez trzasku
        for od_, do_ in ((i, min(i + HZ * 10, len(x))) for i in range(0, len(x), HZ * 10)):
            k = np.asarray(x[od_:do_], np.float32) * glosno
            if brzegi[0] and od_ < krawedz:
                k[: krawedz - od_] *= np.linspace(0, 1, krawedz, dtype=np.float32)[od_:, None][: len(k)]
            if brzegi[1] and do_ > len(x) - krawedz:
                ile = min(len(k), do_ - (len(x) - krawedz))
                k[-ile:] *= np.linspace(1, 0, krawedz, dtype=np.float32)[-ile:, None]
            self._x[a + od_ : a + do_] += k
            if mowa:
                self._zaznacz(k, a + od_)

    def _zaznacz(self, k: np.ndarray, a: int) -> None:
        import numpy as np

        for i in range(a // OKNO, -(-(a + len(k)) // OKNO)):
            kawalek = k[max(0, i * OKNO - a) : max(0, (i + 1) * OKNO - a)]
            if len(kawalek) and float(np.abs(kawalek).max()) > 0.03:
                self.mowa[i] = 1.0

    def przycisz(self) -> np.ndarray:
        """Głośność muzyki w każdym oknie: cichnie tuż przed zdaniem i wraca łagodnie po nim, nie w każdej pauzie."""
        import numpy as np

        cel = np.ones(len(self.mowa), np.float32)
        for i in np.flatnonzero(self.mowa):
            cel[max(0, i - 8) : i + 20] = POD_MOWA
        g = np.empty_like(cel)
        teraz = float(cel[0]) if len(cel) else 1.0
        for i, c in enumerate(cel):
            krok = 0.12 if c < teraz else 0.04
            teraz += min(krok, max(-krok, float(c) - teraz))
            g[i] = teraz
        return g

    def kawalek(self, a: int, b: int) -> np.ndarray:
        import numpy as np

        return np.array(self._x[a:b])

    def zamknij(self) -> None:
        del self._x


class Muzyka:
    """Muzyka czytana po kawałku; krótsza niż film wraca od początku z przejściem, na końcu cichnie."""

    ZAKLADKA = HZ * 2

    def __init__(self, plik: Path, glosno: float, sciezka: Sciezka) -> None:
        poczatek = wczytaj(plik, 0, 60, 2)
        if not len(poczatek):
            raise BladPamieci(NIE_CZYTAM.format(plik.name))
        self._wzmocnienie = wzmocnienie(poczatek, MUZYKA_RMS) * glosno
        self._plik, self._n = plik, sciezka.n
        self._pod = sciezka.przycisz()
        self._zrodlo = self._petla()
        self._bufor = poczatek[:0]

    def _petla(self) -> Iterator[np.ndarray]:
        import numpy as np

        ogon: np.ndarray | None = None
        while True:
            zapas = np.zeros((0, 2), np.float32)
            razem = 0
            for x in kawalki(self._plik):
                zapas = np.concatenate([zapas, x])
                razem += len(x)
                if ogon is not None and len(zapas) >= len(ogon):  # początek następnego obiegu pod końcem poprzedniego
                    w = np.linspace(0, 1, len(ogon), dtype=np.float32)[:, None]
                    zapas[: len(ogon)] = zapas[: len(ogon)] * w + ogon * (1 - w)
                    ogon = None
                if ogon is None and len(zapas) > self.ZAKLADKA:
                    yield zapas[: -self.ZAKLADKA]
                    zapas = zapas[-self.ZAKLADKA :]
            if razem < self.ZAKLADKA * 2:  # dźwięk krótszy niż 4 sekundy: bez zakładki, po prostu od nowa
                yield zapas if razem else np.zeros((HZ, 2), np.float32)
                ogon = None
            else:
                ogon = zapas

    def kawalek(self, a: int, b: int) -> np.ndarray:
        import numpy as np

        while len(self._bufor) < b - a:
            self._bufor = np.concatenate([self._bufor, next(self._zrodlo)])
        x, self._bufor = self._bufor[: b - a], self._bufor[b - a :]
        probki = np.arange(a, b)
        g = np.interp(probki / OKNO, np.arange(len(self._pod)) + 0.5, self._pod)
        g *= np.clip(probki / (HZ * 0.5), 0, 1) * np.clip((self._n - probki) / (HZ * min(2.5, self._n / HZ / 4)), 0, 1)
        return x * (g.astype(np.float32) * self._wzmocnienie)[:, None]


class Zapis:
    """Strumień AAC w otwartym pliku wynikowym."""

    def __init__(self, plik: Any, kanaly: int = 2) -> None:
        import av

        self._plik, self._uklad = plik, "stereo" if kanaly == 2 else "mono"
        self._s = plik.add_stream("aac", rate=HZ, layout=self._uklad)
        self._s.bit_rate = 80_000 * kanaly
        self._fifo = av.AudioFifo()
        self._pts = 0

    def dopisz(self, x: np.ndarray) -> None:
        import av
        import numpy as np

        r = av.AudioFrame.from_ndarray(np.ascontiguousarray(x.T, np.float32), format="fltp", layout=self._uklad)
        r.sample_rate, r.pts = HZ, self._pts
        self._pts += len(x)
        self._fifo.write(r)
        while (k := self._fifo.read(1024)) is not None:
            self._plik.mux(self._s.encode(k))

    def koniec(self) -> None:
        if (k := self._fifo.read(0, partial=True)) is not None and k.samples:
            self._plik.mux(self._s.encode(k))
        self._plik.mux(self._s.encode())
