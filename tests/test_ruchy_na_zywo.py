"""Przewijanie, najechanie, wstecz, odświeżanie i zamykanie kart na prawdziwych stronach (Chrome i okno aplikacji).

Strony są lokalne i celowo różne: lista, która doczytuje kolejne pozycje, tabela z własnym paskiem, lista pokazująca
tylko widoczne wiersze, okienko z regulaminem, menu z CSS i menu ze skryptu, które zamyka się po zjechaniu myszą.
"""

import contextlib
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice
from openkamil.przegladarka import okno as okno_mod
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno, OknoAplikacji
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import Przegladarka
from openkamil.przegladarka.serwer import OknoSerwera
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj  # noqa: F401
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

GLOWA = '<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{}</title><style>{}</style></head><body>'

# Oferty po 10; następne dochodzą dopiero po dojechaniu na dół, razem 40.
OFERTY = (
    GLOWA.format("Oferty", ".o{height:150px}")
    + """<h1>Oferty pracy</h1><div id="l"></div><p id="s">.</p><script>
let n = 0, trwa = false;
const dodaj = () => { for (let i = 0; i < 10; i++) { n++;
  l.insertAdjacentHTML('beforeend', `<div class="o">Oferta nr ${n}<br><button>Szczegóły ${n}</button></div>`); } trwa = false; };
dodaj();
new IntersectionObserver((w) => { if (w[0].isIntersecting && !trwa && n < 40) { trwa = true; setTimeout(dodaj, 500); } }).observe(s);
</script></body></html>"""
)

# Strona stoi w miejscu, przewija się tylko tabela (wiersze rysowane na bieżąco) i długie menu z boku.
MAGAZYN = (
    GLOWA.format(
        "Magazyn",
        "html,body{height:100%;margin:0;overflow:hidden}#m{position:fixed;left:0;top:0;width:200px;height:200px;"
        "overflow:auto}#t{position:fixed;left:220px;top:0;width:500px;height:400px;overflow:auto}"
        "#w{position:relative;height:20000px}#w button{position:absolute;height:36px;left:0}#m a{display:block;height:40px}",
    )
    + """<nav id="m"></nav><div id="t"><div id="w"></div></div><script>
for (let i = 1; i <= 30; i++) m.insertAdjacentHTML('beforeend', `<a href="#d${i}">Dział ${i}</a>`);
const rysuj = () => { const od = Math.floor(t.scrollTop / 40); w.innerHTML = '';
  for (let i = od; i < Math.min(500, od + 11); i++)
    w.insertAdjacentHTML('beforeend', `<button style="top:${i * 40}px">Towar ${i + 1}</button>`); };
t.onscroll = () => requestAnimationFrame(rysuj); rysuj();
</script></body></html>"""
)

REGULAMIN = (
    GLOWA.format(
        "Umowa", "body{height:3000px}#o{position:fixed;inset:100px;overflow:auto;background:#fff;height:200px}"
    )
    + """<p>Tło strony</p><div id="o" role="dialog" aria-modal="true"><h2>Regulamin</h2>
<div style="height:900px">Punkt 1</div><p>Punkt <b>ostatni</b> regulaminu</p><button>Zamknij</button></div></body></html>"""
)

MENU = (
    GLOWA.format(
        "Zamówienia",
        "#k:hover ul{display:block}ul{display:none;margin:0;padding:0}li a{display:block;height:30px}"
        "#dol{margin-top:1200px;height:300px}.akcje{visibility:hidden}",
    )
    + """<div id="k"><button>Konto</button><ul><li><a href="/oferty">Moje oferty</a></li><li><a href="/umowa">Umowa</a></li></ul></div>
<div id="dol"><div id="r"><button id="b">Wiersz 12</button> <span class="akcje" id="a"><button id="arch">Archiwizuj</button></span></div>
<p id="p"></p></div><script>
r.onmouseenter = () => setTimeout(() => { a.style.visibility = 'visible'; p.textContent = 'Ostatnia zmiana: wczoraj'; }, 200);
r.onmouseleave = () => { a.style.visibility = 'hidden'; p.textContent = ''; };
arch.onclick = () => { document.title = 'Zarchiwizowano'; };
</script></body></html>"""
)

FORMULARZ = (
    GLOWA.format("Zgłoszenie", "")
    + """<form method="post" action="/przyjete"><label>Opis <input name="o"></label><button>Wyślij</button></form>
<script>onbeforeunload = (z) => { if (document.querySelector('input').value && !window.poszlo) z.preventDefault(); };
document.forms[0].onsubmit = () => { window.poszlo = true; };</script></body></html>"""
)


class Serwer(BaseHTTPRequestHandler):
    wyslane = 0
    wejscia: list[str] = []

    def log_message(self, *_):
        pass

    def _oddaj(self, tresc: str) -> None:
        dane = tresc.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        Serwer.wejscia.append(self.path)
        strony = {
            "/oferty": OFERTY,
            "/magazyn": MAGAZYN,
            "/umowa": REGULAMIN,
            "/menu": MENU,
            "/zgloszenie": FORMULARZ,
        }
        licznik = GLOWA.format("Status", "") + f"<p>Wejście {Serwer.wejscia.count(self.path)}</p>"
        self._oddaj(strony.get(self.path, licznik))

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Serwer.wyslane += 1
        self._oddaj(GLOWA.format("Przyjęte", "") + "<p>Zgłoszenie przyjęte.</p>")


@pytest.fixture
def adres():
    Serwer.wyslane, Serwer.wejscia = 0, []
    s = ThreadingHTTPServer(("127.0.0.1", 0), Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


@pytest.fixture
def p(okno):  # noqa: ARG001 - okno przeglądarki na czas testu
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)


def rob(p, nazwa, **a) -> str:
    tekst, blad = wywolaj(p, nazwa, **a)
    assert not blad, tekst
    return tekst


def test_lista_ktora_doczytuje(p, adres):
    assert "Oferta nr 11" not in rob(p, "przegladarka_otworz", adres=f"{adres}/oferty")
    t = rob(p, "przegladarka_przewin")
    assert "niżej" in t and "Oferta nr 1\n" not in t and "Tekst strony" not in t, t
    t = rob(p, "przegladarka_przewin", kierunek="koniec")
    assert "doczytała nową treść" in t, t
    # Szukany tekst jest dopiero w czwartej porcji. Numer z odczytu po przewinięciu działa od razu.
    t = rob(p, "przegladarka_przewin", tekst="Oferta nr 37")
    assert "Znaleziono „Oferta nr 37”" in t and "Szczegóły 37" in t and "Szczegóły 12”" not in t, t
    rob(p, "przegladarka_kliknij", nr=nr(t, "Szczegóły 37"))
    t = rob(p, "przegladarka_przewin", tekst="Oferta nr 99")
    assert "Nie ma „Oferta nr 99” aż do końca" in t, t
    assert "To koniec" in rob(p, "przegladarka_przewin", kierunek="dol")
    t = rob(p, "przegladarka_przewin", kierunek="poczatek")
    assert "Oferty pracy" in t and "Widać 0–" in t, t


def test_czesc_strony_z_wlasnym_paskiem(p, adres):
    odczyt = rob(p, "przegladarka_otworz", adres=f"{adres}/magazyn")
    assert "Osobno przewija się część strony z: [1], " in odczyt and "Towar 30" not in odczyt, odczyt
    t = rob(p, "przegladarka_przewin")  # bez nr: największa przewijana część, czyli tabela
    assert "Towar 10”" in t and "Towar 1”" not in t and "Dział" not in t, t
    t = rob(p, "przegladarka_przewin", nr=nr(t, "Towar 12"), tekst="Towar 77")
    assert "Znaleziono" in t and nr(t, "Towar 77"), t
    odczyt = rob(p, "przegladarka_odczyt")
    t = rob(p, "przegladarka_przewin", nr=nr(odczyt, "Dział 1"), kierunek="koniec")
    assert "Dział 30" in t and "Towar" not in t and "To koniec" in t, t


def test_okienko_nad_strona(p, adres):
    rob(p, "przegladarka_otworz", adres=f"{adres}/umowa")
    t = rob(p, "przegladarka_przewin", tekst="punkt ostatni regulaminu")
    assert "Znaleziono" in t and "Zamknij" in t and "Tło strony" not in t, t


def test_menu_po_najechaniu(p, adres):
    odczyt = rob(p, "przegladarka_otworz", adres=f"{adres}/menu")
    assert "Moje oferty" not in odczyt and "Archiwizuj" not in odczyt
    t = rob(p, "przegladarka_najedz", nr=nr(odczyt, "Wiersz 12"))
    pojawilo = t.split("Pojawiło się:\n")[1].split("\n\n")[0]
    assert "Archiwizuj" in pojawilo and "Ostatnia zmiana: wczoraj" in pojawilo and "Konto" not in pojawilo, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Archiwizuj"))
    assert "Strona: Zarchiwizowano" in t, t
    t = rob(p, "przegladarka_najedz", nr=nr(t, "Konto"))
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Moje oferty"))
    assert "Strona: Oferty" in t, t
    t = rob(p, "przegladarka_najedz", nr=nr(t, "Szczegóły 1"))
    assert "Nic nowego się nie pojawiło" in t, t


def test_wstecz_dalej_i_odswiez(p, adres):
    rob(p, "przegladarka_otworz", adres=f"{adres}/status")
    tekst, blad = wywolaj(p, "przegladarka_historia", co="wstecz")
    assert blad and "przegladarka_karty" in tekst, tekst
    rob(p, "przegladarka_otworz", adres=f"{adres}/menu")
    assert "Strona: Status" in rob(p, "przegladarka_historia", co="wstecz")
    assert "Strona: Zamówienia" in rob(p, "przegladarka_historia", co="dalej")
    assert wywolaj(p, "przegladarka_historia", co="dalej")[1]

    rob(p, "przegladarka_otworz", adres=f"{adres}/status2")
    assert "Wejście 2" in rob(p, "przegladarka_historia", co="odswiez")
    rob(p, "przegladarka_otworz", adres=f"{adres}/status3#wynik")
    assert "Wejście 2" in rob(p, "przegladarka_historia", co="odswiez")


def test_odswiez_nie_wysyla_formularza_drugi_raz(p, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/zgloszenie")
    rob(p, "przegladarka_wpisz", nr=nr(t, "Opis"), tekst="Zepsuty zamek")
    t = rob(p, "przegladarka_odczyt")
    rob(p, "przegladarka_zatwierdz_klik", nr=nr(t, "Wyślij"), co="wyślę zgłoszenie")
    # Karta strony z krokiem do zatwierdzenia nie da się zamknąć przed decyzją człowieka.
    tekst, blad = wywolaj(p, "przegladarka_zamknij_karte")
    assert blad and "Zatwierdź" in tekst, tekst
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok and Serwer.wyslane == 1
    rob(p, "przegladarka_historia", co="odswiez")
    rob(p, "przegladarka_historia", co="wstecz")
    wywolaj(p, "przegladarka_historia", co="dalej")
    assert Serwer.wyslane == 1


def test_nowa_karta_i_zamykanie(p, okno, adres):
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/zgloszenie")
    rob(p, "przegladarka_wpisz", nr=nr(t, "Opis"), tekst="Zaczęte")
    rob(p, "przegladarka_klawisz", klawisz="tab")
    t = rob(p, "przegladarka_otworz", adres=f"{adres}/oferty", nowa_karta=True)
    assert "Strona: Oferty" in t and "w nowej karcie" in t
    ile = len(okno.karty())
    tekst, blad = wywolaj(p, "przegladarka_otworz", adres="http://127.0.0.1:1/", nowa_karta=True)
    assert blad and len(okno.karty()) == ile, tekst  # po nieudanym otwarciu nie zostaje pusta karta
    t = rob(p, "przegladarka_zamknij_karte")
    assert "Zamknięto kartę „Oferty”" in t and "Zgłoszenie" in t, t
    assert "Zaczęte" in rob(p, "przegladarka_odczyt")

    # Niezapisane dane: strona pyta, „zostań” zostawia kartę, „wyjdź” ją zamyka.
    t = rob(p, "przegladarka_zamknij_karte")
    assert "nie zamknęła" in t and "Wyjdź ze strony" in t, t
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Zostań na stronie"))
    assert "Zaczęte" in t, t
    t = rob(p, "przegladarka_zamknij_karte")
    t = rob(p, "przegladarka_kliknij", nr=nr(t, "Wyjdź ze strony"))
    if isinstance(okno, OknoAplikacji):
        assert "powtórz krok" in t, t
        t = rob(p, "przegladarka_zamknij_karte")
        assert "Zamknięto kartę „Zgłoszenie”" in t, t
    else:
        assert "karta się zamknęła" in t, t
    assert not re.search("Zgłoszenie", rob(p, "przegladarka_karty"))
    assert "Strona: Status" in rob(p, "przegladarka_otworz", adres=f"{adres}/status")


@pytest.mark.parametrize("okno", ["chrome"], indirect=True)
def test_okno_ktore_gasnie_z_ostatnia_karta(p, okno, adres, monkeypatch):
    """Poza Makiem Chrome kończy się sam po zamknięciu ostatniej karty; na Macu kończy go ten test."""
    koniec = threading.Event()

    def gas():
        while not koniec.wait(0.05):
            with contextlib.suppress(BladCDP):
                if okno._ws and okno.dziala() and not Przegladarka.karty(okno):
                    okno._przegladarka("Browser.close")

    if sys.platform == "darwin":
        monkeypatch.setattr(okno_mod, "sys", SimpleNamespace(platform="linux"))
        threading.Thread(target=gas, daemon=True).start()
    try:
        for _ in range(3):
            t = rob(p, "przegladarka_otworz", adres=f"{adres}/status")
            assert "Strona: Status" in t, t
            assert "To była ostatnia" in rob(p, "przegladarka_zamknij_karte")
        assert "about:blank" in rob(p, "przegladarka_karty")
    finally:
        koniec.set()


def test_karty_z_ktora_pomaga_czlowiek_kamil_nie_zamyka(p, okno, adres):
    if not isinstance(okno, OknoAplikacji | OknoSerwera):
        pytest.skip("przejęcie karty przez człowieka jest w oknie aplikacji i na serwerze")
    rob(p, "przegladarka_otworz", adres=f"{adres}/status")
    okno.przejmij(okno.karta(), "captcha", "Zaznacz pole", pokaz=False)
    tekst, blad = wywolaj(p, "przegladarka_zamknij_karte")
    assert blad and "człowiek" in tekst and len(okno.karty()) == 1, tekst
    # Czytać można; niczego, co ruszyłoby stronę pod ręką człowieka, już nie.
    rob(p, "przegladarka_odczyt")
    for co, a in (("historia", {"co": "odswiez"}), ("przewin", {"kierunek": "dol"}), ("przewin", {"tekst": "Status"})):
        tekst, blad = wywolaj(p, f"przegladarka_{co}", **a)
        assert blad and "człowiek" in tekst, (co, tekst)
    for op in ("cel", "fokus", "wybierz"):
        with pytest.raises(CzlowiekMaOkno):
            okno.js(okno.karta(), op, znacznik="x", nr=1, tekst="x")
