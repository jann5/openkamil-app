"""Przechowywanie: surowe zapisy wygasają, pamięć Kamila nie (wiedza z rozmowy trafia do pamięci przed usunięciem)."""

import json
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from openkamil import pamiec, przechowywanie
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db.modele import ProwadzonyWatek, WiadomoscAplikacji, ZdarzenieRozmowy, ZlecenieWKolejce
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie

TERAZ = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
DAWNO = TERAZ - timedelta(days=40)
NIEDAWNO = TERAZ - timedelta(days=2)
ZESPOL = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")


@pytest.fixture(autouse=True)
def baza():
    migruj()


def _watek(m: Miejsce, kiedy: datetime) -> None:
    with sesja() as s:
        dziennik.prowadz(s, m, "UOLA")
        dziennik.dopisz(
            s, Zdarzenie(m.kanal, m.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, "1.0", "UOLA", "hej"), m.watek
        )
    with sesja() as s:
        s.execute(update(ZdarzenieRozmowy).where(ZdarzenieRozmowy.rozmowa == m.rozmowa).values(zapisano=kiedy))


def _zdarzen(m: Miejsce) -> int:
    with sesja() as s:
        return s.scalar(select(func.count()).select_from(ZdarzenieRozmowy).where(ZdarzenieRozmowy.rozmowa == m.rozmowa))


def _zlecenie(stan: str, kiedy: datetime) -> None:
    with sesja() as s:
        s.add(
            ZlecenieWKolejce(
                stan=stan,
                kanal="slack",
                zespol="T1",
                rozmowa="C1",
                watek="1",
                wiadomosc="1",
                zlecajacy="UOLA",
                dane=json.dumps({}),
                utworzono=kiedy,
                zakonczono=kiedy if stan != "czeka" else None,
            )
        )


def test_stary_watek_znika_dopiero_po_przeniesieniu_wiedzy_a_pamiec_zostaje():
    stary, nowy, oporny = (
        Miejsce("slack", "T1", "C1", "1.0"),
        Miejsce("slack", "T1", "C2", "2.0"),
        Miejsce("slack", "T1", "C3", "3.0"),
    )
    _watek(stary, DAWNO), _watek(nowy, NIEDAWNO), _watek(oporny, DAWNO)
    pamiec.zapisz_fakt(ZESPOL, "Piekarnia Złoty Kłos płaci przelewem w 21 dni.", "zespol")

    przeniesione = []

    def przenies(m):
        przeniesione.append(m.rozmowa)
        return m.rozmowa != "C3"  # z C3 nie udało się przenieść wiedzy (np. konto AI zajęte)

    w = przechowywanie.porzadki(TERAZ, przenies=przenies)
    assert sorted(przeniesione) == ["C1", "C3"]
    assert (w.watki_usuniete, w.watki_czekaja) == (1, 1)
    assert _zdarzen(stary) == 0 and _zdarzen(nowy) == 1 and _zdarzen(oporny) == 1
    with sesja() as s:
        assert s.scalar(select(func.count()).select_from(ProwadzonyWatek).where(ProwadzonyWatek.rozmowa == "C1")) == 0
    assert len(pamiec.fakty(ZESPOL)) == 1  # pamięć nie wygasa
    assert przechowywanie.ostatni() is w


def test_stare_zakonczone_zlecenia_wiadomosci_i_pliki_znikaja_nowe_zostaja():
    _zlecenie("gotowe", DAWNO), _zlecenie("gotowe", NIEDAWNO), _zlecenie("czeka", DAWNO)
    with sesja() as s:
        s.add(WiadomoscAplikacji(tekst="stara", odebrana=True, utworzono=DAWNO))
        s.add(WiadomoscAplikacji(tekst="nieodebrana", odebrana=False, utworzono=DAWNO))
    korzen = ustawienia().katalog_danych
    stary, nowy = korzen / "pliki" / "stary", korzen / "pliki" / "nowy"
    for k in (stary, nowy):
        k.mkdir(parents=True)
        (k / "a.txt").write_text("x")
    t = DAWNO.timestamp()
    os.utime(stary / "a.txt", (t, t)), os.utime(stary, (t, t))
    os.utime(nowy / "a.txt", (time.time(), time.time()))

    w = przechowywanie.porzadki(TERAZ, przenies=lambda m: True)
    assert (w.zlecenia, w.wiadomosci, w.pliki) == (1, 1, 1)
    with sesja() as s:
        assert sorted(s.scalars(select(ZlecenieWKolejce.stan)).all()) == ["czeka", "gotowe"]
        assert s.scalars(select(WiadomoscAplikacji.tekst)).all() == ["nieodebrana"]
    assert not stary.exists() and nowy.exists()


def test_zalaczniki_po_wysylce_znikaja_ale_karta_ma_swoj_plik_do_konca():
    korzen = ustawienia().katalog_danych
    dni = {"poczta/wychodzace/dawny": 40, "teams-pliki/dawny": 40, "poczta/wychodzace/karta": 5}
    for nazwa, ile in dni.items():
        k = korzen / nazwa
        k.mkdir(parents=True)
        (k / "umowa.pdf").write_bytes(b"x")
        t = (TERAZ - timedelta(days=ile)).timestamp()
        os.utime(k / "umowa.pdf", (t, t)), os.utime(k, (t, t))
    w = przechowywanie.porzadki(TERAZ, przenies=lambda m: True, okresy=przechowywanie.Okresy(30, 7, 2, 30))
    assert w.pliki == 2
    assert [n for n in dni if (korzen / n).exists()] == ["poczta/wychodzace/karta"]  # karta jest ważna 7 dni


def test_zero_dni_wylacza_wygasanie():
    m = Miejsce("slack", "T1", "C1", "1.0")
    _watek(m, DAWNO), _zlecenie("gotowe", DAWNO)
    zero = przechowywanie.Okresy(0, 0, 0, 0)
    w = przechowywanie.porzadki(TERAZ, przenies=lambda m: True, okresy=zero)
    assert (w.watki_usuniete, w.zlecenia) == (0, 0) and _zdarzen(m) == 1
