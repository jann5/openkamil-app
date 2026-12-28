"""Lokalny adres, pod którym nagrywana scena widzi pliki: folder pracy Kamila i pliki zlecenia, nic więcej.

Scenę pisze model, więc traktujemy ją jak program w piaskownicy: bez wyjścia poza folder (także przez dowiązania), bez
zapisu, a w adresie jest losowa nazwa, której nie zna żadna inna strona ani program na tym komputerze.
"""

from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import secrets
import threading
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import unquote, urlsplit

from openkamil.projekty import pliki

ZALACZNIKI = "zalaczniki"
TYPY = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".wasm": "application/wasm",
    ".json": "application/json",
    ".gltf": "model/gltf+json",
    ".glb": "model/gltf-binary",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
}
RAMKA = "__ramka"
# Klocki pod ręką w każdej scenie, bez sieci i bez instalowania: `import { studio } from 'studio'`, `font-family: Inter`.
POD_REKA = "__kamil"
BIBLIOTEKI = Path(__file__).parent / "biblioteki"
_IMPORTY = {
    "three": f"/{POD_REKA}/three/three.module.min.js",
    "three/addons/": f"/{POD_REKA}/three/addons/",
    "cannon-es": f"/{POD_REKA}/cannon-es.js",
    "studio": f"/{POD_REKA}/studio.js",
}
_MAPA = re.compile(rb"(?is)<script[^>]*type\s*=\s*[\"']?importmap[\"']?[^>]*>(.*?)</script>")
_GLOWA = re.compile(rb"(?i)<head(\s[^>]*)?>|<html(\s[^>]*)?>|<!doctype[^>]*>")
PASEK = 4  # tyle wierszy pod sceną zajmuje znacznik klatki; w filmie ich nie ma
# Scena stoi w ramce, a pod nią pasek w kolorze numeru klatki. Obie rzeczy malują się razem, więc po pasku widać, której
# klatki jest obraz: spóźniony nie trafi do filmu.
_RAMKA = """<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:#fff;overflow:hidden}
iframe{display:block;border:0;width:100vw;height:calc(100vh - %(pasek)dpx)}div{height:%(pasek)dpx}</style>
<iframe id="scena" src="/%(plik)s"></iframe><div id="pasek"></div><script>
const raf = requestAnimationFrame.bind(window);
const zegar = () => { if (!scena.contentWindow.__zegar) throw new Error('strona sceny się nie otworzyła'); return scena.contentWindow.__zegar; };
const krok = async (ms, nr, znak, opisz) => {
  let teksty;
  try { await zegar().krok(ms, nr, opisz); if (opisz) teksty = zegar().opis(); } catch (e) { return { blad: String(e?.stack || e) }; }
  pasek.style.background = `rgb(${znak})`;
  await new Promise((ok) => raf(ok));
  return { teksty };
};
</script>"""
# Kroje z paczek npm przypisują znaki łączone (U+0300…) plikowi bez polskich liter. Przeglądarka składa wtedy „ć” z „c”
# i kreski obok, choć gotowa litera jest w drugim pliku tego samego kroju. Bez tych zakresów bierze gotową.
_ZAKRES = re.compile(rb"(?i)(unicode-range\s*:)([^;}]+)")
_LACZONE = re.compile(rb"(?i),\s*U\+0?3[0-6][0-9a-f](-0?3[0-6][0-9a-f])?(?=\s*(,|$))")
_TEKST = ("text/", "application/json", "image/svg")


def z_klockami(html: bytes) -> bytes:
    """Strona sceny z mapą bibliotek i krojami pod ręką. Własna mapa strony zostaje i ma pierwszeństwo."""
    importy, reszta = dict(_IMPORTY), {}
    if m := _MAPA.search(html):
        with suppress(ValueError):
            reszta = json.loads(m[1])
        if not isinstance(reszta, dict) or not isinstance(reszta.get("imports", {}), dict) or not reszta:
            return html  # błąd w mapie ma zobaczyć autor strony, a nie my go zgadywać
        importy |= reszta.get("imports", {})
        html = html[: m.start()] + html[m.end() :]
    mapa = json.dumps({**reszta, "imports": importy}).replace("<", "\\u003c")
    dodatek = f'<link rel="stylesheet" href="/{POD_REKA}/kroje.css"><script type="importmap">{mapa}</script>'.encode()
    # Po <head>, <html> albo doctype, cokolwiek jest najdalej: wcześniej strona weszłaby w tryb zgodności.
    miejsce = max((x.end() for x in _GLOWA.finditer(html[:4096])), default=0)
    return html[:miejsce] + dodatek + html[miejsce:]


class Strona:
    """`with Strona(folder, zalaczniki) as s:` → `s.adres(plik)`."""

    def __init__(self, folder: Path, zalaczniki: tuple[Path, ...] = ()) -> None:
        self.folder, self.zalaczniki = folder, zalaczniki
        self.nazwa = f"scena-{secrets.token_hex(16)}.localhost"
        self.brak: list[str] = []  # o co strona prosiła, a czego nie ma
        strona = self

        class Zapytanie(_Zapytanie):
            s = strona

        class Serwer(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: ANN401
                pass  # strona zamknęła połączenie w połowie; o brakach mówi `brak`

        self._serwer = Serwer(("127.0.0.1", 0), Zapytanie)
        self.plik = ""
        self.port = self._serwer.server_address[1]
        self.host = f"{self.nazwa}:{self.port}"

    def __enter__(self) -> Strona:
        threading.Thread(target=self._serwer.serve_forever, name="scena-pliki", daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._serwer.shutdown()
        self._serwer.server_close()

    def adres(self, plik: str) -> str:
        from urllib.parse import quote

        self.plik = quote(plik)
        return f"http://{self.host}/{RAMKA}"

    def otworz(self, sciezka: str, skad: str) -> BinaryIO:
        """Plik z folderu pracy; adres od „/” działa też względem folderu strony, bo tak piszą go gotowe biblioteki."""
        if sciezka.startswith(f"{POD_REKA}/"):
            return pliki.otworz(BIBLIOTEKI, sciezka.removeprefix(f"{POD_REKA}/"))
        proby: list[tuple[Path, str]] = [(self.folder, sciezka)]
        if "/" in skad:
            proby.append((self.folder, f"{skad.rpartition('/')[0]}/{sciezka}"))
        czesci = sciezka.split("/")
        if ZALACZNIKI in czesci[-2:-1]:
            proby += [(k, czesci[-1]) for k in self.zalaczniki]
        for korzen, wzgledna in proby:
            with suppress(OSError):
                return pliki.otworz(korzen, wzgledna)
        raise FileNotFoundError(sciezka)


class _Zapytanie(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OpenKamil"
    sys_version = ""
    timeout = 60
    s: Strona

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401
        pass

    def do_HEAD(self) -> None:  # noqa: N802
        self._oddaj(tresc=False)

    def do_GET(self) -> None:  # noqa: N802
        self._oddaj(tresc=True)

    def _oddaj(self, *, tresc: bool) -> None:
        if (self.headers.get("Host") or "").lower() != self.s.host:
            return self._pusto(404)
        sciezka = unquote(urlsplit(self.path).path).lstrip("/")
        if sciezka == RAMKA:
            dane = (_RAMKA % {"plik": self.s.plik, "pasek": PASEK}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(dane)))
            self.end_headers()
            self.wfile.write(dane)
            return None
        skad = unquote(urlsplit(self.headers.get("Referer") or "").path).lstrip("/")
        try:
            f = self.s.otworz(sciezka, skad)
        except OSError:
            if sciezka != "favicon.ico" and len(self.s.brak) < 50 and sciezka not in self.s.brak:
                self.s.brak.append(sciezka)
            return self._pusto(404)
        with f:
            rozmiar = os.fstat(f.fileno()).st_size
            koncowka = Path(sciezka).suffix.lower()
            if koncowka == ".css" and rozmiar < 1 << 22:
                dane = _ZAKRES.sub(lambda m: m[1] + _LACZONE.sub(b"", m[2]), f.read())
                f, rozmiar = io.BytesIO(dane), len(dane)
            elif koncowka in (".html", ".htm") and rozmiar < 1 << 26:
                dane = z_klockami(f.read())
                f, rozmiar = io.BytesIO(dane), len(dane)
            typ = TYPY.get(koncowka) or mimetypes.guess_type(sciezka)[0] or "application/octet-stream"
            if typ.startswith(_TEKST) and "charset" not in typ:
                typ += "; charset=utf-8"
            od, do = 0, rozmiar - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            czesc = m is not None and rozmiar > 0 and any(m.groups())
            if czesc and m is not None:
                a, b = m.groups()
                od, do = (int(a), min(int(b), do) if b else do) if a else (max(0, rozmiar - int(b)), do)
                if od > do:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{rozmiar}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
            self.send_response(206 if czesc else 200)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(do - od + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if czesc:
                self.send_header("Content-Range", f"bytes {od}-{do}/{rozmiar}")
            self.end_headers()
            if not tresc:
                return None
            f.seek(od)
            zostalo = do - od + 1
            with suppress(OSError):  # strona przerwała wczytywanie
                while zostalo > 0 and (k := f.read(min(1 << 18, zostalo))):
                    self.wfile.write(k)
                    zostalo -= len(k)
        return None

    def _pusto(self, stan: int) -> None:
        self.send_response(stan)
        self.send_header("Content-Length", "0")
        self.end_headers()
