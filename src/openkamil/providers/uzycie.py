"""Zużycie limitów subskrypcji konta AI do pokazania człowiekowi („ile mi zostało”).

Źródła (zweryfikowane na żywo, bez wydawania limitu):
- ChatGPT (Codex): `codex app-server` i zapytanie JSON-RPC `account/rateLimits/read`. Zwraca okna z `usedPercent`,
  `windowDurationMins` (300 = 5 godzin, 10080 = tydzień) i `resetsAt` (sekundy unix). Nie zużywa limitu.
- Claude: każde zadanie `claude -p --output-format stream-json` wypisuje `rate_limit_event` z `unifiedWindows`
  (`five_hour`, `seven_day`, `utilization` jako ułamek). Osobnego zapytania nie ma, więc zapisujemy to, co przyszło
  przy ostatnim zadaniu (albo przy krótkim sprawdzeniu, gdy człowiek otworzy aplikację, a danych brak).
- Gemini: nie podaje limitu.

Stan trzymamy w pamięci procesu, kluczem jest katalog konta (ten sam, co blokada zadań w adapterze).
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import time

from openkamil import procesy

from .accounts import Account, AccountStore

# Nazwy okien w odpowiedziach dostawców -> nasze nazwy.
_OKNA_CLAUDE = {"five_hour": "5h", "seven_day": "tydzien"}
_MINUTY = {300: "5h", 10080: "tydzien"}
CZAS_CODEX_S = 15

_stan: dict[str, dict] = {}
_blokada = threading.Lock()


def _klucz(acct: Account) -> str:
    return acct.root.as_posix()


def zapisz(acct: Account, okna: list[dict], plan: str | None = None) -> None:
    if not okna:
        return
    with _blokada:
        stary = _stan.get(_klucz(acct)) or {}
        _stan[_klucz(acct)] = {"okna": okna, "plan": plan or stary.get("plan"), "odczytano": int(time.time())}


def stan(acct: Account | None) -> dict | None:
    """Ostatnio znane zużycie konta. Okno, które się już odnowiło, pokazujemy jako 0%."""
    if acct is None:
        return None
    with _blokada:
        s = _stan.get(_klucz(acct))
        if s is None:
            return None
        teraz = time.time()
        okna = [
            {**o, "procent": 0, "reset": None} if o.get("reset") and o["reset"] <= teraz else dict(o) for o in s["okna"]
        ]
        return {**s, "okna": okna}


def wiek_s(acct: Account) -> float | None:
    with _blokada:
        s = _stan.get(_klucz(acct))
    return None if s is None else time.time() - s["odczytano"]


def _procent(v) -> int | None:
    try:
        return max(0, min(100, round(float(v))))
    except (TypeError, ValueError):
        return None


def _reset(v) -> int | None:
    try:
        return int(float(v)) if v is not None else None
    except (TypeError, ValueError):
        return None


# --- Claude ------------------------------------------------------------------------------------
def okna_claude(info: dict) -> list[dict]:
    """`rate_limit_info` z `rate_limit_event` -> lista okien. Starszy format: jedno okno z `rateLimitType`."""
    okna: list[dict] = []
    for nazwa, w in (info.get("unifiedWindows") or {}).items():
        if not isinstance(w, dict) or w.get("utilization") is None:
            continue
        p = _procent(float(w["utilization"]) * 100)
        if p is not None:
            okna.append({"nazwa": _OKNA_CLAUDE.get(nazwa, nazwa), "procent": p, "reset": _reset(w.get("resetsAt"))})
    if not okna:
        typ = info.get("rateLimitType") or info.get("rate_limit_type")
        u = info.get("utilization")
        if typ and u is not None:
            p = _procent(float(u) * 100)
            if p is not None:
                reset = _reset(info.get("resetsAt") or info.get("resets_at"))
                okna.append({"nazwa": _OKNA_CLAUDE.get(typ, typ), "procent": p, "reset": reset})
    typ, reset = info.get("rateLimitType") or info.get("rate_limit_type"), info.get("resetsAt") or info.get("resets_at")
    if info.get("status") == "rejected" and typ and reset:
        # Odrzucone: to okno jest wyczerpane, nawet gdy dostawca nie podał albo zaokrąglił zużycie.
        nazwa = _OKNA_CLAUDE.get(typ, typ)
        okna = [o for o in okna if o["nazwa"] != nazwa]
        okna.append({"nazwa": nazwa, "procent": 100, "reset": _reset(reset)})
    return okna


# --- ChatGPT (Codex) ---------------------------------------------------------------------------
def okna_codex(wynik: dict) -> tuple[list[dict], str | None]:
    """Wynik `account/rateLimits/read` -> (okna, plan)."""
    rl = wynik.get("rateLimits") or {}
    okna: list[dict] = []
    for klucz in ("primary", "secondary"):
        w = rl.get(klucz)
        if not isinstance(w, dict) or w.get("usedPercent") is None:
            continue
        minuty = w.get("windowDurationMins")
        nazwa = _MINUTY.get(minuty) or (f"{minuty} min" if minuty else klucz)
        p = _procent(w["usedPercent"])
        if p is not None:
            okna.append({"nazwa": nazwa, "procent": p, "reset": _reset(w.get("resetsAt"))})
    return okna, rl.get("planType")


def odczytaj_codex(exe: list[str], env: dict[str, str], czas_s: float = CZAS_CODEX_S) -> tuple[list[dict], str | None]:
    """Pyta `codex app-server` o limity konta. Nie uruchamia modelu, więc nie zużywa limitu."""
    proc = procesy.uruchom(  # argv z adaptera, bez powłoki, środowisko konta
        [*exe, "app-server"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        **AccountStore.opcje_procesu(),
    )
    linie: queue.Queue[str | None] = queue.Queue()

    def czytaj() -> None:
        for linia in proc.stdout:
            linie.put(linia)
        linie.put(None)

    threading.Thread(target=czytaj, daemon=True).start()
    try:
        for wiad in (
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "kamil", "version": "1"}},
            },
            {"jsonrpc": "2.0", "method": "initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"},
        ):
            proc.stdin.write(json.dumps(wiad) + "\n")
        proc.stdin.flush()
        koniec = time.monotonic() + czas_s
        while (zostalo := koniec - time.monotonic()) > 0:
            try:
                linia = linie.get(timeout=zostalo)
            except queue.Empty:
                break
            if linia is None:
                break
            try:
                j = json.loads(linia)
            except ValueError:
                continue
            if j.get("id") == 2:  # pomijamy powiadomienia serwera (status, umiejętności, konto)
                return okna_codex(j.get("result") or {}) if "result" in j else ([], None)
        return [], None
    finally:
        procesy.zakoncz(proc)
        proc.wait()
        for strumien in (proc.stdin, proc.stdout):
            try:
                strumien.close()
            except OSError:
                pass
