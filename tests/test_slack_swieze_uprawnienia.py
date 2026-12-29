"""Po „Allow” Kamil od razu wie o nowych uprawnieniach (slack_uprawnienia.py), a „nie mam” mówi dopiero po sprawdzeniu.
Token bota zostaje przy tym ten sam, więc żadna z tych prób go nie zmienia."""

import pytest
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from openkamil.kanaly import slack_dostep, slack_nadawca, slack_uprawnienia, slack_wpis, slack_zarzadzaj
from openkamil.pamiec import BladPamieci
from tests.atrapa_kanalow import nie, praca, zrob
from tests.atrapa_slacka import AtrapaSlacka
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_slack_kanaly import POKAZ
from tests.test_slack_kanaly import slack as kanaly  # noqa: F401
from tests.test_zbieranie import biuro  # noqa: F401

KANALY = [{"id": "C1", "name": "zespol", "is_member": True, "is_private": False}]


class Slack(AtrapaSlacka):
    """Slack, który liczy pytania o uprawnienia i odmawia według tych, które ma Kamil."""

    potrzebne = {"conversations.list": "channels:read", "reactions.add": "reactions:write"}

    def __init__(self):
        super().__init__()
        self.pytania = 0
        self.zakresy = "chat:write"
        self.kanaly = KANALY
        self.daj_po_odmowie = ""

    def odpowiedz(self, metoda, args):
        if metoda == "auth.test":
            self.pytania += 1
        z = self.potrzebne.get(metoda)
        if z and z not in self.zakresy.split(","):
            self.wywolania.append((metoda, args))
            if self.daj_po_odmowie:  # zgoda przyszła, gdy Slack już odmawiał
                self.zakresy += "," + self.daj_po_odmowie
            return {"ok": False, "error": "missing_scope", "needed": z, "provided": "chat:write"}
        return super().odpowiedz(metoda, args)


@pytest.fixture
def zegar(monkeypatch):
    czas = [1000.0]
    monkeypatch.setattr(slack_nadawca.time, "monotonic", lambda: czas[0])
    return czas


@pytest.fixture(autouse=True)
def bez_pamieci(monkeypatch):
    monkeypatch.setattr(slack_wpis, "_klienci", {})
    monkeypatch.setattr(slack_wpis, "_ostatni", None)
    slack_nadawca.zapomnij()
    slack_uprawnienia.zapomnij_skutki()
    yield
    slack_nadawca.zapomnij()
    slack_uprawnienia.zapomnij_skutki()


@pytest.fixture
def atrapa():
    s = Slack()
    yield s
    s.shutdown()
    s.server_close()


def klient(atrapa) -> WebClient:
    return WebClient(token="xoxb-test", base_url=atrapa.adres)  # noqa: S106  (atrapa)


# --- zapis mówi „nie ma” ----------------------------------------------------------------------------------------------
def test_brak_sprawdza_w_slacku_ale_nie_przy_kazdym_kroku(atrapa, zegar):
    c = klient(atrapa)
    for _ in range(20):
        assert not slack_dostep.ma(c, "channels:join")
    assert atrapa.pytania == 1
    zegar[0] += slack_nadawca.SWIEZE_S + 1
    atrapa.zakresy += ",channels:join"
    for _ in range(20):
        assert slack_dostep.ma(c, "channels:join")
    assert atrapa.pytania == 2


def test_uprawnienie_z_zapisu_nie_pyta_slacka(atrapa, zegar):
    c = klient(atrapa)
    assert slack_dostep.ma(c, "chat:write")
    zegar[0] += slack_nadawca.WAZNE_S - 1
    assert slack_dostep.ma(c, "chat:write") and atrapa.pytania == 1


def test_chwilowy_blad_nie_zabiera_znanych_uprawnien(atrapa, zegar, monkeypatch):
    c = klient(atrapa)
    assert slack_dostep.ma(c, "chat:write")
    zegar[0] += slack_nadawca.WAZNE_S + 1
    monkeypatch.setattr(c, "auth_test", lambda: (_ for _ in ()).throw(TimeoutError()))
    assert slack_dostep.ma(c, "chat:write") and slack_nadawca._kim(c).osoba


def test_sprawdzenie_w_ustawieniach_odswieza_tez_narzedzia(atrapa, zegar):
    c = klient(atrapa)
    assert not slack_dostep.ma(c, "channels:manage")
    atrapa.zakresy = ",".join(slack_zarzadzaj.PROWADZENIE)
    assert slack_zarzadzaj.brakuje(klient(atrapa)) == []  # okno pyta własnym klientem, token jest ten sam
    assert slack_dostep.ma(c, "channels:manage") and atrapa.pytania == 2


def test_zapisana_odmowa_nazw_kanalow_znika_po_zgodzie(atrapa, zegar):
    c = klient(atrapa)
    for _ in range(5):
        assert slack_wpis._kanaly(c) is None
    assert atrapa.metody().count("conversations.list") == 2 and atrapa.pytania == 1
    zegar[0] += slack_nadawca.SWIEZE_S + 1
    atrapa.zakresy += ",channels:read"
    assert slack_wpis._kanaly(c) == KANALY


def test_odmowa_nadawcy_znika_po_zgodzie(atrapa, zegar):
    c = klient(atrapa)
    slack_nadawca._kim(c)
    slack_nadawca._odmowy[slack_nadawca._klucz(c)] = zegar[0] + slack_nadawca.WAZNE_S
    assert not slack_nadawca.ma_zakres(c)
    zegar[0] += slack_nadawca.SWIEZE_S + 1
    atrapa.zakresy += "," + slack_nadawca.ZAKRES
    assert slack_nadawca.ma_zakres(c)


# --- Slack odmawia ----------------------------------------------------------------------------------------------------
def test_zgoda_w_trakcie_powtarza_odmowione_raz(atrapa):
    c = klient(atrapa)
    slack_uprawnienia.pilnuj(c)
    slack_uprawnienia.pilnuj(c)
    slack_nadawca._kim(c)
    atrapa.daj_po_odmowie = "reactions:write"
    c.reactions_add(channel="C1", timestamp="1.1", name="ok")
    assert atrapa.metody().count("reactions.add") == 2
    assert slack_dostep.ma(c, "reactions:write") and atrapa.pytania == 1  # wiadomo z samej odmowy


def test_prawdziwy_brak_nie_jest_powtarzany(atrapa):
    c = klient(atrapa)
    slack_uprawnienia.pilnuj(c)
    with pytest.raises(SlackApiError):
        c.reactions_add(channel="C1", timestamp="1.1", name="ok")
    assert atrapa.metody() == ["reactions.add"]


def test_odebrane_uprawnienie_tez_od_razu_wiadomo(atrapa):
    c = klient(atrapa)
    slack_uprawnienia.pilnuj(c)
    atrapa.zakresy = "chat:write,reactions:write"
    assert slack_dostep.ma(c, "reactions:write")
    atrapa.zakresy = "chat:write"
    with pytest.raises(SlackApiError):
        c.reactions_add(channel="C1", timestamp="1.1", name="ok")
    assert not slack_dostep.ma(c, "reactions:write")


# --- narzędzia Kamila -------------------------------------------------------------------------------------------------
def test_kamil_nie_mowi_o_braku_ktorego_juz_nie_ma(kanaly, zegar):  # noqa: F811
    kanaly.zakresy = {"pins:read"}
    pokaz = lambda: zrob(praca("co jest na kanale?"), "narzedzia_wywolaj", nazwa=POKAZ, argumenty={})  # noqa: E731
    assert "Bez uprawnienia w tym Slacku" in pokaz()
    kanaly.zakresy = {"pins:read", "pins:write", "channels:manage", "groups:write"}
    zegar[0] += slack_nadawca.SWIEZE_S + 1
    assert "Bez uprawnienia w tym Slacku" not in pokaz()


def test_osoba_po_adresie_zaraz_po_zgodzie(kanaly, zegar):  # noqa: F811
    kanaly.zakresy.remove("users:read.email")
    p = praca("dodaj ewa@firma.pl")
    assert "nie pokazuje" in nie(p, "slack_kanal", dodaj=["ewa@firma.pl"])
    kanaly.zakresy.add("users:read.email")
    zegar[0] += slack_nadawca.SWIEZE_S + 1
    zrob(p, "slack_kanal", dodaj=["ewa@firma.pl"])
    assert "U_EWA" in kanaly.kanaly["C1ZESPOL"]["osoby"]


def test_osoba_po_adresie_gdy_lista_jest_starsza_niz_pierwsze_pytanie_o_uprawnienia(kanaly):  # noqa: F811
    kanaly.zakresy.remove("users:read.email")
    ludzie = slack_wpis._lista_ludzi(kanaly)
    kanaly.zakresy.add("users:read.email")
    assert slack_dostep.po_mailu(kanaly, ludzie, "ewa@firma.pl")["id"] == "U_EWA"
    with pytest.raises(BladPamieci, match="nie ma w tym Slacku osoby"):
        slack_dostep.po_mailu(kanaly, slack_wpis._lista_ludzi(kanaly), "kto@firma.pl")


# --- ponowne połączenie -----------------------------------------------------------------------------------------------
def _pelna_pamiec(c) -> None:
    assert not slack_dostep.ma(c, "channels:join") and slack_wpis._kanaly(c) is None


def _wie_od_razu(atrapa) -> None:
    c = slack_wpis.klient("T1")
    assert slack_dostep.ma(c, "channels:join") and slack_wpis._kanaly(c) == KANALY


def test_przycisk_w_aplikacji(atrapa, tmp_path, monkeypatch):
    from openkamil.config import Ustawienia
    from openkamil.kanaly.slack_centrala import SlackPrzezCentrale

    s = SlackPrzezCentrale(Ustawienia(katalog_danych=tmp_path, slack_bot_token=None, slack_app_token=None))
    s._adres_api = atrapa.adres
    for nic in ("_daj_token_przekaznikowi", "oglos_pule"):
        monkeypatch.setattr(s, nic, lambda: None)
    monkeypatch.setattr(s, "_przywitaj_w_tle", lambda *_: None)
    monkeypatch.setattr(s, "_kamile", lambda *_: None)
    monkeypatch.setattr(s, "_czeka", lambda: True)

    def allow() -> bool:
        s._dane["jednorazowy"] = "kod"
        d = {"jednorazowy": "kod", "token_bota": "xoxb-test", "zespol": "T1", "bot": "UKAMIL", "instalujacy": "UANIA"}
        return s._przyjmij_instalacje(d)

    assert allow()
    _pelna_pamiec(slack_wpis.klient("T1"))
    atrapa.zakresy += ",channels:join,channels:read"
    assert allow()
    _wie_od_razu(atrapa)


def test_tokeny_wklejone_w_aplikacji(atrapa, tmp_path, monkeypatch):
    from openkamil import bot
    from openkamil.config import Ustawienia
    from openkamil.kanaly.slack_lokalny import SlackNaKomputerze

    class Polaczenie:
        def __init__(self, app, _token):
            self.app = app

        def connect(self):
            pass

        close = connect

    monkeypatch.setattr("slack_bolt.adapter.socket_mode.SocketModeHandler", Polaczenie)
    prawdziwy = bot.utworz_bota
    monkeypatch.setattr(bot, "utworz_bota", lambda u, w: prawdziwy(u, w, client=klient(atrapa)))
    s = SlackNaKomputerze(Ustawienia(katalog_danych=tmp_path, slack_bot_token=None, slack_app_token=None))
    s.polacz("xoxb-test", "xapp-test", atrapa.adres)
    _pelna_pamiec(slack_wpis.klient("T1"))
    atrapa.zakresy += ",channels:join,channels:read"
    s.polacz("xoxb-test", "xapp-test", atrapa.adres)
    _wie_od_razu(atrapa)
