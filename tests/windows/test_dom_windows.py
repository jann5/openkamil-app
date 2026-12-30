"""`~` i `$HOME` na prawdziwym Windowsie: PowerShell kasuje dokładnie tam, gdzie Kamil sprawdził, czyje to jest.

Bez podmian w programie: prawdziwy folder w prawdziwych Dokumentach tego konta, o niepowtarzalnej nazwie."""

from __future__ import annotations

import os
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import narzedzia
from openkamil.ekran import windows_apki as wa
from openkamil.zgody import R_USUWANIE

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="prawdziwy Windows")

POLECENIA = (
    r"rm -rf ~/Documents/{}",
    r"Remove-Item ~\Documents\{} -Recurse -Force",
    r"Remove-Item $HOME\Documents\{} -Recurse -Force",
    r'Remove-Item "$env:USERPROFILE\Documents\{}" -Recurse -Force',
)


# To samo schowane w innym poleceniu. `{}` to pełna ścieżka folderu z testu.
SCHOWANE = (
    "powershell -NoProfile -Command \"Remove-Item '{}' -Recurse -Force\"",
    'cmd /c rd /s /q "{}"',
    'cmd /c \'if exist "{}" rd /s /q "{}"\'',
    "cmd /c powershell -NoProfile -Command \"Remove-Item '{}' -Recurse\"",
    "Invoke-Expression \"Remove-Item '{}' -Recurse\"",
    "Start-Process powershell -ArgumentList '-Command','Remove-Item ''{}'' -Recurse' -Wait",
)
ZWYKLE = (
    "powershell -NoProfile -Command \"Get-ChildItem '{}'\"",
    'cmd /c dir "{}"',
    "cmd /c 'if exist \"{}\" echo jest'",
    "Get-ChildItem '{}' | Measure-Object",
)


@pytest.fixture
def klienci():
    f = Path.home() / "Documents" / f"klienci-{uuid.uuid4().hex[:12]}"
    f.mkdir(parents=True)
    (f / "umowa.txt").write_text("x", encoding="utf-8")
    yield f
    shutil.rmtree(f, ignore_errors=True)


@pytest.fixture(params=["zwykły komputer", "dom na dysku sieciowym"])
def komputer(request, tmp_path, monkeypatch):
    """Na firmowym komputerze HOMEDRIVE i HOMEPATH prowadzą gdzie indziej niż USERPROFILE."""
    if request.param != "zwykły komputer":
        naped, reszta = os.path.splitdrive(str(tmp_path))
        monkeypatch.setenv("HOMEDRIVE", naped)
        monkeypatch.setenv("HOMEPATH", reszta)


def _ryzyko(polecenie: str) -> frozenset[str]:
    """Ocena tak, jak liczy ją narzędzie, dla zadania, które zaczyna się teraz."""
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == "windows_polecenie")
    return n.skutek(SimpleNamespace(start=datetime.now(UTC)), {"polecenie": polecenie}).ryzyko


@pytest.mark.parametrize("wzor", POLECENIA)
def test_stary_folder_z_dokumentow_ma_karte(komputer, klienci, wzor):
    assert _ryzyko(wzor.format(klienci.name)) == {R_USUWANIE}
    assert _ryzyko(wzor.format("nie-ma-" + klienci.name)) == frozenset()


@pytest.mark.parametrize("wzor", SCHOWANE)
def test_schowane_kasowanie_ma_karte_i_naprawde_kasuje(klienci, wzor):
    """Skutek na prawdziwym systemie potwierdza, że karta pyta o coś, co by się stało."""
    polecenie = wzor.replace("{}", str(klienci))
    assert R_USUWANIE in _ryzyko(polecenie)
    w = wa.uruchom(polecenie, sekundy=60)
    assert not klienci.exists(), w


def test_kasowanie_w_pliku_ze_skryptem_ma_karte(klienci, tmp_path):
    for nazwa, tresc, start in (
        ("sprzataj.ps1", "Remove-Item '{}' -Recurse", "powershell -NoProfile -ExecutionPolicy Bypass -File '{}'"),
        ("sprzataj.bat", '@echo off\r\nrd /s /q "{}"\r\n', "cmd /c '{}'"),
    ):
        (tmp_path / nazwa).write_text(tresc.replace("{}", str(klienci)), encoding="utf-8")
        assert R_USUWANIE in _ryzyko(start.replace("{}", str(tmp_path / nazwa)))
    assert klienci.exists()


@pytest.mark.parametrize("wzor", ZWYKLE)
def test_zwykle_schowane_polecenie_idzie_bez_karty(klienci, wzor):
    polecenie = wzor.replace("{}", str(klienci))
    assert _ryzyko(polecenie) == frozenset()
    w = wa.uruchom(polecenie, sekundy=60)
    assert w.ok and klienci.exists(), w


@pytest.mark.parametrize("czytanie", [True, False])
def test_powershell_rozumie_dom_tak_jak_kamil(komputer, czytanie):
    skrypt = "(Resolve-Path ~).ProviderPath; $HOME; $env:USERPROFILE"
    if not czytanie:
        skrypt += "; powershell -NoProfile -Command '(Resolve-Path ~).ProviderPath; $HOME'"
    w = wa.uruchom(skrypt, sekundy=60, czytanie=czytanie)
    assert w.ok, w
    miejsca = w.wyjscie.splitlines()
    assert len(miejsca) == (3 if czytanie else 5), w
    assert {os.path.normcase(x.strip()) for x in miejsca} == {os.path.normcase(str(Path.home()))}


@pytest.mark.parametrize("wzor", POLECENIA[1:])
def test_kasuje_ten_folder_o_ktory_pytala_karta(komputer, klienci, wzor):
    w = wa.uruchom(wzor.format(klienci.name), sekundy=60)
    assert w.ok and not klienci.exists(), w
