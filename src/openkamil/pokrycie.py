"""Pokrycie: czy to, co Kamil zapisał z materiału (nagranie, rozmowa), naprawdę w nim pada.

Jedna zasada dla notatki z nagrania (notatka_nagrania.py) i ustaleń z rozmowy (ustalenia.py): model wybiera punkty i do
każdego podaje słowa z materiału, a kod szuka tych słów. Punkt bez pokrycia nie wchodzi, a osoba i termin zostają tylko
wtedy, gdy widać je w tym miejscu; inaczej jest „nie ustalono”. Ten moduł nie wie, czym jest materiał: zdania i nazwę
miejsca (minuta, wiadomość) podaje ten, kto z niego korzysta."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from openkamil.pamiec import BladPamieci

OBOK = 2  # tyle zdań obok cytatu podpowiadamy, gdy osoba albo termin pada tam, a nie w samym cytacie
MIN_SLOW = 3
ZGODNOSC = 0.7  # tyle słów cytatu musi się zgadzać z zapisem (drobna zmiana słowa nie odrzuca punktu)
MAX_PUNKTOW = 80
_PUSTE = ("", "brak", "nie ustalono", "not established", "not agreed", "none", "unknown", "null")


@dataclass(frozen=True)
class Slowo:
    rdzen: str  # małe litery, bez ogonków i znaków
    wielka: bool
    czas: float
    zdanie: int


def rdzen(w: str) -> str:
    bez = unicodedata.normalize("NFD", w.casefold().replace("ł", "l"))
    return "".join(c for c in bez if not unicodedata.combining(c))


def slowa(tekst: str, czas: float = 0.0, zdanie: int = 0) -> list[Slowo]:
    return [Slowo(rdzen(w), w[0].isupper(), czas, zdanie) for w in re.findall(r"\w+", tekst)]


def odmiana(a: str, b: str) -> bool:
    """„Marek” i „Marka”, „piątek” i „piątku”: to samo słowo w innej formie. Liczby tylko dokładnie."""
    if a == b:
        return True
    if a.isdigit() or b.isdigit():
        return False
    n = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return n >= 3 and len(a) - n <= 2 and len(b) - n <= 3


def pada(szukane: Slowo, w: list[Slowo]) -> bool:
    """Imię musi być w zapisie wielką literą: „Marek” to nie „marzec”."""
    return any(odmiana(szukane.rdzen, x.rdzen) and (x.wielka or not szukane.wielka) for x in w)


@dataclass(frozen=True)
class Miejsce:
    zrodlo: int
    czas: float
    od: int  # pierwsze i ostatnie zdanie cytatu
    do: int


class Zrodlo:
    """Jeden materiał jako zdania po kolei: (tekst, czas)."""

    def __init__(self, zdania: Iterable[tuple[str, float]]) -> None:
        self.zdania = list(zdania)
        self.slowa = [s for i, (tekst, czas) in enumerate(self.zdania) for s in slowa(tekst, czas, i)]
        self._gdzie: dict[str, list[int]] = {}
        for i, s in enumerate(self.slowa):
            self._gdzie.setdefault(s.rdzen, []).append(i)

    def szukaj(self, cytat: list[Slowo]) -> list[tuple[float, int]]:
        """(zgodność, numer pierwszego słowa) od najlepszej: ile słów cytatu stoi w zapisie po kolei od tego miejsca."""
        glosy: Counter[int] = Counter()
        for k, s in enumerate(cytat):
            for i in self._gdzie.get(s.rdzen, ()):
                glosy[i - k] += 1
        # Opuszczone albo dodane słowo przesuwa resztę cytatu o jedno miejsce.
        wynik = [((n + max(glosy.get(p - 1, 0), glosy.get(p + 1, 0))) / len(cytat), p) for p, n in glosy.items()]
        return sorted(((min(z, 1.0), max(p, 0)) for z, p in wynik), key=lambda x: (-x[0], x[1]))

    def w_zdaniach(self, m: Miejsce) -> list[Slowo]:
        return [s for s in self.slowa if m.od <= s.zdanie <= m.do]


def jeden_wiersz(t: object, ile: int = 600) -> str:
    """Tekst punktu bez znaków, które zmieniłyby układ dokumentu."""
    return " ".join(str(t or "").replace("**", "").split()).lstrip("#-*•| ")[:ile]


def pusty(t: str) -> bool:
    return rdzen(t).strip(" .-") in _PUSTE


def dzien(t: object, opis: str) -> date:
    try:
        return date.fromisoformat(str(t).strip())
    except ValueError:
        raise BladPamieci(f"{opis}: podaj dzień jako RRRR-MM-DD") from None


def punkty(a: dict, pole: str) -> list[dict]:
    w = a.get(pole) or []
    if not isinstance(w, list) or any(not isinstance(x, dict) for x in w):
        raise BladPamieci(f"{pole}: lista obiektów, każdy z polami tresc i cytat")
    if len(w) > MAX_PUNKTOW:
        raise BladPamieci(f"{pole}: najwyżej {MAX_PUNKTOW} punktów; połącz drobne w jeden")
    for i, x in enumerate(w, 1):
        if not jeden_wiersz(x.get("tresc")):
            raise BladPamieci(f"{pole} {i}: brakuje pola tresc")
    return w


class Pokrycie:
    """Sprawdza punkty na materiale. Podklasa mówi, jak nazwać materiał i miejsce w nim."""

    W = "w nagraniu"
    Z = "z nagrania"
    ZAPIS = "z zapisu nagrania"
    SLYCHAC, NIE_SLYCHAC = "słychać", "nie słychać"
    POLE_OSOBY, POLE_TERMINU = "cytat_osoby", "cytat_terminu"

    def __init__(self, zrodla: Sequence[Zrodlo], slowa_osoby: tuple[str, ...], brak: str) -> None:
        self.zrodla, self.brak = zrodla, brak
        self.od_osoby = [s for t in slowa_osoby for s in slowa(t)]
        self.bledy: list[str] = []
        self.uwagi: list[str] = []

    def nazwa_miejsca(self, m: Miejsce) -> str:
        raise NotImplementedError

    def znajdz(self, cytat: object, opis: str) -> Miejsce | None:
        w = slowa(str(cytat or ""))
        if len(w) < MIN_SLOW:
            self.bledy.append(f"{opis}: podaj cytat, co najmniej {MIN_SLOW} kolejne słowa {self.ZAPIS}")
            return None
        trafienia = [(z, nr, p) for nr, n in enumerate(self.zrodla) for z, p in n.szukaj(w)[:1]]
        z, nr, p = max(trafienia, key=lambda t: t[0], default=(0.0, 0, 0))
        if not trafienia:
            self.bledy.append(f"{opis}: tych słów nie ma {self.W}")
            return None
        m = self._miejsce(nr, p, len(w))
        if z < self.prog(w):
            zdanie = self.zrodla[nr].zdania[m.od][0][:160]
            self.bledy.append(f"{opis}: tego cytatu nie ma {self.W}; najbliżej jest {self.nazwa_miejsca(m)} „{zdanie}”")
            return None
        return m

    @staticmethod
    def prog(cytat: list[Slowo]) -> float:
        return 1.0 if len(cytat) <= MIN_SLOW else ZGODNOSC

    def _miejsce(self, nr: int, p: int, ile: int) -> Miejsce:
        w = self.zrodla[nr].slowa
        od, do = w[p], w[min(p + ile, len(w)) - 1]
        return Miejsce(nr, od.czas, od.zdanie, do.zdanie)

    def slychac(self, m: Miejsce, inne: object, opis: str) -> list[Slowo]:
        """Zdania z cytatu i drugie miejsce, gdy je wskazano. Sąsiednie zdanie bywa już o czym innym, więc nie liczy
        się samo."""
        w = self.zrodla[m.zrodlo].w_zdaniach(m)
        if str(inne or "").strip() and (drugie := self.znajdz(inne, opis)):
            w = w + self.zrodla[drugie.zrodlo].w_zdaniach(drugie)
        return w

    def obok(self, szukane: list[Slowo], m: Miejsce, pole: str) -> str:
        """Następny krok: gdzie w pobliżu to pada albo że trzeba wskazać miejsce."""
        n = self.zrodla[m.zrodlo]
        for i in sorted(range(max(m.od - OBOK, 0), min(m.do + OBOK + 1, len(n.zdania))), key=lambda i: abs(i - m.do)):
            tekst, czas = n.zdania[i]
            if szukane and all(pada(s, slowa(tekst)) for s in szukane):
                gdzie = self.nazwa_miejsca(Miejsce(m.zrodlo, czas, i, i))
                return f"Pada obok, {gdzie} „{tekst[:160]}”: gdy dotyczy tego punktu, podaj to zdanie w {pole}"
        return f"Gdy {self.SLYCHAC} to gdzie indziej, wskaż to miejsce w {pole}"

    def osoba(self, kto: str, m: Miejsce, inne: object, opis: str) -> str:
        """Tylko imiona i nazwiska, które padają przy tym punkcie albo które podała osoba zlecająca."""
        if pusty(kto):
            return self.brak
        slychac = self.slychac(m, inne, f"{opis}, {self.POLE_OSOBY}")
        zostaja, nie_slychac, z_wiadomosci = [], [], []
        for jeden in re.split(r"\s*(?:,|;|/|&|\+|\bi\b|\boraz\b|\band\b)\s*", kto):
            czesci = []
            for w in re.findall(r"[\w'’-]+", jeden):
                czlony = slowa(w)
                if czlony and all(pada(s, slychac) for s in czlony):
                    czesci.append(w)
                elif czlony and all(pada(s, self.od_osoby) for s in czlony):
                    czesci.append(w)
                    z_wiadomosci.append(w)
                else:
                    nie_slychac.append(w)
            if czesci:
                zostaja.append(" ".join(czesci))
        if nie_slychac:
            self.uwagi.append(
                f"{opis}: „{' '.join(nie_slychac)}” nie pada w tym cytacie, więc "
                + ("tego nie wpisałem" if zostaja else f"wpisałem „{self.brak}”")
                + f". {self.obok(slowa(' '.join(nie_slychac)), m, self.POLE_OSOBY)}"
            )
        if z_wiadomosci:
            self.uwagi.append(
                f"{opis}: „{' '.join(z_wiadomosci)}” jest z wiadomości osoby, nie {self.Z}. Zostaw tylko wtedy, gdy "
                "napisała, że to jej albo jego zadanie; inaczej zrób to jeszcze raz bez tego"
            )
        return ", ".join(zostaja) or self.brak

    def slowa_terminu(self, termin: str, m: Miejsce, inne: object, opis: str) -> bool:
        """Czy termin pada przy tym punkcie. Gdy nie, zostaje uwaga, gdzie go szukać."""
        slychac = self.slychac(m, inne, f"{opis}, {self.POLE_TERMINU}")
        wazne = [s for s in slowa(termin) if len(s.rdzen) >= 3 or s.rdzen.isdigit()]
        if wazne and all(any(odmiana(s.rdzen, x.rdzen) for x in slychac) for s in wazne):
            return True
        self.uwagi.append(
            f"{opis}: terminu „{termin}” {self.NIE_SLYCHAC} w tym cytacie, więc wpisałem „{self.brak}”. "
            f"{self.obok(wazne, m, self.POLE_TERMINU)}. Termin podaj słowami {self.Z}, a przeliczony dzień w polu data"
        )
        return False
