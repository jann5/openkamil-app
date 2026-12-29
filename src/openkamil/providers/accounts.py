"""Konta i izolacja. Jedno konto = jeden katalog domowy dostawcy, dostępny tylko procesowi tego konta.

Zasady:
- nie czytamy i nie kopiujemy plików z poświadczeniami; stan logowania pytamy u CLI;
- proces dostawcy dostaje środowisko zbudowane od zera (lista dozwolonych), nie odziedziczone;
- katalogi 0700, pliki tworzone przez CLI dostają umask 077;
- identyfikator konta nie może wyjść poza katalog bazowy.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from openkamil import siec_firmowa

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

NA_WINDOWS = sys.platform == "win32"

# Zmienne, które przechodzą do procesu dostawcy z procesu nadrzędnego. Poza nimi tylko sieć firmowa (siec_firmowa).
PASS_THROUGH = (
    "PATH",
    "LANG",
    "LC_ALL",
    "TZ",
    "TERM",
    "TMPDIR",
    "USER",
    "LOGNAME",
)  # USER: pęk kluczy macOS (Claude Code)
# Windows: bez SYSTEMROOT programy nie mają sieci (Winsock), bez COMSPEC i PATHEXT nie otworzą przeglądarki.
PASS_THROUGH_WINDOWS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "USERNAME",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
)
# Katalogi profilu na Windows. Konto izolowane dostaje je w swoim katalogu, konto z tego komputera: prawdziwe.
PROFIL_WINDOWS = ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH")


def _przekazane() -> dict[str, str]:
    nazwy = PASS_THROUGH + (PASS_THROUGH_WINDOWS if NA_WINDOWS else ())
    return {k: os.environ[k] for k in nazwy if k in os.environ} | siec_firmowa.dla_programu_ai()


# Znacznik w katalogu konta: „to konto z tego komputera” (domyślna konfiguracja dostawcy). Tylko w trybie client_runtime.
SYSTEM_MARKER = "SYSTEM"
# Dostawcy, dla których konto z tego komputera jest bezpieczne: ich konfiguracja MCP idzie flagami lub plikiem w katalogu konta.
# agy (Gemini) czyta konfigurację MCP z `~/.gemini`, więc użycie prawdziwego HOME wymagałoby zapisu w plikach człowieka.
SYSTEM_DOZWOLONY = ("claude", "codex")


class AccountError(Exception):
    pass


@dataclass(frozen=True)
class Account:
    provider: str
    account_id: str
    owner: str  # osoba, której subskrypcja to jest (identyfikator Slack)
    root: Path  # katalog konta
    home: Path  # HOME procesu dostawcy

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def system(self) -> bool:
        """Konto wskazuje domyślną konfigurację dostawcy na tym komputerze (np. własny, już zalogowany Claude Code człowieka):
        proces dostaje prawdziwy HOME i nie dostaje zmiennej katalogu stanu. Poświadczeń nie kopiujemy ani nie czytamy."""
        return (self.root / SYSTEM_MARKER).exists()


class AccountStore:
    """Tworzy konta i buduje środowiska procesów. Nie zna tokenów."""

    # Zmienna wskazująca katalog stanu dostawcy. Gemini (agy) nie ma takiej zmiennej: stan leży w HOME konta, osobnym dla
    # każdego, a u nas na serwerze dodatkowo w osobnym kontenerze (policy.py).
    STATE_ENV = {
        "claude": "CLAUDE_CONFIG_DIR",
        "codex": "CODEX_HOME",
        "lokalny": "CODEX_HOME",  # model na komputerze osoby prowadzi ten sam program Codex
        "grok": "GROK_HOME",
        "cursor": "GROK_HOME",  # ten sam program w nowszej wersji, osobne logowanie
        "copilot": "COPILOT_HOME",
        "gemini": None,
    }

    def __init__(self, base: Path):
        self.base = Path(base).resolve()
        self.base.mkdir(parents=True, exist_ok=True)
        os.chmod(self.base, 0o700)

    def _check_id(self, value: str, what: str) -> None:
        if not isinstance(value, str) or not _ID.match(value):
            raise AccountError(f"niepoprawny {what}: {value!r}")

    def account(self, provider: str, account_id: str, owner: str) -> Account:
        if provider not in self.STATE_ENV:
            raise AccountError(f"nieznany dostawca: {provider}")
        self._check_id(account_id, "identyfikator konta")
        self._check_id(owner.lower(), "właściciel")
        root = (self.base / provider / account_id).resolve()
        if self.base not in root.parents:
            raise AccountError("ścieżka konta poza katalogiem bazowym")
        for d in (root, root / "home", root / "state"):
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
        owner_file = root / "OWNER"
        if owner_file.exists():
            if owner_file.read_text().strip() != owner:
                raise AccountError("konto należy do innej osoby")
        else:
            owner_file.write_text(owner)
            os.chmod(owner_file, 0o600)
        return Account(provider, account_id, owner, root, root / "home")

    @staticmethod
    def _system_env(provider: str) -> dict[str, str]:
        """Środowisko procesu dostawcy z domyślną konfiguracją człowieka na tym komputerze: prawdziwy HOME, bez zmiennych
        katalogu stanu (CLAUDE_CONFIG_DIR, CODEX_HOME), więc CLI samo znajduje swoje logowanie (np. pęk kluczy macOS)."""
        env = _przekazane()
        env["HOME"] = os.environ.get("HOME") or str(Path.home())
        if NA_WINDOWS:
            env.update({k: os.environ[k] for k in PROFIL_WINDOWS if k in os.environ})
        if provider == "claude":
            env["DISABLE_AUTOUPDATER"] = "1"
        return env

    def system_env(self, provider: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        if provider not in SYSTEM_DOZWOLONY:
            raise AccountError(f"konto z tego komputera nie jest dostępne dla: {provider}")
        env = self._system_env(provider)
        if extra:
            env.update(extra)
        return env

    def mark_system(self, acct: Account) -> None:
        if acct.provider not in SYSTEM_DOZWOLONY:
            raise AccountError(f"konto z tego komputera nie jest dostępne dla: {acct.provider}")
        marker = acct.root / SYSTEM_MARKER
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)

    def unmark_system(self, acct: Account) -> None:
        """Od teraz konto ma własny katalog i własne logowanie. Logowania człowieka na tym komputerze nie ruszamy."""
        (acct.root / SYSTEM_MARKER).unlink(missing_ok=True)

    def env_for(self, acct: Account, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Środowisko od zera. Brak kluczy API, brak zmiennych innych dostawców, brak sekretów bramki."""
        if acct.system:
            return self.system_env(acct.provider, extra)
        env = _przekazane()
        env["HOME"] = str(acct.home)
        if NA_WINDOWS:
            # Programy na Windows szukają katalogu domowego w USERPROFILE, a konfiguracji w APPDATA: wszystko w katalogu konta.
            env["USERPROFILE"] = str(acct.home)
            env["APPDATA"] = str(acct.home / "AppData" / "Roaming")
            env["LOCALAPPDATA"] = str(acct.home / "AppData" / "Local")
        if acct.provider == "claude" and sys.platform == "darwin":
            # Na macOS Claude Code trzyma logowanie w pęku kluczy, który `security` znajduje przez HOME
            # (~/Library/Keychains). Z podmienionym HOME zapis kończy się „Couldn't save your login”.
            # Konta pozostają rozdzielone przez CLAUDE_CONFIG_DIR (osobny wpis pęku kluczy na katalog konfiguracji).
            env["HOME"] = os.environ.get("HOME") or str(Path.home())
        var = self.STATE_ENV[acct.provider]
        if var:
            env[var] = str(acct.state_dir)
        if acct.provider == "claude":
            env["DISABLE_AUTOUPDATER"] = "1"
        if acct.provider == "codex":
            env["CODEX_HOME"] = str(acct.state_dir)
        if extra:
            env.update(extra)
        return env

    def wipe(self, acct: Account) -> None:
        """Usuwa całe konto razem z poświadczeniami (po wylogowaniu)."""
        if self.base in acct.root.parents and acct.root.exists():
            shutil.rmtree(acct.root)

    @staticmethod
    def preexec() -> None:
        os.umask(0o077)
        os.setsid()

    @staticmethod
    def opcje_procesu() -> dict:
        """Argumenty Popen dla procesu dostawcy: własna grupa procesów (żeby zatrzymać go razem z dziećmi).
        Na Windows nie ma preexec_fn: nowa grupa procesów i bez okna konsoli."""
        if NA_WINDOWS:
            return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
        return {"preexec_fn": AccountStore.preexec}

    @staticmethod
    def zatrzymaj_grupe(pid: int, twardo: bool = True) -> None:
        """Zatrzymuje proces dostawcy razem z procesami, które uruchomił. Brak procesu nie jest błędem."""
        if NA_WINDOWS:
            taskkill = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
            subprocess.run(  # noqa: S603  (taskkill z systemu, pid z naszego Popen)
                [taskkill, "/T", *(["/F"] if twardo else []), "/PID", str(pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
            return
        try:
            os.killpg(pid, signal.SIGKILL if twardo else signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
