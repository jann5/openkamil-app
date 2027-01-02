"""Testy na PRAWDZIWYCH programach CLI (codex, agy, claude), bez logowania i bez wysyłania czegokolwiek do modelu.

Co sprawdzają: że flagi użyte w adapterach naprawdę istnieją w zainstalowanej wersji, że status i wylogowanie działają bez
logowania, oraz że zadanie bez logowania kończy się zdarzeniem `auth_expired` i NIE zawiesza się (agy czeka na logowanie).
Czego NIE sprawdzają: pracy po zalogowaniu, formatu strumienia przy prawdziwej odpowiedzi, zachowania limitów.

Instalacje: KAMIL_CLI_TOOLS (katalog z bin/; bez niego testy się pomijają). Brak programu = test pominięty.
"""

import os
import re
import subprocess
import time
import unittest
from pathlib import Path

from helpers import argumenty, new_store

from openkamil.providers import AgyAdapter, ClaudeAdapter, CodexAdapter, RunRequest

TOOLS = Path(os.environ.get("KAMIL_CLI_TOOLS", "/nie/ma/takiego/katalogu"))


def exe(name):
    p = TOOLS / "bin" / name
    return [str(p)] if p.exists() else None


def flags_in(args):
    """Same flagi (nie wartości) z listy argumentów: --xxx i krótkie -x."""
    return {a for a in args if re.fullmatch(r"--?[A-Za-z][\w-]*", a)}


class Base:
    cls = None
    name = ""
    provider = ""
    help_args: list = []

    def setUp(self):
        self.store = new_store()
        self.acct = self.store.account(self.provider, "ania", owner="U_ANIA")
        self.ad = self.cls(self.store, executable=exe(self.name))

    def help(self, args):
        p = subprocess.run(
            self.ad.exe + args + ["--help"],
            env=self.ad._env(self.acct),
            cwd=str(self.acct.home),
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
        return p.stdout + p.stderr

    def test_flags_used_by_adapter_exist(self):
        text = self.help(self.help_args)
        req = RunRequest(
            prompt="x",
            cwd="/tmp",
            model="m",
            native_session="S",
            mcp_url="https://k.test/mcp",
            mcp_token="T",
            system="Z",
        )
        used = flags_in(argumenty(self.ad, req, self.acct)[0])
        missing = sorted(f for f in used if not re.search(re.escape(f) + r"(?![\w-])", text))
        self.assertEqual(
            missing, [], f"flagi użyte w adapterze, a nieobecne w `{self.name} {' '.join(self.help_args)} --help`"
        )

    def test_status_logged_out_and_logout_is_safe(self):
        self.assertFalse(self.ad.status(self.acct).logged_in)
        self.assertFalse(self.ad.logout(self.acct).logged_in)  # wylogowanie bez logowania nie wybucha

    def test_run_without_login_gives_auth_expired_and_does_not_hang(self):
        t0 = time.time()
        evs = list(self.ad.run(self.acct, RunRequest(prompt="cześć", cwd=str(self.acct.home), max_seconds=90)))
        took = time.time() - t0
        kinds = [e.kind for e in evs]
        self.assertIn("auth_expired", kinds, [(e.kind, e.text[:80]) for e in evs])
        self.assertEqual(kinds[-1], "done")
        self.assertFalse(evs[-1].data["ok"])
        self.assertLess(took, 45, "CLI zawisło na czekaniu na logowanie")
        for e in evs:  # adresu logowania nie przekazujemy dalej
            self.assertNotIn("https://", e.text)


@unittest.skipUnless(exe("codex"), "brak codex (KAMIL_CLI_TOOLS)")
class LiveCodex(Base, unittest.TestCase):
    cls, name, provider, help_args = CodexAdapter, "codex", "codex", ["exec"]

    def test_device_auth_login_flag_exists(self):
        self.assertIn("--device-auth", self.help(["login"]))


@unittest.skipUnless(exe("agy"), "brak agy (KAMIL_CLI_TOOLS)")
class LiveAgy(Base, unittest.TestCase):
    cls, name, provider, help_args = AgyAdapter, "agy", "gemini", []

    def test_login_status_exit_code(self):
        p = subprocess.run(
            self.ad.exe + ["login", "--status"],
            env=self.ad._env(self.acct),
            cwd=str(self.acct.home),
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(p.returncode, 1)

    def test_no_browser_flag_exists(self):
        self.assertIn("--no-browser", self.help(["login"]))


@unittest.skipUnless(exe("claude") or __import__("shutil").which("claude"), "brak claude")
class LiveClaude(unittest.TestCase):
    def test_flags_used_by_adapter_exist(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = ClaudeAdapter(store)
        p = subprocess.run(
            ad.exe + ["--help"], env=ad._env(acct), cwd=str(acct.home), capture_output=True, text=True, timeout=60
        )
        req = RunRequest(
            prompt="x",
            cwd="/tmp",
            model="m",
            native_session="S",
            mcp_url="https://k.test/mcp",
            mcp_token="T",
            system="Z",
        )
        used = flags_in(argumenty(ad, req, acct)[0])
        missing = sorted(f for f in used if not re.search(re.escape(f) + r"(?![\w-])", p.stdout))
        # Tej opcji nie ma w spisie --help, ale jest w dokumentacji i działa: program szuka podanego pliku.
        self.assertEqual(missing, ["--append-system-prompt-file"])
        p = subprocess.run(
            [*ad.exe, "-p", missing[0], "/nie/ma/takiego"],
            env=ad._env(acct),
            cwd=str(acct.home),
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
        self.assertIn("prompt file not found", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
