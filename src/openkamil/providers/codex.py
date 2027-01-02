"""OpenAI Codex CLI (`codex`). Na żywo (codex 0.176.0, bez logowania) potwierdzone: istnienie flag (`exec --json`,
`-C`, `-c`, `-m`, `--sandbox`, `resume`, `login --device-auth`), `login status` (kod 1, „Not logged in”) oraz to, że
`codex exec` bez logowania pisze błąd TYLKO na stderr (stdout pusty). Na żywo (codex 0.177.3, konto ChatGPT) potwierdzone
też: `features.shell_tool=false` zabiera powłokę, a WYLACZONE_FUNKCJE zabierają narzędzia spoza naszej bramki. Hosting przez
Kamila (kamil_hosted) tylko w kontenerze dedykowanym jednej osobie, patrz policy.py."""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path

from . import opisy
from .accounts import Account
from .base import ProviderAdapter, RunRequest, Status
from .events import Event, classify, error_event

# Plik ustawień jednego zlecenia w katalogu Codexa, wczytywany przez `--profile` na wierzch config.toml.
PROFIL, KONIEC_PROFILU = "kamil-", ".config.toml"


def _usun_stare(dom: Path) -> None:
    """Pliki zleceń, których nikt nie posprzątał, bo aplikacja padła. Zlecenie nie trwa doby."""
    for plik in dom.glob(f"{PROFIL}*{KONIEC_PROFILU}"):
        with contextlib.suppress(OSError):
            if time.time() - plik.stat().st_mtime > 86400:
                plik.unlink()


# Funkcje Codexa wyłączane przy każdym zleceniu. Sprawdzone na żywo (codex 0.177.3, konto ChatGPT, 12.12.2026): bez tego
# Codex dokłada ok. 170 narzędzi z aplikacji połączonych z kontem ChatGPT (np. zapytania SQL, wdrożenia, płatności),
# generowanie obrazów (włączane tylko w osobnym przebiegu bez innych narzędzi, grafika.py), cele, przeglądarkę i sterowanie komputerem. Te narzędzia działają poza naszą bramką i mogą coś
# zmienić na zewnątrz bez kliknięcia „Zatwierdź”. view_image otwiera każdy obraz z dysku po ścieżce, poza plikami
# zlecenia i zgodą na foldery Maca; zostaje tylko tam, gdzie Codex sam robi obraz (22.12.2026: klucz przyjmują 0.176.0,
# 0.177.3 i 0.179.0). Po wyłączeniu zostaje: apply_patch (zablokowany przez
# --sandbox read-only), nasze narzędzia MCP „kamil” i wyszukiwanie w internecie (oba sprawdzone na żywo z tą listą).
# code_mode_host musi zostać włączony: przez niego idą nasze narzędzia MCP i wyszukiwanie. Każdy klucz przyjmują też
# codex 0.176.0 i 0.177.3; nieznany klucz (np. features.pets) kończy start błędem, więc listę zmieniamy tylko po teście.
WYLACZONE_FUNKCJE = (
    "apps",
    "plugins",
    "remote_plugin",
    "multi_agent",
    "image_generation",
    "goals",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "unified_exec",
    "hooks",
    "skill_mcp_dependency_install",
    "tool_suggest",
    "in_app_local_automation",
    "workspace_dependencies",
    "view_image",
)


def _wlaczona(funkcja: str, req: RunRequest) -> str:
    return "true" if req.grafika and funkcja in ("image_generation", "view_image") else "false"


class CodexAdapter(ProviderAdapter):
    name = "codex"
    obsluguje_system = True
    przyjmuje_obrazy = True
    robi_obrazy = True
    cale_wiadomosci = True
    # Sprawdzone na żywo (codex 0.176.0): opisy narzędzi MCP leżą w `ALL_TOOLS` wewnątrz narzędzia do kodu, a model na
    # starcie widzi tylko, że serwer „kamil” istnieje. Ustawienia, które by to zmieniło, Codex nie ma.
    narzedzia_odroczone = True
    naglowek_spisu = (
        "Twoje narzędzia (w kodzie: `tools.mcp__kamil__<nazwa>`). To skrót: pełny opis i pola masz w `ALL_TOOLS` pod tą "
        "nazwą, przeczytaj go przed pierwszym użyciem narzędzia."
    )

    def default_binary(self) -> str:
        return "codex"

    def login_args(self) -> list[str]:
        return ["login", "--device-auth"]

    def login_args_local(self) -> list[str]:
        return ["login"]  # zweryfikowane: lokalny serwer na :1455, adres zwrotny http://127.0.0.1:1455/auth/callback

    def logout_args(self) -> list[str]:
        return ["logout"]

    def models_args(self) -> list[str]:
        # Katalog, który Codex sam odświeża dla konta; ten sam, z którego bierze listę modeli w aplikacji Codex.
        return ["debug", "models"]

    def parse_models(self, out: str) -> list[dict] | None:
        try:
            dane = json.loads(out)
        except ValueError:
            return None
        modele = [
            m for m in dane.get("models", []) if isinstance(m, dict) and m.get("visibility") == "list" and m.get("slug")
        ]
        modele.sort(key=lambda m: m.get("priority") if isinstance(m.get("priority"), int) else 10**6)
        return [
            {
                "slug": str(m["slug"]),
                "nazwa": str(m.get("display_name") or m["slug"]),
                "opis": None,
                "poziom": opisy.poziom_opisu(m.get("description")),
                "domyslny_wysilek": m.get("default_reasoning_level") or None,
                "wysilki": [
                    {"id": str(p["effort"]), "opis": None}
                    for p in m.get("supported_reasoning_levels") or []
                    if isinstance(p, dict) and p.get("effort")
                ],
            }
            for m in modele
        ]

    def status_args(self) -> list[str]:
        return ["login", "status"]

    def parse_status(self, rc: int, out: str) -> Status:
        # Zweryfikowane na żywo (codex 0.176.0): bez logowania kod 1 i tekst „Not logged in”.
        # Inny kod niż 0 i 1 to program, który padł (np. zatrzymany przez system z braku pamięci), a nie odpowiedź.
        brak = "not logged in" in out.lower()
        return Status(logged_in=rc == 0 and not brak, method=out.strip()[:80] or None, sprawdzone=brak or rc in (0, 1))

    def run_env(self, req: RunRequest) -> dict[str, str]:
        return {"KAMIL_MCP_TOKEN": req.mcp_token} if req.mcp_token else {}

    def katalog_obrazow(self, acct: Account) -> Path:
        """Tu Codex zapisuje obrazy, w podkatalogu z numerem rozmowy (źródła 0.177.3: ext/image-generation)."""
        return self._dom_programu(acct) / "generated_images"

    def _dom_programu(self, acct: Account) -> Path:
        """Konto z tego komputera nie ma CODEX_HOME, więc pracuje w domyślnym ~/.codex."""
        env = self._env(acct)
        return Path(env.get("CODEX_HOME") or Path(env["HOME"]) / ".codex")

    def prepare(self, req: RunRequest, acct: Account) -> None:
        profil = []
        if req.system:
            # Napis z json.dumps jest poprawnym napisem TOML (sprawdzone na żywo, codex 0.177), poza znakiem DEL.
            profil.append(
                "developer_instructions = " + json.dumps(req.system, ensure_ascii=False).replace("\x7f", "\\u007f")
            )
        if req.mcp_url:
            # Tylko lista; adres i reszta serwera zostają w argumentach i łączą się z tym wpisem.
            lista = ", ".join(f'"{t}"' for t in req.mcp_tools)
            profil += ["", "[mcp_servers.kamil]", f'url = "{req.mcp_url}"', f"enabled_tools = [{lista}]"]
        if not profil:
            return
        dom = self._dom_programu(acct)
        _usun_stare(dom)
        plik = self.plik_przebiegu(req, acct, PROFIL + "{}" + KONIEC_PROFILU, "\n".join(profil) + "\n", dom)
        req.workdir_state["profil"] = Path(plik).name.removesuffix(KONIEC_PROFILU)

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:
        a = [
            "exec",
            *(["--profile", req.workdir_state["profil"]] if req.system or req.mcp_url else []),
            "--json",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "-C",
            req.cwd,
            "-c",
            'cli_auth_credentials_store="file"',
            "-c",
            "features.shell_tool=false",  # sprawdzone na żywo (codex 0.177.3): model nie ma narzędzia powłoki
            # Tworzenie obrazów tylko w osobnym przebiegu bez innych narzędzi (grafika.py).
            *[x for f in WYLACZONE_FUNKCJE for x in ("-c", f"features.{f}={_wlaczona(f, req)}")],
            "-c",
            # Własni pomocnicy Codexa: samo features.multi_agent=false ich nie zabiera (sprawdzone na żywo, codex 0.176.0).
            # Działaliby poza limitem pamięci i „Zatrzymaj” Kamila. Klucz przyjmują 0.176.0, 0.177.3 i 0.179.0; 0.179.0
            # pisze na stderr, że woli flagę --no-subagents, której starsze wersje nie znają (kończą start błędem).
            "agents.enabled=false",
            "-c",
            # "live": wyszukiwanie i otwieranie stron (zweryfikowane na żywo, codex 0.177); potrzebuje codex-code-mode-host.
            'web_search="live"' if req.internet else 'web_search="disabled"',
        ]
        if req.mcp_url:
            a += [
                "-c",
                f'mcp_servers.kamil.url="{req.mcp_url}"',
                "-c",
                'mcp_servers.kamil.bearer_token_env_var="KAMIL_MCP_TOKEN"',
                "-c",
                # Narzędzia Kamila pracują do 10 min (czekanie na program na komputerze, na pomocników).
                "mcp_servers.kamil.tool_timeout_sec=660",
                # codex exec nie ma kogo zapytać o zgodę i bez tego odrzuca każde wywołanie naszego MCP. Nasze narzędzia
                # zmieniają tylko pamięć Kamila (z historią wersji), więc zatwierdzamy je z góry (sprawdzone, codex 0.177).
                "-c",
                'mcp_servers.kamil.default_tools_approval_mode="approve"',
            ]
        if req.model:
            a += ["-m", req.model]
        if req.effort:
            # codex 0.176: wysiłek tylko przez klucz konfiguracji (flagi nie ma); wartość sprawdzona z katalogu modeli.
            a += ["-c", f'model_reasoning_effort="{req.effort}"']
        # Obrazy: ścieżki kopii w katalogu pracy, dołączone do polecenia. Sprawdzone lokalnie (codex 0.177.3): tylko postać
        # `--image=<plik>`; `--image <plik> <polecenie>` bierze polecenie za kolejny obraz. Po `resume` flaga należy do
        # podpolecenia resume („obrazy do polecenia po wznowieniu”), więc idzie za numerem sesji.
        obrazy = [f"--image={p}" for p in req.obrazy]
        if req.native_session:
            a += ["resume", req.native_session]
        return a + obrazy + ["-"]  # „-”: polecenie ze stdin (run_stdin), także po `resume`

    def run_stdin(self, req: RunRequest) -> str:
        return req.prompt

    def parse_line(self, line: str) -> list[Event]:
        j = self.json_line(line)
        if j is None:
            return [Event("raw", text=line[:500])]
        t = j.get("type")
        if t == "thread.started":
            sid = j.get("thread_id")
            return [Event("session", data={"session_id": sid}, session_id=sid)]
        if t in ("item.started", "item.completed"):
            item = j.get("item", {})
            it = item.get("type")
            if it == "agent_message" and t == "item.completed":
                return [Event("text", text=item.get("text", ""))]
            if it == "mcp_tool_call":
                tool = str(item.get("tool", ""))
                if t == "item.started":
                    return [Event("tool_call", tool=tool, data={"builtin": False})]
                return [Event("tool_result", tool=tool, data={"is_error": item.get("status") == "failed"})]
            if it in ("command_execution", "file_change", "web_search") and t == "item.started":
                # wbudowane narzędzie nie powinno się pojawić: sygnał dla testów i alarmu
                co = item.get("command") or item.get("query") or item.get("changes")
                return [Event("tool_call", tool=it, data={"builtin": True, "co": co})]
            return [Event("raw", data={"type": t, "item": it})]
        if t == "turn.completed":
            u = j.get("usage") or {}
            return [
                Event(
                    "usage",
                    data={
                        "input_tokens": u.get("input_tokens"),
                        "output_tokens": u.get("output_tokens"),
                        "cache_read_tokens": u.get("cached_input_tokens"),
                    },
                ),
                Event("done", data={"ok": True}),
            ]
        if t in ("turn.failed", "error"):
            msg = str((j.get("error") or {}).get("message") or j.get("message") or "")
            cat = classify(msg)
            out = []
            if cat == "auth":
                out.append(Event("auth_expired", text=msg))
            out.append(error_event(cat, msg))
            if t == "turn.failed":
                out.append(Event("done", data={"ok": False}))
            return out
        return [Event("raw", data={"type": t})]
