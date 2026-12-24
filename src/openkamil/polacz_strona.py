"""Strona przycisku „Połącz…” z karty prośby (uwaga.py): jedno kliknięcie na czacie i człowiek jest przy logowaniu.

Notion, Confluence i aplikacje z logowaniem: od razu strona dostawcy. Poczta: logowanie do Gmaila albo Outlooka w
przeglądarce Kamila, na żywo na tej stronie. Reszta (inna poczta, klucz, baza, sejf Obsidian): przycisk otwiera właściwy
ekran aplikacji OpenKamil, bo dane logowania wpisuje się tylko tam. Strona sama zauważa, że usługa jest już podłączona.

Działa tylko z tego komputera, a adres zawiera losowe id prośby, którą dostał właściciel. Niczego tu nie zapisujemy.
"""

from __future__ import annotations

import html
import json
import secrets
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from openkamil import polaczenia, uwaga
from openkamil.config import ustawienia
from openkamil.jezyk_okna import wersja, z_bledu
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import na_zywo
from openkamil.zdania_serwera import na_serwerze, tu

SCIEZKA = "/polacz"
router = APIRouter(include_in_schema=False)
Id = Annotated[str, Path(pattern=r"^m[0-9a-f]{12}$")]

TEKSTY = {
    False: {
        "podlacz": "Podłącz: {}",
        "potem": "Gdy skończysz, Kamil sam dokończy zadanie w rozmowie.",
        "wybierz": "Gdzie masz to, czego potrzebuje Kamil?",
        "poczta": "Gdzie masz pocztę? Zalogujesz się jak zwykle, a Kamil nie zobaczy hasła.",
        "zaloguj": "Zaloguj się do {}",
        "ekran": tu("Otwórz aplikację OpenKamil"),
        "czekam": "Otwieram pocztę w przeglądarce Kamila…",
        "gotowe": "Połączone. Kamil dokańcza zadanie",
        "gotowe_dalej": "Możesz zamknąć tę kartę i wrócić do rozmowy.",
        "koniec": "Ta prośba jest już zamknięta",
        "koniec_dalej": "Napisz do Kamila w rozmowie, jeśli dalej tego potrzebujesz.",
        "blad": "Nie udało się połączyć",
        "ponow": "Spróbuj jeszcze raz",
        "nie_tu": tu("Otwórz ten link na komputerze, na którym działa Kamil."),
        "problem": "Coś poszło nie tak. Spróbuj jeszcze raz.",
    },
    True: {
        "podlacz": "Connect: {}",
        "potem": "When you’re done, Kamil finishes the task in the conversation.",
        "wybierz": "Where is what Kamil needs?",
        "poczta": "Where is your email? You sign in as usual, and Kamil doesn’t see your password.",
        "zaloguj": "Sign in to {}",
        "ekran": tu("Open the OpenKamil app"),
        "czekam": "Opening your mail in Kamil’s browser…",
        "gotowe": "Connected. Kamil is finishing the task",
        "gotowe_dalej": "You can close this tab and go back to the conversation.",
        "koniec": "This request is already closed",
        "koniec_dalej": "Write to Kamil in the conversation if you still need it.",
        "blad": "Couldn’t connect",
        "ponow": "Try again",
        "nie_tu": tu("Open this link on the computer where Kamil runs."),
        "problem": "Something went wrong. Try again.",
    },
}


def adres(p: uwaga.Prosba) -> str | None:
    """Link przycisku „Połącz…” na karcie; None, gdy karta ma zostać przy samym „Gotowe”. Na serwerze prowadzi do panelu
    Kamila, bo ta strona działa tylko na samym serwerze."""
    from openkamil import narzedzia

    baza = narzedzia._adres  # noqa: SLF001 - adres tego serwera ustawia __main__
    if not baza or p.stan != uwaga.CZEKA or not polaczenia.ma_przycisk(p.usluga):
        return None
    return ustawienia().strona_telefonu if na_serwerze() else f"{baza}{SCIEZKA}/{p.id}"


def _z_tej_strony(request: Request) -> bool:
    return na_zywo._lokalny(request) and request.headers.get("x-polacz") == "1"  # noqa: SLF001


@router.get(SCIEZKA + "/{id_}")
def strona(request: Request, id_: Id) -> Response:
    p, stop = _sprawdz(request, id_)
    if p is None:
        return stop
    t = TEKSTY[p.en]
    logowania = polaczenia.do_logowania(p.usluga)
    if len(logowania) == 1:
        return _do_dostawcy(request, p, logowania[0][0])
    if logowania:
        return _strona(p, t["wybierz"], [_link(n, f"{SCIEZKA}/{p.id}/zaloguj/{u}") for u, n in logowania])
    if p.usluga == polaczenia.POCZTA and _przegladarka():
        from openkamil.poczta.w_przegladarce import USLUGI

        guziki = [
            f'<button type="button" data-poczta="{k}">{html.escape(t["zaloguj"].format(u.nazwa))}</button>'
            for k, u in USLUGI.items()
        ]
        return _strona(p, t["poczta"], guziki)
    return _strona(p, wersja(polaczenia.krok(p.usluga), p.en), [_do_aplikacji(p, t["ekran"])])


@router.get(SCIEZKA + "/{id_}/zaloguj/{usluga}")
def zaloguj(request: Request, id_: Id, usluga: Annotated[str, Path(max_length=80)]) -> Response:
    p, stop = _sprawdz(request, id_)
    if p is None:
        return stop
    if usluga not in [u for u, _ in polaczenia.do_logowania(p.usluga)]:
        return RedirectResponse(f"{SCIEZKA}/{p.id}", 303)
    return _do_dostawcy(request, p, usluga)


class Poczta(BaseModel):
    usluga: Literal["gmail", "outlook"]


@router.post(SCIEZKA + "/{id_}/poczta")
def poczta(request: Request, id_: Id, w: Poczta) -> JSONResponse:
    """„Zaloguj się do Gmail”: poczta otwiera się w przeglądarce Kamila, a człowiek widzi ją na tej stronie."""
    from openkamil.poczta import w_przegladarce

    p = uwaga.prosba(id_)
    if not _z_tej_strony(request) or p is None or p.usluga != polaczenia.POCZTA:
        return _json({"blad": TEKSTY[bool(p and p.en)]["problem"]}, 403)
    if p.stan != uwaga.CZEKA:
        return _json(_stan(p))
    try:
        r = w_przegladarce.zacznij(w.usluga)
    except BladPamieci as e:
        return _json({"blad": wersja(z_bledu(e), p.en)}, 409)
    except Exception:  # noqa: BLE001 - okno mogło się właśnie zamknąć
        return _json({"blad": TEKSTY[p.en]["problem"]}, 409)
    if r["prosba"]:
        return _json({"stan": p.stan, "logowanie": r["prosba"], "okno": na_zywo.sciezka(r["prosba"])})
    uwaga.sprawdz_usluge(id_)  # przeglądarka była już zalogowana: skrzynka jest od razu
    return _json(_stan(p))


@router.get(SCIEZKA + "/{id_}/stan")
def stan(request: Request, id_: Id, logowanie: str = "") -> JSONResponse:
    from openkamil.poczta import w_przegladarce

    p = uwaga.prosba(id_)
    if not na_zywo._lokalny(request) or p is None:  # noqa: SLF001
        return _json({"stan": "nie_ma"}, 404)
    uwaga.sprawdz_usluge(id_)
    d = _stan(p)
    if logowanie and p.stan == uwaga.CZEKA:
        koniec = na_zywo.stan(logowanie)
        d["logowanie"] = koniec
        try:
            w_przegladarce.po_prosbie(logowanie, koniec)
        except BladPamieci as e:
            d["blad"] = wersja(z_bledu(e), p.en)
    return _json(d)


def _stan(p: uwaga.Prosba) -> dict:
    return {"stan": p.stan}


def _json(d: dict, kod: int = 200) -> JSONResponse:
    return JSONResponse(d, kod, headers=na_zywo._naglowki())  # noqa: SLF001


def _sprawdz(request: Request, id_: str) -> tuple[uwaga.Prosba | None, Response]:
    p = uwaga.prosba(id_)
    en = bool(p and p.en)
    t = TEKSTY[en]
    if not na_zywo._lokalny(request):  # noqa: SLF001
        return None, _koniec(en, t["blad"], t["nie_tu"], 403)
    if p is not None:
        uwaga.sprawdz_usluge(id_)  # podłączone w ustawieniach, zanim człowiek kliknął na karcie
    if p is None or not polaczenia.ma_przycisk(p.usluga) or p.stan not in (uwaga.CZEKA, uwaga.ZROBIONE):
        return None, _koniec(en, t["koniec"], t["koniec_dalej"], 410)
    if p.stan == uwaga.ZROBIONE:
        return None, _koniec(en, t["gotowe"], t["gotowe_dalej"])
    return p, Response()


def _przegladarka() -> bool:
    from openkamil.przegladarka import narzedzia_przegladarki as np

    return np.w_aplikacji() and np.wlaczone()


def _do_dostawcy(request: Request, p: uwaga.Prosba, usluga: str) -> Response:
    t = TEKSTY[p.en]
    try:
        return RedirectResponse(polaczenia.zacznij_logowanie(usluga, request.url.port or 80), 303)
    except BladPamieci as e:
        ponow = _link(t["ponow"], f"{SCIEZKA}/{p.id}/zaloguj/{quote(usluga, safe=':')}")
        return _strona(p, wersja(z_bledu(e), p.en), [ponow, _do_aplikacji(p, t["ekran"])], tytul=t["blad"])


def _link(napis: str, cel: str) -> str:
    return f'<a class="p" href="{html.escape(cel, quote=True)}">{html.escape(napis)}</a>'


def _do_aplikacji(p: uwaga.Prosba, napis: str) -> str:
    """W aplikacji na komputer otwiera od razu właściwy ekran; bez niej okno Kamila jest pod adresem tego serwera."""
    from openkamil.przegladarka import narzedzia_przegladarki as np

    droga = f'<small class="droga">{html.escape(wersja(polaczenia.krok(p.usluga), p.en))}</small>'
    if not np.w_aplikacji():
        return _link(napis, "/") + droga
    return _link(napis, f"openkamil://ekran?strona={polaczenia.ekran(p.usluga)}") + droga


def _koniec(en: bool, tytul: str, tekst: str, kod: int = 200) -> HTMLResponse:
    return _html(en, tytul, tekst, "", "", kod)


def _strona(p: uwaga.Prosba, tekst: str, guziki: list[str], tytul: str = "") -> HTMLResponse:
    t = TEKSTY[p.en]
    czego = str(wersja(polaczenia.czego(p.usluga), p.en))
    # Po angielsku i po polsku ten sam skrypt: napisy idą w danych.
    dane = {"stan": f"{SCIEZKA}/{p.id}/stan", "poczta": f"{SCIEZKA}/{p.id}/poczta", "t": t}
    return _html(p.en, tytul or t["podlacz"].format(czego), tekst, "".join(guziki), json.dumps(dane), 200)


def _html(en: bool, tytul: str, tekst: str, guziki: str, dane: str, kod: int) -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    potem = f'<p class="potem">{html.escape(TEKSTY[en]["potem"])}</p>' if dane else ""
    skrypt = _SKRYPT.replace("__DANE__", dane.replace("<", "\\u003c")) if dane else ""
    return HTMLResponse(
        f"""<!doctype html><html lang="{"en" if en else "pl"}"><head><meta charset="utf-8"><title>OpenKamil</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{_STYL}</style></head><body>
<main><h1 id="tytul">{html.escape(tytul)}</h1><p id="tekst" role="status">{html.escape(tekst)}</p>
<div id="guziki">{guziki}</div>{potem}</main><div id="okno" hidden></div>
{f'<script nonce="{nonce}">{skrypt}</script>' if skrypt else ""}</body></html>""",
        kod,
        headers={
            **na_zywo._naglowki(),  # noqa: SLF001
            "content-security-policy": f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; "
            "connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        },
    )


_STYL = """
:root{color-scheme:light dark;--bg:#f7f7f8;--k:#fff;--t:#0d0d0d;--t2:#5d5d66;--l:#e6e6ea;--a:#2340e8;--at:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#151517;--k:#1f1f22;--t:#ececf1;--t2:#a1a1aa;--l:#2e2e33;--a:#8d9bff;
--at:#0d0d0d}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
background:var(--bg);color:var(--t);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{width:min(440px,calc(100% - 32px));background:var(--k);border:1px solid var(--l);border-radius:16px;padding:28px;
overflow-wrap:anywhere}
h1{font-size:20px;margin:0 0 8px}p{margin:0;color:var(--t2)}.potem{margin-top:16px;font-size:14px}
#guziki{display:grid;gap:8px;margin-top:20px}#guziki:empty{display:none}
button,a.p{font:inherit;font-weight:600;text-align:center;text-decoration:none;border-radius:10px;padding:11px 16px;
border:1px solid var(--l);background:var(--k);color:var(--t);cursor:pointer}
#guziki>:first-child{background:var(--a);border-color:var(--a);color:var(--at)}
button:focus-visible,a.p:focus-visible{outline:2px solid var(--a);outline-offset:2px}button:disabled{opacity:.5}
.droga{color:var(--t2);font-size:13px}
#okno{width:100%;flex:1;display:flex}#okno iframe{flex:1;border:0;min-height:calc(100vh - 8px)}
"""

_SKRYPT = """
const D = __DANE__, T = D.t, $ = (id) => document.getElementById(id);
const karta = document.querySelector('main'), okno = $('okno'), guziki = [...document.querySelectorAll('[data-poczta]')];
let logowanie = '', koniec = false;
function pokaz(tekst) { okno.hidden = true; okno.replaceChildren(); karta.hidden = false; if (tekst) $('tekst').textContent = tekst; }
function stan(d) {
  if (koniec) return;
  if (d.stan === 'zrobione' || d.stan === 'anulowane' || d.stan === 'wygaslo' || d.stan === 'nie_ma') {
    koniec = true;
    const ok = d.stan === 'zrobione';
    pokaz(ok ? T.gotowe_dalej : T.koniec_dalej);
    $('tytul').textContent = ok ? T.gotowe : T.koniec;
    $('guziki').replaceChildren();
    document.querySelector('.potem')?.remove();
  } else if (logowanie && (d.blad || (d.logowanie && d.logowanie !== 'czeka'))) {
    // Po „Gotowe” serwer jeszcze sprawdza skrzynkę: bez błędu pokazujemy przyciski, a następne pytanie pokaże wynik.
    logowanie = '';
    guziki.forEach((g) => { g.disabled = false; });
    pokaz(d.blad || T.poczta);
  }
}
async function pytaj() {
  try {
    const r = await fetch(D.stan + (logowanie ? '?logowanie=' + encodeURIComponent(logowanie) : ''), { cache: 'no-store' });
    stan(await r.json());
  } catch { /* Kamil chwilowo nie odpowiada: spróbujemy za chwilę */ }
}
async function petla() { await pytaj(); if (!koniec) setTimeout(petla, 2000); }
guziki.forEach((g) => g.addEventListener('click', async () => {
  guziki.forEach((x) => { x.disabled = true; });
  $('tekst').textContent = T.czekam;
  let d = {};
  try {
    const r = await fetch(D.poczta, { method: 'POST', headers: { 'content-type': 'application/json', 'x-polacz': '1' },
      body: JSON.stringify({ usluga: g.dataset.poczta }) });
    d = await r.json();
  } catch { d = { blad: T.problem }; }
  if (d.okno) {
    logowanie = d.logowanie;
    const f = document.createElement('iframe');
    f.src = d.okno; f.title = g.textContent;
    okno.replaceChildren(f); okno.hidden = false; karta.hidden = true;
    return;
  }
  guziki.forEach((x) => { x.disabled = false; });
  $('tekst').textContent = d.blad || T.poczta;
  stan(d);
}));
addEventListener('message', (e) => { if (e.origin === location.origin && e.data && e.data.podgladKamila) pytaj(); });
petla();
"""
