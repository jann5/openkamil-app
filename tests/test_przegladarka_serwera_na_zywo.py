"""Przeglądarka serwera na prawdziwym Chromium: restart, pomoc człowieka na obrazie karty i brak pamięci.

Tylko Linux z Chromium. Strona jest lokalna: logowanie z ciasteczkiem „do zamknięcia przeglądarki” (bez daty), czyli
takim, które zwykłe uruchomienie Chromium kasuje, oraz logowanie w osobnym okienku.
"""

import base64
import os
import signal
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from openkamil import config, pamiec_procesow, uwaga
from openkamil.__main__ import migruj
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import serwer
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import znajdz

pytestmark = pytest.mark.skipif(
    not pamiec_procesow.LINUX or znajdz() is None or os.environ.get("OPENKAMIL_BEZ_PRZEGLADARKI") == "1",
    reason="tylko Linux z Chromium",
)
STYL = "<style>*{margin:0}input,button{position:absolute;left:100px;width:300px;height:40px}</style>"
LOGOWANIE = (
    STYL + '<title>Zaloguj się</title><form method="post"><input name="login" style="top:100px">'
    '<input name="haslo" type="password" style="top:200px"><button style="top:300px">Zaloguj</button></form>'
)


class Strona(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _oddaj(self, tresc: str, **naglowki: str) -> None:
        dane = f'<!doctype html><meta charset="utf-8">{tresc}'.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        for k, w in naglowki.items():
            self.send_header(k.replace("_", "-"), w)
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):
        kto = SimpleCookie(self.headers.get("Cookie", "")).get("kto")
        if self.path == "/przez-okienko" and not kto:
            self._oddaj(
                STYL
                + "<title>Sklep</title><button style='top:100px' onclick=\"window.open('/', 'o')\">Zaloguj</button>"
            )
        elif kto:
            self._oddaj(f"<title>Konto</title><p>Zalogowano: {kto.value}</p>")
        else:
            self._oddaj(LOGOWANIE)

    def do_POST(self):
        d = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        dobre = d.get("haslo") == ["zażółć-9"]
        self._oddaj("<p>Witaj</p>" if dobre else LOGOWANIE, **({"Set_Cookie": f"kto={d['login'][0]}"} if dobre else {}))


@pytest.fixture
def strona():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/"
    s.shutdown()


@pytest.fixture
def nowe_okno(tmp_path, monkeypatch):
    """Za każdym wywołaniem nowe okno na tym samym profilu, jak po restarcie Kamila."""
    monkeypatch.setattr(serwer, "_przejecia", {})
    config.ustawienia.cache_clear()
    migruj()
    okna = []

    def zrob() -> serwer.OknoSerwera:
        monkeypatch.setattr(npz, "_okno", None)
        okna.append(serwer.OknoSerwera(znajdz(), tmp_path / "profil"))
        return okna[-1]

    yield zrob
    for o in okna:
        o.zamknij()
    config.ustawienia.cache_clear()


def _tekst(o: serwer.OknoSerwera, karta: str) -> str:
    r = o.polecenie_karty(karta, "Runtime.evaluate", {"expression": "document.body.innerText", "returnByValue": True})
    return str((r.get("result") or {}).get("value") or "").strip()


def _czekaj(warunek, s: float = 10):
    koniec = time.monotonic() + s
    while time.monotonic() < koniec:
        if w := warunek():
            return w
        time.sleep(0.2)
    raise AssertionError("nie doczekałem się")


def _czlowiek_loguje(o: serwer.OknoSerwera, id_: str) -> None:
    """Człowiek patrzy na obraz i klika w miejsca na nim, tak jak na telefonie."""
    k = o.klatka_przejecia(id_, 105 * 1024)
    assert base64.b64decode(k["dane"])[:2] == b"\xff\xd8" and len(k["dane"]) * 3 // 4 <= 105 * 1024

    def klik(y: int) -> None:
        o.wejscie_przejecia(id_, {"rodzaj": "klik", "x": 200 / k["szerokosc"], "y": y / k["wysokosc"]})

    klik(120)
    o.wejscie_przejecia(id_, {"rodzaj": "tekst", "tekst": "ola"})
    klik(220)
    o.wejscie_przejecia(id_, {"rodzaj": "tekst", "tekst": "zażółć-9"})
    o.wejscie_przejecia(id_, {"rodzaj": "klawisz", "klawisz": "Enter"})


def test_czlowiek_loguje_sie_na_obrazie_a_logowanie_zostaje_po_restarcie(nowe_okno, strona):
    o = nowe_okno()
    karta = o.karta()
    o.nawiguj(karta, strona)
    r = o.przejmij(karta, "logowanie", sprawdz=True)
    assert r["formularz"] and r["id"]
    with pytest.raises(CzlowiekMaOkno):
        o.nawiguj(karta, strona)
    inna = o.nowa_karta(strona)  # na innej karcie Kamil pracuje dalej
    assert "Zaloguj" in _tekst(o, inna)
    _czlowiek_loguje(o, r["id"])
    _czekaj(lambda: _tekst(o, karta) == "Witaj")
    o.zakoncz_przejecie(r["id"], uwaga.ZROBIONE)
    o.nawiguj(karta, strona)
    assert _tekst(o, karta) == "Zalogowano: ola"
    assert "Headless" not in str(o.polecenie_karty(karta, "Runtime.evaluate", {"expression": "navigator.userAgent"}))
    o.zamknij()

    o = nowe_okno()
    karta = o.karta()
    assert any(k["adres"] == strona for k in o.karty())  # karty też wracają
    o.nawiguj(karta, strona)
    assert _tekst(o, karta) == "Zalogowano: ola"


def test_okienko_logowania_widzi_czlowiek_a_kamil_wraca_na_swoja_karte(nowe_okno, strona):
    o = nowe_okno()
    karta = o.karta()
    o.nawiguj(karta, f"{strona}przez-okienko")
    id_ = o.przejmij(karta, "logowanie")["id"]
    k = o.klatka_przejecia(id_)
    o.wejscie_przejecia(id_, {"rodzaj": "klik", "x": 200 / k["szerokosc"], "y": 120 / k["wysokosc"]})
    _czekaj(lambda: o.klatka_przejecia(id_)["tytul"] == "Zaloguj się")
    _czlowiek_loguje(o, id_)
    _czekaj(lambda: _tekst(o, o._widok(karta)) == "Witaj")
    o.zakoncz_przejecie(id_, uwaga.ZROBIONE)
    o.nawiguj(karta, f"{strona}przez-okienko")
    assert _tekst(o, karta) == "Zalogowano: ola"


def test_strona_zamknieta_z_braku_pamieci_wczytuje_sie_od_nowa(nowe_okno, strona):
    o = nowe_okno()
    karta = o.karta()
    o.nawiguj(karta, strona)
    with pytest.raises(BladCDP, match="pamięci"):
        o.polecenie_karty(karta, "Page.crash", czas=5)
    assert "Zaloguj" in _tekst(o, karta)
    assert [n["stan"] for n in o.uwagi(karta)["strona"]] == ["wczytana_po_bledzie"]
    # Pada zaraz znowu: bez wczytywania w kółko, tylko powód i droga dalej, a karta nadaje się do pracy.
    with pytest.raises(BladCDP, match="pamięci"):
        o.polecenie_karty(karta, "Page.crash", czas=5)
    with pytest.raises(BladCDP, match="drugi raz z rzędu.*przegladarka_zamknij_karte"):
        _tekst(o, karta)
    o.nawiguj(karta, strona)
    assert "Zaloguj" in _tekst(o, karta)


def test_nagle_zabita_przegladarka_wstaje_z_kartami(nowe_okno, strona):
    o = nowe_okno()
    o.nawiguj(o.karta(), strona)
    time.sleep(3)  # Chromium dopisuje listę kart z krótkim opóźnieniem
    pid = int(os.readlink(o.profil / "SingletonLock").rpartition("-")[2])
    os.kill(pid, signal.SIGKILL)
    time.sleep(1)
    assert "Zaloguj" in _tekst(o, o.karta())  # następny krok sam ją uruchamia i wraca na tę samą stronę
