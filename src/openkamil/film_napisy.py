"""Napisy do filmu: skąd wiadomo, kiedy pada które słowo, i podział tekstu na krótkie wiersze.

Czasy mogą przyjść czterema drogami, od najpewniejszej: z pliku lektora (OpenKamil zapisuje je w nagraniu jako tekst z
czasem, taki jak przy piosenkach), z pliku SRT albo VTT od człowieka, z podanego tekstu ułożonego na nagraniu po pauzach
i z rozpoznania mowy. Każda daje to samo: listę `Napis`.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    import numpy as np

MAX_ZNAKOW = 74  # dwa wiersze napisu; dłuższego widz nie zdąży przeczytać
MIN_S = 0.6
KONIEC_ZDANIA = re.compile(r"(?<=[.!?…])[\"”»)]*\s+(?=[\"„«(]?[^\W_a-ząćęłńóśźż])")
# Kropka w środku zdania: skrót, a nie koniec.
SKROTY = re.compile(
    r"(?:\b(?:np|tzw|m\.in|ok|ul|al|pl|św|dr|mgr|inż|prof|tel|nr|str|godz|art|ust|pkt|gen|ks|hab|Mr|Mrs|Ms|Dr|St|No|vs|e\.g|i\.e)|\b\w)\.$",
    re.I,
)
_CZAS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_LRC = re.compile(r"^\[(\d+):(\d{2}(?:\.\d+)?)\](.*)$")


@dataclass(frozen=True)
class Napis:
    od: float
    do: float
    tekst: str


def zdania(tekst: str) -> list[str]:
    """Zdania tekstu po kolei. Akapit zawsze kończy zdanie."""
    wynik: list[str] = []
    for akapit in re.split(r"\n+", tekst):
        reszta = ""
        for kawalek in KONIEC_ZDANIA.split(" ".join(akapit.split())):
            reszta = f"{reszta} {kawalek}".strip()
            if SKROTY.search(reszta):
                continue
            wynik.append(reszta)
            reszta = ""
        if reszta:
            wynik.append(reszta)
    return [z for z in wynik if any(c.isalnum() for c in z)]


def podziel(tekst: str, limit: int = MAX_ZNAKOW) -> list[str]:
    """Zdanie na kawałki do `limit` znaków, najchętniej po przecinku, i bez jednego słowa na końcu."""
    tekst = " ".join(tekst.split())
    if len(tekst) <= limit:
        return [tekst] if tekst else []
    ile = -(-len(tekst) // limit)
    cel = len(tekst) / ile
    miejsca = [m.start() for m in re.finditer(" ", tekst)]
    if not miejsca:  # jedno bardzo długie słowo, np. adres
        return [tekst[i : i + limit] for i in range(0, len(tekst), limit)]
    dobre = [i for i in miejsca if i <= limit] or miejsca[:1]
    ciecie = min(dobre, key=lambda i: abs(i - cel) - (12 if tekst[i - 1] in ",;:" else 0))
    return [tekst[:ciecie], *podziel(tekst[ciecie + 1 :], limit)]


def w_czasie(tekst: str, od: float, do: float, limit: int = MAX_ZNAKOW) -> list[Napis]:
    """Kawałki jednego zdania po kolei; każdy trwa tyle, ile ma liter."""
    czesci = podziel(tekst, limit)
    razem = sum(map(len, czesci)) or 1
    wynik, t = [], od
    for c in czesci:
        k = t + (do - od) * len(c) / razem
        wynik.append(Napis(t, k, c))
        t = k
    return wynik


# --- czasy w pliku nagrania ----------------------------------------------------------------------------------------------
def do_nagrania(napisy: list[Napis]) -> str:
    """Tekst z czasem do znacznika `lyrics`: pokazują go też zwykłe odtwarzacze. Pusty wiersz kończy napis przed pauzą."""
    wiersze: list[str] = []
    for i, n in enumerate(napisy):
        wiersze.append(f"{_lrc(n.od)}{n.tekst}")
        if i + 1 == len(napisy) or napisy[i + 1].od - n.do > 0.05:
            wiersze.append(_lrc(n.do))
    return "\n".join(wiersze)


def _lrc(s: float) -> str:
    m, s = divmod(round(max(0.0, s), 2), 60)
    return f"[{int(m):02}:{s:05.2f}]"


def z_nagrania(plik: Path) -> list[Napis]:
    """Napisy zapisane w samym nagraniu; pusta lista, gdy ich tam nie ma."""
    import av

    try:
        with av.open(str(plik), metadata_errors="ignore") as k:
            dane = {n.lower(): w for n, w in k.metadata.items()}
    except Exception:  # noqa: BLE001 - kłopot z plikiem zgłosi ten, kto czyta z niego dźwięk
        return []
    slowa = next((w for n, w in dane.items() if n.startswith("lyrics")), "")
    wiersze = [m for w in slowa.splitlines() if (m := _LRC.match(w.strip()))]
    czasy = [int(m[1]) * 60 + float(m[2]) for m in wiersze]
    pary = zip(wiersze, czasy, [*czasy[1:], None], strict=False)  # nagranie bez napisów nie ma żadnego wiersza
    return [Napis(od, do if do is not None else od + 3, t) for m, od, do in pary if (t := m[3].strip())]


# --- plik od człowieka ---------------------------------------------------------------------------------------------------
def z_pliku(plik: Path) -> list[Napis]:
    """SRT albo WebVTT."""
    surowe = plik.read_bytes()
    for kod in ("utf-8-sig", "cp1250"):
        try:
            tekst = surowe.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    else:
        tekst = surowe.decode("utf-8", "replace")
    wynik = []
    for blok in re.split(r"\n\s*\n", tekst.replace("\r\n", "\n").replace("\r", "\n")):
        wiersze = blok.strip().split("\n")
        nr = next((i for i, w in enumerate(wiersze) if "-->" in w), None)
        if nr is None:
            continue
        czasy = [_sekundy(m) for m in _CZAS.finditer(wiersze[nr])][:2]
        slowa = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", " ".join(wiersze[nr + 1 :])).strip()
        if len(czasy) == 2 and czasy[1] > czasy[0] and slowa:
            wynik.append(Napis(czasy[0], czasy[1], " ".join(slowa.split())))
    if not wynik:
        raise BladPamieci(
            f"w „{plik.name}” nie ma napisów z czasem. Potrzebny jest plik SRT albo VTT; sam tekst lektora podaj w polu "
            "tekst przy nagraniu, a OpenKamil sam ułoży go w czasie"
        )
    return sorted(wynik, key=lambda n: n.od)


def _sekundy(m: re.Match[str]) -> float:
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")) / 1000


def srt(napisy: list[Napis]) -> str:
    def czas(s: float) -> str:
        ms = round(s * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    return "\n".join(f"{i}\n{czas(n.od)} --> {czas(n.do)}\n{n.tekst}\n" for i, n in enumerate(napisy, 1))


# --- znany tekst na nagraniu ---------------------------------------------------------------------------------------------
def glosne(x: np.ndarray, hz: int, okno_s: float = 0.02) -> np.ndarray:
    """Dla każdego okna: czy słychać w nim głos."""
    import numpy as np

    okno = max(1, int(hz * okno_s))
    n = len(x) // okno
    if not n:
        return np.zeros(0, bool)
    moc = np.sqrt((x[: n * okno].reshape(n, okno).astype(np.float32) ** 2).mean(axis=1))
    szczyt = float(np.percentile(moc, 95))
    return moc > max(szczyt * 0.08, 1e-4)


def pauzy(x: np.ndarray, hz: int, od_s: float = 0.18, okno_s: float = 0.02) -> list[tuple[float, float]]:
    """Przerwy w mowie, bez ciszy na początku i na końcu."""
    import numpy as np

    g = glosne(x, hz, okno_s)
    slychac = np.flatnonzero(g)
    if not len(slychac):
        return []
    skoki = np.flatnonzero(np.diff(slychac) * okno_s >= od_s)
    return [((slychac[i] + 1) * okno_s, slychac[i + 1] * okno_s) for i in skoki]


def uloz(tekst: str, x: np.ndarray, hz: int) -> list[Napis]:
    """Znany tekst na nagraniu: zdania rozłożone po głośnych miejscach według liczby liter i dosunięte do pauz."""
    import numpy as np

    lista = zdania(tekst)
    slychac = np.flatnonzero(glosne(x, hz))
    if not lista or not len(slychac):
        return []
    okno_s = 0.02
    poczatek, koniec = slychac[0] * okno_s, (slychac[-1] + 1) * okno_s
    razem = sum(map(len, lista))
    wolne = pauzy(x, hz)
    granice: list[tuple[float, float]] = []
    litery = 0
    for z in lista[:-1]:
        litery += len(z)
        t = float(slychac[min(len(slychac) - 1, int(len(slychac) * litery / razem))] * okno_s)
        # Zdanie kończy się pauzą. Dłuższa pauza jest lepszym kandydatem niż ta po przecinku tuż obok.
        blisko = [p for p in wolne if abs((p[0] + p[1]) / 2 - t) < 1.5 and (not granice or p[0] > granice[-1][1])]
        para = max(blisko, key=lambda p: (p[1] - p[0]) - abs((p[0] + p[1]) / 2 - t) * 0.4) if blisko else (t, t)
        if granice and para[0] <= granice[-1][1]:
            para = (granice[-1][1] + 0.05,) * 2
        granice.append((float(para[0]), float(para[1])))
        if blisko:
            wolne = [p for p in wolne if p[0] > para[0]]
    poczatki = [float(poczatek), *(k for _, k in granice)]
    konce = [*(p for p, _ in granice), float(koniec)]
    return [n for z, od, do in zip(lista, poczatki, konce, strict=True) for n in w_czasie(z, od, max(do, od + 0.05))]


def dopasuj(tekst: str, uslyszane: list[Napis]) -> list[Napis]:
    """Znany tekst z czasami z rozpoznania mowy: słowa bierzemy z tekstu, a z nagrania tylko to, kiedy padły."""
    slowa_zn = [(s, i) for i, z in enumerate(zdania(tekst)) for s in z.split()]
    slowa_us: list[tuple[str, float]] = []
    for n in uslyszane:
        czesci = n.tekst.split()
        slowa_us += [(s, n.od + (n.do - n.od) * i / max(1, len(czesci))) for i, s in enumerate(czesci)]

    def prosto(s: str) -> str:
        return re.sub(r"\W", "", s.casefold())

    czasy: list[float | None] = [None] * len(slowa_zn)
    sm = difflib.SequenceMatcher(None, [prosto(s) for s, _ in slowa_zn], [prosto(s) for s, _ in slowa_us], False)
    for a, b, ile in sm.get_matching_blocks():
        for k in range(ile):
            czasy[a + k] = slowa_us[b + k][1]
    znane = [i for i, t in enumerate(czasy) if t is not None]
    if len(znane) < max(1, len(slowa_zn) // 3):  # to nie ten tekst: pewniejsze jest to, co słychać
        return uslyszane
    pocz, kon = uslyszane[0].od, uslyszane[-1].do
    punkty = [(-1, pocz), *((i, czasy[i]) for i in znane), (len(czasy), kon)]
    pelne: list[float] = []
    for (i, t), (j, u) in zip(punkty, punkty[1:], strict=False):
        assert t is not None and u is not None  # noqa: S101
        pelne += [t + (u - t) * (k - i) / (j - i) for k in range(max(i, 0), j)]
    wynik, od = [], 0
    for z in zdania(tekst):
        do = od + len(z.split())
        t0, t1 = pelne[od], pelne[do] if do < len(pelne) else kon
        wynik += w_czasie(z, t0, max(t1, t0 + 0.1))
        od = do
    return wynik


def przesun(napisy: list[Napis], o: float) -> list[Napis]:
    return [replace(n, od=n.od + o, do=n.do + o) for n in napisy]


def uporzadkuj(napisy: list[Napis], koniec: float) -> list[Napis]:
    """Po kolei, bez nakładania się i bez napisu, który miga."""
    wynik: list[Napis] = []
    for n in sorted(napisy, key=lambda x: x.od):
        for c in w_czasie(n.tekst, n.od, n.do):
            if c.od < koniec:
                wynik.append(replace(c, do=min(c.do, koniec)))
    for i, n in enumerate(wynik):
        nastepny = wynik[i + 1].od if i + 1 < len(wynik) else koniec
        do = min(max(n.do, n.od + MIN_S), nastepny)
        if 0 < nastepny - do < 0.35:  # krótka przerwa: napis nie znika na ułamek sekundy
            do = nastepny
        wynik[i] = replace(n, do=do)
    return [n for n in wynik if n.do > n.od]
