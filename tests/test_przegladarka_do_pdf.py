"""przegladarka_do_pdf: otwarta karta jako PDF w plikach zlecenia, cała i z zalogowaniem, a strona zostaje, jaka była.

W Chrome, w oknie aplikacji i w Chromium na serwerze, na prawdziwych stronach lokalnych."""

import io
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pypdf import PdfReader

from openkamil import narzedzia
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import aplikacja, do_pdf, widok
from tests.test_przegladarka_na_zywo import ANIA, GDZIE, WATEK, nr, pytestmark, wywolaj
from tests.test_przegladarka_na_zywo import okno as okno  # noqa: PLC0414 - fixture

__all__ = ["pytestmark"]
G = '<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>'
KROPKA = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='40' height='40'/>"
WIERSZE = "".join(f"<p>Wiersz {i} cennika palarni</p>" for i in range(1, 161))
STRONY = {
    # zwykła długa strona: przyklejony pasek na górze, cookies na dole i dalsza część dopiero po dojściu do końca
    "/cennik": f"""{G}Cennik: kawa/herbata</title><style>header{{position:fixed;top:0;left:0;right:0;background:#fff}}
#c{{position:fixed;bottom:0;left:0;right:0;background:#eee}}main{{margin-top:60px}}
#m{{position:fixed;top:0;left:-300px;width:300px;background:#fff}}#w{{display:none;background:#fff}}
@media(max-width:900px){{#w{{display:block;position:fixed;bottom:0}}}}</style></head><body><div id="m">Menu boczne</div><div id="w">Pasek mobilny</div>
<header>Palarnia Płomyk</header><main>{WIERSZE}<div id="d"></div></main><div id="c">Używamy ciasteczek</div><script>
let raz=0;onscroll=()=>{{if(!raz&&scrollY+innerHeight>document.body.scrollHeight-50){{raz=1;
setTimeout(()=>d.innerHTML='<p>Doczytany koniec cennika</p>',100)}}}}
const wasko=matchMedia('(max-width:900px)'),pasek=()=>{{document.getElementById('n')?.remove();if(wasko.matches)
document.body.insertAdjacentHTML('beforeend','<nav id="n" style="position:fixed;bottom:0">Pasek ze skryptu</nav>')}};
wasko.onchange=pasek;pasek()</script></body></html>""",
    # aplikacja w jednym oknie: dokument się nie przewija, przewija się tylko środek
    "/panel": f"""{G}Panel zamówień</title><style>html,body{{height:100%;margin:0;overflow:hidden}}
#a{{position:absolute;inset:0;display:flex;flex-direction:column}}#s{{flex:1;overflow-y:auto;min-height:0}}</style></head>
<body><div id="a"><nav>Menu panelu</nav><div id="s" style="overflow-y: scroll;">{WIERSZE}</div><footer>Stopka panelu</footer>
</div></body></html>""",
    # style do druku chowają treść
    "/schowana": f"""{G}Regulamin</title><style>@media print{{body *{{display:none}}}}</style></head><body>
<h1>Regulamin warsztatu</h1><p>Rezygnacja do 14 dni przed terminem.</p><p>Zwrot całej wpłaty.</p></body></html>""",
    "/potwierdzenie": f"""{G}Potwierdzenie 77</title></head><body><h1>Rezerwacja 77</h1><p>Sala Dębowa, 14 stycznia</p>
<button onclick="window.print()">Zapisz potwierdzenie</button></body></html>""",
    "/ramka": f"""{G}Dokument w ramce</title></head><body><h1>Umowa</h1>
<iframe src="/cennik" style="width:100%;height:300px"></iframe></body></html>""",
    "/z-plikiem": f"""{G}Dokument klienta</title></head><body><h1>Faktura 5</h1>
<embed type="application/pdf" src="/faktura5.pdf" style="width:100%;height:600px"></body></html>""",
    "/lista": f"""{G}Lista na raz</title></head><body style="margin:0"><div id="s" style="height:100vh;overflow:auto">
<div id="w" style="height:20000px;position:relative"></div></div><script>
const r=()=>{{const od=Math.floor(s.scrollTop/40);w.innerHTML='';for(let i=od;i<od+30&&i<500;i++){{const e=
document.createElement('p');e.textContent='Pozycja numer '+i;e.style='position:absolute;margin:0;top:'+i*40+'px';
w.append(e)}}}};s.onscroll=r;r()</script></body></html>""",
}
FAKTURA = f"""{G}Faktura FV/12/2026</title></head><body><h1>Faktura FV/12/2026</h1><p>Nabywca: Klub Szachowy Hetman</p>
<table><tr><td>Zegary turniejowe</td><td>1 240,00 zł</td></tr></table><p>Do zapłaty 1 240,00 zł</p></body></html>"""


@pytest.fixture
def adres():
    class S(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/wejdz":
                self.send_response(302)
                self.send_header("set-cookie", "sesja=ania; Path=/")
                self.send_header("location", "/faktura")
                self.end_headers()
                return
            t = STRONY.get(self.path, "")
            if self.path == "/faktura":
                t = (
                    FAKTURA
                    if "sesja=ania" in (self.headers["cookie"] or "")
                    else f"{G}Zaloguj się</title></head></html>"
                )
            self.send_response(200 if t else 404)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(t.encode())

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), S)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


@pytest.fixture
def p(okno):  # noqa: ARG001
    widok._ustawione.clear()
    yield narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    widok._ustawione.clear()


def js(okno, co):
    with okno._strona(okno.karta()) as c:
        r = c.wyslij("Runtime.evaluate", {"expression": co, "returnByValue": True})
    return r["result"].get("value")


def zapisz(p, baza, strona, **a):
    """(opis, teksty kartek, plik) po zapisaniu strony; wywołanie nie pokazuje karty zgody."""
    w, blad = wywolaj(p, "przegladarka_otworz", adres=baza + strona)
    assert not blad, w
    return drukuj(p, **a)


def drukuj(p, **a):
    w, blad = narzedzia.wywolaj(p, "przegladarka_do_pdf", a)
    assert not blad, w
    assert not p.szkice
    plik = p.katalog_wynikow() / re.search(r"jako „([^”]+\.pdf)”", w)[1]
    czytnik = PdfReader(io.BytesIO(plik.read_bytes()))
    return w, [s.extract_text() for s in czytnik.pages], plik


STAN = "JSON.stringify([document.documentElement.outerHTML.replace(/ style=\"\"/g, ''), scrollY])"


def test_dluga_strona_cala_i_bez_sladu(okno, adres, p):
    wywolaj(p, "przegladarka_otworz", adres=f"{adres}/cennik")
    js(okno, "scrollTo(0, 300)")
    w, kartki, plik = drukuj(p)
    calosc = "\n".join(kartki)
    assert len(kartki) > 2 and "Wiersz 1 cennika" in calosc and "Wiersz 160 cennika" in calosc
    assert "Doczytany koniec cennika" in calosc and "Kończy się:" in w and "nic nie wysłano" in w
    # przyklejone paski są raz, a nie na każdej kartce, na której zasłaniałyby wiersze
    assert calosc.count("Palarnia Płomyk") == 1 and calosc.count("Używamy ciasteczek") == 1
    assert calosc.count("Menu boczne") <= 1 and calosc.count("Pasek mobilny") <= 1
    assert calosc.count("Pasek ze skryptu") <= 1
    assert js(okno, "[!!document.getElementById('n'), innerWidth > 900]") == [False, True]
    assert plik.name == "Cennik- kawa-herbata.pdf" and "nie widzę" not in w
    szer, wys = PdfReader(plik).pages[0].mediabox[2:]
    assert abs(szer - 595) < 2 and abs(wys - 842) < 2  # A4
    assert js(okno, "getComputedStyle(document.querySelector('header')).position") == "fixed"
    assert js(okno, "scrollY") == 300 and js(okno, "window.__kamilDruk === undefined")
    assert drukuj(p)[2].name == "Cennik- kawa-herbata (2).pdf"


def test_srodek_z_wlasnym_paskiem(okno, adres, p):
    wywolaj(p, "przegladarka_otworz", adres=f"{adres}/panel")
    js(okno, "s.scrollTop = 120")
    przed = js(okno, STAN)
    w, kartki, _ = drukuj(p, nazwa="Zamówienia styczeń.pdf", poziomo=True, naglowek=True)
    calosc = "\n".join(kartki)
    assert "Wiersz 1 cennika" in calosc and "Wiersz 160 cennika" in calosc and "Stopka panelu" in calosc
    assert "„Zamówienia styczeń.pdf”" in w and f"1/{len(kartki)}" in kartki[0] and "/panel" in kartki[0]
    assert js(okno, STAN) == przed and js(okno, "s.scrollTop") == 120


def test_faktura_po_zalogowaniu(okno, adres, p):  # noqa: ARG001
    w, kartki, _ = zapisz(p, adres, "/wejdz")
    assert "Klub Szachowy Hetman" in kartki[0] and "Zaloguj" not in kartki[0] and "Do zapłaty" in w


def test_styl_druku_chowa_tresc(okno, adres, p):
    w, kartki, _ = zapisz(p, adres, "/schowana")
    assert "Rezygnacja do 14 dni" in kartki[0] and "wyglądzie z ekranu" in w
    assert js(okno, "matchMedia('screen').matches && !matchMedia('print').matches")


def test_przycisk_drukuj_na_stronie(okno, adres, p):
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres=f"{adres}/potwierdzenie")
    w, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Zapisz potwierdzenie"))
    if not isinstance(okno, aplikacja.OknoAplikacji):  # aplikacja sama zapisuje taki wydruk i mówi o pliku
        if not isinstance(w, str) or "przegladarka_do_pdf" not in w:
            w, blad = wywolaj(p, "przegladarka_odczyt")
        assert not blad and "chciała to wydrukować" in w and "przegladarka_do_pdf" in w
        assert "przegladarka_do_pdf" not in wywolaj(p, "przegladarka_odczyt")[0]  # mówimy raz
    _, kartki, _ = drukuj(p)
    assert "Sala Dębowa, 14 stycznia" in kartki[0]


def test_ramka_i_osadzony_dokument(okno, adres, p):  # noqa: ARG001
    _, kartki, _ = zapisz(p, adres, "/ramka")
    assert "Umowa" in kartki[0] and "Wiersz 160 cennika" in "\n".join(kartki)
    w, _, _ = zapisz(p, adres, "/z-plikiem")
    assert "osadzony dokument" in w and f"{adres}/faktura5.pdf" in w and "przegladarka_pobierz" in w


def test_lista_ktora_pokazuje_tylko_czesc(okno, adres, p):  # noqa: ARG001
    w, _, _ = zapisz(p, adres, "/lista")
    assert "nie widzę" in w and "Pozycja numer" in w


def test_z_widoku_telefonu(okno, adres, p):
    wywolaj(p, "przegladarka_otworz", adres=f"{adres}/cennik")
    wywolaj(p, "przegladarka_widok", ekran="telefon")
    szerokosc = js(okno, "innerWidth")
    _, kartki, plik = drukuj(p, do_rozmowy=True)
    assert "Wiersz 160 cennika" in "\n".join(kartki)
    assert js(okno, "innerWidth") == szerokosc and widok.jaki(okno, okno.karta()).ekran == "telefon"
    assert plik in p.pliki


def test_karta_z_pdf_oddaje_oryginal(monkeypatch):
    wolane = []

    class Okno:
        def dziala(self):
            return True

        def karta(self):
            return "k1"

        def karty(self):
            return [{"id": "k1", "tytul": "", "adres": "https://panel.example/f/12"}]

        def js(self, _karta, op, **_):
            assert op == "druk_start"
            return {"typ": "application/pdf", "adres": "https://panel.example/f/12", "tytul": "", "tresc": 0}

    from openkamil.przegladarka import narzedzia_przegladarki as npz

    monkeypatch.setattr(npz, "_moje", lambda _p: Okno())
    monkeypatch.setattr(npz, "_pilnuj_karty", lambda *_: None)
    monkeypatch.setattr(npz, "_zrodlo", lambda *_: None)
    monkeypatch.setattr(npz, "_pobierz", lambda _p, a: wolane.append(a) or "Pobrano")
    w = do_pdf._do_pdf(narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK), {"nazwa": "Faktura 12"})
    assert "oryginał" in w and wolane == [{"nazwa": "Faktura 12.pdf", "nr": None}]


def test_stara_aplikacja_mowi_co_zamiast():
    class Okno:
        def do_pdf(self, *_):
            raise aplikacja.OdmowaMostu("polecenie Page.printToPDF jest niedostępne")

    with pytest.raises(BladPamieci, match="Sprawdź aktualizacje.*przegladarka_odczyt"):
        do_pdf._drukuj(Okno(), "k1", {})


def test_nazwa_i_brakujace_kawalki():
    assert do_pdf._nazwa("", 'a/b: "c"?.pdf', "") == "a-b- -c"
    assert do_pdf._nazwa("", " .. ", "https://sklep.example/x") == "sklep.example"
    assert do_pdf._nazwa("", "", "") == "strona"
    assert do_pdf._brakuje(["Oferta ﬁrmy, 12 zł", "Inna"], "OFERTA FIRMY,\n12 zł") == ["Inna"]


def test_bez_karty_zgody():
    n = next(x for x in do_pdf.narzedzia() if x.nazwa == "przegladarka_do_pdf")
    assert n.czyta and json.dumps(n.schemat(), ensure_ascii=False).count("plik") >= 2
