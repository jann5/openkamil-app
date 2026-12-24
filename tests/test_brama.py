"""Bramka hostingu: sesja gościa, kontener na osobę, limity i sprzątanie (na atrapie Dockera, bez sieci)."""

import hashlib
import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from openkamil import brama as brama_mod
from openkamil import config
from openkamil.ai.api import router
from openkamil.brama import CIASTKO, Brama, UstawieniaBramy, utworz_brame

ORIGIN = "https://podglad.example.test"
W = {"x-openkamil-brama": "sekret-workera", "x-gosc-ip": "203.0.113.7"}


class AtrapaDockera:
    def __init__(self):
        self.k: dict[str, dict] = {}
        self.usuniete: list[str] = []

    def stan(self, n):
        k = self.k.get(n)
        return None if k is None else {"State": {"Running": k["State"] == "running", "FinishedAt": k.get("koniec", "")}}

    def utworz(self, n, konf):
        self.k[n] = {"Names": ["/" + n], "State": "created", "Created": int(time.time()), "konf": konf}

    def uruchom(self, n):
        self.k[n]["State"] = "running"

    def zatrzymaj(self, n):
        self.k[n]["State"] = "exited"

    def usun(self, n):
        self.k.pop(n, None)
        self.usuniete.append(n)

    def lista(self):
        return list(self.k.values())


class BramaTestowa(Brama):
    """Zamiast sieci Dockera: zapisuje, co poszłoby do kontenera osoby."""

    def _czekaj_na_zdrowie(self, n, limit_s=30):
        return None

    def przekaz(self, gid, metoda, sciezka, naglowki, cialo):
        h = {k: v for k, v in naglowki.items() if k in ("content-type", "x-openkamil")}
        h["X-OpenKamil-Brama"] = self.sekret_kontenera(gid)
        self.przekazane.append((gid, metoda, sciezka, h, cialo))
        return 200, b'{"ok": true}', "application/json"


def zbuduj(**kw):
    u = UstawieniaBramy(
        sekret_workera=SecretStr("sekret-workera"), sekret=SecretStr("sekret-bramy"), origin=ORIGIN, **kw
    )
    d = AtrapaDockera()
    b = BramaTestowa(u, d)
    b.przekazane = []
    return TestClient(utworz_brame(b), base_url="https://brama.example.test"), b, d


def test_bez_sekretu_workera_nic_nie_przechodzi():
    c, b, d = zbuduj()
    assert c.get("/ai").status_code == 403
    assert c.get("/ai", headers={"x-openkamil-brama": "zly"}).status_code == 403
    assert d.k == {} and b.przekazane == []


def test_obca_strona_odrzucona():
    c, b, d = zbuduj()
    assert c.get("/ai", headers={**W, "origin": "https://obca.example"}).status_code == 403
    assert d.k == {}


def test_nowy_gosc_dostaje_ciasteczko_i_wlasny_kontener():
    c, b, d = zbuduj()
    r = c.get("/ai", headers={**W, "origin": ORIGIN})
    assert r.status_code == 200, r.text
    tok = r.cookies.get(CIASTKO)
    assert tok and len(tok) >= 40
    ciastko = r.headers["set-cookie"].lower()
    assert "httponly" in ciastko and "secure" in ciastko and "samesite=lax" in ciastko and "path=/ai" in ciastko
    assert len(d.k) == 1
    (nazwa, k), *_ = d.k.items()
    assert nazwa == "ok-gosc-" + b.id_goscia(tok) and k["State"] == "running"
    konf = k["konf"]
    assert (
        "OPENKAMIL_KONTENER_DEDYKOWANY=true" in konf["Env"] and "OPENKAMIL_TRYB_DOSTAWCOW=kamil_hosted" in konf["Env"]
    )
    hc = konf["HostConfig"]
    assert hc["ReadonlyRootfs"] and hc["CapDrop"] == ["ALL"] and hc["Memory"] > 0 and hc["PidsLimit"] == 256
    assert hc["Mounts"][0]["Source"] == nazwa  # własny wolumin: logowanie tej osoby nie miesza się z innymi

    # ten sam gość: ten sam kontener; ciasteczko nie trafia do kontenera, sekret kontenera tak
    c.post("/ai/claude/logowanie", headers={**W, "x-openkamil": "1"})
    assert len(d.k) == 1
    gid, metoda, sciezka, h, _ = b.przekazane[-1]
    assert (metoda, sciezka) == ("POST", "/ai/claude/logowanie")
    assert "cookie" not in {x.lower() for x in h} and "x-openkamil-brama" not in h
    assert h["X-OpenKamil-Brama"] == b.sekret_kontenera(gid) and h["x-openkamil"] == "1"


def test_dwoch_gosci_to_dwa_kontenery_z_roznymi_sekretami():
    c1, b, d = zbuduj()
    c1.get("/ai", headers=W)
    c2 = TestClient(c1.app, base_url="https://brama.example.test")
    c2.get("/ai", headers=W)
    assert len(d.k) == 2
    g1, g2 = {p[0] for p in b.przekazane}
    assert b.sekret_kontenera(g1) != b.sekret_kontenera(g2)


def test_zmiana_bez_sesji_odrzucona_i_falszywe_ciasteczko_nie_daje_cudzego_kontenera():
    c, b, d = zbuduj()
    assert c.post("/ai/claude/logowanie", headers={**W, "x-openkamil": "1"}).status_code == 409
    assert d.k == {}
    c.cookies.set(CIASTKO, "krotkie")
    r = c.get("/ai", headers=W)
    assert r.cookies.get(CIASTKO) not in (None, "krotkie")  # niepoprawne ciasteczko = nowa sesja, nie cudza


def test_zapytanie_i_cialo_przechodza():
    c, b, d = zbuduj()
    c.get("/ai", headers=W)
    c.post("/ai/claude/kod?konto=firma", headers={**W, "x-openkamil": "1"}, json={"kod": "abc"})
    _, _, sciezka, h, cialo = b.przekazane[-1]
    assert (
        sciezka == "/ai/claude/kod?konto=firma"
        and cialo == b'{"kod":"abc"}'
        and h["content-type"] == "application/json"
    )


def test_limit_uruchomionych_i_nowych_z_jednego_adresu():
    c, b, d = zbuduj(max_uruchomionych=2, nowych_na_ip_na_godzine=10)
    for _ in range(2):
        TestClient(c.app, base_url="https://brama.example.test").get("/ai", headers=W)
    r = TestClient(c.app, base_url="https://brama.example.test").get("/ai", headers=W)
    assert r.status_code == 503 and "komplet" in r.json()["detail"]

    c, b, d = zbuduj(nowych_na_ip_na_godzine=2)
    kody = [
        TestClient(c.app, base_url="https://brama.example.test").get("/ai", headers=W).status_code for _ in range(3)
    ]
    assert kody == [200, 200, 429]
    inny = {**W, "x-gosc-ip": "198.51.100.1"}
    assert TestClient(c.app, base_url="https://brama.example.test").get("/ai", headers=inny).status_code == 200


def test_zatrzymany_kontener_wstaje_przy_powrocie():
    c, b, d = zbuduj()
    c.get("/ai", headers=W)
    (n,) = d.k
    d.zatrzymaj(n)
    assert c.get("/ai", headers=W).status_code == 200
    assert d.k[n]["State"] == "running" and len(d.k) == 1


def test_sprzatanie_zatrzymuje_bezczynne_i_usuwa_stare():
    c, b, d = zbuduj(bezczynny_stop_s=60, bezczynny_usun_s=3600)
    c.get("/ai", headers=W)
    (n,) = d.k
    gid = n.removeprefix("ok-gosc-")
    b.ostatnio[gid] = time.time() - 120
    b.sprzataj()
    assert d.k[n]["State"] == "exited"
    b.sprzataj()
    assert n in d.k  # zatrzymany, ale logowanie zostaje
    b.ostatnio[gid] = time.time() - 7200
    b.sprzataj()
    assert n not in d.k and d.usuniete == [n]


# --- API osoby za bramką ------------------------------------------------------------------------------------------


@pytest.fixture
def api_za_brama(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_BRAMA_SEKRET", "sekret-kontenera")
    config.ustawienia.cache_clear()
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app, base_url="http://ok-gosc-abc:8000", client=("172.18.0.2", 40000))
    config.ustawienia.cache_clear()


def test_api_osoby_tylko_z_sekretem_bramy(api_za_brama):
    c = api_za_brama
    assert c.get("/ai/claude/status").status_code == 403
    assert c.get("/ai/claude/status", headers={"X-OpenKamil-Brama": "zly"}).status_code == 403
    r = c.delete("/ai/claude/logowanie", headers={"X-OpenKamil-Brama": "sekret-kontenera"})
    assert r.status_code == 403 and "X-OpenKamil" in r.text  # zmiana nadal wymaga nagłówka aplikacji


def test_bez_sekretu_bramy_api_dalej_tylko_lokalne(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_BRAMA_SEKRET", raising=False)
    config.ustawienia.cache_clear()
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app, base_url="http://ok-gosc-abc:8000", client=("172.18.0.2", 40000))
    r = c.get("/ai/claude/status", headers={"X-OpenKamil-Brama": "cokolwiek"})
    assert r.status_code == 403
    config.ustawienia.cache_clear()


def test_kody_dostepu_tylko_dla_zespolu():
    c, b, d = zbuduj(kody_dostepu=SecretStr("kod-zespolu-1, kod-zespolu-2"))
    r = c.get("/ai", headers=W)
    assert r.status_code == 403 and "zespołu" in r.json()["detail"] and d.k == {}
    assert c.get("/ai/wejdz?kod=zly", headers=W, follow_redirects=False).status_code == 403
    assert c.get("/ai/wejdz?kod=kod-zespolu-2", follow_redirects=False).status_code == 403  # bez sekretu Workera
    r = c.get("/ai/wejdz?kod=kod-zespolu-2", headers=W, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == ORIGIN + "/start/"
    assert "httponly" in r.headers["set-cookie"].lower() and "path=/ai" in r.headers["set-cookie"].lower()
    assert c.get("/ai", headers=W).status_code == 200 and len(d.k) == 1


def test_bez_kodow_dostep_otwarty():
    c, b, d = zbuduj()
    assert c.get("/ai/wejdz?kod=cokolwiek", headers=W, follow_redirects=False).status_code == 403
    assert c.get("/ai", headers=W).status_code == 200


# --- przekaźnik logowania „serwer z aplikacją” ------------------------------------------------------------------------
BILET = "B" * 43


class BramaZBiletem(BramaTestowa):
    def przekaz(self, gid, metoda, sciezka, naglowki, cialo):
        super().przekaz(gid, metoda, sciezka, naglowki, cialo)
        if sciezka.startswith("/ai/chatgpt/logowanie"):
            return 200, json.dumps({"bilet": BILET, "adres": "https://auth.example.test/"}).encode(), "application/json"
        return 200, b'{"ok": true}', "application/json"


def zbuduj_z_biletem(**kw):
    u = UstawieniaBramy(
        sekret_workera=SecretStr("sekret-workera"), sekret=SecretStr("sekret-bramy"), origin=ORIGIN, **kw
    )
    d = AtrapaDockera()
    b = BramaZBiletem(u, d)
    b.przekazane = []
    return TestClient(utworz_brame(b), base_url="https://brama.example.test"), b, d


def test_przekaznik_trafia_do_kontenera_osoby_po_bilecie_bez_ciasteczek():
    c, b, d = zbuduj_z_biletem(kody_dostepu=SecretStr("kod-zespolu"))
    c.get("/ai/wejdz?kod=kod-zespolu", headers=W, follow_redirects=False)
    c.get("/ai", headers=W)
    c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers={**W, "x-openkamil": "1"})
    gid = b.przekazane[-1][0]
    assert list(b.bilety) == [hashlib.sha256(BILET.encode()).hexdigest()]  # bramka trzyma tylko skrót biletu

    aplikacja = TestClient(c.app, base_url="https://brama.example.test")  # bez ciasteczek gościa i kodu dostępu
    r = aplikacja.get(f"/ai/przekaznik/{BILET}", headers=W)
    assert r.status_code == 200 and "set-cookie" not in r.headers
    g, metoda, sciezka, h, _ = b.przekazane[-1]
    assert (g, metoda, sciezka) == (gid, "GET", f"/ai/przekaznik/{BILET}") and h["X-OpenKamil-Brama"]
    r = aplikacja.post(
        f"/ai/przekaznik/{BILET}", headers={**W, "x-openkamil": "1"}, json={"zapytanie": "code=x&state=y"}
    )
    assert r.status_code == 200 and b.przekazane[-1][:3] == (gid, "POST", f"/ai/przekaznik/{BILET}")
    assert b.bilety == {}  # powrót przechodzi raz
    assert aplikacja.post(f"/ai/przekaznik/{BILET}", headers={**W, "x-openkamil": "1"}, json={}).status_code == 404


def test_przekaznik_odrzuca_bez_workera_obce_strony_i_nieznane_bilety():
    c, b, d = zbuduj_z_biletem()
    c.get("/ai", headers=W)
    c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers={**W, "x-openkamil": "1"})
    n = len(b.przekazane)
    assert c.get(f"/ai/przekaznik/{BILET}").status_code == 403
    assert c.get(f"/ai/przekaznik/{BILET}", headers={**W, "origin": "https://obca.example"}).status_code == 403
    assert c.get("/ai/przekaznik/" + "C" * 43, headers=W).status_code == 404
    assert c.get("/ai/przekaznik/krotki", headers=W).status_code == 404
    assert len(b.przekazane) == n  # nic nie poszło do kontenera


def test_przekaznik_po_zatrzymaniu_kontenera_i_po_terminie(monkeypatch):
    c, b, d = zbuduj_z_biletem()
    c.get("/ai", headers=W)
    c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers={**W, "x-openkamil": "1"})
    gid = b.przekazane[-1][0]
    d.zatrzymaj(b.nazwa(gid))
    assert c.get(f"/ai/przekaznik/{BILET}", headers=W).status_code == 410
    d.uruchom(b.nazwa(gid))
    teraz = time.time()
    monkeypatch.setattr(brama_mod.time, "time", lambda: teraz + brama_mod.BILET_S + 1)
    assert c.get(f"/ai/przekaznik/{BILET}", headers=W).status_code == 404
