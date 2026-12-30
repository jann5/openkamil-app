"""Zabezpieczenie testów (conftest.bez_prawdziwego_maca): nie ruszają komputera, na którym biegną."""

import contextlib
import os
import subprocess
from pathlib import Path

import pytest

from openkamil import dysk
from openkamil.pamiec import BladPamieci
from tests.conftest import DOM, _dotyka_maca


@pytest.mark.parametrize(
    ("argv", "cwd"),
    [
        (["/usr/bin/osascript", "-e", "beep"], None),
        (["/usr/bin/open", "-a", "Mail"], None),
        (["defaults", "write", "com.apple.dock", "autohide", "-bool", "true"], None),
        (["/bin/zsh", "-lc", "rm -rf ~/Documents/stare"], DOM),
        (["/bin/zsh", "-lc", "true"], DOM),
        (["/bin/zsh", "-lc", "cd /tmp; open -a Mail"], None),
    ],
)
def test_program_maca_i_terminal_sa_zablokowane(argv, cwd):
    assert _dotyka_maca(argv, False, cwd)


MA_BIN = pytest.mark.skipif(os.name == "nt", reason="Windows nie ma folderu /bin")


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["/bin/sh", "-c", "echo a; ls"], marks=MA_BIN),
        ["git", "--version"],
        pytest.param(["/bin/ps", "-ax"], marks=MA_BIN),
    ],
)
def test_zwykly_program_w_folderze_testu_dziala(argv):
    assert _dotyka_maca(argv, False, None) is None
    subprocess.run(argv, capture_output=True, check=True)  # noqa: S603


def test_proba_jest_zapisana_takze_gdy_program_zlapal_wyjatek(bez_prawdziwego_maca, tmp_path):
    (tmp_path / "a.txt").write_text("a")  # Windows o plik, którego nie ma, w ogóle nie pyta Kosza
    for zrob in (
        lambda: subprocess.run(["/usr/bin/open", "-a", "NieMaTakiego"], check=False),
        lambda: os.system("true"),  # noqa: S605, S607
        lambda: dysk.do_kosza(tmp_path / "a.txt"),
    ):
        with contextlib.suppress(OSError, BladPamieci):
            zrob()
    assert bez_prawdziwego_maca == ["open", "os.system true", "Kosz"] and (tmp_path / "a.txt").exists()
    bez_prawdziwego_maca.clear()  # bez tego ten test skończyłby się błędem


def test_kosz_w_folderze_testu_dziala(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / ".Trash").mkdir()
    (tmp_path / "a.txt").write_text("a")
    assert dysk.do_kosza(tmp_path / "a.txt") == tmp_path / ".Trash" / "a.txt"
