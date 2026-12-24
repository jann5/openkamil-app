"""Komputer nie zasypia, gdy Kamil pracuje (openkamil.bez_usypiania)."""

import subprocess
import sys
import threading

import pytest

from openkamil import bez_usypiania


@pytest.fixture
def blokady(monkeypatch):
    slad: list[str] = []

    def zaloz():
        slad.append("załóż")
        return lambda: slad.append("zdejmij")

    monkeypatch.setattr(bez_usypiania, "_zaloz", zaloz)
    return slad


def test_jedna_blokada_na_wiele_zlecen_i_znika_po_ostatnim(blokady):
    razem = threading.Barrier(11, timeout=5)

    @bez_usypiania.praca()
    def zlecenie():
        razem.wait()
        razem.wait()

    watki = [threading.Thread(target=zlecenie) for _ in range(10)]
    for w in watki:
        w.start()
    razem.wait()
    assert blokady == ["załóż"]
    razem.wait()
    for w in watki:
        w.join(5)
    assert blokady == ["załóż", "zdejmij"]
    with bez_usypiania.praca():
        pass
    assert blokady == ["załóż", "zdejmij"] * 2


def test_blad_pracy_tez_zdejmuje_blokade(blokady):
    with pytest.raises(ValueError), bez_usypiania.praca():
        raise ValueError("x")
    assert blokady == ["załóż", "zdejmij"]


def test_nieudana_blokada_nie_przerywa_pracy(monkeypatch):
    def zaloz():
        raise OSError("brak caffeinate")

    monkeypatch.setattr(bez_usypiania, "_zaloz", zaloz)
    with bez_usypiania.praca():
        zrobione = True
    assert zrobione and bez_usypiania._ile == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate jest tylko na Macu")
def test_na_macu_caffeinate_zyje_tylko_w_trakcie_pracy(monkeypatch):
    procesy: list[subprocess.Popen] = []
    prawdziwy = subprocess.Popen

    def popen(*a, **kw):
        procesy.append(prawdziwy(*a, **kw))
        return procesy[-1]

    monkeypatch.setattr(subprocess, "Popen", popen)
    with bez_usypiania.praca():
        assert len(procesy) == 1 and procesy[0].poll() is None
        assert procesy[0].args[:3] == ["/usr/bin/caffeinate", "-i", "-w"]
    assert procesy[0].poll() is not None
