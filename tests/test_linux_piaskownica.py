"""Kamil na Linuksie bez Linuksa: pamięć z cgroup i /proc, polecenie bubblewrap i zdania, gdy czegoś brakuje.

To samo na prawdziwym Linuksie sprawdzają test_komputer.py i test_komputer_siec.py."""

import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from openkamil import komputer, komputer_linux, pamiec_procesow
from openkamil.przegladarka import okno

GB = 1024**3
unix = pytest.mark.skipif(sys.platform == "win32", reason="Python na Windowsie nie ma wywołań Linuksa")


def _grupa(k: Path, plik: str, tresc: str) -> None:
    k.mkdir(parents=True, exist_ok=True)
    (k / plik).write_text(tresc)


def test_limit_kontenera_to_najnizszy_z_grup(tmp_path):
    cg, proc = tmp_path / "cgroup", tmp_path / "proc"
    assert pamiec_procesow.limit_kontenera(cg, proc) is None  # nie Linux
    _grupa(cg, "memory.max", "max\n")
    proc.write_text("0::/system.slice/kamil.service\n")
    assert pamiec_procesow.limit_kontenera(cg, proc) is None
    _grupa(cg / "system.slice", "memory.max", f"{4 * GB}\n")
    _grupa(cg / "system.slice" / "kamil.service", "memory.max", f"{6 * GB}\n")
    assert pamiec_procesow.limit_kontenera(cg, proc) == 4 * GB  # rodzic jest ciaśniejszy


def test_limit_kontenera_w_starszym_cgroup(tmp_path):
    cg, proc = tmp_path / "cgroup", tmp_path / "proc"
    proc.write_text("5:cpu,cpuacct:/docker/a\n4:memory:/docker/a\n")
    _grupa(cg / "memory", "memory.limit_in_bytes", "9223372036854771712\n")  # v1: tak wygląda brak limitu
    assert pamiec_procesow.limit_kontenera(cg, proc) is None
    _grupa(cg / "memory" / "docker" / "a", "memory.limit_in_bytes", str(2 * GB))
    assert pamiec_procesow.limit_kontenera(cg, proc) == 2 * GB


def test_program_zamkniety_z_braku_pamieci_mowi_o_tym_i_co_dalej(tmp_path):
    cg, proc = tmp_path / "cgroup", tmp_path / "proc"
    assert pamiec_procesow.zamkniete_z_braku_pamieci(cg, proc) == 0
    _grupa(cg, "memory.events", "low 0\noom 5\noom_kill 3\n")
    assert pamiec_procesow.zamkniete_z_braku_pamieci(cg, proc) == 3
    tekst = komputer.opis_wyniku(komputer.Wynik(137, "", 1.0, zamkniety_przez_system=True))
    assert "skończyła się pamięć" in tekst and "w porcjach" in tekst and "137" not in tekst


@pytest.mark.parametrize(
    ("kontener", "limit"), [(4 * GB, 3 * GB // 2), (2 * GB, GB), (16 * GB, 4 * GB), (None, 8 * GB)]
)
def test_limit_programu_z_kontenera_a_nie_z_calej_maszyny(monkeypatch, kontener, limit):
    monkeypatch.setattr(pamiec_procesow, "_fizyczna", lambda: 64 * GB)
    monkeypatch.setattr(pamiec_procesow, "limit_kontenera", lambda: kontener)
    monkeypatch.setattr(pamiec_procesow, "LINUX", True)
    assert pamiec_procesow.limit_automatyczny() == limit
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)  # na Macu bez zmian
    assert pamiec_procesow.limit_automatyczny() == 8 * GB


@unix
def test_pamiec_procesu_z_proc_bez_wspoldzielonych_plikow(tmp_path):
    k = tmp_path / "41"
    k.mkdir()
    pola = ["S", "7", "40", *["0"] * 16, "12345", "0", "100"]  # stan, rodzic, grupa … start, vsize, rss
    (k / "stat").write_text(f"41 (dziwna) nazwa) {' '.join(pola)}")
    (k / "status").write_text("VmRSS:\t9000 kB\nRssAnon:\t100 kB\nRssFile:\t8900 kB\nRssShmem:\t20 kB\nVmSwap:\t3 kB\n")
    (tmp_path / "self").mkdir()
    assert pamiec_procesow._z_proc(tmp_path) == [(41, 7, 40, 100 * os.sysconf("SC_PAGE_SIZE"))]
    assert pamiec_procesow._zajete_linux(41, 5, tmp_path) == (123 * 1024, 12345)
    assert pamiec_procesow._zajete_linux(42, 5, tmp_path) == (5, 0)


@unix
def test_przy_braku_pamieci_kamil_ustepuje_ostatni(monkeypatch):
    p = pamiec_procesow
    assert p.USTEPUJE_PROGRAM > 300 > p.USTEPUJE_ZLECENIE > p.USTEPUJE_OKNO > 0  # 300: karta Chromium, 0: Kamil
    monkeypatch.setattr(p, "LINUX", False)
    assert p.ustepujace(["/x", "a b"], 800) == ["/x", "a b"]
    monkeypatch.setattr(p, "LINUX", True)
    argv = p.ustepujace(["/bin/echo", "a b", "$HOME"], 800)
    r = subprocess.run(argv, capture_output=True, text=True, check=True)  # noqa: S603
    assert r.stdout == "a b $HOME\n"  # argumenty bez zmian, także tam, gdzie nie ma /proc


# --- filtr wywołań ----------------------------------------------------------------------------------------------------
def _wykonaj(program: bytes, arch: int, nr: int, arg0: int = 0) -> int:
    """Mały interpreter BPF: te cztery rozkazy, których używa filtr."""
    dane = struct.pack("<iIQQ", nr, arch, 0, arg0)
    a, i = 0, 0
    while True:
        kod, tak, nie, k = struct.unpack_from("<HBBI", program, i * 8)
        i += 1
        if kod == 0x20:
            a = struct.unpack_from("<I", dane, k)[0]
        elif kod == 0x06:
            return k
        else:
            i += tak if {0x15: a == k, 0x45: bool(a & k), 0x35: a >= k}[kod] else nie


@pytest.mark.parametrize(("maszyna", "arch", "i"), [("x86_64", 0xC000003E, 0), ("aarch64", 0xC00000B7, 1)])
def test_filtr_zamyka_wyjscia_i_przepuszcza_zwykla_prace(maszyna, arch, i):
    f = komputer_linux.filtr(maszyna)
    assert f and len(f) % 8 == 0
    WOLNO, NIE_WOLNO, NIE_MA, ZABIJ = 0x7FFF0000, 0x00050001, 0x00050026, 0x80000000
    for nazwa, numery in komputer_linux._WYWOLANIA.items():
        assert _wykonaj(f, arch, numery[i]) == NIE_WOLNO, nazwa
    clone = (56, 220)[i]
    assert _wykonaj(f, arch, clone, 0x01200011) == WOLNO  # zwykły fork
    assert _wykonaj(f, arch, clone, 0x10000000 | 17) == NIE_WOLNO  # nowa przestrzeń użytkowników
    assert _wykonaj(f, arch, 435) == NIE_MA
    assert _wykonaj(f, arch, (0, 63)[i]) == WOLNO  # read
    assert _wykonaj(f, 0x40000003, 0) == ZABIJ  # wywołania 32-bitowe
    assert _wykonaj(f, arch, 0x40000000 + 165) == ZABIJ  # x32


def test_nieznany_procesor_to_brak_piaskownicy_a_nie_program_bez_filtra():
    assert komputer_linux.filtr("riscv64") is None


# --- polecenie --------------------------------------------------------------------------------------------------------
@pytest.fixture
def bwrap(monkeypatch):
    monkeypatch.setattr(komputer_linux, "_bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(komputer_linux, "_wynik", None)


@unix
def test_piaskownica_daje_tylko_to_co_trzeba(tmp_path, bwrap):
    zespol = tmp_path / "dane" / "zespol"
    praca, tmp = zespol / "praca", tmp_path / "dane" / "kod-tmp" / "k1"
    for k in (praca, tmp, zespol / "umowy", zespol / "zlecenia"):
        k.mkdir(parents=True)
    (zespol / "skrot").symlink_to("/etc/shadow")
    sekret = tmp_path / "dane" / "konta"
    sekret.mkdir()
    py = Path(sys.executable)
    with komputer_linux.Piaskownica(praca, tmp, [py.parent], [py], zespol=zespol, pomijane=("praca", "zlecenia")) as p:
        a = p.argv(["/usr/bin/true"])
        assert len(p.fds) == 1
    assert p.fds == ()
    for x in ("user", "ipc", "pid", "net", "uts"):
        assert f"--unshare-{x}" in a
    assert "--die-with-parent" in a and a[a.index("--cap-drop") + 1] == "ALL" and "--seccomp" in a
    trojki = list(zip(a, a[1:], a[2:], strict=False))
    do_zapisu = {b for o, b, _ in trojki if o == "--bind"}
    assert do_zapisu == {str(praca), str(tmp)}
    assert ("--ro-bind-try", str(zespol / "umowy"), str(zespol / "umowy")) in trojki
    assert str(zespol / "zlecenia") not in a and str(sekret) not in a
    assert ("--symlink", "/etc/shadow", str(zespol / "skrot")) in trojki  # w środku prowadzi donikąd
    assert "/etc" not in a and "/etc/shadow" not in {b for o, b, _ in trojki if "bind" in o}
    assert "/usr" not in a  # bez powłoki nie ma programów systemowych
    assert not [x for x in a if x.startswith("/run/openkamil")]  # klucz do haseł serwera (klucz_serwera.py)
    assert a[-1] == "/usr/bin/true"


@unix
def test_program_ma_siec_tylko_przez_gniazdo_posrednika(tmp_path, bwrap):
    g = tmp_path / "siec.sock"
    for gniazdo in (None, g):
        with komputer_linux.Piaskownica(tmp_path, tmp_path, [], [], gniazdo=gniazdo) as p:
            a = p.argv(["/usr/bin/true"])
        assert "--unshare-net" in a and "--share-net" not in a
        assert (komputer_linux.GNIAZDO in a[: a.index("--")]) is (gniazdo is not None)
        assert a[a.index(komputer_linux._START) + 1] == ("3128" if gniazdo else "0")


def test_bez_bubblewrap_nic_nie_rusza_i_wiadomo_co_doinstalowac(tmp_path, monkeypatch):
    monkeypatch.setattr(komputer_linux, "_bwrap", lambda: None)
    monkeypatch.setattr(komputer_linux, "_wynik", None)
    assert "apt install bubblewrap" in komputer_linux.brak([], [])
    with komputer_linux.Piaskownica(tmp_path, tmp_path, [], []) as p, pytest.raises(RuntimeError, match="bubblewrap"):
        p.argv(["/usr/bin/true"])


@unix
def test_brak_zgody_serwera_mowi_co_dalej_i_sprawdza_od_nowa(monkeypatch, bwrap):
    wyniki = iter([subprocess.CompletedProcess([], 1, "", "bwrap: No permissions to create new namespace"), None])
    monkeypatch.setattr(
        komputer_linux.subprocess, "run", lambda *a, **k: next(wyniki) or subprocess.CompletedProcess([], 0, "", "")
    )
    monkeypatch.setattr(komputer_linux, "filtr", lambda maszyna=None: b"")
    zdanie = komputer_linux.brak([], [])
    assert "No permissions" in zdanie and "seccomp" in zdanie and "Co dalej" in zdanie
    assert komputer_linux.brak([], []) == zdanie  # przez chwilę bez kolejnej próby
    monkeypatch.setattr(komputer_linux, "PROBA_CO_S", -1.0)
    assert komputer_linux.brak([], []) == ""
    monkeypatch.setattr(komputer_linux.ustawienia(), "wlasny_serwer", True)
    zdanie = komputer_linux._bez_zgody("x")  # człowiek nie ma naszego repozytorium, ma polecenie
    assert "sudo openkamil status" in zdanie and "deploy/" not in zdanie


@unix
def test_przegladarka_na_linuksie_z_path_a_bez_niej_jasne_zdanie(monkeypatch):
    monkeypatch.setattr(pamiec_procesow, "LINUX", True)
    monkeypatch.setattr(okno.shutil, "which", lambda n: "/usr/bin/chromium" if n == "chromium" else None)
    assert okno.znajdz() == Path("/usr/bin/chromium")
    monkeypatch.setattr(okno.shutil, "which", lambda n: None)
    assert okno.znajdz() is None and "chromium" in okno.brak_przegladarki()
