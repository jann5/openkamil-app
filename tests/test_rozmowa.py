"""Zadania 1.3 i 1.4 na prawdziwej ścieżce Slacka: zdarzenie Bolt -> rdzeń rozmowy -> odpowiedź w Slacku.

API Slacka udaje lokalny serwer HTTP, który zapisuje wywołania. Nic nie idzie do internetu.
"""

import json
from urllib.parse import quote

import pytest
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil.__main__ import migruj
from openkamil.bot import utworz_bota
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZdarzenieRozmowy
from openkamil.kanaly.slack import BEZ_PODGLADOW
from openkamil.pierwsze_zadanie import POWITANIE
from openkamil.rozmowa import Miejsce, Odpowiedz, Przycisk, Zlecenie
from openkamil.rozmowa.dziennik import dla_modelu, historia
from openkamil.rozmowa.obsluga import BLAD, NOTA_PO_BLEDZIE, PUSTE_ZLECENIE

from .atrapa_slacka import ANIA, BARTEK, INNY_BOT, KAMIL, ZESPOL, AtrapaSlacka


class Slack:
    def __init__(self, app, atrapa: AtrapaSlacka):
        self.app, self.klient = app, atrapa
        self.zlecenia: list[Zlecenie] = []
        self.wynik = "Gotowe."
        self.blad: Exception | None = None

    def wykonawca(self, z: Zlecenie) -> str:
        self.zlecenia.append(z)
        if self.blad:
            raise self.blad
        return self.wynik

    def wyslij(self, event: dict) -> None:
        body = {"type": "event_callback", "team_id": ZESPOL, "event_id": f"Ev{event.get('ts', '')}", "event": event}
        r = self.app.dispatch(BoltRequest(body=json.dumps(body), headers={"content-type": ["application/json"]}))
        assert r.status == 200, r.body


@pytest.fixture
def slack(monkeypatch):
    """Bot Kamila na atrapie Slacka, z wykonawcą, który zapisuje zlecenia. Zlecenia wykonują się od razu."""
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaSlacka()
    s = Slack(None, atrapa)
    s.app = utworz_bota(
        ustawienia(),
        wykonawca=lambda z: s.wykonawca(z),
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    yield s
    atrapa.shutdown()
    atrapa.server_close()


def wiadomosc(ts, tekst, autor=ANIA, kanal="C1", typ="channel", watek=None, **reszta):
    e = {
        "type": "message",
        "channel": kanal,
        "channel_type": typ,
        "user": autor,
        "text": tekst,
        "ts": ts,
        "team": ZESPOL,
    }
    if watek:
        e["thread_ts"] = watek
    return {**e, **reszta}


# --- 1.3: reguły rozmowy -------------------------------------------------------------------------------------


def test_wiadomosc_prywatna_zawsze_jest_zleceniem(slack):
    slack.wyslij(wiadomosc("1.1", "policz faktury z listopada", kanal="D1", typ="im"))
    assert [z.tekst for z in slack.zlecenia] == ["policz faktury z listopada"]
    assert slack.klient.metody() == ["reactions.add", "reactions.remove", "chat.postMessage"]
    odp = slack.klient.wyslane()[0]
    assert odp == {
        "channel": "D1",
        "thread_ts": "1.1",
        "text": "Gotowe.",
        **BEZ_PODGLADOW,
    }  # w wątku, bez wzmianki w DM


def test_kanal_bez_wzmianki_jest_ignorowany_i_niezapisany(slack):
    slack.wyslij(wiadomosc("1.1", "kto ma klucze do biura?"))
    assert slack.zlecenia == []
    assert slack.klient.wywolania == []
    with sesja() as s:
        assert s.query(ZdarzenieRozmowy).count() == 0  # Kamil nie zapisuje rozmów kanału, w których nie pracuje


def test_wzmianka_na_kanale_odpowiedz_w_watku_ze_wzmianka(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> zrób raport z arkusza sprzedaży"))
    assert slack.zlecenia[0].tekst == "zrób raport z arkusza sprzedaży"
    znak = [a for m, a in slack.klient.wywolania if m == "reactions.add"][0]
    assert znak == {"channel": "C1", "timestamp": "1.1", "name": "hourglass_flowing_sand"}
    assert slack.klient.wyslane()[0] == {
        "channel": "C1",
        "thread_ts": "1.1",
        "text": f"<@{ANIA}> Gotowe.",
        **BEZ_PODGLADOW,
    }


def test_odpowiedz_z_przyciskiem_idzie_do_slacka_jako_przycisk_z_adresem(slack):
    adres = "https://kamil.example.test/start/?dolacz=T1"
    slack.wynik = Odpowiedz("Połącz swoje konto AI.", Przycisk("Połącz swoje AI", adres))
    slack.wyslij(wiadomosc("1.1", "zrób raport", typ="im", kanal="D1"))
    w = slack.klient.wyslane()[0]
    assert w["text"] == "Połącz swoje konto AI."  # treść powiadomienia, bez adresu
    bloki = json.loads(w["blocks"]) if isinstance(w["blocks"], str) else w["blocks"]
    przycisk = bloki[1]["elements"][0]
    assert bloki[0]["text"]["text"] == "Połącz swoje konto AI."
    assert przycisk["type"] == "button" and przycisk["url"] == adres and przycisk["text"]["text"] == "Połącz swoje AI"
    # Kliknięcie: Slack sam otwiera stronę i zgłasza akcję; Kamil ją tylko potwierdza (bez ostrzeżenia przy przycisku).
    akcja = {
        "type": "block_actions",
        "team": {"id": ZESPOL},
        "user": {"id": ANIA},
        "actions": [{"action_id": przycisk["action_id"], "type": "button", "action_ts": "1.2"}],
    }
    cialo = "payload=" + quote(json.dumps(akcja))
    r = slack.app.dispatch(BoltRequest(body=cialo, headers={"content-type": ["application/x-www-form-urlencoded"]}))
    assert r.status == 200


def test_w_prowadzonym_watku_zlecajaca_pisze_bez_wzmianki(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> przygotuj ofertę dla klienta"))
    slack.wyslij(wiadomosc("1.2", "dodaj jeszcze rabat 5%", watek="1.1"))
    slack.wyslij(wiadomosc("1.3", "ja bym nie dawał rabatu", autor=BARTEK, watek="1.1"))
    assert [z.tekst for z in slack.zlecenia] == ["przygotuj ofertę dla klienta", "dodaj jeszcze rabat 5%"]
    # Wypowiedź Bartka nie jest zleceniem, ale Kamil ją widzi przy następnym zleceniu w wątku.
    slack.wyslij(wiadomosc("1.4", "dobra, bez rabatu", watek="1.1"))
    assert "[UBARTEK] ja bym nie dawał rabatu" in dla_modelu(slack.zlecenia[-1].historia)
    assert not any(z.zamknieta for z in slack.zlecenia)  # zwykły kanał jest otwarty dla zespołu


@pytest.mark.parametrize("typ", ["group", "mpim"])
def test_kanal_prywatny_i_rozmowa_kilku_osob_to_zamknieta_rozmowa(slack, typ):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> przygotuj ofertę dla klienta", kanal="G1", typ=typ))
    slack.wyslij(wiadomosc("1.2", "dodaj jeszcze rabat 5%", kanal="G1", typ=typ, watek="1.1"))
    assert [z.zamknieta for z in slack.zlecenia] == [True, True]


def test_wlasne_wiadomosci_i_inne_boty_nie_robia_petli(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> sprawdź kalendarz"))
    ile = len(slack.klient.wywolania)
    slack.wyslij(wiadomosc("9000.0003", f"<@{ANIA}> Gotowe.", autor=KAMIL, watek="1.1", bot_id="BKAMIL"))
    slack.wyslij(wiadomosc("1.2", f"<@{KAMIL}> ping", autor=INNY_BOT, watek="1.1", bot_id="BINNY"))
    assert len(slack.zlecenia) == 1
    assert len(slack.klient.wywolania) == ile


def test_ponowione_zdarzenie_slacka_daje_jedno_zlecenie(slack):
    e = wiadomosc("1.1", "zestawienie kosztów", kanal="D1", typ="im")
    slack.wyslij(e)
    slack.wyslij(e)
    assert len(slack.zlecenia) == 1
    assert len(slack.klient.wyslane()) == 1


def test_blad_wykonawcy_daje_uczciwa_odpowiedz_i_zdejmuje_znak(slack):
    slack.blad = RuntimeError("awaria")
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> wyślij przypomnienia"))
    assert slack.klient.metody() == ["reactions.add", "reactions.remove", "chat.postMessage"]
    assert slack.klient.wyslane()[0]["text"] == f"<@{ANIA}> {BLAD}"


def test_po_bledzie_kamil_nie_zapewnia_ze_nic_nie_wyslal(slack):
    slack.blad = RuntimeError("awaria po wysłaniu")
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> wyślij przypomnienia"))
    tekst = slack.klient.wyslane()[0]["text"]
    assert "Nic nie zostało" not in tekst
    assert "dokończ" in tekst


@pytest.mark.parametrize(
    "pierwsza, druga",
    [
        (("1.1", f"<@{KAMIL}> wyślij przypomnienia", {}), ("1.3", "dokończ", {"watek": "1.1"})),
        # W rozmowie prywatnej człowiek zwykle pisze nową wiadomość, a nie w wątku.
        (
            ("1.1", "wyślij przypomnienia", {"kanal": "D1", "typ": "im"}),
            ("1.3", "dokończ", {"kanal": "D1", "typ": "im"}),
        ),
    ],
    ids=["watek", "prywatna"],
)
def test_po_bledzie_dokoncz_najpierw_sprawdza_co_juz_zrobiono(slack, pierwsza, druga):
    slack.blad = RuntimeError("awaria po wysłaniu")
    slack.wyslij(wiadomosc(pierwsza[0], pierwsza[1], **pierwsza[2]))
    slack.blad = None
    slack.wyslij(wiadomosc(druga[0], druga[1], **druga[2]))
    assert NOTA_PO_BLEDZIE in slack.zlecenia[-1].nota
    # Gdy następne zlecenie się udało, kolejne są już zwyczajne.
    slack.wyslij(wiadomosc("1.5", "a teraz coś innego", **druga[2]))
    assert NOTA_PO_BLEDZIE not in (slack.zlecenia[-1].nota or "")


def test_sama_wzmianka_bez_tresci_pyta_o_zadanie(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}>"))
    assert slack.zlecenia == []
    assert slack.klient.wyslane()[0]["text"] == f"<@{ANIA}> {PUSTE_ZLECENIE}"


# --- 1.4: historia wątku ---------------------------------------------------------------------------------------


def test_edycja_i_usuniecie_nie_psuja_historii(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> zbierz faktury z listopada"))
    slack.wyslij(wiadomosc("1.2", "i z października", watek="1.1"))
    slack.wyslij(wiadomosc("1.3", "numer konta 1234 do przelewu", autor=BARTEK, watek="1.1"))
    # Ania poprawia drugą wiadomość, Bartek usuwa swoją.
    slack.wyslij(
        {
            "type": "message",
            "subtype": "message_changed",
            "channel": "C1",
            "channel_type": "channel",
            "ts": "1.5",
            "message": {"type": "message", "user": ANIA, "text": "i z września", "ts": "1.2", "thread_ts": "1.1"},
            "previous_message": {
                "type": "message",
                "user": ANIA,
                "text": "i z października",
                "ts": "1.2",
                "thread_ts": "1.1",
            },
        }
    )
    slack.wyslij(
        {
            "type": "message",
            "subtype": "message_deleted",
            "channel": "C1",
            "channel_type": "channel",
            "ts": "1.6",
            "deleted_ts": "1.3",
            "previous_message": {
                "type": "message",
                "user": BARTEK,
                "text": "numer konta 1234 do przelewu",
                "ts": "1.3",
                "thread_ts": "1.1",
            },
        }
    )
    m = Miejsce("slack", ZESPOL, "C1", "1.1")
    with sesja() as s:
        wpisy = historia(s, m)
        wiersze = s.query(ZdarzenieRozmowy).count()
    # Ania pisze w swoim wątku bez wzmianki, więc Kamil odpowiada też na „i z października”.
    assert [w.wiadomosc for w in wpisy] == ["1.1", "9000.0003", "1.2", "9000.0006", "1.3"]
    assert wpisy[2].tekst == "i z września" and wpisy[2].edytowana
    assert wpisy[4].usunieta and wpisy[4].tekst == ""
    tekst = dla_modelu(wpisy)
    assert "1234" not in tekst  # treść usuniętej wiadomości nie trafia do modelu
    assert "[UANIA] i z września (edytowana)" in tekst
    assert "[UBARTEK] (wiadomość usunięta)" in tekst
    assert "[Kamil] Gotowe." in tekst
    assert wiersze == 7  # dziennik tylko dopisuje: 5 wiadomości + edycja + usunięcie


def test_reakcje_trafiaja_do_historii_watku(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> przygotuj szkic maila do klienta"))
    reakcja = {
        "type": "reaction_added",
        "user": BARTEK,
        "reaction": "+1",
        "item": {"type": "message", "channel": "C1", "ts": "1.1"},
    }
    slack.wyslij(reakcja)
    slack.wyslij({**reakcja, "user": ANIA})
    slack.wyslij({**reakcja, "type": "reaction_removed"})
    with sesja() as s:
        wpisy = historia(s, Miejsce("slack", ZESPOL, "C1", "1.1"))
    assert wpisy[0].reakcje == {"+1": {ANIA}}
    assert "(reakcje: :+1: ×1)" in dla_modelu(wpisy)


def test_reakcja_poza_watkami_kamila_nie_jest_zapisana(slack):
    slack.wyslij(
        {
            "type": "reaction_added",
            "user": BARTEK,
            "reaction": "eyes",
            "item": {"type": "message", "channel": "C9", "ts": "5.5"},
        }
    )
    with sesja() as s:
        assert s.query(ZdarzenieRozmowy).count() == 0


def test_licznik_odpowiedzi_slacka_nie_jest_edycja(slack):
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> policz zaległe faktury"))
    slack.wyslij(
        {
            "type": "message",
            "subtype": "message_changed",
            "channel": "C1",
            "channel_type": "channel",
            "ts": "1.9",
            "message": {
                "type": "message",
                "user": ANIA,
                "text": f"<@{KAMIL}> policz zaległe faktury",
                "ts": "1.1",
                "reply_count": 1,
            },
            "previous_message": {
                "type": "message",
                "user": ANIA,
                "text": f"<@{KAMIL}> policz zaległe faktury",
                "ts": "1.1",
            },
        }
    )
    with sesja() as s:
        assert s.query(ZdarzenieRozmowy).filter_by(rodzaj="edycja").count() == 0


def test_kamil_przedstawia_sie_raz_przy_pierwszym_otwarciu_rozmowy(slack):
    from openkamil.zespol import zespol

    zespol().zapamietaj("slack", ZESPOL, ANIA)
    zespol().ustaw_wlasciciela("slack", ZESPOL, ANIA)
    otwarcie = {"type": "app_home_opened", "user": ANIA, "channel": "D1", "tab": "messages", "event_ts": "1.0"}
    slack.wyslij(otwarcie)
    slack.wyslij(otwarcie)
    slack.wyslij({**otwarcie, "tab": "home"})
    wyslane = slack.klient.wyslane()
    assert len(wyslane) == 1
    assert wyslane[0]["channel"] == "D1" and "thread_ts" not in wyslane[0]
    assert wyslane[0]["text"].startswith(POWITANIE.format(f"<@{ANIA}>"))


def test_powitanie_raz_takze_gdy_instalacja_i_otwarcie_przychodza_naraz(slack):
    """Centrala wita po instalacji, a Slack w tej samej chwili zgłasza otwarcie rozmowy: jedno powitanie."""
    import threading

    from openkamil.rozmowa.obsluga import Rozmowa

    class Kanal:
        nazwa = "slack"

        def __init__(self):
            self.wyslane: list[str] = []

        def napisz(self, rozmowa, tekst):
            self.wyslane.append(rozmowa)

    k = Kanal()
    start = threading.Barrier(6)
    bledy: list[Exception] = []

    def witaj():
        start.wait()
        try:
            Rozmowa(k, uruchom=lambda f: f()).powitaj(ZESPOL, BARTEK, "D9")
        except Exception as e:  # noqa: BLE001
            bledy.append(e)

    watki = [threading.Thread(target=witaj) for _ in range(6)]
    for w in watki:
        w.start()
    for w in watki:
        w.join()
    assert k.wyslane == ["D9"] and bledy == []


def test_imie_osoby_z_wiadomosci_trafia_do_zespolu(slack, monkeypatch, tmp_path):
    """Bez uprawnienia do listy osób imię bierzemy z profilu autora, który Slack dokłada do wiadomości."""
    from openkamil import zespol as zespol_mod

    z = zespol_mod.Zespol(tmp_path, "https://kamil.example.test/start/")
    monkeypatch.setattr(zespol_mod, "_zespol", z)
    profil = {"real_name": "Anna Nowak", "display_name": "Ania"}
    slack.wyslij(wiadomosc("5.1", "policz faktury", kanal="D1", typ="im", user_profile=profil))
    assert z.nazwa("slack", ZESPOL, ANIA) == "Ania"
