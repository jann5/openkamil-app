"""A1: karta zgody w Slacku i lista „Czeka na Twoją zgodę” w aplikacji, na module szkiców z E1.

Slacka udaje lokalny serwer HTTP (atrapa), kliknięcia idą prawdziwą ścieżką Bolt (payload jak od Slacka,
także przez `SlackPrzezCentrale._zdarzenie`). Nic nie idzie do internetu.
"""

import json
import sys
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from slack_bolt.request import BoltRequest
from slack_sdk import WebClient

from openkamil import config, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.bot import utworz_bota
from openkamil.kanaly import slack as kanal_slacka
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Odpowiedz, Zlecenie
from openkamil.rozmowa.model import Miejsce

from .atrapa_slacka import ANIA, BARTEK, ZESPOL, AtrapaSlacka

KTO_ANIA = f"slack:{ZESPOL}:{ANIA}"
WATEK = "1.1"


def plik():
    return config.ustawienia().katalog_danych / "proba" / "proba.txt"


def linie():
    return plik().read_text(encoding="utf-8").splitlines() if plik().exists() else []


W_SLACKU = Miejsce("slack", ZESPOL, "D1", WATEK)


def nowy_szkic(linia="pierwsza linia", kto=KTO_ANIA, miejsce=W_SLACKU) -> int:
    gdzie = (
        Gdzie(WLASCICIEL, f"slack:{ZESPOL}", autor=ANIA) if kto.startswith("slack:") else Gdzie(WLASCICIEL, "aplikacja")
    )
    p = szkice.Podglad("Dopisać linię do pliku proba.txt", linia, str(plik()))
    return szkice.zapisz(gdzie, kto, "plik_dopisz", {"plik": "proba.txt", "linia": linia}, p, miejsce).id


class Slack:
    def __init__(self, atrapa: AtrapaSlacka):
        self.atrapa = atrapa
        self.zlecenia: list[Zlecenie] = []
        self.app = None

    def wykonawca(self, z: Zlecenie):
        """Jak Kamil z narzędziem zapisującym: zamiast działać, zostawia szkic do zgody."""
        self.zlecenia.append(z)
        id_ = nowy_szkic(linia=f"linia {len(self.zlecenia)}")
        return Odpowiedz("Przygotowałem szkic, czeka na Twoją zgodę.", szkice=(id_,))

    def wyslij(self, tekst: str, ts: str = WATEK, watek: str = "") -> None:
        e = {
            "type": "message",
            "channel": "D1",
            "channel_type": "im",
            "user": ANIA,
            "text": tekst,
            "ts": ts,
            "team": ZESPOL,
            **({"thread_ts": watek} if watek else {}),
        }
        body = {"type": "event_callback", "team_id": ZESPOL, "event_id": f"Ev{ts}", "event": e}
        r = self.app.dispatch(BoltRequest(body=json.dumps(body), headers={"content-type": ["application/json"]}))
        assert r.status == 200, r.body

    def interakcja(self, dane: dict) -> None:
        cialo = "payload=" + quote(json.dumps(dane))
        r = self.app.dispatch(BoltRequest(body=cialo, headers={"content-type": ["application/x-www-form-urlencoded"]}))
        assert r.status == 200, r.body

    def kliknij(self, akcja: str, id_: int, kto: str = ANIA, karta: str | None = None) -> None:
        karta = karta or zgoda.karta(id_)[1]
        self.interakcja(klik(akcja, id_, kto, karta))

    def wywolania(self, metoda: str) -> list[dict]:
        return [a for m, a in self.atrapa.wywolania if m == metoda]


def klik(akcja: str, id_: int, kto: str, karta: str) -> dict:
    return {
        "type": "block_actions",
        "team": {"id": ZESPOL},
        "user": {"id": kto, "team_id": ZESPOL},
        "trigger_id": "123.456.abc",
        "container": {"type": "message", "channel_id": "D1", "message_ts": karta, "thread_ts": WATEK},
        "channel": {"id": "D1"},
        "message": {"ts": karta, "thread_ts": WATEK},
        "actions": [{"action_id": akcja, "block_id": f"kamil_szkic_{id_}", "value": str(id_), "type": "button"}],
    }


def bloki(wywolanie: dict) -> list[dict]:
    b = wywolanie["blocks"]
    return json.loads(b) if isinstance(b, str) else b


def przyciski(b: list[dict]) -> list[dict]:
    return [e for blok in b if blok["type"] == "actions" for e in blok["elements"]]


@pytest.fixture
def slack(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-test")
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaSlacka()
    s = Slack(atrapa)
    s.app = utworz_bota(
        config.ustawienia(),
        wykonawca=s.wykonawca,
        uruchom=lambda f: f(),
        client=WebClient(token="xoxb-test", base_url=atrapa.adres),  # noqa: S106  (atrapa)
        request_verification_enabled=False,
        process_before_response=True,
    )
    yield s
    atrapa.shutdown()
    atrapa.server_close()


# --- karta w Slacku ----------------------------------------------------------------------------------------------


def test_odpowiedz_ze_szkicem_daje_karte_co_komu_gdzie_podglad_i_trzy_przyciski(slack):
    slack.wyslij("dopisz linię do pliku próbnego")
    tekst, karta = slack.atrapa.wyslane()
    assert tekst["text"] == "Przygotowałem szkic, czeka na Twoją zgodę."
    assert karta["thread_ts"] == WATEK and karta["text"].startswith("Czeka na Twoją zgodę:")
    b = bloki(karta)
    calosc = json.dumps(b, ensure_ascii=False)
    assert "Dopisać linię do pliku proba.txt" in calosc
    assert "Gdzie: " in calosc and "proba.txt" in calosc
    assert "linia 1" in calosc  # podgląd
    assert [p["text"]["text"] for p in przyciski(b)] == ["Zatwierdź", "Odrzuć", "Popraw"]
    assert [p["text"]["text"] for p in przyciski(b) if p.get("style")] == ["Zatwierdź"]  # jeden wyraźny przycisk
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    assert {p["value"] for p in przyciski(b)} == {str(id_)}
    nr = [m for m, _ in slack.atrapa.wywolania].index("chat.postMessage") + 2  # druga wiadomość: karta
    assert zgoda.karta(id_) == ("D1", f"9000.{nr:04d}")  # zapamiętane miejsce karty
    assert linie() == []  # bez kliknięcia nic się nie stało


@pytest.mark.parametrize("decyzja", ["zatwierdz", "odrzuc"])
def test_rozstrzygnieta_przed_odpowiedzia_nie_wisi_z_przyciskami(slack, monkeypatch, decyzja):
    """Kamil przygotował kartę, a przed odpowiedzią zrobił to samo na słowa osoby."""
    nowy = nowy_szkic

    def juz_po(linia):
        id_ = nowy(linia=linia)
        assert getattr(szkice, decyzja)(id_, KTO_ANIA).ok
        return id_

    monkeypatch.setattr(sys.modules[__name__], "nowy_szkic", juz_po)
    slack.wyslij("dopisz linię, jeśli jej nie ma")
    (tekst,) = slack.atrapa.wyslane()  # sama odpowiedź, bez karty
    assert tekst["text"].startswith("Przygotowałem szkic")
    assert linie() == (["linia 1"] if decyzja == "zatwierdz" else [])


def test_zatwierdz_wykonuje_dokladnie_raz_i_karta_traci_przyciski(slack):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)
    assert linie() == ["linia 1"]
    (zmiana,) = slack.wywolania("chat.update")
    assert zmiana["channel"] == "D1" and zmiana["ts"] == zgoda.karta(id_)[1]
    assert przyciski(bloki(zmiana)) == [] and "Zrobione" in json.dumps(bloki(zmiana), ensure_ascii=False)
    assert szkice.szkic(id_).stan == szkice.WYKONANY

    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)  # drugie kliknięcie (np. stara karta, podwójny klik)
    assert linie() == ["linia 1"]
    (uprzejmie,) = slack.wywolania("chat.postEphemeral")
    assert uprzejmie["user"] == ANIA and uprzejmie["text"].startswith("Nic nie zrobiłem")


def test_klik_innej_osoby_niczego_nie_wykonuje(slack):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_, kto=BARTEK)
    assert linie() == []
    assert szkice.szkic(id_).stan == szkice.CZEKA
    (uprzejmie,) = slack.wywolania("chat.postEphemeral")
    assert uprzejmie["user"] == BARTEK and "tylko osoba, która go zleciła" in uprzejmie["text"]
    assert slack.wywolania("chat.update") == []  # karta Ani zostaje z przyciskami


def test_odrzuc_nic_nie_robi_i_zamyka_karte(slack):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    slack.kliknij(kanal_slacka.AKCJA_ODRZUC, id_)
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and linie() == []
    (zmiana,) = slack.wywolania("chat.update")
    assert przyciski(bloki(zmiana)) == [] and "Odrzucone" in json.dumps(bloki(zmiana), ensure_ascii=False)
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)  # zatwierdzenie po odrzuceniu: nic
    assert linie() == []


def test_popraw_otwiera_okno_a_uwaga_to_nowe_zadanie_w_tym_samym_watku(slack):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    karta = zgoda.karta(id_)[1]
    slack.kliknij(kanal_slacka.AKCJA_POPRAW, id_)
    (okno,) = slack.wywolania("views.open")
    widok = json.loads(okno["view"]) if isinstance(okno["view"], str) else okno["view"]
    assert widok["callback_id"] == kanal_slacka.OKNO_POPRAW and szkice.szkic(id_).stan == szkice.CZEKA

    slack.interakcja(
        {
            "type": "view_submission",
            "team": {"id": ZESPOL},
            "user": {"id": ANIA, "team_id": ZESPOL},
            "view": {
                "type": "modal",
                "callback_id": kanal_slacka.OKNO_POPRAW,
                "private_metadata": widok["private_metadata"],
                "state": {"values": {"uwaga": {"uwaga": {"type": "plain_text_input", "value": "napisz „linia A”"}}}},
            },
        }
    )
    sz = szkice.szkic(id_)
    assert sz.stan == szkice.ODRZUCONY and linie() == []
    zmiana = slack.wywolania("chat.update")[0]
    assert zmiana["ts"] == karta and "Do poprawy" in json.dumps(bloki(zmiana), ensure_ascii=False)
    # Uwaga poszła do Kamila jako nowe zadanie w tym samym wątku, z poprzednim szkicem w treści.
    assert len(slack.zlecenia) == 2
    nowe = slack.zlecenia[1]
    assert nowe.miejsce.rozmowa == "D1" and nowe.miejsce.watek == WATEK
    assert "napisz „linia A”" in nowe.tekst and "linia 1" in nowe.tekst
    wyslane = [w for w in slack.atrapa.wyslane() if w.get("thread_ts") == WATEK]
    assert any("Poprawiam szkic" in w["text"] for w in wyslane)
    assert len([w for w in wyslane if "blocks" in w and przyciski(bloki(w))]) == 2  # nowa karta do nowego szkicu


def test_popraw_osoby_postronnej_nie_otwiera_okna(slack):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    slack.kliknij(kanal_slacka.AKCJA_POPRAW, id_, kto=BARTEK)
    assert slack.wywolania("views.open") == []
    assert slack.wywolania("chat.postEphemeral")[0]["user"] == BARTEK


def test_klik_przez_centrale_idzie_ta_sama_sciezka(slack, monkeypatch):
    """Kliknięcie przychodzi z przekaźnika jako formularz `payload=` i trafia do tych samych obsług."""
    from openkamil.kanaly.slack_centrala import SlackPrzezCentrale

    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    c = SlackPrzezCentrale(
        config.ustawienia(), wykonawca=slack.wykonawca, adres_api=slack.atrapa.adres, process_before_response=True
    )
    c._app = c._bot("xoxb-test")  # noqa: S106  (atrapa)
    monkeypatch.setattr(c, "_instalacja", lambda: {"zespol": ZESPOL})
    cialo = "payload=" + quote(json.dumps(klik(kanal_slacka.AKCJA_ZATWIERDZ, id_, ANIA, zgoda.karta(id_)[1])))
    for _ in range(2):
        c._zdarzenie({"typ": "zdarzenie", "cialo": cialo, "typ_tresci": "application/x-www-form-urlencoded"})
    assert linie() == ["linia 1"]
    assert len(slack.wywolania("chat.update")) == 1 and len(slack.wywolania("chat.postEphemeral")) == 1


# --- aplikacja: „Czeka na Twoją zgodę” ----------------------------------------------------------------------------


@pytest.fixture
def api(slack, monkeypatch):
    from openkamil.ai import api as modul

    app = FastAPI()
    app.include_router(modul.router)
    monkeypatch.setattr(modul, "_klient_slacka", lambda: WebClient(token="xoxb-test", base_url=slack.atrapa.adres))  # noqa: S106
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers={"X-OpenKamil": "1"})


def test_lista_w_aplikacji_ma_szkice_ze_slacka_i_z_aplikacji(slack, api):
    slack.wyslij("dopisz linię")
    z_aplikacji = nowy_szkic("z okna", kto=WLASCICIEL, miejsce=None)
    r = api.get("/ai/szkice")
    assert r.status_code == 200, r.text
    lista = {x["id"]: x for x in r.json()}
    assert set(lista) == {szkice.czekajace(KTO_ANIA)[0].id, z_aplikacji}
    assert lista[z_aplikacji]["skad"] == "aplikacja" and lista[z_aplikacji]["podglad"] == "z okna"
    ze_slacka = next(x for x in lista.values() if x["skad"] == "slack")
    assert ze_slacka["co"] == "Dopisać linię do pliku proba.txt" and ze_slacka["stan_opis"] == "Czeka na Twoją zgodę"


def test_zatwierdz_w_aplikacji_raz_i_karta_w_slacku_sie_zamyka(slack, api):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    r = api.post(f"/ai/szkice/{id_}/zatwierdz")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["stan"] == szkice.WYKONANY
    assert linie() == ["linia 1"]
    (zmiana,) = slack.wywolania("chat.update")
    assert zmiana["ts"] == zgoda.karta(id_)[1] and przyciski(bloki(zmiana)) == []
    assert "w aplikacji OpenKamil" in json.dumps(bloki(zmiana), ensure_ascii=False)
    drugi = api.post(f"/ai/szkice/{id_}/zatwierdz").json()
    assert not drugi["ok"] and drugi["tekst"].startswith("Nic nie zrobiłem") and linie() == ["linia 1"]
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)  # potem jeszcze klik w Slacku: uprzejmie, bez wykonania
    assert linie() == ["linia 1"] and len(slack.wywolania("chat.postEphemeral")) == 1
    assert len(slack.wywolania("chat.update")) == 1  # karta już pokazuje wynik; nie nadpisujemy
    assert api.get("/ai/szkice").json() == []


def test_karta_sprzed_rozstrzygniecia_w_aplikacji_dostaje_wynik_przy_kliknieciu(slack, api, monkeypatch):
    """Gdy odświeżenie karty z aplikacji się nie udało (np. Slack chwilowo niedostępny), pierwszy klik ją poprawia."""
    from openkamil.ai import api as modul

    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    monkeypatch.setattr(modul, "_klient_slacka", lambda: None)
    assert api.post(f"/ai/szkice/{id_}/zatwierdz").json()["ok"]
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)
    assert linie() == ["linia 1"]
    assert len(slack.wywolania("chat.update")) == 1 and len(slack.wywolania("chat.postEphemeral")) == 1


def test_stan_jednego_szkicu_po_kliknieciu_w_slacku(slack, api):
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    assert api.get(f"/ai/szkice/{id_}").json()["stan"] == szkice.CZEKA
    slack.kliknij(kanal_slacka.AKCJA_ZATWIERDZ, id_)
    j = api.get(f"/ai/szkice/{id_}").json()
    assert j["stan"] == szkice.WYKONANY and j["stan_opis"] == "Zrobione" and j["wynik"]
    assert api.get("/ai/szkice/999").status_code == 404


def test_odrzuc_w_aplikacji(slack, api):
    id_ = nowy_szkic(kto=WLASCICIEL, miejsce=None)
    r = api.post(f"/ai/szkice/{id_}/odrzuc").json()
    assert r["ok"] and r["stan"] == szkice.ODRZUCONY and linie() == []


def test_popraw_szkicu_ze_slacka_z_aplikacji_idzie_do_watku(slack, api, monkeypatch):
    from openkamil.ai import api as modul

    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    wywolane = []
    monkeypatch.setattr(modul, "_popraw_w_slacku", lambda sz, polecenie, uwaga: wywolane.append((sz.watek, uwaga)))
    r = api.post(f"/ai/szkice/{id_}/popraw", json={"uwaga": "krócej"}).json()
    assert r["rozstrzygniecie"]["ok"] and r["zlecenie"] is None
    assert wywolane == [(WATEK, "krócej")]
    assert szkice.szkic(id_).stan == szkice.ODRZUCONY and linie() == []


def test_popraw_szkicu_z_aplikacji_daje_nowa_odpowiedz(slack, api, monkeypatch):
    from types import SimpleNamespace

    from openkamil import wykonawca

    id_ = nowy_szkic(kto=WLASCICIEL, miejsce=None)
    polecenia = []

    def wykonaj_tekst(tekst, *a, **kw):
        polecenia.append(tekst)
        nowy = nowy_szkic("poprawiona", kto=WLASCICIEL, miejsce=None)
        return SimpleNamespace(tekst="Nowy szkic gotowy.", dostawca="codex", ok=True, szkice=[nowy])

    monkeypatch.setattr(wykonawca, "wykonaj_tekst", wykonaj_tekst)
    r = api.post(f"/ai/szkice/{id_}/popraw", json={"uwaga": "inna linia"}).json()
    assert r["rozstrzygniecie"]["stan"] == szkice.ODRZUCONY
    assert r["zlecenie"]["tekst"] == "Nowy szkic gotowy." and r["zlecenie"]["szkice"][0]["podglad"] == "poprawiona"
    assert "inna linia" in polecenia[0] and "pierwsza linia" in polecenia[0]


def test_zgoda_tylko_z_okna_aplikacji(slack, api):
    id_ = nowy_szkic(kto=WLASCICIEL, miejsce=None)
    r = api.post(f"/ai/szkice/{id_}/zatwierdz", headers={"Origin": "https://kamil.example.test"})
    assert r.status_code == 403 and linie() == []


def test_zgoda_na_serwerze_niedostepna(slack, api, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_BRAMA_SEKRET", "x" * 40)
    config.ustawienia.cache_clear()
    id_ = nowy_szkic(kto=WLASCICIEL, miejsce=None)
    assert api.post(f"/ai/szkice/{id_}/zatwierdz").status_code in (403, 404) and linie() == []


# --- telefon-pilot: te same szkice przez zaszyfrowany przekaźnik ---------------------------------------------------


def test_telefon_zatwierdza_raz_i_karta_w_slacku_sie_zamyka(slack, api):
    from openkamil.telefon import ZgodyKomputera

    z = ZgodyKomputera()
    slack.wyslij("dopisz linię")
    id_ = szkice.czekajace(KTO_ANIA)[0].id
    z_aplikacji = nowy_szkic("z okna", kto=WLASCICIEL, miejsce=None)
    assert {x["id"] for x in z.lista()} == {id_, z_aplikacji}
    assert z.jeden(id_)["stan"] == szkice.CZEKA and z.jeden(999) is None
    r = z.zatwierdz(id_)
    assert r["ok"] and r["stan"] == szkice.WYKONANY and r["szkic"]["stan"] == szkice.WYKONANY
    assert linie() == ["linia 1"] and len(slack.wywolania("chat.update")) == 1
    drugi = z.zatwierdz(id_)
    assert not drugi["ok"] and drugi["tekst"].startswith("Nic nie zrobiłem") and linie() == ["linia 1"]


def test_telefon_odrzuca_i_poprawia_szkic(slack, api, monkeypatch):
    from openkamil.ai import api as modul
    from openkamil.telefon import ZgodyKomputera

    z = ZgodyKomputera()
    wywolane = []
    monkeypatch.setattr(modul, "_popraw_w_slacku", lambda sz, polecenie, uwaga: wywolane.append((sz.watek, uwaga)))
    # Szkic z aplikacji: polecenie wraca do telefonu, który wysyła je jako zlecenie w tym samym wątku.
    r, polecenie = z.odrzuc(nowy_szkic(kto=WLASCICIEL, miejsce=None), "inna linia")
    assert r["stan"] == szkice.ODRZUCONY and "inna linia" in polecenie and "pierwsza linia" in polecenie
    # Szkic ze Slacka: poprawka idzie w tamtym wątku, telefon nie dostaje polecenia.
    slack.wyslij("dopisz linię")
    r, polecenie = z.odrzuc(szkice.czekajace(KTO_ANIA)[0].id, "krócej")
    assert r["ok"] and polecenie is None and wywolane == [(WATEK, "krócej")]
    # Zwykłe „Odrzuć”: bez polecenia i bez wykonania.
    r, polecenie = z.odrzuc(nowy_szkic(kto=WLASCICIEL, miejsce=None))
    assert r["stan"] == szkice.ODRZUCONY and polecenie is None and linie() == []
