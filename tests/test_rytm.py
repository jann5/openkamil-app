"""Powtarzana praca: stały rytm próśb człowieka i karta „Założyć stałe zadanie…?”. Dane fikcyjne."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import narzedzia, rutyny, szkice
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZdarzenieRozmowy
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import rytm
from openkamil.rutyny.pora import (
    CODZIENNIE,
    DNI_ROBOCZE,
    MIESIECZNIE,
    OSTATNI,
    TYGODNIOWO,
    Pora,
    rozpoznaj,
)
from tests.test_rutyny import WARSZAWA, rutyna, swiat  # noqa: F401
from tests.test_rutyny_slowami import ANIA, BOB, wywolaj, zegar  # noqa: F401

PROSBA = "Zrób raport sprzedaży dla zarządu z podziałem na klientów"
PODOBNA = "raport sprzedaży dla zarządu, podział na klientów poproszę"


def d(miesiac, dzien, godz=9, minuta=12):
    return datetime(2026, miesiac, dzien, godz - 1 if miesiac > 10 else godz - 2, minuta, tzinfo=UTC)


@pytest.mark.parametrize(
    ("chwile", "wynik"),
    [
        ([d(11, 30), d(12, 7, 9, 40), d(12, 14, 9, 5)], Pora(TYGODNIOWO, 9, 0, dni=(0,))),
        ([d(11, 30), d(12, 8), d(12, 14)], Pora(TYGODNIOWO, 9, 0, dni=(0,))),  # raz dzień później
        ([d(11, 5), d(12, 3), d(12, 14)], None),
        ([d(10, 1), d(11, 2), d(12, 1)], Pora(MIESIECZNIE, 9, 0, dzien=1)),
        ([d(9, 30), d(10, 31), d(11, 30)], Pora(MIESIECZNIE, 9, 0, dzien=OSTATNI)),
        ([d(12, 10), d(12, 11), d(12, 14), d(12, 15)], Pora(DNI_ROBOCZE, 9, 0)),  # przez weekend
        ([d(12, 11), d(12, 12), d(12, 13), d(12, 14)], Pora(CODZIENNIE, 9, 0)),
        ([d(12, 14), d(12, 14, 11), d(12, 14, 15)], None),  # trzy razy jednego dnia to nie rytm
        ([d(12, 7), d(12, 14)], None),
        ([], None),
    ],
)
def test_pora_z_dat(chwile, wynik):
    assert rytm.pora(chwile, WARSZAWA) == wynik
    if wynik is not None:  # Kamil podaje tę porę słowami, a karta musi ją zrozumieć tak samo
        assert rozpoznaj(wynik.opis()) == wynik


def test_proponuje_raz_gdy_rytm_widac_pierwszy_raz():
    pon = [d(11, 23), d(11, 30), d(12, 7)]
    assert rytm.nowy(pon[:2], pon[2], WARSZAWA) is not None
    assert rytm.nowy(pon, d(12, 14), WARSZAWA) is None  # było widać już tydzień temu
    # Ta prośba jest już w dzienniku; druga tego samego dnia nie proponuje jeszcze raz.
    assert rytm.nowy([*pon[:2], pon[2]], pon[2], WARSZAWA) is not None
    assert rytm.nowy([*pon[:2], pon[2], pon[2] + timedelta(hours=1)], pon[2] + timedelta(hours=1), WARSZAWA) is None


# --- z prośby w rozmowie ----------------------------------------------------------------------------------------------


def _w_dzienniku(kiedy, tekst, autor="U_ANIA"):
    with sesja() as s:
        nr = str(kiedy.timestamp())
        s.add(
            ZdarzenieRozmowy(
                kanal="slack",
                zespol="T1",
                rozmowa="C1",
                watek=nr,
                rodzaj="wiadomosc",
                wiadomosc=nr,
                autor=autor,
                tekst=tekst,
                zapisano=kiedy,
            )
        )


def _co_tydzien(teraz, n=2, tekst=PODOBNA, **k):
    for i in range(1, n + 1):
        _w_dzienniku(teraz - timedelta(days=7 * i), tekst, **k)


def _z_prosby(tekst=PROSBA, watek="9.1", autor="U_ANIA"):
    m = Miejsce("slack", "T1", "C1", watek)
    return rytm.z_prosby(tekst, miejsce=m, autor=autor, w_oknie=False, strefa=lambda: WARSZAWA)


def test_trzeci_tydzien_z_rzedu_widac_rytm(zegar):  # noqa: F811
    _co_tydzien(rutyny._teraz())
    p = _z_prosby()
    assert p is not None and p.rodzaj == TYGODNIOWO
    assert _z_prosby(watek="") is None  # uruchomienie stałego zadania to nie prośba człowieka
    assert _z_prosby(autor="U_BOB") is None  # cudze prośby się nie liczą
    assert _z_prosby("Wyślij ofertę na logo Piekarni Złoty Kłos") is None
    assert _z_prosby(f"{PROSBA} w każdy poniedziałek o 9") is None  # sama podała stałą porę


def test_gdy_stale_zadanie_juz_jest_nie_proponuje(zegar):  # noqa: F811
    _co_tydzien(rutyny._teraz())
    id_ = rutyny.zaloz(
        wlasciciel="U_ANIA",
        gdzie=rutyny.Gdzie("slack", "T1", "D1", True),
        tresc="Przygotuj raport sprzedaży dla zarządu.",
        pora=Pora(TYGODNIOWO, dni=(0,)),
        nazwa="Raport sprzedaży",
        strefa=WARSZAWA,
    )
    assert _z_prosby() is None
    rutyny.wstrzymaj(id_)
    assert _z_prosby() is None  # sama je zatrzymała


def test_rytm_w_oknie_aplikacji(zegar):  # noqa: F811
    teraz = rutyny._teraz()
    with sesja() as s:
        for i, dane in enumerate(
            (
                json.dumps(
                    {"msgs": [{"id": 1, "kto": "ty", "tekst": PODOBNA}, {"id": 2, "kto": "kamil", "tekst": "ok"}]}
                ),
                json.dumps({"msgs": [{"id": 1, "kto": "ty", "tekst": PROSBA}]}),
            ),
            1,
        ):
            s.add(RozmowaAplikacji(id=f"z{i}", dane=dane, utworzono=teraz - timedelta(days=7 * i)))
        s.add(RozmowaAplikacji(id="zepsuta", dane="[1", utworzono=teraz - timedelta(days=3)))
        s.add(RozmowaAplikacji(id="pusta", dane="[]", utworzono=teraz - timedelta(days=3)))
    p = rytm.z_prosby(PROSBA, miejsce=None, autor=None, w_oknie=True, strefa=lambda: WARSZAWA)
    assert p is not None and p.rodzaj == TYGODNIOWO
    assert rytm.z_prosby(PROSBA, miejsce=None, autor=None, w_oknie=False, strefa=lambda: WARSZAWA) is None


# --- karta ------------------------------------------------------------------------------------------------------------


def _praca(rozmowa="D1", *, kto=ANIA, aplikacja=None):
    m = None if aplikacja is not None else Miejsce("slack", "T1", rozmowa, "1.1")
    _, p = narzedzia.otworz(Gdzie(kto, "slack:T1"), kto=kto, miejsce=m, slowa=(PROSBA,), aplikacja=aplikacja)
    p.rytm = Pora(TYGODNIOWO, 9, 0, dni=(0,))
    return p


@pytest.mark.parametrize("rozmowa", ["D1", "C1"])
def test_karta_w_rozmowie_a_zadanie_po_kliknieciu(zegar, rozmowa):  # noqa: F811
    zegar.kanal.rozmowa_prywatna = lambda osoba: "D1"
    p = _praca(rozmowa)
    wynik, blad = wywolaj(p, "rutyna_zaproponuj", tresc=PROSBA, kiedy=p.rytm.opis(), nazwa="Raport sprzedaży")
    assert not blad, wynik
    sz = szkice.szkic(p.szkice[0])
    assert "w poniedziałki o 9:00" in sz.podglad and "Tobie w prywatnej wiadomości" in sz.podglad
    assert "Prosisz o to regularnie" in sz.podglad and "w tle" not in sz.podglad
    assert rutyny.lista() == [] and not szkice.zatwierdz(sz.id, BOB).ok
    assert szkice.zatwierdz(sz.id, ANIA).ok
    ru = rutyna(rutyny.lista()[0]["id"])
    assert (ru.rozmowa, ru.prywatna, ru.wlasciciel) == ("D1", True, "U_ANIA")  # z kanału wynik też prywatnie


def test_karta_w_oknie_aplikacji(zegar):  # noqa: F811
    p = _praca(kto=WLASCICIEL, aplikacja="z9")
    wynik, blad = wywolaj(p, "rutyna_zaproponuj", tresc=PROSBA, kiedy=p.rytm.opis())
    assert not blad, wynik
    assert "w aplikacji OpenKamil" in szkice.szkic(p.szkice[0]).podglad
    assert szkice.zatwierdz(p.szkice[0], WLASCICIEL).ok and rutyny.lista()[0]["kanal"] == "aplikacja"


def test_bez_rytmu_karty_nie_ma(zegar):  # noqa: F811
    p = _praca()
    p.rytm = None
    wynik, blad = wywolaj(p, "rutyna_zaproponuj", tresc=PROSBA, kiedy="codziennie o 9")
    assert blad and "niedostępne" in wynik


# --- ta sama propozycja tylko raz ---------------------------------------------------------------------------------------


@pytest.fixture
def jedna_osoba(monkeypatch):
    """Ania to właścicielka Kamila: w aplikacji i w dwóch komunikatorach to ta sama osoba."""
    klucze = (WLASCICIEL, ANIA, "teams:T9:29:ania")
    monkeypatch.setattr(rytm.pamiec_md, "wlasciciel", lambda autor=None: [Gdzie(k, None) for k in klucze])
    monkeypatch.setattr(rytm.zgody, "_jest_wlascicielem", lambda kto: kto in klucze)


def _karta(p, tresc="Przygotuj zestawienie dla szefostwa.", **k):
    p.prosba_rytmu = PROSBA
    return wywolaj(p, "rutyna_zaproponuj", tresc=tresc, kiedy="co poniedziałek o 9", **k)


@pytest.mark.parametrize("los", ["czeka", "odrzucona", "zatwierdzona i usunięta"])
def test_propozycja_nie_wraca_w_zadnym_miejscu(zegar, jedna_osoba, los):  # noqa: F811
    p = _praca()
    assert not _karta(p)[1]  # opis Kamila nie ma wspólnych słów z prośbą, a karta i tak pamięta, o co chodziło
    if los == "odrzucona":
        assert szkice.odrzuc(p.szkice[0], ANIA).ok
    elif los != "czeka":
        assert szkice.zatwierdz(p.szkice[0], ANIA).ok
        rutyny.usun(rutyny.lista()[0]["id"])
    for kto in (WLASCICIEL, ANIA, "teams:T9:29:ania"):
        assert rytm.bylo(PODOBNA, kto)
        assert not rytm.bylo("Wyślij ofertę na logo Piekarni Złoty Kłos", kto)
    assert not rytm.bylo(PODOBNA, BOB)  # druga osoba nic jeszcze nie widziała
    _co_tydzien(rutyny._teraz())
    assert _z_prosby() is None
    # Dwa zlecenia naraz: drugie też nie dokłada karty, a Kamil wie, co zrobić dalej.
    drugie = _praca(kto=WLASCICIEL, aplikacja="z9")
    wynik, blad = _karta(drugie)
    assert blad and "rutyna_zaloz" in wynik and drugie.szkice == []


def test_stale_zadanie_z_innego_miejsca_tez_sie_liczy(zegar, jedna_osoba):  # noqa: F811
    from openkamil.rutyny import aplikacja

    rutyny.zaloz(
        wlasciciel=aplikacja.WLASCICIEL,
        gdzie=rutyny.Gdzie(aplikacja.KANAL, "", aplikacja.ROZMOWA, True),
        tresc="Przygotuj raport sprzedaży dla zarządu.",
        pora=Pora(TYGODNIOWO, dni=(0,)),
        nazwa="Raport sprzedaży",
        strefa=WARSZAWA,
    )
    assert rytm.ma_juz(PROSBA, ANIA) and rytm.ma_juz(PROSBA, "teams:T9:29:ania") and not rytm.ma_juz(PROSBA, BOB)


def test_popraw_na_karcie_daje_nowa_karte(zegar):  # noqa: F811
    from openkamil import uczenie, zgoda

    p = _praca()
    assert not _karta(p)[1]
    sz = szkice.szkic(p.szkice[0])
    szkice.odrzuc(sz.id, ANIA, "wolę o 8")
    tekst = zgoda.polecenie_poprawki(sz, "wolę o 8")
    assert uczenie.poprawka_karty(tekst, "rutyna_zaproponuj") and not uczenie.poprawka_karty(tekst, "dysk")
    nowa = _praca()
    nowa.rytm, nowa.poprawia_propozycje = None, True
    wynik, blad = wywolaj(nowa, "rutyna_zaproponuj", tresc="Przygotuj zestawienie.", kiedy="co poniedziałek o 8")
    assert not blad, wynik
    assert "8:00" in szkice.szkic(nowa.szkice[0]).podglad
    assert rytm.bylo(PROSBA, ANIA)


def test_jednorazowe_propozycje_z_pracy_w_tle_nie_sa_powtorka(zegar):  # noqa: F811
    for tresc, blad_ma_byc, kiedy in (
        ("Sprawdź, czy klient odpisał na ofertę.", False, "jutro o 10"),
        ("Sprawdź, czy klient odpisał na ofertę.", False, "jutro o 11"),
        ("Sprawdź, czy klient odpisał na ofertę.", False, "codziennie o 9"),
        ("Codziennie sprawdź, czy klient odpisał na ofertę.", True, "codziennie o 8"),
    ):
        p = _praca()
        p.miejsce, p.rytm = Miejsce("slack", "T1", "D1", ""), None
        wynik, blad = wywolaj(p, "rutyna_zaproponuj", tresc=tresc, kiedy=kiedy)
        assert blad is blad_ma_byc, wynik
