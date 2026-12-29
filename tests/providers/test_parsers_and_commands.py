"""Parsery strumieni i zestawy argumentów. Próbka Claude jest PRAWDZIWA (claude 2.1.296, bez logowania).
Próbki pozostałych dostawców są zbudowane z dokumentacji i nie były porównane z żywym CLI."""

import json
import shutil
import unittest
from pathlib import Path

from helpers import HERE, new_store

from openkamil import komputer, pomocnicy
from openkamil.ekran import narzedzia_ekranu
from openkamil.providers import AgyAdapter, ClaudeAdapter, CodexAdapter, RunRequest


def feed(adapter, lines):
    out = []
    for line in lines:
        out += adapter.parse_line(line)
    return out


class Parsers(unittest.TestCase):
    def test_real_claude_unauthenticated_stream(self):
        store = new_store()
        ad = ClaudeAdapter(store)
        lines = (HERE / "fixtures" / "claude_unauth.jsonl").read_text().splitlines()
        kinds = [e.kind for e in feed(ad, lines)]
        self.assertEqual(kinds[0], "session")
        self.assertIn("auth_expired", kinds)
        self.assertIn("error", kinds)
        self.assertEqual(kinds[-1], "done")
        done = feed(ad, lines)[-1]
        self.assertFalse(done.data["ok"])

    def test_claude_rate_limit_and_billing_mapping(self):
        ad = ClaudeAdapter(new_store())
        for err, cat in (("rate_limit", "rate_limit"), ("overloaded", "overloaded"), ("billing_error", "billing")):
            evs = ad.parse_line(
                '{"type":"assistant","error":"' + err + '","message":{"content":[{"type":"text","text":"x"}]}}'
            )
            self.assertEqual([e.data["category"] for e in evs if e.kind == "error"], [cat])
        evs = ad.parse_line('{"type":"rate_limit_event","status":"allowed_warning","resets_at":1,"utilization":0.9}')
        self.assertEqual(evs[0].kind, "limit")
        self.assertEqual(evs[0].data["utilization"], 0.9)

    def test_codex_events(self):
        ad = CodexAdapter(new_store())
        evs = feed(
            ad,
            [
                '{"type":"thread.started","thread_id":"T1"}',
                '{"type":"item.completed","item":{"type":"agent_message","text":"cześć"}}',
                '{"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":6}}',
            ],
        )
        self.assertEqual([e.kind for e in evs], ["session", "text", "usage", "done"])
        err = feed(ad, ['{"type":"turn.failed","error":{"message":"429 usage limit reached"}}'])
        self.assertEqual(err[0].data["category"], "rate_limit")
        err = feed(ad, ['{"type":"turn.failed","error":{"message":"401 Unauthorized"}}'])
        self.assertEqual([e.kind for e in err][:2], ["auth_expired", "error"])

    def test_agy_events(self):
        ad = AgyAdapter(new_store())
        evs = feed(
            ad,
            [
                '{"type":"init"}',
                '{"type":"step_update","step_type":"agent_response","text_delta":"he"}',
                '{"type":"result","status":"ERROR","error":"authentication required","conversation_id":"C1"}',
            ],
        )
        kinds = [e.kind for e in evs]
        self.assertIn("auth_expired", kinds)
        self.assertEqual(kinds[-1], "done")

    def test_agy_nested_events(self):
        # Format agy 1.5.x: treść zdarzenia pod kluczem o nazwie zdarzenia (zapis z prawdziwego przebiegu, skrócony).
        ad = AgyAdapter(new_store())
        evs = feed(
            ad,
            [
                '{"event":"init","conversation_id":"C1","init":{"cwd":"/tmp/w"}}',
                '{"event":"step_update","step_update":{"conversation_id":"C1","step_index":0,"state":"DONE",'
                '"step_type":"user_input"}}',
                '{"event":"step_update","step_update":{"conversation_id":"C1","step_index":1,"state":"ACTIVE",'
                '"step_type":"agent_response","text_delta":"Cztery"}}',
                '{"event":"result","result":{"conversation_id":"C1","status":"SUCCESS","response":"Cztery\\n",'
                '"usage":{"input_tokens":10,"output_tokens":2,"cache_read_tokens":0}}}',
            ],
        )
        self.assertEqual("".join(e.text for e in evs if e.kind == "text"), "Cztery")
        self.assertNotIn("error", [e.kind for e in evs])
        self.assertEqual([e.session_id for e in evs if e.kind == "session"], ["C1"])
        self.assertTrue(evs[-1].data["ok"])

    def test_agy_nested_auth_error(self):
        ad = AgyAdapter(new_store())
        evs = feed(ad, ['{"event":"result","result":{"status":"ERROR","error":"Authentication required"}}'])
        self.assertIn("auth_expired", [e.kind for e in evs])

    def test_codex_out_of_credits_is_billing_not_other(self):
        from openkamil.providers.codex import classify

        self.assertEqual(classify("Your workspace is out of credits. Add credits to continue."), "billing")
        self.assertEqual(classify("Rate limit reached, try again later"), "rate_limit")
        self.assertEqual(classify("401 Unauthorized"), "auth")

    def test_unknown_lines_are_kept_not_dropped(self):
        for cls in (ClaudeAdapter, CodexAdapter, AgyAdapter):
            ev = cls(new_store()).parse_line("to nie jest json")
            self.assertEqual(ev[0].kind, "raw")


class Commands(unittest.TestCase):
    def args(self, cls, **kw):
        store = new_store()
        acct = store.account(cls.name if cls.name != "gemini" else "gemini", "ania", owner="U_A")
        return cls(store).run_args(RunRequest(prompt="zadanie", cwd="/tmp/w", mcp_url="https://k.test/mcp", **kw), acct)

    def test_claude(self):
        a = self.args(ClaudeAdapter, model="sonnet", native_session="S1")
        for f in (
            "--output-format",
            "stream-json",
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
            "--resume",
            "S1",
            "--model",
            "sonnet",
        ):
            self.assertIn(f, a)

    def test_claude_czeka_na_dlugie_narzedzie(self):
        """Bez czasu przy serwerze Claude Code urywa narzędzie po 60 s, a model zaczyna od nowa."""
        store = new_store()
        acct = store.account("claude", "ania", owner="U_A")
        req = RunRequest(prompt="x", cwd="/tmp/w", mcp_url="https://k.test/mcp", mcp_token="T")
        ad = ClaudeAdapter(store)
        ad.prepare(req, acct)
        try:
            serwer = json.loads(Path(req.workdir_state["mcp_path"]).read_text())["mcpServers"]["kamil"]
        finally:
            ad.cleanup(req, acct)
        najdluzszy = max(narzedzia_ekranu.POLECENIE_MAX_S, komputer.LIMIT_S, pomocnicy.CZEKANIE_S)
        self.assertGreater(serwer["timeout"], najdluzszy * 1000)

    def test_codex(self):
        a = self.args(CodexAdapter, native_session="T1")
        self.assertIn("features.shell_tool=false", a)
        # Narzędzia z aplikacji konta ChatGPT, obrazy, przeglądarka i sterowanie komputerem omijałyby bramkę.
        for f in ("apps", "plugins", "computer_use", "browser_use", "image_generation", "view_image", "multi_agent"):
            self.assertIn(f"features.{f}=false", a)
            self.assertEqual(a[a.index(f"features.{f}=false") - 1], "-c")
        self.assertEqual(a[a.index("agents.enabled=false") - 1], "-c")  # własni pomocnicy Codexa
        self.assertNotIn("features.code_mode_host=false", a)  # przez niego idą nasze MCP i wyszukiwanie
        self.assertLess(a.index("features.apps=false"), a.index("resume"))
        self.assertLess(a.index("-C"), a.index("resume"))  # -C przed resume (dokumentacja)
        self.assertEqual(a[-1], "-")  # polecenie ze stdin, nie w argumentach

    def test_agy(self):
        a = self.args(AgyAdapter, model="gemini-4-hydrogen")
        self.assertEqual(a[:2], ["-p", "zadanie"])
        self.assertIn("--model", a)
        self.assertTrue(AgyAdapter.needs_container_isolation)


@unittest.skipUnless(shutil.which("claude"), "brak claude")
class LiveClaude(unittest.TestCase):
    """Prawdziwe binarium `claude`, ale bez logowania: nic nie wychodzi do modelu."""

    def test_status_unauthenticated(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        st = ClaudeAdapter(store).status(acct)
        self.assertFalse(st.logged_in)
        self.assertEqual(st.method, "none")

    def test_run_unauthenticated_gives_auth_expired_and_no_builtin_tools(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        evs = list(ClaudeAdapter(store).run(acct, RunRequest(prompt="cześć", cwd=str(acct.home), max_seconds=60)))
        kinds = [e.kind for e in evs]
        self.assertIn("auth_expired", kinds)
        self.assertFalse(any(e.kind == "tool_call" for e in evs))


if __name__ == "__main__":
    unittest.main()
