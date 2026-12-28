"""Numer telefonu z pliku zostaje na liście tak, jak go zapisano."""

from __future__ import annotations

import pytest

from openkamil import listy


@pytest.mark.parametrize(
    ("nazwa", "tekst", "typ"),
    [
        ("Telefon", "600 100 200", "tekst"),
        ("Tel. kom.", "22 555 01 02", "tekst"),
        ("Phone number", "600 100 200", "tekst"),
        ("NIP", "525 000 10 09", "tekst"),
        ("Kontakt", "+48 600 100 200", "tekst"),
        ("Kontakt", "0600 100 200", "tekst"),
        ("Obrót", "600 100 200", "liczba"),
        ("Ile telefonów", "12", "liczba"),
        ("Hotel", "3", "liczba"),
    ],
)
def test_typ_kolumny_z_pliku(nazwa, tekst, typ):
    assert listy._typ([(tekst, tekst)], nazwa) == typ
