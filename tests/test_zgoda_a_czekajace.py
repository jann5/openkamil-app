"""Osoba cofa zgodę stałą, a zaplanowana wcześniej wysyłka i tak wyjdzie. Kamil ma o niej powiedzieć i zapytać."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia, rutyny, wysylka_pozniej, zgoda_a_czekajace, zgody
from openkamil.pamiec import WLASCICIEL
from openkamil.rozmowa.model import Miejsce
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_seria_maili import GDZIE, JA, baza, wyslane  # noqa: F401
from tests.test_wysylka_pozniej import JUTRO_8, MAIL, biuro, umow, zaplanowane  # noqa: F401
from tests.test_wysylka_pozniej import praca as praca_pozniej

COFNIJ = "Od teraz pytaj mnie przed wysłaniem maila"
SAM = Miejsce("slack", "T1", "D1", "1.1")
KANAL = Miejsce("slack", "T1", "C9", "1.1")
CZEKA = "zaplanowała wcześniej"
OLA = "slack:T1:U0OLA4567"


def bez_kart(nota: str) -> bool:
    """Po cofnięciu nie ma nic o kartach: zostaje najwyżej zdanie o zapisanej prośbie, żeby pytać."""
    reszta = nota.split("co cofnięto.")[1]
    return reszta == "]" or (CZEKA not in reszta and "zapisane jako prośba" in reszta)


def zgoda(kto: str = JA, rodzaj: str = zgody.MAIL, do: str = "mail:ali@test.local") -> zgody.Zgoda:
    return zgody.udziel(zgody.Dzialanie(kto, rodzaj, (do,), "Dzień dobry"), zgody.Przycisk(kto))


def napisz(*slowa: str, miejsce: Miejsce = SAM, kto: str = JA) -> narzedzia.Praca:
    return narzedzia.otworz(GDZIE, kto=kto, miejsce=miejsce, slowa=slowa)[1]


def umow_w(miejsce: Miejsce, **kw) -> int:
    p = praca_pozniej()
    p.miejsce = miejsce
    return umow(p, **kw)


@pytest.fixture
def okno(monkeypatch):
    from openkamil.ai import api as modul

    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (JA, WLASCICIEL))
    app = FastAPI()
    app.include_router(modul.router)
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})


# --- słowami --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slowa", [COFNIJ, "From now on ask me before sending emails"])
def test_slowami_mowi_co_wyjdzie_do_kogo_kiedy_i_pyta(biuro, wyslane, slowa):  # noqa: F811
    zgoda()
    nr = umow_w(SAM)
    p = napisz(slowa)
    assert zgody.lista(JA) == [] and "cofnęła zgodę stałą" in p.nota_zgod
    assert CZEKA in p.nota_zgod and f"nr {nr}: " in p.nota_zgod and "zapytaj jednym zdaniem" in p.nota_zgod
    assert "ali@test.local" in p.nota_zgod and MAIL["temat"] in p.nota_zgod and "8:00" in p.nota_zgod
    assert rutyny.jedna(nr)["aktywna"]  # Kamil sam niczego nie kasuje
    biuro.o(JUTRO_8)
    assert len(wyslane) == 1


def test_angielska_rozmowa_dostaje_angielski_tytul_i_pore(biuro):  # noqa: F811
    zgoda()
    umow_w(SAM)
    (c,) = zgoda_a_czekajace.czekajace([zgody.lista(JA)[0]])
    p = napisz("From now on ask me before sending emails")
    assert p.en and c.co.en != str(c.co) and c.co.en in p.nota_zgod and c.kiedy.en in p.nota_zgod
    assert str(c.co) not in p.nota_zgod


def test_nic_nie_czeka_odpowiedz_jak_dotad(biuro):  # noqa: F811
    zgoda()
    nr = umow_w(SAM)
    rutyny.wstrzymaj(nr)  # wstrzymana sama nie wyjdzie
    p = napisz(COFNIJ)
    assert "cofnęła zgodę stałą" in p.nota_zgod and bez_kart(p.nota_zgod)


def test_wyslana_juz_nie_czeka(biuro, wyslane):  # noqa: F811
    zgoda()
    umow_w(SAM)
    biuro.o(JUTRO_8)
    assert len(wyslane) == 1 and bez_kart(napisz(COFNIJ).nota_zgod)


def test_wysylka_ktorej_zgoda_nie_dotyczy_nie_jest_wymieniana(biuro):  # noqa: F811
    zgoda(do="mail:kto.inny@test.local")
    umow_w(SAM)
    p = napisz(COFNIJ)
    assert "cofnęła zgodę stałą" in p.nota_zgod and CZEKA not in p.nota_zgod


def test_cudza_wysylka_nie_wychodzi_na_jaw(biuro):  # noqa: F811
    zgoda()
    zgoda(OLA)
    umow_w(SAM)
    p = napisz(COFNIJ, kto=OLA)
    assert zgody.lista(OLA) == [] and "cofnęła zgodę stałą" in p.nota_zgod
    assert CZEKA not in p.nota_zgod and "ali@test.local" not in p.nota_zgod.split("co cofnięto.")[1]


def test_bez_zgod_ale_z_czekajaca_tez_slyszy(biuro):  # noqa: F811
    """Zatwierdzona kartą, bez zgody stałej: „od teraz pytaj” nie może brzmieć tak, jakby nic już samo nie wyszło."""
    umow_w(SAM)
    assert CZEKA in napisz("Od teraz pytaj mnie przed wysłaniem maila").nota_zgod
    assert CZEKA not in napisz("Od teraz pytaj mnie przed wpisem na kanale").nota_zgod


# --- wspólny kanał --------------------------------------------------------------------------------------------------


def test_na_kanale_o_prywatnej_tylko_ze_cos_czeka(biuro):  # noqa: F811
    zgoda()
    nr = umow_w(SAM)
    dopisek = napisz(COFNIJ, miejsce=KANAL).nota_zgod.split("co cofnięto.")[1]
    assert "tylko, że coś takiego czeka" in dopisek and "w prywatnej rozmowie" in dopisek
    for tajne in ("ali@test.local", MAIL["temat"], "8:00", f"nr {nr}"):
        assert tajne not in dopisek


def test_na_kanale_zaplanowane_na_tym_kanale_z_nazwy_a_z_innego_nie(biuro):  # noqa: F811
    zgoda()
    tu = umow_w(KANAL)
    umow_w(Miejsce("slack", "T1", "C5", "2.2"), temat="Zarząd")
    dopisek = napisz(COFNIJ, miejsce=KANAL).nota_zgod.split("co cofnięto.")[1]
    assert f"nr {tu}: " in dopisek and MAIL["temat"] in dopisek
    assert "Zarząd" not in dopisek and "Oprócz tego czeka jeszcze coś" in dopisek


# --- opisane i przycisk ---------------------------------------------------------------------------------------------


def test_opisane_w_innym_jezyku(biuro):  # noqa: F811
    z = zgoda()
    nr = umow_w(SAM)
    slowa = "Frag mich ab jetzt immer vorher"
    wynik, blad = narzedzia.wywolaj(napisz(slowa), "zgoda_cofnij", {"cytat": slowa, "numery": [z.id]})
    assert not blad and wynik.startswith("Cofnięte: ") and f"nr {nr}: " in wynik and "8:00" in wynik
    rutyny.usun(nr)
    zgoda()
    wynik, blad = narzedzia.wywolaj(napisz(slowa), "zgoda_cofnij", {"cytat": slowa})
    assert not blad and wynik.endswith("co cofnięto.")


@pytest.mark.parametrize(("jezyk", "poczatek"), [("", "Wysłać maila"), ("en", "")])
def test_przycisk_cofnij_oddaje_co_czeka(biuro, okno, jezyk, poczatek):  # noqa: F811
    z = zgoda()
    nr = umow_w(SAM)
    j = okno.post(f"/ai/zgody/{z.id}/cofnij", headers={"Accept-Language": jezyk}).json()
    (c,) = j["czekaja"]
    assert j["cofnieto"] and c["id"] == nr and c["kiedy"].startswith("2026-12-17T07:00")
    assert "ali@test.local" in c["co"] and c["co"].startswith(poczatek)
    assert ("Wysłać" in c["co"]) is (jezyk != "en")
    assert rutyny.jedna(nr)["aktywna"]


def test_przycisk_nic_nie_czeka_albo_czeka_cudze(biuro, okno, monkeypatch):  # noqa: F811
    assert okno.post(f"/ai/zgody/{zgoda().id}/cofnij").json()["czekaja"] == []
    z = zgoda()
    umow_w(SAM)
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto == WLASCICIEL)  # JA to teraz ktoś z zespołu
    j = okno.post(f"/ai/zgody/{z.id}/cofnij").json()
    assert j["cofnieto"] and j["czekaja"] == []


def test_wylaczona_swoboda_tez_mowi_co_czeka(biuro, okno):  # noqa: F811
    nic = {"mail": False, "wiadomosci": False, "wpisy": False}
    assert okno.put("/ai/zgody/swoboda", json={**nic, "mail": True}).json()["czekaja"] == []
    nr = umow_w(SAM)
    assert okno.put("/ai/zgody/swoboda", json={**nic, "mail": True, "wpisy": True}).json()["czekaja"] == []
    assert okno.put("/ai/zgody/swoboda", json={**nic, "mail": True}).json()["czekaja"] == []  # wpisów to nie dotyczy
    assert [c["id"] for c in okno.put("/ai/zgody/swoboda", json=nic).json()["czekaja"]] == [nr]


# --- inne rodzaje ---------------------------------------------------------------------------------------------------


def test_wpis_w_slacku_z_poczatkiem_tresci(biuro):  # noqa: F811
    z = zgoda(rodzaj=zgody.SLACK_WPIS, do="slack:T1:C0RAPORTY")
    dane = {
        "rodzaj": wysylka_pozniej.RODZAJ,
        "narzedzie": "slack_napisz",
        "argumenty": {"kanal": "<#C0RAPORTY|raporty>", "tekst": "Raport gotowy. " * 20},
        "tytul": "Napisać na kanale #raporty w Slacku",
        "podglad": "Raport",
        "kto": JA,
        "osoba": JA,
        "zespol": "slack:T1",
        "kanal": "slack",
    }
    rutyny.zaloz(
        wlasciciel=JA.split(":")[-1],
        gdzie=rutyny.Gdzie("slack", "T1", "D1", True),
        tresc="Raport",
        pora=wysylka_pozniej.Pora(wysylka_pozniej.JEDNORAZOWO, 8, 0, data="2026-12-17"),
        nazwa="Raport",
        strefa="Europe/Warsaw",
        warunek=dane,
        teraz=biuro.zegar.teraz,
    )
    (c,) = zgoda_a_czekajace.czekajace([z])
    assert c.co.startswith("Napisać na kanale #raporty w Slacku („Raport gotowy.") and c.co.endswith("…”)")
    assert zgoda_a_czekajace.czekajace([zgoda()]) == []


def test_mail_tylko_do_siebie_nie_potrzebowal_zgody(biuro):  # noqa: F811
    zgoda()
    umow_w(SAM)
    zgody.dodaj_wlasny_adres(JA, "mail:ali@test.local", "test")
    assert CZEKA not in napisz(COFNIJ).nota_zgod


def test_blad_sprawdzania_nie_psuje_cofniecia(biuro, monkeypatch):  # noqa: F811
    zgoda()
    umow_w(SAM)
    monkeypatch.setattr(wysylka_pozniej, "z_rutyny", lambda _r: 1 / 0)
    p = napisz(COFNIJ)
    assert zgody.lista(JA) == [] and bez_kart(p.nota_zgod)


@pytest.mark.parametrize(("adres", "czeka"), [("ali@test.local", True), ("bob@test.local", False)])
def test_decyzja_zapisana_przez_model_tez_mowi_co_wyjdzie(biuro, adres, czeka):  # noqa: F811
    nr = umow_w(SAM)
    p = napisz(f"Zapisz sobie: maile do {adres} zawsze najpierw mi pokaż")
    co = {"decyzja": "pytaj", "skutek": "wysylka", "gdzie": [{"rodzaj": "mail", "nazwa": adres}]}
    co |= {"jak_dlugo": "na_stale", "cytat": f"maile do {adres} zawsze najpierw mi pokaż"}
    wynik, blad = narzedzia.wywolaj(p, "zgoda_zapisz", {"decyzje": [co]})
    assert not blad and (f"nr {nr}: " in wynik) == czeka, wynik
