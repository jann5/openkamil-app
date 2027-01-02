"""Zabity Kamil (także `kill -9`, gdy żaden jego kod już nie działa) nie zostawia liczących programów: ani programu
dostawcy AI z jego narzędziami, ani programu na komputerze Kamila."""

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from openkamil import komputer, straznik
from openkamil.providers.accounts import AccountStore
from openkamil.providers.base import RunRequest
from openkamil.providers.claude import ClaudeAdapter
from openkamil.providers.codex import CodexAdapter
from openkamil.providers.grok import GrokAdapter

ADAPTERY = {"claude": ClaudeAdapter, "codex": CodexAdapter, "grok": GrokAdapter}

# Udawany program AI: uruchamia „narzędzie” (osobny proces), zapisuje oba numery obok siebie i długo liczy. Nie w bieżącym
# katalogu: Grok pracuje w pustym.
CLI = """
import os, subprocess, sys, time
os.chdir(os.path.dirname(os.path.abspath(__file__)))
dziecko = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
with open("numery.tmp", "w") as f:
    f.write(f"{os.getpid()} {dziecko.pid}")
os.replace("numery.tmp", "numery")
time.sleep(120)
"""


def zyje(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout  # noqa: S603, S607
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Zakończony, ale jeszcze nieodebrany przez rodzica, już nie liczy.
    stan = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()  # noqa: S603
    return bool(stan) and not stan.startswith("Z")


def czekaj_az(warunek, czas: float = 20) -> bool:
    koniec = time.monotonic() + czas
    while time.monotonic() < koniec:
        if warunek():
            return True
        time.sleep(0.05)
    return False


def zabij_wszystko(numery) -> None:
    for pid in numery:
        if zyje(pid):
            try:
                os.kill(pid, 9)
            except OSError:
                pass


def serwer(tmp_path: Path, kod: str, **env: str) -> subprocess.Popen:
    """Osobny proces w roli serwera Kamila, żeby dało się go zabić."""
    (tmp_path / "serwer.py").write_text(textwrap.dedent(kod), encoding="utf-8")
    return subprocess.Popen(  # noqa: S603
        [sys.executable, str(tmp_path / "serwer.py"), str(tmp_path)],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), **env},
        start_new_session=True,
    )


@pytest.mark.parametrize("dostawca", list(ADAPTERY))
def test_zabity_serwer_nie_zostawia_programu_ai_ani_jego_narzedzi(tmp_path, dostawca):
    (tmp_path / "cli.py").write_text(CLI, encoding="utf-8")
    s = serwer(
        tmp_path,
        f"""
        import sys
        from pathlib import Path
        from openkamil.providers.accounts import AccountStore
        from openkamil.providers.base import RunRequest
        from openkamil.providers.{ADAPTERY[dostawca].__module__.rsplit(".", 1)[1]} import {ADAPTERY[dostawca].__name__}

        d = Path(sys.argv[1])
        store = AccountStore(d / "konta")
        ad = {ADAPTERY[dostawca].__name__}(store, executable=[sys.executable, str(d / "cli.py")])
        konto = store.account("{ADAPTERY[dostawca].name}", "ania", owner="U_ANIA")
        list(ad.run(konto, RunRequest(prompt="policz raport", cwd=str(d))))
        """,
    )
    numery: list[int] = []
    try:
        assert czekaj_az((tmp_path / "numery").exists)
        numery = [int(x) for x in (tmp_path / "numery").read_text().split()]
        assert all(zyje(p) for p in numery)
        s.kill()  # kill -9: serwer nie ma szansy sam posprzątać
        s.wait(10)
        assert czekaj_az(lambda: not any(zyje(p) for p in numery), czas=10), "program AI liczy dalej bez Kamila"
    finally:
        s.kill()
        zabij_wszystko(numery)


@pytest.mark.skipif(sys.platform != "darwin" or not komputer.dostepny(), reason="numery z piaskownicy widać na macOS")
def test_zabity_serwer_nie_zostawia_programu_na_komputerze_kamila(tmp_path):
    dane = tmp_path / "dane"
    s = serwer(
        tmp_path,
        """
        from openkamil import komputer

        polecenie = 'sleep 120 & echo "$$ $!" > numer.tmp; mv numer.tmp numer; wait'  # powłoka i jej dziecko
        komputer.powloka(polecenie, komputer.katalog("slack:T1"), siec=False)
        """,
        OPENKAMIL_KATALOG_DANYCH=str(dane),
    )
    numery: list[int] = []
    try:
        assert czekaj_az(lambda: any(dane.rglob("numer")))
        numery = [int(x) for x in next(dane.rglob("numer")).read_text().split()]
        assert all(zyje(p) for p in numery)
        s.kill()
        s.wait(10)
        assert czekaj_az(lambda: not any(zyje(p) for p in numery), czas=10), "program liczy dalej bez Kamila"
    finally:
        s.kill()
        zabij_wszystko(numery)


@pytest.mark.skipif(sys.platform == "win32", reason="lista pilnowanych numerów jest tylko na macOS i Linuksie")
def test_skonczonego_programu_straznik_juz_nie_pilnuje(tmp_path):
    """Numer po skończonym programie może dostać ktoś inny: nie wolno go potem zakończyć."""
    (tmp_path / "cli.py").write_text("print('{}')", encoding="utf-8")
    store = AccountStore(tmp_path / "konta")
    ad = ClaudeAdapter(store, executable=[sys.executable, str(tmp_path / "cli.py")])
    konto = store.account("claude", "ania", owner="U_ANIA")
    przed = set(straznik._pilnowane)
    json.dumps([e.kind for e in ad.run(konto, RunRequest(prompt="p", cwd=str(tmp_path)))])
    assert straznik._pilnowane == przed
