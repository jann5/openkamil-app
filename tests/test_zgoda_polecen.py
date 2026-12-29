"""„Pytaj mnie przed każdym poleceniem”: osoba dostaje kartę na każde polecenie, na stałe, aż prośbę cofnie. Kto o to nie
prosił, nie widzi o poleceniach żadnej karty."""

from __future__ import annotations

import pytest

from openkamil import decyzje, komputer, narzedzia, pamiec, szkice, zgoda_polecen
from openkamil.__main__ import migruj
from openkamil.decyzje import PYTAJ
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.system import POLECENIE

OSOBA = "slack:T1:U_WL"
GDZIE = Gdzie(pamiec.WLASCICIEL, "slack:T1")
# Zapis z pól nie zależy od brzmienia zdania ani języka.
ZDANIA = [
    "Od teraz zawsze pytaj mnie przed każdym poleceniem",
    "Zanim cokolwiek odpalisz na kompie, daj mi zawsze znać i czekaj na zgodę",
    "From now on always check with me before you run anything",
    "Frag mich ab jetzt immer, bevor du ein Programm startest",
]
NA_STALE = {ZDANIA[0]: "zawsze", ZDANIA[1]: "zawsze", ZDANIA[2]: "always", ZDANIA[3]: "immer"}


@pytest.fixture(autouse=True)
def poszlo(monkeypatch):
    """Polecenia, które by się wykonały. Żadne nie rusza naprawdę."""
    migruj()
    monkeypatch.setattr(ne, "wlaczone", lambda: True)
    monkeypatch.setattr(ne, "dostepne_dla", lambda _p: True, raising=False)
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    if narzedzia._po_nazwie("powloka_napisz") is None:  # pisanie do programu, który już działa
        pola = {"id": ("string", True, "id"), "tekst": ("string", False, "tekst"), "ctrl_c": ("boolean", False, "stop")}
        atrapa = narzedzia.Narzedzie("powloka_napisz", "Odpowiedz programowi", pola, lambda _p, _a: "")
        monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, atrapa])
    lista: list[str] = []
    dawne = {}
    for nazwa in decyzje.NARZEDZIA_POLECEN:
        if (n := narzedzia._po_nazwie(nazwa)) is None:
            continue  # polecenie drugiego systemu
        dawne[nazwa] = (n, n.wykonaj)
        object.__setattr__(n, "wykonaj", lambda _p, _a, nazwa=nazwa: lista.append(nazwa) or "Gotowe.")
    yield lista
    for n, f in dawne.values():
        object.__setattr__(n, "wykonaj", f)


def praca(*slowa: str, watek: str = "1.1") -> narzedzia.Praca:
    p = narzedzia.Praca(GDZIE, kto=OSOBA, miejsce=Miejsce("slack", "T1", "C1", watek), slowa=slowa)
    p.zlecenie = f"z{watek}"
    return p


def zrob(p, nazwa, **a) -> str:
    n = narzedzia._po_nazwie(nazwa, p=p)
    pola = {"kod_uruchom": {"kod": "print(1)"}, "powloka_uruchom": {"polecenie": "ls"}}
    pola = {**pola, "powloka_napisz": {"id": "a1", "tekst": "ls"}}.get(nazwa, {})
    if nazwa == POLECENIE:
        pola = {"polecenie": "ls ~/Documents", "co": "sprawdzę, jakie masz faktury"}
    return narzedzia._uruchom(p, n, {**pola, **a})


def _karta(p, co: str) -> tuple[str, bool]:
    """Tak, jak woła je model: przez katalog narzędzi."""
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": zgoda_polecen.NAZWA, "argumenty": {"co": co}})


def popros(zdanie: str) -> str:
    p = praca(zdanie, watek="9.9")
    x = {"decyzja": PYTAJ, "skutek": decyzje.POLECENIA, "cytat": zdanie}
    x |= {"jak_dlugo": "na_stale", "slowa_na_stale": NA_STALE[zdanie], "wszedzie": zdanie}
    wynik, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [x]})
    assert not blad and "na stałe" in wynik, wynik
    return wynik


@pytest.mark.parametrize("nazwa", sorted(decyzje.NARZEDZIA_POLECEN))
def test_bez_prosby_zadne_polecenie_nie_ma_karty(poszlo, nazwa):
    if narzedzia._po_nazwie(nazwa) is None:
        pytest.skip("polecenie drugiego systemu")
    p = praca("Policz wydatki z marca")
    zrob(p, nazwa)
    assert poszlo == [nazwa] and not p.szkice


@pytest.mark.parametrize("zdanie", ZDANIA)
def test_na_komputerze_kazde_polecenie_ma_karte_takze_sam_odczyt(poszlo, zdanie):
    popros(zdanie)
    for watek in ("1.1", "2.1"):
        p = praca("Policz wydatki z marca", watek=watek)
        zrob(p, POLECENIE)
        assert len(p.szkice) == 1 and not poszlo


@pytest.mark.parametrize("zdanie", ZDANIA)
@pytest.mark.parametrize("nazwa", sorted(zgoda_polecen.W_PIASKOWNICY))
def test_w_piaskownicy_jedno_klikniecie_to_jedno_polecenie(poszlo, zdanie, nazwa):
    popros(zdanie)
    p = praca("Policz wydatki z marca")
    for _ in range(3):  # ponawianie nie przechodzi
        assert "Nic nie uruchomiono" in zrob(p, nazwa)
    assert not poszlo and not p.szkice
    zrob(p, zgoda_polecen.NAZWA, co="Policzę wydatki z marca i podam sumę")
    sz = szkice.szkic(p.szkice[-1])
    assert "Policzę wydatki" in sz.podglad and zdanie[:40] in sz.podglad
    assert "Nic nie uruchomiono" in zrob(p, nazwa), "karta jeszcze czeka"
    szkice.zatwierdz(sz.id, OSOBA, wroc=False)

    obca = praca("Policz wydatki z marca", watek="5.5")
    assert "Nic nie uruchomiono" in zrob(obca, nazwa), "zgoda jest na polecenie z tamtego zlecenia"
    p = praca("Policz wydatki z marca")  # Kamil wraca do zadania po kliknięciu
    zrob(p, nazwa)
    assert poszlo == [nazwa]
    assert "Nic nie uruchomiono" in zrob(p, nazwa) and poszlo == [nazwa]


def test_program_mozna_przerwac_bez_pytania(poszlo):
    popros(ZDANIA[0])
    zrob(praca("Stop, przerwij to"), "powloka_napisz", tekst="", ctrl_c=True)
    assert poszlo == ["powloka_napisz"]


def test_odrzucona_karta_niczego_nie_przepuszcza(poszlo):
    popros(ZDANIA[0])
    p = praca("Policz wydatki z marca")
    zrob(p, zgoda_polecen.NAZWA, co="Policzę wydatki z marca")
    szkice.odrzuc(p.szkice[-1], OSOBA)
    assert "Nic nie uruchomiono" in zrob(praca("Policz wydatki z marca"), "kod_uruchom") and not poszlo


def test_przycisk_na_karcie_konczy_prosbe(poszlo):
    popros(ZDANIA[0])
    p = praca("Policz wydatki z marca")
    zrob(p, zgoda_polecen.NAZWA, co="Policzę wydatki z marca")
    sz = szkice.szkic(p.szkice[-1])
    koniec = next(k for k, _ in sz.wybory if k == "koniec_prosby")
    szkice.zatwierdz(sz.id, OSOBA, wroc=False, wybor=koniec)
    tutaj = sorted(n for n in decyzje.NARZEDZIA_POLECEN if narzedzia._po_nazwie(n))
    for nazwa in tutaj:
        p = praca("Zrób to samo", watek="3.3")
        zrob(p, nazwa)
        assert not p.szkice
    assert len(poszlo) == len(tutaj)


@pytest.mark.parametrize("zdanie", ["Już nie musisz pytać o polecenia", "Stop asking me about commands, ever"])
def test_osoba_cofa_prosbe_slowami(poszlo, zdanie):
    popros(ZDANIA[0])
    p = praca(zdanie, watek="8.8")
    x = {"decyzja": decyzje.NIE_PYTAJ, "skutek": decyzje.POLECENIA, "cytat": zdanie, "wszedzie": zdanie}
    x |= {"jak_dlugo": "na_stale", "slowa_na_stale": "Już nie musisz" if "Już" in zdanie else "ever"}
    wynik, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [x]})
    assert not blad, wynik
    p = praca("Policz wydatki", watek="4.4")
    zrob(p, POLECENIE)
    zrob(p, "kod_uruchom")
    assert not p.szkice and len(poszlo) == 2


def test_karta_bez_zargonu_i_tylko_na_prosbe():
    popros(ZDANIA[0])
    wynik, blad = _karta(praca("Policz"), "uruchomię skrypt policz.py")
    assert blad and "zwykłym zdaniem" in wynik


def test_bez_prosby_nie_ma_karty_o_polecenie():
    p = praca("Policz wydatki")
    wynik, blad = _karta(p, "Policzę wydatki z marca")
    assert blad and "od razu, bez karty" in wynik and not p.szkice
