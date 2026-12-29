"""Przypominanie o terminach z listy w oknie aplikacji (przypomnienia_api.py). Slack na niby, dane fikcyjne."""

import json

import pytest

from openkamil import listy
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from tests.test_przypomnienia_listy import DNI, cicho, do, pilnuj
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import MOJE, b, lista, zapisz  # noqa: F401
from tests.test_zbieranie import biuro  # noqa: F401
from tests.test_zbieranie_api import okno  # noqa: F401


def widac(okno, id_: int, **naglowki) -> dict:  # noqa: F811
    r = okno.get(f"/ai/rutyny/{id_}/przypominanie", headers=naglowki)
    assert r.status_code == 200, r.text
    return r.json()


def stany(o: dict) -> dict[str, tuple]:
    return {x["imie"]: (x["stan"], x["zadan"], x["pilne"]) for x in o["osoby"]}


def test_komu_przypomina_i_co_dzis_wyszlo(b, okno):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    przed = widac(okno, id_)
    assert (przed["lista"], przed["moje"], przed["dni"], przed["powod"], przed["osob"]) == ("Targi", True, 1, None, 2)
    assert stany(przed)["Ania Nowak"][:2] == ("nic", 3) and stany(przed)["Bob Lis"][:2] == ("nic", 2)
    assert przed["bez_osoby"] == 1 and przed["obce"] == []
    do(b, 16)
    po = stany(widac(okno, id_))
    assert po == {"Ania Nowak": ("wyslane", 3, 2), "Bob Lis": ("wyslane", 2, 2)}
    assert [r["program"] for r in okno.get("/ai/rutyny").json()] == ["zadania_z_listy"]


def test_wczorajsza_wiadomosc_nie_udaje_dzisiejszej(b, okno):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    do(b, 16)
    do(b, 17, 1)
    assert {x["stan"] for x in widac(okno, id_)["osoby"]} == {"nic"}


def test_kto_wylaczyl_i_do_kogo_nie_doszlo(b, okno):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    do(b, 16)
    ania = next(w for w in b.slack.wiadomosci if w["channel"] == "D_U_ANIA")
    cicho(b, ania)
    b.slack.konta = {"U_BOB": {"deleted": True}}
    do(b, 17)
    o = {x["imie"]: x for x in widac(okno, id_)["osoby"]}
    assert o["Ania Nowak"]["stan"] == "wylaczone" and o["Ania Nowak"]["powod"] is None
    assert o["Bob Lis"]["stan"] == "nie_doszlo" and o["Bob Lis"]["powod"] == "to konto jest wyłączone"
    do(b, 18, 1)  # nazajutrz przed porą powód dalej widać
    en = {x["imie"]: x for x in widac(okno, id_, **{"Accept-Language": "en"})["osoby"]}
    assert (en["Bob Lis"]["stan"], en["Bob Lis"]["powod"]) == ("nie_doszlo", "this account is deactivated")


def test_nowe_imie_na_liscie_bez_zgody_na_wiadomosci(b, okno):  # noqa: F811
    w = lista(DNI)
    id_ = pilnuj(b)
    zapisz(w, [{"Zadanie": "Odebrać ulotki", "Kto": "Zenon", "Do kiedy": "2026-12-16", "Zrobione": False}])
    o = widac(okno, id_)
    assert o["obce"] == ["Zenon"] and o["bez_osoby"] == 2


def test_lista_z_rozmowy_nie_ma_odnosnika_gdy_okno_jej_nie_pokazuje(b, okno):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    w_oknie = {x["id"]: x["nazwa"] for x in okno.get("/ai/listy").json()["listy"]}
    o = widac(okno, id_)
    assert o["lista_id"] is None or w_oknie[o["lista_id"]] == "Targi"
    if o["lista_id"]:
        assert okno.get(f"/ai/listy/{o['lista_id']}").status_code == 200


def test_usunieta_lista_mowi_dlaczego_i_nie_liczy_zadan(b, okno):  # noqa: F811
    w = lista(DNI)
    id_ = pilnuj(b)
    listy.usun(MOJE, w)
    o = widac(okno, id_)
    assert (o["powod"], o["lista_id"], o["bez_osoby"]) == ("tej listy już nie ma", None, 0)
    assert {x["zadan"] for x in o["osoby"]} == {0}
    assert widac(okno, id_, **{"Accept-Language": "en"})["powod"] not in ("", o["powod"])


@pytest.mark.usefixtures("najpierw_karta")
def test_cala_lista_do_osoby_ktora_prosi(b, okno):  # noqa: F811
    lista(DNI)
    o = widac(okno, pilnuj(b, wszystko_do_mnie=True))
    (ja,) = o["osoby"]
    assert o["wszystko"] and ja["ja"] and ja["zadan"] == 5 and o["bez_osoby"] == 0 and o["obce"] == []


def test_cudze_przypominanie_pokazuje_same_liczby(b, okno):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    with sesja() as s:
        r = s.get(Rutyna, id_)
        r.warunek = json.dumps(json.loads(r.warunek) | {"pyta": "U_EWA"}, ensure_ascii=False)
    o = widac(okno, id_)
    assert not o["moje"] and o["osob"] == 2
    assert o["osoby"] == [] and o["obce"] == [] and o["kolumny"] == [] and o["bez_osoby"] == 0


def test_inne_zadanie_i_obce_wejscie(b, okno):  # noqa: F811
    assert okno.get("/ai/rutyny/999/przypominanie").status_code == 404
    lista(DNI)
    id_ = pilnuj(b)
    assert okno.get(f"/ai/rutyny/{id_}/odpowiedzi").status_code == 404
    assert okno.get(f"/ai/rutyny/{id_}/przypominanie", headers={"Host": "zly.example"}).status_code == 403


@pytest.mark.parametrize("pole", ["tresc", "kiedy"])
def test_tresci_i_pory_nie_zmienia_sie_bez_nowej_karty(b, okno, pole):  # noqa: F811
    lista(DNI)
    id_ = pilnuj(b)
    r = okno.patch(f"/ai/rutyny/{id_}", json={pole: "codziennie o 7"})
    assert r.status_code in (400, 409, 422), r.text
