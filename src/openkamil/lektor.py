"""Lektor do pliku: tekst czyta głos wbudowany w Maca albo Windowsa, bez konta, internetu i opłat.

Każde zdanie nagrywamy osobno, więc dokładnie wiadomo, kiedy się zaczyna i kończy; w środku zdania czas dzielimy według
liter. Te czasy trafiają do pliku M4A jako tekst z czasem, a film robi z nich napisy.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from openkamil import film_dzwiek as fd
from openkamil import film_napisy as fn
from openkamil import jezyk as mowa_osoby
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)
MAX_ZNAKOW = 20_000
PRZERWA_ZDAN = 0.28
PRZERWA_AKAPITU = 0.65
SLOW_NA_MINUTE = 175
JEZYKI = {"pl": "polsku", "en": "angielsku"}
# Głosy Maca, które udają roboty, dzwonki i śpiew; do lektora się nie nadają, a stoją na liście obok zwykłych.
ZABAWNE = frozenset(
    "albert,bad news,bahh,bells,boing,bubbles,cellos,good news,jester,junior,organ,ralph,superstar,trinoids,"
    "whisper,wobble,zarvox,fred,kathy,eddy,flo,grandma,grandpa,reed,rocko,sandy,shelley".split(",")
)
LUBIANE = ("ava", "allison", "evan", "zoe", "samantha", "daniel", "karen", "tom", "susan", "zira", "david", "hazel")
BEZ_GLOSU = tu(
    "ten komputer nie ma wbudowanego lektora (jest na Macu i Windowsie). Co dalej: weź nagranie głosu od człowieka, zrób "
    "je w przeglądarce w usłudze z głosem, z której człowiek korzysta, albo zrób film z samymi napisami i muzyką"
)


@dataclass(frozen=True)
class Glos:
    nazwa: str
    jezyk: str  # pl, en…
    kraj: str = ""
    jakosc: int = 0  # 2: najlepszy do pobrania, 1: ulepszony, 0: zwykły

    @property
    def krotka(self) -> str:
        return self.nazwa.split(" (")[0]


@dataclass(frozen=True)
class Nagranie:
    plik: Path
    glos: Glos
    sekundy: float
    napisy: tuple[fn.Napis, ...]
    zdania: tuple[tuple[float, float, str], ...] = ()


# --- głosy systemu -------------------------------------------------------------------------------------------------------
def _ukryte() -> dict[str, Any]:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}


def _program(argv: list[str], limit: float) -> bytes:
    try:
        w = subprocess.run(  # noqa: S603 - stałe programy systemu, tekst idzie przez plik
            argv, capture_output=True, timeout=limit, check=False, stdin=subprocess.DEVNULL, **_ukryte()
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise BladPamieci(f"głos systemu nie odpowiedział ({type(e).__name__}). Spróbuj jeszcze raz") from None
    if w.returncode:
        log.warning("głos systemu: kod %s", w.returncode)
        raise BladPamieci("głos systemu przerwał nagranie. Spróbuj jeszcze raz albo wybierz inny głos (pole glos)")
    return w.stdout


def _powershell(skrypt: str, limit: float) -> bytes:
    calosc = "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';" + skrypt
    kod = base64.b64encode(calosc.encode("utf-16-le")).decode()
    return _program(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", kod], limit)


_WIN_LISTA = (
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$l=@($s.GetInstalledVoices()|Where-Object{$_.Enabled}|ForEach-Object{"
    "@{nazwa=$_.VoiceInfo.Name;jezyk=$_.VoiceInfo.Culture.Name}});$s.Dispose();"
    "[Console]::Out.Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -Compress $l))))"
)
# Jedno uruchomienie na całe nagranie: start PowerShella trwa dłużej niż samo zdanie.
_WIN_CZYTAJ = (
    "Add-Type -AssemblyName System.Speech;"
    "$z=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([IO.File]::ReadAllText('{plik}')))|ConvertFrom-Json;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;$s.SelectVoice($z.glos);$s.Rate=$z.tempo;$i=0;"
    "foreach($t in $z.zdania){{$s.SetOutputToWaveFile((Join-Path $z.folder ('{{0:d4}}.wav' -f $i)));$s.Speak($t);$i++}};"
    "$s.SetOutputToNull();$s.Dispose()"
)


@lru_cache(1)
def _lista(_minuta: int = 0) -> tuple[Glos, ...]:
    if sys.platform == "darwin":
        wynik = []
        for w in _program(["/usr/bin/say", "-v", "?"], 20).decode("utf-8", "replace").splitlines():
            if m := re.match(r"(.+?)\s+([a-z]{2,3})[_-](\w+)\s+#", w):
                n = m[1].strip()
                jakosc = 2 if re.search(r"premium", n, re.I) else 1 if re.search(r"enhanced|ulepszon", n, re.I) else 0
                wynik.append(Glos(n, m[2], m[3], jakosc))
        return tuple(wynik)
    if sys.platform == "win32":
        dane = json.loads(base64.b64decode(_powershell(_WIN_LISTA, 30)).decode("utf-8") or "[]")
        dane = dane if isinstance(dane, list) else [dane]
        return tuple(Glos(d["nazwa"], *(d["jezyk"].split("-", 1) + [""])[:2]) for d in dane)
    return ()


def glosy(jezyk: str) -> list[Glos]:
    """Głosy w tym języku, najlepszy pierwszy."""

    def kolejnosc(g: Glos) -> tuple:
        k = g.krotka.lower()
        lubiany = next((i for i, x in enumerate(LUBIANE) if x in k), len(LUBIANE))
        return (k in ZABAWNE, -g.jakosc, lubiany, g.kraj not in ("US", "GB", "PL"), g.nazwa)

    return sorted((g for g in _lista() if g.jezyk == jezyk), key=kolejnosc)


def odswiez() -> None:
    """Człowiek mógł właśnie dodać głos w ustawieniach."""
    _lista.cache_clear()


def _jak_dodac(jezyk: str) -> str:
    if sys.platform == "win32":
        gdzie = "Ustawienia Windows, Czas i język, Mowa, Dodaj głosy"
    else:
        gdzie = "Ustawienia systemowe, Dostępność, Zawartość mówiona (Treść mówiona), Głos systemowy, Zarządzaj głosami"
    return f"Głos dodaje człowiek, bezpłatnie: {gdzie}, język {'polski' if jezyk == 'pl' else 'angielski'}"


def wybierz(jezyk: str, nazwa: str = "") -> Glos:
    if sys.platform not in ("darwin", "win32"):
        raise BladPamieci(BEZ_GLOSU)
    if not (lista := glosy(jezyk)):
        odswiez()
        lista = glosy(jezyk)
    if not lista:
        raise BladPamieci(f"ten komputer nie ma głosu, który czyta po {JEZYKI[jezyk]}. {_jak_dodac(jezyk)}")
    if not nazwa:
        return lista[0]
    for g in lista:
        if nazwa.casefold() in (g.nazwa.casefold(), g.krotka.casefold()):
            return g
    zwykle = [g.nazwa for g in lista if g.krotka.lower() not in ZABAWNE] or [g.nazwa for g in lista]
    raise BladPamieci(f"nie ma głosu „{nazwa}”. Po {JEZYKI[jezyk]} czytają: {', '.join(zwykle[:12])}")


def jezyk_tekstu(tekst: str) -> str:
    return "en" if mowa_osoby.angielski(tekst) else "pl"


# --- nagranie ------------------------------------------------------------------------------------------------------------
def _do_czytania(z: str) -> str:
    """Bez znaczników formatowania i poleceń syntezatora (`[[rate 300]]`), które głos wykonałby zamiast przeczytać."""
    z = re.sub(r"https?://(?:www\.)?", "", z)
    return re.sub(r"[*_`#]+|\[\[|\]\]", " ", z).strip()


def _nagraj_zdania(zdania: list[str], g: Glos, tempo: float, k: Path, stop: Callable[[], bool]) -> list[Path]:
    pliki = [k / f"{i:04}.wav" for i in range(len(zdania))]
    if sys.platform == "win32":
        # Tempo Windowsa to −10…10, gdzie 10 oznacza mniej więcej trzy razy szybciej.
        import math

        dane = {"glos": g.nazwa, "tempo": round(10 * math.log(tempo, 3)), "folder": str(k), "zdania": zdania}
        zlecenie = k / "zlecenie.txt"
        zlecenie.write_text(base64.b64encode(json.dumps(dane).encode()).decode("ascii"), encoding="ascii")
        _powershell(_WIN_CZYTAJ.format(plik=str(zlecenie).replace("'", "''")), 60 + 2 * len(zdania))
        return pliki
    tekst = k / "zdanie.txt"
    for z, p in zip(zdania, pliki, strict=True):
        if stop():
            break
        tekst.write_text(z, encoding="utf-8")
        _program(
            ["/usr/bin/say", "-v", g.nazwa, "-r", str(round(SLOW_NA_MINUTE * tempo)), "-f", str(tekst), "-o", str(p),
             "--file-format=WAVE", "--data-format=LEI16@22050"],
            60 + len(z) / 5,
        )  # fmt: skip
    return pliki


def nagraj(
    tekst: str,
    cel: Path,
    *,
    jezyk: str = "",
    glos: str = "",
    tempo: float = 1.0,
    stop: Callable[[], bool] = lambda: False,
) -> Nagranie:
    """Tekst przeczytany do pliku M4A z czasami napisów w środku."""
    import av
    import numpy as np

    akapity = [z for a in re.split(r"\n+", tekst) if (z := fn.zdania(a))]
    if not akapity:
        raise BladPamieci("tekst: nie ma w nim słów do przeczytania")
    if len(tekst) > MAX_ZNAKOW:
        raise BladPamieci(f"tekst ma {len(tekst)} znaków; na jedno nagranie do {MAX_ZNAKOW}. Podziel go na części")
    g = wybierz(jezyk or jezyk_tekstu(tekst), glos)
    zdania = [z for a in akapity for z in a]
    konce_akapitow = set(np.cumsum([len(a) for a in akapity]).tolist())
    czesci: list[Any] = []
    napisy: list[fn.Napis] = []
    czasy: list[tuple[float, float, str]] = []
    t = 0.0
    with tempfile.TemporaryDirectory(prefix="lektor-") as tmp:
        for i, p in enumerate(_nagraj_zdania([_do_czytania(z) for z in zdania], g, tempo, Path(tmp), stop), 1):
            if stop():
                raise BladPamieci("nagranie zatrzymane")
            if not p.is_file():
                raise BladPamieci("głos systemu nie zapisał nagrania. Spróbuj jeszcze raz albo wybierz inny głos")
            x = _bez_ciszy(fd.wczytaj(p)[:, 0])
            if not len(x):
                continue
            czasy.append((t, t + len(x) / fd.HZ, zdania[i - 1]))
            napisy += fn.w_czasie(zdania[i - 1], t, t + len(x) / fd.HZ)
            przerwa = 0.0 if i == len(zdania) else PRZERWA_AKAPITU if i in konce_akapitow else PRZERWA_ZDAN
            czesci += [x, np.zeros(round(przerwa * fd.HZ), np.float32)]
            t += len(x) / fd.HZ + przerwa
        if not czesci:
            raise BladPamieci(f"głos {g.nazwa} nic nie przeczytał: sprawdź, czy tekst jest po {JEZYKI[g.jezyk]}")
        x = np.concatenate(czesci)
        x = fd.lagodnie(x * fd.wzmocnienie(x, fd.GLOS_RMS))
        roboczy = Path(tmp) / "lektor.m4a"
        with av.open(str(roboczy), "w", format="ipod", options={"movflags": "+faststart"}) as k:
            k.metadata["lyrics"] = fn.do_nagrania(napisy)
            z = fd.Zapis(k, 1)
            for i in range(0, len(x), fd.HZ):
                z.dopisz(x[i : i + fd.HZ, None])
            z.koniec()
        cel.write_bytes(roboczy.read_bytes())
    return Nagranie(cel, g, len(x) / fd.HZ, tuple(napisy), tuple(czasy))


def _bez_ciszy(x: Any) -> Any:
    """Głos dodaje ciszę na początku i na końcu każdego zdania; przerwy ustawiamy sami."""
    import numpy as np

    slychac = np.flatnonzero(np.abs(x) > 0.004)
    if not len(slychac):
        return x[:0]
    zapas = round(0.03 * fd.HZ)
    return x[max(0, slychac[0] - zapas) : slychac[-1] + zapas]


# Dwa nagrania naraz niczego nie przyspieszają, a na Windowsie głos bywa zajęty.
KOLEJ = threading.Lock()
