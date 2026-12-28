"""Składanie filmu: ujęcia, przejścia, lektor, muzyka i napisy w jeden plik MP4.

Film powstaje klatka po klatce w procesie Kamila, bo koder wideo Maca nie działa w piaskownicy programów. Obraz koduje
system (H.264 z Maca albo Windowsa), dźwięk AAC wbudowany w FFmpeg, więc nie potrzeba x264 ani innych bibliotek GPL. MP4 z
H.264 i AAC otwiera się w każdej przeglądarce, na telefonie i w komunikatorach.
"""

from __future__ import annotations

import io
import logging
import math
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import film_dzwiek as fd
from openkamil import film_napisy as fn
from openkamil import film_obraz as fo
from openkamil import nagrania, obrazy
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from PIL.Image import Image

log = logging.getLogger(__name__)
FPS = fo.FPS
# Kolejność prób. x264 z biblioteki GPL celowo tu nie ma, nawet gdy FFmpeg na tym komputerze go zna.
KODERY: tuple[tuple[str, dict[str, str]], ...] = (
    ("h264_videotoolbox", {"allow_sw": "1"}),
    ("h264_mf", {}),
    ("libopenh264", {}),
)
MAX_UJEC = 200
MAX_S = 20 * 60
MIN_BITOW, MAX_BITOW = 900_000, 7_000_000
PRZEJSCIA = {"przenikanie": 0.5, "czern": 0.7, "ciecie": 0.0}
ZDJECIE_S = 4.0
ODDECH_S = 0.35  # cisza przed lektorem ujęcia i po nim
NA_ARKUSZU = 12
BEZ_KODERA = (
    "ten komputer nie ma kodera wideo H.264, więc filmu tu nie zapiszę. Co dalej: te same slajdy i obrazy oddaj jako "
    "prezentację (prezentacja_utworz) albo PDF, a nagranie lektora jako osobny plik, i napisz człowiekowi, że film da "
    "się złożyć, gdy Kamil działa na Macu albo Windowsie"
)
# Windows w wydaniach N przychodzi bez multimediów: film odczyta, ale nie zapisze. Składnik dodaje się w ustawieniach.
BEZ_KODERA_WINDOWS = (
    "ten Windows nie ma składnika do zapisu filmów, więc filmu tu jeszcze nie zapiszę. Co dalej: napisz człowiekowi, że "
    "może go dodać sam: w Ustawieniach systemu wyszukać „Funkcje opcjonalne”, dodać „Media Feature Pack” i uruchomić "
    "komputer ponownie. Do tego czasu te same slajdy i obrazy oddaj jako prezentację (prezentacja_utworz) albo PDF, "
    "a nagranie lektora jako osobny plik"
)


class Przerwany(Exception):
    pass


@dataclass(frozen=True)
class Glos:
    plik: Path
    tekst: str = ""


@dataclass
class Ujecie:
    plik: Path | None = None
    tekst: str = ""  # bez pliku: plansza; z plikiem: podpis na obrazie
    sekundy: float | None = None
    od: float = 0.0  # klip: od tej sekundy
    do: float | None = None
    glosno: float = 1.0  # dźwięk klipu
    caly: bool = False  # cały obraz w kadrze, bez przycinania
    ruch: bool = True
    przejscie: str = ""  # z poprzedniego ujęcia
    tlo: str = ""
    lektor: Glos | None = None
    # Wyliczone przy układaniu.
    start: float = 0.0
    ile: float = 0.0
    zdjecie: bool = True  # False: slajd albo strona, które pokazujemy bez ruchu i w całości
    nazwa: str = ""

    @property
    def klip(self) -> bool:
        return self.plik is not None and wideo(self.plik)

    @property
    def koniec(self) -> float:
        return self.start + self.ile


@dataclass
class Plan:
    ujecia: list[Ujecie]
    format: str = "poziom"
    przejscie: str = "przenikanie"
    lektor: Glos | None = None  # jeden na cały film
    muzyka: Path | None = None
    muzyka_glosno: float = 1.0
    napisy: bool | Path | None = None  # None: gdy znany jest tekst lektora
    limit: int = 1024**3  # tyle bajtów przyjmie miejsce, do którego film idzie
    uwagi: list[str] = field(default_factory=list)

    @property
    def cel(self) -> tuple[int, int]:
        return fo.FORMATY[self.format]

    @property
    def sekundy(self) -> float:
        return self.ujecia[-1].koniec if self.ujecia else 0.0


@dataclass(frozen=True)
class Wynik:
    plik: Path
    sekundy: float
    arkusz: bytes
    napisy: tuple[fn.Napis, ...]


@dataclass
class Postep:
    """Ile już zrobione; `stop` przerywa pracę między klatkami."""

    stop: Callable[[], bool] = lambda: False
    co: str = "przygotowuję materiały"
    czesc: float = 0.0

    def krok(self, co: str | None = None, czesc: float | None = None) -> None:
        if self.stop():
            raise Przerwany
        self.co = co or self.co
        self.czesc = self.czesc if czesc is None else czesc


def wideo(p: Path) -> bool:
    if p.suffix.lower() == ".gif":
        from PIL import Image

        try:
            with Image.open(p) as i:
                return getattr(i, "n_frames", 1) > 1
        except OSError:
            return False
    return p.suffix.lower() in fo.WIDEO


# --- układanie w czasie --------------------------------------------------------------------------------------------------
def rozwin(plan: Plan, strony: dict[int, list[int] | None], tmp: Path) -> None:
    """Prezentacje i PDF-y na obrazy: ujęcie bez numerów stron to wszystkie strony po kolei. `strony`: numer ujęcia →
    wybrane strony (jest tam tylko to, co ma strony)."""
    wynik: list[Ujecie] = []
    for i, u in enumerate(plan.ujecia):
        if i not in strony:
            wynik.append(u)
            continue
        assert u.plik is not None  # noqa: S101
        obrazy_stron, _ = fo.strony(u.plik, strony[i], plan.cel, tmp)
        if len(obrazy_stron) > 1 and u.lektor is not None:
            raise BladPamieci(
                f"ujęcie {i + 1}: „{u.plik.name}” to {len(obrazy_stron)} stron, a lektor jest jeden. Podaj osobne ujęcie "
                "dla każdej strony (strony: [1], strony: [2]…) z jej lektorem albo jednego lektora na cały film"
            )
        if len(wynik) + len(obrazy_stron) > MAX_UJEC:
            raise BladPamieci(f"film ma ponad {MAX_UJEC} ujęć: wybierz strony (pole strony) albo zrób dwa filmy")
        for p in obrazy_stron:
            wynik.append(
                Ujecie(p, u.tekst, u.sekundy, caly=True, ruch=False, przejscie=u.przejscie, lektor=u.lektor,
                       zdjecie=False, nazwa=f"{u.plik.name}, {p.stem.removeprefix('strona')}")
            )  # fmt: skip
    plan.ujecia = wynik


def uloz(plan: Plan) -> None:
    """Kiedy zaczyna się i ile trwa każde ujęcie. Obraz czeka na lektora, nigdy odwrotnie."""
    luzne: list[Ujecie] = []
    for i, u in enumerate(plan.ujecia, 1):
        glos = fd.dlugosc(u.lektor.plik) + 2 * ODDECH_S if u.lektor else 0.0
        if u.klip:
            assert u.plik is not None  # noqa: S101
            caly = dlugosc_wideo(u.plik)
            if u.od >= caly:
                raise BladPamieci(f"ujęcie {i}: „{u.plik.name}” trwa {caly:.1f} s, a ma się zacząć od {u.od:g} s")
            if u.do is not None and u.do > caly + 0.5:
                plan.uwagi.append(f"ujęcie {i}: klip trwa {caly:.1f} s, więc kończy się tam, a nie w {u.do:g} s")
            naturalne = min(u.do or caly, caly) - u.od
        elif u.plik is None:
            naturalne = max(2.5, 1.2 + 0.32 * len(u.tekst.split()))
        else:
            naturalne = ZDJECIE_S
        u.ile = max(u.sekundy or (glos if glos and not u.klip else naturalne), 0.3)
        if glos > u.ile + 0.02:
            if u.sekundy:
                plan.uwagi.append(f"ujęcie {i}: lektor mówi {glos:.1f} s, więc ujęcie jest dłuższe niż {u.sekundy:g} s")
            u.ile = glos
        if u.sekundy is None and u.lektor is None and not u.klip:
            luzne.append(u)
    if plan.lektor is not None:
        mowa = fd.dlugosc(plan.lektor.plik) + 2 * ODDECH_S
        razem = sum(u.ile for u in plan.ujecia)
        stale = razem - sum(u.ile for u in luzne)
        if luzne and mowa - stale >= len(luzne) * 1.0:  # obrazy bez podanego czasu dzielą się mową po równo
            waga = sum(u.ile for u in luzne)
            for u in luzne:
                u.ile *= (mowa - stale) / waga
            if (najkrocej := min(u.ile for u in luzne)) < 2:
                plan.uwagi.append(
                    f"lektor mówi krótko, więc zdjęcia bez podanego czasu migną po {najkrocej:.1f} s: skróć klipy (od, do), "
                    "daj mniej zdjęć albo dłuższy tekst"
                )
        elif mowa > razem:
            plan.ujecia[-1].ile += mowa - razem
            plan.uwagi.append(
                f"lektor jest o {mowa - razem:.1f} s dłuższy niż obrazy: ostatnie ujęcie zostaje do końca"
            )
    t = 0.0
    for u in plan.ujecia:
        u.start = t
        u.ile = round(u.ile * FPS) / FPS  # równe klatki: dźwięk i obraz nie rozjeżdżają się z czasem
        t += u.ile
    if t > MAX_S:
        raise BladPamieci(
            f"film miałby {t / 60:.0f} minut, a składam do {MAX_S // 60}. Skróć go albo podziel na części"
        )


def dlugosc_wideo(p: Path) -> float:
    import av

    try:
        with av.open(str(p), metadata_errors="ignore") as k:
            s = k.streams.video[0]
            if s.duration and s.time_base:
                return float(s.duration * s.time_base)
            if k.duration:
                return k.duration / 1_000_000
            koniec = 0.0
            for f in k.decode(s):  # nagranie ekranu z przeglądarki nie zna swojej długości
                koniec = max(koniec, (f.time or 0.0) + 1 / FPS)
            return koniec
    except Exception:  # noqa: BLE001
        raise BladPamieci(fo.KODEK.format(p.name, "")) from None


# --- dźwięk i napisy -----------------------------------------------------------------------------------------------------
def _dzwieki(plan: Plan, tmp: Path, postep: Postep) -> tuple[fd.Sciezka, list[fn.Napis]]:
    sciezka = fd.Sciezka(tmp / "dzwiek.raw", plan.sekundy)
    zrodla: list[tuple[Glos, float]] = [(u.lektor, u.start + ODDECH_S) for u in plan.ujecia if u.lektor]
    if plan.lektor:
        zrodla.append((plan.lektor, ODDECH_S))
    napisy: list[fn.Napis] = []
    mowi: list[tuple[float, float]] = []
    chce = plan.napisy if isinstance(plan.napisy, bool) else None
    bez_tekstu = 0
    for i, (g, od) in enumerate(zrodla):
        postep.krok("układam dźwięk", 0.02 + 0.05 * i / max(1, len(zrodla)))
        x = fd.wczytaj(g.plik)
        mowi.append((od, od + len(x) / fd.HZ))
        sciezka.dodaj(x, od, fd.wzmocnienie(x, fd.GLOS_RMS), mowa=True)
        if chce is False or isinstance(plan.napisy, Path):
            continue
        znane = _czasy(g, x, chce is True, postep)
        bez_tekstu += not znane
        napisy += fn.przesun(znane, od)
    for u in plan.ujecia:
        if not u.klip or u.glosno <= 0 or u.plik is None or not fd.ma_dzwiek(u.plik):
            continue
        postep.krok("układam dźwięk")
        do = min(u.do or math.inf, u.od + u.ile)
        moc = fd.glosnosc(proba := fd.wczytaj(u.plik, u.od, min(do, u.od + 60)))
        pod_glosem = any(a < u.koniec and u.start < b for a, b in mowi)
        # Klip z rozmową pod lektorem zagłusza lektora; bez lektora ma brzmieć tak głośno jak reszta filmu.
        glosno = 0.25 if pod_glosem else fd.wzmocnienie(proba, fd.GLOS_RMS) if moc > 0.01 else 1.0
        sciezka.dodaj_plik(u.plik, u.od, do, u.start, u.glosno * glosno, mowa=not pod_glosem)
        if chce is True and not pod_glosem:
            napisy += fn.przesun(_uslyszane(fd.wczytaj(u.plik, u.od, do)[:, 0], u.nazwa, postep), u.start)
    if isinstance(plan.napisy, Path):
        napisy = fn.z_pliku(plan.napisy)
        if napisy[-1].od >= plan.sekundy:
            plan.uwagi.append(f"napisy z „{plan.napisy.name}” sięgają dalej niż film ({plan.sekundy:.0f} s)")
    elif bez_tekstu and chce is None:
        plan.uwagi.append(
            "bez napisów, bo nie znam tekstu lektora: podaj go w polu tekst przy nagraniu albo ustaw napisy na „tak”, "
            "wtedy rozpoznam mowę"
        )
    elif chce and not napisy:
        plan.uwagi.append("napisów nie ma, bo w filmie nie słychać mowy")
    return sciezka, fn.uporzadkuj(napisy, plan.sekundy)


def _czasy(g: Glos, x: Any, rozpoznaj: bool, postep: Postep) -> list[fn.Napis]:
    """Napisy jednego nagrania lektora, od najpewniejszego źródła."""
    zapisane = fn.z_nagrania(g.plik)
    if zapisane and not g.tekst:
        return zapisane
    if not g.tekst:
        return _uslyszane(x[:, 0], g.plik.name, postep) if rozpoznaj else []
    if zapisane:
        return fn.dopasuj(g.tekst, zapisane)
    if len(x) > 60 * fd.HZ and _mowa_gotowa():  # w długim nagraniu same pauzy nie wystarczą
        try:
            if uslyszane := _uslyszane(x[:, 0], g.plik.name, postep):
                return fn.dopasuj(g.tekst, uslyszane)
        except BladPamieci:
            log.info("napisy lektora: bez rozpoznania mowy, układam po pauzach")
    return fn.uloz(g.tekst, x[:, 0], fd.HZ)


def _mowa_gotowa() -> bool:
    from openkamil import mowa

    try:
        return mowa.mowa().na_dysku()
    except Exception:  # noqa: BLE001
        return False


def _uslyszane(x: Any, nazwa: str, postep: Postep) -> list[fn.Napis]:
    """Zdania z rozpoznania mowy (ten sam model i ta sama kolejka co przy głosówkach)."""
    import wave

    import numpy as np

    postep.krok("rozpoznaję mowę do napisów")
    with tempfile.TemporaryDirectory(prefix="mowa-") as t:
        p = Path(t) / f"{Path(nazwa).stem or 'nagranie'}.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16_000)
            maly = x[: len(x) // 3 * 3].reshape(-1, 3).mean(axis=1)
            w.writeframes((np.clip(maly, -1, 1) * 32767).astype("<i2").tobytes())
        zapis = nagrania.przepisz(p, None, _Stop(postep))  # type: ignore[arg-type]
    assert isinstance(zapis, nagrania.Zapis)  # noqa: S101
    konce = [*(z.start for z in zapis.zdania[1:]), len(x) / fd.HZ]
    return [
        # Zdanie nie wisi na ekranie przez całą ciszę do następnego.
        fn.Napis(z.start, min(k, z.start + max(1.2, len(z.tekst) / 11)), z.tekst)
        for z, k in zip(zapis.zdania, konce, strict=True)
    ]


@dataclass
class _Stop:
    """`Postep.stop` w kształcie, którego oczekuje przepisywanie nagrań (threading.Event)."""

    postep: Postep

    def is_set(self) -> bool:
        return self.postep.stop()


# --- klatki --------------------------------------------------------------------------------------------------------------
class Klatki:
    """Klatka filmu dla każdej chwili: ujęcie, przejście z poprzedniego, podpis i napis lektora."""

    def __init__(self, plan: Plan, napisy: list[fn.Napis]) -> None:
        self._plan, self._nakladki = plan, fo.Nakladki(plan.cel, napisy)
        self._otwarte: dict[int, Any] = {}
        self._nr = 0

    def _ujecie(self, i: int) -> Any:
        if i not in self._otwarte:
            u, cel = self._plan.ujecia[i], self._plan.cel
            if u.plik is None:
                self._otwarte[i] = fo.Nieruchome(fo.plansza(u.tekst, cel, u.tlo), cel, u.ile)
            elif u.klip:
                self._otwarte[i] = fo.Klip(u.plik, cel, u.od, u.do, caly=u.caly)
            else:
                img = fo.otworz_obraz(u.plik, max(cel) * 2)
                self._otwarte[i] = fo.Nieruchome(
                    img, cel, u.ile, ruch=(1 if i % 2 == 0 else -1) if u.ruch else 0, caly=u.caly
                )
        return self._otwarte[i]

    def klatka(self, t: float) -> Image:
        from PIL import Image as Im

        u = self._plan.ujecia
        while self._nr + 1 < len(u) and t >= u[self._nr].koniec - 1e-6:
            self._nr += 1
        i = self._nr
        img = self._ujecie(i).klatka(t - u[i].start)
        rodzaj = (u[i].przejscie or self._plan.przejscie) if i else "ciecie"
        trwa = min(PRZEJSCIA[rodzaj], u[i].ile / 2, u[i - 1].ile / 2) if i else 0.0
        czesc = (t - u[i].start) / trwa if trwa else 1.0
        if czesc < 1:
            stary = self._ujecie(i - 1).klatka(t - u[i - 1].start)
            if rodzaj == "czern":
                czarny = Im.new("RGB", self._plan.cel)
                img = Im.blend(stary, czarny, czesc * 2) if czesc < 0.5 else Im.blend(czarny, img, czesc * 2 - 1)
            else:
                img = Im.blend(stary, img, czesc * czesc * (3 - 2 * czesc))
        else:
            for k in [k for k in self._otwarte if k < i]:
                self._otwarte.pop(k).zamknij()
        podpis = u[i].tekst if u[i].plik is not None and czesc >= 0.5 else ""
        return self._nakladki.naloz(img, self._nakladki.napis(t), podpis)

    def zamknij(self) -> None:
        while self._otwarte:
            self._otwarte.popitem()[1].zamknij()


# --- zapis ---------------------------------------------------------------------------------------------------------------
def strumien(k: Any, cel: tuple[int, int], bity: int, nazwa: str, opcje: dict[str, str], fps: int = FPS) -> Any:
    s = k.add_stream(nazwa, rate=fps, options=opcje)
    s.width, s.height = cel
    s.pix_fmt = "yuv420p"
    s.bit_rate = bity
    c = s.codec_context
    c.gop_size = fps * 2  # przewijanie w przeglądarce trafia blisko wybranego miejsca
    c.color_range = c.color_primaries = c.color_trc = c.colorspace = 1  # bt709, zakres jak w telewizji
    return s


def koder(cel: tuple[int, int] = (640, 360)) -> tuple[str, dict[str, str]]:
    """Pierwszy koder H.264, który na tym komputerze naprawdę działa. Sama nazwa na liście nie wystarcza: koder systemu
    może być, a odmówić (Windows bez pakietu multimediów, komputer wirtualny)."""
    import av
    from PIL import Image as Im

    for nazwa, opcje in KODERY:
        if nazwa not in av.codecs_available:
            continue
        try:
            with av.open(io.BytesIO(), "w", format="mp4") as k:
                s = strumien(k, cel, MIN_BITOW, nazwa, opcje)
                for n in range(3):
                    k.mux(s.encode(_klatka_yuv(Im.new("RGB", cel, "white"), n)))
                k.mux(s.encode())
            return nazwa, opcje
        except Exception as e:  # noqa: BLE001
            log.info("koder %s nie działa na tym komputerze (%s)", nazwa, type(e).__name__)
    raise BladPamieci(BEZ_KODERA_WINDOWS if sys.platform == "win32" else BEZ_KODERA)


def _klatka_yuv(img: Image, n: int) -> Any:
    import av

    return na_yuv(av.VideoFrame.from_image(img), n, FPS)


def na_yuv(klatka: Any, n: int, fps: int) -> Any:
    f = klatka.reformat(
        format="yuv420p",
        src_colorspace="ITU709",
        dst_colorspace="ITU709",
        src_color_range="JPEG",
        dst_color_range="MPEG",
    )
    f.pts, f.time_base = n, Fraction(1, fps)
    return f


def _bity(plan: Plan, dzwiek: bool) -> int:
    """Tyle, ile trzeba do ostrego obrazu, ale tak, żeby plik przeszedł tam, dokąd ma iść."""
    miejsce = plan.limit * 0.85 * 8 / max(1.0, plan.sekundy) - (170_000 if dzwiek else 0)
    if miejsce < MIN_BITOW:
        raise BladPamieci(
            f"film trwa {plan.sekundy / 60:.0f} min, a miejsce, do którego idzie, przyjmuje pliki do "
            f"{plan.limit // 1024**2} MB: obraz byłby nieczytelny. Skróć film albo podziel go na części"
        )
    return int(min(MAX_BITOW, miejsce))


def miejsce_na_dysku(potrzeba: float, *foldery: Path) -> None:
    for k in foldery:
        if (wolne := shutil.disk_usage(k).free) < potrzeba:
            raise BladPamieci(
                f"za mało miejsca na dysku: film potrzebuje ok. {potrzeba / 1024**3:.1f} GB, a wolne jest "
                f"{wolne / 1024**3:.1f} GB. Napisz człowiekowi, żeby zwolnić miejsce, i złóż film potem"
            )


def zloz(plan: Plan, cel: Path, tmp: Path, postep: Postep) -> Wynik:
    """Cały film w `cel`. Plan jest już ułożony (`uloz`). Plik pojawia się pod swoją nazwą dopiero gotowy."""
    import av
    import numpy as np

    miejsce_na_dysku(plan.sekundy * (fd.HZ * 8 + MAX_BITOW / 8) + 300 * 1024**2, tmp, cel.parent)
    nazwa, opcje = koder(plan.cel)
    sciezka, napisy = _dzwieki(plan, tmp, postep)
    muzyka = fd.Muzyka(plan.muzyka, plan.muzyka_glosno, sciezka) if plan.muzyka else None
    dzwiek = sciezka.cos or muzyka is not None
    bity = _bity(plan, dzwiek)
    roboczy = tmp / "film.mp4"
    klatki, ile = Klatki(plan, napisy), max(1, round(plan.sekundy * FPS))
    poprzednia: Image | None = None
    yuv: Any = None
    na_klatke = fd.HZ // FPS
    try:
        with av.open(str(roboczy), "w", format="mp4", options={"movflags": "+faststart"}) as k:
            s = strumien(k, plan.cel, bity, nazwa, opcje)
            a = fd.Zapis(k) if dzwiek else None
            for n in range(ile):
                if n % 10 == 0:
                    postep.krok("składam obraz", 0.08 + 0.9 * n / ile)
                img = klatki.klatka(n / FPS)
                if img is not poprzednia:  # nieruchomy slajd zamieniamy na format wideo tylko raz
                    yuv, poprzednia = _klatka_yuv(img, n), img
                yuv.pts, yuv.time_base = n, Fraction(1, FPS)
                k.mux(s.encode(yuv))
                if a is not None and (n % FPS == FPS - 1 or n == ile - 1):
                    p = n - n % FPS
                    x = sciezka.kawalek(p * na_klatke, min(sciezka.n, (n + 1) * na_klatke))
                    if muzyka is not None:
                        x = x + muzyka.kawalek(p * na_klatke, p * na_klatke + len(x))
                    a.dopisz(fd.lagodnie(np.asarray(x, np.float32)))
            k.mux(s.encode())
            if a is not None:
                a.koniec()
    finally:
        klatki.zamknij()
        sciezka.zamknij()
    postep.krok("sprawdzam gotowy film", 0.98)
    trwa = dlugosc_wideo(roboczy)
    if abs(trwa - ile / FPS) > 0.5:
        raise BladPamieci(f"film wyszedł za krótki ({trwa:.1f} s zamiast {ile / FPS:.1f} s). Złóż go jeszcze raz")
    arkusz = obejrzyj(roboczy, [(u.start + u.koniec) / 2 for u in plan.ujecia])
    shutil.move(roboczy, cel)
    return Wynik(cel, trwa, arkusz, tuple(napisy))


def szkic(plan: Plan) -> bytes:
    """Środkowa klatka każdego ujęcia bez składania filmu: tanie sprawdzenie układu przed długą pracą."""
    klatki = Klatki(plan, [])
    chwile = _wybierz([(u.start + u.koniec) / 2 for u in plan.ujecia])
    try:
        return arkusz([(t, klatki.klatka(t)) for t in chwile])
    finally:
        klatki.zamknij()


# --- obejrzenie gotowego -------------------------------------------------------------------------------------------------
def _wybierz(chwile: list[float], ile: int = NA_ARKUSZU) -> list[float]:
    if len(chwile) <= ile:
        return chwile
    return [chwile[round(i * (len(chwile) - 1) / (ile - 1))] for i in range(ile)]


def klatki_z_pliku(plik: Path, chwile: list[float], bok: int = 960) -> Iterator[tuple[float, Image]]:
    """Klatki gotowego pliku z podanych chwil, takie, jakie zobaczy widz."""
    import av

    with av.open(str(plik), metadata_errors="ignore") as k:
        s = k.streams.video[0]
        s.thread_type = "AUTO"
        poczatek = (s.start_time or 0) * s.time_base if s.time_base else 0
        pol_klatki = 0.5 / float(s.average_rate or FPS)
        for t in sorted(chwile):
            if s.time_base:
                k.seek(int(t / s.time_base) + (s.start_time or 0), stream=s)
            ostatnia = None
            for f in k.decode(s):
                ostatnia = f
                if (f.time or 0) - poczatek >= t - pol_klatki:
                    break
            if ostatnia is None:
                continue
            w, h = fo.wymiary(s, ostatnia)
            skala = min(1.0, bok / max(w, h))
            img = ostatnia.reformat(width=max(2, round(w * skala)), height=max(2, round(h * skala)), format="rgb24")
            obrot = fo.obrocony(ostatnia)
            yield t, img.to_image().rotate(obrot, expand=True) if obrot else img.to_image()


def obejrzyj(plik: Path, chwile: list[float]) -> bytes:
    return arkusz(list(klatki_z_pliku(plik, _wybierz(chwile))))


def arkusz(klatki: list[tuple[float, Image]], kolumn: int = 0, od_przejsc: int | None = None) -> bytes:
    """Klatki na jednym obrazie, każda z numerem i czasem. Od `od_przejsc` etykiety mają inny kolor."""
    from PIL import Image as Im
    from PIL import ImageDraw, ImageOps

    if not klatki:
        raise BladPamieci("w filmie nie ma obrazu, który da się pokazać")
    pion = klatki[0][1].height > klatki[0][1].width
    kolumn = kolumn or min(len(klatki), 4 if pion else 3 if len(klatki) > 4 else 2)
    szer = min(960, (obrazy.MAX_BOK - 10 * (kolumn + 1)) // kolumn)
    wys = round(szer * klatki[0][1].height / klatki[0][1].width)
    rzedow = -(-len(klatki) // kolumn)
    kartka = Im.new("RGB", (10 + kolumn * (szer + 10), 10 + rzedow * (wys + 10)), "#8A93A3")
    rys, f = ImageDraw.Draw(kartka), fo.czcionka(20)
    for i, (t, img) in enumerate(klatki):
        x, y = 10 + i % kolumn * (szer + 10), 10 + i // kolumn * (wys + 10)
        maly = ImageOps.contain(img, (szer, wys))
        kartka.paste(maly, (x, y))
        opis = f"{i + 1}  {nagrania.czas(t)}{f'{t % 1:.1f}'[1:] if t % 1 < 0.95 else ''}"
        rys.rectangle(
            (x, y, x + f.getlength(opis) + 16, y + 30), fill="#1B2333" if i < (od_przejsc or len(klatki)) else "#9A4A10"
        )
        rys.text((x + 8, y + 15), opis, font=f, fill="white", anchor="lm")
    kartka.thumbnail((obrazy.MAX_BOK, obrazy.MAX_BOK))
    b = io.BytesIO()
    kartka.save(b, "JPEG", quality=86, optimize=True)
    return b.getvalue()


# --- jeden film naraz ----------------------------------------------------------------------------------------------------
KOLEJ = threading.Lock()
