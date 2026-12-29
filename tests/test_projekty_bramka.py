"""Adres projektu: kto może wejść, co widać, wspólne dane strony, błędy z przeglądarki i własny program w piaskownicy."""

import http.client
import json
import socket
import socketserver
import sys
import time

import pytest

from openkamil import komputer
from openkamil.projekty import bramka, dane, nasluch, pliki, rejestr, serwer

piaskownica = pytest.mark.skipif(
    sys.platform == "win32" or not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy"
)


@pytest.fixture
def korzen(tmp_path, monkeypatch):
    # Zamknięcie czeka na najbliższe sprawdzenie, zwykle co pół sekundy; w testach byłoby to większość ich czasu.
    monkeypatch.setattr(nasluch.Serwer, "serve_forever", lambda s: socketserver.BaseServer.serve_forever(s, 0.02))
    k = tmp_path / "dane" / "praca" / "z1"
    k.mkdir(parents=True)
    yield k.resolve()
    serwer.zatrzymaj_wszystkie()
    bramka.zamknij()


def projekt(korzen, nazwa, tresci, **u):
    p = rejestr.zaloz(korzen, nazwa)
    p.sciezka.mkdir(parents=True, exist_ok=True)
    for k, v in tresci.items():
        pliki.zapisz(korzen, f"{p.folder}/{k}", v.encode())
    rejestr.zmien_ustawienia(p, u)
    return p


def pytaj(p, sciezka="/", metoda="GET", tresc=None, **naglowki):
    c = http.client.HTTPConnection("127.0.0.1", bramka.port(), timeout=70)
    h = {"Host": f"{p.id}.localhost:{bramka.port()}"} | {k.replace("_", "-"): v for k, v in naglowki.items()}
    if tresc is not None and not isinstance(tresc, bytes):
        tresc, h = json.dumps(tresc).encode(), {"Content-Type": "application/json"} | h
    try:
        c.request(metoda, sciezka, tresc, h)
        r = c.getresponse()
        return r.status, r.headers, r.read()
    finally:
        c.close()


# --- zwykła strona ----------------------------------------------------------------------------------------------------
def test_strona_z_plikow(korzen):
    p = projekt(
        korzen, "s", {"index.html": "<html><head></head>Hej", "o/index.html": "O nas", "f.mp4": "0123456789"}, spa=True
    )
    stan, h, b = pytaj(p)
    assert stan == 200 and b'<head><script src="/_kamil/bledy.js"></script></head>Hej' in b
    assert h["Cache-Control"] == "no-store" and h["X-Content-Type-Options"] == "nosniff"
    assert (pytaj(p, "/o?a=1")[0], pytaj(p, "/o?a=1")[1]["Location"]) == (302, "/o/?a=1")
    assert b"O nas" in pytaj(p, "/o/")[2]
    assert b"Hej" in pytaj(p, "/klienci/5")[2]  # spa
    assert pytaj(p, "/brak.js")[0] == 404
    stan, h, b = pytaj(p, "/f.mp4", Range="bytes=2-4")
    assert (stan, b, h["Content-Range"]) == (206, b"234", "bytes 2-4/10")
    assert pytaj(p, "/", "POST", b"x")[0] == 405
    assert pytaj(p, "/", "HEAD")[2] == b""


@pytest.mark.parametrize(
    "sciezka",
    ["/projekt.json", "/.env", "/dane/baza.db", "/node_modules/a.js", "/%2e%2e/%2e%2e/projekty.json", "/..%5c..%5cx"],
)
def test_nie_oddaje_tego_co_nie_jest_strona(korzen, sciezka):
    p = projekt(
        korzen,
        "s",
        {"index.html": "x", ".env": "SEKRET=1", "dane/baza.db": "x", "node_modules/a.js": "x"},
    )
    pliki.zapisz(korzen, f"{p.folder}/projekt.json", b'{"dane": "dane"}')
    stan, _, b = pytaj(p, sciezka)
    assert stan in (400, 404) and b"SEKRET" not in b


@pytest.mark.skipif(sys.platform == "win32", reason="dowiązania na Windowsie wymagają uprawnień")
def test_dowiazanie_w_projekcie_nic_nie_odda(korzen, tmp_path):
    (tmp_path / "haslo.txt").write_text("tajne")
    p = projekt(korzen, "s", {"index.html": "x"})
    (p.sciezka / "h.txt").symlink_to(tmp_path / "haslo.txt")
    assert pytaj(p, "/h.txt")[0] == 404


def test_obca_nazwa_nie_dostaje_projektu(korzen):
    """Strona z internetu może skierować swoją domenę na 127.0.0.1; bez adresu projektu nic nie zobaczy."""
    p = projekt(korzen, "s", {"index.html": "tajne"})
    for host in ("zlo.pl", f"127.0.0.1:{bramka.port()}", f"{p.id}.localhost:1", f"x.localhost:{bramka.port()}", ""):
        stan, _, b = pytaj(p, Host=host)
        assert stan == 404 and b"tajne" not in b


def test_strona_nie_laczy_sie_z_tym_komputerem(korzen):
    """Zasady przeglądarki (CSP): strona rozmawia ze sobą, a z siecią tylko tak, jak opisuje projekt.json."""
    p = projekt(korzen, "s", {"index.html": "x"}, laczy_z=["https://api.nbp.pl"])
    csp = pytaj(p)[1]["Content-Security-Policy"]
    polacz = next(x for x in csp.split("; ") if x.startswith("connect-src")).split()
    assert "https://api.nbp.pl" in polacz and "https:" not in polacz
    assert not [x for x in polacz if "127.0.0.1" in x]
    assert "frame-ancestors 'self' http://127.0.0.1:* http://localhost:*" in csp


def test_port_zostaje_ten_sam(korzen):
    """Od portu zależy, co strona ma zapisane w przeglądarce (localStorage)."""
    p = projekt(korzen, "s", {"index.html": "x"})
    przed = bramka.adres(p)
    bramka.zamknij()
    assert bramka.adres(p) == przed and bramka.projekt_z_adresu(przed + "a?b") == p
    assert bramka.projekt_z_adresu("https://example.com/") is None


def test_brak_strony_glownej_mowi_co_zbudowac(korzen):
    p = projekt(korzen, "s", {"a.txt": "x"}, budowanie="npm run build", wynik="dist")
    stan, _, b = pytaj(p)
    assert stan == 404 and "npm run build" in b.decode()


# --- błędy z przeglądarki ---------------------------------------------------------------------------------------------
def test_bledy_strony_trafiaja_do_spisu_raz(korzen):
    p = projekt(korzen, "s", {"index.html": "x"})
    zgl = {"strona": "/a", "bledy": [{"rodzaj": "wyjątek", "tekst": "TypeError: x"}] * 3}
    assert pytaj(p, "/_kamil/bledy", "POST", zgl)[0] == 204
    assert pytaj(p, "/_kamil/bledy", "POST", zgl, Origin="https://zlo.pl")[0] == 404
    assert pytaj(p, "/_kamil/bledy", "POST", b"[]")[0] == 400
    (w,) = bramka.bledy(p.id)
    assert (w.rodzaj, w.tekst, w.strona, w.ile) == ("wyjątek", "TypeError: x", "/a", 3)
    pytaj(p, "/brak.js")
    pytaj(p, "/favicon.ico")
    assert [x.tekst for x in bramka.bledy(p.id)][1:] == ["404: nie ma pliku /brak.js"]


def test_bledy_nie_rosna_bez_konca(korzen):
    for i in range(bramka.MAX_BLEDOW + 20):
        bramka.zapisz_blad("x-1", "konsola", f"b{i}")
    assert len(bramka.bledy("x-1")) == bramka.MAX_BLEDOW
    bramka.zapomnij_bledy("x-1")
    assert bramka.bledy("x-1") == []


# --- wspólne dane strony ----------------------------------------------------------------------------------------------
ZBIORY = {
    "zapisy": {"pola": {"email": {"typ": "tekst", "wymagane": True}, "ile": "liczba"}},
    "lista": {"dostep": "tablica"},
    "plan": {"dostep": "wspolna"},
}


@pytest.fixture
def z_danymi(korzen):
    return projekt(korzen, "d", {"index.html": "x"}, zbiory=ZBIORY)


def test_zapis_odczyt_zmiana_usuniecie(z_danymi):
    p = z_danymi
    stan, _, b = pytaj(p, "/api/dane/plan", "POST", {"co": "żagle", "ok": True})
    w = json.loads(b)
    assert stan == 201 and w["wersja"] == 1
    (odczyt,) = json.loads(pytaj(p, "/api/dane/plan")[2])["wpisy"]
    assert odczyt["dane"] == {"co": "żagle", "ok": True} and odczyt["id"] == w["id"]
    gdzie = f"/api/dane/plan/{w['id']}"
    assert pytaj(p, gdzie, "PUT", {"dane": {"co": "maszt"}, "wersja": 1})[0] == 200
    assert pytaj(p, gdzie, "PUT", {"dane": {"co": "ster"}, "wersja": 1})[0] == 409
    assert pytaj(p, gdzie, "DELETE")[0] == 204
    assert pytaj(p, gdzie, "DELETE")[0] == 404


def test_skrzynka_nie_oddaje_danych_osob(z_danymi):
    assert pytaj(z_danymi, "/api/dane/zapisy", "POST", {"email": "a@b.pl"})[0] == 201
    assert pytaj(z_danymi, "/api/dane/zapisy")[0] == 403
    assert dane.ile(z_danymi.id) == {"zapisy": 1}


@pytest.mark.parametrize(
    ("zbior", "tresc", "stan", "kod"),
    [
        ("zapisy", {"ile": 1}, 400, "brak_pola"),
        ("zapisy", {"email": "a", "ile": "dwa"}, 400, "zly_typ"),
        ("zapisy", {"email": "a", "x": 1}, 400, "nieznane_pole"),
        ("lista", {"a": {"b": 1}}, 400, "zle_pole"),
        ("lista", [1], 400, "zly_wpis"),
        ("lista", {"a": "x" * 20_000}, 413, "za_duzy"),
        ("nieznany", {"a": 1}, 404, "nie_ma_zbioru"),
    ],
)
def test_zly_wpis_mowi_stronie_czemu(z_danymi, zbior, tresc, stan, kod):
    s, _, b = pytaj(z_danymi, f"/api/dane/{zbior}", "POST", tresc)
    assert (s, json.loads(b)["blad"]) == (stan, kod)
    assert str(stan) in bramka.bledy(z_danymi.id)[-1].tekst  # Kamil widzi to w projekt_stan


def test_obca_strona_nie_zapisze(z_danymi):
    for h in ({"Origin": "https://zlo.pl"}, {"Sec_Fetch_Site": "cross-site"}):
        assert pytaj(z_danymi, "/api/dane/lista", "POST", {"a": 1}, **h)[0] == 403
    assert pytaj(z_danymi, "/api/dane/lista", "POST", b"a=1", Content_Type="text/plain")[0] == 400
    assert dane.ile(z_danymi.id) == {}


def test_lista_po_kawalku(z_danymi):
    for i in range(5):
        dane.dodaj(z_danymi.id, "lista", {"dostep": "tablica"}, {"i": i})
    a = json.loads(pytaj(z_danymi, "/api/dane/lista?ile=2")[2])
    b = json.loads(pytaj(z_danymi, f"/api/dane/lista?ile=5&po={a['nastepny']}")[2])
    assert [w["dane"]["i"] for w in a["wpisy"] + b["wpisy"]] == [4, 3, 2, 1, 0] and b["nastepny"] is None


# --- ciasteczka w ramce -----------------------------------------------------------------------------------------------
def test_ciasteczko_logowania_dziala_w_ramce():
    v = bramka._ciasteczko_w_ramce("s=1; Path=/; HttpOnly; SameSite=Lax")
    assert v == "s=1; Path=/; HttpOnly; SameSite=None; Secure"


def test_safari_rozpoznane():
    safari = "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
    chrome = "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
    assert bramka.tylko_safari(safari) and not bramka.tylko_safari(chrome)


# --- własny program ---------------------------------------------------------------------------------------------------
PROGRAM = """
import http.server, os, sys
print("\\x1b[31mgotowy\\x1b[0m", flush=True)
class A(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _oddaj(self, stan, typ, b, *h):
        self.send_response(stan); self.send_header("Content-Type", typ); self.send_header("Content-Length", str(len(b)))
        for k, v in h: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/pad": return self._oddaj(500, "text/plain", b"ups")
        if self.path == "/sekret":
            try: return self._oddaj(200, "text/plain", open(os.environ["GDZIE_SEKRET"]).read().encode())
            except OSError as e: return self._oddaj(200, "text/plain", type(e).__name__.encode())
        self._oddaj(200, "text/html; charset=utf-8", b"<html><head></head>dziala", ("Set-Cookie", "s=1; SameSite=Lax"),
                    ("X-Frame-Options", "DENY"))
    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"]))
        open("zapis.txt", "ab").write(b); self._oddaj(200, "text/plain", str(len(b)).encode())
http.server.ThreadingHTTPServer(("127.0.0.1", 5000), A).serve_forever()
"""


@piaskownica
def test_wlasny_program_przez_adres_projektu(korzen, tmp_path):
    sekret = tmp_path / "dane" / "klucz.txt"
    sekret.write_text("tajne")
    p = projekt(
        korzen,
        "app",
        {"s.py": PROGRAM},
        start=f"GDZIE_SEKRET='{sekret}' python3 s.py",
    )
    stan, h, b = pytaj(p)  # samo wejście na adres budzi program, a port 5000 z kodu zostaje zamieniony
    assert stan == 200 and b"/_kamil/bledy.js" in b and b.endswith(b"dziala")
    assert int(h["Content-Length"]) == len(b)
    assert h["X-Frame-Options"] is None and h["Set-Cookie"] == "s=1; SameSite=None; Secure"
    s = serwer.dzialajacy(p.id)
    assert s is not None and s.port in s.porty and s.dziennik().startswith("gotowy")
    duze = b"x" * 700_000
    assert pytaj(p, "/dodaj", "POST", duze)[2] == b"700000"
    assert (p.sciezka / "zapis.txt").stat().st_size == 700_000
    assert b"tajne" not in pytaj(p, "/sekret")[2]
    assert pytaj(p, "/pad")[0] == 500
    assert "program odpowiedział 500" in bramka.bledy(p.id)[-1].tekst
    assert serwer.zatrzymaj(p.id) and serwer.dzialajacy(p.id) is None
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", s.port), 1).close()
    assert pytaj(p)[0] == 200  # i wstaje po następnym wejściu


@piaskownica
@pytest.mark.parametrize(
    ("polecenie", "slowo"),
    [
        ("echo koniec", "skończył się od razu"),
        ("python3 -c 'import takiego_nie_ma'", "czegoś brakuje"),
        ("nie-ma-programu", "czegoś brakuje"),
    ],
)
def test_nieudany_start_mowi_czemu(korzen, polecenie, slowo):
    p = projekt(korzen, "zly", {"a.txt": "x"}, start=polecenie)
    with pytest.raises(serwer.BladStartu, match=slowo):
        serwer.uruchom(p, rejestr.ustawienia_projektu(p))
    od = time.monotonic()
    stan, _, b = pytaj(p)  # strona pokazuje ten sam błąd od razu, bez drugiej próby
    assert stan == 502 and slowo in b.decode() and time.monotonic() - od < 5


@piaskownica
def test_najdawniej_odwiedzany_ustepuje_miejsca(korzen, monkeypatch):
    monkeypatch.setattr(serwer, "RAZEM", 1)
    a, b = (projekt(korzen, n, {"index.html": n}, start="python3 -m http.server 8000") for n in ("a", "b"))
    assert pytaj(a)[0] == pytaj(b)[0] == 200
    assert serwer.dzialajacy(a.id) is None and serwer.dzialajacy(b.id) is not None
    assert "miejsca" in serwer.ostatni(a.id).powod


@piaskownica
def test_strona_z_poleceniem_start_uzywa_plikow(korzen):
    """„rodzaj”: „strona” w projekt.json: polecenie „start” jest tylko do pracy, a strona to gotowe pliki."""
    p = projekt(korzen, "s", {"index.html": "pliki"}, start="echo nie", rodzaj="strona")
    assert b"pliki" in pytaj(p)[2] and serwer.ostatni(p.id) is None


NAZWA_LOCALHOST = {
    "s.py": "import http.server\n"
    "http.server.ThreadingHTTPServer(('localhost', 5173), http.server.SimpleHTTPRequestHandler).serve_forever()\n",
    "s.mjs": "import { lookup } from 'node:dns/promises'\nimport http from 'node:http'\n"
    "const { address } = await lookup('localhost')\n"
    "http.createServer((_, r) => r.end('adres ' + address)).listen(5173, 'localhost')\n",
}


@piaskownica
@pytest.mark.parametrize(("polecenie", "tresc"), [("python3 s.py", b"strona"), ("node s.mjs", b"adres 127.0.0.1")])
def test_program_slucha_na_nazwie_localhost(korzen, polecenie, tresc):
    """Tak startuje większość narzędzi do stron (np. Vite), a piaskownica na Macu nie pyta systemu o adres nazwy."""
    if polecenie.startswith("node") and komputer._node() is None:
        pytest.skip("na tym komputerze nie ma Node")
    p = projekt(korzen, "nazwa", NAZWA_LOCALHOST | {"index.html": "strona"}, start=polecenie)
    stan, _, b = pytaj(p)
    assert stan == 200 and b.endswith(tresc), b.decode()
