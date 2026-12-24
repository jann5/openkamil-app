"""Aplikacja na komputer: program dostawcy, który człowiek już ma (Homebrew, ~/.local/bin, npm, nvm), Kamil znajduje
sam i nie pobiera go drugi raz."""

import sys
import tempfile
from pathlib import Path

import pytest
from helpers import new_store

from openkamil.ai import programy
from openkamil.ai.logowanie import zbuduj_adaptery

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="skrypty powłoki jako atrapy programów")

DZIALA = "#!/bin/sh\necho 1.0.0\n"
NIE_DZIALA = "#!/bin/sh\nexit 127\n"  # np. skrypt npm bez Node'a w PATH


def program(sciezka: Path, tresc: str = DZIALA) -> Path:
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    sciezka.write_text(tresc)
    sciezka.chmod(0o755)
    return sciezka


@pytest.fixture
def dom(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="kamil-dom-") as d:
        monkeypatch.setenv("HOME", d)
        monkeypatch.setattr(programy, "_SYSTEM_UNIX", ())  # bez /opt/homebrew i /Applications tego komputera
        pusty = Path(d) / "pusty-path"
        pusty.mkdir()
        monkeypatch.setenv("PATH", f"{pusty}:/usr/bin:/bin")  # jak w aplikacji: krótki PATH
        yield Path(d)


def test_znajduje_program_w_local_bin(dom):
    p = program(dom / ".local/bin/codex")
    assert programy.znajdz("codex") == p


def test_pomija_program_ktory_sie_nie_uruchamia(dom):
    program(dom / ".local/bin/codex", NIE_DZIALA)
    assert programy.znajdz("codex") is None


def test_brak_programu(dom):
    assert programy.znajdz("codex") is None


def test_nvm_wygrywa_najnowsza_wersja(dom):
    program(dom / ".nvm/versions/node/v9.11.2/bin/codex")
    nowa = program(dom / ".nvm/versions/node/v22.3.0/bin/codex")
    assert programy.znajdz("codex") == nowa


@pytest.mark.parametrize(
    "wewnatrz",
    [
        "node_modules/@openai/codex-darwin-arm64",  # pakiety obok siebie
        "node_modules/@openai/codex/node_modules/@openai/codex-darwin-arm64",  # npm -g
    ],
)
def test_npm_bez_node_bierze_program_z_pakietu(dom, wewnatrz):
    """Skrypt npm wymaga Node'a, którego w PATH aplikacji nie ma: Kamil bierze gotowy program z pakietu."""
    lib = dom / ".npm-global/lib"
    skrypt = program(lib / "node_modules/@openai/codex/bin/codex.js", NIE_DZIALA)
    (dom / ".npm-global/bin").mkdir(parents=True)
    (dom / ".npm-global/bin/codex").symlink_to(skrypt)
    natywny = program(lib / wewnatrz / "vendor/aarch64-apple-darwin/bin/codex")
    assert programy.znajdz("codex").resolve() == natywny.resolve()


def test_adaptery_uzywaja_znalezionego_programu(dom):
    p = program(dom / ".local/bin/claude")
    a = zbuduj_adaptery(new_store(), dom / "programy", szukaj=True)
    assert a["claude"].exe == [str(p)]
    assert a["codex"].exe == ["codex"]  # nie ma: zostaje domyślna nazwa i Kamil pobierze program


def test_wlasna_kopia_kamila_ma_pierwszenstwo(dom):
    program(dom / ".local/bin/codex")
    wlasna = program(dom / "programy/bin/codex")
    a = zbuduj_adaptery(new_store(), dom / "programy", szukaj=True)
    assert a["codex"].exe == [str(wlasna)]


def test_bez_szukania_na_serwerze(dom):
    program(dom / ".local/bin/codex")
    a = zbuduj_adaptery(new_store(), dom / "programy")
    assert a["codex"].exe == ["codex"]
