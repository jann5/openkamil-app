"""Co widać w gotowym filmie, zmierzone przez program: postoje, puste kadry, przejścia, cisza, czytelność napisów.

Model ogląda kilkanaście klatek, więc nie zauważy, że obraz stał trzy sekundy albo napis mignął. To są pomiary, a nie
oceny: postój i duża litera wychodząca za kadr bywają zamierzone. Co z nimi zrobić, decyduje Kamil.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import film
from openkamil import film_dzwiek as fd

if TYPE_CHECKING:
    import numpy as np

NA_S = 8  # tyle małych klatek na sekundę wystarcza, żeby złapać mignięcie
BOK = 160
POL = NA_S // 2  # ruch liczymy względem obrazu sprzed pół sekundy
STOI, STOI_S = 0.003, 2.0
MALO = 0.02
PUSTY_PAS, PRZEZ = 0.22, 0.6  # pas przy brzegu bez treści: jaka część kadru i przez jaką część filmu
GASNIE = 0.35  # tyle zwykłego kontrastu zostaje, gdy ujęcie ginie w tle, zanim zacznie się następne
CISZA_DB, CISZA_S = -50, 1.5
CZYTANIE_NA_START, ZNAKOW_NA_S = 0.6, 20
MALE_PISMO, KRAWEDZ = 0.024, 0.035  # część krótszego boku
POMIAR_NAPISOW = 5  # razy na sekundę


@dataclass
class Fakty:
    zdania: list[str] = field(default_factory=list)
    przejscia: list[float] = field(default_factory=list)  # środki największych zmian obrazu

    def tekst(self, skad: str = "Zmierzone w gotowym filmie") -> str:
        return f"\n{skad}:\n" + "\n".join(f"- {z}" for z in self.zdania) if self.zdania else ""


def s(t: float) -> str:
    return f"{t:.1f}".replace(".", ",")


def odcinek(a: float, b: float) -> str:
    return f"{s(a)}-{s(b)} s"


def _ciagi(tak: list[bool]) -> list[tuple[int, int]]:
    wynik, od = [], None
    for i, x in enumerate([*tak, False]):
        if x and od is None:
            od = i
        elif not x and od is not None:
            wynik.append((od, i - 1))
            od = None
    return wynik


# --- obraz ---------------------------------------------------------------------------------------------------------------
def _male(plik: Path, postep: film.Postep) -> tuple[list[float], np.ndarray]:
    import av
    import numpy as np

    chwile: list[float] = []
    obrazy = []
    with av.open(str(plik), metadata_errors="ignore") as k:
        v = k.streams.video[0]
        v.thread_type = "AUTO"
        baza = float((v.start_time or 0) * v.time_base) if v.time_base else 0.0
        skala = BOK / max(v.width, v.height)
        w, h = max(2, round(v.width * skala)), max(2, round(v.height * skala))
        for f in k.decode(v):
            t = (f.time or 0.0) - baza
            if t < len(chwile) / NA_S - 1e-3:
                continue
            chwile.append(t)
            obrazy.append(f.reformat(width=w, height=h, format="gray").to_ndarray())
            if len(chwile) % NA_S == 0:
                postep.krok("sprawdzam gotowy film", 0.98)
    return chwile, np.stack(obrazy).astype(np.int16)


def _obraz(plik: Path, postep: film.Postep, w: Fakty) -> None:
    import numpy as np

    t, x = _male(plik, postep)
    puste = [bool(o.std() < 2) for o in x]
    for a, b in _ciagi(puste):
        if b > a:
            w.zdania.append(f"pusty obraz bez treści {odcinek(t[a], t[b])}")
    if len(t) <= POL + 1:
        return
    d = np.abs(x[POL:] - x[:-POL])
    czesc, zmiana = (d > 5).mean(axis=(1, 2)), d.mean(axis=(1, 2))
    stoi = [(t[a], t[b + POL]) for a, b in _ciagi([bool(c < STOI) for c in czesc]) if t[b + POL] - t[a] >= STOI_S]
    if stoi:
        w.zdania.append("prawie bez ruchu: " + ", ".join(odcinek(a, b) for a, b in stoi[:8]))
    if (malo := float((czesc < MALO).mean())) >= 0.25:
        w.zdania.append(f"przez {malo:.0%} czasu rusza się mniej niż {MALO:.0%} obrazu")
    w.zdania += puste_pasy(x)
    # Cięcie to skok między sąsiednimi małymi klatkami, przejście to taka sama zmiana rozłożona w czasie.
    skok = np.abs(np.diff(x, axis=0)).mean(axis=(1, 2))
    # Szybki ruch daje kilka skoków pod rząd, cięcie jeden, wyraźnie większy od sąsiadów.
    obok = np.pad(skok, 1)
    ciecia = [t[i + 1] for i in range(len(skok)) if skok[i] > 18 and max(obok[i], obok[i + 2]) < 0.45 * skok[i]]
    if ciecia:
        w.zdania.append(f"twarde cięcia: {', '.join(s(c) for c in ciecia[:12])} s")
    if gasnie := _gasniecia(t, x.std(axis=(1, 2))):
        w.zdania.append(
            f"obraz gaśnie do pustego tła i zaczyna się od nowa: {', '.join(s(c) for c in gasnie[:12])} s; w tych "
            "miejscach nic nie przechodzi z jednego ujęcia do drugiego"
        )
    prog = max(4.0, 1.4 * float(np.median(zmiana)))
    for i in np.argsort(-zmiana):
        srodek = t[i] + 0.5 * POL / NA_S
        if zmiana[i] < prog or len(w.przejscia) == 4:
            break
        if all(abs(srodek - p) >= 1.5 for p in w.przejscia):
            w.przejscia.append(srodek)
    w.przejscia.sort()


def puste_pasy(x: np.ndarray) -> list[str]:
    """Pasy przy brzegach, w których przez większość filmu nic nie ma. Samo tło, także z łagodnym przejściem, to nie treść."""
    import numpy as np

    pion, poziom = np.abs(np.diff(x, axis=1)) > 6, np.abs(np.diff(x, axis=2)) > 6
    wynik = []
    for nazwa, linie in (
        ("na górze", pion.any(axis=2)),
        ("na dole", pion.any(axis=2)[:, ::-1]),
        ("z lewej", poziom.any(axis=1)),
        ("z prawej", poziom.any(axis=1)[:, ::-1]),
    ):
        z_trescia = linie[linie.any(axis=1)]
        if not len(z_trescia):
            continue
        # Tyle pustego miejsca jest przynajmniej przez PRZEZ filmu.
        ile = float(np.quantile(z_trescia.argmax(axis=1) / linie.shape[1], 1 - PRZEZ))
        if ile >= PUSTY_PAS:
            wynik.append(f"{nazwa} {ile:.0%}")
    return [f"przez większość filmu puste: {', '.join(wynik)} kadru"] if wynik else []


def _gasniecia(t: list[float], kontrast: np.ndarray) -> list[float]:
    """Chwile w środku filmu, w których treść znika, a przed nimi i po nich była."""
    import numpy as np

    zwykle, wynik = float(np.median(kontrast)), []
    for a, b in _ciagi([bool(k < GASNIE * zwykle) for k in kontrast]):
        przed, po = kontrast[max(0, a - NA_S) : a], kontrast[b + 1 : b + 1 + NA_S]
        if len(przed) and len(po) and min(przed.max(), po.max()) > 0.6 * zwykle:
            wynik.append(t[a + int(np.argmin(kontrast[a : b + 1]))])
    return wynik


# --- dźwięk --------------------------------------------------------------------------------------------------------------
def _dzwiek(plik: Path, trwa: float, w: Fakty) -> None:
    import numpy as np

    if not fd.ma_dzwiek(plik):
        w.zdania.append("film nie ma dźwięku")
        return
    okno = fd.HZ // 4
    moc, reszta = [], np.zeros(0, np.float32)
    for k in fd.kawalki(plik, kanaly=1):
        reszta = np.concatenate([reszta, np.asarray(k, np.float32).reshape(-1)])
        n = len(reszta) // okno
        moc.append(np.sqrt((reszta[: n * okno].reshape(n, okno) ** 2).mean(axis=1)))
        reszta = reszta[n * okno :]
    glosno = np.concatenate(moc) if moc else np.zeros(0)
    cicho = [
        (a / 4, min(trwa, (b + 1) / 4))
        for a, b in _ciagi([fd.w_db(float(m)) < CISZA_DB for m in glosno])
        if (b + 1 - a) / 4 >= CISZA_S
    ]
    if cicho:
        w.zdania.append("cisza: " + ", ".join(odcinek(a, b) for a, b in cicho[:8]))


# --- napisy ---------------------------------------------------------------------------------------------------------------
def _wiersze(litery: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Napis bywa pocięty na litery albo słowa, które wchodzą osobno: z powrotem w całe wiersze."""
    wynik: list[dict[str, Any]] = []
    for x in sorted(litery, key=lambda q: (round((q["y"] + q["w"] / 2) / max(4.0, q["r"] * 0.6)), q["x"])):
        for o in wynik:
            blisko = -0.6 * o["r"] < x["x"] - (o["x"] + o["s"]) < 0.75 * o["r"]
            rowno = abs((x["y"] + x["w"] / 2) - (o["y"] + o["w"] / 2)) < 0.35 * o["r"]
            if blisko and rowno and abs(x["r"] - o["r"]) < 0.2 * o["r"]:
                odstep = " " if x["x"] - (o["x"] + o["s"]) > 0.16 * o["r"] and not o["t"].endswith(" ") else ""
                y = min(o["y"], x["y"])
                o.update(
                    t=o["t"] + odstep + x["t"],
                    s=x["x"] + x["s"] - o["x"],
                    w=max(o["y"] + o["w"], x["y"] + x["w"]) - y,
                    y=y,
                    c=max(o["c"], x["c"]),
                    k=min(o["k"], x["k"]),
                )
                break
        else:
            wynik.append(dict(x))
    for o in wynik:
        o["t"] = " ".join(o["t"].split())
    return [o for o in wynik if any(z.isalnum() for z in o["t"])]


@dataclass
class _Napis:
    t: str
    od: float
    do: float
    ost: dict[str, Any]
    maly: float = 0.0
    stoi_zle: int = 0
    zasloniety: int = 0
    nachodzi: dict[str, int] = field(default_factory=dict)


def _klucz(t: str) -> str:
    return re.sub(r"\d+", "0", t)  # licznik, który rośnie, to jeden napis


def napisy(pomiary: list[tuple[float, list[dict[str, Any]]]], szer: int, wys: int, *, czas: bool = True) -> list[str]:
    """Zdania o napisach. `pomiary`: chwila i to, co wtedy było widać (miejsce w pikselach, r: rozmiar pisma)."""
    bok, wszystkie, zywe = min(szer, wys), [], []
    odstep = min((b[0] - a[0] for a, b in zip(pomiary, pomiary[1:], strict=False)), default=0.2)
    for t, litery in pomiary:
        wiersze = [o for o in _wiersze([x for x in litery if x["k"] >= 0.5]) if o["s"] > 0 and o["w"] > 0]
        nowe = []
        for o in wiersze:
            stary = next(
                (
                    n
                    for n in zywe
                    if _klucz(o["t"]).startswith(_klucz(n.t)) or (n.t.endswith(o["t"]) and len(o["t"]) > 2)
                    if abs(o["y"] - n.ost["y"]) < 3 * o["r"]
                ),
                None,
            )
            if stary is None:
                stary = _Napis(o["t"], t, t, o)
                wszystkie.append(stary)
            else:
                zywe.remove(stary)
            nieruchomy = (
                abs(o["x"] - stary.ost["x"]) < 2 and abs(o["y"] - stary.ost["y"]) < 2 and (t > stary.od or not czas)
            )
            stary.t = o["t"] if len(o["t"]) >= len(stary.t) else stary.t
            stary.do, stary.ost = t, o
            if o["r"] < MALE_PISMO * bok:
                stary.maly = max(stary.maly, o["r"])
            else:
                stary.maly = -1e9
            m = KRAWEDZ * bok
            if nieruchomy and (o["x"] < m or o["y"] < m or o["x"] + o["s"] > szer - m or o["y"] + o["w"] > wys - m):
                stary.stoi_zle += 1
            stary.zasloniety += o["c"] >= 0.4
            nowe.append(stary)
        for i, a in enumerate(nowe):
            for b in nowe[i + 1 :]:
                if _nachodza(a.ost, b.ost):
                    a.nachodzi[b.t] = a.nachodzi.get(b.t, 0) + 1
        zywe = nowe
    ile = 2 if czas else 1
    grupy: dict[str, list[str]] = {}

    def dodaj(co: str, n: _Napis, ile_: str = "") -> None:
        t = n.t if len(n.t) <= 44 else n.t[:42] + "…"
        wpis = f"„{t}” ({s(n.od)} s{ile_})"
        if wpis not in grupy.setdefault(co, []):
            grupy[co].append(wpis)

    koniec = pomiary[-1][0] if pomiary else 0.0
    for n in wszystkie:
        widac = n.do - n.od + odstep
        trzeba = CZYTANIE_NA_START + len(n.t) / ZNAKOW_NA_S
        if czas and len(n.t) > 2 and widac < trzeba - 0.1 and not (n.do >= koniec and widac > trzeba / 2):
            dodaj(
                "napis za krótko na ekranie, żeby go przeczytać", n, f", widać {s(widac)} s, czytanie ok. {s(trzeba)} s"
            )
        if n.maly > 0 and (widac >= 0.6 or not czas):
            dodaj(f"drobne pismo (poniżej {MALE_PISMO * bok:.0f} px)", n, f", {n.maly:.0f} px")
        if n.stoi_zle >= ile:
            dodaj("napis stoi przy samej krawędzi albo wychodzi za kadr", n)
        if n.zasloniety >= ile:
            dodaj("coś zasłania napis", n)
        for inny, razy in n.nachodzi.items():
            if razy >= ile:
                dodaj("napisy nachodzą na siebie", n, f", na „{inny[:30]}”")
    return [f"{co}: {', '.join(x[:4])}" + (f" i jeszcze {len(x) - 4}" if len(x) > 4 else "") for co, x in grupy.items()]


def _nachodza(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["t"] == b["t"]:  # cień albo obrys tego samego napisu
        return False
    # Wiersz ma nad i pod literami puste miejsce, które może na siebie zachodzić.
    ya, wa, yb, wb = a["y"] + 0.2 * a["w"], 0.6 * a["w"], b["y"] + 0.2 * b["w"], 0.6 * b["w"]
    x = min(a["x"] + a["s"], b["x"] + b["s"]) - max(a["x"], b["x"])
    y = min(ya + wa, yb + wb) - max(ya, yb)
    return x > 0 and y > 0 and x * y > 0.2 * min(a["s"] * wa, b["s"] * wb)


# --- razem ---------------------------------------------------------------------------------------------------------------
def zmierz(
    plik: Path, trwa: float, postep: film.Postep, pomiary: list[tuple[float, list[dict[str, Any]]]], szer: int, wys: int
) -> Fakty:
    w = Fakty()
    postep.krok("sprawdzam gotowy film", 0.98)
    _obraz(plik, postep, w)
    w.zdania += napisy(pomiary, szer, wys)
    _dzwiek(plik, trwa, w)
    return w


def arkusz(plik: Path, trwa: float, ile_klatek: int, fakty: Fakty) -> tuple[bytes, str]:
    """Cały film równo w czasie, a pod nim największe zmiany obrazu: przed, w trakcie i po."""
    ile = min(film.NA_ARKUSZU, ile_klatek)
    calosc = list(film.klatki_z_pliku(plik, [(i + 0.5) * trwa / ile for i in range(ile)]))
    pion = calosc[0][1].height > calosc[0][1].width
    zmiany = fakty.przejscia[: 4 if pion else 3] if ile == film.NA_ARKUSZU else []
    if not zmiany:
        return film.arkusz(calosc), f"{len(calosc)} klatek z całego filmu"
    zblizenia = [
        k for z in zmiany for k in film.klatki_z_pliku(plik, [min(trwa, max(0.0, z + d)) for d in (-0.35, 0, 0.35)])
    ]
    return (
        film.arkusz(calosc + zblizenia, kolumn=6 if pion else 3, od_przejsc=len(calosc)),
        f"{len(calosc)} klatek z całego filmu, a dalej (brązowe etykiety) po trzy klatki z największych zmian obrazu: "
        f"{', '.join(s(z) for z in zmiany)} s",
    )
