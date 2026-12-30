"""Stanowiska: każde zlecenie, pomocnik i program w tle pracuje na własnej kopii folderu zespołu.

Folder zespołu jest wspólny i zostaje między zleceniami. Gdy programy pisały wprost w nim, dwa zlecenia naraz kasowały,
nadpisywały i zabierały sobie pliki, a plik jednej osoby mógł trafić do wyniku drugiej. Teraz program widzi kopię
(`<folder>/.stanowiska/<klucz>/`), a zmiany wracają do folderu dopiero po końcu pracy. Zasady:
- przed każdym uruchomieniem kopia dostaje to, co przybyło w folderze; pliki, które już ma, nie zmieniają się ani nie
  znikają przez to, co w folderze zrobiło inne zlecenie;
- po końcu wracają tylko pliki nowe i zmienione, a usunięte znikają tylko wtedy, gdy nikt inny ich w tym czasie nie
  zmienił;
- gdy ktoś inny zmienił ten sam plik, zostają obie wersje: druga pod nazwą z numerem. Nic nie ginie po cichu;
- zmiana samej wielkości liter albo zapisu polskich znaków to na dysku Maca i Windowsa dalej ten sam plik: dostaje nową
  nazwę, a nie „nowy plik i usunięcie starego”.

Kopia pomocnika i programu w tle powstaje z kopii zlecenia i do niej wraca, dopóki zlecenie trwa. Na macOS kopie to
klony plików (APFS), więc nie zajmują miejsca, dopóki ktoś ich nie zmieni. Spis stanu kopii leży w katalogu danych,
poza piaskownicą, więc program go nie podmieni.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import stat
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import BinaryIO

from openkamil.config import ustawienia
from openkamil.nazwy_plikow import klucz as klucz_nazwy

WINDOWS = sys.platform == "win32"
if WINDOWS:  # tam katalogu nie otwiera się po deskryptorze: te same funkcje na uchwytach
    from openkamil import katalogi_windows as os  # type: ignore[no-redef]

log = logging.getLogger(__name__)

KATALOG = ".stanowiska"
SPISY = "komputer_stanowiska"
# Na najwyższym poziomie folderu: pliki jednego zlecenia albo wspólne pakiety. Nie są kopiowane ani oddawane.
POMIJANE = (KATALOG, "do_watku", "zalaczniki", ".w_tle", ".pakiety")
PAKIETY = ".pakiety"
_W_KOPIOWANIU = ".kamil-kopia-"
_KLUCZ = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_BRAK_MIEJSCA = (errno.ENOSPC, errno.EDQUOT)
ZAPAS = 256 * 1024 * 1024  # tyle zostaje wolne po zwykłej kopii, żeby baza i reszta aplikacji miały gdzie pisać

_blokada = threading.Lock()
_blokady: dict[Path, threading.RLock] = {}
_otwarte: set[tuple[Path, str]] = set()  # stanowiska żywej pracy w tym procesie; reszta to ślad po restarcie

Stan = tuple  # ("D",) | ("F", rozmiar, mtime_ns) | ("L", cel)


class BrakMiejsca(RuntimeError):
    """Kopia folderu nie mieści się na dysku. Program nie rusza na niepełnej kopii; treść czyta model i człowiek."""


def _folder_blokada(praca: Path) -> threading.RLock:
    with _blokada:
        return _blokady.setdefault(praca, threading.RLock())


def sciezka(praca: Path, klucz: str) -> Path:
    if not _KLUCZ.match(klucz):
        raise ValueError(f"zły klucz stanowiska: {klucz!r}")
    return praca.resolve() / KATALOG / klucz


def istnieje(praca: Path, klucz: str) -> Path | None:
    k = sciezka(praca, klucz)
    return k if k.is_dir() and not k.is_symlink() and _spis(praca.resolve(), klucz).is_file() else None


# --- stan plików ------------------------------------------------------------------------------------------------------
# Kamil działa poza piaskownicą, a w kopii, w której czyta i pisze, może właśnie działać program (np. program w tle
# oddaje pliki do kopii zlecenia, w której rusza następne polecenie). Dlatego żadna operacja nie idzie po pełnej
# ścieżce: każdy katalog otwieramy od poprzedniego, bez dowiązań, i działamy na jego deskryptorze. Podmiana katalogu
# na dowiązanie w dowolnej chwili nie wyprowadzi zapisu ani odczytu poza to, do czego program sam ma dostęp.
_KATALOG_BEZ_DOWIAZAN = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
_PLIK_BEZ_DOWIAZAN = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


@contextmanager
def _w_glab(korzen: int, czesci: tuple[str, ...], zaloz: bool = False) -> Iterator[int]:
    """Deskryptor katalogu `czesci` pod `korzen`. Dowiązanie albo plik po drodze: OSError."""
    fd = os.dup(korzen)
    try:
        for nazwa in czesci:
            if zaloz:
                with suppress(FileExistsError):
                    os.mkdir(nazwa, dir_fd=fd)
            nizej = os.open(nazwa, _KATALOG_BEZ_DOWIAZAN, dir_fd=fd)
            os.close(fd)
            fd = nizej
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _korzen(praca: Path, folder: Path) -> Iterator[int]:
    """Deskryptor folderu zespołu albo kopii w nim. Samego folderu zespołu program nie podmieni."""
    fd = os.open(praca, _KATALOG_BEZ_DOWIAZAN)
    try:
        with _w_glab(fd, folder.relative_to(praca).parts) as k:
            yield k
    finally:
        os.close(fd)


def _jest(folder: int, nazwa: str) -> bool:
    try:
        os.stat(nazwa, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    except OSError as e:
        if e.errno != errno.ELOOP:  # tak `katalogi_windows` zgłasza dowiązanie
            raise
    return True


def _obce_dowiazanie(folder: int, nazwa: str) -> bool:
    """Na Windowsie dowiązań nie przenosimy, więc nie mają stanu, ale zajmują nazwę: nic ich nie nadpisze."""
    return WINDOWS and _stan(folder, nazwa) is None and _jest(folder, nazwa)


def _stan(folder: int, nazwa: str) -> Stan | None:
    try:
        s = os.stat(nazwa, dir_fd=folder, follow_symlinks=False)
    except OSError:
        return None
    if stat.S_ISDIR(s.st_mode):
        return ("D",)
    if stat.S_ISREG(s.st_mode):
        return ("F", s.st_size, s.st_mtime_ns)
    if stat.S_ISLNK(s.st_mode):
        try:
            return ("L", os.readlink(nazwa, dir_fd=folder))
        except OSError:
            return None
    return None  # gniazda i kolejki nie są plikami do przenoszenia


def _drzewo(korzen: int) -> dict[str, Stan]:
    """Wszystko w folderze (ścieżka względna -> stan), bez podążania za dowiązaniami i bez `POMIJANE`."""
    wynik: dict[str, Stan] = {}
    stos: list[tuple[str, ...]] = [()]
    while stos:
        w = stos.pop()
        try:
            with _w_glab(korzen, w) as folder, os.scandir(folder) as it:
                for e in it:
                    if (not w and e.name in POMIJANE) or e.name.startswith(_W_KOPIOWANIU):
                        continue
                    if (s := _stan(folder, e.name)) is None:
                        continue
                    wynik["/".join((*w, e.name))] = s
                    if s[0] == "D":
                        stos.append((*w, e.name))
        except OSError:
            continue
    return wynik


def _pisownia(korzen: int, rel: str) -> str | None:
    """Jak dysk zapisał tę ścieżkę. None: nic pod nią nie ma. Inna niż `rel`: dysk nie rozróżnia wielkości liter
    (Mac, Windows) albo zapisu polskich znaków (Mac), więc to ten sam plik pod nową nazwą."""
    czesci = Path(rel).parts
    try:
        with _w_glab(korzen, czesci[:-1]) as folder:
            os.stat(czesci[-1], dir_fd=folder, follow_symlinks=False)  # najczęściej pliku po prostu nie ma
        wynik: list[str] = []
        for nazwa in czesci:
            with _w_glab(korzen, tuple(wynik)) as folder:
                nr = os.stat(nazwa, dir_fd=folder, follow_symlinks=False).st_ino
                with os.scandir(folder) as it:
                    nazwy = {e.name: e.inode() for e in it}
            if nazwa not in nazwy:
                k = klucz_nazwy(nazwa)
                nazwa = next((n for n, i in nazwy.items() if i == nr and klucz_nazwy(n) == k), nazwa)
            wynik.append(nazwa)
    except OSError:
        return None
    return "/".join(wynik)


def _nowe_pisownie(z: int, moje: dict[str, Stan], do: int, wpisy: dict[str, Stan], *, oddaje: bool) -> None:
    """Pliki i foldery, którym w `z` zmieniła się sama pisownia nazwy, dostają ją też w `do` i w spisie. Bez tego
    stara nazwa wyglądałaby na usuniętą i razem z nią zniknąłby plik. Gdzie dysk rozróżnia pisownię, nic nie robi."""
    glebokosc = 0
    while brak := [r for r in wpisy if r not in moje and r.count("/") >= glebokosc]:
        for rel in sorted(r for r in brak if r.count("/") == glebokosc):  # najpierw foldery, ich pliki idą za nimi
            nowa = _pisownia(z, rel)
            if nowa is None:
                continue  # naprawdę usunięty
            swoje = [rel, *(r for r in wpisy if r.startswith(rel + "/"))] if wpisy[rel][0] == "D" else [rel]
            jest = _pisownia(do, nowa)
            if nowa not in moje or nowa in wpisy or (jest is None and oddaje):
                # Pojawił się w trakcie, ma już swój wpis albo w `do` go nie ma: bez wpisu nic nie zniknie, a plik,
                # którego tam brakuje, pójdzie jako nowy.
                for r in swoje:
                    del wpisy[r]
                continue
            if jest is not None and (stara := Path(jest).name) != Path(nowa).name:
                with suppress(OSError), _w_glab(do, Path(jest).parts[:-1]) as folder:
                    os.rename(stara, Path(nowa).name, src_dir_fd=folder, dst_dir_fd=folder)
            for r in swoje:
                wpisy[nowa + r[len(rel) :]] = wpisy.pop(r)
        glebokosc += 1


# --- spis kopii -------------------------------------------------------------------------------------------------------
def _spis(praca: Path, klucz: str) -> Path:
    return ustawienia().katalog_danych / SPISY / praca.name / f"{klucz}.json"


def _czytaj_spis(praca: Path, klucz: str) -> tuple[str | None, dict[str, Stan]]:
    try:
        d = json.loads(_spis(praca, klucz).read_text(encoding="utf-8"))
        return d.get("rodzic"), {str(r): tuple(s) for r, s in d["wpisy"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, {}  # bez spisu nic nie usuwamy, a różnice zostają jako osobne wersje


def _zapisz_spis(praca: Path, klucz: str, rodzic: str | None, wpisy: dict[str, Stan]) -> None:
    f = _spis(praca, klucz)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"rodzic": rodzic, "wpisy": wpisy}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


# --- kopiowanie -------------------------------------------------------------------------------------------------------
def _clonefileat():
    if sys.platform != "darwin":
        return None
    try:
        f = ctypes.CDLL(None, use_errno=True).clonefileat
    except (OSError, AttributeError):
        return None
    f.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    return f


_KLON = _clonefileat()


@contextmanager
def _czytaj(folder: int, nazwa: str) -> Iterator[BinaryIO]:
    with os.fdopen(os.open(nazwa, _PLIK_BEZ_DOWIAZAN, dir_fd=folder), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError(f"to nie jest zwykły plik: {nazwa}")
        yield f


def _kopiuj(z: int, nazwa: str, do: int, nowa: str) -> None:
    """Zwykła kopia (bez klonów) pliku albo dowiązania, z czasem zmiany i uprawnieniami."""
    s = os.stat(nazwa, dir_fd=z, follow_symlinks=False)
    if stat.S_ISLNK(s.st_mode):
        os.symlink(os.readlink(nazwa, dir_fd=z), nowa, dir_fd=do)
        return
    with _czytaj(z, nazwa) as zrodlo:
        s = os.fstat(zrodlo.fileno())
        fd = os.open(nowa, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=do)
        with os.fdopen(fd, "wb") as cel:
            shutil.copyfileobj(zrodlo, cel)
            cel.flush()
            os.fchmod(cel.fileno(), stat.S_IMODE(s.st_mode))
            os.utime(cel.fileno(), ns=(s.st_atime_ns, s.st_mtime_ns))


def _przepisz(z: int, nazwa: str, do: int, cel: str) -> None:
    """Plik albo dowiązanie (jako dowiązanie) z katalogu `z` w całości na miejsce `cel` w katalogu `do`."""
    tmp = f"{_W_KOPIOWANIU}{secrets.token_hex(6)}"
    try:
        if _KLON is None or _KLON(z, os.fsencode(nazwa), do, os.fsencode(tmp), 1) != 0:  # 1: CLONE_NOFOLLOW
            _kopiuj(z, nazwa, do, tmp)
        os.replace(tmp, cel, src_dir_fd=do, dst_dir_fd=do)
    finally:
        with suppress(OSError):
            os.unlink(tmp, dir_fd=do)


def _skrot(korzen: int, rel: str) -> str:
    *katalog, nazwa = rel.split("/")
    with _w_glab(korzen, tuple(katalog)) as folder, _czytaj(folder, nazwa) as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def zrobione(praca: Path, klucz: str, najwyzej: int, bajtow: int) -> dict[str, str]:
    """Pliki, które ta praca sama utworzyła albo zmieniła w swojej kopii: ścieżka -> skrót treści. Ponad limit: nic."""
    praca = praca.resolve()
    if (kopia := istnieje(praca, klucz)) is None:
        return {}
    _, wpisy = _czytaj_spis(praca, klucz)
    with _korzen(praca, kopia) as k:
        moje = {r: s for r, s in _drzewo(k).items() if s[0] == "F" and wpisy.get(r) != s and s[1] <= bajtow}
        return {r: _skrot(k, r) for r in moje} if len(moje) <= najwyzej else {}


def _wziete(praca: Path, klucz: str) -> dict[str, Stan]:
    """Pliki w kopii, których nie zmieniła ani ta praca, ani zlecenie, którego jest częścią."""
    kopia = istnieje(praca, klucz)
    if kopia is None:
        return {}
    rodzic, wpisy = _czytaj_spis(praca, klucz)
    with _korzen(praca, kopia) as k:
        wynik = {r: s for r, s in _drzewo(k).items() if wpisy.get(r) == s}
    if not rodzic or rodzic == klucz or istnieje(praca, rodzic) is None:
        return wynik
    jego = _wziete(praca, rodzic)
    return {r: s for r, s in wynik.items() if r in jego}


@contextmanager
def zastane(
    praca: Path, klucz: str | None, gora: set[str] | None
) -> Iterator[list[tuple[str, int, Callable[[], str]]]]:
    """Co program tej pracy może znaleźć w folderze, a czego sama nie zrobiła: (ścieżka, rozmiar, skrót treści), z
    folderu i ze starszej wersji w jej kopii. Rozmiar -1: dowiązanie albo pusty katalog. `gora`: tylko te nazwy z
    najwyższego poziomu."""
    praca = praca.resolve()
    kopia = istnieje(praca, klucz) if klucz else None
    with _korzen(praca, praca) as f, _korzen(praca, kopia or praca) as k:
        w_folderze = _drzewo(f)
        w_kopii = _wziete(praca, klucz) if kopia is not None and klucz else {}
        razem = [(f, r, s) for r, s in w_folderze.items()]
        razem += [(k, r, s) for r, s in w_kopii.items() if w_folderze.get(r) != s]
        z_zawartoscia = {r.rpartition("/")[0] for _, r, _ in razem}
        yield [
            (r, s[1] if s[0] == "F" else -1, partial(_skrot, korzen, r))
            for korzen, r, s in razem
            if (gora is None or klucz_nazwy(r.split("/")[0]) in {klucz_nazwy(x) for x in gora})
            and not (s[0] == "D" and r in z_zawartoscia)
        ]


def _numerowana(nazwa: str, n: int) -> str:
    p = Path(nazwa)
    return f"{p.stem} ({n}){p.suffix}"


@contextmanager
def _katalogi_do(korzen: int, czesci: tuple[str, ...]) -> Iterator[tuple[int, list[str]]]:
    """Katalog `a/b` pod `korzen`, zakładany w razie potrzeby, bez wchodzenia w dowiązania. Gdy na drodze stoi plik
    albo dowiązanie, obok powstaje katalog z numerem w nazwie. Daje deskryptor i użyte nazwy."""
    fd, uzyte = os.dup(korzen), []
    try:
        for nazwa in czesci:
            cel, n = nazwa, 2
            while _obce_dowiazanie(fd, cel) or ((s := _stan(fd, cel)) is not None and s[0] != "D"):
                cel, n = _numerowana(nazwa, n), n + 1
            with suppress(FileExistsError):
                os.mkdir(cel, dir_fd=fd)
            nizej = os.open(cel, _KATALOG_BEZ_DOWIAZAN, dir_fd=fd)
            os.close(fd)
            fd = nizej
            uzyte.append(cel)
        yield fd, uzyte
    finally:
        os.close(fd)


def _takie_same(a: int, nazwa_a: str, b: int, nazwa_b: str) -> bool:
    sa, sb = _stan(a, nazwa_a), _stan(b, nazwa_b)
    if sa is None or sb is None or sa[0] != sb[0]:
        return False
    if sa[0] == "L":
        return sa == sb
    if sa[0] != "F" or sa[1] != sb[1]:
        return False
    try:
        with _czytaj(a, nazwa_a) as x, _czytaj(b, nazwa_b) as y:
            while True:
                kawalek = x.read(1 << 20)
                if kawalek != y.read(1 << 20):
                    return False
                if not kawalek:
                    return True
    except OSError:
        return False


def _wolna(k: int, nazwa: str, z: int, nazwa_z: str) -> str | None:
    """Nazwa z numerem dla drugiej wersji. None: taka sama treść już leży pod jedną z nich."""
    n = 2
    while _jest(k, cel := _numerowana(nazwa, n)):
        if _takie_same(z, nazwa_z, k, cel):
            return None
        n += 1
    return cel


def _wolne(folder: int) -> int:
    dysk = os.fstatvfs(folder)
    return dysk.f_bavail * dysk.f_frsize


def _usun_drzewo(k: Path) -> None:
    os.usun_drzewo(k) if WINDOWS else shutil.rmtree(k, ignore_errors=True)


# --- dociągnięcie i oddanie -------------------------------------------------------------------------------------------
def _dociagnij(zrodlo: int, cel: int, wpisy: dict[str, Stan], czesc_zlecenia: bool) -> None:
    """`czesc_zlecenia`: źródłem jest kopia zlecenia, więc jej zmiany i usunięcia też przychodzą. Z folderu zespołu
    przychodzą tylko nowe pliki: to, co inne zlecenie w nim zmieniło albo usunęło, nie zmienia się w połowie pracy."""
    w_zrodle = _drzewo(zrodlo)
    if czesc_zlecenia:
        _nowe_pisownie(zrodlo, w_zrodle, cel, wpisy, oddaje=False)
    w_celu = _drzewo(cel)
    for rel, s in sorted(w_zrodle.items()):
        stary = wpisy.get(rel)
        if stary is None and (rel in w_celu or (w_celu and _pisownia(cel, rel) is not None)):
            continue  # to zlecenie założyło własny plik o tej nazwie (na dysku Maca także `Raport` obok `raport`)
        if stary is not None and (not czesc_zlecenia or stary == s or w_celu.get(rel) != stary):
            continue  # już jest, bez zmian u źródła albo zmienione lub usunięte tutaj
        czesci = Path(rel).parts
        try:
            if s[0] == "D":
                with _w_glab(cel, czesci[:-1], zaloz=True) as do:
                    if (jest := _stan(do, czesci[-1])) is None or jest[0] != "D":
                        if jest is not None:
                            os.unlink(czesci[-1], dir_fd=do)
                        os.mkdir(czesci[-1], dir_fd=do)
            else:
                with _w_glab(zrodlo, czesci[:-1]) as z, _w_glab(cel, czesci[:-1], zaloz=True) as do:
                    # Bez klonów (Linux) sprawdzamy z góry, żeby kopia nie zapchała dysku do zera.
                    if _KLON is None and s[0] == "F" and _wolne(do) < s[1] + ZAPAS:
                        raise OSError(errno.ENOSPC, "za mało miejsca na kopię pliku")
                    _przepisz(z, czesci[-1], do, czesci[-1])
            wpisy[rel] = s
        except OSError as e:
            if e.errno in _BRAK_MIEJSCA:
                raise
            log.warning("stanowisko: nie skopiowano %s", rel, exc_info=True)
    if not czesc_zlecenia:
        return
    for rel in sorted(set(wpisy) - set(w_zrodle), reverse=True):  # najpierw zawartość, potem katalog
        if w_celu.get(rel) == wpisy[rel]:
            _usun(cel, rel, wpisy[rel])
            del wpisy[rel]


def _usun(korzen: int, rel: str, s: Stan) -> None:
    """Usuwa `rel` pod `korzen`, gdy dalej leży tam to, co opisuje `s`."""
    czesci = Path(rel).parts
    try:
        with _w_glab(korzen, czesci[:-1]) as folder:
            if _stan(folder, czesci[-1]) == s:
                (os.rmdir if s[0] == "D" else os.unlink)(czesci[-1], dir_fd=folder)
    except OSError:
        pass  # w katalogu są jeszcze czyjeś pliki albo nie ma już samego katalogu


def _oddaj(z: int, do: int, wpisy: dict[str, Stan]) -> tuple[list[str], bool]:
    """Zmiany z kopii `z` do folderu `do`. Zwraca nazwy drugich wersji (ktoś inny zmienił ten sam plik) i czy udało się
    oddać wszystko."""
    moje = _drzewo(z)
    _nowe_pisownie(z, moje, do, wpisy, oddaje=True)
    obok: list[str] = []
    wszystko = True
    for rel, s in sorted(moje.items()):
        if wpisy.get(rel) == s:
            continue
        try:
            czesci = Path(rel).parts
            if s[0] == "D":
                stary = wpisy.get(rel)
                if stary is not None and stary[0] != "D":
                    _usun(do, rel, stary)  # to zlecenie zamieniło plik na katalog
                with _katalogi_do(do, czesci):
                    continue
            with _w_glab(z, czesci[:-1]) as skad, _katalogi_do(do, czesci[:-1]) as (k, uzyte):
                nazwa = czesci[-1]
                jest = _stan(k, nazwa)
                if (jest is not None and jest != wpisy.get(rel)) or _obce_dowiazanie(k, nazwa):
                    if _takie_same(skad, czesci[-1], k, nazwa) or (nazwa := _wolna(k, nazwa, skad, nazwa)) is None:
                        continue
                    obok.append("/".join((*uzyte, nazwa)))
                _przepisz(skad, czesci[-1], k, nazwa)
        except OSError:
            log.exception("stanowisko: nie oddano %s", rel)
            wszystko = False  # reszta plików idzie dalej, a kopia zostaje na następną próbę
    if usuniete := set(wpisy) - set(moje):
        w_celu = _drzewo(do)
        for rel in sorted(usuniete, reverse=True):
            if w_celu.get(rel) == wpisy[rel]:  # ta sama pisownia: pliku, któremu ktoś zmienił nazwę, nie kasujemy
                _usun(do, rel, wpisy[rel])
    return obok, wszystko


def _brak_miejsca(praca: Path, zrodlo: Path) -> BrakMiejsca:
    rozmiar = 0
    with suppress(OSError), _korzen(praca, zrodlo) as skad:
        rozmiar = sum(s[1] for s in _drzewo(skad).values() if s[0] == "F")
    ile = f"{rozmiar / 1024**3:.1f} GB".replace(".", ",") if rozmiar >= 1024**3 else f"{rozmiar // 1024**2 + 1} MB"
    return BrakMiejsca(
        f"na dysku komputera brakuje miejsca na roboczą kopię folderu (folder zajmuje ok. {ile}), więc program nie "
        "ruszył i pliki zostały bez zmian. Powiedz to człowiekowi: trzeba zwolnić miejsce na dysku, potem spróbować "
        "jeszcze raz"
    )


# --- cykl życia -------------------------------------------------------------------------------------------------------
def otworz(praca: Path, klucz: str, rodzic: str | None = None) -> Path:
    """Kopia folderu dla tej pracy, z tym, co przybyło od ostatniego razu. `rodzic`: klucz zlecenia, którego częścią
    jest ta praca (pomocnik, program w tle): kopia powstaje z jego kopii i do niej wraca."""
    praca = praca.resolve()
    cel = sciezka(praca, klucz)
    with _folder_blokada(praca):
        _oddaj_porzucone(praca)
        _otwarte.add((praca, klucz))
        k = praca / KATALOG
        for p in (k, cel):
            if p.is_symlink() or (p.exists() and not p.is_dir()):
                p.unlink()
        nowa, wpisy, zrodlo = not cel.is_dir(), {}, praca
        try:
            if nowa:
                cel.mkdir(parents=True)
            else:
                rodzic_stary, wpisy = _czytaj_spis(praca, klucz)
                rodzic = rodzic or rodzic_stary
            zrodlo = otworz(praca, rodzic) if rodzic and rodzic != klucz else praca
            with _korzen(praca, zrodlo) as skad, _korzen(praca, cel) as do:
                try:
                    _dociagnij(skad, do, wpisy, czesc_zlecenia=zrodlo != praca)
                    with suppress(FileExistsError):  # pakiety są wspólne; dowiązanie dla poleceń ze ścieżką względną
                        os.symlink(os.path.join("..", "..", PAKIETY), PAKIETY, dir_fd=do)
                finally:
                    _zapisz_spis(praca, klucz, rodzic, wpisy)  # także po przerwaniu: to, co doszło, ma wpis
        except OSError as e:
            if e.errno not in _BRAK_MIEJSCA:
                raise
            if nowa:
                _otwarte.discard((praca, klucz))
                _usun_drzewo(cel)
                with suppress(OSError):
                    _spis(praca, klucz).unlink()
            raise _brak_miejsca(praca, zrodlo) from e
    return cel


def zamknij(praca: Path, klucz: str) -> list[str]:
    """Koniec pracy: zmiany wracają do kopii zlecenia, którego to część (gdy jeszcze trwa), albo do folderu, a kopia
    znika. Zwraca nazwy drugich wersji. Gdy któregoś pliku nie da się oddać, kopia zostaje na następny raz."""
    praca = praca.resolve()
    cel = sciezka(praca, klucz)
    with _folder_blokada(praca):
        _otwarte.discard((praca, klucz))
        if not cel.is_dir() or cel.is_symlink() or cel.resolve() != cel:
            _spis(praca, klucz).unlink(missing_ok=True)
            return []
        rodzic, wpisy = _czytaj_spis(praca, klucz)
        do = (istnieje(praca, rodzic) if rodzic and rodzic != klucz else None) or praca
        obok, wszystko = [], False
        try:
            with _korzen(praca, cel) as skad, _korzen(praca, do) as folder:
                obok, wszystko = _oddaj(skad, folder, wpisy)
        except OSError:
            log.exception("stanowisko: nie oddano kopii %s", klucz)
        if wszystko:
            _usun_drzewo(cel)
            _spis(praca, klucz).unlink(missing_ok=True)
    return obok


def oddaj_porzucone(praca: Path) -> tuple[list[str], dict[Path, Path]]:
    """Wołane, zanim Kamil sięgnie do folderu (program robi to sam, w `otworz`). Zwraca drugie wersje, które przy tym
    powstały, i to, czego nie dało się oddać: miejsce w folderze -> nowsza wersja w kopii. Nie rzuca: narzędzie ma
    działać dalej."""
    praca = praca.resolve()
    obok, zalegle = [], {}
    with _folder_blokada(praca):
        try:
            obok = _oddaj_porzucone(praca)
            zalegle = _zalegle(praca)
        except OSError:
            log.exception("stanowisko: nie oddano porzuconych kopii w %s", praca.name)
    return obok, zalegle


def _porzucone(praca: Path) -> list[str]:
    k = praca / KATALOG
    if not k.is_dir() or k.is_symlink():
        return []
    return sorted(d.name for d in k.iterdir() if _KLUCZ.match(d.name) and (praca, d.name) not in _otwarte)


def _oddaj_porzucone(praca: Path) -> list[str]:
    """Kopie po pracy przerwanej restartem: ich pliki wracają do folderu, więc wznowione zlecenie je widzi."""
    obok: list[str] = []
    for nazwa in _porzucone(praca):
        try:
            if _spis(praca, nazwa).is_file():
                obok += zamknij(praca, nazwa)
            else:  # przerwane zakładanie albo nieudane sprzątanie: program tu nie ruszył albo pliki już wróciły
                _usun_drzewo(praca / KATALOG / nazwa)
        except OSError:
            log.exception("stanowisko: nie oddano kopii %s", nazwa)
    return obok


def _zalegle(praca: Path) -> dict[Path, Path]:
    """Nowsze pliki, które zostały w porzuconych kopiach, bo nie dało się ich oddać (np. brak miejsca)."""
    wynik: dict[Path, Path] = {}
    for nazwa in _porzucone(praca):
        if (kopia := istnieje(praca, nazwa)) is None:
            continue
        _, wpisy = _czytaj_spis(praca, nazwa)
        try:
            with _korzen(praca, praca) as folder, _korzen(praca, kopia) as z:
                for rel, s in _drzewo(z).items():
                    if s[0] == "F" and wpisy.get(rel) != s and not _oddany(z, folder, Path(rel).parts):
                        wynik[praca / rel] = kopia / rel
        except OSError:
            log.warning("stanowisko: nie sprawdzono kopii %s", nazwa, exc_info=True)
    return wynik


def _oddany(z: int, do: int, czesci: tuple[str, ...]) -> bool:
    """Czy treść pliku z kopii leży już w folderze, pod swoją nazwą albo jako druga wersja."""
    try:
        with _w_glab(z, czesci[:-1]) as skad, _w_glab(do, czesci[:-1]) as k:
            cel, n = czesci[-1], 2
            while _jest(k, cel):
                if _takie_same(skad, czesci[-1], k, cel):
                    return True
                cel, n = _numerowana(czesci[-1], n), n + 1
    except OSError:
        pass
    return False
