"""`PtyLogin.cancel()` nigdy nie wisi: proces odbiera jedno miejsce, z limitem czasu, bez wyścigu wątków."""

import os
import sys
import tempfile
import threading
import time

import pytest
from helpers import w_limicie

from openkamil.providers import login

pytestmark = pytest.mark.skipif(login.NA_WINDOWS, reason="pseudoterminal przez pty.fork")

SPI = [sys.executable, "-c", "import time; time.sleep(60)"]


def uruchom(argv=SPI) -> login.PtyLogin:
    lg = login.PtyLogin(argv, dict(os.environ), tempfile.gettempdir())
    lg.start()
    return lg


def odebrany(pid: int) -> bool:
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return bool(done)


def czekaj_na_odbior_w_tle(limit: float = 10) -> None:
    koniec = time.monotonic() + limit
    while time.monotonic() < koniec and any(t.name == "logowanie-odbior" for t in threading.enumerate()):
        time.sleep(0.05)


@w_limicie(30)
def test_cancel_konczy_proces_i_go_odbiera():
    lg = uruchom()
    pid = lg.pid
    start = time.monotonic()
    lg.cancel()
    assert time.monotonic() - start < login.LIMIT_ZAMKNIECIA_S
    assert lg.pid is None and lg.fd is None and lg.rc is not None
    with pytest.raises(ChildProcessError):  # nie został zombie
        os.waitpid(pid, os.WNOHANG)
    lg.cancel()  # drugi raz: nic się nie dzieje


@w_limicie(30)
def test_cancel_nie_wisi_gdy_proces_nie_schodzi(monkeypatch):
    """Jak na runnerze: proces nie daje się odebrać. `cancel()` wraca po limicie, resztę robi wątek w tle."""
    monkeypatch.setattr(login, "LIMIT_ZAMKNIECIA_S", 0.3)
    prawdziwy = os.waitpid
    zablokuj = threading.Event()
    zablokuj.set()

    def waitpid(pid, opcje):
        assert opcje & os.WNOHANG, "waitpid bez WNOHANG może zawisnąć"
        return (0, 0) if zablokuj.is_set() else prawdziwy(pid, opcje)

    monkeypatch.setattr(login.os, "waitpid", waitpid)
    lg = uruchom()
    pid = lg.pid
    start = time.monotonic()
    lg.cancel()
    assert time.monotonic() - start < 3
    assert lg.pid is None and lg.rc is not None
    assert any(t.name == "logowanie-odbior" for t in threading.enumerate())
    zablokuj.clear()
    czekaj_na_odbior_w_tle()
    assert odebrany(pid)


@w_limicie(30)
def test_cancel_gdy_proces_odebrano_gdzie_indziej(monkeypatch):
    lg = uruchom()
    pid = lg.pid

    def waitpid(_pid, _opcje):
        raise ChildProcessError

    monkeypatch.setattr(login.os, "waitpid", waitpid)
    lg.cancel()
    assert lg.pid is None and lg.rc == -1
    monkeypatch.undo()
    koniec = time.monotonic() + 5
    while not odebrany(pid) and time.monotonic() < koniec:
        time.sleep(0.02)


@w_limicie(30)
def test_cancel_i_status_z_wielu_watkow_naraz():
    """Panel pyta o status, a w tym czasie zamykamy logowanie: nikt nie czeka bez końca, proces odebrany raz."""
    for _ in range(5):
        lg = uruchom()
        pid = lg.pid
        stop = threading.Event()

        def pytaj(lg=lg, stop=stop):
            while not stop.is_set():
                lg._reap()

        pytajace = [threading.Thread(target=pytaj, daemon=True) for _ in range(3)]
        zamykajace = [threading.Thread(target=lg.cancel, daemon=True) for _ in range(3)]
        for t in pytajace + zamykajace:
            t.start()
        for t in zamykajace:
            t.join(login.LIMIT_ZAMKNIECIA_S + 2)
            assert not t.is_alive()
        stop.set()
        for t in pytajace:
            t.join(2)
        assert lg.pid is None and lg.fd is None
        assert odebrany(pid)


@w_limicie(30)
def test_cancel_proces_zasypujacy_terminal_wyjsciem():
    """Proces, który cały czas pisze do pseudoterminalu (nikt nie czyta): zamknięcie i tak wraca w limicie."""
    lg = uruchom([sys.executable, "-c", "import sys\nwhile True: sys.stdout.write('x' * 4096)"])
    pid = lg.pid
    time.sleep(0.3)
    start = time.monotonic()
    lg.cancel()
    assert time.monotonic() - start < login.LIMIT_ZAMKNIECIA_S + 1
    czekaj_na_odbior_w_tle()
    assert odebrany(pid)
