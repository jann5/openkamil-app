"""Kontrola zawartości paczki: spis powstaje z kodu Kamila, a braki są nazwane po imieniu."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

PLIK = Path(__file__).parent.parent / "desktop" / "zawartosc_paczki.py"
_opis = importlib.util.spec_from_file_location("zawartosc_paczki", PLIK)
paczka = importlib.util.module_from_spec(_opis)
_opis.loader.exec_module(paczka)


def _uruchom(spis: dict, tmp_path: Path) -> subprocess.CompletedProcess:
    skrypt = tmp_path / "skrypt.py"
    skrypt.write_text(paczka.SKRYPT.format(spis=json.dumps(spis)), encoding="utf-8")
    return subprocess.run([sys.executable, str(skrypt)], capture_output=True, text=True, timeout=120)  # noqa: S603


def test_kod_kamila_jest_caly_w_spisie_i_przechodzi(tmp_path):
    spis = paczka.spis(dodatkowe=("statistics",))
    assert {"openkamil", "openkamil.kolejka", "openkamil.kanaly.slack", "openkamil.wykonawca"} <= set(spis["moduly"])
    # Biblioteki ładowane dopiero w funkcji też: to one psują się dopiero u człowieka.
    assert {"openpyxl", "faster_whisper", "pypdfium2", "statistics"} <= set(spis["moduly"])
    assert "kanaly/slack_manifest.yml" in spis["pliki"]
    assert not any("__main__" in m or "__pycache__" in m for m in spis["moduly"] + spis["pliki"])
    wynik = _uruchom(spis, tmp_path)
    assert wynik.returncode == 0, wynik.stderr


def test_brakujacy_modul_i_plik_zatrzymuja_budowanie(tmp_path):
    wynik = _uruchom({"moduly": ["json", "nie_ma_takiej"], "pliki": ["kanaly/nie_ma.yml"]}, tmp_path)
    assert wynik.returncode == 1
    assert "nie_ma_takiej" in wynik.stderr and "openkamil/kanaly/nie_ma.yml" in wynik.stderr
    assert "moduł json" not in wynik.stderr


def test_skrypt_w_folderze_danych_to_plik_a_nie_modul(tmp_path):
    kod = tmp_path / "openkamil"
    (kod / "wzory" / "raport").mkdir(parents=True)
    (kod / "__init__.py").touch()
    (kod / "a.py").write_text("def f():\n    import colorsys\n    from os import path\n    import winpty\n")
    (kod / "wzory" / "raport" / "licz.py").write_text("import wave\n")
    (kod / "wzory" / "raport" / "OPIS.md").touch()
    spis = paczka.spis(kod)
    assert spis["pliki"] == ["wzory/raport/OPIS.md", "wzory/raport/licz.py"]
    assert {"colorsys", "os.path", "wave"} <= set(spis["moduly"])
    assert ("winpty" in spis["moduly"]) == (sys.platform == "win32")


def test_biblioteka_spoza_zaleznosci_zatrzymuje_budowanie(tmp_path):
    kod = tmp_path / "openkamil"
    kod.mkdir()
    (kod / "__init__.py").write_text("def f():\n    import nie_ma_takiej_biblioteki\n")
    with pytest.raises(SystemExit, match="nie_ma_takiej_biblioteki"):
        paczka.spis(kod)
