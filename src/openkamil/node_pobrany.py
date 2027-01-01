"""Node dla komputera, na którym go nie ma: pobrany dopiero wtedy, gdy program Kamila pierwszy raz go potrzebuje.

Nie dokładamy go do aplikacji, bo waży ponad 150 MB, a większość ludzi nigdy go nie użyje. Bierzemy wydanie wprost
z nodejs.org (ok. 31–35 MB) i porównujemy z sumą zapisaną tutaj, więc podmieniony plik nigdy się nie uruchomi. Zostaje
sam program i npm, bez nagłówków i dokumentacji.

Programy działają w piaskownicy, której zasad nie da się zmienić w trakcie. Dlatego katalog na Node widzą od początku
(pusty, tylko do odczytu), polecenia node, npm i npx zostawiają prośbę i czekają, a pobiera OpenKamil poza piaskownicą
(`komputer._Przebieg`). Dzięki temu działa każde wywołanie, także ze skryptu, z Pythona i w zadaniu w tle.

Nowsze linie Node mają wyższe wymagania niż OpenKamil (Mac od 13.0), więc starszy system dostaje linię, która na nim
działa. Wymagania: tabela „Platform list” w BUILDING.md danej linii (github.com/nodejs/node, gałąź v26.x, v22.x).

Nowa wersja: zmień wpis w WYDANIA (https://nodejs.org/dist/v<wersja>/SHASUMS256.txt, pliki .tar.xz). Stara usunie się sama.
"""

from __future__ import annotations

import hashlib
import logging
import lzma
import os
import platform
import re
import shutil
import subprocess  # noqa: S404 - stałe argv: node --version
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import IO

from openkamil.config import ustawienia

log = logging.getLogger(__name__)

ADRES = "https://nodejs.org/dist"


@dataclass(frozen=True)
class Wydanie:
    wersja: str
    mac_od: tuple[int, int]
    sumy: dict[str, str]


# Od najnowszego. Pierwsze, które działa na tym systemie, wygrywa.
WYDANIA = (
    Wydanie(
        "26.15.1",
        (13, 5),
        {
            "darwin-arm64": "6c0bb15defe2f5ce840456c1fbb47a9e53a5783ae6a6da0014b73bb81f0d2d20",
            "darwin-x64": "ebe87985d5839d0a8e44eadaab59b7beb8c06e5f76edd492c3f00c4859311fc9",
            "linux-arm64": "47740c479c839dec174bfffccda8207540211c4d33031759fa168472f2fa6420",
            "linux-x64": "382e7f8a496c242fcfa2063d23d7904cb5b0629a6cb059e26548f047511e41ae",
        },
    ),
    # Ostatnia linia dla Maca 13.0–13.4 (24 i 26 wymagają 13.5). Node wspiera ją do 30.04.2027.
    Wydanie(
        "22.24.0",
        (11, 0),
        {
            "darwin-arm64": "f9ae3f7a1f6b2824904a30a5c9bb0b9cd9ef0d8fbc1f1c9545adaa5bc8f071b8",
            "darwin-x64": "69056ebc84cffca68420333923a49f5add99040b42d3245d72d55f21b0f09322",
        },
    ),
)
BEZ_NODE = (
    "Zrób to bez Node: zwykłą stroną z plików HTML, CSS i JavaScript (nie trzeba jej budować) albo w Pythonie, on tu "
    "działa."
)
NAJSTARSZY = 22  # starszy Node z tego komputera nie uruchomi dzisiejszych narzędzi do stron, więc bierzemy własny
MAX_POBRANIE = 80 * 1024 * 1024
MAX_PLIKI = 400 * 1024 * 1024
MIEJSCE = 500 * 1024 * 1024  # tyle ma być wolne przed pobraniem
CZAS_S = 300
_ZOSTAJE = ("bin/node", "lib/node_modules/npm/", "LICENSE")

_blokada = threading.Lock()


class BladNode(Exception):
    """Nie da się pobrać Node. Tekst mówi, czemu i co dalej."""


def _mac() -> tuple[int, int] | None:
    """Wersja systemu Maca, np. (13, 4); None: to nie Mac albo system jej nie podaje."""
    m = re.match(r"(\d+)(?:\.(\d+))?", platform.mac_ver()[0])
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


def system() -> str:
    """Nazwa wydania Node dla tego komputera, np. darwin-arm64."""
    maszyna = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(maszyna, maszyna)
    return f"{platform.system().lower()}-{arch}"


def wydanie() -> Wydanie | None:
    """Najnowszy Node, który działa na tym komputerze; None: nie ma żadnego."""
    nazwa, mac = system(), _mac()
    return next((w for w in WYDANIA if nazwa in w.sumy and (mac is None or mac >= w.mac_od)), None)


def baza() -> Path:
    """Katalog, który widzi piaskownica; istnieje od początku, bo na Linuksie nie da się go dołożyć później."""
    k = ustawienia().katalog_danych.resolve() / "programy" / "node"
    k.mkdir(parents=True, exist_ok=True)
    return k


def katalog() -> Path:
    return baza() / f"v{(wydanie() or WYDANIA[0]).wersja}"


def program() -> Path:
    return katalog() / "bin" / "node"


def npm(nazwa: str = "npm") -> Path:
    return katalog() / "lib" / "node_modules" / "npm" / "bin" / f"{nazwa}-cli.js"


def jest() -> bool:
    return program().is_file()


@lru_cache(maxsize=8)
def _wersja(node: str, _zmieniony: int) -> int:
    try:
        w = subprocess.run(  # noqa: S603
            [node, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return 0
    m = re.match(r"v(\d+)\.", w)
    return int(m.group(1)) if m else 0


def dosc_nowy(node: Path) -> bool:
    try:
        return _wersja(str(node), node.stat().st_mtime_ns) >= NAJSTARSZY
    except OSError:
        return False


def brak_wydania() -> str:
    mac = _mac()
    czemu = f"systemu macOS {mac[0]}.{mac[1]}" if mac else "tego komputera"
    return f"Node nie ma wydania dla {czemu}, więc npm i npx tu nie zadziałają. {BEZ_NODE}"


def pobierz() -> None:
    """Pobiera i rozpakowuje Node, gdy go jeszcze nie ma. BladNode mówi, co dalej."""
    with _blokada:
        if jest():
            return
        w = wydanie()
        if w is None:
            raise BladNode(brak_wydania())
        if not getattr(ustawienia(), "komputer_internet", True):
            raise BladNode(
                "nie ma tu Node, a programy mają wyłączony internet, więc go nie pobrałem. Zrób to w "
                "Pythonie albo powiedz człowiekowi, że wystarczy zainstalować Node z nodejs.org."
            )
        k = baza()
        if (wolne := shutil.disk_usage(k).free) < MIEJSCE:
            raise BladNode(
                f"na dysku zostało {wolne // 2**20} MB, a Node potrzebuje na chwilę {MIEJSCE // 2**20} MB. Zrób to w "
                "Pythonie albo powiedz człowiekowi, że trzeba zwolnić miejsce."
            )
        for stare in k.glob(".nowy-*"):  # po przerwanym pobieraniu
            shutil.rmtree(stare, ignore_errors=True)
        tmp = Path(tempfile.mkdtemp(prefix=".nowy-", dir=k))
        start = time.monotonic()
        try:
            nazwa = f"node-v{w.wersja}-{system()}.tar.xz"
            _sciagnij(f"{ADRES}/v{w.wersja}/{nazwa}", tmp / "node.tar.xz", w.sumy[system()])
            _rozpakuj(tmp / "node.tar.xz", tmp / "gotowy")
            os.replace(tmp / "gotowy", katalog())  # pojawia się od razu cały: na to czekają polecenia w piaskownicy
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise BladNode(
                f"nie udało się pobrać Node z nodejs.org ({getattr(e, 'reason', None) or type(e).__name__}). Spróbuj "
                "jeszcze raz za chwilę; bez internetu zrób to w Pythonie."
            ) from e
        except (OSError, tarfile.TarError, lzma.LZMAError, EOFError) as e:
            raise BladNode(f"nie udało się zapisać Node na dysku ({e}). Spróbuj jeszcze raz.") from e
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        for stary in k.glob("v*"):
            if stary != katalog():
                shutil.rmtree(stary, ignore_errors=True)
        log.info("pobrany Node %s w %.0f s", w.wersja, time.monotonic() - start)


def _sciagnij(adres: str, cel: Path, suma: str) -> None:
    koniec, ile, h = time.monotonic() + CZAS_S, 0, hashlib.sha256()
    zapytanie = urllib.request.Request(adres, headers={"User-Agent": "OpenKamil"})  # noqa: S310 - stały adres https
    with urllib.request.urlopen(zapytanie, timeout=30) as r, open(cel, "wb") as f:  # noqa: S310
        while kawalek := r.read(1 << 18):
            ile += len(kawalek)
            if ile > MAX_POBRANIE:
                raise BladNode("plik z nodejs.org jest dużo większy, niż powinien, więc go nie używam.")
            if time.monotonic() > koniec:
                raise TimeoutError("internet jest za wolny")
            h.update(kawalek)
            f.write(kawalek)
    if h.hexdigest() != suma:
        raise BladNode(
            "pobrany Node ma inną sumę kontrolną niż oficjalny, więc go usunąłem i nie uruchomię. Zwykle to przerwane "
            "pobieranie albo sieć, która podmienia pliki: spróbuj jeszcze raz albo zrób to w Pythonie."
        )


def _rozpakuj(archiwum: Path, cel: Path) -> None:
    """Tylko zwykłe pliki z listy. Dowiązania (npm, npx) pomijamy, bo polecenia wskazują npm-cli.js wprost."""
    ile = 0
    with tarfile.open(archiwum, "r:xz") as t:
        for c in t:
            _, _, nazwa = c.name.partition("/")
            if not c.isfile() or not nazwa.startswith(_ZOSTAJE):
                continue
            ile += c.size
            zrodlo: IO[bytes] | None = t.extractfile(c)
            if zrodlo is None or ".." in PurePosixPath(nazwa).parts or ile > MAX_PLIKI:
                raise tarfile.TarError("nieoczekiwana zawartość")
            plik = cel / nazwa
            plik.parent.mkdir(parents=True, exist_ok=True)
            with open(plik, "wb") as f:
                shutil.copyfileobj(zrodlo, f, 1 << 20)
            plik.chmod(0o755 if c.mode & 0o111 else 0o644)
    if not (cel / "bin" / "node").is_file() or not (cel / "lib/node_modules/npm/bin/npm-cli.js").is_file():
        raise tarfile.TarError("brakuje w nim programu")


# --- prośba z piaskownicy ---------------------------------------------------------------------------------------------
PROSBA = ".prosba-node"


def polecenie(argumenty: str, tmp: Path, znacznik: str) -> str:
    """Treść polecenia node/npm/npx: gdy Node jeszcze nie ma, prosi o niego i czeka na wynik."""
    if wydanie() is None:
        return f'echo "[OpenKamil] {brak_wydania()}" >&2; exit 127'
    if jest():
        return f'exec "{program()}" {argumenty}"$@"'
    return (
        f'if [ ! -x "{program()}" ]; then\n'
        f'  : > "{tmp / PROSBA}"\n'
        '  echo "[OpenKamil] Na tym komputerze nie ma jeszcze Node: pobieram go raz, ok. 35 MB." >&2\n'
        f'  while [ ! -x "{program()}" ]; do\n'
        f'    if [ -f "{_odmowa(znacznik)}" ]; then cat "{_odmowa(znacznik)}" >&2; exit 127; fi\n'
        "    sleep 0.2\n"
        "  done\n"
        "fi\n"
        f'exec "{program()}" {argumenty}"$@"'
    )


def _odmowa(znacznik: str) -> Path:
    """Powód odmowy leży w katalogu, którego program z piaskownicy nie zmieni: tam nie podłoży nam dowiązania."""
    return baza() / f"blad-{znacznik}"


def prosi(tmp: Path) -> bool:
    return os.path.lexists(tmp / PROSBA)


def spelnij(znacznik: str) -> None:
    try:
        pobierz()
    except BladNode as e:
        _odmowa(znacznik).write_text(f"[OpenKamil] {str(e)[0].upper()}{str(e)[1:]}\n", encoding="utf-8")
    except Exception:
        log.exception("pobieranie Node")
        _odmowa(znacznik).write_text(
            "[OpenKamil] Nie udało się pobrać Node. Spróbuj jeszcze raz albo zrób to w Pythonie.\n", encoding="utf-8"
        )


def posprzataj(znacznik: str) -> None:
    _odmowa(znacznik).unlink(missing_ok=True)
