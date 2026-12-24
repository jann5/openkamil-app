"""Rozwijane listy przy przejęciu przeglądarki serwera, na prawdziwej przeglądarce i lokalnych stronach."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from openkamil import config
from openkamil.__main__ import migruj
from openkamil.przegladarka import listy_strony, na_zywo, serwer, zdalnie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.okno import BladPrzegladarki, znajdz

przegladarka = pytest.mark.skipif(
    znajdz() is None or os.environ.get("OPENKAMIL_BEZ_PRZEGLADARKI") == "1", reason="bez przeglądarki"
)
LISTA = """<style>*{margin:0} select,iframe,x-pole{position:absolute;left:100px;top:100px;width:300px;height:40px;border:0}
</style><script>window.zdarzenia = []; const z = (e) => zdarzenia.push(e.type);</script>
<label for="kraj">Kraj  dostawy</label><select id="kraj" oninput="z(event)" onchange="z(event)">
<option value="">Wybierz</option><optgroup label="Europa"><option>Polska</option><option disabled>Dania</option>
</optgroup><option hidden>Ukryta</option><option>Peru</option></select>"""


class Strona(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        sciezka, _, zrodlo = self.path.partition("?")
        tresc = {
            "/lista": LISTA,
            "/ramka": f'{LISTA.partition("<label")[0]}<iframe src="{zrodlo}" style="left:50px;top:60px;width:500px;'
            'height:300px;padding:7px;border:3px solid"></iframe>',
            "/cien": f"{LISTA.partition('<label')[0]}<x-pole></x-pole><script>document.querySelector('x-pole')"
            ".attachShadow({mode:'open'}).innerHTML = '<select style=\"width:300px;height:40px\">"
            "<option>A<option>B</select>'</script>",
            "/zwykle": f'{LISTA.partition("<label")[0]}<select multiple size="3"><option>A<option>B</select>'
            '<select disabled style="top:300px"><option>A</select>',
        }.get(sciezka, "")
        dane = f'<!doctype html><meta charset="utf-8"><title>Sklep</title>{tresc}'.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)


@pytest.fixture(scope="module")
def porty():
    s = [ThreadingHTTPServer(("127.0.0.1", 0), Strona) for _ in range(2)]
    for x in s:
        threading.Thread(target=x.serve_forever, daemon=True).start()
    yield [x.server_address[1] for x in s]
    for x in s:
        x.shutdown()


@pytest.fixture(scope="module")
def okno(tmp_path_factory):
    with pytest.MonkeyPatch.context() as m:
        m.setattr(serwer, "_przejecia", {})
        m.setattr(npz, "_okno", None)
        config.ustawienia.cache_clear()
        migruj()
        o = serwer.OknoSerwera(znajdz(), tmp_path_factory.mktemp("listy") / "profil")
        yield o
        o.zamknij()
    config.ustawienia.cache_clear()


@pytest.fixture
def czlowiek(okno, porty):
    """Człowiek na podanej stronie: klika w miejsce i widzi to, co dostałby na telefonie."""
    karta = okno.karta()
    ids = []

    def otworz(sciezka: str):
        for i in ids:
            okno.zakoncz_przejecie(i, "zrobione")
        okno.nawiguj(karta, f"http://127.0.0.1:{porty[0]}{sciezka}")
        ids.append(okno.przejmij(karta, "logowanie")["id"])

        def klik(x: int, y: int) -> dict:
            k = okno.klatka_przejecia(ids[-1])
            okno.wejscie_przejecia(ids[-1], {"rodzaj": "klik", "x": x / k["szerokosc"], "y": y / k["wysokosc"]})
            return okno.klatka_przejecia(ids[-1])

        def wybierz(o: dict, nr: object, ok: bool = True) -> dict:
            okno.wejscie_przejecia(ids[-1], {"rodzaj": "okienko", "okienko": o["id"], "ok": ok, "tekst": str(nr)})
            return okno.klatka_przejecia(ids[-1])

        def js(kod: str):
            r = okno.polecenie_karty(karta, "Runtime.evaluate", {"expression": kod, "returnByValue": True})
            return (r.get("result") or {}).get("value")

        return SimpleNamespace(klik=klik, wybierz=wybierz, js=js, klatka=lambda: okno.klatka_przejecia(ids[-1]))

    yield otworz
    for i in ids:
        okno.zakoncz_przejecie(i, "zrobione")


@przegladarka
def test_klik_w_liste_daje_jej_pozycje_a_wybor_widzi_strona(czlowiek):
    c = czlowiek("/lista")
    o = c.klik(200, 120)["okienko"]
    assert (o["typ"], o["tekst"], o["dalej"]) == ("lista", "Kraj dostawy", None)
    assert o["opcje"] == [
        {"nr": 0, "tekst": "Wybierz", "jest": True},
        {"nr": 1, "tekst": "Polska", "grupa": "Europa"},
        {"nr": 2, "tekst": "Dania", "grupa": "Europa", "nie": True},
        {"nr": 4, "tekst": "Peru"},
    ]
    assert "dane" in c.wybierz(o, 4)  # lista się zamyka i znowu widać stronę
    assert c.js("kraj.value + zdarzenia") == "Peruinput,change"
    assert "dane" in c.wybierz(c.klik(200, 120)["okienko"], "", ok=False)
    assert c.js("kraj.value + zdarzenia") == "Peruinput,change"


@przegladarka
def test_wyboru_nie_ma_gdy_lista_zmienila_sie_albo_zniknela(czlowiek):
    c = czlowiek("/lista")
    o = c.klik(200, 120)["okienko"]
    with pytest.raises(BladPrzegladarki):
        c.wybierz(o, 2)  # wyłączona pozycja: lista zostaje otwarta
    c.js("kraj.options[4].text = 'Chile'")
    with pytest.raises(BladPrzegladarki):
        c.wybierz(o, 4)
    assert c.js("kraj.value") == ""
    assert c.klik(200, 120)["okienko"]["opcje"][-1]["tekst"] == "Chile"
    c.js("kraj.add(new Option('Kuba'))")  # strona doczytała pozycje już po otwarciu
    assert c.klatka()["okienko"]["opcje"][-1]["tekst"] == "Kuba"
    c.js("kraj.remove()")
    assert "dane" in c.klatka()


@przegladarka
@pytest.mark.parametrize("skad", ["ta sama strona", "ten sam adres, inny port", "obca strona"])
def test_lista_w_ramce(czlowiek, porty, skad):
    baza = {
        "ta sama strona": "",
        "ten sam adres, inny port": f"http://127.0.0.1:{porty[1]}",
        "obca strona": f"http://localhost:{porty[0]}",
    }[skad]
    c = czlowiek(f"/ramka?{baza}/lista")
    o = c.klik(50 + 10 + 200, 60 + 10 + 120)["okienko"]
    assert [p["tekst"] for p in o["opcje"]] == ["Wybierz", "Polska", "Dania", "Peru"]
    c.wybierz(o, 1)
    assert [p["nr"] for p in c.klik(260, 190)["okienko"]["opcje"] if p.get("jest")] == [1]


@przegladarka
def test_lista_w_cieniu_strony_i_miejsca_ktore_listami_nie_sa(czlowiek):
    c = czlowiek("/cien")
    c.wybierz(c.klik(200, 120)["okienko"], 1)
    assert c.js("document.querySelector('x-pole').shadowRoot.querySelector('select').value") == "B"
    c = czlowiek("/zwykle")
    for y in (110, 320, 500):
        assert "dane" in c.klik(200, y)


@przegladarka
def test_bardzo_dluga_liste_oglada_sie_po_kawalku(czlowiek):
    c = czlowiek("/lista")
    c.js("for (let i = 0; i < 2100; i++) kraj.add(new Option('Miasto ' + i))")
    o = c.klik(200, 120)["okienko"]
    while o["dalej"]:
        poprzedni = o["opcje"][-1]["nr"]
        o = c.wybierz(o, f"od:{o['dalej']}")["okienko"]
        assert o["opcje"][0]["nr"] == poprzedni + 1
    assert o["opcje"][-1]["tekst"] == "Miasto 2099" and o["od"] > 0
    c.wybierz(o, o["opcje"][-1]["nr"])
    assert c.js("kraj.value") == "Miasto 2099"


def test_dluga_lista_miesci_sie_w_jednej_wiadomosci_na_telefon(monkeypatch):
    opcje = [{"nr": i, "tekst": "ż" * 60} for i in range(1000)]
    monkeypatch.setattr(listy_strony, "_wywolaj", lambda *a: {"tekst": "", "opcje": opcje, "dalej": None})
    listy = listy_strony.Listy(None)
    listy._otwarte["j1"] = listy_strony._Otwarta("a1", None, "", [])
    o = listy.otwarta("j1")
    assert o["dalej"] == len(o["opcje"]) and len(json.dumps(o)) < 110_000
    assert not listy.wybierz("j1", "a1", 999)  # tej pozycji człowiek nie widział


def test_niezmieniona_lista_nie_idzie_drugi_raz(monkeypatch):
    lista = {
        "id": "a1",
        "typ": "lista",
        "tekst": "Kraj",
        "opcje": [{"nr": 0, "tekst": "Polska"}],
        "od": 0,
        "dalej": None,
    }
    okno = SimpleNamespace(klatka_przejecia=lambda *a: {"okienko": lista})
    monkeypatch.setattr(na_zywo, "_okno", lambda: okno)
    z = zdalnie.Zdalnie(lambda *a, **k: None)
    pd, pr = na_zywo.Podglad("b", "j1", 0.0), SimpleNamespace(tytul="", opis="", barwa="")
    k = z._klatka(pd, pr, "")
    assert k["okienko"]["opcje"] == lista["opcje"]
    assert z._klatka(pd, pr, k["skrot"])["okienko"]["opcje"] is None
