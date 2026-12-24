"""„Do 10 minut”, „w ciągu godziny”: zwykłe określenia czasu to termin od razu, bez dopytywania."""

from datetime import UTC, datetime

import pytest

from openkamil.rutyny import czekanie
from openkamil.rutyny.pora import termin

WARSZAWA = "Europe/Warsaw"
TERAZ = datetime(2026, 12, 22, 1, 6, tzinfo=UTC)  # 2:06 w Warszawie


@pytest.mark.parametrize(
    "slowa,godzina",
    [
        ("jak do 10 minut nikt tu nie potwierdzi sali, napisz na social ze szkolenie z RODO przelozone", (2, 16)),
        ("Jeśli do kwadransa nikt nie odpisze, przypomnij mi", (2, 21)),
        ("jeżeli do pół godziny nie będzie pliku, napisz do Ani", (2, 36)),
        ("w ciągu godziny", (3, 6)),
        ("sprawdź to w ciągu najbliższych 20 minut", (2, 26)),
        ("przez najbliższe pół godziny czekaj na potwierdzenie", (2, 36)),
        ("w ciagu 2 godzin", (4, 6)),
        ("za kwadrans", (2, 21)),
        ("if nobody confirms within 10 minutes, post on social", (2, 16)),
        ("check it in the next half hour", (2, 36)),
        ("remind me within an hour", (3, 6)),
    ],
)
def test_od_teraz(slowa, godzina):
    p = termin(slowa, TERAZ, WARSZAWA)
    assert p is not None and (p.data, p.godzina, p.minuta) == ("2026-12-22", *godzina), p


@pytest.mark.parametrize(
    "slowa,godzina",
    [
        ("przypomnij o 9, żeby skrócić przerwę do 10 minut", (9, 0)),
        ("jak do godziny 15 nikt nie potwierdzi, o 15 napisz do Ani", (15, 0)),
        ("jutro o 8 przypomnij, że w ciągu godziny trzeba oddać raport", (8, 0)),
    ],
)
def test_podana_godzina_wygrywa(slowa, godzina):
    p = termin(slowa, TERAZ, WARSZAWA)
    assert p is not None and (p.godzina, p.minuta) == godzina, p


def test_do_bez_warunku_to_tresc():
    assert termin("przypomnij mi skrócić przerwę do 10 minut", TERAZ, WARSZAWA) is None


@pytest.mark.parametrize(
    "slowa,godzina",
    [
        ("jak do 10 minut nikt tu nie potwierdzi sali, napisz na social ze szkolenie z RODO przelozone", (2, 16)),
        ("w ciągu najbliższych 20 minut", (2, 26)),
        ("w przeciągu godziny", (3, 6)),
    ],
)
def test_termin_czekania_ze_slow(slowa, godzina):
    p = czekanie.termin_ze_slow([slowa], TERAZ, WARSZAWA)
    assert p is not None and (p.godzina, p.minuta) == godzina, p
