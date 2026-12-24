"""Kreator `openkamil podlacz slack`: link z manifestem, sprawdzenie tokenów, zapis .env."""

import json
import stat
import urllib.parse

import pytest
import yaml

from openkamil.podlaczenie import MANIFEST, NOWA_APLIKACJA, link_nowej_aplikacji, podlacz_slack, zapisz_env

from .atrapa_slacka import AtrapaSlacka

BOT, APP = "xoxb-dobry", "xapp-dobry"


@pytest.fixture
def atrapa():
    a = AtrapaSlacka()
    yield a
    a.shutdown()
    a.server_close()


def uruchom(tmp_path, atrapa, sekrety):
    wyjscie, otwarte = [], []
    odpowiedzi = iter(sekrety)
    wynik = podlacz_slack(
        sciezka_env=tmp_path / ".env",
        pisz=wyjscie.append,
        pytaj_o_sekret=lambda _pytanie: next(odpowiedzi),
        otworz=otwarte.append,
        adres_api=atrapa.adres,
    )
    return wynik, "\n".join(wyjscie), otwarte


def test_link_otwiera_slacka_z_pelnym_manifestem_kamila():
    link = link_nowej_aplikacji()
    assert link.startswith(NOWA_APLIKACJA)
    manifest = json.loads(urllib.parse.unquote(link.removeprefix(NOWA_APLIKACJA)))
    assert manifest == yaml.safe_load(MANIFEST.read_text())
    assert manifest["settings"]["socket_mode_enabled"] is True  # u siebie bez publicznego adresu
    assert "chat:write" in manifest["oauth_config"]["scopes"]["bot"]
    assert {"channels:read", "groups:read"} <= set(manifest["oauth_config"]["scopes"]["bot"])  # kanały przed szkicem
    assert len(link) < 4000  # przeglądarki i Slack przyjmują taki link bez problemu


def test_kreator_podpina_slacka_w_trzech_krokach(tmp_path, atrapa):
    (tmp_path / ".env").write_text("OPENKAMIL_BAZA_HASLO=abc\nSLACK_BOT_TOKEN=stary\n")
    wynik, tekst, otwarte = uruchom(tmp_path, atrapa, [BOT, APP])
    assert wynik is not None and wynik.nazwa_zespolu == "Lipa Studio"
    assert otwarte == [link_nowej_aplikacji()]
    assert "Krok 1 z 3" in tekst and "Krok 3 z 3" in tekst
    assert "https://slack.com/app_redirect?app=AKAMIL&team=T1" in tekst
    env = (tmp_path / ".env").read_text().splitlines()
    assert env == ["OPENKAMIL_BAZA_HASLO=abc", f"SLACK_BOT_TOKEN={BOT}", f"SLACK_APP_TOKEN={APP}"]
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
    assert BOT not in tekst and APP not in tekst  # tokeny nie trafiają na ekran


def test_zly_token_tlumaczy_co_zrobic_i_pozwala_poprawic(tmp_path, atrapa):
    atrapa.zle_tokeny = True
    wynik, tekst, _ = uruchom(tmp_path, atrapa, ["xapp-pomylka", APP, "xoxb-zly", APP, BOT, APP])
    assert wynik is not None
    assert "zaczyna się od xoxb-" in tekst  # pomylone tokeny
    assert "Slack nie przyjął tokenu bota (invalid_auth)" in tekst
    assert (tmp_path / ".env").read_text().count("SLACK_BOT_TOKEN=xoxb-dobry") == 1


def test_po_trzech_nieudanych_probach_nic_nie_zapisuje(tmp_path, atrapa):
    wynik, tekst, _ = uruchom(tmp_path, atrapa, ["x", "y"] * 3)
    assert wynik is None
    assert not (tmp_path / ".env").exists()
    assert "Nic nie zostało zapisane" in tekst


def test_zapis_env_tworzy_plik_tylko_dla_wlasciciela(tmp_path):
    zapisz_env(tmp_path / ".env", {"A": "1"})
    zapisz_env(tmp_path / ".env", {"A": "2", "B": "3"})
    assert (tmp_path / ".env").read_text() == "A=2\nB=3\n"
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
