"""Izolacja procesów i poświadczeń."""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from helpers import PROVIDERS_SRC, fake_adapter, new_store

from openkamil.providers import AccountError, Busy, PolicyError, RunRequest

SECRETS = {
    "ANTHROPIC_API_KEY": "sk-ant-TAJNE",
    "CLAUDE_CODE_OAUTH_TOKEN": "tok-claude",
    "OPENAI_API_KEY": "sk-openai",
    "CODEX_ACCESS_TOKEN": "tok-codex",
    "XAI_API_KEY": "xai-TAJNE",
    "GEMINI_API_KEY": "gem-TAJNE",
    "GOOGLE_APPLICATION_CREDENTIALS": "/etc/google.json",
    "PERPLEXITY_API_KEY": "pplx-TAJNE",
    "KAMIL_GATEWAY_SECRET": "bramka-TAJNE",
    "SLACK_BOT_TOKEN": "xoxb-TAJNE",
    "AWS_SECRET_ACCESS_KEY": "aws-TAJNE",
}


class Env(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in SECRETS}
        os.environ.update(SECRETS)

    def tearDown(self):
        for k, v in self._old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def dump(self, provider):
        store = new_store()
        acct = store.account(provider, "ania", owner="U_ANIA")
        ad = fake_adapter(provider, store)
        out = Path(tempfile.mkdtemp()) / "env.json"
        req = RunRequest(
            prompt=f"DUMPENV:{out}", cwd=str(acct.home), mcp_url="https://kamil.test/mcp", mcp_token="TOKEN-ZADANIA"
        )
        list(ad.run(acct, req))
        return acct, json.loads(out.read_text())

    def test_process_gets_no_secrets_only_task_token(self):
        for p in ("claude", "codex", "gemini"):
            with self.subTest(provider=p):
                acct, d = self.dump(p)
                env = d["env"]
                for k in SECRETS:
                    self.assertNotIn(k, env, f"{k} wyciekł do procesu {p}")
                blob = json.dumps(env)
                for v in SECRETS.values():
                    self.assertNotIn(v, blob)
                if p == "claude" and sys.platform == "darwin":
                    # macOS: prawdziwy HOME, bo pęk kluczy; konto rozdziela CLAUDE_CONFIG_DIR.
                    self.assertEqual(env["HOME"], os.environ.get("HOME") or str(Path.home()))
                else:
                    self.assertEqual(env["HOME"], str(acct.home))
                if p == "claude":
                    self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(acct.state_dir))
                if p == "codex":
                    self.assertEqual(env["CODEX_HOME"], str(acct.state_dir))
                    self.assertEqual(env["KAMIL_MCP_TOKEN"], "TOKEN-ZADANIA")  # jedyny token: zakres jednego zadania

    def test_dlugie_polecenie_dochodzi_w_calosci_i_nie_widac_go_w_argumentach(self):
        for p in ("claude", "codex"):
            with self.subTest(provider=p):
                store = new_store()
                acct = store.account(p, "ania", owner="U_ANIA")
                zrzut = Path(tempfile.mkdtemp()) / "env.json"
                # Dłuższe niż wszystkie argumenty razem na Macu (1 MB), jeden na Linuksie i cały wiersz na Windows.
                tresc = f"DUMPENV:{zrzut} \nUMOWA " + "zażółć gęślą jaźń\n" * 60_000 + "KONIEC"
                zdarzenia = list(fake_adapter(p, store).run(acct, RunRequest(prompt=tresc, cwd=str(acct.home))))
                self.assertTrue(any(z.kind == "done" and z.data["ok"] for z in zdarzenia), zdarzenia[-3:])
                dostal = json.loads(zrzut.read_text())
                self.assertEqual(dostal["prompt"], tresc)
                self.assertNotIn("UMOWA", json.dumps(dostal["argv"]))

    def test_user_and_logname_pass_through_for_macos_keychain(self):
        """Regresja: bez USER Claude Code na macOS nie znajduje wpisu w pęku kluczy (`claude auth status` dawał loggedIn:false)."""
        from unittest import mock

        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        with mock.patch.dict(os.environ, {"USER": "ania-mac", "LOGNAME": "ania-mac", **SECRETS}):
            for env in (store.env_for(acct), store.system_env("claude")):
                self.assertEqual(env["USER"], "ania-mac")
                self.assertEqual(env["LOGNAME"], "ania-mac")
                blob = json.dumps(env)
                for v in SECRETS.values():
                    self.assertNotIn(v, blob)

    def test_no_foreign_account_paths_in_env(self):
        store = new_store()
        a = store.account("claude", "ania", owner="U_ANIA")
        b = store.account("claude", "bartek", owner="U_BARTEK")
        ad = fake_adapter("claude", store)
        out = Path(tempfile.mkdtemp()) / "e.json"
        list(ad.run(a, RunRequest(prompt=f"DUMPENV:{out}", cwd=str(a.home))))
        self.assertNotIn(str(b.root), out.read_text())

    def test_builtin_tool_use_is_flagged(self):
        for p in ("claude", "codex", "gemini"):
            with self.subTest(provider=p):
                store = new_store()
                acct = store.account(p, "ania", owner="U_ANIA")
                ad = fake_adapter(p, store)
                evs = list(ad.run(acct, RunRequest(prompt="BUILTIN", cwd=str(acct.home))))
                self.assertTrue(any(e.kind == "tool_call" and e.data.get("builtin") for e in evs))

    def test_run_args_disable_builtin_tools(self):
        store = new_store()
        a = store.account("claude", "ania", owner="U_ANIA")
        args = fake_adapter("claude", store).run_args(RunRequest(prompt="tajne zlecenie", cwd="/tmp"), a)
        i = args.index("--tools")
        self.assertEqual(args[i + 1], "")
        self.assertIn("--strict-mcp-config", args)
        self.assertNotIn("tajne zlecenie", args)  # na wspólnym komputerze argumenty widzi każdy (`ps`)


class Accounts(unittest.TestCase):
    def test_permissions_and_traversal(self):
        store = new_store()
        a = store.account("claude", "ania", owner="U_ANIA")
        for d in (a.root, a.home, a.state_dir, store.base):
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700)
        for bad in ("../x", "a/b", "", "A", ".hidden", "x" * 80, "ania; rm -rf /"):
            with self.assertRaises(AccountError, msg=bad):
                store.account("claude", bad, owner="U_ANIA")

    def test_other_person_cannot_take_account(self):
        store = new_store()
        store.account("claude", "ania", owner="U_ANIA")
        with self.assertRaises(AccountError):
            store.account("claude", "ania", owner="U_BARTEK")

    def test_requester_must_be_owner_in_policy(self):
        from openkamil.providers import policy

        with self.assertRaises(PolicyError):
            policy.check("claude", "kamil_hosted", requester="U_BARTEK", account_owner="U_ANIA")

    def test_providers_without_confirmed_terms_are_blocked_in_hosted_mode(self):
        from openkamil.providers import policy

        policy.check("claude", "kamil_hosted", "U_A", "U_A")
        with self.assertRaises(PolicyError):  # xAI: brak zgody
            policy.check("grok", "kamil_hosted", "U_A", "U_A", dedicated_container=True)
        for p in ("codex", "grok", "gemini"):
            policy.check(p, "client_runtime", "U_A", "U_A")  # u klienta, jego własne konto: dozwolone

    def test_codex_and_gemini_hosted_only_in_dedicated_container_for_the_owner(self):
        from openkamil.providers import policy

        for p in ("codex", "gemini"):
            with self.assertRaises(PolicyError, msg=p):  # bez kontenera na osobę
                policy.check(p, "kamil_hosted", "U_A", "U_A")
            policy.check(p, "kamil_hosted", "U_A", "U_A", dedicated_container=True)
            with self.assertRaises(PolicyError, msg=p):  # cudze konto nadal zabronione
                policy.check(p, "kamil_hosted", "U_B", "U_A", dedicated_container=True)


def _czekaj_na_start(ruszyly: threading.Semaphore, ile: int = 1) -> None:
    """Na zajętym komputerze program startuje dłużej niż sekundę: czekamy na niego, a nie na zegar."""
    for _ in range(ile):
        assert ruszyly.acquire(timeout=30), "program nie wystartował"
    time.sleep(0.5)


class Runtime(unittest.TestCase):
    def test_stop_within_two_seconds(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        got = []
        ruszyly = threading.Semaphore(0)
        req = RunRequest(prompt="SLEEP", cwd=str(acct.home), przy_starcie=lambda _p: ruszyly.release())
        t = threading.Thread(target=lambda: got.extend(ad.run(acct, req)))
        t.start()
        _czekaj_na_start(ruszyly)
        t0 = time.time()
        self.assertTrue(ad.stop(acct))
        t.join(5)
        self.assertLess(time.time() - t0, 2.0)
        self.assertFalse(t.is_alive())

    def test_tasks_per_account_limited_by_slots(self):
        """Domyślnie dwa zadania naraz na konto; trzecie dostaje Busy, a stop() zatrzymuje oba."""
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        self.assertEqual(ad.miejsca(), 2)
        ruszyly = threading.Semaphore(0)
        req = RunRequest(prompt="SLEEP", cwd=str(acct.home), przy_starcie=lambda _p: ruszyly.release())
        watki = [threading.Thread(target=lambda: list(ad.run(acct, req))) for _ in range(2)]
        for t in watki:
            t.start()
        _czekaj_na_start(ruszyly, 2)
        with self.assertRaises(Busy):
            list(ad.run(acct, RunRequest(prompt="x", cwd=str(acct.home))))
        self.assertTrue(ad.stop(acct))
        for t in watki:
            t.join(5)
            self.assertFalse(t.is_alive())

    def test_one_task_per_account_when_set_to_one(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        ad.ustaw_rownolegle(1)
        ruszyly = threading.Semaphore(0)
        req = RunRequest(prompt="SLEEP", cwd=str(acct.home), przy_starcie=lambda _p: ruszyly.release())
        t = threading.Thread(target=lambda: list(ad.run(acct, req)))
        t.start()
        _czekaj_na_start(ruszyly)
        with self.assertRaises(Busy):
            list(ad.run(acct, RunRequest(prompt="x", cwd=str(acct.home))))
        ad.stop(acct)
        t.join(5)

    def test_agy_kilka_zlecen_na_jednym_koncie(self):
        store = new_store()
        ad = fake_adapter("gemini", store)
        ad.ustaw_rownolegle(4)
        self.assertEqual(ad.miejsca(), 4)  # każde zlecenie ma własny plik agenta ze swoim tokenem

    def test_time_limit_kills_process(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        t0 = time.time()
        evs = list(ad.run(acct, RunRequest(prompt="SLEEP", cwd=str(acct.home), max_seconds=2)))
        self.assertLess(time.time() - t0, 6)
        self.assertTrue(any(e.kind == "done" and not e.data["ok"] for e in evs))

    def test_task_mcp_config_removed_after_run(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        list(ad.run(acct, RunRequest(prompt="x", cwd=str(acct.home), mcp_url="https://k.test/mcp", mcp_token="TOK")))
        self.assertEqual([p for p in acct.root.rglob("mcp.json")], [])


class SourceLint(unittest.TestCase):
    def test_code_never_opens_credential_files(self):
        """Kod Kamila nie otwiera plików z poświadczeniami. Sprawdzamy składnię: żadne wywołanie open/read/unlink/copy
        nie ma w argumentach nazwy pliku poświadczeń (same nazwy w listach zakazów są dozwolone)."""
        import ast

        names = re.compile(
            r"credentials\.json|auth\.json|keyring\.json|mcp_credentials|oauth_creds|OAUTH_TOKEN|\.ssh|id_rsa"
        )
        io_calls = {
            "open",
            "read_text",
            "read_bytes",
            "unlink",
            "copy",
            "copyfile",
            "copy2",
            "move",
            "rename",
            "replace",
            "listdir",
            "scandir",
            "rglob",
            "glob",
            "walk",
            "getenv",
        }
        checked = 0
        for f in PROVIDERS_SRC.glob("*.py"):
            tree = ast.parse(f.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                    if name in io_calls:
                        checked += 1
                        src = ast.unparse(node)
                        self.assertIsNone(
                            names.search(src), f"{f.name}:{node.lineno} wywołanie dotyka poświadczeń: {src[:120]}"
                        )
        self.assertGreater(checked, 5)  # test faktycznie coś sprawdził

    def test_lint_catches_a_violation(self):
        """Samokontrola testu: kod, który otwiera plik z poświadczeniami, musi zostać wykryty."""
        import ast

        bad = ast.parse('open(home / ".credentials.json").read()')
        names = re.compile(r"credentials\.json")
        calls = [n for n in ast.walk(bad) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "open"]
        self.assertTrue(any(names.search(ast.unparse(c)) for c in calls))


def _local_image():
    try:
        if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
            return None
        for img in ("alpine", "postgres:17-alpine"):
            if subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode == 0:
                return img
    except FileNotFoundError:
        pass
    return None


@unittest.skipUnless(_local_image(), "brak docker lub lokalnego obrazu z powłoką (alpine)")
class ContainerIsolation(unittest.TestCase):
    def test_container_with_account_a_cannot_see_or_write_account_b(self):
        from helpers import home_tmp

        from openkamil.providers import AccountStore

        store = AccountStore(home_tmp() / "konta")
        a = store.account("gemini", "ania", owner="U_ANIA")
        b = store.account("gemini", "bartek", owner="U_BARTEK")
        (a.home / "znacznik.txt").write_text("KONTO-A")
        (b.home / "sekret.txt").write_text("KONTO-B")
        script = (
            f"cat {a.home}/znacznik.txt; "  # kontrola pozytywna: montaż A działa
            f"test -e {b.home}/sekret.txt && echo B_WIDOCZNE; "  # B nie może być widoczne
            f"touch {a.root}/x 2>/dev/null && echo A_ZAPISYWALNE; true"
        )
        r = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "-v",
                f"{a.root}:{a.root}:ro",
                "--entrypoint",
                "sh",
                _local_image(),
                "-c",
                script,
            ],
            capture_output=True,
            text=True,
        )
        self.assertIn("KONTO-A", r.stdout, "montaż nie zadziałał, test byłby pusty: " + r.stderr)
        self.assertNotIn("B_WIDOCZNE", r.stdout)
        self.assertNotIn("A_ZAPISYWALNE", r.stdout)


if __name__ == "__main__":
    unittest.main()
