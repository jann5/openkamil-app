"""Zespół na komputerze: bramka „jedno konto AI, jedna osoba”, „To ja” i link zaproszenia."""

from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import zespol as zespol_mod
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Zlecenie
from openkamil.zespol import PRZYCISK, Zespol
from tests.system import tylko_wlasciciel

STRONA = "https://kamil.example.test/start/"
H = {"X-OpenKamil": "1"}


def zl(osoba: str, zespol: str = "T1", kanal: str = "slack") -> Zlecenie:
    return Zlecenie(Miejsce(kanal, zespol, "C1", "1.0"), osoba, "zrób zestawienie", [], prywatna=False)


class Licznik:
    def __init__(self):
        self.zlecenia: list[Zlecenie] = []

    def __call__(self, z: Zlecenie) -> str:
        self.zlecenia.append(z)
        return "zrobione"


@pytest.fixture
def z(tmp_path):
    slack = {"T1": "UWLASC"}
    return Zespol(tmp_path, STRONA, lambda team: slack.get(team), lambda: "Firma Sp. z o.o.")


def test_wlasciciel_ze_slacka_pracuje_na_swoim_koncie(z):
    w = Licznik()
    assert z.bramka(w)(zl("UWLASC")) == "zrobione"
    assert [x.zlecajacy for x in w.zlecenia] == ["UWLASC"]


def test_inna_osoba_nie_idzie_na_konto_wlasciciela_tylko_dostaje_przycisk(z):
    w = Licznik()
    odp = z.bramka(w)(zl("UKOLEGA"))
    assert w.zlecenia == []  # konto AI właściciela nie zostało użyte
    assert isinstance(odp, Odpowiedz) and "<@UWLASC>" in odp.tekst
    # Bez kodów i bez adresów do przepisywania: adres jest tylko w przycisku, tekst mówi, co kliknąć.
    assert "https://" not in odp.tekst and "kod" not in odp.tekst.replace("Bez kodów", "")
    assert f"„{PRZYCISK}”" in odp.tekst and "„Zezwól”" in odp.tekst
    assert odp.przycisk is not None and odp.przycisk.etykieta == "Połącz swoje AI"
    link = odp.przycisk.adres
    q = parse_qs(urlsplit(link).query)
    assert link.startswith(STRONA) and q["dolacz"] == ["T1"] and q["zespol"] == ["Firma Sp. z o.o."]
    osoby = {o["id"]: o["rola"] for o in z.osoby()}
    assert osoby == {"UKOLEGA": "bez_konta"}


def test_jedyna_osoba_pracuje_od_razu_bez_to_ja(tmp_path):
    z = Zespol(tmp_path, STRONA)  # starsza instalacja: Slack nie wie, kto podłączył
    w = Licznik()
    assert z.bramka(w)(zl("UJA")) == "zrobione"
    # Kolejna osoba nie przejmuje konta AI: właścicielem zostaje pierwsza i jedyna.
    assert "<@UJA>" in z.bramka(w)(zl("UKOLEGA")).tekst
    assert [x.zlecajacy for x in w.zlecenia] == ["UJA"]
    assert [(o["id"], o["rola"]) for o in z.osoby()][0] == ("UJA", "wlasciciel")


def test_jedyny_czlowiek_w_workspace_ze_slacka(tmp_path):
    ludzie = {"T1": ["UJA"], "T2": ["UJA", "UKOLEGA"]}
    z = Zespol(tmp_path, STRONA, ludzie_w_zespole=lambda team: ludzie[team])
    w = Licznik()
    assert z.bramka(w)(zl("UJA")) == "zrobione"
    # W T2 są dwie osoby: pierwszy piszący nie zostaje właścicielem sam z siebie.
    odp = z.bramka(w)(zl("UJA", zespol="T2"))
    assert isinstance(odp, Odpowiedz) and [x.zespol for x in (y.miejsce for y in w.zlecenia)] == ["T1"]


def test_kilka_osob_pytanie_z_imieniem_az_do_to_ja(tmp_path):
    z = Zespol(tmp_path, STRONA, ludzie_w_zespole=lambda team: ["UJA", "UKOLEGA"])
    w = Licznik()
    z.zapamietaj_nazwe("slack", "T1", "UJA", "Ania")
    odp = z.bramka(w)(zl("UJA"))
    assert w.zlecenia == [] and "„To ja” przy „Ania”" in odp.tekst and odp.przycisk.adres.startswith(STRONA)
    z.bramka(w)(zl("UKOLEGA"))
    z.ustaw_wlasciciela("slack", "T1", "UJA")
    assert z.bramka(w)(zl("UJA")) == "zrobione"
    assert "<@UJA>" in z.bramka(w)(zl("UKOLEGA")).tekst
    assert [x.zlecajacy for x in w.zlecenia] == ["UJA"]
    assert [(o["id"], o["nazwa"], o["rola"]) for o in z.osoby()][0] == ("UJA", "Ania", "wlasciciel")


def test_imie_z_wiadomosci_bez_uprawnienia_slacka(tmp_path):
    z = Zespol(tmp_path, STRONA, lambda team: "UWLASC")
    z.zapamietaj_nazwe("slack", "T1", "UKOLEGA", "Ola")  # przed pierwszym zleceniem
    z.bramka(Licznik())(zl("UKOLEGA"))
    z.zapamietaj_nazwe("slack", "T1", "UKOLEGA", "Ola K.")
    assert [(o["id"], o["nazwa"]) for o in z.osoby()] == [("UKOLEGA", "Ola K.")]


def test_to_ja_tylko_dla_osoby_ktora_pisala_i_gdy_slack_nie_zna_wlasciciela(z, tmp_path):
    with pytest.raises(ValueError):
        z.ustaw_wlasciciela("slack", "T1", "UKOLEGA")  # Slack zna właściciela T1
    bez = Zespol(tmp_path / "b", STRONA)
    with pytest.raises(ValueError):
        bez.ustaw_wlasciciela("slack", "T9", "UOBCY")  # nigdy nie pisał


def test_wlasciciel_z_innego_workspaceu_nie_przechodzi(z):
    w = Licznik()
    z.zapamietaj("slack", "T2", "UKTOS")  # w T2 pisze już ktoś inny, więc nie ma „jedynej osoby”
    z.bramka(w)(zl("UWLASC", zespol="T2"))  # ten sam identyfikator, inny zespół: Slack go nie potwierdza
    assert w.zlecenia == []


def test_blad_slacka_nie_otwiera_bramki(tmp_path):
    def zepsuty(team):
        raise RuntimeError("brak połączenia")

    z = Zespol(tmp_path, STRONA, zepsuty)
    w = Licznik()
    z.bramka(w)(zl("UKTOS"))
    assert w.zlecenia == []


def test_imiona_ze_slacka_raz_na_osobe(z):
    pytania = []

    def imie(team, osoba):
        pytania.append(osoba)
        return "Ola"

    z._nazwa_osoby = imie
    z.bramka(Licznik())(zl("UKOLEGA"))
    z.uzupelnij_nazwy()
    z.uzupelnij_nazwy()
    assert pytania == ["UKOLEGA"] and z.osoby()[0]["nazwa"] == "Ola"


def test_plik_tylko_dla_wlasciciela(z):
    z.zapamietaj("slack", "T1", "UKOLEGA")
    tylko_wlasciciel(z.plik)


def test_wykonawca_z_bramka(monkeypatch, z):
    from openkamil import wykonawca as w

    wywolania = []

    def atrapa(tekst, historia="", zlecajacy=None, usluga=None, katalog_pracy=None, **kw):
        wywolania.append(zlecajacy)
        return w.Wynik("ok")

    monkeypatch.setattr(w, "wykonaj_tekst", atrapa)
    wyk = w.wykonawca(bramka=z)
    assert wyk(zl("UWLASC")) == "ok"
    assert wyk(zl("UKOLEGA")).przycisk.etykieta == PRZYCISK
    assert wywolania == ["UWLASC"]


@pytest.mark.parametrize("tryb", ["serwer_zespolu", "kamil_hosted"])
def test_serwer_zespolu_nie_daje_konta_ai_wlasciciela_innym(monkeypatch, z, tryb):
    """Tryb serwera (tokeny Slacka w .env) i kontener osoby: kolega nie pracuje na cudzym koncie AI. Dostaje jasną
    odpowiedź, że ma połączyć własne konto, z przyciskiem; zlecenie właściciela idzie jak dotąd."""
    from openkamil import config
    from openkamil import wykonawca as w
    from openkamil.kanaly import slack_lokalny

    if tryb == "serwer_zespolu":
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
        monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    else:
        monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    config.ustawienia.cache_clear()
    monkeypatch.setattr(zespol_mod, "_zespol", z)
    monkeypatch.setattr(slack_lokalny, "_menedzer", None)
    wywolania = []
    monkeypatch.setattr(
        w,
        "wykonaj_tekst",
        lambda tekst, historia="", zlecajacy=None, **kw: (wywolania.append(zlecajacy), w.Wynik("ok"))[1],
    )
    wyk = slack_lokalny.menedzer().wykonawca
    odp = wyk(zl("UKOLEGA"))
    assert isinstance(odp, Odpowiedz) and odp.przycisk.etykieta == PRZYCISK
    assert "połącz swoje konto AI" in odp.tekst and "<@UWLASC>" in odp.tekst
    assert wyk(zl("UWLASC")) == "ok"
    assert wywolania == ["UWLASC"]


# --- API ------------------------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch, tmp_path):
    from openkamil.ai import api as api_mod

    z = Zespol(tmp_path, STRONA)
    monkeypatch.setattr(zespol_mod, "_zespol", z)
    monkeypatch.setattr(api_mod, "_stan_slacka", lambda: {"sposob": "tokeny", "nazwa_zespolu": "Firma"})
    app = FastAPI()
    app.include_router(api_mod.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)), z


def test_api_lista_i_zaproszenie(api):
    c, z = api
    z.zapamietaj("slack", "T1", "UKOLEGA")
    r = c.get("/ai/zespol")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["wlasciciel_znany"] is False and d["nazwa_zespolu"] == "Firma" and d["slack"] is True
    assert d["adres_zaproszenia"].startswith(STRONA) and "zespol=Firma" in d["adres_zaproszenia"]
    assert [(o["id"], o["rola"]) for o in d["osoby"]] == [("UKOLEGA", "bez_konta")]


def test_bez_slacka_okno_wie_ze_najpierw_trzeba_go_polaczyc(api, monkeypatch):
    from openkamil.ai import api as api_mod

    monkeypatch.setattr(api_mod, "_stan_slacka", lambda: {"sposob": None})
    d = api[0].get("/ai/zespol").json()
    assert d["slack"] is False and d["osoby"] == []


def test_api_to_ja(api):
    c, z = api
    z.zapamietaj("slack", "T1", "UJA")
    r = c.post("/ai/zespol/wlasciciel", json={"zespol": "T1", "osoba": "UJA"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["wlasciciel_znany"] is True
    assert c.post("/ai/zespol/wlasciciel", json={"zespol": "T1", "osoba": "UOBCY"}, headers=H).status_code == 409


def test_api_to_ja_nie_ze_strony_w_internecie(api):
    c, z = api
    z.bramka(Licznik())(zl("UJA"))
    r = c.post(
        "/ai/zespol/wlasciciel",
        json={"zespol": "T1", "osoba": "UJA"},
        headers={**H, "Origin": "https://kamil.example.test"},
    )
    assert r.status_code == 403


def test_teams_wlasciciel_z_polaczenia_kodem(tmp_path):
    """Kto wysłał „Połącz KOD”, ten jest właścicielem w swojej organizacji, także gdy piszą już inni."""

    z = Zespol(tmp_path, STRONA, wlasciciel_z_teams=lambda t: "29:ania" if t == "tenant-1" else None)
    zrobione = []
    bramka = z.bramka(lambda zl: zrobione.append(zl.zlecajacy) or "ok")

    def zl(osoba, tenant="tenant-1"):
        return Zlecenie(Miejsce("teams", tenant, "19:kanal@thread.tacv2", "1"), osoba, "policz", [], False)

    assert bramka(zl("29:marek")).tekst.startswith("Tutaj pracuję na koncie AI")
    assert bramka(zl("29:ania")) == "ok" and zrobione == ["29:ania"]
    assert z.wlasciciel("teams", "tenant-1") == "29:ania"
    assert z.wlasciciel("teams", "inna") is None and z.wlasciciel("slack", "tenant-1") is None
    with pytest.raises(ValueError, match="Teams już wie"):
        z.ustaw_wlasciciela("teams", "tenant-1", "29:marek")


def test_teams_kilka_osob_bez_wlasciciela_mowi_o_teams(tmp_path):

    z = Zespol(tmp_path, STRONA)
    bramka = z.bramka(lambda zl: "ok")
    m = Miejsce("teams", "tenant-1", "19:kanal@thread.tacv2", "1")
    z.zapamietaj("teams", "tenant-1", "29:ania")  # dwie osoby, zanim ktokolwiek został właścicielem
    z.zapamietaj("teams", "tenant-1", "29:marek")
    odp = bramka(Zlecenie(m, "29:marek", "b", [], False))
    assert "w tych Teams" in odp.tekst and "z Teams" in odp.tekst and "Slack" not in odp.tekst
