"""Pytania do osób i przypomnienia z listy nie mają daty końca: prośba o nią nie może zginąć po cichu."""

import pytest

from openkamil import narzedzia, szkice
from openkamil import przypomnienia_narzedzia as pn
from openkamil import zbieranie_narzedzia as zn
from tests.test_przypomnienia_listy import DNI, nie, prosba
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import lista, praca  # noqa: F401
from tests.test_zbieranie import SZEF, biuro, karta  # noqa: F401
from tests.test_zbieranie import praca as od_szefa


@pytest.fixture
def targi(biuro):  # noqa: F811
    lista(DNI)
    return biuro


def slowa(tekst: str):
    p = od_szefa()
    p.slowa = (tekst,)
    return p


def odmowa(tekst: str, kiedy: str, **a) -> str:
    args = {"osoby": ["@Ania Nowak"], "pytanie": "Co dziś robisz?", "kiedy": kiedy} | a
    wynik, zle = narzedzia.wywolaj(slowa(tekst), zn.ZBIERZ, args)
    assert zle, wynik
    assert not [s for s in szkice.czekajace(SZEF) if s.narzedzie == zn.ZBIERZ]
    return wynik


@pytest.mark.parametrize(
    ("tekst", "kiedy", "nie_uzylem"),
    [
        ("pytaj Anię w piątki o 9 do 31 stycznia", "w piątki o 9", "„do 31 stycznia”"),
        ("pytaj Anię w piątki o 9", "w piątki o 9 do 31 stycznia", "„do 31 stycznia”"),
        ("pytaj Anię w piątki o 9 do końca miesiąca", "w piątki o 9", "„do końca miesiąca”"),
        ("ask Ania every Friday at 9, 5 times", "every Friday at 9", "„5 times”"),
        ("pytaj Anię do 31 stycznia w piątki o 9", "w piątki o 9", "„do 31 stycznia”"),
    ],
)
def test_pytanie_z_koncem_nic_nie_zapisuje(biuro, tekst, kiedy, nie_uzylem):  # noqa: F811
    wynik = odmowa(tekst, kiedy)
    assert nie_uzylem in wynik and "Nic nie zapisano" in wynik and "bez końca" in wynik


def test_po_zgodzie_na_bez_konca_karta_mowi_czego_nie_ustawia(biuro):  # noqa: F811
    k = karta(slowa("pytaj w piątki o 9 do 31 stycznia"), kiedy="w piątki o 9 bez końca")
    assert "Bez daty końca. Nie ustawiam: „do 31 stycznia”" in k.podglad
    assert "Kiedy: w piątki o 9:00" in k.podglad


def test_tak_po_pytaniu_o_koniec_pamieta_poprzednia_wiadomosc(biuro):  # noqa: F811
    p = od_szefa()
    p.slowa = ("o 9", "pytaj Anię w piątki do 31 stycznia")
    wynik, zle = narzedzia.wywolaj(
        p, zn.ZBIERZ, {"osoby": ["@Ania Nowak"], "pytanie": "Co dziś robisz?", "kiedy": "w piątki o 9"}
    )
    assert zle and "„do 31 stycznia”" in wynik, wynik


@pytest.mark.parametrize(
    ("tekst", "args"),
    [
        (
            "pytaj w poniedziałki o 9, odpowiedzi do piątku",
            {"kiedy": "w poniedziałki o 9", "do_kiedy": "do piątku o 15"},
        ),
        ("pytaj w poniedziałki o 9 do piątku", {"kiedy": "w poniedziałki o 9 do piątku", "do_kiedy": "do piątku"}),
        ("zapytaj jutro o 9, czy oferta jest ważna do 31 stycznia", {"kiedy": "jutro o 9"}),
        (
            "pytaj w piątki o 9: „Czy umowa obowiązuje do 31 stycznia?”",
            {"kiedy": "w piątki o 9", "pytanie": "Czy umowa obowiązuje do 31 stycznia?"},
        ),
    ],
)
def test_termin_odpowiedzi_i_tresc_to_nie_koniec(biuro, tekst, args):  # noqa: F811
    assert "Nie ustawiam" not in karta(slowa(tekst), **args).podglad


def test_termin_odpowiedzi_bez_pola_prowadzi_do_pola(biuro):  # noqa: F811
    assert "podaj go w polu do_kiedy" in odmowa("pytaj w poniedziałki o 9, do piątku", "w poniedziałki o 9")


def test_przypomnienia_z_listy_z_koncem_nic_nie_zapisuja(targi):
    for tekst, args in (
        ("przypominaj z listy Targi codziennie o 8 przez dwa tygodnie", {"kiedy": "codziennie o 8"}),
        ("przypominaj z listy Targi", {"kiedy": "w piątki o 9 do 31 stycznia"}),
        ("przypominaj z listy Targi do końca miesiąca", {}),
    ):
        p = praca("D_U_SZEF")
        p.slowa = (tekst,)
        assert "Przypomnieniom z listy nie da się ustawić końca" in nie(p, **args)
    assert not [s for s in szkice.czekajace(SZEF) if s.narzedzie == pn.PRZYPOMINAJ]


@pytest.mark.usefixtures("najpierw_karta")
def test_przypomnienia_z_listy_bez_konca_po_zgodzie(targi):
    p = praca("D_U_SZEF")
    p.slowa = ("przypominaj z listy Targi codziennie o 8 przez dwa tygodnie",)
    k = prosba(p, kiedy="codziennie o 8 bez końca")
    assert "Bez daty końca. Nie ustawiam: „przez dwa tygodnie”" in k.podglad
    assert "codziennie o 8:00" in k.podglad
    p.slowa = ("przypominaj z listy Targi bez końca",)
    assert "Nie ustawiam" not in prosba(p, kiedy="bez końca").podglad
