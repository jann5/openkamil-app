"""Próba z restartem maszyny wirtualnej, tu bez maszyny: kolejność kroków i polecenia, które idą przez ssh."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pty")
sys.path.append(str(Path(__file__).resolve().parents[1] / "deploy/wlasny/proba"))
import proba_restart  # noqa: E402

KROKI = "przygotuj zainstaluj zadanie restart piaskownice zadanie"


@pytest.fixture
def proba(tmp_path, monkeypatch):
    p = object.__new__(proba_restart.ProbaRestartu)
    p.b, p.byly = tmp_path, []
    for n in {*KROKI.split(), "dziennik"}:
        monkeypatch.setattr(p, n, lambda *a, n=n, **k: p.byly.append(n), raising=False)
    return p


def test_po_restarcie_kamil_pracuje_dalej(proba):
    proba.scenariusz()
    assert proba.byly == KROKI.split()


def test_awaria_konczy_probe_a_nastepnych_krokow_nie_udaje(proba, monkeypatch):
    def padl():
        raise SystemExit("ŹLE: Kamil nie wstał")

    monkeypatch.setattr(proba, "restart", padl)
    with pytest.raises(SystemExit):
        proba.scenariusz()
    assert proba.byly == ["przygotuj", "zainstaluj", "zadanie", "dziennik"]
    assert proba.awarie == ["restart całej maszyny: ŹLE: Kamil nie wstał"]


def test_polecenie_dochodzi_przez_ssh_bez_zmiany_znaku(proba, monkeypatch, tmp_path):
    """Prawdziwe ssh skleja argumenty spacją i daje je powłoce. To udawane robi to samo na tej maszynie."""
    (tmp_path / "udawane").mkdir()
    for nazwa, tresc in {
        "ssh": 'shift 3; [[ "$1" == -- ]] && shift; exec bash -c "$*"',
        "docker": 'printf "%s|" "$@"',
    }.items():
        (tmp_path / "udawane" / nazwa).write_text(f"#!/bin/bash\n{tresc}\n")
        (tmp_path / "udawane" / nazwa).chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path / 'udawane'}:{os.environ['PATH']}")
    monkeypatch.setattr(proba, "klucz", lambda n: tmp_path / n)
    proba._polaczenie()
    kod = "print('a b', \"$HOME\")\n# ł; `id` && *"
    r = subprocess.run([*proba.w_maszynie, sys.executable, "-c", kod], capture_output=True)  # noqa: S603
    assert r.stdout == b"a b $HOME\n"
    # `docker` z próby idzie przez ssh do `docker` w maszynie, więc na liście programów muszą być oba.
    (tmp_path / "udawane" / "ssh").write_text(
        f'#!/bin/bash\nPATH={tmp_path / "udawane"}:/usr/bin:/bin\nshift 4\nexec bash -c "$*"\n'
    )
    polecenie = [str(tmp_path / "programy/docker"), "exec", "openkamil", "x", "-c", kod]
    r = subprocess.run(polecenie, capture_output=True, text=True)  # noqa: S603
    assert r.stdout == f"exec|openkamil|x|-c|{kod}|"
    assert proba._powloka("curl … | bash\n")[0].endswith("jako-ubuntu") and proba._powloka("openkamil status")[
        0
    ].endswith("jako-root")
