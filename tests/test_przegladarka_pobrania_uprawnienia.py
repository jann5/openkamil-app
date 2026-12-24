"""Pobrania i uprawnienia stron w przeglądarce Kamila (desktop/pobrania.js, desktop/uprawnienia_stron.js): testy
node, gdy node jest dostępny."""

import shutil
import subprocess
from pathlib import Path

import pytest

DESKTOP = Path(__file__).parents[1] / "desktop"


@pytest.mark.skipif(shutil.which("node") is None, reason="brak node")
@pytest.mark.parametrize("plik", ["pobrania.test.js", "uprawnienia_stron.test.js"])
def test_node(plik):
    p = subprocess.run(["node", "--test", str(DESKTOP / plik)], capture_output=True, text=True, timeout=120)  # noqa: S603, S607
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-2000:]
