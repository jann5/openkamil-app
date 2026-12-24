"""Osoba powiedziała, gdzie coś zapisać: powstaje tylko tamten zapis, bez drugiej kopii w pamięci i bez listy obok.
Czy wskazała miejsce, mówi model przy każdym zapisie, więc nie zależy to od słów ani języka. Bez wskazanego miejsca
Kamil zapamiętuje jak zwykle. Modele są udawane, dane fikcyjne Studia Przykład."""

import json

import pytest

from openkamil import listy, narzedzia, pamiec
from openkamil import pamiec_wyciaganie as pw
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie, Zrodlo
from openkamil.rozmowa.model import Miejsce

DM = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA", prywatna=True)
WATEK = Miejsce("slack", "T1", "D1", "1.0")
PROSBY = {
    "plik": ("Od lutego zebrania są we wtorki o 9", "zapisz to dla zespołu w pliku ustalenia.docx"),
    "arkusz": ("Od lutego zebrania są we wtorki o 9", "wpisz do arkusza"),
    "kanał": ("Od lutego zebrania są we wtorki o 9", "wrzuć na kanał"),
    "notes": ("From February the team meets on Tuesdays at 9", "save it to notes.md"),
}


@pytest.fixture(autouse=True)
def baza():
    migruj()


@pytest.fixture(params=list(PROSBY))
def slowa(request):
    return PROSBY[request.param]


def wywolaj(nazwa, a, wiadomosc, przeglad=False):
    token, p = narzedzia.otworz(DM, slowa=(wiadomosc,), miejsce=WATEK, przeglad=przeglad)
    a = {k: v for k, v in a.items() if v is not None}
    if nazwa == "pamiec_encja":  # w katalogu, nie na wierzchu
        nazwa, a = "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}
    try:
        wynik, blad = narzedzia.wywolaj(p, nazwa, a)
        assert not blad, wynik
        return wynik, p
    finally:
        narzedzia.zamknij(token)


def zapisane():
    return [f.tekst for f in pamiec.fakty(DM)], [w.nazwa for w in listy.moje(DM, WATEK)], pamiec.procedury(DM)


def argumenty(nazwa, fakt):
    return {
        "pamiec_zapisz": {"tekst": fakt, "nie_zapamietywac": False},
        "pamiec_encja": {"rodzaj": "inne", "nazwa": "Zebrania", "opis": fakt, "nie_zapamietywac": False},
        "procedura_zapisz": {"nazwa": "zebrania", "tresc": fakt, "opis": "kiedy", "nie_zapamietywac": False},
        "lista_zaloz": {"nazwa": "Ustalenia", "kolumny": [{"nazwa": "Ustalenie"}], "wiersze": [{"Ustalenie": fakt}]},
    }[nazwa]


NARZEDZIA = ["pamiec_zapisz", "pamiec_encja", "procedura_zapisz", "lista_zaloz"]


@pytest.mark.parametrize("nazwa", NARZEDZIA)
def test_wskazane_miejsce_nie_zostawia_nic_obok(slowa, nazwa):
    fakt, prosba = slowa
    wynik, p = wywolaj(nazwa, {**argumenty(nazwa, fakt), "ma_byc_gdzie_indziej": True}, f"{fakt}, {prosba}")
    assert wynik == narzedzia.TYLKO_TAM
    assert not any(zapisane()) and not p.zapamietane and not p.zapisal


@pytest.mark.parametrize("nazwa", NARZEDZIA)
@pytest.mark.parametrize("odpowiedz", [False, None], ids=["nie", "bez odpowiedzi"])
def test_bez_wskazanego_miejsca_zapis_dziala_jak_dotad(nazwa, odpowiedz):
    fakt = PROSBY["plik"][0]
    wynik, _ = wywolaj(nazwa, {**argumenty(nazwa, fakt), "ma_byc_gdzie_indziej": odpowiedz}, fakt)
    assert wynik != narzedzia.TYLKO_TAM
    if nazwa != "pamiec_encja":
        assert any(zapisane())


def test_przeglad_po_zleceniu_tez_nie_dopisuje(slowa):
    fakt, prosba = slowa
    a = {**argumenty("pamiec_zapisz", fakt), "ma_byc_gdzie_indziej": True}
    assert wywolaj("pamiec_zapisz", a, f"{fakt}, {prosba}", przeglad=True)[0] == narzedzia.TYLKO_TAM
    assert not any(zapisane())


def ucz(nowe, tlo="", **pola):
    poz = {"nie_zapamietywac": False, "rodzaj": "fakt", "tekst": f"{PROSBY['plik'][0]}.", "cytat": PROSBY["plik"][0]}
    odp = json.dumps({"zastrzezenia": [], "z_tej_rozmowy": [], "wiedza": [{**poz, **pola}]})
    return pw.wyciagnij(DM, lambda *_: odp, tlo=tlo, nowe=nowe, zrodlo=Zrodlo("slack", "D1/1.0"))


def test_wiedza_z_rozmowy_nie_dopisuje_tego_po_cichu():
    fakt, prosba = PROSBY["plik"]
    w = ucz(f"[UOLA] {fakt}, {prosba}", ma_byc_gdzie_indziej=True)
    assert not any(zapisane()) and w.odrzucone == [(f"{fakt}.", pw.WSKAZANE)]
    # Treść padła wcześniej, a prośba o plik teraz: to nie jest prośba o pamięć, choćby model podał ją jako taką.
    ucz(f"[UOLA] {prosba}", tlo=f"[UOLA] {fakt}", ma_byc_gdzie_indziej=True, prosba_o_zapis=prosba)
    assert not any(zapisane())


@pytest.mark.parametrize("pola", [{}, {"ma_byc_gdzie_indziej": False}], ids=["bez odpowiedzi", "nie"])
def test_wiedza_z_rozmowy_bez_miejsca_zostaje(pola):
    ucz(f"[UOLA] {PROSBY['plik'][0]}", **pola)
    assert zapisane()[0] == [f"{PROSBY['plik'][0]}."]


def test_pytanie_maja_narzedzia_tworzace_nowy_zapis():
    maja = {n.nazwa for n in narzedzia.NARZEDZIA if narzedzia.GDZIE_INDZIEJ in n.parametry}
    assert maja == set(NARZEDZIA)
    # Zwyczaj firmy i uwaga do pracy to wiedza dla pamięci, a poprawka nieprawdziwego wpisu nie tworzy nowego.
    assert not maja & {"pamiec_lekcja", "pamiec_zmien", "lista_zapisz"}
