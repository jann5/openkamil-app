"""Panele: układanie i zmiana, okres i filtry bez modelu, świeżość danych, prywatność, cofanie, okno. Dane fikcyjne."""

import base64
import itertools
import sqlite3
import threading
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from openkamil import listy, panele, panele_licz, panele_raport, rutyny
from openkamil.app import utworz_api
from openkamil.bazy.polaczenia import Dane, bazy
from openkamil.db import sesja
from openkamil.db.modele import Panel, Rutyna, WersjaPanelu
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_listy import DM, JAN, JAN_DM, KANAL, OLA, OLA_DM, baza, praca, uzyj  # noqa: F401

DZIS = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
KOLUMNY = [
    {"nazwa": "Klient"},
    {"nazwa": "Opiekun"},
    {"nazwa": "Kwota", "typ": "kwota"},
    {"nazwa": "Data", "typ": "data"},
]
WIERSZE = [
    {"Klient": "Łąkowa Zofia", "Opiekun": "Anna", "Kwota": 1200, "Data": "2026-12-02"},
    {"Klient": "Nowak", "Opiekun": "D'Arc", "Kwota": 300.5, "Data": "2026-12-09"},
    {"Klient": "Żuk", "Opiekun": "Anna", "Kwota": 1000, "Data": "2026-11-05"},
    {"Klient": "Kos", "Opiekun": "Anna", "Kwota": 7000, "Data": "2026-11-25"},
]
FILTR = {"nazwa": "Opiekun", "jako": "opiekun", "zapytanie": 'SELECT DISTINCT "Opiekun" FROM "Sprzedaż" ORDER BY 1'}
W_OKRESIE = '"Data" >= :{0}od AND "Data" < :{0}do AND (:opiekun IS NULL OR "Opiekun" = :opiekun)'


def _suma(okres=""):
    return f'(SELECT coalesce(round(sum("Kwota"), 2), 0) FROM "Sprzedaż" WHERE {W_OKRESIE.format(okres)})'  # noqa: S608


LICZBA = {
    "nazwa": "Sprzedaż w tym miesiącu",
    "rodzaj": "liczba",
    "zapytanie": f"SELECT {_suma()} AS teraz, {_suma('poprz_')} AS przedtem",
    "jednostka": "zł",
    "porownanie": "w listopadzie do tego dnia",
}
TABELA = {
    "nazwa": "Najwięksi",
    "rodzaj": "tabela",
    "zapytanie": 'SELECT "Klient", "Kwota", "Data" FROM "Sprzedaż" ORDER BY "Kwota" DESC',
    "suma": ["Kwota"],
}
WYKRES = {
    "nazwa": "Dzień po dniu",
    "rodzaj": "wykres",
    "zapytanie": 'SELECT "Data", sum("Kwota") AS "Sprzedaż" FROM "Sprzedaż" WHERE '  # noqa: S608
    + W_OKRESIE.format("")
    + " GROUP BY 1 ORDER BY 1",
}


@pytest.fixture(autouse=True)
def zegar(monkeypatch):
    stan = {"teraz": DZIS}
    monkeypatch.setattr(panele, "_teraz", lambda: stan["teraz"])
    return stan


def sprzedaz(p=None, **k):
    return uzyj(p or praca(OLA), "lista_zaloz", **{"nazwa": "Sprzedaż", "kolumny": KOLUMNY, "wiersze": WIERSZE} | k)


def zapisz(p=None, **k):
    return uzyj(p or praca(OLA), "panel_zapisz", **{"panel": "Sprzedaż", "kafelki": [LICZBA]} | k)


def pokaz(g=OLA, nazwa="Sprzedaż", **k):
    return panele.obraz(panele.znajdz(g, nazwa), panele.Wybor(k.pop("dzien", None), k.pop("filtry", {})), **k)


def kafelek(o, nazwa=LICZBA["nazwa"]):
    return next(k for k in o.kafelki if k.tresc["nazwa"] == nazwa)


# --- układanie --------------------------------------------------------------------------------------------------------


def test_nowy_panel_od_razu_liczy_i_mowi_co_pokazuje():
    sprzedaz()
    t = zapisz(kafelki=[LICZBA, TABELA, WYKRES], filtry=[FILTR], opis="Co dzień o świcie")
    assert "widzi go cały zespół" in t and "1500.5 zł (w listopadzie do tego dnia: 1000 zł)" in t
    assert "wierszy: 4, razem Kwota: 9500.5" in t and "2026-12-02 | 1200" in t and "panel_cofnij" in t
    o = pokaz()
    assert kafelek(o).dane == {"wartosc": 1500.5, "porownanie": 1000}
    tabela = kafelek(o, "Najwięksi").dane
    assert [k["typ"] for k in tabela["kolumny"]] == ["tekst", "kwota", "data"] and tabela["wiersze"][0][0] == "Kos"
    assert kafelek(o, "Dzień po dniu").dane["serie"] == [{"nazwa": "Sprzedaż", "y": [1200, 300.5]}]
    assert (o.okres.od.isoformat(), o.okres.do.isoformat(), o.okres.trwa) == ("2026-12-01", "2027-01-01", True)


def test_okres_i_filtr_zmieniaja_liczby_bez_modelu():
    sprzedaz()
    zapisz(filtry=[FILTR])
    o = pokaz(dzien=datetime(2026, 11, 20).date())
    assert kafelek(o).dane == {"wartosc": 8000, "porownanie": 0} and not o.okres.trwa
    assert o.filtry == [{"nazwa": "Opiekun", "jako": "opiekun", "opcje": ["Anna", "D'Arc"], "wybrane": None}]
    o = pokaz(filtry={"opiekun": "D'Arc"})
    assert kafelek(o).dane == {"wartosc": 300.5, "porownanie": 0} and o.filtry[0]["wybrane"] == "D'Arc"
    with pytest.raises(BladPamieci, match="nie ma „x' OR 1=1 --”"):
        pokaz(filtry={"opiekun": "x' OR 1=1 --"})
    assert kafelek(pokaz()).dane["wartosc"] == 1500.5  # wybór na ekranie nie zmienia zwykłego widoku


def test_nowy_wpis_na_liscie_widac_od_razu():
    sprzedaz()
    zapisz(filtry=[FILTR])
    uzyj(praca(OLA), "lista_zapisz", lista="Sprzedaż", wiersze=[{"Klient": "Nowy", "Kwota": 1, "Data": "2026-12-10"}])
    assert kafelek(pokaz()).dane["wartosc"] == 1501.5


def test_zmiana_dotyka_tylko_podanych_pol():
    sprzedaz()
    zapisz(kafelki=[LICZBA, TABELA], filtry=[FILTR])
    t = zapisz(kafelki=[{"nazwa": "najwięksi", "nowa_nazwa": "Klienci"}], kolejnosc=["Klienci"], nowa_nazwa="Sklep")
    assert "Klienci" in t
    o = pokaz(nazwa="sklep")
    assert [k.tresc["nazwa"] for k in o.kafelki] == ["Klienci", LICZBA["nazwa"]]
    assert kafelek(o, "Klienci").tresc["suma"] == ["Kwota"] and o.widok.tresc["filtry"][0]["jako"] == "opiekun"
    zapisz(panel="Sklep", kafelki=[], usun_kafelki=["Klienci"])
    assert len(pokaz(nazwa="Sklep").kafelki) == 1


def test_wynik_mowi_o_tym_co_juz_jest():
    sprzedaz()
    assert "ma już panel" not in zapisz(filtry=[FILTR])
    t = zapisz(kafelki=[TABELA])
    assert "zostały: „" + LICZBA["nazwa"] in t and "usun_kafelki" in t
    assert "zostały" not in zapisz(kafelki=[TABELA | {"suma": []}])  # sama zmiana, nic się nie powtarza
    t = zapisz(praca(OLA, replace(KANAL, watek="7.7")), panel="Obrót", filtry=[FILTR])
    assert "ma już panel „Sprzedaż” z tych samych danych: „" + LICZBA["nazwa"] in t and "usun_panel" in t


def test_za_duzo_na_jedno_pytanie_wraca_do_porownania_z_prosba():
    sprzedaz()
    assert "Porównaj każdy z prośbą" not in zapisz(kafelki=[LICZBA, TABELA], filtry=[FILTR])
    t = zapisz(panel="Pulpit", kafelki=[LICZBA, TABELA, WYKRES], filtry=[FILTR])
    assert "Nowe kafelki (3): „" + LICZBA["nazwa"] in t and "usun_kafelki" in t
    assert len(pokaz(nazwa="Pulpit").kafelki) == 3  # to nie limit: gdy ktoś chciał trzech, ma trzy
    assert "Porównaj każdy" not in zapisz(panel="Pulpit", kafelki=[LICZBA, TABELA, WYKRES])  # same zmiany


def test_bledy_wszystkich_kafelkow_naraz_i_nic_nie_zapisane():
    sprzedaz()
    zle = [
        {"nazwa": "Zła kolumna", "rodzaj": "liczba", "zapytanie": 'SELECT sum("Cena") FROM "Sprzedaż"'},
        {"nazwa": "Kilka wierszy", "rodzaj": "liczba", "zapytanie": 'SELECT "Kwota" FROM "Sprzedaż"'},
        {"nazwa": "Zmiana", "rodzaj": "tabela", "zapytanie": 'DELETE FROM "Sprzedaż"'},
        {"nazwa": "Nieznane", "rodzaj": "tabela", "zapytanie": "SELECT :kiedy AS x"},
    ]
    with pytest.raises(BladPamieci) as e:
        zapisz(kafelki=[LICZBA, *zle], filtry=[FILTR])
    t = str(e.value)
    assert t.startswith("nic nie zapisałem") and all(f"„{k['nazwa']}”" in t for k in zle), t
    assert "count(*)" in t and ":kiedy" in t and LICZBA["nazwa"] not in t
    assert panele.moje(OLA) == [] and listy.znajdz(OLA, None, "Sprzedaż").wierszy == 4


@pytest.mark.parametrize(
    ("zmiana", "czesc"),
    [
        ({"kafelki": [{"nazwa": "A1", "rodzaj": "kółko"}]}, "rodzaj to jeden z"),
        ({"kafelki": [{"nazwa": "A1", "rodzaj": "widok", "zapytanie": "SELECT 1"}]}, "podaj html"),
        ({"okres": "dekada"}, "okres to jeden z"),
        ({"odswiezanie": "kiedyś"}, "co 30 minut"),
        ({"filtry": [FILTR | {"jako": "od"}]}, "krótkie słowo"),
        ({"kafelki": []}, "nie widać tu panelu"),
        ({"kafelki": [LICZBA], "nie_odczytano": [{"kafelek": "Inny", "powod": "x"}]}, "nie_odczytano"),
    ],
)
def test_blad_mowi_co_poprawic(zmiana, czesc):
    sprzedaz()
    with pytest.raises(BladPamieci, match=czesc):
        zapisz(**{"filtry": [FILTR]} | zmiana)


def test_panel_przezywa_zmiane_nazwy_listy():
    sprzedaz()
    zapisz(filtry=[FILTR])
    uzyj(praca(OLA), "lista_zmien", lista="Sprzedaż", nazwa="Zamówienia")
    assert kafelek(pokaz()).dane["wartosc"] == 1500.5
    sprzedaz(wiersze=[])  # nowa lista o starej nazwie to nie ta sama lista
    assert kafelek(pokaz()).dane["wartosc"] == 1500.5
    zapisz(kafelki=[{"nazwa": LICZBA["nazwa"], "jednostka": "PLN"}])
    assert kafelek(pokaz()).dane["wartosc"] == 1500.5


def test_usunieta_lista_zostawia_ostatnie_dane_i_znak():
    sprzedaz()
    zapisz(filtry=[FILTR])
    uzyj(praca(OLA), "lista_zmien", lista="Sprzedaż", usun_liste=True)
    k = kafelek(pokaz())
    assert k.dane["wartosc"] == 1500.5 and k.blad["rodzaj"] == "lista" and k.blad["co"] == "Sprzedaż"
    assert "NIEŚWIEŻE: nie widać już listy „Sprzedaż”" in uzyj(praca(OLA), "panel_czytaj", panel="Sprzedaż")


# --- kto widzi --------------------------------------------------------------------------------------------------------


def test_prywatny_panel_widzi_tylko_jego_osoba():
    sprzedaz(praca(OLA_DM, DM), zakres="osoba")
    zapisz(praca(OLA_DM, DM), filtry=[FILTR])
    assert [w.nazwa for w in panele.moje(OLA_DM)] == ["Sprzedaż"]
    assert panele.moje(OLA) == panele.moje(JAN_DM) == panele.moje(Gdzie(WLASCICIEL)) == []
    assert panele.moje(Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True, zewnetrzna=True)) == []


def test_panel_zespolu_nie_pokaze_prywatnej_listy():
    sprzedaz(praca(OLA_DM, DM), zakres="osoba")
    p = praca(OLA_DM, DM, "zrób panel Sprzedaż dla całego zespołu")
    with pytest.raises(BladPamieci, match="Panel zespołu widzi tylko listy zespołu"):
        zapisz(p, zakres="zespol", filtry=[FILTR])
    with pytest.raises(BladPamieci, match="to rozmowa prywatna"):
        zapisz(praca(OLA_DM, DM, "pokazuj mi sprzedaż"), zakres="zespol", filtry=[FILTR])


def test_z_rozmowy_prywatnej_panel_zespolu_zmienia_sie_tylko_na_slowa_osoby():
    sprzedaz()
    zapisz(filtry=[FILTR])
    p = praca(JAN_DM, DM, "zmień jednostkę")
    with pytest.raises(BladPamieci, match="widzi cały zespół"):
        zapisz(p, kafelki=[{"nazwa": LICZBA["nazwa"], "jednostka": "PLN"}])
    with pytest.raises(BladPamieci, match="widzi cały zespół"):
        uzyj(p, "panel_cofnij", panel="Sprzedaż")
    with pytest.raises(BladPamieci, match="widzi cały zespół"):
        zapisz(p, kafelki=[], usun_panel=True)
    zapisz(praca(JAN_DM, DM, "na panelu sprzedaż zmień jednostkę"), kafelki=[{"nazwa": LICZBA["nazwa"], "opis": "x"}])
    zapisz(p, zakres="osoba", filtry=[FILTR])  # własny obok wspólnego
    assert panele.znajdz(JAN_DM, "Sprzedaż").zakres == "osoba" and len(panele.moje(JAN_DM)) == 2


def test_usun_moje_dane_zabiera_prywatne_panele():
    sprzedaz(praca(OLA_DM, DM), zakres="osoba")
    zapisz(praca(OLA_DM, DM), filtry=[FILTR])
    zapisz(praca(OLA_DM, DM), kafelki=[], opis="nowy opis")
    with sesja() as s:
        assert panele.usun_osoby(s, [OLA.osoba]) == 1
    with sesja() as s:
        assert s.scalar(select(func.count()).select_from(WersjaPanelu)) == 0


# --- cofanie ----------------------------------------------------------------------------------------------------------


def test_cofniecie_zmiany_i_usuniecia(zegar):
    sprzedaz()
    zapisz(filtry=[FILTR])
    zapisz(kafelki=[TABELA], usun_kafelki=[LICZBA["nazwa"]])
    zapisz(kafelki=[], usun_panel=True)
    assert panele.moje(OLA) == []
    assert "wrócił" in uzyj(praca(OLA), "panel_cofnij", panel="Sprzedaż")
    assert [k.tresc["nazwa"] for k in pokaz().kafelki] == ["Najwięksi"]
    uzyj(praca(OLA), "panel_cofnij", panel="sprzedaż")
    assert kafelek(pokaz()).dane["wartosc"] == 1500.5
    with pytest.raises(BladPamieci, match="nie ma już zmian"):
        uzyj(praca(OLA), "panel_cofnij", panel="Sprzedaż")
    zapisz(kafelki=[], usun_panel=True)
    zegar["teraz"] += timedelta(days=listy.DNI_COFANIA + 1)
    assert panele.porzadki() == 1


# --- bazy -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def sklep(tmp_path):
    plik = tmp_path / "sklep.db"
    with closing(sqlite3.connect(plik)) as c:
        c.execute("CREATE TABLE zamowienia (data TEXT, kwota REAL)")
        c.executemany("INSERT INTO zamowienia VALUES (?, ?)", [("2026-12-01", 10.5), ("2026-11-30", 99)])
        c.commit()
    bazy().dodaj("Sklep", "sqlite", Dane(plik=str(plik)), zespol=True)
    return plik


ZAMOWIENIA = {
    "nazwa": "Zamówienia",
    "rodzaj": "liczba",
    "baza": "Sklep",
    "zapytanie": "SELECT sum(kwota) FROM zamowienia WHERE data >= :od AND data < :do",
}


def _dopisz(plik, kwota):
    with closing(sqlite3.connect(plik)) as c:
        c.execute("INSERT INTO zamowienia VALUES ('2026-12-10', ?)", (kwota,))
        c.commit()


def test_baza_czytana_o_porze_a_nie_przy_kazdym_otwarciu(sklep, zegar):
    t = zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    assert "codziennie o 7:00" in t and "10.5" in t
    _dopisz(sklep, 5)
    zegar["teraz"] += timedelta(minutes=5)
    o = pokaz()
    assert kafelek(o, "Zamówienia").dane["wartosc"] == 10.5 and o.odczytano == DZIS
    o = pokaz(odswiez=True)
    assert kafelek(o, "Zamówienia").dane["wartosc"] == 15.5 and o.odczytano == zegar["teraz"]
    assert o.nastepna > zegar["teraz"] + timedelta(hours=10)


def test_gdy_baza_nie_odpowie_zostaja_dane_z_godzina(sklep, zegar):
    zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    schowana = sklep.rename(sklep.with_suffix(".x"))
    zegar["teraz"] += timedelta(hours=1)
    o = pokaz(odswiez=True)
    k = kafelek(o, "Zamówienia")
    assert k.dane["wartosc"] == 10.5 and k.kiedy == DZIS and k.blad["rodzaj"] == "baza" and k.blad["co"] == "Sklep"
    assert o.nastepna == zegar["teraz"] + panele.NAPRAWA
    # Innego miesiąca nie ma skąd wziąć: pusto i znak, a nie liczba z grudnia.
    k = kafelek(pokaz(dzien=datetime(2026, 11, 1).date()), "Zamówienia")
    assert k.dane is None and k.blad["rodzaj"] == "baza"
    schowana.rename(sklep)
    k = kafelek(pokaz(odswiez=True), "Zamówienia")
    assert k.blad is None and k.kiedy == zegar["teraz"]


def test_zegar_odswieza_w_tle(sklep, zegar):
    zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    _dopisz(sklep, 1)
    assert panele.krok(zegar["teraz"]) == 0
    zegar["teraz"] += timedelta(days=1)

    assert panele.krok(zegar["teraz"]) == 1
    for t in [t for t in threading.enumerate() if t.name == "panele"]:
        t.join(20)
    assert panele.krok(zegar["teraz"]) == 0
    w = panele.znajdz(OLA, "Sprzedaż")
    assert w.wyniki["Zamówienia"]["dane"]["wartosc"] == 11.5


def test_nowy_okres_czyta_baze_od_nowa(sklep, zegar):
    zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    zegar["teraz"] = datetime(2027, 1, 1, 5, tzinfo=UTC)
    assert kafelek(pokaz(), "Zamówienia").dane["wartosc"] is None  # w styczniu nic, a nie grudniowe 10,50


def test_zapytanie_do_bazy_tylko_czyta(sklep):
    with pytest.raises(BladPamieci):
        zapisz(kafelki=[ZAMOWIENIA | {"zapytanie": "DELETE FROM zamowienia"}])
    with closing(sqlite3.connect(sklep)) as c:
        assert c.execute("SELECT count(*) FROM zamowienia").fetchone() == (2,)


def test_cudzej_bazy_nie_ma(sklep):
    bazy().zmien(bazy().dla("")[0].id, zespol=False)
    with pytest.raises(BladPamieci, match="Nie ma bazy"):
        zapisz(praca(JAN_DM, DM), kafelki=[ZAMOWIENIA])


# --- dane przynosi stałe zadanie --------------------------------------------------------------------------------------


@pytest.fixture
def zadanie():
    return rutyny.zaloz(
        wlasciciel="UOLA",
        gdzie=rutyny.Gdzie("slack", "T1", "C1", False),
        tresc="wpisz sprzedaż",
        pora=Pora(CODZIENNIE, 7),
        nazwa="Sprzedaż ze strony",
        strefa="Europe/Warsaw",
    )


def _uruchomione(id_, kiedy, wynik, **k):
    with sesja() as s:
        s.execute(update(Rutyna).where(Rutyna.id == id_).values(ostatnio=kiedy, wynik=wynik, **k))


def test_kafelek_mowi_kiedy_stale_zadanie_przynioslo_dane(zadanie, zegar):
    sprzedaz()
    zapisz(kafelki=[LICZBA | {"rutyna": zadanie}], filtry=[FILTR])
    jutro = datetime.now(UTC) + timedelta(days=1)
    zegar["teraz"] = jutro + timedelta(hours=1)
    _uruchomione(zadanie, jutro, "ok")
    k = kafelek(pokaz())
    assert k.blad is None and abs(k.kiedy - jutro) < timedelta(seconds=1)
    _uruchomione(zadanie, jutro + timedelta(minutes=5), "blad")
    k = kafelek(pokaz())
    assert k.blad["rodzaj"] == "zadanie" and k.blad["co"] == "Sprzedaż ze strony" and k.kiedy < jutro
    _uruchomione(zadanie, jutro, "ok", aktywna=False)
    assert kafelek(pokaz()).blad["rodzaj"] == "zadanie_stoi"


def test_stale_zadanie_zglasza_ze_nie_mialo_skad_wziac_danych(zegar):
    sprzedaz()
    zapisz(filtry=[FILTR])
    zegar["teraz"] = datetime.now(UTC) + timedelta(hours=1)
    powod = "Strona z zamówieniami dziś nie odpowiedziała."
    zapisz(kafelki=[], nie_odczytano=[{"kafelek": LICZBA["nazwa"], "powod": powod}])
    for _ in range(2):  # samo otwarcie panelu nie zdejmuje znaku
        assert kafelek(pokaz()).blad["tekst"] == powod
    zapisz(kafelki=[], nie_odczytano=[{"kafelek": LICZBA["nazwa"], "powod": ""}])
    assert kafelek(pokaz()).blad is None
    with pytest.raises(BladPamieci, match="nie ma już zmian"):  # zgłoszenie to nie zmiana panelu
        uzyj(praca(OLA), "panel_cofnij", panel="Sprzedaż")
    zapisz(kafelki=[], nie_odczytano=[{"kafelek": LICZBA["nazwa"], "powod": powod}])
    zegar["teraz"] -= timedelta(hours=3)  # zgłoszenie starsze niż zmiana na liście
    zapisz(kafelki=[], nie_odczytano=[{"kafelek": LICZBA["nazwa"], "powod": powod}])
    assert kafelek(pokaz()).blad is None


def test_cudzego_zadania_nie_mozna_podpiac(zadanie):
    sprzedaz()
    with pytest.raises(BladPamieci, match="nie widać tu stałego zadania"):
        zapisz(praca(JAN), kafelki=[LICZBA | {"rutyna": zadanie}], filtry=[FILTR])


# --- odczyt przez Kamila ----------------------------------------------------------------------------------------------


def test_kamil_czyta_spis_okres_i_uklad():
    assert "żadnego panelu" in uzyj(praca(OLA), "panel_czytaj")
    sprzedaz()
    zapisz(filtry=[FILTR])
    assert LICZBA["nazwa"] in uzyj(praca(OLA), "panel_czytaj")
    t = uzyj(praca(OLA), "panel_czytaj", panel="Sprzedaż", dzien="2026-11-01", filtry={"opiekun": "Anna"}, uklad=True)
    assert "8000 zł" in t and "Filtr Opiekun: Anna" in t and ":poprz_od" in t and '"listy"' not in t


# --- raport -----------------------------------------------------------------------------------------------------------


def _strony(plik):
    d = pypdfium2.PdfDocument(plik)
    try:
        return [x.get_textpage().get_text_bounded().replace("\xa0", " ") for x in d]
    finally:
        d.close()


def test_raport_pokazuje_to_co_ekran(tmp_path):
    sprzedaz(wiersze=[{**WIERSZE[0], "Klient": f"Klient {i:03} 🎉", "Kwota": 100 + i} for i in range(80)])
    zapisz(kafelki=[LICZBA, WYKRES, TABELA | {"jednostka": "zł"}], filtry=[FILTR])
    cel = tmp_path / "raport.pdf"
    panele_raport.zapisz(cel, pokaz(filtry={"opiekun": "Anna"}))
    strony = _strony(cel)
    calosc = "\n".join(strony)
    assert len(strony) > 1 and all("Klient" in s and "Kwota" in s for s in strony)  # nagłówek tabeli na każdej stronie
    assert "Grudzień 2026, Opiekun: Anna, odczytano 10 gru 2026 o 10:00" in calosc
    assert "11 160,00 zł" in calosc and all(f"Klient {i:03}" in calosc for i in range(80)) and "🎉" not in calosc
    panele_raport.zapisz(cel, pokaz(), en=True)
    assert "December 2026" in _strony(cel)[0] and "Total" in "".join(_strony(cel))


@pytest.mark.parametrize(
    ("x", "podpisy"),
    [
        (["2026-07-01", "2026-08-01"], ["lip", "sie"]),
        (["2026-12-01", "2027-01-01"], ["gru 2026", "sty 2027"]),
        (["2026-12-01", "2026-12-02"], ["1 gru", "2 gru"]),
        (["2026-12-01"], ["1 gru"]),
        (["Anna", "2026-12"], ["Anna", "gru 2026"]),
    ],
)
def test_podpisy_wykresu_miesiac_po_miesiacu(x, podpisy):
    assert panele_raport._podpisy(x, False) == podpisy


@pytest.mark.parametrize(
    ("nazwa", "typ"), [("Wartość", "kwota"), ("Cena zł", "kwota"), ("Total amount", "kwota"), ("Godziny", "liczba")]
)
def test_kolumna_z_pieniedzmi_ma_grosze(nazwa, typ):
    w = panele_licz.Surowe([nazwa], [[1445.5]])
    assert panele_licz.dane({"rodzaj": "tabela"}, w)["kolumny"] == [{"nazwa": nazwa, "typ": typ}]


def _wypozyczenia(zapytanie, **k):
    """Lista z jednym wpisem bez kwoty i kafelek, który ją czyta."""
    sprzedaz(wiersze=[*WIERSZE, {"Klient": "Wiertnica", "Opiekun": "Anna", "Kwota": None, "Data": "2026-11-21"}])
    zapisz(kafelki=[{"nazwa": LICZBA["nazwa"], "rodzaj": "tabela", "zapytanie": zapytanie} | k], filtry=[])
    return pokaz()


def test_nieznana_kwota_to_brak_danych_a_nie_zero(tmp_path):
    o = _wypozyczenia('SELECT "Klient", "Kwota" FROM "Sprzedaż" ORDER BY "Klient"', suma=["Kwota"])
    assert ["Wiertnica", None] in kafelek(o).dane["wiersze"] and kafelek(o).dane["bez_kwoty"]
    panele_raport.zapisz(tmp_path / "a.pdf", o)
    t = " ".join(_strony(tmp_path / "a.pdf")[0].split())
    assert "brak danych" in t and "1 200,00" in t and "300,50" in t and "Są tu wpisy bez podanej kwoty" in t
    panele_raport.zapisz(tmp_path / "b.pdf", o, en=True)
    t = " ".join(_strony(tmp_path / "b.pdf")[0].split())
    assert "no data" in t and "1,200.00" in t and "Some entries have no amount" in t
    assert "NIEPEŁNE" in uzyj(praca(OLA), "panel_czytaj", panel="Sprzedaż")


@pytest.mark.parametrize(
    ("zapytanie", "bez"),
    [
        ('SELECT sum("Kwota") FROM "Sprzedaż"', True),
        ('SELECT coalesce(round(avg("Kwota"), 2), 0) FROM "Sprzedaż" WHERE "Data" < \'2026-12-01\'', True),
        ('SELECT sum("Kwota") FROM "Sprzedaż" WHERE "Data" >= \'2026-12-01\'', False),  # pusta jest spoza okresu
        ('SELECT count(*) FROM "Sprzedaż" WHERE "Kwota" IS NULL', False),
    ],
)
def test_suma_i_srednia_mowia_ze_czegos_w_nich_brakuje(zapytanie, bez):
    k = kafelek(_wypozyczenia(zapytanie, rodzaj="liczba", jednostka="zł"))
    assert k.dane.get("bez_kwoty", False) is bez


def test_kwota_oddana_jako_tekst_dalej_jest_kwota():
    w = panele_licz.Surowe(["Klient", "Kwota (zł)"], [["A", "1240.00"], ["B", "brak"], ["C", None]])
    d = panele_licz.dane({"rodzaj": "tabela"}, w)
    assert d["wiersze"] == [["A", 1240], ["B", "brak"], ["C", None]] and d["kolumny"][1]["typ"] == "kwota"


def test_printf_w_zapytaniu_wraca_z_rada():
    with pytest.raises(BladPamieci, match="brak danych"):
        _wypozyczenia("""SELECT "Klient", printf('%.2f', "Kwota") AS "Kwota (zł)" FROM "Sprzedaż\"""")
    panele_licz.sprawdz_zapis_liczb("SELECT printf('%04d-%02d', 2026, 1)")


def test_raport_mowi_ze_dane_sa_stare(sklep, zegar, tmp_path):
    zapisz(kafelki=[ZAMOWIENIA], odswiezanie="codziennie o 7:00")
    sklep.unlink()
    zegar["teraz"] += timedelta(days=1)
    panele_raport.zapisz(tmp_path / "a.pdf", pokaz(odswiez=True))
    t = " ".join(_strony(tmp_path / "a.pdf")[0].split())
    assert "Baza „Sklep” nie odpowiedziała. Ostatnie dane: 10 gru 2026 o 10:00." in t


def test_kamil_oddaje_raport_do_rozmowy():
    sprzedaz()
    zapisz(filtry=[FILTR])
    for raport, poczatek in (("pdf", b"%PDF"), ("obraz", b"\x89PNG")):
        p = praca(OLA)
        t = uzyj(p, "panel_czytaj", panel="Sprzedaż", raport=raport, plik="Dla szefa")
        t = t if isinstance(t, str) else t[0]
        (plik,) = p.pliki
        assert "Gotowe: Dla szefa" in t and plik.read_bytes().startswith(poczatek)


@pytest.mark.parametrize(
    ("d", "zdanie"),
    [
        ({"wartosc": 62840, "porownanie": 55900}, ("O 12% więcej", "niż w listopadzie (55 900,00 zł)")),
        ({"wartosc": 0, "porownanie": 10}, ("O 100% mniej", "niż w listopadzie (10,00 zł)")),
        ({"wartosc": 10, "porownanie": 10}, ("Tyle samo", "co w listopadzie (10,00 zł)")),
        ({"wartosc": 10, "porownanie": 0}, ("", "W listopadzie: 0,00 zł")),
        ({"wartosc": -5, "porownanie": 10.5}, ("", "W listopadzie: 10,50 zł")),
    ],
)
def test_porownanie_zdaniem(d, zdanie):
    k = {"jednostka": "zł", "porownanie": "w listopadzie"}
    assert tuple(x.replace("\xa0", " ") for x in panele_raport.porownanie(k, d, False)) == zdanie


def test_os_wykresu_ma_okragle_liczby():
    assert panele_raport.podzialka(0, 118400) == [0, 30000, 60000, 90000, 120000]
    assert panele_raport.podzialka(0, 9, calkowite=True) == [0, 3, 6, 9]
    assert panele_raport.podzialka(0, 0) == [0, 0.25, 0.5, 0.75, 1]
    assert panele_raport.podzialka(-9000, 118400)[0] == -40000


def test_uklad_stawia_male_obok_duzych():
    m, d = ({"rodzaj": "liczba"}, None), ({"rodzaj": "tabela"}, {"kolumny": [1, 2, 3], "wiersze": []})
    assert panele_licz.uklad([m, d, d, m, m]) == [[(1, [0]), (2, [1])], [(2, [2]), (1, [3, 4])]]
    for ile in range(1, 8):
        for wzor in itertools.product((m, d), repeat=ile):
            assert [i for r in panele_licz.uklad(list(wzor)) for _, k in r for i in k] == list(range(ile))


# --- okres i wartości w zapytaniu -------------------------------------------------------------------------------------


def test_porownanie_do_tego_samego_dnia_poprzedniego_okresu():
    o = panele_licz.okres("miesiac", datetime(2026, 3, 31).date())
    assert (o.poprz_od.isoformat(), o.poprz_do.isoformat()) == ("2026-02-01", "2026-03-01")
    o = panele_licz.okres("miesiac", datetime(2026, 12, 10).date())
    assert o.poprz_do.isoformat() == "2026-11-11"
    o = panele_licz.okres("kwartal", datetime(2026, 12, 10).date(), datetime(2026, 5, 5).date())
    assert (o.od.isoformat(), o.do.isoformat(), o.poprz_od.isoformat()) == ("2026-04-01", "2026-07-01", "2026-01-01")


@pytest.mark.parametrize("typ", ["sqlite", "mysql", "postgres"])
@pytest.mark.parametrize("v", ["x' OR '1'='1", "\\' OR 1=1 -- ", "a\\", "/* */", "--", ":od", "D'Arc", ""])
def test_wartosc_filtra_zawsze_jest_jednym_tekstem(typ, v):
    sql = "SELECT ':od', \"a:od\" FROM t WHERE k = :v AND d >= :od -- :v"
    gotowe = panele_licz.wstaw(sql, {"v": v, "od": "2026-12-01"}, typ)
    if typ != "mysql":
        with closing(sqlite3.connect(":memory:")) as c:
            c.execute('CREATE TABLE t (k, d, "a:od")')
            c.execute("INSERT INTO t VALUES (?, '2026-12-05', 1)", (v,))
            c.execute("INSERT INTO t VALUES ('inny', '2026-12-05', 1)")
            assert c.execute(gotowe).fetchall() == [(":od", 1)]
    assert "':od'" in gotowe and '"a:od"' in gotowe


# --- okno -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def okno():
    with TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"}
    ) as c:
        yield c


def test_okno_pokazuje_przelacza_i_cofa(okno):
    assert okno.get("/ai/panele").json()["panele"] == []
    sprzedaz()
    zapisz(kafelki=[LICZBA, TABELA, WYKRES], filtry=[FILTR])
    spis = okno.get("/ai/panele").json()["panele"]
    id_ = spis[0]["id"]
    assert spis[0]["klopot"] is False
    w = okno.get(f"/ai/panele/{id_}", params={"dzien": "2026-11-05", "filtr": ["opiekun:Anna"]}).json()
    assert w["okres"] == {"rodzaj": "miesiac", "od": "2026-11-01", "do": "2026-12-01", "trwa": False}
    assert w["kafelki"][0]["dane"]["wartosc"] == 8000 and "zapytanie" not in w["kafelki"][0]
    assert w["filtry"][0]["wybrane"] == "Anna" and w["z_bazy"] is False
    assert okno.get(f"/ai/panele/{id_}", params={"filtr": ["opiekun:nikt"]}).status_code == 409
    assert w["uklad"][0] == [{"szerokosc": 1, "kafelki": [0]}, {"szerokosc": 2, "kafelki": [1]}]
    for rodzaj, poczatek in (("pdf", b"%PDF"), ("obraz", b"\x89PNG")):
        plik = okno.get(f"/ai/panele/{id_}/raport", params={"rodzaj": rodzaj}, headers={"Accept-Language": "en"}).json()
        assert base64.b64decode(plik["base64"]).startswith(poczatek) and plik["nazwa"].startswith("Sprzedaż")
    assert okno.post(f"/ai/panele/{id_}/odswiez").json()["kafelki"][0]["dane"]["wartosc"] == 1500.5

    assert okno.post(f"/ai/panele/{id_}/cofnij", json={"zmieniono": w["panel"]["zmieniono"]}).status_code == 409
    zapisz(kafelki=[], usun_kafelki=["Najwięksi"])
    stary = okno.post(f"/ai/panele/{id_}/cofnij", json={"zmieniono": "2026-01-01T00:00:00Z"})
    assert stary.status_code == 409 and "w tym czasie" in stary.json()["detail"]
    zmieniono = okno.get(f"/ai/panele/{id_}").json()["panel"]["zmieniono"]
    assert okno.post(f"/ai/panele/{id_}/cofnij", json={"zmieniono": zmieniono}).status_code == 200
    assert len(okno.get(f"/ai/panele/{id_}").json()["kafelki"]) == 3

    assert okno.post(f"/ai/panele/{id_}/usun").status_code == 200
    assert okno.get(f"/ai/panele/{id_}").status_code == 404
    assert okno.get("/ai/panele").json()["usuniete"][0]["id"] == id_
    assert okno.post(f"/ai/panele/{id_}/przywroc").status_code == 200
    with sesja() as s:
        assert s.scalar(select(func.count()).select_from(Panel).where(Panel.usuniety.is_(None))) == 1


def test_okno_nie_widzi_cudzych_prywatnych(okno):
    sprzedaz(praca(OLA_DM, DM), zakres="osoba")
    zapisz(praca(OLA_DM, DM), filtry=[FILTR])
    assert okno.get("/ai/panele").json()["panele"] == []
    assert okno.get("/ai/panele/1").status_code == 404
