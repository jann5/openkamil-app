"""Sprawdzenie przycisku „Aktualizuj” na zainstalowanej aplikacji (CI na Windows i ręcznie na Macu).

Aplikację uruchamia się z `--remote-debugging-port=<port>` i zmienną OPENKAMIL_AKTUALIZACJE wskazującą opis wydań
z nowszym numerem. Skrypt robi w oknie to samo co człowiek (sprawdź → „Aktualizuj”), a potem czeka, aż stara kopia
się zamknie i nowa sama wstanie. Na Macu można też sprawdzić numer wydania w podmienionej aplikacji (--asar, --wydanie).

Użycie: uv run python sprawdz_aktualizacje.py [--port 9222] [--asar <ścieżka app.asar> --wydanie <numer>]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import websockets

ADRES = "http://127.0.0.1:47615"
KLIK = """(async () => {
  const a = window.openkamil && window.openkamil.aktualizacja;
  if (!a) return {faza: 'brak przycisku w oknie'};
  const s = await a.sprawdz();
  if (s.faza === 'dostepna') a.aktualizuj();
  return s;
})()"""


def zdrowy() -> bool:
    try:
        with urllib.request.urlopen(ADRES + "/zdrowie", timeout=2) as r:  # noqa: S310 (tylko 127.0.0.1)
            return r.status == 200
    except OSError:
        return False


def okno(port: int, limit: float = 120) -> str:
    koniec = time.time() + limit
    while time.time() < koniec:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as r:  # noqa: S310
                for s in json.load(r):
                    if s.get("type") == "page" and s.get("url", "").startswith(ADRES):
                        return s["webSocketDebuggerUrl"]
        except OSError:
            pass
        time.sleep(1)
    raise SystemExit("BŁĄD  okno aplikacji nie pokazało ekranu Kamila")


async def kliknij(ws_url: str) -> dict:
    async with websockets.connect(ws_url, max_size=None) as ws:
        await ws.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {"expression": KLIK, "awaitPromise": True, "returnByValue": True},
                }
            )
        )
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                return m.get("result", {}).get("result", {}).get("value") or {}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # konsola Windows (cp1252) nie ma polskich liter
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9222)
    p.add_argument("--asar")
    p.add_argument("--wydanie", type=int)
    a = p.parse_args()

    stan = asyncio.run(kliknij(okno(a.port)))
    print(f"stan przed kliknięciem: {stan}")
    if stan.get("faza") != "dostepna":
        print("BŁĄD  aplikacja nie widzi nowszej wersji")
        return 1
    print("OK  aplikacja widzi nowszą wersję i zaczęła aktualizację")

    koniec = time.time() + 300
    while zdrowy() and time.time() < koniec:  # stara kopia pobiera, instaluje i się zamyka
        time.sleep(1)
    if zdrowy():
        print("BŁĄD  stara kopia się nie zamknęła")
        return 1
    print("OK  stara kopia zamknięta")
    while not zdrowy() and time.time() < koniec:
        time.sleep(1)
    if not zdrowy():
        print("BŁĄD  nowa wersja nie wystartowała sama")
        return 1
    print("OK  nowa wersja wystartowała sama i Kamil odpowiada")

    if a.asar:
        tekst = Path(a.asar).read_bytes().decode("latin-1")
        # Sam plik wydanie.json z paczki ({\n  "wydanie": N\n}), nie przykłady z komentarzy w kodzie.
        jest = re.search(r'\{\s*"wydanie": (\d+)\s*\}', tekst)
        if not jest or int(jest.group(1)) != a.wydanie:
            print(f"BŁĄD  w aplikacji jest wydanie {jest and jest.group(1)}, oczekiwano {a.wydanie}")
            return 1
        print(f"OK  aplikacja ma teraz wydanie {a.wydanie}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
