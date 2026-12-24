"""Co najlepiej pasuje do kilku słów: narzędzia w katalogu i nazwy plików na dysku.

Bez modelu i bez sieci. Słowa porównujemy po rdzeniach (pamiec_tekst), więc „pliku”, „pliki” i „plik” to jedno."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from openkamil.pamiec_tekst import bez_ogonkow, rdzen, rdzenie

WSPOLNE = 4  # od tylu wspólnych liter na początku dwa rdzenie mogą być tym samym słowem („zmien” i „zmiana”)
RESZTA = 3  # i tyle najwyżej może się różnić na końcu dłuższego


@dataclass(frozen=True)
class Trafienie:
    numer: int  # które z podanych dokumentów
    punkty: float
    pokrycie: float  # 0..1: jaka część zapytania pasuje (rzadkie słowo waży więcej)


def _slowa(t: str) -> list[str]:
    return rdzenie(re.sub(r"[_\W]+", " ", t or ""))


def _zgodnosc(a: str, b: str) -> float:
    """1: to samo słowo, 0.6: ten sam początek, 0: inne."""
    if a == b:
        return 1.0
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return 0.6 if n >= WSPOLNE and max(len(a), len(b)) - n <= RESZTA else 0.0


def uloz(zapytanie: str, dokumenty: Sequence[Sequence[tuple[float, str]]]) -> list[Trafienie]:
    """Dokumenty pasujące do zapytania, najlepszy pierwszy. Dokument to pola (waga, tekst); słowo liczy się raz, w polu,
    w którym waży najwięcej. Słowo, które jest prawie wszędzie, waży mało."""
    pytane = list(dict.fromkeys(_slowa(zapytanie)))
    if not pytane or not dokumenty:
        return []
    pola = [[(waga, set(_slowa(t))) for waga, t in d] for d in dokumenty]
    znane: dict[str, dict[str, float]] = {q: {} for q in pytane}

    def pasuje(q: str, slowa: set[str]) -> float:
        z = znane[q]
        najlepsze = 0.0
        for s in slowa:
            if s not in z:
                z[s] = _zgodnosc(q, s)
            najlepsze = max(najlepsze, z[s])
        return najlepsze

    zgodnosci = [[(w, [pasuje(q, s) for q in pytane]) for w, s in d] for d in pola]
    ile = [sum(any(z[i] for _, z in d) for d in zgodnosci) for i in range(len(pytane))]
    wagi = [math.log(1 + len(dokumenty) / (1 + n)) for n in ile]
    wynik = []
    for nr, d in enumerate(zgodnosci):
        punkty = sum(wagi[i] * max((w * z[i] for w, z in d), default=0.0) for i in range(len(pytane)))
        if punkty > 0:
            jest = sum(wagi[i] * max(z[i] for _, z in d) for i in range(len(pytane)))
            pokrycie = jest / sum(wagi)
            wynik.append(Trafienie(nr, punkty * (0.5 + pokrycie), pokrycie))
    return sorted(wynik, key=lambda t: (-t.punkty, t.numer))


class Nazwa:
    """Szukana nazwa pliku: dosłowny fragment albo wszystkie słowa w dowolnej kolejności i odmianie."""

    def __init__(self, fraza: str) -> None:
        self.fraza = bez_ogonkow(unicodedata.normalize("NFC", fraza)).strip()
        self.slowa = list(dict.fromkeys(_slowa(fraza)))
        self.znaki = {w for w in re.split(r"[\W_]+", self.fraza) if len(w) == 1}  # „hotel A”: litera też wybiera

    def pasuje(self, nazwa: str, foldery: str = "") -> int:
        """2: nazwa zawiera szukany fragment. 1: pasują wszystkie słowa, w nazwie choć jedno, reszta w nazwach folderów
        nad plikiem. 0: nie pasuje."""
        n = bez_ogonkow(nazwa)
        if self.fraza in n:
            return 2
        if not self.slowa:
            return 0
        w_nazwie = [self._jest(s, n) for s in self.slowa]
        if not any(w_nazwie):
            return 0
        if all(w_nazwie):
            return 1
        f = bez_ogonkow(foldery)
        return int(all(jest or self._jest(s, f) for s, jest in zip(self.slowa, w_nazwie, strict=True)))

    def czesciowo(self, nazwa: str, foldery: str = "") -> int:
        """Ile z szukanych słów jest w nazwie albo w folderach nad nią; 0, gdy w samej nazwie nie ma żadnego."""
        n, f = bez_ogonkow(nazwa), bez_ogonkow(foldery)
        w_nazwie = [self._jest(s, n) for s in self.slowa]
        return (
            sum(jest or self._jest(s, f) for s, jest in zip(self.slowa, w_nazwie, strict=True)) if any(w_nazwie) else 0
        )

    def litery(self, sciezka: str) -> int:
        """Ile pojedynczych liter i cyfr z frazy stoi osobno w ścieżce („hotel A” przed „hotel B”)."""
        return len(self.znaki & set(re.split(r"[\W_]+", bez_ogonkow(sciezka)))) if self.znaki else 0

    @staticmethod
    def _jest(slowo: str, tekst: str) -> bool:
        return slowo in tekst if len(slowo) >= 3 else slowo in {rdzen(w) for w in re.split(r"[\W_]+", tekst)}
