"""Przypięty wpis pamięci i umiejętność wyłączona bez usuwania: z rozmowy i z okna. Dane fikcyjne."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import (
    config,
    narzedzia,
    pamiec,
    pamiec_api,
    przypiete,
    uczenie,
    umiejetnosci,
    umiejetnosci_api,
    wykonawca,
)
from openkamil.__main__ import migruj
from openkamil.jezyk_okna import po_angielsku
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce

OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola")
OLA_DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="Ola", prywatna=True)
JAN_DM = Gdzie("slack:T1:UJAN", "slack:T1", autor="Jan", prywatna=True)
PROSBA = "Przygotuj zestawienie delegacji za marzec"


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    atrapa = type("Z", (), {"osoby": lambda _s: [], "wlasciciel": lambda _s, *_a: None})()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: atrapa)


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(umiejetnosci_api.router)
    app.include_router(pamiec_api.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"})


def wolaj(g: Gdzie, nazwa: str, /, **a) -> tuple[str, bool]:
    p = narzedzia.Praca(g, kto=g.osoba, miejsce=Miejsce("slack", "T1", "D1", "1.1"))
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})


def kontekst(g: Gdzie, tekst: str = PROSBA) -> str:
    return wykonawca._kontekst(
        g, skad=None, zlecajacy=None, internet=False, teraz=None, mcp=True, tekst=tekst, watek=""
    )


def numer(g: Gdzie, tekst: str) -> int:
    return next(f.id for f in pamiec.fakty(g) if f.tekst == tekst)


def fakt(g: Gdzie, tekst: str, zakres: str = "osoba", **k) -> int:
    pamiec.zapisz_fakt(g, tekst, zakres, **k)
    return numer(g, tekst)


def zasyp(g: Gdzie, ile: int = 60) -> None:
    for i in range(ile):
        fakt(g, f"Delegacja numer {i} w marcu dotyczyła innego miasta i innego hotelu, zestawienie {i * 37} zł")


# --- przypięty wpis --------------------------------------------------------------------------------------------------
def test_przypiety_wpis_jest_w_zleceniu_do_ktorego_nie_pasuje():
    tekst = "Kwoty podawaj bez groszy."
    id_ = fakt(OLA_DM, tekst)
    zasyp(OLA_DM)
    assert tekst not in kontekst(OLA_DM)
    wynik, blad = wolaj(OLA_DM, "pamiec_przypnij", id=id_)
    assert not blad and "każdym zleceniu" in wynik
    assert tekst in kontekst(OLA_DM) and tekst in kontekst(OLA_DM, "Cześć")
    assert "przypięty" in wolaj(OLA_DM, "pamiec_przypnij", id=id_)[0]  # drugi raz: nic się nie psuje
    wynik, blad = wolaj(OLA_DM, "pamiec_przypnij", id=id_, przypiety=False)
    assert not blad and tekst not in kontekst(OLA_DM)
    assert numer(OLA_DM, tekst) == id_  # odpięcie niczego nie zapomina


def test_przypiety_nie_wychodzi_poza_swoj_krag():
    tekst = "Mój limit na prezent to 80 złotych."
    przypiete.przypnij(OLA_DM, fakt(OLA_DM, tekst))
    assert tekst in kontekst(OLA_DM)
    assert tekst not in kontekst(OLA) and tekst not in kontekst(JAN_DM)
    with pytest.raises(BladPamieci):
        przypiete.przypnij(JAN_DM, numer(OLA_DM, tekst))


def test_przypiecie_zostaje_po_poprawce_a_znika_z_zapomnieniem():
    id_ = fakt(OLA_DM, "Odbieram dzieci o 15.")
    przypiete.przypnij(OLA_DM, id_)
    pamiec.zmien_fakt(OLA_DM, id_, "Odbieram dzieci o 16.")
    assert [(f.tekst, f.przypiety) for f in pamiec.fakty(OLA_DM)] == [("Odbieram dzieci o 16.", True)]
    pamiec.zmien_fakt(OLA_DM, id_, "")
    assert "Odbieram dzieci" not in kontekst(OLA_DM)
    pamiec.cofnij_fakt(OLA_DM, id_)
    assert pamiec.fakty(OLA_DM)[0].przypiety


def test_przypiecie_przechodzi_na_wpis_ktory_zastapil_dawny():
    from openkamil.db import sesja
    from openkamil.db.modele import Fakt

    stary, nowy = fakt(OLA_DM, "Biuro mamy na Lipowej."), fakt(OLA_DM, "Biuro mamy na Klonowej.")
    przypiete.przypnij(OLA_DM, stary)
    with sesja() as s:
        s.get(Fakt, stary).stan, s.get(Fakt, stary).zastapiony_przez = pamiec.ZASTAPIONY, nowy
    assert [(f.id, f.przypiety) for f in pamiec.fakty(OLA_DM)] == [(nowy, True)]
    przypiete.przypnij(OLA_DM, nowy, False)
    assert not pamiec.fakty(OLA_DM)[0].przypiety


def test_nowy_wpis_pod_numerem_usunietego_nie_jest_przypiety():
    id_ = fakt(OLA_DM, "Stary wpis o parkingu.")
    przypiete.przypnij(OLA_DM, id_)
    pamiec.usun_na_zawsze(OLA_DM, id_)
    fakt(OLA_DM, "Zupełnie nowy wpis o kawie.")
    assert not any(f.przypiety for f in pamiec.fakty(OLA_DM))


def test_przypietych_nie_moze_byc_wiecej_niz_miesci_zlecenie():
    ids = [fakt(OLA_DM, f"Zasada {i}: " + " ".join([f"słowo{i}"] * 55)) for i in range(4)]
    for id_ in ids[:3]:
        przypiete.przypnij(OLA_DM, id_)
    with pytest.raises(BladPamieci, match="odepnij") as e:
        przypiete.przypnij(OLA_DM, ids[3])
    assert f"[{ids[0]}]" in str(e.value) and len([f for f in pamiec.fakty(OLA_DM) if f.przypiety]) == 3
    assert "unpin" in po_angielsku(str(e.value))


def test_przypieta_lekcja_jest_zawsze():
    pierwsza = fakt(OLA_DM, "W tabelach pogrubiaj sumy.", rodzaj="lekcja")
    for i in range(12):
        fakt(OLA_DM, f"Zestawienie delegacji za marzec {i}: kolumna {i} po lewej", rodzaj="lekcja")
    assert pierwsza not in [f.id for f in uczenie.lekcje_do_zlecenia(OLA_DM, PROSBA)]
    przypiete.przypnij(OLA_DM, pierwsza)
    assert uczenie.lekcje_do_zlecenia(OLA_DM, PROSBA)[0].id == pierwsza


def test_przypinanie_z_okna(api):
    id_ = api.post("/ai/pamiec/fakty", json={"tekst": "Faktury do 5 dnia miesiąca.", "zakres": "osoba"}).json()["id"]
    for tak in (True, False):
        r = api.post(f"/ai/pamiec/fakty/{id_}/przypnij", json={"przypiety": tak})
        assert r.status_code == 200, r.text
        assert [f["przypiety"] for f in api.get("/ai/pamiec").json()["fakty"]] == [tak]


# --- wyłączona umiejętność -------------------------------------------------------------------------------------------
def procedura(g: Gdzie, nazwa: str = "Raport delegacji", zakres: str = "zespol", tresc: str = "Zrób tabelę.") -> None:
    pamiec.zapisz_procedure(g, nazwa, tresc, opis="gdy ktoś prosi o zestawienie delegacji", zakres=zakres)


def test_wylaczona_nie_jest_uzywana_ale_nie_ginie():
    procedura(OLA)
    assert "Raport delegacji" in kontekst(OLA)
    wynik, blad = wolaj(OLA, "procedura_przelacz", nazwa="raport delegacji", wlaczona=False)
    assert not blad and "wszystkich" in wynik
    assert "Raport delegacji" not in kontekst(OLA)
    tekst, blad = narzedzia.wywolaj(narzedzia.Praca(OLA), "procedura_czytaj", {"nazwa": "Raport delegacji"})
    assert blad and "procedura_przelacz" in tekst  # mówi, co dalej, a nie że jej nie ma
    assert "wyłączone" in wolaj(OLA, "procedury_lista")[0]
    assert wolaj(OLA, "procedura_historia", nazwa="Raport delegacji")[0].count("wersja") == 1  # nie zginęła
    assert not wolaj(OLA, "procedura_przelacz", nazwa="Raport delegacji", wlaczona=True)[1]
    assert "Raport delegacji" in kontekst(OLA)


def test_nowa_wersja_wylaczonej_nie_wlacza_jej_po_cichu():
    procedura(OLA)
    umiejetnosci.przelacz_nazwana(OLA, "Raport delegacji", False)
    p = narzedzia.Praca(OLA, kto=OLA.osoba, miejsce=Miejsce("slack", "T1", "D1", "1.1"))
    wynik, blad = narzedzia.wywolaj(p, "procedura_zapisz", {"nazwa": "Raport delegacji", "tresc": "Zrób dwie tabele."})
    assert not blad and "wyłączona" in wynik
    assert "Raport delegacji" not in [p.nazwa for p in umiejetnosci.wszystkie(OLA)]


def test_gotowa_tym_samym_przelacznikiem():
    klucz, paczka = next(iter(umiejetnosci.gotowe().items()))
    for wlaczona in (False, True):
        assert not wolaj(OLA, "procedura_przelacz", nazwa=paczka.nazwa, wlaczona=wlaczona)[1]
        assert (klucz not in umiejetnosci.wylaczone()) is wlaczona


def test_nieznana_nazwa_mowi_co_jest():
    procedura(OLA)
    tekst, blad = wolaj(OLA, "procedura_przelacz", nazwa="Coś, czego nie ma", wlaczona=False)
    assert blad and "Raport delegacji" in tekst


def test_osobista_wylaczona_nie_wycieka_na_kanal():
    procedura(OLA_DM, "Mój list do wspólnika", "osoba")
    umiejetnosci.przelacz_nazwana(OLA_DM, "Mój list do wspólnika", False)
    assert "wspólnika" in wolaj(OLA_DM, "procedury_lista")[0]
    assert "wspólnika" not in wolaj(OLA, "procedury_lista")[0]


def test_wylaczanie_z_okna_i_cofniete_usuniecie(api):
    tresc = {"nazwa": "Oferta", "opis": "gdy ktoś prosi o ofertę", "tresc": "Zacznij od ceny.", "zakres": "osoba"}
    id_ = api.post("/ai/umiejetnosci", json=tresc).json()["id"]

    def stan() -> list[bool]:
        return [u["wlaczona"] for u in api.get("/ai/umiejetnosci").json()["umiejetnosci"]]

    assert stan() == [True]
    r = api.post(f"/ai/umiejetnosci/{id_}/wlaczona", json={"wlaczona": False})
    assert r.status_code == 200 and stan() == [False]
    znak = api.delete(f"/ai/umiejetnosci/{id_}").json()["cofnij"]
    assert api.post("/ai/umiejetnosci/przywroc", json={"znak": znak}).status_code == 200
    assert stan() == [False]  # wraca taka, jaka była
    id_ = api.get("/ai/umiejetnosci").json()["umiejetnosci"][0]["id"]
    api.delete(f"/ai/umiejetnosci/{id_}")
    api.post("/ai/umiejetnosci", json=tresc)
    assert stan() == [True]  # nowa pod tą samą nazwą niczego nie dziedziczy


def test_w_przegladzie_kamil_niczego_nie_przelacza():
    procedura(OLA)
    p = narzedzia.Praca(OLA, przeglad=True)
    for nazwa, a in (
        ("pamiec_przypnij", {"id": 1}),
        ("procedura_przelacz", {"nazwa": "Raport delegacji", "wlaczona": False}),
    ):
        assert narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a})[1]
    assert "Raport delegacji" in [x.nazwa for x in umiejetnosci.wszystkie(OLA)]
