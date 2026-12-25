"""Próbki HEIC, filmów i nagrań (desktop/media_paczki.py) czyta też Kamil ze zwykłych bibliotek, nie tylko z paczki."""

import runpy
from pathlib import Path


def test_kazdy_obiecany_format_ma_probke_i_sie_czyta(capsys):
    runpy.run_path(str(Path(__file__).parents[1] / "desktop" / "media_paczki.py"), run_name="__main__")
    assert "odczytane" in capsys.readouterr().out
