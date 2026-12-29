# ruff: noqa: F811  (fikstury z innych plików testów są też nazwami argumentów)
"""Krótka prośba w trakcie wielkiego zadania dostaje odpowiedź od razu, a nie po końcu przebiegu ani po pomocnikach.

Program AI jest udawany: długi przebieg trwa, dopóki wykonawca nie poprosi go o miejsce (`RunRequest.ustap`)."""

import threading
import time
from types import SimpleNamespace

import pytest
from test_dlugie_zadania import gotowe, po_czasie, program, skonczone  # noqa: F401  (fikstura)
from test_przerwana_praca import praca  # noqa: F401  (fikstura: prawdziwa kolejka i prawdziwy wykonawca)
from test_wykonawca import srodowisko  # noqa: F401  (fikstura)

from openkamil import kolejka as kol
from openkamil import narzedzia
from openkamil import wykonawca as w
from openkamil.providers.base import RunRequest
from openkamil.sterowanie import Sterowanie
from tests.providers.test_isolation import fake_adapter, new_store
from tests.test_kolejka_trwala import czekaj_az, dm


@pytest.fixture(autouse=True)
def szybko(monkeypatch):
    monkeypatch.setattr(w, "USTAP_PO_S", 0.3)
    monkeypatch.setattr(w, "USTAP_PO_NARZEDZIU_S", 0.2)


def przerwany_dla_prosby():
    return w.Przebieg([], uzyl=True, sesja="s-1", po_czasie=True, ustapil=True)


def pracuj_az_poprosza(req, czas: float = 15) -> bool:
    req.przy_sesji("s-1")  # jak prawdziwy program: dopiero wtedy jest do czego wrócić
    koniec = time.monotonic() + czas
    while time.monotonic() < koniec:
        if req.ustap():
            return True
        time.sleep(0.05)
    return False


def ciasno(monkeypatch, k, gdzie: str) -> None:
    """Jedno miejsce: na koncie AI („konto”) albo w kolejce zleceń („kolejka”)."""
    monkeypatch.setattr(w, "_miejsca", lambda ad: 1 if gdzie == "konto" else 4)
    k.naraz = 4 if gdzie == "konto" else 1


def krotka(r) -> None:
    r.przyjmij(dm("2.1", "U_BARTEK", "krótkie pytanie", rozmowa="D2"))


@pytest.mark.parametrize("gdzie", ["konto", "kolejka"])
def test_krotka_prosba_dostaje_miejsce_w_srodku_przebiegu(praca, program, monkeypatch, gdzie):
    monkeypatch.setattr(w, "MAX_BEZ_POSTEPU", 2)  # oddanie miejsca nie liczy się jako przebieg bez postępu
    kolejnosc: list[str] = []
    ruszylo = threading.Event()

    def krok(nr, req, p):
        if "krótkie pytanie" in req.prompt:
            kolejnosc.append("krótkie")
            return gotowe()
        kolejnosc.append("długie")
        if kolejnosc.count("długie") == 1:
            ruszylo.set()
            return przerwany_dla_prosby() if pracuj_az_poprosza(req) else gotowe("nie ustąpiło")
        return po_czasie() if kolejnosc.count("długie") == 2 else gotowe()

    polecenia = program(krok)
    k, kanal, r = praca.uruchom("claude")
    ciasno(monkeypatch, k, gdzie)
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
    assert ruszylo.wait(20)
    start = time.monotonic()
    krotka(r)
    skonczone_krotkie = lambda: any("Gotowe" in t for t in kanal.teksty("2.1"))  # noqa: E731
    czekaj_az(skonczone_krotkie, czas=10)
    assert time.monotonic() - start < 8
    skonczone(kanal)
    assert kolejnosc == ["długie", "krótkie", "długie", "długie"]
    powrot = polecenia[2]
    assert powrot.native_session == "s-1" and powrot.prompt.startswith(w.PO_USTAPIENIU[:40])


def test_nie_przerywa_w_trakcie_narzedzia_ani_gdy_nikt_nie_czeka(praca, program, monkeypatch):
    ruszylo, sprawdzone = threading.Event(), threading.Event()
    widzialem: list[bool] = []

    def krok(nr, req, p):
        if "krótkie pytanie" in req.prompt:
            return gotowe()
        if nr > 1:
            return gotowe()
        req.przy_sesji("s-1")
        time.sleep(0.5)
        widzialem.append(req.ustap())  # nikt nie czeka
        p.w_narzedziu.append("powloka_uruchom")
        ruszylo.set()
        time.sleep(1.5)
        widzialem.append(req.ustap())  # czeka, ale coś właśnie działa na zewnątrz
        p.w_narzedziu.remove("powloka_uruchom")
        p.narzedzie_skonczone = time.monotonic()
        widzialem.append(req.ustap())  # wynik narzędzia dopiero wraca do programu
        sprawdzone.set()
        widzialem.append(pracuj_az_poprosza(req, czas=5))
        return przerwany_dla_prosby()

    program(krok)
    k, kanal, r = praca.uruchom("claude")
    ciasno(monkeypatch, k, "konto")
    r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
    assert ruszylo.wait(20)
    krotka(r)
    assert sprawdzone.wait(20)
    skonczone(kanal)
    assert widzialem == [False, False, False, True]


@pytest.mark.parametrize("w_narzedziu", [False, True], ids=["miedzy_przebiegami", "w_pomocnicy_wynik"])
def test_krotka_prosba_nie_czeka_na_pomocnikow(praca, program, monkeypatch, w_narzedziu):
    puscic, czeka = threading.Event(), threading.Event()
    kolejnosc: list[str] = []

    def krok(nr, req, p):
        if req.pomocnik:
            puscic.wait(30)
            return gotowe("wynik części")
        if "krótkie pytanie" in req.prompt:
            kolejnosc.append("krótkie")
            return gotowe()
        kolejnosc.append("długie")
        if kolejnosc.count("długie") > 1:
            return gotowe()
        czesc = {"tytul": "Część 1", "polecenie": "zbadaj firmę"}
        wynik, zle = narzedzia.wywolaj(p, "pomocnicy_zlec", {"czesci": [czesc]})
        assert not zle, wynik
        czeka.set()
        if not w_narzedziu:
            return gotowe("Czekam na pomocników.")
        narzedzia.wywolaj(p, "pomocnicy_wynik", {})  # budzi go czekająca prośba, nie koniec pomocnika
        return przerwany_dla_prosby() if pracuj_az_poprosza(req) else gotowe("nie ustąpiło")

    program(krok)
    k, kanal, r = praca.uruchom("claude")
    ciasno(monkeypatch, k, "kolejka")
    try:
        r.przyjmij(dm("1.1", "U_ANIA", "zbierz dane o 30 firmach"))
        assert czeka.wait(20)
        krotka(r)
        czekaj_az(lambda: any("Gotowe" in t for t in kanal.teksty("2.1")), czas=10)
        assert not puscic.is_set() and kolejnosc[:2] == ["długie", "krótkie"]
    finally:
        puscic.set()
    skonczone(kanal)


def test_rutyna_nie_wypycha_dlugiej_pracy():
    kolejka = w.Kolejka(limit_s=5)
    dluga, rutyna, czlowiek = Sterowanie(1), Sterowanie(2), Sterowanie(3)
    rutyna.rutyna = 7

    def stan(kto: Sterowanie, przerwij: threading.Event):
        try:
            with kolejka.miejsce("konto", miejsca=1, przerwij=przerwij.is_set, sterowanie=kto):
                pass
        except w.Zatrzymane:
            pass

    with kolejka.miejsce("konto", miejsca=1, sterowanie=dluga):
        for kto, proszona in ((rutyna, False), (czlowiek, True)):
            koniec = threading.Event()
            t = threading.Thread(target=stan, args=(kto, koniec))
            t.start()
            time.sleep(0.3)
            assert ("konto" in dluga.prosby) is proszona
            koniec.set()
            t.join(5)
            assert not dluga.prosby  # zrezygnował, więc nikt nie musi ustępować


def test_swieza_prosba_to_tylko_nowe_zlecenie_czlowieka():
    def k(**inne):
        dane = {"kanal": "slack", "zespol": "T1", "rozmowa": "D1", "watek": "1.1", "zrodlo": "wiadomosc"}
        return SimpleNamespace(**{**dane, "proby": 0, "rutyna_id": None, **inne})

    swieze = kol.KolejkaZlecen._swieze
    zajete = {("slack", "T1", "D1", "1.1")}
    assert swieze(k(), zajete)
    assert not swieze(k(proby=1), zajete) and not swieze(k(rutyna_id=3), zajete)
    assert not swieze(k(zrodlo=kol.KARTA), zajete) and swieze(k(zrodlo=kol.KARTA), set())


def test_program_ustepuje_tak_jak_po_limicie_czasu():
    store = new_store()
    acct = store.account("claude", "ania", owner="U_ANIA")
    ad = fake_adapter("claude", store)
    poproszony = threading.Event()
    threading.Timer(1.0, poproszony.set).start()
    start = time.monotonic()
    evs = list(ad.run(acct, RunRequest(prompt="SLEEP", cwd=str(acct.home), max_seconds=30, ustap=poproszony.is_set)))
    assert time.monotonic() - start < 10
    assert any(e.kind == "error" and e.data.get("ustapil") and e.data.get("limit_czasu") for e in evs)
