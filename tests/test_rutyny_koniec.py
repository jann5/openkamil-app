"""Koniec stałego zadania: „do 31 stycznia”, „do końca miesiąca”, „przez dwa tygodnie”, „10 razy”."""

# ruff: noqa: F811
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from openkamil import jezyk_okna, rutyny
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, ZgodaStala
from openkamil.rutyny import koniec
from openkamil.rutyny.pora import CODZIENNIE, Pora, rozpoznaj
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

DZIS = date(2026, 12, 16)  # środa
PIERWSZY = date(2026, 12, 17)


def _ok(slowa, narzedzie="rutyna_zaloz", **argumenty) -> str:
    if narzedzie == "rutyna_zaloz":
        argumenty = {"nazwa": "raport", "tresc": "wyślij raport", **argumenty}
    tekst, blad = wywolaj(praca(slowa), narzedzie, **argumenty)
    assert not blad, tekst
    return tekst


def _odmowa(slowa, narzedzie="rutyna_zaloz", **argumenty) -> str:
    if narzedzie == "rutyna_zaloz":
        argumenty = {"nazwa": "raport", "tresc": "wyślij raport", **argumenty}
    tekst, blad = wywolaj(praca(slowa), narzedzie, **argumenty)
    assert blad, tekst
    return tekst


def _zmien(slowa, **argumenty) -> str:
    return _ok(slowa, "rutyna_zmien", akcja="zmien", numer=1, **argumenty)


def _pora() -> Pora:
    return Pora.z_json(rutyna(1).pora)


def _o_koncu(swiat) -> list[str]:
    return [t for _, t in swiat.kanal.nowe if "skończyło się" in t or "has finished" in t]


def _zgody_czynne() -> int:
    with sesja() as s:
        return len(s.scalars(select(ZgodaStala).where(ZgodaStala.rutyna == "1", ZgodaStala.cofnieto.is_(None))).all())


@pytest.mark.parametrize(
    ("slowa", "zapis"),
    [
        ("codziennie o 9 do 31 stycznia wysyłaj mi raport", ("2027-01-31", 0)),
        ("przypomnij mi codziennie o 9, do 31.01", ("2027-01-31", 0)),
        ("codziennie o 9 do końca miesiąca wysyłaj mi raport", ("2026-12-31", 0)),
        ("codziennie o 9 do końca przyszłego miesiąca wysyłaj mi raport", ("2027-01-31", 0)),
        ("codziennie o 9 do końca stycznia wysyłaj mi raport", ("2027-01-31", 0)),
        ("codziennie o 9 przez dwa tygodnie wysyłaj mi raport", ("2026-12-30", 0)),
        ("codziennie o 9 do piątku wysyłaj mi raport", ("2026-12-18", 0)),
        ("codziennie o 9 wysyłaj mi raport, 10 razy", ("", 10)),
        ("codziennie o 9 wysyłaj mi raport, do odwołania", ("", 0)),
        ("every day at 9 until January 31 send me the report", ("2027-01-31", 0)),
        ("every day at 9 for two weeks send me the report", ("2026-12-30", 0)),
        ("every day at 9 until the end of the month send me the report", ("2026-12-31", 0)),
        ("every day at 9 send me the report, 10 times", ("", 10)),
    ],
)
def test_czyta_koniec(slowa, zapis):
    k = koniec.znajdz(slowa)[-1]
    assert k.pewny and k.zapis(PIERWSZY, DZIS) == zapis
    assert rozpoznaj(slowa) == Pora(CODZIENNIE, 9)  # słowa o końcu nie psują pory


@pytest.mark.parametrize(
    "slowa",
    [
        "w dni robocze od poniedziałku do piątku o 9",
        "od pn do pt o 9",
        "codziennie od 8 do 16 sprawdzaj pocztę",
        "3 razy w tygodniu",
        "co piątek o 9 raport za ostatnie 2 tygodnie",
        "w każdy piątek sumę wpłat od 1 do 31 stycznia",
        "2 dni do końca miesiąca o 9",
        "codziennie o 9 napisz, czy sprzedaż jest 10 razy większa",
    ],
)
def test_to_nie_koniec(slowa):
    assert not koniec.znajdz(slowa)


def test_do_daty_potem_staje_i_mowi_raz(zegar):
    wynik = _ok("codziennie o 9 do 18 grudnia wysyłaj mi raport")
    assert _pora() == Pora(CODZIENNIE, 9, do="2026-12-18")
    assert "do 18.12.2026" in wynik and "koniec: 18.12.2026 włącznie" in wynik
    assert "do 18.12.2026" in rutyny.lista()[0]["kiedy"]
    assert _zgody_czynne() == 1
    assert len(zegar.przewin(START + timedelta(days=6))) == 3
    r = rutyna(1)
    assert not r.aktywna and r.nastepna is None
    assert _o_koncu(zegar) == ["To był ostatni raz: zadanie „raport” skończyło się i więcej nie ruszy."]
    assert _zgody_czynne() == 0
    w = rutyny.lista()[0]
    assert w["skonczone"] and w["kiedy"].endswith(", zakończone")
    assert "skończone" in _ok("pokaż moje zadania", "rutyny_lista")


def test_liczba_razy(zegar):
    wynik = _ok("codziennie o 9 wysyłaj mi raport, tylko 2 razy")
    assert _pora().razy == 2 and "jeszcze 2 razy" in wynik
    assert len(zegar.przewin(START + timedelta(days=1))) == 1
    assert rutyny.lista()[0]["kiedy"].endswith(", jeszcze 1 raz")
    assert not _o_koncu(zegar)
    assert len(zegar.przewin(START + timedelta(days=5))) == 1
    assert rutyny.lista()[0]["skonczone"] and len(_o_koncu(zegar)) == 1 and _zgody_czynne() == 0
    zegar.uruchom()  # po restarcie zdanie nie wraca
    zegar.przewin(START + timedelta(days=7))
    assert len(_o_koncu(zegar)) == 1


def test_po_angielsku(zegar):
    _ok("every day at 9 for two weeks send me the report", tresc="send the report", nazwa="report")
    assert _pora().do == "2026-12-29"  # pierwszy raz 16.12, czternaście dni z nim
    en = jezyk_okna.po_angielsku(rutyny.lista()[0]["kiedy"], podpis=True)
    assert en == "every day at 9:00, until 29 Dec 2026"
    assert jezyk_okna.po_angielsku("codziennie o 9:00, jeszcze 1 raz", podpis=True) == "every day at 9:00, 1 more time"
    assert jezyk_okna.po_angielsku("codziennie o 9:00, zakończone", podpis=True) == "every day at 9:00, finished"


def test_niepewne_slowa_rozstrzyga_model(zegar):
    slowa = "codziennie o 9 przypominaj mi o lekach przez dwa tygodnie"
    assert "do_kiedy" in _odmowa(slowa)
    assert not rutyny.lista()
    _ok(slowa, do_kiedy="2026-12-29")
    assert _pora().do == "2026-12-29"


def test_tresc_z_data_to_nie_koniec(zegar):
    slowa = "codziennie o 9 przypominaj, że oferta jest ważna do piątku"
    assert "do_kiedy" in _odmowa(slowa)
    _ok(slowa, do_kiedy="bez końca")
    assert _pora() == Pora(CODZIENNIE, 9)


def test_po_rzeczy_na_koncu_zdania_tez_model(zegar):
    slowa = "codziennie o 9 wysyłaj mi raport do 31.01"  # raport o danych do 31.01 czy wysyłka do 31.01?
    assert "do_kiedy" in _odmowa(slowa)
    _ok(slowa, do_kiedy="2027-01-31")
    assert _pora().do == "2027-01-31"


def test_model_nie_wymysla_konca(zegar):
    assert "nie ma, do kiedy" in _odmowa("codziennie o 9 wysyłaj mi raport", do_kiedy="2027-01-01")
    assert not rutyny.lista()


def test_koniec_w_polu_kiedy(zegar):
    _ok("codziennie o 9 wysyłaj mi raport do 31 stycznia", kiedy="codziennie o 9 do 31 stycznia")
    assert _pora() == Pora(CODZIENNIE, 9, do="2027-01-31")


@pytest.mark.parametrize(
    ("slowa", "czego"),
    [
        ("codziennie o 9 do 15 grudnia 2026 wysyłaj mi raport", "minął"),
        ("od 7 stycznia codziennie o 9 do 5 stycznia 2027 wysyłaj mi raport", "nie wypada żadna pora"),
    ],
)
def test_koniec_przed_pierwsza_pora(zegar, slowa, czego):
    assert czego in _odmowa(slowa)
    assert not rutyny.lista()


def test_zmiana_konca(zegar):
    _ok("codziennie o 9 wysyłaj mi raport")
    assert "Termin bez zmian" not in _zmien("niech raport chodzi do 31 stycznia")
    assert _pora() == Pora(CODZIENNIE, 9, do="2027-01-31")
    _zmien("przesuń raport na 10", kiedy="o 10")
    assert _pora() == Pora(CODZIENNIE, 10, do="2027-01-31")
    assert "ma już taki koniec" in _zmien("niech raport chodzi do 31 stycznia")
    _zmien("przedłuż raport do końca lutego")
    assert _pora().do == "2027-02-28"
    _zmien("zmień raport, jeszcze tylko 3 razy")
    assert (_pora().do, _pora().razy) == ("", 3)
    _zmien("niech raport chodzi bez końca", do_kiedy="bez końca")
    assert _pora() == Pora(CODZIENNIE, 10)


def test_zmiana_bez_slowa_o_koncu_zostawia_liczbe(zegar):
    _ok("codziennie o 9 wysyłaj mi raport, 5 razy")
    zegar.przewin(START + timedelta(days=1))
    _zmien("o 10", kiedy="o 10")
    assert (_pora().godzina, _pora().razy) == (10, 4)


def test_skonczone_wraca_tylko_z_nowym_koncem(zegar):
    _ok("codziennie o 9 do 16 grudnia 2026 wysyłaj mi raport")
    zegar.przewin(START + timedelta(days=2))
    assert rutyny.lista()[0]["skonczone"]
    assert "skończyło" in _odmowa("wznów raport", "rutyna_zmien", akcja="wznow", numer=1)
    assert "skończyło" in _odmowa("przesuń raport na 10", "rutyna_zmien", akcja="zmien", numer=1, kiedy="o 10")
    _zmien("niech raport chodzi do 31 stycznia")
    assert rutyna(1).aktywna and _pora().do == "2027-01-31"
    assert len(zegar.przewin(START + timedelta(days=4))) == 2
    assert len(_o_koncu(zegar)) == 1


def test_komputer_wylaczony_do_po_koncu(zegar):
    _ok("codziennie o 9 do 17 grudnia wysyłaj mi raport")
    zegar.zegar.teraz = START + timedelta(days=10)
    zegar.krok()
    zegar.spokoj()
    # jedno spóźnione uruchomienie, jak zwykle po przerwie, i koniec
    assert len(zegar.wykonawca.zlecenia) == 1 and rutyny.lista()[0]["skonczone"]
    assert _o_koncu(zegar) == ["To był ostatni raz: zadanie „raport” skończyło się i więcej nie ruszy."]


def test_warunek_bez_zmian_na_koncu(swiat, tmp_path):
    plik = tmp_path / "faktury.csv"
    plik.write_text("a\n")
    zaloz(pora=Pora(CODZIENNIE, 9, do="2026-12-17"), warunek={"rodzaj": "plik", "sciezka": str(plik)})
    assert swiat.przewin(START + timedelta(days=3)) == []
    assert rutyny.lista()[0]["skonczone"]
    assert _o_koncu(swiat) == ["Zadanie „wyślij mi raport z nowych faktur” skończyło się i więcej nie ruszy."]


def test_zapis_czytelny_dla_starszej_wersji():
    assert '"do"' not in Pora(CODZIENNIE, 9).json() and '"razy"' not in Pora(CODZIENNIE, 9).json()
    pora = Pora(CODZIENNIE, 9, do="2027-01-31")
    assert Pora.z_json(pora.json()) == pora
    assert Pora.z_json(pora.json()[:-1] + ', "cos_nowego": 1}') == pora


def test_koniec_w_oknie_aplikacji_przy_zakladaniu_i_zmianie(swiat):
    """Okno wysyła tylko pole „Kiedy”, a ono pokazuje porę razem z końcem: jego treść to cała prawda."""
    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    id_ = zaloz()
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})

    def zmien(kiedy: str):
        return c.patch(f"/ai/rutyny/{id_}", json={"kiedy": kiedy})

    assert zmien("codziennie o 9, do 31 stycznia").json()["kiedy"] == "codziennie o 9:00, do 31.01.2027"
    assert zmien("Codziennie o 10:00, do 31.01.2027").json()["kiedy"] == "codziennie o 10:00, do 31.01.2027"
    assert zmien("codziennie o 11").json()["kiedy"] == "codziennie o 11:00"
    assert zmien("10 razy").json()["kiedy"] == "codziennie o 11:00, jeszcze 10 razy"
    assert zmien("Codziennie o 11:00").json()["kiedy"] == "codziennie o 11:00" and _pora().razy == 0
    assert zmien("10 razy").json()["kiedy"] == "codziennie o 11:00, jeszcze 10 razy"
    assert zmien("codziennie o 11 bez końca").json()["kiedy"] == "codziennie o 11:00"
    zle = zmien("codziennie o 9 do 1 stycznia 2020")
    assert zle.status_code == 422 and "przed końcem" in zle.json()["detail"].lower()
    assert _pora().do == "" and _pora().godzina == 11


@pytest.mark.parametrize("jezyk", ["pl", "en"])
@pytest.mark.parametrize(
    "koniec_i_poczatek",
    [
        {},
        {"do": "2027-01-31"},
        {"razy": 5},
        {"razy": 1},
        {"od": "2027-01-04", "do": "2027-03-31"},
        {"od": "2026-12-01"},
    ],
)
@pytest.mark.parametrize("przerwa", [False, True])
def test_tekst_z_okna_wraca_bez_zmian_a_nowa_godzina_zostawia_reszte(swiat, jezyk, koniec_i_poczatek, przerwa):
    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    id_ = zaloz()
    stara = Pora(CODZIENNIE, 9, **koniec_i_poczatek)
    with sesja() as s:
        s.get(Rutyna, id_).pora = stara.json()
    if przerwa:
        rutyny.przerwa(id_, None, date(2027, 1, 11), date(2027, 1, 18))
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    naglowki = {"Accept-Language": jezyk}
    (pole,) = [r["kiedy"] for r in c.get("/ai/rutyny", headers=naglowki).json()]

    def zmien(kiedy: str) -> Pora:
        r = c.patch(f"/ai/rutyny/{id_}", json={"kiedy": kiedy}, headers=naglowki)
        assert r.status_code == 200, (kiedy, r.text)
        return _pora()

    assert zmien(pole[:1].upper() + pole[1:]) == stara
    assert zmien(f"  {pole}. ") == stara
    assert zmien(pole.replace("9:00", "10:00")) == replace(stara, godzina=10)


def test_dopisek_o_zatrzymaniu_i_zakonczeniu_w_polu_nie_przeszkadza(swiat):
    from openkamil.rutyny_api import _pora as z_pola

    stara = Pora(CODZIENNIE, 9, razy=5)
    for tekst in (
        "codziennie o 9:00, jeszcze 5 razy, potem samo się zatrzyma",
        "every day at 9:00, 5 more times, then it stops by itself",
    ):
        assert z_pola(tekst, "Europe/Warsaw", stara) == stara, tekst
    dawna = Pora(CODZIENNIE, 9, do="2026-12-01")
    assert z_pola("codziennie o 10:00, zakończone", "Europe/Warsaw", dawna) == replace(dawna, godzina=10)
    assert z_pola("every day at 10:00, finished", "Europe/Warsaw", dawna) == replace(dawna, godzina=10)
    assert z_pola("codziennie o 10:00", "Europe/Warsaw", dawna) == Pora(CODZIENNIE, 10)


@pytest.mark.parametrize(
    "slowa", ["codziennie o 9 do świąt wysyłaj mi raport", "codziennie o 9 do końca ferii wysyłaj mi raport"]
)
@pytest.mark.parametrize("pola", [{}, {"do_kiedy": "do świąt"}])
def test_koniec_bez_daty_prosi_o_date_w_osobnym_polu(zegar, slowa, pola):
    tekst = _odmowa(slowa, kiedy="codziennie o 9", **pola)
    assert "polem do_kiedy: RRRR-MM-DD" in tekst and rutyny.lista() == []
    _ok(slowa, kiedy="codziennie o 9", do_kiedy="2026-12-23")
    assert _pora().do == "2026-12-23"
