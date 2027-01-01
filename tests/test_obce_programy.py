"""Obcy programy na komputerze nie mogą zepsuć wyniku polecenia: ani uszkodzonym znakiem, ani padem sprzątania."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import openkamil
from openkamil import komputer, komputer_stan, straznik
from tests.test_komputer import baza, mac  # noqa: F401

URWANY = b"urwane-\xc5"  # początek polskiej litery bez końca, więc to nie jest UTF-8


def _bez_errors(kod: str) -> list[int]:
    """Wiersze, w których tekst z programu jest czytany bez `errors`: jeden zły bajt wywraca taki odczyt."""
    zle = []
    for w in ast.walk(ast.parse(kod)):
        if isinstance(w, ast.Call):
            klucze = {k.arg: k.value for k in w.keywords if k.arg}
            program = getattr(w.func, "attr", getattr(w.func, "id", "")) in {"run", "Popen", "check_output"}
        elif isinstance(w, ast.Dict):
            klucze = {k.value: v for k, v in zip(w.keys, w.values, strict=True) if isinstance(k, ast.Constant)}
            program = False
        else:
            continue
        tekstem = any(
            isinstance(v := klucze.get(n), ast.Constant) and v.value is True for n in ("text", "universal_newlines")
        )
        if (tekstem or program and "encoding" in klucze) and "errors" not in klucze:
            zle.append(w.lineno)
    return zle


def test_kazdy_odczyt_tekstu_z_programu_znosi_uszkodzony_znak():
    korzen = Path(openkamil.__file__).parent
    zle = [f"{p.relative_to(korzen)}:{n}" for p in korzen.rglob("*.py") for n in _bez_errors(p.read_text("utf-8"))]
    assert not zle, 'dopisz encoding="utf-8", errors="replace": ' + ", ".join(sorted(zle))


@pytest.mark.parametrize(
    "kod",
    [
        "subprocess.run(a, capture_output=True, text=True)",
        "subprocess.Popen(a, universal_newlines=True)",
        "subprocess.check_output(a, encoding='utf-8')",
        "opcje = {'env': env, 'text': True}",
    ],
)
def test_straznik_widzi_nowy_odczyt_bez_errors(kod):
    assert _bez_errors(kod) == [1]


@mac
def test_program_z_urwanym_znakiem_w_tle_nie_psuje_polecenia():
    praca = komputer.katalog("slack:T1")
    obcy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", URWANY])  # noqa: S603
    try:
        w = komputer.powloka("echo raz >> licznik; echo gotowe", praca)
    finally:
        obcy.kill()
        obcy.wait()
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "gotowe" in w.wyjscie
    assert (praca / "licznik").read_text() == "raz\n"


@mac
def test_pad_sprzatania_zostawia_prawdziwy_wynik(monkeypatch, caplog):
    prawdziwy = subprocess.run

    def bez_listy_procesow(argv, *a, **k):
        if list(argv[:2]) == ["/bin/ps", "-axwwE"]:
            raise UnicodeDecodeError("utf-8", URWANY, 7, 8, "urwany znak")
        return prawdziwy(argv, *a, **k)

    def pada(*_a, **_k):
        raise RuntimeError("sprzątanie padło")

    monkeypatch.setattr(komputer.subprocess, "run", bez_listy_procesow)
    monkeypatch.setattr(komputer_stan, "zapisz", pada)
    monkeypatch.setattr(straznik, "zwolnij", pada)
    praca = komputer.katalog("slack:T1")
    w = komputer.powloka("echo raz >> licznik; echo gotowe; exit 3", praca, stan="rozmowa")
    assert (w.kod_wyjscia, w.wyjscie.strip()) == (3, "gotowe")
    assert (praca / "licznik").read_text() == "raz\n"
    assert "sprzątanie po poleceniu: strażnik programów" in caplog.text
