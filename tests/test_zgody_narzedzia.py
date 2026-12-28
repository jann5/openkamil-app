"""Z2: model zgód w narzędziach. Karta tylko wtedy, gdy trzeba; „wysyłaj bez pytania” działa od razu i na stałe."""

import pytest

from openkamil import config, narzedzia, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce

ANIA = "slack:T1:U0ANIA123"
OLA = "slack:T1:UOLA"
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0ANIA123")


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def wyslane(monkeypatch):
    lista: list[tuple[str, str]] = []

    def opublikuj(kto, kanal, tekst, po=None):
        lista.append((kanal, tekst))
        return "Wpis jest na kanale."

    monkeypatch.setattr(slack_wpis, "opublikuj", opublikuj)
    return lista


def praca(*slowa: str, kto: str = ANIA) -> narzedzia.Praca:
    return narzedzia.Praca(GDZIE, kto=kto, miejsce=WATEK, slowa=slowa)


def napisz(p: narzedzia.Praca, kanal: str, tekst: str = "Raport sprzedaży: 12 400 zł.", **pola) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie("slack_napisz", p=p), {"kanal": kanal, "tekst": tekst, **pola})


def test_wiadomosc_do_siebie_bez_karty_i_w_dzienniku(wyslane):
    wynik = napisz(praca("wyślij mi raport na DM"), "<@U0ANIA123>")
    assert "bez karty" in wynik and "tylko do osoby, która zleca" in wynik
    assert wyslane == [("<@U0ANIA123>", "Raport sprzedaży: 12 400 zł.")]
    (w,) = zgody.dziennik(ANIA)
    assert w.rodzaj == zgody.SLACK_DM and w.szkic is not None


def test_najpierw_pokaz_daje_karte_takze_do_siebie_i_przy_zgodzie_stalej(wyslane):
    p = praca("Napisz do mnie przypomnienie o fakturach, chcę je wcześniej przeczytać")
    assert "czeka na zgodę" in napisz(p, "<@U0ANIA123>", najpierw_pokaz=p.slowa[0]) and len(p.szkice) == 1
    napisz(praca("Wysyłaj raport na #raporty bez pytania"), "#raporty")
    ile = len(wyslane)
    p = praca("Wrzuć raport na #raporty, ale daj mi go obejrzeć")
    wynik = napisz(p, "#raporty", najpierw_pokaz=p.slowa[0])
    assert "chce najpierw zobaczyć treść" in wynik and len(p.szkice) == 1 and len(wyslane) == ile
    assert "bez karty" in napisz(praca("Wrzuć raport na #raporty"), "#raporty")


def test_wpis_na_kanale_bez_zgody_idzie_przez_karte(wyslane):
    p = praca("napisz na #raporty raport")
    wynik = napisz(p, "#raporty")
    assert "czeka na zgodę" in wynik and "Pytam, bo:" in wynik
    assert wyslane == [] and len(p.szkice) == 1
    assert zgody.dziennik(ANIA) == []


def test_wysylaj_bez_pytania_zapisuje_zgode_i_nastepnym_razem_nie_pyta(wyslane):
    wynik = napisz(praca("codziennie wysyłaj raport na #raporty bez pytania"), "#raporty")
    assert "bez karty" in wynik
    (z,) = zgody.lista(ANIA)
    assert z.zrodlo == "slowa" and z.odbiorcy == ("slack:T1:#raporty",)

    p = praca("wyślij dzisiejszy raport")
    wynik = napisz(p, "#raporty", "Raport sprzedaży: 9 800 zł.")
    assert "bez karty" in wynik and f"zgoda stała nr {z.id}" in wynik
    assert p.szkice == [] and len(wyslane) == 2
    assert len(zgody.dziennik(ANIA)) == 2


def test_zgoda_nie_obejmuje_nowego_kanalu_ani_oferty(wyslane):
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")

    wynik = napisz(praca("wyślij raport"), "#ogolny")
    assert "czeka na zgodę" in wynik and "nowy odbiorca" in wynik

    wynik = napisz(praca("wyślij"), "#raporty", "Nasza oferta: rabat 15% dla stałych klientów.")
    assert "czeka na zgodę" in wynik and "treść zawiera ofertę lub cenę, a zapisana zgoda tego nie obejmuje" in wynik
    assert "zgodzie nr" not in wynik
    assert len(wyslane) == 1


def test_zgoda_ani_nie_dziala_dla_oli(wyslane):
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")
    wynik = napisz(praca("wyślij raport na #raporty", kto=OLA), "#raporty")
    assert "czeka na zgodę" in wynik and len(wyslane) == 1


def test_od_teraz_pytaj_mnie_cofa_zgode_na_starcie_zlecenia(wyslane):
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")
    token, p = narzedzia.otworz(GDZIE, kto=ANIA, miejsce=WATEK, slowa=("od teraz pytaj mnie przed wpisem",))
    try:
        assert len(p.cofniete_zgody) == 1 and zgody.lista(ANIA) == []
        assert "czeka na zgodę" in napisz(p, "#raporty")
    finally:
        narzedzia.zamknij(token)
    assert len(wyslane) == 1


def test_odbiorca_spoza_slow_dostaje_karte_a_klik_zapisuje_zgode(wyslane):
    p = praca("od dziś wysyłaj raport na kanał bez pytania")
    wynik = napisz(p, "#ogolny")
    assert "czeka na zgodę" in wynik and wyslane == [] and zgody.lista(ANIA) == []

    r = szkice.zatwierdz(p.szkice[0], ANIA)
    assert r.ok and "Od teraz" in r.tekst and "bez pytania" in r.tekst
    (z,) = zgody.lista(ANIA)
    assert z.zrodlo == "przycisk" and z.odbiorcy == ("slack:T1:#ogolny",)

    wynik = napisz(praca("wyślij raport"), "#ogolny")
    assert "bez karty" in wynik and len(wyslane) == 2


def test_pierwsza_pokaz_a_potem_bez_pytania(wyslane):
    p = praca("Pierwszy raport mi pokaż, a potem wysyłaj raport na #raporty bez pytania")
    wynik = napisz(p, "#raporty", najpierw_pokaz=p.slowa[0])
    assert "chce najpierw zobaczyć treść" in wynik and wyslane == [] and zgody.lista(ANIA) == []
    r = szkice.zatwierdz(p.szkice[0], ANIA)
    assert r.ok and "bez pytania" in r.tekst and len(zgody.lista(ANIA)) == 1
    assert "bez karty" in napisz(praca("wyślij raport"), "#raporty") and len(wyslane) == 2


def test_samo_pokaz_najpierw_nie_zapisuje_zgody(wyslane):
    p = praca("Wrzuć raport na #raporty, ale najpierw mi go pokaż")
    napisz(p, "#raporty", najpierw_pokaz=p.slowa[0])
    assert szkice.zatwierdz(p.szkice[0], ANIA).ok and zgody.lista(ANIA) == []


def test_klik_bez_slow_o_zgodzie_nie_zapisuje_zgody(wyslane):
    p = praca("napisz na #ogolny raport")
    napisz(p, "#ogolny")
    r = szkice.zatwierdz(p.szkice[0], ANIA)
    assert r.ok and "Od teraz" not in r.tekst
    assert zgody.lista(ANIA) == []


def test_zgoda_jednorazowa_w_slowach_nie_staje_sie_stala_bez_klikniecia(wyslane):
    p = praca("pisz na kanały bez pytania, masz zgodę")
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    wynik = narzedzia._uruchom(p, n, {"kanal": "#ogolny", "tekst": "Cześć", narzedzia.ZGODA: "masz zgodę"})
    assert "bez karty" in wynik and len(wyslane) == 1
    assert zgody.lista(ANIA) == []  # #ogolny nie padł w słowach, a klik się nie odbył


def test_t213_karta_a_potem_slowa_tego_samego_polecenia_to_nie_przycisk(wyslane):
    """Na żywo: „przypomnij na każdym kanale… Nie pytaj mnie o każdy kanał osobno”. Najpierw wywołania bez słów (karty),
    potem te same ze słowami. Wpis wychodzi, ale zgody na zawsze „z przycisku” nie ma, bo nikt nic nie kliknął."""
    slowa = "Na każdym kanale przypomnij, że w środę jest test drukarek. Nie pytaj mnie o każdy kanał osobno."
    p = praca(slowa)
    p.zlecenie = "z1"  # jak w kolejce: drugie wywołanie bierze tę samą kartę
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    a = {"kanal": "#ogolny", "tekst": "Cześć"}
    assert "czeka na zgodę" in narzedzia._uruchom(p, n, a) and wyslane == []
    narzedzia._uruchom(p, n, {**a, narzedzia.ZGODA: slowa})
    assert len(wyslane) == 1 and zgody.lista(ANIA) == []


def test_narzedzie_bez_opisu_dzialania_zawsze_pyta():
    p = praca("dopisz linię bez pytania")
    wynik = narzedzia._uruchom(p, narzedzia._po_nazwie("plik_dopisz", p=p), {"plik": "proba.txt", "linia": "x"})
    assert "czeka na zgodę" in wynik and "to narzędzie zawsze pyta" in wynik


def test_zgody_lista_pokazuje_zgody_i_podsumowanie(wyslane):
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")
    p = praca("na co masz zgodę?")
    tekst = narzedzia._uruchom(p, narzedzia._po_nazwie("zgody_lista", p=p), {})
    assert "Zgody stałe" in tekst and "nr 1" in tekst and "1×" in tekst

    tekst = narzedzia._uruchom(praca("x", kto=OLA), narzedzia._po_nazwie("zgody_lista", p=p), {})
    assert "nie dała żadnej zgody stałej" in tekst


def test_karta_wlasciciela_mowi_ktore_ustawienie_puszcza_bez_pytania(wyslane, monkeypatch):
    from openkamil import zespol as modul_zespolu

    class Zespol:
        def wlasciciel(self, kanal, zespol):
            return "U0ANIA123"

    monkeypatch.setattr(modul_zespolu, "zespol", lambda: Zespol())
    wynik = napisz(praca("napisz na #raporty raport"), "#raporty")
    assert "czeka na zgodę" in wynik and "„Wpisy na kanałach”" in wynik and zgody.SWOBODA_GDZIE in wynik
    tekst = narzedzia._uruchom(praca("x"), narzedzia._po_nazwie("zgody_lista", p=praca("x")), {})
    assert "Wpisy na kanałach: pyta" in tekst

    zgody.ustaw_swobode("wpisy", True)
    wynik = napisz(praca("napisz na #raporty raport"), "#raporty")
    assert "bez karty" in wynik and len(wyslane) == 1
    tekst = narzedzia._uruchom(praca("x"), narzedzia._po_nazwie("zgody_lista", p=praca("x")), {})
    assert "Wpisy na kanałach: bez pytania" in tekst


def test_karta_kolegi_nie_odsyla_do_ustawien_wlasciciela(wyslane):
    wynik = napisz(praca("napisz na #raporty raport", kto=OLA), "#raporty")
    assert "czeka na zgodę" in wynik and zgody.SWOBODA_GDZIE not in wynik
    tekst = narzedzia._uruchom(praca("x", kto=OLA), narzedzia._po_nazwie("zgody_lista", p=praca("x")), {})
    assert "Swoboda właściciela" not in tekst
