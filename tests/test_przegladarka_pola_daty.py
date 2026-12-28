"""Pola z wybierakiem przeglądarki (data, godzina, miesiąc, tydzień, suwak, kolor): wartość ma naprawdę trafić do pola."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia
from openkamil.przegladarka.strona import do_wybieraka
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, okno, pytestmark, wywolaj  # noqa: F401

POLA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Rezerwacja</title></head><body>
<label>Dzień <input type="date" id="dzien"></label> <label>Godzina <input type="time" id="godzina"></label>
<label>Termin <input type="datetime-local" id="termin"></label> <label>Miesiąc <input type="month" id="miesiac"></label>
<label>Tydzień <input type="week" id="tydzien"></label> <label>Kolor <input type="color" id="kolor"></label>
<label>Ile osób <input type="range" id="osob" min="1" max="8" step="1" value="1"></label>
<label>Zamknięte <input type="date" id="zamkniete" readonly value="2026-12-24"></label><p id="stan"></p>
<script>const s = {}; for (const z of ["input", "change"]) document.addEventListener(z, (e) => {
  s[e.target.id + ":" + z] = e.target.value; document.getElementById("stan").textContent = "STAN" + JSON.stringify(s) + "KONIEC"; });
</script></body></html>"""


def test_postac_dla_wybieraka():
    assert do_wybieraka("date", "05.01.2027") == "2027-01-05" == do_wybieraka("date", "2027-01-05")
    assert do_wybieraka("time", "9.05") == "09:05" and do_wybieraka("time", "17") == "17:00"
    assert do_wybieraka("datetime-local", "5.1.2027 godz. 9:30") == "2027-01-05T09:30"
    assert do_wybieraka("month", "3.2027") == "2027-03" and do_wybieraka("range", "12,5 %") == "12.5"
    assert do_wybieraka("", " 5.01.2027") == "5.01.2027"


class Strona(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(POLA.encode())


@pytest.fixture
def pola(okno):  # noqa: ARG001, F811
    s = ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"http://127.0.0.1:{s.server_address[1]}/")
    assert not blad, odczyt
    yield p, odczyt
    s.shutdown()


def test_wartosc_trafia_do_pola_i_do_strony(pola):
    p, odczyt = pola
    assert "pole daty i godziny „Termin”" in odczyt and "pole tygodnia „Tydzień”" in odczyt, odczyt
    ma_byc = {
        "Dzień": ("dzien", "5.01.2027", "2027-01-05"),
        "Godzina": ("godzina", "9:30", "09:30"),
        "Termin": ("termin", "2027-01-05 17:45", "2027-01-05T17:45"),
        "Miesiąc": ("miesiac", "2027-03", "2027-03"),
        "Tydzień": ("tydzien", "2027-W05", "2027-W05"),
        "Kolor": ("kolor", "#1A7F37", "#1a7f37"),
        "Ile osób": ("osob", "4", "4"),
    }
    for nazwa, (_, wpis, wartosc) in ma_byc.items():
        t, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, nazwa), tekst=wpis)
        assert not blad and wartosc in t, t
    po, _ = wywolaj(p, "przegladarka_odczyt")
    strona = json.loads(re.search(r"STAN(.*?)KONIEC", po)[1])  # co dostał program strony, nie co mówi narzędzie
    assert strona == {f"{id_}:{z}": w for id_, _, w in ma_byc.values() for z in ("input", "change")}


def test_zla_wartosc_nie_udaje_wpisanej(pola):
    p, odczyt = pola
    for nazwa, wpis, postac in (
        ("Dzień", "jutro", "RRRR-MM-DD"),
        ("Dzień", "2027-02-30", "RRRR-MM-DD"),
        ("Godzina", "wieczorem", "GG:MM"),
        ("Termin", "5.01.2027", "RRRR-MM-DD GG:MM"),
        ("Miesiąc", "marzec", "RRRR-MM"),
        ("Tydzień", "piąty", "RRRR-Wnn"),
        ("Ile osób", "12", "od 1 do 8"),
    ):
        t, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, nazwa), tekst=wpis)
        assert blad and "nie przyjęło" in t and postac in t, t
    t, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "Zamknięte"), tekst="2027-01-05")
    assert blad and "zablokowane do edycji" in t, t
