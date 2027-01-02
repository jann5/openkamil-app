"""Udawane CLI czterech dostawców: tylko do testów. Pierwszy argument to rodzaj (claude, codex, grok, agy).

Polecenia sterujące są w treści prompta:
  DUMPENV:<plik>   zapisuje środowisko i argumenty procesu do pliku
  SIEC:<adresy>    otwiera adresy (po spacji) przez pośrednika ze środowiska i oddaje treść
  READ:<plik>      próbuje odczytać plik i zgłasza wynik w odpowiedzi
  SLEEP            śpi 60 s (test zatrzymania)
  BUILTIN          zgłasza użycie wbudowanego narzędzia
  AUTH             zwraca błąd logowania w formacie danego dostawcy
  ZAPOWIEDZ        (codex) zapowiedź, otwarcie strony, potem właściwa odpowiedź
  NIE_OTWORZE      odmawia otwarcia strony; po ponagleniu Kamila („Twoja poprzednia odpowiedź”) odpowiada normalnie
  DLUGIE           (claude) pisze etap i pracuje dalej (śpi), aż wykonawca przerwie go po limicie czasu; po wznowieniu
                   sesji (--resume) kończy wynikiem. DLUGIE_ZAWSZE: także po wznowieniu nie kończy
  PRZERWIJ         (claude) zatrzymuje się w połowie („Czy mam kontynuować?”); po wznowieniu sesji kończy wynikiem
  NIE_ZNALAZLEM    (claude) szuka narzędziem i odpisuje „Nie znalazłem…”; po wznowieniu sesji kończy wynikiem.
                   NIE_ZNALAZLEM_Z_GLOWY: to samo, ale bez użycia narzędzia
  STAJE_<POWOD>    (claude, codex) zapowiada pracę, używa narzędzia i staje tak, jak robi to prawdziwy program: LIMIT,
                   PLATNOSC, PRZECIAZENIE, LOGOWANIE, TRESC, AWARIA (proces ginie), CZAS (nie kończy). Z „@claude” albo
                   „@codex” staje tylko ten program. Gdy Kamil wraca z notą o przerwaniu, kończy wynikiem.
                   LIMIT bierze godzinę odnowienia z pliku „odnowa” w katalogu nad katalogiem roboczym
Wznowienie sesji przez Kamila (--resume z jego notą albo odpowiedziami z karty) dopisuje sesję, katalog i prompt do wznowienia.jsonl w katalogu nad katalogiem roboczym.
Poza tym odpowiada krótko, a otrzymany prompt zapisuje do prompt_<rodzaj>.txt w katalogu roboczym.
"""

import json
import os
import queue
import sys
import threading
import time

kind = sys.argv[1]
args = sys.argv[2:]
PLIKI = {}  # zasady i ustawienia zlecenia, które prawdziwy program wczytuje z plików podanych w argumentach
for _opcja, _wartosc in zip(args, args[1:], strict=False):
    if _opcja == "--profile":
        _dom = os.environ.get("CODEX_HOME") or os.path.join(os.environ["HOME"], ".codex")
        _wartosc = os.path.join(_dom, f"{_wartosc}.config.toml")
    if _opcja in ("--settings", "--append-system-prompt-file", "--profile"):
        with open(_wartosc, encoding="utf-8") as _f:
            PLIKI[_opcja] = _f.read()


def cred_path():
    if kind == "claude":  # bez zmiennej: domyślna konfiguracja człowieka (~/.claude), jak prawdziwe CLI
        return os.path.join(
            os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.environ["HOME"], ".claude"), ".credentials.json"
        )
    if kind == "codex":
        return os.path.join(os.environ.get("CODEX_HOME") or os.path.join(os.environ["HOME"], ".codex"), "auth.json")
    if kind == "grok":
        return os.path.join(os.environ["GROK_HOME"], "auth.json")
    return os.path.join(os.environ["HOME"], ".gemini", "keyring.json")


def logged_in():
    return os.path.exists(cred_path())


def out(o):
    print(json.dumps(o), flush=True)


def kody_z_terminala():
    """Kody wpisywane w terminalu, po jednym na linię; koniec wejścia to pusty kod. Czyta osobny wątek, bo `select` na
    Windowsie działa tylko na gniazdach. `os.read`, a nie `sys.stdin`: wątek czekający na `sys.stdin` psuje wyjście."""
    kolejka = queue.Queue()

    def czytaj():
        reszta = b""
        while True:
            try:
                kawalek = os.read(0, 4096)
            except OSError:
                kawalek = b""
            if not kawalek:
                return kolejka.put(reszta.decode("utf-8", "replace").strip())
            *linie, reszta = (reszta + kawalek).replace(b"\r", b"\n").split(b"\n")
            for linia in linie:
                if linia.strip():
                    kolejka.put(linia.decode("utf-8", "replace").strip())

    threading.Thread(target=czytaj, daemon=True).start()
    return kolejka


# ---- logowanie, status, wylogowanie ---------------------------------------------------------
is_login = (
    (kind == "claude" and args[:2] == ["auth", "login"])
    or (kind == "codex" and args[:1] == ["login"] and "--device-auth" in args)
    or (kind == "grok" and args[:1] == ["login"])
    or (kind == "agy" and args[:2] == ["login", "--no-browser"])
    # logowanie z przeglądarką na komputerze lokalnym: CLI kończy samo po powrocie na adres lokalny (marker „zatwierdzone”)
    or (kind == "codex" and args == ["login"])
    or (kind == "agy" and args == ["login"])
)
if is_login and kind == "codex" and os.path.exists(os.path.join(os.environ["CODEX_HOME"], "tryb_urzadzenia")):
    # jak prawdziwe `codex login --device-auth`: adres i jednorazowy kod, kończy się samo po zatwierdzeniu na stronie
    print(
        "Follow these steps:\n1. Open this link\n   https://auth.example.test/codex/device\n\n"
        "2. Enter this one-time code (expires in 15 minutes)\n   UP5P-ZPTY3\n",
        flush=True,
    )
    for _ in range(300):
        if os.path.exists(os.path.join(os.environ["CODEX_HOME"], "zatwierdzone")):
            with open(cred_path(), "w") as f:
                f.write('{"token":"SEKRET-NIE-DO-LOGOW"}')
            print("Successfully logged in", flush=True)
            sys.exit(0)
        time.sleep(0.1)
    sys.exit(1)
if is_login and args == ["login"] and (kind == "codex" or (kind == "agy" and os.environ.get("DISPLAY"))):
    # jak prawdziwe `codex login`: lokalny serwer wywołania zwrotnego (u prawdziwego port 1455), adres z redirect_uri i state.
    # Prawdziwe `agy login` robi to samo (http://localhost:<port>/auth/callback), ale tylko gdy widzi ekran (DISPLAY).
    # Dobry adres zwrotny (code=GOOD, właściwy state) kończy logowanie, zły state daje 400 „State mismatch” i dalsze czekanie.
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs, quote, urlsplit

    stan = {"state": "ST" + str(os.getpid()), "done": False}

    class Zwrotka(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlsplit(self.path)
            q = parse_qs(u.query)
            if u.path == "/success" and stan.get("wymieniony"):
                # Jak prawdziwy `codex login`: po wymianie kodu przekierowuje na własne /success i kończy się dopiero,
                # gdy przeglądarka tę stronę wczyta.
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Signed in")
                stan["done"] = True
                return
            if u.path != "/auth/callback":
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state") != [stan["state"]]:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"State mismatch")
                return
            if q.get("code") != ["GOOD"]:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing authorization code")
                return
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_address[1]}/success?id=1")
            self.end_headers()
            stan["wymieniony"] = True

    serwer = HTTPServer(("127.0.0.1", 0), Zwrotka)
    port = serwer.server_address[1]
    host = "127.0.0.1" if kind == "codex" else "localhost"
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    print(f"Starting local login server on http://localhost:{port}.", flush=True)
    print(
        "If your browser did not open, navigate to this URL to authenticate:\n\n"
        "https://auth.example.test/oauth/authorize?response_type=code"
        f"&redirect_uri={quote(f'http://{host}:{port}/auth/callback', safe='')}"
        f"&state={stan['state']}\n",
        flush=True,
    )
    marker = os.path.join(os.environ["CODEX_HOME"] if kind == "codex" else os.path.dirname(cred_path()), "zatwierdzone")
    for _ in range(600):
        if stan["done"] or os.path.exists(marker):
            os.makedirs(os.path.dirname(cred_path()), exist_ok=True)
            with open(cred_path(), "w") as f:
                f.write('{"token":"SEKRET-NIE-DO-LOGOW"}')
            print("Successfully logged in", flush=True)
            sys.exit(0)
        time.sleep(0.1)
    sys.exit(1)
if is_login:
    print("Otwórz adres i zaloguj się: https://auth.example.test/authorize?state=abc123&challenge=xyz", flush=True)
    marker = os.path.join(os.path.dirname(cred_path()), "zatwierdzone")
    kody = kody_z_terminala()
    code = None
    for _ in range(600):
        if os.path.exists(marker):
            os.makedirs(os.path.dirname(cred_path()), exist_ok=True)
            with open(cred_path(), "w") as f:
                f.write('{"token":"SEKRET-NIE-DO-LOGOW"}')
            print("Login successful", flush=True)
            sys.exit(0)
        try:
            code = kody.get(timeout=0.1)
            break
        except queue.Empty:
            pass
    if code is None:
        sys.exit(1)
    # Jak prawdziwy `claude auth login`: po niepełnym kodzie nie kończy się, czeka na kolejny. NIEPELNY i WYGASLY to
    # słowa wersji 2.1.355, PONOW wcześniejszych.
    niepelne = {
        "PONOW": "Invalid code. Please make sure the full code was copied.",
        "NIEPELNY": "That doesn't look like the full code. Copy all of it, including the # in the middle.",
    }
    while code in niepelne:
        print(niepelne[code], flush=True)
        code = kody.get()
    if code == "WYGASLY":
        print(
            "Finishing sign-in…\nCouldn't log in: That code wasn't accepted. It may be incomplete, expired,", flush=True
        )
        time.sleep(0.4)  # program kończy się chwilę po komunikacie
        sys.exit(1)
    if code == "GOOD-CODE":
        os.makedirs(os.path.dirname(cred_path()), exist_ok=True)
        with open(cred_path(), "w") as f:  # tworzy plik wg umask procesu (077 => 0600)
            f.write('{"token":"SEKRET-NIE-DO-LOGOW"}')
        print("Login successful", flush=True)
        sys.exit(0)
    print("Invalid code", flush=True)
    sys.exit(1)

if kind == "claude" and args[:2] == ["auth", "status"]:
    out(
        {
            "loggedIn": logged_in(),
            "authMethod": "claude.ai" if logged_in() else "none",
            "configDirectory": os.path.dirname(cred_path()),
            "email": "osoba@example.test" if logged_in() else None,
            "loginExpiresAt": "2026-12-31" if logged_in() else None,
        }
    )
    sys.exit(0 if logged_in() else 1)
if (kind == "codex" and args[:2] == ["login", "status"]) or (kind == "agy" and args[:2] == ["login", "--status"]):
    sys.exit(0 if logged_in() else 1)
if kind == "grok" and args[:1] == ["models"]:  # jak prawdziwy grok: kod 0 także bez logowania
    print("Available models: default" if logged_in() else "You are not authenticated.")
    sys.exit(0)
if (
    (kind == "claude" and args[:2] == ["auth", "logout"])
    or (kind == "codex" and args[:1] == ["logout"])
    or (kind == "grok" and args[:1] == ["logout"])
    or (kind == "agy" and args[:1] == ["logout"])
):
    if logged_in():
        os.remove(cred_path())
    sys.exit(0)

# ---- katalog modeli (Codex: `debug models`, Claude: pomoc z `--model` i `--effort`) ----------------
if kind == "codex" and args[:2] == ["debug", "models"]:
    poziom = lambda e: {"effort": e, "description": f"opis {e}"}  # noqa: E731
    out(
        {
            "models": [
                {
                    "slug": "ukryty",
                    "display_name": "Ukryty",
                    "visibility": "hide",
                    "priority": 0,
                    "supported_reasoning_levels": [poziom("low")],
                },
                {
                    "slug": "gpt-b",
                    "display_name": "GPT-B",
                    "visibility": "list",
                    "priority": 2,
                    "default_reasoning_level": "medium",
                    "supported_reasoning_levels": [poziom("low"), poziom("medium")],
                },
                {
                    "slug": "gpt-a",
                    "display_name": "GPT-A",
                    "visibility": "list",
                    "priority": 1,
                    "description": "szybki",
                    "default_reasoning_level": "low",
                    "supported_reasoning_levels": [
                        poziom(e) for e in ("low", "medium", "high", "xhigh", "max", "ultra")
                    ],
                },
            ]
        }
    )
    sys.exit(0)

if kind == "claude" and args == ["--help"]:
    print(
        "Options:\n  --effort <level>     Effort level for the current session\n                       (low, medium, high, xhigh, max)"
    )
    print(
        "  --model <model>      Model for the current session. Provide\n                       an alias (e.g. 'fable', 'opus', or 'sonnet') or a full name."
    )
    print("  -n, --name <name>    Set a display name")
    sys.exit(0)

# Prawdziwy program podaje na początku sesji model, który uruchomił. Skrót oznacza to, co zna jego wersja (2.1.296).
SKROTY = {
    "fable": "claude-fable-5-1",
    "opus": "claude-opus-5-5",
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
}
MODEL = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("--model", "-m")), "opus")
MODEL = SKROTY.get(MODEL, MODEL)

# Argumenty ostatniego zlecenia: test sprawdza, że model i wysiłek doszły do procesu CLI.
if kind in ("claude", "codex"):
    _stan = os.environ.get("CLAUDE_CONFIG_DIR" if kind == "claude" else "CODEX_HOME") or os.environ["HOME"]
    with open(os.path.join(_stan, "ostatnie_argumenty.json"), "w") as _f:
        json.dump(args, _f)

# ---- zadanie -----------------------------------------------------------------------------------
if kind == "claude" and "--input-format" in args:  # polecenie to jedna wiadomość stream-json na stdin
    wejscie = json.loads(sys.stdin.readline())
    with open(os.path.join(_stan, "ostatnie_wejscie.json"), "w") as _f:
        json.dump(wejscie, _f)
    prompt = next(b["text"] for b in wejscie["message"]["content"] if b["type"] == "text")
elif kind == "claude":
    prompt = args[-1]
elif kind == "codex":  # „-”: polecenie ze stdin, do końca wejścia
    prompt = sys.stdin.read() if args[-1] == "-" else args[-1]
    with open(os.path.join(_stan, "ostatnie_wejscie.txt"), "w", encoding="utf-8") as _f:
        _f.write(prompt)
elif kind == "grok":
    prompt = args[args.index("-p") + 1]
else:  # agy: polecenie jako jedna wiadomość stream-json na stdin
    prompt = json.loads(sys.stdin.readline())["message"]["content"]

sid = "sess-" + kind


def emit(text=None, builtin=False, auth=False, done=True):
    if kind == "claude":
        out({"type": "system", "subtype": "init", "session_id": sid, "tools": [], "model": MODEL})
        if auth:
            out(
                {
                    "type": "assistant",
                    "error": "authentication_failed",
                    "session_id": sid,
                    "message": {"content": [{"type": "text", "text": "Not logged in"}]},
                }
            )
            out({"type": "result", "is_error": True, "session_id": sid, "usage": {}})
            return
        if builtin:
            out(
                {
                    "type": "assistant",
                    "session_id": sid,
                    "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]},
                }
            )
        out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "text", "text": text}]}})
        out(
            {
                "type": "result",
                "is_error": False,
                "session_id": sid,
                "total_cost_usd": 0,
                "usage": {"input_tokens": 3, "output_tokens": 4},
            }
        )
    elif kind == "codex":
        if auth:
            print("Error: Not logged in. Run `codex login` or set CODEX_API_KEY.", file=sys.stderr, flush=True)
            sys.exit(1)
        out({"type": "thread.started", "thread_id": sid})
        if builtin:
            out({"type": "item.started", "item": {"type": "command_execution", "command": "ls"}})
        out({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
        out({"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 4}})
    elif kind == "grok":
        if auth:
            out(
                {
                    "type": "error",
                    "message": "Not signed in. To authenticate without a browser, run: grok login --device-code",
                }
            )
            return
        if builtin:
            out({"type": "tool_call", "toolName": "run_terminal_cmd"})
        out({"type": "text", "data": text})
        out({"type": "usage", "usage": {"inputTokens": 3, "outputTokens": 4}})
        out({"type": "end", "stopReason": "end_turn", "sessionId": sid})
    else:
        if auth:  # jak prawdziwy agy: adres na stderr i czekanie na logowanie (nie kończy się sam)
            print(
                "Authentication required. Please visit the URL to log in:\n  https://accounts.example.test/o/oauth2/auth?code_challenge=abcdefghijklmnopqrstuvwxyz0123456789",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(60)
            return
        out({"type": "init"})
        if builtin:
            out({"type": "step_update", "step_type": "tool", "state": "ACTIVE", "tool_info": {"name": "run_command"}})
        out({"type": "step_update", "step_type": "agent_response", "text_delta": text})
        out(
            {
                "type": "result",
                "status": "SUCCESS",
                "conversation_id": sid,
                "usage": {"input_tokens": 3, "output_tokens": 4},
            }
        )


def wznowienie():
    sesja = args[args.index("--resume" if kind == "claude" else "resume") + 1]
    with open(os.path.join(os.path.dirname(os.getcwd()), "wznowienia.jsonl"), "a") as f:
        f.write(json.dumps({"sesja": sesja, "cwd": os.getcwd(), "prompt": prompt}) + "\n")


def pracuj_bez_konca(etap):
    out({"type": "system", "subtype": "init", "session_id": sid, "tools": [], "model": MODEL})
    out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "text", "text": etap}]}})
    time.sleep(60)


# Prawdziwe komunikaty: (pole `error` w Claude, tekst w Claude, tekst w Codexie).
STAJE = {
    "LIMIT": (
        "rate_limit",
        "You've hit your session limit",
        "Your workspace is out of credits. Add credits to continue.",
    ),
    "PLATNOSC": ("billing_error", "Credit balance is too low", "Payment required. Check your billing details."),
    "PRZECIAZENIE": ("overloaded", "API Error: 529 Overloaded", "Selected model is at capacity. Please try again."),
    "LOGOWANIE": ("authentication_failed", "OAuth token has expired", "401 Unauthorized: token expired"),
    "TRESC": (
        "invalid_request",
        f"{MODEL}'s safeguards flagged this message. This sometimes happens with safe, normal conversations.",
        "Invalid prompt: your prompt was flagged as potentially violating our usage policy.",
    ),
    "MODEL": (
        "model_not_found",
        f"There's an issue with the selected model ({MODEL}). It may not exist or you may not have access to it.",
        f"The '{MODEL}' model is not supported when using Codex with a ChatGPT account.",
    ),
}


# Prawdziwe komunikaty agy 1.6.4 (podstawiony serwer Google odpowiadał błędem).
AGY_BLAD = {
    "GEMINI_LIMIT": "You have exhausted your quota on this model.",
    "GEMINI_PLAN": "Eligibility check failed: Your current account is not eligible for Antigravity.",
    "GEMINI_ODMOWA": "PERMISSION_DENIED (code 403): The caller does not have permission",
    "GEMINI_MODEL": 'invalid model selection "x"',
    "GEMINI_WYLOGOWANY": "UNAUTHENTICATED (code 401): Request had invalid authentication credentials.",
    "GEMINI_POTWIERDZ": "Verification Required",
}


def agy_blad():
    return next((v for k, v in AGY_BLAD.items() if kind == "agy" and k in prompt.split()), None)


def powod_stania():
    slowo = next((x for x in prompt.split() if x.startswith("STAJE_")), "")
    powod, _, kto = slowo.removeprefix("STAJE_").partition("@")
    return powod if powod and kind in ("claude", "codex") and kto in ("", kind) else None


def stan_w_polowie(powod):
    etap, nad = "Sprawdzę foldery i poszukam wzmianki.", os.path.dirname(os.getcwd())
    if kind == "claude":
        out({"type": "system", "subtype": "init", "session_id": sid, "tools": [], "model": MODEL})
        narzedzie = {"type": "tool_use", "name": "mcp__kamil__pliki_szukaj", "input": {}}
        out(
            {
                "type": "assistant",
                "session_id": sid,
                "message": {"content": [{"type": "text", "text": etap}, narzedzie]},
            }
        )
    else:
        out({"type": "thread.started", "thread_id": sid})
        out({"type": "item.completed", "item": {"type": "agent_message", "text": etap}})
        out({"type": "item.started", "item": {"type": "mcp_tool_call", "tool": "pliki_szukaj"}})
    if powod == "CZAS":
        time.sleep(60)
    if powod == "AWARIA":
        os.kill(os.getpid(), 9)
    blad, tekst_claude, tekst_codex = STAJE[powod]
    if kind == "codex":
        out({"type": "error", "message": tekst_codex})
        out({"type": "turn.failed", "error": {"message": tekst_codex}})
        sys.exit(1)
    if powod == "LIMIT" and os.path.exists(os.path.join(nad, "odnowa")):
        with open(os.path.join(nad, "odnowa")) as f:
            info = {"status": "rejected", "resetsAt": int(f.read()), "rateLimitType": "five_hour"}
        out({"type": "rate_limit_event", "rate_limit_info": info})
    tresc = {"content": [{"type": "text", "text": tekst_claude}]}
    out({"type": "assistant", "error": blad, "session_id": sid, "message": tresc})
    out({"type": "result", "is_error": True, "result": tekst_claude, "session_id": sid, "usage": {}})
    sys.exit(1)


def sedzia():
    """Sędzia końca zlecenia (tani model bez narzędzi): werdykt JSON zależny od odpowiedzi Kamila w treści."""
    with open(os.path.join(os.path.dirname(os.getcwd()), "sedzia.jsonl"), "a") as f:
        f.write(json.dumps({"prompt": prompt, "args": args}) + "\n")
    odp = prompt.split("Odpowiedź Kamila:\n", 1)[-1].split("\n\nNarzędzia użyte", 1)[0]
    if "SEDZIA_BELKOT" in prompt:
        emit("Trudno powiedzieć.")
    elif "SEDZIA_ZAWSZE" in prompt:
        emit('{"stan": "kontynuuj", "brakuje": "punkt 2: wykres", "za_wczesnie": false}')
    elif "Niestety nie mogę" in odp:
        emit('{"stan": "zablokowane", "brakuje": "nie szukał narzędzia", "za_wczesnie": true}')
    elif odp.startswith("Nie znalazłem"):
        emit('{"stan": "zablokowane", "brakuje": "szukał jednym zapisem nazwiska", "za_wczesnie": true}')
    elif "Zrobiłem punkt 1." in odp:
        emit('Werdykt: {"stan": "kontynuuj", "brakuje": "punkt 2: wykres", "za_wczesnie": false}')
    else:
        emit('{"stan": "oddane", "brakuje": "", "za_wczesnie": false}')


SEDZIA = "sędzią końca zlecenia"
KAMIL_WZNAWIA = ("[OpenKamil:", "Człowiek odpowiedział")
if SEDZIA in prompt or any(SEDZIA in a for a in (*args, *PLIKI.values())):
    sedzia()
elif "STAJE_" in prompt and "stanęła w połowie" in prompt:  # Kamil wrócił do przerwanej pracy
    if "--resume" in args or "resume" in args:
        wznowienie()
    emit(f"Umowa z tarasem to nr 7. Skończył {kind}.")
elif powod_stania():
    stan_w_polowie(powod_stania())
elif agy_blad():
    out({"type": "init"})
    out({"type": "result", "status": "ERROR", "error": agy_blad(), "conversation_id": sid, "usage": {}})
elif kind == "claude" and "--resume" in args and (prompt.startswith(KAMIL_WZNAWIA) or os.path.exists("dlugie_zawsze")):
    wznowienie()
    if os.path.exists("dlugie_zawsze"):
        pracuj_bez_konca("Robię wykres.")
    elif prompt.startswith("[OpenKamil: sprawdzenie końca") and "Nie znalazłem Grzegorza" in prompt:
        emit("Szukałem pod gadamczyk.\n<dla_czlowieka>\nTak, jest: g.adamczyk@firma.pl.\n</dla_czlowieka>")
    elif prompt.startswith("[OpenKamil: sprawdzenie końca") and "nie da się zrobić" in prompt:
        emit("Sprawdziłem narzędzia i poszedłem inną drogą: zestawienie gotowe, plik w wątku.")
    elif prompt.startswith("[OpenKamil: sprawdzenie końca"):
        emit("Gotowe: punkt 1 i punkt 2 (wykres) zrobione.")
    elif prompt.startswith("[OpenKamil:"):
        emit("Raport gotowy: 3 arkusze zebrane, wykres w pliku.")
    else:
        emit("Dokończyłem według Twoich odpowiedzi.")
elif "NIE_ZNALAZLEM" in prompt and kind == "claude":
    out({"type": "system", "subtype": "init", "session_id": sid, "tools": [], "model": MODEL})
    if "NIE_ZNALAZLEM_Z_GLOWY" not in prompt:
        narzedzie = {"type": "tool_use", "name": "mcp__kamil__przegladarka_otworz", "input": {}}
        out({"type": "assistant", "session_id": sid, "message": {"content": [narzedzie]}})
    emit("Nie znalazłem Grzegorza Adamczyka w poczcie.")
elif "DLUGIE" in prompt and kind == "claude":
    if "DLUGIE_ZAWSZE" in prompt:
        open("dlugie_zawsze", "w").close()
    pracuj_bez_konca("Zebrałem dane z 3 arkuszy.")
elif "POMIN_PUNKT" in prompt and kind == "claude":
    emit("Zrobiłem punkt 1.")
elif "NIE_MOGE_BEZ_PROBY" in prompt and kind == "claude":
    emit("Niestety nie mogę zrobić tego zestawienia.")
elif "PRZERWIJ" in prompt and kind == "claude":
    emit("Zebrałem dane z 3 arkuszy. Czy mam kontynuować?")
elif prompt.startswith("DUMPENV:") or "DUMPENV:" in prompt:
    path = prompt.split("DUMPENV:", 1)[1].split()[0]
    with open(path, "w") as f:
        json.dump(
            {
                "env": dict(os.environ),
                "argv": sys.argv,
                "pliki": PLIKI,
                "prompt": prompt,
                "cwd": os.getcwd(),
                "umask": None,
            },
            f,
        )
    emit("zapisano")
elif "SIEC:" in prompt:  # łączy się tak, jak prawdziwy program: pośrednika i wyjątki bierze ze środowiska
    import urllib.request

    wyniki = []
    for adres in prompt.split("SIEC:", 1)[1].split():
        try:
            wyniki.append(urllib.request.urlopen(adres, timeout=10).read().decode())  # noqa: S310
        except OSError as e:
            wyniki.append(f"BLAD {e} {os.environ.get('HTTPS_PROXY')}")
    emit(" | ".join(wyniki))
elif "READ:" in prompt:
    path = prompt.split("READ:", 1)[1].split()[0]
    try:
        open(path).read()
        emit("ODCZYTANO")
    except OSError as e:
        emit("ODMOWA " + type(e).__name__)
elif "SLEEP" in prompt:
    out({"type": "system", "subtype": "init", "session_id": sid})
    time.sleep(60)
elif "BUILTIN" in prompt:
    emit("ok", builtin=True)
elif "AUTH" in prompt:
    emit(auth=True)
elif "ZAPOWIEDZ" in prompt and kind == "codex":
    out({"type": "thread.started", "thread_id": sid})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "Sprawdzam stronę."}})
    out({"type": "item.started", "item": {"type": "web_search", "action": {"type": "open_page"}}})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "Przykład zbiera dokumenty."}})
    out({"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 4}})
elif "POSTEP" in prompt and kind == "codex":
    out({"type": "thread.started", "thread_id": sid})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "Sprawdzam sumę."}})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "Suma to 1240 zł."}})
    out({"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 4}})
elif "NIE_OTWORZE" in prompt:
    emit("sprawdziłem stronę" if "Twoja poprzednia odpowiedź" in prompt else "Nie mogę tu otworzyć przyklad-firma.pl.")
else:
    with open(os.path.join(os.getcwd(), f"prompt_{kind}.txt"), "w") as f:  # co dostawca faktycznie dostał
        f.write(prompt)
    emit(f"odpowiedź {kind}")
