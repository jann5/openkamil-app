"""Rozpoznanie „ktoś jest tu zalogowany” w prawdziwym oknie Chrome, na lokalnych stronach. Nic nie idzie do internetu."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.test_przegladarka_na_zywo import _chrome, pytestmark  # noqa: F401

STRONY = {
    # adres: (treść, zalogowano, login, strona logowania)
    "/menu-schowane": ('<nav hidden><a href="/x">Wyloguj się</a></nav><h1>Panel</h1>', True, "", False),
    "/adres-wylogowania": ('<a href="/konto/logout?t=1"><i>→</i></a><h1>Panel</h1>', True, "", False),
    "/google": ('<a href="/SignOutOptions" aria-label="Konto Google: Ania (ania@firma.example)">A</a>', True,
                "ania@firma.example", False),
    "/adres-obok": ('<nav>Konto: biuro@firma.example <a href="/wyloguj">Wyloguj się</a></nav><p>Pomoc: help@x.example', True,
                    "biuro@firma.example", False),
    "/dwa-adresy": ('<div>ania@firma.example, jan@firma.example <a href="/wyloguj">Wyloguj się</a></div>', True, "", False),
    "/adres-dalej": ('<nav><a href="/wyloguj">Wyloguj się</a></nav><p>Klient: jan@klient.example</p>', True, "", False),
    "/menu-konta": ('<button aria-label="Open user account menu">AN</button>', True, "", False),
    "/sklep": ('<a href="/login">Zaloguj się</a><button aria-label="User menu">≡</button>', False, "", False),
    "/artykul": ('<a href="/blog/logout-explained">Jak działa wylogowanie ze wszystkich urządzeń</a>', False, "", False),
    "/zwykla": ('<h1>Cennik</h1><a href="/kontakt">Kontakt</a>', False, "", False),
    "/haslo": ('<form><input name="l"><input type="password"><button>Dalej</button></form>', False, "", True),
    "/login": ("<form><input name=email><button>Dalej</button></form>", False, "", True),
    "/zmiana-hasla": ('<a href="/logout">Wyloguj</a><input type="password">', True, "", False),
}  # fmt: skip


class Serwer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        dane = f"<!doctype html><meta charset=utf-8><title>T</title>{STRONY.get(self.path, ('',))[0]}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)


@pytest.fixture
def okno(tmp_path, monkeypatch):
    yield from _chrome(tmp_path, monkeypatch)


def test_strona_mowi_czy_ktos_jest_zalogowany_na_zywo(okno):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        okno.uruchom()
        karta, wynik = okno.karta(), {}
        for sciezka in STRONY:
            okno.nawiguj(karta, f"http://127.0.0.1:{s.server_address[1]}{sciezka}")
            okno.czekaj(karta)
            k = okno.js(karta, "odczyt", znacznik="abc", maks=50, widok=False)["konto"]
            wynik[sciezka] = (k["zalogowano"], k["login"], k["logowanie"])
    finally:
        s.shutdown()
    assert wynik == {a: x[1:] for a, x in STRONY.items()}
