"""Kilka stałych zadań z różnymi godzinami w jednej wiadomości: porę każdego wskazuje `kiedy`, bez pytań."""

import json

import pytest

from openkamil import rutyny
from openkamil.rutyny import pora as pora_rutyn
from tests.test_rutyny_slowami import praca, rutyna, swiat, wywolaj, zegar  # noqa: F401

TRZY = (
    "Załóż trzy stałe zadania, każde codziennie: o 7:10 „policz wczorajsze zamówienia”, o 7:15 „sprawdź stany "
    "magazynu”, o 15:05 „zbierz pytania klientów”."
)
DWA = "Codziennie przypominaj mi o 6:20, żebym wziął leki, i o 21:40, żebym nastawił zmywarkę."
PO_ANGIELSKU = "Every weekday send me the sales summary at 8:30 and the list of unpaid invoices at 16:00."


@pytest.mark.parametrize(
    ("slowa", "zadania"),
    [
        (
            TRZY,
            [("codziennie o 7:10", "zamówienia"), ("codziennie o 7:15", "stany"), ("codziennie o 15:05", "pytania")],
        ),
        (TRZY, [("o 7:10", "zamówienia"), ("o 7:15", "stany"), ("o 15:05", "pytania")]),
        (DWA, [("codziennie o 6:20", "leki"), ("codziennie o 21:40", "zmywarka")]),
        (PO_ANGIELSKU, [("every weekday at 8:30", "sales"), ("every weekday at 16:00", "invoices")]),
    ],
    ids=["trzy", "trzy-sama-godzina", "dwa-przypomnienia", "po-angielsku"],
)
@pytest.mark.usefixtures("zegar")
def test_kazde_zadanie_powstaje_od_razu(slowa, zadania):
    p = praca(slowa)
    for i, (kiedy, tresc) in enumerate(zadania, 1):
        wynik, blad = wywolaj(p, "rutyna_zaloz", tresc=tresc, nazwa=f"z{i}", kiedy=kiedy)
        assert not blad, wynik


def _pora(i: int) -> tuple[str, int, int]:
    p = json.loads(rutyna(i).pora)
    return p["rodzaj"], p["godzina"], p["minuta"]


@pytest.mark.usefixtures("zegar")
def test_pory_i_dni_zgadzaja_sie_ze_zdaniem():
    p = praca(PO_ANGIELSKU)
    wywolaj(p, "rutyna_zaloz", tresc="sales", nazwa="a", kiedy="at 8:30")
    wywolaj(p, "rutyna_zaloz", tresc="invoices", nazwa="b", kiedy="at 16:00")
    assert [_pora(1), _pora(2)] == [("dni_robocze", 8, 30), ("dni_robocze", 16, 0)]


@pytest.mark.usefixtures("zegar")
def test_godzina_spoza_wiadomosci_nadal_nie_przechodzi():
    wynik, blad = wywolaj(praca(DWA), "rutyna_zaloz", tresc="leki", nazwa="x", kiedy="codziennie o 5:00")
    assert blad and "kilka godzin" in wynik


@pytest.mark.parametrize("kiedy", ["o 9", "o 15", "w poniedziałki o 15"])
@pytest.mark.usefixtures("zegar")
def test_dni_rozdzielone_miedzy_godziny_program_nie_zgaduje(kiedy):
    p = praca("W poniedziałki o 9 wyślij mi raport, a w piątki o 15 podsumowanie tygodnia.")
    assert wywolaj(p, "rutyna_zaloz", tresc="raport", nazwa="z", kiedy=kiedy)[1]


NA_RAZ = [
    ("Codziennie o 9 raport, a jutro o 15 przypomnij mi o spotkaniu.", "jutro o 15", "2026-12-17"),
    ("Codziennie o 9 raport, a 28 grudnia o 15 przypomnij mi o spotkaniu.", "28.12 o 15", "2026-12-28"),
    ("Codziennie o 9 raport, a za dwa dni o 15 przypomnij mi o spotkaniu.", "o 15", "2026-12-18"),
    ("Jutro o 15 przypomnij mi o spotkaniu, a codziennie o 9 raport.", "jutro o 15", "2026-12-17"),
    ("Codziennie o 9 sprawdź pocztę, a raz, o 15, przypomnij mi o Annie.", "o 15", "2026-12-16"),
    (
        "Send me the report every day at 9:00, and remind me tomorrow at 15:00 about the meeting.",
        "at 15:00",
        "2026-12-17",
    ),
    (
        "Send me the report every day at 9:00, and today at 15:00 remind me about the call.",
        "today at 15:00",
        "2026-12-16",
    ),
]


@pytest.mark.parametrize(("slowa", "kiedy", "dzien"), NA_RAZ)
@pytest.mark.usefixtures("zegar")
def test_godzina_na_raz_nie_staje_sie_codzienna(slowa, kiedy, dzien):
    p = praca(slowa)
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="spotkanie", nazwa="z", kiedy=kiedy)
    assert blad and "przypomnienie_ustaw" in wynik, wynik
    wynik, blad = wywolaj(p, "przypomnienie_ustaw", tresc="spotkanie", kiedy=kiedy)
    assert not blad, wynik
    assert (_pora(1)[0], json.loads(rutyna(1).pora)["data"]) == ("jednorazowo", dzien)


@pytest.mark.parametrize(
    ("slowa", "kiedy"),
    [
        ("Codziennie o 9, jutro o 15 przypomnij mi o spotkaniu.", "o 9"),
        ("Codziennie o 8 napisz mi, co mam dziś w planie, a o 18 co czeka na jutro.", "o 18"),
        ("Codziennie o 9 wyślij plan na jutro, a o 18 podsumowanie dnia.", "o 18"),
        ("W piątki o 9 wyślij raport, a o 18 codziennie sprawdź pocztę.", "o 18 codziennie"),
        ("Codziennie o 9 sprawdź pocztę, a o 18 w dni robocze zbierz pytania.", "o 18 w dni robocze"),
        ("Every day at 9:00 send the report, and at 18:00 list what is due today.", "every day at 18:00"),
    ],
)
@pytest.mark.usefixtures("zegar")
def test_stala_godzina_obok_dnia_w_tresci_powstaje(slowa, kiedy):
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="raport", nazwa="z", kiedy=kiedy)
    assert not blad, wynik
    assert _pora(1)[0] != "jednorazowo"


@pytest.mark.usefixtures("zegar")
def test_przypomnienie_nie_robi_sie_jednorazowe_przez_sama_date_od_modelu():
    wynik, blad = wywolaj(
        praca("Codziennie o 9 przypomnij mi o raporcie."), "przypomnienie_ustaw", tresc="r", kiedy="jutro o 9"
    )
    assert blad and "rutyna_zaloz" in wynik, wynik


# Kilka godzin przy jednych dniach: jedno stałe zadanie ma jedną, więc druga nie może zniknąć po cichu.
WYLICZENIA = [
    "Codziennie o 9 i o 15 wyślij mi listę zamówień.",
    "Codziennie 9:00 i 15:00 wyślij listę.",
    "Codziennie o 9 i 21 sprawdź serwer.",
    "Codziennie o dziewiątej i piętnastej sprawdź serwer.",
    "W dni robocze o 8, 12 i 16 sprawdź zamówienia.",
    "Codziennie rano i po południu sprawdzaj pocztę.",
    "Co rano sprawdź pocztę, a wieczorem wyślij mi raport.",
    "Every day at 9:00 and 15:00 send me the list.",
    "Every day at 9 am and 3 pm check the inbox.",
]


@pytest.mark.parametrize("slowa", WYLICZENIA)
@pytest.mark.usefixtures("zegar")
def test_wszystkie_godziny_naraz_w_polu_kiedy_to_nie_jedno_zadanie(slowa):
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="lista", nazwa="x", kiedy=slowa)
    assert blad and "kilka godzin" in wynik and "w polu godziny" in wynik and "nie pytaj" in wynik, wynik


@pytest.mark.parametrize(
    ("slowa", "kiedy", "godzina"),
    [
        ("Codziennie o 9 i o 15 wyślij mi listę.", "codziennie o 15", 15),
        ("Codziennie rano i po południu sprawdzaj pocztę.", "codziennie rano", 9),
        ("W dni robocze o 8, 12 i 16 sprawdź zamówienia.", "w dni robocze o 12", 12),
        ("On Mondays at 9 and Fridays at 3 pm send the report.", "on Fridays at 3 pm", 15),
        ("O 9 w poniedziałki, o 15 w piątki wyślij raport.", "w piątki o 15", 15),
        ("Codziennie o 8, a w piątki też o 16 przypomnij o raporcie.", "w piątki o 16", 16),
    ],
)
@pytest.mark.usefixtures("zegar")
def test_jedna_z_wyliczonych_godzin_powstaje(slowa, kiedy, godzina):
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="lista", nazwa="x", kiedy=kiedy)
    assert not blad, wynik
    assert _pora(1)[1] == godzina


@pytest.mark.parametrize(
    "slowa",
    [
        "Codziennie o 9 wyślij mi 3 pozycje i 5 zamówień.",
        "Codziennie o 9 sprawdź, co klient pisał rano i wieczorem.",
        "Codziennie o 9 wyślij morning and evening reports.",
    ],
)
@pytest.mark.usefixtures("zegar")
def test_liczby_i_pory_w_tresci_to_nie_godziny_zadania(slowa):
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="lista", nazwa="x", kiedy="codziennie o 9")
    assert not blad, wynik


@pytest.mark.parametrize(
    ("slowa", "co_ile", "opis"),
    [
        ("Co godzinę od 8 do 16 sprawdzaj stronę.", 60, "co godzinę od 8:00 do 16:00"),
        ("Co 2 godziny od 8 do 16 sprawdzaj stronę.", 120, "co 2 godziny od 8:00 do 16:00"),
    ],
)
@pytest.mark.usefixtures("zegar")
def test_odstep_w_czesci_dnia_idzie_przez_pola_bez_pytania(slowa, co_ile, opis):
    p = praca(slowa)
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="strona", nazwa="x", kiedy=slowa.split(" sprawdzaj")[0])
    assert blad and "od_godziny" in wynik, wynik
    wynik, blad = wywolaj(
        p, "rutyna_zaloz", tresc="strona", nazwa="x", od_godziny="8:00", do_godziny="16:00", co_ile_minut=co_ile
    )
    assert not blad, wynik
    assert [r["kiedy"] for r in rutyny.lista()] == [f"codziennie {opis}"]


def _godziny() -> list[list[int]]:
    return [[h for h, _ in pora_rutyn.Pora.z_json(rutyna(r["id"]).pora).pory_dnia] for r in rutyny.lista()]


def _dopisz(p, godzina: int) -> None:
    wynik, blad = wywolaj(p, "rutyna_zmien", akcja="zmien", numer=1, dodaj_godziny=f"{godzina}:00")
    assert not blad, wynik


def _zalozone_o_9() -> None:
    wynik, blad = wywolaj(praca("codziennie o 9 wysyłaj mi listę"), "rutyna_zaloz", tresc="lista", nazwa="lista")
    assert not blad, wynik


@pytest.mark.parametrize(
    ("slowa", "kiedy", "druga"),
    [
        ("dodaj jeszcze o 15", "codziennie o 15", 15),
        ("wysyłaj tę listę też o 15", "codziennie o 15", 15),
        ("niech lista przychodzi także po południu", "codziennie po południu", 15),
        ("dorzuć drugą godzinę, 15:00", "codziennie o 15:00", 15),
        ("zmień listę na 9 i 15", "codziennie o 15", 15),
        ("zmień listę na rano i wieczorem", "codziennie wieczorem", 18),
        ("also send it at 3 pm", "every day at 3 pm", 15),
        ("add 3 pm as well", "every day at 9 and 3 pm", 15),
        ("make it 9 and 3 pm", "every day at 3 pm", 15),
    ],
)
@pytest.mark.usefixtures("zegar")
def test_dolozona_godzina_nie_nadpisuje_i_daje_sie_zalozyc(slowa, kiedy, druga):
    _zalozone_o_9()
    wynik, blad = wywolaj(praca(slowa, watek="2.1"), "rutyna_zmien", akcja="zmien", numer=1, kiedy=kiedy)
    assert blad and "dodaj_godziny" in wynik, wynik
    assert _pora(1)[1] == 9
    # Drugiego zadania z tą samą pracą nie ma: zakładanie też odsyła do dopisania godziny.
    wynik, blad = wywolaj(
        praca(slowa, watek="2.1"), "rutyna_zaloz", tresc="lista", nazwa="druga", kiedy=f"codziennie o {druga}"
    )
    assert blad and "dodaj_godziny" in wynik, wynik
    # To, co każe odmowa, musi się dać zrobić z tymi samymi słowami osoby.
    _dopisz(praca(slowa, watek="2.1"), druga)
    assert _godziny() == [[9, druga]]


@pytest.mark.usefixtures("zegar")
def test_dolozona_godzina_z_inna_praca_nie_robi_sie_codzienna():
    _zalozone_o_9()
    assert wywolaj(
        praca("sprawdź też o 15 pocztę", watek="2.1"),
        "rutyna_zaloz",
        tresc="poczta",
        nazwa="p",
        kiedy="codziennie o 15",
    )[1]


@pytest.mark.parametrize(
    ("slowa", "kiedy", "godzina"),
    [
        ("zmień tę listę z 9 na 15", "codziennie o 15", 15),
        ("przesuń listę na 16", "o 16", 16),
        ("nie o 9, tylko o 15", "codziennie o 15", 15),
        ("teraz o 9 jest za wcześnie, daj o 11", "o 11", 11),
        ("zmień godzinę na 15, bo o 9 jeszcze śpię", "codziennie o 15", 15),
        ("change the list from 9 to 15", "every day at 15:00", 15),
        ("also move it to 3 pm", "every day at 3 pm", 15),
    ],
)
@pytest.mark.usefixtures("zegar")
def test_przeniesienie_nadal_przenosi(slowa, kiedy, godzina):
    _zalozone_o_9()
    wynik, blad = wywolaj(praca(slowa, watek="2.1"), "rutyna_zmien", akcja="zmien", numer=1, kiedy=kiedy)
    assert not blad, wynik
    assert _pora(1)[1] == godzina


@pytest.mark.parametrize(
    "slowa", ["zmień tę listę na 10 i 16", "przestaw listę na 10:00 i 16:00", "change it to 10 and 16"]
)
@pytest.mark.usefixtures("zegar")
def test_zmiana_na_dwie_nowe_godziny_mowi_o_drugiej(slowa):
    _zalozone_o_9()
    wynik, blad = wywolaj(praca(slowa, watek="2.1"), "rutyna_zmien", akcja="zmien", numer=1, kiedy="o 10")
    assert not blad, wynik
    assert "nie trafiło" in wynik and "16:00" in wynik, wynik


ZAMOWIENIA = "Codziennie o 9 i o 15 wyślij mi listę zamówień."
LEKI = "Codziennie rano i wieczorem przypomnij mi o lekach."
RAPORT = "Codziennie o 9 i 15 wyślij raport, a w piątek o 17 podsumowanie."
SPOTKANIA = "Codziennie o 9 wyślij listę spotkań na dziś, o 15 listę na jutro."
MEETINGS = "Every day at 9:00 send me today's meetings and at 15:00 tomorrow's meetings."


# Model powtarza godzinę w `tresc` albo nie, a pierwsze i drugie zadanie mają różną treść: pora ma być ta z `kiedy`.
@pytest.mark.parametrize(
    ("slowa", "zadania"),
    [
        (ZAMOWIENIA, [("codziennie o 15", "Codziennie o 15 wyślij listę zamówień.", ("codziennie", 15))]),
        (ZAMOWIENIA, [("o 15", "Wyślij listę zamówień o 15.", ("codziennie", 15))]),
        (
            ZAMOWIENIA,
            [("o 9", "Poranna lista o 9.", ("codziennie", 9)), ("o 15", "Lista po obiedzie o 15.", ("codziennie", 15))],
        ),
        (LEKI, [("codziennie wieczorem", "przypomnij o lekach", ("codziennie", 18))]),
        (LEKI, [("wieczorem", "Wieczorne leki.", ("codziennie", 18)), ("rano", "Poranne leki.", ("codziennie", 9))]),
        (LEKI, [("codziennie o 18:00", "Przypomnij o lekach o 18:00", ("codziennie", 18))]),
        (
            RAPORT,
            [
                ("codziennie o 15", "Popołudniowy raport.", ("codziennie", 15)),
                ("w piątki o 17", "Podsumowanie.", ("tygodniowo", 17)),
                ("codziennie o 9", "Poranny raport o 9.", ("codziennie", 9)),
            ],
        ),
        (SPOTKANIA, [("codziennie o 15", "lista na jutro", ("codziennie", 15))]),
        (SPOTKANIA, [("o 15", "lista na jutro", ("codziennie", 15))]),
        (MEETINGS, [("every day at 15:00", "tomorrow's meetings", ("codziennie", 15))]),
        (
            "Od poniedziałku do piątku o 8 i 16 sprawdź stan serwera.",
            [("o 16", "Sprawdź serwer o 16.", ("dni_robocze", 16))],
        ),
        (
            "Codziennie o 10 i 14 sprawdź skrzynkę reklamacji, ale nie w weekendy.",
            [("codziennie o 14", "Reklamacje o 14.", ("dni_robocze", 14))],
        ),
    ],
    ids=[
        "tresc-powtarza-godzine",
        "sama-godzina",
        "dwa-z-godzina-w-tresci",
        "leki-wieczor",
        "leki-sama-pora-dnia",
        "leki-z-godzina",
        "drugi-dzien-obok",
        "data-w-tresci",
        "data-w-tresci-sama-godzina",
        "po-angielsku-czyjes-spotkania",
        "dni-robocze",
        "bez-weekendow",
    ],
)
@pytest.mark.usefixtures("zegar")
def test_godzina_z_kiedy_powiedziana_przez_osobe_nie_znika(slowa, zadania):
    for i, (kiedy, tresc, (rodzaj, godzina)) in enumerate(zadania, 1):
        wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc=tresc, nazwa=f"z{i}", kiedy=kiedy)
        assert not blad, wynik
        assert _pora(i) == (rodzaj, godzina, 0), wynik


@pytest.mark.usefixtures("zegar")
def test_o_drugiej_godzinie_z_prosby_wynik_mowi():
    wynik, _ = wywolaj(praca(ZAMOWIENIA), "rutyna_zaloz", tresc="Lista o 15.", nazwa="a", kiedy="o 15")
    assert "nie trafiło z wiadomości: godzina 9:00" in wynik


@pytest.mark.usefixtures("zegar")
def test_godzina_z_tekstu_do_wyslania_nadal_nie_ustawia_pory():
    slowa = "Codziennie o 9 napisz mi: „zebranie jest o 15, przynieście zestawienie kosztów”."
    wywolaj(praca(slowa), "rutyna_zaloz", tresc="Przypomnij: zebranie o 15.", nazwa="a", kiedy="codziennie o 15")
    assert _pora(1) == ("codziennie", 9, 0)


@pytest.mark.usefixtures("zegar")
def test_data_przy_godzinie_nadal_jest_na_raz():
    slowa = "Codziennie o 9 sprawdź pocztę, jutro o 15 wyślij ofertę."
    wynik, blad = wywolaj(praca(slowa), "rutyna_zaloz", tresc="wyślij ofertę", nazwa="a", kiedy="codziennie o 15")
    assert blad and "na jeden raz" in wynik


# Ta sama praca dwa razy dziennie, a druga godzina to pora dnia: drugie zadanie powstaje, choć pierwsze już stoi.
DRUGA_PORA_DNIA = [
    (
        "Codziennie o 7 i wieczorem policz stany w magazynie.",
        [("o 7", ("codziennie", 7)), ("codziennie wieczorem", ("codziennie", 18))],
    ),
    (
        "Przypominaj mi codziennie w południe i wieczorem o lekach.",
        [("codziennie w południe", ("codziennie", 12)), ("codziennie wieczorem", ("codziennie", 18))],
    ),
    (
        "W dni robocze o 8 i po południu przejrzyj niezapłacone faktury.",
        [("w dni robocze o 8", ("dni_robocze", 8)), ("w dni robocze po południu", ("dni_robocze", 15))],
    ),
    (
        "Every day at 8 am and in the evening check the support inbox.",
        [("every day at 8 am", ("codziennie", 8)), ("every day in the evening", ("codziennie", 18))],
    ),
]


def _zaloz(p, kiedy: str, tresc: str, nazwa: str) -> str:
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc=tresc, nazwa=nazwa, kiedy=kiedy)
    assert not blad, wynik
    return wynik


@pytest.mark.parametrize(("slowa", "zadania"), DRUGA_PORA_DNIA, ids=["magazyn", "leki", "faktury", "po-angielsku"])
@pytest.mark.usefixtures("zegar")
def test_druga_godzina_pora_dnia_przy_tej_samej_tresci(slowa, zadania):
    p = praca(slowa)
    (kiedy_1, (_, pierwsza)), (kiedy_2, (_, druga)) = zadania
    _zaloz(p, kiedy_1, "zrób to i napisz", "a")
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="zrób to i napisz", nazwa="b", kiedy=kiedy_2)
    assert blad and "dodaj_godziny" in wynik, wynik
    _dopisz(p, druga)
    assert _godziny() == [sorted([pierwsza, druga])]


@pytest.mark.parametrize(
    ("pierwsza", "kiedy_1", "dalej", "kiedy_2", "druga"),
    [
        (
            "Codziennie o 8 sprawdź opinie o firmie.",
            "codziennie o 8",
            "Zmień na 8 i wieczorem.",
            "codziennie wieczorem",
            ("codziennie", 18),
        ),
        (
            "W piątki o 9 zrób kopię arkusza z zamówieniami.",
            "w piątki o 9",
            "O 9 i wieczorem.",
            "w piątki wieczorem",
            ("tygodniowo", 18),
        ),
        (
            "Every day at 8 am check the booking calendar.",
            "every day at 8 am",
            "Make it 8 am and in the evening.",
            "every day in the evening",
            ("codziennie", 18),
        ),
    ],
    ids=["opinie", "kopia-w-piatki", "po-angielsku"],
)
@pytest.mark.usefixtures("zegar")
def test_pora_dnia_dolozona_pozniej_do_chodzacego_zadania(pierwsza, kiedy_1, dalej, kiedy_2, druga):
    _zaloz(praca(pierwsza), kiedy_1, "zrób to i napisz", "a")
    p = praca((dalej, pierwsza))
    wynik, blad = wywolaj(p, "rutyna_zaloz", tresc="zrób to i napisz", nazwa="b", kiedy=kiedy_2)
    assert blad and "dodaj_godziny" in wynik, wynik
    poczatek = _godziny()[0]
    _dopisz(p, druga[1])
    assert _godziny() == [sorted([*poczatek, druga[1]])]


@pytest.mark.usefixtures("zegar")
def test_godzina_ktorej_nikt_nie_powiedzial_nadal_odpada():
    p = praca(DRUGA_PORA_DNIA[0][0])
    _zaloz(p, "o 7", "policz stany", "a")
    assert wywolaj(p, "rutyna_zaloz", tresc="policz stany", nazwa="b", kiedy="codziennie o 22")[1]
