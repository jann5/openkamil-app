"""Czekanie na stronę, o którą poproszono, gdy serwer odpowiada wolno: nowa karta, link i formularz w tej samej karcie,
okienko, przekierowanie, plik do pobrania, odpowiedź bez strony i adres, którego nikt nie obsługuje.

Prawdziwe strony lokalne w Chrome, w oknie aplikacji i w Chromium na serwerze."""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia
from openkamil.przegladarka.okno import PUSTA, BladPrzegladarki
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
WOLNO_S = 4.0  # dłużej niż wszystkie krótkie czekania po drodze (rysowanie strony trwa do 1,5 s)
# Nowa karta: jedno pytanie o stan strony bez odpowiedzi kosztuje 5 s i tyle wolno; czekanie do końca limitu to ponad 15 s.
# Po kliknięciu limit wynosi 10 s, więc tam granica zostaje niższa, bo inaczej test nie złapałby czekania do końca.
NAJDLUZEJ_S = WOLNO_S + 9
START = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Start</title></head><body><h1>Start</h1>
<p><a href="/cennik">Cennik</a> <a href="/cennik" target="_blank">Cennik w nowej karcie</a>
<a href="/przeniesiona">Stary cennik</a> <a href="/umowa.pdf">Umowa</a> <a href="/zapisz">Zapisz widok</a>
<a href="#dol">Na dół</a></p>
<button type="button" onclick="setTimeout(() => { location.href = '/cennik'; }, 100)">Pokaż cennik</button>
<form action="/cennik"><label>Szukaj <input name="q"></label></form><p id="dol">Dół</p></body></html>"""
CENNIK = (
    '<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Cennik</title></head><body><h1>Gęś: 45 zł</h1>'
)


class Wolny(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _strona(self, tresc: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(tresc.encode())

    def do_GET(self):  # noqa: N802
        sciezka = self.path.split("?")[0]
        if sciezka == "/przeniesiona":
            self.send_response(302)
            self.send_header("Location", "/cennik")
            self.end_headers()
            return
        if sciezka != "/":
            time.sleep(WOLNO_S)
        if sciezka == "/zapisz":
            self.send_response(204)
            self.end_headers()
        elif sciezka == "/umowa.pdf":
            self.send_response(200)
            self.send_header("Content-Disposition", 'attachment; filename="umowa.pdf"')
            self.end_headers()
            self.wfile.write(b"%PDF-1.4")
        else:
            self._strona(CENNIK if sciezka == "/cennik" else START)


@pytest.fixture
def adres():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Wolny)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


def bez_serwera() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}/"


def tresc(b, karta: str) -> str:
    return str(b.js(karta, "odczyt", znacznik="t", maks=2000))


def test_nowa_karta_czeka_na_strone_a_nie_na_pusta(okno, adres):
    okno.karta()  # start przeglądarki poza pomiarem
    for sciezka in ("/cennik", "/przeniesiona"):
        start = time.monotonic()
        karta = okno.nowa_karta(adres + sciezka)
        okno.czekaj(karta)
        assert "45 zł" in tresc(okno, karta), sciezka
        assert WOLNO_S - 0.5 < time.monotonic() - start < NAJDLUZEJ_S


def test_nowa_karta_nie_czeka_gdy_nie_ma_na_co(okno, adres):
    """Pusta karta, adres bez serwera i plik zamiast strony: nic więcej się nie wczyta."""
    okno.karta()
    for cel, najdluzej in ((PUSTA, 3), (bez_serwera(), 5), (f"{adres}/umowa.pdf", NAJDLUZEJ_S)):
        start = time.monotonic()
        okno.czekaj(okno.nowa_karta(cel))
        assert time.monotonic() - start < najdluzej, cel


def test_po_kliknieciu_i_enterze_kamil_czyta_nastepna_strone(okno, adres):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    for nazwa in ("Cennik", "Stary cennik", "Pokaż cennik", "Cennik w nowej karcie"):
        odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
        assert not blad and "Start" in odczyt, odczyt
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, nazwa))
        assert not blad and "45 zł" in tekst, (nazwa, tekst)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
    wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Szukaj"), tekst="gęś")
    tekst, blad = wywolaj(p, "przegladarka_klawisz", klawisz="enter")
    assert not blad and "45 zł" in tresc(okno, okno.karta()), tekst


def test_klik_ktory_nie_otwiera_strony_nie_czeka_do_konca(okno, adres):
    """Plik, odpowiedź bez strony i skok na tej samej stronie: zostaje stara strona, a czekanie się kończy."""
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    for nazwa, najdluzej in (("Umowa", WOLNO_S + 4), ("Zapisz widok", WOLNO_S + 4), ("Na dół", 4)):
        odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=adres)
        assert not blad, odczyt
        start = time.monotonic()
        tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, nazwa))
        assert not blad and time.monotonic() - start < najdluzej, (nazwa, tekst)
        assert "Start" in tresc(okno, okno.karta()), nazwa


def test_przejscie_na_nowy_adres_w_tej_samej_karcie(okno, adres):
    karta = okno.karta()
    okno.nawiguj(karta, adres)
    okno.nawiguj(karta, f"{adres}/przeniesiona")
    assert "45 zł" in tresc(okno, karta)
    assert okno.historia(karta, -1) and "Start" in tresc(okno, karta)
    start = time.monotonic()
    with pytest.raises(BladPrzegladarki, match="przegladarka_pobierz|ERR_ABORTED"):
        okno.nawiguj(karta, f"{adres}/umowa.pdf")
    assert time.monotonic() - start < WOLNO_S + 4
    with pytest.raises(BladPrzegladarki, match="ERR_CONNECTION_REFUSED"):
        okno.nawiguj(karta, bez_serwera())
