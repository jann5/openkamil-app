"""Czynności z menu przy pliku, stałym zadaniu, umiejętności i skrzynce. Dane fikcyjne."""

import os
import time
from pathlib import Path

import pytest
from docx import Document

from openkamil import cofanie, na_pdf, pdf_pliku, pliki_zlecen, rutyny
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import kopie, pliki_zadania, przebieg
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_aplikacja import api, zegar  # noqa: F401


def z_plikiem(id_: int, tmp_path: Path) -> None:
    (tmp_path / "cennik.txt").write_text("kubek 12 zł", "utf-8")
    p = tmp_path / "cennik.txt"
    pliki_zadania.zachowaj(id_, [p], {p: frozenset({"komputer:x"})})


# --- stałe zadanie: „Usuń” z „Cofnij” ----------------------------------------------------------------------------------


def test_usuniete_zadanie_wraca_z_plikami_i_ostatnim_wynikiem_ale_bez_zgody(api, tmp_path):  # noqa: F811
    id_ = zaloz(slowa="wysyłaj na kanał", zgoda_id=7)
    z_plikiem(id_, tmp_path)
    rutyny.ogranicz_slowa(id_, ["C1"])
    przebieg._nadpisz(id_, {"wynik": "raport z wczoraj"})
    przed = cofanie.wiersz(rutyna(id_))

    odp = api.delete(f"/ai/rutyny/{id_}").json()
    assert rutyny.lista() == [] and pliki_zadania.nazwy(id_) == [] and przebieg.odczytaj(id_) == {}

    r = api.post("/ai/rutyny/przywroc", json={"znak": odp["cofnij"]})
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["pyta_od_nowa"], r.json()["aktywna"]) == (id_, True, True)
    assert cofanie.wiersz(rutyna(id_)) == przed | {"zgoda_id": None}
    assert pliki_zadania.nazwy(id_) == ["cennik.txt"] and pliki_zadania.zrodla(id_) == {"komputer:x"}
    assert przebieg.odczytaj(id_) == {"wynik": "raport z wczoraj"}
    assert rutyny.bez_slow(id_) == {"c1"}  # cofnięcie nie poszerza tego, na co pozwalają słowa osoby
    with sesja() as s:
        assert rutyny.slowa(s, id_) == "wysyłaj na kanał"
    # Drugi klik w ten sam „Cofnij” nie robi drugiego zadania.
    assert api.post("/ai/rutyny/przywroc", json={"znak": odp["cofnij"]}).status_code == 410
    assert len(rutyny.lista()) == 1


def test_gdy_numer_jest_zajety_zadanie_wraca_pod_nowym(api, tmp_path):  # noqa: F811
    id_ = zaloz(nazwa="Stare")
    z_plikiem(id_, tmp_path)
    znak = api.delete(f"/ai/rutyny/{id_}").json()["cofnij"]
    nowe = zaloz(nazwa="Nowe")  # SQLite oddaje zwolniony numer następnemu zadaniu, Postgres nie
    if nowe != id_:
        with sesja() as s:
            s.get(Rutyna, nowe).id = id_
    r = api.post("/ai/rutyny/przywroc", json={"znak": znak}).json()
    assert r["id"] != id_ and r["nazwa"] == "Stare" and rutyna(id_).nazwa == "Nowe"
    assert pliki_zadania.nazwy(r["id"]) == ["cennik.txt"] and pliki_zadania.nazwy(id_) == []


def test_po_godzinie_po_usunietym_zadaniu_nic_nie_zostaje(api, tmp_path):  # noqa: F811
    id_ = zaloz()
    z_plikiem(id_, tmp_path)
    znak = api.delete(f"/ai/rutyny/{id_}").json()["cofnij"]
    folder = cofanie._korzen() / znak
    dawno = time.time() - cofanie.WAZNE_S - 5
    os.utime(folder, (dawno, dawno))
    rutyny.sprzatnij()
    assert not folder.exists()
    assert api.post("/ai/rutyny/przywroc", json={"znak": znak}).status_code == 410


def test_zadanie_prowadzone_przez_program_nie_ma_cofnij_ani_kopii(api):  # noqa: F811
    from openkamil import wysylka_pozniej

    id_ = zaloz()
    with sesja() as s:
        s.get(Rutyna, id_).warunek = f'{{"rodzaj": "{wysylka_pozniej.RODZAJ}"}}'
    assert kopie.odloz(id_) is None and kopie.kopia(id_, "Kopia: {}") is None
    assert api.get("/ai/rutyny").json()[0]["kopiowalne"] is False  # menu nie pokazuje „Zrób kopię”


def test_obcy_znak_nie_wychodzi_poza_folder():
    for znak in ("../" * 10 + "aa", "x" * 32, ""):
        assert cofanie.wez("zadanie", znak) is None
        cofanie.zapomnij(znak)


# --- stałe zadanie: „Zrób kopię” ---------------------------------------------------------------------------------------


def test_kopia_zadania_jest_wstrzymana_i_bez_zgody(api, tmp_path):  # noqa: F811
    id_ = zaloz(nazwa="Raport", slowa="wysyłaj na kanał", zgoda_id=7)
    z_plikiem(id_, tmp_path)
    przebieg._nadpisz(id_, {"wynik": "stare"})
    r = api.post(f"/ai/rutyny/{id_}/kopia").json()
    assert (r["nazwa"], r["aktywna"], r["kiedy"]) == ("Kopia: Raport", False, "codziennie o 9:00")
    assert r["kopiowalne"]
    n = rutyna(r["id"])
    assert n.zgoda_id is None and n.ostatnio is None and n.tresc == rutyna(id_).tresc
    with sesja() as s:
        assert rutyny.slowa(s, n.id) == ""
    assert pliki_zadania.nazwy(n.id) == ["cennik.txt"] and pliki_zadania.zrodla(n.id) == {"komputer:x"}
    assert przebieg.odczytaj(n.id) == {}
    assert rutyna(id_).aktywna and rutyna(id_).zgoda_id == 7
    druga = api.post(f"/ai/rutyny/{id_}/kopia", headers={"Accept-Language": "en"}).json()
    trzecia = api.post(f"/ai/rutyny/{id_}/kopia").json()
    assert (druga["nazwa"], trzecia["nazwa"]) == ("Copy: Raport", "Kopia: Raport 2")
    assert api.post("/ai/rutyny/999/kopia").status_code == 404


# --- plik: „Zrób z tego PDF” -------------------------------------------------------------------------------------------


@pytest.fixture
def pismo(swiat):  # noqa: F811
    p = ustawienia().katalog_danych / "pliki" / "z1" / "Oferta.docx"
    p.parent.mkdir(parents=True)
    d = Document()
    d.add_paragraph("Oferta na kubki")
    d.save(p)
    return p


def test_pdf_z_pliku_powstaje_raz_a_oryginal_zostaje(api, pismo, monkeypatch):  # noqa: F811
    ile = []

    def zamien(pliki, tmp):
        ile.append(1)
        (tmp / "x.pdf").write_bytes(b"%PDF-1.4")
        return na_pdf.Wynik({pliki[0]: tmp / "x.pdf"})

    monkeypatch.setattr(na_pdf, "zamien", zamien)
    przed = pismo.read_bytes()
    kl = {"klucz": pliki_zlecen.klucz(pismo)}
    a, b = api.post("/ai/pliki/pdf", json=kl), api.post("/ai/pliki/pdf", json=kl)
    assert a.status_code == 200, a.text
    assert a.json()["nazwa"] == "Oferta.pdf" and a.json()["klucz"] == b.json()["klucz"] and len(ile) == 1
    assert pismo.read_bytes() == przed
    assert {p["nazwa"] for p in pliki_zlecen.lista()} == {"Oferta.docx", "Oferta.pdf"}


def test_pdf_ktory_sie_nie_udal_nie_zostawia_pliku(api, pismo, monkeypatch):  # noqa: F811
    def zamien(*_a):
        raise BladPamieci("zdanie dla modelu")

    monkeypatch.setattr(na_pdf, "zamien", zamien)
    r = api.post("/ai/pliki/pdf", json={"klucz": pliki_zlecen.klucz(pismo)})
    assert (r.status_code, r.json()["detail"]) == (422, pdf_pliku.NIE_WYSZLO)
    txt = pismo.with_name("notatka.txt")
    txt.write_text("x")
    assert (
        api.post("/ai/pliki/pdf", json={"klucz": pliki_zlecen.klucz(txt)}).json()["detail"] == pdf_pliku.NIE_TEN_RODZAJ
    )
    assert {p["nazwa"] for p in pliki_zlecen.lista()} == {"Oferta.docx", "notatka.txt"}
