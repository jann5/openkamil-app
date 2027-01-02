"""Claude Code (niezmodyfikowane binarium `claude`). Flagi zweryfikowane lokalnie na `claude` 2.1.296:
`--tools ""` daje pustą listę narzędzi wbudowanych, `auth status` zwraca JSON, a bez logowania strumień
zawiera `assistant` z polem `error: authentication_failed` (próbka: tests/fixtures/claude_unauth.jsonl).

Obrazy: Claude Code pracuje bez wbudowanego Read (`--tools ""`), więc nie otworzy pliku z dysku sam. Obrazy z wiadomości
idą w treści polecenia: `--input-format stream-json` i jedna wiadomość użytkownika na stdin (tekst i bloki `image`
base64). Sprawdzone lokalnie na 2.1.296 bez logowania: CLI przyjmuje taką wiadomość, kończy po zamknięciu stdin, a
strumień wygląda jak przy poleceniu w argv. Obrazy z późniejszych kroków przychodzą w wyniku `plik_czytaj` (MCP).

Zwykłe polecenie idzie tą samą drogą, nie w argumentach (patrz base.run_stdin).

Dopiski na żywo: zlecenie z dopiskami (RunRequest.dopiski) też idzie przez stdin w stream-json, a wejście zostaje
otwarte. Sprawdzone na żywo na 2.1.296 (konto Claude, model haiku): wiadomość użytkownika wysłana w trakcie długiego
polecenia Bash CLI wstawia po wyniku tego narzędzia, jeszcze w tej samej turze, a z `--replay-user-messages` oddaje ją na
stdout (`type: user`, `isReplay: true`) z naszym `uuid` dopiero wtedy, gdy ją bierze. Po `result` CLI czeka na kolejną
wiadomość, więc wejście zamykamy, gdy nic nie jest w drodze."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from . import opisy
from .accounts import Account
from .base import ProviderAdapter, RunRequest, Status
from .events import Event, classify, error_event
from .uzycie import okna_claude

_ERR = {
    "authentication_failed": "auth",
    "rate_limit": "rate_limit",
    "overloaded": "overloaded",
    "billing_error": "billing",
    "model_not_found": "model",
}


# Ile Claude Code czeka na jedno nasze narzędzie. Bez tego urywa je po 60 s („The operation timed out”), wynik ginie,
# a model zaczyna od nowa. Najdłużej celowo trzymamy polecenie w programie na ekranie (do 10 min), więc 11 min. To pole
# przy serwerze podnosi też limit bezczynności dla HTTP (domyślnie 5 min). Sprawdzone na żywo na 2.1.296.
CZAS_NARZEDZIA_MS = 660_000

# Wyszukiwanie i otwieranie stron (zweryfikowane na żywo: Claude Code otwiera stronę i streszcza ją).
NARZEDZIA_INTERNETU = "WebSearch,WebFetch"


# Modele do wyboru, pełnym identyfikatorem. Claude Code nie wypisuje swoich modeli, a skrót oznacza to, co zna
# zainstalowana wersja: 2.1.296 pod „opus” uruchamia Opus 5.5, choć claude-opus-5-6 podany wprost działa (sprawdzone na
# żywo, 22.12.2026, wszystkie cztery). Nazwa na ekranie powstaje z identyfikatora (opisy.nazwa_modelu).
MODELE = ("claude-fable-5-2", "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5")

# Skróty, które Claude Code przyjmuje w `--model`. Nie ma ich na liście do wyboru, ale zapisane wcześniej działają dalej.
SKROTY = ("fable", "opus", "sonnet", "haiku")


class ClaudeAdapter(ProviderAdapter):
    name = "claude"
    obsluguje_system = True
    przyjmuje_obrazy = True
    na_zywo = True

    def default_binary(self) -> str:
        return "claude"

    def login_args(self) -> list[str]:
        return ["auth", "login", "--claudeai"]

    def logout_args(self) -> list[str]:
        return ["auth", "logout"]

    def models_args(self) -> list[str]:
        # Claude Code nie ma katalogu modeli. Aliasy modeli i poziomy wysiłku podaje jego pomoc (`--model`, `--effort`).
        return ["--help"]

    def parse_models(self, out: str) -> list[dict] | None:
        def opcja(nazwa: str) -> str:
            m = re.search(rf"^\s*{nazwa} <[^>]+>(.*?)(?=^\s*-)", out, re.M | re.S)
            return m.group(1) if m else ""

        m = re.search(r"\(([a-z]+(?:,\s*[a-z]+)+)\)", opcja("--effort"))
        wysilki = [{"id": w.strip(), "opis": None} for w in m.group(1).split(",")] if m else []
        z_pomocy = re.findall(r"'([a-z][a-z0-9.-]*)'", opcja("--model"))
        if not z_pomocy and not wysilki:
            return None

        def wpis(slug: str, zapisany: bool = False) -> dict:
            plan = slug == opisy.MODEL_PLANU
            return {
                "slug": slug,
                "nazwa": slug if plan else opisy.nazwa_modelu(slug),
                "opis": None,
                "domyslny_wysilek": None,
                "wysilki": wysilki,
                "poziom": opisy.PLAN if plan else opisy.poziom_skrotu(opisy.rodzina(slug)),
                "zapisany": zapisany,
            }

        # Nowy model wymieniony w pomocy programu trafia na listę sam, pod nazwą od dostawcy.
        nowe = [s for s in dict.fromkeys(z_pomocy) if s not in SKROTY and s not in MODELE]
        zapisane = (opisy.MODEL_PLANU, *SKROTY)
        return [wpis(s) for s in (*MODELE, *nowe)] + [wpis(s, zapisany=True) for s in zapisane]

    def status_args(self) -> list[str]:
        return ["auth", "status"]

    def parse_status(self, rc: int, out: str) -> Status:
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            return Status(False, detail="nieczytelna odpowiedź auth status", sprawdzone=False)
        if not isinstance(j, dict):
            return Status(False, detail="nieoczekiwany format auth status", sprawdzone=False)
        acc = j.get("account") if isinstance(j.get("account"), dict) else {}
        return Status(
            logged_in=bool(j.get("loggedIn")),
            identity=j.get("email") or acc.get("email"),
            method=j.get("authMethod"),
            expires_at=j.get("loginExpiresAt"),
        )

    # --- zadanie --------------------------------------------------------------------------
    def prepare(self, req: RunRequest, acct: Account) -> None:
        dozwolone = NARZEDZIA_INTERNETU.split(",") if req.internet else []
        if req.mcp_url:
            dozwolone += [f"mcp__kamil__{t}" for t in req.mcp_tools]
            req.workdir_state["mcp_path"] = self.plik_przebiegu(req, acct, "mcp-{}.json", self._mcp(req))
        if dozwolone:
            # To samo co --allowedTools; plik z --settings działa też przy pustym --setting-sources (sprawdzone na żywo).
            ustawienia = json.dumps({"permissions": {"allow": dozwolone}})
            req.workdir_state["ustawienia"] = self.plik_przebiegu(req, acct, "ustawienia-{}.json", ustawienia)
        if req.system:
            req.workdir_state["zasady"] = self.plik_przebiegu(req, acct, "zasady-{}.txt", req.system)

    @staticmethod
    def _mcp(req: RunRequest) -> str:
        cfg: dict = {"mcpServers": {"kamil": {"type": "http", "url": req.mcp_url, "timeout": CZAS_NARZEDZIA_MS}}}
        if req.mcp_token:
            cfg["mcpServers"]["kamil"]["headers"] = {"Authorization": f"Bearer {req.mcp_token}"}
        return json.dumps(cfg)

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:
        a = [
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--tools",
            NARZEDZIA_INTERNETU if req.internet else "",  # z wbudowanych najwyżej czytanie internetu
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
            "--setting-sources",
            "",
            "--disable-slash-commands",
        ]
        if req.mcp_url:
            a += ["--mcp-config", req.workdir_state["mcp_path"]]
        if req.internet or req.mcp_url:
            a += ["--settings", req.workdir_state["ustawienia"]]
        if req.system:
            a += ["--append-system-prompt-file", req.workdir_state["zasady"]]
        if req.model:
            a += ["--model", req.model]
        if req.effort:
            a += ["--effort", req.effort]
        if req.native_session:
            a += ["--resume", req.native_session]
        a += ["--input-format", "stream-json"]  # polecenie idzie na stdin (run_stdin)
        if self.steruje_na_zywo(self, req):
            a.append("--replay-user-messages")  # dopiski w trakcie też (wiadomosc_na_zywo); CLI potwierdza wzięte
        return a

    def run_stdin(self, req: RunRequest) -> str:
        tresc: list[dict] = [{"type": "text", "text": req.prompt}]
        for p in req.obrazy:
            dane = base64.b64encode(Path(p).read_bytes()).decode()
            typ = "image/png" if p.lower().endswith(".png") else "image/jpeg"  # kopie z obrazy.na_start: PNG albo JPG
            tresc.append({"type": "image", "source": {"type": "base64", "media_type": typ, "data": dane}})
        w = {"type": "user", "message": {"role": "user", "content": tresc}, "parent_tool_use_id": None}
        return json.dumps(w, ensure_ascii=False) + "\n"

    def wiadomosc_na_zywo(self, id_: str, tekst: str) -> str:
        w = {
            "type": "user",
            "message": {"role": "user", "content": [{"type": "text", "text": tekst}]},
            "parent_tool_use_id": None,
            "uuid": id_,
        }
        return json.dumps(w, ensure_ascii=False) + "\n"

    # --- parser ---------------------------------------------------------------------------
    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        if j is None:
            return [Event("raw", text=line[:500])]
        t = j.get("type")
        sid = j.get("session_id")
        if t == "system":
            sub = j.get("subtype")
            if sub == "init":
                # Program sam mówi, jakie narzędzia ma model; bez tego rozstrzyga nasz serwer (narzedzia.wczytane).
                kamila = any(str(n).startswith("mcp__kamil__") for n in j.get("tools") or ())
                dane = {"session_id": sid, "model": j.get("model"), "narzedzia_kamila": kamila}
                return [Event("session", data=dane, session_id=sid)]
            if sub == "api_retry":
                cat = _ERR.get(str(j.get("error")), "other")
                return [Event("limit", data={"category": cat, "attempt": j.get("attempt")}, session_id=sid)]
            return [Event("raw", data={"type": t, "subtype": sub})]
        if t == "rate_limit_event":
            info = j.get("rate_limit_info", j)
            # Claude Code pisze pola camelCase (resetsAt, rateLimitType), a okna z zużyciem w unifiedWindows.
            data = {
                "status": info.get("status"),
                "resets_at": info.get("resetsAt", info.get("resets_at")),
                "rate_limit_type": info.get("rateLimitType", info.get("rate_limit_type")),
                "utilization": info.get("utilization"),
                "okna": okna_claude(info),
            }
            if data["utilization"] is None and data["okna"]:
                data["utilization"] = max(o["procent"] for o in data["okna"]) / 100
            return [Event("limit", data=data)]
        if t == "assistant":
            out: list[Event] = []
            err = j.get("error")
            msg = j.get("message", {})
            for b in msg.get("content", []) or []:
                if b.get("type") == "text" and not err:
                    out.append(Event("text", text=b.get("text", ""), session_id=sid))
                elif b.get("type") == "tool_use":
                    name = str(b.get("name", ""))
                    out.append(
                        Event(
                            "tool_call",
                            tool=name.removeprefix("mcp__kamil__"),
                            data={"input": b.get("input"), "builtin": not name.startswith("mcp__kamil__")},
                        )
                    )
            if err:
                text = " ".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text")
                cat = _ERR.get(err) or classify(f"{err} {text}")
                if cat == "auth":
                    out.append(Event("auth_expired", text=text))
                out.append(error_event(cat, text or str(err)))
            return out
        if t == "user" and (j.get("isReplay") or j.get("is_replay")):
            # CLI wziął wiadomość z wejścia do rozmowy (polecenie startowe albo dopisek osoby).
            return [Event("dopisek", data={"id": j.get("uuid")}, session_id=sid)]
        if t == "user":
            out = []
            for b in j.get("message", {}).get("content", []) or []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    out.append(Event("tool_result", data={"is_error": bool(b.get("is_error"))}))
            return out
        if t == "result":
            out = []
            u = j.get("usage") or {}
            out.append(
                Event(
                    "usage",
                    data={
                        "input_tokens": u.get("input_tokens"),
                        "output_tokens": u.get("output_tokens"),
                        "cache_read_tokens": u.get("cache_read_input_tokens"),
                        "cost_usd": j.get("total_cost_usd"),
                    },
                    session_id=sid,
                )
            )
            if j.get("is_error"):
                # Tura skończona błędem, którego wiadomość modelu mogła nie nazwać (np. „You've hit your session limit”).
                tekst = str(j.get("result") or j.get("subtype") or "")
                cat = classify(tekst)
                if cat == "auth":
                    out.append(Event("auth_expired", text=tekst))
                out.append(error_event(cat, tekst))
            out.append(Event("done", data={"ok": not j.get("is_error")}, session_id=sid))
            return out
        return [Event("raw", data={"type": t})]
