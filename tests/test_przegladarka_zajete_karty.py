"""Kilka zleceń w jednej przeglądarce: karta „Zatwierdź” trzyma swoją stronę, a każde zlecenie zostaje przy własnej."""

from dataclasses import replace

import pytest

from openkamil import narzedzia, szkice
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import zajete_karty
from openkamil.rozmowa.model import Miejsce
from tests.test_przegladarka import ANIA, GDZIE, WATEK, Atrapa, nr, wywolaj
from tests.test_przegladarka import baza as baza  # noqa: PLC0414 - fixture (czyste ustawienia i baza)

STOL = "https://stol.example/lista"
SKLEP = "https://sklep.example/koszyk"
JAN = "slack:T1:UJAN"
ZWYKLY = "10,20"  # zwykłe kliknięcie Atrapa zapisuje miejscem na stronie, a to po zgodzie nazwą przycisku
PRZYCISKI = {STOL: ["Usuń", "Popraw"], SKLEP: ["Wyczyść koszyk", "Szukaj"]}


class KilkaKart(Atrapa):
    """Okno z kartami: każda to osobna Atrapa, a otwarcie adresu zmienia tylko tę, na której się otwiera."""

    def __init__(self):
        super().__init__([])
        self.strony = {"K1": Atrapa([], "about:blank")}

    def karty(self):
        return [{"id": k, "tytul": s.tytul, "adres": s.adres} for k, s in self.strony.items()]

    def nowa_karta(self, adres):
        self.aktywna = f"K{len(self.strony) + 1}"
        self.strony[self.aktywna] = Atrapa([], adres)
        return self.aktywna

    def zamknij_karte(self, karta):
        del self.strony[karta]

    def nawiguj(self, karta, adres):
        self.strony[karta] = Atrapa([{"rola": "button", "nazwa": n} for n in PRZYCISKI.get(adres, ["Dalej"])], adres)

    def js(self, karta, op, **a):
        return self.strony[karta].js(karta, op, **a)

    def mysz(self, karta, x, y):
        self.strony[karta].mysz(karta, x, y)
        self.klikniete.append((karta, self.strony[karta].klikniete[-1]))

    def klawisz(self, karta, nazwa):
        self.klawisze.append((karta, nazwa))


@pytest.fixture
def okno(monkeypatch):
    o = KilkaKart()
    monkeypatch.setattr(npz, "_okno", o)
    npz._zatwierdzone.clear()
    return o


def zlecenie(kto=ANIA, kanal="C1", watek="1700000000.0001"):
    return narzedzia.Praca(GDZIE, kto=kto, miejsce=replace(WATEK, rozmowa=kanal, watek=watek))


def dobrze(p, nazwa, **a):
    tekst, blad = wywolaj(p, nazwa, **a)
    assert not blad, tekst
    return tekst


def z_karta(p, adres=STOL, co="usunę sernik", przycisk="Usuń"):
    """Zlecenie, które doszło do karty „Zatwierdź” na tej stronie; zwraca numer szkicu."""
    odczyt = dobrze(p, "przegladarka_otworz", adres=adres)
    dobrze(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, przycisk), co=co)
    return p.szkice[-1]


@pytest.mark.parametrize("kto", [{"kto": JAN, "kanal": "C2"}, {"watek": "1700000000.0002"}, {}])
def test_strona_otwarta_w_innym_zleceniu_nie_zabiera_karty_ktora_czeka(okno, kto):
    """Inna osoba, inny wątek tej samej osoby i dalszy ciąg tego samego zlecenia."""
    ania = zlecenie()
    karta = z_karta(ania)
    odczyt = dobrze(inne := zlecenie(**kto), "przegladarka_otworz", adres=SKLEP)
    assert "w nowej karcie" in odczyt and [s.adres for s in okno.strony.values()] == [STOL, SKLEP]
    dobrze(inne, "przegladarka_kliknij", nr=nr(odczyt, "Szukaj"))
    r = szkice.zatwierdz(karta, ANIA)
    assert r.ok and okno.klikniete == [("K2", ZWYKLY), ("K1", "Usuń")], r.tekst


def test_dwie_karty_z_dwoch_rozmow_wykonuja_sie_kazda_na_swojej_stronie(okno):
    pierwsza = z_karta(zlecenie())
    druga = z_karta(zlecenie(JAN, "C2"), SKLEP, "wyczyszczę koszyk", "Wyczyść koszyk")
    assert szkice.zatwierdz(pierwsza, ANIA).ok and szkice.zatwierdz(druga, JAN).ok
    assert okno.klikniete == [("K1", "Usuń"), ("K2", "Wyczyść koszyk")]


def test_zlecenie_wraca_do_swojej_karty_choc_aktywna_jest_cudza(okno):
    ania, jan = zlecenie(), zlecenie(JAN, "C2")
    dobrze(ania, "przegladarka_otworz", adres=STOL)
    dobrze(jan, "przegladarka_otworz", adres=SKLEP)
    assert okno.aktywna == "K2"
    assert STOL in dobrze(ania, "przegladarka_odczyt")
    dobrze(jan, "przegladarka_klawisz", klawisz="Tab")
    assert okno.klawisze == [("K2", "Tab")]
    # Następna wiadomość w tej samej rozmowie to nowe zlecenie, bez odczytu w pamięci.
    assert STOL in dobrze(zlecenie(), "przegladarka_odczyt")
    assert STOL in dobrze(zlecenie(watek="1700000000.0009"), "przegladarka_odczyt")


def test_cudzej_karty_z_czekajaca_zgoda_nie_da_sie_zmienic_ale_mozna_ja_czytac(okno):
    karta = z_karta(zlecenie())
    jan = zlecenie(JAN, "C2")
    odczyt = dobrze(jan, "przegladarka_odczyt")  # nic swojego jeszcze nie ma, więc widzi to, co otwarte
    for nazwa, a in {
        "przegladarka_kliknij": {"nr": nr(odczyt, "Popraw")},
        "przegladarka_zatwierdz_klik": {"nr": nr(odczyt, "Usuń"), "co": "usunę sernik"},
        "przegladarka_klawisz": {"klawisz": "Enter"},
        "przegladarka_historia": {"co": "odswiez"},
        "przegladarka_zamknij_karte": {},
    }.items():
        tekst, blad = wywolaj(jan, nazwa, **a)
        assert blad and ("potwierdza" in tekst or "czeka krok" in tekst), (nazwa, tekst)
    assert f"przegladarka_otworz z adresem {STOL}" in wywolaj(jan, "przegladarka_klawisz", klawisz="Tab")[0]
    dobrze(jan, "przegladarka_otworz", adres=STOL)
    dobrze(jan, "przegladarka_kliknij", nr=nr(dobrze(jan, "przegladarka_odczyt"), "Popraw"))
    assert szkice.zatwierdz(karta, ANIA).ok and okno.klikniete == [("K2", ZWYKLY), ("K1", "Usuń")]


def test_ta_sama_rozmowa_moze_poprawic_strone_pod_swoja_karta(okno):
    ania = zlecenie()
    z_karta(ania)
    dobrze(ania, "przegladarka_kliknij", nr=nr(dobrze(ania, "przegladarka_odczyt"), "Popraw"))
    assert okno.klikniete == [("K1", ZWYKLY)]


def test_po_decyzji_karta_jest_znowu_wolna(okno):
    ania = zlecenie()
    szkice.odrzuc(z_karta(ania), ANIA)
    dobrze(ania, "przegladarka_otworz", adres=SKLEP)
    assert list(okno.strony) == ["K1"]


def test_chwile_po_zgodzie_strona_dalej_nalezy_do_tamtej_rozmowy(okno, monkeypatch):
    """Strona może jeszcze dopytać „na pewno?”, a odpowiada na to zlecenie, które ma zgodę."""
    assert szkice.zatwierdz(z_karta(zlecenie()), ANIA).ok
    jan = zlecenie(JAN, "C2")
    odczyt = dobrze(jan, "przegladarka_odczyt")
    assert wywolaj(jan, "przegladarka_kliknij", nr=nr(odczyt, "Popraw"))[1]
    teraz = npz.time.monotonic()
    monkeypatch.setattr(npz.time, "monotonic", lambda: teraz + npz.OKIENKO_PO_S + 1)
    dobrze(jan, "przegladarka_kliknij", nr=nr(odczyt, "Popraw"))


def test_kart_nie_przybywa_bez_konca(okno, monkeypatch):
    """Porzuconą kartę zajmuje następna strona; ta, która czeka na zgodę, dalej zostaje."""
    z_karta(zlecenie())
    dobrze(zlecenie(JAN, "C2"), "przegladarka_otworz", adres=SKLEP)
    dobrze(zlecenie(JAN, "C3"), "przegladarka_otworz", adres=SKLEP)
    assert list(okno.strony) == ["K1", "K2", "K3"]
    teraz = zajete_karty.time.monotonic()
    monkeypatch.setattr(zajete_karty.time, "monotonic", lambda: teraz + zajete_karty.PRACUJE_S + 1)
    dobrze(zlecenie(JAN, "C4"), "przegladarka_otworz", adres="https://trzecia.example/")
    assert [s.adres for s in okno.strony.values()] == [STOL, SKLEP, "https://trzecia.example/"]


def test_stara_karta_bez_rozmowy_i_okienko_przegladarki():
    """Karta sprzed tej zmiany nie wie, skąd jest, więc nikt jej strony nie rusza. Okienko zna sam host."""
    k = {"id": "K1", "adres": "https://stol.example:8443/lista?a=1"}
    cel = {"karta": "K1", "przegladarka": "glowna"}
    assert zajete_karty._o_tej_karcie({**cel, "adres": k["adres"]}, "glowna", k)
    assert not zajete_karty._o_tej_karcie({**cel, "adres": STOL}, "glowna", k)
    assert zajete_karty._o_tej_karcie({**cel, "adres": "stol.example:8443", "okienko": "o1"}, "glowna", k)
    assert not zajete_karty._o_tej_karcie({**cel, "adres": "sklep.example", "okienko": "o1"}, "glowna", k)
    assert zajete_karty.rozmowa(zlecenie()) != zajete_karty.rozmowa(zlecenie(kanal="C2"))
    bez_miejsca = narzedzia.Praca(GDZIE, kto=ANIA)
    assert zajete_karty.rozmowa(bez_miejsca) and isinstance(WATEK, Miejsce)
