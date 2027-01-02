"""Obraz na żywo dla telefonu na słabym łączu: przychodzi po zmianie, w wielkości na miarę łącza, a ruch idzie raz."""

import threading
import time

import pytest

from openkamil import uwaga
from openkamil.przegladarka import na_zywo, zdalnie

from .test_przegladarka_serwera import _bilet
from .test_przejmij_przegladarke import okno  # noqa: F401 - fixture

KLIK = {"rodzaj": "klik", "x": 0.5, "y": 0.5}


@pytest.fixture
def z(okno, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zdalnie, "dziala", lambda: True)
    okno.obraz, okno.limity = "pierwszy", []

    def klatka(id_, najwyzej=None):
        okno.limity.append(najwyzej)
        return {**type(okno).klatka_przejecia(okno, id_), "dane": okno.obraz}

    monkeypatch.setattr(okno, "klatka_przejecia", klatka)
    doszlo, co = {}, threading.Condition()

    def wyslij(urz, odp, tylko_teraz=False):
        with co:
            doszlo[odp["id"]] = odp
            co.notify_all()

    z = zdalnie.Zdalnie(wyslij)
    b = _bilet(okno)

    def czekaj(mid, s=3.0):
        with co:
            co.wait_for(lambda: mid in doszlo, s)
        return doszlo.get(mid)

    def pytaj(mid, typ="okno_klatka", urz="tel", **dane):
        z.obsluz(urz, mid, typ, {"bilet": b, **dane})

    yield okno, pytaj, czekaj
    with z._ruch:
        z._pytania.clear()
        z._ruch.notify_all()


def test_obraz_wychodzi_dopiero_po_zmianie_na_stronie(z):
    okno, pytaj, czekaj = z  # noqa: F811
    pytaj("a", czekaj=8000)
    a = czekaj("a")
    assert a["obraz"] == "pierwszy" and a["czekal"] < 1000
    pytaj("b", czekaj=8000, mam=a["skrot"])
    assert czekaj("b", 0.7) is None
    okno.obraz = "drugi"
    b = czekaj("b")
    assert b["obraz"] == "drugi" and b["czekal"] >= 600
    # Bez zmian odpowiadamy po uzgodnionym czasie samym numerem, żeby telefon wiedział, że połączenie żyje.
    pytaj("c", czekaj=300, mam=b["skrot"])
    c = czekaj("c")
    assert "obraz" not in c and c["nr"] > b["nr"] and c["czekal"] >= 300


def test_ruch_budzi_czekanie_a_powtorzony_nie_dochodzi_drugi_raz(z, monkeypatch):
    okno, pytaj, czekaj = z  # noqa: F811
    monkeypatch.setattr(zdalnie, "RZADKO_S", 30)
    pytaj("a", czekaj=8000)
    a = czekaj("a")
    pytaj("b", czekaj=8000, mam=a["skrot"])
    time.sleep(0.1)
    okno.obraz = "po kliknięciu"
    for mid in ("r1", "r2"):
        pytaj(mid, "okno_ruch", nr=a["nr"], ruch=KLIK, raz="ten-sam")
        assert czekaj(mid)["ok"] is True
    assert czekaj("b")["obraz"] == "po kliknięciu"
    assert len(okno.ruchy) == 1
    pytaj("r3", "okno_ruch", nr=a["nr"], ruch=KLIK, raz="inny")
    assert czekaj("r3")["ok"] is True and len(okno.ruchy) == 2


def test_powtorka_nieudanego_ruchu_mowi_to_samo_co_za_pierwszym_razem(z, monkeypatch):
    _, pytaj, czekaj = z
    razy = []

    def pada(pd, ruch):
        razy.append(ruch)
        raise na_zywo.BladPodgladu(na_zywo.NIE_DOSZEDL)

    monkeypatch.setattr(na_zywo, "rusz", pada)
    pytaj("a")
    nr = czekaj("a")["nr"]
    for mid in ("r1", "r2"):
        pytaj(mid, "okno_ruch", nr=nr, ruch={"rodzaj": "tekst", "tekst": "abc"}, raz="x")
        assert czekaj(mid)["stan_okna"] == {"koniec": False, "tekst": na_zywo.NIE_DOSZEDL}
    assert len(razy) == 1


def test_nowe_pytanie_i_koniec_prosby_zamykaja_stare_czekanie(z):
    _, pytaj, czekaj = z
    pytaj("a")
    mam = czekaj("a")["skrot"]
    pytaj("stare", czekaj=8000, mam=mam)
    time.sleep(0.1)
    pytaj("nowe", czekaj=8000, mam=mam)
    uwaga.zakonczona("j1", "anulowane")
    assert czekaj("nowe")["stan_okna"]["koniec"] is True
    assert czekaj("stare", 0.3) is None


def test_wielkosc_obrazu_trzyma_sie_granic(z):
    okno, pytaj, czekaj = z  # noqa: F811
    for i, ile in enumerate((None, 50_000, 10, 10**9, "50000", True)):
        pytaj(f"k{i}", najwyzej=ile)
        assert czekaj(f"k{i}")["obraz"]
    duzo, malo = zdalnie.MAX_KLATKA, zdalnie.MIN_KLATKA
    assert okno.limity == [duzo, 50_000, malo, duzo, duzo, duzo]


def test_otwarte_okienko_strony_nie_przychodzi_w_kolko(z, monkeypatch):
    okno, pytaj, czekaj = z  # noqa: F811
    zwykla = okno.klatka_przejecia
    pyta = {"okienko": {"id": "1", "typ": "confirm", "tekst": "Na pewno?"}}
    monkeypatch.setattr(okno, "klatka_przejecia", lambda *a: pyta)
    pytaj("a", czekaj=8000)
    a = czekaj("a")
    assert a["okienko"]["tekst"] == "Na pewno?"
    pytaj("b", czekaj=8000, mam=a["skrot"])
    assert czekaj("b", 0.7) is None
    monkeypatch.setattr(okno, "klatka_przejecia", zwykla)
    assert czekaj("b")["obraz"] == "pierwszy"
