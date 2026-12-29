"""„Nie, zawsze pytaj” to odmowa, a nie „nie pytaj”. Po odmowie albo niejasnych słowach zgoda stała nie powstaje i Kamil
dalej pyta; zwykłe „nie pytaj mnie o to” działa jak wcześniej."""

import json
from datetime import UTC, datetime

import pytest

from openkamil import zakres, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.zgody import COFNIJ, MAIL, SLACK_WPIS, STALA, BladZgody, Dzialanie, Slowa

ANIA = "slack:T1:UANIA"
KANAL = "slack:T1:C0123ABCD"
ADRES = "anna@firma.pl"
WPIS = Dzialanie(ANIA, SLACK_WPIS, (KANAL,), tresc="Parking: dwa wolne miejsca")
LIST = Dzialanie(ANIA, MAIL, (ADRES,), tresc="Lista obecności w załączniku")

ODMOWY = [
    "Nie, zawsze pytaj",
    "Nie, pytaj mnie",
    "Nie. Pytaj mnie o to",
    "Nie! Pytaj mnie o to",
    "Nie… pytaj mnie o to",
    "Nie... pytaj mnie o to",
    "Nie (pytaj mnie o to)",
    "Nie 🙂 pytaj mnie o to",
    "Nie :slightly_smiling_face: pytaj mnie o to",
    "Nie - pytaj mnie o to",
    "Nie – pytaj mnie o to",
    "Nie\npytaj mnie o to",
    "„Nie” pytaj mnie o to",
    "Nie, lepiej pytaj",
    "nie jednak pytaj mnie",
    "Nie, dopytuj",
    "Nie, pytajcie",
    "Nie, pytajcie mnie o to",
    "nie, zapytaj",
    "Nie, zapytaj mnie o to",
    "Nie, trzeba pytać",
    "Nie, musisz pytać",
    "Nigdy! Pytaj mnie o to",
    "Przestań, pytaj mnie o to",
    "Nie wysyłaj tego, pytaj mnie",
    "Nie rób tego, pytaj mnie",
    "Nie zgadzam się, pytaj mnie",
    "Jak nie wiesz, pytaj mnie",
    "Jeśli nie masz pewności, pytaj",
    "to nie jest zgoda na stałe",
    "No, ask me",
    "No, always ask me",
    "No… ask me first",
    "Don't, ask me",
    "Don't… ask me",
    "Don't 🙂 ask me",
    "Don't (ask me)",
    "Never! Ask me",
    "Stop, ask me",
    "Don't send it, ask me first",
]
NIEJASNE = [
    "Nie zawsze pytaj mnie",
    "nie zawsze musisz pytać",
    "nie mnie pytaj",
    "nie zawsze się zgadzam",
    "Don't always ask me",
]
ZGODY = [
    "nie pytaj",
    "nie pytaj mnie o to",
    "*nie* pytaj mnie o to",
    "**Nie** pytaj mnie o to",
    "Nie, nie pytaj mnie o to",
    "Nie… nie pytaj mnie o to",
    "nigdy nie pytaj",
    "nigdy mnie o to nie pytaj",
    "nie pytajcie mnie o to",
    "nie dopytuj",
    "nie musisz pytać",
    "nie musisz mnie pytać",
    "nie masz mnie pytać",
    "nie trzeba pytać",
    "nie ma co pytać",
    "nie ma potrzeby pytać",
    "przestań pytać",
    "przestań mnie ciągle pytać",
    "przestań o raporty pytać",
    "przestań się dopytywać",
    "Nie, masz stałą zgodę",
    "Don't ask me again",
    "No, don't ask me again",
    "never ask me again",
    "stop asking me",
]


@pytest.fixture(autouse=True)
def baza():
    migruj()


def slowa(tekst: str) -> Slowa:
    return Slowa(ANIA, tekst, rozmowa=KANAL)


@pytest.mark.parametrize("tekst", ODMOWY + NIEJASNE)
def test_po_odmowie_zgoda_nie_powstaje_i_kamil_dalej_pyta(tekst):
    for d, zdanie in ((WPIS, tekst), (LIST, f"{tekst}. Napisz maila do {ADRES} z listą obecności")):
        with pytest.raises(BladZgody):
            zgody.udziel(d, slowa(zdanie))
        assert not zgody.ocen(d).sam, zdanie
    assert zgody.lista(ANIA) == []


@pytest.mark.parametrize("tekst", ZGODY)
def test_zwykla_zgoda_dziala_jak_wczesniej(tekst):
    assert zgody.rozpoznaj(slowa(tekst)).intencja == STALA
    zgody.udziel(WPIS, slowa(tekst))
    assert zgody.ocen(WPIS).sam


@pytest.mark.parametrize("tekst", ["Nie, zawsze pytaj", "Nie… pytaj mnie o wszystko", "Nie 🙂 pytaj mnie"])
def test_odmowa_cofa_tez_wczesniejsza_zgode(tekst):
    zgody.udziel(WPIS, slowa("nie pytaj mnie o to"))
    assert zgody.ocen(WPIS).sam
    assert zgody.rozpoznaj(slowa(tekst)).intencja == COFNIJ
    zgody.cofnij_slowami(slowa(tekst))
    assert zgody.lista(ANIA) == [] and not zgody.ocen(WPIS).sam


def test_odmowa_przy_jednej_rzeczy_zostaje_wyjatkiem_od_zgody():
    z = zgody.rozpoznaj(slowa("Raporty wysyłaj bez pytania. Nie, o oferty nie: zawsze pytaj mnie o oferty"))
    assert z.intencja == STALA and z.cofa.rzecz


# --- zgody zapisane z odmowy przez wcześniejszą wersję ---------------------------------------------------------------
def dawna(d: Dzialanie, cytat: str | None, zrodlo: str = "slowa", rodzaj: str = "") -> int:
    """Wiersz taki, jaki zapisywała wersja, która „Nie, zawsze pytaj” brała za „nie pytaj”."""
    with sesja() as s:
        z = ZgodaStala(
            kto=d.kto,
            zespol="T1",
            rodzaj=rodzaj or d.rodzaj,
            odbiorcy=json.dumps(list(d.odbiorcy)),
            klasy="[]",
            opis="bez pytania",
            zrodlo=zrodlo,
            cytat=cytat,
            udzielil=d.kto,
            utworzono=datetime.now(UTC),
        )
        s.add(z)
        s.flush()
        return z.id


@pytest.mark.parametrize("d", [WPIS, LIST], ids=["kanal", "mail"])
@pytest.mark.parametrize(
    "tekst",
    [
        "Nie, zawsze pytaj",
        "Nie, pytaj mnie",
        "Nie… pytaj mnie o to",
        "Nie wysyłaj tego, pytaj mnie",
        "Przestań, pytaj mnie o to",
        "to nie jest zgoda na stałe",
        "Nie, zawsze pytaj. Napisz teraz do anna@firma.pl",
    ],
)
def test_dawna_zgoda_z_odmowy_nie_dziala_ale_wiersz_zostaje(d, tekst):
    nr = dawna(d, tekst)
    assert not zgody.ocen(d).sam
    assert zgody.lista(ANIA) == [] and zgody.lista(None, z_cofnietymi=True) == []
    assert not zgody.zgoda(nr).aktywna
    with sesja() as s:
        assert s.get(ZgodaStala, nr).cofnieto is None


@pytest.mark.parametrize("d", [WPIS, LIST], ids=["kanal", "mail"])
def test_dawna_zgoda_z_odmowy_nie_blokuje_nowej(d):
    stara = dawna(d, "Nie, zawsze pytaj")
    nowa = zgody.udziel(d, slowa(f"wysyłaj bez pytania na {ADRES}" if d is LIST else "nie pytaj mnie o to"))
    assert nowa.id != stara and zgody.ocen(d).sam
    assert [z.id for z in zgody.lista(ANIA)] == [nowa.id]


@pytest.mark.parametrize("d", [WPIS, LIST], ids=["kanal", "mail"])
@pytest.mark.parametrize(
    ("cytat", "zrodlo"),
    [
        *[(x, "slowa") for x in ZGODY],
        ("wysyłaj bez pytania", "slowa"),
        ("Raport z tygodnia jest gotowy i " * 9 + "wysyłaj be", "slowa"),
        ("Nie wysyłaj ofert, resztę wysyłaj bez pytania", "slowa"),
        ("wysyłaj raport co tydzień", "slowa"),
        ("", "slowa"),
        (None, "slowa"),
        ("Nie, zawsze pytaj", "przycisk"),
        ("Nie, zawsze pytaj", "rutyna"),
        (None, "przycisk"),
    ],
)
def test_prawdziwa_dawna_zgoda_dziala_dalej(d, cytat, zrodlo):
    nr = dawna(d, cytat, zrodlo)
    assert [z.id for z in zgody.lista(ANIA)] == [nr] and zgody.zgoda(nr).aktywna
    assert zgody.ocen(d).sam


@pytest.mark.parametrize(
    ("cytat", "dziala"),
    [
        ("Nie, zawsze pytaj", False),
        ("Nie, zawsze pytaj mnie. Wrzucaj raport codziennie", False),
        ("Nie wysyłaj tego, pytaj mnie", False),
        ("to nie jest zgoda na stałe", False),
        ("Codziennie o 8 wrzucaj raport na #sprzedaz; jak nie wiesz, pytaj", True),
        ("Wrzucaj to codziennie sam. Nie wysyłaj maili, pytaj", True),
        ("wrzucaj raport codziennie", True),
    ],
)
def test_zgoda_na_cale_zadanie_ze_zlecenia_zostaje_a_z_odmowy_nie(cytat, dziala):
    nr = dawna(WPIS, cytat, rodzaj=zakres.RODZAJ)
    assert zgody.zgoda(nr).aktywna is dziala
    assert [z.id for z in zgody.lista(ANIA)] == ([nr] if dziala else [])
