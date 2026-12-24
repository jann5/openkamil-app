"""Dzień albo godzina ze słów o porze, których nie ma w odczytanej porze, nie mogą przepaść po cichu."""

# ruff: noqa: F811
import pytest
from sqlalchemy import select

from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rutyny import koniec, nieuzyte
from openkamil.rutyny.pora import Pora, dni_pory, rozpoznaj
from tests.test_rutyny import START, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401


def _zaloz(slowa, **argumenty) -> tuple[str, bool]:
    return wywolaj(praca(slowa), "rutyna_zaloz", **({"nazwa": "raport", "tresc": "wyślij raport"} | argumenty))


def _pora(numer: int = 1) -> Pora:
    return Pora.z_json(rutyna(numer).pora)


def _sa_zadania() -> bool:
    with sesja() as s:
        return s.scalars(select(Rutyna)).first() is not None


def test_oraz_dziala_jak_i():
    assert rozpoznaj("w każdy poniedziałek oraz środę o 10") == rozpoznaj("w każdy poniedziałek i środę o 10")
    assert dni_pory(rozpoznaj("w każdy poniedziałek oraz środę o 10")) == {0, 2}


@pytest.mark.parametrize(
    ("slowa", "brak"),
    [
        ("o 10 w środę i czwartek przypominaj co tydzień", ((2, 3), ())),
        ("co tydzień o 10 w środę i czwartek", ((2, 3), ())),
        ("w środy o 10 i w piątki o 12", ((), ("12:00",))),
        ("w środy i piątki o 10, a w soboty o 12", ((), ("12:00",))),
        ("co tydzień w poniedziałek o 9 i we wtorek o 10", ((), ("10:00",))),
        ("on Mondays at 9 send the report, on Fridays too", ((4,), ())),
    ],
)
def test_widzi_co_by_przepadlo(slowa, brak):
    assert nieuzyte.sprawdz((slowa,), rozpoznaj(slowa)) == brak


@pytest.mark.parametrize(
    "slowa",
    [
        "w każdy poniedziałek oraz środę o 10",
        "w poniedziałki o 9 oraz w piątki",
        "co poniedziałek o 9 i w sobotę też",
        "co poniedziałek o 9, w środę też",
        "w każdą środę o 10 zapytaj zespół o plany na czwartek i piątek",
        "co poniedziałek o 9 wyślij grafik na wtorek i środę",
        "w piątki o 12 zapytaj, kto pracuje w sobotę i niedzielę",
        "w każdy wtorek przypomnij o spotkaniach w środę, czwartek i piątek",
        "w poniedziałki zapytaj o plany na wtorek i na środę",
        "co piątek o 14 zbierz uwagi o czwartku i piątku",
        "every Wednesday at 10 ask the team about plans for Thursday and Friday",
        "on Mondays send the schedule for Tuesday and Wednesday at 9",
        "on Fridays ask who works Saturdays and Sundays at 12",
        "on Fridays ask about sales and Saturdays openings at 9",
        "co poniedziałek o 9 podsumuj, w piątek i sobotę było pusto",
        "w każdy poniedziałek zapytaj o salę, w środę jest zajęta",
        "w każdy piątek o 15 podsumuj zamówienia od poniedziałku do piątku",
        "codziennie o 9 sprawdź sprzedaż z piątku",
        "w dni robocze o 9 oprócz piątków",
        "w poniedziałki o 9 sprawdź, co w piątek sprzedaliśmy",
        "every day at 9, don't send on Saturdays and Sundays",
        "w piątki zamiast w środy o 9",
        "od środy codziennie o 9",
    ],
)
def test_dni_z_tresci_i_wylaczone_nie_pytaja(slowa):
    assert nieuzyte.sprawdz((slowa,), rozpoznaj(slowa)) is None


def test_tresc_zadania_tlumaczy_dzien_o_ktorym_mowa():
    slowa = "w poniedziałki o 9 i w piątki też wyślij raport"
    pora = rozpoznaj("w poniedziałki o 9")
    assert nieuzyte.sprawdz((slowa,), pora, "Raport ma obejmować piątek.") is None
    assert nieuzyte.sprawdz((slowa,), pora, "Napisz, co sprzedaliśmy w piątek.") is None
    assert nieuzyte.sprawdz((slowa,), pora, slowa) == ((4,), ())  # cała wiadomość jako treść niczego nie tłumaczy


@pytest.mark.parametrize(
    "slowa",
    [
        "o 10 w środę i czwartek przypominaj mi o raporcie co tydzień",
        "on Wednesdays at 10 send me the report, on Thursdays too",
    ],
)
def test_zakladanie_nie_gubi_dnia_po_cichu(zegar, slowa):
    tekst, blad = _zaloz(slowa)
    assert blad and "Nic nie zapisano" in tekst and "czwartek" in tekst, tekst
    assert not _sa_zadania()
    tekst, blad = _zaloz(slowa, kiedy="w środy i czwartki o 10")
    assert not blad, tekst
    assert dni_pory(_pora()) == {2, 3} and _pora().godzina == 10


def test_dwie_godziny_to_dwa_zadania(zegar):
    slowa = "wysyłaj mi raport w środy o 10 i w piątki o 12"
    tekst, blad = _zaloz(slowa)
    assert blad and "Nic nie zapisano" in tekst and "12:00" in tekst, tekst
    assert not _sa_zadania()
    tekst, blad = _zaloz(slowa, kiedy="w środy o 10")
    assert not blad and "osobne zadanie" in tekst, tekst
    tekst, blad = _zaloz(slowa, kiedy="w piątki o 12", nazwa="raport piątkowy")
    assert not blad, tekst
    assert [(dni_pory(_pora(n)), _pora(n).godzina) for n in (1, 2)] == [({2}, 10), ({4}, 12)]


def test_dzien_z_tresci_zadania_nie_pyta(zegar):
    tekst, blad = _zaloz(
        "co poniedziałek o 9 wyślij grafik na wtorek i środę", tresc="Wyślij grafik na wtorek i środę."
    )
    assert not blad, tekst
    assert dni_pory(_pora()) == {0}


@pytest.mark.parametrize(
    ("slowa", "tresc", "zostalo"),
    [
        (
            "co poniedziałek o 9 przypominaj mi o spotkaniu, które mam co środę",
            "przypomnij o spotkaniu, które jest co środę",
            "środa",
        ),
        (
            "w poniedziałki o 9 sprawdź, czy w piątki o 12 ktoś dzwonił",
            "sprawdź, czy w piątki o 12 ktoś dzwonił",
            "piątek",
        ),
    ],
)
def test_po_odmowie_ta_sama_pora_zaklada_i_mowi_co_zostalo(zegar, slowa, tresc, zostalo):
    p, argumenty = praca(slowa), {"nazwa": "raport", "tresc": tresc, "kiedy": "w poniedziałki o 9"}
    tekst, blad = wywolaj(p, "rutyna_zaloz", **argumenty)
    assert blad and "Nic nie zapisano" in tekst, tekst
    assert not _sa_zadania()
    tekst, blad = wywolaj(p, "rutyna_zaloz", **argumenty)
    assert not blad and f"nie trafiło z wiadomości: {zostalo}" in tekst, tekst
    assert dni_pory(_pora()) == {0}


def test_zmiana_nie_gubi_dnia_po_cichu(zegar):
    assert not _zaloz("codziennie o 9 wysyłaj mi raport")[1]
    slowa = "przestaw na co tydzień o 10 w środę i czwartek"
    tekst, blad = wywolaj(praca(slowa), "rutyna_zmien", akcja="zmien", numer=1)
    assert blad and "Nic nie zapisano" in tekst, tekst
    assert _pora() == rozpoznaj("codziennie o 9")
    tekst, blad = wywolaj(praca(slowa), "rutyna_zmien", akcja="zmien", numer=1, kiedy="w środy i czwartki o 10")
    assert not blad, tekst
    assert dni_pory(_pora()) == {2, 3} and _pora().godzina == 10


def test_okno_aplikacji_nie_gubi_dnia_po_cichu(swiat):
    from fastapi.testclient import TestClient

    from openkamil.app import utworz_api

    id_ = zaloz()
    c = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    for jezyk, poczatek in (("pl", "Nic nie zapisano"), ("en", "Nothing was saved")):
        r = c.patch(
            f"/ai/rutyny/{id_}", json={"kiedy": "w środy o 10 i w piątki o 12"}, headers={"Accept-Language": jezyk}
        )
        assert r.status_code == 422 and r.json()["detail"].startswith(poczatek), r.text
    assert _pora().godzina == 9
    assert c.patch(f"/ai/rutyny/{id_}", json={"kiedy": "w środy i piątki o 10"}).status_code == 200
    assert dni_pory(_pora()) == {2, 4}


@pytest.mark.parametrize(
    "kiedy",
    ["o 10 w środę i czwartek co tydzień", "w środy o 10 i w piątki o 12"],
)
def test_pytanie_do_osob_i_przypomnienia_z_listy_odmawiaja(kiedy):
    from openkamil import przypomnienia_narzedzia, zbieranie_narzedzia
    from openkamil.pamiec import BladPamieci

    with pytest.raises(BladPamieci, match="nic nie zapisano.*osobne pytania"):
        zbieranie_narzedzia._czas(kiedy, "", "Europe/Warsaw")
    with pytest.raises(BladPamieci, match="nic nie zapisano.*osobne przypomnienia"):
        przypomnienia_narzedzia._pora(kiedy, START, "Europe/Warsaw")


ZAPROSZENIE = "Zapraszamy w poniedziałki i w piątki o 9 na spotkanie przy kawie."


def test_dni_z_tekstu_do_wyslania_nie_wywoluja_odmowy(zegar):
    """Porę i to, co z niej wypadło, czytamy z tych samych słów: bez tekstu, który ma być wysłany."""
    slowa = f"w środy o 10 wysyłaj ludziom z arkusza maila. Treść: „{ZAPROSZENIE}”"
    assert nieuzyte.sprawdz((slowa,), rozpoznaj("w środy o 10"))  # z surowych słów byłaby odmowa
    tekst, blad = _zaloz(slowa, tresc="Wyślij maile do osób z arkusza.")
    assert not blad and "w środy o 10:00" in tekst, tekst
    zmiana = f"przestaw na środy o 11. Treść: „{ZAPROSZENIE}”"
    tekst, blad = wywolaj(praca(zmiana), "rutyna_zmien", akcja="zmien", numer=1, kiedy="w środy o 11")
    assert not blad, tekst
    assert (dni_pory(_pora()), _pora().godzina) == ({2}, 11)


DWIE_PORY_EN = (
    "Every weekday at 8.30 except Wednesdays remind me to check the booking inbox, "
    "and also on the 1st of every month at noon."
)


def test_dni_robocze_z_wyjatkiem_i_druga_pora_nie_utykaja(zegar):
    """Próba na żywo: dni nazwane jako „weekday except Wednesdays” nie przechodziły i Kamil pytał człowieka."""
    tekst, blad = _zaloz(DWIE_PORY_EN, kiedy="on the 1st of every month at noon")
    assert not blad and "godzina 8:30" in tekst, tekst
    tekst, blad = _zaloz(DWIE_PORY_EN, nazwa="skrzynka", kiedy="Every weekday at 8.30 except Wednesdays")
    assert not blad and "godzina 12:00" in tekst, tekst
    pora = _pora(2)
    assert (dni_pory(pora), pora.godzina, pora.minuta) == ({0, 1, 3, 4}, 8, 30)


@pytest.mark.parametrize(
    "slowa",
    [
        "Codziennie o 7.45 oprócz weekendów przypominaj mi o kawie, ostatni raz 8 stycznia.",
        "Codziennie o 7.45 oprócz weekendów przypominaj mi o kawie, po raz ostatni 8.01.",
        "Every weekday at 7.45 remind me about coffee, last time on January 8.",
    ],
)
def test_ostatni_raz_to_data_konca(zegar, slowa):
    tekst, blad = _zaloz(slowa, kiedy="w dni robocze o 7:45", do_kiedy="2027-01-08")
    assert not blad and "08.01.2027" in tekst, tekst
    assert _pora().do == "2027-01-08"


@pytest.mark.parametrize(
    "slowa",
    ["przypomnij, że ostatni raz 8 stycznia dzwonił klient", "sprawdź, kiedy ostatni raz w piątek płaciliśmy"],
)
def test_ostatni_raz_w_tresci_nie_jest_koncem(slowa):
    assert not any(k.pewny for k in koniec.znajdz(slowa))
