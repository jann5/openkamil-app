"""Wiadomość z „Dzień dobry [imię]” nie wychodzi do ludzi sama: Kamil wypełnia, a gdy nie wie, decyduje człowiek."""

import pytest

from openkamil import narzedzia, niewypelnione, szkice, zgody
from openkamil.jezyk_okna import po_angielsku
from tests.test_powtorki import ANIA, CYTAT, baza, napisz, proba  # noqa: F401

PUSTE = "Cześć [imię], dostawa będzie [data dostawy]."


@pytest.mark.parametrize(
    ("tekst", "miejsca"),
    [
        (PUSTE, ["[imię]", "[data dostawy]"]),
        ("Dear {{first_name}}, your order <order number> is late.", ["{{first_name}}"]),
        ("Hi [Your Name], we meet on [Date].", ["[Your Name]", "[Date]"]),
        ("Hello {name}, best, <your name>", ["{name}", "<your name>"]),
        ("Nie wiem jeszcze: [...] i […]", ["[...]", "[…]"]),
        ("Termin: XX.XX.2026, godzina XX:XX, kwota XXX zł", ["XX.XX.2026", "XX:XX", "XXX"]),
        ("Kwota: ________ zł", ["Kwota: ________"]),
        ("Data podpisania: ..........", ["Data podpisania: .........."]),
        ("[Nazwa firmy] i jeszcze raz [Nazwa firmy]", ["[Nazwa firmy]"]),
        ("[wpisz kwotę]", ["[wpisz kwotę]"]),
    ],
)
def test_znajduje_puste_miejsca(tekst, miejsca):
    assert niewypelnione.znajdz(tekst) == miejsca


@pytest.mark.parametrize(
    "tekst",
    [
        "",
        "[PILNE] Faktura [nr 12/2026] i [JIRA-12], [termin: piątek 10:00].",
        "Szczegóły: [link](https://przyklad.pl) i <https://przyklad.pl|nasza strona>, <@U123>",
        "- [ ] zadzwonić\n- [x] napisać",
        "Pozdrawiam\n____________________\nOd: Ania\nTemat: umowa",
        "Hmm..... zobaczymy. No i... tak",
        "Rozmiar XXL, XXX Liceum, wiek XX. Strona 12.12.2026.",
        "W szablonie wpisz `{{imie}}`:\n```\nHej {imie}\n```",
        "Kod strony to <title> i <time>.",
        "Kwota: 1200 zł, cena [netto] bez zmian",
    ],
)
def test_zwykla_wiadomosc_nie_ma_pustych_miejsc(tekst):
    assert niewypelnione.znajdz(tekst) == []


def test_kamil_najpierw_wypelnia_sam_i_wtedy_wychodzi_bez_karty(napisz):  # noqa: F811
    n, wyslane = napisz
    p = proba()
    odp = narzedzia._uruchom(p, n, {"do": "marek", "tekst": PUSTE, **CYTAT})
    assert "[imię], [data dostawy]" in odp and "jeszcze raz" in odp
    assert wyslane == [] and p.szkice == [] and "probna_wiadomosc" not in p.uzyte
    pelna = {"do": "marek", "tekst": "Cześć Marku, dostawa będzie 5 stycznia.", **CYTAT}
    assert "wysłane do marek" in narzedzia._uruchom(p, n, pelna)
    assert len(wyslane) == 1


@pytest.mark.parametrize("stala", [False, True])
def test_gdy_nie_wie_decyduje_czlowiek_nawet_przy_zgodzie(napisz, stala):  # noqa: F811
    n, wyslane = napisz
    a = {"do": "marek", "tekst": PUSTE, **CYTAT}
    if stala:
        d = zgody.Dzialanie(ANIA, zgody.SLACK_DM, ("slack:T1:marek",), "cześć", narzedzie="probna_wiadomosc")
        zgody.udziel(d, zgody.Przycisk(ANIA))
    p = proba()
    narzedzia._uruchom(p, n, dict(a))
    odp = narzedzia._uruchom(p, n, dict(a))
    assert "czeka na zgodę" in odp and "puste miejsca" in odp and wyslane == []
    sz = szkice.szkic(p.szkice[0])
    assert sz.podglad.startswith("Zostały puste miejsca: [imię], [data dostawy].") and PUSTE in sz.podglad
    assert "czeka na zgodę" in narzedzia._uruchom(p, n, dict(a)) and len(p.szkice) == 1  # bez drugiej karty
    po_przerwie = proba()  # to samo zlecenie podjęte od nowa: karta dalej czeka, treść nie wychodzi
    assert "czeka na zgodę" in narzedzia._uruchom(po_przerwie, n, dict(a)) and wyslane == []
    assert po_przerwie.szkice == p.szkice
    assert szkice.zatwierdz(sz.id, ANIA).ok and wyslane[0]["tekst"] == PUSTE  # człowiek może tak chcieć


def test_szkic_i_plik_moga_miec_miejsca_do_wpisania():
    assert niewypelnione.w_wiadomosci(zgody.Dzialanie(ANIA, zgody.PLIK, (), PUSTE)) == []
    assert niewypelnione.w_wiadomosci(None) == []


def test_wzor_wyslany_sobie_nie_pyta():
    d = zgody.Dzialanie(ANIA, zgody.SLACK_DM, (ANIA,), PUSTE)
    assert niewypelnione.w_wiadomosci(d) == []
    assert niewypelnione.w_wiadomosci(zgody.Dzialanie(ANIA, zgody.SLACK_DM, (ANIA, "slack:T1:marek"), PUSTE)) != []


def test_karta_mowi_to_tez_po_angielsku():
    en = po_angielsku(niewypelnione.na_karte(["[your name]"]))
    assert en == "Some blanks are still empty: [your name]. Fill them in with “Change”. “Approve” sends it as is."


def test_dluga_lista_jest_skrocona():
    assert niewypelnione.na_karte([f"[data {x}]" for x in "abcdefgh"]).count("[data") == niewypelnione.MAX_MIEJSC
