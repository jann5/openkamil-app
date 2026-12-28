"""Po powrocie do starszej kopii brak rozmowy na komputerze nie znaczy, że ktoś ją usunął, a po „Usuń moje dane” nic
nie wraca ze śpiącego telefonu ani z drugiego okna."""

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from openkamil import config, epoka_rozmow, kopia_danych, rozmowy_aplikacji, telefon
from openkamil.__main__ import migruj
from openkamil.db import polaczenie as polaczenie_z_baza
from openkamil.db import sesja
from openkamil.db.modele import Meta, RozmowaAplikacji

H = {"X-OpenKamil": "1"}


@pytest.fixture
def api():
    from openkamil.app import utworz_api

    config.ustawienia.cache_clear()
    migruj()
    epoka_rozmow.przy_starcie()
    return TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers=H)


class Urzadzenie:
    """Tyle, ile okno i telefon pamiętają między pytaniami."""

    def __init__(self, api):
        self.api, self.epoka, self.widziane = api, "", 0

    def spis(self) -> dict:
        s = self.api.get("/ai/rozmowy/spis", params={"epoka": self.epoka, "widziane": self.widziane}).json()
        self.epoka = s["epoka"]
        self.widziane = max([int(r["wersja"]) for r in s["rozmowy"]], default=0)
        return s

    def zapisz(self, id_: str, tekst: str = "a", **pola) -> dict:
        dane = {"id": id_, "tytul": tekst, "status": "gotowe", "msgs": [{"id": 1, "kto": "ty", "tekst": tekst}]}
        cialo = {"epoka": self.epoka or None, "rozmowy": [{"id": id_, "dane": dane, "wersja": None, **pola}]}
        w = self.api.post("/ai/rozmowy", json=cialo).json()
        self.widziane = max([self.widziane, *map(int, w["wersje"].values())])
        return w


def _ids(s: dict) -> set[str]:
    return {r["id"] for r in s["rozmowy"]}


def _wroc_do_kopii() -> None:
    """Uszkodzony plik z danymi: ta sama droga co przy starcie aplikacji (__main__.serwer)."""
    plik = kopia_danych._baza()
    polaczenie_z_baza.silnik().dispose()
    for k in ("-wal", "-shm"):
        plik.with_name(plik.name + k).unlink(missing_ok=True)
    plik.write_bytes(b"\0" * 5000)
    assert kopia_danych.napraw()
    migruj()
    kopia_danych.po_przywroceniu()
    epoka_rozmow.przy_starcie()


def test_zwykly_restart_i_usuniecie_to_ta_sama_historia(api):
    tel = Urzadzenie(api)
    assert tel.spis()["inna_epoka"] is False
    for id_ in ("z1", "z2"):
        tel.zapisz(id_)
    tel.spis()
    pierwsza = tel.epoka
    # Najnowsza rozmowa usunięta gdzie indziej, potem restart: telefon ma ją zdjąć, a nie odesłać z powrotem.
    api.delete("/ai/rozmowy/z2")
    epoka_rozmow.przy_starcie()
    s = tel.spis()
    assert (s["inna_epoka"], s["wyczyszczono"], _ids(s)) == (False, None, {"z1"})
    assert tel.epoka != pierwsza
    # Bez zmian od ostatniego pytania wraca sama informacja, a nowy start Kamila zawsze jest zmianą.
    assert api.get("/ai/rozmowy/spis", params={"stan": s["stan"], "epoka": tel.epoka}).json()["bez_zmian"]
    epoka_rozmow.przy_starcie()
    assert not api.get("/ai/rozmowy/spis", params={"stan": s["stan"], "epoka": tel.epoka}).json()["bez_zmian"]
    assert len(s["stan"]) <= 80


@pytest.mark.tylko_sqlite
@pytest.mark.parametrize("start_po_kopii", [False, True])
def test_po_powrocie_do_kopii_brak_rozmowy_nie_znaczy_usunieta(api, start_po_kopii):
    tel, spiacy = Urzadzenie(api), Urzadzenie(api)
    tel.zapisz("z1")
    for u in (tel, spiacy):
        u.spis()
    kopia_danych.zrob(wymus=True)
    if start_po_kopii:  # telefon zna epokę, której kopia w ogóle nie ma
        epoka_rozmow.przy_starcie()
        tel.spis()
    tel.zapisz("z2")
    tel.spis()
    _wroc_do_kopii()
    # Zapis oparty na spisie sprzed powrotu do kopii nie wchodzi, dopóki telefon nie zapyta od nowa.
    assert (w := tel.zapisz("z3"))["inna_epoka"] and w["zapisane"] == 0
    s = tel.spis()
    assert (s["inna_epoka"], s["wyczyszczono"], _ids(s)) == (True, None, {"z1"})
    assert tel.zapisz("z2")["zapisane"] == 1
    assert (s := tel.spis())["inna_epoka"] is False and _ids(s) == {"z1", "z2"}
    # Urządzenie, które nie widziało nic późniejszego niż kopia, niczego nie musi łączyć.
    assert spiacy.spis()["inna_epoka"] is False


@pytest.mark.tylko_sqlite
def test_rozmowa_z_po_powrocie_do_kopii_nie_ukrywa_ze_telefon_ma_nowsze(api):
    tel, okno = Urzadzenie(api), Urzadzenie(api)
    tel.spis()
    kopia_danych.zrob(wymus=True)
    tel.zapisz("z1")
    _wroc_do_kopii()
    okno.spis()
    okno.zapisz("z9")  # wersja późniejsza niż wszystko, co widział telefon
    s = tel.spis()
    assert s["inna_epoka"] and _ids(s) == {"z9"}


def test_starsza_aplikacja_na_nowej_bazie_i_z_powrotem(api):
    """Cofnięta aktualizacja nie zna epok: nic nie podaje i niczego w nich nie psuje."""
    tel = Urzadzenie(api)
    tel.zapisz("z1")
    tel.spis()
    with sesja() as s:
        przed = {m.klucz: m.wartosc for m in s.scalars(select(Meta))}
    # Starsze okno i telefon: pytanie i zapis bez epoki działają jak dotąd.
    s = api.get("/ai/rozmowy/spis").json()
    assert (s["inna_epoka"], s["wyczyszczono"], _ids(s)) == (False, None, {"z1"})
    dane = {"id": "z2", "tytul": "b", "status": "gotowe", "msgs": []}
    assert api.post("/ai/rozmowy", json={"rozmowy": [{"id": "z2", "dane": dane}]}).json()["zapisane"] == 1
    with sesja() as s:
        assert {m.klucz: m.wartosc for m in s.scalars(select(Meta))} == przed
    # Telefon widział rozmowy zapisane przez starszą aplikację i zapomniał epokę (synchronizacjaRozmow.ts).
    tel.spis()
    tel.epoka = ""
    epoka_rozmow.przy_starcie()
    assert tel.spis()["inna_epoka"] is False
    # Bez epoki, ale z wersją, której ten komputer nigdy nie podał: jego dane są starsze niż telefonu.
    tel.epoka, tel.widziane = "", tel.widziane + 1
    assert tel.spis()["inna_epoka"] is True


def _usun_dane() -> None:
    with rozmowy_aplikacji.usuwanie_wszystkich() as s:
        for x in s.scalars(select(RozmowaAplikacji)):
            s.delete(x)


@pytest.mark.parametrize("zna_epoke", [True, False])
def test_usun_moje_dane_czysci_urzadzenie_ktore_wtedy_spalo(api, zna_epoke):
    tel, okno, nowy = Urzadzenie(api), Urzadzenie(api), Urzadzenie(api)
    tel.zapisz("z1")
    for u in (tel, okno):
        u.spis()
    if not zna_epoke:  # telefon z pamięcią sprzed tej wersji
        tel.epoka = ""
    przed = time.time() * 1000
    _usun_dane()
    epoka_rozmow.przy_starcie()  # i jeszcze restart, zanim telefon się obudził
    assert okno.zapisz("z1")["inna_epoka"]  # drugie okno nie odłoży rozmowy z powrotem
    s = tel.spis()
    assert (s["inna_epoka"], s["rozmowy"]) == (False, [])
    assert przed - 1 <= s["wyczyszczono"] <= time.time() * 1000 + 1
    assert tel.spis()["wyczyszczono"] is None  # drugi raz już nie
    assert nowy.spis()["wyczyszczono"] is None  # telefon sparowany po usunięciu niczego nie traci
    assert tel.zapisz("z5")["zapisane"] == 1


@pytest.mark.parametrize("wszystko", [True, False])
def test_usuniete_przed_aktualizacja_nie_wraca_ze_spiacego_telefonu(api, wszystko):
    """Starsza aplikacja nie zapisywała, że coś usunięto. Telefon budzi się dopiero po aktualizacji."""
    tel = Urzadzenie(api)
    for id_ in ("z1", "z2"):
        tel.zapisz(id_)
    tel.spis()
    tel.epoka = ""
    with sesja() as s:
        for x in s.scalars(select(RozmowaAplikacji)):
            if wszystko or x.id == "z2":
                s.delete(x)
        for m in s.scalars(select(Meta).where(Meta.klucz.startswith("rozmowy_"))):
            s.delete(m)
    epoka_rozmow.przy_starcie()  # pierwszy start po aktualizacji
    s = tel.spis()
    assert (s["inna_epoka"], _ids(s)) == (False, set() if wszystko else {"z1"})


def test_usun_moje_dane_w_aplikacji_zaczyna_nowa_epoke(api, monkeypatch):
    from openkamil import dane_osoby

    monkeypatch.setattr(dane_osoby, "_wyloguj_ai", lambda usun: (0, []))
    monkeypatch.setattr(dane_osoby, "_odlacz_polaczenia", lambda u: None)
    monkeypatch.setattr(telefon, "_telefony", None)
    tel = Urzadzenie(api)
    tel.zapisz("z1")
    tel.spis()
    assert dane_osoby.usun_moje_dane().rozmowy_w_aplikacji == 1
    assert (s := tel.spis())["wyczyszczono"] and s["rozmowy"] == []


def test_zlecenie_z_telefonu_nie_przynosi_usunietych_danych(api):
    tel, r = Urzadzenie(api), telefon.RozmowyKomputera()
    tel.zapisz("z1", "Umowa z Olą")
    tel.spis()
    teraz = int(time.time() * 1000)
    stare = {"id": "z1", "tytul": "Umowa z Olą", "status": "w-toku", "msgs": [{"id": 1, "kto": "ty", "tekst": "Ola"}]}
    nowe = [{"id": 5, "kto": "ty", "tekst": "Policz urlopy"}, {"id": 6, "kto": "pracuje"}]
    t = {"czas": teraz, "epoka": tel.epoka, "historia": [{"kto": "ty", "tekst": "Ola"}]}
    t["watek"] = {**stare, "msgs": [*stare["msgs"], *nowe]}
    assert r.po_usunieciu_danych("Policz urlopy", t) is t  # nikt niczego nie usuwał
    _usun_dane()
    assert r.po_usunieciu_danych("Policz urlopy", {**t, "czas": teraz - 60_000}) is None
    czyste = r.po_usunieciu_danych("Policz urlopy", {**t, "czas": teraz + 5000})
    assert czyste["historia"] == [] and czyste["watek"]["msgs"] == nowe and "Ol" not in str(czyste)
    r.przyjmij("z1", "Policz urlopy", czyste["watek"], "", None)
    assert [m["id"] for m in rozmowy_aplikacji.wiadomosci("z1")] == [5, 6]
    # Telefon, który już wie, wysyła zwykłe zlecenie.
    tel.spis()
    wie = {**t, "czas": teraz + 9000, "epoka": tel.epoka}
    assert r.po_usunieciu_danych("Policz urlopy", wie) is wie


def test_pamietamy_tylko_ostatnie_epoki(api, monkeypatch):
    monkeypatch.setattr(epoka_rozmow, "ILE", 3)
    for _ in range(9):
        epoka_rozmow.przy_starcie()
    with sesja() as s:
        assert len(s.scalars(select(Meta).where(Meta.klucz.startswith("rozmowy_epoka:"))).all()) == 3
