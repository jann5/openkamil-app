"""przegladarka_czekaj: strona robi coś sama przez dłuższy czas (generuje, dopisuje, pobiera), a Kamil czeka na wynik.

Prawdziwe strony lokalne w Chrome, w oknie aplikacji i w Chromium na serwerze."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openkamil import narzedzia
from openkamil.przegladarka import czekanie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.sterowanie import Sterowanie
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
STRONA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Studio</title></head><body><h1>Studio</h1>
<label>Opis <input id="opis" value="Obraz gotowy"></label>
<div id="praca"><button id="g" type="button">Generuj</button></div><p id="stan"></p><p id="tekst"></p>
<button type="button" id="p">Pisz odpowiedź</button> <button type="button" id="s">Otwórz projekt</button>
<button type="button" id="z">Zapytaj</button> <a href="/film.mp4">Pobierz film</a> <a href="/urwany.zip">Pobierz paczkę</a>
<a id="b" download="nagranie: 1.txt">Zapisz nagranie</a>
<script>
const e = (id) => document.getElementById(id);
let ile = 0;
function rysuj(zajety) {
  e('praca').innerHTML = '<button id="g" type="button"' + (zajety ? ' disabled' : '') + '>Generuj</button>';
  e('g').onclick = () => {
    ile++;
    setTimeout(() => { rysuj(true); e('stan').innerHTML = 'Gene<b>ruję</b> obraz ' + ile; }, 700);
    setTimeout(() => { rysuj(false); e('stan').textContent = 'Obraz gotowy, razem: ' + ile; }, 4000);
  };
}
rysuj(false);
e('p').onclick = () => { let n = 0; const t = setInterval(() => { e('tekst').textContent += ' słowo' + (++n);
  if (n === 8) clearInterval(t); }, 400); };
e('s').onclick = () => setTimeout(() => history.pushState({}, '', '/projekt/77'), 2500);
e('z').onclick = () => setTimeout(() => confirm('Użyć 10 kredytów?'), 2500);
e('b').href = URL.createObjectURL(new Blob(['raz dwa'], {type: 'text/plain'}));
</script></body></html>"""


class Studio(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        if self.path == "/film.mp4":
            self.send_header("Content-Disposition", "attachment")
            self.send_header("Content-Length", "400000")
            self.end_headers()
            for _ in range(8):
                self.wfile.write(b"f" * 50000)
                self.wfile.flush()
                time.sleep(0.5)
        elif self.path == "/urwany.zip":
            self.send_header("Content-Disposition", "attachment")
            self.send_header("Content-Length", "400000")
            self.end_headers()
            self.wfile.write(b"z" * 100000)
            self.wfile.flush()
            time.sleep(1)
            self.close_connection = True
        else:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(STRONA.encode())


@pytest.fixture
def studio(okno):  # noqa: ARG001, F811
    s = ThreadingHTTPServer(("127.0.0.1", 0), Studio)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, blad = wywolaj(p, "przegladarka_otworz", adres=f"http://127.0.0.1:{s.server_address[1]}/")
    assert not blad, odczyt
    yield p, odczyt
    s.shutdown()


def kliknij(p, odczyt: str, nazwa: str) -> str:
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, nazwa))
    assert not blad, tekst
    return tekst


def czekaj(p, **a) -> tuple[str, float]:
    start = time.monotonic()
    tekst, blad = wywolaj(p, "przegladarka_czekaj", **a)
    assert not blad, tekst
    return tekst, time.monotonic() - start


def test_generowanie_az_do_wyniku(studio):
    """Pole z tym samym tekstem się nie liczy, przycisk narysowany od nowa to ten sam przycisk, a „Generuję” pojawia się
    dopiero chwilę po kliknięciu. Za krótkie czekanie mówi, co widać, i nie każe klikać jeszcze raz."""
    p, odczyt = studio
    odczyt = kliknij(p, odczyt, "Generuj")
    tekst, _ = czekaj(p, tekst="obraz gotowy", sekundy=1)
    assert "jeszcze nie ma" in tekst and "Generuję obraz 1" in tekst.replace("Gene ruję", "Generuję"), tekst
    assert "tym samym wywołaniem" in tekst and czekanie.NIE_KLIKAJ in tekst and "\n[" not in tekst, tekst
    tekst, _ = czekaj(p, tekst="Wystąpił błąd | obraz gotowy")
    assert "Pojawił się tekst „obraz gotowy”" in tekst and "Obraz gotowy, razem: 1" in tekst, tekst

    odczyt = kliknij(p, tekst, "Generuj")
    tekst, s = czekaj(p, zniknie="Generuję")
    assert tekst.startswith("Zniknęło „Generuję”") and "razem: 2" in tekst and s > 1.5, tekst

    odczyt = kliknij(p, tekst, "Generuj")
    tekst, s = czekaj(p, aktywny=nr(odczyt, "Generuj"))
    assert "„Generuj” jest już aktywny" in tekst and "razem: 3" in tekst and s > 1.5, tekst


def test_dopisywanie_adres_i_okienko(studio):
    p, odczyt = studio
    odczyt = kliknij(p, odczyt, "Pisz odpowiedź")
    tekst, _ = czekaj(p, bez_zmian=2)
    assert "nie zmienia się od 2 s" in tekst and "słowo8" in tekst, tekst
    kliknij(p, tekst, "Otwórz projekt")
    tekst, _ = czekaj(p, adres="/projekt/")
    assert "Strona ma już ten adres" in tekst and "/projekt/77" in tekst, tekst
    kliknij(p, tekst, "Zapytaj")
    tekst, _ = czekaj(p, tekst="Nigdy tego nie będzie", sekundy=20)
    assert "Strona pyta w okienku" in tekst and "Użyć 10 kredytów?" in tekst, tekst


def test_pobieranie_do_konca(studio, tmp_path, monkeypatch):
    p, odczyt = studio
    kliknij(p, odczyt, "Pobierz film")
    tekst, _ = czekaj(p, pobranie=True)
    assert "Pobieranie się skończyło" in tekst and "Pobrano plik „film.mp4”" in tekst, tekst
    pliki = [f for f in tmp_path.rglob("film.mp4") if f.is_file() and "Pobrane" in f.parts]  # druga: pliki zlecenia
    assert [f.stat().st_size for f in pliki] == [400000] and f"{pliki[0]}" in tekst, tekst
    assert not [f for f in pliki[0].parent.rglob("*") if f.is_file() and f != pliki[0]]

    odczyt = kliknij(p, tekst, "Zapisz nagranie")
    tekst = odczyt if "Pobrano plik" in odczyt else czekaj(p, pobranie=True)[0]
    assert "Pobrano plik „nagranie_ 1.txt”" in tekst, tekst
    assert (pliki[0].parent / "nagranie_ 1.txt").read_text() == "raz dwa"

    odczyt = kliknij(p, tekst, "Pobierz paczkę")
    tekst = odczyt if "nie został pobrany" in odczyt else czekaj(p, pobranie=True)[0]
    assert "„urwany.zip”" in tekst and "nie został pobrany" in tekst and "przegladarka_pobierz" in tekst, tekst
    assert not list(tmp_path.rglob("urwany.zip"))


def test_czekanie_nie_trzyma_okna_i_konczy_sie_na_wiadomosc(studio):
    p, _ = studio
    p.bramka = Sterowanie()
    wynik: list[tuple[str, float]] = []
    w = threading.Thread(target=lambda: wynik.append(czekaj(p, tekst="Nigdy tego nie będzie", sekundy=30)))
    w.start()
    time.sleep(1.5)
    start = time.monotonic()
    with npz._blokada:
        assert time.monotonic() - start < 1
    p.bramka.zatrzymane.set()
    w.join(15)
    tekst, s = wynik[0]
    assert "zatrzymano" in tekst and s < 15, tekst


def test_od_razu_i_zle_podane(studio):
    p, odczyt = studio
    tekst, s = czekaj(p, tekst="STUDIO")
    assert "był na stronie od razu" in tekst and "bez_zmian" in tekst and s < 6, tekst
    tekst, _ = czekaj(p, zniknie="Przeliczam")
    assert "nie ma na stronie od początku" in tekst, tekst
    tekst, _ = czekaj(p, aktywny=nr(tekst, "Generuj"))
    assert "był aktywny przez cały czas" in tekst, tekst
    tekst, s = czekaj(p, sekundy=1)
    assert tekst.startswith("Minęło 1 s.") and "Studio" in tekst, tekst
    for arg in ({}, {"aktywny": 999}, {"zniknie": "[999]"}):
        tekst, blad = wywolaj(p, "przegladarka_czekaj", **arg)
        assert blad and ("podaj, na co czekać" in tekst or "nie ma elementu [999]" in tekst), tekst
