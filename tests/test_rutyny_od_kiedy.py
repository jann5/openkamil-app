"""„od 7 stycznia co drugą środę” rusza od 7 stycznia, a „co drugi” liczy się od tej daty."""

# ruff: noqa: F811
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil import jezyk_okna, rutyny
from openkamil.rutyny import poczatek
from openkamil.rutyny.pora import Pora, rozpoznaj
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

WAWA = ZoneInfo("Europe/Warsaw")


_NAZWA = {"rutyna_zaloz": {"nazwa": "zadanie"}}


def _ok(slowa, narzedzie="rutyna_zaloz", **argumenty) -> str:
    tekst, blad = wywolaj(praca(slowa), narzedzie, **{**_NAZWA.get(narzedzie, {}), **argumenty})
    assert not blad, tekst
    return tekst


def _odmowa(slowa, narzedzie="rutyna_zaloz", **argumenty) -> str:
    tekst, blad = wywolaj(praca(slowa), narzedzie, **{**_NAZWA.get(narzedzie, {}), **argumenty})
    assert blad, tekst
    return tekst


def _po_kolei(pora: Pora, ile: int, od: datetime) -> list[str]:
    wynik = []
    for _ in range(ile):
        od = pora.nastepna(od, "Europe/Warsaw")
        wynik.append(f"{od.astimezone(WAWA):%d.%m %H:%M}")
    return wynik


@pytest.mark.parametrize(
    ("slowa", "pierwszy", "drugi"),
    [
        ("od 7 stycznia przypominaj mi co drugą środę o 9 o kwiatach", "13.01", "27.01"),
        ("starting January 7 every other Wednesday at 9 remind me to water the plants", "13.01", "27.01"),
        ("od 5 stycznia w każdy wtorek o 9 przypomnij mi o raporcie", "05.01", "12.01"),
        ("from Jan 5 every Tuesday at 9am send me the report", "05.01", "12.01"),
        ("od lutego codziennie o 9 wysyłaj mi raport", "01.02", "02.02"),
        ("codziennie o 9 od nowego roku wysyłaj mi raport", "01.01", "02.01"),
        ("co środę od 13.01 o 9 wysyłaj mi raport", "13.01", "20.01"),
    ],
)
def test_zaklada_od_podanej_daty(zegar, slowa, pierwszy, drugi):
    wynik = _ok(slowa, tresc="raport")
    pora = Pora.z_json(rutyna(1).pora)
    assert [x[:5] for x in _po_kolei(pora, 2, rutyny._teraz())] == [pierwszy, drugi]
    assert "pierwszy raz" in wynik and pierwszy in wynik
    assert f"od {pora.od[8:]}.{pora.od[5:7]}" in rutyny.lista()[0]["kiedy"]


def test_model_podaje_date_gdy_program_jej_nie_czyta(zegar):
    slowa = "codziennie o 9 wysyłaj mi raport, ale dopiero po świętach"
    assert "od_kiedy" in _odmowa(slowa, tresc="raport")
    assert not rutyny.lista()
    _ok(slowa, tresc="raport", od_kiedy="2026-12-28")
    assert Pora.z_json(rutyna(1).pora).od == "2026-12-28"


def test_zakres_danych_nie_jest_poczatkiem_bez_slowa_modelu(zegar):
    slowa = "w każdy piątek o 9 wyślij mi sumę wpłat od 1 grudnia"
    assert "od razu" in _odmowa(slowa, tresc="suma wpłat od 1 grudnia")
    _ok(slowa, tresc="suma wpłat od 1 grudnia", od_kiedy="od razu")
    assert Pora.z_json(rutyna(1).pora).od == ""


def test_model_nie_wymysla_daty(zegar):
    assert "nie ma, od kiedy" in _odmowa("codziennie o 9 wysyłaj mi raport", tresc="raport", od_kiedy="2027-03-01")
    assert not rutyny.lista()


def test_slowa_wygrywaja_z_polem(zegar):
    _ok("od 7 stycznia codziennie o 9 wysyłaj mi raport", tresc="raport", od_kiedy="2027-01-20")
    assert Pora.z_json(rutyna(1).pora).od == "2027-01-07"


def test_data_konca_nie_ginie_po_cichu(zegar):
    slowa = "od maja do września w soboty o 10 przypomnij o trawniku"
    assert "do_kiedy" in _odmowa(slowa, tresc="trawnik")  # „do września”: z wrześniem czy bez, mówi model
    wynik = _ok(slowa, tresc="trawnik", do_kiedy="2027-09-30")
    assert "koniec: 30.09.2027 włącznie" in wynik and Pora.z_json(rutyna(1).pora).od == "2027-05-01"


def test_zadanie_na_zdarzenie_mowi_ze_nie_zacznie_pozniej(zegar):
    slowa = "od 7 stycznia gdy przyjdzie mail od faktury@acme.pl daj mi znać"
    wynik = _odmowa(slowa, tresc="daj znać", tylko_gdy_nowy_mail=True, mail_od="faktury@acme.pl")
    assert "nie mam jak zacząć" in wynik
    assert not rutyny.lista()


@pytest.mark.parametrize(
    "slowa",
    ["zacznij od 13 stycznia", "niech to zadanie rusza dopiero od 13 stycznia", "start it from January 13 please"],
)
def test_zmiana_samej_daty_poczatku(zegar, slowa):
    _ok("co drugą środę o 9 przypomnij mi o kwiatach", tresc="kwiaty")
    wynik = _ok(slowa, "rutyna_zmien", akcja="zmien", numer=1)
    pora = Pora.z_json(rutyna(1).pora)
    assert (pora.od, pora.godzina) == ("2027-01-13", 9)
    assert [x[:5] for x in _po_kolei(pora, 2, rutyny._teraz())] == ["13.01", "27.01"]
    assert "13.01" in wynik


def test_zmiana_godziny_zostawia_date_i_tydzien(zegar):
    _ok("od 7 stycznia co drugą środę o 9 przypomnij o kwiatach", tresc="kwiaty")
    _ok("przesuń to na 11", "rutyna_zmien", akcja="zmien", numer=1, kiedy="co dwa tygodnie w środy o 11:00")
    pora = Pora.z_json(rutyna(1).pora)
    assert (pora.od, pora.godzina) == ("2027-01-07", 11)
    assert [x[:5] for x in _po_kolei(pora, 2, rutyny._teraz())] == ["13.01", "27.01"]


def test_od_razu_zdejmuje_date(zegar):
    _ok("od 7 stycznia codziennie o 9 wysyłaj mi raport", tresc="raport")
    _ok("zmień to, niech rusza od razu", "rutyna_zmien", akcja="zmien", numer=1, od_kiedy="od razu")
    assert Pora.z_json(rutyna(1).pora).od == ""


def test_data_ktora_minela_liczy_tydzien_od_siebie(zegar):
    wynik = _ok("od 9 grudnia co drugą środę o 9 przypomnij o kwiatach", tresc="kwiaty")
    assert "już minął" in wynik
    pora = Pora.z_json(rutyna(1).pora)
    assert [x[:5] for x in _po_kolei(pora, 2, rutyny._teraz())] == ["23.12", "06.01"]


def test_od_daty_przez_nowy_rok_i_zmiane_czasu():
    pora = rozpoznaj("co drugą środę o 9")
    od = datetime(2026, 12, 16, 8, tzinfo=WAWA)
    zima = poczatek.z_poczatkiem(pora, "od 30 grudnia", date(2026, 12, 16)).zakotwiczona(od, "Europe/Warsaw")
    assert _po_kolei(zima, 3, od) == ["30.12 09:00", "13.01 09:00", "27.01 09:00"]
    wiosna = poczatek.z_poczatkiem(pora, "od 2027-03-24", date(2026, 12, 16)).zakotwiczona(od, "Europe/Warsaw")
    assert _po_kolei(wiosna, 2, od) == ["24.03 09:00", "07.04 09:00"]


def test_stare_zadania_zapisuja_sie_jak_dotad():
    assert '"od"' not in rozpoznaj("codziennie o 9").json()


def test_pole_z_sama_pora_w_aplikacji_i_przy_zespole(zegar):
    pora = rozpoznaj("co środę o 9 od 13.01")
    assert poczatek.z_poczatkiem(pora, "co środę o 9 od 13.01", date(2026, 12, 16)).od == "2027-01-13"
    assert poczatek.z_poczatkiem(pora, "co środę o 9, dopiero po świętach", date(2026, 12, 16)) is None


def test_opis_od_daty_po_angielsku():
    assert jezyk_okna.pora("w środy o 9:00, od 13.01") == "on Wednesdays at 9:00, from 13 Jan"


@pytest.mark.parametrize("kiedy", ["od 13 stycznia", "2027-01-13 09:00", "co dwa tygodnie w środy o 9:00", "13.01"])
def test_zmiana_daty_gdy_model_wpisze_ja_tez_w_pole_kiedy(zegar, kiedy):
    _ok("co drugą środę o 9 przypomnij mi o kwiatach", tresc="kwiaty")
    _ok("zacznij od 13 stycznia", "rutyna_zmien", akcja="zmien", numer=1, kiedy=kiedy)
    pora = Pora.z_json(rutyna(1).pora)
    assert (pora.od, pora.godzina, pora.co, pora.rodzaj) == ("2027-01-13", 9, 2, "tygodniowo")


def test_przypadki_z_krotka_odpowiedzia_o_porze(zegar):
    p = praca(("o 9", "od 7 stycznia co drugą środę przypominaj mi o kwiatach"))
    tekst, blad = wywolaj(p, "rutyna_zaloz", tresc="kwiaty", nazwa="kwiaty")
    assert not blad, tekst
    assert Pora.z_json(rutyna(1).pora).od == "2027-01-07"
