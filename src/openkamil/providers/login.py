"""Logowanie użytkownika przez pseudoterminal. Kod z przeglądarki trafia prosto do procesu CLI.

Nasz kod: (1) uruchamia `login` dostawcy w katalogu konta, (2) wyciąga z wyjścia adres do otwarcia,
(3) przekazuje kod wpisany przez użytkownika do procesu i niczego nie zapisuje. Nie czyta plików poświadczeń.

macOS i Linux: `pty.fork`. Windows: ConPTY przez pywinpty (wyjście czyta osobny wątek, bo odczyt tam blokuje).
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import sys
import threading
import time

from openkamil import procesy

NA_WINDOWS = sys.platform == "win32"
if not NA_WINDOWS:
    import pty
    import select

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_URL = re.compile(r"https://[^\s\"'<>]+")
_LONG = re.compile(r"[A-Za-z0-9_\-\.]{24,}")
# „That doesn't look like the full code” i „That code wasn't accepted”: słowa Claude od wersji 2.1.355.
_ODRZUCONY = re.compile(r"invalid|incorrect|try again|expired|full code|wasn.t accepted", re.I)
_KOD_URZADZENIA = re.compile(r"\b[A-Z0-9]{4,6}-[A-Z0-9]{4,6}\b")
PONOW_ENTER_S = 2.0
CZEKA_NA_KONIEC_S = 1.5  # po odmowie: czy CLI czeka na kolejny kod, czy właśnie się kończy
LIMIT_ZAMKNIECIA_S = 5.0  # tyle `cancel()` czeka na koniec procesu; dłużej odbiera go wątek w tle
LIMIT_ODBIORU_W_TLE_S = 120.0


def _odbierz_w_tle(pid: int) -> None:
    """Proces, który nie zszedł w limicie `cancel()`: odbiera go wątek w tle, żeby nie został zombie. Nigdy nie
    czeka bez limitu (waitpid z WNOHANG co chwilę)."""

    def odbieraj() -> None:
        koniec = time.monotonic() + LIMIT_ODBIORU_W_TLE_S
        while time.monotonic() < koniec:
            try:
                done, _ = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                return
            if done:
                return
            time.sleep(0.5)

    threading.Thread(target=odbieraj, daemon=True, name="logowanie-odbior").start()


class PtyLogin:
    def __init__(self, argv: list[str], env: dict[str, str], cwd: str, menu: str = ""):
        self.argv, self.env, self.cwd = argv, env, cwd
        self.menu = re.sub(r"\W", "", menu)  # tytuł i pierwsza pozycja, którą zatwierdza `wait_for_url`
        self.pid: int | None = None
        self.fd: int | None = None
        self._buf = ""
        self.url: str | None = None
        self._znacznik = 0  # początek wyjścia po ostatnim wysłanym kodzie
        self.rc: int | None = None  # kod wyjścia po zakończeniu procesu
        # Wyjście i `waitpid` czyta kilka wątków naraz (odpytywanie statusu przez panel i oczekiwanie na wynik kodu).
        self._lock = threading.RLock()
        self._win = None  # proces pywinpty (tylko Windows)

    def start(self) -> None:
        if NA_WINDOWS:
            return self._start_windows()
        pid, fd = pty.fork()
        if pid == 0:  # dziecko
            try:
                os.umask(0o077)
                os.chdir(self.cwd)
                os.execvpe(self.argv[0], self.argv, self.env)  # noqa: S606  (argv z adaptera, środowisko z allowlisty)
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd

    def _start_windows(self) -> None:
        from winpty import PtyProcess, WinptyError  # tylko Windows

        # Szeroki terminal: adres logowania nie łamie się na kilka linii.
        try:
            self._win = PtyProcess.spawn(self.argv, cwd=self.cwd, env=self.env, dimensions=(40, 2000))
        except WinptyError as e:  # zwykły Exception z numerem błędu tylko w treści
            raise OSError(f"Windows nie uruchomił programu: {e}") from e
        self.pid = self._win.pid
        threading.Thread(target=self._czytaj_windows, args=(self._win,), daemon=True, name="logowanie").start()

    def _czytaj_windows(self, proc) -> None:
        while True:
            try:
                kawalek = proc.read(4096)
            except (EOFError, OSError):
                return
            if not kawalek:
                if not proc.isalive():
                    return
                time.sleep(0.05)
                continue
            with self._lock:
                self._buf += _ANSI.sub("", kawalek).replace("\r", "")

    def _pump(self, timeout: float) -> None:
        if NA_WINDOWS:  # wyjście dopisuje wątek czytający
            time.sleep(min(timeout, 0.2))
            return
        with self._lock:
            if self.fd is None:  # po anulowaniu
                return
            try:
                r, _, _ = select.select([self.fd], [], [], timeout)
                if r:
                    chunk = os.read(self.fd, 4096)
                    self._buf += _ANSI.sub("", chunk.decode("utf-8", "replace")).replace("\r", "")
            except (OSError, ValueError):
                return

    def _reap(self) -> int | None:
        """Kod wyjścia, jeśli proces już się zakończył (None: nadal działa). Bezpieczne przy wielu wątkach."""
        with self._lock:
            if self.pid is None:
                return self.rc
            if NA_WINDOWS:
                if self._win is None or self._win.isalive():
                    return None
                self.pid, self.rc = None, self._win.exitstatus if self._win.exitstatus is not None else -1
                return self.rc
            try:
                done, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:  # już odebrany gdzie indziej
                self.pid, self.rc = None, -1 if self.rc is None else self.rc
                return self.rc
            if done:
                self.pid, self.rc = None, os.waitstatus_to_exitcode(status)
                return self.rc
            return None

    def wait_for_url(self, timeout: float = 20) -> str | None:
        end, enter_od = time.time() + timeout, 0.0
        while time.time() < end and self.url is None:
            self._pump(0.2)
            # Ten sam Enter drugi raz po chwili: program rysuje menu, zanim zacznie czytać klawisze.
            if self.menu and time.time() > enter_od and self.menu in re.sub(r"\W", "", self._buf):
                self._enter()
                enter_od = time.time() + PONOW_ENTER_S
            m = _URL.search(self._buf)
            if m:
                self.url = m.group(0).rstrip(".,)")
        return self.url

    def _enter(self) -> None:
        with contextlib.suppress(EOFError, OSError):
            if NA_WINDOWS:
                self._win.write("\r")
            elif self.fd is not None:
                os.write(self.fd, b"\r")

    def device_code(self) -> str | None:
        """Jednorazowy kod urządzenia, który CLI pokazuje do wpisania na stronie dostawcy (Codex: `login --device-auth`).
        To kod do pokazania człowiekowi (wygasa po kilkunastu minutach), nie poświadczenie."""
        m = _KOD_URZADZENIA.search(_URL.sub("", self._buf))
        return m.group(0) if m else None

    def submit_code(self, code: str) -> None:
        """Przekazuje kod do CLI. Kod nie jest przechowywany ani logowany. Gdy CLI zdążyło się skończyć, nic nie robi:
        kod wyjścia poda `wait_result`."""
        self._pump(0)
        self._znacznik = len(self._buf)
        if NA_WINDOWS:
            with contextlib.suppress(EOFError, OSError):
                self._win.write(code.strip() + "\r")  # klawisz Enter; „\n” po nim byłoby drugim, pustym kodem
        elif self.fd is not None:
            with contextlib.suppress(OSError):
                os.write(self.fd, (code.strip() + "\n").encode())
        del code

    def wait_result(self, timeout: float = 30) -> tuple[str, int | None]:
        """Czeka na skutek wysłanego kodu: ("zakonczone", kod_wyjscia), ("odrzucony", None) albo ("czas", None).
        Część CLI (Claude) po złym kodzie nie kończy się, tylko pisze „Invalid code” i czeka na kolejny."""
        end = time.time() + timeout
        while time.time() < end:
            self._pump(0.2)
            rc = self._reap()
            if rc is not None:
                self._pump(0.2)
                return "zakonczone", rc
            if self.kod_odrzucony():
                # Po niektórych odmowach CLI kończy pracę: kolejny kod nie miałby kto przyjąć.
                rc = self.wait_done(CZEKA_NA_KONIEC_S)
                return ("odrzucony", None) if rc is None else ("zakonczone", rc)
        return "czas", None

    def kod_odrzucony(self) -> bool:
        """Czy po ostatnim wysłanym kodzie CLI napisało, że go nie przyjmuje."""
        return _ODRZUCONY.search(self._buf[self._znacznik :]) is not None

    def skonczone(self) -> bool:
        """Czy program logowania już się zakończył. Nie czeka."""
        return self._reap() is not None

    def wait_done(self, timeout: float = 30) -> int | None:
        end = time.time() + timeout
        while time.time() < end:
            self._pump(0.2)
            rc = self._reap()
            if rc is not None:
                self._pump(0.2)
                return rc
        return None

    def safe_tail(self, n: int = 400) -> str:
        """Fragment wyjścia do panelu: adres i długie ciągi podobne do tokenów są zamaskowane."""
        t = _URL.sub("<adres>", self._buf)
        t = _LONG.sub("<ukryte>", t)
        return t[-n:]

    def cancel(self) -> None:
        """Kończy logowanie i zamyka pseudoterminal. Nigdy nie wisi: czeka na proces najwyżej LIMIT_ZAMKNIECIA_S.

        Proces odbiera tylko `_reap` (jedno miejsce, pod blokadą), więc nie ma wyścigu z innym wątkiem, który
        akurat sprawdza status. Pseudoterminal zamykamy przed czekaniem: na macOS proces z nieodczytanym wyjściem w
        pseudoterminalu potrafi utknąć przy wyjściu, dopóki druga strona jest otwarta."""
        with self._lock:
            if NA_WINDOWS:
                if self._win is not None and self._win.isalive():
                    # Z dziećmi: program z npm to skrypt, a loguje dopiero to, co on uruchomi. Przeglądarka zostaje.
                    procesy.zakoncz_bez_okien(self._win.pid)
                    try:
                        self._win.terminate(force=True)
                    except OSError:
                        pass
                self.pid = None
                return
            pid = self.pid
            if pid:
                try:
                    os.killpg(pid, signal.SIGKILL)  # pty.fork robi z dziecka lidera sesji: grupa to też jego dzieci
                except OSError:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
                self.fd = None
        if not pid:
            return
        koniec = time.monotonic() + LIMIT_ZAMKNIECIA_S
        while self._reap() is None and time.monotonic() < koniec:
            time.sleep(0.02)
        with self._lock:
            if self.pid is not None:  # nie zszedł w limicie: nie blokujemy, odbierze go wątek w tle
                _odbierz_w_tle(self.pid)
                self.pid, self.rc = None, -signal.SIGKILL
