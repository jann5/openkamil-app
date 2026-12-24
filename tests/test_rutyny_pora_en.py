"""Pora po angielsku: te same zasady co po polsku, bo angielskie słowa zamieniamy na polską porę."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil.rutyny import pora, pora_en

STREFA = "Europe/Warsaw"
TERAZ = datetime(2026, 12, 22, 8, 0, tzinfo=ZoneInfo(STREFA))  # wtorek


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("Every day at 7:00", "every day at 7:00"),
        ("every morning at 9 am", "every day at 9:00"),
        ("daily at 9pm", "every day at 21:00"),
        ("send me the report every evening at 6", "every day at 18:00"),
        ("On weekdays at 8:30", "on weekdays at 8:30"),
        ("Monday to Friday at 9", "on weekdays at 9:00"),
        ("On Mondays at 9:00", "on Mondays at 9:00"),
        ("every monday and thursday at 4:15 pm", "on Mondays and Thursdays at 16:15"),
        ("Every Mon, Wed and Fri at noon", "on Mondays, Wednesdays and Fridays at 12:00"),
        ("On Fridays at 16:00", "on Fridays at 16:00"),
        ("on the last day of every month at 5 pm", "on the last day of every month at 17:00"),
        ("on the 15th of every month at 10", "on the 15th of every month at 10:00"),
        ("every hour", "every hour"),
        ("every 2 hours", "every 2 hours"),
        ("every 30 minutes", "every 30 minutes"),
        ("every half an hour", "every 30 minutes"),
    ],
)
def test_stala_pora_po_angielsku(tekst, opis):
    p = pora.rozpoznaj(tekst)
    assert p is not None and pora_en.opis(p) == opis


def test_pierwszy_dzien_miesiaca_bez_godziny_ma_godzine_domyslna():
    en, pl = pora.rozpoznaj("First day of the month"), pora.rozpoznaj("pierwszego dnia miesiąca")
    assert en == pl and en is not None


@pytest.mark.parametrize(
    "tekst, pl",
    [
        ("Tomorrow at 10:00", "jutro o 10:00"),
        ("remind me tomorrow at 3 pm to call Ola", "jutro o 15:00"),
        ("In 10 minutes", "za 10 minut"),
        ("in half an hour", "za 30 minut"),
        ("in two hours", "za 2 godziny"),
        ("on Friday at 9", "w piątek o 9:00"),
        ("on January 5th at 8 am", "5.01 o 8:00"),
        ("on 5 January at 8 am", "5.01 o 8:00"),
        ("2027-01-05 at 8:00", "5.01.2027 o 8:00"),
        ("2027-01-05 8:00", "5.01.2027 o 8:00"),
        ("2027-01-05 3 pm", "5.01.2027 o 15:00"),
        ("5.01.2027 at 8", "5.01.2027 o 8:00"),
        ("today at 5 pm", "dziś o 17:00"),
        ("the day after tomorrow at 12", "pojutrze o 12:00"),
    ],
)
def test_jednorazowy_termin_jest_ten_sam_co_po_polsku(tekst, pl):
    en = pora.termin(tekst, TERAZ, STREFA)
    assert en is not None and en == pora.termin(pl, TERAZ, STREFA)


@pytest.mark.parametrize(
    "tekst",
    ["every 3 weeks at 9", "every other day", "biweekly on Friday at 9", "twice a day", "every first Monday "
     "of the month", "co drugi dzień o 9", "co 3 tygodnie o 9"],
)  # fmt: skip
def test_rzadszego_powtarzania_nie_zamieniamy_na_podobne(tekst):
    assert pora.rozpoznaj(tekst) is None and pora.termin(tekst, TERAZ, STREFA) is None


@pytest.mark.parametrize(
    "tekst", ["zrób daily o 9", "weekly report co poniedziałek o 8", "jutro o 10 daily standup", "codziennie o 9"]
)
def test_polska_pora_zostaje_nietknieta(tekst):
    assert pora_en.po_polsku(tekst) is None


@pytest.mark.parametrize("tekst", ["write the weekly report", "summarise the meeting", "50% off at the shop", "", "ok"])
def test_zwykly_tekst_to_nie_pora(tekst):
    assert pora.rozpoznaj(tekst) is None and pora.termin(tekst, TERAZ, STREFA) is None


def test_niejasnej_daty_nie_zgadujemy():
    assert pora.termin("on 5/6 at 9", TERAZ, STREFA) is None


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("make it at 7:30", "on Mondays at 7:30"),
        ("every Tuesday at 10", "on Tuesdays at 10:00"),
        ("on Tuesdays", "on Tuesdays at 14:00"),
        ("every morning", "every day at 9:00"),
    ],
)
def test_poprawka_po_angielsku_zmienia_to_samo_co_po_polsku(tekst, opis):
    baza = pora.Pora(pora.TYGODNIOWO, 14, 0, dni=(0,))
    nowa = pora.zmieniona(baza, tekst)
    assert nowa is not None and pora_en.opis(nowa) == opis


@pytest.mark.parametrize("tekst", ["every third Tuesday at 10", "co trzeci wtorek o 10", "co 3 tygodnie o 10"])
def test_poprawka_na_rzadsze_powtarzanie_niczego_nie_udaje(tekst):
    assert pora.zmieniona(pora.Pora(pora.TYGODNIOWO, 14, 0, dni=(0,)), tekst) is None


@pytest.mark.parametrize(
    "tekst, opis",
    [
        ("every day at 9 except weekends", "w dni robocze o 9:00"),
        ("daily at 9 excluding weekends", "w dni robocze o 9:00"),
        ("every day except Sunday at 8", "w poniedziałki, wtorki, środy, czwartki, piątki i soboty o 8:00"),
        ("weekdays except Fridays at 9", "w poniedziałki, wtorki, środy i czwartki o 9:00"),
    ],
)
def test_wyjatki_po_angielsku(tekst, opis):
    assert pora.rozpoznaj(tekst).opis() == opis


@pytest.mark.parametrize(
    "tekst",
    ["every day at 8 and 4 pm", "every day at 8am and 5pm", "every hour from 8 to 16", "every hour on weekdays",
     "first business day of every month"],
)  # fmt: skip
def test_po_angielsku_tez_nie_ustawiamy_po_cichu_czegos_innego(tekst):
    assert pora.rozpoznaj(tekst) is None
