"""Strona po logowaniu u dostawcy: język przeglądarki i zawsze następny krok."""

import pytest

from openkamil import strona_powrotu as s


@pytest.mark.parametrize(
    ("naglowek", "jez"),
    [
        (None, "pl"),
        ("", "pl"),
        ("pl-PL,pl;q=0.9,en;q=0.8", "pl"),
        ("en-GB,en;q=0.9,pl;q=0.5", "en"),
        ("de-DE,de;q=0.9,en;q=0.5", "en"),
        ("de", "pl"),
        ("en;q=0,pl;q=0.1", "pl"),
        ("en;q=zepsute", "pl"),
    ],
)
def test_jezyk_z_przegladarki(naglowek, jez):
    assert s.jezyk(naglowek) == jez


def test_kazda_strona_mowi_co_dalej_w_swoim_jezyku():
    assert set(s.TEKSTY["pl"]) == set(s.TEKSTY["en"])
    for naglowek, dalej in (("pl", "Wróć do aplikacji"), ("en", "Go back to the OpenKamil app")):
        for r in (s.nie_polaczono("dostawca nie oddał kodu", naglowek), s.nie_polaczono("", naglowek, przerwane=True)):
            assert r.status_code == 400 and dalej in r.body.decode() and f'lang="{naglowek}"' in r.body.decode()
    assert "Dostawca nie oddał kodu." in s.nie_polaczono("dostawca nie oddał kodu", "pl").body.decode()
    assert "dostawca" not in s.nie_polaczono("dostawca nie oddał kodu", "en").body.decode().lower()


def test_nazwa_i_powod_nie_wstrzykna_html():
    assert "<img" not in s.polaczono("<img src=x>", "pl").body.decode()
    assert "<img" not in s.nie_polaczono("<img src=x>", "pl").body.decode()
