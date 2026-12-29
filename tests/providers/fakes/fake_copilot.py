"""Udawany program `copilot`: tylko do testów. Logowanie w terminalu i tryb serwera (`--headless --stdio`), z którym
rozmawia prawdziwa oficjalna biblioteka, więc test sprawdza także nasz most. Kształt żądań i zdarzeń jak w bibliotece 2.0.16.

Każde żądanie dopisuje do $COPILOT_HOME/zadania.jsonl. Zachowanie:
  zalogowany       = jest $COPILOT_HOME/config.json; `copilot login` kończy się, gdy pojawi się tam plik „zatwierdzone”
  $COPILOT_HOME/tryb.json {"firma": bool, "modele": [...], "limit": {...}}  odpowiedzi konta inne niż zwykłe
  LIMIT, FIRMA, BEZ_LICENCJI, TRESC, BEZ_MODELU, WYLOGOWANY, OBCE, SLEEP, NARZEDZIE:<nazwa> w poleceniu  sterują jedną turą
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path

DOM = Path(os.environ["COPILOT_HOME"])
args = sys.argv[1:]
MODELE = [
    {"id": "auto", "name": "Auto", "efforts": None},
    {
        "id": "claude-sonnet-5.6",
        "name": "Claude Sonnet 5.6",
        "efforts": ["low", "medium", "high"],
        "domyslny": "medium",
    },
    {"id": "gpt-6-mini", "name": "GPT-6 mini", "efforts": None},
    {"id": "gpt-6", "name": "GPT-6", "efforts": ["low", "high"], "domyslny": "high", "stan": "disabled"},
]


def zalogowany():
    return (DOM / "config.json").exists()


if args[:1] == ["login"]:
    if "--device-code" in args:
        print("To authenticate, visit https://github.com/login/device and enter code 1234-5678", flush=True)
    else:
        print("Opening your browser to authenticate...", flush=True)
        print("If it doesn't open automatically, visit: https://github.com/login/oauth/authorize?state=abc", flush=True)
    print("Waiting for authorization...", flush=True)
    # Prawdziwy program pyta, czy zapisać logowanie jawnie, gdy nie ma pęku kluczy, a ustawienie na to nie pozwala.
    ust = json.loads((DOM / "settings.json").read_text()) if (DOM / "settings.json").exists() else {}
    if os.environ.get("COPILOT_DISABLE_KEYTAR") == "1" and ust.get("storeTokenPlaintext") is not True:
        print("System keychain unavailable. Store token in plain text config file? (y/N)", flush=True)
        time.sleep(60)
        sys.exit(1)
    for _ in range(300):
        if (DOM / "zatwierdzone").exists():
            (DOM / "config.json").write_text('{"token":"SEKRET-NIE-DO-LOGOW"}')
            print("Signed in successfully as Octocat.", flush=True)
            sys.exit(0)
        time.sleep(0.1)
    sys.exit(1)

if "--headless" not in args or "--stdio" not in args:
    sys.exit(2)

TRYB = json.loads((DOM / "tryb.json").read_text()) if (DOM / "tryb.json").exists() else {}
wejscie, wyjscie = sys.stdin.buffer, sys.stdout.buffer


def wyslij(o):
    b = json.dumps({"jsonrpc": "2.0", **o}).encode()
    wyjscie.write(b"Content-Length: %d\r\n\r\n" % len(b) + b)
    wyjscie.flush()


def odbierz():
    dlugosc = 0
    while linia := wejscie.readline():
        if not linia.strip():
            return json.loads(wejscie.read(dlugosc))
        if linia.lower().startswith(b"content-length:"):
            dlugosc = int(linia.split(b":")[1])
    sys.exit(0)


def zdarzenie(sesja, typ, **dane):
    z = {"id": str(uuid.uuid4()), "timestamp": "2026-12-22T10:00:00Z", "parentId": None, "type": typ, "data": dane}
    wyslij({"method": "session.event", "params": {"sessionId": sesja, "event": z}})


def koniec(sesja):
    zdarzenie(sesja, "session.idle", aborted=False)


def blad(sesja, rodzaj, opis, **reszta):
    zdarzenie(sesja, "session.error", errorType=rodzaj, message=opis, **reszta)
    koniec(sesja)


CZEKA = {}  # requestId -> (sesja, nazwa narzędzia, prośba)


def popros(sesja, nazwa, prosba):
    rid = str(uuid.uuid4())
    CZEKA[rid] = (sesja, nazwa, prosba)
    zdarzenie(sesja, "permission.requested", requestId=rid, permissionRequest=prosba)


def tura(sesja, polecenie):
    zdarzenie(sesja, "user.message", content=polecenie)
    if "WYLOGOWANY" in polecenie:
        return blad(sesja, "authentication", "Your session has expired.", statusCode=401, remediation="sign_in")
    if "LIMIT" in polecenie:
        return blad(
            sesja, "quota", "You have no premium requests left this month.", errorCode="quota_exceeded", statusCode=402
        )
    if "FIRMA" in polecenie:
        return blad(sesja, "query", "Access denied by policy settings of your organization.", statusCode=403)
    if "BEZ_LICENCJI" in polecenie:
        return blad(sesja, "query", "You are not licensed to use Copilot.", statusCode=403)
    if "TRESC" in polecenie:
        opis = "The response was filtered due to the prompt triggering our content management policy."
        return blad(sesja, "query", opis, errorCode="content_filter", statusCode=400)
    if "BEZ_MODELU" in polecenie:
        return blad(
            sesja, "query", "The requested model is not supported.", errorCode="model_not_supported", statusCode=400
        )
    if "SLEEP" in polecenie:
        time.sleep(60)
    if "OBCE" in polecenie:
        prosba = {
            "kind": "shell",
            "toolCallId": "t1",
            "fullCommandText": "rm -rf ~",
            "intention": "x",
            "commands": [],
            "possiblePaths": [],
            "possibleUrls": [],
            "hasWriteFileRedirection": False,
            "canOfferSessionApproval": False,
        }
        return popros(sesja, "bash", prosba)
    if "NARZEDZIE:" in polecenie:
        nazwa = polecenie.split("NARZEDZIE:")[1].split()[0]
        serwer, _, gola = nazwa.partition("-")
        prosba = {
            "kind": "mcp",
            "toolCallId": "t1",
            "serverName": serwer,
            "toolName": gola,
            "toolTitle": gola,
            "readOnly": False,
        }
        return popros(sesja, nazwa, prosba)
    zdarzenie(sesja, "assistant.message", messageId="m0", content="Sprawdzam.")
    odpowiedz(sesja, "Gotowe.")


def odpowiedz(sesja, tekst):
    zdarzenie(sesja, "assistant.message", messageId="m1", content=tekst)
    zdarzenie(sesja, "assistant.usage", model="claude-sonnet-5.6", inputTokens=10, outputTokens=5, cacheReadTokens=3)
    koniec(sesja)


def po_zgodzie(p):
    sesja, nazwa, prosba = CZEKA.pop(p["requestId"])
    zgoda = p["result"]["kind"]
    if zgoda.startswith("approve"):
        serwer = prosba.get("serverName")
        zdarzenie(
            sesja,
            "tool.execution_start",
            toolCallId="t1",
            toolName=nazwa,
            mcpServerName=serwer,
            mcpToolName=prosba.get("toolName"),
        )
        zdarzenie(sesja, "tool.execution_complete", toolCallId="t1", success=True)
    odpowiedz(sesja, f"zgoda={zgoda}")


def model_json(m):
    o = {
        "id": m["id"],
        "name": m["name"],
        "capabilities": {
            "supports": {"vision": True, "reasoningEffort": bool(m["efforts"])},
            "limits": {"max_context_window_tokens": 200000},
        },
    }
    if m["efforts"]:
        o |= {"supportedReasoningEfforts": m["efforts"], "defaultReasoningEffort": m["domyslny"]}
    if m["id"] != "auto":
        o["policy"] = {"state": m.get("stan", "enabled"), "terms": ""}
    return o


def odpowiedz_na(metoda, p):
    if metoda in ("connect", "ping"):
        return {
            "ok": True,
            "message": "pong",
            "timestamp": "2026-12-22T10:00:00Z",
            "protocolVersion": 4,
            "version": "1.0.129",
        }
    if metoda == "auth.getStatus":
        if not zalogowany():
            return {"isAuthenticated": False, "statusMessage": "Not authenticated"}
        return {"isAuthenticated": True, "authType": "user", "host": "https://github.com", "login": "octocat"}
    if metoda == "models.list":
        if TRYB.get("firma"):
            raise PermissionError("Access denied by policy settings of your organization.")
        return {"models": [model_json(m) for m in TRYB.get("modele", MODELE)]}
    if metoda == "account.getQuota":
        pula = {
            "entitlementRequests": 300,
            "usedRequests": 75,
            "remainingPercentage": 75.0,
            "overage": 0,
            "isUnlimitedEntitlement": False,
            "overageAllowedWithExhaustedQuota": False,
            "usageAllowedWithExhaustedQuota": False,
            "resetDate": "2027-01-01T00:00:00Z",
        }
        bez = {**pula, "isUnlimitedEntitlement": True, "remainingPercentage": 100.0}
        return {"quotaSnapshots": {"chat": bez, "premium_interactions": {**pula, **TRYB.get("limit", {})}}}
    if metoda in ("session.create", "session.resume"):
        return {"sessionId": p.get("sessionId") or str(uuid.uuid4()), "workspacePath": None}
    if metoda == "session.send":
        return {"messageId": str(uuid.uuid4())}
    return {"success": True}


while True:
    z = odbierz()
    if "method" not in z:
        continue
    metoda, p = z["method"], z.get("params") or {}
    p = p[0] if isinstance(p, list) and p else p
    with open(DOM / "zadania.jsonl", "a") as f:
        f.write(json.dumps({"metoda": metoda, "p": p}) + "\n")
    if "id" not in z:
        continue
    try:
        wyslij({"id": z["id"], "result": odpowiedz_na(metoda, p)})
    except PermissionError as e:
        wyslij({"id": z["id"], "error": {"code": -32603, "message": str(e), "data": {"statusCode": 403}}})
    if metoda == "session.send":
        tura(p["sessionId"], p.get("prompt") or "")
    elif metoda == "session.permissions.handlePendingPermissionRequest":
        po_zgodzie(p)
