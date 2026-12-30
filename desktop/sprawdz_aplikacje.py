"""Sprawdzenie zainstalowanej aplikacji OpenKamil (CI na Windows i ręcznie na Macu), bez logowania człowieka.

1. Kamil odpowiada pod 127.0.0.1:47615.
2. Strona konfiguracji z zaufanego adresu może rozmawiać z Kamilem (CORS i sieć lokalna).
3. Dla każdego włączonego dostawcy AI: aplikacja sama pobiera program dostawcy, a logowanie lokalne (bez kodu) daje adres
   strony logowania dostawcy. Logowania nie kończymy (to robi człowiek w przeglądarce) i od razu je anulujemy.

Użycie: python sprawdz_aplikacje.py [--tylko-zdrowie]
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ADRES = "http://127.0.0.1:47615"
STRONA = "https://openkamil.com"
# Strony logowania dostawców (host adresu, który program dostawcy otwiera w przeglądarce).
LOGOWANIE = {
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "chatgpt": ("auth.openai.com",),
    "copilot": ("github.com",),
    "gemini": ("accounts.google.com",),
    "cursor": ("cursor.com",),
}


def zapytanie(metoda: str, sciezka: str, naglowki: dict | None = None, limit: float = 300) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(  # noqa: S310 (tylko http://127.0.0.1)
        ADRES + sciezka, method=metoda, headers={"X-OpenKamil": "1", **(naglowki or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=limit) as r:  # noqa: S310 (tylko 127.0.0.1)
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def czekaj_na_kamila(limit_s: int = 120) -> None:
    koniec = time.time() + limit_s
    while time.time() < koniec:
        try:
            if zapytanie("GET", "/zdrowie", limit=3)[0] == 200:
                print("OK  Kamil odpowiada")
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("BŁĄD  Kamil nie wstał")


def sprawdz_strone() -> None:
    kod, nagl, _ = zapytanie(
        "OPTIONS",
        "/ai/konta",
        {
            "Origin": STRONA,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-openkamil",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    nagl = {k.lower(): v for k, v in nagl.items()}
    if kod != 204 or nagl.get("access-control-allow-origin") != STRONA:
        sys.exit(f"BŁĄD  strona konfiguracji nie może rozmawiać z Kamilem (kod {kod})")
    print("OK  strona konfiguracji może rozmawiać z Kamilem")


def sprawdz_logowanie(dostawca: str) -> None:
    t0 = time.time()
    kod, _, cialo = zapytanie("POST", f"/ai/{dostawca}/logowanie?przegladarka=lokalna")
    try:
        if kod != 200:
            sys.exit(f"BŁĄD  {dostawca}: logowanie nie ruszyło (kod {kod}): {cialo[:300].decode(errors='replace')}")
        dane = json.loads(cialo)
        host = urlsplit(dane["adres"]).hostname or ""
        if not host.endswith(LOGOWANIE[dostawca]):
            sys.exit(f"BŁĄD  {dostawca}: nieoczekiwana strona logowania: {host}")
        if dane.get("wymaga_kodu"):
            sys.exit(f"BŁĄD  {dostawca}: logowanie lokalne wymaga kodu")
        print(f"OK  {dostawca}: program pobrany, logowanie bez kodu na {host} ({time.time() - t0:.0f} s)")
    finally:
        zapytanie("DELETE", f"/ai/{dostawca}/logowanie")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # konsola Windows (cp1252) nie ma polskich liter
    czekaj_na_kamila()
    if "--tylko-zdrowie" in sys.argv:
        sys.exit(0)
    sprawdz_strone()
    if zapytanie("GET", "/ai/slack")[0] != 200:
        sys.exit("BŁĄD  /ai/slack nie działa (brak pliku w paczce?)")
    print("OK  Slack w aplikacji gotowy do podłączenia")
    wlaczeni = {k["dostawca"] for k in json.loads(zapytanie("GET", "/ai")[2])}
    for d in LOGOWANIE:
        if d in wlaczeni or d in ("claude", "chatgpt"):
            sprawdz_logowanie(d)
    print("Wszystko działa.")
