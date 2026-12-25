"""Slack w aplikacji na komputer: tokeny wklejone w oknie, sprawdzone w Slacku, zapisane 0600, bot startuje sam."""

import pytest

from tests.system import tylko_wlasciciel

from .atrapa_slacka import AtrapaSlacka


def test_slack_z_aplikacji_sprawdza_zapisuje_i_uruchamia(tmp_path, monkeypatch):
    from openkamil.config import Ustawienia
    from openkamil.kanaly.slack_lokalny import SlackNaKomputerze
    from openkamil.podlaczenie import BladPolaczenia

    atrapa = AtrapaSlacka()
    try:
        s = SlackNaKomputerze(Ustawienia(katalog_danych=tmp_path, slack_bot_token=None, slack_app_token=None))
        uruchomione = []
        monkeypatch.setattr(s, "_uruchom", lambda tb, ta: (uruchomione.append((tb, ta)), setattr(s, "_handler", 1)))
        assert s.stan()["polaczony"] is False and s.start() is False
        with pytest.raises(BladPolaczenia):
            s.polacz("xapp-pomylka", "xapp-dobry", atrapa.adres)
        assert not (tmp_path / "slack.json").exists()

        st = s.polacz(" xoxb-dobry ", "xapp-dobry", atrapa.adres)
        assert st["polaczony"] is True and st["link_rozmowy"].startswith("https://slack.com/app_redirect?app=")
        assert "xoxb" not in str(st)  # tokeny nie wracają w odpowiedzi
        assert uruchomione == [("xoxb-dobry", "xapp-dobry")]
        tylko_wlasciciel(tmp_path / "slack.json")

        # Po restarcie aplikacji Slack wstaje sam z zapisanych tokenów.
        s2 = SlackNaKomputerze(Ustawienia(katalog_danych=tmp_path, slack_bot_token=None, slack_app_token=None))
        monkeypatch.setattr(s2, "_uruchom", lambda tb, ta: uruchomione.append((tb, ta)))
        assert s2.start() is True and uruchomione[-1] == ("xoxb-dobry", "xapp-dobry")

        # Odłączenie zapomina tokeny: po kolejnym restarcie Slack już nie wstaje.
        s2.odlacz()
        assert not (tmp_path / "slack.json").exists()
        s3 = SlackNaKomputerze(Ustawienia(katalog_danych=tmp_path, slack_bot_token=None, slack_app_token=None))
        assert s3.start() is False
    finally:
        atrapa.shutdown()
        atrapa.server_close()
