"""Koniec pomocy na stronie sam wraca do zadania z rozmowy w aplikacji, także bez otwartego okna, i tylko raz."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia, prosby_okna, rozmowy_aplikacji, telefon, uwaga, wykonawca
from openkamil.ai import api
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji
from openkamil.jezyk_okna import JezykOkna
from openkamil.pamiec import BladPamieci
from openkamil.poczta import w_przegladarce
from openkamil.przegladarka import logowanie_z_telefonu as lzt
from openkamil.przegladarka import na_zywo
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import aplikacja
from openkamil.wykonawca import Wynik

from .test_formularz_okna import H, msgs, rozmowa, zlec
from .test_kolejka_trwala import czekaj_az, kolejka  # noqa: F401
from .test_logowanie_z_telefonu import ADRES, HASLO, LOGIN, Most, Telefon
from .test_przejmij_przegladarke import AtrapaOkna
from .test_telefon import kamil as telefony  # noqa: F401 - fixture

PROSBA = "sprawdź zamówienie w sklepie"
GOTOWE = "Gotowe, zrobione w przeglądarce Kamila."


class Kamil:
    """Zamiast modelu: pierwsza praca kończy się prośbą o pomoc na stronie."""

    def __init__(self, okno: AtrapaOkna):
        self.okno = okno
        self.prace: list[dict] = []
        self.prosby: list[str] = ["j1"]
        self.en = False
        self.przed_wynikiem = lambda: None
        self.stoi = threading.Event()
        self.stoi.set()
        self.w_trakcie: list = []

    def __call__(self, tekst, historia, _kontekst=None, _u=None, _katalog=None, **k):
        self.prace.append({"tekst": tekst, **k})
        if not self.prosby:
            assert self.stoi.wait(10)
            self.w_trakcie += k["sterowanie"].do_tury()
            k["sterowanie"].po_turze(True)
            return Wynik("Zamówienie jest w drodze.", "claude")
        id_ = self.prosby.pop(0)
        uwaga.zapisz(id_, "logowanie", "Zaloguj się do sklepu.", "sklep.example", "wlasciciel", "", en=self.en)
        self.okno.stany[id_] = "czeka"
        self.przed_wynikiem()
        return Wynik("Potrzebuję logowania.", "claude", prosby=(id_,))


@pytest.fixture
def most(monkeypatch):
    o = AtrapaOkna()
    monkeypatch.setattr(uwaga, "_prosby", {})
    monkeypatch.setattr(prosby_okna, "_do_poczty", {})
    monkeypatch.setattr(na_zywo, "_podglady", {})
    monkeypatch.setattr(na_zywo, "_okno", lambda: o)
    uwaga.ustaw_most(o.stan_przejecia, o.zakoncz_przejecie)
    yield o
    uwaga.ustaw_most(None, None)  # type: ignore[arg-type]


@pytest.fixture
def okno(kolejka, most, monkeypatch):  # noqa: F811
    kamil = Kamil(most)
    monkeypatch.setattr(wykonawca, "wykonaj_tekst", kamil)
    k = kolejka()
    k.zarejestruj(Rozmowa(aplikacja.KanalAplikacji(), lambda zl: "ok"))
    a = FastAPI()
    for r in (api.router, rozmowy_aplikacji.router):
        a.include_router(r)
    a.add_middleware(JezykOkna)
    yield TestClient(a, base_url="http://localhost", client=("127.0.0.1", 1), headers=H), kamil, most
    kamil.stoi.set()


def skonczone(zid: str) -> None:
    czekaj_az(lambda: msgs(zid)[-1].get("tekst") == "Zamówienie jest w drodze.")


def raz(kamil: Kamil) -> None:
    time.sleep(0.3)
    assert len(kamil.prace) == 2


def test_gotowe_w_pasku_przegladarki_przy_zamknietym_oknie(okno):
    _c, kamil, most = okno
    (p,) = zlec(_c, "p-1", PROSBA, historia=[])["prosby"]
    assert p["stan"] == "czeka" and msgs("p-1")[-1]["prosby"][0]["id"] == "j1"
    most.stany["j1"] = "zrobione"
    uwaga.sprawdz_teraz()  # tak samo pyta pętla w tle
    skonczone("p-1")
    _ty, _kamil, moja, _wynik = msgs("p-1")
    assert (moja["kto"], moja["tekst"]) == ("ty", GOTOWE)
    assert "kliknął „Gotowe”" in kamil.prace[1]["tekst"] and PROSBA in kamil.prace[1]["tekst"]
    assert kamil.prace[1]["slowa"][0] == PROSBA  # kliknięcie to nie słowa osoby
    raz(kamil)


def test_gotowe_w_podgladzie_przez_telefon_albo_link(okno):
    _c, kamil, most = okno
    zlec(_c, "p-2", PROSBA)
    pd = na_zywo.Podglad("bilet", "j1", 0.0)
    na_zywo.zakoncz(pd, uwaga.prosba("j1"), "zrobione")
    skonczone("p-2")
    assert most.zamkniete == [("j1", "zrobione")]
    raz(kamil)


def test_dwa_okna_i_telefon_nie_wznawiaja_drugi_raz(okno):
    c, kamil, most = okno
    zlec(c, "p-3", PROSBA)
    most.stany["j1"] = "zrobione"
    wyniki: list[dict] = []
    drogi = [
        lambda: wyniki.append(c.get("/ai/prosby/j1").json()),
        lambda: wyniki.append(c.get("/ai/prosby/j1").json()),
        lambda: wyniki.append(c.post("/ai/prosby/j1/koniec", json={"stan": "zrobione"}).json()),
        uwaga.sprawdz_teraz,
    ]
    watki = [threading.Thread(target=d) for d in drogi]
    for t in watki:
        t.start()
    for t in watki:
        t.join(10)
    assert [(w["stan"], w["polecenie"]) for w in wyniki] == [("zrobione", None)] * 3
    assert c.post("/ai/prosby/j1/wznow").json() == {"polecenie": None}
    skonczone("p-3")
    raz(kamil)


@pytest.mark.parametrize("stan", ["anulowane", "wygaslo"])
def test_przerwana_pomoc_niczego_nie_zaczyna(okno, stan):
    c, kamil, most = okno
    zlec(c, "p-4", PROSBA)
    most.stany["j1"] = stan
    k = c.get("/ai/prosby/j1").json()
    time.sleep(0.3)
    assert (k["stan"], k["polecenie"]) == (stan, None) and len(kamil.prace) == 1 and len(msgs("p-4")) == 2


def test_czlowiek_skonczyl_zanim_kamil_oddal_wynik(okno):
    c, kamil, most = okno

    def skoncz():
        most.stany["j1"] = "zrobione"
        uwaga.zakonczona("j1", uwaga.ZROBIONE)

    kamil.przed_wynikiem = skoncz
    zlec(c, "p-5", PROSBA)
    skonczone("p-5")
    raz(kamil)


def test_kiedy_w_rozmowie_trwa_juz_praca_dostaje_to_ona(okno):
    c, kamil, most = okno
    zlec(c, "p-6", PROSBA)
    kamil.stoi.clear()
    t = threading.Thread(target=lambda: zlec(c, "p-6", "a w ogóle to pilne", 11))
    t.start()
    czekaj_az(lambda: len(kamil.prace) == 2)
    most.stany["j1"] = "zrobione"
    uwaga.sprawdz_teraz()
    assert [m["kto"] for m in msgs("p-6")][-2:] == ["ty", "pracuje"] and msgs("p-6")[-2]["tekst"] == GOTOWE
    kamil.stoi.set()
    t.join(10)
    assert len(kamil.w_trakcie) == 1 and PROSBA in str(kamil.w_trakcie[0]) and kamil.w_trakcie[0].slowa == ""
    raz(kamil)


def test_druga_pomoc_w_tym_samym_zadaniu_nie_zagniezdza_polecen(okno):
    c, kamil, most = okno
    kamil.prosby = ["j1", "j2"]
    zlec(c, "p-7", PROSBA)
    for id_ in ("j1", "j2"):
        czekaj_az(lambda i=id_: uwaga.prosba(i) is not None and uwaga.prosba(i).wznow is not None)
        most.stany[id_] = "zrobione"
        uwaga.sprawdz_teraz()
    skonczone("p-7")
    assert len(kamil.prace) == 3 and uwaga.zadanie_z(kamil.prace[2]["tekst"]).strip() == PROSBA


def test_gdy_kolejka_nie_przyjmie_polecenie_bierze_jedno_okno(okno, monkeypatch):
    c, kamil, most = okno
    zlec(c, "p-8", PROSBA)
    monkeypatch.setattr("openkamil.kolejka.aktywna", lambda: None)
    most.stany["j1"] = "zrobione"
    assert PROSBA in c.get("/ai/prosby/j1").json()["polecenie"]
    assert PROSBA in c.post("/ai/prosby/j1/wznow").json()["polecenie"]
    assert c.post("/ai/prosby/j1/wznow").json() == {"polecenie": None}
    assert c.get("/ai/prosby/j1").json()["polecenie"] is None and len(kamil.prace) == 1


def test_usunieta_rozmowa_nie_wraca(okno):
    c, kamil, most = okno
    zlec(c, "p-9", PROSBA)
    assert c.delete("/ai/rozmowy/p-9").status_code == 200
    most.stany["j1"] = "zrobione"
    uwaga.sprawdz_teraz()
    raz_ = len(kamil.prace)
    time.sleep(0.3)
    assert raz_ == len(kamil.prace) == 1


def test_po_angielsku(okno):
    c, kamil, most = okno
    kamil.en = True
    zlec(c, "p-10", PROSBA)
    most.stany["j1"] = "zrobione"
    uwaga.sprawdz_teraz()
    skonczone("p-10")
    assert msgs("p-10")[2]["tekst"] == "Done, finished in Kamil’s browser."


def test_karta_na_czacie_nie_daje_polecenia_oknu(okno):
    c, _kamil, most = okno
    uwaga.zapisz("j5", "logowanie", "Zaloguj się.", "sklep.example", "wlasciciel", "")
    most.stany["j5"] = "czeka"
    wznowione: list[str] = []
    uwaga.przypisz(
        "j5",
        miejsce=Miejsce("aplikacja", "", "r", None),
        zadanie="raport",
        slowa="",
        wznow=lambda p: wznowione.append(p.id),
        odswiez=lambda _p: None,
    )
    most.stany["j5"] = "zrobione"
    k = c.get("/ai/prosby/j5").json()
    assert (k["stan"], k["polecenie"], wznowione) == ("zrobione", None, ["j5"])


# --- logowanie z telefonu i „Zaloguj się tutaj”: prośba zamyka się sama, bez „Gotowe” ------------------------------------
@pytest.fixture
def z_telefonu(okno, telefony, monkeypatch):  # noqa: F811
    c, kamil, most = okno
    monkeypatch.setattr(npz, "w_aplikacji", lambda: True)
    monkeypatch.setattr(npz, "na_serwerze", lambda: False)
    monkeypatch.setattr(npz, "ustawienia", lambda: SimpleNamespace(przegladarka=True, tryb_dostawcow="client_runtime"))
    monkeypatch.setattr(lzt, "CO_ILE_S", 0.05)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:8123")
    t, _ = telefony
    t.api = lambda *a, **k: None
    monkeypatch.setattr(telefon, "_telefony", t)
    return SimpleNamespace(c=c, kamil=kamil, most=most, strona=Most(most), telefon=Telefon(t, "iPhone Oli"))


def status(zid: str) -> str:
    with sesja() as s:
        return json.loads(s.get(RozmowaAplikacji, zid).dane)["status"]


@pytest.mark.parametrize("sposob", ["haslo", "udostepnione_zalogowanie"])
def test_zalogowanie_samo_wraca_do_zadania_i_tylko_raz(z_telefonu, sposob):
    z, zid = z_telefonu, f"p-12-{sposob[0]}"
    zlec(z.c, zid, PROSBA)
    bilet = na_zywo.adres("j1").rpartition("/")[2]
    if sposob == "haslo":
        assert z.telefon.wyslij(bilet, {"login": LOGIN, "haslo": HASLO})["ok"] is True
    else:
        assert all(z.telefon("login_wyslij", **czesc)["ok"] for czesc in z.telefon.czesci(bilet))
    assert len(z.kamil.prace) == 1 and status(zid) == "czeka"  # wysłane to jeszcze nie zalogowane
    z.strona.stan = {"krok": "zalogowano", "adres": ADRES}  # dalej nikt nie pyta: okno zamknięte, telefon bez zasięgu
    skonczone(zid)
    assert z.most.zamkniete == [("j1", "zrobione")]
    assert z.kamil.prace[1]["tekst"].startswith("Człowiek zalogował się z telefonu:")
    assert PROSBA in z.kamil.prace[1]["tekst"] and z.kamil.prace[1]["slowa"][0] == PROSBA
    # Wracają telefon i dwa okna, a pętla w tle pyta jeszcze raz.
    assert z.telefon("login_stan", bilet=bilet)["logowanie"]["koniec"] is True
    for _ in range(2):
        k = z.c.get("/ai/prosby/j1").json()
        assert (k["stan"], k["polecenie"]) == ("zrobione", None)
    assert z.c.post("/ai/prosby/j1/wznow").json() == {"polecenie": None}
    uwaga.sprawdz_teraz()
    raz(z.kamil)
    assert status(zid) == "gotowe"


def test_zalogowanie_i_gotowe_w_tej_samej_chwili_daja_jedno_wznowienie(z_telefonu):
    z = z_telefonu
    zlec(z.c, "p-13", PROSBA)
    bilet = na_zywo.adres("j1").rpartition("/")[2]
    z.strona.stan = {"krok": "zalogowano", "adres": ADRES}
    start = threading.Barrier(3)
    drogi = [
        lambda: z.telefon("login_stan", bilet=bilet),
        lambda: z.c.post("/ai/prosby/j1/koniec", json={"stan": "zrobione"}),
        uwaga.sprawdz_teraz,
    ]
    watki = [threading.Thread(target=lambda d=d: (start.wait(5), d())) for d in drogi]
    for t in watki:
        t.start()
    for t in watki:
        t.join(10)
    skonczone("p-13")
    raz(z.kamil)


def test_zalogowanie_przy_prosbie_o_platnosc_nie_wraca_do_zadania(z_telefonu):
    z = z_telefonu
    zlec(z.c, "p-14", PROSBA)
    uwaga.prosba("j1").powod = "platnosc"
    bilet = na_zywo.adres("j1").rpartition("/")[2]
    z.strona.stan = {"krok": "zalogowano", "adres": ADRES}
    assert "koniec" not in z.telefon("login_stan", bilet=bilet)["logowanie"]
    time.sleep(0.3)
    assert len(z.kamil.prace) == 1 and z.c.get("/ai/prosby/j1").json()["stan"] == "czeka"


# --- poczta: prośba powstaje dopiero po kliknięciu pod wynikiem ---------------------------------------------------------
def test_logowanie_do_poczty_z_rozmowy(okno, monkeypatch):
    c, kamil, most = okno
    kamil.prosby = []
    rozmowa("p-11", {"id": 1, "kto": "ty", "tekst": "odpisz Janowi"}, {"id": 2, "kto": "kamil", "tekst": "Połącz."})
    zlecenie = {"zid": "p-11", "tekst": "odpisz Janowi", "skad": "", "slowa": [], "wlasne": "odpisz Janowi"}
    prosby_okna.po_pracy({**zlecenie, "wybor": {}}, (), True)
    zalogowana = [False, True]

    def zacznij(_usluga, zadanie):
        uwaga.zapisz("g1", "logowanie", "Gmail", "mail.google.com", "aplikacja", "").zadanie = zadanie
        most.stany["g1"] = "czeka"
        return {"prosba": "g1", "zalogowana": None}

    def po_prosbie(id_, stan):
        if id_ == "g1" and stan == uwaga.ZROBIONE and not zalogowana[0]:
            raise BladPamieci("Gmail nadal prosi o logowanie.")

    monkeypatch.setattr(w_przegladarce, "zacznij", zacznij)
    monkeypatch.setattr(w_przegladarce, "po_prosbie", po_prosbie)
    dane = {"zadanie": "odpisz Janowi", "rozmowa": "p-11"}
    for w in range(2):
        assert c.post("/ai/poczta/przegladarka/gmail", json=dane).json()["prosba"]["stan"] == "czeka"
        k = c.post("/ai/prosby/g1/koniec", json={"stan": "zrobione"}).json()
        assert bool(k["blad"]) is (w == 0) and bool(k["polecenie"]) is (w == 0)
        assert len(kamil.prace) in (0, w)
        zalogowana.pop(0) if w == 0 else None
    skonczone("p-11")
    assert len(kamil.prace) == 1 and "odpisz Janowi" in kamil.prace[0]["tekst"]
