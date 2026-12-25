"""Wspólne dla ekranu Maca i Windowsa: jak wygląda element okna w odczycie i ile z arkusza pokazać."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

MAX_WEZLOW = 400
MAX_GLEBOKOSC = 25


class BladEkranu(RuntimeError):
    pass


class CzlowiekMusi(BladEkranu):
    """Dalej ruszy dopiero człowiek (zablokowany ekran, program administratora): inna droga na ekranie nic nie da."""


def tekst(v: object, limit: int = 120) -> str:
    if v is None:
        return ""
    s = str(v).replace("\n", " ").strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


@dataclass
class Wezel:
    nr: int
    rola: str
    nazwa: str
    wartosc: str
    ramka: tuple[float, float, float, float] | None
    el: object = field(repr=False)
    glebokosc: int = 0
    haslo: bool = False

    def linia(self) -> str:
        r = self.ramka
        gdzie = f" @({int(r[0] + r[2] / 2)},{int(r[1] + r[3] / 2)})" if r else ""
        if self.haslo:
            return f"{'  ' * self.glebokosc}[{self.nr}] {self.rola} „{self.nazwa}” (pole hasła, treść pominięta){gdzie}"
        w = f" = „{self.wartosc}”" if self.wartosc else ""
        return f"{'  ' * self.glebokosc}[{self.nr}] {self.rola} „{self.nazwa}”{w}{gdzie}"


ADRES = re.compile(r"^([A-Z]{1,3})(\d{1,7})$")


def kolumna(litery: str) -> int:
    n = 0
    for c in litery:
        n = n * 26 + ord(c) - 64
    return n


def potrzebne_komorki(komorki: list[tuple[Any, str, bool]]) -> list[Any]:
    """Z (element, adres jak A6, czy wypełniona): arkusz ma na ekranie tysiące komórek, zostają wypełnione oraz dwa
    puste wiersze pod nimi (tam się dopisuje)."""
    opis = []
    for el, adres, pelna in komorki:
        if m := ADRES.match(adres):
            opis.append((el, kolumna(m.group(1)), int(m.group(2)), pelna))
    pelne = [o for o in opis if o[3]]
    if not pelne:
        return [o[0] for o in opis if o[1] <= 6 and o[2] <= 3]
    max_w = max(o[2] for o in pelne) + 2
    max_k = max(o[1] for o in pelne) + 1
    return [o[0] for o in opis if o[2] <= max_w and o[1] <= max_k]
