"""Zgoda na całe zadanie po angielsku: te same przyciski i ten sam skutek co po polsku, w języku osoby, która zleciła."""

import pytest

from openkamil import rutyny, zakres, zakres_przyciski
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import narzedzia_rutyn

from . import test_zakres
from .test_karta_zbiorcza_po_angielsku import sprawdz
from .test_zakres import arkusz, poczta  # noqa: F401

ZLECENIA = {
    False: "codziennie o 9 wysyłaj do 2 maili do osób z arkusza klienci.csv",
    True: "every day at 9 please send up to 2 emails to the people from the sheet klienci.csv",
}


@pytest.fixture(params=[False, True], ids=["pl", "en"])
def zadanie(request, monkeypatch, poczta, arkusz):  # noqa: F811
    c, zlecenie = test_zakres.Slack(), ZLECENIA[request.param]

    class Kanal:
        def karta_zadania(self, miejsce, id_, zdanie, en):
            return zakres_przyciski.slack_karta(c, miejsce, id_, zdanie, en)

    monkeypatch.setattr(narzedzia_rutyn, "_kanal", lambda _nazwa: Kanal())
    p = test_zakres.praca(zlecenie)
    assert p.en is request.param
    pola = {"cytat": zlecenie, "dzialania": ["poczta_wyslij"], "zrodlo": "klienci.csv", "dziennie": 2}
    t = test_zakres.zrob(p, "zadanie_zgoda", **pola)
    assert zakres.lista(p), t
    return request.param, c, zakres.lista(p)[0], p


def test_zgoda_na_cale_zadanie_w_slacku(zadanie, monkeypatch):
    en, c, z, p = zadanie
    karta = c.wpisy[0]
    sprawdz(en, karta["text"], "klienci.csv")
    guziki = karta["blocks"][-1]["elements"]
    assert [g["text"]["text"] for g in guziki] == (["Change", "Stop"] if en else ["Zmień", "Zatrzymaj"])
    assert [(g["action_id"], g["value"]) for g in guziki] == [
        (zakres_przyciski.AKCJA_ZMIEN, str(z.id)),
        (zakres_przyciski.AKCJA_ZATRZYMAJ, str(z.id)),
    ]
    zakres_przyciski.slack_okno(test_zakres.klik(z.id), c)
    okno = c.okna[0]
    assert okno["title"]["text"] == ("Change the task" if en else "Zmień zadanie")
    assert okno["callback_id"] == zakres_przyciski.OKNO
    test_zakres.do_rutyny(z.id)
    stan = {"nazwa": "Oferty Łódź", "aktywna": True, "zrobione": False}
    monkeypatch.setattr(rutyny, "jedna", lambda i: {**stan, "id": i})
    monkeypatch.setattr(rutyny, "wstrzymaj", lambda i, kto: stan.update(aktywna=False) or True)
    zakres_przyciski.slack_zatrzymaj(test_zakres.klik(z.id, "UOBCA"), c)
    assert c.zmiany == [] and zakres.lista(p)  # cudze kliknięcie nic nie zmienia
    zakres_przyciski.slack_zatrzymaj(test_zakres.klik(z.id), c)
    assert zakres.lista(p) == []
    sprawdz(en, c.zmiany[0]["text"], "Oferty Łódź")
    zakres_przyciski.slack_zatrzymaj(test_zakres.klik(z.id), c)  # po zatrzymaniu język zostaje
    for t in c.tylko_dla:
        sprawdz(en, t)


def test_zgoda_na_cale_zadanie_w_teams(zadanie):
    en, _, z, p = zadanie
    pl, ang = (zakres_przyciski.teams_karta(z.id, "x", j)["content"]["actions"] for j in (False, True))
    assert [a["title"] for a in ang] == ["Change", "Stop"]
    dane = [
        [k["actions"][1]["data"], k["actions"][0]["card"]["actions"][0]["data"]]
        for k in ({"actions": pl}, {"actions": ang})
    ]
    assert dane[0] == dane[1]
    assert zakres_przyciski.jezyk(z.id).en is en and zakres_przyciski.jezyk("zły").en is False
    odp = zakres_przyciski.teams_klik(pl[1]["data"], test_zakres.JA, Miejsce("teams", "T1", "C1", "1"), False, None)
    assert ("Stopped." in str(odp["value"])) is en and zakres.lista(p) == []
    assert zakres_przyciski.jezyk(z.id).en is en


def test_opis_zgody_dla_kamila_i_bazy_zostaje_po_polsku(zadanie):
    en, _, z, _ = zadanie
    assert z.zgoda.opis == "wysyłać maile; odbiorcy: osoby z listy klienci.csv, do 2 dziennie, każdemu raz"
    assert bool(z.en) is en
