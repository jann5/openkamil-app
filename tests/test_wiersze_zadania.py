"""Stałe zadanie z gotową treścią gubiło podział na wiersze, cennik z 5 wierszy szedł na kanał jednym ciągiem."""

from openkamil import rutyny
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

CENNIK = "Cennik (netto):\n•  K-1   10 zł\n• K-2 20 zł\n\n\n\n• K-3 30 zł  "
ZAPISANY = "Cennik (netto):\n• K-1 10 zł\n• K-2 20 zł\n\n• K-3 30 zł"


def tresci() -> list[str]:
    return [r["tresc"] for r in rutyny.lista()]


def test_tresc_stalego_zadania_zachowuje_wiersze(zegar):  # noqa: F811
    p = praca("codziennie o 9 wysyłaj tutaj ten cennik")
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc=CENNIK, nazwa="cennik")
    assert not blad, wynik
    assert tresci() == [ZAPISANY]
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc=" ".join(CENNIK.split()), nazwa="cennik")
    assert not blad and "już jest" in wynik, wynik
    assert tresci() == [ZAPISANY]


def test_zmiana_tresci_zachowuje_wiersze(zegar):  # noqa: F811
    wynik, blad = wywolaj(
        praca("codziennie o 9 napisz dzień dobry"), "rutyna_zaloz", tresc="napisz dzień dobry", nazwa="powitanie"
    )
    assert not blad, wynik
    id_ = rutyny.lista()[0]["id"]
    p = praca(f"w zadaniu nr {id_} wysyłaj teraz cennik")
    wynik, blad = wywolaj(p, "rutyna_zmien", numer=id_, akcja="zmien", tresc=CENNIK)
    assert not blad, wynik
    assert tresci() == [ZAPISANY]


def test_przypomnienie_z_lista_zachowuje_wiersze(zegar):  # noqa: F811
    p = praca("jutro o 9 przypomnij mi:\n- faktura\n- paczka")
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", tekst="- faktura\n- paczka")
    assert not blad, wynik
    assert tresci() == ["- faktura\n- paczka"]
