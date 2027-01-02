"""Cursor: od 30.11.2026 jeden program z Grok Build (`grok` 2.x), logowanie kontem Cursora. Zamknięcie sprawdzone na
prawdziwym programie 2.0.30 z podstawionym modelem; na prawdziwym koncie jeszcze nie sprawdzone.

Dlaczego nie `cursor-agent`: nie ma listy dozwolonych narzędzi, a logowanie trzyma wspólnie dla całego komputera, więc nie
dałoby się go zamknąć ani rozdzielić kont. W wersji 2.x model też dostaje tylko pośredników do serwera Kamila, inaczej
nazwanych: `GetMcpTools` pokazuje pola, `CallMcpTool` woła."""

from __future__ import annotations

import json
from pathlib import Path

from .accounts import Account
from .base import Status
from .grok import SERWER, GrokAdapter


class CursorAdapter(GrokAdapter):
    name = "cursor"
    # Pierwsza pozycja to konto Cursora, druga konto xAI. Sprawdzone na 2.0.30.
    menu_logowania = "Choose a sign-in method: Sign in with Grok Build"
    naglowek_spisu = (
        f"Twoje narzędzia (wołasz je przez `CallMcpTool`: w `server` podaj `{SERWER}`, w `toolName` nazwę z listy, pola w "
        "`arguments`). To skrót: pełny opis i pola pokaże `GetMcpTools`, przeczytaj je przed pierwszym użyciem narzędzia."
    )
    posrednicy = ("GetMcpTools", "CallMcpTool")
    limit_wyniku = 30_000  # powyżej ok. 40 000 bajtów program zapisuje wynik do pliku, którego model nie przeczyta
    zawsze_odciete = ("ListMcpResources", "FetchMcpResource")  # Kamil nie ma zasobów MCP

    def extra_env(self, acct: Account) -> dict[str, str]:  # noqa: ARG002
        # Program rozpakowuje swoją część (ok. 350 MB): raz dla wszystkich kont, obok pobranego programu.
        program = Path(self.exe[0])
        if not program.is_absolute():
            return {}
        return {"GROK_AGENT_HOST_RUNTIME_DIR": str(program.parent.parent / "cursor-srodowisko")}

    def login_args(self) -> list[str]:
        return ["login", "--device-auth"]  # wypisuje adres, otwiera go i sam czeka na koniec

    def status_args(self) -> list[str]:
        return ["whoami", "--format", "json"]

    def parse_status(self, rc: int, out: str) -> Status:  # noqa: ARG002
        try:
            j = json.loads(out[out.index("{") : out.rindex("}") + 1])
        except ValueError:
            j = None
        if not isinstance(j, dict) or not isinstance(j.get("isAuthenticated"), bool):
            return Status(False, detail="brak odpowiedzi programu", sprawdzone=False)
        kto = next((j[k] for k in ("email", "userEmail") if isinstance(j.get(k), str)), None)
        return Status(j["isAuthenticated"], identity=kto, method="Cursor" if j["isAuthenticated"] else None)
