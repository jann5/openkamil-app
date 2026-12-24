"""Kreska do wpisania dochodzi do człowieka taka, jaką napisał Kamil; `__słowo__` dalej jest pogrubieniem."""

import pytest

from openkamil.kanaly.discord_format import na_discorda
from openkamil.kanaly.email_wiadomosc import zwykly_tekst
from openkamil.kanaly.slack_format import na_slacka
from openkamil.kanaly.telegram_format import na_telegram

DO_WPISANIA = [
    "podpis: __________",
    "Invoice no. _____, due ____",
    "___ zł i ___ zł",
    "Data: ___/___/2026, godz. __:__",
    "Data: __.__.2026 r.",
    "____________________          ____________________",
    "Imię: __ Nazwisko: __",
    "Kwota:________zł",
    "plik_nr__2.xlsx",
    "________________",
]
KANALY = {
    "slack": na_slacka,
    "telegram": na_telegram,
    "discord": lambda t: na_discorda(t).replace("\\_", "_"),
    "email": zwykly_tekst,
}


@pytest.mark.parametrize("kanal", KANALY)
@pytest.mark.parametrize("tekst", DO_WPISANIA)
def test_kreska_do_wpisania_zostaje(kanal, tekst):
    assert KANALY[kanal](tekst) == tekst
    assert KANALY[kanal](f"Umowa:\n{tekst}\nKoniec") == f"Umowa:\n{tekst}\nKoniec"


def test_pogrubienie_obok_kreski():
    t = "**Podpis:** ______ i __data__: ____"
    assert na_slacka(t) == "*Podpis:* ______ i *data*: ____"
    assert na_telegram(t) == "<b>Podpis:</b> ______ i <b>data</b>: ____"
    assert zwykly_tekst(t) == "Podpis: ______ i data: ____"
    assert na_discorda(t) == r"**Podpis:** \_\_\_\_\_\_ i __data__: \_\_\_\_"
    assert na_slacka("**Nr ____**") == "*Nr ____*"
    assert na_slacka("___ważne___") == "*_ważne_*"


def test_naglowek_i_link_z_kreska():
    assert na_slacka("## Umowa nr ____ z **2026**") == "*Umowa nr ____ z 2026*"
    assert na_telegram("## Umowa nr ____") == "<b>Umowa nr ____</b>"
    assert na_slacka("[__wzór__ ___](https://a.pl)") == "<https://a.pl|wzór ___>"


def test_discord_nie_rusza_kodu_i_adresow():
    t = "`a____b` https://a.pl/x____y __init__"
    assert na_discorda(t) == t
    assert na_discorda("```\n______\n```") == "```\n______\n```"


def test_linia_oddzielajaca_dalej_znika():
    for linia in ("---", "***", "___", "- - -", "----------"):
        assert na_slacka(f"a\n{linia}\nb") == "a\nb"
