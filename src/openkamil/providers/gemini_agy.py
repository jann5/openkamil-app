"""Gemini przez oficjalny program Google, Antigravity CLI (`agy`). Zamknięcie i błędy konta sprawdzone na prawdziwym programie
1.6.4 z podstawionym serwerem Google; na prawdziwym koncie jeszcze nie sprawdzone.

Model dostaje tylko narzędzia Kamila. Program nie ma do tego flagi, ma za to własnych agentów: każde zlecenie dostaje plik
agenta bez wbudowanych narzędzi (`excludeDefaultComponents`, pusta lista `tools`) i z jednym serwerem MCP. Brakujący albo
zepsuty plik zatrzymuje program, zanim zacznie pracę. Program zostawia modelowi trzy drobne narzędzia do zasobów MCP i zadań w
tle (`list_resources`, `read_resource`, `manage_task`): widzą tylko serwer Kamila, który zasobów nie ma, i pustą listę zadań. Reguły `deny` w ustawieniach
to druga zasuwa.

Program czyta też `.agents/` z katalogu, w którym rusza, i z katalogów nad nim aż do granicy repozytorium: taki folder
podmienia agenta, dokłada serwery i uruchamia polecenia. Dlatego nigdy nie rusza w katalogu pracy zlecenia, tylko w pustym
katalogu konta z własną granicą repozytorium.

Warunki Google (antigravity.google/terms, pkt 6) pozwalają uruchamiać niezmieniony program w trybie headless, z własnymi
agentami i serwerami MCP. Zakazują brania tokenów, zmieniania programu i wspólnej puli kont."""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from .accounts import Account
from .base import ProviderAdapter, RunRequest, Status
from .events import Event, classify, error_event

SERWER = "kamil"
_PRZEDROSTEK = f"mcp_{SERWER}_"
USTAWIENIA = json.dumps(
    {
        "agentMode": "",
        "toolPermission": "request-review",
        "permissions": {
            "allow": [f"mcp({SERWER}/*)"],
            "deny": [
                f"{co}(*)" for co in ("command", "read_file", "write_file", "read_url", "execute_url", "download_url")
            ],
        },
    }
)
_LINIA_MODELU = re.compile(r"^([a-z0-9][a-z0-9.-]*)(?:\t+| {2,})(\S.*?)\s*$")
_WYSILEK = re.compile(r"^(?P<slug>.+)-(?P<w>none|low|medium|high|xhigh|max)$")
_POZIOMY = ("none", "low", "medium", "high", "xhigh", "max")
_MODEL = re.compile(r"invalid model selection|not recognized as a known model|requested model is disallowed", re.I)
# Google chce, żeby człowiek potwierdził konto w przeglądarce: prowadzi do tego zwykłe ponowne połączenie.
_POTWIERDZ = re.compile(r"verification required|verify your (account|identity)", re.I)
# Konto albo plan bez prawa do tego programu. Prawdziwe komunikaty agy 1.6.4: „Eligibility check failed: Your current
# account is not eligible for Antigravity…”, „PERMISSION_DENIED (code 403): …”.
_PLAN = re.compile(r"eligibility check failed|(not|in)[ -]?eligible|prepaid balance", re.I)
_ODMOWA = re.compile(r"permission_denied|\b403\b", re.I)


def _kategoria(opis: str) -> str:
    if _MODEL.search(opis):
        return "model"
    if _POTWIERDZ.search(opis):
        return "auth"
    if _PLAN.search(opis):
        return "billing"
    kategoria = classify(opis)
    return "billing" if kategoria == "other" and _ODMOWA.search(opis) else kategoria


def _zapisz(plik: Path, tresc: str) -> None:
    """Plik tylko dla właściciela, od razu cały: inne zlecenie tego konta może go właśnie czytać."""
    plik.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = plik.with_name(f".{uuid.uuid4().hex}")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="") as f:
        f.write(tresc)
    os.replace(tmp, plik)


def _agent(nazwa: str, req: RunRequest) -> str:
    """Plik agenta jednego zlecenia. Wartości zapisane jako JSON, który jest poprawnym YAML-em."""
    pola: dict[str, object] = {
        "name": nazwa,
        "description": "Kamil",
        "mainAgent": True,
        "subagent": False,
        "excludeDefaultComponents": True,
        "tools": [],
        "commandExecutionPolicy": "off",
    }
    if req.mcp_url:
        pola["mcpServers"] = [
            {
                "name": SERWER,
                "serverUrl": req.mcp_url,
                "headers": {"Authorization": f"Bearer {req.mcp_token or ''}"},
                "enabledTools": list(req.mcp_tools),
                # Bez tego program chowa narzędzia za wbudowanym pośrednikiem, którego ten agent nie ma.
                "tools": {n: {"eager": True} for n in req.mcp_tools},
                "timeoutSeconds": 660,
            }
        ]
    naglowek = "\n".join(f"{k}: {json.dumps(v)}" for k, v in pola.items())
    return f"---\n{naglowek}\n---\n{req.system or 'Jesteś Kamil.'}\n"


class AgyAdapter(ProviderAdapter):
    name = "gemini"
    obsluguje_system = True
    czyta_internet = False
    wlasny_program = True
    limit_wyniku = 9500  # program ucina wynik narzędzia powyżej 10 000 bajtów (zmierzone na 1.6.4)

    def default_binary(self) -> str:
        return "agy"

    def extra_env(self, acct: Account) -> dict[str, str]:  # noqa: ARG002
        # Logowanie w pliku w katalogu konta, a nie w pęku kluczy, wspólnym dla wszystkich kont na komputerze.
        return {"AGY_CLI_DISABLE_AUTO_UPDATE": "1", "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1"}

    def _env(self, acct: Account) -> dict[str, str]:
        plik = acct.home / ".gemini" / "antigravity-cli" / "settings.json"
        if not plik.exists() or plik.read_text("utf-8") != USTAWIENIA:
            _zapisz(plik, USTAWIENIA)
        return super()._env(acct)

    def login_args(self) -> list[str]:
        return ["login", "--no-browser"]  # wypisuje adres i czeka na wklejony kod

    def login_args_local(self) -> list[str]:
        return ["login"]  # otwiera przeglądarkę, adres zwrotny http://localhost:<port>/auth/callback

    def logout_args(self) -> list[str]:
        return ["logout"]

    def status_args(self) -> list[str]:
        return ["login", "--status"]  # 0: zalogowany, 1: nie

    def usage_args(self):
        return ["usage"]

    def parse_status(self, rc: int, out: str) -> Status:  # noqa: ARG002
        return Status(logged_in=rc == 0, detail="agy login --status (bez tożsamości)", sprawdzone=rc in (0, 1))

    def models_args(self) -> list[str]:
        return ["models"]

    def parse_models(self, out: str) -> list[dict] | None:
        """Program wypisuje każdy poziom wysiłku jako osobny model („gemini-4-neon-high   Gemini Neon (High)”), a przyjmuje
        też sam model i `--effort`: na liście jest jeden model z poziomami."""
        modele: dict[str, dict] = {}
        for m in filter(None, map(_LINIA_MODELU.match, out.splitlines())):
            slug, nazwa, w = m[1], m[2], None
            if z := _WYSILEK.match(slug):
                slug, w = z["slug"], z["w"]
                nazwa = re.sub(r"\s*\([^()]*\)$", "", nazwa)
            wpis = modele.setdefault(
                slug,
                {"slug": slug, "nazwa": nazwa, "opis": None, "poziom": None, "domyslny_wysilek": None, "wysilki": []},
            )
            if w and all(x["id"] != w for x in wpis["wysilki"]):
                wpis["wysilki"].append({"id": w, "opis": None})
        for wpis in modele.values():
            wpis["wysilki"].sort(key=lambda x: _POZIOMY.index(x["id"]))
        return list(modele.values()) or None

    # --- praca ------------------------------------------------------------------------------
    def katalog_procesu(self, req: RunRequest, acct: Account) -> str:  # noqa: ARG002
        katalog = acct.root / "pusty"
        # Najmniejsze repozytorium, jakie program uznaje: nad nie po `.agents/` już nie zagląda.
        for d in ("objects", "refs"):
            (katalog / ".git" / d).mkdir(parents=True, exist_ok=True, mode=0o700)
        if not (glowa := katalog / ".git" / "HEAD").exists():
            _zapisz(glowa, "ref: refs/heads/main\n")
        return str(katalog)

    def prepare(self, req: RunRequest, acct: Account) -> None:
        # Osobny agent na każde zlecenie: kilka zleceń i pomocnicy na jednym koncie nie nadpisują sobie tokenu.
        nazwa = f"kamil-{uuid.uuid4().hex}"
        plik = acct.home / ".gemini" / "config" / "agents" / f"{nazwa}.md"
        _zapisz(plik, _agent(nazwa, req))
        req.workdir_state["agent"] = str(plik)

    def cleanup(self, req: RunRequest, acct: Account) -> None:  # noqa: ARG002
        if plik := req.workdir_state.pop("agent", None):
            Path(plik).unlink(missing_ok=True)

    def run_stdin(self, req: RunRequest) -> str:
        return json.dumps({"event": "user", "message": {"content": req.prompt}}) + "\n"

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:  # noqa: ARG002
        a = [
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--agent",
            Path(req.workdir_state["agent"]).stem,
            "--disable-slash-commands",
            "--no-server",  # bez wspólnego procesu w tle, który przeżyłby „Zatrzymaj”
        ]
        if req.model:
            a += ["--model", req.model]
        if req.effort:
            a += ["--effort", req.effort]
        if req.native_session:
            a += ["--conversation", req.native_session]
        return a

    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        if j is None:
            return [Event("raw", text=line[:500])]
        t = j.get("type") or j.get("event")
        # Treść zdarzenia jest pod jego nazwą: {"event":"result","result":{...}}. Starsze wersje wypisywały pola płasko.
        if isinstance(t, str) and isinstance(j.get(t), dict):
            j = {**j, **j[t]}
        sid = j.get("conversation_id")
        sesja = [Event("session", data={"session_id": sid}, session_id=sid)] if sid else []
        if t == "step_update":
            krok, stan = j.get("step_type"), j.get("state")
            if krok == "agent_response" and j.get("text_delta"):
                return [*sesja, Event("text", text=str(j["text_delta"]))]
            if krok == "tool":
                info = j.get("tool_info") or {}
                pelna = str(info.get("name") or j.get("tool_name") or "")
                nazwa = pelna.removeprefix(_PRZEDROSTEK)
                if stan == "ACTIVE":
                    return [*sesja, Event("tool_call", tool=nazwa, data={"builtin": nazwa == pelna})]
                if stan in ("DONE", "ERROR"):
                    return [Event("tool_result", tool=nazwa, data={"is_error": stan == "ERROR"})]
            return []
        if t == "result":
            u = j.get("usage") or {}
            dane = {k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_tokens")}
            out = [*sesja, Event("usage", data=dane)]
            status = str(j.get("status", ""))
            if status != "SUCCESS":
                opis = str(j.get("error") or status)
                kategoria = _kategoria(opis)
                if kategoria == "auth":
                    out.append(Event("auth_expired", text=opis))
                out.append(error_event(kategoria, opis))
            out.append(Event("done", data={"ok": status == "SUCCESS"}))
            return out
        return [Event("raw", data={"type": t})]

    def run(self, acct: Account, req: RunRequest) -> Iterator[Event]:
        """Numer rozmowy jest w każdym kroku: oddajemy go raz, przy pierwszym śladzie pracy."""
        podana = None
        with closing(super().run(acct, req)) as zdarzenia:
            for ev in zdarzenia:
                if ev.kind == "session":
                    if ev.session_id == podana:
                        continue
                    podana = ev.session_id
                yield ev
