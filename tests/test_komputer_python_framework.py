"""Python zbudowany jako framework (python.org, Homebrew, Apple) w piaskownicy Kamila.

Jego `bin/python3` uruchamia drugi program z Python.app. Prawdziwy taki Python jest w narzędziach programisty Apple, więc
test działa na nim bez instalowania czegokolwiek; bez tych narzędzi zostaje sama lista programów.
"""

import sys
import sysconfig
from pathlib import Path

import pytest

from openkamil import config, komputer
from openkamil.__main__ import migruj

APPLE = sorted(
    Path("/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions").glob("3.*/bin/python3")
)
prawdziwy = pytest.mark.skipif(
    not (APPLE and komputer.dostepny()), reason="nie ma tu Pythona Apple albo piaskownicy macOS"
)


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


def _na_tym_pythonie(monkeypatch, exe: Path, nazwa: str = "Python") -> Path:
    """OpenKamil uruchomiony z kodu na Pythonie z `exe`."""
    korzen = exe.parent.parent
    monkeypatch.setattr(sys, "executable", str(exe))
    for pole in ("prefix", "base_prefix", "exec_prefix"):
        monkeypatch.setattr(sys, pole, str(korzen))
    prawdziwe = sysconfig.get_config_var
    monkeypatch.setattr(sysconfig, "get_config_var", lambda n: nazwa if n == "PYTHONFRAMEWORK" else prawdziwe(n))
    return korzen


@pytest.mark.skipif(sys.platform == "win32", reason="Python.framework jest tylko na Macu")
@pytest.mark.parametrize(("nazwa", "ile"), [("Python", 1), ("", 0)])
def test_do_uruchamiania_dochodzi_tylko_jeden_plik(monkeypatch, tmp_path, nazwa, ile):
    exe = tmp_path / "Versions/3.12/bin/python3"
    drugi = tmp_path / "Versions/3.12/Resources/Python.app/Contents/MacOS/Python"
    for p in (exe, drugi):
        p.parent.mkdir(parents=True)
        p.touch()
    _na_tym_pythonie(monkeypatch, exe, nazwa)
    assert komputer._interpreter()[2] == [exe, exe.resolve(), drugi.resolve()][: 2 + ile]
    drugi.unlink()  # inny układ plików: lista bez ścieżek, których nie ma
    assert komputer._interpreter()[2] == [exe, exe.resolve()]


@prawdziwy
def test_program_rusza_a_piaskownica_trzyma_jak_przedtem(monkeypatch, tmp_path):
    _na_tym_pythonie(monkeypatch, APPLE[-1])
    obcy = tmp_path / "obcy.txt"
    obcy.write_text("tajne")
    kod = (
        "import pathlib, subprocess, sys\n"
        "print('działa', 'Python3.framework' in sys.executable)\n"
        f"for nazwa, f in (('czytaj', lambda: pathlib.Path({str(obcy)!r}).read_text()),\n"
        "                 ('uruchom', lambda: subprocess.run(['/bin/ls']))):\n"
        "    try:\n"
        "        f(); print('WYCIEK', nazwa)\n"
        "    except PermissionError:\n"
        "        print('zablokowane', nazwa)\n"
        "pathlib.Path('do_watku/raport.csv').write_text('a;b')\n"
    )
    w = komputer.uruchom(kod, komputer.katalog("slack:T1"), wyniki=tmp_path / "wyniki")
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "działa True" in w.wyjscie and "WYCIEK" not in w.wyjscie
    assert "zablokowane czytaj" in w.wyjscie and "zablokowane uruchom" in w.wyjscie
    assert [p.name for p in w.pliki] == ["raport.csv"]


@prawdziwy
def test_python_w_powloce_tez_rusza(monkeypatch, tmp_path):
    _na_tym_pythonie(monkeypatch, APPLE[-1])
    w = komputer.powloka("python3 -c 'print(6 * 7)'", komputer.katalog("slack:T1"), wyniki=tmp_path / "wyniki")
    assert w.kod_wyjscia == 0 and "42" in w.wyjscie, w.wyjscie
