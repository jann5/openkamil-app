"""Panel w wątku komunikatora: obraz przy odpowiedzi, przycisk „Otwórz panel” i zmiany w tym samym wątku."""

import json
from dataclasses import replace
from io import BytesIO

import pytest
from PIL import Image

from openkamil import naprawy, narzedzia, panele, panele_rozmowa, wykonawca, zgody
from openkamil.config import ustawienia
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import slack as kanal_slack
from openkamil.kanaly import teams
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import AKCJA_PANEL, Odpowiedz

from .atrapa_slacka import ANIA, BARTEK, ZESPOL
from .test_listy import DM, KANAL, OLA, OLA_DM, baza, praca, uzyj  # noqa: F401
from .test_nastepny_krok import biuro, bloki, gotowe  # noqa: F401  (fixture)
from .test_panele import FILTR, LICZBA, TABELA, WYKRES, sprzedaz, zapisz, zegar  # noqa: F401
from .test_rozmowa import slack  # noqa: F401  (fixture)
from .test_teams_karty import t as okno_teams  # noqa: F401  (fixture)
from .test_zlecenia_limit import kolejka  # noqa: F401  (fixture)

INNY_WATEK = replace(KANAL, watek="7.7")


def obrazy(p):
    return [f for f in p.pliki if f.suffix == ".png"]


@pytest.fixture
def narysowane(monkeypatch):
    """Nazwy kafelków na kolejnych obrazach."""
    from openkamil import panele_obraz

    co, zapis = [], panele_obraz.zapisz
    monkeypatch.setattr(
        panele_obraz,
        "zapisz",
        lambda cel, o, **k: (co.append([x.tresc["nazwa"] for x in o.kafelki]), zapis(cel, o, **k)),
    )
    return co


@pytest.fixture
def numer():
    sprzedaz()
    zapisz(filtry=[FILTR])
    return panele.znajdz(OLA, "Sprzedaż").id


# --- obraz ------------------------------------------------------------------------------------------------------------
def test_panel_z_watku_ma_od_razu_obraz_na_telefon():
    sprzedaz()
    p = praca(OLA)
    t = zapisz(p, filtry=[FILTR], kafelki=[LICZBA, TABELA, WYKRES])
    (plik,) = obrazy(p)
    szer, wys = Image.open(BytesIO(plik.read_bytes())).size
    assert szer == 1200 and wys > 1200, "jedna wąska kolumna"
    assert "Obraz panelu pójdzie" in t and "Otwórz panel" in t and "rutyna_zaloz" in t
    assert list(p.panele) == [panele.znajdz(OLA, "Sprzedaż").id]


def test_kolejny_zapis_w_tej_samej_pracy_podmienia_obraz(narysowane):
    sprzedaz()
    p = praca(OLA)
    zapisz(p, filtry=[FILTR])
    zapisz(p, kafelki=[TABELA])
    assert len(obrazy(p)) == 1 and len(p.panele) == 1
    assert narysowane[-1] == [LICZBA["nazwa"], TABELA["nazwa"]]
    uzyj(p, "panel_zapisz", panel="Sprzedaż", usun_panel=True)
    assert not obrazy(p) and not p.panele


def test_kanal_widzi_tylko_to_o_co_ktos_poprosil(narysowane):
    sprzedaz()
    zapisz(filtry=[FILTR], kafelki=[LICZBA, WYKRES])
    t = zapisz(praca(OLA), kafelki=[TABELA])  # ten sam wątek: cały panel
    assert len(narysowane[-1]) == 3 and "Obraz panelu" in t
    t = zapisz(praca(OLA, INNY_WATEK), kafelki=[TABELA | {"suma": []}])
    assert narysowane[-1] == [TABELA["nazwa"]] and "tylko zmienionych kafelków, bo to kanał" in t


def test_w_rozmowie_prywatnej_widac_caly_panel(narysowane):
    sprzedaz(praca(OLA_DM, DM))
    zapisz(praca(OLA_DM, DM), filtry=[FILTR])
    zapisz(praca(OLA_DM, replace(DM, watek="8.8")), kafelki=[TABELA])
    assert narysowane[-1] == [LICZBA["nazwa"], TABELA["nazwa"]]


@pytest.mark.parametrize("gdzie", [{"rutyna": 3}, {"miejsce": None}, {"przeglad": True}])
def test_poza_rozmowa_nie_ma_obrazu_na_zapas(gdzie):
    sprzedaz()
    p = praca(OLA, **gdzie)
    t = zapisz(p, filtry=[FILTR])
    assert not p.pliki and not p.panele and "Obraz" not in t


def test_zmiana_bez_obrazu_gdy_rysowanie_padnie(monkeypatch):
    sprzedaz()
    monkeypatch.setattr(panele_rozmowa, "zapisz_obraz", lambda *_: 1 / 0)
    p = praca(OLA)
    t = zapisz(p, filtry=[FILTR])
    assert "Obrazu nie udało się zrobić" in t and p.panele and panele.znajdz(OLA, "Sprzedaż")


# --- ten sam wątek, ten sam panel -------------------------------------------------------------------------------------
def test_kamil_wie_ktory_panel_jest_z_tej_rozmowy(numer):
    assert "(z tej rozmowy)" in uzyj(praca(OLA), "panel_czytaj")
    assert "(z tej rozmowy)" not in uzyj(praca(OLA, INNY_WATEK), "panel_czytaj")
    t = zapisz(panel="Obrót", filtry=[FILTR])
    assert "w tej rozmowie jest już panel „Sprzedaż”" in t and "usun_panel" in t
    assert "watek" not in uzyj(praca(OLA), "panel_czytaj", panel="Sprzedaż", uklad=True)


def test_obraz_wybranych_kafelkow_i_dwa_okresy(numer, narysowane):
    zapisz(kafelki=[TABELA])
    p = praca(OLA, INNY_WATEK)
    for k in ({}, {"dzien": "2026-11-10"}):
        uzyj(p, "panel_czytaj", panel="Sprzedaż", raport="obraz", kafelki=["sprzedaż w tym miesiącu"], **k)
    assert narysowane[-1] == [LICZBA["nazwa"]] and len({f.name for f in obrazy(p)}) == 2
    with pytest.raises(BladPamieci, match="Najwięksi"):
        uzyj(p, "panel_czytaj", panel="Sprzedaż", kafelki=["Pogoda"])


# --- przycisk ---------------------------------------------------------------------------------------------------------
def test_przycisk_prowadzi_do_panelu(numer, monkeypatch):
    b = panele_rozmowa.przycisk((999, numer))
    assert (b.etykieta, b.akcja, b.wartosc) == ("Otwórz panel", AKCJA_PANEL, str(numer))
    assert panele_rozmowa.przycisk((numer,), True).etykieta == "Open dashboard"
    assert panele_rozmowa.przycisk((999,)) is None and panele_rozmowa.przycisk(()) is None
    monkeypatch.setattr(panele_rozmowa, "na_serwerze", lambda: True)
    b = panele_rozmowa.przycisk((numer,))
    assert b.adres == f"{ustawienia().strona_telefonu.rstrip('/')}/?panel={numer}" and not b.akcja


def test_otwarcie_zawsze_mowi_co_dalej(numer, monkeypatch):
    kto, okna = f"slack:{ZESPOL}:{ANIA}", []
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda k: k == kto)
    monkeypatch.setattr(narzedzia, "adres_serwera", lambda: "http://127.0.0.1:8000")
    assert "Napisz tu" in panele_rozmowa.otworz(str(numer), "slack:T1:U9")
    for zly in ("999", "", "x"):
        assert "już nie ma" in panele_rozmowa.otworz(zly, kto)
    monkeypatch.setattr(naprawy, "mozna", lambda: False)
    assert f"http://127.0.0.1:8000/?w=aplikacja&panel={numer}" in panele_rozmowa.otworz(str(numer), kto)
    monkeypatch.setattr(naprawy, "mozna", lambda: True)
    monkeypatch.setattr(naprawy, "_most", lambda *a: okna.append(a) or {"ok": True})
    t = panele_rozmowa.otworz(str(numer), kto)
    assert "Otworzyłem na komputerze Kamila panel „Sprzedaż”" in t and "Panele" in t
    assert okna == [("POST", "/ekran", {"strona": "panele", "panel": numer})]
    assert po_angielsku(t) != t and "Sprzedaż" in po_angielsku(t)
    monkeypatch.setattr(naprawy, "_most", lambda *_: 1 / 0)
    assert "Nie mogę teraz otworzyć okna" in panele_rozmowa.otworz(str(numer), kto)


def test_slack_i_teams_maja_przycisk(biuro, okno_teams, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto.endswith(ANIA))
    monkeypatch.setattr(panele_rozmowa, "otworz", lambda nr, kto: f"panel {nr} dla {kto.rpartition(':')[2]}")
    b = panele_rozmowa.Przycisk("Otwórz panel", akcja=AKCJA_PANEL, wartosc="5")
    biuro.model = '{"dalej": []}'
    biuro.wynik = Odpowiedz("Sprzedaż: 1 500,50 zł.", b)
    biuro.pisz("1.1", "pokaż sprzedaż")
    gotowe()
    wiad = next(a for _, a in reversed(biuro.klient.wywolania) if kanal_slack.AKCJA_PANEL in json.dumps(bloki(a)))
    (guzik,) = [e for x in bloki(wiad) if x["type"] == "actions" for e in x["elements"]]
    assert guzik["text"]["text"] == "Otwórz panel" and guzik["value"] == "5"
    biuro.klik(wiad, guzik, kto=BARTEK)
    assert f"panel 5 dla {BARTEK}" in biuro.dla_osoby()[-1]
    assert teams.PANEL in json.dumps(teams.karta_z_przyciskiem(b))
    r = okno_teams.kliknij(teams.PANEL, {"panel": "5"}, "k1")
    assert r["type"] == teams.ODPOWIEDZ_TEKST and "panel 5 dla" in r["value"]


def test_odpowiedz_z_panelem_niesie_przycisk(numer, monkeypatch):
    monkeypatch.setattr("openkamil.kolejka.zleca_po_angielsku", lambda _zl: False)
    w = wykonawca.Wynik("Gotowe.", "claude", pokazane=(numer,))
    tekst, b = wykonawca._z_projektami(w, w.tekst, None)
    assert tekst == "Gotowe." and b.wartosc == str(numer)
    pierwszy = naprawy.Przycisk("Napraw", akcja="napraw", wartosc="ai")
    assert wykonawca._z_projektami(w, w.tekst, None, pierwszy)[1] is pierwszy
