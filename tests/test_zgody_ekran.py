"""Z3: „Na co Kamil ma zgodę” w aplikacji (lista, „Cofnij”, dziennik) i cofanie zgody po numerze."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, zgody
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.pamiec import WLASCICIEL

ANIA = "slack:T1:U0ANIA123"
OLA = "slack:T1:U0OLA4567"
KANAL = "slack:T1:#raporty"


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def api():
    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})


def zgoda_slowami(kto: str, tekst: str = "wysyłaj raport na #raporty bez pytania", kanal: str = KANAL):
    d = zgody.Dzialanie(kto, zgody.SLACK_WPIS, (kanal,), "Raport", narzedzie="slack_napisz")
    return zgody.udziel(d, zgody.Slowa(kto, tekst, "slack:T1:C1"))


def wyslij(kto: str) -> zgody.Decyzja:
    d = zgody.Dzialanie(
        kto, zgody.SLACK_WPIS, (KANAL,), "Raport: 100 zł", narzedzie="slack_napisz", tytul="wpis na #raporty"
    )
    decyzja = zgody.ocen(d)
    if decyzja.sam:
        zgody.zapisz_slad(d, decyzja, wynik="ok")
    return decyzja


def test_lista_zgod_wszystkich_osob_i_podsumowanie(api):
    a, o = zgoda_slowami(ANIA), zgoda_slowami(OLA)
    wyslij(ANIA)
    j = api.get("/ai/zgody").json()
    assert {z["id"] for z in j["zgody"]} == {a.id, o.id}
    z = next(z for z in j["zgody"] if z["id"] == a.id)
    assert z["zrodlo"] == "slowa" and z["opis"] == "pisać wpisy do: #raporty" and "bez pytania" in z["cytat"]
    assert z["cofnieto"] is None and z["osoba"] == "U0ANIA123"
    assert j["podsumowanie"].startswith("Bez pytania w ostatnich 7 dniach (1)")
    assert "do Ciebie" not in j["podsumowanie"]


def test_cofnij_w_aplikacji_dziala_od_razu_i_drugi_klik_nic_nie_psuje(api):
    z = zgoda_slowami(ANIA)
    assert wyslij(ANIA).sam
    r = api.post(f"/ai/zgody/{z.id}/cofnij")
    assert r.status_code == 200 and r.json()["cofnieto"]
    assert not wyslij(ANIA).sam  # następny wpis znowu czeka na kartę
    assert api.post(f"/ai/zgody/{z.id}/cofnij").status_code == 200
    with sesja() as s:
        assert s.get(ZgodaStala, z.id).cofnal == WLASCICIEL
    assert api.get("/ai/zgody").json()["zgody"] == []
    assert [x["id"] for x in api.get("/ai/zgody?cofniete=true").json()["zgody"]] == [z.id]
    assert api.post("/ai/zgody/999/cofnij").status_code == 404


def test_cofnij_tylko_z_okna_aplikacji(api):
    z = zgoda_slowami(ANIA)
    r = api.post(f"/ai/zgody/{z.id}/cofnij", headers={"Origin": "https://zla-strona.example"})
    assert r.status_code == 403 and zgody.lista(ANIA)


def test_dziennik_bez_pytania(api):
    z = zgoda_slowami(ANIA)
    wyslij(ANIA)
    (w,) = api.get("/ai/zgody/dziennik").json()
    assert w["kto"] == ANIA and w["tytul"] == "wpis na #raporty" and w["zgoda"] == z.id and w["odbiorcy"] == [KANAL]
    assert api.get("/ai/zgody/dziennik?dni=0").status_code == 422


def test_cofnij_zgode_po_numerze_tylko_ta_jedna():
    a = zgoda_slowami(ANIA)
    b = zgoda_slowami(ANIA, "wpisy na #ogolny też bez pytania", "slack:T1:#ogolny")
    cofniete = zgody.cofnij_slowami(zgody.Slowa(ANIA, f"cofnij zgodę nr {a.id}"))
    assert [x.id for x in cofniete] == [a.id]
    assert [x.id for x in zgody.lista(ANIA)] == [b.id]


def test_cofnij_numer_cudzej_zgody_nic_nie_robi():
    o = zgoda_slowami(OLA)
    assert zgody.cofnij_slowami(zgody.Slowa(ANIA, f"cofam zgodę {o.id}")) == []
    assert zgody.lista(OLA)


def test_krotkie_nazwy_odbiorcow_w_opisie(monkeypatch):
    from openkamil.kanaly import slack_wpis

    monkeypatch.setitem(slack_wpis._osoby, "U0OLA4567", "Ola")
    d = zgody.Dzialanie(ANIA, zgody.SLACK_DM, ("slack:T1:U0OLA4567",), "x")
    z = zgody.udziel(d, zgody.Przycisk(ANIA))
    assert z.opis == "pisać wiadomości do: @Ola"


# --- swoboda właściciela z aplikacji (przełączniki „bez pytania”) ---------------------------------------------------
def _mail(kto: str, adres: str = "klient@firma.pl", tresc: str = "Dzień dobry, przesyłam notatkę.") -> zgody.Dzialanie:
    return zgody.Dzialanie(kto, zgody.MAIL, (adres,), tresc, narzedzie="poczta_wyslij", tytul="Notatka")


def test_swoboda_domyslnie_wylaczona_i_kamil_pyta(api):
    assert api.get("/ai/zgody/swoboda").json() == {"mail": False, "wiadomosci": False, "wpisy": False}
    assert not zgody.ocen(_mail(WLASCICIEL)).sam


def test_swoboda_mail_dziala_dla_kazdego_odbiorcy_i_cofa_sie_od_razu(api):
    j = api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": False, "wpisy": False}).json()
    assert j == {"mail": True, "wiadomosci": False, "wpisy": False, "czekaja": []}
    for adres in ("klient@firma.pl", "ktos@inna.com"):
        assert zgody.ocen(_mail(WLASCICIEL, adres)).sam
    # zgoda jest na liście „Na co Kamil ma zgodę” z opisem po ludzku i da się ją cofnąć przyciskiem
    z = api.get("/ai/zgody").json()["zgody"]
    assert [x["opis"] for x in z] == ["wysyłać maile do każdego (ustawione w aplikacji)"]
    assert api.post(f"/ai/zgody/{z[0]['id']}/cofnij").status_code == 200
    assert not zgody.ocen(_mail(WLASCICIEL)).sam
    assert api.get("/ai/zgody/swoboda").json()["mail"] is False
    j = api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": False, "wpisy": False}).json()
    assert j["mail"] is True  # włączenie po cofnięciu daje nową zgodę
    api.put("/ai/zgody/swoboda", json={"mail": False, "wiadomosci": False, "wpisy": False})
    assert not zgody.ocen(_mail(WLASCICIEL)).sam


def test_swoboda_nie_obejmuje_ofert_kwot_ani_innych_ludzi_ani_innego_rodzaju(api, monkeypatch):
    api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": False, "wpisy": False})
    assert not zgody.ocen(_mail(WLASCICIEL, tresc="Oferta: 100 zł netto, termin do piątku.")).sam
    assert not zgody.ocen(_mail(ANIA)).sam  # kolega z zespołu nie jest właścicielem
    d = zgody.Dzialanie(WLASCICIEL, zgody.SLACK_WPIS, (KANAL,), "Raport", narzedzie="slack_napisz")
    assert not zgody.ocen(d).sam  # inny rodzaj niż włączony
    d = zgody.Dzialanie(WLASCICIEL, zgody.MAIL, (), "Notatka")
    assert not zgody.ocen(d).sam  # bez odbiorcy swoboda nic nie znaczy
    usun = zgody.Dzialanie(WLASCICIEL, zgody.USUN, (), "Skasuj plik")
    assert not zgody.ocen(usun).sam  # usuwanie zawsze pyta
    api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": True, "wpisy": True})
    assert zgody.ocen(d := zgody.Dzialanie(WLASCICIEL, zgody.TEAMS_DM, ("teams:T:U9",), "Cześć")).sam
    assert zgody.ocen(zgody.Dzialanie(WLASCICIEL, zgody.SLACK_WPIS, (KANAL,), "Raport")).sam
    assert d


def test_swoboda_obejmuje_kazdy_komunikator_a_stara_zgoda_sie_nie_rozszerza(api):
    def sam(rodzaj, do):
        return zgody.ocen(zgody.Dzialanie(WLASCICIEL, rodzaj, (do,), "Spotkanie o 10")).sam

    # Włączone, zanim Kamil umiał pisać w Telegramie: jest zgoda tylko na Slacka.
    zgody.udziel(zgody.Dzialanie(WLASCICIEL, zgody.SLACK_DM, (zgody.KAZDY,)), zgody.Przycisk(WLASCICIEL, True))
    stan = api.get("/ai/zgody/swoboda").json()
    assert stan["wiadomosci"] and sam(zgody.SLACK_DM, "slack:T1:U1") and not sam(zgody.TELEGRAM_DM, "telegram:B1:1")
    api.put("/ai/zgody/swoboda", json={**stan, "mail": True})  # zmiana czegoś innego też jej nie rozszerza
    assert not sam(zgody.TELEGRAM_DM, "telegram:B1:1")
    for wl in (False, True):
        api.put("/ai/zgody/swoboda", json={**stan, "wiadomosci": wl})
        for rodzaj in (zgody.SLACK_DM, zgody.TEAMS_DM, zgody.TELEGRAM_DM, zgody.DISCORD_DM):
            assert sam(rodzaj, "x:B1:1") is wl


def test_swoboda_wlasciciela_dziala_tez_pod_kluczem_komunikatora(api, monkeypatch):
    from openkamil import zespol as modul_zespolu

    class Zespol:
        def wlasciciel(self, kanal, zespol):
            return "U0WLASC" if (kanal, zespol) == ("slack", "T1") else None

    monkeypatch.setattr(modul_zespolu, "zespol", lambda: Zespol())
    api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": False, "wpisy": False})
    assert zgody.ocen(_mail("slack:T1:U0WLASC")).sam
    assert not zgody.ocen(_mail("slack:T1:U0INNA")).sam
    assert not zgody.ocen(_mail("slack:T2:U0WLASC")).sam


def test_swoboda_zapis_tylko_z_tego_komputera(api):
    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    obcy = TestClient(app, base_url="http://127.0.0.1", client=("203.0.113.9", 5000), headers={"X-OpenKamil": "1"})
    assert obcy.put("/ai/zgody/swoboda", json={"mail": True}).status_code in (401, 403)
    assert not zgody.ocen(_mail(WLASCICIEL)).sam


# --- karta mówi, które ustawienie puściłoby to bez pytania -----------------------------------------------------------
def test_karta_wlasciciela_wskazuje_ustawienie_swobody(api):
    powod = zgody.ocen(_mail(WLASCICIEL)).powod
    assert powod.startswith("zewnętrzny adres klient@firma.pl: brak zgody stałej")
    assert "„Maile”" in powod and zgody.SWOBODA_GDZIE in powod
    wpis = zgody.ocen(zgody.Dzialanie(WLASCICIEL, zgody.SLACK_WPIS, (KANAL,), "Raport")).powod
    assert "„Wpisy na kanałach”" in wpis
    dm = zgody.ocen(zgody.Dzialanie(WLASCICIEL, zgody.TEAMS_DM, ("teams:T:U9",), "Cześć")).powod
    assert "„Wiadomości prywatne”" in dm
    api.put("/ai/zgody/swoboda", json={"mail": True, "wiadomosci": False, "wpisy": False})
    assert zgody.swoboda_obejmie(_mail(WLASCICIEL)) is None  # już włączone: puszcza bez karty
    assert zgody.ocen(_mail(WLASCICIEL)).sam


def test_bez_podpowiedzi_gdy_swoboda_by_nie_pomogla():
    for d in (
        _mail(ANIA),  # nie właściciel: ustawienie i tak go nie dotyczy
        _mail(WLASCICIEL, tresc="Oferta: 100 zł netto, termin do piątku."),  # oferta zawsze z kartą
        zgody.Dzialanie(WLASCICIEL, zgody.MAIL, (), "Notatka"),  # bez odbiorcy
        zgody.Dzialanie(WLASCICIEL, zgody.USUN, (), "Skasuj plik"),
    ):
        decyzja = zgody.ocen(d)
        assert not decyzja.sam and zgody.swoboda_obejmie(d) is None
        assert zgody.SWOBODA_GDZIE not in decyzja.powod


def test_podpowiedz_przy_nowym_odbiorcy_spoza_zgody_stalej():
    zgody.udziel(_mail(WLASCICIEL, "stary@firma.pl"), zgody.Przycisk(WLASCICIEL))
    decyzja = zgody.ocen(_mail(WLASCICIEL, "nowy@firma.pl"))
    assert decyzja.powod.startswith("nowy odbiorca spoza zgody: nowy@firma.pl")
    assert "„Maile”" in decyzja.powod


def decyzja(co: str, kto: str = WLASCICIEL, miejsce: str = "slack:T1:C0SOCIAL01", **a):
    from openkamil import decyzje

    return decyzje.zapisz(decyzje.Wpis(kto, decyzje.WYSYLKA, miejsce, co, nazwa="#social", cytat="moje słowa", **a))


def test_ekran_pokazuje_decyzje_ze_slow_i_cofa_je(api):
    """Zgoda zapisana ze słów (decyzje.py) jest na ekranie obok dawnych. Cofnięta znaczy: od teraz pytam."""
    from openkamil import decyzje

    stara, nowa = zgoda_slowami(ANIA), decyzja(decyzje.NIE_PYTAJ)
    lista = {z["id"]: z for z in api.get("/ai/zgody").json()["zgody"]}
    assert set(lista) == {stara.id, -nowa.id}
    z = lista[-nowa.id]
    assert z["osoba"] == "Ty" and "#social" in z["opis"] and "na stałe" in z["opis"] and z["cytat"] == "moje słowa"
    assert api.post(f"/ai/zgody/{-nowa.id}/cofnij").json()["cofnieto"]
    assert api.post(f"/ai/zgody/{-nowa.id}/cofnij").status_code == 200, "drugi klik niczego nie zmienia"
    [w] = decyzje.czynne()
    assert w.decyzja == decyzje.PYTAJ and w.miejsce == nowa.miejsce
    [z] = [z for z in api.get("/ai/zgody").json()["zgody"] if z["id"] < 0]
    assert z["rodzaj"] == zgody.PYTAJ and "najpierw pytam" in z["opis"]
    assert api.post(f"/ai/zgody/{z['id']}/cofnij").json()["cofnieto"] and not decyzje.czynne()
    assert api.post("/ai/zgody/-999/cofnij").status_code == 404
