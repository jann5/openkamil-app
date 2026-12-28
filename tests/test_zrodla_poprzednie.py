"""Plik i wynik poprzedniego uruchomienia niosą swoje źródła: to, co wyszło z poczty, dalej jest z poczty, choć następne
uruchomienie samo do niej nie zagląda. Na kanale, na którym ta treść już była, nikt o nią drugi raz nie pyta."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, pliki_usuniete, pliki_zlecen, szkice, zgody
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import pochodzenie, przebieg, zgody_rutyn
from tests.test_popraw_i_usun_wpis import slack, slack_bez_zmian  # noqa: F401
from tests.test_rutyny import KANAL_C, swiat  # noqa: F401
from tests.test_rutyny import zaloz as zaloz_na_kanale
from tests.test_rutyny_cicho import dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, czytaj, karta, kliknij, zadanie, zespol  # noqa: F401
from tests.test_zakres import JA, poczta, zrob  # noqa: F401
from tests.test_zrodla_wysylki import BEZ_POCZTY, CALE, KANAL, pogoda, praca, zaloz

MAIL = "codziennie o 9 wyślij maila do jan@firma.pl z pogodą"


def plik(nazwa="z.xlsx"):
    k = ustawienia().katalog_danych / "pliki" / nazwa.split(".")[0]
    k.mkdir(parents=True)
    (k / nazwa).write_text("x")
    return k / nazwa


def nastepne(id_: int, *slowa: str) -> narzedzia.Praca:
    """Następne uruchomienie, zanim użyje pierwszego narzędzia."""
    p = praca(id_, *slowa)
    p.pochodzenie |= pochodzenie.na_starcie(p, wznowione=False, sam_czyta=False)
    return p


def zmien(id_: int, **pola) -> None:
    with sesja() as s:
        for k, v in pola.items():
            setattr(s.get(Rutyna, id_), k, v)


@pytest.mark.parametrize("pliki", [True, False])
def test_mail_z_tego_co_poprzednio_wyszlo_z_kalendarza_pyta_raz(poczta, pliki):  # noqa: F811
    id_ = zaloz(MAIL)
    przebieg.zapisz(id_, wynik="Gotowe.", pochodzenie={"kalendarz"}, pliki=[plik()] if pliki else [])
    p = nastepne(id_, MAIL)
    pogoda(p, "Dziś słońce.", zgoda_czlowieka=MAIL)
    assert poczta == [] and "z kalendarza" in szkice.szkic(p.szkice[0]).podglad
    assert szkice.zatwierdz(p.szkice[0], JA, wybor=CALE).ok and len(poczta) == 1
    przebieg.zapisz(id_, wynik="Gotowe.", pochodzenie=p.pochodzenie)
    p = nastepne(id_, MAIL)
    pogoda(p, "Dziś deszcz.")
    assert p.szkice == [] and len(poczta) == 2


def test_publiczne_i_nazwane_zrodla_dalej_nie_pytaja(poczta):  # noqa: F811
    for slowa, skad in ((MAIL, {"strona", "dane"}), (f"{MAIL} i skrótem moich maili", {"poczta"}), (MAIL, set())):
        id_ = zaloz(slowa)
        przebieg.zapisz(id_, wynik="Gotowe.", pochodzenie=skad)
        ile = len(poczta)
        p = nastepne(id_, slowa)
        pogoda(p, f"Dziś słońce {ile}.", zgoda_czlowieka=slowa)
        assert p.szkice == [] and len(poczta) == ile + 1


def test_plik_trzyma_zrodla_dopoki_zadanie_na_nim_pracuje():
    id_ = zaloz(BEZ_POCZTY)
    stary = plik()
    przebieg.zapisz(id_, wynik="Z plikiem.", pochodzenie={"poczta"}, pliki=[stary])
    przebieg.zapisz(id_, wynik="Bez pliku.", notatka="n", pochodzenie={"kalendarz"})
    assert przebieg.pochodzenie(id_) == {"poczta", "kalendarz"}
    przebieg.zapisz(id_, cisza="nic", notatka="", pochodzenie=set())
    przebieg.zapisz(id_, wynik="Bez pliku.", pochodzenie=set())
    assert przebieg.pochodzenie(id_) == {"poczta"}
    pliki_usuniete.usun(pliki_zlecen.klucz(stary))
    assert przebieg.pochodzenie(id_) == set()
    przebieg.zapisz(id_, wynik="Nowy.", pochodzenie={"kontakty"}, pliki=[plik("nowy.xlsx")])
    przebieg.zapisz(id_, wynik="Dalej.", pochodzenie=set())
    assert przebieg.pochodzenie(id_) == {"kontakty"}


def test_zapis_bez_zrodel_liczy_sie_jak_nieznany():
    id_ = zaloz(BEZ_POCZTY)
    przebieg._nadpisz(id_, {"wynik": "x", "kiedy": "2026-12-20T08:00:00+00:00", "wpis": True})
    assert przebieg.pochodzenie(id_) == {pochodzenie.INNE}
    przebieg.zapisz(id_, wynik="x", pliki=[plik()])
    przebieg.zapisz(id_, wynik="x", pochodzenie=set())
    assert przebieg.pochodzenie(id_) == {pochodzenie.INNE}


def test_zadanie_bez_wyniku_nic_nie_wnosi():
    assert przebieg.pochodzenie(zaloz(BEZ_POCZTY)) == set()


# --- kanał ------------------------------------------------------------------------------------------------------------
def test_wynik_i_plik_ktore_byly_na_kanale_nie_pytaja_tam_drugi_raz(zespol):  # noqa: F811
    id_ = zadanie()

    def z_plikiem(p, _):
        f = p.katalog_wynikow() / "zestawienie.csv"
        f.write_text("wiersz")
        p.pliki.append(f)
        p.wybor.wskaz(f, "zestawienie")
        return czytaj("poczta_szukaj", "Oferta: 1200 zł.")(p, _)

    zespol.gra(z_plikiem)
    dzien(zespol)
    kliknij(karta(zespol))
    zespol.gra(czytaj("rozmowa_szukaj", "Oferta: 1300 zł, termin piątek."))
    for n in (1, 2):
        dzien(zespol, n)
    assert len(zespol.kanal.w_rozmowie(C)) == 3 and len(zespol.karty) == 1
    assert "Oferta: 1200" in zespol.polecenia[1]
    assert pochodzenie.bez_miejsca(przebieg.pochodzenie(id_)) >= {"poczta"}  # mail albo inny kanał o tym wie


def test_wynik_sprzed_aktualizacji_na_swoim_kanale_nie_pyta(zespol):  # noqa: F811
    id_ = zadanie()
    przebieg._nadpisz(id_, {"wynik": "Oferta: 1200 zł.", "kiedy": "2026-12-20T08:00:00+00:00", "wpis": True})
    zespol.gra(czytaj("rozmowa_szukaj"))
    dzien(zespol)
    assert len(zespol.kanal.w_rozmowie(C)) == 1 and zespol.karty == []


def test_z_kanalu_na_inny_kanal_pyta(zespol):  # noqa: F811
    id_ = zadanie()
    przebieg.zapisz(id_, wynik="Trzy sprawy.", wpis=True, pochodzenie={"poczta"})
    cel, m = zgody_rutyn.cel_wysylki, Miejsce("slack", "T1", C, "")
    assert cel(id_, zespol.kanal, m, "Dalej.", (), przebieg.pochodzenie(id_)).wpis is True
    inny = replace(m, rozmowa="C0INNY0002")
    zgody.udziel(zgody_rutyn._wpis(id_, inny, "U_ANIA", False, ""), zgody.Przycisk("slack:T1:U_ANIA"))
    zmien(id_, rozmowa=inny.rozmowa)
    c = cel(id_, zespol.kanal, inny, "Dalej.", (), przebieg.pochodzenie(id_))
    assert c.szkice and "z poczty" in szkice.szkic(c.szkice[0]).podglad


def test_wpis_narzedziem_na_ten_sam_kanal_nie_pyta_a_na_inny_pyta(slack):  # noqa: F811
    id_ = zaloz(BEZ_POCZTY)
    zmien(id_, rozmowa=KANAL.rozmowa, prywatna=False)
    przebieg.zapisz(id_, wynik="Trzy sprawy.", pochodzenie={"poczta"})
    zgoda = zgody.Dzialanie(JA, zgody.SLACK_WPIS, ("slack:T1:C0INNY0001", "slack:T1:C0INNY0002"), rutyna=id_)
    zgody.udziel(zgoda, zgody.Przycisk(JA))
    for kanal, kart in (("C0INNY0001", 0), ("C0INNY0002", 1)):
        p = praca(None, po_rutynie=id_)  # dalszy ciąg po karcie pisze na kanał sam
        p.pochodzenie |= przebieg.pochodzenie(id_)
        zrob(p, "slack_napisz", kanal=kanal, tekst=f"Dalej na {kanal}.")
        assert len(p.szkice) == kart, kanal
    assert "z poczty" in szkice.szkic(p.szkice[0]).podglad


def test_dopisek_o_miejscu_nie_wychodzi_do_czlowieka_ani_do_zapisu():
    w = pochodzenie.widziane({"poczta", "komputer:/a/b>c.txt"}, "slack:T1:C1")
    assert pochodzenie.dla_miejsca(w, "slack:T1:C1") == set()
    assert pochodzenie.dla_miejsca(w, "slack:T1:C2") == {"poczta", "komputer:/a/b>c.txt"}
    assert pochodzenie.widziane(w, "slack:T1:C2") == pochodzenie.widziane(
        {"poczta", "komputer:/a/b>c.txt"}, "slack:T1:C2"
    )
    assert pochodzenie.po_ludzku(w, False) == "z poczty i z plików albo programów na komputerze"
    id_ = zaloz(BEZ_POCZTY)
    przebieg.zapisz(id_, wynik="x", pochodzenie=w | {pochodzenie.ZEWNATRZ})
    assert przebieg.pochodzenie(id_) == {"poczta", "komputer:/a/b>c.txt"}


def test_plik_ktory_dostala_tylko_osoba_nie_liczy_sie_na_kanale(kamil):  # noqa: F811
    id_ = zaloz_na_kanale(KANAL_C)
    przebieg.zapisz(id_, wynik="Prywatnie", wpis=False, pochodzenie={"poczta"}, pliki=[plik()])
    assert przebieg.pochodzenie(id_) == set()
    przebieg.doszlo(id_, True)
    assert pochodzenie.bez_miejsca(przebieg.pochodzenie(id_)) == {"poczta"}


@pytest.mark.parametrize("plik", ["~nie-ma-takiej-osoby/umowa.txt", "a" * 5000, "a\0b"])
def test_dziwna_sciezka_nie_wywraca_narzedzia(plik):
    p = SimpleNamespace(gdzie=SimpleNamespace(prywatna=False))
    assert pochodzenie.z_narzedzia(p, "dysk_otworz", {"plik": plik}) == {f"komputer:{plik}"}
