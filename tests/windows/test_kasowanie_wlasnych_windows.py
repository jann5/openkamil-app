"""Kasowanie bez pytania tylko dla rzeczy z tego zadania, na prawdziwym Windowsie: daty plików, łącza i dyski.

Bez podmian w programie: prawdziwe pliki w Dokumentach tego konta, prawdziwe `mklink`, `subst` i PowerShell."""

from __future__ import annotations

import os
import shutil
import string
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import narzedzia
from openkamil.ekran import windows_apki as wa
from openkamil.zgody import R_USUWANIE

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="prawdziwy Windows")

KARTA, CISZA = frozenset({R_USUWANIE}), frozenset()
KASUJ = "Remove-Item -LiteralPath '{}' -Recurse -Force"
# To samo kasowanie wprost i schowane w innym poleceniu: ocena zależy od pliku, nie od sposobu zapisania.
SPOSOBY = (
    KASUJ,
    "powershell -NoProfile -Command \"Remove-Item -LiteralPath '{}' -Recurse -Force\"",
    'cmd /c "del /q {}"',
    'cmd /c \'if exist "{0}" del /q "{0}"\'',
    "Start-Process cmd -ArgumentList '/c','del /q \"{}\"' -Wait",
)


def _cmd(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["cmd", "/c", *argv], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


@pytest.fixture
def dokumenty():
    f = Path.home() / "Documents" / f"kasowanie-{uuid.uuid4().hex[:12]}"
    f.mkdir(parents=True)
    yield f
    shutil.rmtree(f, ignore_errors=True)


@pytest.fixture
def stary(dokumenty) -> Path:
    """Folder człowieka: był na dysku, zanim zaczęło się zadanie."""
    f = dokumenty / "klienci"
    f.mkdir()
    (f / "umowa.txt").write_text("stara umowa", encoding="utf-8")
    time.sleep(0.2)
    return f


@pytest.fixture
def start(stary) -> datetime:
    """Początek zadania. Kamil zapisuje pierwszy plik później niż sekundę po nim, więc tu też."""
    od = datetime.now(UTC)
    time.sleep(1.3)
    return od


def _ryzyko(polecenie: str, od: datetime) -> frozenset[str]:
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "windows_polecenie")
    return n.skutek(SimpleNamespace(start=od), {"polecenie": polecenie}).ryzyko


def _opis(p: Path) -> str:
    try:
        s = os.lstat(p)
        return f"{p}: powstał {s.st_birthtime}, zmieniony {s.st_mtime}, znaczniki {s.st_reparse_tag:#x}"
    except (OSError, AttributeError) as e:
        return f"{p}: {type(e).__name__} {e}"


# --- daty ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("wzor", SPOSOBY)
def test_stary_plik_pyta_a_plik_z_zadania_nie(dokumenty, stary, start, wzor):
    nowy = dokumenty / "robocze.txt"
    nowy.write_text("z zadania", encoding="utf-8")
    cudzy = stary / "umowa.txt"
    assert _ryzyko(wzor.format(cudzy), start) == KARTA, _opis(cudzy)
    assert _ryzyko(wzor.format(nowy), start) == CISZA, _opis(nowy)


def test_folder_z_zadania_znika_bez_pytania(dokumenty, start):
    nowy = dokumenty / "zrobione przez Kamila"
    (nowy / "w środku").mkdir(parents=True)
    (nowy / "w środku" / "a.txt").write_text("x", encoding="utf-8")
    assert _ryzyko(KASUJ.format(nowy), start) == CISZA, _opis(nowy)
    w = wa.uruchom(KASUJ.format(nowy), sekundy=60)
    assert w.ok and not nowy.exists(), w


@pytest.mark.parametrize("jak", ["Move-Item", "Copy-Item", "dopisanie", "w nowym folderze"])
def test_stara_rzecz_pod_nowa_nazwa_dalej_pyta(dokumenty, stary, start, jak):
    """Przeniesienie, kopia i dopisanie zostawiają starą datę powstania albo zmiany."""
    skad, dokad = stary / "umowa.txt", dokumenty / "nowa nazwa.txt"
    kasowane = dokad
    if jak == "dopisanie":
        with skad.open("a", encoding="utf-8") as p:
            p.write("dopisane")
        kasowane = skad
    elif jak == "w nowym folderze":
        kasowane = dokumenty / "nowy folder"
        kasowane.mkdir()
        os.rename(skad, kasowane / "umowa.txt")
    else:
        w = wa.uruchom(f"{jak} -LiteralPath '{skad}' -Destination '{dokad}'", sekundy=60)
        assert w.ok and dokad.exists(), w
    assert _ryzyko(KASUJ.format(kasowane), start) == KARTA, _opis(kasowane)


@pytest.mark.parametrize("wzor", ["Get-Content -LiteralPath '{plik}'", 'python "{folder}\\popraw.py"'])
def test_dokument_zapisany_od_nowa(dokumenty, stary, start, wzor):
    """Podmiana całego pliku daje mu świeże daty, a on dalej jest człowieka. Własny plik podmieniony tak samo znika."""
    p, nowy = stary / "umowa.txt", dokumenty / "robocze.txt"
    nowy.write_text("z zadania", encoding="utf-8")
    for x in (p, nowy):
        _ryzyko(wzor.format(plik=x, folder=x.parent), start)  # ocena, którą przechodzi każde polecenie, zanim ruszy
        obok = x.with_name("obok.tmp")
        obok.write_text("nowa treść", encoding="utf-8")
        os.unlink(x)
        time.sleep(0.1)
        os.replace(obok, x)
    assert _ryzyko(KASUJ.format(p), start) == KARTA, _opis(p)
    assert _ryzyko(KASUJ.format(nowy), start) == CISZA, _opis(nowy)


# --- łącza -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rodzaj", ["/J", "/D"])
def test_lacze_do_starego_folderu_pyta(dokumenty, stary, start, rodzaj):
    nowy = dokumenty / "nowy"
    nowy.mkdir()
    lacze = nowy / "skrót"
    w = _cmd("mklink", rodzaj, str(lacze), str(stary))
    if w.returncode and rodzaj == "/D":
        pytest.skip("to konto nie może robić łączy symbolicznych")
    assert w.returncode == 0, (w.stdout, w.stderr)
    try:
        for cel in (lacze, lacze / "umowa.txt", nowy):
            assert _ryzyko(KASUJ.format(cel), start) == KARTA, _opis(cel)
    finally:
        os.rmdir(lacze)  # samo łącze, bez folderu, do którego prowadzi
    assert (stary / "umowa.txt").exists()
    assert _ryzyko(KASUJ.format(nowy), start) == CISZA, _opis(nowy)


# --- dyski -----------------------------------------------------------------------------------------------------------
def test_dysk_z_subst_i_po_odlaczeniu(dokumenty, stary, start):
    litera = next(x for x in reversed(string.ascii_uppercase) if not os.path.exists(f"{x}:\\"))
    w = _cmd("subst", f"{litera}:", str(stary))
    assert w.returncode == 0, (w.stdout, w.stderr)
    plik = Path(f"{litera}:\\umowa.txt")
    try:
        assert plik.exists()
        assert _ryzyko(KASUJ.format(plik), start) == KARTA, _opis(plik)
    finally:
        _cmd("subst", f"{litera}:", "/D")
    assert not plik.exists()
    # odłączony dysk wygląda tak, jakby pliku nie było, a po podłączeniu jest na nim znowu
    assert _ryzyko(KASUJ.format(plik), start) == KARTA, _opis(plik)


def test_udzial_sieciowy_pyta(dokumenty, start):
    nowy = dokumenty / "nowy.txt"
    nowy.write_text("x", encoding="utf-8")
    naped, reszta = os.path.splitdrive(str(nowy))
    for cel in (rf"\\localhost\{naped[0]}${reszta}", r"\\nie-ma-takiego-serwera\firma\umowa.txt"):
        assert _ryzyko(KASUJ.format(cel), start) == KARTA, cel


# --- pliki tymczasowe ------------------------------------------------------------------------------------------------
def test_w_folderze_tymczasowym_tylko_z_zadania():
    nazwa = f"kasowanie-{uuid.uuid4().hex[:12]}"
    dawny, nowy = (Path(tempfile.gettempdir()) / f"{nazwa}-{x}.txt" for x in ("dawny", "nowy"))
    try:
        dawny.write_text("odłożone wcześniej", encoding="utf-8")
        time.sleep(0.2)
        od = datetime.now(UTC)
        time.sleep(1.3)
        nowy.write_text("z zadania", encoding="utf-8")
        for wzor in ("Remove-Item $env:TEMP\\{} -Force", 'Remove-Item "$env:TEMP\\{}" -Force'):
            assert _ryzyko(wzor.format(dawny.name), od) == KARTA, _opis(dawny)
            assert _ryzyko(wzor.format(nowy.name), od) == CISZA, _opis(nowy)
    finally:
        dawny.unlink(missing_ok=True)
        nowy.unlink(missing_ok=True)
