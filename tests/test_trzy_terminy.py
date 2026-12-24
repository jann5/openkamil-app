"""Trzy najbliższe terminy stałego zadania: w wyniku narzędzia, na karcie i w aplikacji, z zapisanej pory."""

# ruff: noqa: F811
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import update

from openkamil import rutyny
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rutyny import najblizsze_terminy
from openkamil.rutyny.pora import CO_MINUT, CODZIENNIE, JEDNORAZOWO, TYGODNIOWO, Pora, strefa_tz
from openkamil.rutyny.slack_rutyn import opis
from tests.test_rutyny import START, WARSZAWA, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401


def _ok(slowa, narzedzie="rutyna_zaloz", **argumenty) -> str:
    if narzedzie == "rutyna_zaloz":
        argumenty = {"nazwa": "raport", "tresc": "wyślij raport", **argumenty}
    tekst, blad = wywolaj(praca(slowa), narzedzie, **argumenty)
    assert not blad, tekst
    return tekst


def _pory(id_: int = 1, strefa: str = WARSZAWA) -> list[str]:
    """Zapisane terminy z listy, jako czas w strefie zadania: "2026-12-17 09:00"."""
    w = rutyny.jedna(id_)
    return [f"{datetime.fromisoformat(t).astimezone(strefa_tz(strefa)):%Y-%m-%d %H:%M}" for t in w["terminy"]]


def _utc(*t) -> datetime:
    return datetime(*t, tzinfo=UTC)


def test_wynik_ma_trzy_terminy_i_zegar_rusza_wlasnie_w_nich(zegar):
    wynik = _ok("codziennie o 9 wysyłaj mi raport")
    assert "Najbliższe terminy: śr 16.12 o 9:00, czw 17.12 o 9:00, pt 18.12 o 9:00." in wynik
    zapowiedziane = rutyny.jedna(1)["terminy"]
    assert len(zapowiedziane) == 3
    for t in zapowiedziane:
        chwila = datetime.fromisoformat(t)
        assert rutyna(1).nastepna.replace(tzinfo=UTC) == chwila
        assert zegar.przewin(chwila - timedelta(minutes=1)) == []
        assert zegar.przewin(chwila) == [chwila]


def test_zmiana_podaje_nowe_terminy_co_dwa_tygodnie(zegar):
    _ok("codziennie o 9 wysyłaj mi raport")
    wynik = _ok("zmień na co drugi piątek o 14", "rutyna_zmien", akcja="zmien", numer=1, kiedy="co drugi piątek o 14")
    assert "Najbliższe terminy: pt 18.12 o 14:00, pt 01.01 o 14:00, pt 15.01 o 14:00." in wynik


def test_dwa_dni_w_tygodniu(zegar):
    wynik = _ok("w poniedziałki i czwartki o 8:30 wysyłaj mi raport")
    assert "Najbliższe terminy: czw 17.12 o 8:30, pon 21.12 o 8:30, czw 24.12 o 8:30." in wynik


def test_dwie_godziny_widac_ze_zapisana_jest_jedna(zegar):
    wynik = _ok("codziennie o 9 i o 16 wysyłaj mi raport", kiedy="codziennie o 9")
    assert "Najbliższe terminy: śr 16.12 o 9:00, czw 17.12 o 9:00, pt 18.12 o 9:00." in wynik
    assert "16:00, czw" not in wynik


def test_koniec_i_liczba_razy_pokazuja_tyle_ile_zostalo(zegar):
    wynik = _ok("codziennie o 9 do 17 grudnia wysyłaj mi raport")
    assert "Najbliższe terminy: śr 16.12 o 9:00, czw 17.12 o 9:00." in wynik
    zegar.przewin(START + timedelta(hours=2))
    assert _pory() == ["2026-12-17 09:00"]
    dwa = zaloz(pora=Pora(CODZIENNIE, 9, razy=2))
    assert len(rutyny.jedna(dwa)["terminy"]) == 2


def test_wstrzymane_bez_terminow_a_przerwa_je_przeskakuje(zegar):
    _ok("codziennie o 9 wysyłaj mi raport")
    rutyny.wstrzymaj(1)
    assert rutyny.jedna(1)["terminy"] == []
    rutyny.wznow(1)
    wynik = _ok("zrób przerwę do 23 grudnia", "rutyna_zmien", akcja="wstrzymaj", numer=1, do="2026-12-23")
    assert "Najbliższe terminy: śr 23.12 o 9:00, czw 24.12 o 9:00, pt 25.12 o 9:00." in wynik


def test_zmiana_czasu_godzina_w_strefie_osoby_zostaje(zegar):
    pora = Pora(CODZIENNIE, 9)
    pierwszy = _utc(2027, 3, 27, 8)  # sobota, jeszcze czas zimowy
    t = najblizsze_terminy(pora, pierwszy, WARSZAWA, None, None, pierwszy - timedelta(days=1))
    assert t == [_utc(2027, 3, 27, 8), _utc(2027, 3, 28, 7), _utc(2027, 3, 29, 7)]


def test_karta_po_polsku_i_angielsku_w_strefie_osoby(zegar):
    id_ = zaloz(pora=Pora(TYGODNIOWO, 9, dni=(3,)))
    with sesja() as s:
        nowy_jork = Pora(TYGODNIOWO, 9, dni=(3,)).nastepna(START, "America/New_York")
        s.execute(update(Rutyna).where(Rutyna.id == id_).values(strefa="America/New_York", nastepna=nowy_jork))
    w = rutyny.jedna(id_)
    assert "następnie czw 17.12 o 9:00, czw 24.12 o 9:00, czw 31.12 o 9:00" in opis(w)
    po_angielsku = opis(w, en=True)
    assert "next Thu, 17 Dec at 9:00, Thu, 24 Dec at 9:00, Thu, 31 Dec at 9:00" in po_angielsku


def test_warunek_i_jednorazowe(zegar):
    teraz, jutro = START, _utc(2026, 12, 17, 8)
    dziennie, co_15 = Pora(CODZIENNIE, 9), Pora(CO_MINUT, co=15)

    def ile(pora, warunek):
        return len(najblizsze_terminy(pora, jutro, WARSZAWA, warunek, None, teraz))

    assert ile(dziennie, {"rodzaj": "strona"}) == 3
    assert ile(co_15, None) == 3
    for pora, warunek in ((co_15, {"rodzaj": "poczta"}), (dziennie, {"rodzaj": "sygnal"}), (dziennie, {"rodzaj": "x"})):
        assert ile(pora, warunek) == 0
    raz = Pora(JEDNORAZOWO, 9, data=date(2026, 12, 17).isoformat())
    assert ile(raz, None) == 1
