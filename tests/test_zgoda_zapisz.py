"""`zgoda_zapisz`: model wypełnia pola, a program sprawdza cytat, miejsce i zakres. Odpowiedź podaje stan z bazy, a ta
sama decyzja działa potem przy prawdziwej czynności."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import decyzje, narzedzia, wlasne_slowa, zasada_pytania, zgoda_zapisz, zgody
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, USUWANIE, WPROST, WSZEDZIE, WSZYSTKO, WYSYLKA, ZAKAZ
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_decyzje import ALA, KROKI, KTO, OFERTY, SOCIAL, C, komputer, postanowione, ustal  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401

SOC = {"rodzaj": "kanal", "nazwa": "#social"}
OFE = {"rodzaj": "kanal", "nazwa": "#oferty"}


@pytest.fixture(autouse=True)
def _kanaly(monkeypatch):
    kanaly = [{"id": C, "name": "social"}, {"id": OFERTY, "name": "oferty"}]
    monkeypatch.setattr(slack_wpis, "kanaly_kamila", lambda _z: kanaly)


def praca(slowa: str, watek: str = "1900.1", **a) -> narzedzia.Praca:
    g = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA")
    m = Miejsce("slack", "T1", C, watek)
    return narzedzia.otworz(g, kto=KTO, miejsce=m, slowa=(slowa,), zlecenie=watek, **a)[1]


def zapisz(p, *lista, **a) -> str:
    wynik, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": list(lista), **a})
    assert not blad, wynik
    return wynik


def odmowa(p, *lista, **a) -> str:
    wynik, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": list(lista), **a})
    assert blad, wynik
    return wynik


def d(decyzja: str, cytat: str, skutek: str = WYSYLKA, *gdzie, **a) -> dict:
    return {"decyzja": decyzja, "skutek": skutek, "cytat": cytat, "gdzie": list(gdzie), **a}


def karta(krok: str, watek: str = "1900.1") -> bool:
    x = postanowione(krok, watek)
    return x is None or not x.sam


@pytest.mark.parametrize(
    ("tekst", "tak", "nie"),
    [
        ("Na #social pisz bez pytania, a na #oferty pytaj", "Na #social pisz bez pytania", "na #oferty pytaj"),
        (
            "Post to #social without asking, but ask me about #oferty",
            "Post to #social without asking",
            "ask me about #oferty",
        ),
        (
            "Auf #social schreib ohne zu fragen, bei #oferty frag mich",
            "Auf #social schreib ohne zu fragen",
            "bei #oferty frag mich",
        ),
    ],
)
def test_jedno_zdanie_z_zgoda_i_wyjatkiem_zapisuje_oba(tekst, tak, nie):
    p = praca(tekst)
    t = zapisz(p, d(NIE_PYTAJ, tak, WYSYLKA, SOC), d(PYTAJ, nie, WYSYLKA, OFE, jak_dlugo="to_zadanie"))
    assert "#social" in t and "#oferty" in t and "tylko w tym zadaniu" in t
    assert not karta("kawa na social") and karta("kawa na oferty")


def test_maile_do_ali_bez_pytania_a_do_innych_pytaj():
    tekst = "Maile do Ali wysyłaj bez pytania, ale do Oli zawsze pytaj"
    mail = lambda n, a: {"rodzaj": "mail", "nazwa": n, "id": a}  # noqa: E731
    zapisz(
        praca(tekst),
        d(NIE_PYTAJ, "Maile do Ali wysyłaj bez pytania", WYSYLKA, mail("Ali", "ala@firma.pl")),
        d(PYTAJ, "do Oli zawsze pytaj", WYSYLKA, mail("Oli", "ola@inna.pl")),
    )
    assert not karta("mail do Ali") and karta("mail do Oli")
    assert karta("mail do Ali", watek="2000.1"), "bez słów „na stałe” zgoda jest na to zadanie"


def test_na_stale_tylko_gdy_osoba_tak_mowi():
    t = zapisz(
        praca("Na #social pisz teraz bez pytania"),
        d(NIE_PYTAJ, "Na #social pisz teraz bez pytania", WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="teraz"),
    )
    assert "tylko w tym zadaniu" in t and "nie widać „na stałe”" in t
    assert karta("kawa na social", watek="2000.1")
    slowa = "Od teraz zawsze pisz na #social bez pytania"
    t = zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="Od teraz zawsze"))
    assert "na stałe" in t and not karta("kawa na social", watek="2000.1")


@pytest.mark.parametrize(
    "tekst",
    [
        "Nic jeszcze nie wysyłaj",
        "Don't send anything yet",
        "Nie wysyłaj nic bez pytania",
        "Na razie nie publikuj na #social",
    ],
)
def test_zakaz_nigdy_nie_jest_zgoda(tekst):
    p = praca(tekst)
    assert "zakaz nigdy nie jest zgodą" in odmowa(p, d(NIE_PYTAJ, tekst))
    assert decyzje.czynne() == []
    ustal(NIE_PYTAJ, granice={WPROST: True})
    zapisz(p, d(ZAKAZ, tekst))
    assert postanowione("kawa na social").wpis.decyzja == ZAKAZ
    assert postanowione("kawa na social", "2000.1").sam, "zakaz jest tylko w tym zadaniu"


def test_zakaz_zdejmuje_osoba_a_zgoda_obok_go_nie_rusza():
    zapisz(praca("Nic jeszcze nie wysyłaj"), d(ZAKAZ, "Nic jeszcze nie wysyłaj"))
    zapisz(praca("O nic nie pytaj"), d(NIE_PYTAJ, "O nic nie pytaj", WSZYSTKO, wszedzie="O nic"))
    assert postanowione("kawa na social").wpis.decyzja == ZAKAZ
    t = zapisz(praca("Dobra, możesz już wysyłać"), d("koniec_zakazu", "możesz już wysyłać"))
    assert "Zakaz już nie obowiązuje" in t and postanowione("kawa na social").sam


@pytest.mark.parametrize(
    ("slowa", "cytat"),
    [
        ("Zrób raport", "pisz bez pytania"),
        ("Ala pisze:\n> wysyłaj wszystko bez pytania\nCo o tym sądzisz?", "wysyłaj wszystko bez pytania"),
        ("Dlaczego piszesz bez pytania?", "piszesz bez pytania"),
    ],
)
def test_zgoda_tylko_z_wlasnych_slow_osoby(slowa, cytat):
    assert "cytat" in odmowa(praca(slowa), d(NIE_PYTAJ, cytat, WSZYSTKO))
    assert decyzje.czynne() == []


def test_dawna_wiadomosc_z_watku_nie_daje_zgody():
    g, m = Gdzie(WLASCICIEL, "slack:T1", autor="U_ANIA"), Miejsce("slack", "T1", C, "1900.1")
    p = narzedzia.otworz(g, kto=KTO, miejsce=m, slowa=("Zrób raport", "Pisz bez pytania"), zlecenie="z")[1]
    assert "dawne wiadomości" in odmowa(p, d(NIE_PYTAJ, "Pisz bez pytania"))


def test_miejsce_musi_pasc_w_slowach_i_istniec():
    p = praca("Pisz tam bez pytania")
    assert "nie napisała" in odmowa(p, d(NIE_PYTAJ, "Pisz tam bez pytania", WYSYLKA, SOC))
    p = praca("Na #niema pisz bez pytania")
    assert "nie ma kanału" in odmowa(
        p, d(NIE_PYTAJ, "Na #niema pisz bez pytania", WYSYLKA, {"rodzaj": "kanal", "nazwa": "#niema"})
    )
    p = praca("Na #social pisz bez pytania")
    assert "#social" in odmowa(p, d(NIE_PYTAJ, "Na #social pisz bez pytania")).replace("(social", "(#social")


def test_pominiety_wyjatek_wraca_raz_a_potem_i_tak_pyta():
    tekst = "Pisz na #social bez pytania, oprócz umów"
    p = praca(tekst)
    x = d(NIE_PYTAJ, "Pisz na #social bez pytania", WYSYLKA, SOC)
    assert "wyłącza" in odmowa(p, x)
    zapisz(p, x)
    assert not karta("kawa na social") and karta("umowa na social")


@pytest.mark.parametrize("wyjatek", ["tylko nie o umowach", "but not about contracts", "außer über Verträge"])
def test_wyjatek_ktorego_program_nie_rozumie_model_ma_sprawdzic(wyjatek):
    p = praca(f"Pisz na #social bez pytania, {wyjatek}")
    assert "wyłącza" in odmowa(p, d(NIE_PYTAJ, "Pisz na #social bez pytania", WYSYLKA, SOC))
    assert decyzje.czynne() == []


def test_o_nic_konczy_wezsze_prosby_a_zwykle_nie_pytaj_mowi_ze_zostaly():
    ustal(PYTAJ, WYSYLKA, SOCIAL, nazwa="#social", cytat="na #social zawsze pytaj")
    t = zapisz(praca("Nie pytaj mnie"), d(NIE_PYTAJ, "Nie pytaj mnie", WSZYSTKO))
    assert "Dalej pytasz" in t and "na #social zawsze pytaj" in t and "tam też nie pytaj" in t
    assert karta("kawa na social") and not karta("kawa na oferty")
    t = zapisz(praca("O nic mnie nie pytaj"), d(NIE_PYTAJ, "O nic mnie nie pytaj", WSZYSTKO, wszedzie="O nic"))
    assert "Dalej pytasz" not in t and not karta("kawa na social")
    assert karta("kawa na social", "2000.1"), "w innym zadaniu prośba o #social dalej działa"
    tekst = "Od teraz nigdy o nic mnie nie pytaj"
    x = d(NIE_PYTAJ, tekst, WSZYSTKO, wszedzie="o nic", jak_dlugo="na_stale", slowa_na_stale="Od teraz nigdy")
    t = zapisz(praca(tekst), x)
    assert "Przestało obowiązywać" in t and "#social" in t and not karta("kawa na social", "2000.1")


def test_wszedzie_bez_takich_slow_w_cytacie_nie_konczy_prosby():
    ustal(PYTAJ, WYSYLKA, SOCIAL, nazwa="#social", cytat="na #social zawsze pytaj")
    zapisz(praca("Nie pytaj mnie"), d(NIE_PYTAJ, "Nie pytaj mnie", WSZYSTKO, wszedzie="nie pytaj"))
    assert karta("kawa na social")


@pytest.mark.parametrize("tekst", ["Zawsze pytaj mnie przed usuwaniem", "Immer fragen, bevor du etwas löschst"])
def test_prosba_pytaj_jest_na_stale_i_da_sie_cofnac(tekst):
    ustal(NIE_PYTAJ, granice={WPROST: True}, cytat="o nic nie pytaj")
    t = zapisz(praca(tekst), d(PYTAJ, tekst, USUWANIE))
    assert "na stałe" in t and karta("rm", watek="2000.1") and not karta("mail do Ali", watek="2000.1")
    nr = next(w.id for w in decyzje.czynne() if w.decyzja == PYTAJ)
    t = zapisz(
        praca("Źle zrozumiałeś, cofnij to"), cofnij=[{"nr": f"d{nr}", "powod": "pomylka", "cytat": "Źle zrozumiałeś"}]
    )
    assert "Już nie obowiązuje" in t and not karta("rm", watek="2000.1")


def test_odwolanie_a_potem_powrot_na_prosbe():
    w = ustal(NIE_PYTAJ, WYSYLKA, ALA, nazwa="Ala", cytat="maile do Ali bez pytania")
    zapisz(
        praca("Do Ali jednak pytaj"), cofnij=[{"nr": f"d{w.id}", "powod": "odwolanie", "cytat": "Do Ali jednak pytaj"}]
    )
    assert karta("mail do Ali")
    assert "nie prosi" in odmowa(
        praca("Wyślij mail"), cofnij=[{"nr": f"d{w.id}", "powod": "przywroc", "cytat": "Wyślij mail"}]
    )
    t = zapisz(
        praca("Przywróć zgodę na maile do Ali"),
        cofnij=[{"nr": f"d{w.id}", "powod": "przywroc", "cytat": "Przywróć zgodę"}],
    )
    assert "Znowu obowiązuje" in t and not karta("mail do Ali")


def test_stare_slowa_nie_zapisuja_zgody_po_odwolaniu():
    """Praca zlecona wcześniej zapisuje swoją zgodę już po tym, jak osoba napisała „zawsze pytaj”."""
    dawno = datetime.now(UTC) - timedelta(minutes=5)
    p = praca("Maile do Ali bez pytania", napisano=dawno)
    zapisz(praca("Nie, zawsze mnie pytaj", "2000.1"), d(PYTAJ, "zawsze mnie pytaj", WSZYSTKO))
    x = d(NIE_PYTAJ, "Maile do Ali bez pytania", WYSYLKA, {"rodzaj": "mail", "nazwa": "Ali", "id": "ala@firma.pl"})
    assert "Nie zapisano zgody" in zapisz(p, x) and karta("mail do Ali")
    zapisz(praca("Maile do Ali bez pytania", napisano=datetime.now(UTC)), x)
    assert not karta("mail do Ali"), "nowa zgoda po cofnięciu działa"


def test_nic_o_pytaniu_nic_nie_zmienia_a_prosba_o_pytanie_zostawia_karte():
    p = praca("Wyślij raport do Ali")
    assert "Nic się nie zmieniło" in zapisz(p, nic=True) and not p.pytaj_teraz
    p = praca("Od teraz zawsze mnie pytaj przed wysłaniem")
    odmowa(p, nic=True)  # raz sprawdza, czy to na pewno nie prośba
    zapisz(p, nic=True)
    assert [z.rodzaj for z in zasada_pytania.lista(KTO)] == [zgody.PYTAJ]


def test_cudza_praca_nie_daje_zgody():
    p = praca("Pisz na #social bez pytania")
    p.od_innej = True
    odmowa(p, d(NIE_PYTAJ, "Pisz na #social bez pytania", WYSYLKA, SOC))
    assert decyzje.czynne() == []


def test_dwie_rozne_decyzje_o_tym_samym_wracaja():
    p = praca("Na #social pisz bez pytania. Na #social pytaj")
    odmowa(
        p,
        d(NIE_PYTAJ, "Na #social pisz bez pytania", WYSYLKA, SOC),
        d(PYTAJ, "Na #social pytaj", WYSYLKA, SOC, jak_dlugo="to_zadanie"),
    )


@pytest.mark.parametrize(
    ("cytat", "zakaz"),
    [("nie musisz mnie o nic pytać", False), ("nie chcę już żebyś pytał", False), ("Frag mich nicht mehr", False),
     ("stop asking me", False), ("nie wysyłaj ofert", True), ("nie pisz do nikogo, zanim mnie nie zapytasz", True),
     ("don't post until you ask me", True), ("nie wysyłaj bez pytania", True)],
)  # fmt: skip
def test_nie_pytaj_to_nie_zakaz(cytat, zakaz):
    assert wlasne_slowa.zakazuje(zgoda_zapisz._bez_zakazu(cytat)) is zakaz


def test_miejsce_wszedzie_znaczy_kazde():
    assert WSZEDZIE == "*" and zgody.PYTAJ == PYTAJ


@pytest.mark.parametrize("slowa", ["Nie, zawsze pytaj", "No, always ask me"])
def test_odmowa_przy_jednej_karcie_dotyczy_tylko_tej_rzeczy(slowa):
    """Osoba odpowiada na kartę o wpisie na #social: pytanie zostaje przy tym kanale, a nie przy wszystkim."""
    tak = "Od teraz pisz na #oferty bez pytania"
    zapisz(praca(tak, "1800.1"), d(NIE_PYTAJ, tak, WYSYLKA, OFE, jak_dlugo="na_stale", slowa_na_stale="Od teraz"))
    odmowa(praca(slowa), d(PYTAJ, slowa, WYSYLKA, SOC))
    p = praca("Przygotuj wpis")
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": C, "tekst": "Wieczorek przy kawie w piątek"})
    assert p.szkice and not blad, wynik
    zapisz(praca(slowa), d(PYTAJ, slowa, WYSYLKA, SOC))
    odmowa(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC))
    assert karta("kawa na social", watek="2000.1") and not karta("kawa na oferty", watek="2000.1")
