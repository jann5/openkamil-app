"""Termin jednorazowy rozumie model (pole `kiedy`), a program go sprawdza i liczy, zamiast nadpisywać.

Na żywo: „team lunch is on friday, ask me at 3 …” model rozumiał jako dziś 15:00, a zapisywał się piątek o 3:00."""

import pytest

from openkamil import rutyny
from openkamil.rutyny import pora
from tests.test_kilka_terminow import kiedy_wszystkie
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# START: śr 16.12.2026, 8:00 w Warszawie

LUNCH = "team lunch is on friday, ask me at 3 how many people are coming"
LEKARZ = "w czwartek mam lekarza, przypomnij o 12"
DZIS_15, DZIS_12, PIATEK_15 = "16.12 15:00", "16.12 12:00", "18.12 15:00"


def ustaw(p, kiedy=None) -> tuple[str, bool]:
    a = {"tekst": "sprawa", **({"kiedy": kiedy} if kiedy else {})}
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", **a)
    if "Nic jeszcze nie zrobiono" in wynik:  # „ask me at 3” brzmi jak prośba o pytanie, więc najpierw rozstrzyga model
        assert not wywolaj(p, "zgoda_zapisz", nic=True)[1]
        wynik, blad = wywolaj(p, "przypomnienie_ustaw", **a)
    return wynik, blad


@pytest.mark.parametrize(
    ("slowa", "kiedy", "chwila", "potwierdzenie"),
    [
        (LUNCH, "2026-12-16 15:00", DZIS_15, "o 15:00"),
        (LUNCH, "today at 15:00", DZIS_15, "o 15:00"),
        (LUNCH, "dzisiaj o 15", DZIS_15, "o 15:00"),
        (LUNCH, "2026-12-18 15:00", PIATEK_15, "18.12 o 15:00"),
        (LEKARZ, "2026-12-16 12:00", DZIS_12, "o 12:00"),
        (LEKARZ, "2026-12-17 12:00", "17.12 12:00", "17.12 o 12:00"),
        ("o 3 w nocy sprawdź backup i przypomnij", "2026-12-17 03:00", "17.12 03:00", "o 3:00"),
        ("przypomnij mi jutro o trzeciej o fakturze", "2026-12-17 15:00", "17.12 15:00", "o 15:00"),
        ("remind me quarter to five to leave", "2026-12-16 16:45", "16.12 16:45", "o 16:45"),
        ("przypomnij mi w piątek po południu o raporcie", "2026-12-18 15:00", PIATEK_15, "o 15:00"),
    ],
)
def test_termin_od_modelu_wygrywa(zegar, slowa, kiedy, chwila, potwierdzenie):  # noqa: F811
    wynik, blad = ustaw(praca(slowa), kiedy)
    assert not blad, wynik
    assert potwierdzenie in wynik
    assert kiedy_wszystkie() == [chwila]


@pytest.mark.parametrize(
    ("slowa", "kiedy", "powod"),
    [
        (LUNCH, "2026-12-18 03:00", "nie zgadza się"),  # „at 3” to nie noc
        (LUNCH, "2026-12-16 17:00", "nie zgadza się"),
        ("przypomnij mi jutro o 3 o fakturze", "2026-12-17 03:00", "nie zgadza się"),
        ("przypomnij mi jutro o 10 o fakturze", "2026-12-17 11:00", "nie zgadza się"),
        ("przypomnij mi o 7 o fakturze", "2026-12-16 07:00", "już minął"),
    ],
)
def test_termin_sprzeczny_ze_slowami_nic_nie_zapisuje(zegar, slowa, kiedy, powod):  # noqa: F811
    wynik, blad = ustaw(praca(slowa), kiedy)
    assert blad and powod in wynik and "Nic nie zapisano" in wynik
    assert rutyny.lista() == []


@pytest.mark.parametrize(
    ("slowa", "chwila"),
    [
        ("przypomnij mi o 3 w nocy o backupie", "17.12 03:00"),
        ("remind me at 3 am about the backup", "17.12 03:00"),
        ("remind me at 3 at night about the backup", "17.12 03:00"),
        ("przypomnij mi o 03:00 o backupie", "17.12 03:00"),
        ("przypomnij mi o 4 rano o locie", "17.12 04:00"),
    ],
)
def test_sama_godzina_to_nie_srodek_nocy(zegar, slowa, chwila):  # noqa: F811
    wynik, blad = ustaw(praca(slowa))
    assert not blad, wynik
    assert kiedy_wszystkie() == [chwila]


@pytest.mark.parametrize(
    ("slowa", "pierwsza", "druga"),
    [
        ("jutro o 6 przypomnij mi o pociągu", "2026-12-17 06:00", "2026-12-17 18:00"),
        ("jutro o 5 30 przypomnij mi o pociągu", "2026-12-17 05:30", "2026-12-17 17:30"),
        ("przypomnij mi o 3 o fakturze", "2026-12-17 03:00", "2026-12-16 15:00"),
        ("remind me at 3 about the invoice", "2026-12-17 03:00", "2026-12-16 15:00"),
    ],
)
def test_bez_pola_kiedy_program_nie_wybiera_miedzy_ranem_a_wieczorem(zegar, slowa, pierwsza, druga):  # noqa: F811
    wynik, blad = ustaw(praca(slowa))
    assert blad and pierwsza in wynik and druga in wynik and "nic nie zapisano" in wynik
    assert rutyny.lista() == []


@pytest.mark.parametrize(
    ("kiedy", "chwila"), [("2026-12-17 06:00", "17.12 06:00"), ("2026-12-17 18:00", "17.12 18:00")]
)
def test_z_pelna_data_obie_godziny_przechodza(zegar, kiedy, chwila):  # noqa: F811
    wynik, blad = ustaw(praca("jutro o 6 przypomnij mi o pociągu"), kiedy)
    assert not blad, wynik
    assert kiedy_wszystkie() == [chwila]


def test_przesuniecie_i_czekanie_bez_pola_kiedy_tez_nie_zgaduja(zegar):  # noqa: F811
    wynik, blad = ustaw(praca("przypomnij mi jutro o 10 o fakturze"))
    assert not blad, wynik
    wynik, blad = wywolaj(praca("przesuń to przypomnienie na jutro o 6"), "rutyna_zmien", akcja="zmien")
    assert blad and "w polu kiedy" in wynik and "o 6" in wynik  # bez pola kiedy termin się nie rusza
    assert kiedy_wszystkie() == ["17.12 10:00"]
    wynik, blad = wywolaj(
        praca("poczekaj na odpowiedź Ani do jutra o 6", rozmowa="C1"),
        "czekaj_na_odpowiedz",
        zadanie="dopytaj Anię o raport",
    )
    assert blad and "2026-12-17 06:00" in wynik and "2026-12-17 18:00" in wynik
    assert kiedy_wszystkie() == ["17.12 10:00"]


@pytest.mark.parametrize(
    ("slowa", "kiedy", "chwila", "potwierdzenie"),
    [
        # Data zdarzenia i osobno pora przypomnienia: dnia program sam nie policzy, więc wygrywa dzień od modelu.
        (
            "dentist is on tuesday the 29th at 10, remind me the evening before at 7 to find my card",
            "2026-12-28 19:00",
            "28.12 19:00",
            "pon 28.12 o 19:00",
        ),
        (
            "ciocia przyjezdza w srode 30go o 15, przypomnij mi dzien wczesniej o 18 zebym zrobil zakupy",
            "2026-12-29 18:00",
            "29.12 18:00",
            "wt 29.12 o 18:00",
        ),
        (
            "egzamin mam w piątek 8.01 o 9, przypomnij dwa dni przed o 20",
            "2027-01-06 20:00",
            "06.01 20:00",
            "6.01 o 20:00",
        ),
        (
            "the party is on the 3rd of January at 8pm, ping me in the week before on monday at 9",
            "2026-12-28 09:00",
            "28.12 09:00",
            "28.12 o 9:00",
        ),
    ],
)
def test_dzien_liczony_od_daty_zdarzenia(zegar, slowa, kiedy, chwila, potwierdzenie):  # noqa: F811
    wynik, blad = ustaw(praca(slowa), kiedy)
    assert not blad, wynik
    assert potwierdzenie in wynik
    assert kiedy_wszystkie() == [chwila]


def test_dzien_od_modelu_nie_otwiera_drogi_innej_godzinie_ani_cichemu_pierwszemu(zegar):  # noqa: F811
    slowa = "ciocia przyjezdza w srode 30go o 15, przypomnij mi dzien wczesniej o 18"
    wynik, blad = ustaw(praca(slowa), "2026-12-29 17:00")
    assert blad and "nie zgadza się" in wynik
    wynik, blad = ustaw(praca(slowa))
    assert blad and "kilka terminów" in wynik and "RRRR-MM-DD GG:MM" in wynik
    assert rutyny.lista() == []


@pytest.mark.parametrize(
    ("kiedy", "opis"),
    [
        ("codziennie o 6:00", "codziennie o 6:00"),
        ("codziennie o 6", "codziennie o 6:00"),
        ("codziennie o 05:00", "codziennie o 5:00"),
        ("w piątki o 5:00", "w piątki o 5:00"),
        ("daily at 6", "codziennie o 6:00"),
    ],
)
def test_stala_pora_o_swicie_zostaje_rano(kiedy, opis):
    assert pora.rozpoznaj(kiedy).opis() == opis


def test_dopisek_w_trakcie_pracy_nie_dostaje_terminu_pierwszej_wiadomosci(zegar):  # noqa: F811
    p = praca(LEKARZ)
    p.slowa = (*p.slowa, LUNCH)  # druga wiadomość przyszła, zanim praca się skończyła
    wynik, blad = ustaw(p, "2026-12-16 12:00")
    assert not blad, wynik
    wynik, blad = ustaw(p, "2026-12-16 15:00")
    assert not blad, wynik
    assert kiedy_wszystkie() == [DZIS_12, DZIS_15]


@pytest.mark.parametrize("kiedy", [None, "2026-12-17 12:00"])
def test_nowa_prosba_bez_pory_nie_bierze_jej_z_poprzedniej(zegar, kiedy):  # noqa: F811
    wynik, blad = ustaw(praca(("przypomnij mi o telefonie do Oli", LEKARZ)), kiedy)
    assert blad, wynik
    assert rutyny.lista() == []


@pytest.mark.parametrize(("odpowiedz", "kiedy"), [("jutro", "2026-12-17 14:00"), ("o 14", "2026-12-17 14:00")])
def test_krotka_odpowiedz_laczy_sie_z_poprzednia_wiadomoscia(zegar, odpowiedz, kiedy):  # noqa: F811
    wczesniej = "przypomnij mi o 14 o telefonie" if odpowiedz == "jutro" else "przypomnij mi jutro o telefonie"
    wynik, blad = ustaw(praca((odpowiedz, wczesniej)), kiedy)
    assert not blad, wynik
    assert kiedy_wszystkie() == ["17.12 14:00"]


@pytest.mark.parametrize(
    ("slowa", "kiedy"),
    [
        ("zapytaj Olę, czy może w piątek otworzyć biuro i wróć tu z odpowiedzią, do 12", "2026-12-16 12:00"),
        ("ask Ola if she can open the office on friday and get back to me by 12", "2026-12-16 12:00"),
    ],
)
def test_czekanie_bierze_termin_od_modelu(zegar, slowa, kiedy):  # noqa: F811
    wynik, blad = wywolaj(praca(slowa, rozmowa="C1"), "czekaj_na_odpowiedz", zadanie="wróć z odpowiedzią", kiedy=kiedy)
    assert not blad, wynik
    assert "o 12:00" in wynik
    assert kiedy_wszystkie() == [DZIS_12]


def test_zmiana_przypomnienia_bierze_termin_od_modelu(zegar):  # noqa: F811
    assert not ustaw(praca("przypomnij mi jutro o 10 o fakturze"))[1]
    wynik, blad = wywolaj(
        praca("przenieś to na 3, bo w piątek mnie nie ma"),
        "rutyna_zmien",
        akcja="zmien",
        numer=1,
        kiedy="2026-12-17 15:00",
    )
    assert not blad, wynik
    assert kiedy_wszystkie() == ["17.12 15:00"]


# Zmiana bez pola kiedy nigdy nie rusza terminu (zlecenia 504 i 505).

PACZKI_PL = (
    "kurier odbiera paczki 12 stycznia, przypomnij mi dzien wczesniej w poludnie",
    "przelozyli odbior paczek na 14 stycznia",
)
PACZKI_EN = (
    "the courier picks up the parcels on January 12, remind me the day before at noon",
    "they moved the parcel pickup to January 14",
)


def zmien(p, **argumenty) -> tuple[str, bool]:
    return wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, **argumenty)


@pytest.mark.parametrize(("pierwsza", "druga"), [PACZKI_PL, PACZKI_EN])
def test_zmiana_tresci_po_przesunieciu_nie_rusza_terminu(zegar, pierwsza, druga):  # noqa: F811
    assert not ustaw(praca(pierwsza), "2027-01-11 12:00")[1]
    p = praca((druga, pierwsza))
    wynik, blad = zmien(p, kiedy="2027-01-13 12:00")
    assert not blad, wynik
    wynik, blad = zmien(p, nowa_nazwa="paczki 14.01", tresc="kurier odbiera paczki 14 stycznia")
    assert not blad, wynik
    assert "Termin bez zmian" in wynik and "13.01 o 12:00" in wynik
    assert kiedy_wszystkie() == ["13.01 12:00"]
    # Powtórzone wywołanie z tym samym terminem niczego nie psuje.
    wynik, blad = zmien(p, kiedy="2027-01-13 12:00")
    assert not blad and "Nic nie zmieniono" in wynik, wynik
    assert kiedy_wszystkie() == ["13.01 12:00"]


@pytest.mark.parametrize(("pierwsza", "druga"), [PACZKI_PL, PACZKI_EN])
def test_dobra_data_po_pomylce_przechodzi(zegar, pierwsza, druga):  # noqa: F811
    assert not ustaw(praca(pierwsza), "2027-01-11 12:00")[1]
    p = praca((druga, pierwsza))
    wynik, blad = zmien(p, kiedy="2027-01-14 09:00")  # pomyłka: dzień zdarzenia, godzina domyślna
    assert not blad, wynik
    wynik, blad = zmien(p, kiedy="2027-01-13 17:00")  # godzina znikąd dalej nie przechodzi
    assert blad and "nie zgadza się" in wynik, wynik
    wynik, blad = zmien(p, kiedy="2027-01-13 12:00")
    assert not blad, wynik
    assert kiedy_wszystkie() == ["13.01 12:00"]


def test_dawna_godzina_z_wczesniejszej_wiadomosci_przechodzi_w_nowym_zleceniu(zegar):  # noqa: F811
    pierwsza, druga = PACZKI_PL
    assert not ustaw(praca(pierwsza), "2027-01-11 12:00")[1]
    assert not zmien(praca((druga, pierwsza)), kiedy="2027-01-14 09:00")[1]
    wynik, blad = zmien(praca(("mialo byc przesuniete na 13 stycznia", druga, pierwsza)), kiedy="2027-01-13 12:00")
    assert not blad, wynik
    assert kiedy_wszystkie() == ["13.01 12:00"]


def test_nowa_godzina_w_wiadomosci_wygrywa_z_dawna(zegar):  # noqa: F811
    assert not ustaw(praca(PACZKI_PL[0]), "2027-01-11 12:00")[1]
    wynik, blad = zmien(praca(("przesun to na 13 stycznia o 15", PACZKI_PL[0])), kiedy="2027-01-13 12:00")
    assert blad and "nie zgadza się" in wynik, wynik
    assert kiedy_wszystkie() == ["11.01 12:00"]


def test_zmiana_bez_niczego_nic_nie_zapisuje(zegar):  # noqa: F811
    assert not ustaw(praca(PACZKI_PL[0]), "2027-01-11 12:00")[1]
    wynik, blad = zmien(praca((PACZKI_PL[1], PACZKI_PL[0])))
    assert blad and "Nic nie zapisano" in wynik and "w polu kiedy" in wynik and "14 stycznia" in wynik, wynik
    assert kiedy_wszystkie() == ["11.01 12:00"]


def test_stale_zadanie_zmiana_samej_tresci_nie_rusza_pory(zegar):  # noqa: F811
    assert not wywolaj(praca("codziennie o 9 rob mi raport"), "rutyna_zaloz", tresc="raport", nazwa="raport")[1]
    wynik, blad = zmien(praca("zmien raport: dodaj sprzedaz z piatku do 15"), tresc="raport ze sprzedaza")
    assert not blad, wynik
    assert "codziennie o 9:00" in wynik and "Termin bez zmian" in wynik


@pytest.mark.parametrize(
    ("pierwsza", "pierwszy", "druga", "nowy", "chwila"),
    [
        (
            "przypomnij mi 2.01 o 17 o kwiatach",
            "2027-01-02 17:00",
            "przeloz z 2.01 na 3.01, ta sama godzina",
            "2027-01-03 17:00",
            "03.01 17:00",
        ),
        (
            "remind me at 4pm to feed the cat",
            "2026-12-16 16:00",
            "make the cat one 4:45",
            "2026-12-16 16:45",
            "16.12 16:45",
        ),
    ],
)
def test_przesuniecie_z_polem_kiedy_dalej_dziala(zegar, pierwsza, pierwszy, druga, nowy, chwila):  # noqa: F811
    assert not ustaw(praca(pierwsza), pierwszy)[1]
    wynik, blad = zmien(praca((druga, pierwsza)), kiedy=nowy)
    assert not blad, wynik
    assert kiedy_wszystkie() == [chwila]


def test_czekanie_bez_pola_kiedy_zostaje_na_swoim_terminie(zegar):  # noqa: F811
    pierwsza = "poczekaj na odpowiedz Oli, do 12"
    druga = "Ola pisala, ze odpowie w piatek"

    def czekaj(p, **argumenty):
        return wywolaj(p, "czekaj_na_odpowiedz", zadanie="wroc z odpowiedzia", **argumenty)

    assert not czekaj(praca(pierwsza, rozmowa="C1"), kiedy="2026-12-16 12:00")[1]
    wynik, blad = czekaj(praca((druga, pierwsza), rozmowa="C1"))
    assert not blad and "o 12:00" in wynik, wynik
    assert kiedy_wszystkie() == [DZIS_12]
    wynik, blad = czekaj(praca((druga, pierwsza), rozmowa="C1"), kiedy="2026-12-18 12:00")
    assert not blad, wynik
    assert kiedy_wszystkie() == ["18.12 12:00"]
