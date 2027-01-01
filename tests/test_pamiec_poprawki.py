"""Poprawka, powiązanie i historia faktu trzymają się tej samej granicy co nowy fakt: treść z rozmowy prywatnej albo
zamkniętej nie trafia do zespołu bez prośby osoby, a wynik mówi Kamilowi, co dalej."""

import pytest

from openkamil import narzedzia, pamiec, pamiec_encje
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie

ANIA = "slack:T1:UANIA"
KANAL = Gdzie(ANIA, "slack:T1", autor="Ania")
DM = Gdzie(ANIA, "slack:T1", autor="Ania", prywatna=True)
ZAMKNIETA = Gdzie(ANIA, "slack:T1", autor="Ania", widzowie=("slack:T1:UJAN",))
OLA = Gdzie("slack:T1:UOLA", "slack:T1")
JAN_DM = Gdzie("slack:T1:UJAN", "slack:T1", prywatna=True)
NOTATKI = "Zrób z tego listę zadań\nHurtownia Demo ma kłopoty, płaci dopiero po 60 dniach\nJan dzwoni do nich"
NOWY = "Hurtownia Demo płaci po 60 dniach, ma kłopoty"


@pytest.fixture(autouse=True)
def baza():
    migruj()


@pytest.fixture
def wspolny():
    return pamiec.zapisz_fakt(
        KANAL, "Hurtownia Demo płaci w 14 dni", temat="płatności Demo", encje=["klient: Hurtownia Demo"]
    ).id


def narzedzie(g, nazwa, slowa=(), przeglad=False, /, **a):
    token, p = narzedzia.otworz(g, slowa=slowa, przeglad=przeglad)
    try:
        if nazwa not in ("pamiec_zmien", "pamiec_zapisz"):
            nazwa, a = "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}
        return *narzedzia.wywolaj(p, nazwa, a), p
    finally:
        narzedzia.zamknij(token)


def teksty(g):
    return [f.tekst for f in pamiec.fakty(g)]


@pytest.mark.parametrize("przeglad", [False, True])
def test_poprawka_z_notatek_w_rozmowie_prywatnej_zostaje_u_osoby(wspolny, przeglad):
    a = {"id": wspolny, "tekst": NOWY, "powod": "kłopoty", "nie_zapamietywac": False, "tylko_to_polecenie": False}
    wynik, blad, p = narzedzie(DM, "pamiec_zmien", [NOTATKI], przeglad, **a)
    assert not blad and "zostaje bez zmian" in wynik and "zapytaj" in wynik and f"[{wspolny}]" in wynik
    assert teksty(OLA) == ["Hurtownia Demo płaci w 14 dni"]
    assert NOWY in teksty(DM)
    assert len(p.zapamietane) == (0 if przeglad else 1)  # „Cofnij” pod odpowiedzią dotyczy nowego zapisu
    assert "kłopoty" not in str(pamiec.historia_faktu(OLA, wspolny))


@pytest.mark.parametrize("prosba", ["popraw to dla całego zespołu", "zapamiętaj, że Hurtownia Demo płaci po 60 dniach"])
def test_na_prosbe_osoby_poprawka_idzie_do_zespolu_bez_osobistej_kopii(wspolny, prosba):
    narzedzie(DM, "pamiec_zmien", [NOTATKI], id=wspolny, tekst=NOWY)
    wynik, blad, _ = narzedzie(DM, "pamiec_zmien", [prosba, NOTATKI], id=wspolny, tekst=NOWY)
    assert not blad and "wprost" in wynik
    assert teksty(OLA) == [NOWY] == teksty(DM)


def test_poprawka_na_otwartym_kanale_i_wlasnego_faktu_bez_zmian(wspolny):
    assert not narzedzie(KANAL, "pamiec_zmien", ["płacą teraz w 30 dni"], id=wspolny, tekst="Demo płaci w 30 dni")[1]
    assert teksty(OLA) == ["Demo płaci w 30 dni"]
    moj = pamiec.zapisz_fakt(DM, "Wolę krótkie maile", "osoba", rodzaj="preferencja").id
    assert "poprawiono" in narzedzie(DM, "pamiec_zmien", ["długie"], id=moj, tekst="Wolę długie maile")[0]


def test_poprawka_z_zamknietej_rozmowy_zostaje_u_jej_osob(wspolny):
    wynik, blad, _ = narzedzie(ZAMKNIETA, "pamiec_zmien", [NOTATKI], id=wspolny, tekst=NOWY)
    assert not blad and "zamkniętej rozmowy" in wynik
    assert NOWY not in teksty(OLA) and NOWY in teksty(JAN_DM)


def test_fakt_z_innym_kregiem_osob_nie_dostaje_tresci_z_tej_rozmowy():
    szerszy = Gdzie(ANIA, "slack:T1", widzowie=("slack:T1:UJAN", "slack:T1:UOLA"))
    nr = pamiec.zapisz_fakt(szerszy, "Projekt Alfa rusza w maju", "ograniczony").id
    narzedzie(ZAMKNIETA, "pamiec_zmien", ["rusza w czerwcu"], id=nr, tekst="Projekt Alfa rusza w czerwcu")
    ola_dm = Gdzie(OLA.osoba, OLA.zespol, prywatna=True)
    assert teksty(ola_dm) == ["Projekt Alfa rusza w maju"] and "Projekt Alfa rusza w czerwcu" in teksty(JAN_DM)
    narzedzie(szerszy, "pamiec_zmien", ["rusza w lipcu"], id=nr, tekst="Projekt Alfa rusza w lipcu")
    assert teksty(ola_dm) == ["Projekt Alfa rusza w lipcu"]


def test_zapomniec_wolno_zawsze_ale_powod_z_rozmowy_prywatnej_nie_zostaje(wspolny):
    assert not narzedzie(DM, "pamiec_zmien", [NOTATKI], id=wspolny, tekst="", powod="Demo ma kłopoty")[1]
    assert teksty(OLA) == [] and "kłopoty" not in str(pamiec.historia_faktu(OLA, wspolny))


@pytest.mark.parametrize("g", [DM, ZAMKNIETA])
def test_powiazanie_i_opis_z_zamknietego_miejsca_nie_ida_do_zespolu(g):
    pamiec_encje.zapisz_encje(KANAL, "klient", "Hurtownia Demo", opis="hurtownia z Poznania")
    pamiec_encje.zapisz_encje(KANAL, "osoba", "Jan Kowalski")
    a = {"rodzaj": "klient", "nazwa": "Hurtownia Demo", "opis": "bankrut", "powiazana_z": "Jan Kowalski"}
    wynik, blad, _ = narzedzie(g, "pamiec_encja", [NOTATKI], **a, jak="ma romans z")
    assert not blad and "nie zapisane" in wynik and "bez nowego opisu" in wynik
    o = pamiec_encje.o_encji(OLA, "Hurtownia Demo")
    assert o.powiazane == () and o.encja.opis == "hurtownia z Poznania"
    slowa = ["Zapamiętaj: Hurtownię Demo prowadzi Jan"]
    narzedzie(
        DM, "pamiec_encja", slowa, rodzaj="klient", nazwa="Hurtownia Demo", powiazana_z="Jan Kowalski", jak="prowadzi"
    )
    assert [r for r, _ in pamiec_encje.o_encji(OLA, "Hurtownia Demo").powiazane] == ["prowadzi"]


def test_historia_nie_pokazuje_osobistych_tresci_innym(wspolny):
    moj = pamiec.zapisz_fakt(DM, "Szukam nowej pracy", "osoba").id
    wynik, blad, _ = narzedzie(KANAL, "pamiec_historia", ["pokaż historię"], id=moj)
    assert blad and "nowej pracy" not in wynik and "w rozmowie prywatnej" in wynik
    pamiec.zmien_fakt(DM, moj, "Mam nową pracę od maja")
    assert "nowej pracy" not in narzedzie(KANAL, "pamiec_cofnij", ["cofnij"], id=moj)[0]
    pamiec.zmien_fakt(DM, moj, "Od maja pracuję w Poznaniu")
    pamiec.przenies_fakt(DM, moj, "zespol")
    for g in (OLA, KANAL):  # wersja sprzed udostępnienia
        assert "nowej pracy" not in narzedzie(g, "pamiec_historia", id=moj)[0]
    assert "nowej pracy" in narzedzie(DM, "pamiec_historia", id=moj)[0]
    assert "nowej pracy" in str(pamiec.historia_faktu(KANAL, moj))  # ekran Pamięć jej właściciela
    assert "nowej pracy" not in str(pamiec.historia_faktu(OLA, moj))


def test_cudzego_faktu_nie_da_sie_poprawic(wspolny):
    moj = pamiec.zapisz_fakt(DM, "Szukam nowej pracy", "osoba").id
    with pytest.raises(BladPamieci, match="nie ma faktu"):
        pamiec.popraw_fakt(OLA, moj, "x y z")
