"""Zmiana w rozmowie dochodzi do okna i telefonu od razu, a gdy coś przepadnie, urządzenie wie, że ma zapytać o spis."""

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from openkamil import config, epoka_rozmow, rozmowy_aplikacji, telefon, telefon_na_zywo, zmiany_rozmow
from openkamil.__main__ import migruj
from openkamil.ai import api as ai_api
from openkamil.czynnosci import Czynnosc
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji
from openkamil.telefon_na_zywo import NaZywo
from openkamil.zmiany_rozmow import MAKS_NARAZ, Pisze, Zmiana, Zmiany, opisz
from tests.test_telefon import AtrapaPrzekaznika, od_telefonu, odpowiedzi, para, teraz_ms

H = {"X-OpenKamil": "1"}


def _m(id_: int, tekst: str = "a") -> dict:
    return {"id": id_, "kto": "ty", "tekst": tekst}


def _dane(*msgs: dict, **pola) -> str:
    return json.dumps({"id": "z1", "tytul": "T", "msgs": list(msgs), **pola})


def _opisz(stare: str | None, nowe: str | None, przed="1", po="2") -> dict:
    return opisz(Zmiana("z1", przed, po, stare, nowe), "e", lambda d: d)


# ---------- co się zmieniło ----------


def test_zmiana_niesie_tylko_to_co_inne():
    w = _opisz(_dane(_m(1), _m(2), _m(3), przypiete=True), _dane(_m(1), _m(2, "b"), _m(4), tytul="N"))
    assert w == {
        "typ": "zmiana",
        "rozmowa": "z1",
        "przed": "1",
        "po": "2",
        "epoka": "e",
        "pola": {"tytul": "N", "przypiete": None},
        "wiadomosci": [_m(2, "b"), _m(4)],
        "usuniete": [3],
        "ile": 3,
    }
    # Wiadomość wstawiona w środek: sam numer nie mówi, gdzie stoi.
    assert _opisz(_dane(_m(1), _m(3)), _dane(_m(1), _m(9), _m(3)))["kolejnosc"] == [1, 9, 3]


@pytest.mark.parametrize(
    ("stare", "nowe", "przed", "po"),
    [
        (None, _dane(_m(1)), None, "2"),
        (_dane(_m(1)), None, "1", None),
        (_dane(_m(1), _m(1)), _dane(_m(1)), "1", "2"),
        ("nie json", _dane(_m(1)), "1", "2"),
        (None, _dane(_m(1)), "1", "2"),
        (_dane({"tekst": "bez numeru"}), _dane(_m(1)), "1", "2"),
    ],
)
def test_czego_nie_da_sie_opisac_roznica_to_urzadzenie_pobiera(stare, nowe, przed, po):
    assert _opisz(stare, nowe, przed, po) == {"typ": "zmiana", "rozmowa": "z1", "przed": przed, "po": po, "epoka": "e"}


# ---------- zbieranie ----------


class Sluchacz:
    def __init__(self):
        self.jest, self.zmiany_, self.pisze_ = True, [], []

    def slucha(self):
        return self.jest

    def zmiany(self, zmiany, epoka):
        self.zmiany_.append((zmiany, epoka))

    def pisze(self, p):
        self.pisze_.append((time.monotonic(), p))


def _czekaj_na(warunek, limit=5.0) -> None:
    koniec = time.monotonic() + limit
    while not warunek() and time.monotonic() < koniec:
        time.sleep(0.01)
    assert warunek()


@pytest.fixture
def zbior():
    z, s = Zmiany(odstep_s=0.05, pisze_co_s=0.3), Sluchacz()
    z.podlacz(s)
    return z, s


def test_kilka_zapisow_naraz_idzie_jako_jedna_zmiana_od_pierwszej_do_ostatniej_wersji(zbior):
    z, s = zbior
    z.oglos([Zmiana("z1", "1", "2", "a", "b"), Zmiana("z2", None, "3", None, "x")], "e")
    z.oglos([Zmiana("z1", "2", "4", "b", "c")], "e")
    z.oglos([Zmiana("z2", "3", None)], "e")  # powstała i znikła, zanim ktokolwiek ją zobaczył
    _czekaj_na(lambda: s.zmiany_)
    assert s.zmiany_ == [([Zmiana("z1", "1", "4", "a", "c")], "e")]


def test_wszystko_naraz_albo_nowa_epoka_kaza_zapytac_o_spis(zbior):
    z, s = zbior
    z.oglos([Zmiana(f"z{i}", None, "1") for i in range(MAKS_NARAZ + 1)], "e")
    _czekaj_na(lambda: len(s.zmiany_) == 1)
    z.oglos([Zmiana("z1", "1", "2")], "e")
    z.oglos(None, "f")
    _czekaj_na(lambda: len(s.zmiany_) == 2)
    z.oglos([Zmiana("z1", "1", "2")], "f")
    z.oglos([Zmiana("z2", "1", "2")], "g")
    _czekaj_na(lambda: len(s.zmiany_) == 3)
    assert s.zmiany_ == [(None, "e"), (None, "f"), (None, "g")]


def test_blad_u_jednego_odbiorcy_nie_zatrzymuje_nastepnych_zmian(zbior):
    z, s = zbior
    z.oglos([Zmiana("z1", "1", "2")], "e")
    _czekaj_na(lambda: s.zmiany_)
    dobre, s.zmiany = s.zmiany, lambda *_: 1 / 0
    z.oglos([Zmiana("z1", "2", "3")], "e")
    time.sleep(0.15)
    s.zmiany = dobre
    z.oglos([Zmiana("z1", "3", "4")], "e")
    _czekaj_na(lambda: len(s.zmiany_) == 2)


def test_postep_idzie_najwyzej_raz_na_odstep_i_zawsze_konczy_sie_ostatnim(zbior):
    z, s = zbior
    start = time.monotonic()
    for i in range(40):
        z.pisze(Pisze("z1", 2, f"krok {i}", None))
        time.sleep(0.02)
    _czekaj_na(lambda: s.pisze_ and s.pisze_[-1][1].tekst == "krok 39")
    kiedy = [t for t, _ in s.pisze_]
    # Na zajętej maszynie przerwy w teście się wydłużają, więc liczba wiadomości zależy od tego, ile to naprawdę trwało.
    assert all(b - a >= 0.25 for a, b in zip(kiedy, kiedy[1:], strict=False))
    assert len(kiedy) <= 1 + (kiedy[-1] - start) / 0.25 and len(kiedy) < 40
    ile = len(kiedy)
    z.pisze(Pisze("z1", 2, "krok 39", None))  # to samo drugi raz nie idzie
    z.pisze(Pisze("z2", 2, "po pracy", None))
    z.koniec_pisania("z2")
    time.sleep(0.5)
    assert len(s.pisze_) == ile


def test_bez_sluchajacych_nic_nie_czeka_w_pamieci(zbior):
    z, s = zbior
    s.jest, nr = False, z.nr
    z.oglos([Zmiana("z1", "1", "2")], "e")
    z.pisze(Pisze("z1", 2, "krok", None))
    assert z.nr != nr and not z._zebrane and not z._pisze and z._watek is None


# ---------- okno na tym komputerze ----------


def test_czekanie_konczy_sie_przy_zmianie_po_czasie_i_przy_zamknieciu():
    async def proba() -> None:
        z = Zmiany()
        nr = z.nr
        assert await z.czekaj("stary", 5) == nr
        assert await z.czekaj(nr, 0.05) == nr
        czeka = asyncio.create_task(z.czekaj(nr, 5))
        await asyncio.sleep(0.05)
        threading.Thread(target=z.oglos, args=([Zmiana("z1", None, "1")], "e")).start()
        nowy = await asyncio.wait_for(czeka, 1)
        assert nowy != nr
        czekaja = [asyncio.create_task(z.czekaj(nowy, 5)) for _ in range(3)]
        await asyncio.sleep(0.05)
        z.zamknij()
        assert await asyncio.wait_for(asyncio.gather(*czekaja), 1) == [nowy] * 3
        assert await asyncio.wait_for(z.czekaj(nowy, 5), 1) == nowy
        assert not z._czekaja

    asyncio.run(proba())


# ---------- zapisy w bazie ----------


@pytest.fixture
def okno(monkeypatch):
    from openkamil.app import utworz_api

    config.ustawienia.cache_clear()
    migruj()
    epoka_rozmow.przy_starcie()
    z = Zmiany(odstep_s=0.05, pisze_co_s=0.1)
    for modul in (zmiany_rozmow, rozmowy_aplikacji, telefon):
        monkeypatch.setattr(modul, "zmiany", z)
    klient = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers=H)
    return klient, z


def _zapisz(klient, id_: str, *msgs: dict, wersja=None, **pola) -> dict:
    dane = {"id": id_, "tytul": "T", "status": "gotowe", "msgs": list(msgs), **pola}
    return klient.post("/ai/rozmowy", json={"rozmowy": [{"id": id_, "dane": dane, "wersja": wersja}]}).json()


def test_kazda_droga_zapisu_oglasza_zmiane_a_nieudana_nie(okno):
    klient, z = okno
    ogloszone = []
    z.oglos = lambda zm, epoka: ogloszone.append((zm, epoka)) if zm != [] else None
    w1 = _zapisz(klient, "z1", _m(1), {"id": 2, "kto": "pracuje", "tekst": "…"})["wersje"]["z1"]
    w2 = _zapisz(klient, "z1", _m(1), {"id": 2, "kto": "pracuje", "tekst": "…"}, _m(3), wersja=w1)["wersje"]["z1"]
    rozmowy_aplikacji.dopisz_zlecenie("z1", {"msgs": [_m(5)]})
    assert rozmowy_aplikacji.wstaw_przed_praca("z1", _m(4))
    assert klient.delete("/ai/rozmowy/z1").status_code < 300
    kroki = [zm[0] for zm, _ in ogloszone]
    assert [len(zm) for zm, _ in ogloszone] == [1] * 5 and {e for _, e in ogloszone} == {ogloszone[0][1]}
    assert (kroki[0].przed, kroki[0].po, kroki[1].przed, kroki[1].po) == (None, w1, w1, w2)
    # Każda zmiana zaczyna się tam, gdzie skończyła poprzednia: urządzenie, które ma jedną, przyjmie następną.
    assert all((b.przed, b.stare) == (a.po, a.nowe) for a, b in zip(kroki[:-2], kroki[1:-1], strict=True))
    assert (kroki[-1].przed, kroki[-1].po) == (kroki[-2].po, None)

    ogloszone.clear()
    klient.delete("/ai/rozmowy/z1")  # nie ma czego usuwać
    with pytest.raises(RuntimeError), rozmowy_aplikacji._zapisujac() as s:
        s.add(RozmowaAplikacji(id="z9", dane=_dane(_m(1)), zmieniono=rozmowy_aplikacji._nowa_wersja()))
        s.flush()
        raise RuntimeError
    assert ogloszone == []
    with rozmowy_aplikacji.usuwanie_wszystkich():
        pass
    (wszystko,) = ogloszone
    with sesja() as s:
        assert wszystko == (None, epoka_rozmow.biezaca(s))


def test_blad_ogloszenia_nie_psuje_zapisu(okno, monkeypatch):
    klient, z = okno
    monkeypatch.setattr(z, "oglos", lambda *_: 1 / 0)
    assert _zapisz(klient, "z1", _m(1))["zapisane"] == 1


def test_okno_czeka_na_zmiane_tylko_z_tego_komputera(okno):
    klient, z = okno
    nr = klient.get("/ai/rozmowy/czekaj").json()["nr"]
    assert nr == z.nr
    threading.Timer(0.2, _zapisz, (klient, "z1", _m(1))).start()
    od = time.monotonic()
    assert klient.get("/ai/rozmowy/czekaj", params={"od": nr}).json()["nr"] != nr
    assert time.monotonic() - od < 5
    obcy = TestClient(klient.app, base_url="http://localhost", client=("10.0.0.7", 1), headers=H)
    assert obcy.get("/ai/rozmowy/czekaj").status_code == 403
    assert not telefon.telefon_api.dozwolone("GET", "/ai/rozmowy/czekaj")


# ---------- telefon ----------


class Karta:
    """Otwarta strona na sparowanym telefonie."""

    def __init__(self, t):
        self.t, (self.pokoj, self.urz, self.klucz), self.nr = t, para(t.paruj()["adres"]), 0

    def slucham(self, rozmowa=None, karta="k1", **kw) -> None:
        self.nr += 1
        tresc = {"id": f"{karta}-{self.nr}", "czas": teraz_ms(), "typ": "slucham", "karta": karta, "rozmowa": rozmowa}
        od_telefonu(self.t, self.pokoj, self.urz, self.klucz, {**tresc, **kw})

    def dostane(self, ile: int) -> list[dict]:
        moje = lambda: [w for w in self.t._ws.wyslane if w["do"] == self.urz]  # noqa: E731
        _czekaj_na(lambda: len(moje()) >= ile)
        return [telefon.odszyfruj(self.klucz, self.pokoj, self.urz, "k2t", w["dane"]) for w in moje()]


@pytest.fixture
def telefony(okno, monkeypatch):
    klient, z = okno
    monkeypatch.setattr(telefon.Telefony, "start", lambda self: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    t = telefon.telefony()
    t._ws = AtrapaPrzekaznika()
    return klient, z, t


def test_telefon_mowi_ze_slucha_i_dostaje_same_zmienione_wiadomosci(telefony):
    klient, _, t = telefony
    a, spi = Karta(t), Karta(t)
    od_telefonu(t, a.pokoj, a.urz, a.klucz, {"id": "p", "czas": teraz_ms(), "typ": "ping"})
    assert "na_zywo" in odpowiedzi(t, a.pokoj, a.urz, a.klucz, 1)[0]["umie"]
    w1 = _zapisz(klient, "z1", _m(1))["wersje"]["z1"]  # nikt jeszcze nie słucha
    a.slucham()
    slucham = a.dostane(2)[1]
    assert (slucham["typ"], slucham["nr"]) == ("slucham", 0)
    w2 = _zapisz(klient, "z1", _m(1), _m(2, "nowa"), wersja=w1)["wersje"]["z1"]
    zmiana = a.dostane(3)[2]
    assert zmiana.pop("id") and zmiana.pop("epoka")
    assert zmiana == {
        "typ": "zmiana",
        "rozmowa": "z1",
        "przed": w1,
        "po": w2,
        "wiadomosci": [_m(2, "nowa")],
        "ile": 2,
        "seria": slucham["seria"],
        "nr": 1,
    }
    klient.delete("/ai/rozmowy/z1")
    assert (a.dostane(4)[3]["po"], a.dostane(4)[3]["nr"]) == (None, 2)
    # Numer w odpowiedzi mówi telefonowi, czy po drodze nic nie przepadło.
    a.slucham()
    assert (a.dostane(5)[4]["seria"], a.dostane(5)[4]["nr"]) == (slucham["seria"], 2)
    # Zmiany nie czekają w skrzynce przekaźnika, a telefon, który nie słucha, nie dostaje nic.
    assert all(w.get("tylko_teraz") for w in t._ws.wyslane[1:])
    assert not [w for w in t._ws.wyslane if w["do"] == spi.urz]


def test_po_usunieciu_danych_telefon_pyta_o_spis(telefony):
    _, _, t = telefony
    a = Karta(t)
    a.slucham()
    with rozmowy_aplikacji.usuwanie_wszystkich():
        pass
    zmiana = a.dostane(2)[1]
    assert (zmiana["rozmowa"], zmiana["przed"], zmiana["po"], "wiadomosci" in zmiana) == ("", None, None, False)


def test_postep_pracy_dostaje_tylko_telefon_z_ta_rozmowa_na_ekranie(telefony):
    _, _, t = telefony
    a, b = Karta(t), Karta(t)
    a.slucham("z1")
    b.slucham("z2")
    praca = ai_api.zacznij_prace("z1")
    praca.odpowiedz = 7
    try:
        praca.postep("Czytam faktury")
        praca.czynnosc(Czynnosc("poczta", "Szukam faktur"))
        pisze = a.dostane(2)[1]
        assert (pisze["typ"], pisze["rozmowa"], pisze["wiadomosc"]) == ("pisze", "z1", 7)
        assert pisze["tekst"] == "Czytam faktury" and "nr" not in pisze
        a.slucham(None)  # wyszedł z rozmowy
        a.dostane(3)
        praca.postep("Liczę")
        time.sleep(0.4)
        assert len(a.dostane(3)) == 3 and len(b.dostane(1)) == 1
    finally:
        ai_api.koniec_pracy("z1", praca)


def test_nikt_nie_slucha_po_koncu_odlaczeniu_i_czasie(telefony, monkeypatch):
    _, _, t = telefony
    a = Karta(t)
    a.slucham(czas=teraz_ms() - 3 * 60 * 1000)  # przeleżało w skrzynce
    a.slucham(karta="zła karta")
    assert not t.na_zywo.slucha()
    a.slucham(karta="k1")
    a.slucham(karta="k2")
    a.slucham(karta="k1", koniec=True)
    assert t.na_zywo.slucha()
    a.slucham(karta="k2", koniec=True)
    assert not t.na_zywo.slucha()
    a.slucham()
    t.odlacz(a.urz)
    assert not t.na_zywo.slucha()
    monkeypatch.setattr(telefon_na_zywo, "WAZNE_S", -1.0)
    b = Karta(t)
    b.slucham()
    t.na_zywo.zmiany(None, "e")
    assert not t.na_zywo.slucha() and len(b.dostane(1)) == 1


def test_zbyt_dluga_zmiana_idzie_bez_tresci():
    poszlo = []
    n = NaZywo(lambda urz, t: poszlo.append(t), 5000)
    n.slucham("u", {"id": "1", "czas": teraz_ms(), "karta": "k"})
    n.zmiany([Zmiana("z1", "1", "2", _dane(_m(1)), _dane(_m(1, "ż" * 4000)))], "e")
    assert {k: v for k, v in poszlo[1].items() if k not in ("id", "seria")} == {
        "typ": "zmiana",
        "rozmowa": "z1",
        "przed": "1",
        "po": "2",
        "epoka": "e",
        "nr": 1,
    }


def test_serwer_zespolu_nie_wysyla_rozmow_na_zywo(tmp_path, monkeypatch):
    monkeypatch.setattr(telefon.Telefony, "start", lambda self: None)
    t = telefon.Telefony(tmp_path, "wss://x", "https://strona.test/start/", lambda *a, **k: ("", None, True), list)
    t._ws = AtrapaPrzekaznika()
    a = Karta(t)
    a.slucham()
    assert not t.na_zywo.slucha() and t._ws.wyslane == []
