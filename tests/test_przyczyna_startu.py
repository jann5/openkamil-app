"""Kamil nie wystartował: prawdziwy proces serwera na zepsutych danych kończy się kodem, który aplikacja rozumie."""

# ruff: noqa: S603, S607 (stałe polecenia testu)
import errno
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.script import ScriptDirectory

from openkamil import kopia_danych
from openkamil import przyczyna_startu as ps
from openkamil.config import ustawienia

MIGRACJE = Path(__file__).parents[1] / "migrations"


def _wolny_port():
    with socket.create_server(("127.0.0.1", 0)) as s:
        return s.getsockname()[1]


def _serwer(katalog, port):
    env = os.environ | {
        "OPENKAMIL_KATALOG_DANYCH": str(katalog),
        "OPENKAMIL_BAZA_URL": f"sqlite:///{katalog}/openkamil.db",
    }
    polecenie = [sys.executable, "-m", "openkamil", "serwer", "--port", str(port)]
    return subprocess.run(polecenie, env=env, cwd=katalog, capture_output=True, text=True, timeout=60)


def test_dane_z_nowszej_wersji_zostaja_nietkniete(tmp_path):
    with sqlite3.connect(tmp_path / "openkamil.db") as b:
        b.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        b.execute("INSERT INTO alembic_version VALUES ('9999_z_przyszlosci')")
    b.close()
    w = _serwer(tmp_path, _wolny_port())
    assert w.returncode == ps.KODY["nowsze_dane"], w.stderr
    assert ps.OPISY["nowsze_dane"] in w.stderr
    with sqlite3.connect(tmp_path / "openkamil.db") as b:
        assert b.execute("SELECT version_num FROM alembic_version").fetchall() == [("9999_z_przyszlosci",)]
        assert b.execute("SELECT count(*) FROM sqlite_master").fetchone() == (1,)
    b.close()


def test_uszkodzone_dane(tmp_path):
    (tmp_path / "openkamil.db").write_bytes(b"to nie jest baza" * 500)
    w = _serwer(tmp_path, _wolny_port())
    assert w.returncode == ps.KODY["uszkodzone_dane"], w.stderr
    assert (tmp_path / "openkamil.db").read_bytes() == b"to nie jest baza" * 500


def test_zajety_port_nie_rusza_danych(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as s:
        w = _serwer(tmp_path, s.getsockname()[1])
    assert w.returncode == ps.KODY["zajety_port"], w.stderr
    assert not (tmp_path / "openkamil.db").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="mały dysk z hdiutil")
@pytest.mark.parametrize(("uklad_plikow", "rozmiar"), [("HFS+", "2m"), ("APFS", "150m")])
def test_pelny_dysk(monkeypatch, tmp_path, uklad_plikow, rozmiar):
    obraz, dysk = tmp_path / "maly.dmg", tmp_path / "dysk"
    subprocess.run(
        ["hdiutil", "create", "-quiet", "-size", rozmiar, "-fs", uklad_plikow, "-volname", "ok-maly", obraz], check=True
    )
    subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", dysk, obraz], check=True)
    try:
        try:
            with open(dysk / "duzy", "wb", buffering=0) as f:
                while True:
                    f.write(b"x" * 65536)
        except OSError as e:
            assert e.errno == errno.ENOSPC
        w = _serwer(dysk, _wolny_port())
        assert w.returncode == ps.KODY["brak_miejsca"], w.stderr
        # Większy pełny dysk APFS podaje ponad 20 MB wolnego, choć nic się na nim nie zapisze.
        monkeypatch.setattr(ps, "ustawienia", lambda: SimpleNamespace(katalog_danych=dysk))
        monkeypatch.setattr(ps.shutil, "disk_usage", lambda _p: SimpleNamespace(free=10**9))
        assert ps._malo_miejsca()
        (dysk / "duzy").unlink()
        assert not ps._malo_miejsca()
        assert [p.name for p in dysk.iterdir() if p.name.startswith("tmp")] == []
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", "-force", dysk], check=True)


def test_nieznany_blad_idzie_dalej_bez_zmian(monkeypatch):
    monkeypatch.setattr(ps, "_malo_miejsca", lambda: False)

    @ps.z_przyczyna
    def serwer(_host, _port):
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(sqlite3.OperationalError):
        serwer("127.0.0.1", _wolny_port())


def test_nieudana_zmiana_ukladu_jest_powodem_tylko_gdy_baza_zostala_w_starym(monkeypatch, tmp_path):
    baza = tmp_path / "openkamil.db"
    with sqlite3.connect(baza) as b:
        b.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        b.execute("INSERT INTO alembic_version VALUES ('0001')")
    b.close()
    monkeypatch.setattr(kopia_danych, "_baza", lambda: baza)
    trwa = ustawienia().katalog_danych / kopia_danych.TRWA
    trwa.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(ps, "_malo_miejsca", lambda: False)

    def przyczyna(e: Exception, *, zmien: bool = False) -> str | None:
        with pytest.raises(Exception) as w, kopia_danych.zmiana_ukladu(MIGRACJE):  # noqa: PT011, PT012
            assert trwa.exists()
            if zmien:
                with sqlite3.connect(baza) as b:
                    b.execute("UPDATE alembic_version SET version_num='0002'")
                b.close()
            raise e
        assert not trwa.exists()
        return ps.przyczyna(w.value)

    assert przyczyna(RuntimeError("zła migracja")) == "migracja"
    assert przyczyna(OSError(errno.ENOSPC, "pełny")) == "brak_miejsca"  # znany powód ma pierwszeństwo
    assert przyczyna(RuntimeError("w połowie"), zmien=True) is None  # nie wiemy, co zostało: decyduje kopia


def test_slad_migracji_jest_tylko_gdy_uklad_ma_sie_zmienic(monkeypatch, tmp_path):
    monkeypatch.setattr(kopia_danych, "_baza", lambda: tmp_path / "openkamil.db")
    trwa = ustawienia().katalog_danych / kopia_danych.TRWA
    trwa.parent.mkdir(parents=True, exist_ok=True)
    for uklad, slad in ((None, False), ({"0001"}, True), (set(ScriptDirectory(str(MIGRACJE)).get_heads()), False)):
        monkeypatch.setattr(kopia_danych, "_uklad", lambda _b, u=uklad: u)
        (tmp_path / "openkamil.db").touch()
        trwa.touch()  # został po zaniku prądu
        with kopia_danych.zmiana_ukladu(MIGRACJE):
            assert trwa.exists() is slad
        assert not trwa.exists()
