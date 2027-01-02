"""Udawany program `grok`: tylko do testów. Kształt wyjścia jak w źródłach wersji 1.0.116.

Każde uruchomienie dopisuje argumenty i środowisko do $GROK_HOME/wywolania.jsonl. Zachowanie:
  zalogowany = jest $GROK_HOME/auth.json; `grok login` kończy się, gdy pojawi się tam plik „zatwierdzone”
  LIMIT, BEZ_MODELU, WYLOGOWANY, UCIETE, ODMOWA, OBCE, SLEEP, NARZEDZIE:<nazwa> w poleceniu  sterują jedną turą
"""

import json
import os
import sys
import time
from fnmatch import fnmatch
from pathlib import Path

DOM = Path(os.environ["GROK_HOME"])
args = sys.argv[1:]
MODELE = {
    "grok-5": {
        "name": "Grok 5",
        "supports_reasoning_effort": True,
        "reasoning_effort": "medium",
        "reasoning_efforts": ["low", "medium", {"id": "h", "value": "high", "label": "High", "default": True}],
    },
    "grok-code-2": {"name": "Grok Code 2", "supports_reasoning_effort": False},
    "grok-stary": {"name": "Grok (stary)", "hidden": True},
}
with open(DOM / "wywolania.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "env": dict(os.environ)}) + "\n")


def zalogowany():
    return (DOM / "auth.json").exists()


def wypisz(typ, **dane):
    print(json.dumps({"type": typ, **dane}), flush=True)


def blad(opis):
    wypisz("error", message=opis)
    sys.exit(1)


if args[:1] == ["login"]:
    print("Signing in with Grok...", flush=True)
    if "--device-code" in args:
        print("Open this URL to sign in:\n  https://accounts.x.ai/device?user_code=ABCD-1234", flush=True)
    else:
        print("Open this URL to sign in:\n  https://accounts.x.ai/oauth2/authorize?client_id=x", flush=True)
        print("Paste the URL here if it doesn't connect:", flush=True)
    for _ in range(300):
        if (DOM / "zatwierdzone").exists():
            (DOM / "zatwierdzone").unlink()
            (DOM / "auth.json").write_text('{"token": "SEKRET-NIE-DO-LOGOW"}')
            print("✓ Signed in as ania@example.test", flush=True)
            sys.exit(0)
        time.sleep(0.1)
    sys.exit(1)
if args[:1] == ["logout"]:
    (DOM / "auth.json").unlink(missing_ok=True)
    sys.exit(0)
if args[:1] == ["models"]:
    print("You are logged in with grok.com." if zalogowany() else "You are not authenticated.")
    print("\nDefault model: grok-5\n\nAvailable models:\n  * grok-5 (default)")
    print("\n".join(f"  - {m}" for m in list(MODELE)[1:]))
    (DOM / "models_cache.json").write_text(json.dumps({"models": {k: {"info": v} for k, v in MODELE.items()}}))
    sys.exit(0)

polecenie = Path(args[args.index("--prompt-file") + 1]).read_text("utf-8")
if not zalogowany():
    blad("Not signed in. To authenticate without a browser, run:\n  grok login --device-code")
if "BEZ_MODELU" in polecenie:
    blad("Couldn't set model 'grok-9': unknown model. Run 'grok models' to see available models.")
if "WYLOGOWANY" in polecenie:
    blad("Not signed in. To authenticate without a browser, run:\n  grok login --device-code")
wypisz("available_commands", commands=[])
wypisz("thought", data="Zastanawiam się")
if "LIMIT" in polecenie:
    blad("Rate limited: subscription:free-usage-exhausted: You have used all your free usage.")
if "SLEEP" in polecenie:
    time.sleep(60)
for kawalek in ("Spra", "wdz", "am."):
    wypisz("text", data=kawalek)


def narzedzie(nr, nazwa, wejscie, stan="completed"):
    wspolne = {"toolCallId": nr, "title": nazwa, "toolName": nazwa, "rawInput": wejscie}
    wypisz("tool_call", kind="other", status="pending", **wspolne)
    wypisz("tool_call", kind="other", status="in_progress", **wspolne)  # to samo wywołanie zgłoszone drugi raz
    wypisz("tool_call_update", toolCallId=nr, status="in_progress")
    wypisz("tool_call_update", toolCallId=nr, status=stan, rawOutput="wynik")


if "NARZEDZIE:" in polecenie:
    narzedzie("n0", "search_tool", {"query": "x"})
    cel = polecenie.split("NARZEDZIE:", 1)[1].split()[0]
    dozwolone = [args[i + 1] for i, a in enumerate(args) if a == "--allow"]
    stan = "completed" if any(fnmatch(f"MCPTool({cel})", x) for x in dozwolone) else "failed"
    narzedzie("n1", "use_tool", {"tool_name": cel, "tool_input": {}}, stan)
if "OBCE" in polecenie:
    narzedzie("n2", "run_terminal_command", {"command": "ls"}, "failed")
for kawalek in ("Got", "owe."):
    wypisz("text", data=kawalek)
wypisz("usage", usage={"input_tokens": 100, "output_tokens": 7, "cache_read_input_tokens": 40})
powod = "max_tokens" if "UCIETE" in polecenie else "refusal" if "ODMOWA" in polecenie else "end_turn"
wypisz("end", stopReason=powod, sessionId=args[-1], requestId="r1")
