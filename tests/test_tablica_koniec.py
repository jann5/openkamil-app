"""Koniec tablicy przy zerwanym łączu: wiadomość na kanale nie może dalej udawać aktualnej."""

from urllib.error import URLError

import pytest

from openkamil import tablica
from openkamil import tablica_narzedzia as tn
from openkamil.db import sesja
from openkamil.db.modele import Tablica
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import KANAL, b, idz, lista, praca, tresc, wolaj, wystaw, zmien  # noqa: F401
from tests.test_zbieranie import biuro, blad  # noqa: F401

pytestmark = pytest.mark.usefixtures("najpierw_karta")

KONIEC = "Nie jest już odświeżana"


def zakoncz_bez_sieci(b) -> Tablica:  # noqa: F811
    lista()
    t = wystaw()
    b.slack.przy_zmianie = URLError("brak sieci")
    tekst, zle = wolaj(praca(KANAL), tn.ZAMKNIJ, {})
    assert not zle and "Slack teraz nie odpowiada" in tekst and "został" not in tekst
    return t


def test_dopisek_pojawia_sie_sam_gdy_wroci_lacze(b):  # noqa: F811
    t = zakoncz_bez_sieci(b)
    assert KONIEC not in tresc(b.slack.na()[0])
    assert "jeszcze tego nie widać" in wolaj(praca(KANAL), tn.STAN, {})[0]
    b.slack.przy_zmianie = None
    idz(b, hours=2)
    assert KONIEC in tresc(b.slack.na()[0])
    assert "jeszcze tego nie widać" not in wolaj(praca(KANAL), tn.STAN, {})[0]
    po = tablica.jedna(t.id)
    assert (po.stan, po.powod, po.nastepna) == (tablica.ZAMKNIETA, "osoba", None)
    assert tablica.krok(b.zegar.teraz) == 0


def test_lista_schowana_przed_powrotem_lacza_nie_wychodzi_w_dopisku(b):  # noqa: F811
    lista(zakres="osoba")
    zmien(dla_zespolu=True)
    wystaw()
    b.slack.przy_zmianie = URLError("brak sieci")
    wolaj(praca(KANAL), tn.ZAMKNIJ, {})
    zmien(co="lista_cofnij")
    b.slack.przy_zmianie = None
    idz(b, hours=2)
    assert "Wysłać umowę" not in str(b.slack.na()[0])


def test_slack_odmawia_na_stale_wiec_nie_ponawiamy(b):  # noqa: F811
    lista()
    t = wystaw()
    b.slack.przy_zmianie = blad("edit_window_closed")
    wolaj(praca(KANAL), tn.ZAMKNIJ, {})
    assert tablica.jedna(t.id).nastepna is None and tablica.krok(b.zegar.teraz) == 0


def test_sprzatanie_nie_gubi_starej_tablicy_ktora_czeka(b):  # noqa: F811
    t = zakoncz_bez_sieci(b)
    with sesja() as s:
        s.get(Tablica, t.id).utworzono = b.zegar.teraz - 2 * tablica.TRZYMAJ
    tablica.sprzatnij(b.zegar.teraz)
    assert tablica.jedna(t.id) is not None
    tablica.sprzatnij(b.zegar.teraz + 2 * tablica.TRZYMAJ)
    assert tablica.jedna(t.id) is None


@pytest.mark.parametrize("wraca", [True, False])
def test_usun_moje_dane_gdy_dopisek_jeszcze_czeka(b, wraca):  # noqa: F811
    zakoncz_bez_sieci(b)
    b.slack.przy_zmianie = None if wraca else URLError("brak sieci")
    with sesja() as s:
        tablica.usun_osoby(s, "slack", "T1", "U_SZEF")
    assert tablica.pozegnaj_usuniete() == (0 if wraca else 1)
    assert (KONIEC in tresc(b.slack.na()[0])) is wraca
