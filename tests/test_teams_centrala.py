"""Teams przez centralę: instalacja tylko z własnym kodem, odpowiedzi przez pokój, kliknięcia, wspólne połączenie ze Slackiem.

Przekaźnik udaje połączenie w pamięci: na każdą wysyłkę do Teams odpowiada tak jak pokój w centrali (teams_wynik).
Nic nie idzie do internetu.
"""

import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from openkamil import kolejka as kol
from openkamil import nowosci
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly.teams import BladTeams, BrakLacza
from openkamil.siec import moglo_dojsc
from tests.system import tylko_wlasciciel

TENANT = "tenant-1"
ANIA = "29:ania"
BOT = "28:11111111-2222-3333-4444-555555555555"
DM = "a:dm-ania"
SERWIS = "https://smba.trafficmanager.net/emea/"


class Przekaznik:
    """Połączenie z pokojem w pamięci: oddaje wiadomości z kolejki i odpowiada na wysyłki do Teams jak przekaźnik."""

    def __init__(self):
        self.adresy: list[str] = []
        self.kolejka: list[str] = []
        self.wyslane: list[dict] = []
        self.do_teams: list[dict] = []  # dane wysyłek do Teams (metoda, rozmowa, nr, aktywnosc)
        self.wynik = {"ok": True, "kod": 201}
        self.stop = threading.Event()
        self.polaczony = threading.Event()
        self._nr = 0

    def __call__(self, adres, **_):
        self.adresy.append(adres)
        self.stop.clear()
        return self

    def __enter__(self):
        self.polaczony.set()
        return self

    def __exit__(self, *a):  # noqa: ANN002
        self.polaczony.clear()
        return False

    def __iter__(self):
        while not self.stop.is_set():
            while self.kolejka:
                yield self.kolejka.pop(0)
            time.sleep(0.01)

    def send(self, x):
        if x == "ping":
            return
        m = json.loads(x)
        self.wyslane.append(m)
        if m.get("typ") == "teams":
            self._nr += 1
            self.do_teams.append(json.loads(m["dane"]))
            if self.wynik is None:  # centrala nie odpowiada
                return
            nr = f"akt-{self._nr}" if self.wynik.get("ok") else None
            self.kolejka.append(json.dumps({"typ": "teams_wynik", "id": m["id"], "nr": nr, **self.wynik}))

    def close(self):
        self.stop.set()

    def odpowiedzi(self) -> list[dict]:
        return [m for m in self.wyslane if m.get("typ") == "teams_odpowiedz"]

    def teksty(self, rozmowa: str = DM) -> list[str]:
        return [
            d["aktywnosc"].get("text", "")
            for d in self.do_teams
            if d["aktywnosc"] and d["rozmowa"].split(";")[0] == rozmowa and d["aktywnosc"].get("type") == "message"
        ]


def czekaj(warunek, s=3.0):
    koniec = time.time() + s
    while time.time() < koniec:
        if warunek():
            return True
        time.sleep(0.02)
    return False


def aktywnosc(id_: str, tekst: str, *, tenant: str = TENANT, autor: str = ANIA, typ: str = "message", **reszta) -> dict:
    return {
        "type": typ,
        "id": id_,
        "channelId": "msteams",
        "serviceUrl": SERWIS,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "from": {"id": autor, "name": "Ania Nowak"},
        "recipient": {"id": BOT, "name": "Kamil"},
        "conversation": {"id": DM, "conversationType": "personal", "tenantId": tenant},
        "channelData": {"tenant": {"id": tenant}},
        "text": tekst,
        **reszta,
    }


def od_teams(dane: dict, id_: str | None = None) -> str:
    m = {"typ": "wiadomosc", "od": "teams", "dane": json.dumps(dane)}
    if id_:
        m["id"] = id_
    return json.dumps(m)


def instalacja(kod: str, **reszta) -> dict:
    return {
        "typ": "instalacja",
        "jednorazowy": kod,
        "tenant": TENANT,
        "osoba": ANIA,
        "nazwa": "Ania Nowak",
        "bot": BOT,
        "tryb": "zespol",
        "aktywnosc": aktywnosc("p1", "Połącz ABCD-EFGH"),
        **reszta,
    }


@pytest.fixture
def centrala(tmp_path, monkeypatch):
    from openkamil.kanaly import teams_centrala

    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    monkeypatch.setattr(teams_centrala, "CZAS_WYSYLKI_S", 1.0)  # wątki po zamknięciu połączenia kończą się szybko
    ustawienia.cache_clear()
    migruj()
    zlecenia: list[str] = []
    utworzone = []

    def zrob(p: Przekaznik):
        from openkamil.kanaly.slack_centrala import SlackPrzezCentrale
        from openkamil.kanaly.teams_centrala import TeamsPrzezCentrale

        s = SlackPrzezCentrale(ustawienia(), polacz_ws=p)
        t = TeamsPrzezCentrale(ustawienia(), s, wykonawca=lambda z: (zlecenia.append(z.tekst), "Zrobione.")[1])
        utworzone.append((s, p))
        return s, t

    yield zrob, zlecenia
    for s, p in utworzone:
        czekaj(lambda p=p: not p.kolejka, 1.0)  # potwierdzenia wysyłek dochodzą przed zamknięciem połączenia
        time.sleep(0.05)
        p.close()
        s.zamknij()
    from openkamil.kanaly.teams import zarejestruj_kanal

    zarejestruj_kanal(None)
    ustawienia.cache_clear()


def polaczony(zrob, **reszta) -> tuple:
    p = Przekaznik()
    s, t = zrob(p)
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, **reszta)))
    assert czekaj(lambda: t.stan()["polaczony"] and len(p.teksty()) >= 2)
    return s, t, p


def test_przycisk_daje_adres_centrali_z_pokojem_komputera_i_jednorazowym_kodem(centrala):
    zrob, _ = centrala
    p = Przekaznik()
    s, t = zrob(p)
    adres = t.dodaj()
    u = urlsplit(adres)
    q = parse_qs(u.query)
    assert adres.startswith(ustawienia().centrala_url.rstrip("/") + "/teams/dodaj?")
    assert q["pokoj"] == [s.pokoj] and len(q["n"][0]) == 32
    assert t.stan()["czeka"] and not t.stan()["polaczony"]
    # Plik z kodem tylko dla właściciela, a połączenie z pokojem rusza od razu (to samo co dla Slacka).
    tylko_wlasciciel(ustawienia().katalog_danych / "teams_centrala.json")
    assert czekaj(lambda: p.adresy and "rola=komputer" in p.adresy[0])


def test_obca_instalacja_jest_odrzucana(centrala):
    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    t.dodaj()
    p.kolejka.append(od_teams(instalacja("f" * 32)))
    p.kolejka.append(od_teams(instalacja(parse_qs(urlsplit(t.dodaj()).query)["n"][0], tenant="inna-firma")))
    time.sleep(0.3)
    assert not t.stan()["polaczony"]
    assert p.do_teams == []


def test_polaczenie_kodem_potwierdza_wita_i_odpowiada_przez_centrale(centrala):
    nowosci.ustaw("pierwsze_zadanie", False)  # zwykłe powitanie, bez trzech zadań (test_teams_start.py)
    zrob, zlecenia = centrala
    _, t, p = polaczony(zrob)
    st = t.stan()
    assert st["nazwa"] == "Ania Nowak" and st["tryb"] == "zespol"
    assert (
        st["link_rozmowy"] == "https://teams.microsoft.com/l/chat/0/0?users=28%3A11111111-2222-3333-4444-555555555555"
    )
    teksty = p.teksty()
    assert teksty[0].startswith("Gotowe, połączyłem się z Twoim komputerem")
    assert "Kamil" in teksty[1]  # powitanie raz na osobę

    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("1001", "Zrób listę faktur")}))
    assert czekaj(lambda: "Zrobione." in p.teksty())
    assert zlecenia == ["Zrób listę faktur"]
    # Komputer nie zna adresu ani hasła bota: wysyła do pokoju samą rozmowę i treść.
    assert all(set(d) == {"metoda", "rozmowa", "nr", "aktywnosc"} for d in p.do_teams)
    assert not any("serviceUrl" in json.dumps(m) for m in p.wyslane if m.get("typ") == "teams")


W_POLSCE = {"locale": "en-US", "localTimezone": "Europe/Warsaw"}
W_USA = {"locale": "en-US", "localTimezone": "America/New_York"}


@pytest.mark.parametrize(
    ("tekst", "teams", "en"),
    [
        ("Connect ABCD-EFGH", {}, True),
        ("Connect ABCD-EFGH", W_POLSCE, True),  # kod ze strony po angielsku mówi więcej niż ustawienia programu
        ("Połącz ABCD-EFGH", W_USA, False),
        ("<at>Kamil</at> connect abcdefgh", {}, True),
    ],
)
@pytest.mark.parametrize("tryb", ["zespol", "osoba"])
def test_pierwsze_wiadomosci_po_polaczeniu_w_jezyku_osoby(centrala, tekst, teams, en, tryb):
    nowosci.ustaw("pierwsze_zadanie", False)  # zwykłe powitanie, bez trzech zadań (test_teams_start.py)
    zrob, _ = centrala
    _, _, p = polaczony(zrob, tryb=tryb, aktywnosc=aktywnosc("p1", tekst, **teams))
    polaczono, powitanie = p.teksty()[:2]
    if en:
        assert polaczono.startswith("Done, I’m connected to your computer.")
        assert ("already works for someone else" in polaczono) is (tryb == "osoba")
        assert powitanie.startswith("Hi, I’m Kamil") and "ask for your approval" in powitanie
        assert not re.search("[ąćęłńóśźż„]", polaczono + powitanie)
    else:
        assert polaczono.startswith("Gotowe, połączyłem się z Twoim komputerem.")
        assert powitanie.startswith("Cześć, jestem Kamil")


@pytest.mark.parametrize(
    ("tekst", "teams", "wstep"),
    [
        ("Połącz ABCD-EFGH", W_USA, "Cześć, Ania. Od czego zaczynamy?"),
        ("Connect ABCD-EFGH", W_POLSCE, "Hi Ania, where should we start?"),
    ],
)
def test_kto_polaczyl_dostaje_na_powitanie_trzy_zadania(centrala, monkeypatch, tekst, teams, wstep):
    from openkamil.kanaly.teams import START
    from openkamil.zespol import Zespol

    # Jak w działającej aplikacji: właścicielem w Teams jest osoba, która napisała „Połącz KOD”.
    monkeypatch.setattr(Zespol, "pracuje_dla", lambda self, kanal, zespol, osoba: osoba == ANIA)
    zrob, zlecenia = centrala
    _, _, p = polaczony(zrob, aktywnosc=aktywnosc("p1", tekst, **teams))
    karty = [d["aktywnosc"] for d in p.do_teams if (d.get("aktywnosc") or {}).get("attachments")]
    assert [k["summary"] for k in karty] == [wstep]
    assert json.dumps(karty).count(f'"verb": "{START}"') == 3 and zlecenia == []


@pytest.mark.parametrize(
    ("tekst", "reszta", "en"),
    [
        ("Can you check the invoices?", {"locale": "pl-PL"}, True),
        ("Sprawdź faktury", W_USA, False),
        ("ok", W_USA, True),
        ("ok", {"entities": [{"type": "clientInfo", "locale": "en-GB", "timezone": "Europe/London"}]}, True),
        ("ok", {"locale": "pl-PL"}, False),
        ("ok", W_POLSCE, None),
        ("ok", {}, None),
    ],
)
def test_jezyk_z_aktywnosci(tekst, reszta, en):
    from openkamil.kanaly import teams_jezyk

    assert teams_jezyk.z_aktywnosci(aktywnosc("1", tekst, **reszta)) is en


def test_cala_firma_z_przycisku_w_teams_zmienia_okno(centrala):
    zrob, _ = centrala
    _, t, p = polaczony(zrob, tryb="osoba")
    for tenant, tryb in [("inna-firma", "zespol"), (TENANT, "wszyscy")]:
        p.kolejka.append(od_teams({"typ": "laczenie_tryb", "tenant": tenant, "tryb": tryb}))
    time.sleep(0.2)
    assert t.stan()["tryb"] == "osoba"
    p.kolejka.append(od_teams({"typ": "laczenie_tryb", "tenant": TENANT, "tryb": "zespol"}))
    assert czekaj(lambda: t.stan()["tryb"] == "zespol")
    assert t.stan()["polaczony"] and t.stan()["nazwa"] == "Ania Nowak"


def test_klikniecie_po_rozlaczeniu_dostaje_odpowiedz_w_jezyku_osoby(centrala):
    zrob, _ = centrala
    _, _, p = polaczony(zrob)
    klik = aktywnosc("k3", "", tenant="inna-firma", typ="invoke", name="adaptiveCard/action", value={}, **W_USA)
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": klik}, id_="klik-3"))
    assert czekaj(lambda: p.odpowiedzi())
    assert json.loads(p.odpowiedzi()[0]["dane"])["value"].startswith("Kamil isn’t connected to a computer right now.")


def test_klikniecie_dostaje_odpowiedz_z_tym_samym_id(centrala):
    zrob, _ = centrala
    _, _, p = polaczony(zrob)
    klik = aktywnosc("k1", "", typ="invoke", name="adaptiveCard/action", value={"action": {"verb": "obcy.przycisk"}})
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": klik}, id_="klik-1"))
    assert czekaj(lambda: p.odpowiedzi())
    o = p.odpowiedzi()[0]
    assert o["id"] == "klik-1"
    assert json.loads(o["dane"]) == {
        "statusCode": 200,
        "type": "application/vnd.microsoft.activity.message",
        "value": "Tego przycisku już nie obsługuję.",
    }


def test_inna_organizacja_i_stare_wiadomosci_sa_pomijane(centrala):
    zrob, zlecenia = centrala
    _, _, p = polaczony(zrob)
    przed = len(p.do_teams)
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("2001", "Hej", tenant="inna-firma")}))
    stara = aktywnosc("2002", "Sprzed dwóch dni")
    stara["timestamp"] = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": stara}))
    klik = aktywnosc("k2", "", tenant="inna-firma", typ="invoke", name="adaptiveCard/action", value={})
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": klik}, id_="klik-2"))
    assert czekaj(lambda: p.odpowiedzi())
    assert "nie jest teraz połączony" in json.loads(p.odpowiedzi()[0]["dane"])["value"]
    time.sleep(0.2)
    assert zlecenia == [] and len(p.do_teams) == przed


def test_blad_teams_i_brak_polaczenia_to_blad_wysylki(centrala):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    p.wynik = {"ok": False, "kod": 403}
    with pytest.raises(BladTeams) as e:
        t.do_teams("wyslij", DM, {"type": "message", "text": "x"})
    assert e.value.kod == 403
    assert not moglo_dojsc(e.value)
    p.wynik = None  # centrala milczy: wiadomość mogła już pójść
    with pytest.raises(BladTeams) as e:
        t.do_teams("wyslij", DM, {"type": "message", "text": "x"})
    assert moglo_dojsc(e.value)
    p.close()
    assert czekaj(lambda: not p.polaczony.is_set())
    with pytest.raises(BrakLacza):
        t.do_teams("wyslij", DM, {"type": "message", "text": "x"})


def test_odlaczenie_slacka_nie_zrywa_teams(centrala):
    zrob, _ = centrala
    s, t, p = polaczony(zrob)
    s.odlacz()
    time.sleep(0.1)
    assert p.polaczony.is_set() and not p.stop.is_set()
    assert t.stan()["przekaznik"]


def test_usuniecie_kamila_przez_wlasciciela_odlacza_teams(centrala):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    p.kolejka.append(
        od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("u1", "", typ="installationUpdate", action="remove")})
    )
    assert czekaj(lambda: not t.stan()["polaczony"])


def test_po_restarcie_teams_dziala_z_zapisanej_instalacji(centrala):
    zrob, zlecenia = centrala
    _, t, p = polaczony(zrob)
    p.close()
    p2 = Przekaznik()
    _, t2 = zrob(p2)
    assert t2.start() is True
    assert czekaj(lambda: p2.polaczony.is_set())
    assert p2.adresy[0] == p.adresy[0]  # ten sam pokój w przekaźniku co przed restartem
    p2.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("3001", "Policz faktury")}))
    assert czekaj(lambda: "Zrobione." in p2.teksty())
    assert zlecenia == ["Policz faktury"]


def test_bez_instalacji_i_kodu_start_nie_laczy(centrala):
    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    assert t.start() is False
    time.sleep(0.1)
    assert p.adresy == []


def test_api_teams_przycisk_stan_i_odlaczenie(centrala, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil.app import api
    from openkamil.kanaly import teams_centrala

    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    monkeypatch.setattr(teams_centrala, "_teams", t)
    k = TestClient(api, base_url="http://localhost", client=("127.0.0.1", 50000))
    st = k.get("/ai/teams").json()
    assert st["polaczony"] is False and st["czeka"] is False
    assert k.post("/ai/teams/dodaj").status_code == 403  # bez nagłówka okna aplikacji nikt obcy nie zacznie łączenia
    r = k.post("/ai/teams/dodaj", headers={"X-OpenKamil": "1"})
    assert r.status_code == 200 and "/teams/dodaj?pokoj=" in r.json()["adres"]
    assert k.get("/ai/teams").json()["czeka"] is True
    kod = parse_qs(urlsplit(r.json()["adres"]).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod)))
    assert czekaj(lambda: k.get("/ai/teams").json()["polaczony"])
    st = k.get("/ai/teams").json()
    assert st == {
        "polaczony": True,
        "czeka": False,
        "laczenie": "gotowe",
        "nazwa": "Ania Nowak",
        "tryb": "zespol",
        "link_rozmowy": "https://teams.microsoft.com/l/chat/0/0?users=28%3A11111111-2222-3333-4444-555555555555",
        "przekaznik": st["przekaznik"],
        "problem": None,
    }
    st = k.delete("/ai/teams", headers={"X-OpenKamil": "1"}).json()
    assert st["polaczony"] is False and t._instalacja() is None
    assert czekaj(lambda: p.do_teams[-1]["metoda"] == "zwolnij")


# --- odłączenie na tym komputerze zwalnia trasę w centrali -----------------------------------------------------------------
@pytest.fixture
def szybko(monkeypatch):
    from openkamil.kanaly import teams_centrala

    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.05,))
    monkeypatch.setattr(teams_centrala, "CZAS_WYSYLKI_S", 0.1)


def metody(p) -> list[str]:
    return [d["metoda"] for d in p.do_teams]


def oddane(t) -> bool:
    """Centrala wie, a na tym komputerze nic już nie czeka."""
    return czekaj(lambda: "zwolnij" not in t._dane and not t._zwalnia)


def test_odlaczenie_w_aplikacji_zwalnia_trase_i_nie_wysyla_niczego_o_osobie(centrala):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    t.odlacz()
    assert not t.stan()["polaczony"] and oddane(t)
    (prosba,) = [d for d in p.do_teams if d["metoda"] == "zwolnij"]
    assert prosba == {"metoda": "zwolnij", "rozmowa": "", "nr": None, "aktywnosc": None}  # pokój wynika z połączenia
    assert not t._potrzebny()
    t.odlacz()  # nic nie jest połączone, więc centrala nie ma o czym wiedzieć
    time.sleep(0.1)
    assert metody(p).count("zwolnij") == 1


def test_odlaczenie_bez_internetu_konczy_sie_po_powrocie_polaczenia(centrala, szybko, monkeypatch):
    zrob, _ = centrala
    s, t, p = polaczony(zrob)
    wyslij = s.wyslij_ws
    monkeypatch.setattr(s, "wyslij_ws", lambda m: False)
    t.odlacz()
    time.sleep(0.2)
    assert not t.stan()["polaczony"] and t._potrzebny() and "zwolnij" not in metody(p)
    monkeypatch.setattr(s, "wyslij_ws", wyslij)
    assert oddane(t) and metody(p).count("zwolnij") == 1


def test_odlaczenie_niedokonczone_przed_zamknieciem_aplikacji_konczy_sie_po_starcie(centrala, szybko, monkeypatch):
    zrob, _ = centrala
    s, t, p = polaczony(zrob)
    monkeypatch.setattr(s, "wyslij_ws", lambda m: False)
    t.odlacz()
    p2 = Przekaznik()
    _, t2 = zrob(p2)
    assert t2.start() is False  # Teams nie jest połączone, ale prośba idzie
    assert oddane(t2) and metody(p2) == ["zwolnij"]
    assert p2.adresy[0] == p.adresy[0]
    t._dane.pop("zwolnij")  # „stary proces” już nie działa


@pytest.mark.parametrize("wynik", [None, {"ok": False, "kod": 503}])
def test_centrala_nie_odpowiada_wiec_odlaczenie_jest_ponawiane(centrala, szybko, wynik):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    p.wynik = wynik
    t.odlacz()
    assert czekaj(lambda: metody(p).count("zwolnij") >= 2) and t._dane["zwolnij"]
    p.wynik = {"ok": True, "kod": 200}
    assert oddane(t)


def test_starsza_centrala_nie_zna_zwolnij_wiec_nie_ponawiamy(centrala, szybko):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    p.wynik = {"ok": False, "kod": 403}
    t.odlacz()
    assert oddane(t)
    time.sleep(0.2)
    assert metody(p).count("zwolnij") == 1 and not t.stan()["polaczony"]


def test_nowe_polaczenie_wyprzedza_zalegle_odlaczenie(centrala, monkeypatch):
    """Odłączone bez internetu i połączone od nowa: „zwolnij” wysłane po przyjęciu zdjęłoby nową trasę."""
    from openkamil.kanaly import teams_centrala

    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.5,))
    zrob, _ = centrala
    s, t, p = polaczony(zrob)
    wyslij = s.wyslij_ws
    monkeypatch.setattr(s, "wyslij_ws", lambda m: False)
    t.odlacz()
    time.sleep(0.1)
    monkeypatch.setattr(s, "wyslij_ws", wyslij)
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, droga="kod")))
    assert czekaj(lambda: t.stan()["polaczony"], 0.4)
    assert oddane(t)
    time.sleep(0.6)
    assert "przyjeto" in metody(p) and "zwolnij" not in metody(p) and t.stan()["polaczony"]


def przerwane_przyjecie(t, p, **reszta):
    """Człowiek przerywa łączenie, gdy „przyjęte” poszło do centrali, a odpowiedzi jeszcze nie ma."""
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.do_teams.clear()
    p.wynik = None
    p.kolejka.append(od_teams(instalacja(kod, droga="kod", **reszta)))
    assert czekaj(lambda: "przyjeto" in metody(p))
    t.przerwij()
    p.wynik = {"ok": True, "kod": 200}


def test_przerwane_laczenie_ktore_centrala_mogla_zapisac_zwalnia_trase(centrala, szybko):
    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    przerwane_przyjecie(t, p)
    assert czekaj(lambda: metody(p) == ["przyjeto", "zwolnij"]) and oddane(t)
    assert not t.stan()["polaczony"]


def test_przerwane_laczenie_nowej_osoby_nie_udaje_dawnego_polaczenia_a_tej_samej_je_zostawia(centrala, szybko):
    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    przerwane_przyjecie(t, p)
    time.sleep(0.3)
    assert t.stan()["polaczony"] and metody(p) == ["przyjeto"]
    a = aktywnosc("p2", "Połącz ABCD-EFGH", autor="29:ola")
    przerwane_przyjecie(t, p, osoba="29:ola", aktywnosc=a)
    assert czekaj(lambda: metody(p) == ["przyjeto", "zwolnij"]) and oddane(t)
    assert not t.stan()["polaczony"]  # „przyjęte” zastąpiło w centrali trasę Ani


def test_dawna_niepewna_proba_nie_zdejmuje_nowszego_polaczenia_innej_osoby(centrala, szybko, monkeypatch):
    """Pierwsza próba (Ania) bez odpowiedzi czeka na ponowienie, a człowiek łączy już inne konto Teams (Ola)."""
    from openkamil.kanaly import teams_centrala

    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (1.0,))
    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    p.wynik = None
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, droga="kod")))
    assert czekaj(lambda: "przyjeto" in metody(p))
    time.sleep(0.3)  # minął czas na odpowiedź, wątek Ani śpi
    p.wynik = {"ok": True, "kod": 200}
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    a = aktywnosc("p2", "Połącz ABCD-EFGH", autor="29:ola")
    p.kolejka.append(od_teams(instalacja(kod, droga="kod", osoba="29:ola", aktywnosc=a)))
    assert czekaj(lambda: t.stan()["polaczony"], 0.5)
    time.sleep(1.2)  # wątek Ani się budzi
    assert t.stan()["polaczony"] and t.tozsamosc()[1] == "29:ola" and "zwolnij" not in metody(p)


def test_dawna_niepewna_proba_nie_wchodzi_miedzy_potwierdzenie_a_zapis_nowszego(centrala, szybko, monkeypatch):
    """Ta sama osoba łączy od nowa. Dawna próba budzi się, gdy centrala już potwierdziła nową, a aplikacja jej nie zapisała."""
    from openkamil.kanaly import teams_centrala

    monkeypatch.setattr(teams_centrala, "PONOW_PRZYJECIE_S", (0.4,))
    zrob, _ = centrala
    p = Przekaznik()
    _, t = zrob(p)
    p.wynik = None
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, droga="kod")))
    assert czekaj(lambda: "przyjeto" in metody(p))
    time.sleep(0.3)  # minął czas na odpowiedź, wątek dawnej próby śpi

    w_centrali = t._zapisz_w_centrali

    def wolny_zapis(*a):
        wynik = w_centrali(*a)
        time.sleep(0.4)
        return wynik

    monkeypatch.setattr(t, "_zapisz_w_centrali", wolny_zapis)
    monkeypatch.setattr(teams_centrala, "CZAS_WYSYLKI_S", 3.0)
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, droga="kod")))
    assert czekaj(lambda: metody(p).count("przyjeto") == 2)
    time.sleep(0.5)  # dawna próba już się obudziła i czeka na swoją kolej do centrali
    p.wynik = {"ok": True, "kod": 200}
    p.kolejka.append(json.dumps({"typ": "teams_wynik", "id": p.wyslane[-1]["id"], "nr": None, **p.wynik}))
    assert czekaj(lambda: t.stan()["polaczony"])
    time.sleep(0.3)
    assert t.stan()["polaczony"] and "zwolnij" not in metody(p)


def test_wiadomosc_do_odlaczonego_komputera_zwalnia_trase_z_czasow_starszej_wersji(centrala):
    zrob, zlecenia = centrala
    _, t, p = polaczony(zrob)
    t._dane.pop("instalacja")  # tak odłączała się starsza aplikacja
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("4001", "cześć")}))
    assert czekaj(lambda: metody(p).count("zwolnij") == 1) and oddane(t)
    t.zacznij()  # łączenie właśnie trwa: wiadomość sprzed niego go nie psuje
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("4002", "cześć")}))
    time.sleep(0.2)
    assert metody(p).count("zwolnij") == 1 and zlecenia == []


def test_usun_moje_dane_odlacza_teams_takze_w_centrali(centrala, monkeypatch):
    from openkamil import dane_osoby
    from openkamil.kanaly import teams_centrala

    zrob, _ = centrala
    _, t, p = polaczony(zrob)
    monkeypatch.setattr(teams_centrala, "_teams", t)
    u = dane_osoby.Usuniete()
    dane_osoby._odlacz_polaczenia(u)
    assert "Microsoft Teams" not in u.nie_udalo_sie and not t.stan()["polaczony"]
    assert oddane(t) and metody(p).count("zwolnij") == 1
    ile = u.polaczenia
    dane_osoby._odlacz_polaczenia(u)
    assert u.polaczenia == ile + 1  # drugi raz liczy się tylko e-mail jako kanał


def test_prosba_z_kolejki_przekaznika_sprzed_kilku_dni_nie_jest_pomijana(centrala):
    zrob, zlecenia = centrala
    _, _, p = polaczony(zrob)
    napisana = datetime.now(UTC) - timedelta(days=10)
    a = aktywnosc("3101", "Zrób listę faktur", timestamp=napisana.isoformat().replace("+00:00", "Z"))
    m = json.loads(od_teams({"typ": "aktywnosc", "aktywnosc": a}))
    p.kolejka.append(json.dumps(m))  # bez z_kolejki: stare, pomijane
    p.kolejka.append(json.dumps({**m, "z_kolejki": True}))
    assert czekaj(lambda: any(t.endswith("Zrobione.") for t in p.teksty()))
    assert zlecenia == ["Zrób listę faktur"]
    (odpowiedz,) = [t for t in p.teksty() if t.endswith("Zrobione.")]
    assert "Kamil był wyłączony od" in odpowiedz


def test_api_teams_nie_istnieje_na_serwerze_hostingu(centrala, monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("OPENKAMIL_BRAMA_SEKRET", "x" * 40)
    ustawienia.cache_clear()
    from openkamil.ai.api import _teams_u_siebie

    with pytest.raises(HTTPException) as e:
        _teams_u_siebie()
    assert e.value.status_code == 404


def test_wiadomosc_ktora_czekala_w_przekazniku_dostaje_dopisek_o_spoznieniu(centrala):
    from openkamil.rozmowa import spoznienie

    zrob, zlecenia = centrala
    _, _, p = polaczony(zrob)
    napisana = datetime.now(UTC) - timedelta(hours=3)
    wylaczony_ms = int((napisana - timedelta(minutes=10)).timestamp() * 1000)
    a = aktywnosc("3001", "Zrób listę faktur", timestamp=napisana.isoformat().replace("+00:00", "Z"))
    p.kolejka.append(
        json.dumps({**json.loads(od_teams({"typ": "aktywnosc", "aktywnosc": a})), "wylaczony_od": wylaczony_ms})
    )
    dopisek = spoznienie.dopisek_odpowiedzi(wylaczony_ms / 1000)
    assert czekaj(lambda: any(t.endswith("Zrobione.") for t in p.teksty()))
    assert zlecenia == ["Zrób listę faktur"]
    (odpowiedz,) = [t for t in p.teksty() if t.endswith("Zrobione.")]
    assert odpowiedz.startswith(dopisek) and "Kamil był wyłączony od" in odpowiedz

    # Na czas (sekundy): bez dopisku.
    p.kolejka.append(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("3002", "A teraz?")}))
    assert czekaj(lambda: p.teksty()[-1] == "Zrobione.")


def test_zadanie_sprzed_polaczenia_rusza_bez_powitania_i_bez_dopisku_o_spoznieniu(centrala, monkeypatch):
    from openkamil.kanaly import teams_centrala

    zrob, zlecenia = centrala
    noty, prawdziwe = [], teams_centrala.obsluz
    monkeypatch.setattr(teams_centrala, "obsluz", lambda *a: (noty.append(a[4]), prawdziwe(*a))[1])
    p = Przekaznik()
    _, t = zrob(p)
    kod = parse_qs(urlsplit(t.dodaj()).query)["n"][0]
    p.kolejka.append(od_teams(instalacja(kod, zadanie=True)))
    assert czekaj(lambda: t.stan()["polaczony"] and len(p.teksty()) >= 1)
    godziny_temu = int((datetime.now(UTC) - timedelta(hours=3)).timestamp() * 1000)
    a = {k: v for k, v in aktywnosc("4001", "Zrób listę faktur").items() if k != "timestamp"}
    m = json.loads(od_teams({"typ": "aktywnosc", "aktywnosc": a, "czekala_od": godziny_temu}))
    p.kolejka.append(json.dumps({**m, "z_kolejki": True}))
    assert czekaj(lambda: p.teksty()[-1] == "Zrobione.")
    assert len(p.teksty()) == 2 and zlecenia == ["Zrób listę faktur"]  # połączenie i wynik, bez „Czym się zajmujesz?”
    assert noty[0].startswith("Prośba czekała na podłączenie od ")


def test_zdarzenia_z_teams_sa_potwierdzone_i_dzialaja_raz(centrala):
    zrob, zlecenia = centrala
    _, _, p = polaczony(zrob)

    def z_numerem(surowa: str, nr: str) -> str:
        return json.dumps({**json.loads(surowa), "nr": nr})

    m = z_numerem(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("m1", "policz")}), "t1")
    p.kolejka += [m, m]
    assert czekaj(lambda: [x["nr"] for x in p.wyslane if x["typ"] == "odebrane"] == ["t1", "t1"])
    assert czekaj(lambda: "Zrobione." in p.teksty())
    assert zlecenia == ["policz"]


def test_teams_ktore_jeszcze_nie_wstalo_zostawia_zdarzenie_w_przekazniku(centrala):
    from openkamil.kanaly.slack_centrala import SlackPrzezCentrale

    s, wyslane = SlackPrzezCentrale(ustawienia()), []
    s._wyslij_ws = s._odebrane_teams._wyslij = wyslane.append
    m = json.loads(od_teams({"typ": "aktywnosc", "aktywnosc": aktywnosc("m1", "policz")}))
    s._odbierz(json.dumps({**m, "nr": "t1"}))
    assert wyslane == []


@pytest.fixture
def kolejka():
    utworzone = []

    def nowa():
        k = kol.KolejkaZlecen(naraz=2)
        kol._ustaw(k)
        utworzone.append(k)
        return k

    yield nowa
    for k in utworzone:
        k.zatrzymaj()
        czekaj(lambda k=k: not k.w_toku(), 5.0)
    kol._ustaw(None)


def w_kolejce(zrodlo: str, tekst: str, nr: str, **pola) -> int:
    """Zlecenie z Teams zapisane w bazie, którego nikt w tym procesie jeszcze nie przyjął."""
    with sesja() as s:
        w = ZlecenieWKolejce(
            stan="czeka",
            zrodlo=zrodlo,
            kanal="teams",
            zespol=TENANT,
            rozmowa=DM,
            watek=nr,
            wiadomosc=nr,
            zlecajacy=ANIA,
            dane=json.dumps({"wiadomosc": nr, "tekst": tekst, "prywatna": True, **pola}),
            proby=0,
        )
        s.add(w)
        s.flush()
        return w.id


def stan_zlecenia(id_: int) -> str:
    with sesja() as s:
        return s.get(ZlecenieWKolejce, id_).stan


def test_dalszy_ciag_po_zatwierdzeniu_karty_rusza_w_teams(centrala, kolejka):
    zrob, zlecenia = centrala
    kolejka().start()
    _, _, p = polaczony(zrob)
    id_ = w_kolejce("karta", "Wyczyść folder i sprawdź", "4001", nota="Człowiek kliknął „Zatwierdź”.")
    assert czekaj(lambda: stan_zlecenia(id_) == "gotowe", 10.0), stan_zlecenia(id_)
    assert zlecenia == ["Wyczyść folder i sprawdź"] and "Zrobione." in p.teksty()


def test_zlecenie_z_teams_sprzed_restartu_rusza_po_nim(centrala, kolejka):
    zrob, zlecenia = centrala
    s, _, p = polaczony(zrob)
    p.close()
    s.zamknij()
    id_ = w_kolejce("rozmowa", "Policz faktury", "4002")

    # Nowy proces: ta sama baza i to samo połączenie z Teams, nikt jeszcze nic nie napisał.
    kolejka().start()
    p2 = Przekaznik()
    _, t2 = zrob(p2)
    assert t2.start() is True
    assert czekaj(lambda: stan_zlecenia(id_) == "gotowe", 10.0), stan_zlecenia(id_)
    assert zlecenia == ["Policz faktury"]
    assert czekaj(lambda: any(x.endswith("Zrobione.") for x in p2.teksty())), p2.teksty()
