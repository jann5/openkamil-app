"""Próba na zainstalowanej aplikacji „praca człowieka zostaje po zamknięciu” ma padać, gdy praca znika."""

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

DESKTOP = Path(__file__).parents[1] / "desktop"


def modul(nazwa):
    spec = importlib.util.spec_from_file_location(nazwa, DESKTOP / f"{nazwa}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Ekran:
    """Notatnik na niby: każde otwarcie to nowe okno, a pisanie trafia do okna z przodu."""

    def __init__(self, jedno_okno=False, zapisuje=None):
        self.okna, self.jedno_okno, self.zapisuje = {}, jedno_okno, zapisuje

    def _nowe(self, tytul):
        pid = 100 if self.jedno_okno else 100 + len(self.okna)
        self.okna.pop(pid, None)
        self.okna[pid] = [tytul, ""]

    def otworz_program(self, _nazwa):
        self._nowe("Bez tytułu")

    def otworz_plik(self, plik):
        self._nowe(plik.name)

    def pid_aplikacji(self, _nazwa):
        return next(reversed(self.okna), None)

    def otwarte_okna(self):
        return [t for t, _ in self.okna.values()]

    def drzewo(self, pid):
        tytul, tekst = self.okna[pid]
        return tytul, [SimpleNamespace(wartosc=tekst)]

    def wpisz(self, tekst):
        self.okna[self.pid_aplikacji("")][1] = tekst
        if self.zapisuje:
            self.zapisuje.write_text(tekst, "utf-8")


@pytest.mark.parametrize("jedno_okno, ile", [(False, 2), (True, 1)])
def test_brak_programu_albo_tekstu_jest_bledem(tmp_path, jedno_okno, ile):
    m, e, otwarte = modul("sprawdz_notatnik"), Ekran(jedno_okno), []
    m.otworz(e, tmp_path, otwarte)
    assert len(otwarte) == ile
    assert m.sprawdz(e, otwarte, list(e.okna)) == []
    zniknely = m.sprawdz(e, otwarte, [])
    assert len(zniknely) == ile and all("zniknął" in z for z in zniknely)
    e.okna[otwarte[-1]["pid"]][1] = ""
    assert len(m.sprawdz(e, otwarte, list(e.okna))) == 1


def test_proba_nie_pisze_w_cudzym_oknie_i_widzi_zapis(tmp_path):
    m, e = modul("sprawdz_notatnik"), Ekran()
    e.otworz_program("Notatnik")
    with pytest.raises(m.Zle, match="już działa"):
        m.otworz(e, tmp_path, [])
    with pytest.raises(m.Zle, match="zapisał się"):
        m.otworz(Ekran(zapisuje=tmp_path / "Oferta żółta.txt"), tmp_path, [])


@pytest.mark.skipif(sys.platform != "win32", reason="rodzica procesu wybiera się tylko na Windowsie")
def test_program_staje_pod_wskazanym_rodzicem(tmp_path):
    """Bez tego próba nie widziałaby zamykania „z całym drzewem”: Notatnik nie należałby do serwera."""
    m, wynik = modul("sprawdz_instalacje"), tmp_path / "wynik żółty.txt"
    python = sys._base_executable  # ten ze środowiska tylko uruchamia właściwego, więc stałby pomiędzy
    rodzic = subprocess.Popen([python, "-c", "import time; time.sleep(60)"])  # noqa: S603
    kod = "import os,sys; open(sys.argv[1],'w',encoding='utf-8').write(f\"{os.getppid()} {os.environ['PROBA']}\")"
    try:
        pid = m._jako_dziecko(rodzic.pid, [python, "-c", kod, str(wynik)], {**os.environ, "PROBA": "gęś"})
        assert pid
        koniec = time.monotonic() + 30
        while time.monotonic() < koniec and not (wynik.is_file() and wynik.stat().st_size):
            time.sleep(0.2)
        assert wynik.read_text("utf-8").split() == [str(rodzic.pid), "gęś"]
    finally:
        rodzic.kill()
