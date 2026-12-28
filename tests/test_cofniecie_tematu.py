"""„Nie pisz o parkingu bez pytania” cofa zgodę o parkingu, a zgoda innego stałego zadania zostaje."""

import json
from datetime import UTC, datetime

import pytest

from openkamil import cofniecie_o_czym, narzedzia, rutyny, zakres, zgoda_cofnij, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZgodaStala
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import CODZIENNIE, Pora
from openkamil.zgody import MAIL, SLACK_WPIS, Dzialanie, Przycisk, Slowa
from tests.test_zgody import baza  # noqa: F401

JAN, KANAL = "slack:T1:U1", "slack:T1:C0SOCIAL001"
O_PARKINGU = [
    "from now on don't post about parking without asking me first",
    "from now on ask me before posting about parking",
    "od teraz nie pisz o parkingu bez pytania mnie",
    "od teraz pytaj mnie przed wpisami o parkingu",
    "nie wrzucaj nic o parkingu na #social bez pytania",
]


def zadanie(nazwa, tresc):
    r = rutyny.zaloz(
        wlasciciel="U1",
        gdzie=rutyny.Gdzie("slack", "T1", "C0SOCIAL001", False),
        tresc=tresc,
        pora=Pora(CODZIENNIE, 3, 30),
        nazwa=nazwa,
        slowa=f"codziennie o 3:30 {tresc}",
    )
    return r, zgody.udziel(Dzialanie(JAN, SLACK_WPIS, (KANAL,), "x", rutyna=str(r)), Przycisk(JAN)).id


def grupa(opis):
    with sesja() as s:
        z = ZgodaStala(
            kto=JAN, zespol="slack:T1", rodzaj=zakres.RODZAJ, odbiorcy=json.dumps([KANAL, f"grupa:{opis}"]), klasy="[]",
            opis=f"pisać na Slacku; odbiorcy: <#C0SOCIAL001>, {opis}, także w innych rozmowach", zrodlo="slowa",
            cytat=f"{opis} na <#C0SOCIAL001> wrzucaj od teraz bez pytania mnie", udzielil=JAN, utworzono=datetime.now(UTC),
        )  # fmt: skip
        s.add(z)
        s.flush()
        s.add(
            Meta(
                klucz=f"{zakres.META}{z.id}", wartosc=json.dumps({"n": ["slack_napisz"], "k": "bez_limitu", "x": True})
            )
        )
        return z.id


@pytest.fixture
def jana(baza, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slack_wpis, "czytelny", lambda kto, t: t.replace("<#C0SOCIAL001>", "#social"))
    nr, data = zadanie("dzień i data", "napisz tu jednym zdaniem, jaki dziś dzień i data")
    return {"zadanie": nr, "data": data, "parking": grupa("wpisy o parkingu"), "menu": grupa("wpisy o menu")}


def aktywne():
    return {z.id for z in zgody.lista(JAN)}


def otworz(*slowa):
    g = Gdzie("wlasciciel", "slack:T1", autor="U1")
    return narzedzia.otworz(g, kto=JAN, miejsce=Miejsce("slack", "T1", "D1", "1.1"), slowa=slowa)[1]


@pytest.mark.parametrize("tekst", O_PARKINGU)
def test_cofa_tylko_zgode_o_tym(jana, tekst):
    assert [z.id for z in zgody.cofnij_slowami(Slowa(JAN, tekst))] == [jana["parking"]]
    assert aktywne() == {jana["data"], jana["menu"]}
    assert not rutyny.bez_slow(jana["zadanie"])


def test_zgoda_ktora_zostala_pyta_o_ten_temat(jana):
    zgody.cofnij_slowami(Slowa(JAN, O_PARKINGU[0]))

    def ocen(tresc):
        return zgody.ocen(Dzialanie(JAN, SLACK_WPIS, (KANAL,), tresc, tytul="Wpis", rutyna=str(jana["zadanie"])))

    assert ocen("Dziś środa, 23 grudnia.").sam
    assert not ocen("Dziś środa. Parking pod biurem zamknięty.").sam


def test_szeroka_zgoda_obejmuje_temat_wiec_tez_znika(jana):
    szeroka = zgody.udziel(Dzialanie(JAN, SLACK_WPIS, (KANAL,), "x"), Przycisk(JAN)).id
    assert {z.id for z in zgody.cofnij_slowami(Slowa(JAN, O_PARKINGU[0]))} == {jana["parking"], szeroka}


def test_zadanie_o_tym_temacie_tez_pyta(jana):
    nr, zgoda = zadanie("Wolne miejsca", "sprawdź parking i napisz tu, ile jest miejsc")
    assert {z.id for z in zgody.cofnij_slowami(Slowa(JAN, O_PARKINGU[2]))} == {jana["parking"], zgoda}
    assert rutyny.bez_slow(nr) and not rutyny.bez_slow(jana["zadanie"])


@pytest.mark.parametrize("tekst", ["od teraz nic nie pisz na kanałach bez pytania", "stop posting without asking me"])
def test_bez_tematu_cofa_wszystko(jana, tekst):
    zgody.cofnij_slowami(Slowa(JAN, tekst))
    assert aktywne() == set() and rutyny.bez_slow(jana["zadanie"])


def test_sama_nazwa_zaweza_tylko_gdy_do_czegos_pasuje(jana):
    _, raport = zadanie("Raport sprzedaży", "napisz tu, ile sprzedaliśmy")
    assert [z.id for z in zgody.cofnij_slowami(Slowa(JAN, "nie wysyłaj raportu sprzedaży bez pytania"))] == [raport]
    zgody.cofnij_slowami(Slowa(JAN, "nie wysyłaj zestawień bez pytania"))
    assert aktywne() == set()


def test_mail_do_klientow_to_adresat_nie_temat(jana):
    zadanie("Oferty dla klientów", "napisz tu oferty")
    zgody.cofnij_slowami(Slowa(JAN, "nie wysyłaj niczego klientom bez pytania"))
    assert aktywne() == set()


@pytest.mark.parametrize(
    ("fraza", "wynik"),
    [
        ("pisz o parkingu", (("parkingu",), True)),
        ("pisz o parkingu ani o imprezie firmowej na kanale", (("parkingu", "imprezie firmowej"), True)),
        ("post about parking or lunch on #social", (("parking", "lunch"), True)),
        ("pisz o 9 rano", ((), True)),
        ("pisz o niczym", ((), True)),
        ("pisz o HR", ((), True)),
        ("wysyłaj maili do anna@klient.pl", ((), True)),
        ("send the sales report", (("sales report",), False)),
        ("wysyłaj klientom ofert", ((), True)),
    ],
)
def test_temat(fraza, wynik):
    assert cofniecie_o_czym.temat(fraza) == wynik


@pytest.mark.parametrize(
    "tekst",
    [
        "nie pisz o parkingu i nie wysyłaj nic bez pytania",
        "nie pisz o parkingu i w ogóle niczego nie publikuj bez pytania",
        "nie pisz o parkingu ani o niczym innym bez pytania",
        "nie pisz o parkingu ani w ogóle bez pytania",
        "nie wysyłaj wiadomości i nie pisz o parkingu bez pytania",
        "don't post about parking or anything else without asking",
        "nie wysyłaj wiadomości o ósmej bez pytania",
    ],
)
def test_cofniecie_bez_tematu_obok_tematu_cofa_wszystko(jana, tekst):
    """Zawężenie do parkingu zostawiłoby zgodę, którą osoba cofnęła w drugiej połowie zdania."""
    zgody.cofnij_slowami(Slowa(JAN, tekst))
    assert aktywne() == set()


def test_maile_obok_tematu_tez_cofniete(jana):
    zgody.udziel(Dzialanie(JAN, MAIL, ("mail:anna@klient.pl",), "x", rutyna=str(jana["zadanie"])), Przycisk(JAN))
    zgody.cofnij_slowami(Slowa(JAN, "nie pisz o parkingu i nie wysyłaj maili bez pytania"))
    assert not [z for z in zgody.lista(JAN) if z.rodzaj == MAIL]


def test_model_wie_co_zostalo_i_co_wymienic(jana):
    p = otworz(O_PARKINGU[0])
    assert "Bez zmian zostaje" in p.nota_zgod and "dzień i data" in p.nota_zgod and "zgoda_cofnij" in p.nota_zgod


def test_temat_bez_zgody_mowi_ze_nic_nie_cofnieto(jana):
    p = otworz("od teraz nie pisz o remoncie bez pytania")
    assert "nic nie cofnięto" in p.nota_zgod and "remoncie" in p.nota_zgod and len(aktywne()) == 3


def test_odpowiedz_wymienia_kazda_cofnieta_zgode(jana):
    p = otworz("od teraz nic nie pisz na kanałach bez pytania")
    assert len(p.cofniete_zgody) == 3
    lista = zgoda_cofnij.po_odpowiedzi(p, "Jasne, wpisy o parkingu będę najpierw pokazywać.")
    assert "dzień i data" in lista and "menu" in lista and "<#" not in lista
    # Wszystkie wymienione: zostaje tylko zdanie, którym osoba przywróci poprzedni stan.
    wymienione = "Pytam o: „dzień i data”, menu na #social i parking."
    powrot = zgoda_cofnij.po_odpowiedzi(p, wymienione)
    assert powrot == "Żeby wrócić do poprzedniego stanu, napisz „przywróć zgody”."
    assert zgoda_cofnij.po_odpowiedzi(p, f"{wymienione} {powrot}") == ""
    p.jezyk_karty = True
    assert zgoda_cofnij.po_odpowiedzi(p, "Sure.").startswith("Consents withdrawn")
    p.cofniete_zgody = p.cofniete_zgody[:1]
    assert zgoda_cofnij.po_odpowiedzi(p, "Jasne.") == ""


def test_maile_o_cenach(jana):
    zgody.udziel(Dzialanie(JAN, MAIL, ("mail:anna@klient.pl",), "x"), Przycisk(JAN))
    assert len(zgody.cofnij_slowami(Slowa(JAN, "nie wysyłaj maili o cenach bez pytania"))) == 1
    assert len(aktywne()) == 3
