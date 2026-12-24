"""Karta, która okazała się niepotrzebna, znika przed odpowiedzią. Człowiek nie dostaje jej razem z „możesz odrzucić”."""

import dataclasses
from datetime import UTC, datetime

import pytest

from openkamil import config, karta_zbiorcza, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import Podglad


@pytest.fixture
def p(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    wspolne = {"parametry": {"co": ("string", True, "co")}, "wykonaj": lambda _p, a: f"zrobiłem {a['co']}"}
    podglad = lambda _p, a: Podglad(f"Zrobić {a['co']}?", a["co"])  # noqa: E731
    porzucone = []

    def razem(poz):
        tekst = "\n".join(x["podglad"] for x in poz)
        return Podglad(f"{len(poz)} działania", tekst, calosc=tekst if len(poz) > 1 else "")

    monkeypatch.setattr(
        narzedzia,
        "NARZEDZIA",
        [
            *narzedzia.NARZEDZIA,
            narzedzia.Narzedzie("probne_jedno", "x", **wspolne, podglad=podglad),
            narzedzia.Narzedzie(
                "probne_razem",
                "x",
                **wspolne,
                podglad=podglad,
                razem=razem,
                porzuc=lambda bylo, zostalo: porzucone.append((len(bylo), len(zostalo))),
            ),
        ],
    )
    praca = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="UANIA"),
        kto="slack:T1:UANIA",
        miejsce=Miejsce("slack", "T1", "D1", "1.1"),
    )
    praca.porzucone = porzucone
    return praca


def wycofaj(p, numer):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "karta_wycofaj", "argumenty": {"numer": numer}})


def test_zbedna_karta_znika_a_potrzebna_zostaje(p):
    wynik, _ = narzedzia.wywolaj(p, "probne_jedno", {"co": "a"})
    a = p.szkice[0]
    assert f"numer={a}" in wynik  # Kamil wie, jak ją wycofać
    narzedzia.wywolaj(p, "probne_jedno", {"co": "b"})
    wynik, blad = wycofaj(p, a)
    assert not blad and "Zrobić a?" in wynik
    assert szkice.szkic(a) is None and [szkice.szkic(i).tytul for i in p.szkice] == ["Zrobić b?"]


def test_wycofanie_jednej_pozycji_ze_wspolnej_karty(p):
    for co in "abc":
        narzedzia.wywolaj(p, "probne_razem", {"co": co})
    (karta,) = p.szkice
    nr = [x["nr"] for x in karta_zbiorcza.pozycje(szkice.szkic(karta))]
    p.porzucone.clear()
    assert not wycofaj(p, nr[1])[1]
    assert [x["tytul"] for x in karta_zbiorcza.pozycje(szkice.szkic(p.szkice[0]))] == ["Zrobić a?", "Zrobić c?"]
    assert p.porzucone == [(3, 2)] and p.pliki[0].read_text() == "a\nc\n"
    assert not wycofaj(p, nr[0])[1] and p.pliki == []  # jedno działanie mieści się na karcie
    assert szkice.szkic(p.szkice[0]).tytul == "Zrobić c?"
    assert not wycofaj(p, nr[2])[1] and p.szkice == []


def test_karta_ktora_czlowiek_juz_widzial_zostaje(p):
    narzedzia.wywolaj(p, "probne_jedno", {"co": "a"})
    (a,) = p.szkice
    pozniej = dataclasses.replace(p, start=datetime.now(UTC), szkice=[a])
    wynik, blad = wycofaj(pozniej, a)
    assert not blad and "może ją odrzucić" in wynik and szkice.szkic(a).stan == szkice.CZEKA


def test_nieznany_numer_i_rozstrzygnieta_karta(p):
    narzedzia.wywolaj(p, "probne_jedno", {"co": "a"})
    (a,) = p.szkice
    wynik, blad = wycofaj(p, 987654)
    assert blad and f"nr {a} „Zrobić a?”" in wynik
    assert szkice.zatwierdz(a, p.kto).ok
    assert wycofaj(p, a)[1] and szkice.szkic(a).stan == szkice.WYKONANY
