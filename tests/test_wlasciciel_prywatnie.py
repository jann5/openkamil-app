"""Prywatna wiadomość do właściciela dochodzi na serwerze zespołu: tokeny z .env i Slack bez uprawnienia im:write."""

import pytest

from openkamil import konto_czeka, zespol_prosby
from openkamil.config import Ustawienia, ustawienia
from openkamil.kanaly import slack_lokalny
from openkamil.kanaly.slack import rozmowa_prywatna
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.zespol import PRZYCISK, Zespol

from .atrapa_slacka import ANIA, ZESPOL, AtrapaSlacka

CMD = "docker compose exec kamil openkamil podlacz ai"


@pytest.fixture
def atrapa():
    a = AtrapaSlacka()
    yield a
    a.shutdown()
    a.server_close()


@pytest.fixture
def klient(atrapa):
    from slack_sdk import WebClient

    return WebClient(token="xoxb-dobry", base_url=atrapa.adres)  # noqa: S106  (atrapa)


@pytest.fixture
def serwer(tmp_path, monkeypatch, klient):
    """Bot z tokenami z .env: nikt nie wpisał, z którego jest workspace."""
    s = slack_lokalny.SlackNaKomputerze(Ustawienia(katalog_danych=tmp_path, slack_bot_token="xoxb-dobry"))  # noqa: S106
    monkeypatch.setattr(s, "klient", lambda: klient)
    monkeypatch.setattr(slack_lokalny, "menedzer", lambda: s)
    return s


def test_rozmowa_prywatna_z_uprawnieniem_i_bez(atrapa, klient):
    assert rozmowa_prywatna(klient, ANIA) == "D" + ANIA
    atrapa.bledy["conversations.open"] = "missing_scope"
    assert rozmowa_prywatna(klient, ANIA) == ANIA


def test_inny_blad_slacka_nie_jest_ukrywany(atrapa, klient):
    from slack_sdk.errors import SlackApiError

    atrapa.bledy["conversations.open"] = "user_not_found"
    with pytest.raises(SlackApiError):
        rozmowa_prywatna(klient, ANIA)


def test_tokeny_z_env_znaja_swoj_workspace(serwer):
    assert serwer.zespol() == ZESPOL and serwer.stan()["nazwa_zespolu"] == "Lipa Studio"


def test_wlasciciel_dostaje_wiadomosc_o_koncie(atrapa, serwer):
    atrapa.bledy["conversations.open"] = "missing_scope"
    assert konto_czeka.napisz_wlascicielowi("slack", ZESPOL, ANIA, f"Wpisz: `{CMD}`") is True
    (w,) = atrapa.wyslane()
    assert w["channel"] == ANIA and CMD in w["text"]
    assert konto_czeka.napisz_wlascicielowi("slack", "T_INNY", ANIA, "x") is False


def test_wlasciciel_dostaje_karte_prosby(atrapa, serwer):
    from openkamil import szkice
    from openkamil.__main__ import migruj

    migruj()
    atrapa.bledy["conversations.open"] = "missing_scope"
    z = Zespol(serwer.u.katalog_danych, "https://x.test")
    z.zapamietaj_nazwe("slack", ZESPOL, "UBARTEK", "Bartek")
    zl = Zlecenie(Miejsce("slack", ZESPOL, "C1", "1.0"), "UBARTEK", "zrób raport", [], prywatna=False)
    assert zespol_prosby.przekaz(zl, ANIA) is not None
    assert szkice.czekajace(f"slack:{ZESPOL}:{ANIA}")
    assert [w["channel"] for w in atrapa.wyslane()] == [ANIA]


def test_serwer_bez_wlasciciela_podaje_polecenie_zamiast_zaproszenia(tmp_path, monkeypatch):
    def odpowiedz(katalog):
        z = Zespol(katalog, "https://x.test")
        for o in ("UANIA", "UBARTEK"):
            z.zapamietaj("slack", "T1", o)
        zl = Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UBARTEK", "raport", [], prywatna=False)
        return z.bramka(lambda _zl: "praca na cudzym koncie")(zl)

    assert odpowiedz(tmp_path / "a").przycisk.etykieta == PRZYCISK
    monkeypatch.setattr(ustawienia(), "polecenie_ai", CMD)
    o = odpowiedz(tmp_path / "b")
    assert o.przycisk is None and CMD in o.tekst and "właściciela z listy" in o.tekst
