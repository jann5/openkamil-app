"""Grok Build (`grok`), oficjalny program xAI, logowanie kontem Groka. Zamknięcie sprawdzone na prawdziwym programie 1.0.116
z podstawionym modelem; na prawdziwym koncie jeszcze nie sprawdzone. Konto Cursora w tym samym programie: cursor.py.

Model dostaje tylko narzędzia Kamila. Program chowa je za dwoma własnymi (`search_tool` szuka, `use_tool` woła), a reszta
wbudowanych (powłoka, pliki, strony, pomocnicy) jest odcięta listą `--tools`. Konto należy do jednej osoby, patrz
`Policy.tylko_wlasciciel`."""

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
# Adres i token zadania program podstawia ze środowiska procesu: na dysku nie ma tokenu, a zlecenia naraz na jednym koncie
# nie nadpisują sobie pliku. Domyślny adres (port 9, nikt tam nie słucha) jest dla poleceń bez zadania.
USTAWIENIA = f"""\
[cli]
auto_update = false

[features]
telemetry = false
feedback = false

[telemetry]
trace_upload = false

[mcp_servers.{SERWER}]
url = "${{KAMIL_MCP_URL:-http://127.0.0.1:9/mcp}}"
headers = {{ "Authorization" = "Bearer ${{KAMIL_MCP_TOKEN:-brak}}" }}
startup_timeout_sec = 20
tool_timeout_sec = 660
"""
# Program potrafi czytać ustawienia, reguły, serwery i rozmowy innych programów (Claude Code, Cursor) z katalogu pracy i
# domowego. Kamil bierze wyłącznie to, co sam podał.
WYLACZNIKI = {
    **{
        f"GROK_{skad}_{co}_ENABLED": "0"
        for skad in ("CLAUDE", "CURSOR")
        for co in ("AGENTS", "HOOKS", "MCPS", "RULES", "SESSIONS", "SKILLS")
    },
    "GROK_TELEMETRY_ENABLED": "0",
    "GROK_TELEMETRY_TRACE_UPLOAD": "0",
    "DISABLE_TELEMETRY": "1",
    "GROK_FEEDBACK_ENABLED": "0",
    "GROK_DISABLE_AUTOUPDATER": "1",
    "GROK_MEMORY": "0",
    "GROK_MAX_MCP_OUTPUT_BYTES": "100000",  # domyślne 20 000 ucina dłuższe wyniki narzędzi Kamila
}

_MODEL = re.compile(r"couldn't set model|unknown model|requires a grok subscription", re.I)
_LIMIT = re.compile(r"free.usage", re.I)
_TRESC = re.compile(r"violates? (our |the )?usage guidelines", re.I)
# Konto bez prawa do pracy: „API error (status 403 Forbidden): permission-denied: …” (grok 1.0.116).
_ODMOWA = re.compile(r"permission.denied|\b403\b", re.I)
_LINIA_MODELU = re.compile(r"^\s+[*-]\s+(\S+)(\s+\(default\))?\s*$")
_WYSILEK = re.compile(r"[a-z]{1,20}")


def _kategoria(opis: str) -> str:
    if _MODEL.search(opis):
        return "model"
    if _LIMIT.search(opis):
        return "rate_limit"
    if _TRESC.search(opis):
        return "content"
    kategoria = classify(opis)
    return "billing" if kategoria == "other" and _ODMOWA.search(opis) else kategoria


def _wysilki(info: dict) -> tuple[list[dict], str | None]:
    """Poziomy wysiłku modelu i domyślny, z katalogu programu. Pozycje to napisy albo obiekty z `value`."""
    if not info.get("supports_reasoning_effort"):
        return [], None
    poziomy, domyslny = [], info.get("reasoning_effort")
    for p in info.get("reasoning_efforts") or []:
        w = p.get("value") if isinstance(p, dict) else p
        if isinstance(w, str) and _WYSILEK.fullmatch(w) and w not in poziomy:
            poziomy.append(w)
            if isinstance(p, dict) and p.get("default"):
                domyslny = w
    return [{"id": w, "opis": None} for w in poziomy], domyslny if domyslny in poziomy else None


def _narzedzie(j: dict) -> tuple[str, bool] | None:
    """(nazwa, czy obce) z wywołania narzędzia. None: szukanie w spisie narzędzi, które niczego nie robi."""
    nazwa = str(j.get("toolName") or j.get("title") or "")
    if nazwa in ("search_tool", "GetMcpTools"):
        return None
    if nazwa == "use_tool":
        we = j.get("rawInput")
        nazwa = str(we.get("tool_name") or "use_tool") if isinstance(we, dict) else "use_tool"
    serwer, _, reszta = nazwa.partition("__")
    return (reszta, False) if serwer == SERWER and reszta else (nazwa, True)


class GrokAdapter(ProviderAdapter):
    name = "grok"
    obsluguje_system = True
    czyta_internet = False
    narzedzia_odroczone = True
    naglowek_spisu = (
        f"Twoje narzędzia (wołasz je przez `use_tool`, w `tool_name` podaj `{SERWER}__<nazwa>`). To skrót: pełny opis i "
        "pola pokaże `search_tool`, przeczytaj je przed pierwszym użyciem narzędzia."
    )
    wlasny_program = True
    posrednicy = ("search_tool", "use_tool")
    zawsze_odciete: tuple[str, ...] = ()

    def default_binary(self) -> str:
        return "grok"

    def _env(self, acct: Account) -> dict[str, str]:
        plik = acct.state_dir / "config.toml"
        if not plik.exists() or plik.read_text("utf-8") != USTAWIENIA:
            tmp = plik.with_name(f".config-{uuid.uuid4().hex}")
            tmp.write_text(USTAWIENIA, "utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, plik)
        return {**super()._env(acct), **WYLACZNIKI}

    def login_args(self) -> list[str]:
        return ["login", "--device-code"]

    def login_args_local(self) -> list[str]:
        return ["login"]

    def logout_args(self) -> list[str]:
        return ["logout"]

    def status_args(self) -> list[str]:
        return ["models"]  # osobnego polecenia o stan konta program nie ma; to nie wydaje limitu

    def parse_status(self, rc: int, out: str) -> Status:
        tekst = out.lower()
        if "you are not authenticated" in tekst or "not signed in" in tekst:
            return Status(False)
        if rc == 0 and "you are logged in" in tekst:
            return Status(True, method="Grok")
        return Status(False, detail="brak odpowiedzi programu", sprawdzone=False)

    def models_args(self) -> list[str]:
        return ["models"]

    def parse_models(self, out: str) -> list[dict] | None:
        if "you are logged in" not in out.lower():
            return None
        return [
            {"slug": m[1], "nazwa": m[1], "opis": None, "poziom": None, "domyslny_wysilek": None, "wysilki": []}
            for m in map(_LINIA_MODELU.match, out.splitlines())
            if m
        ]

    def models(self, acct: Account, timeout: int = 60) -> list[dict] | None:
        """Lista z `grok models`, a nazwy i poziomy wysiłku z katalogu, który program przy tym zapisał."""
        modele = super().models(acct, timeout)
        if not modele:
            return modele
        try:
            katalog = json.loads((acct.state_dir / "models_cache.json").read_text("utf-8"))["models"]
        except (OSError, ValueError, KeyError, TypeError):
            return modele
        wynik = []
        for m in modele:
            wpis = katalog.get(m["slug"]) if isinstance(katalog, dict) else None
            info = wpis.get("info", wpis) if isinstance(wpis, dict) else {}
            if not isinstance(info, dict) or info.get("hidden"):
                continue
            wysilki, domyslny = _wysilki(info)
            wynik.append(
                {**m, "nazwa": str(info.get("name") or m["nazwa"]), "wysilki": wysilki, "domyslny_wysilek": domyslny}
            )
        return wynik

    # --- praca ------------------------------------------------------------------------------
    def katalog_procesu(self, req: RunRequest, acct: Account) -> str:  # noqa: ARG002
        # `.grok/config.toml` z katalogu pracy może podmienić serwer „kamil”, a wtedy model nie ma naszych narzędzi.
        return self.pusty_katalog(acct)

    def prepare(self, req: RunRequest, acct: Account) -> None:
        # Polecenie w pliku: długość argumentów ogranicza system, a na wspólnym komputerze każdy widzi je w `ps`.
        katalog = acct.root / "run"
        katalog.mkdir(mode=0o700, exist_ok=True)
        plik = katalog / f"polecenie-{uuid.uuid4().hex}.txt"
        with open(os.open(plik, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="") as f:
            f.write(req.prompt)
        req.workdir_state["polecenie"] = str(plik)
        # Numer nowej rozmowy nadajemy sami: program podaje go dopiero na końcu, a praca ucięta limitem czasu ma być
        # wznowiona w tej samej rozmowie.
        req.workdir_state["rozmowa"] = req.native_session or str(uuid.uuid4())

    def cleanup(self, req: RunRequest, acct: Account) -> None:  # noqa: ARG002
        if plik := req.workdir_state.pop("polecenie", None):
            Path(plik).unlink(missing_ok=True)

    def run_env(self, req: RunRequest) -> dict[str, str]:
        if not req.mcp_url:
            return {}
        return {"KAMIL_MCP_URL": req.mcp_url, "KAMIL_MCP_TOKEN": req.mcp_token or ""}

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:
        a = [
            "--prompt-file",
            req.workdir_state["polecenie"],
            "--verbatim",
            "--output-format",
            "streaming-json",
            "--cwd",
            self.katalog_procesu(req, acct),
            "--no-plan",
            "--no-subagents",
            "--no-ask-user",
            "--no-memory",
            "--disable-web-search",
            "--no-auto-update",
            "--no-wait-for-background",
            # Czego nie ma na liście --allow, to jest odrzucane bez pytania.
            "--permission-mode",
            "dontAsk",
            # Zostają tylko pośrednicy do serwera Kamila. Sam tryb dontAsk przepuściłby czytanie plików z dysku.
            "--tools",
            f"mcp__{SERWER}",
        ]
        if req.mcp_url:
            a += [x for n in req.mcp_tools for x in ("--allow", f"MCPTool({SERWER}__{n})")]
        if odciete := (*self.zawsze_odciete, *(() if req.mcp_url else self.posrednicy)):
            a += ["--disallowed-tools", ",".join(odciete)]
        if req.system:
            a += ["--system-prompt-override", req.system]
        if req.model:
            a += ["--model", req.model]
        if req.effort:
            a += ["--reasoning-effort", req.effort]
        return a + ["--resume" if req.native_session else "--session-id", req.workdir_state["rozmowa"]]

    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        if j is None:
            return [Event("raw", text=line[:500])]
        t = j.get("type")
        if t == "text":
            return [Event("text", text=str(j.get("data") or ""))]
        if t == "tool_call":
            n = _narzedzie(j)
            if n is None:
                return [Event("raw", data={"type": t, "tool": "search_tool"})]
            return [Event("tool_call", tool=n[0], data={"builtin": n[1], "id": j.get("toolCallId")})]
        if t == "tool_call_update" and j.get("status") in ("completed", "failed"):
            return [Event("tool_result", data={"is_error": j["status"] == "failed", "id": j.get("toolCallId")})]
        if t == "usage" and isinstance(u := j.get("usage"), dict):
            dane = {
                "input_tokens": u.get("input_tokens"),
                "output_tokens": u.get("output_tokens"),
                "cache_read_tokens": u.get("cache_read_input_tokens"),
            }
            return [Event("usage", data=dane)]
        if t == "end":
            powod = j.get("stopReason")
            if powod == "end_turn":
                return [Event("done", data={"ok": True})]
            if powod == "refusal":
                return [error_event("content", "odmowa z powodu treści"), Event("done", data={"ok": False})]
            return [error_event("other", f"praca przerwana: {powod}"), Event("done", data={"ok": False})]
        if t == "error":
            opis = str(j.get("message") or "")
            kategoria = _kategoria(opis)
            wygaslo = [Event("auth_expired", text=opis)] if kategoria == "auth" else []
            return [*wygaslo, error_event(kategoria, opis), Event("done", data={"ok": False})]
        return [Event("raw", data={"type": t})]

    def run(self, acct: Account, req: RunRequest) -> Iterator[Event]:
        """Program oddaje odpowiedź po kawałku słowa: sklejamy je w całe teksty. Numer rozmowy podajemy przy pierwszym
        śladzie pracy, bo przy błędzie startu (logowanie, model) nie ma jeszcze czego wznawiać."""
        kawalki: list[str] = []
        narzedzia: dict[object, str] = {}  # wywołania tej tury, żeby wynik miał nazwę, a powtórzone zgłoszenie znikło
        sesja_podana = False
        with closing(super().run(acct, req)) as zdarzenia:
            for ev in zdarzenia:
                mysl = ev.kind == "raw" and ev.data.get("type") == "thought"
                if not sesja_podana and (mysl or ev.kind in ("text", "tool_call", "usage")):
                    sesja_podana = True
                    sid = req.workdir_state["rozmowa"]
                    yield Event("session", data={"session_id": sid}, session_id=sid)
                if ev.kind == "text":
                    kawalki.append(ev.text)
                    continue
                if kawalki and (ev.kind != "raw" or mysl):
                    yield Event("text", text="".join(kawalki))
                    kawalki.clear()
                if ev.kind == "tool_call":
                    if ev.data["id"] in narzedzia:
                        continue
                    narzedzia[ev.data["id"]] = ev.tool
                elif ev.kind == "tool_result":
                    if ev.data["id"] not in narzedzia:
                        continue  # wynik szukania w spisie narzędzi
                    ev.tool = narzedzia[ev.data["id"]]
                yield ev
            if kawalki:
                yield Event("text", text="".join(kawalki))
