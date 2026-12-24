"""Dni wyliczone w treści zadania nie dokładają się do pory; dni wyliczone równolegle do pory zostają."""

import pytest

from openkamil.rutyny import dwa_rytmy
from openkamil.rutyny.pora import rozpoznaj


@pytest.mark.parametrize(
    ("slowa", "opis"),
    [
        ("w każdą środę o 10 zapytaj zespół o plany na czwartek i piątek", "w środy o 10:00"),
        ("co poniedziałek o 9 wyślij grafik na wtorek i środę", "w poniedziałki o 9:00"),
        ("w piątki o 12 zapytaj, kto pracuje w sobotę i niedzielę", "w piątki o 12:00"),
        ("w każdy wtorek przypomnij o spotkaniach w środę, czwartek i piątek", "we wtorki o 9:00"),
        ("w poniedziałki zapytaj o plany na wtorek i na środę", "w poniedziałki o 9:00"),
        ("co piątek o 14 zbierz uwagi o czwartku i piątku", "w piątki o 14:00"),
        ("every Wednesday at 10 ask the team about plans for Thursday and Friday", "w środy o 10:00"),
        ("on Mondays send the schedule for Tuesday and Wednesday at 9", "w poniedziałki o 9:00"),
        ("on Fridays ask who works Saturdays and Sundays at 12", "w piątki o 12:00"),
        ("on Fridays ask about sales and Saturdays openings at 9", "w piątki o 9:00"),
    ],
)
def test_dni_z_tresci_nie_dokladaja_sie(slowa, opis):
    assert rozpoznaj(slowa).opis() == opis


@pytest.mark.parametrize(
    ("slowa", "opis"),
    [
        ("w każdy poniedziałek i środę o 10 przypomnij o raporcie", "w poniedziałki i środy o 10:00"),
        ("co poniedziałek, środę i piątek o 8 przypomnij", "w poniedziałki, środy i piątki o 8:00"),
        ("w każdy poniedziałek o siłowni i w środę o basenie o 18", "w poniedziałki i środy o 18:00"),
        ("on Mondays about gym and on Thursdays about swimming at 6pm", "w poniedziałki i czwartki o 18:00"),
        ("every Monday about gym and every Thursday about swimming at 6pm", "w poniedziałki i czwartki o 18:00"),
        (
            "on Mondays about gym and on Thursdays about swimming and on Fridays about tennis at 6pm",
            "w poniedziałki, czwartki i piątki o 18:00",
        ),
    ],
)
def test_dni_wyliczone_do_pory_zostaja(slowa, opis):
    assert rozpoznaj(slowa).opis() == opis


@pytest.mark.parametrize(
    "slowa",
    ["on Mondays gym, on Thursdays swimming, at 6pm", "w poniedziałki siłownia, w czwartki basen, o 18"],
)
def test_lista_po_przecinkach_bez_godziny_przy_dniu_wraca_z_dwoma_odczytami(slowa):
    assert [p.opis() for p in dwa_rytmy.odczyty(slowa)] == [
        "w poniedziałki o 18:00",
        "w poniedziałki i czwartki o 18:00",
    ]


@pytest.mark.parametrize(
    ("slowa", "opis"),
    [
        ("co poniedziałek o 9 podsumuj, w piątek i sobotę było pusto", "w poniedziałki o 9:00"),
        ("w każdy poniedziałek zapytaj o salę, w środę jest zajęta", "w poniedziałki o 9:00"),
        ("co poniedziałek o 9, w środę też", "w poniedziałki i środy o 9:00"),
    ],
)
def test_sam_przecinek_po_tresci_nie_doklada_dnia(slowa, opis):
    assert rozpoznaj(slowa).opis() == opis
