"""„o 3:00” to 3:00, gołe „o 3” wymaga pytania, a pytanie Kamila na karcie nie jest słowami osoby.

Na żywo: „codziennie o 3:00 napisz mi…” zapisało się na 15:00, a po kliknięciu „O 3:00 w nocy” poprawka była odrzucana
jako „kilka godzin (3:00, 15:00)”."""

import pytest

from openkamil import pytania, rutyny
from openkamil.rutyny import pora, terminy
from tests.test_kilka_terminow import kiedy_wszystkie
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# START: śr 16.12.2026, 8:00 w Warszawie

PROSBA = "codziennie o {} napisz mi, jakie pliki są w folderze biuro/oferty"


def zaloz(p, **argumenty) -> tuple[str, bool]:
    return wywolaj(p, "rutyna_zaloz", tresc="lista plików", nazwa="pliki", **argumenty)


def po_karcie(slowa: str, odpowiedz: str, pytanie: str):
    karta = pytania.Pytanie(pytanie, ("O 3:00 w nocy", "O 15:00"))
    a = pytania.Ankieta("a", (karta,), "slack:T1:U_ANIA", "Ania", 0.0, [odpowiedz], zadanie=slowa)
    p = praca(slowa)
    p.zadanie = pytania.polecenie_wznowienia(a)
    return p


def stale() -> list[str]:
    return [r["kiedy"] for r in rutyny.lista()]


@pytest.mark.parametrize("godzina", ["3:00", "3:30", "4:15", "4:20", "5:00", "03:00", "4.15"])
def test_godzina_cyframi_znaczy_dokladnie_te_godzine(zegar, godzina):  # noqa: F811
    h, m = (int(x) for x in godzina.replace(".", ":").split(":"))
    wynik, blad = zaloz(praca(PROSBA.format(godzina)))
    assert not blad, wynik
    assert stale() == [f"codziennie o {h}:{m:02d}"]
    assert terminy.godziny(PROSBA.format(godzina)) == {h}


@pytest.mark.parametrize("godzina", ["3:00", "4:15", "5:00"])
def test_jednorazowe_o_swicie_cyframi_nie_przechodzi_na_popoludnie(zegar, godzina):  # noqa: F811
    slowa = f"jutro o {godzina} przypomnij mi o pociągu"
    wynik, blad = wywolaj(praca(slowa), "przypomnienie_ustaw", tekst="pociąg", kiedy="2026-12-17 17:00")
    assert blad and "nie zgadza się" in wynik
    wynik, blad = wywolaj(praca(slowa), "przypomnienie_ustaw", tekst="pociąg")
    assert not blad, wynik
    assert kiedy_wszystkie() == [f"17.12 0{godzina}"]


@pytest.mark.parametrize(
    ("tekst", "godziny"),
    [("o 5:00 po południu", {5, 17}), ("at 3 about the invoice", {15}), ("o 3 o fakturze", {15})],
)
def test_pora_dnia_i_gola_godzina(tekst, godziny):
    assert terminy.godziny(tekst) == godziny


def test_angielskie_at_bez_minut_to_nie_zapis_24_godzinny():
    assert pora.rozpoznaj("every day at 3").opis() == "codziennie o 15:00"
    assert pora.rozpoznaj("every day at 3:00").opis() == "codziennie o 3:00"


@pytest.mark.parametrize("kiedy", [None, "codziennie o 3", "codziennie o 3:00"])
def test_gole_o_3_w_stalym_zadaniu_kaze_zapytac(zegar, kiedy):  # noqa: F811
    wynik, blad = zaloz(praca(PROSBA.format("3")), **({"kiedy": kiedy} if kiedy else {}))
    assert blad and "3:00 w nocy czy 15:00" in wynik and "nic nie zapisano" in wynik
    assert stale() == []


def test_gole_o_3_z_popoludniem_od_modelu_przechodzi(zegar):  # noqa: F811
    wynik, blad = zaloz(praca(PROSBA.format("3")), kiedy="codziennie o 15:00")
    assert not blad, wynik
    assert stale() == ["codziennie o 15:00"]


@pytest.mark.parametrize(
    ("godzina", "odpowiedz", "zapisane"),
    [("3", "O 3:00 w nocy", "3:00"), ("3", "O 15:00", "15:00"), ("3:00", "O 3:00 w nocy", "3:00")],
)
def test_odpowiedz_z_karty_rozstrzyga_godzine(zegar, godzina, odpowiedz, zapisane):  # noqa: F811
    p = po_karcie(PROSBA.format(godzina), odpowiedz, "O której: w nocy czy o 15:00?")
    wynik, blad = zaloz(p)
    assert not blad, wynik
    assert stale() == [f"codziennie o {zapisane}"]


@pytest.mark.parametrize("godzina", ["3", "3:00"])
def test_poprawka_po_pytaniu_z_polem_kiedy_przechodzi(zegar, godzina):  # noqa: F811
    assert not zaloz(praca(PROSBA.format("15")))[1]
    pytanie = f"Zapisało się na 15:00, choć piszesz o {godzina}. O której ma chodzić?"
    p = po_karcie(PROSBA.format(godzina), "O 3:00 w nocy", pytanie)
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="zmien", kiedy="codziennie o 03:00")
    assert not blad, wynik
    assert stale() == ["codziennie o 3:00"]


def test_godzina_z_pytania_kamila_nie_jest_slowami_osoby(zegar):  # noqa: F811
    p = po_karcie(PROSBA.format("9"), pytania.ZDECYDUJ, "Czy wysyłać też o 16:00 i w nocy?")
    wynik, blad = zaloz(p)
    assert not blad, wynik
    assert stale() == ["codziennie o 9:00"]


def test_polecenie_po_dwoch_kartach_bez_pytan():
    def karta(pytanie, odpowiedz, zadanie):
        a = pytania.Ankieta(
            "a", (pytania.Pytanie(pytanie, ("Tak", "Nie")),), "slack:T1:U", "Ania", 0.0, [odpowiedz], zadanie=zadanie
        )
        return pytania.polecenie_wznowienia(a)

    po_dwoch = karta("Wysłać do szefa?", "Nie", karta("Dopisać do listy Reklamacje?", "Tak", "przejrzyj pocztę"))
    assert pytania.bez_pytan(po_dwoch) == ("przejrzyj pocztę", "Tak", "Nie")
    assert pytania.bez_pytan("przejrzyj pocztę") == ("przejrzyj pocztę",)
