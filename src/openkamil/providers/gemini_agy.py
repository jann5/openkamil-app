"""Google Antigravity CLI (`agy`). Flagi i zachowanie bez logowania sprawdzone na żywo (zobacz tests/test_live_cli.py).
W tym wydaniu Gemini jest wyłączone (ai/logowanie.py, WYLACZENI): agy nie ma listy dozwolonych narzędzi, więc nie da się
go zamknąć tak jak Claude (tylko narzędzia Kamila). Hosting przez Kamila (policy.py) tylko w kontenerze dedykowanym jednej
osobie (warunki sekcja 6: zakaz „pooling” i „raw model proxy”; dozwolone: wywołanie jako narzędzie lub podagent z innej
uprzęży oraz tryb headless).

Zweryfikowane na żywo (agy 1.5.28, bez logowania): `agy -p` bez logowania NIE kończy się sam (czeka na logowanie, adres
wypisuje na stderr), dlatego adapter przerywa proces po komunikacie „Authentication required” na stderr.
Ważne: agy nie ma zmiennej przekierowującej katalog stanu, a poświadczenia trzyma w pęku kluczy systemu.
Dlatego `needs_container_isolation = True`: każde konto musi mieć własny kontener (własny HOME i pęk kluczy)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .accounts import Account
from .base import ProviderAdapter, RunRequest, Status
from .codex import classify
from .events import Event, error_event


class AgyAdapter(ProviderAdapter):
    rownolegle_max = 1  # agy czyta jeden wspólny plik MCP z katalogu konta: jedno zlecenie naraz
    name = "gemini"
    needs_container_isolation = True

    def default_binary(self) -> str:
        return "agy"

    def login_args(self) -> list[str]:
        return ["login", "--no-browser"]  # zweryfikowane: „Print the sign-in URL and paste the authorization code”

    def login_args_local(self) -> list[str]:
        return ["login"]  # zweryfikowane: otwiera przeglądarkę, adres zwrotny http://localhost:<port>/auth/callback

    def logout_args(self) -> list[str]:
        return ["logout"]  # zweryfikowane na żywo (agy 1.5.28)

    def status_args(self) -> list[str]:
        return ["login", "--status"]  # zweryfikowane: „0 if signed in, 1 otherwise”

    def usage_args(self):
        return ["usage"]  # „Show account quota usage” (wymaga logowania)

    def parse_status(self, rc: int, out: str) -> Status:
        return Status(logged_in=rc == 0, detail="agy login --status (bez tożsamości)", sprawdzone=rc in (0, 1))

    def prepare(self, req: RunRequest, acct: Account) -> None:
        if not req.mcp_url:
            return
        d = acct.home / ".gemini" / "config"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        entry = {"serverUrl": req.mcp_url, "enabledTools": list(req.mcp_tools)}
        if req.mcp_token:
            entry["headers"] = {"Authorization": f"Bearer {req.mcp_token}"}
        path = d / "mcp_config.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {"kamil": entry}}, f)
        req.workdir_state["mcp_path"] = str(path)

    def cleanup(self, req: RunRequest, acct: Account) -> None:
        p = req.workdir_state.pop("mcp_path", None)
        if p:
            Path(p).unlink(missing_ok=True)

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:
        a = ["-p", req.prompt, "--output-format", "stream-json"]
        if req.model:
            a += ["--model", req.model]
        if req.native_session:
            a += ["--conversation", req.native_session]
        return a

    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        if j is None:
            return [Event("raw", text=line[:500])]
        t = j.get("type") or j.get("event")
        # agy 1.5 zagnieżdża treść zdarzenia pod jego nazwą: {"event":"result","result":{...}}. Starsze wersje
        # wypisywały pola płasko. Rozpakowujemy, żeby oba formaty dawały te same zdarzenia.
        if isinstance(t, str) and isinstance(j.get(t), dict):
            j = {**j, **j[t]}
        if t == "init":
            return [Event("raw", data={"type": "init"})]
        if t == "step_update":
            st = j.get("step_type")
            if st == "agent_response" and j.get("text_delta"):
                return [Event("text", text=str(j["text_delta"]))]
            if st == "tool":
                info = j.get("tool_info") or {}
                name = str(info.get("name", ""))
                if j.get("state") == "ACTIVE":
                    return [Event("tool_call", tool=name, data={"builtin": "kamil" not in name})]
                if j.get("state") == "DONE":
                    return [Event("tool_result", tool=name, data={})]
            return []
        if t == "result":
            sid = j.get("conversation_id")
            u = j.get("usage") or {}
            out = [
                Event("session", data={"session_id": sid}, session_id=sid),
                Event(
                    "usage",
                    data={
                        "input_tokens": u.get("input_tokens"),
                        "output_tokens": u.get("output_tokens"),
                        "cache_read_tokens": u.get("cache_read_tokens"),
                    },
                ),
            ]
            status = str(j.get("status", ""))
            if status != "SUCCESS":
                msg = str(j.get("error") or status)
                cat = classify(msg)
                if cat == "auth" or "authentication required" in msg.lower():
                    out.append(Event("auth_expired", text=msg))
                    cat = "auth"
                out.append(error_event(cat, msg))
            out.append(Event("done", data={"ok": status == "SUCCESS"}))
            return out
        return [Event("raw", data={"type": t})]
