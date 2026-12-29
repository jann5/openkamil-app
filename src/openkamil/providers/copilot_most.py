"""Most do GitHub Copilot: osobny, mały proces z oficjalną biblioteką `copilot` (MIT), która sama uruchamia program
`copilot` i rozmawia z nim. Kamil dostaje na stdout po jednej linii JSON (słownik niżej), a `CopilotAdapter.parse_line`
zamienia je na wspólne zdarzenia.

Osobny proces, bo biblioteka jest asynchroniczna i duża, a „Zatrzymaj”, limit czasu i osobne środowisko konta działają u nas
na procesach. Moduł nie importuje niczego z Kamila: uruchamia go adapter jako plik (`python -I`), a w aplikacji na
komputer sam program Kamila (`copilot-most`).

Tryb `empty` biblioteki to pusty start: bez instrukcji, wtyczek, umiejętności, haków i pamięci z komputera człowieka, bez
wbudowanych serwerów MCP i bez telemetrii. Do tego dochodzi lista narzędzi: tylko serwer „kamil” i tylko nazwy z listy.

Linie: {"typ": "status" | "modele" | "okna" | "sesja" | "tekst" | "narzedzie" | "wynik" | "zuzycie" | "blad" | "koniec"}.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys

from copilot import CopilotClient, RuntimeConnection
from copilot.rpc import AccountGetQuotaRequest, PermissionDecisionApproveOnce, PermissionDecisionReject
from copilot.session_events import (
    AssistantMessageData,
    AssistantUsageData,
    SessionErrorData,
    SessionIdleData,
    SessionWarningData,
    ToolExecutionCompleteData,
    ToolExecutionStartData,
    UserMessageData,
)

SERWER = "kamil"
CO_ILE_PING_S = 20.0  # program, który padł w trakcie pracy, nie kończy tury sam: sprawdzamy, czy żyje
# Bez tego program zapisuje dłuższy wynik (już od ok. 30 kB) do pliku w /tmp, a zamknięty model go nie przeczyta.
MAKS_WYNIK = 1_000_000
CZAS_NARZEDZIA_MS = 660_000  # tyle co u pozostałych: polecenie na Macu i czekanie trwają do 10 min
_BRAK_LOGOWANIA = "To konto Copilot nie jest zalogowane."


def _pisz(typ: str, **dane) -> None:
    sys.stdout.write(json.dumps({"typ": typ, **dane}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _blad(e: BaseException) -> None:
    dane = getattr(e, "data", None)
    dane = dane if isinstance(dane, dict) else {}
    _pisz(
        "blad",
        rodzaj=dane.get("errorType"),
        kod=dane.get("errorCode"),
        status=dane.get("statusCode"),
        naprawa=dane.get("remediation"),
        opis=str(e)[:800] or type(e).__name__,
    )


def _klient(program: str, katalog: str | None = None) -> CopilotClient:
    # Środowisko tego procesu zbudował Kamil od zera (AccountStore.env_for), więc program je dziedziczy.
    return CopilotClient(
        mode="empty",
        runtime=RuntimeConnection.for_spawned_stdio(
            path=program, working_directory=katalog, base_directory=os.environ["COPILOT_HOME"]
        ),
    )


async def status(klient: CopilotClient) -> int:
    s = await klient.get_auth_status()
    _pisz("status", zalogowany=bool(s.is_authenticated), kto=s.login, sposob=s.auth_type, opis=s.status_message)
    return 0


async def modele(klient: CopilotClient) -> int:
    lista = []
    for m in await klient.list_models():
        stan = m.policy.state.value if m.policy else None
        lista.append(
            {
                "id": m.id,
                "nazwa": m.name,
                "stan": stan,
                "wysilki": list(m.supported_reasoning_efforts or []),
                "domyslny": m.default_reasoning_effort,
            }
        )
    _pisz("modele", modele=lista)
    return 0


async def limit(klient: CopilotClient) -> int:
    w = await klient.rpc.account.get_quota(AccountGetQuotaRequest())
    _pisz(
        "okna",
        okna={
            k: {
                "bez_limitu": s.is_unlimited_entitlement,
                "zostalo": s.remaining_percentage,
                "ponad": s.overage_allowed_with_exhausted_quota or s.usage_allowed_with_exhausted_quota,
                "reset": s.reset_date,
            }
            for k, s in w.quota_snapshots.items()
        },
    )
    return 0


class _Tura:
    """Jedno polecenie: zdarzenia programu na linie dla Kamila i koniec tury."""

    def __init__(self, narzedzia: list[str]):
        self.narzedzia = set(narzedzia)
        self.koniec: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.wyslane = False  # zdarzenia wznowionej rozmowy sprzed polecenia nie są odpowiedzią
        self.ruszyla = False
        self._nazwy: dict[str, str] = {}

    def _nasze(self, serwer: str | None, nazwa: str | None) -> str | None:
        n = (nazwa or "").removeprefix(f"{SERWER}-")
        return n if serwer == SERWER and n in self.narzedzia else None

    def zgoda(self, prosba, _wywolanie):
        """Program pyta o każde narzędzie. Tak dostają tylko narzędzia Kamila z listy: one same pytają człowieka o zgodę."""
        serwer, nazwa = getattr(prosba, "server_name", None), getattr(prosba, "tool_name", None)
        if getattr(prosba, "managed_approval_required", None):
            _pisz("blad", rodzaj="policy", opis="The organization requires a manual approval of every tool call.")
            return PermissionDecisionReject(feedback="The organization requires a manual approval.")
        if prosba.kind == "mcp" and self._nasze(serwer, nazwa):
            return PermissionDecisionApproveOnce()
        _pisz("narzedzie", nazwa=str(nazwa or prosba.kind), obce=True)
        return PermissionDecisionReject(feedback="This tool is not available. Use only the tools of the kamil server.")

    def zdarzenie(self, z) -> None:
        if z.agent_id or not self.wyslane:
            return
        d = z.data
        if isinstance(d, UserMessageData):
            self.ruszyla = True
        elif isinstance(d, AssistantMessageData):
            self.ruszyla = True
            if d.content and d.content.strip():
                _pisz("tekst", tekst=d.content)
        elif isinstance(d, ToolExecutionStartData):
            self.ruszyla = True
            nasze = self._nasze(d.mcp_config_server_name or d.mcp_server_name, d.mcp_tool_name or d.tool_name)
            self._nazwy[d.tool_call_id] = nasze or d.tool_name
            _pisz("narzedzie", nazwa=nasze or d.tool_name, obce=nasze is None)
        elif isinstance(d, ToolExecutionCompleteData):
            _pisz("wynik", nazwa=self._nazwy.pop(d.tool_call_id, ""), blad=not d.success)
        elif isinstance(d, AssistantUsageData):
            _pisz(
                "zuzycie", model=d.model, wejscie=d.input_tokens, wyjscie=d.output_tokens, z_pamieci=d.cache_read_tokens
            )
        elif isinstance(d, SessionErrorData):
            _pisz(
                "blad",
                rodzaj=d.error_type,
                kod=d.error_code,
                tresc=d.dlp_block is not None,
                status=d.status_code,
                naprawa=d.remediation.value if d.remediation else None,
                opis=d.message[:800],
            )
            self._zakoncz(False)
        elif isinstance(d, SessionWarningData) and d.warning_type == "policy_blocked":
            _pisz("blad", rodzaj="policy", opis=d.message[:800])
            self._zakoncz(False)
        elif isinstance(d, SessionIdleData) and self.ruszyla:
            self._zakoncz(not d.aborted)

    def _zakoncz(self, ok: bool) -> None:
        if not self.koniec.done():
            self.koniec.set_result(ok)


async def praca(klient: CopilotClient, z: dict) -> int:
    tura = _Tura(z["narzedzia"] if z.get("mcp_url") else [])
    serwery = {}
    if z.get("mcp_url"):
        serwery[SERWER] = {
            "type": "http",
            "url": z["mcp_url"],
            "headers": {"Authorization": f"Bearer {z['mcp_token']}"} if z.get("mcp_token") else {},
            "tools": list(z["narzedzia"]),
            "timeout": CZAS_NARZEDZIA_MS,
            "defer_tools": "never",
        }
    opcje = dict(
        client_name=SERWER,
        working_directory=z["katalog"],
        permissions={"on_request": tura.zgoda},
        tools={
            "available_tools": [f"mcp:{SERWER}-{n}" for n in z["narzedzia"]] if serwery else [],
            "large_output": {"max_size_bytes": MAKS_WYNIK},
        },
        events={"streaming": False, "on_event": tura.zdarzenie},
        mcp={"servers": serwery},
        enable_config_discovery=False,
    )
    if z.get("model"):
        opcje["model"] = z["model"]
    if z.get("wysilek"):
        opcje["inference"] = {"reasoning_effort": z["wysilek"]}
    if z.get("system"):
        opcje["system_message"] = {"mode": "append", "content": z["system"]}
    stan = await klient.get_auth_status()
    if not stan.is_authenticated:
        _pisz("blad", rodzaj="authentication", naprawa="sign_in", opis=stan.status_message or _BRAK_LOGOWANIA)
        _pisz("koniec", ok=False)
        return 0
    if z.get("rozmowa"):
        sesja = await klient.resume_session(z["rozmowa"], **opcje)
    else:
        sesja = await klient.create_session(**opcje)
    _pisz("sesja", id=sesja.session_id)
    tura.wyslane = True
    await sesja.send(z["polecenie"])
    while not tura.koniec.done():
        await asyncio.wait({tura.koniec}, timeout=CO_ILE_PING_S)
        if tura.koniec.done():
            break
        try:
            await asyncio.wait_for(klient.ping(), CO_ILE_PING_S)
        except TimeoutError:
            continue  # zajęty program odpowie później; na zawieszony jest limit czasu zlecenia
    _pisz("koniec", ok=tura.koniec.result())
    return 0


async def _uruchom(a: argparse.Namespace) -> int:
    z = json.loads(sys.stdin.buffer.read()) if a.co == "praca" else {}
    klient = _klient(a.program, z.get("katalog"))
    try:
        await klient.start()
        if a.co == "praca":
            return await praca(klient, z)
        return await {"status": status, "modele": modele, "limit": limit}[a.co](klient)
    except Exception as e:  # noqa: BLE001  (granica procesu: Kamil dostaje błąd jako linię, nie jako ślad stosu)
        _blad(e)
        if a.co == "praca":
            _pisz("koniec", ok=False)
            return 0
        return 1
    finally:
        try:
            await asyncio.wait_for(klient.stop(), 10)
        except Exception:  # noqa: BLE001, S110  (sprzątanie: grupę procesów i tak zamyka Kamil)
            pass


def glowna(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="copilot-most")
    p.add_argument("--program", required=True)
    p.add_argument("co", choices=("status", "modele", "limit", "praca"))
    logging.disable(logging.CRITICAL)  # ślady stosu biblioteki; błąd i tak idzie jako linia „blad”
    return asyncio.run(_uruchom(p.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(glowna())
