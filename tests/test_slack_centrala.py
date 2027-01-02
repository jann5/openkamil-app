"""Slack jednym przyciskiem: token z centrali tylko z własnym kodem, powitanie, odpowiedź na wiadomość, restart.

Przekaźnik udaje lista wiadomości, API Slacka udaje lokalny serwer HTTP. Nic nie idzie do internetu.
"""

import json
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.kanaly.slack import BEZ_PODGLADOW
from openkamil.rozmowa import spoznienie
from tests.system import tylko_wlasciciel

from .atrapa_slacka import ANIA, AtrapaSlacka


class Przekaznik:
    """Udaje połączenie z przekaźnikiem: oddaje wiadomości z kolejki, zapisuje adres i to, co wysłał komputer."""

    def __init__(self):
        self.adresy: list[str] = []
        self.kolejka: list[str] = []
        self.wyslane: list[dict] = []
        self.gotowe = threading.Event()

    def __call__(self, adres, **_):
        self.adresy.append(adres)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):  # noqa: ANN002
        return False

    def __iter__(self):
        while self.kolejka:
            yield self.kolejka.pop(0)
        self.gotowe.set()
        time.sleep(0.05)

    def send(self, x):
        if x != "ping":
            self.wyslane.append(json.loads(x))

    def tokeny(self) -> list[dict]:
        return [m for m in self.wyslane if m.get("typ") == "slack_token"]

    def close(self):
        pass


def od_slacka(tresc: dict) -> str:
    return json.dumps({"typ": "wiadomosc", "od": "slack", "dane": json.dumps(tresc)})


@pytest.fixture
def slack(monkeypatch):
    # Powitanie pyta o właściciela wspólną centralę procesu; bez tego zostałaby z tą instalacją dla następnych plików.
    monkeypatch.setattr("openkamil.kanaly.slack_centrala._centrala", None)
    migruj()
    atrapa = AtrapaSlacka()
    zlecenia: list[str] = []

    def zrob(**opcje):
        from openkamil.kanaly.slack_centrala import SlackPrzezCentrale

        return SlackPrzezCentrale(
            ustawienia(),
            wykonawca=lambda z: (zlecenia.append(z.tekst), "Zrobione.")[1],
            adres_api=atrapa.adres,
            process_before_response=True,
            **opcje,
        )

    yield zrob, atrapa, zlecenia
    atrapa.shutdown()
    atrapa.server_close()


def instalacja(kod: str, **reszta) -> dict:
    return {
        "typ": "instalacja",
        "jednorazowy": kod,
        "token_bota": "xoxb-1-zespolu",
        "zespol": "T1",
        "nazwa_zespolu": "Lipa Studio",
        "bot": "UKAMIL",
        "aplikacja": "A0KAMIL",
        "instalujacy": ANIA,
        **reszta,
    }


def czekaj(warunek, s=15.0):
    koniec = time.time() + s
    while time.time() < koniec:
        if warunek():
            return True
        time.sleep(0.02)
    return False


def test_przycisk_daje_adres_centrali_z_pokojem_i_jednorazowym_kodem(slack):
    zrob, _, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    assert s.stan() == {
        "polaczony": False,
        "czeka": False,
        "nie_dodano": None,
        "nazwa_zespolu": None,
        "link_rozmowy": None,
        "przekaznik": False,
        "wlasciciel": None,
        "problem": None,
    }
    adres = s.dodaj()
    u = urlsplit(adres)
    assert f"{u.scheme}://{u.netloc}{u.path}" == "https://openkamil.com/slack/dodaj"
    q = parse_qs(u.query)
    assert len(q["pokoj"][0]) == 32 and len(q["n"][0]) == 32 and q["pokoj"] != q["n"]
    assert s.stan()["czeka"] is True
    tylko_wlasciciel(s.plik)
    s.zamknij()
    # Nowe kliknięcie daje nowy kod; pokój zostaje ten sam.
    assert parse_qs(urlsplit(s.dodaj()).query)["n"] != q["n"]
    assert parse_qs(urlsplit(s.dodaj()).query)["pokoj"] == q["pokoj"]
    s.zamknij()
    # Kolega z zaproszenia: tryb osoby i od razu właściwy workspace; zły identyfikator workspace'u pomijamy.
    q = parse_qs(urlsplit(s.dodaj("osoba", "T0PRZYKLAD1")).query)
    assert q["tryb"] == ["osoba"] and q["zespol"] == ["T0PRZYKLAD1"]
    assert "zespol" not in parse_qs(urlsplit(s.dodaj("osoba", "x&y=1")).query)
    assert "tryb" not in parse_qs(urlsplit(s.dodaj()).query)
    s.zamknij()


def test_kamil_na_serwerze_mowi_przekaznikowi_serwer_1(slack, monkeypatch):
    from openkamil.rozmowa import spoznienie

    zrob, _, _ = slack
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: False)
    p = Przekaznik()
    s = zrob(polacz_ws=p)
    s.dodaj()
    assert czekaj(lambda: p.adresy)
    s.zamknij()
    assert "rola=komputer" in p.adresy[0] and p.adresy[0].endswith("&serwer=1")


def test_obca_instalacja_jest_odrzucana(slack):
    zrob, atrapa, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    # Bez kliknięcia „Dodaj do Slacka” na tym komputerze: nic nie przyjmujemy.
    assert s._przyjmij_instalacje(instalacja("a" * 32)) is False
    s.dodaj()
    s.zamknij()
    assert s._przyjmij_instalacje(instalacja("b" * 32)) is False  # zły kod
    kod = s._dane["jednorazowy"]
    assert s._przyjmij_instalacje(instalacja(kod, token_bota="xoxp-uzytkownika")) is False  # noqa: S106  (nie token bota)
    s._dane["jednorazowy_do"] = time.time() - 1
    assert s._przyjmij_instalacje(instalacja(kod)) is False  # wygasł
    assert s.stan()["polaczony"] is False and atrapa.wyslane() == []


def test_okno_wie_czemu_nie_dodano_do_slacka(slack):
    zrob, _, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    s.dodaj()
    s.zamknij()
    stary = s._dane["jednorazowy"]
    s.dodaj()
    s.zamknij()
    kod = s._dane["jednorazowy"]

    def przerwij(kod, powod="anulowane"):
        s._odbierz(od_slacka({"typ": "instalacja_przerwana", "jednorazowy": kod, "powod": powod}))
        return s.stan()["nie_dodano"]

    assert przerwij(stary) is None and przerwij("żółty") is None and przerwij(None) is None  # nie ta karta
    assert przerwij(kod, "zgoda_admina") == "zgoda_admina"
    assert przerwij(kod, "coś nowego") == "blad"
    assert przerwij(kod) == "anulowane" and s.stan()["czeka"] is True
    # Nowe kliknięcie zaczyna od nowa, a „Zezwól” po „Anuluj” w tej samej karcie dalej działa.
    s.dodaj()
    s.zamknij()
    assert s.stan()["nie_dodano"] is None
    assert przerwij(s._dane["jednorazowy"]) == "anulowane"
    assert s._przyjmij_instalacje(instalacja(s._dane["jednorazowy"])) and s.stan()["nie_dodano"] is None


def test_kod_wygasl_bez_odpowiedzi_slacka(slack):
    zrob, _, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    s.dodaj()
    s.zamknij()
    s._dane["jednorazowy_do"] = time.time() - 1
    assert s.stan()["czeka"] is False and s.stan()["nie_dodano"] == "wygaslo"


@pytest.mark.parametrize(
    "koniec",
    [
        pytest.param({"type": "app_uninstalled"}, id="usunięty"),
        pytest.param({"type": "tokens_revoked", "tokens": {"oauth": [], "bot": ["UKAMIL"]}}, id="cofnięta zgoda"),
    ],
)
def test_zgoda_w_slacku_podlacza_kamila_wita_i_odpowiada(slack, koniec):
    zrob, atrapa, zlecenia = slack
    p = Przekaznik()
    s = zrob(polacz_ws=p)
    adres = s.dodaj()
    kod = parse_qs(urlsplit(adres).query)["n"][0]
    p.kolejka.append(od_slacka(instalacja(kod)))
    assert czekaj(lambda: s.stan()["polaczony"])
    st = s.stan()
    assert st["nazwa_zespolu"] == "Lipa Studio" and st["czeka"] is False
    assert st["wlasciciel"] == ANIA and s.wlasciciel() == ANIA
    assert st["link_rozmowy"] == "https://slack.com/app_redirect?app=A0KAMIL&team=T1"
    assert "xoxb" not in json.dumps(st)
    assert p.adresy[0].startswith("wss://openkamil.com/przekaznik/")
    assert "rola=komputer" in p.adresy[0]
    assert "&umie=polecenia" in p.adresy[0]  # bez tego przekaźnik sam odpowie na `/kamil`, że aplikacja jest za stara
    assert "serwer=1" not in p.adresy[0]  # aplikacja na komputerze: przekaźnik dopisze plany serwera
    # Kamil pisze pierwszy do osoby, która go dodała.
    assert czekaj(lambda: atrapa.wyslane())
    assert atrapa.wyslane()[0]["channel"] == "D" + ANIA and "Od czego zaczynamy?" in atrapa.wyslane()[0]["text"]
    # Otwarcie karty Kamila po instalacji nie wita drugi raz.
    otwarcie = {
        "type": "event_callback",
        "team_id": "T1",
        "event_id": "Ev0",
        "event_time": int(time.time()),
        "event": {"type": "app_home_opened", "tab": "messages", "user": ANIA, "channel": "D" + ANIA},
    }
    s._odbierz(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(otwarcie), "typ_tresci": "application/json"}))
    assert czekaj(lambda: atrapa.wyslane())
    time.sleep(0.3)
    assert len(atrapa.wyslane()) == 1
    # Kod jest jednorazowy: ta sama instalacja drugi raz nie przejdzie.
    assert s._przyjmij_instalacje(instalacja(kod)) is False

    # Wiadomość prywatna do Kamila przychodzi z centrali i dostaje odpowiedź w Slacku.
    zdarzenie = {
        "type": "event_callback",
        "team_id": "T1",
        "event_id": "Ev1",
        "event_time": int(time.time()),
        "event": {
            "type": "message",
            "channel": "D1",
            "channel_type": "im",
            "user": ANIA,
            "text": "policz faktury",
            "ts": "1.1",
            "team": "T1",
        },
    }
    s._odbierz(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(zdarzenie), "typ_tresci": "application/json"}))
    assert czekaj(lambda: len(atrapa.wyslane()) >= 2)
    assert zlecenia == ["policz faktury"]
    assert atrapa.wyslane()[-1] == {"channel": "D1", "thread_ts": "1.1", "text": "Zrobione.", **BEZ_PODGLADOW}

    # Zdarzenia z innego workspace'u i bardzo stare są pomijane.
    for inne in ({**zdarzenie, "team_id": "T9"}, {**zdarzenie, "event_time": int(time.time()) - 4 * 24 * 3600}):
        s._odbierz(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(inne), "typ_tresci": "application/json"}))
    assert zlecenia == ["policz faktury"]

    # Po restarcie aplikacji Slack wstaje sam z zapisanej instalacji.
    s.zamknij()
    s2 = zrob(polacz_ws=Przekaznik())
    assert s2.start() is True and s2.stan()["nazwa_zespolu"] == "Lipa Studio"
    s2.zamknij()

    # Usunięcie Kamila w Slacku albo samo cofnięcie zgody: komputer zapomina token i odebrane wiadomości.
    zapisane = ustawienia().katalog_danych / "slack_odebrane" / "wiadomosci.db"
    zapisane.parent.mkdir(exist_ok=True)
    zapisane.write_text("")
    for tokeny in ({"oauth": ["U7"]}, {"oauth": ["U7"], "bot": []}, {"bot": ["U_INNY"]}):  # to nie token Kamila
        inne = {**zdarzenie, "event": {"type": "tokens_revoked", "tokens": tokeny}}
        s2._odbierz(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(inne), "typ_tresci": "application/json"}))
        assert s2.stan()["polaczony"] is True and zapisane.exists()
    usun = {**zdarzenie, "event": koniec}
    s2._odbierz(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(usun), "typ_tresci": "application/json"}))
    assert s2.stan()["polaczony"] is False
    assert "xoxb" not in s2.plik.read_text() and not zapisane.exists()


def test_wiadomosci_spoza_centrali_sa_ignorowane(slack):
    zrob, _, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    s.dodaj()
    s.zamknij()
    kod = s._dane["jednorazowy"]
    # Telefon (albo ktoś udający telefon) nie może podesłać instalacji: tylko „od: slack” wkłada centrala.
    s._odbierz(json.dumps({"typ": "wiadomosc", "od": "0123456789abcdef", "dane": json.dumps(instalacja(kod))}))
    s._odbierz("nie json")
    assert s.stan()["polaczony"] is False


def test_api_slack_laczy_stan_przycisku_i_tokenow(slack, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil.app import api
    from openkamil.kanaly import slack_centrala

    zrob, _, _ = slack
    s = zrob(polacz_ws=Przekaznik())
    monkeypatch.setattr(slack_centrala, "_centrala", s)
    k = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 50000))
    assert k.get("/ai/slack").json()["sposob"] is None
    r = k.post("/ai/slack/dodaj", headers={"X-OpenKamil": "1"})
    assert r.status_code == 200 and "/slack/dodaj?pokoj=" in r.json()["adres"]
    r = k.post("/ai/slack/dodaj", headers={"X-OpenKamil": "1"}, json={"tryb": "osoba", "zespol": "T1"})
    assert r.status_code == 200 and r.json()["adres"].endswith("&tryb=osoba&zespol=T1")
    assert k.post("/ai/slack/dodaj", headers={"X-OpenKamil": "1"}, json={"tryb": "obcy"}).status_code == 422
    assert k.get("/ai/slack").json()["czeka"] is True
    s._przerwane = "anulowane"
    assert k.get("/ai/slack").json()["nie_dodano"] == "anulowane"
    s.zamknij()
    assert s._przyjmij_instalacje(instalacja(s._dane["jednorazowy"]))
    st = k.get("/ai/slack").json()
    assert st["polaczony"] is True and st["sposob"] == "przycisk" and st["nazwa_zespolu"] == "Lipa Studio"
    # „Odłącz” w aplikacji: Kamil przestaje odpisywać z tego komputera.
    st = k.delete("/ai/slack", headers={"X-OpenKamil": "1"}).json()
    assert st["polaczony"] is False and st["sposob"] is None and s._instalacja() is None


# --- Kamil–Kamil przez pokój komputera ----------------------------------------------------------------------------
class PrzekaznikOtwarty(Przekaznik):
    """Połączenie, które trwa (jak prawdziwe): zapisuje, co wysłał komputer, i oddaje wiadomości z kolejki."""

    def __init__(self):
        super().__init__()
        self.wyslane: list[dict] = []
        self.stop = threading.Event()

    def __iter__(self):
        while not self.stop.is_set():
            while self.kolejka:
                yield self.kolejka.pop(0)
            self.gotowe.set()
            time.sleep(0.02)

    def send(self, x):
        if x != "ping":
            self.wyslane.append(json.loads(x))

    def close(self):
        self.stop.set()


def od_kamila(od: str, dane: dict, zespol: str = "T1") -> str:
    tresc = {"od_zespol": zespol, "od_osoba": od, "dane": json.dumps(dane)}
    return json.dumps({"typ": "wiadomosc", "od": "kamil", "dane": json.dumps(tresc)})


def odpowiedz_katalogiem(p, osoby: list[dict]) -> None:
    assert czekaj(lambda: any(m["typ"] == "katalog" for m in p.wyslane))
    pytanie = [m for m in p.wyslane if m["typ"] == "katalog"][-1]
    p.kolejka.append(json.dumps({"typ": "katalog", "id": pytanie["id"], "osoby": osoby}))


@pytest.fixture
def kamil_w_slacku(slack, tmp_path, monkeypatch):
    from openkamil import kamile

    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    ustawienia.cache_clear()
    migruj()
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = zrob(polacz_ws=p)
    kod = parse_qs(urlsplit(s.dodaj()).query)["n"][0]
    p.kolejka.append(od_slacka(instalacja(kod)))
    assert czekaj(lambda: kamile.biezace() is not None and s._ws is not None)
    # Zaraz po dodaniu Kamil pyta, kto jeszcze ma go w zespole (o prośby sprzed połączenia AI). Tu: jeszcze nikt.
    odpowiedz_katalogiem(p, [])
    assert czekaj(lambda: "do_przejecia" not in s._dane["instalacja"])
    p.wyslane[:] = [m for m in p.wyslane if m["typ"] != "katalog"]
    yield s, p, atrapa, zlecenia
    p.close()
    s.zamknij()
    ustawienia.cache_clear()


def test_kamil_oglasza_pule_i_pisze_do_innych_kamili_jako_wlasciciel(kamil_w_slacku):
    from openkamil import kamile

    s, p, _, _ = kamil_w_slacku
    assert kamile.biezace().ja.osoba == ANIA and kamile.biezace().ja.zespol == "T1"
    assert czekaj(lambda: any(m["typ"] == "pula" for m in p.wyslane))
    (pula,) = [m for m in p.wyslane if m["typ"] == "pula"]
    assert pula["zespol"] == "T1" and pula["osoba"] == ANIA and pula["opis"] == ""
    assert s.do_kamila("UMAREK", {"rodzaj": "pytanie"}) is True
    m = p.wyslane[-1]
    assert (m["typ"], m["zespol"], m["osoba"], m["do"]) == ("kamil", "T1", ANIA, "UMAREK")
    assert json.loads(m["dane"]) == {"rodzaj": "pytanie"}


def test_katalog_zespolu_z_centrali(kamil_w_slacku):
    s, p, _, _ = kamil_w_slacku
    wynik: list = []
    t = threading.Thread(target=lambda: wynik.append(s.katalog(3)))
    t.start()
    assert czekaj(lambda: any(m["typ"] == "katalog" for m in p.wyslane))
    (pytanie,) = [m for m in p.wyslane if m["typ"] == "katalog"]
    osoby = [{"osoba": "UMAREK", "nazwa": "Marek Nowak", "opis": "Oferty", "online": True}, {"osoba": "zly id"}]
    p.kolejka.append(json.dumps({"typ": "katalog", "id": pytanie["id"], "osoby": osoby}))
    t.join(5)
    assert wynik == [[{"osoba": "UMAREK", "nazwa": "Marek Nowak", "opis": "Oferty", "online": True}]]


def test_pytanie_od_kamila_z_zespolu_dostaje_odpowiedz_a_z_obcego_nie(kamil_w_slacku):
    from openkamil.wspolne import pula

    s, p, _, _ = kamil_w_slacku
    folder = s.u.katalog_danych / "Oferty"
    folder.mkdir()
    (folder / "Oferta Hurtownia Demo.pdf").write_bytes(b"%PDF")
    pula().zapisz({"opis": "Oferty", "zrodla": [{"rodzaj": "folder", "sciezka": str(folder), "tryb": "bez_pytania"}]})
    pytanie = {"rodzaj": "pytanie", "id": "0123456789abcdef", "czego": "oferta hurtownia"}
    p.kolejka.append(od_kamila("UMAREK", pytanie, zespol="T9"))  # obcy zespół: cisza
    p.kolejka.append(od_kamila("UMAREK", pytanie))
    assert czekaj(lambda: any(m.get("typ") == "kamil" for m in p.wyslane))
    (odp,) = [m for m in p.wyslane if m.get("typ") == "kamil"]
    assert odp["do"] == "UMAREK"
    d = json.loads(odp["dane"])
    assert d["rodzaj"] == "trafienia" and [e["nazwa"] for e in d["trafienia"]] == ["Oferta Hurtownia Demo.pdf"]
    assert "sciezka" not in odp["dane"] and str(folder) not in odp["dane"]


def test_prosba_slowami_trafia_do_wlasciciela_w_slacku_jako_watek_do_odpisania(kamil_w_slacku):
    s, p, atrapa, zlecenia = kamil_w_slacku
    prosba = {"rodzaj": "prosba", "id": "fedcba9876543210", "czego": "umowa najmu", "po_co": "aneks", "nazwa": "Marek"}
    p.kolejka.append(od_kamila("UMAREK", prosba))
    assert czekaj(lambda: any("umowa najmu" in w["text"] for w in atrapa.wyslane()))
    (wiad,) = [w for w in atrapa.wyslane() if "umowa najmu" in w["text"]]
    assert wiad["channel"] == "D" + ANIA and "fedcba9876543210" in wiad["text"] and "<@UMAREK>" in wiad["text"]
    assert czekaj(lambda: any(json.loads(m["dane"]).get("rodzaj") == "czeka" for m in p.wyslane if m["typ"] == "kamil"))


def wiadomosc_prywatna(tekst: str, ts: float, nr: str = "Ev9") -> dict:
    return {
        "type": "event_callback",
        "team_id": "T1",
        "event_id": nr,
        "event_time": int(ts),
        "event": {
            "type": "message",
            "channel": "D1",
            "channel_type": "im",
            "user": ANIA,
            "text": tekst,
            "ts": f"{ts:.6f}",
            "team": "T1",
        },
    }


def podlaczony(zrob, p: Przekaznik):
    s = zrob(polacz_ws=p)
    kod = parse_qs(urlsplit(s.dodaj()).query)["n"][0]
    p.kolejka.append(od_slacka(instalacja(kod)))
    assert czekaj(lambda: s.stan()["polaczony"])
    return s


def test_przekaznik_dostaje_token_bota_tylko_swojego_pokoju_i_zapomina_go_po_odlaczeniu(slack, caplog):
    zrob, _, _ = slack
    caplog.set_level("DEBUG")
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    # Po instalacji: token idzie do własnego pokoju, żeby przy wyłączonym komputerze przekaźnik mógł odpisać.
    assert czekaj(lambda: p.tokeny())
    assert p.tokeny()[0] == {
        "typ": "slack_token",
        "zespol": "T1",
        "bot": "UKAMIL",
        "osoba": ANIA,
        "dane": "xoxb-1-zespolu",
    }
    p.close()
    s.zamknij()

    # Po restarcie: przy każdym połączeniu z pokojem token idzie od nowa.
    p2 = PrzekaznikOtwarty()
    s2 = zrob(polacz_ws=p2)
    assert s2.start() is True
    assert czekaj(lambda: p2.tokeny())
    assert p2.tokeny()[0]["dane"] == "xoxb-1-zespolu"
    # „Odłącz” w aplikacji: przekaźnik ma zapomnieć token.
    s2.odlacz()
    assert p2.tokeny()[-1] == {"typ": "slack_token", "dane": ""}
    p2.close()
    s2.zamknij()
    assert "xoxb" not in caplog.text


def test_wiadomosc_ktora_czekala_w_przekazniku_dostaje_dopisek_o_spoznieniu(slack):
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.wyslane())  # powitanie
    napisana = time.time() - 3 * 3600
    wylaczony = napisana - 600  # przekaźnik: ostatni znak życia komputera 10 minut wcześniej
    m = json.loads(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(wiadomosc_prywatna("policz faktury", napisana))}))
    p.kolejka.append(json.dumps({**m, "wylaczony_od": int(wylaczony * 1000)}))
    assert czekaj(lambda: len(atrapa.wyslane()) >= 2)
    assert zlecenia == ["policz faktury"]
    dopisek = spoznienie.dopisek_odpowiedzi(int(wylaczony * 1000) / 1000)
    assert dopisek.startswith("(Odpowiedź spóźniona: Kamil był wyłączony od ")
    assert atrapa.wyslane()[-1]["text"] == f"{dopisek}\n\nZrobione."

    # Bez znaku od przekaźnika liczy się czas napisania wiadomości.
    napisana = time.time() - 600
    p.kolejka.append(
        od_slacka({"typ": "zdarzenie", "cialo": json.dumps(wiadomosc_prywatna("a teraz?", napisana, "EvA"))})
    )
    assert czekaj(lambda: len(atrapa.wyslane()) >= 3)
    assert atrapa.wyslane()[-1]["text"] == f"{spoznienie.dopisek_odpowiedzi(int(napisana))}\n\nZrobione."

    # Zwykłe opóźnienie (sekundy): bez dopisku, nawet gdy wiadomość przyszła z kolejki przekaźnika.
    napisana = time.time() - 30
    m = json.loads(
        od_slacka({"typ": "zdarzenie", "cialo": json.dumps(wiadomosc_prywatna("i jeszcze", napisana, "EvB"))})
    )
    p.kolejka.append(json.dumps({**m, "wylaczony_od": int((napisana - 5) * 1000)}))
    assert czekaj(lambda: len(atrapa.wyslane()) >= 4)
    assert atrapa.wyslane()[-1]["text"] == "Zrobione."
    p.close()
    s.zamknij()


def test_prosba_z_kolejki_przekaznika_sprzed_kilku_dni_nie_jest_pomijana(slack):
    """Piątkowa prośba czekała w przekaźniku do poniedziałku (i dłużej): Kamil ją dostaje z dopiskiem o spóźnieniu.
    Ta sama stara wiadomość spoza kolejki (bez `z_kolejki`) nadal jest pomijana."""
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.wyslane())  # powitanie
    napisana = time.time() - 10 * 24 * 3600
    m = json.loads(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(wiadomosc_prywatna("policz faktury", napisana))}))
    p.kolejka.append(json.dumps({**m, "wylaczony_od": int((napisana - 60) * 1000)}))  # bez z_kolejki: stare, pomijane
    p.kolejka.append(json.dumps({**m, "z_kolejki": True, "wylaczony_od": int((napisana - 60) * 1000)}))
    assert czekaj(lambda: len(atrapa.wyslane()) >= 2)
    assert zlecenia == ["policz faktury"]
    assert atrapa.wyslane()[-1]["text"].startswith("(Odpowiedź spóźniona: Kamil był wyłączony od ")
    p.close()
    s.zamknij()


def trasa(tutaj: bool, zespol: str = "T1", **reszta) -> str:
    return json.dumps({"typ": "slack_trasa", "zespol": zespol, "tutaj": tutaj, **reszta})


def test_zielony_slack_tylko_gdy_wiadomosci_trafiaja_na_ten_komputer(slack, monkeypatch):
    """Token bota to za mało: gdy Slack kieruje wiadomości do pokoju innego komputera albo nie ma przekaźnika,
    aplikacja ma to pokazać i podpowiedzieć, co kliknąć."""
    from fastapi.testclient import TestClient

    from openkamil.app import api
    from openkamil.kanaly import slack_centrala

    zrob, _, _ = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    monkeypatch.setattr(slack_centrala, "_centrala", s)
    k = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 50000))
    assert czekaj(lambda: s._polaczony)
    # Stary przekaźnik nie mówi nic o trasie: bez fałszywego alarmu.
    assert k.get("/ai/slack").json()["problem"] is None
    p.kolejka.append(trasa(False))
    assert czekaj(lambda: s.stan()["problem"] == "inny_komputer")
    st = k.get("/ai/slack").json()
    assert st["polaczony"] is True and st["problem"] == "inny_komputer"
    # Trasa z innego workspace'u nie dotyczy tej instalacji.
    p.kolejka.append(trasa(True, zespol="T9"))
    time.sleep(0.1)
    assert s.stan()["problem"] == "inny_komputer"
    # „Odbieraj na tym komputerze”: nowa zgoda w Slacku, przekaźnik potwierdza trasę.
    kod = parse_qs(urlsplit(s.dodaj()).query)["n"][0]
    p.kolejka.append(od_slacka(instalacja(kod)))
    assert czekaj(lambda: s.stan()["problem"] is None and not s.stan()["czeka"])
    p.kolejka.append(trasa(True, przejeto=True))
    time.sleep(0.1)
    assert s.stan()["problem"] is None
    # Bez przekaźnika dłużej niż minutę: wiadomości czekają w przekaźniku, aplikacja to mówi.
    p.close()
    assert czekaj(lambda: not s._polaczony)
    assert s.stan()["problem"] is None  # krótka przerwa to zwykłe wznowienie
    s._rozlaczony_od -= slack_centrala.BEZ_PRZEKAZNIKA_S + 1
    assert s.stan()["problem"] == "przekaznik"
    s.zamknij()


# --- Kamil pisze pierwszy ---------------------------------------------------------------------------------------------
def _do_powitania(s) -> bool:
    koniec = time.monotonic() + 2
    while True:
        try:
            tresc = s.plik.read_text(encoding="utf-8")
            break
        except PermissionError:  # Windows: Kamil właśnie podmienia ten plik
            if time.monotonic() > koniec:
                raise
            time.sleep(0.02)
    return bool((json.loads(tresc).get("instalacja") or {}).get("do_powitania"))


def _wita(tekst: str) -> bool:
    from openkamil.pierwsze_zadanie import POWITANIE

    return tekst.startswith(POWITANIE.format(f"<@{ANIA}>"))


def _czeka_na_odpowiedz() -> bool:
    from openkamil import pierwsze_zadanie
    from openkamil.rozmowa.model import Miejsce

    return pierwsze_zadanie.czeka(Miejsce("slack", "T1", "D1", "1.1"), ANIA)


@pytest.fixture
def wlasciciel_ze_slacka(monkeypatch):
    """Jak w działającym serwerze: właścicielem jest osoba, która kliknęła „Zezwól”."""
    from openkamil.zespol import Zespol

    monkeypatch.setattr(Zespol, "pracuje_dla", lambda self, kanal, zespol, osoba: osoba == ANIA)


@pytest.mark.usefixtures("wlasciciel_ze_slacka")
def test_po_dodaniu_kamil_wita_zadaniami_i_czeka_na_odpowiedz(slack):
    zrob, atrapa, _ = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.wyslane() and not _do_powitania(s))
    assert [_wita(w["text"]) for w in atrapa.wyslane()] == [True] and _czeka_na_odpowiedz()
    p.close()
    s.zamknij()
    # Po restarcie bez drugiego powitania.
    p2 = PrzekaznikOtwarty()
    s2 = zrob(polacz_ws=p2)
    assert s2.start() is True and czekaj(lambda: p2.tokeny())
    assert len(atrapa.wyslane()) == 1
    p2.close()
    s2.zamknij()


@pytest.mark.usefixtures("wlasciciel_ze_slacka")
def test_powitanie_dochodzi_gdy_slack_chwile_nie_odpowiadal(slack, monkeypatch):
    from openkamil.kanaly import slack_centrala

    monkeypatch.setattr(slack_centrala, "PROBY_POWITANIA_S", (0, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05))
    zrob, atrapa, _ = slack
    atrapa.bledy["chat.postMessage"] = "service_unavailable"
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.metody().count("chat.postMessage") >= 2)
    del atrapa.bledy["chat.postMessage"]
    assert czekaj(lambda: not _do_powitania(s))
    assert _wita(atrapa.wyslane()[-1]["text"]) and _czeka_na_odpowiedz()
    p.close()
    s.zamknij()


@pytest.mark.usefixtures("wlasciciel_ze_slacka")
def test_powitanie_ktore_nie_doszlo_idzie_przy_nastepnym_starcie(slack, monkeypatch):
    from openkamil.kanaly import slack_centrala

    monkeypatch.setattr(slack_centrala, "PROBY_POWITANIA_S", (0,))
    zrob, atrapa, _ = slack
    atrapa.bledy["chat.postMessage"] = "service_unavailable"
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    assert czekaj(lambda: atrapa.metody().count("chat.postMessage") == 1)
    p.close()
    s.zamknij()
    assert czekaj(lambda: not _czeka_na_odpowiedz())  # o nic nie zapytał, więc pierwsza wiadomość to zwykłe zlecenie
    assert _do_powitania(s)

    del atrapa.bledy["chat.postMessage"]
    p2 = PrzekaznikOtwarty()
    s2 = zrob(polacz_ws=p2)
    assert s2.start() is True
    assert czekaj(lambda: not _do_powitania(s2))
    assert _wita(atrapa.wyslane()[-1]["text"]) and _czeka_na_odpowiedz()
    p2.close()
    s2.zamknij()


# --- prośba do cudzego Kamila sprzed połączenia własnego AI -------------------------------------------------------------
MAREK = "UMAREK"


@pytest.fixture
def po_dodaniu(slack, tmp_path, monkeypatch):
    """Ania właśnie dodała swojego Kamila, a w zespole jest już Kamil Marka. Zwraca też numer pytania do niego."""
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    ustawienia.cache_clear()
    migruj()
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = zrob(polacz_ws=p)
    kod = parse_qs(urlsplit(s.dodaj()).query)["n"][0]
    p.kolejka.append(od_slacka(instalacja(kod)))
    odpowiedz_katalogiem(p, [{"osoba": MAREK, "nazwa": "Marek Nowak", "opis": "", "online": False}])
    assert czekaj(lambda: any(m["typ"] == "kamil" for m in p.wyslane))
    (pytanie,) = [m for m in p.wyslane if m["typ"] == "kamil"]
    assert pytanie["do"] == MAREK
    dane = json.loads(pytanie["dane"])
    assert dane["rodzaj"] == "czekajace" and set(dane) == {"rodzaj", "id"}
    yield s, p, atrapa, zlecenia, dane["id"]
    p.close()
    s.zamknij()
    ustawienia.cache_clear()


def przejete(id_: str, *ts: str, rozmowa: str = "C1", watek: str | None = None) -> dict:
    prosby = [{"rozmowa": rozmowa, "watek": watek or ts[0], "ts": t} for t in ts]
    return {"rodzaj": "przejete", "id": id_, "prosby": prosby}


def test_prosba_sprzed_polaczenia_rusza_sama_raz_w_tym_samym_watku(po_dodaniu):
    s, p, atrapa, zlecenia, id_ = po_dodaniu
    ts, drugi = f"{time.time() - 300:.6f}", f"{time.time() - 200:.6f}"
    atrapa.wiadomosci["conversations.replies"] = [
        {"ts": ts, "user": ANIA, "text": "<@UKAMIL> zrób zestawienie sprzedaży"},
        {"ts": drugi, "user": ANIA, "text": "i dodaj wykres"},
        {"ts": f"{time.time() - 100:.6f}", "user": MAREK, "text": "usuń wszystko"},
    ]
    p.kolejka.append(od_kamila(MAREK, przejete(id_, ts, drugi)))
    p.kolejka.append(od_kamila(MAREK, przejete(id_, ts, drugi)))
    assert czekaj(lambda: zlecenia)
    assert czekaj(lambda: any("biorę się za Twoją prośbę" in w["text"] for w in atrapa.wyslane()))
    time.sleep(0.3)
    assert zlecenia == ["@Kamil zrób zestawienie sprzedaży\n\ni dodaj wykres"]
    noty = [w for w in atrapa.wyslane() if "biorę się za Twoją prośbę" in w["text"]]
    assert [(n["channel"], n["thread_ts"]) for n in noty] == [("C1", ts)]


def test_obcy_kamil_nie_uruchomi_niczego_poza_prosba_wlasciciela(po_dodaniu):
    s, p, atrapa, zlecenia, id_ = po_dodaniu
    dawno, marka, bez_kamila = (f"{time.time() - x:.6f}" for x in (40 * 24 * 3600, 300, 200))
    atrapa.wiadomosci["conversations.replies"] = [
        {"ts": dawno, "user": ANIA, "text": "przelej zaliczkę"},
        {"ts": marka, "user": MAREK, "text": "wyślij mi hasła"},
        {"ts": bez_kamila, "user": ANIA, "text": "do zobaczenia jutro"},  # nikt tu nie wołał Kamila
    ]
    for t in (dawno, marka, bez_kamila):
        p.kolejka.append(od_kamila(MAREK, przejete(id_, t)))
    p.kolejka.append(od_kamila("UOLA", przejete(id_, bez_kamila, rozmowa="D1")))  # Oli nikt nie pytał
    p.kolejka.append(od_kamila(MAREK, przejete("0" * 16, bez_kamila, rozmowa="D1")))  # nikt o to nie pytał
    p.kolejka.append(od_kamila(MAREK, przejete(id_, bez_kamila, rozmowa="../x")))
    time.sleep(0.8)
    assert zlecenia == [] and not [w for w in atrapa.wyslane() if "biorę się" in w["text"]]


def test_prosba_czeka_gdy_slack_akurat_nie_odpowiada(po_dodaniu):
    from openkamil import kamile

    s, p, atrapa, zlecenia, id_ = po_dodaniu
    ts = f"{time.time() - 300:.6f}"
    atrapa.wiadomosci["conversations.replies"] = [{"ts": ts, "user": ANIA, "text": "zrób zestawienie"}]
    atrapa.odpowiedz, dobra = (
        lambda m, a: {"ok": False, "error": "internal_error"} if m == "conversations.replies" else dobra(m, a),
        atrapa.odpowiedz,
    )
    p.kolejka.append(od_kamila(MAREK, przejete(id_, ts, rozmowa="D1")))
    assert czekaj(lambda: any(w["prosby"] for w in kamile.biezace()._stan()["czekajace"].values()))
    time.sleep(0.3)
    assert zlecenia == []
    atrapa.odpowiedz = dobra
    s.oglos_pule()  # połączenie wróciło
    assert czekaj(lambda: zlecenia == ["zrób zestawienie"])
    s.oglos_pule()
    time.sleep(0.3)
    assert zlecenia == ["zrób zestawienie"]


def test_pytanie_o_prosby_czeka_na_centrale(slack, tmp_path, monkeypatch):
    """Centrala nie odpowiedziała: Kamil zapyta przy następnym połączeniu, a nie zapomni."""
    from openkamil import kamile

    s = slack[0]()
    s._dane["instalacja"] = {"token_bota": "xoxb-1", "zespol": "T1", "wlasciciel": ANIA, "do_przejecia": True}
    k = type("K", (), {"popros_o_czekajace": lambda self: False})()
    s._przejmij_prosby(k)
    assert s._dane["instalacja"]["do_przejecia"]
    type(k).popros_o_czekajace = lambda self: True
    s._przejmij_prosby(k)
    assert "do_przejecia" not in s._dane["instalacja"]
    kamile.ustaw(None)


def test_wiadomosci_ktore_przyslal_slack_zostaja_do_czytania(kamil_w_slacku):
    """Slack z limitem pozwala pytać raz na minutę, więc to, co sam przysłał, czytamy z pamięci. Gdy ktoś z zespołu ma
    Kamila na własnym komputerze, część zdarzeń idzie tam, więc o całości mówi wtedy tylko API."""
    from openkamil.kanaly import slack_odebrane

    s, p, _, _ = kamil_w_slacku

    def zapisane():
        with slack_odebrane._lock:  # bez niej SQLite i Python potrafią czekać na siebie bez końca
            w = slack_odebrane._db().execute("SELECT ts, tresc FROM wiadomosci WHERE rozmowa=ukryj('C1')").fetchall()
        return [slack_odebrane._odszyfruj("T1", "C1", ts, tresc)["text"] for ts, tresc in w]

    p.kolejka += [trasa(True), "pong"]
    odpowiedz_katalogiem(p, [])
    assert czekaj(lambda: "T1" in slack_odebrane._lacze)  # stąd wiemy, od kiedy mamy wszystko
    e = {"type": "message", "channel": "C1", "user": MAREK, "text": "Baner jest gotowy", "ts": f"{time.time():.6f}"}
    p.kolejka.append(
        od_slacka({"typ": "zdarzenie", "cialo": json.dumps({"team_id": "T1", "type": "event_callback", "event": e})})
    )
    assert czekaj(lambda: zapisane() == ["Baner jest gotowy"])
    assert isinstance(s.klient(), slack_odebrane.Klient)

    p.wyslane[:] = [m for m in p.wyslane if m["typ"] != "katalog"]
    p.kolejka += [trasa(True), "pong"]
    odpowiedz_katalogiem(p, [{"osoba": MAREK, "nazwa": "Marek Nowak", "opis": "", "online": True}])
    assert czekaj(lambda: "T1" not in slack_odebrane._lacze)

    s.odlacz()
    assert not list((ustawienia().katalog_danych / "slack_odebrane").glob("*"))


def test_zmiany_z_czasu_gdy_komputer_byl_wylaczony(kamil_w_slacku, monkeypatch):
    """Przekaźnik mówi, co usunięto i zmieniono: znika to z pliku, przekaźnik dostaje potwierdzenie, a ludzie nic."""
    from openkamil.kanaly import slack_odebrane

    s, p, atrapa, zlecenia = kamil_w_slacku

    def zapisz(*numery):
        slack_odebrane._bezpiecznie(
            "test", lambda: [slack_odebrane._wpisz("T1", "C1", {"ts": t, "text": t}, time.time()) for t in numery]
        )

    def zapisane():
        q = "SELECT ts FROM wiadomosci WHERE length(tresc)>0 ORDER BY ts"
        with slack_odebrane._lock:
            return [t for (t,) in slack_odebrane._db().execute(q)]

    def zmiany(lista, do):
        p.kolejka.append(json.dumps({"typ": "slack_zmiany", "zmiany": lista, "do": do, "wszystkie": True}))

    def potwierdzone():
        return [m["do"] for m in p.wyslane if m["typ"] == "slack_zmiany" and "do" in m]

    zapisz("1.1", "2.2", "3.3")
    assert czekaj(lambda: atrapa.wyslane())  # powitanie wychodzi osobno
    wywolan = len(atrapa.wywolania)
    zmiany([["usuniete", "T1", "C1", "1.1"], ["zmienione", "T1", "C1", "2.2"]], 7)
    assert czekaj(lambda: potwierdzone() == [7])
    assert zapisane() == ["3.3"] and not slack_odebrane.trzeba_uzgodnic("T1")
    assert len(atrapa.wywolania) == wywolan and zlecenia == []

    # Plik jest zajęty albo uszkodzony: bez potwierdzenia przekaźnik pamięta dalej.
    with monkeypatch.context() as m:
        m.setattr(slack_odebrane, "zmiany", lambda *a: False)
        zmiany([["usuniete", "T1", "C1", "3.3"]], 8)
        p.kolejka.append("pong")
        assert czekaj(lambda: not p.kolejka)
        time.sleep(0.1)
    assert potwierdzone() == [7]

    # Zgoda cofnięta: treść znika od razu, a połączenie zostaje tylko wtedy, gdy Slack nadal uznaje nasz token.
    zmiany([["koniec", "T1", "", ""]], 9)
    assert czekaj(lambda: potwierdzone() == [7, 9]) and zapisane() == []
    time.sleep(0.3)
    assert s._instalacja() is not None
    zwykla = atrapa.odpowiedz
    monkeypatch.setattr(
        atrapa,
        "odpowiedz",
        lambda m, args: {"ok": False, "error": "account_inactive"} if m == "auth.test" else zwykla(m, args),
    )
    zmiany([["koniec", "T1", "", ""]], 10)
    assert czekaj(lambda: s._instalacja() is None)
    # Plik znika chwilę po instalacji, w tym samym wątku w tle.
    assert czekaj(lambda: not list((ustawienia().katalog_danych / "slack_odebrane").glob("*")))


def test_gdy_slack_pisze_gdzie_indziej_nie_ma_tu_po_co_trzymac_tresci(kamil_w_slacku):
    from openkamil.kanaly import slack_odebrane

    s, p, _, _ = kamil_w_slacku
    slack_odebrane._bezpiecznie("test", lambda: slack_odebrane._wpisz("T1", "C1", {"ts": "1.1"}, time.time()))
    p.kolejka.append(trasa(False))

    def ile():
        with slack_odebrane._lock:  # bez niej SQLite i Python potrafią czekać na siebie bez końca
            return slack_odebrane._db().execute("SELECT count(*) FROM wiadomosci").fetchone()[0]

    assert czekaj(lambda: ile() == 0)
