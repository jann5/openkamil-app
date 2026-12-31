"""„możesz to znowu wrzucać sam” ma znaczyć to samo co zgoda z zakładania i z karty, a cofnięcie wygrywa z każdą.
Liczby z osobnych wysyłek idą do osoby, nigdy do wpisu na kanale."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil import narzedzia, rutyny, zakres, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.db.modele import DzialanieBezPytania, Meta, Rutyna
from openkamil.jezyk_okna import po_angielsku
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import przebieg, wpis_na_kanal, zgody_rutyn
from tests.test_rutyny import rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil, zrob  # noqa: F401
from tests.test_wpis_na_kanal import ANIA, KANAL, C, czytaj, karta, kliknij, zadanie, zespol  # noqa: F401

ZWYKLY = "Dziś ustaliliśmy kolor plakatu."
PL = ("od teraz pytaj mnie przed każdym wpisem", "możesz znowu sam to wrzucać, nie musisz mnie pytać")
EN = ("ask me before each post", "you can post these on your own again, no need to ask me")
JEZYKI = pytest.mark.parametrize(("cofniecie", "zgoda"), [PL, EN], ids=["pl", "en"])


def rozmowa(*slowa: str, wczesniejsze: tuple[str, ...] = ()) -> narzedzia.Praca:
    """Rozmowa o zadaniu w wątku: nowa wiadomość, a po niej wcześniejsze z tego wątku."""
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="U_ANIA"),
        kto=ANIA,
        miejsce=Miejsce("slack", "T1", C, "1700.1"),
        slowa=(*slowa, *wczesniejsze),
    )
    p.wczesniejsze = wczesniejsze
    return p


def zgodz(p: narzedzia.Praca, cytat: str, id_: int | None, komu=(f"<#{C}>",), **a) -> str:
    pola = {"cytat": cytat, "dzialania": ["slack_napisz"], "komu": list(komu), **a}
    if id_ is not None:
        pola["stale_zadanie"] = id_
    return zrob(p, "zadanie_zgoda", **pola)[0]


def wpis(id_: int, tekst: str = ZWYKLY) -> zgody.Decyzja:
    return zgody.ocen(zgody_rutyn._wpis(id_, KANAL, "U_ANIA", False, tekst))


def na_kanale(zespol) -> list[str]:  # noqa: F811
    return zespol.kanal.w_rozmowie(C)


# --- jedna odpowiedź na „czy może pisać sam” --------------------------------------------------------------------------
@JEZYKI
def test_zgoda_slowami_po_cofnieciu_pisze_sama_a_nastepne_cofniecie_znow_pyta(zespol, cofniecie, zgoda):  # noqa: F811
    id_ = zadanie()
    zespol.gra(lambda p, _: ZWYKLY)
    dzien(zespol)
    assert na_kanale(zespol) == [ZWYKLY]

    narzedzia._cofnij_slowami(rozmowa(cofniecie))
    dzien(zespol, 1)
    assert len(na_kanale(zespol)) == 1 and len(zespol.karty) == 1

    odpowiedz = zgodz(rozmowa(zgoda, wczesniejsze=(cofniecie,)), zgoda, id_)
    assert "#social" in odpowiedz and wpis(id_).sam
    dzien(zespol, 2)
    assert len(na_kanale(zespol)) == 2 and len(zespol.karty) == 1

    narzedzia._cofnij_slowami(rozmowa(cofniecie, wczesniejsze=(zgoda,)))
    assert not wpis(id_).sam and zgody.lista(ANIA) == []
    dzien(zespol, 3)
    assert len(na_kanale(zespol)) == 2 and len(zespol.karty) == 2


@JEZYKI
def test_wlasny_kanal_zadania_bez_nazwy_w_slowach(zespol, cofniecie, zgoda):  # noqa: F811
    id_ = zadanie(zgoda=False)
    zgodz(rozmowa(zgoda), zgoda, id_, komu=("#social",))
    assert wpis(id_).sam


def test_cudzy_kanal_bez_nazwy_w_slowach_odpada(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    zgodz(rozmowa(PL[1]), PL[1], id_, komu=("#zarzad",))
    assert zgody.lista(ANIA) == [] and not wpis(id_).sam


def test_zgoda_ze_slow_dalej_pyta_o_oferte_i_dane_osobowe(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    odpowiedz = zgodz(rozmowa(PL[1]), PL[1], id_)
    assert "ofertę lub cenę" in odpowiedz and "dane osobowe" in odpowiedz
    assert wpis(id_, "Oferta: 1200 zł.").sam  # sama wzmianka o cenie
    assert not wpis(id_, "Zamawiamy 10 sztuk.").sam and not wpis(id_, "PESEL klienta: 44051401458").sam
    zespol.gra(czytaj("poczta_szukaj", "PESEL klienta: 44051401458"))
    dzien(zespol)
    assert na_kanale(zespol) == [] and len(zespol.karty) == 1


def test_zgoda_ze_slow_nie_obejmuje_innego_zadania_ani_kanalu(zespol):  # noqa: F811
    id_, inne = zadanie(zgoda=False), zadanie(zgoda=False)
    zgodz(rozmowa(PL[1]), PL[1], id_)
    assert wpis(id_).sam and not wpis(inne).sam
    assert not zgody.ocen(zgody_rutyn._wpis(id_, replace(KANAL, rozmowa="C0INNY0001"), "U_ANIA", False, ZWYKLY)).sam


def test_zgoda_na_co_innego_nie_puszcza_wpisu_i_mowi_to_od_razu(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    slowa = "wysyłaj podsumowanie do ola@firma.pl bez pytania"
    odpowiedz = zgodz(rozmowa(slowa), slowa, id_, komu=("ola@firma.pl",), dzialania=["poczta_wyslij"])
    assert not wpis(id_).sam and "ta zgoda go nie obejmuje" in odpowiedz


@JEZYKI
def test_przycisk_i_slowa_naraz_jedno_cofniecie_cofa_obie(zespol, cofniecie, zgoda):  # noqa: F811
    id_ = zadanie(zgoda=False)
    zespol.gra(lambda p, _: ZWYKLY)
    dzien(zespol)
    kliknij(karta(zespol), wpis_na_kanal.ZAWSZE)
    zgodz(rozmowa(zgoda), zgoda, id_)
    assert len(zgody.lista(ANIA)) == 2
    assert zgody.cofnij(zgody.lista(ANIA)[0].id, ANIA)
    assert zgody.lista(ANIA) == [] and not wpis(id_).sam


def test_zatrzymaj_z_numerem_zgody_z_zakladania(zespol):  # noqa: F811
    id_ = zadanie()
    p = rozmowa("zatrzymaj wpisy z tego zadania")
    odpowiedz, _ = zrob(p, "zadanie_zgoda", zatrzymaj=True)
    (z,) = zgody.lista(ANIA)
    assert f"nr {z.id}" in odpowiedz
    assert "Zatrzymane" in zrob(p, "zadanie_zgoda", zatrzymaj=True, numer=z.id)[0] and not wpis(id_).sam


# --- stare słowa nie dają zgody od nowa -------------------------------------------------------------------------------
@JEZYKI
def test_slowa_sprzed_cofniecia_nie_wystarcza(zespol, cofniecie, zgoda):  # noqa: F811
    id_ = zadanie()
    narzedzia._cofnij_slowami(rozmowa(cofniecie))
    odpowiedz = zgodz(rozmowa("przesuń to na 10:56", wczesniejsze=(cofniecie, zgoda)), zgoda, id_)
    assert zgody.lista(ANIA) == [] and "cytat:" in odpowiedz
    assert not wpis(id_).sam


@pytest.mark.parametrize("cytat", ["przesuń to na 10:56", "move it to 10:56"])
def test_zwykle_polecenie_po_cofnieciu_to_nie_zgoda(zespol, cytat):  # noqa: F811
    id_ = zadanie()
    narzedzia._cofnij_slowami(rozmowa(PL[0]))
    odpowiedz = zgodz(rozmowa(cytat, wczesniejsze=(PL[0],)), cytat, id_)
    assert zgody.lista(ANIA) == [] and "karcie" in odpowiedz


@pytest.mark.parametrize(
    ("tekst", "tak"),
    [
        ("wrzucaj je sama", True),
        ("wysyłaj to automatycznie", True),
        ("Go ahead and publish them yourself from now on", True),
        ("stop asking me about these posts", True),
        ("post them without asking again", True),
        ("nie wrzucaj tego sam", False),
        ("don't post these on your own", False),
        ("never post without asking me", False),
        ("send the same report", False),
        ("wyślij to samo do Ani", False),
        ("przesuń na 10:56", False),
    ],
)
def test_czy_osoba_mowi_ze_kamil_ma_to_robic_sam(tekst, tak):
    assert zakres_wpis.samodzielnie(tekst) is tak


# --- liczby -----------------------------------------------------------------------------------------------------------
def osobna_wysylka(id_: int) -> None:
    z = zakres.dla_rutyny(id_)
    with sesja() as s:
        s.add(
            DzialanieBezPytania(
                zgoda=z.id,
                kto=ANIA,
                rodzaj=zgody.MAIL,
                narzedzie="poczta_wyslij",
                odbiorcy='["mail:ola@firma.pl"]',
                rutyna=str(id_),
                wynik="wysłane",
                tytul="Raport",
                powod="zgoda",
            )
        )


def test_zadanie_na_kanal_nie_dostaje_polecenia_o_liczbach(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    zgodz(rozmowa(PL[1]), PL[1], id_)
    zespol.gra(lambda p, _: ZWYKLY)
    dzien(zespol)
    assert (
        "jednym zdaniu liczby" not in zespol.polecenia[0] and przebieg.PODSUMOWANIE_POZNIEJ not in zespol.polecenia[0]
    )
    assert na_kanale(zespol) == [ZWYKLY]
    assert zespol.kanal.w_rozmowie("U_ANIA") == []  # nic nie poszło osobno, więc nie ma o czym pisać


@pytest.mark.parametrize(
    ("zalozenie", "zgoda", "zdanie"),
    [
        ("codziennie o 9 wrzucaj tu krótko, co dziś ustaliliśmy", PL[1], "wysłałem dziś osobno 1, od początku 1"),
        ("every day at 9 post here what we agreed on today", EN[1], "sent separately today: 1, since the start: 1"),
    ],
)
def test_liczby_osobnych_wysylek_ida_prywatnie(zespol, monkeypatch, zalozenie, zgoda, zdanie):  # noqa: F811
    # Liczby idą po ostatnim uruchomieniu dnia. Bez tego test puszczony między północą a 9:00 czeka na „dziś o 9:00”.
    wieczor = datetime.now(ZoneInfo("Europe/Warsaw")).replace(hour=21, minute=0)
    monkeypatch.setattr(rutyny, "_teraz", lambda: wieczor)
    id_ = zadanie(zgoda=False, slowa=zalozenie)
    slowa = f"{zgoda}. ola@firma.pl"
    zgodz(rozmowa(slowa), slowa, id_, komu=(f"<#{C}>", "ola@firma.pl"), dzialania=["slack_napisz", "poczta_wyslij"])

    def gra(p, _):
        osobna_wysylka(id_)
        return ZWYKLY

    zespol.gra(gra)
    dzien(zespol)
    assert "Odpowiedź czytają inni ludzie" in zespol.polecenia[0]
    assert na_kanale(zespol) == [ZWYKLY]
    (dm,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert zdanie in dm


@pytest.mark.parametrize(
    ("komu", "liczby"),
    [(("ola@firma.pl",), False), (("ola@firma.pl", "jan@firma.pl"), True), (("firma.pl",), True)],
    ids=["jeden", "dwoje", "cala-firma"],
)
def test_liczby_na_koncu_tylko_przy_wielu_odbiorcach(zespol, komu, liczby):  # noqa: F811
    """Przy jednym adresie albo kanale „dziś zrobione: 1” nic nie mówi: wystarczy zdanie, gdzie to poszło."""
    do = " i ".join(komu)
    id_ = zaloz(slowa=f"codziennie wysyłaj raport do {do}")
    slowa = f"wysyłaj raport do {do} bez pytania"
    zgodz(rozmowa(slowa), slowa, id_, komu=komu, dzialania=["poczta_wyslij"])
    nota = zakres.nota(id_)
    assert ("jednym zdaniu liczby" in nota) is liczby
    assert ("Wpis jest na #kanał" in nota) is not liczby


# --- zdanie przy zakładaniu -------------------------------------------------------------------------------------------
def test_zdanie_przy_zakladaniu_zna_zgode_z_tej_rozmowy(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    zgodz(rozmowa(PL[1]), PL[1], id_)
    p = rozmowa("ustaw to codziennie o 9")
    _, zdanie = zgody_rutyn.przy_zalozeniu(
        id_,
        p,
        kanal="slack",
        zespol="T1",
        rozmowa=C,
        prywatna=False,
        tresc="ustalenia",
        kiedy="codziennie o 9",
        co="wynik",
    )
    assert "bez pytania" in zdanie and "nie wyślę go sam" not in zdanie


def test_usuniete_zadanie_nie_ma_wyniku(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    with sesja() as s:
        s.delete(s.get(Rutyna, id_))
    assert zakres_wpis.wynik_zadania(id_) is None and not wpis(id_).sam


# --- człowiek widzi #social, nie kod kanału ---------------------------------------------------------------------------
OBCY = "C0NIEZNANY1"


def test_zgoda_slowami_mowi_nazwe_kanalu_a_nie_kod(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    slowa = f"wpisy na <#{C}> wrzucaj sam, nie musisz mnie pytać"
    wynik = zgodz(rozmowa(slowa), slowa, id_)
    assert "#social" in wynik and C not in wynik and "social (" not in wynik
    zgoda = next(z for z in zgody.lista(ANIA) if z.cytat)
    assert "#social" in zgoda.opis and C not in zgoda.opis
    assert wpis(id_).sam  # sama zgoda dalej zna ten kanał


def test_zgoda_zapisana_dawniej_z_kodem_tez_ma_nazwe(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    slowa = f"wpisy na <#{C}> wrzucaj sam, nie musisz mnie pytać"
    zgodz(rozmowa(slowa), slowa, id_)
    with sesja() as s:
        for z in s.query(zgody.ZgodaStala):
            z.opis = f"pisać na Slacku; odbiorcy: <#{C}>, <#{OBCY}>"
        s.commit()
    zgoda = next(z for z in zgody.lista(ANIA) if z.cytat)
    assert zgoda.opis == "pisać na Slacku; odbiorcy: #social, kanał na Slacku"


@pytest.mark.parametrize("en", [False, True])
def test_wiadomosc_o_nowej_zgodzie_mowi_nazwe_kanalu(zespol, en):  # noqa: F811
    id_ = zadanie(zgoda=False)
    slowa = f"wpisy na <#{C}> wrzucaj sam, nie musisz mnie pytać"
    zgodz(rozmowa(slowa), slowa, id_)
    with sesja() as s:
        w = next(z for z in s.query(zgody.ZgodaStala) if z.rodzaj == zakres.RODZAJ)
        w.opis = f"pisać na Slacku; odbiorcy: <#{C}>, wpisy o parkingu, także w innych rozmowach"
        m = s.get(Meta, f"{zakres.META}{w.id}")
        opis_en = f"post on Slack; recipients: <#{C}>, posts about parking" if en else ""
        m.wartosc = json.dumps({**json.loads(m.wartosc), "e": opis_en})
        s.flush()
        tekst = zakres.zdanie(zakres._wczytaj(s, w))
    assert "#social" in tekst and C not in tekst and tekst.startswith("From now on" if en else "Od teraz")


def test_bez_kodow_po_polsku_i_po_angielsku(zespol):  # noqa: F811
    from openkamil.jezyk_okna import z_przekladem

    t = slack_wpis.bez_kodow(ANIA, z_przekladem(f"na <#{C}> i <#{OBCY}>", f"to <#{C}> and <#{OBCY}>"))
    assert (str(t), t.en) == ("na #social i kanał na Slacku", "to #social and a Slack channel")
    assert slack_wpis.bez_kodow(ANIA, f"<#{C}> (to kanał <#{C}>)") == "#social"
    assert slack_wpis.bez_kodow(ANIA, "a < b, #social, <#x>") == "a < b, #social, <#x>"


def test_na_liscie_zgod_stoi_nazwa_zadania_a_nie_nasz_numer(zespol):  # noqa: F811
    id_ = zadanie(zgoda=False)
    osoba = zgody.Dzialanie(ANIA, zgody.SLACK_DM, (ANIA,), "Woda", rutyna=str(id_))
    zgody.udziel(osoba, zgody.Przycisk(ANIA))
    (z,) = zgody.lista(ANIA)
    assert z.opis.endswith(" (zadanie „ustalenia”)")
    assert po_angielsku(z.opis, podpis=True).endswith(" (task “ustalenia”)")
    with sesja() as s:
        s.delete(s.get(Rutyna, id_))
    assert "(rutyna" not in zgody.lista(ANIA)[0].opis
