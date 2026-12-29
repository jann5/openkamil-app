"""Strefa czasowa na prawdziwym Windowsie: ma być nazwa (np. Europe/Warsaw), nie stałe przesunięcie, bo z samym
przesunięciem rutyna po zmianie czasu ruszałaby godzinę obok."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import windows  # noqa: E402
from openkamil.rutyny import pora  # noqa: E402


def test_nazwa_strefy_z_systemu(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    nazwa = windows.strefa()
    assert nazwa and pora._znana(nazwa), nazwa
    assert pora.strefa_komputera() == nazwa
