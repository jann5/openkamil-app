"""Cała droga wywołania narzędzia: zlecona rzecz robi się od razu, a niezlecone ryzyko staje na karcie.

Same decyzje sprawdza test_jedna_decyzja.py; tu podstawiony jest tylko ostatni krok, więc nic nie wychodzi na zewnątrz."""

import os
from dataclasses import replace

import pytest

from openkamil import dysk, narzedzia, pamiec, zgody
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.system import POLECENIE, USUN_STARE_FAKTURY, dom_czlowieka

USUN = {"zmiany": [{"akcja": "usun", "plik": "~/Desktop/Remont", "_katalog": True}]}
# narzędzie, argumenty, zlecenie z tą rzeczą, zlecenie o czymś innym
RODZINY = {
    "terminal": (POLECENIE, {"polecenie": USUN_STARE_FAKTURY}, "usuń folder stare faktury", "co jest w dokumentach?"),
    "dysk": ("dysk_zmien", USUN, "usuń folder Remont z Biurka", "co leży na Biurku?"),
    "przegladarki": ("przegladarki_usun", {"cel": {"nazwa": "Sklep"}}, "usuń przeglądarkę Sklep", "sprawdź zamówienia"),
    "tablica": ("tablica_wystaw", {"_numer": None, "_rozmowa": "C2", "_nazwa": "#biuro"}, "wystaw tablicę na #biuro", "zrób tablicę zadań"),
    "zastepstwo": ("zastepstwo_przekaz", {"_nazwa": "Ania", "_osoba": "slack:T1:U_ANIA"}, "przekaż moje sprawy Ani", "co mam otwarte?"),
    "wiedza": ("wiedza_usun", {"narzedzie": "delete-page", "argumenty": {"id": "1"}, "_tytul": "Plan remontu"}, "usuń stronę Plan remontu", "co jest w planie remontu?"),
}  # fmt: skip
rodziny = pytest.mark.parametrize("rodzina", list(RODZINY))


@pytest.fixture(autouse=True)
def baza(tmp_path, monkeypatch):
    migruj()
    dom_czlowieka(monkeypatch, tmp_path)
    (tmp_path / "Documents/stare-faktury").mkdir(parents=True)
    os.utime(tmp_path / "Documents/stare-faktury", (0, 0))  # był przed tym zadaniem


def _wywolaj(monkeypatch, rodzina: str, *slowa: str) -> tuple[list[dict], list[int]]:
    """Co się wykonało i które karty powstały."""
    nazwa, args, *_ = RODZINY[rodzina]
    zrobione: list[dict] = []

    def podglad(_p, a):
        a.update(args)
        return narzedzia.Podglad("Zrobić to?", "Próbna rzecz")

    def wykonaj(_p, a):
        zrobione.append(a)
        return "Zrobione."

    p = narzedzia.Praca(
        Gdzie(pamiec.WLASCICIEL, "slack:T1"),
        kto="slack:T1:U_WL",
        miejsce=Miejsce("slack", "T1", "C1", "1.1"),
        slowa=slowa,
    )
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == nazwa)
    pola = {k: (v[0], False, v[2]) for k, v in n.parametry.items()}
    n = replace(n, podglad=podglad, wykonaj=wykonaj, razem=None, doslownie=None, bez_karty=None, parametry=pola)
    monkeypatch.setattr(narzedzia, "_do_wykonania", lambda _sz: n)
    monkeypatch.setattr(dysk, "zatwierdz", lambda sz: wykonaj(p, sz.argumenty))
    narzedzia._uruchom(p, n, {})
    return zrobione, p.szkice


@rodziny
def test_zlecona_rzecz_robi_sie_bez_karty(monkeypatch, rodzina):
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][2])
    assert len(zrobione) == 1 and not karty


@rodziny
def test_niezlecone_ryzyko_staje_na_karcie(monkeypatch, rodzina):
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][3])
    assert not zrobione and len(karty) == 1


@rodziny
def test_nie_pytaj_na_stale_wystarcza_kazdemu_narzedziu(monkeypatch, rodzina):
    p = narzedzia.Praca(Gdzie(pamiec.WLASCICIEL, "slack:T1"), kto="slack:T1:U_WL")
    p.miejsce, p.slowa = Miejsce("slack", "T1", "C1", "0.1"), ("nie pytaj mnie już nigdy o zgody",)
    narzedzia._nie_pytaj(p)
    assert any(z.aktywna for z in zgody.lista("slack:T1:U_WL"))
    zrobione, karty = _wywolaj(monkeypatch, rodzina, RODZINY[rodzina][3])
    assert len(zrobione) == 1 and not karty
