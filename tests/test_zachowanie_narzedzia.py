"""Kamil dostaje narzędzia, a nie reguły pod przypadki: prompt to tożsamość i ogólne zasady, blok <kamil_kontekst>
to fakty o tym, co jest podłączone, a jak z czegoś korzystać, mówi opis narzędzia, jego wynik albo błąd."""

import pytest

from openkamil import narzedzia, zachowanie

USLUGI = ("poczta_", "przegladarka_", "slack_napisz", "kod_uruchom", "baza_", "obsidian_", "dysk_", "zespol_")


def test_prompt_nie_ma_regul_pod_konkretne_uslugi():
    for nazwa in USLUGI:
        assert nazwa not in zachowanie.PROMPT, nazwa
    for strona in ("nbp.pl", "isap", "mail.google.com", "Kalendarz", "Arkusze"):
        assert strona not in zachowanie.PROMPT, strona


@pytest.mark.parametrize("wlasciciel", [False, True])
@pytest.mark.parametrize("przegladarka", [False, True])
def test_kontekst_to_krotkie_fakty(monkeypatch, przegladarka, wlasciciel):
    monkeypatch.setattr(zachowanie, "_przegladarka", lambda: przegladarka)
    pola = {"slack": True, "komputer": True, "rozmowa": True, "wlasciciel": wlasciciel}
    k = zachowanie.kontekst(narzedzia=True, internet=True, **pola)
    fakty = k.split("Co jest podłączone:\n")[1].split("\n")
    for linia in (x for x in fakty if x.startswith("- ")):
        assert len(linia) < 220, linia
    for regula in ("zgoda_czlowieka", "przegladarka_zatwierdz_klik", "nbp.pl", "Nie otwieraj", "Gdy zlecenie"):
        assert regula not in k, regula


def test_wskazowka_narzedzia_trafia_do_opisu_dla_modelu():
    postep = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "postep")
    opis = narzedzia.opis_dla_modelu(postep)
    assert opis.startswith(postep.opis) and postep.wskazowka in opis and "bez nazw narzędzi" in opis
    bez = next(n for n in narzedzia.NARZEDZIA if not n.wskazowka)
    assert narzedzia.opis_dla_modelu(bez) == bez.opis


@pytest.mark.parametrize(
    ("nazwa", "zasada"),
    [
        ("baza_lista", "baza_zapytanie (tylko odczyt)"),
        ("obsidian_szukaj", "[[linki]]"),
        ("dysk_lista", "nie pokazuj na kanale"),
        ("zespol_oddaj", "zespol_odmow"),
        ("pytania_zadaj", "nie powtarzaj pytań"),
    ],
)
def test_zasady_uslug_sa_przy_narzedziach(nazwa, zasada):
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == nazwa)
    assert zasada in narzedzia.opis_dla_modelu(n)


def test_prompt_bez_kagancow_przeniesionych_do_narzedzi():
    for regula in ("zwykle pomaga", "Aktualizuj", "tym razem nie zapamiętasz", "sam tego nie wyślesz", "wtyczki"):
        assert regula not in zachowanie.PROMPT, regula
    assert "popros_o_mozliwosc" in zachowanie.PROMPT
    assert "nie radź aktualizacji" in narzedzia.blad_programu(RuntimeError("x"))  # rady przy błędzie daje narzędzie


def test_kazde_nie_w_bloku_ma_droge_dalej():
    k = zachowanie.kontekst(narzedzia=False, internet=False)
    nie = [x for x in k.splitlines() if "tutaj" in x]
    assert len(nie) == 3
    for linia in nie:
        assert "aplikacji OpenKamil na komputerze właściciela" in linia, linia
    assert "popros_o_mozliwosc" in zachowanie.POCZTA_BRAK
