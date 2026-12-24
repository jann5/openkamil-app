"""Na kanale Kamil nie zdradza prywatnych zapisów i nie mówi nieprawdy, że nic nie ma: wynik pamięci jest taki sam, czy
coś zostało ukryte, czy niczego nie ma, i dla osoby z dostępem, i bez niego."""

from datetime import datetime

import pytest

from openkamil import listy, narzedzia, pamiec, umiejetnosci, wykonawca
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

OLA, JAN = "slack:U0OLA", "slack:U0JAN"
KANAL = Gdzie(OLA, "slack:T1")
KANAL_JANA = Gdzie(JAN, "slack:T1")
DM = Gdzie(OLA, "slack:T1", prywatna=True)
TERAZ = datetime.now()  # jedna godzina we wszystkich odczytach, także gdy test trafi na przełom minuty

PYTANIA = [
    ("pamiec_szukaj", {"zapytanie": "rabat Jodła"}),
    ("pamiec_szukaj", {"zapytanie": "rabat Jodła", "takze_prywatne": "pokaż moje prywatne"}),
    ("pamiec_lista", {}),
    ("pamiec_ustalenia", {}),
    ("pamiec_o", {"nazwa": "Hotel Jodła"}),
    ("procedury_lista", {}),
    ("klient_sprawdz", {"nazwa": "Hotel Jodła"}),
    ("lista_czytaj", {}),
]


@pytest.fixture(autouse=True)
def baza():
    migruj()


def wyniki(g):
    token, p = narzedzia.otworz(g, slowa=("jaki rabat ma Jodła?",), miejsce=Miejsce("slack", "T1", "C0OGOLNY", ""))
    try:
        w = []
        for nazwa, a in PYTANIA:
            z_katalogu = narzedzia._po_nazwie(nazwa, p=p).w_katalogu
            co = ("narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}) if z_katalogu else (nazwa, a)
            tekst, blad = narzedzia.wywolaj(p, *co)
            assert not blad, tekst
            w.append(tekst)
    finally:
        narzedzia.zamknij(token)
    return [
        *w,
        wykonawca._kontekst(g, skad=None, zlecajacy=None, internet=False, teraz=TERAZ, mcp=True, tekst="rabat Jodły?"),
    ]


def test_z_wyniku_na_kanale_nie_da_sie_odgadnac_ze_cos_jest():
    puste = wyniki(KANAL)
    pamiec.zapisz_fakt(DM, "Hotel Jodła dostaje 12% rabatu", "osoba")
    pamiec.zapisz_fakt(DM, "Hotel Jodła: umowa do piątku", "osoba", rodzaj="ustalenie", kto_obiecal="Ola")
    listy.zaloz(DM, None, "Rabaty", listy.kolumny(["Klient"]), zakres="osoba")
    zamkniety = Gdzie(OLA, "slack:T1", widzowie=(OLA,))
    pamiec.zapisz_fakt(zamkniety, "Hotel Jodła: 12% to najniższa cena", "ograniczony", dostep=[OLA])
    umiejetnosci.zapisz(DM, "Rabat Jodły", "12%", opis="rabat 12%", zakres="osoba")
    assert wyniki(KANAL) == puste == wyniki(KANAL_JANA)
    for w in puste[:3]:
        assert "Na tym kanale nie mam tej informacji" in w and "nic takiego nie ma" not in w


def test_prywatnie_odpowiedz_jest_wprost():
    pamiec.zapisz_fakt(DM, "Hotel Jodła dostaje 12% rabatu", "osoba", encje=["klient: Hotel Jodła"])
    razem = str(wyniki(DM))
    assert "12% rabatu" in razem and "Na tym kanale" not in razem
