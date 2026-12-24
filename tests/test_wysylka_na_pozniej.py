"""Obietnica wysyłki na później: odbiorcę i drogę sprawdza się przy ustawianiu, nie w dniu wysyłki."""

from openkamil import rutyny, szkice
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

PROSBA = "W poniedziałek o 9:00 napisz do {}, że raport gotowy"


def ustaw(p, kanal: str, narzedzie: str = "slack_napisz"):
    wysylka = {"narzedzie": narzedzie, "argumenty": {"kanal": kanal, "tekst": "Raport gotowy."}}
    return wywolaj(
        p,
        "przypomnienie_ustaw",
        kiedy="w poniedziałek o 9:00",
        tekst="Raport",
        zadanie=f"Napisz do {kanal}, że raport gotowy.",
        wysylka=wysylka,
    )


def test_nieznana_osoba_od_razu_i_nic_nie_zapisane(zegar, slack):  # noqa: F811
    wynik, blad = ustaw(praca(PROSBA.format("@Celina")), "@Celina")
    assert blad and "nie ma w tym Slacku osoby „@Celina”" in wynik and "Nic nie zapisałem" in wynik
    assert "gotowy tekst" in wynik  # co dalej: dopytać albo przypomnieć samej osobie
    assert rutyny.lista() == [] and slack.wpisy == []


def test_dwie_pasujace_osoby_pytanie_teraz(zegar, slack):  # noqa: F811
    wynik, blad = ustaw(praca(PROSBA.format("@Ania")), "@Ania")
    assert blad and "Ania Nowak" in wynik and "Ania Lis" in wynik and rutyny.lista() == []


def test_znana_osoba_zapisuje_bez_wysylania_i_bez_karty(zegar, slack):  # noqa: F811
    p = praca(PROSBA.format("@Tomek"))
    wynik, blad = ustaw(p, "@Tomek")
    assert not blad, wynik
    assert len(rutyny.lista()) == 1
    assert slack.wpisy == [] and p.szkice == [] and szkice.czekajace(p.zlecajacy) == []


def test_brak_narzedzia_do_wysylki_mowi_dlaczego(zegar, slack):  # noqa: F811
    wynik, blad = ustaw(praca(PROSBA.format("@Tomek")), "@Tomek", narzedzie="teams_napisz")
    assert blad and "Teams" in wynik and rutyny.lista() == []


def test_stale_zadanie_tez_sprawdza_odbiorce(zegar, slack):  # noqa: F811
    p = praca("codziennie o 9 pisz do @Celiny, jak idzie")
    wynik, blad = wywolaj(
        p,
        "rutyna_zaloz",
        tresc="Napisz do Celiny, jak idzie.",
        nazwa="pytanie",
        wysylka={"narzedzie": "slack_napisz", "argumenty": {"kanal": "@Celina", "tekst": "Jak idzie?"}},
    )
    assert blad and "Celina" in wynik and rutyny.lista() == []
