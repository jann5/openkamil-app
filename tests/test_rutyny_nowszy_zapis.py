"""Powrót do starszej wersji: zadanie z polem pory z nowszej nie znika i działa, a nieczytelne nie zabiera listy."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from openkamil import rutyny
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.rutyny import slack_rutyn
from openkamil.rutyny.pora import Pora
from tests.test_rutyny import nastepna, rutyna, swiat, zaloz  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

# Pierwszy termin zapisany przez nowszą wersję: pon. 4.01.2027 o 9:00 w Warszawie.
PIERWSZY = datetime(2027, 1, 4, 8, 0, tzinfo=UTC)


def _zapisz(id_: int, pora: dict, termin: datetime | None = None) -> None:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        r.pora = json.dumps(pora)
        if termin is not None:
            r.nastepna = termin


def _z_nowszej() -> int:
    id_ = zaloz()
    d = {**json.loads(rutyna(id_).pora), "nowe_pole": "2027-01-04", "czegos_nie_znam": {"a": 1}}
    _zapisz(id_, d, PIERWSZY)
    return id_


def _nieczytelna() -> int:
    id_ = zaloz()
    _zapisz(id_, {"rodzaj": "co_kwartal", "godzina": 9})
    return id_


def test_nieznane_pole_lista_i_zegar_od_zapisanego_terminu(swiat):  # noqa: F811
    id_ = _z_nowszej()
    (w,) = rutyny.lista()
    assert w["kiedy"] == "codziennie o 9:00" and datetime.fromisoformat(w["nastepna"]) == PIERWSZY
    assert swiat.przewin(datetime(2027, 1, 4, 7, 45, tzinfo=UTC), co=timedelta(hours=6)) == []
    assert swiat.przewin(PIERWSZY) == [PIERWSZY]
    assert len(swiat.wykonawca.zlecenia) == 1
    assert nastepna(id_) == datetime(2027, 1, 5, 8, 0, tzinfo=UTC)


def test_nieznane_pole_wstrzymanie_wznowienie_i_usuniecie(swiat):  # noqa: F811
    id_ = _z_nowszej()
    assert rutyny.wstrzymaj(id_)
    assert not rutyny.lista()[0]["aktywna"]
    assert rutyny.wznow(id_, teraz=swiat.zegar.teraz)
    assert rutyny.lista()[0]["aktywna"]
    assert rutyny.usun(id_)
    assert rutyny.lista() == []


def test_nieczytelna_nie_zabiera_listy_i_nie_rusza(swiat, caplog):  # noqa: F811
    zla, dobra = _nieczytelna(), zaloz()
    lista = {w["id"]: w for w in rutyny.lista()}
    assert lista[zla]["kiedy"] == rutyny.NIECZYTELNA and lista[zla]["nastepna"] is None
    assert lista[dobra]["kiedy"] == "codziennie o 9:00"
    assert "teraz nie rusza" in slack_rutyn.opis(lista[zla]) and "następnie" not in slack_rutyn.opis(lista[zla])
    assert "not running now" in slack_rutyn.opis(lista[zla], en=True)
    assert len(swiat.przewin(datetime(2026, 12, 16, 9, 0, tzinfo=UTC))) == 1
    assert len(swiat.wykonawca.zlecenia) == 1
    assert rutyna(zla).aktywna and not [z for z in caplog.records if z.levelname == "ERROR"]
    assert rutyny.sprzatnij() == 0
    assert rutyny.wstrzymaj(zla)
    with pytest.raises(ValueError, match="nie do odczytania"):
        rutyny.wznow(zla)
    assert rutyny.usun(zla)
    assert [w["id"] for w in rutyny.lista()] == [dobra]


def test_nieczytelna_w_narzedziach(zegar):  # noqa: F811
    zla = _nieczytelna()
    wynik, blad = wywolaj(
        praca("codziennie o 10 wyślij mi raport sprzedaży"), "rutyna_zaloz", tresc="Raport sprzedaży", nazwa="sprzedaż"
    )
    assert not blad, wynik
    wynik, blad = wywolaj(praca("pokaż moje rutyny"), "rutyny_lista")
    assert not blad and f"{rutyny.NIECZYTELNA}, prywatnie; teraz nie rusza" in wynik, wynik
    assert "codziennie o 10:00" in wynik
    wynik, blad = wywolaj(
        praca(f"zmień zadanie nr {zla} na 11"), "rutyna_zmien", akcja="zmien", numer=zla, kiedy="o 11"
    )
    assert blad and "załóż na nowo" in wynik, wynik


def test_pora_bez_sensu_to_zawsze_blad_wartosci():
    for zapis in ("", "[]", "{}", '{"rodzaj": "codziennie", "godzina": "9"}', '{"rodzaj": "jednorazowo", "data": 5}'):
        with pytest.raises(ValueError):
            Pora.z_json(zapis)
