"""Czuwanie nad połączeniem z przekaźnikiem: martwe połączenie (po uśpieniu komputera, zmianie sieci) zrywamy i łączymy
od nowa, zamiast w nieskończoność uważać się za połączonych. Bez sieci: atrapa gniazda, które może „zamarznąć”."""

import queue
import threading
import time

from openkamil import czuwanie as cz
from openkamil.czuwanie import Czuwanie
from openkamil.telefon import Telefony

SZYBKO = {"ping_s": 0.05, "cisza_s": 0.3, "sprawdz_s": 0.02}


class Gniazdo:
    """Jak websockets.sync: iteracja blokuje do wiadomości; na „ping” odpowiada „pong”, chyba że połączenie zamarzło
    (półotwarte TCP: wysyłanie się „udaje”, a nic nie przychodzi). Zerwanie kończy iterację."""

    def __init__(self, zamarzniete=False):
        self.zamarzniete = zamarzniete
        self.wyslane: list[str] = []
        self._kolejka: queue.Queue = queue.Queue()
        self.zamkniete = threading.Event()

    def send(self, tekst):
        if self.zamkniete.is_set():
            raise ConnectionError("zamknięte")
        self.wyslane.append(tekst)
        if tekst == "ping" and not self.zamarzniete:
            self._kolejka.put("pong")

    def close(self):
        self.zamkniete.set()
        self._kolejka.put(None)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __iter__(self):
        while True:
            w = self._kolejka.get()
            if w is None:
                raise ConnectionError("połączenie zerwane")
            yield w


def czekaj(warunek, limit=3.0):
    koniec = time.time() + limit
    while not warunek() and time.time() < koniec:
        time.sleep(0.01)
    return warunek()


def test_zywe_polaczenie_dostaje_pong_i_nie_jest_zrywane():
    ws = Gniazdo()
    with Czuwanie(ws, "test", **SZYBKO) as c:
        for i, w in enumerate(ws):
            with c.praca():
                assert w == "pong"
            if i >= 10:  # ok. 0,5 s, czyli więcej niż cisza_s
                break
    assert not c.zerwane and not ws.zamkniete.is_set()


def test_martwe_polaczenie_jest_zrywane_po_ciszy():
    ws = Gniazdo(zamarzniete=True)
    with Czuwanie(ws, "test", **SZYBKO) as c:
        assert czekaj(ws.zamkniete.is_set)
    assert c.zerwane
    assert ws.wyslane and set(ws.wyslane) == {"ping"}


def test_podczas_obslugi_wiadomosci_cisza_sie_nie_liczy():
    ws = Gniazdo(zamarzniete=True)
    with Czuwanie(ws, "test", **SZYBKO) as c:
        with c.praca():
            time.sleep(0.6)  # długa obsługa: przekaźnik czeka w buforze, to nie jest martwe połączenie
            assert not c.zerwane
        assert czekaj(lambda: c.zerwane)


def test_po_uspieniu_komputera_zrywa_od_razu_wedlug_zegara_sciennego():
    """Zegar monotoniczny na Macu stoi w czasie uśpienia: liczymy ciszę zegarem ściennym, który po obudzeniu skacze."""
    teraz = [1000.0]
    ws = Gniazdo(zamarzniete=True)
    with Czuwanie(ws, "test", ping_s=15, cisza_s=40, sprawdz_s=0.02, zegar=lambda: teraz[0]) as c:
        time.sleep(0.1)
        assert not c.zerwane
        teraz[0] += 3600  # godzina snu
        assert czekaj(lambda: c.zerwane, 1.0)


def test_cofniety_zegar_nie_wstrzymuje_pingow():
    teraz = [1000.0]
    ws = Gniazdo()
    with Czuwanie(ws, "test", ping_s=15, cisza_s=40, sprawdz_s=0.02, zegar=lambda: teraz[0]):
        assert czekaj(lambda: len(ws.wyslane) == 1)
        teraz[0] -= 600  # zmiana czasu albo synchronizacja zegara
        assert czekaj(lambda: len(ws.wyslane) == 2, 1.0)


def test_telefony_lacza_sie_od_nowa_gdy_przekaznik_zamilkl(tmp_path, monkeypatch):
    """Cała pętla połączenia: pierwsze połączenie zamarza (jak po zmianie sieci), drugie działa. Wcześniej Kamil zostawał
    „połączony” z martwym gniazdem i telefon widział komputer jako wyłączony aż do restartu aplikacji."""
    monkeypatch.setattr(Telefony, "start", lambda self: None)
    gniazda = [Gniazdo(zamarzniete=True), Gniazdo()]
    adresy: list[str] = []

    def polacz(adres, **_):
        adresy.append(adres)
        return gniazda[len(adresy) - 1]

    t = Telefony(
        tmp_path,
        "wss://przekaznik.test/przekaznik",
        "https://strona.test/start/",
        lambda *a: ("", None, True),
        lambda: [],
        polacz_ws=polacz,
        czuwanie=SZYBKO,
    )
    t.paruj("iPhone")
    watek = threading.Thread(target=t._petla, daemon=True)
    watek.start()
    try:
        assert czekaj(lambda: t._polaczony and t._ws is gniazda[0])
        assert czekaj(gniazda[0].zamkniete.is_set), "martwe połączenie nie zostało zerwane"
        assert czekaj(lambda: t._polaczony and t._ws is gniazda[1], 4.0), "brak ponownego połączenia"
        assert len(adresy) == 2 and all("rola=komputer" in a for a in adresy)
    finally:
        t._stop.set()
        gniazda[1].close()
        watek.join(3)


def test_przerwa_miedzy_probami_rosnie_do_30_s():
    assert [cz.przerwa_po(p) for p in (1, 8, 16, 30)] == [2, 16, 30, 30]


def test_czekanie_na_kolejna_probe_liczy_zegar_scienny():
    """Po obudzeniu komputera nie czekamy reszty przerwy sprzed uśpienia."""
    teraz = [1000.0]
    stop = threading.Event()
    wynik = []
    w = threading.Thread(target=lambda: wynik.append(cz.czekaj(stop, 30, sprawdz_s=0.02, zegar=lambda: teraz[0])))
    w.start()
    time.sleep(0.1)
    assert w.is_alive()
    teraz[0] += 3600
    w.join(1)
    assert not w.is_alive() and wynik == [False]
    stop.set()
    assert cz.czekaj(stop, 30) is True
