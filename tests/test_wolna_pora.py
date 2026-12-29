"""Wspólna wolna pora: przecięcie zajętych godzin kilku osób, liczone przez kod."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from openkamil import narzedzia, wolna_pora
from openkamil.pamiec import Gdzie
from tests.test_mac_apki import _ts, call, mac  # noqa: F401


class Teraz(datetime):
    """12:07 w Warszawie. Bez strefy: godzina na zegarze maszyny, a ta może stać w innej strefie niż osoba."""

    @classmethod
    def now(cls, tz=None):
        t = datetime(2026, 12, 21, 12, 7, tzinfo=ZoneInfo("Europe/Warsaw")).astimezone(tz)
        return cls.combine(t.date(), t.time(), tzinfo=tz)


@pytest.fixture(autouse=True)
def poniedzialek(monkeypatch):
    monkeypatch.setattr(wolna_pora, "datetime", Teraz)


def szukaj(**a):
    return call(narzedzia.Praca(Gdzie("U1", "T1")), "wolna_pora", **a)


def z(od, do):
    return {"od": od, "do": do}


OLA = {"kto": "Ola", "zajete": [z("2026-12-22T09:00", "2026-12-22T12:00"), z("2026-12-22T15:30", "2026-12-22T17:00")]}
MAREK = {
    "kto": "Marek",
    "zajete": [z("2026-12-22T08:00", "2026-12-22T09:00"), z("2026-12-22T13:00", "2026-12-22T14:00")],
}


def test_wspolna_pora_trzech_osob():
    t, blad = szukaj(osoby=[OLA, MAREK], od="2026-12-22", do="2026-12-22", minuty=60)
    assert not blad
    assert "- wt. 2026-12-22 12:00–13:00" in t and "- wt. 2026-12-22 14:00–15:30" in t
    assert t.count("\n- ") == 2
    # z dojazdem 30 minut zostaje mniej, a krótsze spotkanie dalej się mieści
    t, _ = szukaj(osoby=[OLA, MAREK], od="2026-12-22", do="2026-12-22", minuty=30, przerwa=30)
    assert "14:30–15:00" in t and "12:00–13:00" not in t


def test_bez_wspolnej_pory_mowi_kogo_zabraknie():
    zajety = {"kto": "Sala A", "zajete": [z("2026-12-22", "2026-12-22")]}
    t, blad = szukaj(osoby=[OLA, MAREK, zajety], od="2026-12-22", do="2026-12-22")
    assert not blad and "Nie ma pory" in t and "12:00–13:00: zajęte: Sala A" in t


def test_stykajace_sie_godziny_to_jedna_wolna_pora():
    ania = {
        "kto": "Ania",
        "dostepne": [z("2026-12-23T10:30", "2026-12-23T11:00"), z("2026-12-23T10:00", "2026-12-23T10:30")],
    }
    t, blad = szukaj(osoby=[ania], od="2026-12-23", do="2026-12-23", minuty=60)
    assert not blad and "śr. 2026-12-23 10:00–11:00" in t


def test_dostepne_tylko_w_podanych_godzinach_i_strefa():
    ania = {"kto": "Ania", "dostepne": [z("2026-12-23T14:00", "2026-12-23T16:00")]}
    klient = {"kto": "Klient", "zajete": [z("2026-12-23T13:00:00+00:00", "2026-12-23T14:00:00+00:00")]}
    t, _ = szukaj(osoby=[ania, klient], od="2026-12-21", do="2026-12-31")
    od = datetime.fromisoformat("2026-12-23T14:00:00+00:00").astimezone()
    if od.hour == 15:  # komputer w polskiej strefie: 13:00 UTC to 14:00
        assert "śr. 2026-12-23 15:00–16:00" in t
    assert t.count("\n- ") == 1


def test_swieta_weekendy_i_dzisiejszy_poranek_odpadaja():
    t, _ = szukaj(osoby=[{"kto": "Ola", "zajete": [z("2026-12-21T16:00", "2026-12-21T17:00")]}], do="2026-12-28")
    assert "pon. 2026-12-21 12:15–16:00" in t  # teraz jest 12:07
    assert not any(d in t.split("czas")[1] for d in ("12-24", "12-25", "12-26", "12-27")) and "2026-12-28" in t
    t, _ = szukaj(osoby=[OLA], od="2026-12-26", do="2026-12-26", wolne_dni=True)
    assert "sob. 2026-12-26 08:00–17:00" in t
    t, blad = szukaj(osoby=[OLA], od="2026-12-25", do="2026-12-27")
    assert blad and "wolne_dni" in t


@pytest.mark.parametrize(
    ("d", "wolne"),
    [("2026-04-05", 1), ("2026-04-06", 1), ("2026-06-04", 1), ("2027-03-29", 1), ("2024-12-24", 0), ("2026-04-07", 0)],
)
def test_swieta_ruchome(d, wolne):
    assert wolna_pora.swieto(date.fromisoformat(d)) == bool(wolne)


def test_kalendarz_maca_i_wydarzenia_calodniowe(mac, monkeypatch):  # noqa: F811
    from openkamil.ekran import mac_apki

    stan, p = mac
    # Opis narzędzia powstaje przy starcie, więc na Windowsie ma pole Windowsa.
    na_macu = {n.nazwa: n for n in wolna_pora.narzedzia()}
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [na_macu.get(n.nazwa, n) for n in narzedzia.NARZEDZIA])
    t, blad = call(p, "wolna_pora", osoby=[OLA], kalendarze_maca=["*"], od="2026-12-22", do="2026-12-22")
    assert not blad  # na Macu zajęte 9–10 i 14–15
    assert "12:00–14:00" in t and "08:00–09:00" in t and "15:00" not in t
    t, blad = call(p, "wolna_pora", kalendarze_maca=["Prywatny"], od="2026-12-22", do="2026-12-22")
    assert blad and "Praca" in t
    urlop = {"tytul": "Urlop Oli", "od": _ts("2026-12-22T00:00"), "do": _ts("2026-12-23T00:00"), "caly_dzien": True}
    monkeypatch.setattr(mac_apki, "wydarzenia", lambda *a: [{**urlop, "kalendarz": "Zespół"}])
    t, _ = call(p, "wolna_pora", kalendarze_maca=["*"], od="2026-12-22", do="2026-12-22")
    assert "Urlop Oli" in t and "08:00–17:00" in t


def test_cudzy_mac_brak_danych_i_zle_dane():
    t, blad = szukaj(**{wolna_pora._pole_komputera(): ["*"]})
    assert blad and "podaj w osoby" in t
    assert szukaj()[1]
    t, blad = szukaj(osoby=[{"kto": "Marek"}, OLA], do="2026-12-22")
    assert not blad and "liczone jako wolne cały czas: Marek" in t
    for zle, slowo in (
        ({"osoby": [{"kto": "A", "zajete": [z("jutro", "pojutrze")]}]}, "2026-12-22"),
        ({"osoby": [{"kto": "A", "zajete": [z("2026-12-22T10:00", "2026-12-22T09:00")]}]}, "nie jest po"),
        ({"osoby": [OLA], "godziny": "rano"}, "8-17"),
        ({"osoby": [OLA], "od": "2026-12-01", "do": "2026-12-05"}, "minął"),
        ({"osoby": [OLA], "minuty": 1}, "minuty"),
        ({"osoby": [{"zajete": []}]}, "kto"),
    ):
        t, blad = szukaj(**zle)
        assert blad and slowo in t, zle
