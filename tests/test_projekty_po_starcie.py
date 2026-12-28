"""To, co człowiek ma otwarte albo w zakładkach, działa od razu po starcie OpenKamil i na tym samym adresie: port zostaje,
zajęty wraca, program wstaje przy wejściu, a w odpowiedzi jest ten sam link co pod przyciskiem."""

import http.client
import json
import socket
import socketserver
import sys
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import komputer, narzedzia, pamiec, wykonawca
from openkamil.projekty import bramka, nasluch, pliki, pokaz, rejestr, serwer, wersje

piaskownica = pytest.mark.skipif(
    sys.platform == "win32" or not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy"
)
CZLOWIEK = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}


@pytest.fixture
def korzen(tmp_path, monkeypatch):
    monkeypatch.setattr(nasluch.Serwer, "serve_forever", lambda s: socketserver.BaseServer.serve_forever(s, 0.02))
    monkeypatch.setattr(nasluch, "ZWOLNI_S", 0.1)
    monkeypatch.setattr(nasluch, "CZESTO_S", 0.05)
    monkeypatch.setattr(narzedzia, "adres_serwera", lambda: "http://127.0.0.1:47615")
    monkeypatch.setattr(komputer, "siec_lokalna", lambda: True)
    k = tmp_path / "dane" / "praca" / "z1"
    k.mkdir(parents=True)
    yield k.resolve()
    serwer.zatrzymaj_wszystkie()
    bramka.zamknij()


def projekt(korzen, nazwa="kawa", tresci=None, **u):
    p = rejestr.zaloz(korzen, nazwa)
    p.sciezka.mkdir(parents=True, exist_ok=True)
    for k, v in (tresci or {"index.html": "<html><head></head>Kawa"}).items():
        pliki.zapisz(korzen, f"{p.folder}/{k}", v.encode())
    rejestr.zmien_ustawienia(p, u)
    rejestr.oznacz_pokazany(p.id)
    return p


def wejdz(p, port, sciezka="/", metoda="GET", **naglowki):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=70)
    try:
        c.request(metoda, sciezka, headers={"Host": f"{p.id}.localhost:{port}"} | naglowki)
        r = c.getresponse()
        return r.status, r.read().decode()
    finally:
        c.close()


def poczekaj(warunek, czas_s=10):
    koniec = time.monotonic() + czas_s
    while time.monotonic() < koniec:
        if warunek():
            return True
        time.sleep(0.02)
    return False


# --- adres ------------------------------------------------------------------------------------------------------------
def test_adres_wstaje_z_openkamil(korzen):
    """Nikt niczego nie kliknął ani o nic nie poprosił Kamila, a zakładka już działa."""
    p = projekt(korzen)
    port = bramka.port()
    bramka.zamknij()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), 1).close()
    bramka.przy_starcie()
    assert "Kawa" in wejdz(p, port, **CZLOWIEK)[1]
    assert bramka.adres(p) == f"http://{p.id}.localhost:{port}/" and bramka.zmiana_adresu(p) == ""


def test_bez_projektow_nic_nie_slucha(korzen):
    bramka.przy_starcie()
    assert not nasluch._serwery and rejestr.porty_bramki() == []


def test_klopot_z_portami_nie_zatrzymuje_startu(korzen, monkeypatch):
    projekt(korzen)
    monkeypatch.setattr(nasluch, "Serwer", lambda *_a: (_ for _ in ()).throw(OSError("brak")))
    bramka.przy_starcie()


def test_nowy_port_spoza_zakresu_rozdawanego_przez_system(korzen):
    projekt(korzen)
    assert bramka.port() in nasluch.ZAKRES


def test_zajety_port_ma_staly_zapasowy_i_wraca(korzen):
    p = projekt(korzen)
    staly = bramka.port()
    bramka.zamknij()
    with socket.create_server(("127.0.0.1", staly)):
        zapasowy = bramka.port()
        assert zapasowy != staly and "Kawa" in wejdz(p, zapasowy)[1]
        zdanie = bramka.zmiana_adresu(p)
        assert str(staly) in zdanie and bramka.adres(p) in zdanie
        bramka.zamknij()
        assert bramka.port() == zapasowy, "po następnym restarcie zapasowy adres jest ten sam"
        assert rejestr.porty_bramki() == [staly, zapasowy]
    assert poczekaj(lambda: bramka.port() == staly)
    assert bramka.zmiana_adresu(p) == ""
    for port in (staly, zapasowy):  # oba adresy ktoś mógł już dostać
        assert "Kawa" in wejdz(p, port)[1]
        assert bramka.projekt_z_adresu(f"http://{p.id}.localhost:{port}/x").id == p.id


def test_port_zwalniany_przez_poprzednia_wersje(korzen, monkeypatch):
    """Po aktualizacji stary OpenKamil jeszcze chwilę trzyma port: adres nie może się przez to zmienić na zawsze."""
    monkeypatch.setattr(nasluch, "ZWOLNI_S", 5.0)
    projekt(korzen)
    staly = bramka.port()
    bramka.zamknij()
    stary = socket.create_server(("127.0.0.1", staly))
    threading.Timer(0.4, stary.close).start()
    assert bramka.port() == staly and rejestr.porty_bramki() == [staly]


def test_port_ze_starszej_wersji_zostaje(korzen):
    p = projekt(korzen)
    with socket.create_server(("127.0.0.1", 0)) as g:
        wolny = g.getsockname()[1]
    d = json.loads(rejestr._plik().read_text())
    rejestr._plik().write_text(json.dumps(d | {"port": wolny}))
    assert bramka.adres(p) == f"http://{p.id}.localhost:{wolny}/"


# --- program wstaje przy wejściu --------------------------------------------------------------------------------------
WOLNY = """
import http.server, os, time
time.sleep(float(os.environ.get("ILE", "0")))
class A(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = ("GOTOWE " + os.environ["SECRET_KEY"]).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b)
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), A).serve_forever()
"""


@piaskownica
def test_czlowiek_widzi_ze_program_wstaje(korzen, monkeypatch):
    monkeypatch.setattr(bramka, "SZYBKO_S", 0.1)
    p = projekt(korzen, tresci={"s.py": WOLNY}, start="ILE=1 python3 s.py", tytul="Lista <kaw>")
    port = bramka.port()
    od = time.monotonic()
    stan, strona = wejdz(p, port, "/moje?a=1", **CZLOWIEK)
    assert stan == 200 and time.monotonic() - od < 1
    assert "Uruchamiam „Lista &lt;kaw&gt;”" in strona and "Starting" in strona and "<kaw>" not in strona
    assert json.loads(wejdz(p, port, "/_kamil/start")[1]) == {"czeka": True}
    assert poczekaj(lambda: not json.loads(wejdz(p, port, "/_kamil/start")[1])["czeka"])
    assert "GOTOWE" in wejdz(p, port, "/moje?a=1", **CZLOWIEK)[1]
    assert bramka.bledy(p.id) == [], "czekanie na start to nie błąd strony"


@piaskownica
def test_dane_i_sprawdzenie_czekaja_na_prawdziwa_odpowiedz(korzen, monkeypatch):
    monkeypatch.setattr(bramka, "SZYBKO_S", 0.1)
    p = projekt(korzen, tresci={"s.py": WOLNY}, start="ILE=0.5 python3 s.py")
    assert "GOTOWE" in wejdz(p, bramka.port(), "/dane", **{"Sec-Fetch-Mode": "cors"})[1]
    serwer.zatrzymaj(p.id)
    assert "GOTOWE" in wejdz(p, bramka.port(), Accept="text/html")[1]


@piaskownica
def test_nieudany_start_konczy_czekanie_bledem(korzen, monkeypatch):
    monkeypatch.setattr(bramka, "SZYBKO_S", 0.0)
    p = projekt(korzen, tresci={"a.txt": "x"}, start="sleep 0.3; echo koniec")
    port = bramka.port()
    assert "Uruchamiam" in wejdz(p, port, **CZLOWIEK)[1]
    assert poczekaj(lambda: not serwer.wstaje(p.id))
    stan, strona = wejdz(p, port, **CZLOWIEK)
    assert stan == 502 and "skończył się od razu" in strona


def test_podmiana_wersji_nie_zostawia_pustego_okna(korzen, monkeypatch):
    monkeypatch.setattr(bramka, "SZYBKO_S", 0.05)
    p = projekt(korzen)
    wersje._zmieniane.add(p.id)
    try:
        port = bramka.port()
        assert "Uruchamiam" in wejdz(p, port, **CZLOWIEK)[1]
        assert json.loads(wejdz(p, port, "/_kamil/start")[1]) == {"czeka": True}
    finally:
        wersje._zmieniane.discard(p.id)
    assert "Kawa" in wejdz(p, port, **CZLOWIEK)[1]


@piaskownica
def test_sekret_programu_przetrwa_restart(korzen):
    """Zalogowani w aplikacji zostają zalogowani, gdy program zasnął albo OpenKamil ruszył od nowa."""
    p = projekt(korzen, tresci={"s.py": WOLNY}, start="python3 s.py")
    pierwszy = wejdz(p, bramka.port())[1]
    serwer.zatrzymaj(p.id)
    bramka.zamknij()
    assert wejdz(p, bramka.port())[1] == pierwszy
    assert rejestr.sekret(p.id) in pierwszy and rejestr.sekret(p.id + rejestr.PROBA) not in pierwszy
    assert rejestr.sekret(projekt(korzen, "inna").id) != rejestr.sekret(p.id)


# --- link w odpowiedzi ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("bylo", "jest"),
    [
        ("Jest tu: http://{id}.localhost:55123/.", "Jest tu: {link}."),
        ("[Lista](http://{id}.localhost:55123)", "[Lista]({link})"),
        ("Panel: http://{id}.localhost:47711/panel/nowe?a=1, a reszta…", "Panel: {link}/panel/nowe?a=1, a reszta…"),
        ("<http://{id}--proba.localhost:55123/|otwórz>", "<{link}|otwórz>"),
        ("`http://{id}.localhost:55123/`", "`{link}`"),
        (
            "http://obca.localhost:3000/ i https://example.com/{id}",
            "http://obca.localhost:3000/ i https://example.com/{id}",
        ),
    ],
)
def test_w_tekscie_ten_sam_link_co_pod_przyciskiem(korzen, bylo, jest):
    p = projekt(korzen)
    link = pokaz.przycisk([p.id]).adres
    assert pokaz.popraw_adresy(bylo.format(id=p.id)) == jest.format(id=p.id, link=link)


def test_nieoddanego_projektu_link_nie_dotyczy(korzen):
    p = projekt(korzen)
    rejestr.oznacz_pokazany(p.id, False)
    t = f"http://{p.id}.localhost:5/"
    assert pokaz.popraw_adresy(t) == t


def test_odpowiedz_bez_nowego_pokazania_tez_ma_dobry_link(korzen):
    """„Jaki był adres tej listy?”: Kamil niczego nie pokazuje, tylko podaje adres ze stanu projektu."""
    p = projekt(korzen)
    w = wykonawca.Wynik(f"Proszę: http://{p.id}.localhost:55123/", None, True)
    t, przycisk = wykonawca._z_projektami(w, w.tekst, None)
    assert t == f"Proszę: http://127.0.0.1:47615/projekt/{p.id}" and przycisk is None


def test_sam_adres_w_zdaniu_nie_zabiera_podgladu_w_oknie(korzen):
    p = projekt(korzen)
    t = pokaz.z_linkami(f"Działa: http://{p.id}.localhost:55123/", [p.id], en=False)
    assert t.startswith(f"Działa: {pokaz.adres(p)}\n\n[Otwórz: ") and t.count("](") == 1
    b = pokaz.przycisk([p.id])
    assert pokaz.z_linkami("Działa.", [p.id], pomin=b) == "Działa."


def test_link_prowadzi_tez_do_podstrony(korzen, monkeypatch):
    from openkamil.ai.api import tylko_lokalnie

    p = projekt(korzen)
    app = FastAPI()
    app.include_router(pokaz.router)
    app.dependency_overrides[tylko_lokalnie] = lambda: None
    c = TestClient(app, follow_redirects=False)
    baza = f"http://{p.id}.localhost:{bramka.port()}/"
    for sciezka, cel in (("", ""), ("/", ""), ("/panel/a%20b?x=1", "panel/a%20b?x=1"), ("//zly.pl/", "zly.pl/")):
        o = c.get(f"/projekt/{p.id}{sciezka}")
        assert (o.status_code, o.headers["location"]) == (302, baza + cel)


def test_kamil_dostaje_link_dla_czlowieka(korzen):
    from openkamil.pamiec import Gdzie

    p = projekt(korzen)
    praca = narzedzia.Praca(Gdzie(pamiec.WLASCICIEL, "T1", prywatna=True), pamiec.WLASCICIEL)
    assert pokaz.link_czlowieka(praca, p) == f"Link dla człowieka, zawsze ten sam: {pokaz.adres(p)}"
    obca = narzedzia.Praca(Gdzie("slack:T1:U2", "T1", prywatna=True), "slack:T1:U2")
    assert pokaz.link_czlowieka(obca, p) == ""
