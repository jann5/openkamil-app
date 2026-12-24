"""„Zachowaj” na ekranie „Pliki”: gotowy plik nie znika sam, a lista mówi, który i kiedy zniknie."""

import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import pliki_zachowane, pliki_zlecen, przechowywanie
from openkamil.__main__ import migruj
from openkamil.ai.api import router
from openkamil.config import ustawienia

DOBA = 24 * 3600


@pytest.fixture
def okno():
    migruj()
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})


def plik(klucz: str, dni_temu: float = 0) -> str:
    dane = ustawienia().katalog_danych
    p = dane / klucz
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    t = time.time() - dni_temu * DOBA
    for x in (p, *p.parents):
        if x in (dane, dane / klucz.split("/")[0]):
            break
        os.utime(x, (t, t))
    return klucz


def lista(okno) -> dict[str, dict]:
    return {p["klucz"]: p for p in okno.get("/ai/pliki").json()}


def zachowaj(okno, *klucze: str, tak: bool = True) -> list[str]:
    r = okno.post("/ai/pliki/zachowaj", json={"klucze": list(klucze), "tak": tak})
    assert r.status_code == 200, r.text
    return r.json()["bledy"]


def porzadki(za_dni: float = 0) -> None:
    przechowywanie.porzadki(datetime.now(UTC) + timedelta(days=za_dni), przenies=lambda m: True)


def test_lista_mowi_kiedy_plik_zniknie_a_zachowany_zostaje_po_porzadkach(okno):
    umowa, stary = plik("pliki/z1/umowa.docx", 25), plik("zlecenia-aplikacji/z2/wejscie/skan.pdf", 25)
    for p in lista(okno).values():
        assert 4.9 < (p["zniknie"] - time.time()) / DOBA < 5.1 and p["zachowany"] is False
    assert zachowaj(okno, umowa) == []
    w = lista(okno)
    assert (w[umowa]["zachowany"], w[umowa]["zniknie"]) == (True, None) and w[stary]["zniknie"]
    porzadki(za_dni=10)
    assert list(lista(okno)) == [umowa]

    assert zachowaj(okno, umowa, tak=False) == [] and lista(okno)[umowa]["zniknie"]
    porzadki(za_dni=10)
    assert lista(okno) == {}


def test_dopisany_plik_przedluza_zycie_calego_zlecenia_i_lista_mowi_to_samo_co_porzadki(okno):
    stary, nowy = plik("pliki/z1/stary.xlsx", 40), plik("pliki/z1/nowy.xlsx", 10)
    w = lista(okno)
    assert w[stary]["zniknie"] == w[nowy]["zniknie"] and w[stary]["zniknie"] > time.time() + 19 * DOBA
    porzadki()
    assert set(lista(okno)) == {stary, nowy}


def test_zachowany_plik_zatrzymuje_caly_folder_i_widac_to_przy_sasiedzie(okno):
    a, b = plik("pliki/z1/a.xlsx", 29), plik("pliki/z1/b.xlsx", 29)
    zachowaj(okno, a)
    assert (lista(okno)[b]["zachowany"], lista(okno)[b]["zniknie"]) == (False, None)
    porzadki(za_dni=30)
    assert set(lista(okno)) == {a, b}


def test_usuniety_plik_niczego_nie_trzyma_a_po_przywroceniu_znowu_jest_zachowany(okno):
    a, b, c = (plik(f"pliki/{z}.xlsx", 29) for z in ("z1/a", "z1/b", "z2/c"))
    zachowaj(okno, a)
    u = okno.post("/ai/pliki/usun", json={"klucze": [a]}).json()["usuniete"][0]["id"]
    assert lista(okno)[b]["zniknie"]
    zachowaj(okno, c)  # zapis innego pliku nie gubi tego, który może wrócić
    okno.post("/ai/pliki/przywroc", json={"id": [u]})
    assert lista(okno)[a]["zachowany"] and lista(okno)[a]["zniknie"] is None


def test_nieczytelny_zapis_wstrzymuje_porzadki_zamiast_kasowac_zachowane(okno):
    k, drugi = plik("pliki/z1/umowa.docx", 60), plik("pliki/z2/cennik.xlsx", 60)
    zachowaj(okno, k, drugi)
    (ustawienia().katalog_danych / pliki_zachowane.PLIK).write_text("{zepsute")
    porzadki()
    assert set(lista(okno)) == {k, drugi}
    assert zachowaj(okno, k) == [] and lista(okno)[k]["zachowany"]
    porzadki()
    assert set(lista(okno)) == {k, drugi}  # nie wiadomo, co było zachowane, więc nowy zapis niczego nie skreśla


def test_plik_ktorego_nie_ma_dostaje_zdanie_a_reszta_sie_zachowuje(okno):
    k = plik("pliki/z1/umowa.docx")
    bledy = zachowaj(okno, k, "pliki/dawny/raport.pdf", "../sekret")
    assert lista(okno)[k]["zachowany"] and len(bledy) == 2
    assert bledy[0].startswith("Nie ma już tego pliku. Pliki ze zleceń znikają po 30 dniach")


def test_zachowany_plik_jest_na_liscie_choc_nowszych_jest_pelno(okno, monkeypatch):
    monkeypatch.setattr(pliki_zlecen, "MAX_LISTY", 2)
    dawny = plik("pliki/z0/dawny.docx", 20)
    zachowaj(okno, dawny)
    for i in range(4):
        plik(f"pliki/n{i}/n.txt")
    assert len(lista(okno)) == 3 and dawny in lista(okno)


def test_bez_wygasania_nic_nie_ma_terminu(okno, monkeypatch):
    monkeypatch.setattr(ustawienia(), "przechowuj_pliki_dni", 0)
    k = plik("pliki/z1/a.txt", 400)
    assert lista(okno)[k]["zniknie"] is None


def test_zachowywac_moze_tylko_okno_aplikacji(okno):
    k = plik("pliki/z1/a.txt")
    obcy = TestClient(okno.app, base_url="http://localhost", client=("10.0.0.5", 1), headers={"X-OpenKamil": "1"})
    assert obcy.post("/ai/pliki/zachowaj", json={"klucze": [k]}).status_code == 403 and not lista(okno)[k]["zachowany"]
