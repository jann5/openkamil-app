"""Zgoda na stałe zadanie po cofnięciu: powstaje, treść zadania jej nie przeczy, a gdy jej nie ma, narzędzia mówią to
wprost i podają dalszą drogę."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from openkamil import narzedzia, rutyny, szkice, zakres, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZgodaStala
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, C, zespol  # noqa: F401
from tests.test_zakres_wpis import rozmowa, zgodz
from tests.test_zgoda_slowami_w_zadaniu import bieg, napisz, prywatne, wpisy  # noqa: F401

PYTAJ = f"Wpis przygotuj na <#{C}> (slack_napisz z najpierw_pokaz=true)."
PRZYPADKI = pytest.mark.parametrize(
    ("slowa", "cofniecie", "zdanie", "tak"),
    [
        (
            f"codziennie o 9 napisz na <#{C}>: kawa gotowa",
            "od teraz nie wrzucaj wpisów o kawie bez pytania mnie",
            "Wpis o kawie nigdy nie idzie bez zatwierdzenia tej osoby, także gdy istnieje ogólna zgoda na #social.",
            "nie pytaj mnie o wpisy o kawie",
        ),
        (
            f"every day at 9 post to <#{C}>: coffee is ready",
            "from now on don’t post about coffee without asking me first",
            "Never post about coffee without this person’s approval.",
            "don’t ask me about the coffee posts",
        ),
        (
            f"codziennie o 9 napisz na <#{C}>: kawa gotowa",
            "od teraz pytaj mnie przed każdym wpisem o kawie",
            "Najpierw pokaż osobie wpis i czekaj na jej zgodę.",
            "wpis o kawie możesz znowu wrzucać sam",
        ),
    ],
    ids=["pl", "en", "pl-sam"],
)


def cofniete(slowa: str, cofniecie: str, zdanie: str) -> int:
    """Zadanie, które osoba założyła, a potem kazała przy nim pytać: nowa treść i nowe zapisane słowa."""
    id_ = prywatne(slowa, f"Napisz na <#{C}>: „kawa gotowa”.")
    t, _ = zrob(
        rozmowa(cofniecie), "rutyna_zmien", akcja="zmien", numer=id_, prosba=cofniecie, tresc=f"{PYTAJ} {zdanie}"
    )
    assert "Zmienione" in t
    return id_


def z_zadania(id_: int) -> narzedzia.Praca:
    p = bieg(id_)
    p.zlecenie = f"z{id_}"
    with sesja() as s:
        p.slowa = (rutyny.slowa(s, id_),)  # tak samo robi zegar
    return p


def lista(p: narzedzia.Praca) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie("zgody_lista", p=p), {})


# --- zgoda powstaje ----------------------------------------------------------------------------------------------------
@PRZYPADKI
@pytest.mark.parametrize("komu", [(), (f"<#{C}>",), ("#social",)], ids=["bez", "numer", "nazwa"])
def test_po_cofnieciu_te_same_slowa_daja_zgode(wpisy, slowa, cofniecie, zdanie, tak, komu):  # noqa: F811
    id_ = cofniete(slowa, cofniecie, zdanie)
    t = zgodz(rozmowa(tak), tak, id_, komu=komu)
    assert "Zapisane, zgoda nr" in t
    p = z_zadania(id_)
    napisz(p, "kawa gotowa")
    assert wpisy == ["kawa gotowa"] and p.szkice == []


def test_po_zgodzie_kolejne_cofniecie_i_zgoda_dalej_dzialaja(wpisy):  # noqa: F811
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    for n in range(2):
        assert "Zapisane, zgoda nr" in zgodz(
            rozmowa("nie pytaj mnie o wpisy o kawie"), "nie pytaj mnie o wpisy o kawie", id_, komu=()
        )
        zrob(rozmowa("znowu pytaj"), "zadanie_zgoda", zatrzymaj=True, numer=zakres.dla_rutyny(id_).id)
        p = z_zadania(id_)
        napisz(p, "kawa gotowa")
        assert wpisy == [] and len(p.szkice) == 1, n


@pytest.mark.parametrize("gdzie", ["to zadanie", "wszedzie"])
@pytest.mark.parametrize("cytat", ["wpisy na kanał wrzucaj sam", "nie pytaj mnie o wpisy o parkingu"])
def test_zgoda_na_temat_znosi_wczesniejsze_pytaj_o_ten_temat(wpisy, gdzie, cytat):  # noqa: F811
    """Cofnięcie jednego tematu zostawia zgodę z wyjątkiem („pytaj o parking”). Nowa zgoda na ten temat go znosi."""
    tak = "nie pytaj mnie o wpisy o parkingu"
    id_ = prywatne(
        f"codziennie o 9 napisz na <#{C}>: parking, 5 wolnych miejsc", f"Napisz na <#{C}>: „parking, 5 wolnych miejsc”."
    )
    if gdzie == "to zadanie":
        zgodz(rozmowa(cytat), cytat, id_)
    else:
        zgodz(rozmowa(cytat), cytat, None, na_stale=True)
        zgody.udziel(zgody.Dzialanie(ANIA, zgody.SLACK_WPIS, (f"slack:T1:{C}",), "wpisy"), zgody.Przycisk(ANIA))
    with sesja() as s:
        for z in s.scalars(select(ZgodaStala)):
            z.klasy = '["pytaj_o:parkingu"]'
    p = z_zadania(id_)
    napisz(p, "parking, 5 wolnych miejsc")
    assert wpisy == [] and len(p.szkice) == 1
    if gdzie == "to zadanie":  # słowa bez tematu niczego nie znoszą, a wynik mówi, o co dalej pyta
        t = zgodz(rozmowa("nie pytaj mnie o te wpisy"), "nie pytaj mnie o te wpisy", id_, komu=())
        assert (
            "dalej pytasz" in t and "parkingu" in t and "dalej pyta o: parkingu" in lista(rozmowa("na co masz zgodę?"))
        )
        napisz(p := z_zadania(id_), "parking, 5 wolnych miejsc")
        assert wpisy == [] and p.szkice
    t = zgodz(rozmowa(tak), tak, id_, komu=())
    assert "Zapisane, zgoda nr" in t and "dalej pytasz" not in t
    p = z_zadania(id_)
    napisz(p, "parking, 5 wolnych miejsc")
    assert wpisy == ["parking, 5 wolnych miejsc"]


def test_miejsce_pamieta_takze_dawna_zgoda_zadania(wpisy):  # noqa: F811
    """Zadania zmienione przed tą wersją: słów z kanałem już nie ma, ale jest cofnięta zgoda na to miejsce."""
    tak = "nie pytaj mnie o wpisy o kawie"
    id_ = prywatne("zrób to codziennie", f"Napisz na <#{C}>: „kawa gotowa”.")
    dla_zadania = f"w tym zadaniu wpisy na <#{C}> wrzucaj sam"
    zgodz(rozmowa(dla_zadania), dla_zadania, id_)
    zrob(rozmowa("znowu pytaj"), "zadanie_zgoda", zatrzymaj=True, numer=zakres.dla_rutyny(id_).id)
    with sesja() as s:  # numer usuniętego zadania dostaje nowe: zgody poprzedniego go nie dotyczą
        s.get(rutyny.Rutyna, id_).utworzono = datetime.now(UTC) + timedelta(minutes=1)
    assert "powiedz, do kogo" in zgodz(rozmowa(tak), tak, id_, komu=())
    with sesja() as s:
        s.get(rutyny.Rutyna, id_).utworzono = datetime.now(UTC) - timedelta(minutes=1)
    assert "Zapisane, zgoda nr" in zgodz(rozmowa(tak), tak, id_, komu=())


def test_kanal_ktorego_osoba_nie_podala_albo_nie_ma_go_w_zadaniu_nie_wchodzi(wpisy):  # noqa: F811
    tak = "nie pytaj mnie o te wpisy"
    obcy = prywatne("codziennie o 9 zrób raport", f"Zrób raport i wrzuć go na <#{C}>.")
    assert "powiedz, do kogo" in zgodz(rozmowa(tak), tak, obcy, komu=())
    id_ = prywatne(f"codziennie o 9 napisz na <#{C}>: kawa gotowa", f"Napisz na <#{C}>: „kawa gotowa”.")
    zmien = "zmień to: pisz na <#C0INNY0001>"
    zrob(
        rozmowa(zmien), "rutyna_zmien", akcja="zmien", numer=id_, prosba=zmien, tresc="Napisz na <#C0INNY0001>: „kawa”."
    )
    zgodz(rozmowa(tak), tak, id_, komu=())
    assert zakres.dla_rutyny(id_).odbiorcy == {"slack:T1:C0INNY0001"}


# --- treść zadania nie przeczy zgodzie ----------------------------------------------------------------------------------
@PRZYPADKI
def test_wynik_zgody_cytuje_zdanie_ktore_jej_przeczy(wpisy, slowa, cofniecie, zdanie, tak):  # noqa: F811
    id_ = cofniete(slowa, cofniecie, zdanie)
    p = rozmowa(tak)
    t = zgodz(p, tak, id_)
    assert "rutyna_zmien" in t and "najpierw_pokaz=true" in t and zdanie in t
    nota = zakres.nota(id_)
    assert zdanie in nota and "sprzed tej zgody" in nota
    # dalsza droga z wyniku działa: treść bez tego zdania, a zgoda zostaje
    w, _ = zrob(p, "rutyna_zmien", akcja="zmien", numer=id_, prosba=tak, tresc=f"Napisz na <#{C}>: „kawa gotowa”.")
    assert "Zmienione" in w and "sprzed tej zgody" not in zakres.nota(id_)
    b = z_zadania(id_)
    napisz(b, "kawa gotowa")
    assert wpisy == ["kawa gotowa"] and b.szkice == []


@pytest.mark.parametrize(
    "tresc",
    [
        "Napisz na <#{C}>: „kawa gotowa”.",
        "Napisz na <#{C}> bez pytania, ale oferty najpierw pokaż osobie.",
        "Napisz na <#{C}> „najpierw pokaż bilet, bez zgody nie wchodź”. Wrzucaj to sam, nie pytaj o zgodę.",
        "Post to <#{C}> without asking for approval.",
        "Najpierw sprawdź kalendarz, a potem zapytaj zespół na <#{C}>, kto przyjdzie.",
    ],
)
def test_wyjatek_i_zwykla_tresc_to_nie_sprzecznosc(wpisy, tresc):  # noqa: F811
    tak = f"wpisy na <#{C}> wrzucaj sam"
    id_ = prywatne("codziennie o 9", tresc.replace("{C}", C))
    assert "każe pytać" not in zgodz(rozmowa(tak), tak, id_)
    assert "sprzed tej zgody" not in zakres.nota(id_)


def test_nowsza_tresc_niz_zgoda_obowiazuje(wpisy):  # noqa: F811
    tak = f"wpisy na <#{C}> wrzucaj sam"
    id_ = prywatne("codziennie o 9", f"Napisz na <#{C}>: „kawa gotowa”.")
    zgodz(rozmowa(tak), tak, id_)
    rutyny.zmien(id_, tresc=f"Napisz na <#{C}>. Najpierw pokaż wpis osobie.")
    assert "sprzed tej zgody" not in zakres.nota(id_)


# --- gdy zgody nie ma, narzędzia mówią to wprost -------------------------------------------------------------------------
def test_lista_zgod_mowi_gdzie_dziala_zgoda_i_co_dalej_pyta(wpisy):  # noqa: F811
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    inne = prywatne(f"codziennie o 8 napisz na <#{C}>: dzień dobry", f"Napisz na <#{C}>: „dzień dobry”.")
    zgodz(rozmowa("nie pytaj mnie o te wpisy"), "nie pytaj mnie o te wpisy", inne)
    t = lista(rozmowa("nie pytaj mnie o wpisy o kawie"))
    z = next(w for w in t.splitlines() if w.startswith(f"- nr {zakres.dla_rutyny(inne).id}:"))
    assert f"tylko stałe zadanie nr {inne}" in z
    dalej = t.split("dalej pyta", 1)[1]
    assert f"nr {id_} „" in dalej and f"nr {inne} „" not in dalej
    assert "zadanie_zgoda" in dalej and "stale_zadanie" in dalej
    assert "Zgody nie zapiszesz sam" not in t
    zgodz(rozmowa("nie pytaj mnie o wpisy o kawie"), "nie pytaj mnie o wpisy o kawie", id_)
    assert "dalej pyta" not in lista(rozmowa("na co masz zgodę?"))


@pytest.mark.parametrize(
    "tak", ["nie pytaj mnie o wpisy o kawie", "don’t ask me about the coffee posts", "ok, wrzuć to"]
)
def test_zatwierdzenie_karty_to_nie_zgoda_na_kolejne(wpisy, tak):  # noqa: F811
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    b = z_zadania(id_)
    napisz(b, "kawa gotowa")
    p = rozmowa(tak)
    p.start = datetime.now(UTC) + timedelta(seconds=1)
    t, _ = zrob(p, "szkice_zatwierdz", szkice=b.szkice, zgoda_czlowieka=tak)
    assert wpisy == ["kawa gotowa"] and szkice.szkic(b.szkice[0]).stan != szkice.CZEKA
    o_zgodzie = "nie zapisała się" in t and f"stale_zadanie={id_}" in t and "zadanie_zgoda" in t
    assert o_zgodzie is (tak != "ok, wrzuć to")


def test_zatwierdzenie_przy_zapisanej_zgodzie_nic_nie_dopowiada(wpisy):  # noqa: F811
    tak = "nie pytaj mnie o wpisy o kawie"
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    b = z_zadania(id_)
    napisz(b, "kawa gotowa")
    p = rozmowa(tak)
    zgodz(p, tak, id_)
    p.start = datetime.now(UTC) + timedelta(seconds=1)
    assert "nie zapisała się" not in zrob(p, "szkice_zatwierdz", szkice=b.szkice, zgoda_czlowieka=tak)[0]


def test_notatka_to_nie_zgoda(wpisy):  # noqa: F811
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    tak = "nie pytaj mnie o wpisy o kawie"
    fakt = {"tekst": "Wpisy o kawie na #social idą bez pytania tej osoby.", "zakres": "osoba"}
    p = rozmowa(tak)
    t, _ = zrob(p, "pamiec_zapisz", **fakt)
    assert "Nie zapisano, bo to zgoda" in t and "zadanie_zgoda" in t
    zgodz(p, tak, id_)
    assert "nie powstała" not in zrob(p, "pamiec_zapisz", **fakt)[0]
    assert "nie powstała" not in zrob(p, "pamiec_zapisz", tekst="Wpisy o kawie na #social idą samodzielnie.")[0]
    zwykla = rozmowa("zapamiętaj, że kawę pijemy o 9")
    assert "nie powstała" not in zrob(zwykla, "pamiec_zapisz", tekst="Zespół pije kawę o 9.")[0]


def test_usuniecie_zadania_sprzata_zapisy(wpisy):  # noqa: F811
    id_ = cofniete(*PRZYPADKI.args[1][0][:3])
    zgodz(rozmowa("nie pytaj mnie o wpisy o kawie"), "nie pytaj mnie o wpisy o kawie", id_)
    rutyny.usun(id_)
    with sesja() as s:
        assert not [k for k in ("rutyna_miejsca", "rutyna_zgoda", "rutyna_slowa") if s.get(Meta, f"{k}:{id_}")]


@pytest.mark.parametrize(
    ("slowa", "od_razu"),
    [
        ("Zrób tabelę na {k}", False),
        ("Wyślij dziś raport na {k}", False),
        ("Post the report to {k} today", False),
        ("codziennie o 9 napisz na {k}: kawa gotowa", True),
        ("wrzucaj to na {k} bez pytania", True),
    ],
)
def test_jednorazowe_zlecenie_nie_jest_zgoda_na_kazdy_przebieg(wpisy, slowa, od_razu):  # noqa: F811
    """Zadanie wysyła co dzień, a osoba zleciła tylko jedną rzecz obok. O resztę pyta jedna karta."""
    id_ = prywatne(f"codziennie o 9 napisz na <#{C}>: kawa gotowa", f"Napisz na <#{C}>: „kawa gotowa”.")
    slowa = slowa.format(k=f"<#{C}>")
    t = zgodz(rozmowa(slowa), slowa, id_)
    assert ("Zapisane" in t) is od_razu and ("stoi karta" in t) is not od_razu, t
    assert bool(zakres.dla_rutyny(id_)) is od_razu
