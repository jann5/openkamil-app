"""Przekaźnik logowania w aplikacji na komputer (desktop/przekaznik.js): testy node, gdy node jest dostępny."""

import shutil
import subprocess
from pathlib import Path

import pytest

TEST = Path(__file__).parents[1] / "desktop" / "przekaznik.test.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="brak node")
def test_przekaznik_aplikacji_node():
    p = subprocess.run(["node", "--test", str(TEST)], capture_output=True, text=True, timeout=120)  # noqa: S603, S607
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-2000:]
