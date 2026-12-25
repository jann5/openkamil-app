"""Ścieżki plików tak, jak zapisuje je ten komputer: „/Users/…” i „~/…”, a na Windowsie też „C:\\Users\\…”,
„\\\\serwer\\dokumenty” i ukośniki w obie strony.

Kamil i osoba podają ścieżkę jako tekst, więc każde miejsce, które pyta „czy to pełna ścieżka” albo „z którego folderu”,
bierze odpowiedź stąd."""

import ntpath
import os
import re

_modul = os.path  # na Windowsie to ntpath

_DYSK = re.compile(r"[A-Za-z]:[\\/]")


def windows() -> bool:
    return _modul is ntpath


def ukosniki(tekst: str) -> str:
    """Na Windowsie „\\” znaczy to samo co „/”. Gdzie indziej to zwykły znak nazwy, więc tekst zostaje bez zmian."""
    return tekst.replace("\\", "/") if windows() else tekst


def pelna(tekst: str) -> bool:
    """Czy to miejsce na dysku, a nie sama nazwa pliku albo ścieżka w folderze Kamila."""
    return ukosniki(tekst).startswith(("/", "~/")) or (windows() and _DYSK.match(tekst) is not None)


def nazwa(sciezka: str) -> str:
    return ukosniki(sciezka).rstrip("/").rsplit("/", 1)[-1]


def folder(sciezka: str) -> str:
    """Folder pliku, z „/” między częściami; pusty, gdy to sama nazwa."""
    return ukosniki(sciezka).rstrip("/").rpartition("/")[0]


def z_folderem(sciezka: str) -> bool:
    return "/" in ukosniki(sciezka)


def prawdziwa(sciezka: str) -> str:
    """Pełna ścieżka po rozwinięciu „~” i dowiązań."""
    return _modul.realpath(_modul.expanduser(sciezka))


def caly_dysk(sciezka: str) -> bool:
    return _modul.dirname(sciezka) == sciezka


def w_folderze(sciezka: str, nad: str) -> bool:
    """Czy pełna `sciezka` leży w folderze `nad` (obie z `prawdziwa`)."""
    return sciezka.startswith(nad.rstrip(_modul.sep) + _modul.sep)
