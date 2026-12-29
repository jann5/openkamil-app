"""Godziny stałego zadania z pól narzędzia (d6538635): co model wpisał, to stoi w zapisie, także w oknie
godzin, przez północ i przy zmianie czasu."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import rutyny
from openkamil.rutyny import pora as pora_rutyn
from tests.test_rutyny import DM, WARSZAWA, nastepna
from tests.test_rutyny_slowami import praca, rutyna, swiat, wywolaj, zegar  # noqa: F401

ZADANIE = "Od 9:00 do 13:00 co godzinę sprawdzaj skrzynkę z zamówieniami, a o 16:30 przyślij podsumowanie."


def _pory(i: int = 1) -> list[str]:
    return [f"{h}:{m:02d}" for h, m in pora_rutyn.Pora.z_json(rutyna(i).pora).pory_dnia]


def _zaloz(slowa: str, **pola) -> str:
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", **{"tresc": "sprawdź", "nazwa": "x"} | pola)
    assert not blad, wynik
    return wynik


@pytest.mark.usefixtures("zegar")
def test_godzina_od_modelu_nie_zmienia_sie_po_cichu_na_inna_ze_zdania():
    # W polu było „o 9:00”, a zapisywała się 16:30.
    wynik, blad = wywolaj(praca(ZADANIE), "rutyna_zaloz", tresc="sprawdź", nazwa="x", kiedy="codziennie o 9:00")
    assert all("16:30" not in _pory(r["id"]) for r in rutyny.lista()), wynik
    assert blad or _pory() == ["9:00"], wynik


@pytest.mark.usefixtures("zegar")
def test_zakres_z_krokiem_i_osobna_godzina_w_dwoch_zadaniach():
    pierwsze = _zaloz(ZADANIE, od_godziny="9:00", do_godziny="13:00", co_ile_minut=60, kiedy="codziennie")
    wynik, blad = wywolaj(
        praca(ZADANIE), "rutyna_zaloz", tresc="przyślij podsumowanie", nazwa="y", kiedy="codziennie", godziny="16:30"
    )
    assert not blad, wynik
    assert _pory(1) == ["9:00", "10:00", "11:00", "12:00", "13:00"] and _pory(2) == ["16:30"]
    assert "13:00" in pierwsze and "16:30" in wynik  # odpowiedź mówi to, co stoi w zapisie


@pytest.mark.parametrize(
    ("slowa", "pola", "pory"),
    [
        (
            "W dni robocze co 2 godziny od 8 do 16 sprawdzaj stronę przetargów, a o 17:30 też.",
            {"kiedy": "w dni robocze", "od_godziny": "8", "do_godziny": "16", "co_ile_minut": 120, "godziny": "17:30"},
            ["8:00", "10:00", "12:00", "14:00", "16:00", "17:30"],
        ),
        (
            "Every weekday check the booking page every hour from 9 to 12.",
            {"kiedy": "every weekday", "od_godziny": "9:00", "do_godziny": "12:00", "co_ile_minut": 60},
            ["9:00", "10:00", "11:00", "12:00"],
        ),
        (
            "Co 2 godziny od 22:00 do 4:00 sprawdzaj temperaturę w chłodni.",
            {"kiedy": "codziennie", "od_godziny": "22:00", "do_godziny": "4:00", "co_ile_minut": 120},
            ["0:00", "2:00", "4:00", "22:00"],
        ),
        (
            "W soboty o 10 i 14 przypomnij o podlewaniu.",
            {"kiedy": "w soboty", "godziny": "10:00, 14:00"},
            ["10:00", "14:00"],
        ),
    ],
    ids=["okno-i-osobna", "po-angielsku", "przez-polnoc", "weekend-osobno"],
)
@pytest.mark.usefixtures("zegar")
def test_rozne_uklady_to_jedno_zadanie_z_godzinami_z_pol(slowa, pola, pory):
    _zaloz(slowa, **pola)
    assert len(rutyny.lista()) == 1 and _pory() == pory


@pytest.mark.usefixtures("zegar")
def test_zmiana_jednej_godziny_i_dolozenie_w_tym_samym_zadaniu():
    _zaloz("Codziennie o 9, 12 i 16 wysyłaj mi stan zamówień.", kiedy="codziennie", godziny="9:00, 12:00, 16:00")
    wynik, blad = wywolaj(
        praca("to z 12 przesuń na 13"), "rutyna_zmien", akcja="zmien", numer=1, usun_godziny="12", dodaj_godziny="13"
    )
    assert not blad and "13:00" in wynik, wynik
    wynik, blad = wywolaj(praca("też o 15"), "rutyna_zmien", akcja="zmien", numer=1, dodaj_godziny="15:00")
    assert not blad, wynik
    assert len(rutyny.lista()) == 1 and _pory() == ["9:00", "13:00", "15:00", "16:00"]


def test_komputer_wylaczony_w_srodku_okna_nadrabia_raz(swiat):  # noqa: F811
    pora = pora_rutyn.Pora(pora_rutyn.CODZIENNIE).z_godzinami({(h, 0) for h in (9, 10, 11, 12, 13)})
    id_ = rutyny.zaloz(
        wlasciciel="U_ANIA",
        gdzie=DM,
        tresc="sprawdź",
        pora=pora,
        strefa=WARSZAWA,
        teraz=datetime(2026, 12, 18, 7, 0, tzinfo=UTC),  # 8:00 w Warszawie
    )
    swiat.zegar.teraz = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)  # 11:30: trzy pory przepadły
    assert swiat.krok() == 1
    assert swiat.krok() == 0
    assert nastepna(id_) == datetime(2026, 12, 18, 11, 0, tzinfo=UTC)  # 12:00


@pytest.mark.parametrize("noc", [datetime(2027, 3, 27, 18, tzinfo=UTC), datetime(2026, 10, 24, 18, tzinfo=UTC)])
def test_zmiana_czasu_w_oknie_przez_polnoc_nie_podwaja_pory(noc):
    pora = pora_rutyn.Pora(pora_rutyn.CODZIENNIE).z_godzinami({(h, 0) for h in (22, 23, 0, 1, 2, 3, 4)})
    chwile, t = [], noc
    while (t := pora.nastepna(t, WARSZAWA)) < noc + timedelta(hours=14):
        chwile.append(t.astimezone(pora_rutyn.strefa_tz(WARSZAWA)).strftime("%d %H:%M"))
    assert len(chwile) == len(set(chwile)) and 6 <= len(chwile) <= 7, chwile
