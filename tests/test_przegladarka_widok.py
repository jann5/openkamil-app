"""przegladarka_widok: strona jak na telefonie, tablecie i w ciemnych kolorach, z listą tego, co jest zepsute.

W Chrome, w oknie aplikacji i w Chromium na serwerze, na prawdziwych stronach lokalnych."""

import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from openkamil import narzedzia
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import aplikacja, widok
from openkamil.przegladarka.widok import Widok
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
META = '<meta name="viewport" content="width=device-width,initial-scale=1">'
DOBRA = f"""<!doctype html><html lang="pl"><head><meta charset="utf-8">{META}<title>Dyżury</title><style>
:root{{color-scheme:light dark}} body{{font:16px sans-serif;margin:16px;background:#fff;color:#222}}
nav.duze{{display:flex;gap:20px}} nav.duze a{{display:block;padding:12px}} #menu{{display:none;padding:14px}}
@media(max-width:600px){{nav.duze{{display:none}} #menu{{display:block}}}}
@media(prefers-color-scheme:dark){{body{{background:#111;color:#eee}}}}
.dlugi{{height:1800px}} button{{padding:12px}}</style></head><body><h1>Dyżury przy ekspresie</h1>
<nav class="duze"><a href="/dobra">Grafik</a></nav><button id="menu">Menu</button>
<p><a href="/dobra" target="_blank" style="display:block;padding:12px">Otwórz obok</a></p>
<div class="dlugi">Lista</div><p>Stopka</p></body></html>"""
ZLA = f"""<!doctype html><html lang="pl"><head><meta charset="utf-8">{META}<title>Cennik</title><style>
body{{font:16px sans-serif;margin:0;background:#fff;color:#222}} table{{width:900px}} .mgla{{color:#e8e8e8}}
.drob{{font-size:8px}} .karuzela{{overflow-x:auto;width:200px}} .karuzela div{{width:2000px}}</style></head><body>
<h1>Cennik</h1><table id="tabela-cen"><tr><td>Kawa</td><td>12 zł</td></tr></table>
<p class="mgla">Rabat tylko do piątku</p><p class="drob">Regulamin promocji</p>
<div class="karuzela"><div>Zdjęcia oferty</div></div>
<button style="height:14px;padding:0;font-size:12px">Kup</button></body></html>"""
STARA = """<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>Stara strona</title></head>
<body><h1>Strona bez wersji na telefon</h1><p>Tekst</p></body></html>"""


@pytest.fixture
def adres():
    naglowki: list[dict] = []

    class S(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            naglowki.append({"sciezka": self.path, **{k.lower(): v for k, v in self.headers.items()}})
            t = {"/dobra": DOBRA, "/zla": ZLA, "/stara": STARA}.get(self.path, "").encode()
            self.send_response(200 if t else 404)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(t)

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), S)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", naglowki
    s.shutdown()


@pytest.fixture
def p(okno):  # noqa: ARG001
    widok._ustawione.clear()
    yield narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    widok._ustawione.clear()


def patrz(p, **a):
    """(opis, obraz) z udanego wywołania."""
    w, blad = wywolaj(p, "przegladarka_widok", **a)
    assert not blad, w
    assert isinstance(w, tuple), w
    return w[0], Image.open(io.BytesIO(w[1]))


def js(okno, co):
    with okno._strona(okno.karta()) as c:
        r = c.wyslij("Runtime.evaluate", {"expression": co, "returnByValue": True})
    return r["result"].get("value")


def test_telefon_i_z_powrotem(okno, adres, p):
    baza, naglowki = adres
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=f"{baza}/dobra")
    szeroko = js(okno, "innerWidth")
    assert "Grafik" in odczyt and "„Menu”" not in odczyt
    opis, obraz = patrz(p, ekran="telefon")
    assert "Widok: telefon, 390×844" in opis and "Nic nie wystaje" in opis and obraz.size == (780, 1688)
    assert (
        js(okno, "[innerWidth, navigator.maxTouchPoints, matchMedia('(pointer:coarse)').matches].join()")
        == "390,5,true"
    )
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    assert "„Menu”" in odczyt and "Grafik" not in odczyt and "Karta jest w widoku: telefon, 390×844" in odczyt
    # widok zostaje po wczytaniu innej strony, a serwis dostaje nazwę przeglądarki z telefonu
    wywolaj(p, "przegladarka_otworz", adres=f"{baza}/stara")
    ost = [n for n in naglowki if n["sciezka"] == "/stara"][-1]
    assert "Android" in ost["user-agent"] and "Mobile" in ost["user-agent"]
    opis, _ = patrz(p)
    assert "nie jest zrobiona na telefon" in opis and "przegladarka_otworz" not in opis
    # link w nowej karcie: dalej telefon
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=f"{baza}/dobra")
    po, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Otwórz obok"))
    assert not blad and "nowa karta" in po and "Karta jest w widoku: telefon" in po, po
    assert js(okno, "innerWidth") == 390
    opis, _ = patrz(p, ekran="tablet", poziomo=True)
    assert "tablet, 1180×820" in opis and js(okno, "innerWidth") == 1180
    opis, _ = patrz(p, ekran="komputer")
    assert "zwykłe okno" in opis and js(okno, "innerWidth") == szeroko
    wywolaj(p, "przegladarka_otworz", adres=f"{baza}/dobra")
    assert "Android" not in naglowki[-1]["user-agent"] and "Chrome/" in naglowki[-1]["user-agent"]
    assert js(okno, "navigator.maxTouchPoints") == 0


def test_co_jest_zepsute(okno, adres, p):  # noqa: ARG001
    wywolaj(p, "przegladarka_otworz", adres=f"{adres[0]}/zla")
    opis, _ = patrz(p, ekran="telefon", kolory="ciemne")
    assert "przewija się w bok: ma 900 px na ekranie 390 px" in opis, opis
    assert "tabela-cen" in opis or "12 zł" in opis, opis
    assert "Zdjęcia oferty" not in opis  # własny pasek przewijania: tak ma być
    assert "palcem" in opis and "„Kup”" in opis
    assert "„Rabat tylko do piątku”" in opis and "„Regulamin promocji”" in opis
    assert "nie ma ciemnego wyglądu" in opis
    opis, _ = patrz(p, ekran="komputer", kolory="zwykle")
    assert "przewija się" not in opis and "palcem" not in opis and "Rabat" in opis


def test_ciemne_i_cala_strona(okno, adres, p):
    wywolaj(p, "przegladarka_otworz", adres=f"{adres[0]}/dobra")
    opis, obraz = patrz(p, kolory="ciemne", ekran="telefon", cala=True)
    assert "ciemne kolory" in opis and "nie ma ciemnego" not in opis and "zlewa" not in opis, opis
    assert (
        obraz.size[1] > 1800
        and obraz.size[0] <= 390
        and max(obraz.convert("L").getpixel((3, y)) for y in (5, 900)) < 40
    )
    assert js(okno, "[innerWidth, innerHeight, scrollY].join()") == "390,844,0"
    # zerwane połączenie: karta dalej jest telefonem
    if k := getattr(okno, "_kanaly", {}).get(okno.karta()):
        k.zamknij()
        assert js(okno, "[innerWidth, matchMedia('(prefers-color-scheme:dark)').matches].join()") == "390,true"


def test_koniec_zlecenia_przywraca(okno, adres, p):
    wywolaj(p, "przegladarka_otworz", adres=f"{adres[0]}/dobra")
    szeroko = js(okno, "innerWidth")
    patrz(p, ekran="telefon", kolory="ciemne")
    widok.po_zleceniu(narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK))  # cudze zlecenie niczego nie zmienia
    assert js(okno, "innerWidth") == 390
    widok.po_zleceniu(p)
    assert js(okno, "[innerWidth, matchMedia('(prefers-color-scheme:dark)').matches].join()").startswith(f"{szeroko},")
    assert not widok._ustawione


# --- bez przeglądarki -------------------------------------------------------------------------------------------------
def test_argumenty():
    t = widok._z_argumentow(Widok(), {"ekran": "telefon"})
    assert (t.szer, t.wys, t.dotyk) == (390, 844, True)
    assert widok._z_argumentow(t, {"poziomo": True}).szer == 844
    assert widok._z_argumentow(t, {"kolory": "ciemne"}) == Widok("telefon", 390, 844, True, "ciemne")
    assert widok._z_argumentow(t, {}) == t
    assert not widok._z_argumentow(t, {"szerokosc": 1440}).dotyk
    assert widok._z_argumentow(t, {"szerokosc": 320}).dotyk
    assert widok._z_argumentow(t, {"ekran": "komputer"}).zwykly
    for zle in ({"szerokosc": 10}, {"ekran": "zegarek"}, {"poziomo": True}, {"kolory": "różowe"}):
        with pytest.raises(BladPamieci):
            widok._z_argumentow(Widok(), zle)


def test_stara_aplikacja_mowi_co_zamiast():
    class Okno:
        przegladarka = "glowna"

        def js(self, *_, **__):
            return {"ua": "Chrome/150"}

        def emuluj(self, *_):
            raise aplikacja.OdmowaMostu("polecenie Emulation.setDeviceMetricsOverride jest niedostępne")

    with pytest.raises(BladPamieci, match="Sprawdź aktualizacje.*przegladarka_zrzut"):
        widok.ustaw(Okno(), "k1", Widok("telefon", 390, 844, True), None)
    assert not widok._ustawione
