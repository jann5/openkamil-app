"""Adres projektu w przeglądarce: http://<id projektu>.localhost:<port>, tylko na tym komputerze.

Każdy projekt ma własną nazwę, więc dla przeglądarki jest osobną stroną: nie widzi ciasteczek ani okna OpenKamil, a dwa
projekty nie widzą siebie nawzajem. Bramka:
- oddaje gotowe pliki strony albo przekazuje ruch do programu projektu (serwer.py) i budzi go, gdy śpi;
- obsługuje `/api/dane/…` (dane.py), tak samo jak strona wystawiona pod linkiem;
- dokłada do każdej strony CSP: strona nie sięgnie do OpenKamil ani innych programów na tym komputerze;
- dokłada mały skrypt, który zbiera błędy strony (wyjątki, nieudane pobrania, wpisy konsoli). Czyta je Kamil.

Pod `<id>--proba.localhost` jest kopia do prób, na której Kamil sprawdza swoją pracę, a pod `<id>.localhost` wersja ludzi
z ich wpisami (wersje.py). Gdy wersja ludzi jest właśnie podmieniana, zapytania chwilę czekają, zamiast dostać błąd.

Adresy działają od startu OpenKamil (`przy_starcie`), a sam program wstaje dopiero przy wejściu: człowiek widzi wtedy
„Uruchamiam”, a strona otwiera się sama. Porty adresów trzyma nasluch.py.

Ścieżki `/_kamil/` są nasze. Jedno połączenie to jedno zapytanie, dzięki temu WebSocket i strumienie idą bez rozbierania.
"""

from __future__ import annotations

import html
import http.client
import json
import logging
import re
import socket
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from openkamil.pamiec import BladPamieci
from openkamil.projekty import dane, nasluch, pliki, rejestr, serwer, wersje
from openkamil.projekty.rejestr import Projekt, Ustawienia

log = logging.getLogger(__name__)

NASZE = "/_kamil/"
MAX_BLEDOW = 100
MAX_ZGLOSZENIE = 16 * 1024
MAX_POCZATEK = 256 * 1024  # w tylu bajtach strony szukamy <head>
KAWALEK = 64 * 1024
PODMIANA_S = 90  # tyle zapytanie czeka, aż nowa wersja wstanie
SZYBKO_S = 1.5  # program, który wstanie w tyle, otwiera się od razu, bez strony „Uruchamiam”
CZEKANIE_S = 300  # tyle najdłużej milczy program, zanim uznamy połączenie za martwe
TYPY = {
    "html": "text/html; charset=utf-8",
    "htm": "text/html; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "mjs": "text/javascript; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "map": "application/json; charset=utf-8",
    "webmanifest": "application/manifest+json; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "md": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "xml": "application/xml; charset=utf-8",
    "pdf": "application/pdf",
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "avif": "image/avif",
    "ico": "image/x-icon",
    "woff": "font/woff",
    "woff2": "font/woff2",
    "ttf": "font/ttf",
    "wasm": "application/wasm",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "mp4": "video/mp4",
    "webm": "video/webm",
}

# Zbiera to, co człowiek zobaczyłby w konsoli przeglądarki. Zgłoszenia idą razem co chwilę, a ramka w oknie OpenKamil
# dostaje je osobno (RamkaPodgladu.tsx).
_SKRYPT = r"""(() => {
  if (window.__kamilBledy) return;
  window.__kamilBledy = true;
  let czeka = [], zegar = 0, razem = 0;
  const wyslij = () => {
    zegar = 0;
    const paczka = czeka.splice(0);
    if (!paczka.length) return;
    const tresc = JSON.stringify({ strona: location.pathname, bledy: paczka });
    if (!(navigator.sendBeacon && navigator.sendBeacon('/_kamil/bledy', tresc)))
      fetch('/_kamil/bledy', { method: 'POST', body: tresc, keepalive: true }).catch(() => {});
  };
  const zglos = (rodzaj, tekst) => {
    if (++razem > 200) return;
    tekst = String(tekst).slice(0, 1500);
    czeka.push({ rodzaj, tekst });
    if (!zegar) zegar = setTimeout(wyslij, 150);
    if (window.parent !== window) window.parent.postMessage({ typ: 'blad', tekst }, '*');
  };
  const opis = (x) => {
    if (x instanceof Error) return x.stack && x.stack.includes(x.message) ? x.stack : `${x.name}: ${x.message}\n${x.stack || ''}`;
    if (typeof x === 'object' && x) { try { return JSON.stringify(x); } catch { return String(x); } }
    return String(x);
  };
  addEventListener('error', (e) => {
    if (e instanceof ErrorEvent) {
      zglos('wyjątek', e.error ? opis(e.error) : `${e.message} (${e.filename}:${e.lineno})`);
    } else if (e.target && e.target !== window) {
      const adres = e.target.src || e.target.href;
      if (adres) zglos('pobranie', `nie wczytał się <${e.target.localName}> ${adres}`);
    }
  }, true);
  addEventListener('unhandledrejection', (e) => zglos('wyjątek', 'nieobsłużony błąd w Promise: ' + opis(e.reason)));
  addEventListener('securitypolicyviolation', (e) => {
    if (e.disposition === 'enforce') zglos('zablokowane', `${e.effectiveDirective}: ${e.blockedURI}`);
  });
  for (const [co, rodzaj] of [['error', 'konsola'], ['warn', 'ostrzeżenie']]) {
    const stare = console[co];
    console[co] = function (...a) {
      try { zglos(rodzaj, a.map(opis).join(' ')); } catch {}
      return stare.apply(this, a);
    };
  }
  addEventListener('pagehide', wyslij);
  // W ramce okna OpenKamil link do innej strony otwiera zwykła przeglądarka, a podgląd zostaje na miejscu.
  if (window.parent !== window) addEventListener('click', (e) => {
    const l = e.composedPath().find((x) => x.localName === 'a' && x.href);
    if (l && /^https?:/.test(l.protocol) && l.origin !== location.origin && !l.target) l.target = '_blank';
  }, true);
})();
"""
# Kopia do prób wygląda jak prawdziwa strona, więc w rogu ma podpis. Nie zasłania klikania.
_PODPIS = r"""
if (window.parent === window) try {
  const s = new CSSStyleSheet();
  s.replaceSync(`html::after{content:"Kopia do prób · test copy";position:fixed;left:8px;bottom:8px;z-index:2147483647;
    padding:3px 8px;border-radius:6px;background:#1f2937;color:#fff;font:12px/1.4 system-ui,sans-serif;opacity:.75;
    pointer-events:none}`);
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, s];
} catch {}
"""
# Ta strona zostaje, dopóki program nie odpowie, i wczytuje się od nowa pod tym samym adresem. Gdy OpenKamil jest w tej
# chwili zamykany, czeka dalej.
_URUCHAMIAM = """<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{tytul}</title><style>:root{color-scheme:light dark}body{font:16px/1.5 system-ui,sans-serif;max-width:32rem;
margin:18vh auto;padding:0 1.5rem}h1{font-size:1.3rem;margin:0 0 .4rem}p{margin:0}section+section{margin-top:1.6rem;
opacity:.65}i{display:block;width:22px;height:22px;margin-bottom:1rem;border-radius:50%;border:3px solid;opacity:.6;
border-right-color:transparent;animation:o 1s linear infinite}@keyframes o{to{transform:rotate(1turn)}}
@media(prefers-reduced-motion:reduce){i{animation:none}}</style><noscript><meta http-equiv="refresh" content="2"></noscript>
<i></i><section role="status"><h1>Uruchamiam „{tytul}”</h1><p>Zwykle trwa to kilka sekund. Strona otworzy się sama.</p>
</section><section lang="en"><h1>Starting “{tytul}”</h1><p>This usually takes a few seconds. The page will open by itself.</p>
</section><script>(async () => {
  for (;;) {
    await new Promise((r) => setTimeout(r, 400));
    try {
      const o = await fetch('/_kamil/start', { cache: 'no-store' });
      if (!(await o.json()).czeka) return location.reload();
    } catch {}
  }
})()</script></html>"""
_ZNACZNIK = b'<script src="/_kamil/bledy.js"></script>'


# --- błędy strony -----------------------------------------------------------------------------------------------------
@dataclass
class Wpis:
    rodzaj: str
    tekst: str
    strona: str
    czas: float = field(default_factory=time.time)
    ile: int = 1


_bledy: dict[str, OrderedDict[tuple[str, str], Wpis]] = {}
_bledy_blokada = threading.Lock()


def zapisz_blad(id_: str, rodzaj: str, tekst: str, strona: str = "") -> None:
    tekst = " ".join(tekst.split()) if rodzaj == "serwer" else tekst.strip()
    with _bledy_blokada:
        b = _bledy.setdefault(id_, OrderedDict())
        if (jest := b.pop((rodzaj, tekst), None)) is not None:
            jest.ile += 1
            jest.czas = time.time()
            b[rodzaj, tekst] = jest
            return
        b[rodzaj, tekst] = Wpis(rodzaj, tekst[:1500], strona[:200])
        while len(b) > MAX_BLEDOW:
            b.popitem(last=False)


def bledy(id_: str) -> list[Wpis]:
    with _bledy_blokada:
        return list(_bledy.get(id_, {}).values())


def zapomnij_bledy(id_: str) -> None:
    with _bledy_blokada:
        _bledy.pop(id_, None)


# --- adres ------------------------------------------------------------------------------------------------------------
def port() -> int:
    """Port, pod którym adresy projektów teraz działają; pierwsze wołanie uruchamia bramkę."""
    return nasluch.port(_Zapytanie)


def adres(p: Projekt) -> str:
    return f"http://{p.id}.localhost:{port()}/"


def przy_starcie() -> None:
    """Razem z OpenKamil: to, co człowiek ma otwarte albo w zakładkach, działa od razu, a nie dopiero, gdy użyje przycisku."""
    try:
        if rejestr.wszystkie():
            port()
    except Exception:
        log.exception("adresy projektów")  # reszta OpenKamil ma ruszyć, a adresy spróbują jeszcze raz przy użyciu


def zmiana_adresu(p: Projekt) -> str:
    """Zdanie dla Kamila, gdy stały port jest zajęty; "" gdy adres jest ten sam co zawsze."""
    teraz = adres(p)
    if (stary := nasluch.zajety()) is None:
        return ""
    return (
        f"Stały port tego adresu ({stary}) zajął inny program, więc strona działa na razie pod {teraz}, a dawna zakładka "
        "się nie otworzy. Powiedz o tym człowiekowi i daj mu nowy link. Gdy port się zwolni, dawny adres sam wróci."
    )


def zamknij() -> None:
    nasluch.zamknij()


def projekt_z_adresu(url: str) -> Projekt | None:
    """Projekt, którego strona jest pod tym adresem: kopia do prób (`wersje.czy_proba(x.id)`) albo wersja ludzi."""
    try:
        u = urlsplit(url)
        if not nasluch.nasz(u.port):
            return None
    except ValueError:
        return None
    nazwa = (u.hostname or "").removesuffix(".localhost")
    return wersje.z_adresu(nazwa)


# --- odpowiedzi -------------------------------------------------------------------------------------------------------
def csp(p: Projekt, u: Ustawienia | None, port_: int) -> str:
    """Strona rozmawia ze sobą i z internetem, nigdy z innym adresem tego komputera. Strona bez własnego programu łączy
    się tylko z adresami z „laczy_z”: pod linkiem ma tak samo, więc brak wyjdzie od razu, a nie po wystawieniu."""
    swoj = f"'self' ws://{p.id}.localhost:{port_}"
    siec = "https: wss:"
    if u is not None and u.rodzaj == "strona":
        siec = " ".join(u.laczy_z)
    return "; ".join(
        (
            "default-src 'self' https: data: blob: 'unsafe-inline' 'unsafe-eval'",
            f"connect-src {swoj} data: blob: {siec}".rstrip(),
            "form-action 'self' https:",
            "frame-ancestors 'self' http://127.0.0.1:* http://localhost:*",
        )
    )


def wstaw_skrypt(poczatek: bytes) -> bytes:
    """Nasz skrypt jako pierwszy w <head>, żeby złapał także błędy z pierwszych skryptów strony."""
    for wzor in (rb"<head(?:\s[^>]*)?>", rb"<html(?:\s[^>]*)?>", rb"<!doctype[^>]*>"):
        if (m := re.search(wzor, poczatek, re.I)) is not None:
            return poczatek[: m.end()] + _ZNACZNIK + poczatek[m.end() :]
    return _ZNACZNIK + poczatek


def _zakres(naglowek: str | None, rozmiar: int) -> tuple[int, int] | None:
    """„Range: bytes=…” → (od, do włącznie). Bez tego nie da się przewijać filmu na stronie."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (naglowek or "").strip())
    if m is None or not (m[1] or m[2]) or not rozmiar:
        return None
    if not m[1]:
        return max(0, rozmiar - int(m[2])), rozmiar - 1
    od, do = int(m[1]), min(int(m[2]) if m[2] else rozmiar - 1, rozmiar - 1)
    return (od, do) if od <= do else None


class _Zapytanie(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OpenKamil"
    sys_version = ""
    timeout = 60  # przeglądarka otwiera połączenia na zapas; puste nie trzymają wątku bez końca
    projekt: Projekt
    ustawienia_: Ustawienia | None

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401
        pass

    def __getattr__(self, nazwa: str) -> Any:  # noqa: ANN401
        if nazwa.startswith("do_"):  # każda metoda HTTP, także te, których używa tylko program projektu
            return self._obsluz
        raise AttributeError(nazwa)

    # --- wspólne
    def _obsluz(self) -> None:
        self.close_connection = True
        self.ustawienia_ = None
        host, _, port_ = (self.headers.get("Host") or "").lower().rpartition(":")
        id_ = host.removesuffix(".localhost") if host.endswith(".localhost") else ""
        if self.path.startswith(NASZE + "start"):  # pyta o to strona „Uruchamiam”: odpowiedź ma być od razu
            czeka = wersje.zmieniany(id_) or serwer.wstaje(id_)
            return self._wyslij(200, TYPY["json"], json.dumps({"czeka": czeka}).encode())
        gotowy = self._po_podmianie(id_, SZYBKO_S if self._wchodzi_czlowiek() else PODMIANA_S)
        p = wersje.z_adresu(id_) if id_ else None
        # Nazwa w adresie to klucz do projektu. Obca strona, która skieruje swoją domenę na 127.0.0.1, nic nie dostanie.
        if p is None or port_ != str(self.server.server_address[1]):
            if wersje.czy_proba(id_) and rejestr.po_id(wersje.id_projektu(id_)) is not None:
                return self._tekst(404, "Tej kopii do prób już nie ma: projekt_uruchom zrobi nową.")
            return self._tekst(404, "Nie ma takiego projektu.")
        self.projekt = p
        if not gotowy:
            if self._wchodzi_czlowiek():
                return self._strona_startu()
            return self._tekst(503, "Strona właśnie dostaje nową wersję. Odśwież za chwilę.")
        try:
            self.ustawienia_ = u = rejestr.ustawienia_projektu(p)
        except BladPamieci as e:
            return self._strona_bledu(500, "Projekt ma błąd w ustawieniach", str(e))
        u_ = urlsplit("http://x" + self.path if self.path.startswith("/") else self.path)
        sciezka = unquote(u_.path)
        if sciezka.startswith(NASZE):
            return self._nasze(sciezka)
        if (sciezka == dane.DROGA or sciezka.startswith(dane.DROGA + "/")) and (u.zbiory or u.rodzaj == "strona"):
            return self._dane(sciezka, u_.query)
        if u.rodzaj == "aplikacja":
            return self._program()
        if self.command not in ("GET", "HEAD"):
            return self._tekst(405, "Ta strona to same pliki: przyjmuje tylko GET.")
        return self._plik(sciezka, u_.query)

    @staticmethod
    def _po_podmianie(id_: str, czas_s: float) -> bool:
        """Czeka, aż skończy się podmiana wersji ludzi: zapisany w tej chwili wpis trafi już do nowej."""
        koniec = time.monotonic() + czas_s
        while wersje.zmieniany(id_):
            if time.monotonic() > koniec:
                return False
            time.sleep(0.05)
        return True

    def _wchodzi_czlowiek(self) -> bool:
        """Otwarcie strony w przeglądarce, a nie jej zapytanie o dane ani sprawdzenie programem."""
        jak = self.headers.get("Sec-Fetch-Mode")
        if jak is None and "Mozilla/" in self.headers.get("User-Agent", ""):  # starsze przeglądarki tego nie mówią
            jak = "navigate" if "text/html" in self.headers.get("Accept", "") else None
        return self.command == "GET" and jak == "navigate"

    def _z_tej_strony(self) -> bool:
        skad = self.headers.get("Origin")
        return skad is None or skad.lower() == f"http://{self.headers.get('Host', '').lower()}"

    def _naglowki(self, stan: int, typ: str, rozmiar: int | None, *inne: tuple[str, str]) -> None:
        self.send_response(stan)
        self.send_header("Content-Type", typ)
        if rozmiar is not None:
            self.send_header("Content-Length", str(rozmiar))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        if hasattr(self, "projekt"):
            self.send_header("Content-Security-Policy", self._csp())
        for k, v in inne:
            self.send_header(k, v)
        self.end_headers()

    def _csp(self) -> str:
        return csp(self.projekt, self.ustawienia_, self.server.server_address[1])

    def _wyslij(self, stan: int, typ: str, tresc: bytes, *inne: tuple[str, str]) -> None:
        self._naglowki(stan, typ, len(tresc), *inne)
        if self.command != "HEAD":
            self.wfile.write(tresc)

    def _tekst(self, stan: int, tekst: str) -> None:
        self._wyslij(stan, TYPY["txt"], tekst.encode())

    def _strona_startu(self) -> None:
        """Program wstaje: człowiek od razu widzi, co się dzieje, a strona otwiera się sama, gdy jest gotowa."""
        u = self.ustawienia_
        t = html.escape(u.tytul if u is not None else self.projekt.nazwa)
        self._wyslij(200, TYPY["html"], _URUCHAMIAM.replace("{tytul}", t).encode())

    def _strona_bledu(self, stan: int, tytul: str, tekst: str) -> None:
        """Strona zamiast projektu, który nie działa. Człowiek czyta tytuł, a szczegóły są dla Kamila."""
        zapisz_blad(self.projekt.id, "serwer", f"{tytul}: {tekst.splitlines()[0] if tekst else ''}")
        strona = (
            "<!doctype html><html lang=pl><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>{html.escape(tytul)}</title><style>body{{font:16px/1.5 system-ui;margin:15vh auto;max-width:40rem;"
            "padding:0 1rem;color:#222;background:#fff}pre{white-space:pre-wrap;font-size:13px;color:#666}"
            "@media(prefers-color-scheme:dark){body{color:#eee;background:#1b1b1b}pre{color:#aaa}}</style>"
            f"<h1>{html.escape(tytul)}</h1><p>Napisz do Kamila, żeby to poprawił. Dostanie poniższy opis.</p>"
            f"<pre>{html.escape(tekst[:4000])}</pre>"
        )
        self._wyslij(stan, TYPY["html"], strona.encode())

    def _tresc(self, limit: int) -> bytes | None:
        """Treść zapytania do `limit` bajtów; None: za duża albo nie wiadomo, jak długa."""
        ile = self.headers.get("Content-Length") or "0"
        if not ile.isdigit() or int(ile) > limit or self.headers.get("Transfer-Encoding"):
            return None
        return self.rfile.read(int(ile))

    # --- nasze ścieżki
    def _nasze(self, sciezka: str) -> None:
        if sciezka == NASZE + "bledy.js":
            podpis = _PODPIS if wersje.czy_proba(self.projekt.id) else ""
            return self._wyslij(200, TYPY["js"], (_SKRYPT + podpis).encode())
        if sciezka == NASZE + "bledy" and self.command == "POST" and self._z_tej_strony():
            try:
                d = json.loads(self._tresc(MAX_ZGLOSZENIE * 4) or b"null")
                for b in d["bledy"][:50]:
                    self._zglos(str(b["rodzaj"])[:20], str(b["tekst"]), str(d.get("strona") or ""))
            except (ValueError, KeyError, TypeError, AttributeError):
                return self._tekst(400, "Złe zgłoszenie.")
            return self._wyslij(204, TYPY["txt"], b"")
        return self._tekst(404, "Nie ma takiego pliku.")

    def _zglos(self, rodzaj: str, tekst: str, strona: str) -> None:
        if rodzaj == "zablokowane" and tekst.startswith("connect-src") and self.ustawienia_ is not None:
            if self.ustawienia_.rodzaj == "strona" and "https://" in tekst:
                tekst += " (dopisz ten adres do „laczy_z” w projekt.json)"
        zapisz_blad(self.projekt.id, rodzaj, tekst, strona)

    # --- wspólne dane
    def _dane(self, sciezka: str, zapytanie: str) -> None:
        if not self._z_tej_strony() or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            stan, d = 403, {"blad": "obca_strona", "komunikat": "Zapisuje i czyta tylko ta sama strona."}
        elif (tresc := self._tresc(dane.MAX_WPIS * 4)) is None:
            stan, d = 413, {"blad": "za_duzy", "komunikat": f"Wpis może mieć do {dane.MAX_WPIS // 1024} KB."}
        else:
            u = self.ustawienia_
            typ = self.headers.get("Content-Type") or ""
            stan, d = dane.obsluz(self.projekt.id, u.zbiory if u else {}, self.command, sciezka, zapytanie, typ, tresc)
        if d and "blad" in d:
            zapisz_blad(self.projekt.id, "serwer", f"{self.command} {sciezka}: {stan} {d['komunikat']}")
        tresc = b"" if d is None else json.dumps(d, ensure_ascii=False).encode()
        self._wyslij(stan, TYPY["json"], tresc)

    # --- gotowe pliki
    def _plik(self, sciezka: str, zapytanie: str) -> None:
        p, u = self.projekt, self.ustawienia_
        assert u is not None  # noqa: S101 - sprawdzone w _obsluz
        wynik = p.folder if u.wynik == "." else f"{p.folder}/{u.wynik}"
        try:
            czesci = pliki.czesci(sciezka.lstrip("/"))
        except pliki.ZlaSciezka:
            return self._tekst(400, "Zły adres.")
        wzgledna = "/".join(czesci)
        if any(c.startswith(".") for c in czesci) or (u.wynik == "." and self._schowane(wzgledna, u)):
            return self._brak(sciezka)
        if not czesci or sciezka.endswith("/"):
            wzgledna = f"{wzgledna}/index.html".lstrip("/")
        elif pliki.jest_folder(p.praca, f"{wynik}/{wzgledna}"):
            gdzie = "/" + quote(wzgledna) + "/" + (f"?{zapytanie}" if zapytanie else "")
            return self._wyslij(302, TYPY["txt"], b"", ("Location", gdzie))
        try:
            f = pliki.otworz(p.praca, f"{wynik}/{wzgledna}")
        except OSError:
            if wzgledna == "index.html":
                return self._brak_strony(u)
            if u.spa and "." not in czesci[-1]:
                wzgledna = "index.html"
                try:
                    f = pliki.otworz(p.praca, f"{wynik}/{wzgledna}")
                except OSError:
                    return self._brak_strony(u)
            else:
                return self._brak(sciezka)
        with f:
            typ = TYPY.get(wzgledna.rpartition(".")[2].lower(), "application/octet-stream")
            if typ == TYPY["html"]:
                return self._wyslij(200, typ, wstaw_skrypt(f.read()))
            rozmiar = f.seek(0, 2)
            zakres = _zakres(self.headers.get("Range"), rozmiar)
            od, do = zakres or (0, rozmiar - 1)
            inne = [("Accept-Ranges", "bytes")]
            if zakres:
                inne.append(("Content-Range", f"bytes {od}-{do}/{rozmiar}"))
            self._naglowki(206 if zakres else 200, typ, do - od + 1, *inne)
            if self.command == "HEAD":
                return None
            f.seek(od)
            zostalo = do - od + 1
            while zostalo > 0 and (b := f.read(min(KAWALEK, zostalo))):
                self.wfile.write(b)
                zostalo -= len(b)
        return None

    def _schowane(self, wzgledna: str, u: Ustawienia) -> bool:
        """W folderze projektu leżą też rzeczy, które nie są stroną."""
        pierwsza = wzgledna.split("/", 1)[0]
        return pierwsza in (rejestr.USTAWIENIA, "node_modules") or bool(u.dane and pierwsza == u.dane.split("/")[0])

    def _brak(self, sciezka: str) -> None:
        if sciezka != "/favicon.ico":  # przeglądarka pyta o nią sama
            zapisz_blad(self.projekt.id, "serwer", f"404: nie ma pliku {sciezka}")
        self._tekst(404, "Nie ma takiego pliku.")

    def _brak_strony(self, u: Ustawienia) -> None:
        gdzie = f"{self.projekt.folder}/{u.wynik}/index.html".replace("/./", "/")
        zbuduj = f" Najpierw trzeba ją zbudować: {u.budowanie}" if u.budowanie else ""
        self._strona_bledu(404, "Tej strony jeszcze nie ma", f"Brakuje pliku {gdzie}.{zbuduj}")

    # --- własny program projektu
    def _program(self) -> None:
        try:
            if not self._wchodzi_czlowiek():
                s = serwer.obudz(self.projekt)
            elif (s := serwer.obudz_w_tle(self.projekt, SZYBKO_S)) is None:
                return self._strona_startu()
        except BladPamieci as e:
            return self._strona_bledu(502, "Aplikacja się nie uruchomiła", str(e))
        try:
            gniazdo = s.polacz()
        except OSError:
            return self._strona_bledu(502, "Aplikacja przestała odpowiadać", s.dziennik())
        with _odwiedziny(s), gniazdo:
            try:
                self._przekaz(gniazdo)
            finally:
                try:  # kończy też wątek, który czeka na dalszą treść zapytania
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        return None

    def _przekaz(self, gniazdo: socket.socket) -> None:
        przelacza = "upgrade" in (self.headers.get("Connection") or "").lower()
        for g in (gniazdo, self.connection):
            g.settimeout(None if przelacza else CZEKANIE_S)  # WebSocket może milczeć godzinami
        glowa = [f"{self.command} {self.path} HTTP/1.1"]
        for k, v in self.headers.items():
            if k.lower() in ("connection", "keep-alive", "proxy-connection", "accept-encoding"):
                continue
            glowa.append(f"{k}: {v}")
        # Bez kompresji: do strony dokładamy skrypt, a na tym samym komputerze pakowanie i tak nic nie daje.
        glowa += ["Accept-Encoding: identity", f"Connection: {'Upgrade' if przelacza else 'close'}"]
        gniazdo.sendall(("\r\n".join(glowa) + "\r\n\r\n").encode("latin-1", "replace"))
        threading.Thread(target=_przelej, args=(self.rfile, gniazdo), daemon=True).start()
        odp = http.client.HTTPResponse(gniazdo, method=self.command)
        try:
            odp.begin()
        except (OSError, http.client.HTTPException) as e:
            return self._strona_bledu(502, "Aplikacja nie odpowiedziała", f"{self.command} {self.path}: {e}")
        if odp.status == 101:
            self.wfile.write(_naglowki_101(odp))
            _przelej(odp.fp, self.connection)
            return None
        if odp.status >= 500:
            zapisz_blad(self.projekt.id, "serwer", f"{self.command} {self.path}: program odpowiedział {odp.status}")
        elif odp.status == 404 and self.path != "/favicon.ico":
            zapisz_blad(self.projekt.id, "serwer", f"404: {self.command} {self.path}")
        typ = (odp.headers.get("Content-Type") or "").lower()
        strona = typ.startswith("text/html") and not odp.headers.get("Content-Encoding")
        poczatek = b""
        tresc = self.command != "HEAD" and odp.status not in (204, 304)
        if strona and tresc:
            while len(poczatek) < MAX_POCZATEK and (b := odp.read1(KAWALEK)):
                poczatek += b
                if re.search(rb"<head[\s>]|<body[\s>]", poczatek, re.I):
                    break
            poczatek = wstaw_skrypt(poczatek)
        self.send_response_only(odp.status, odp.reason)
        for k, v in odp.headers.items():
            n = k.lower()
            if n in ("connection", "keep-alive", "transfer-encoding", "x-frame-options"):
                continue
            if n == "content-length" and strona and tresc and v.isdigit():
                v = str(int(v) + len(_ZNACZNIK))
            if n == "content-security-policy":
                v = ";".join(x for x in v.split(";") if not x.strip().lower().startswith("frame-ancestors"))
                if not v.strip():
                    continue
            if n == "set-cookie" and not tylko_safari(self.headers.get("User-Agent", "")):
                v = _ciasteczko_w_ramce(v)
            self.send_header(k, v)
        self.send_header("Content-Security-Policy", self._csp())
        self.send_header("Connection", "close")
        self.end_headers()
        if not tresc:
            return None
        if poczatek:
            self.wfile.write(poczatek)
        while b := odp.read1(KAWALEK):
            self.wfile.write(b)
        return None


def tylko_safari(ua: str) -> bool:
    return "Safari/" in ua and "Version/" in ua and not re.search(r"Chrom|Edg|Firefox|FxiOS", ua)


def _ciasteczko_w_ramce(v: str) -> str:
    """Logowanie w aplikacji ma działać także w podglądzie w oknie OpenKamil, a tam przeglądarka przyjmuje tylko
    ciasteczka z tymi dwoma dopiskami. Safari ich nie przyjmie bez https, więc jej ciasteczek nie ruszamy."""
    czesci = [c for c in v.split(";") if c.strip().lower().split("=")[0] not in ("samesite", "secure")]
    return ";".join([*czesci, " SameSite=None", " Secure"])


def _naglowki_101(odp: http.client.HTTPResponse) -> bytes:
    linie = [f"HTTP/1.1 101 {odp.reason}", *(f"{k}: {v}" for k, v in odp.headers.items())]
    return ("\r\n".join(linie) + "\r\n\r\n").encode("latin-1", "replace")


def _przelej(skad: Any, dokad: socket.socket) -> None:  # noqa: ANN401 - plik z gniazda, już częściowo przeczytany
    try:
        while b := skad.read1(KAWALEK):
            dokad.sendall(b)
        dokad.shutdown(socket.SHUT_WR)
    except (OSError, ValueError):
        pass


@contextmanager
def _odwiedziny(s: serwer.Serwer) -> Iterator[None]:
    s.odwiedzony = time.monotonic()
    s.otwarte += 1
    try:
        yield
    finally:
        s.otwarte -= 1
        s.odwiedzony = time.monotonic()
