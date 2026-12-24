"""Zatrzymanie pracy słowem: cała wiadomość po polsku i po angielsku, a zdanie z czymś jeszcze to zwykłe zlecenie."""

import pytest

from openkamil.rozmowa.slowa_stop import cala_wiadomosc


@pytest.mark.parametrize(
    "tekst",
    [
        *("stop", "Stop!", "stój", "zatrzymaj się!", "zatrzymaj pracę", "przerwij to", "anuluj to."),
        *("proszę przestań", "stop, proszę", "zatrzymaj to natychmiast", "nie rób tego", "koniec"),
        *("stop it", "Stop that!", "stop this", "cancel", "Cancel it.", "cancel that", "please stop", "stop, please"),
        *("stop now", "Stop it right now!", "stop working on this", "stop the task", "don’t do that", "abort"),
        *("Kamil stop", "Kamil, cancel that", "  stop  \n"),
    ],
)
def test_cala_wiadomosc_zatrzymuje(tekst):
    assert cala_wiadomosc(tekst)


@pytest.mark.parametrize(
    "tekst",
    [
        *(
            "",
            "Cancel the meeting with Anna",
            "cancel my subscription",
            "cancel that order",
            "cancel the 3pm call, please",
        ),
        *("stop it and send what you have", "stop the newsletter", "stop sending me reports", "stop that campaign"),
        *("don't do it tomorrow", "can you cancel?", "what does stop mean", "non-stop", "stopka", "stop-loss"),
        *(
            "anuluj spotkanie z Anną",
            "zatrzymaj kampanię",
            "stop dla nowych faktur",
            "koniec miesiąca",
            "anuluj to spotkanie",
        ),
        *("przestań wysyłać raporty", "nie rób tego w piątek", "please", "kamil", "teraz", "stopitnow", "cancelthat"),
    ],
)
def test_zdanie_o_czyms_to_zwykle_zlecenie(tekst):
    assert not cala_wiadomosc(tekst)
