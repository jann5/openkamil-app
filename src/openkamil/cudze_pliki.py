"""Programy, które otwierają cudze pliki: LibreOffice (dokumenty) i Tesseract (tekst z obrazu).

Dokument z maila bywa od kogokolwiek, a błąd w programie, który go czyta, oddaje mu cały ten program. Dlatego na
serwerze każdy taki plik otwiera się w tej samej piaskownicy co kod Kamila (`komputer_linux`): bez internetu, bez kont,
haseł i cudzych rozmów, widać tylko folder tej jednej zamiany. Program ma limit czasu, pamięci i miejsca, a gdy pamięci
zabraknie, system zamyka jego, nie Kamila. Bez działającej piaskownicy plik zostaje nieotwarty i Kamil mówi, co zrobić.

Na Macu program właściciela działa jak dotąd. Na Windowsie po czasie zamyka się razem ze wszystkim, co uruchomił
(`procesy`), bo inaczej LibreOffice zostaje w tle i trzyma pliki.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess  # noqa: S404 - stałe argv, nazwa od człowieka jest osobnym argumentem
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, cast

from openkamil import pamiec_procesow, procesy
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

LINUX = pamiec_procesow.LINUX
MAX_WYJSCIA = 64 * 1024 * 1024
MIEJSCE = 1024 * 1024 * 1024  # wszystko, co jedna zamiana może zapisać
_MIEJSCA = ("/usr/bin", "/usr/local/bin")
# Jedna zamiana dokumentu naraz: dwie zajęłyby na małym serwerze dwa razy tyle pamięci, a skończyłyby tak samo późno.
_kolejka = threading.Lock()


PAKIETY = "libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui"


class NieOtwarty(BladPamieci):
    """Plik jest może dobry, tylko ten serwer go nie otworzył. Tekst mówi dlaczego i co z tym zrobić."""


@dataclass(frozen=True)
class Wynik:
    kod: int | None  # None: przerwany (czas, pamięć, miejsce) albo wcale nie ruszył
    wyjscie: bytes = b""
    powod: str = ""


def soffice() -> str | None:
    """LibreOffice na tym komputerze."""
    if procesy.NA_WINDOWS:
        return _soffice_windows()
    for k in (shutil.which("soffice"), "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if k and Path(k).is_file():
            return k
    return None


def _soffice_windows() -> str | None:
    """`soffice.com` to wejście konsolowe: czeka, aż zamiana się skończy. Instalator nie dopisuje programu do PATH,
    a bez praw administratora stawia go w profilu człowieka."""
    korzenie = [os.environ.get(n) for n in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    korzenie.append(os.path.join(d, "Programs") if (d := os.environ.get("LOCALAPPDATA")) else None)
    for korzen in dict.fromkeys(k for k in korzenie if k):
        for nazwa in ("soffice.com", "soffice.exe"):
            if (p := Path(korzen) / "LibreOffice" / "program" / nazwa).is_file():
                return str(p)
    return shutil.which("soffice")


def brak_biura() -> str:
    """Kto i jak dołoży LibreOffice; tylko na serwerze, bo tam człowiek sam tego nie zrobi."""
    return f" Żeby działało zawsze, opiekun serwera instaluje pakiety {PAKIETY}." if LINUX else ""


def uruchom(argv: Sequence[str], folder: Path, limit_s: float, *, naraz: bool = False) -> Wynik:
    """Program na plikach z `folder`; tam też zapisuje wynik. `naraz`: może iść obok innej zamiany (lekki program)."""
    if not LINUX:
        try:
            if procesy.NA_WINDOWS:
                r = procesy.wykonaj(list(argv), limit_s)
            else:
                r = subprocess.run(list(argv), capture_output=True, timeout=limit_s, check=False)  # noqa: S603 - jw.
        except (OSError, subprocess.SubprocessError) as e:
            return Wynik(None, powod=type(e).__name__)
        return Wynik(r.returncode, r.stdout)
    if naraz:
        return _w_piaskownicy(list(argv), folder.resolve(), limit_s)
    with _kolejka:
        return _w_piaskownicy(list(argv), folder.resolve(), limit_s)


def _w_piaskownicy(argv: list[str], folder: Path, limit_s: float) -> Wynik:
    from openkamil import komputer, komputer_linux
    from openkamil.config import ustawienia

    if powod := komputer._brak():  # noqa: SLF001
        raise NieOtwarty(powod)
    _, odczyt, programy = komputer._interpreter()  # noqa: SLF001
    gdzie = komputer_linux.katalog_tymczasowy(ustawienia().katalog_danych)
    tmp = Path(tempfile.mkdtemp(prefix="kamil-kod-", dir=gdzie)).resolve()
    try:
        with komputer_linux.Piaskownica(folder, tmp, odczyt, programy, powloka=True) as p:
            polecenie = pamiec_procesow.ustepujace(
                [komputer.NICE, "-n", "10", *p.argv(argv)], pamiec_procesow.USTEPUJE_PROGRAM
            )
            with tempfile.TemporaryFile(dir=tmp) as bledy:
                proc = subprocess.Popen(  # noqa: S603 - jw.
                    polecenie,
                    cwd=folder,
                    # Własne, krótkie środowisko: zmienne Kamila to także jego klucze.
                    env={
                        "PATH": ":".join(_MIEJSCA),
                        "HOME": str(tmp),
                        "TMPDIR": "/tmp",  # noqa: S108 - w piaskownicy to katalog tylko tej zamiany
                        "LANG": "C.UTF-8",
                        "OMP_THREAD_LIMIT": "1",
                        "SAL_USE_VCLPLUGIN": "svp",
                    },
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=bledy,
                    start_new_session=True,
                    pass_fds=p.fds,
                )
                straznik = _Straznik(proc, (folder, tmp), limit_s, komputer.limit_pamieci())
                straznik.start()
                strumien = cast(IO[bytes], proc.stdout)
                try:
                    wyjscie = strumien.read(MAX_WYJSCIA + 1)
                    if len(wyjscie) > MAX_WYJSCIA:
                        straznik.przerwij("za długi wynik")
                    proc.wait()
                finally:
                    zabij(proc)
                    strumien.close()
                    straznik.join(15)
                if proc.returncode or straznik.powod:
                    bledy.seek(0, os.SEEK_END)
                    bledy.seek(max(0, bledy.tell() - 300))
                    log.info("%s: kod %s %s %s", Path(argv[0]).name, proc.returncode, straznik.powod, bledy.read())
    except OSError as e:
        return Wynik(None, powod=type(e).__name__)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        bez_dowiazan(folder)
    return Wynik(None, powod=straznik.powod) if straznik.powod else Wynik(proc.returncode, wyjscie)


def zabij(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        if procesy.NA_WINDOWS:
            procesy.zakoncz(proc)
            proc.wait()
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait()


class _Straznik(threading.Thread):
    """Pilnuje czasu, pamięci i miejsca; `powod` mówi, co przekroczył program."""

    def __init__(self, proc: subprocess.Popen, foldery: tuple[Path, ...], limit_s: float, pamiec: int) -> None:
        super().__init__(daemon=True)
        self.proc, self.foldery, self.koniec, self.pamiec = proc, foldery, time.monotonic() + limit_s, pamiec
        self.powod = ""

    def przerwij(self, powod: str) -> None:
        self.powod = self.powod or powod
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def run(self) -> None:
        from openkamil import komputer

        rodzina, klucz = pamiec_procesow.Rodzina(self.proc.pid), f"plik-{self.proc.pid}"
        try:
            while self.proc.poll() is None:
                if time.monotonic() > self.koniec:
                    return self.przerwij("za długo")
                if pamiec_procesow.za_duzo(klucz, rodzina.zajete(), self.pamiec):
                    return self.przerwij("za dużo pamięci")
                if komputer._rozmiar(*self.foldery) > MIEJSCE:  # noqa: SLF001
                    return self.przerwij("za dużo miejsca")
                time.sleep(0.25)
        finally:
            pamiec_procesow.koniec(klucz)


def bez_dowiazan(folder: Path) -> None:
    """Zostają zwykłe pliki i katalogi. Przejęty program mógłby zostawić pod nazwą wyniku dowiązanie do konta albo
    bazy, a Kamil, już poza piaskownicą, wysłałby człowiekowi to, na co ono wskazuje."""
    for korzen, katalogi, pliki in os.walk(folder, followlinks=False):
        for n in [*katalogi, *pliki]:
            p = Path(korzen) / n
            if p.is_symlink() or not (p.is_file() or p.is_dir()):
                p.unlink(missing_ok=True)
