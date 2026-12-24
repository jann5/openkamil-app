"""Usunięte zadanie kończy też zgodę jednorazową daną przy nim, a Kamil dostaje z programu, co już wyszło."""

import pytest

from openkamil import jezyk_okna, rutyny, szkice, zakres
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_zakres import JA, KWOTA, POLECENIE, arkusz, mail, poczta, praca, zrob  # noqa: F401

DZIS = "wyślij jeszcze dziś ofertę do pozostałych osób z arkusza klienci.csv"


def zgoda(slowa: str, watek: str, **a) -> zakres.Zakres:
    p = praca(slowa, watek=watek)
    a = {"zrodlo": "klienci.csv", **a}
    t = zrob(p, "zadanie_zgoda", cytat=slowa, dzialania=["poczta_wyslij"], **a)
    assert (z := zakres.lista(p)), t
    return max(z, key=lambda x: x.id)


def stale(slowa: str = POLECENIE, watek: str = "1700.1", **a) -> tuple[int, zakres.Zakres]:
    """Zadanie co dzień ze zgodą na maile do osób z arkusza."""
    z = zgoda(slowa, watek, **a)
    gdzie = rutyny.Gdzie("slack", "T1", "C1", False)
    id_ = rutyny.zaloz(wlasciciel="U0WL", gdzie=gdzie, tresc=slowa, pora=Pora(CODZIENNIE, 9), nazwa="Oferty")
    zakres.po_zalozeniu(praca(slowa, watek=watek), id_)
    return id_, z


def usun(id_: int) -> str:
    return zrob(praca(f"usuń zadanie nr {id_}"), "rutyna_zmien", akcja="usun", numer=id_)


def wazne() -> set[int]:
    return {z.id for w in ("1700.1", "1800.1", "1900.1") for z in zakres.lista(praca("x", watek=w))}


def test_zgoda_jednorazowa_konczy_sie_z_zadaniem_i_wiadomo_co_wyszlo(poczta, arkusz):  # noqa: F811
    id_, z = stale()
    p = praca(watek="", rutyna=id_)
    arkusz[1](p)
    mail(p, "a@firma.pl")
    raz = zgoda(DZIS, "1800.1")
    p2 = praca(DZIS, watek="1800.1")
    arkusz[1](p2)
    mail(p2, "b@firma.pl")
    mail(p2, "obcy@inna.pl")  # poza listą: czeka na karcie
    (karta,) = szkice.czekajace(JA)

    t = usun(id_)

    assert not wazne() and rutyny.jedna(id_) is None
    assert szkice.szkic(karta.id).stan != szkice.CZEKA
    assert "bez karty, na jego zgodę: 2 (a@firma.pl, b@firma.pl), z tego dziś 2" in t
    assert "nikt ich nie zatwierdził i nie wyszły: 1 (obcy@inna.pl)" in t
    assert f"zgoda jednorazowa nr {raz.id}" in t and "wyszło z niej: 1" in t
    p3 = praca(DZIS, watek="1800.1")
    arkusz[1](p3)
    mail(p3, "c@firma.pl")
    assert poczta == ["a@firma.pl", "b@firma.pl"]  # po usunięciu nic już nie wychodzi samo


def test_zaplanowana_reszta_jednorazowej_tez_staje(poczta, arkusz, monkeypatch):  # noqa: F811
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import smtp

    id_, _ = stale()
    zgoda(DZIS, "1800.1")
    p = praca(DZIS, watek="1800.1")
    arkusz[1](p)

    def pelna(*_a):
        raise BladPamieci(KWOTA)

    monkeypatch.setattr(smtp, "wyslij", pelna)
    assert "zrobię sam jutro" in mail(p, "a@firma.pl")
    (reszta,) = (r for r in rutyny.lista(JA) if r["id"] != id_)
    assert reszta["aktywna"]
    usun(id_)
    assert not wazne() and not any(r["aktywna"] for r in rutyny.lista(JA))


def test_zatwierdzona_karta_jest_w_wyniku(poczta, arkusz):  # noqa: F811
    id_, _ = stale()
    p = praca(watek="", rutyna=id_)
    arkusz[1](p)
    mail(p, "obcy@inna.pl")
    szkice.zatwierdz(p.szkice[0], JA)
    t = usun(id_)
    assert "człowiek zatwierdził i zrobione: 1 (obcy@inna.pl)" in t and "bez karty: nic" in t


def test_zadanie_bez_kart_mowi_ze_nikt_nic_nie_zatwierdzal(poczta, arkusz):  # noqa: F811
    id_, _ = stale()
    p = praca(watek="", rutyna=id_)
    arkusz[1](p)
    mail(p, "a@firma.pl")
    assert "to zadanie żadnej nie miało" in usun(id_)


def test_zadanie_bez_zgody_i_kart_nic_nie_dopisuje():
    gdzie = rutyny.Gdzie("slack", "T1", "C1", False)
    id_ = rutyny.zaloz(wlasciciel="U0WL", gdzie=gdzie, tresc="podsumuj dzień", pora=Pora(CODZIENNIE, 9))
    assert "Co z tego zadania wyszło" not in usun(id_)


@pytest.mark.parametrize("przypadek", ["wczesniejsza", "inna lista", "na stałe", "drugie zadanie"])
def test_cudza_zgoda_zostaje(poczta, arkusz, przypadek):  # noqa: F811
    if przypadek == "wczesniejsza":
        inna = zgoda(DZIS, "1800.1")
        id_, _ = stale()
    else:
        id_, _ = stale()
        if przypadek == "drugie zadanie":  # nie wiadomo, przy którym z dwóch zadań powstała
            stale("co tydzień wysyłaj ofertę do osób z arkusza klienci.csv", "1900.1")
        if przypadek == "inna lista":
            slowa = "wyślij dziś ofertę do osób z arkusza dostawcy.csv"
            inna = zgoda(slowa, "1800.1", zrodlo="dostawcy.csv")
        elif przypadek == "na stałe":
            slowa = "zawsze wysyłaj ofertę do osób z arkusza klienci.csv bez pytania"
            inna = zgoda(slowa, "1800.1", na_stale=True)
        else:
            inna = zgoda(DZIS, "1800.1")
    t = usun(id_)
    assert inna.id in wazne() and "zgoda jednorazowa nr" not in t


@pytest.mark.parametrize(
    ("dw", "pl", "en"),
    [
        ("b@inna.pl", "a@inna.pl i 1 innej osoby: Oferta", "a@inna.pl and 1 other person: Oferta"),
        ("b@inna.pl, c@inna.pl", "a@inna.pl i 2 innych osób: Oferta", "a@inna.pl and 2 others: Oferta"),
    ],
)
def test_tytul_karty_odmienia_ile_osob(poczta, dw, pl, en):  # noqa: F811
    p = praca("wyślij ofertę")
    mail(p, "a@inna.pl", dw=dw)
    tytul = szkice.szkic(p.szkice[0]).tytul
    assert tytul == f"Wysłać maila do {pl}"
    assert jezyk_okna.tytul_po_angielsku(tytul).endswith(en)
