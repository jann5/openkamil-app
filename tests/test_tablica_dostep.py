"""Żywa tablica: kto o niej wie i kto nią rządzi, gdy ktoś jest poza kanałem albo Slack akurat nie odpowiada."""

from urllib.error import URLError

import pytest

from openkamil import pamiec_md, szkice, tablica
from openkamil import tablica_narzedzia as tn
from openkamil.pamiec import Gdzie
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import (
    ANIA,
    KANAL,
    MOJE,
    b,  # noqa: F401
    idz,
    karta,
    lista,
    nie,
    praca,
    tresc,
    wolaj,
    wystaw,
    zmien,
)
from tests.test_zbieranie import SZEF, biuro  # noqa: F401

ANI = "slack:T1:U_ANIA"


@pytest.fixture
def szef_to_wlasciciel(monkeypatch):
    monkeypatch.setattr(pamiec_md, "wlasciciel", lambda *_: [MOJE, Gdzie(SZEF, "slack:T1")])


@pytest.mark.usefixtures("najpierw_karta")
def test_wlasciciel_nie_widzi_ani_nie_konczy_cudzej_prywatnej_tablicy(b, szef_to_wlasciciel):  # noqa: F811, ARG001
    lista(g=ANIA, zakres="osoba", rozmowa="D_U_ANIA", nazwa="Moje leczenie")
    ania = praca("D_U_ANIA", ANIA, ANI)
    t = wystaw(ania, lista="Moje leczenie", kanal="prywatnie")
    szef = praca("D_U_SZEF")
    assert "Moje leczenie" not in wolaj(szef, tn.STAN, {})[0]
    assert "nie ma żywej tablicy" in nie(szef, tn.ZAMKNIJ, numer=t.id)
    assert tablica.jedna(t.id).stan == tablica.ZYWA
    assert "Moje leczenie" in wolaj(ania, tn.STAN, {})[0]


@pytest.mark.usefixtures("najpierw_karta")
def test_wlasciciel_rzadzi_cudza_tablica_tylko_na_kanale_na_ktorym_jest(b, szef_to_wlasciciel):  # noqa: F811, ARG001
    lista()
    t = wystaw(praca(KANAL, ANIA, ANI))
    szef = praca("D_U_SZEF")
    assert "Targi" in wolaj(szef, tn.STAN, {})[0]
    b.slack.na_kanale = {"U_ANIA", "U_BOB"}
    assert "Targi" not in wolaj(szef, tn.STAN, {})[0]
    assert "nie ma żywej tablicy" in nie(szef, tn.ZAMKNIJ, numer=t.id)
    b.slack.na_kanale = {"U_ANIA", "U_SZEF"}
    assert not wolaj(szef, tn.ZAMKNIJ, {"numer": t.id})[1]


@pytest.mark.usefixtures("najpierw_karta")
def test_kto_wyszedl_z_kanalu_nie_zmienia_na_nim_tablicy(b):  # noqa: F811
    lista()
    ania = praca("D_U_ANIA", ANIA, ANI)
    t = wystaw(praca(KANAL, ANIA, ANI))
    k = karta(ania, numer=t.id, tytul="Nowy tytuł")  # karta jeszcze z czasu, gdy tam była
    b.slack.na_kanale = {"U_SZEF", "U_BOB"}
    r = szkice.zatwierdz(k.id, ANI)
    assert not r.ok and "nie jest na kanale" in r.tekst
    assert "nie jest na kanale" in nie(ania, numer=t.id, tytul="Jeszcze inny")
    assert tablica.jedna(t.id).tytul == "Targi"
    # Zakończyć własną tablicę może zawsze: nic nowego na kanał nie trafia.
    assert not wolaj(ania, tn.ZAMKNIJ, {"numer": t.id})[1]


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("jak", ["zawezona", "usunieta"])
def test_ukryta_tresc_znika_takze_po_chwilowej_awarii_slacka(b, jak):  # noqa: F811
    lista(zakres="osoba")
    zmien(dla_zespolu=True)
    t = wystaw()
    b.slack.przy_zmianie = URLError("brak sieci")
    if jak == "zawezona":
        zmien(co="lista_cofnij")
    else:
        zmien(usun_liste=True)
    assert "Wysłać umowę" in tresc(b.slack.na()[0]) + str(b.slack.na()[0])
    b.slack.przy_zmianie = None
    idz(b, hours=2)
    assert "Wysłać umowę" not in str(b.slack.na()[0])
    assert tablica.jedna(t.id).stan == tablica.ZAMKNIETA
    assert len([w for w in b.slack.na("D_U_SZEF") if "nie jest już odświeżana" in w["text"]]) == 1
