"""Strona, którą człowiek widzi w przeglądarce po zalogowaniu się u dostawcy (poczta, Notion, dowolna aplikacja).

Jedna dla wszystkich logowań: co się stało, co zrobić dalej, w języku przeglądarki. Powód błędu z serwera jest po
polsku, więc po angielsku pokazujemy go tylko wtedy, gdy zdanie jest w `teksty_en.py`."""

from __future__ import annotations

import html

from fastapi.responses import HTMLResponse

from openkamil.jezyk_okna import po_angielsku
from openkamil.zdania_serwera import tu

TEKSTY = {
    "pl": {
        "ok": "Połączono: {nazwa}",
        "ok_dalej": tu("Możesz zamknąć tę kartę i wrócić do aplikacji OpenKamil."),
        "blad": "Nie udało się połączyć",
        "blad_dalej": tu("Wróć do aplikacji OpenKamil i spróbuj jeszcze raz."),
        "przerwane": "Logowanie zostało przerwane albo dostęp nie został przyznany.",
    },
    "en": {
        "ok": "Connected: {nazwa}",
        "ok_dalej": tu("You can close this tab and go back to the OpenKamil app."),
        "blad": "Couldn’t connect",
        "blad_dalej": tu("Go back to the OpenKamil app and try again."),
        "przerwane": "The sign-in was cancelled or access wasn’t granted.",
    },
}


def jezyk(accept_language: str | None) -> str:
    """„pl” albo „en” z nagłówka Accept-Language: ten z wyższą wagą, a bez żadnego z nich polski."""
    wagi: dict[str, float] = {}
    for czesc in (accept_language or "")[:500].split(","):
        nazwa, _, reszta = czesc.strip().partition(";")
        kod = nazwa.strip().lower().split("-")[0]
        try:
            waga = float(reszta.strip().removeprefix("q=")) if reszta.strip() else 1.0
        except ValueError:
            waga = 0.0
        if kod in TEKSTY and waga > wagi.get(kod, 0.0):
            wagi[kod] = waga
    return max(wagi, key=lambda k: wagi[k]) if wagi else "pl"


def _strona(jez: str, tytul: str, *akapity: str, status: int = 200) -> HTMLResponse:
    tresc = "".join(f"<p>{html.escape(a)}</p>" for a in akapity if a)
    return HTMLResponse(
        f"""<!doctype html><html lang="{jez}"><head><meta charset="utf-8"><title>OpenKamil</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{font:16px/1.5 system-ui,sans-serif;background:#f6f5f2;color:#1d1d1b;display:grid;place-items:center;
min-height:100vh;margin:0}}main{{background:#fff;border-radius:14px;padding:32px 36px;max-width:420px;
box-shadow:0 1px 3px #0001;overflow-wrap:anywhere}}h1{{font-size:20px;margin:0 0 8px}}p{{margin:0;color:#55554f}}
p+p{{margin-top:8px}}</style></head>
<body><main><h1>{html.escape(tytul)}</h1>{tresc}</main></body></html>""",
        status_code=status,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )


def polaczono(nazwa: str, accept_language: str | None = None) -> HTMLResponse:
    jez = jezyk(accept_language)
    t = TEKSTY[jez]
    return _strona(jez, t["ok"].format(nazwa=nazwa), t["ok_dalej"])


def nie_polaczono(powod: str = "", accept_language: str | None = None, *, przerwane: bool = False) -> HTMLResponse:
    """`przerwane`: dostawca wrócił z odmową (człowiek kliknął „Anuluj” albo nie dał dostępu)."""
    jez = jezyk(accept_language)
    t = TEKSTY[jez]
    powod = t["przerwane"] if przerwane else powod.strip()
    if jez == "en" and not przerwane:
        en = po_angielsku(powod)
        powod = "" if en == powod else en  # zdania spoza listy nie pokazujemy po polsku na angielskiej stronie
    if powod:
        powod = powod[0].upper() + powod[1:] + ("" if powod[-1] in ".!?" else ".")
    return _strona(jez, t["blad"], powod, t["blad_dalej"], status=400)
