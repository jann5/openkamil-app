"""Dawne zgody czytane jak nowe decyzje: te same czynności idą same i o te same Kamil pyta.

Porównanie idzie prawdziwą drogą narzędzia. Ostatni krok jest podstawiony, a uruchamianie programów zablokowane."""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace

import pytest

from openkamil import decyzje, decyzje_dawne, dysk, narzedzia, zakres, zasada_pytania, zgody
from openkamil.db import sesja
from openkamil.db.modele import DecyzjaZgody, ZgodaStala
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_decyzje import KROKI, KTO, OFERTY, biurko, co_z, komputer  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401

NA_SOCIAL, NA_OFERTY = f"<#{C}>", f"<#{OFERTY}>"
WPIS, MAIL, PLIK = "slack_napisz", "poczta_wyslij", "dysk_zmien"


@pytest.fixture(autouse=True)
def atrapy(komputer, monkeypatch):  # noqa: F811
    def nie(*a, **_k):
        raise AssertionError(f"próba nie uruchamia programów: {a[:1]}")

    for x in ("run", "Popen", "check_output"):
        monkeypatch.setattr(subprocess, x, nie)
    stare = narzedzia._do_wykonania
    monkeypatch.setattr(
        narzedzia, "_do_wykonania", lambda sz: (n := stare(sz)) and replace(n, wykonaj=lambda _p, _a: "Atrapa zrobiła.")
    )
    monkeypatch.setattr(dysk, "zatwierdz", lambda _sz: "Atrapa zrobiła.")


def napisz(slowa: str, watek: str) -> narzedzia.Praca:
    g = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    return narzedzia.otworz(g, kto=KTO, miejsce=Miejsce("slack", "T1", C, watek), slowa=(slowa,))[1]


def zgoda(slowa: str, watek: str, narzedzie: str, **pola) -> None:
    pola = {"cytat": slowa, "dzialania": [narzedzie], "na_stale": True, **pola}
    wynik, blad = narzedzia.wywolaj(napisz(slowa, watek), "zadanie_zgoda", pola)
    assert not blad, wynik


def folder(f: str) -> list[dict]:
    return [{"nazwa": f, "id": biurko(f)}]


# słowa osoby po kolei; gdy jest drugi element, model zapisuje przy nich zgodę na całe zadanie
HISTORIE = {
    "o nic": [("Nie pytaj mnie o nic",)],
    "o nic oprócz umów": [("Nie pytaj mnie o nic, oprócz umów",)],
    "w tym zadaniu": [("W tym zadaniu nie pytaj mnie o nic",)],
    "wpisy, ale o parkingu pytaj": [("Nie pytaj mnie o wpisy, ale o parkingu zawsze pytaj",)],
    "maile, ale do Oli pytaj": [("Nie pytaj mnie o maile, ale do ola@inna.pl zawsze pytaj",)],
    "pliki, ale w Faktury pytaj": [("Nie pytaj mnie o pliki, ale w folderze Faktury pytaj",)],
    "umowy, potem o nic": [("Zawsze pytaj mnie o umowy",), ("Nie pytaj mnie o nic",)],
    "na oferty pytaj, potem wpisy": [(f"Zawsze pytaj mnie przed wpisem na {NA_OFERTY}",), ("Nie pytaj mnie o wpisy",)],
    "social na stałe": [(f"Na {NA_SOCIAL} pisz sam", WPIS, {"komu": [NA_SOCIAL]})],
    "maile do Ali, potem pytaj": [
        ("Maile do ala@firma.pl wysyłaj sam", MAIL, {"komu": ["ala@firma.pl"]}),
        ("Od teraz pytaj mnie o maile",),
    ],
    "folder, potem pytaj o pliki": [
        ("Nie pytaj mnie o zmiany w folderze Oferty", PLIK, {"gdzie": "Oferty"}),
        ("Zawsze pytaj mnie przed zmianą plików",),
    ],
    "pytaj o wszystko, potem w tym zadaniu nie": [
        ("Zawsze pytaj mnie, zanim cokolwiek zrobisz",),
        ("W tym zadaniu nie pytaj mnie o nic",),
    ],
}


def powiedz(historia: str) -> str:
    for i, (slowa, *model) in enumerate(HISTORIE[historia]):
        watek = f"180{i}.1"
        napisz(slowa, watek)
        if model:
            nazwa, pola = model
            zgoda(slowa, watek, nazwa, **({"gdzie": folder(pola["gdzie"])} if "gdzie" in pola else pola))
    return watek


def _krok(nazwa: str, watek: str, nr: int) -> tuple[str, str | None]:
    """Co pokazał program i co o tej samej czynności mówi tabela decyzji."""
    n0, a = KROKI[nazwa]()
    if "polecenie" not in a:  # ta sama rzecz drugi raz to powtórka, a nie nowa czynność
        a = {k: f"{v} Numer {nr}." if k in ("tekst", "tresc", "tytul") else v for k, v in a.items()}
    p = napisz(f"zajmij się tym: {a.get('do', '')}", watek)
    mowi, stare = [], zakres.obejmujacy

    def obejmujacy(p, n, a, d):
        if not mowi:
            mowi.append(None)
            k = decyzje.krok(p, n, a, d)
            mowi[0] = decyzje.ocen(k.d, k, decyzje_dawne.widoki(k.moje | k.wspolne))
        return stare(p, n, a, d)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(zakres, "obejmujacy", obejmujacy)
        wynik = str(narzedzia._uruchom(p, narzedzia._po_nazwie(n0, p=p), a))
    assert p.szkice or "Atrapa zrobiła" in wynik, wynik
    return "karta" if p.szkice else "sam", None if mowi[0] is None else "sam" if mowi[0].sam else "karta"


@pytest.mark.parametrize("historia", list(HISTORIE))
def test_dawne_zgody_czytane_jak_decyzje_dzialaja_tak_samo(historia):
    zwykle = {k: _krok(k, f"17{i:02}.1", i)[0] for i, k in enumerate(KROKI)}
    ostatni = powiedz(historia)
    inaczej = {}
    for j, watek in enumerate(("nowa rozmowa", ostatni)):
        for i, k in enumerate(KROKI):
            stary, nowy = _krok(k, f"19{i:02}.1" if watek == "nowa rozmowa" else watek, 100 * (j + 1) + i)
            if (nowy or zwykle[k]) != stary:
                inaczej[watek, k] = (stary, nowy)
    assert inaczej == {}


@pytest.mark.parametrize("historia", ["o nic oprócz umów", "maile, ale do Oli pytaj", "folder, potem pytaj o pliki"])
def test_nowa_decyzja_o_czyms_innym_nie_zmienia_dawnych_zgod(historia):
    powiedz(historia)
    przed = {k: _krok(k, f"19{i:02}.1", i)[0] for i, k in enumerate(KROKI)}
    decyzje.zapisz(decyzje.Wpis(KTO, decyzje.ZMIANA, "plik:/gdzie-indziej", decyzje.NIE_PYTAJ, cytat="tam nie pytaj"))
    assert {k: _krok(k, f"20{i:02}.1", 100 + i)[0] for i, k in enumerate(KROKI)} == przed


def _dawna(cytat: str, *klasy: str) -> int:
    with sesja() as s:
        z = ZgodaStala(
            kto=KTO, rodzaj=zgody.BEZ_PYTAN, odbiorcy='["*"]', klasy=json.dumps(klasy), cytat=cytat, udzielil=KTO,
            opis="robić zlecone rzeczy bez pytania", zrodlo="slowa",
        )  # fmt: skip
        s.add(z)
        s.flush()
        return z.id


def _co_z(nazwa: str) -> str | None:
    widoki = decyzje_dawne.widoki(zasada_pytania.klucze(KTO))
    return co_z(nazwa, wpisy=widoki)


def test_zgoda_bez_miejsca_w_slowach_zachowuje_swoj_zasieg():
    _dawna("nie pytaj mnie o wpisy")
    assert _co_z("kawa na social") == _co_z("kawa na oferty") == "sam"


def test_cofnieta_dawna_zgoda_nie_wraca():
    nr = _dawna("nie pytaj mnie o nic")
    with sesja() as s:
        z = s.get(ZgodaStala, nr)
        z.cofnieto, z.cofnal = zgody._teraz(), KTO
    assert decyzje_dawne.widoki(zasada_pytania.klucze(KTO)) == []


def test_dawne_zapisy_nie_trafiaja_do_nowej_tabeli():
    powiedz("maile do Ali, potem pytaj")
    _krok("mail do Ali", "1900.1", 1)
    with sesja() as s:
        assert s.query(DecyzjaZgody).count() == 0


@pytest.mark.parametrize("jest", ["mac_polecenie", "windows_polecenie"])
@pytest.mark.parametrize(("temat", "o_nich"), [("skrypty", True), ("terminal", True), ("faktury", False)])
def test_dawna_prosba_o_skrypty_dziala_na_kazdym_systemie(monkeypatch, jest, temat, o_nich):
    """Windows nie ma mac_polecenie, a Mac windows_polecenie: rozpoznanie nie może zależeć od tego, które tu jest."""
    zostaja = [n for n in narzedzia.NARZEDZIA if n.nazwa == jest or not n.nazwa.endswith("_polecenie")]
    monkeypatch.setattr(narzedzia, "NARZEDZIA", zostaja)
    w = decyzje.Wpis(KTO, decyzje.WSZYSTKO, decyzje.WSZEDZIE, decyzje.PYTAJ, temat=temat)
    assert decyzje.o_poleceniach(w) is o_nich
