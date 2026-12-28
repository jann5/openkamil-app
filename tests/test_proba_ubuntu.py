"""Próba na Ubuntu po awarii idzie dalej i na końcu wypisuje wszystkie, a nie tylko pierwszą."""

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pty")
sys.path.append(str(Path(__file__).resolve().parents[1] / "deploy/wlasny/proba"))
import proba_ubuntu  # noqa: E402

KROKI = (
    "przygotuj przerwana_i_dokonczona zamkniecie piaskownice drugi_telefon codzienne restart_uslug aktualizacje ataki"
)
KONIEC = "druga_instalacja usun_wszystko nic_nie_zostalo na_maszynie drugi_telefon_bez_okna"


@pytest.fixture
def proba(tmp_path, monkeypatch):
    """Cały scenariusz bez systemu: każdy krok tylko zapisuje, że był, a `psuje` mówi, który ma paść."""
    p = object.__new__(proba_ubuntu.ProbaUbuntu)
    p.byly, p.psuje = [], {}

    def krok(nazwa):
        def f(*a):
            p.byly.append(nazwa)
            if nazwa in p.psuje:
                raise p.psuje[nazwa]

        return f

    for n in f"{KROKI} {KONIEC} postaw dziennik".split():
        monkeypatch.setattr(p, n, krok(n), raising=False)
    return p


def test_dobra_proba_przechodzi_wszystkie_kroki_po_kolei(proba):
    proba.scenariusz()
    assert not proba.awarie and not {"postaw", "dziennik"} & set(proba.byly)
    assert list(dict.fromkeys(proba.byly)) == f"{KROKI} {KONIEC}".split()
    assert proba.byly.count("piaskownice") == 3


def test_po_awarii_ida_nastepne_kroki_a_na_koncu_jest_cala_lista(proba, capsys):
    proba.psuje = {"codzienne": RuntimeError("docker exec: nie ma"), "ataki": SystemExit("ŹLE: odmowa")}
    with pytest.raises(SystemExit) as e:
        proba.scenariusz()
    assert e.value.code == 1
    assert proba.awarie == ["codzienne: docker exec: nie ma", "ataki: ŹLE: odmowa"]
    assert {"restart_uslug", "aktualizacje", "druga_instalacja", "drugi_telefon_bez_okna"} <= set(proba.byly)
    assert proba.byly.count("postaw") == proba.byly.count("dziennik") == 2
    koniec = capsys.readouterr().out.partition("awarie: 2")[2]
    assert all(a in koniec for a in proba.awarie)


def test_bez_instalacji_nie_ma_czego_probowac(proba):
    proba.psuje = {"przerwana_i_dokonczona": SystemExit("ŹLE: kod")}
    with pytest.raises(SystemExit):
        proba.scenariusz()
    assert proba.byly == ["przygotuj", "przerwana_i_dokonczona", "dziennik"]


def test_gdy_kamil_nie_wstaje_mowi_czego_nie_sprawdzil(proba, capsys):
    proba.psuje = {"codzienne": SystemExit("a"), "postaw": SystemExit("b")}
    with pytest.raises(SystemExit):
        proba.scenariusz()
    assert "restart_uslug" not in proba.byly and "usun_wszystko" in proba.byly
    assert (
        "nie sprawdzone, bo Kamil nie wstał: restart, piaskownice po starcie, aktualizacje" in capsys.readouterr().out
    )


def test_skrypt_do_kontenera_jest_poprawny_i_mowi_o_kazdej_czesci():
    r = subprocess.run(
        [sys.executable, "-c", "import sys; compile(sys.stdin.read(), 'x', 'exec')"],
        input=proba_ubuntu.PIASKOWNICE,
        text=True,
    )  # noqa: S603
    assert not r.returncode
    czesci = {w.split(":")[0] for w in proba_ubuntu.RUSZA}
    assert czesci == {"program", "dokument", "przegladarka", "pobranie"}
    assert all(f"def {c}()" in proba_ubuntu.PIASKOWNICE for c in czesci)
