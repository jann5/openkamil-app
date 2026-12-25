"""Udawany `claude` z wiadomościami w trakcie pracy: tylko do testów (tryb --input-format stream-json
--replay-user-messages, jak prawdziwe Claude Code).

Zachowuje się jak prawdziwe CLI: polecenie i dopiski przychodzą liniami JSON na stdin, a wiadomość, którą model właśnie
wziął, CLI oddaje na stdout jako `type: user, isReplay: true` z tym samym `uuid`. Dopiski bierze dopiero po skończonym
narzędziu (granica kroku), po `result` czeka na kolejną wiadomość (kolejna tura tej samej sesji), a zamknięte stdin
kończy proces.

Znaczniki w poleceniu:
  NARZEDZIE:<s>  wbudowane narzędzie (Bash) pracuje, aż w trakcie przyjdzie kolejna wiadomość (najwyżej 30 s), i jeszcze
                 <s> sekund po niej; dopiero potem CLI bierze dopiski. Dopisek wysłany przy starcie narzędzia zawsze
                 trafia w jego trakcie, nawet gdy komputer jest obciążony (bez wyścigu ze stałym czasem)
  NIE_BIERZ      w pierwszej turze CLI nie bierze dopisków (przyszły już po ostatnim kroku modelu)
  UMRZYJ         proces kończy się zaraz po pierwszym `result`, nie czytając dalszych wiadomości

Dziennik (`na_zywo.log` w katalogu stanu konta): argumenty i każde zdarzenie z czasem, żeby test widział, co i kiedy.
Inne wywołania (logowanie, status, krótkie zapytania bez dopisków) idą do zwykłej atrapy fake_provider.py.
"""

import json
import os
import queue
import re
import runpy
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
if "--replay-user-messages" not in args:
    # W tym samym procesie: `os.exec*` na Windowsie zostawia nowy proces, a ten kończy od razu z kodem 0.
    zwykla = os.path.join(HERE, "fake_provider.py")
    sys.argv = [zwykla, "claude", *args]
    runpy.run_path(zwykla, run_name="__main__")
    sys.exit(0)

STAN = os.environ.get("CLAUDE_CONFIG_DIR") or os.environ["HOME"]
DZIENNIK = os.path.join(STAN, "na_zywo.log")
SID = args[args.index("--resume") + 1] if "--resume" in args else f"sess-zywo-{os.getpid()}"


def zapisz(**wpis) -> None:
    with open(DZIENNIK, "a") as f:
        f.write(json.dumps({"czas": time.time(), "pid": os.getpid(), **wpis}, ensure_ascii=False) + "\n")


def out(o: dict) -> None:
    sys.stdout.write(json.dumps({"session_id": SID, **o}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def tekst(m: dict) -> str:
    return " ".join(b.get("text", "") for b in m["message"]["content"] if b.get("type") == "text")


def powtorz(m: dict) -> None:
    out({"type": "user", "isReplay": True, "uuid": m.get("uuid"), "message": m["message"], "parent_tool_use_id": None})
    zapisz(zdarzenie="wziete", uuid=m.get("uuid"), tekst=tekst(m))


def odpowiedz(t: str, uuids: list) -> None:
    out({"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}})
    out(
        {
            "type": "result",
            "is_error": False,
            "total_cost_usd": 0,
            "usage": {"input_tokens": 3, "output_tokens": 4},
            "user_message_uuids": uuids,
        }
    )
    zapisz(zdarzenie="result", tekst=t)


zapisz(zdarzenie="start", argv=args)
wejscie: queue.Queue = queue.Queue()
kolejna = threading.Event()  # po poleceniu przyszła kolejna wiadomość albo koniec wejścia


def czytaj() -> None:
    ile = 0
    for linia in sys.stdin:
        if linia.strip():
            m = json.loads(linia)
            zapisz(zdarzenie="stdin", uuid=m.get("uuid"), tekst=tekst(m))
            wejscie.put(m)
            ile += 1
            if ile > 1:
                kolejna.set()
    zapisz(zdarzenie="eof")
    kolejna.set()
    wejscie.put(None)


threading.Thread(target=czytaj, daemon=True).start()

pierwsza = wejscie.get()
if pierwsza is None:
    sys.exit(0)
polecenie = tekst(pierwsza)
out({"type": "system", "subtype": "init", "tools": []})
powtorz(pierwsza)
uuids = [pierwsza.get("uuid")]
if m := re.search(r"NARZEDZIE:(\d+(?:\.\d+)?)", polecenie):
    out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Robię listę A."}]}})
    out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]}})
    zapisz(zdarzenie="narzedzie")
    kolejna.wait(30)
    time.sleep(float(m.group(1)))
    out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}})
wziete = []
while "NIE_BIERZ" not in polecenie:
    try:
        nast = wejscie.get_nowait()
    except queue.Empty:
        break
    if nast is None:
        wejscie.put(None)
        break
    powtorz(nast)
    wziete.append(nast)
if wziete:
    odpowiedz("Zmieniam plan po dopisku: " + tekst(wziete[-1]), uuids + [w.get("uuid") for w in wziete])
else:
    od = polecenie.rfind("[OpenKamil: osoba, która zleciła")  # ramka dopisku bywa dłuższa niż ogon polecenia
    odpowiedz("Odpowiedź na: " + (polecenie[od:] if od >= 0 else polecenie[-1500:]), uuids)
if "UMRZYJ" in polecenie:
    zapisz(zdarzenie="koniec")
    sys.exit(0)
while (nast := wejscie.get()) is not None:
    powtorz(nast)
    odpowiedz("Dalszy ciąg tej samej sesji: " + tekst(nast), [nast.get("uuid")])
zapisz(zdarzenie="koniec")
