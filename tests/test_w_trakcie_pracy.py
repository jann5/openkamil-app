"""Gdy praca trwa: pytanie o etap, „zatrzymaj wszystko”, długie polecenie, zerwane połączenie, koniec programu w tle."""

import json
import socket
import sys
import threading
import time

import httpx2 as httpx
import pytest
import uvicorn
from fastapi import FastAPI

from openkamil import config, narzedzia
from openkamil.__main__ import migruj
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.sterowanie import Sterowanie

GDZIE = Gdzie("wlasciciel")
SLACK = Miejsce("slack", "T1", "D1", "1.1")


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


def test_zawiadomienie_na_zywo_liczy_sie_dopiero_po_potwierdzeniu():
    st, poszlo, doszlo, nie_doszlo = Sterowanie(1), [], [], []
    st.podlacz(lambda id_, tekst: poszlo.append((id_, tekst)))
    assert st.zawiadom("skończył się program", lambda: doszlo.append(1), lambda: nie_doszlo.append(1))
    assert poszlo[0][1] == "skończył się program" and not st.koniec_tury()
    assert st.potwierdz(poszlo[0][0]) and doszlo == [1] and st.koniec_tury()
    st.zawiadom("drugi", lambda: doszlo.append(2), lambda: nie_doszlo.append(2))
    assert st.zamknij() == [] and doszlo == [1] and nie_doszlo == []  # to nie są słowa osoby: nie ma ich w reszcie
    st.zwroc_zawiadomienia()  # dopiero gdy zlecenie ma zapisany stan
    st.zwroc_zawiadomienia()
    assert nie_doszlo == [2]
    assert not st.zawiadom("po końcu", lambda: None, lambda: None)


def test_odpowiedz_na_pytanie_o_etap_idzie_pod_pytaniem():
    st, pod, postep = Sterowanie(1), [], []
    st.odpisz_pod = lambda tekst, pliki: pod.append(tekst)
    token, p = narzedzia.otworz(GDZIE, miejsce=SLACK, postep=postep.append, bramka=st)
    try:
        wynik, blad = narzedzia.wywolaj(p, "postep", {"tekst": "Policzone 200, liczę resztę.", "odpowiedz": True})
    finally:
        narzedzia.zamknij(token)
    assert not blad and "pod pytaniem" in wynik
    assert pod == ["Policzone 200, liczę resztę."] and postep == []
    assert p.odpowiedzi_w_trakcie == pod  # sprawdzenie końca wie, co osoba już dostała


def test_odpowiedzi_bez_limitu_a_po_dopisku_zdanie_idzie_od_razu():
    st, pod, postep = Sterowanie(1), [], []
    st.odpisz_pod = lambda tekst, pliki: pod.append(tekst)
    token, p = narzedzia.otworz(GDZIE, miejsce=SLACK, postep=postep.append, bramka=st)
    try:
        for i in range(25):
            narzedzia.wywolaj(p, "postep", {"tekst": f"Odpowiedź {i}", "odpowiedz": True})
        narzedzia.wywolaj(p, "postep", {"tekst": "Zbieram dane."})
        narzedzia.wywolaj(p, "postep", {"tekst": "Nadal zbieram."})
        st.dopisz("dodaj jeszcze kolumnę z marżą")
        stoi, _ = narzedzia.wywolaj(p, "postep", {"tekst": "Dobrze, dokładam marżę."})
        assert "kolumnę z marżą" in stoi  # najpierw widzi dopisek, potem pisze
        narzedzia.wywolaj(p, "postep", {"tekst": "Dobrze, dokładam marżę."})
    finally:
        narzedzia.zamknij(token)
    assert len(pod) == 25 and postep == ["Zbieram dane.", "Dobrze, dokładam marżę."]


def test_pokaz_wysyla_to_co_juz_jest_i_nie_zmienia_wyboru_do_konca():
    st, poszlo = Sterowanie(1), []
    st.odpisz_pod = lambda tekst, pliki: poszlo.append((tekst, [f.name for f in pliki]))
    token, p = narzedzia.otworz(GDZIE, miejsce=SLACK, bramka=st)
    try:
        (p.katalog_wynikow() / "szkic.csv").write_text("a;b\n1;2\n")
        wynik, blad = narzedzia.wywolaj(
            p, "postep", {"tekst": "Tyle mam, brakuje sum.", "odpowiedz": True, "pliki": ["szkic.csv"]}
        )
        zly, czy_blad = narzedzia.wywolaj(p, "postep", {"tekst": "x", "odpowiedz": True, "pliki": ["nie_ma.png"]})
    finally:
        narzedzia.zamknij(token)
    assert not blad and "pod pytaniem" in wynik and czy_blad
    assert poszlo == [("Tyle mam, brakuje sum.", ["szkic.csv"])]
    assert p.odpowiedzi_w_trakcie == ["Tyle mam, brakuje sum. [pod spodem pokazane pliki: szkic.csv]"]  # dla sędziego
    assert p.wybor.gotowe() == () and not p.wybor.postanowione  # o odpowiedzi końcowej Kamil decyduje osobno


def test_zatrzymaj_wszystko_mowi_co_zatrzymal():
    st = Sterowanie(1)
    st.zatrzymaj_w_watku = lambda: ["zlecenie „raport”", "program w tle „paragony”"]
    token, p = narzedzia.otworz(GDZIE, miejsce=SLACK, bramka=st)
    try:
        wynik, blad = narzedzia.wywolaj(p, "prace_zatrzymaj", {})
    finally:
        narzedzia.zamknij(token)
    assert not blad and "zlecenie „raport”; program w tle „paragony”" in wynik


def test_stop_nie_mowi_ze_nic_nie_dziala_gdy_praca_trwa_w_innym_watku():
    st, stop = Sterowanie(1), []
    trwa = {"100": "porównaj trzy programy", "200": "policz faktury"}

    def zatrzymaj(watek=None):
        if watek is None:
            return []
        stop.append(watek)
        return [f"zlecenie „{trwa.pop(watek)}”"]

    st.zatrzymaj_w_watku, st.inne_watki = zatrzymaj, lambda: list(trwa.items())
    token, p = narzedzia.otworz(GDZIE, miejsce=SLACK, bramka=st)
    try:
        wynik, blad = narzedzia.wywolaj(p, "prace_zatrzymaj", {})
        assert not blad and "nadal trwa" in wynik and "100: «porównaj trzy programy»" in wynik and stop == []
        wynik, blad = narzedzia.wywolaj(p, "prace_zatrzymaj", {"ktore": "100, 999"})
        assert not blad and stop == ["100"] and "Zatrzymane: zlecenie „porównaj trzy programy”" in wynik
        assert "999" in wynik and "200: «policz faktury»" in wynik  # reszta działa dalej i narzędzie to mówi
        wynik, blad = narzedzia.wywolaj(p, "prace_zatrzymaj", {"ktore": "200"})
    finally:
        narzedzia.zamknij(token)
    assert stop == ["100", "200"] and "trwa" not in wynik


@pytest.mark.skipif(sys.platform != "darwin", reason="polecenie w zsh na Macu")
def test_dlugie_polecenie_na_macu_oddaje_glos_gdy_osoba_pisze(tmp_path, monkeypatch):
    monkeypatch.setattr(ne.Path, "home", lambda: tmp_path)
    st = Sterowanie(1)
    monkeypatch.setattr(st, "obudz", lambda: True)
    p = narzedzia.Praca(GDZIE, bramka=st)
    od = time.monotonic()
    wynik = ne._polecenie(p, {"polecenie": "sleep 1; echo gotowe"})
    assert "pod id mac-1" in wynik and time.monotonic() - od < 0.9
    monkeypatch.setattr(st, "obudz", lambda: False)
    assert "gotowe" in narzedzia._powloka_podglad(p, {"id": "mac-1", "czekaj_s": 10})
    monkeypatch.setattr(st, "obudz", lambda: True)
    ne._polecenie(p, {"polecenie": "sleep 30"})
    assert "Zatrzymane: polecenie mac-2" in narzedzia._powloka_zatrzymaj(p, {"id": "mac-2"})
    assert p.polecenia_maca["mac-2"].przerwane == "na prośbę człowieka"


def test_program_bez_opisu_ma_nazwe_slowami_a_nie_kod():
    p = narzedzia.Praca(GDZIE, slowa=("Policz paragony  z folderu",))
    assert narzedzia._czekanie(p, {}, "mkdir -p x; cat > a.swift", "o").opis == (
        "praca nad zadaniem „Policz paragony z folderu”"
    )
    assert narzedzia._czekanie(p, {"opis": "liczę paragony"}, "x", "o").opis == "liczę paragony"


# --- zerwane połączenie -----------------------------------------------------------------------------------------------
@pytest.fixture
def serwer(monkeypatch):
    """Prawdziwy serwer narzędzi i jeden długi krok, który liczy, ile razy naprawdę ruszył."""
    ile: list[str] = []

    def krok(_p, nazwa, _argumenty):
        ile.append(nazwa)
        time.sleep(0.8)
        return f"wynik {len(ile)}", False

    monkeypatch.setattr(narzedzia, "_wywolaj_raz", krok)
    monkeypatch.setattr(narzedzia, "PONOWIENIE_PO_S", 0.3)
    app = FastAPI()
    app.include_router(narzedzia.router)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    watek = threading.Thread(target=srv.run, daemon=True)
    watek.start()
    while not srv.started:
        time.sleep(0.02)
    token, p = narzedzia.otworz(GDZIE)
    adres = f"http://127.0.0.1:{port}{narzedzia.SCIEZKA}"

    def wyslij(wiadomosc: dict, czekaj: float = 5.0) -> str:
        r = httpx.post(adres, json=wiadomosc, headers={"Authorization": f"Bearer {token}"}, timeout=czekaj)
        return json.dumps(r.json(), ensure_ascii=False) if r.content else ""

    yield wyslij, ile, p
    narzedzia.zamknij(token)
    srv.should_exit = True
    watek.join(5)


def _krok(id_: int) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "method": "tools/call", "params": {"name": "powloka_uruchom"}}


def test_powtorka_po_zerwaniu_dostaje_gotowy_wynik_raz(serwer):
    wyslij, ile, _ = serwer
    with pytest.raises(httpx.ReadTimeout):
        wyslij(_krok(1), czekaj=0.4)
    time.sleep(1.0)  # krok kończy się, zanim przyjdzie powtórka
    drugi = wyslij(_krok(2))
    assert "wynik 1" in drugi and "wcześniejszego uruchomienia" in drugi and len(ile) == 1
    trzeci = wyslij(_krok(3))  # świadome ponowne uruchomienie działa jak zawsze
    assert "wynik 2" in trzeci and "wcześniejszego" not in trzeci and len(ile) == 2


def test_anulowanie_bez_zerwania_tez_zostawia_wynik(serwer):
    wyslij, ile, _ = serwer
    watek = threading.Thread(target=wyslij, args=(_krok(1),))
    watek.start()
    time.sleep(0.4)
    wyslij({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
    watek.join(5)
    assert "wcześniejszego uruchomienia" in wyslij(_krok(2)) and len(ile) == 1


def test_wynik_ktory_doszedl_nie_wraca(serwer):
    wyslij, ile, p = serwer
    assert "wynik 1" in wyslij(_krok(1))
    assert "wynik 2" in wyslij(_krok(2)) and p.niedostarczone == {}
