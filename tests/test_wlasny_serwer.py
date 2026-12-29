"""Kamil na maszynie samego człowieka: panel i parowanie jak na serwerze, a bez ograniczeń naszego hostingu."""

import json

import pytest

from openkamil import komputer, polacz_w_terminalu, telefon_api, zdania_serwera
from openkamil.ai.logowanie import NA_SERWERZE, NA_WLASNYM, LogowanieAi
from openkamil.config import ustawienia
from openkamil.providers import AccountStore
from openkamil.serwer_wspolny.wewnatrz import Blad


@pytest.fixture
def wlasny(monkeypatch):
    for k, v in {"WLASNY_SERWER": "true", "KONTENER_DEDYKOWANY": "true"}.items():
        monkeypatch.setenv(f"OPENKAMIL_{k}", v)
    ustawienia.cache_clear()
    yield
    ustawienia.cache_clear()


def usluga(tmp_path):
    u = ustawienia()
    return LogowanieAi(AccountStore(tmp_path), {}, tryb=u.tryb_dostawcow, kontener_dedykowany=u.kontener_dedykowany)


def test_wlasny_serwer_to_serwer_osoby_ale_nie_nasz_hosting(wlasny):
    u = ustawienia()
    assert u.serwer_osoby and not u.nasz_hosting
    assert komputer.siec_lokalna(), "sieć domowa jest jej: programy Kamila wejdą tam za zgodą"


def test_nasz_hosting_zostaje_bez_zmian(monkeypatch):
    monkeypatch.setattr(ustawienia(), "tryb_dostawcow", "kamil_hosted")
    monkeypatch.setattr(ustawienia(), "kontener_dedykowany", True)
    assert ustawienia().serwer_osoby and ustawienia().nasz_hosting


def test_zwykly_komputer_i_bramka_nie_sa_serwerem_osoby(monkeypatch):
    assert not ustawienia().serwer_osoby
    monkeypatch.setattr(ustawienia(), "wlasny_serwer", True)
    monkeypatch.setattr(ustawienia(), "brama_sekret", "x")
    assert not ustawienia().serwer_osoby


def test_pelny_kamil_a_logowanie_z_przegladarki_gdzie_indziej(wlasny, tmp_path):
    u = usluga(tmp_path)
    assert u.lokalnie, "narzędzia, pamięć i internet działają jak na komputerze"
    assert not u.na_komputerze
    assert u._tryb_logowania("claude", None, None) == ("zdalna", None)
    assert u._tryb_logowania("claude", "lokalna", None)[0] == "zdalna", "w kontenerze nie ma przeglądarki człowieka"
    assert u._kod("claude") == (True, False)
    assert u.komputer() == [] and u.lokalne() == []


WSZYSCY = ("claude", "chatgpt", "copilot", "grok")


def test_na_wlasnym_serwerze_takze_chatgpt(wlasny, tmp_path):
    assert usluga(tmp_path)._widoczni(WSZYSCY) == ("claude", "chatgpt")
    assert usluga(tmp_path)._tryb_logowania("chatgpt", None, None) == ("zdalna", "adres")


def test_na_naszym_hostingu_lista_kont_ai_bez_zmian(monkeypatch, tmp_path):
    assert NA_SERWERZE == ("claude",), "zmiana listy to osobna decyzja, a nie skutek uboczny własnego serwera"
    assert "copilot" not in NA_WLASNYM and "grok" not in NA_WLASNYM
    monkeypatch.setattr(ustawienia(), "tryb_dostawcow", "kamil_hosted")
    monkeypatch.setattr(ustawienia(), "kontener_dedykowany", True)
    assert usluga(tmp_path)._widoczni(WSZYSCY) == ("claude",)


def test_zdania_nie_odsylaja_do_ekranu_ktorego_tu_nie_ma(wlasny):
    for zdanie in zdania_serwera.ZDANIA_SERWERA:
        pl, en = zdania_serwera.serwerowe(zdanie), zdania_serwera.serwerowe_en(zdanie, zdanie)
        assert "„Twój serwer”" not in pl and "“Your server”" not in en, pl
    assert "sudo openkamil restart" in zdania_serwera.tu("Uruchom aplikację OpenKamil na swoim komputerze.")


def test_panel_wlasciciela_ma_swoja_zamknieta_liste(wlasny):
    assert telefon_api.dozwolone("GET", "/konta", True)


# --- openkamil polacz ---------------------------------------------------------------------------------------------------
ADRES = "https://openkamil.com/start/#para=pokoj.urzadzenie.klucz"


@pytest.fixture
def kamil(monkeypatch):
    """Odpowiedzi działającego Kamila i to, o co go pytano."""
    pytania, polaczony = [], [False, True]

    def zapytaj(metoda, sciezka, cialo=None):
        pytania.append((metoda, sciezka, cialo))
        return {"adres": ADRES} if metoda == "POST" else {"polaczony": polaczony.pop(0) if polaczony else True}

    monkeypatch.setattr(polacz_w_terminalu, "_zapytaj", zapytaj)
    monkeypatch.setattr(polacz_w_terminalu.time, "sleep", lambda s: None)
    return pytania


def test_polacz_pokazuje_kod_i_link_dopiero_po_polaczeniu(wlasny, kamil, capsys):
    assert polacz_w_terminalu.polacz() == 0
    o = capsys.readouterr()
    assert ADRES in o.out and "10 minut" in o.out and "█" in o.out
    assert kamil[0][2]["wlasciciel"] is True and len(kamil) == 3


def test_polacz_dla_instalatora_i_po_angielsku(wlasny, kamil, capsys, monkeypatch):
    assert polacz_w_terminalu.polacz(maszynowo=True) == 0
    assert json.loads(capsys.readouterr().out)["adres"] == ADRES
    monkeypatch.setenv("OPENKAMIL_JEZYK_TERMINALA", "en")
    assert polacz_w_terminalu.polacz() == 0
    assert "Scan the code" in capsys.readouterr().out


def test_polacz_bez_przekaznika_nie_udaje_sukcesu(wlasny, monkeypatch, capsys):
    monkeypatch.setattr(polacz_w_terminalu, "_zapytaj", lambda m, *a: {"adres": ADRES, "polaczony": False})
    assert polacz_w_terminalu.polacz(maszynowo=True, czekaj_s=-1) == 1
    o = capsys.readouterr()
    assert o.err.strip() == "bez_polaczenia" and not o.out


def test_polacz_gdy_kamil_nie_odpowiada_albo_to_zwykly_komputer(wlasny, monkeypatch, capsys):
    def nie(*a):
        raise Blad("nie_odpowiada")

    monkeypatch.setattr(polacz_w_terminalu, "_zapytaj", nie)
    assert polacz_w_terminalu.polacz() == 1
    monkeypatch.setattr(ustawienia(), "wlasny_serwer", False)
    assert polacz_w_terminalu.polacz(maszynowo=True) == 1
    assert capsys.readouterr().err.splitlines()[-1] == "nie_serwer"
