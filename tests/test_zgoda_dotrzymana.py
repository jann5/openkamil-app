"""Co Kamil obiecał przy zapisie zgody, to robi. Strona nazwana w zgodzie jest adresatem formularza, a to, co mimo
zgody stanie na karcie, osoba słyszy od razu, a nie przy uruchomieniu."""

from __future__ import annotations

from datetime import timedelta

import pytest

from openkamil import narzedzia, szkice, zakres, zakres_karta, zakres_strona, zgoda_prawda
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, kamil  # noqa: F401
from tests.test_wpis_na_kanal import zespol  # noqa: F401
from tests.test_zakres import JA, arkusz, dzien_pozniej, poczta, praca, zrob  # noqa: F401
from tests.test_zakres_karta_strony import (
    dzien,
    id_,  # noqa: F401
)
from tests.test_zakres_strony import KLIK, RAPORT, kliknij, mac, okno, zgoda  # noqa: F401
from tests.test_zgoda_mowi_prawde import KAZDY, RODZAJE, bez_pytania, komputer, rozmowa, zgodz  # noqa: F401

USTERKA = "codziennie o 14:41 wyślij na http://localhost:8768 zgłoszenie usterki „Sprawdzić filtr wody”, bez pytania"
TRESC, WYSLIJ = RAPORT[1], RAPORT[2]


@pytest.mark.parametrize("nazwa", ["Wyślij", "Wyślij zgłoszenie", "Prześlij", "Send", "Submit"])
@pytest.mark.parametrize("reszta", [{}, {"luzem": True}])
def test_strona_nazwana_w_zgodzie_jest_adresatem(okno, nazwa, reszta):  # noqa: F811
    p = praca(USTERKA)
    zgoda(p, USTERKA, komu=["localhost:8768"])
    a = okno([TRESC, WYSLIJ | {"nazwa": nazwa}], adres="http://localhost:8768/", **reszta)
    assert "bez karty" in kliknij(p, a) and a.klikniete == [nazwa] and not p.szkice


@pytest.mark.parametrize("komu", ["localhost:8768", "http://localhost:8768", "localhost"])
def test_zgoda_na_adres_z_portem_nie_obejmuje_innego_programu(okno, komu):  # noqa: F811
    p = praca(USTERKA)
    z = zgoda(p, USTERKA, komu=[komu])
    assert z.odbiorcy == {"strona:localhost:8768"} and "localhost:8768" in str(z.zgoda.opis)
    a = okno([TRESC, WYSLIJ], adres="http://localhost:3000/")
    assert "poza zgodą na całe zadanie" in kliknij(p, a) and a.klikniete == []


def test_dawna_zgoda_bez_portu_dalej_dziala(okno):  # noqa: F811
    slowa = "wysyłaj zgłoszenia na localhost bez pytania"
    p = praca(slowa)
    zgoda(p, slowa, komu=["localhost"])
    a = okno([TRESC, WYSLIJ], adres="http://localhost:8768/")
    assert "bez karty" in kliknij(p, a)


@pytest.mark.parametrize(
    ("elementy", "adres"),
    [
        ([TRESC, WYSLIJ], "https://firma.example/chat/ola"),
        ([TRESC, WYSLIJ], "https://chat.firma.example/7"),
        ([TRESC, WYSLIJ | {"nazwa": "Zaproś"}], "https://firma.example/zespol"),
        ([TRESC, WYSLIJ | {"nazwa": "Przekaż dalej"}], "https://firma.example/zgloszenie"),
    ],
)
def test_do_osoby_ktorej_nie_widac_dalej_pyta(okno, elementy, adres):  # noqa: F811
    slowa = "wysyłaj zgłoszenia na https://firma.example bez pytania"
    p = praca(slowa)
    z = zgoda(p, slowa, komu=["firma.example"])
    a = okno(elementy, adres=adres)
    assert "nie widać" in kliknij(p, a) and a.klikniete == []
    assert "nie widać, co zrobi albo do której osoby to pójdzie, najpierw Ci pokażę" in zakres.zdanie(z)


def test_rozmowa_pod_dokladnym_adresem_ze_slow(okno):  # noqa: F811
    slowa = "codziennie pisz na https://chat.firma.example/pokoj/77 „dzień dobry”, bez pytania"
    p = praca(slowa)
    zgoda(p, slowa, komu=["https://chat.firma.example/pokoj/77"])
    a = okno([TRESC, WYSLIJ], adres="https://chat.firma.example/pokoj/78")
    assert "nie widać" in kliknij(p, a) and a.klikniete == []
    a = okno([TRESC, WYSLIJ], adres="https://chat.firma.example/pokoj/77")
    assert "bez karty" in kliknij(p, a)


def test_formularz_na_nazwanej_stronie_idzie_ze_zlecenia(okno):  # noqa: F811
    """Zgoda na całe zadanie nie wie, do kogo to pójdzie, ale zlecenie nazwało stronę, a formularz nie jest rozmową."""
    slowa = "codziennie wysyłaj ofertę do ola@test.local przez https://firma.example, bez pytania"
    p = praca(slowa)
    zgoda(p, slowa, komu=["firma.example", "ola@test.local"])
    a = okno([TRESC, WYSLIJ], adres="https://firma.example/oferta")
    assert "polecenie w wiadomości" in kliknij(p, a) and a.klikniete == ["Wyślij"]
    a = okno([TRESC, WYSLIJ], adres="https://inna.example/oferta")
    assert "czeka na zgodę" in kliknij(p, a) and a.klikniete == []


@pytest.mark.parametrize(
    ("slowa", "nazwa", "idzie"),
    [
        ("codziennie rezerwuj salę na https://firma.example bez pytania", "Zarezerwuj", True),
        ("codziennie rezerwuj salę na https://firma.example bez pytania", "Zarezerwuj termin", True),
        ("codziennie losuj ćwiczenie na https://firma.example bez pytania", "Losuj", True),
        ("codziennie rezerwuj salę na https://firma.example bez pytania", "Dalej", True),  # zwykły krok zlecenia
        ("codziennie rezerwuj salę na https://firma.example bez pytania", "Aktywuj", True),
        ("codziennie rezerwuj salę na https://firma.example bez pytania", "Zarezerwuj i zapłać", False),
        ("codziennie klikaj dalej na https://firma.example/rezerwuj bez pytania", "Zarezerwuj", False),  # tylko adres
    ],
)
def test_czynnosc_nazwana_slowami_osoby(okno, slowa, nazwa, idzie):  # noqa: F811
    p = praca(slowa)
    zgoda(p, slowa, komu=["https://firma.example/rezerwuj" if "/rezerwuj" in slowa else "firma.example"])
    a = okno([*RAPORT[:2], WYSLIJ | {"nazwa": nazwa}])
    kliknij(p, a, co="zrobię to")
    assert (a.klikniete == [nazwa]) is idzie and bool(p.szkice) is not idzie


@pytest.mark.parametrize(
    ("elementy", "przycisk"), [([TRESC, WYSLIJ], True), ([TRESC, WYSLIJ | {"nazwa": "Zarezerwuj"}], True)]
)
def test_cale_zadanie_z_karty_starcza_na_drugi_dzien(okno, id_, elementy, przycisk):  # noqa: F811
    a = okno(elementy)
    p = dzien(id_)
    kliknij(p, a)
    assert szkice.zatwierdz(p.szkice[0], JA, wybor=zakres_karta.CALE).ok
    dzien_pozniej()
    a = okno([elementy[0] | {"wartosc": "Nowa treść"}, elementy[1]])
    p = dzien(id_)
    assert "bez karty" in kliknij(p, a) and not p.szkice


# --- aplikacje i pozostałe narzędzia ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("nazwa", "a", "idzie"),
    [
        ("czat__reply", {"thread": "77001", "text": "x"}, True),
        ("czat__reply", {"thread": 77001, "text": "x"}, True),
        ("czat__reply", {"thread": "77002", "text": "x"}, False),
        ("czat__reply", {"thread": "77002", "text": "77001"}, False),  # numer w treści to nie adresat
    ],
)
def test_watek_nazwany_w_zgodzie_jest_adresatem(nazwa, a, idzie):
    import dataclasses

    slowa = "codziennie odpowiadaj w wątku 77001 bez pytania"
    p = praca(slowa)
    n = dataclasses.replace(narzedzia._po_nazwie("poczta_wyslij", p=p), nazwa=nazwa, schemat_wejscia={}, dzialanie=None)
    z, _ = zakres.zapisz(p, [n], slowa, grupa="wątek 77001")
    ocena = zakres.ocen(p, n, a, None)
    assert (ocena.zakres is not None) is idzie
    assert "Gdy nie będzie widać, do kogo coś pójdzie, najpierw Ci to pokażę." in zakres.zdanie(z)


@pytest.mark.parametrize("nazwa", ["obsidian_zapisz", "dysk_zmien", "mac_kalendarz_zmien"])
def test_bez_adresata_nie_ma_obietnicy_o_kazdym(nazwa):
    slowa = "zapisuj wszystko z listy zakupy.csv bez pytania"
    p = praca(slowa)
    n = narzedzia._po_nazwie(nazwa, p=p)
    z, _ = zakres.zapisz(p, [n], slowa, grupa="wszystko z listy", zrodlo="zakupy.csv", gdzie=["wszędzie"])
    assert "raz" not in str(z.zgoda.opis).split() and z.kazdemu == zakres.BEZ_LIMITU
    assert "najpierw Ci" not in zakres.zdanie(z)


def test_zgoda_rozmowy_mowi_o_szerszej():
    slowa = "wpisy na <#C1|social> publikuj bez pytania"
    p = praca(slowa)
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    z, _ = zakres.zapisz(p, [n], slowa, komu=["<#C1>"])
    assert "To dotyczy tej rozmowy." in zakres.zdanie(z) and "ogólna działa dalej" not in zakres.zdanie(z)
    q = praca(slowa, "publikuj na <#C2|inny> bez pytania")
    zakres.zapisz(praca("wpisy na <#C2|inny> bez pytania", watek="1700.9"), [n], slowa, komu=["<#C2>"], na_stale=True)
    assert "Twoja wcześniejsza zgoda ogólna działa dalej." in zakres.zdanie(zakres.aktualna(z.id, z.zgoda.kto)), q


def test_zdanie_po_angielsku_zapowiada_karty():
    slowa = "submit the report at https://firma.example every day without asking"
    p = praca(slowa)
    z, _ = zakres.zapisz(p, [narzedzia._po_nazwie(KLIK, p=p)], slowa, komu=["firma.example"])
    assert "before I click" in zakres.zdanie(z) and "najpierw" not in zakres.zdanie(z)
    assert zakres_strona.STRONA + "firma.example" in z.odbiorcy


# --- „jeszcze nie zapisałem” tylko wtedy, gdy to prawda ----------------------------------------------------------------
NIEZAPISANA = "Tej zgody jeszcze nie zapisałem"


def _drugi_raz(slowa: str, odpowiedz: str = "Tę zgodę już masz, robię to bez pytania.") -> str:
    p = rozmowa(slowa)
    p.start += timedelta(minutes=5)  # zgoda jest z wcześniejszej rozmowy, nie z tej
    return zgoda_prawda.po_odpowiedzi(p, odpowiedz)


@KAZDY
def test_powtorzona_zgoda_jest_juz_zapisana(rodzaj):
    slowa = bez_pytania(rodzaj)
    zgodz(rozmowa(slowa), rodzaj, slowa, na_stale=True)
    co = RODZAJE[rodzaj][1]
    for znowu in (
        f"Zapamiętaj, że o {co} masz mnie nie pytać.",
        f"nie pytaj mnie więcej o {co}",
        f"{co} rób bez pytania",
    ):
        assert _drugi_raz(znowu) == ""


@KAZDY
def test_bez_zgody_na_te_rzecz_dalej_mowi_prawde(rodzaj):
    inny = "plik" if rodzaj != "plik" else "notatka"
    slowa = bez_pytania(inny)
    zgodz(rozmowa(slowa), inny, slowa, na_stale=True)
    co = RODZAJE[rodzaj][1]
    assert NIEZAPISANA in _drugi_raz(f"{co} rób bez pytania")
    assert NIEZAPISANA in _drugi_raz(f"{co} oraz {RODZAJE[inny][1]} rób bez pytania")  # zapisana tylko połowa


def test_zgoda_na_inne_miejsce_to_nie_ta_zgoda():
    slowa = bez_pytania("mail")
    zgodz(rozmowa(slowa), "mail", slowa, na_stale=True)
    assert _drugi_raz("maile do ala@firma.pl wysyłaj bez pytania") == ""
    assert NIEZAPISANA in _drugi_raz("maile do ola@firma.pl wysyłaj bez pytania")


def test_zdanie_bez_nazwy_rzeczy_liczy_sie_zgoda_z_odpowiedzi():
    slowa = bez_pytania("notatka")
    zgodz(rozmowa(slowa), "notatka", slowa, na_stale=True)
    nr = zakres.zakresy(rozmowa("x"))[0].id
    assert _drugi_raz("rób to zawsze bez pytania", f"Ta zgoda jest już zapisana (nr {nr}), robię to bez pytania.") == ""
    assert NIEZAPISANA in _drugi_raz("rób to zawsze bez pytania", "Jasne, będę to robić bez pytania.")
