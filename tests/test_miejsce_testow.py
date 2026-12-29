"""Testy sprzątają po sobie: na końcu przebiegu, a po przebiegu ubitym robi to następny."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from . import miejsce_testow

REPO = Path(__file__).parents[1]
TEST = """
import os, tempfile, time
from pathlib import Path

def test_pisze(tmp_path):
    (tmp_path / "baza.db").write_text("x")
    zamkniety = Path(tempfile.mkdtemp(prefix="kamil-test-")) / "z"
    zamkniety.mkdir()
    (zamkniety / "plik").write_text("x")
    zamkniety.chmod(0o500)
    assert tmp_path.is_relative_to(Path(os.environ["TMPDIR"]).resolve())
    KONIEC
"""


@pytest.fixture
def przebieg(tmp_path):
    """Osobny pytest z tym samym sprzątaniem i własnym katalogiem tymczasowym."""
    projekt = tmp_path / "projekt" / "tests"
    projekt.mkdir(parents=True)
    (projekt / "__init__.py").touch()
    shutil.copy(REPO / "tests/miejsce_testow.py", projekt)
    calosc = (REPO / "tests/conftest.py").read_text()
    haczyk = calosc[calosc.index("@pytest.hookimpl(tryfirst=True)") : calosc.index("def pytest_collection_modifyitems")]
    (projekt / "conftest.py").write_text("import os\nimport pytest\nfrom . import miejsce_testow\n\n\n" + haczyk)
    gdzie = tmp_path / "t"
    gdzie.mkdir()
    zmienne = {k: v for k, v in os.environ.items() if k != miejsce_testow.ZOSTAW and not k.startswith("PYTEST")}
    zmienne |= dict.fromkeys(miejsce_testow.ZMIENNE, str(gdzie))

    def rusz(koniec: str = "pass", **dodatkowe: str) -> subprocess.Popen:
        (projekt / "test_x.py").write_text(TEST.replace("KONIEC", koniec))
        polecenie = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_x.py"]
        return subprocess.Popen(  # noqa: S603
            polecenie, cwd=projekt.parent, env=zmienne | dodatkowe, stdout=subprocess.DEVNULL
        )

    return gdzie, rusz


@pytest.mark.parametrize(("koniec", "kod"), [("pass", 0), ("assert False", 1), ("raise KeyboardInterrupt", 2)])
def test_po_przebiegu_nic_nie_zostaje(przebieg, koniec, kod):
    gdzie, rusz = przebieg
    assert rusz(koniec).wait(60) == kod
    assert list(gdzie.iterdir()) == []


def _pid(folder: Path) -> int:
    """Numer procesu, który założył folder. Na Windowsie `python.exe` środowiska tylko uruchamia właściwego Pythona,
    więc numer z Popen należy do kogoś innego."""
    return int(folder.name.split("-")[1])


def test_po_ubitym_sprzata_nastepny_a_dzialajacego_i_cudzych_nie_rusza(przebieg):
    gdzie, rusz = przebieg
    ubity = rusz("time.sleep(60)")
    dziala = None
    try:
        assert _czekaj(lambda: list(gdzie.glob("okt-*/kamil-test-*/z/plik")))
        [folder_ubitego] = gdzie.glob("okt-*")
        pid_ubitego = _pid(folder_ubitego)
        assert os.name == "nt" or pid_ubitego == ubity.pid
        ubity.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        ubity.wait(20)
        assert _czekaj(lambda: not miejsce_testow.zyje(pid_ubitego))
        assert folder_ubitego.exists(), "ubity niczego po sobie nie sprzątnął"
        (gdzie / "wczesniejsze-abc").mkdir()
        (gdzie / "okt-notatki").mkdir()

        dziala = rusz("time.sleep(60)")
        wzor = "okt-*/kamil-test-*/z/plik"
        assert _czekaj(lambda: [p for p in gdzie.glob(wzor) if folder_ubitego not in p.parents])
        [folder_dzialajacego] = {p.parents[2] for p in gdzie.glob(wzor)}  # po ubitym nic już nie ma
        assert os.name == "nt" or _pid(folder_dzialajacego) == dziala.pid
        assert not folder_ubitego.exists()
        assert miejsce_testow.posprzataj_stare(gdzie) == []
        # Obok bywa cudzy plik tymczasowy samego systemu, więc patrzymy na nasze foldery i na ten, który ma przetrwać.
        assert {p.name for p in gdzie.glob("okt-*")} == {folder_dzialajacego.name, "okt-notatki"}
        assert (gdzie / "wczesniejsze-abc").is_dir()
    finally:
        for p in (ubity, dziala):
            if p:
                p.kill()
                p.wait(20)


def test_pliki_mozna_zostawic_do_obejrzenia(przebieg):
    gdzie, rusz = przebieg
    dziala = rusz(**{miejsce_testow.ZOSTAW: "1"})
    dziala.wait(60)
    assert list(gdzie.glob("kamil-test-*")) and not list(gdzie.glob("okt-*"))


@pytest.mark.skipif(os.name == "nt", reason="dowiązania")
def test_nie_wychodzi_za_dowiazanie(tmp_path):
    wazne = tmp_path / "wazne"
    wazne.mkdir()
    (wazne / "plik").write_text("x")
    martwy = subprocess.Popen([sys.executable, "-c", ""])
    martwy.wait(20)
    stary = tmp_path / f"okt-{martwy.pid}-abc"
    stary.mkdir()
    (stary / "skrot").symlink_to(wazne)
    (tmp_path / f"okt-{martwy.pid}-def").symlink_to(wazne)
    assert miejsce_testow.posprzataj_stare(tmp_path) == [stary.name]
    assert (wazne / "plik").read_text() == "x"


def test_ten_przebieg_tez_pisze_u_siebie():
    if os.environ.get(miejsce_testow.ZOSTAW):
        pytest.skip("wyłączone na ten przebieg")
    assert miejsce_testow.NAZWA.fullmatch(Path(tempfile.gettempdir()).name)


def _czekaj(warunek) -> bool:
    for _ in range(300):
        if warunek():
            return True
        time.sleep(0.1)
    return False
