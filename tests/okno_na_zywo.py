"""Wspólne dla prób na żywo: okno aplikacji (sam desktop/przegladarka.js w Electronie) i sprzątanie po oknach."""

import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from openkamil import windows

DESKTOP = Path(__file__).resolve().parents[1] / "desktop"
KONIEC = Path(__file__).with_name("electron_koniec.js")
NA_WINDOWS = sys.platform == "win32"


def electron() -> Path | None:
    if os.environ.get("OPENKAMIL_ELECTRON"):
        return Path(os.environ["OPENKAMIL_ELECTRON"])
    dist = DESKTOP / "node_modules" / "electron" / "dist"
    for p in (dist / "Electron.app" / "Contents" / "MacOS" / "Electron", dist / "electron.exe", dist / "electron"):
        if p.is_file():
            return p
    return None


def brak_okna(powod: str) -> None:
    """Bez przeglądarki próba jest pomijana, ale nie w zadaniu, które ma ją zrobić: tam brak okna to błąd."""
    if os.environ.get("OPENKAMIL_WYMAGAJ_OKNA") == "1":
        pytest.fail(powod)
    pytest.skip(powod)


def pierwsza_linia(proces: subprocess.Popen, czas_s: float) -> str | None:
    """Pierwsza niepusta linia z programu, "" gdy się skończył, albo None po czasie. Electron na Windowsie zaczyna od
    pustej linii. Wątek zamiast select(), które na Windowsie zna tylko gniazda."""
    kolejka: queue.Queue[str] = queue.Queue()
    threading.Thread(target=lambda: kolejka.put(next(filter(str.strip, proces.stdout), "")), daemon=True).start()
    try:
        return kolejka.get(timeout=czas_s)
    except queue.Empty:
        return None


@contextlib.contextmanager
def okno_aplikacji(program: Path, dane: Path, flagi=()):
    """Jedno uruchomienie okna na tych danych: daje most (adres i klucz), a na koniec zamyka okno tak jak aplikacja."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ELECTRON_", "OPENKAMIL_PRZEGLADARKA"))}
    znak = dane.with_name(f"{dane.name}-koniec")
    znak.unlink(missing_ok=True)
    przed = []
    if NA_WINDOWS:
        env["OPENKAMIL_TEST_KONIEC"] = str(znak)
        przed = ["-r", str(KONIEC)]
    proces = subprocess.Popen(  # noqa: S603 - Electron z testu i nasz skrypt
        [str(program), *przed, str(DESKTOP / "przegladarka.js"), "--przegladarka-sam", f"--dane={dane}", *flagi],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        text=True,
        encoding="utf-8",
    )
    try:
        linia = pierwsza_linia(proces, 60)
        assert linia is not None, "Electron nie podał mostu w 60 s"
        assert linia, "Electron skończył się bez mostu"
        yield json.loads(linia)
    finally:
        if NA_WINDOWS:
            znak.touch()
        else:
            proces.terminate()
        try:
            proces.wait(15)
        except subprocess.TimeoutExpired:
            proces.kill()
            proces.wait(5)
        znak.unlink(missing_ok=True)


def pliki_jak_w_programie(monkeypatch) -> None:
    """Na Windowsie program od startu czeka, aż zamknięte okno puści pliki (windows.wlacz); próba ma mieć to samo."""
    if NA_WINDOWS:
        for modul, nazwa in ((os, "replace"), (os, "rename"), (shutil, "rmtree")):
            monkeypatch.setattr(modul, nazwa, getattr(modul, nazwa))  # po teście wraca zwykłe
        windows._cierpliwe_pliki()


def skasuj(katalog: Path) -> None:
    """Profil po zamkniętym oknie ma dać się skasować w całości. Pominięta próba mogła go wcale nie założyć."""
    if not katalog.exists():
        return
    if NA_WINDOWS:
        windows.cierpliwie(shutil.rmtree, windows.CZEKAJ_FOLDER_S, windows.ZAJETY_FOLDER)(katalog)
    else:
        shutil.rmtree(katalog, ignore_errors=True)
    assert not katalog.exists()
