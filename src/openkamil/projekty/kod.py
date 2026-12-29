"""Czytanie, szukanie i zmiana fragmentów plików tekstowych w folderze komputera Kamila.

Zmiana podaje fragment, który ma zniknąć, i to, co ma stanąć w jego miejscu. Fragment musi pasować dokładnie raz (albo
wywołujący prosi o wszystkie miejsca), więc zmiana nie trafi przypadkiem gdzie indziej. Wszystkie zmiany pliku zapisują
się razem albo żadna. Gdy fragment nie pasuje, błąd pokazuje najbliższe miejsce tak, jak naprawdę wygląda w pliku.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from openkamil.pamiec import BladPamieci
from openkamil.projekty import pliki

MAX_PLIK = 2 * 1024 * 1024
MAX_SZUKANY = 1024 * 1024  # większe pliki to zwykle wynik budowania albo dane
MAX_ZMIAN = 100
MAX_TRAFIEN = 80
MAX_LINIA = 300
MAX_LINII = 400
MAX_PLIKOW = 200
# Pobrane i zbudowane: nikt tego nie pisał, a zasłoniłoby właściwe miejsca.
POMIJANE = frozenset(
    {
        "node_modules",
        "__pycache__",
        ".git",
        ".venv",
        "venv",
        "dist",
        "build",
        ".next",
        ".cache",
        "site-packages",
    }
)


@dataclass(frozen=True)
class Zmieniony:
    nowy: bool  # pliku przedtem nie było
    miejsca: tuple[int, ...]  # numery linii w nowej wersji, gdzie coś się zmieniło
    linii: int
    bez_zmian: bool = False


def _tekst(dane: bytes, plik: str) -> str:
    if b"\0" in dane[:8192]:
        raise BladPamieci(
            f"„{plik}” to nie jest plik tekstowy. Obrazy i dokumenty zmieniasz kod_uruchom albo plik_zmien"
        )
    try:
        return dane.decode("utf-8")
    except UnicodeDecodeError:
        raise BladPamieci(
            f"„{plik}” ma inne kodowanie niż UTF-8. Zamień je najpierw w kod_uruchom (odczyt np. z encoding='cp1250', "
            "zapis z encoding='utf-8') i spróbuj jeszcze raz"
        ) from None


def przeczytaj(korzen: Path, plik: str) -> str:
    try:
        return _tekst(pliki.czytaj(korzen, plik, MAX_PLIK), plik)
    except FileNotFoundError:
        raise BladPamieci(f"nie ma pliku „{plik}”.{_podobne(korzen, plik)}") from None
    except pliki.ZlaSciezka as e:
        raise BladPamieci(f"{e}. Podaj ścieżkę od folderu zespołu, np. projekty/sklep/index.html") from e
    except IsADirectoryError:
        raise BladPamieci(f"„{plik}” to folder: jego pliki pokaże kod_szukaj z folder=„{plik}”") from None
    except (OSError, ValueError) as e:
        raise BladPamieci(f"„{plik}” nie daje się przeczytać: {e}") from e


def _podobne(korzen: Path, plik: str) -> str:
    nazwa = plik.replace("\\", "/").rsplit("/", 1)[-1].lower()
    trafne = [x for x, _ in pliki.przejdz(korzen, pomijaj=POMIJANE) if x.lower().rsplit("/", 1)[-1] == nazwa][:5]
    if trafne:
        return " Pliki o tej nazwie: " + ", ".join(trafne)
    return " Jakie są, pokaże kod_szukaj z folder; nowy plik zapisujesz, podając całą treść w „tresc”"


# --- zmiana fragmentów ------------------------------------------------------------------------------------------------
def _linia(tekst: str, gdzie: int) -> int:
    return tekst.count("\n", 0, gdzie) + 1


def _miejsca(tekst: str, stare: str) -> list[int]:
    wynik, od = [], 0
    while (i := tekst.find(stare, od)) >= 0:
        wynik.append(i)
        od = i + len(stare)
    return wynik


def _bez_odstepow(linia: str) -> str:
    return " ".join(linia.split())


def _najblizsze(tekst: str, stare: str) -> str:
    """Fragment pliku najbardziej podobny do szukanego, z numerami linii; "" gdy nic nie jest podobne."""
    linie, szukane = tekst.split("\n"), stare.strip("\n").split("\n")
    niepuste = [(i, _bez_odstepow(x)) for i, x in enumerate(szukane) if x.strip()]
    if not niepuste or len(linie) > 20_000:
        return ""
    i0, wzor = max(niepuste, key=lambda x: len(x[1]))
    blisko = difflib.get_close_matches(wzor, {_bez_odstepow(x) for x in linie if x.strip()}, n=1, cutoff=0.6)
    if not blisko:
        return ""
    gdzie = next(i for i, x in enumerate(linie) if _bez_odstepow(x) == blisko[0])
    od = max(0, gdzie - i0 - 1)
    return numerowane(linie[od : od + len(szukane) + 2], od + 1)


def numerowane(linie: list[str], od: int) -> str:
    return "\n".join(f"{n}: {x[:MAX_LINIA]}{'…' if len(x) > MAX_LINIA else ''}" for n, x in enumerate(linie, od))


def _podmien(tekst: str, z: dict[str, Any], nr: int, plik: str) -> tuple[str, list[int]]:
    """Nowy tekst i miejsca (pozycje w nowym tekście), w których coś się zmieniło."""
    stare, nowe = (str(z.get(k) if z.get(k) is not None else "").replace("\r\n", "\n") for k in ("stare", "nowe"))
    ktora = f"zmiana {nr}: "
    if not stare:
        raise BladPamieci(
            f"{ktora}„stare” jest puste. Podaj fragment, który już jest w pliku; żeby coś dopisać, weź sąsiednią linię "
            "i powtórz ją w „nowe” razem z nową treścią. Niczego nie zapisałem"
        )
    if stare == nowe:
        raise BladPamieci(f"{ktora}„stare” i „nowe” są takie same. Niczego nie zapisałem")
    gdzie = _miejsca(tekst, stare)
    if not gdzie:
        blisko = _najblizsze(tekst, stare)
        jak = (
            f"Najbardziej podobne miejsce wygląda tak (numery linii nie są częścią pliku):\n{blisko}\nPrzepisz je dokładnie"
            if blisko
            else f"Przeczytaj plik: kod_szukaj z plik=„{plik}”"
        )
        raise BladPamieci(f"{ktora}tego fragmentu nie ma w „{plik}”. Niczego nie zapisałem. {jak}")
    if len(gdzie) > 1 and not z.get("wszystkie"):
        linie = ", ".join(str(_linia(tekst, i)) for i in gdzie[:10])
        raise BladPamieci(
            f"{ktora}ten fragment jest w „{plik}” {len(gdzie)} razy (linie {linie}). Niczego nie zapisałem. Dodaj do "
            "„stare” sąsiednie linie, żeby pasował raz, albo ustaw wszystkie=true"
        )
    nowy = tekst.replace(stare, nowe)
    roznica = len(nowe) - len(stare)
    return nowy, [i + n * roznica for n, i in enumerate(gdzie)]


def zmien(korzen: Path, plik: str, zmiany: list[dict[str, Any]]) -> Zmieniony:
    if len(zmiany) > MAX_ZMIAN:
        raise BladPamieci(f"naraz do {MAX_ZMIAN} zmian w pliku; podziel je na dwa wywołania")
    stary = przeczytaj(korzen, plik)
    # Końce linii z Windowsa zostają takie, jakie były, a fragmenty podaje się zwykłe.
    crlf = "\r\n" in stary
    tekst = stary.replace("\r\n", "\n") if crlf else stary
    linie: list[int] = []
    for nr, z in enumerate(zmiany, 1):
        przed = tekst
        tekst, gdzie = _podmien(tekst, z if isinstance(z, dict) else {}, nr, plik)
        przesuniecie = tekst.count("\n") - przed.count("\n")
        nowe_linie = [_linia(tekst, i) for i in gdzie]
        linie = [x + przesuniecie if x > min(nowe_linie) else x for x in linie] + nowe_linie
    _zapisz(korzen, plik, tekst.replace("\n", "\r\n") if crlf else tekst)
    return Zmieniony(False, tuple(sorted(set(linie))), tekst.count("\n") + 1)


def zapisz(korzen: Path, plik: str, tresc: str) -> Zmieniony:
    nowy = _zapisz(korzen, plik, tresc)
    return Zmieniony(nowy, (), tresc.count("\n") + 1)


def _zapisz(korzen: Path, plik: str, tekst: str) -> bool:
    dane = tekst.encode("utf-8", "surrogatepass")
    if len(dane) > MAX_PLIK:
        raise BladPamieci(f"plik miałby ponad {MAX_PLIK // 2**20} MB. Podziel go albo zapisz programem w kod_uruchom")
    try:
        return pliki.zapisz(korzen, plik, dane)
    except pliki.ZlaSciezka as e:
        raise BladPamieci(f"{e}. Podaj ścieżkę od folderu zespołu, np. projekty/sklep/index.html") from e
    except (IsADirectoryError, NotADirectoryError):
        raise BladPamieci(
            f"„{plik}”: w tym miejscu jest folder albo plik o tej samej nazwie. Podaj inną ścieżkę"
        ) from None
    except OSError as e:
        raise BladPamieci(f"nie udało się zapisać „{plik}”: {e.strerror or e}") from e


# --- czytanie i szukanie ----------------------------------------------------------------------------------------------
def fragment(korzen: Path, plik: str, od: int = 1, do: int | None = None) -> str:
    """Linie pliku z numerami; dłuższy plik po kawałku, z podpowiedzią, jak czytać dalej."""
    linie = przeczytaj(korzen, plik).replace("\r\n", "\n").split("\n")
    if linie and linie[-1] == "":
        linie.pop()
    od = max(1, od)
    koniec = min(len(linie), do or len(linie), od + MAX_LINII - 1)
    if od > len(linie):
        return f"„{plik}” ma {len(linie)} linii, więc od linii {od} nic już nie ma."
    dalej = (
        f"\nDalej: od_linii={koniec + 1} (plik ma {len(linie)} linii)."
        if koniec < min(len(linie), do or len(linie))
        else ""
    )
    return f"{plik}, linie {od}-{koniec} z {len(linie)}:\n{numerowane(linie[od - 1 : koniec], od)}{dalej}"


def _pasuje(sciezka: str, wzor: str) -> bool:
    wzory = [w.strip() for w in wzor.split(",") if w.strip()]
    nazwa = sciezka.rsplit("/", 1)[-1]
    return not wzory or any(fnmatch(nazwa, w) or fnmatch(sciezka, w) for w in wzory)


def lista(korzen: Path, folder: str = "", wzor: str = "") -> tuple[list[tuple[str, int]], bool]:
    """(ścieżka od korzenia, rozmiar); True: jest ich więcej."""
    przed = "/".join(pliki.czesci(folder))
    wynik = []
    for x, st in pliki.przejdz(korzen, folder, pomijaj=POMIJANE):
        if _pasuje(x, wzor):
            if len(wynik) == MAX_PLIKOW:
                return wynik, True
            wynik.append((f"{przed}/{x}" if przed else x, st.st_size))
    return wynik, False


@dataclass(frozen=True)
class Trafienia:
    linie: list[tuple[str, int, str]]  # plik, numer linii, treść
    razem: int
    plikow: int
    pominiete: tuple[str, ...]  # za duże na szukanie


def szukaj(korzen: Path, tekst: str, folder: str = "", wzor: str = "") -> Trafienia:
    """Bez różnicy między małymi i wielkimi literami; „a|b” szuka jednego albo drugiego."""
    czesci = [c.strip() for c in tekst.split("|") if c.strip()] or [tekst]
    wyrazenie = re.compile("|".join(re.escape(c) for c in czesci), re.I)
    przed = "/".join(pliki.czesci(folder))
    linie: list[tuple[str, int, str]] = []
    razem, w_plikach, pominiete = 0, 0, []
    for x, st in pliki.przejdz(korzen, folder, pomijaj=POMIJANE):
        if not _pasuje(x, wzor):
            continue
        pelna = f"{przed}/{x}" if przed else x
        if st.st_size > MAX_SZUKANY:
            pominiete.append(pelna)
            continue
        try:
            dane = pliki.czytaj(korzen, pelna, MAX_SZUKANY)
        except (OSError, ValueError):
            continue
        if b"\0" in dane[:8192]:
            continue
        trafione = [
            (n, linia)
            for n, linia in enumerate(dane.decode("utf-8", "replace").splitlines(), 1)
            if wyrazenie.search(linia)
        ]
        w_plikach += bool(trafione)
        razem += len(trafione)
        for n, linia in trafione[: MAX_TRAFIEN - len(linie)]:
            m = wyrazenie.search(linia)
            od = max(0, m.start() - 80) if m and len(linia) > MAX_LINIA else 0
            linie.append((pelna, n, ("…" if od else "") + linia[od : od + MAX_LINIA].strip()))
    return Trafienia(linie, razem, w_plikach, tuple(pominiete[:10]))
