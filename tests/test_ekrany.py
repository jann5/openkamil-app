"""Gdzie jest dane ustawienie: Kamil dostaje drogę, którą okno zamienia na przycisk."""

import re
from pathlib import Path

import pytest

from openkamil import ekrany

I18N = Path(__file__).resolve().parents[1] / "web/aplikacja/src/i18n"
# Przy prawdziwym Kamilu te strony tylko przekierowują (MAKIETY w Ustawienia.tsx), więc nikogo tam nie wysyłamy.
MAKIETY = {"bezpieczenstwo", "powiadomienia", "automatyzacje", "uprawnienia"}
# Strona drugiego komputera jest schowana, dopóki funkcja jest wyłączona (drugi_komputer), więc Kamil o niej nie mówi.
SCHOWANE = {"urzadzenia"}


def _nazwy(tekst: str) -> dict[str, str]:
    tekst = re.search(r"^    (?:pozycje|strony): \{$(.*?)^    \},$", tekst, re.S | re.M).group(1)
    return dict(re.findall(r"^\s+(\w+): \{\s*nazwa: '([^']+)'", tekst, re.M))


@pytest.mark.parametrize("jezyk", ["pl", "en"])
def test_nazwy_sa_te_same_co_w_menu_okna(jezyk):
    for plik, spis in (("ustawienia", ekrany.USTAWIENIA), ("wiedzaKamila", ekrany.WIEDZA)):
        z_okna = _nazwy((I18N / jezyk / f"{plik}.ts").read_text(encoding="utf-8"))
        assert {i: getattr(e, jezyk) for i, e in spis.items()} == {
            i: n for i, n in z_okna.items() if i not in MAKIETY | SCHOWANE
        }


def test_makiety_sa_te_same_co_w_oknie():
    ts = (I18N.parent / "app/Ustawienia.tsx").read_text(encoding="utf-8")
    kawalek = re.search(r"const MAKIETY.*?\{(.*?)\};", ts, re.S).group(1)
    assert set(re.findall(r"(\w+): '", kawalek)) == MAKIETY


@pytest.mark.parametrize(
    ("czego", "ekran"),
    [
        ("ciemny motyw", "Wygląd"),
        ("większe litery, rozmiar tekstu", "Wygląd"),
        ("odłączyć Gmaila", "Aplikacje i poczta"),
        ("podłączyć Slacka", "Komunikatory"),
        ("cofnąć zgodę na wysyłanie", "Na co Kamil ma zgodę"),
        ("zapisane hasło do strony", "Hasła Kamila"),
        ("gdzie wpisać NIP firmy", "Firma i cennik"),
        ("zaprosić nową osobę do zespołu", "Zespół"),
        ("co o mnie pamiętasz", "Pamięć"),
        ("pobrać kopię danych", "Dane i prywatność"),
        ("mikrofon", "Dostęp do Maca"),
        ("dark mode", "Wygląd"),
        ("add another ChatGPT account", "Konta AI"),
        ("wyłączyć dźwięk", "Ogólne"),
        ("język okna", "Ogólne"),
    ],
)
def test_znajduje_po_zwyklych_slowach(czego, ekran):
    assert ekrany.znajdz(czego)[0][1].pl == ekran


def test_wynik_mowi_co_napisac_i_nigdy_nie_jest_pusty():
    w = ekrany._wykonaj(None, {"czego": "ciemny motyw"})
    assert "Ustawienia › Wygląd" in w and "Settings › Appearance" in w
    calosc = ekrany._wykonaj(None, {"czego": "xyzq"})
    assert all(ekrany.droga(k, e) in calosc for k, e in ekrany.WSZYSTKIE)
