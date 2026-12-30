"""Jedna rzecz to jedno pytanie: pytanie „czy to zrobić” jest od razu kartą z treścią, a „Tak” nie daje drugiej karty."""

import pytest

from openkamil import narzedzia, pytania, pytanie_o_skutek, szkice
from openkamil.sterowanie import Zmiana
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401
from tests.test_pytania import praca as praca_w_watku  # noqa: F401
from tests.test_samo_tak import SPOTKANIE, TRESC, praca, wyslij, wznowiona

TAK_NIE = ("Tak", "Nie")


# --- pytanie o skutek -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "q,opcje",
    [
        ("Czy mam wysłać to na #biuro?", TAK_NIE),
        ("Podsumowanie gotowe. Wrzucić na #marketing: „Cześć! Mamy to.”?", ("Tak, wrzuć", "Nie")),
        ("Wysłać mail do anna@firma.pl?", TAK_NIE),
        ("Mogę usunąć te trzy pliki?", ("Usuń", "Zostaw")),
        ("Opłacić fakturę 120 zł dla Orange?", TAK_NIE),
        ("Should I post it to #marketing?", ("Yes", "No")),
        ("Do you want me to delete the old report?", ("Yes", "No")),
    ],
)
def test_pytanie_czy_to_zrobic_jest_karta(q, opcje):
    assert pytanie_o_skutek.znajdz(pytania.sprawdz([{"pytanie": q, "opcje": list(opcje)}])) == q


@pytest.mark.parametrize(
    "q,opcje",
    [
        ("Excel czy PDF?", ("Excel", "PDF")),
        ("Wysłać po polsku czy po angielsku?", ("Po polsku", "Po angielsku")),
        ("Kiedy wysłać raport?", ("Dziś", "Jutro")),
        ("Poprawić coś przed wysłaniem?", TAK_NIE),
        ("Dodać wykres do raportu?", TAK_NIE),
        ("Do kogo wysłać ofertę?", ("Ania", "Ola")),
        ("Wysłać dziś?", ("Dziś", "Jutro rano")),
        ("Który plik usunąć?", ("a.txt", "b.txt")),
        ("Czy raport ma mieć kwoty, które potem wyślesz klientowi?", TAK_NIE),
    ],
)
def test_zwykle_pytanie_zostaje(q, opcje):
    assert pytanie_o_skutek.znajdz(pytania.sprawdz([{"pytanie": q, "opcje": list(opcje)}])) == ""


def test_model_raz_slyszy_zeby_pokazac_sama_rzecz(praca_w_watku):  # noqa: F811
    p, _ = praca_w_watku
    zadaj = {"pytania": [{"pytanie": "Wysłać to na #marketing?", "opcje": list(TAK_NIE)}]}
    t = narzedzia.wywolaj(p, "pytania_zadaj", zadaj)[0]
    assert "wywołaj od razu narzędzie" in t and not p.pytania
    narzedzia.wywolaj(p, "pytania_zadaj", zadaj)  # upiera się: Kamil może się mylić, więc drogi nie blokujemy
    assert len(p.pytania) == 1


# --- „Tak” na pytaniu z treścią ---------------------------------------------------------------------------------------
PYTANIE = f"Wysłać na #marketing: „{TRESC}”?"


@pytest.mark.parametrize("odpowiedz", ["Tak", "Tak, wyślij", "tak, śmiało"])
def test_klikniete_tak_nie_daje_drugiej_karty(slack, odpowiedz):  # noqa: F811
    p = wznowiona(PYTANIE, odpowiedz)
    for _ in range(2):
        wyslij(p, "")
    assert [x[1] for x in slack.wpisy] == [TRESC]  # raz


@pytest.mark.parametrize(
    "pytanie,tresc", [(PYTANIE, f"{TRESC} I coś jeszcze."), (PYTANIE.replace("#marketing", "#biuro"), TRESC)]
)
def test_inna_tresc_albo_miejsce_to_nowa_karta(slack, pytanie, tresc):  # noqa: F811
    p = wznowiona(pytanie, "Tak")
    wyslij(p, "", tekst=tresc)
    assert slack.wpisy == [] and len(p.szkice) == 1


@pytest.mark.parametrize("odpowiedz", ["Nie", "Tak, ale najpierw popraw datę", "Tylko jeśli Ania się zgodzi"])
def test_inna_odpowiedz_niczego_nie_wysyla(slack, odpowiedz):  # noqa: F811
    p = wznowiona(PYTANIE, odpowiedz)
    wyslij(p, "")
    assert slack.wpisy == [] and len(p.szkice) == 1


def test_pozniejsze_nie_wysylaj_wygrywa_z_tak(slack):  # noqa: F811
    p = wznowiona(PYTANIE, "Tak")
    narzedzia.nowe_slowa(p, [Zmiana("jednak nie wysyłaj tego")])
    wyslij(p, "")
    assert slack.wpisy == [] and len(p.szkice) == 1


# --- samo „tak”, gdy czeka kilka kart ---------------------------------------------------------------------------------
@pytest.mark.parametrize("slowa,wyszlo", [("tak", 0), ("ok", 0), ("zatwierdzam wszystkie", 2)])
def test_samo_tak_przy_kilku_kartach(slack, slowa, wyszlo):  # noqa: F811
    for nr, tekst in (("z0", TRESC), ("z1", "Zupełnie o czym innym: w piątek biuro jest zamknięte.")):
        p = praca(SPOTKANIE, zlecenie=nr)
        p.aplikacja = "r1"
        wyslij(p, "", tekst=tekst)
    # Pierwsza próba pokazuje modelowi starszą kartę, druga mówi, że to osobna sprawa.
    narzedzia.wywolaj(p, "slack_napisz", {"kanal": "#marketing", "tekst": tekst, "zamiast": 0})
    assert len(szkice.czekajace(p.zlecajacy)) == 2
    q = praca(slowa, SPOTKANIE, zlecenie="z2")
    q.aplikacja = "r1"
    t = narzedzia.wywolaj(q, "szkice_zatwierdz", {narzedzia.ZGODA: slowa})[0]
    assert len(slack.wpisy) == wyszlo, t
    assert len(szkice.czekajace(p.zlecajacy)) == 2 - wyszlo


def test_samo_tak_przy_jednej_karcie_ja_zatwierdza(slack):  # noqa: F811
    p = praca(SPOTKANIE, zlecenie="z1")
    p.aplikacja = "r1"
    wyslij(p, "")
    q = praca("tak", SPOTKANIE, zlecenie="z2")
    q.aplikacja = "r1"
    narzedzia.wywolaj(q, "szkice_zatwierdz", {narzedzia.ZGODA: "tak"})
    assert [x[1] for x in slack.wpisy] == [TRESC]
