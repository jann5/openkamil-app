"""Zgoda na całe stałe zadanie z karty, gdy Kamil wysyła coś przyciskiem na stronie."""

import pytest

from openkamil import rutyny, szkice, zakres_karta
from openkamil.rutyny.pora import CODZIENNIE, Pora
from tests.test_zakres import JA, arkusz, poczta, uruchomienie  # noqa: F401
from tests.test_zakres_strony import RAPORT, kliknij, mac, okno  # noqa: F401


@pytest.fixture
def id_():
    return rutyny.zaloz(
        wlasciciel="U0WL",
        gdzie=rutyny.Gdzie("slack", "T1", "C1", False),
        tresc="Wyślij raport przez https://inna.example i zapłać",  # ułożył Kamil: niczego nie daje
        pora=Pora(CODZIENNIE),
    )


def dzien(id_: int):  # noqa: ANN201
    p = uruchomienie(id_)
    p.slowa = ()
    return p


def test_ten_sam_przycisk_na_tej_samej_stronie_idzie_dalej_a_inny_pyta(okno, id_):  # noqa: F811
    a = okno()
    p = dzien(id_)
    kliknij(p, a)
    sz = szkice.szkic(p.szkice[0])
    assert "wysyłać formularze i wpisy na stronach; odbiorcy: firma.example" in sz.dopisek
    assert szkice.zatwierdz(sz.id, JA, wybor=zakres_karta.CALE).ok and a.klikniete == ["Wyślij"]

    a = okno(adres="https://www.firma.example/raport?dzien=2")
    a.elementy[1]["wartosc"] = "Dzień 2"
    p = dzien(id_)
    assert "bez karty" in kliknij(p, a) and p.szkice == [] and a.klikniete == ["Wyślij"]

    for elementy, adres in (
        (RAPORT, "https://inna.example/raport"),
        ([*RAPORT[:2], RAPORT[2] | {"nazwa": "Opublikuj"}], "https://firma.example/raport"),
    ):
        a = okno(elementy, adres=adres)
        p = dzien(id_)
        kliknij(p, a)
        assert szkice.szkic(p.szkice[0]).wybory and a.klikniete == []


@pytest.mark.parametrize(
    ("elementy", "reszta"),
    [
        ([*RAPORT[:2], RAPORT[2] | {"nazwa": "Zapłać 49 zł"}], {}),
        ([*RAPORT[:2], RAPORT[2] | {"nazwa": "Usuń konto"}], {}),
        (RAPORT, {"tekst": "Do zapłaty: 129,00 zł"}),
        (RAPORT, {"luzem": True, "adres": "https://firma.example/czat"}),  # nie widać, do kogo pójdzie
    ],
)
def test_platnosc_usuniecie_i_niejasny_przycisk_maja_zwykla_karte(okno, id_, elementy, reszta):  # noqa: F811
    a = okno(elementy, **reszta)
    p = dzien(id_)
    kliknij(p, a)
    assert not szkice.szkic(p.szkice[0]).wybory and a.klikniete == []
