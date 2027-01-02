"""„Przejmij przeglądarkę”: podgląd na żywo karty, na której Kamil prosi człowieka o pomoc (logowanie, kod, captcha…).

Gdy Kamil trafi na logowanie, prosi narzędziem przegladarka_pokaz_czlowiekowi (uwaga.py). Pod odpowiedzią w Slacku,
Teams i aplikacji jest wtedy przycisk „Przejmij przeglądarkę”. Otwiera on tę stronę: człowiek widzi kartę Kamila na
żywo, klika i pisze na niej jak na zwykłej stronie, a po zalogowaniu klika „Gotowe”. Kamil wraca wtedy do tego samego
zlecenia (ten sam mechanizm co „Gotowe” na karcie „Wymaga uwagi”).

Bezpieczeństwo:
- Bilet podglądu to losowe 32 bajty, osobny dla każdej prośby. Działa tylko, póki prośba czeka (najwyżej 15 minut).
- Pierwsza przeglądarka, która otworzy link, dostaje ciasteczko i tylko ona może dalej oglądać i klikać. Ktoś, kto
  zobaczy link później (np. w kanale), dostaje „już przejęte”.
- Strona i jej trasy działają tylko z tego komputera (serwer Kamila słucha na 127.0.0.1). Gdy Kamil działa na serwerze,
  te same zasady ma podgląd na telefonie albo w przeglądarce człowieka, zaszyfrowany kluczem pary (zdalnie.py).
- Obraz karty i ruchy człowieka idą tylko między tą stroną a przeglądarką Kamila. Model ich nie dostaje, nic nie
  trafia do logów ani do czatu. Kamil do końca prośby nie klika na tej karcie (pilnuje tego most aplikacji).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from openkamil import uwaga
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

SCIEZKA = "/przegladarka/na-zywo"
CIASTKO = "ok_podglad"
WAZNOSC_S = uwaga.WAZNOSC_S
KLAWISZE = (
    "Enter",
    "Tab",
    "Backspace",
    "Delete",
    "Escape",
    "ArrowLeft",
    "ArrowUp",
    "ArrowRight",
    "ArrowDown",
    "Home",
    "End",
    "PageUp",
    "PageDown",
)

router = APIRouter(include_in_schema=False)


class BladPodgladu(Exception):
    """Podgląd jest niedostępny; tekst jest dla człowieka. `koniec`: ponawianie nic nie da (prośba zamknięta, zajęta)."""

    def __init__(self, tekst: str, *, koniec: bool = False):
        super().__init__(tu(tekst))
        self.koniec = koniec


@dataclass
class Podglad:
    bilet: str
    prosba: str  # id prośby (przejęcia w moście aplikacji)
    utworzono: float
    ciastko: str | None = None  # skrót ciasteczka przeglądarki (albo id telefonu), która przejęła jako pierwsza


_podglady: dict[str, Podglad] = {}
_blokada = threading.Lock()


def bilet(id_prosby: str, *, nowy: bool = False) -> str:
    """Bilet podglądu tej prośby (jeden na prośbę: ponowna karta na czacie daje ten sam link). `nowy`: poprzedni
    przestaje działać, także ten już przejęty (osoba przechodzi na inne urządzenie)."""
    with _blokada:
        _sprzataj()
        if nowy:
            for k in [k for k, p in _podglady.items() if p.prosba == id_prosby]:
                del _podglady[k]
        for p in _podglady.values():
            if p.prosba == id_prosby:
                return p.bilet
        b = secrets.token_urlsafe(32)
        _podglady[b] = Podglad(b, id_prosby, time.time())
        return b


def adres(id_prosby: str) -> str | None:
    """Link „Przejmij przeglądarkę” dla prośby; None, gdy serwer nie zna swojego adresu albo prośba już nie czeka."""
    from openkamil import narzedzia
    from openkamil.config import ustawienia
    from openkamil.przegladarka import goscie, zdalnie

    p = uwaga.prosba(id_prosby)
    # Link dostaje tylko ta osoba, po kliknięciu (Telefony.wpusc), a gdzie się tak nie da, nie ma go wcale.
    if p is not None and (goscie.wejdzie(p) or goscie.bez_wejscia(p)):
        return None
    if zdalnie.bez_ekranu():  # człowiek otwiera Kamila u siebie; część po # nie trafia na żaden serwer
        if p is None or p.stan != uwaga.CZEKA or not p.z_przegladarki:
            return None
        return f"{ustawienia().strona_telefonu}#przejmij={bilet(id_prosby)}"
    baza = narzedzia._adres  # noqa: SLF001 - adres tego serwera ustawia __main__
    if not baza or p is None or p.stan != uwaga.CZEKA or not p.z_przegladarki:
        return None
    return f"{baza}{SCIEZKA}/{bilet(id_prosby)}"


def _sprzataj() -> None:
    granica = time.time() - WAZNOSC_S
    for k in [k for k, p in _podglady.items() if p.utworzono < granica]:
        del _podglady[k]


def _skrot(ciastko: str) -> str:
    return hashlib.sha256(ciastko.encode()).hexdigest()


def znajdz(b: str) -> Podglad | None:
    with _blokada:
        _sprzataj()
        for k, p in _podglady.items():
            if hmac.compare_digest(k.encode(), b.encode()):
                return p
    return None


def _okno():  # noqa: ANN202 - OknoAplikacji albo OknoSerwera (import leniwy: narzędzia przeglądarki ciągną dużo modułów)
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    if not npz.czlowiek_przejmie():
        raise BladPodgladu("Przeglądarka Kamila działa w aplikacji OpenKamil, a aplikacja jest wyłączona.")
    b = npz._okno  # noqa: SLF001 - bez blokady narzędzi: Kamil może w tym czasie czekać na człowieka
    if b is None:
        b = npz.okno()
    if not isinstance(b, npz.Z_CZLOWIEKIEM):
        raise BladPodgladu("Przeglądarka Kamila nie jest teraz w aplikacji OpenKamil.")
    return b


def _lokalny(request: Request) -> bool:
    """Tylko z tego komputera i pod adresem lokalnym (obca strona podszyta pod 127.0.0.1 nie dostanie ciasteczka)."""
    from openkamil.ai.api import LOKALNE
    from openkamil.ai.api import _host as host_naglowka
    from openkamil.narzedzia import _lokalny as lok

    host = host_naglowka(request.headers.get("host", ""))
    return lok(request) and host in LOKALNE


NIE_DZIALA = (
    "Link jest nieważny albo prośba już się skończyła (minęło 10 minut, ktoś kliknął „Gotowe” albo „Anuluj”). "
    "Gdy Kamil dalej potrzebuje pomocy, sam poprosi jeszcze raz."
)
ZAJETE = (
    "Tę przeglądarkę ktoś już przejął w innym oknie albo na innym urządzeniu. Gdy to Ty, wróć do tamtego okna. "
    "Kamil wpuszcza do jednej prośby tylko jedną osobę."
)
NIE_WIDZE = "Nie widzę teraz przeglądarki Kamila. Próbuję dalej…"
NIE_DOSZEDL = "Ruch nie doszedł do przeglądarki Kamila. Spróbuj jeszcze raz."


# --- to samo dla strony podglądu i dla telefonu (zdalnie.py) ------------------------------------------------------------
def przejmij(b: str, kto: str) -> tuple[Podglad, uwaga.Prosba]:
    """Prośba dla urządzenia `kto`: pierwsze ją przejmuje, inne dostają „już przejęte”."""
    pd = znajdz(b)
    pr = uwaga.prosba(pd.prosba) if pd else None
    if pd is None or pr is None or pr.stan != uwaga.CZEKA:
        raise BladPodgladu(NIE_DZIALA, koniec=True)
    with _blokada:
        if pd.ciastko is None:
            pd.ciastko = _skrot(kto)
    if not hmac.compare_digest(pd.ciastko, _skrot(kto)):
        raise BladPodgladu(ZAJETE, koniec=True)
    return pd, pr


def obraz(pd: Podglad, najwyzej: int | None = None) -> dict:
    """Obraz karty ({dane, szerokosc, wysokosc, strona, do}) albo {okienko}, gdy strona o coś pyta."""
    try:
        k = _okno().klatka_przejecia(pd.prosba, *(() if najwyzej is None else (najwyzej,)))
    except Exception as e:  # noqa: BLE001 - most aplikacji: strona ma pokazać „łączę…”, nie upaść
        if _skonczona_w_oknie(pd.prosba):
            raise BladPodgladu(NIE_DZIALA, koniec=True) from None
        log.warning("podgląd na żywo: brak obrazu (%s)", type(e).__name__)
        raise BladPodgladu(NIE_WIDZE) from None
    if isinstance(k.get("okienko"), dict):  # strona pyta w okienku: człowiek odpowiada na nie w zwykłym okienku
        o = k["okienko"]
        w = {x: str(o.get(x) or "") for x in ("id", "typ", "tekst", "domyslny", "strona")}
        if o.get("typ") == "lista":  # rozwijana lista na stronie (listy_strony.py)
            w |= {"opcje": o["opcje"], "od": o["od"], "dalej": o["dalej"]}
        return {"okienko": w}
    return {
        "dane": k.get("dane") or "",
        "szerokosc": int(k.get("szerokosc") or 0),
        "wysokosc": int(k.get("wysokosc") or 0),
        "strona": _host(str(k.get("adres") or "")),
        "do": k.get("do"),
    }


def rusz(pd: Podglad, r: Ruch) -> None:
    if blad := _zly_ruch(r):
        raise BladPodgladu(blad)
    try:
        _okno().wejscie_przejecia(pd.prosba, r.model_dump(exclude_none=True))
    except BladPodgladu:
        raise
    except Exception as e:  # noqa: BLE001 - treści ruchu (np. wpisanego hasła) nie logujemy
        log.warning("podgląd na żywo: ruch nie doszedł (%s)", type(e).__name__)
        raise BladPodgladu(NIE_DOSZEDL) from None


def zakoncz(pd: Podglad, pr: uwaga.Prosba, stan_: str) -> str:
    """„Gotowe” albo „Anuluj” jak przycisk na czacie; „Gotowe” wznawia zlecenie. Zwraca zdanie dla człowieka."""
    w = uwaga.rozstrzygnij(pd.prosba, stan_, pr.kto)
    if not w.ok:
        raise BladPodgladu(w.tekst)
    with _blokada:
        _podglady.pop(pd.bilet, None)
    return w.tekst


def _zly_ruch(r: Ruch) -> str | None:
    if r.rodzaj in ("klik", "kolko") and (r.x is None or r.y is None):
        return "brak miejsca kliknięcia"
    if r.rodzaj == "tekst" and not r.tekst:
        return "pusty tekst"
    if r.rodzaj == "okienko" and not r.okienko:
        return "brak okienka"
    if r.rodzaj == "klawisz" and r.klawisz not in KLAWISZE:
        return "nieznany klawisz"
    return None


def _sprawdz(request: Request, b: str, *, nowe: bool = False) -> tuple[Podglad | None, uwaga.Prosba | None, str]:
    """(podgląd, prośba, ciasteczko do ustawienia) albo wyjątek BladPodgladu z tekstem dla człowieka."""
    if not _lokalny(request):
        raise BladPodgladu("Ten link działa tylko na komputerze, na którym pracuje Kamil.")
    pd = znajdz(b)
    pr = uwaga.prosba(pd.prosba) if pd else None
    if pd is None or pr is None or pr.stan != uwaga.CZEKA:
        raise BladPodgladu(NIE_DZIALA)
    ciastko = request.cookies.get(CIASTKO) or ""
    if pd.ciastko is None:
        if not nowe:  # ruchy i obraz tylko po otwarciu strony (ona przejmuje)
            raise BladPodgladu(ZAJETE)
        ciastko = ciastko or secrets.token_urlsafe(24)
        with _blokada:
            if pd.ciastko is None:
                pd.ciastko = _skrot(ciastko)
    if not ciastko or not hmac.compare_digest(pd.ciastko, _skrot(ciastko)):
        raise BladPodgladu(ZAJETE)
    return pd, pr, ciastko


def _naglowki() -> dict[str, str]:
    return {"cache-control": "no-store", "referrer-policy": "no-referrer", "x-content-type-options": "nosniff"}


def _blad_json(e: BladPodgladu, kod: int = 409) -> JSONResponse:
    return JSONResponse({"blad": str(e)}, status_code=kod, headers=_naglowki())


def _post_z_tej_strony(request: Request) -> bool:
    """Ruchy tylko z naszej strony: własny nagłówek wymusza na obcej stronie zapytanie wstępne, którego nie przepuścimy."""
    return request.headers.get("x-podglad") == "1"


# --- trasy -------------------------------------------------------------------------------------------------------------
@router.get(SCIEZKA + "/{b}")
def strona(request: Request, b: str) -> HTMLResponse:
    try:
        pd, pr, ciastko = _sprawdz(request, b, nowe=True)
    except BladPodgladu as e:
        return _strona_bledu(str(e))
    nonce = secrets.token_urlsafe(16)
    dane = {
        "tytul": pr.tytul,
        "opis": pr.opis,
        "do": int((pr.utworzono + 10 * 60) * 1000),
        "klawisze": list(KLAWISZE),
    }
    tresc = (
        _STRONA.replace("__NONCE__", nonce)
        .replace("__TYTUL__", html.escape(pr.tytul))
        .replace("__OPIS__", html.escape(pr.opis))
        .replace("__BARWA__", _pasek_barwy(pr.barwa))
        .replace("__DANE__", json.dumps(dane, ensure_ascii=False).replace("<", "\\u003c"))
    )
    r = HTMLResponse(
        tresc,
        headers={
            **_naglowki(),
            "content-security-policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src blob: data:; "
                "connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
            ),
        },
    )
    r.set_cookie(CIASTKO, ciastko, max_age=WAZNOSC_S, path=f"{SCIEZKA}/{pd.bilet}", httponly=True, samesite="lax")
    return r


@router.get(SCIEZKA + "/{b}/klatka")
def klatka(request: Request, b: str) -> Response:
    """Obraz karty (JPEG) z rozmiarem strony w nagłówkach. Model tego nie dostaje: to tylko dla tej strony."""
    try:
        pd, _pr, _c = _sprawdz(request, b)
    except BladPodgladu as e:
        return _blad_json(e, 410 if str(e) == NIE_DZIALA else 409)
    try:
        k = obraz(pd)
    except BladPodgladu as e:
        return _blad_json(e, 410 if e.koniec else 503)
    if "okienko" in k:
        return JSONResponse(k, headers=_naglowki())
    return Response(
        base64.b64decode(k["dane"]),
        media_type="image/jpeg",
        headers={
            **_naglowki(),
            "x-szerokosc": str(k["szerokosc"]),
            "x-wysokosc": str(k["wysokosc"]),
            "x-strona": k["strona"],
        },
    )


class Ruch(BaseModel):
    rodzaj: str = Field(pattern="^(klik|kolko|tekst|klawisz|okienko)$")
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    dy: float | None = Field(default=None, ge=-3000, le=3000)
    tekst: str | None = Field(default=None, max_length=2000)
    klawisz: str | None = Field(default=None, max_length=20)
    shift: bool = False
    okienko: str | None = Field(default=None, max_length=20)
    ok: bool | None = None


@router.post(SCIEZKA + "/{b}/ruch")
def ruch(request: Request, b: str, r: Ruch) -> JSONResponse:
    if not _post_z_tej_strony(request):
        return _blad_json(BladPodgladu("brak dostępu"), 403)
    try:
        pd, _pr, _c = _sprawdz(request, b)
    except BladPodgladu as e:
        return _blad_json(e)
    if blad := _zly_ruch(r):
        return _blad_json(BladPodgladu(blad), 422)
    try:
        rusz(pd, r)
    except BladPodgladu as e:
        return _blad_json(e, 503)
    return JSONResponse({"ok": True}, headers=_naglowki())


class Koniec(BaseModel):
    stan: str = Field(pattern=f"^({uwaga.ZROBIONE}|{uwaga.ANULOWANE})$")


@router.post(SCIEZKA + "/{b}/koniec")
def koniec(request: Request, b: str, k: Koniec) -> JSONResponse:
    """„Gotowe” albo „Anuluj” z podglądu: zamyka prośbę jak przycisk na czacie, a „Gotowe” wznawia zlecenie."""
    if not _post_z_tej_strony(request):
        return _blad_json(BladPodgladu("brak dostępu"), 403)
    try:
        pd, pr, _c = _sprawdz(request, b)
        tekst = zakoncz(pd, pr, k.stan)
    except BladPodgladu as e:
        return _blad_json(e)
    return JSONResponse({"ok": True, "stan": k.stan, "tekst": tekst}, headers=_naglowki())


def _skonczona_w_oknie(id_prosby: str) -> bool:
    """Prośbę zamknięto w samym oknie (pasek „Gotowe”/„Anuluj”) albo minęło 10 minut: domykamy ją też tutaj."""
    try:
        s = _okno().stan_przejecia(id_prosby)
    except Exception:  # noqa: BLE001 - aplikacja nie odpowiada: to nie znaczy, że prośba się skończyła
        return False
    if s == uwaga.CZEKA:
        return False
    uwaga.sprawdz_teraz()  # karta na czacie się odświeży, a „Gotowe” wznowi zlecenie (także to z rozmowy w aplikacji)
    p = uwaga.prosba(id_prosby)
    if p is not None and p.stan == uwaga.CZEKA:
        uwaga.zakonczona(id_prosby, s)  # Kamil jeszcze pracuje i sam doczeka końca w narzędziu
    with _blokada:
        for k in [k for k, p in _podglady.items() if p.prosba == id_prosby]:
            del _podglady[k]
    return True


def stan(id_prosby: str) -> str:
    """Stan prośby z uwzględnieniem okna: czeka | zrobione | anulowane | wygaslo | nie_ma."""
    p = uwaga.prosba(id_prosby)
    if p is None:
        return "nie_ma"
    if p.stan == uwaga.CZEKA and p.z_przegladarki and _skonczona_w_oknie(id_prosby):
        p = uwaga.prosba(id_prosby) or p
    return p.stan


def sciezka(id_prosby: str) -> str | None:
    """Względny link podglądu (okno aplikacji ma ten sam adres co serwer)."""
    p = uwaga.prosba(id_prosby)
    if p is None or p.stan != uwaga.CZEKA or not p.z_przegladarki:
        return None
    return f"{SCIEZKA}/{bilet(id_prosby)}"


def _host(adres: str) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(adres).hostname or ""
    except ValueError:
        return ""


def _pasek_barwy(barwa: str) -> str:
    """Kolor przeglądarki nad stroną, żeby było widać, na którym koncie się pracuje. Jedna przeglądarka: nic."""
    return f'<div class="barwa" style="background:{barwa}"></div>' if re.fullmatch(r"#[0-9a-f]{6}", barwa) else ""


def _strona_bledu(tekst: str) -> HTMLResponse:
    from openkamil.przegladarka.narzedzia_przegladarki import _strona as strona_info

    return strona_info("Podgląd przeglądarki Kamila jest niedostępny", tekst, ok=False, kod=410)


# Strona podglądu. Bez zewnętrznych zasobów; skrypt z jednorazowym nonce. Napisy po polsku, prosto.
_STRONA = """<!doctype html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Przeglądarka Kamila · OpenKamil</title>
<style>
:root{color-scheme:light dark;--bg:#f7f7f8;--k:#fff;--t:#0d0d0d;--t2:#5d5d66;--l:#e6e6ea;--a:#2340e8;--at:#fff;
--z:#e9ecfd;--e:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#151517;--k:#1f1f22;--t:#ececf1;--t2:#a1a1aa;--l:#2e2e33;--a:#8d9bff;
--at:#0d0d0d;--z:#262b4d;--e:#ff8a80}}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;display:flex;flex-direction:column;background:var(--bg);color:var(--t);
font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
header{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;padding:12px 16px;background:var(--k);
border-bottom:1px solid var(--l)}
.co{flex:1 1 320px;min-width:0}.co h1{margin:0;font-size:16px;font-weight:600}
.co p{margin:2px 0 0;color:var(--t2);font-size:13px}
.przyciski{display:flex;gap:8px}
button{font:inherit;border-radius:10px;padding:8px 16px;border:1px solid var(--l);background:var(--k);color:var(--t);
cursor:pointer}button:focus-visible{outline:2px solid var(--a);outline-offset:2px}
button.glowny{background:var(--a);border-color:var(--a);color:var(--at);font-weight:600}
button:disabled{opacity:.5;cursor:default}
.pasek{display:flex;gap:8px;align-items:center;padding:6px 16px;font-size:13px;color:var(--t2);
border-bottom:1px solid var(--l);background:var(--k)}
.pasek .strona{font-weight:600;color:var(--t);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pasek .stan{margin-left:auto;white-space:nowrap}
main{flex:1;min-height:0;overflow:auto;display:flex;justify-content:center;align-items:flex-start;padding:12px}
#ekran{position:relative;outline:none;border:1px solid var(--l);border-radius:8px;overflow:hidden;background:#fff;
max-width:100%;cursor:pointer}
#ekran:focus-visible{outline:2px solid var(--a);outline-offset:2px}
#obraz{display:block;max-width:100%;height:auto;user-select:none;-webkit-user-drag:none}
#czekaj{padding:48px 24px;color:#5d5d66;text-align:center;min-width:280px}
.pisz{display:flex;gap:8px;padding:8px 16px;border-top:1px solid var(--l);background:var(--k)}
.pisz input{flex:1;min-width:0;font:inherit;padding:8px 10px;border-radius:10px;border:1px solid var(--l);
background:var(--bg);color:var(--t)}
.koniec{flex:1;display:grid;place-items:center;padding:24px;text-align:center}
.koniec div{max-width:420px;background:var(--k);border:1px solid var(--l);border-radius:16px;padding:28px}
.koniec h2{margin:0 0 8px;font-size:19px}.koniec p{margin:0;color:var(--t2)}
.blad{color:var(--e)}
.barwa{height:4px;flex:none}
</style></head><body>__BARWA__
<header><div class="co"><h1>__TYTUL__</h1>
<p>__OPIS__ Klikaj i pisz na stronie poniżej jak zwykle. Kamil czeka i nic tu nie klika; tego, co wpiszesz, nie widzi
w czacie.</p></div>
<div class="przyciski"><button id="anuluj" type="button">Anuluj</button>
<button id="gotowe" class="glowny" type="button" disabled>Gotowe</button></div></header>
<div class="pasek"><span class="strona" id="strona">Łączę z przeglądarką Kamila…</span>
<span class="stan" id="stan" aria-live="polite"></span></div>
<main id="glowna"><div id="ekran" tabindex="0" role="application"
aria-label="Strona w przeglądarce Kamila. Kliknij, żeby pisać."><div id="czekaj">Łączę z przeglądarką Kamila…</div>
<img id="obraz" alt="" hidden></div></main>
<form class="pisz" id="pisz"><input id="tekst" autocomplete="off" autocapitalize="off" spellcheck="false"
placeholder="Albo wpisz tu tekst i naciśnij Wyślij (np. na telefonie)" aria-label="Tekst do wpisania na stronie">
<button type="submit">Wyślij</button></form>
<script nonce="__NONCE__">
const DANE = __DANE__;
const baza = location.pathname.replace(/\\/$/, '');
const $ = (id) => document.getElementById(id);
const ekran = $('ekran'), obraz = $('obraz');
let rozmiar = { w: 0, h: 0 }, zamkniete = false, kolejka = Promise.resolve(), odswiez = null, bufor = '', zegarBufora = null;

function stan(t, blad) { $('stan').textContent = t || ''; $('stan').className = 'stan' + (blad ? ' blad' : ''); }

async function wyslij(sciezka, dane) {
  const r = await fetch(baza + sciezka, { method: 'POST', headers: { 'content-type': 'application/json', 'x-podglad': '1' },
    body: JSON.stringify(dane), credentials: 'same-origin' });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.blad || 'Coś poszło nie tak.'), { kod: r.status });
  return j;
}

function ruch(dane) {
  kolejka = kolejka.then(() => wyslij('/ruch', dane)).then(() => { stan(''); teraz(); }).catch((e) => {
    if (e.kod === 409 || e.kod === 410) return koniec(null, e.message);
    stan(e.message, true);
  });
}

function wyslijBufor() { if (bufor) { const t = bufor; bufor = ''; ruch({ rodzaj: 'tekst', tekst: t }); } }

// Okienko strony (pytanie, pole, komunikat): pokazujemy je tak, jak zrobiłaby to przeglądarka tej osoby.
let ostatnieOkienko = '';
async function okienko(o) {
  if (o.id && o.id === ostatnieOkienko) return;
  ostatnieOkienko = o.id;
  const tekst = o.typ === 'wyjscie' ? 'Opuścić tę stronę? Zmiany, których nie zapisano, mogą zniknąć.' : o.tekst;
  const tresc = (o.strona ? o.strona + ':\\n\\n' : '') + tekst;
  if (o.typ === 'komunikat') return alert(tresc);
  const wpis = o.typ === 'pole' ? prompt(tresc, o.domyslny) : null;
  const ok = o.typ === 'pole' ? wpis !== null : confirm(tresc);
  ruch({ rodzaj: 'okienko', okienko: o.id, ok, tekst: (wpis || '').slice(0, 1000) });
}

let klatkaTrwa = false;
async function klatka() {
  if (zamkniete || klatkaTrwa) return;
  klatkaTrwa = true;
  try {
    const r = await fetch(baza + '/klatka', { cache: 'no-store', credentials: 'same-origin' });
    if (r.status === 410 || r.status === 409) {
      const j = await r.json().catch(() => ({}));
      return koniec(null, j.blad);
    }
    if (!r.ok) { stan('Nie widzę teraz przeglądarki Kamila. Próbuję dalej…', true); return; }
    if ((r.headers.get('content-type') || '').includes('json')) return void okienko((await r.json()).okienko);
    rozmiar = { w: +r.headers.get('x-szerokosc') || 0, h: +r.headers.get('x-wysokosc') || 0 };
    const url = URL.createObjectURL(await r.blob());
    const stary = obraz.src;
    obraz.src = url;
    if (stary) URL.revokeObjectURL(stary);
    if (obraz.hidden) { obraz.hidden = false; $('czekaj').remove(); $('gotowe').disabled = false; ekran.focus(); }
    $('strona').textContent = r.headers.get('x-strona') || 'Strona Kamila';
    if ($('stan').textContent.startsWith('Nie widzę')) stan('');
  } catch { stan('Nie widzę teraz przeglądarki Kamila. Próbuję dalej…', true); }
  finally { klatkaTrwa = false; }
}

function teraz() { clearTimeout(odswiez); klatka().finally(petla); }
function petla() { clearTimeout(odswiez); if (!zamkniete) odswiez = setTimeout(() => klatka().finally(petla), document.hidden ? 2000 : 400); }

function miejsce(e) {
  const b = obraz.getBoundingClientRect();
  return { x: Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), y: Math.min(1, Math.max(0, (e.clientY - b.top) / b.height)) };
}

obraz.addEventListener('click', (e) => { ekran.focus(); wyslijBufor(); ruch({ rodzaj: 'klik', ...miejsce(e) }); });
ekran.addEventListener('wheel', (e) => { if (obraz.hidden) return; e.preventDefault(); wyslijBufor(); ruch({ rodzaj: 'kolko', ...miejsce(e), dy: Math.max(-3000, Math.min(3000, e.deltaY)) }); }, { passive: false });
ekran.addEventListener('keydown', (e) => {
  if (zamkniete || e.isComposing) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return; // wklejanie obsługuje zdarzenie paste
  if (DANE.klawisze.includes(e.key)) { e.preventDefault(); wyslijBufor(); ruch({ rodzaj: 'klawisz', klawisz: e.key, shift: e.shiftKey }); return; }
  if (e.key.length === 1) { e.preventDefault(); bufor += e.key; clearTimeout(zegarBufora); zegarBufora = setTimeout(wyslijBufor, 60); }
});
ekran.addEventListener('paste', (e) => {
  const t = (e.clipboardData && e.clipboardData.getData('text')) || '';
  if (t) { e.preventDefault(); wyslijBufor(); ruch({ rodzaj: 'tekst', tekst: t.slice(0, 2000) }); }
});
$('pisz').addEventListener('submit', (e) => {
  e.preventDefault();
  const t = $('tekst').value;
  if (t) { ruch({ rodzaj: 'tekst', tekst: t.slice(0, 2000) }); $('tekst').value = ''; }
});

function koniec(st, tekst) {
  if (zamkniete) return;
  zamkniete = true;
  clearTimeout(odswiez);
  const h = st === 'zrobione' ? 'Dzięki! Kamil wraca do pracy' : st === 'anulowane' ? 'Anulowano' : 'Prośba się skończyła';
  const p = st === 'zrobione' ? 'Kamil dokańcza zlecenie w tej samej rozmowie. To okno możesz zamknąć.'
    : st === 'anulowane' ? 'Kamil napisze, czego mu brakuje. To okno możesz zamknąć.'
    : (tekst || 'Gdy Kamil dalej potrzebuje pomocy, sam poprosi jeszcze raz.');
  document.body.replaceChildren();
  const m = document.createElement('main'); m.className = 'koniec';
  const d = document.createElement('div'), h2 = document.createElement('h2'), pp = document.createElement('p');
  h2.textContent = h; pp.textContent = p; d.append(h2, pp); m.append(d); document.body.append(m);
  try { if (window.parent !== window) window.parent.postMessage({ podgladKamila: st || 'koniec' }, location.origin); } catch {}
}

async function zakoncz(st) {
  $('gotowe').disabled = $('anuluj').disabled = true;
  wyslijBufor();
  try { await kolejka; const j = await wyslij('/koniec', { stan: st }); koniec(j.stan); }
  catch (e) { if (e.kod === 409 || e.kod === 410) return koniec(null, e.message); stan(e.message, true); $('gotowe').disabled = $('anuluj').disabled = false; }
}
$('gotowe').addEventListener('click', () => zakoncz('zrobione'));
$('anuluj').addEventListener('click', () => zakoncz('anulowane'));
document.addEventListener('visibilitychange', () => { if (!document.hidden) teraz(); });
teraz();
</script></body></html>"""
