"""Każde dodatkowe AI włącza się osobno (`dodatkowe_ai`): jedno nie pociąga drugiego."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parents[2]
KOD = """
import json
from openkamil.ai import logowanie as l
from openkamil.ai.logowanie import KLASY, PROGRAMY
print(json.dumps({"sa": list(l.DOSTAWCY), "logowanie": list(l.Z_LOGOWANIEM), "wylaczone": l.nazwa_wylaczonego("gemini"),
                  "gotowe": all(d in KLASY and d in PROGRAMY for d in l.DODATKOWI)}))
"""


@pytest.mark.parametrize("wlaczone", ["", "gemini", "cursor", "copilot, grok"])
def test_wlacza_sie_tylko_to_z_listy(wlaczone):
    env = {**os.environ, "OPENKAMIL_DODATKOWE_AI": wlaczone}
    out = subprocess.run([sys.executable, "-c", KOD], env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603
    j = json.loads(out.splitlines()[-1])
    nowe = {x for x in wlaczone.replace(" ", "").split(",") if x}
    assert set(j["sa"]) - {"claude", "chatgpt", "lokalny"} == nowe
    assert set(j["logowanie"]) == {"claude", "chatgpt"} | nowe
    assert j["wylaczone"] == (None if "gemini" in nowe else "Gemini") and j["gotowe"]


def test_wlacza_je_tylko_aplikacja_na_komputerze_a_serwery_nie():
    """Konto należy do jednej osoby i jej komputera. Cursor czeka na próbę z prawdziwym kontem."""
    main = (REPO / "desktop" / "main.js").read_text("utf-8")
    wlaczone = re.findall(r"OPENKAMIL_DODATKOWE_AI: (.*),", main)
    # Na Windowsie nie sprawdziliśmy ich jeszcze na prawdziwym komputerze, więc tam żadnego nie widać.
    assert wlaczone == ["NA_WINDOWS ? '' : 'copilot,gemini,grok'"]
    serwery = [REPO / "compose.yml", REPO / "Dockerfile", REPO / "src/openkamil/serwer_wspolny/kontener.py"]
    serwery += [p for p in (REPO / "deploy").rglob("*") if p.is_file()]
    assert not [p for p in serwery if b"DODATKOWE_AI" in p.read_bytes()]
