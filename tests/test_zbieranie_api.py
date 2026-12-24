"""Odpowiedzi na „Pytanie do osób” w oknie aplikacji (zbieranie_api.py). Slack na niby, dane fikcyjne."""

import pytest
from fastapi.testclient import TestClient

from openkamil import rutyny, zbieranie
from openkamil.app import utworz_api
from openkamil.db import sesja
from openkamil.db.modele import Zbieranie
from openkamil.zbieranie_api import CUDZE, JUZ_ZAKONCZONE
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_zbieranie import biuro, idz, klik, pisze, usun_dane, zbierz  # noqa: F401


@pytest.fixture
def okno(monkeypatch):
    """Okno na komputerze Jana Szefa: to do Jana należy ten Kamil."""
    wlasciciel = type("Z", (), {"wlasciciel": lambda _s, *_a: "U_SZEF", "nazwa": lambda _s, *_a: None})()
    monkeypatch.setattr("openkamil.zespol.zespol", lambda: wlasciciel)
    return TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"}
    )


def widac(okno, id_: int, **q) -> dict:
    r = okno.get(f"/ai/rutyny/{id_}/odpowiedzi", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def zakoncz(okno, id_: int, **kw):
    return okno.post(f"/ai/rutyny/{id_}/odpowiedzi/zakoncz", **kw)


def cudze() -> None:
    """To samo pytanie, ale zadała i zatwierdziła je inna osoba."""
    with sesja() as s:
        for z in s.query(Zbieranie):
            z.kto = z.pyta = "slack:T1:U_EWA"


def test_kto_odpowiedzial_i_na_kogo_czekamy(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro, opcje=["Akceptuję", "Nie akceptuję"], osoby=["@Ania Nowak", "@Bob Lis", "@Ewa Kot"])
    klik(biuro, biuro.slack.pytania("U_ANIA")[0], "Akceptuję")
    klik(biuro, biuro.slack.pytania("U_EWA")[0], "Nie odpowiem")
    pisze(biuro, "U_ANIA", "Więcej na <#C1ZESPOL>", watek=biuro.slack.pytania("U_ANIA")[0]["ts"])

    o = widac(okno, id_)
    assert (o["pytanie"], o["opcje"], o["moje"], o["dokad"]) == (
        "Co dziś robisz?",
        ["Akceptuję", "Nie akceptuję"],
        True,
        None,
    )
    assert (o["osob"], o["odpowiedzialo"], o["runda"]["stan"], o["pytam_ja"]) == (3, 1, "zbiera", True)
    ania, bob, ewa = o["osoby"]
    assert (ania["imie"], ania["stan"], ania["wybor"], ania["slowa"]) == (
        "Ania Nowak",
        "odpowiedz",
        "Akceptuję",
        "Więcej na #zespol",
    )
    assert ania["kiedy"] and (bob["stan"], bob["slowa"]) == ("czeka", "") and ewa["stan"] == "odmowa"
    assert [r["program"] for r in okno.get("/ai/rutyny").json()] == ["zbieranie"]


def test_przed_pierwszym_pytaniem_widac_liste_osob(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro, kiedy="w dni robocze o 15", dokad="#zespol")
    o = widac(okno, id_)
    assert o["runda"] is None and o["rundy"] == [] and o["dokad"] == "#zespol"
    assert [(x["imie"], x["stan"]) for x in o["osoby"]] == [("Ania Nowak", "nowa"), ("Bob Lis", "nowa")]
    r = zakoncz(okno, id_)
    assert r.status_code == 409


def test_nie_doszlo_ma_powod_takze_po_angielsku(biuro, okno):  # noqa: F811
    from tests.test_zbieranie import blad

    biuro.slack.awaria["D_U_BOB"] = blad("user_disabled")
    id_ = zbierz(biuro)
    bob = widac(okno, id_)["osoby"][1]
    assert (bob["stan"], bob["powod"]) == ("nie_doszlo", "to konto jest wyłączone")
    en = okno.get(f"/ai/rutyny/{id_}/odpowiedzi", headers={"Accept-Language": "en"}).json()
    assert en["osoby"][1]["powod"] == "this account is deactivated" and en["pytanie"] == "Co dziś robisz?"


def test_zakoncz_teraz_wysyla_jedno_podsumowanie(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro, do_kiedy="do 15")
    pierwsze, drugie = zakoncz(okno, id_), zakoncz(okno, id_)  # dwa kliknięcia naraz
    assert pierwsze.status_code == drugie.status_code == 200 and pierwsze.json()["runda"]["stan"] == "wysyla"
    idz(biuro, 2, co=1)
    assert len(biuro.slack.podsumowania()) == 1 and widac(okno, id_)["runda"]["stan"] == "wyslane"
    r = zakoncz(okno, id_)
    assert (r.status_code, r.json()["detail"]) == (409, JUZ_ZAKONCZONE)


def test_wczesniejsze_pytania(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro, kiedy="codziennie o 9", do_kiedy="do 11")
    idz(biuro, 26 * 60, co=30)
    o = widac(okno, id_)
    assert len(o["rundy"]) >= 2 and o["runda"]["id"] == o["rundy"][0]["id"] > o["rundy"][1]["id"]
    assert widac(okno, id_, runda=o["rundy"][1]["id"])["runda"] == o["rundy"][1]
    assert widac(okno, id_, runda=999_999)["runda"] == o["rundy"][0]  # sprzątnięta: pokazujemy ostatnią


def test_runda_z_innego_pytania_nie_wycieka(biuro, okno):  # noqa: F811
    pierwsze = zbierz(biuro)
    cudze()
    cudza = zbieranie.moje("slack:T1:U_EWA")[0][1].id
    drugie = zbierz(biuro, pytanie="Kiedy urlop?")
    o = widac(okno, drugie, runda=cudza)
    assert pierwsze != drugie and o["pytanie"] == "Kiedy urlop?" and o["runda"]["id"] != cudza


def test_cudze_pytanie_pokazuje_same_liczby(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro)
    pisze(biuro, "U_ANIA", "Sekret Ani", watek=biuro.slack.pytania("U_ANIA")[0]["ts"])
    cudze()
    o = widac(okno, id_)
    assert (o["moje"], o["pytam_ja"], o["osoby"], o["osob"], o["odpowiedzialo"]) == (False, False, [], 2, 1)
    assert "Sekret" not in str(o) and "Ania" not in str(o)
    r = zakoncz(okno, id_)
    assert (r.status_code, r.json()["detail"]) == (403, CUDZE)
    assert widac(okno, id_)["runda"]["stan"] == "zbiera"


def test_zwykle_zadanie_i_usuniete_pytanie(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro)
    rutyny.usun(id_)
    assert okno.get(f"/ai/rutyny/{id_}/odpowiedzi").status_code == 404
    assert zakoncz(okno, id_).status_code == 404 and zakoncz(okno, 12345).status_code == 404


def test_zmienia_tylko_okno_aplikacji(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro)
    assert zakoncz(okno, id_, headers={"Origin": "https://obca.example"}).status_code == 403
    assert widac(okno, id_)["runda"]["stan"] == "zbiera"


def test_po_usunieciu_danych_znika_odpowiedz(biuro, okno):  # noqa: F811
    id_ = zbierz(biuro)
    pisze(biuro, "U_ANIA", "Raport", watek=biuro.slack.pytania("U_ANIA")[0]["ts"])
    usun_dane("U_ANIA")
    o = widac(okno, id_)
    assert [x["imie"] for x in o["osoby"]] == ["Bob Lis"] and o["osob"] == 1


def test_bez_polaczenia_ze_slackiem_odpowiedzi_zostaja(biuro, okno, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_wpis

    id_ = zbierz(biuro)
    pisze(biuro, "U_ANIA", "Pytaj <@U_BOB>", watek=biuro.slack.pytania("U_ANIA")[0]["ts"])

    def zerwane(_zespol):
        raise RuntimeError("brak sieci")

    monkeypatch.setattr(slack_wpis, "klient", zerwane)
    assert "Pytaj" in widac(okno, id_)["osoby"][0]["slowa"]
