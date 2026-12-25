"""procesy.py: na Macu i Linuksie prawdziwe programy, Windows z podstawionym systemem."""

import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from openkamil import procesy

Z_DZIECKIEM = "import subprocess,sys,time;d=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(d.pid,flush=True);time.sleep(60)"


@pytest.mark.skipif(sys.platform == "win32", reason="grupy i sygnały")
def test_na_macu_i_linuksie_konczy_program_razem_z_dzieckiem():
    p = procesy.uruchom([sys.executable, "-c", Z_DZIECKIEM], stdout=subprocess.PIPE, text=True)
    dziecko = int(p.stdout.readline())
    procesy.zakoncz(p)
    assert p.wait(5) != 0
    p.stdout.close()
    for _ in range(50):
        ps = ["/bin/ps", "-o", "stat=", "-p", str(dziecko)]
        stan = subprocess.run(ps, capture_output=True, text=True).stdout.strip()  # noqa: S603
        if not stan or stan.startswith("Z"):
            break
        time.sleep(0.1)
    else:
        raise AssertionError("dziecko nadal działa")
    procesy.zakoncz(p)  # drugi raz: nie ma już czego kończyć


def test_wykonaj_oddaje_wyjscie_i_kod():
    w = procesy.wykonaj(
        [sys.executable, "-c", "import sys;print(sys.stdin.read()[::-1]);sys.exit(3)"], 20, wejscie="abc", text=True
    )
    assert (w.stdout.strip(), w.returncode) == ("cba", 3)


def test_wykonaj_po_czasie_nie_czeka_na_dziecko_trzymajace_wyjscie():
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        procesy.wykonaj([sys.executable, "-c", Z_DZIECKIEM], 1)
    assert time.monotonic() - start < 15


class System:
    """Zapisuje, o co prosiliśmy Windowsa."""

    def __init__(self, *, brak_zadan=False, brak_przypisania=False):
        self.co, self.brak_zadan, self.brak_przypisania, self.zywe = [], brak_zadan, brak_przypisania, [77]
        self.nr = 0

    def zadanie(self, pamiec):
        if self.brak_zadan:
            raise OSError("polityka firmy")
        self.nr += 1
        self.co.append(("zadanie", self.nr, pamiec))
        return self.nr

    def przypisz(self, z, proces):
        if self.brak_przypisania:
            raise OSError("nie")
        self.co.append(("przypisz", z, proces))

    def wznow(self, proces):
        self.co.append(("wznow", proces))
        return True

    def zakoncz(self, z):
        self.co.append(("zakoncz", z))
        return True

    def zamknij(self, z):
        self.co.append(("zamknij", z))

    def zwolnij(self, z):
        self.co.append(("zwolnij", z))

    def pidy(self, z):
        return self.zywe

    def szczyt(self, z):
        return 900

    def pamiec(self, pid):
        return 100


class Proces:
    _handle = 5

    def __init__(self, argv, **kw):
        self.argv, self.kw, self.pid, self.returncode = argv, kw, 77, None

    def poll(self):
        return self.returncode


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(procesy, "NA_WINDOWS", True)
    monkeypatch.setattr(procesy, "_zadania", {})
    monkeypatch.setattr(procesy.subprocess, "Popen", Proces)
    zabite = []
    monkeypatch.setattr(procesy.subprocess, "run", lambda argv, **kw: zabite.append(argv))

    def ustaw(**kw):
        s = System(**kw)
        monkeypatch.setattr(procesy, "_system", s)
        return s, zabite

    return ustaw


def test_program_wchodzi_do_zadania_zanim_ruszy(windows):
    s, zabite = windows()
    p = procesy.uruchom(["claude"], pamiec=2048, cwd="C:/Zażółć gęślą")
    assert s.co == [("zadanie", 1, 2048), ("przypisz", 1, 5), ("wznow", 5)]
    assert p.kw["creationflags"] == 0x4 | 0x200 | 0x08000000 and p.kw["cwd"] == "C:/Zażółć gęślą"
    assert "start_new_session" not in p.kw and "preexec_fn" not in p.kw
    assert procesy.pidy(77) == [77] and procesy.pamiec(77) == 100 and procesy.szczyt_pamieci(77) == 900
    procesy.zakoncz(p)
    assert s.co[-2:] == [("zakoncz", 1), ("zamknij", 1)] and not zabite


@pytest.mark.parametrize("co", ["brak_zadan", "brak_przypisania"])
def test_bez_zadania_zostaje_taskkill_na_cale_drzewo(windows, co):
    s, zabite = windows(**{co: True})
    p = procesy.uruchom(["claude"])
    wstrzymany = bool(p.kw["creationflags"] & 0x4)
    assert wstrzymany is (("wznow", 5) in s.co)  # wstrzymany program zawsze rusza
    procesy.zakoncz(p)
    assert zabite[0][0].endswith("taskkill.exe") and zabite[0][1:] == ["/T", "/F", "/PID", "77"]


def test_prosba_o_koniec_nie_zamyka_zadania(windows):
    s, zabite = windows()
    p = procesy.uruchom(["claude"])
    procesy.zakoncz(p, twardo=False)
    assert zabite[0][1:] == ["/T", "/PID", "77"] and ("zakoncz", 1) not in s.co
    procesy.zakoncz(p)
    assert ("zakoncz", 1) in s.co


def test_skonczony_program_zostawia_otwarte_okna(windows):
    s, _ = windows()
    p = procesy.uruchom(["claude"])
    procesy.zwolnij(p)
    assert ("zwolnij", 1) not in s.co  # jeszcze pracuje
    p.returncode = 0
    procesy.zwolnij(p)
    assert s.co[-1] == ("zwolnij", 1) and not procesy._zadania


def test_puste_zadania_znikaja_a_nieznany_stan_zostaje(windows):
    s, _ = windows()
    procesy.uruchom(["a"])
    procesy._zadania = {1: procesy._zadania[77]}
    s.zywe = None
    procesy.uruchom(["b"])
    assert ("zamknij", 1) not in s.co
    s.zywe = []
    procesy.uruchom(["c"])
    assert ("zamknij", 1) in s.co


def test_ten_sam_numer_nowego_programu(windows):
    s, _ = windows()
    procesy.uruchom(["a"])
    procesy.uruchom(["b"])
    assert ("zwolnij", 1) in s.co and procesy._zadania[77][0] == 2


def exe(sciezka, okna):
    """Początek pliku .exe: program okienkowy albo konsolowy."""
    sciezka.parent.mkdir(exist_ok=True)
    naglowek = b"MZ".ljust(0x3C, b"\0") + (0x80).to_bytes(4, "little")
    rodzaj = (2 if okna else 3).to_bytes(2, "little")
    sciezka.write_bytes(naglowek.ljust(0x80, b"\0") + b"PE\0\0" + bytes(20 + 68) + rodzaj)
    return str(sciezka)


def test_koniec_kamila_zostawia_programy_czlowieka(monkeypatch, tmp_path):
    konsola, excel = exe(tmp_path / "claude.exe", False), exe(tmp_path / "EXCEL.EXE", True)
    chrome, conhost = exe(tmp_path / "chrome.exe", True), exe(tmp_path / "conhost.exe", True)
    nasz = exe(tmp_path / "programy" / "okno.exe", True)
    ja = 1000
    programy = {  # pid: (rodzic, plik, kiedy ruszył, wiersz polecenia)
        ja: (1, konsola, 10, ""),
        11: (ja, konsola, 20, ""),  # claude w zadaniu 1, a w nim Excel człowieka i pomocnik Excela
        12: (11, excel, 30, "EXCEL.EXE C:\\dane\\raport.xlsx"),
        13: (12, konsola, 40, ""),
        14: (11, conhost, 21, ""),
        21: (ja, konsola, 20, ""),  # codex w zadaniu 2, sam ze sobą
        31: (ja, chrome, 20, "chrome.exe --user-data-dir=C:\\dane\\przegladarka"),  # przeglądarka Kamila poza zadaniem
        32: (31, chrome, 21, "chrome.exe --type=renderer"),
        33: (31, excel, 50, "EXCEL.EXE"),  # plik otwarty z niej przez człowieka
        41: (ja, excel, 20, "notepad.exe"),  # program człowieka uruchomiony wprost przez Kamila
        51: (ja, nasz, 20, ""),  # okienkowy, ale z folderu programów Kamila
        61: (ja, konsola, 5, ""),  # starszy niż Kamil: jego numer należał kiedyś do kogoś innego
        99: (1, konsola, 1, ""),
    }
    zadania, zwolnione, zabite = {1: [11, 12, 13, 14], 2: [21], 3: None}, [], []
    s = SimpleNamespace(
        rodzice=lambda: {p: x[0] for p, x in programy.items()},
        plik=lambda p: programy[p][1],
        start=lambda p: programy[p][2],
        polecenie=lambda p: programy[p][3],
        pidy=zadania.get,
        zwolnij=zwolnione.append,
    )
    monkeypatch.setattr(procesy, "NA_WINDOWS", True)
    monkeypatch.setattr(procesy, "_system", s)
    monkeypatch.setattr(procesy, "_zadania", {11: (1, None)})
    monkeypatch.setattr(procesy, "inne_zadania", {2, 3})
    monkeypatch.setattr(procesy.os, "getpid", lambda: ja)
    monkeypatch.setattr(procesy.os, "kill", lambda pid, _: zabite.append(pid))
    monkeypatch.setenv("OPENKAMIL_KATALOG_CLI", str(tmp_path / "programy"))
    procesy.zakoncz_swoje()
    assert sorted(zabite) == [11, 14, 31, 32, 51]  # 21 zamknie system razem z zadaniem 2
    assert zwolnione == [1]


def test_program_zamkniety_do_odczytu_jest_czlowieka(monkeypatch):
    def otworz(*_):
        raise PermissionError

    monkeypatch.setattr("builtins.open", otworz)
    wynik = procesy._okienkowy(r"C:\Program Files\WindowsApps\Notatnik\Notepad.exe")
    monkeypatch.undo()
    assert wynik and not procesy._okienkowy(None)


def test_uklad_struktur_windowsa():
    """Rozmiary z nagłówków Windowsa dla 64 bitów: pomyłka w polu psuje wszystkie limity po cichu."""
    import ctypes

    assert ctypes.sizeof(procesy._Podstawowe) == 64
    assert ctypes.sizeof(procesy._Rozszerzone) == 144
    assert ctypes.sizeof(procesy._Pamiec) == 80
