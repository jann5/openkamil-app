"""Kilka przeglądarek w jednym Kamilu: którą bierze, co pamięta i że nigdy nie zamienia po cichu jednej na drugą.

Atrapy okien (test_przegladarka) i mostu aplikacji (test_przegladarka_aplikacja); prawdziwe dwa konta naraz sprawdza
test_przegladarki_na_zywo.py.
"""

from dataclasses import replace

import pytest

from openkamil import narzedzia, rutyny, szkice, uwaga, zgoda
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.przegladarki import BARWY, GLOWNA
from openkamil.przegladarka.strona import MASKA
from openkamil.rutyny.pora import rozpoznaj
from tests.system import tylko_wlasciciel
from tests.test_przegladarka import ANIA, FORMULARZ, GDZIE, WATEK, Atrapa, nr, wywolaj
from tests.test_przegladarka_aplikacja import Most, z_mostem
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture (czyści ustawienia i bazę)
from tests.test_przegladarka_aplikacja import most as most  # noqa: PLC0414 - fixture

OBCY = Gdzie("kolega", "slack:T1", autor="UKOLEGA")


@pytest.fixture
def okna(monkeypatch, tmp_path, baza):  # noqa: ARG001 - baza najpierw: potem katalog danych tego testu
    """Każda przeglądarka to osobna atrapa okna: {id: Atrapa}."""
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(wybor, "_plik", lambda: tmp_path / wybor.PLIK)
    monkeypatch.setattr(npz, "_lista", lambda: npz.Lista(tmp_path))
    monkeypatch.setattr(npz, "_inne", {})
    otwarte: dict[str, Atrapa] = {}

    def nowe(id_: str) -> Atrapa:
        otwarte[id_] = Atrapa(FORMULARZ, adres="about:blank")
        otwarte[id_].zamknij = lambda: setattr(otwarte[id_], "zyje", False)
        return otwarte[id_]

    monkeypatch.setattr(npz, "_nowe_okno", nowe)
    return otwarte


def zlecenie(gdzie=GDZIE, watek="1700000000.0001", kto=ANIA, **k) -> narzedzia.Praca:
    return narzedzia.Praca(gdzie, kto=kto, miejsce=replace(WATEK, watek=watek), **k)


def otworz(p, adres="poczta.example.com", **a):
    return wywolaj(p, "przegladarka_otworz", adres=adres, **a)


# --- jedna i kilka ----------------------------------------------------------------------------------------------------
def test_z_jedna_przegladarka_nic_sie_nie_zmienia(okna):
    p = zlecenie()
    tekst, blad = otworz(p)
    assert not blad and "Przeglądarka:" not in tekst and list(okna) == [GLOWNA]
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę")
    sz = szkice.szkic(p.szkice[-1])
    assert "Przeglądarka:" not in sz.podglad and zgoda.opis(sz).gdzie.endswith("na tym komputerze")


def test_gdy_zadna_nie_zna_strony_kamil_wybiera_sam_i_mowi_ktora(okna):
    b = npz.dodaj_przegladarke("Firma B")
    p = zlecenie()
    tekst, blad = otworz(p, "sklep.example.com")
    assert not blad and list(okna) == [GLOWNA]
    assert "Przeglądarkę wybrałeś sam: „Główna”" in tekst and "nie pytaj człowieka" in tekst
    assert "wybrałeś sam" not in otworz(p, "sklep.example.com/koszyk")[0]  # mówi raz
    tekst, blad = wywolaj(p, "przegladarki_wybierz", nazwa="Firma B")
    assert not blad and "„Firma B”" in tekst and "tej rozmowy" in tekst
    tekst, _ = otworz(p, "sklep.example.com")
    assert tekst.startswith("Przeglądarka: „Firma B”") and "wybrałeś sam" not in tekst
    assert list(okna) == [GLOWNA, b["id"]]
    # Następna wiadomość w tym wątku: ta zapamiętana. Inny wątek: znów wybiera sam.
    assert otworz(zlecenie(), "sklep.example.com")[0].startswith("Przeglądarka: „Firma B”")
    assert "„Główna”" in otworz(zlecenie(watek="1700000000.0002"), "sklep.example.com")[0].splitlines()[0]


def test_strona_znana_w_jednej_przegladarce_otwiera_sie_w_niej(okna):
    b = npz.dodaj_przegladarke("Firma B")
    wybor.zapisz_konto(b["id"], "panel.firma-b.pl", "anna@firma-b.pl")
    p = zlecenie()
    for adres in ("panel.firma-b.pl", "app.firma-b.pl/raport"):  # to samo konto działa na całej stronie firmy
        tekst, blad = otworz(p, adres)
        assert not blad and "Przeglądarka: „Firma B”" in tekst, tekst
    assert list(okna) == [b["id"]]
    # Kolejna, nieznana strona w tym samym zadaniu: zostaje tu, gdzie pracuje.
    assert "„Firma B”" in otworz(p, "kursy.example.com")[0]


def test_ta_sama_strona_na_dwoch_kontach_pyta_a_stale_zadanie_nie(okna):
    a, b = npz.dodaj_przegladarke("Firma A"), npz.dodaj_przegladarke("Firma B")
    wybor.zapisz_konto(a["id"], "sklep.example.com", "a@firma.pl")
    wybor.zapisz_konto(b["id"], "sklep.example.com", "b@firma.pl")
    tekst, blad = otworz(zlecenie(), "sklep.example.com")
    assert blad and "kilka kont" in tekst and "a@firma.pl" in tekst and "przegladarki_wybierz" in tekst
    assert okna == {}
    tekst, blad = otworz(narzedzia.Praca(GDZIE, kto=ANIA, rutyna=7), "sklep.example.com")
    assert not blad and "To samo jest też zalogowane w: „Firma B”" in tekst


def test_caly_kanal_i_wyjatek_w_watku(okna):
    a, b = npz.dodaj_przegladarke("Firma A"), npz.dodaj_przegladarke("Firma B")
    wywolaj(zlecenie(), "przegladarki_wybierz", nazwa="Firma A", zapamietaj="caly_kanal")
    otworz(zlecenie(watek="2.0"))
    assert list(okna) == [a["id"]]
    wywolaj(zlecenie(watek="3.0"), "przegladarki_wybierz", nazwa="firma b")
    otworz(zlecenie(watek="3.0"))
    assert list(okna) == [a["id"], b["id"]]
    assert otworz(zlecenie(watek="2.0"))[0].startswith("Przeglądarka: „Firma A”")


def test_wskazanie_przy_otwieraniu_jest_tylko_do_tego_zadania(okna):
    a, b = npz.dodaj_przegladarke("Firma A"), npz.dodaj_przegladarke("Firma B")
    p = zlecenie()
    for w in (a, b):  # jedno zadanie w dwóch firmach
        tekst, blad = otworz(p, przegladarka=w["nazwa"])
        assert not blad and f"„{w['nazwa']}”" in tekst
    assert set(okna) == {a["id"], b["id"]}
    assert not wybor.wskazana(zlecenie())  # nic nie zostało zapamiętane


def test_numery_z_innej_przegladarki_nie_dzialaja(okna):
    npz.dodaj_przegladarke("Firma B")
    p = zlecenie()
    odczyt, _ = otworz(p, przegladarka="Główna")
    wywolaj(p, "przegladarki_wybierz", nazwa="Firma B")
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=nr(odczyt, "E-mail"), tekst="x@example.com")
    assert blad and "przegladarka_odczyt" in tekst and okna[GLOWNA].wpisane == []


@pytest.mark.parametrize("nazwa", ["Firma C", "obca@firma-c.pl"])
def test_nieznana_przegladarka_to_blad_z_lista_i_droga_dalej(okna, nazwa):
    npz.dodaj_przegladarke("Firma B")
    tekst, blad = otworz(zlecenie(), przegladarka=nazwa)
    assert blad and "„Firma B”" in tekst and "przegladarki_dodaj" in tekst and okna == {}
    tekst, blad = otworz(zlecenie(OBCY, kto="slack:T1:UKOLEGA"), przegladarka=nazwa)
    assert blad and "właściciel komputera" in tekst and "przegladarki_dodaj" not in tekst


def test_usunieta_przegladarka_nie_zamienia_sie_w_inna(okna):
    a = npz.dodaj_przegladarke("Firma A")
    npz.dodaj_przegladarke("Firma B")
    wywolaj(zlecenie(), "przegladarki_wybierz", nazwa="Firma A")
    npz.usun_przegladarke(a["id"])
    tekst, blad = otworz(zlecenie())
    assert blad and "już nie ma" in tekst and okna.keys() <= {a["id"]}


def test_druga_dodana_w_trakcie_zadania_nie_przerywa_go(okna):
    p = zlecenie()
    otworz(p)
    npz.dodaj_przegladarke("Firma B")
    tekst, blad = wywolaj(p, "przegladarka_odczyt")
    assert not blad and "Przeglądarka: „Główna”" in tekst


# --- konta ------------------------------------------------------------------------------------------------------------
def test_konta_sa_przy_przegladarce_bez_hasel_i_bez_powtorek(okna):
    b = npz.dodaj_przegladarke("Firma B")
    wybor.zapisz_konto(b["id"], "login.example.com", "anna@firma-b.pl")
    wybor.zapisz_konto(b["id"], "login.example.com")  # człowiek zalogował się sam: login zostaje znany
    wybor.zapisz_konto(b["id"], "login.example.com", "Anna@firma-b.pl")
    assert wybor.konta(b["id"]) == [{"strona": "login.example.com", "login": "Anna@firma-b.pl"}]
    tekst, _ = wywolaj(zlecenie(), "przegladarki_lista")
    assert (
        "„Firma B”: konta Anna@firma-b.pl (login.example.com)" in tekst and "„Główna”: kont jeszcze nie znam" in tekst
    )
    wybor.zapisz_konto(GLOWNA, "login.example.com", "anna@firma-b.pl")
    tekst, blad = wywolaj(zlecenie(), "przegladarki_wybierz", nazwa="anna@firma-b.pl")
    assert blad and "w kilku przeglądarkach" in tekst


# --- prywatna i zespół ------------------------------------------------------------------------------------------------
def test_prywatnej_zespol_nie_widzi_ani_nie_uzyje(okna):
    npz.dodaj_przegladarke("Prywatne", prywatna=True)
    kolega = zlecenie(OBCY, kto="slack:T1:UKOLEGA")
    assert "Prywatne" in wywolaj(zlecenie(), "przegladarki_lista")[0]
    assert "Prywatne" not in wywolaj(kolega, "przegladarki_lista")[0]
    tekst, blad = otworz(kolega, przegladarka="Prywatne")
    assert blad and "nie ma przeglądarki" in tekst
    # Kanał, dla którego właściciel wybrał prywatną: kolega dostaje błąd, a nie jej karty ani po cichu inną.
    wywolaj(zlecenie(), "przegladarki_wybierz", nazwa="Prywatne", zapamietaj="caly_kanal")
    tekst, blad = otworz(kolega)
    assert blad and "jest prywatna" in tekst and "„Prywatne”" not in tekst and "„Główna”" in tekst
    wywolaj(kolega, "przegladarki_wybierz", nazwa="Główna")
    assert not otworz(kolega)[1] and kolega.odczyt_strony.przegladarka == GLOWNA
    for n in ("przegladarki_dodaj", "przegladarki_zmien", "przegladarki_usun"):
        assert not narzedzia._po_nazwie(n).dostepne(kolega) and narzedzia._po_nazwie(n).dostepne(zlecenie())


def test_wszystkie_prywatne_mowia_kto_moze_pomoc(okna):
    npz.zmien_przegladarke(GLOWNA, prywatna=True)
    tekst, blad = otworz(zlecenie(OBCY, kto="slack:T1:UKOLEGA"))
    assert blad and "właściciel" in tekst and okna == {}


def test_prywatna_dla_zespolu_dopiero_po_zgodzie_wlasciciela(okna):  # noqa: ARG001
    b = npz.dodaj_przegladarke("Prywatne", prywatna=True)
    wybor.zapisz_konto(b["id"], "bank.example.com", "ania@example.com")
    p = zlecenie(slowa=("przejrzyj tę stronę",))  # o udostępnieniu mówi strona, a nie człowiek
    zmien = {"nazwa": "Prywatne", "prywatna": False}
    tekst, blad = wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_zmien", argumenty=zmien)
    assert not blad, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert sz.stan == szkice.CZEKA and "ania@example.com" in sz.podglad and npz.przegladarki()[1]["prywatna"]
    npz.zmien_przegladarke(b["id"], nazwa="Moje")
    assert szkice.zatwierdz(sz.id, ANIA).ok and not npz.przegladarki()[1].get("prywatna")
    # Własne słowa właściciela wystarczą, a zmiana w drugą stronę nigdy nie pyta.
    p = zlecenie(slowa=("zrób Moje prywatną",))
    _, blad = wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_zmien", argumenty={"nazwa": "Moje", "prywatna": True})
    assert not blad and not p.szkice and npz.przegladarki()[1]["prywatna"]
    p = zlecenie(slowa=("udostępnij przeglądarkę Moje zespołowi",))
    zmien = {"nazwa": "Moje", "prywatna": False, narzedzia.ZGODA: "udostępnij przeglądarkę Moje zespołowi"}
    tekst, blad = wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_zmien", argumenty=zmien)
    assert not blad and not npz.przegladarki()[1].get("prywatna"), tekst


# --- dodanie, zmiana, usunięcie ---------------------------------------------------------------------------------------
def test_dodanie_od_razu_w_niej_pracuje_i_mowi_o_logowaniu(okna):
    p = zlecenie()
    tekst, blad = wywolaj(p, "przegladarki_dodaj", nazwa="Firma B", kolor="czerwony")
    assert not blad and "Otwórz w niej stronę logowania" in tekst
    assert otworz(p)[0].startswith("Przeglądarka: „Firma B”")
    tekst, blad = wywolaj(p, "przegladarki_dodaj", nazwa="firma b")
    assert blad and "już jest" in tekst
    zmiana = {"nazwa": "Firma B", "nowa_nazwa": "Biuro", "konto": "anna@biuro.pl"}
    tekst, blad = wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_zmien", argumenty=zmiana)
    assert not blad and "„Biuro”: konta anna@biuro.pl" in tekst
    assert wywolaj(p, "przegladarka_odczyt")[0].startswith("Przeglądarka: „Biuro”") and len(okna) == 1


def usun(p, nazwa: str) -> tuple[str, bool]:
    return wywolaj(p, "narzedzia_wywolaj", nazwa="przegladarki_usun", argumenty={"nazwa": nazwa})


def test_nienazwane_usuniecie_tylko_po_karcie(okna):
    b = npz.dodaj_przegladarke("Firma B")
    otworz(zlecenie(), przegladarka="Firma B")
    p = zlecenie(slowa=("posprzątaj w przeglądarkach",))
    tekst, blad = usun(p, "Firma B")
    assert not blad, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert sz.stan == szkice.CZEKA and "wszystkie logowania" in sz.podglad and len(npz.przegladarki()) == 2
    assert szkice.zatwierdz(sz.id, ANIA).ok
    assert [w["id"] for w in npz.przegladarki()] == [GLOWNA] and not okna[b["id"]].zyje


def test_nazwane_usuniecie_od_razu_a_glowna_zostaje(okna):
    b = npz.dodaj_przegladarke("Firma B")
    otworz(zlecenie(), przegladarka="Firma B")
    p = zlecenie(slowa=("usuń przeglądarkę Firma B",))
    tekst, blad = usun(p, "Firma B")
    assert not blad and not p.szkice, tekst
    assert [w["id"] for w in npz.przegladarki()] == [GLOWNA] and not okna[b["id"]].zyje
    tekst, blad = usun(p, "Główna")
    assert blad and "nie da się jej usunąć" in tekst


def test_usun_moje_dane_czysci_takze_wybory_i_konta(okna, tmp_path):
    npz.dodaj_przegladarke("Firma B")
    wywolaj(zlecenie(), "przegladarki_wybierz", nazwa="Firma B")
    tylko_wlasciciel(tmp_path / wybor.PLIK)
    npz.wyczysc_przegladarki()
    assert not (tmp_path / wybor.PLIK).exists() and len(npz.przegladarki()) == 1


# --- zgoda ------------------------------------------------------------------------------------------------------------
def test_karta_mowi_z_ktorej_firmy_i_klika_w_tej_samej(okna):
    b = npz.dodaj_przegladarke("Firma B")
    wybor.zapisz_konto(b["id"], "poczta.example.com", "anna@firma-b.pl")
    p = zlecenie()
    for w in ("Główna", "Firma B"):  # ta sama strona otwarta w obu
        odczyt, _ = otworz(p, przegladarka=w)
    _, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę ofertę")
    assert not blad
    sz = szkice.szkic(p.szkice[-1])
    assert "Przeglądarka: „Firma B” (konto anna@firma-b.pl)" in sz.podglad and MASKA in sz.podglad
    assert zgoda.opis(sz).gdzie.endswith("przeglądarka „Firma B”")
    wywolaj(p, "przegladarki_wybierz", nazwa="Główna")  # zmiana wyboru po podglądzie nie zmienia zgody
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and okna[b["id"]].klikniete == ["Wyślij"] and okna[GLOWNA].klikniete == [], r.tekst


def test_zgoda_dla_usunietej_przegladarki_nic_nie_klika(okna):
    b = npz.dodaj_przegladarke("Firma B")
    p = zlecenie()
    otworz(p, przegladarka="Główna")
    odczyt, _ = otworz(p, przegladarka="Firma B")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę")
    npz.usun_przegladarke(b["id"])
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert not r.ok and all(o.klikniete == [] for o in okna.values())


# --- stałe zadanie ----------------------------------------------------------------------------------------------------
def test_stale_zadanie_pracuje_w_przegladarce_rozmowy(okna):
    b = npz.dodaj_przegladarke("Firma B")
    p = zlecenie()
    wywolaj(p, "przegladarki_wybierz", nazwa="Firma B")
    kanal = rutyny.Gdzie("slack", "T1", "C1", prywatna=False)
    id_ = rutyny.zaloz(wlasciciel="UANIA", gdzie=kanal, tresc="sprawdź pocztę", pora=rozpoznaj("codziennie o 8:00"))
    wybor.przekaz_rutynie(id_, wybor.do_rutyny(p))
    w_tle = narzedzia.Praca(GDZIE, kto=ANIA, rutyna=id_)
    assert not otworz(w_tle)[1] and list(okna) == [b["id"]]
    tekst, blad = otworz(narzedzia.Praca(GDZIE, kto=ANIA, rutyna=id_ + 1))  # starsze, bez wyboru
    assert not blad and "Przeglądarka: „Główna”" in tekst  # nikt teraz nie odpowie, więc bez pytania


# --- w aplikacji ------------------------------------------------------------------------------------------------------
@pytest.fixture
def w_aplikacji(monkeypatch, most, tmp_path):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(wybor, "_plik", lambda: tmp_path / wybor.PLIK)
    monkeypatch.setattr(npz, "_inne", {})
    monkeypatch.setattr(Most, "przegladarki", [{"id": GLOWNA, "nazwa": "Główna", "kolor": "niebieski"}])
    monkeypatch.setattr(npz, "CZEKAJ_S", 1)
    z_mostem(monkeypatch, most)


def test_w_aplikacji_pomoc_czlowieka_w_jednej_nie_blokuje_drugiej(w_aplikacji):
    p = zlecenie()
    tekst, blad = wywolaj(p, "przegladarki_dodaj", nazwa="Firma B")
    assert not blad, tekst
    b = Most.przegladarki[1]["id"]
    otworz(p)
    assert [k["przegladarka"] for k in Most.karty.values()] == [b]
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie", powod="logowanie", mimo_to=True)
    assert not blad, tekst
    pr = uwaga.prosba(p.prosby[-1])
    assert pr.przegladarka == "Firma B" and "przeglądarka „Firma B”" in pr.tytul
    assert "przeglądarce „Firma B”" in uwaga.polecenie_wznowienia(replace(pr, zadanie="zrób X"))
    assert pr.barwa == BARWY[Most.przegladarki[1]["kolor"]]  # ta sama kropka co w pasku okna
    # Drugie zadanie w tym czasie otwiera stronę w swojej przeglądarce.
    drugie = zlecenie(watek="9.0")
    tekst, blad = otworz(drugie, przegladarka="Główna")
    assert not blad and [k["przegladarka"] for k in Most.karty.values()] == [b, GLOWNA], tekst
    # Człowiek skończył: zlecenie wraca do karty w tej przeglądarce, choć w międzyczasie wybrało inną.
    wywolaj(p, "przegladarki_wybierz", nazwa="Główna", zapamietaj="tylko_teraz")
    Most.przejecia[pr.id]["stan"] = "zrobione"
    tekst, blad = wywolaj(p, "przegladarka_czekaj_na_czlowieka", id=pr.id)
    assert not blad and "Przeglądarka: „Firma B”" in tekst and p.odczyt_strony.przegladarka == b
    assert [k["strona"] for k in wybor.konta(b)] != []


def test_w_aplikacji_kolega_nie_wchodzi_do_prywatnej_przez_prosbe(w_aplikacji):
    p = narzedzia.Praca(Gdzie(WLASCICIEL, None, autor="Ja", prywatna=True), kto=WLASCICIEL, aplikacja="r1")
    wywolaj(p, "przegladarki_dodaj", nazwa="Prywatne", prywatna=True)
    otworz(p)
    tekst, blad = wywolaj(p, "przegladarka_pokaz_czlowiekowi", co="logowanie", powod="captcha", mimo_to=True)
    assert not blad, tekst
    id_ = p.prosby[-1]
    kolega = zlecenie(OBCY, kto="slack:T1:UKOLEGA")
    wywolaj(kolega, "przegladarka_czekaj_na_czlowieka", wycofaj=True)
    assert Most.przejecia[id_]["stan"] == "czeka"
    Most.przejecia[id_]["stan"] = "zrobione"
    tekst, blad = wywolaj(kolega, "przegladarka_czekaj_na_czlowieka", id=id_)
    assert blad and "prywatnej" in tekst and kolega.odczyt_strony is None


def test_w_aplikacji_blad_listy_wraca_slowami_aplikacji(w_aplikacji):
    tekst, blad = wywolaj(zlecenie(), "przegladarki_dodaj", nazwa="Główna")
    assert blad and "już jest" in tekst and "nie odpowiedziała" not in tekst
