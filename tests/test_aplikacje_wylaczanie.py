"""Wyłączenie aplikacji bez odłączania: logowanie zostaje, Kamil nie korzysta, a włączenie jest zgodą człowieka."""

import pytest

from openkamil import narzedzia, szkice, zadania_start
from openkamil.aplikacje import narzedzia_aplikacji as na
from openkamil.aplikacje import rdzen, slack_aplikacji
from tests.test_aplikacje import atrapa, call, czysto, dodaj_publiczny, klient_api, obcy, praca  # noqa: F401


@pytest.fixture
def dok(atrapa, praca):  # noqa: F811
    return dodaj_publiczny(atrapa)["id"]


def test_wylaczona_nie_dziala_ale_jest_na_liscie_z_powodem(atrapa, praca, dok):  # noqa: F811
    szukaj = f"{dok}__search_docs"
    assert "Wynik z aplikacji" in call(praca, szukaj, query="umowa")[0]
    wynik, blad = call(praca, "aplikacja_wlacz", aplikacja="Dokumenty", wlacz=False)
    assert not blad and "Wyłączyłem Dokumenty" in wynik and not praca.szkice  # od razu, bez karty
    r = rdzen.rekord(dok)
    assert r["wylaczona"] and rdzen.polaczona(r) and not rdzen.gotowa(r)

    ile = len(atrapa.wywolania)
    odmowa = call(praca, szukaj, query="umowa")[0]
    assert "wyłączona" in odmowa and "połącz" not in odmowa.casefold()
    assert len(atrapa.wywolania) == ile  # nic nie poszło do aplikacji
    assert "aplikacja_wlacz" in narzedzia.wywolaj(praca, "popros_o_mozliwosc", {"usluga": "Dokumenty"})[0]
    assert "aplikacja_wlacz" in narzedzia.wywolaj(praca, "popros_o_mozliwosc", {"narzedzie": szukaj})[0]
    assert "wyłączona przez człowieka" in call(praca, "aplikacje_lista")[0]
    assert "wyłączona" in slack_aplikacji.stan_po_ludzku(rdzen.widok(r))
    assert "off" in slack_aplikacji.stan_po_ludzku(rdzen.widok(r), en=True)


def test_wlaczenie_czeka_na_zgode_i_przywraca_wszystko(atrapa, praca, dok):  # noqa: F811
    rdzen.ustaw(dok, wlaczona=False)
    call(praca, "aplikacja_wlacz", aplikacja="Dokumenty", wlacz=True)
    assert rdzen.rekord(dok).get("wylaczona")  # sam model nie oddaje sobie dostępu
    sz = szkice.szkic(praca.szkice[-1])
    assert "Dokumenty" in sz.tytul
    assert szkice.zatwierdz(sz.id, "slack:T:U").ok
    assert rdzen.gotowa(rdzen.rekord(dok))
    assert "już włączona" in call(praca, "aplikacja_wlacz", aplikacja="Dokumenty", wlacz=True)[0]
    assert "Wynik z aplikacji" in call(praca, f"{dok}__search_docs", query="umowa")[0]


@pytest.mark.usefixtures("najpierw_karta")
def test_karta_z_wczesniej_nic_nie_zmienia_w_wylaczonej(atrapa, praca, dok):  # noqa: F811
    call(praca, f"{dok}__createIssue", title="Drukarka")
    ile = len(atrapa.wywolania)
    rdzen.ustaw(dok, wlaczona=False)
    assert not szkice.zatwierdz(praca.szkice[-1], "slack:T:U").ok
    assert len(atrapa.wywolania) == ile


def test_tylko_osoba_ktora_podlaczyla(atrapa, praca):  # noqa: F811
    id_ = dodaj_publiczny(atrapa, zespol=True)["id"]
    for wlacz in (False, True):
        call(obcy(), "aplikacja_wlacz", aplikacja="Dokumenty", wlacz=wlacz)
    assert rdzen.gotowa(rdzen.rekord(id_))
    rdzen.ustaw(id_, wlaczona=False)
    assert "Dokumenty" not in call(obcy(), "aplikacje_lista")[0]


def test_okno_wylacza_i_wlacza(atrapa, praca, dok):  # noqa: F811
    api = klient_api()
    a = api.put(f"/ai/aplikacje/{dok}", json={"wlaczona": False}).json()
    assert a["wylaczona"] and a["polaczona"]
    assert api.put(f"/ai/aplikacje/{dok}", json={"nazwa": "Papiery"}).json()["wylaczona"]  # inna zmiana nie włącza
    a = api.put(f"/ai/aplikacje/{dok}", json={"wlaczona": True}).json()
    assert not a["wylaczona"] and "wylaczona" not in rdzen.rekord(dok)


def test_propozycje_na_start_pomijaja_wylaczona():
    a = {"nazwa": "Linear", "katalog": "linear", "polaczona": True, "wygaslo": False}
    w = [str(zadania_start.dostepne(False, [x], False)) for x in (a, {**a, "wylaczona": True})]
    assert "Linear" in w[0] and "Linear" not in w[1]


def test_wylacznik_nie_ma_nic_wspolnego_z_odczytem_innych(atrapa, praca, dok):  # noqa: F811
    n = {x.nazwa: x for x in na.dynamiczne()}[f"{dok}__search_docs"]
    assert n.wlaczone()
    rdzen.ustaw(dok, wlaczona=False)
    assert not n.wlaczone() and "wyłączona" in n.brak().dla_modelu
    rdzen.odlacz(dok)
    assert n.wlaczone()  # odłączona to inny powód niż wyłączona
