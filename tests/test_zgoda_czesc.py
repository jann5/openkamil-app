"""„przywróć zgody” oddaje tylko to, co osoba nazwała. Słowo, którego program nie zna, nigdy nie znaczy „wszystko”."""

from __future__ import annotations

from dataclasses import replace

import pytest

from openkamil import narzedzia, rutyny, zgoda_czesc, zgoda_powrot
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.rozmowa.model import Miejsce
from tests.test_rutyny import swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, C, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zakres_wpis import rozmowa
from tests.test_zgoda_mowi_prawde import RODZAJE, bez_pytania, komputer, sam, zgodz  # noqa: F401

W = frozenset({"slack_wpis"})
R = zgoda_czesc.Rzecz
COFNIETE = [
    R(1, opis="pisać na Slacku; odbiorcy: #social", nazwa="pisać na Slacku; odbiorcy: #social",
      slowa="nie pytaj mnie o wpisy na #social, notatki i pliki", rodzaje=W, odbiorcy=frozenset({"slack:T1:#social"})),
    R(2, opis="zapisywać notatki", nazwa="zapisywać notatki\nsave notes", slowa="wpisy na #social, notatki i pliki"),
    R(3, opis="zmieniać pliki", nazwa="zmieniać pliki\nchange files", slowa="wpisy na #social, notatki i pliki"),
    R(4, opis="wysyłać maile; odbiorcy: ala@firma.pl", nazwa="wysyłać maile\nsend emails",
      rodzaje=frozenset({"mail"}), odbiorcy=frozenset({"mail:ala@firma.pl"})),
    R(5, 7, opis="pisać (zadanie „kawa”)", nazwa="pisać na Slacku (zadanie „kawa”)", slowa="wpis o kawie", rodzaje=W),
    R(None, 8, opis="stałe zadanie „kwiaty”", nazwa="kwiaty", slowa="podlej kwiaty", rodzaje=W),
    R(6, 9, opis="klikać (zadanie „okna”)", nazwa="klikać na stronie (zadanie „okna”)", slowa="formularz o oknach",
      odbiorcy=frozenset({"strona:firma.example"})),
]  # fmt: skip


def wybrane(tekst: str) -> tuple[object, list[str]]:
    w = zgoda_czesc.wybierz(tekst, COFNIETE)
    return "wszystko" if w.wszystko else {x.zgoda or f"zadanie {x.zadanie}" for x in w.rzeczy}, w.nieznane


@pytest.mark.parametrize(
    "tekst",
    [
        "przywróć zgody",
        "Przywróć mi, proszę, wszystkie moje poprzednie zgody",
        "przywróć zgody, bo to była pomyłka",
        "restore my previous permissions",
        "give me back the previous consents, please",
    ],
)
def test_prosba_bez_zawezenia_to_wszystko(tekst):
    assert wybrane(tekst) == ("wszystko", [])


@pytest.mark.parametrize(
    ("tekst", "co"),
    [
        ("Przywróć zgody zadaniom o kawie, kwiatach i oknach.", {5, "zadanie 8", 6}),
        ("przywróć zgody stałym zadaniom", {5, "zadanie 8", 6}),
        ("przywróć zgodę na wpisy", {1}),
        ("przywróć zgody na wpisy", {1, 5, "zadanie 8"}),
        ("przywróć zgodę na notatki", {2}),
        ("oddaj mi zgody na notatki i pliki", {2, 3}),
        ("przywróć wszystkie zgody na pliki", {3}),
        ("przywróć zgodę na maile do ala@firma.pl", {4}),
        ("przywróć zgodę na firma.example", {6}),
        ("przywróć zgodę na #social", {1}),
        ("przywróć zgodę nr 4 i nr 2", {4, 2}),
        ("przywróć zgodę dla zadania nr 8", {"zadanie 8"}),
        ("przywróć zgody oprócz maili", {1, 2, 3, 5, "zadanie 8", 6}),
        ("przywróć zgody poza zadaniem o kawie", {1, 2, 3, 4, "zadanie 8", 6}),
        ("restore permission for notes", {2}),
        ("restore all my permissions except emails", {1, 2, 3, 5, "zadanie 8", 6}),
    ],
)
def test_wraca_tylko_to_co_nazwane(tekst, co):
    assert wybrane(tekst) == (co, [])


@pytest.mark.parametrize(
    ("tekst", "co", "nieznane"),
    [
        ("przywróć zgodę księgowej", set(), ["księgowej"]),
        ("przywróć zgodę na HR", set(), ["HR"]),
        ("przywróć zgody na wpisy i zakupy", {1, 5, "zadanie 8"}, ["zakupy"]),
        ("restore permissions for the coffee task", set(), ["coffee"]),
        ("przywróć zgody oprócz zakupów", set(), ["zakupów"]),
        ("przywróć zgodę nr 99", set(), ["nr 99"]),
        ("przywróć zgodę", set(), ["przywróć zgodę"]),  # jedną, a nie wiadomo którą
    ],
)
def test_nieznane_slowo_nigdy_nie_znaczy_wszystko(tekst, co, nieznane):
    assert wybrane(tekst) == (co, nieznane)


# --- na prawdziwych zgodach -------------------------------------------------------------------------------------------
TEMATY = {"kawa": "o kawie", "kwiaty": "o kwiatach", "okna": "o oknach", "parking": "o parkingu"}


def czynne() -> set[str]:
    with sesja() as s:
        return {
            (rutyny.jedna(int(z.rutyna)) or {})["nazwa"] if z.rutyna else z.opis.split()[0]
            for z in s.query(ZgodaStala)
            if z.cofnieto is None
        }


@pytest.fixture
def zgody_zadan():
    """Cztery stałe zadania z własną zgodą i ogólne zgody na każdy rodzaj rzeczy."""
    for nazwa, o_czym in TEMATY.items():
        slowa = f"codziennie o 9 wrzucaj na <#{C}|social> wpis {o_czym}, bez pytania"
        id_ = zaloz(rutyny.Gdzie("slack", "T1", C, False), nazwa=nazwa, slowa=slowa)
        p = rozmowa(slowa)
        wynik, blad = narzedzia.wywolaj(
            p,
            "zadanie_zgoda",
            {"cytat": slowa, "dzialania": ["slack_napisz"], "komu": [f"<#{C}>"], "stale_zadanie": id_},
        )
        assert not blad, wynik
    for r in RODZAJE:
        slowa = bez_pytania(r)
        zgodz(rozmowa(slowa), r, slowa, na_stale=True)
    assert all(map(sam, RODZAJE)) and set(TEMATY) <= czynne()


def powiedz(tekst: str, *wczesniej: str, rozmowa_="1800.5") -> tuple[narzedzia.Praca, str]:
    p = replace(rozmowa(tekst, wczesniejsze=wczesniej), miejsce=Miejsce("slack", "T1", C, rozmowa_))
    return p, narzedzia._cofnij_slowami(p, tekst)


def test_zdanie_z_proby_wlacza_tylko_trzy_nazwane_zadania(zgody_zadan):
    powiedz("zawsze pytaj")
    assert not any(map(sam, RODZAJE)) and not czynne()
    _, t = powiedz("Przywróć zgody zadaniom o kawie, kwiatach i oknach.", "zawsze pytaj")
    assert czynne() == {"kawa", "kwiaty", "okna"} and not any(map(sam, RODZAJE))
    assert "parking" in t.split("Dalej cofnięte")[1]
    # reszta dalej da się przywrócić jednym zdaniem
    powiedz("a teraz przywróć zgody")
    assert set(TEMATY) <= czynne() and all(map(sam, RODZAJE))


@pytest.mark.parametrize("rodzaj", list(RODZAJE))
def test_jeden_rodzaj_narzedzia_wraca_bez_pozostalych(zgody_zadan, rodzaj):
    czym = {"wpis": "wpisy", "mail": "maile", "notatka": "notatki", "kalendarz": "kalendarz", "plik": "pliki"}
    powiedz("zawsze pytaj")
    powiedz(f"przywróć zgodę na {czym[rodzaj]}", "zawsze pytaj")
    assert [r for r in RODZAJE if sam(r)] == [rodzaj] and not czynne() & set(TEMATY)


def test_czesciowy_powrot_w_tym_samym_watku_nie_wlacza_reszty(zgody_zadan):
    dawne = ("zawsze pytaj", "wpisy i notatki rób bez pytania")
    powiedz("zawsze pytaj")
    p, _ = powiedz("przywróć zgodę na notatki", *dawne)
    assert sam("notatka", p=p) and not sam("wpis", p=p)


def test_nieznana_czesc_nic_nie_wlacza_i_daje_liste(zgody_zadan):
    powiedz("zawsze pytaj")
    p, t = powiedz("przywróć zgodę księgowej", "zawsze pytaj")
    assert not czynne() and "księgowej" in t and "kawa" in t and "zgoda nr" in t
    a = {"cytat": "przywróć zgodę księgowej", "przywroc": True}
    wynik, _ = narzedzia.wywolaj(p, "zgoda_cofnij", a)  # model bez numerów też nie włączy wszystkiego
    assert "księgowej" in wynik and not czynne()
    z = zgoda_powrot.ostatnie(p.zlecajacy)
    wynik, blad = narzedzia.wywolaj(p, "zgoda_cofnij", a | {"numery": sorted(z.zgody), "zadania": sorted(z.zadania)})
    assert blad and not czynne()
    p, _ = powiedz("kawa i parking", "przywróć zgodę księgowej", "zawsze pytaj")  # odpowiedź na pytanie „które?”
    wynik, blad = narzedzia.wywolaj(p, "zgoda_cofnij", {"cytat": "kawa i parking", "przywroc": True})
    assert not blad and czynne() == {"kawa", "parking"}, wynik


def test_model_nie_odda_wiecej_niz_nazwano(zgody_zadan):
    powiedz("zawsze pytaj")
    tekst = "przywróć zgody zadaniom o kawie i oknach"
    p = rozmowa(tekst)
    z = zgoda_powrot.ostatnie(p.zlecajacy)
    wynik, blad = narzedzia.wywolaj(
        p, "zgoda_cofnij", {"cytat": tekst, "przywroc": True, "numery": sorted(z.zgody)[:3]}
    )
    assert blad and "parking" not in czynne() and "kwiaty" not in czynne(), wynik


def test_drugie_takie_samo_zawsze_pytaj_to_osobne_cofniecie(zgody_zadan):
    powiedz("zawsze pytaj", rozmowa_="1800.1")
    slowa = bez_pytania("notatka")
    zgodz(rozmowa(slowa), "notatka", slowa, na_stale=True)
    powiedz("zawsze pytaj", rozmowa_="1800.2")
    powiedz("przywróć zgody", rozmowa_="1800.2")
    assert [r for r in RODZAJE if sam(r)] == ["notatka"] and not czynne() & set(TEMATY)


def test_cofniecie_jednego_rodzaju_wraca_jedna_prosba(zgody_zadan):
    """„Zawsze pytaj” po zdaniu o notatkach cofa notatki, a pozostałe zgody zaczynają o nie pytać: to jedna decyzja."""
    dawne = ("zawsze pytaj", "wpisy i notatki rób bez pytania")
    powiedz(*dawne)
    assert not sam("notatka") and sam("wpis")
    p, t = powiedz("przywróć zgodę na notatki", *dawne)
    assert sam("notatka", p=p) and zgoda_powrot.ostatnie(p.zlecajacy) is None, t
