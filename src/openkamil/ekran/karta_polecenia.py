"""Karta dla kroku na Macu właściciela, napisana dla kogoś, kto nie wie, czym jest polecenie.

Karta pyta o skutek („Usunąć na stałe 40 plików z folderu Faktury?”), nigdy o samo uruchomienie. Pytanie, liczby i nazwy
liczy program z polecenia i z dysku; model dopisuje tylko, po co to robi. Samego polecenia na karcie nie ma: zostaje
przy zapisanym działaniu w dzienniku.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from openkamil.ekran import skutek_polecenia
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, z_przekladem
from openkamil.szkice import Podglad
from openkamil.zgody import R_USUWANIE

WINDOWS = sys.platform == "win32"
LICZ_S = 3.0  # macOS potrafi wstrzymać czytanie folderu, dopóki ktoś nie odpowie w swoim oknie
LICZ_MAX = 10_000
NAZWY_NA_KARCIE = 5
_DOMOWE = {
    "desktop": ("Biurko", "Desktop"),
    "documents": ("Dokumenty", "Documents"),
    "downloads": ("Pobrane", "Downloads"),
    "pictures": ("Obrazy", "Pictures"),
    "movies": ("Filmy", "Movies"),
    "music": ("Muzyka", "Music"),
    "library": ("Biblioteka", "Library"),
}
_DOMOWE_WINDOWS = _DOMOWE | {"desktop": ("Pulpit", "Desktop"), "videos": ("Wideo", "Videos")}
# Zdanie „po co” pisze model. Gdy wpada w żargon, karta obywa się bez niego.
_ZARGON = re.compile(
    r"[`$|~]|--?\w+=|(?:^|\s)-{1,2}[a-z]|\w/\w+/|(?:^|\s)/\w|\b(?:skrypt\w*|script\w*|terminal\w*|polecen\w*|command\w*|"
    r"port|portu|porcie|ports?|bash|zsh|shell|sudo|python\w*|curl|wget|osascript|applescript\w*|rm|cli|localhost|root\w*|"
    r"defaults|plist|pip|npm|json|api|piaskownic\w*|sandbox\w*)\b",
    re.I,
)


def zargon(tekst: str) -> bool:
    return bool(_ZARGON.search(tekst or ""))


def _plikow(n: int) -> Dwujezyczny:
    pl = "plik" if n == 1 else "pliki" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "plików"
    return z_przekladem(f"{n} {pl}", f"{n} file" if n == 1 else f"{n} files")


def _nazwa_folderu(p: Path) -> str:
    if p.parent == Path.home() and (domowy := (_DOMOWE_WINDOWS if WINDOWS else _DOMOWE).get(p.name.casefold())):
        return z_przekladem(*domowy)
    return dwa("domowego") if p == Path.home() else p.name or str(p)


def _rozwin(sciezka: str, folder: Path | None) -> list[Path] | None:
    """Rzeczy, które kryją się pod tym, co stoi w poleceniu; None, gdy z samego tekstu tego nie wiadomo."""
    if re.search(r"[$`{]", sciezka):
        return None
    p = Path(os.path.expanduser(sciezka))
    if not p.is_absolute():
        if folder is None:
            return None
        p = folder / p
    if re.search(r"[*?\[]", str(p)):
        return [Path(x) for x in glob.glob(str(p))]
    return [p] if p.exists() or p.is_symlink() else []


def _pliki(rzeczy: Iterable[Path]) -> list[Path]:
    wynik: list[Path] = []
    for r in rzeczy:
        if r.is_symlink() or not r.is_dir():
            wynik.append(r)
        else:
            for gdzie, _, nazwy in os.walk(r):
                wynik += [Path(gdzie) / n for n in nazwy if n != ".DS_Store"]
                if len(wynik) > LICZ_MAX:
                    return wynik
        if len(wynik) > LICZ_MAX:
            return wynik
    return wynik


def _znalezione(find: list[str], folder: Path | None) -> list[Path] | None:
    """To, co skasowałoby `find … -delete`: ten sam `find` bez kasowania. Tylko proste polecenie, które niczego innego
    nie uruchamia ani nie zapisuje."""
    if find[-1] != "-delete" or folder is None or any(re.match(r"-(?:exec|ok|fprint|fls)", x) for x in find):
        return None
    if any(re.search(r"[$`]", x) for x in find):
        return None
    argumenty = [os.path.expanduser(x) for x in find[1:-1]]
    w = subprocess.run(  # noqa: S603 - sam odczyt listy plików
        ["/usr/bin/find", *argumenty, "-print0"], cwd=folder, capture_output=True, timeout=LICZ_S, check=False
    )
    return [Path(folder / os.fsdecode(x)) for x in w.stdout.split(b"\0") if x]


def _na_czas(co):  # noqa: ANN001, ANN202
    """Wynik `co()` albo None, gdy trwa za długo: karta bez liczby jest lepsza niż Kamil, który stoi."""
    wynik: list = []

    def licz() -> None:
        try:
            wynik.append(co())
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    t = threading.Thread(target=licz, name="karta-polecenia", daemon=True)
    t.start()
    t.join(LICZ_S)
    return wynik[0] if wynik else None


def _wspolny_folder(rzeczy: list[Path]) -> Path | None:
    rodzice = {r.parent for r in rzeczy}
    return rodzice.pop() if len(rodzice) == 1 else None


def _ostatnia_nazwa(sciezka: str) -> str:
    """Nazwa pliku albo folderu z polecenia, bez drogi do niego; pusta, gdy to sam znak zamiast nazwy."""
    nazwa = sciezka.replace("\\", "/").rstrip("/").rpartition("/")[2]
    return "" if re.search(r"[$`%{]", nazwa) or not re.search(r"\w", nazwa) else nazwa


def _usuwanie(kasowane: list[skutek_polecenia.Kasowane]) -> tuple[Dwujezyczny, list[str]]:
    """Pytanie o skasowanie i linie pod nim: ile plików, skąd i jak się nazywają."""
    rzeczy: list[Path] = []
    pliki: list[Path] | None = []
    for k in kasowane:
        if k.czesc:  # „lista | usuń”: znika tylko to, co lista wybierze, więc całego folderu nie liczymy
            rzeczy += _na_czas(lambda k=k: _rozwin(k.sciezki[0], k.folder)) or []
            pliki = None
            continue
        if k.find:
            znalezione = _na_czas(lambda k=k: _znalezione(list(k.find), k.folder))
            nowe = None if znalezione is None else [x for x in znalezione if not x.is_dir() or x.is_symlink()]
            rzeczy += _rozwin(k.sciezki[0], k.folder) or [] if k.sciezki else []
            pliki = None if pliki is None or nowe is None else pliki + nowe
            continue
        for s in k.sciezki:
            r = _na_czas(lambda s=s, k=k: _rozwin(s, k.folder))
            rzeczy += r or []
            nowe = (
                None if not r else _na_czas(lambda r=r: _pliki(r))
            )  # nie widać tego teraz: „0 plików” byłoby nieprawdą
            pliki = None if pliki is None or nowe is None else pliki + nowe
    if not rzeczy and not pliki and not any(k.find for k in kasowane):
        # Niczego pod tą nazwą nie widać: plik powstanie dopiero w trakcie albo nazwa zależy od programu. „0 plików”
        # wyglądałoby jak brak strat, więc karta mówi, czego nie wie, i podaje nazwy z polecenia.
        pliki = None
    z_find = any(k.find or k.czesc for k in kasowane)
    folder = (rzeczy[0] if len(rzeczy) == 1 else None) if z_find else _wspolny_folder(rzeczy)
    jeden = rzeczy[0] if len(rzeczy) == 1 and not z_find else None
    linie: list[str] = []
    if pliki is None:
        pytanie = (
            dwa("Usunąć na stałe pliki z folderu {}?", _nazwa_folderu(folder))
            if folder
            else dwa("Usunąć pliki na stałe?")
        )
        linie.append(dwa("Nie udało się policzyć, ile ich będzie."))
        nazwane = [
            n for k in kasowane for s in k.sciezki if (n := _ostatnia_nazwa(s)) and (not folder or n != folder.name)
        ]
        if nazwane := list(dict.fromkeys(nazwane)):
            linie.append(dwa("Chodzi o: {}.", ", ".join(nazwane[:NAZWY_NA_KARCIE])))
    elif jeden is not None and jeden.is_dir() and not jeden.is_symlink():
        ile = dwa("ponad {}", _plikow(LICZ_MAX)) if len(pliki) > LICZ_MAX else _plikow(len(pliki))
        pytanie = dwa("Usunąć na stałe folder {} ({})?", _nazwa_folderu(jeden), ile)
    elif jeden is not None:
        pytanie = dwa("Usunąć na stałe plik {}?", jeden.name)
    else:
        ile = dwa("ponad {}", _plikow(LICZ_MAX)) if len(pliki) > LICZ_MAX else _plikow(len(pliki))
        if folder:
            pytanie = dwa("Usunąć na stałe {} z folderu {}?", ile, _nazwa_folderu(folder))
        else:
            pytanie = dwa("Usunąć na stałe {}?", ile)
    if jeden is None or jeden.is_dir():
        nazwy = [x.name for x in (pliki or [])[:NAZWY_NA_KARCIE]]
        if nazwy:
            wzor = "Między innymi: {}." if len(pliki or []) > len(nazwy) else "To: {}."
            linie.append(dwa(wzor, ", ".join(nazwy)))
    linie.append(dwa("Tych plików nie będzie w Koszu, więc nie da się ich odzyskać."))
    return pytanie, linie


def podglad(polecenie: str, co: str, od: datetime | None = None) -> Podglad:
    """Karta: pytanie o najważniejszy skutek, a pod nim szczegóły, pozostałe skutki i „po co”."""
    return z_oceny(skutek_polecenia.przejrzyj(polecenie, od), co)


def z_oceny(
    z: skutek_polecenia._Zbior, co: str, zmiana: str = "Zmiana na Twoim Macu", zrobic: str = "Zrobić to na Twoim Macu?"
) -> Podglad:
    """Karta z gotowej oceny polecenia; `zmiana` i `zrobic` to zdania z nazwą tego komputera."""
    co = " ".join((co or "").split()).strip()
    if not z.kroki:  # nic ryzykownego: tytuł trafia do dziennika, a na kartę tylko, gdy właściciel kazał pytać
        return Podglad((co[:1].upper() + co[1:90]) or dwa(zmiana), co)
    pytania: list[str] = []
    linie: list[str] = []
    if z.kasowane:
        pytanie, linie = _usuwanie(z.kasowane)
        pytania.append(pytanie)
    reszta = [k for k in z.kroki if not (z.kasowane and k.ryzyko == R_USUWANIE and k.pytanie is None)]
    if not pytania:
        glowny = reszta.pop(0)
        pytania.append(glowny.pytanie or dwa(zrobic))
        if glowny.uwaga:
            linie.append(glowny.uwaga)
    if reszta:
        linie.append(dwa("Przy okazji też: {}.", polacz(*(k.co for k in reszta[:5]), sep="; ")))
    if co and not zargon(co):
        linie.append(dwa("Po co: {}", co[:300]))
    return Podglad(pytania[0], polacz(*linie, sep="\n"))
