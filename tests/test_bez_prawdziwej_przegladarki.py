"""Testy nie otwierają stron w prawdziwej przeglądarce (fikstura `bez_prawdziwej_przegladarki` w conftest.py)."""

import os
import webbrowser

from openkamil.ai import logowanie


def test_strona_logowania_nie_otwiera_sie_naprawde():
    assert os.startfile.__module__ == webbrowser.open.__module__ == "tests.conftest"
    logowanie._otworz_strone("https://example.com/")
    assert webbrowser.open("https://example.com/")
