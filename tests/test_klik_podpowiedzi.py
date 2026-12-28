"""Podpowiedź pod odpowiedzią, którą ułożył Kamil, a kliknęła osoba. Wycofanie, odmowa i „pytaj mnie” działają od
razu, jak wpisane. Wysyłka nie wychodzi bez zgody, ale zamiast odmowy osoba dostaje kartę. Dane fikcyjne."""

import pytest

from openkamil import narzedzia, nastepny_krok, pamiec, polecenia, szkice, uczenie, zgoda_start, zgody
from openkamil.sterowanie import Zmiana
from openkamil.szkice import CZEKA, ODRZUCONY, WYKONANY
from tests.test_karta_slowem import slad, stan, wpis, zlecenie  # noqa: F401
from tests.test_listy import JAN, OLA_DM, baza, nazwy  # noqa: F401
from tests.test_umiejetnosci import SKRYPT, um, uzyj

WATEK = "7.1"
WYCOFAJ = "Wycofaj starsze wpisy na kanał"
PYTAJ = "Od teraz pytaj mnie przed wysłaniem maila"


def zapamietaj(tekst, osoba=None, rozmowa="D1"):
    osoba = osoba or OLA_DM.osoba.split(":", 2)[-1]
    m = narzedzia.Miejsce("slack", "T1", rozmowa, WATEK)
    nastepny_krok._zapamietaj_klik(m, nastepny_krok.Pokazane(osoba, "1.2", True, 0, True, nastepny_krok._odcisk(tekst)))


def kliknij(tekst, *, osoba=None, **k):
    """Praca po kliknięciu: treść jest od programu, a słów osoby w niej nie ma."""
    zapamietaj(tekst, osoba)
    return zlecenie("", watek=WATEK, zadanie=tekst, **k)


def karta_wycofaj(p, slowa=WYCOFAJ, **a):
    return narzedzia.wywolaj(
        p, "narzedzia_wywolaj", {"nazwa": "karta_wycofaj", "argumenty": {"wszystkie": True, "slowa": slowa, **a}}
    )[0]


@pytest.fixture
def dwie(slad):  # noqa: F811
    karty = [wpis("poniedziałek", watek=WATEK)[1]]
    p = zlecenie("zrób wpis o wtorku", watek=WATEK)
    narzedzia.wywolaj(p, "probne", {"co": "wtorek"})
    if not p.szkice:
        narzedzia.wywolaj(p, "probne", {"co": "wtorek", "zamiast": 0})
    return [*karty, szkice.szkic(p.szkice[-1])]


# --- działa od razu ---------------------------------------------------------------------------------------------------
def test_klik_wycofuje_karty_tak_jak_wpisane(dwie, slad):  # noqa: F811
    p = kliknij(WYCOFAJ)
    karta_wycofaj(p)
    assert [stan(x) for x in dwie] == [ODRZUCONY, ODRZUCONY] and slad[0] == []


def test_klik_wycofuje_tylko_wskazana(dwie):
    karta_wycofaj(kliknij(WYCOFAJ), wszystkie=False, numery=[dwie[0].id])
    assert [stan(x) for x in dwie] == [ODRZUCONY, CZEKA]


def test_klik_w_trakcie_innej_pracy_tez_wycofuje(dwie):
    p = zlecenie("policz faktury", watek=WATEK, zadanie="policz faktury")
    assert "bez jego słów" in karta_wycofaj(p)
    zapamietaj(WYCOFAJ)
    narzedzia.nowe_slowa(p, [Zmiana(WYCOFAJ, slowa="")])
    karta_wycofaj(p)
    assert [stan(x) for x in dwie] == [ODRZUCONY, ODRZUCONY]


@pytest.mark.parametrize("jak", ["cudzy", "bez", "inny", "rutyna", "zmyslone"])
def test_bez_klikniecia_tej_osoby_karty_zostaja(dwie, jak):
    if jak == "cudzy":
        p = kliknij(WYCOFAJ, osoba="U0INNY")
    elif jak == "rutyna":
        p = kliknij(WYCOFAJ, rutyna=7)
    elif jak == "zmyslone":
        p = kliknij("Policz faktury")
    else:
        if jak == "inny":
            zapamietaj("Policz faktury")
        p = zlecenie("", watek=WATEK, zadanie=WYCOFAJ)
    karta_wycofaj(p)
    assert [stan(x) for x in dwie] == [CZEKA, CZEKA]


def test_plik_dopisany_w_trakcie_nie_udaje_klikniecia(dwie):
    p = zlecenie("policz faktury", watek=WATEK, zadanie="policz faktury")
    narzedzia.nowe_slowa(p, [Zmiana(WYCOFAJ, slowa="")])  # tekst programu, nikt go nie kliknął
    karta_wycofaj(p)
    assert p.klikniete == () and [stan(x) for x in dwie] == [CZEKA, CZEKA]


def test_klik_odrzuc_zamyka_karte_zanim_ruszy_kamil(slad):  # noqa: F811
    _, sz = wpis(watek=WATEK)
    p = kliknij("Odrzuć")
    assert stan(sz) == ODRZUCONY and "odmówiła na karcie" in p.nota_zgod


def test_klik_pytaj_mnie_cofa_zgode(slad):  # noqa: F811
    kto = OLA_DM.osoba
    zgody.udziel(zgody.Dzialanie(kto, zgody.MAIL, ("mail:ali@test.local",), "x"), zgody.Przycisk(kto))
    p = kliknij(PYTAJ)
    assert "zgoda_zapisz" in p.nota_zgod
    # Model nic nie zapisał, więc po odpowiedzi cofa program i sam mówi to osobie.
    assert "ali@test.local" in zgoda_start.po_odpowiedzi(p, "Dobrze.") and zgody.lista(kto) == []


def test_klik_w_oknie_aplikacji(slad):  # noqa: F811
    kto = OLA_DM.osoba
    zgody.udziel(zgody.Dzialanie(kto, zgody.MAIL, ("mail:ali@test.local",), "x"), zgody.Przycisk(kto))
    polecenia.zaproponuj(PYTAJ)
    p = narzedzia.otworz(OLA_DM, kto=kto, slowa=("",), zadanie=PYTAJ, aplikacja="a1")[1]
    zgoda_start.koniec(p)  # także gdy praca się urwała
    assert zgody.lista(kto) == [] and p.cofniete_zgody


def test_klik_tylko_dla_mnie_zaweza_a_dla_zespolu_nie_rozszerza(slad):  # noqa: F811
    assert pamiec.zastrzega(narzedzia._slowa_do_pamieci(kliknij("Zapamiętaj to tylko dla mnie")))
    assert narzedzia._slowa_do_pamieci(kliknij("Zapamiętaj to dla całego zespołu")) == ("",)


def test_klik_zapamietaj_na_stale(slad):  # noqa: F811
    lekcja = {"jak": "kwota 1200,00 zł z groszami", "na_stale": "polecenie"}
    assert narzedzia._lekcja(kliknij("Popraw kwotę"), lekcja) == uczenie.TYLKO_TA_RZECZ
    assert "zapisano lekcję" in narzedzia._lekcja(kliknij("Zapamiętaj to na stałe"), lekcja)


def test_klik_zastepuje_procedure_te_sama_co_w_pliku(slad):  # noqa: F811
    g = OLA_DM
    um.zapisz(g, "raport", "1. Krok", opis="gdy raport", powod="x", zakres="osoba", nowe={"a.py": SKRYPT})
    pk = um.Paczka("raport", "gdy raport", "1. Inny krok", {"a.py": SKRYPT})
    (narzedzia.komputer.katalog(g.zespol) / "nowa.zip").write_bytes(um.pakuj(pk))
    a = {"plik": "nowa.zip", "zastap": "zastąp starą wersję"}
    wynik, blad = uzyj(kliknij("Pokaż starą wersję"), "procedura_wczytaj", a)
    assert blad and "Zapytaj osobę" in wynik
    wynik, blad = uzyj(kliknij("Zastąp starą wersję procedury"), "procedura_wczytaj", a | {"zastap": "Zastąp starą"})
    assert not blad, wynik


# --- wysyłka: karta zamiast odmowy ------------------------------------------------------------------------------------
@pytest.mark.parametrize("ktore", ["wszystkie", "jedna"])
def test_klik_wyslij_pokazuje_karty_i_nic_nie_wysyla(dwie, slad, ktore):  # noqa: F811
    p = kliknij("Wyślij oba wpisy na kanał")
    a = {"szkice": [dwie[0].id]} if ktore == "jedna" else {}
    wynik, blad = narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "Wyślij oba wpisy na kanał", **a})
    assert not blad and "wystarczy kliknąć na karcie" in wynik and "nie ma w najnowszej" not in wynik
    assert p.szkice == [x.id for x in (dwie[:1] if ktore == "jedna" else dwie)]
    assert slad[0] == [] and [stan(x) for x in dwie] == [CZEKA, CZEKA]


def test_klik_wyslij_w_trakcie_pracy_tez_tylko_pokazuje(dwie, slad):  # noqa: F811
    p = zlecenie("policz faktury", watek=WATEK, zadanie="policz faktury")
    zapamietaj("Wyślij oba wpisy na kanał")
    narzedzia.nowe_slowa(p, [Zmiana("Wyślij oba wpisy na kanał", slowa="")])
    narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "Wyślij oba wpisy"})
    assert slad[0] == [] and p.szkice == [x.id for x in dwie]


def test_nowa_wysylka_po_kliku_to_karta(slad):  # noqa: F811
    p = kliknij("Wyślij wpis na kanał")
    narzedzia.wywolaj(p, "probne", {"co": "środa", narzedzia.ZGODA: "Wyślij wpis na kanał"})
    assert slad[0] == [] and len(p.szkice) == 1


def test_wpisane_zatwierdzam_dziala_jak_dotad(dwie, slad):  # noqa: F811
    p = zlecenie("zatwierdzam wszystkie", watek=WATEK, zadanie="zatwierdzam wszystkie")
    narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "zatwierdzam wszystkie"})
    assert [stan(x) for x in dwie] == [WYKONANY, WYKONANY] and len(slad[0]) == 2


def test_na_kanale_nie_pokazuje_kart_z_innej_rozmowy(slad):  # noqa: F811
    _, sz = wpis(watek=WATEK, rozmowa="D1")
    p = kliknij("Wyślij wpis na kanał", rozmowa="C5", g=OLA_DM.__class__(**{**vars(OLA_DM), "prywatna": False}))
    zapamietaj("Wyślij wpis na kanał", rozmowa="C5")
    wynik, _ = narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "Wyślij wpis", "szkice": [sz.id]})
    assert p.szkice == [] and sz.tytul not in wynik
