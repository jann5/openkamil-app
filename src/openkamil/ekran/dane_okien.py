"""Ekran, okno i pozycja menu: wspólne dla wszystkich systemów, bez bibliotek systemu."""

from __future__ import annotations

from dataclasses import dataclass, field

Ramka = tuple[float, float, float, float]


@dataclass(frozen=True)
class Ekran:
    nr: int
    ramka: Ramka
    glowny: bool
    nazwa: str = ""
    id: int = 0
    wolne: Ramka | None = None  # bez paska menu i Docka; None: cały


@dataclass(frozen=True)
class Okno:
    pid: int
    program: str
    tytul: str
    ramka: Ramka
    ekran: int = 1  # numer z ekrany(), na którym leży środek okna
    z_przodu: bool = False  # tu trafia teraz klawiatura człowieka
    zwiniete: bool = False
    ukryte: bool = False  # cały program ukryty (Cmd+H)
    widoczne: bool = True  # jest na bieżącym pulpicie; False: inny pulpit, zwinięte albo ukryte
    id: int = 0  # numer okna w systemie; 0: nieznany, więc bez obrazu
    el: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Pozycja:
    sciezka: tuple[str, ...]
    czynna: bool = True
    zaznaczona: bool = False
    skrot: str = ""
    el: object = field(default=None, repr=False, compare=False)
