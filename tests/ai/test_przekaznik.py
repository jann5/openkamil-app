"""Przekaźnik logowania „serwer z aplikacją”: bilet, odbiór przez aplikację i powrót code+state do CLI tej sesji."""

import logging
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from test_api import H, zbuduj

from openkamil.ai import logowanie

TAJNY = "KOD-Z-POWROTU-SEKRETNY-0987654321"


def _powrot(adres, code="GOOD", state=None):
    q = parse_qs(urlsplit(adres).query)
    return f"code={code}&state={state or q['state'][0]}&scope=openid"


@pytest.fixture
def serwer():
    c, u, store = zbuduj(tryb="kamil_hosted", kontener=True)
    yield c, u, store
    u.zamknij()


@pytest.mark.parametrize(("dostawca", "host"), [("chatgpt", "127.0.0.1")])
def test_aplikacja_loguje_bez_kodu_i_bez_wklejania(serwer, dostawca, host, caplog):
    caplog.set_level(logging.DEBUG)
    c, u, _ = serwer
    s = c.post(f"/ai/{dostawca}/logowanie?metoda=aplikacja", headers=H).json()
    assert s["metoda"] == "aplikacja" and s["wklej"] is None and s["wymaga_kodu"] is False and s["bilet"]
    assert c.get(f"/ai/{dostawca}/status").json()["aplikacja_odebrala"] is False

    info = c.get(f"/ai/przekaznik/{s['bilet']}")
    assert info.status_code == 200, info.text
    i = info.json()
    assert i["dostawca"] == dostawca and i["adres"] == s["adres"] and i["host"] == host
    assert (
        i["sciezka"] == "/auth/callback"
        and i["port"] == urlsplit(parse_qs(urlsplit(s["adres"]).query)["redirect_uri"][0]).port
    )
    assert c.get(f"/ai/{dostawca}/status").json()["aplikacja_odebrala"] is True

    ok = c.post(f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": _powrot(s["adres"])}, headers=H)
    assert ok.status_code == 200, ok.text
    assert ok.json()["zalogowany"] is True and ok.json()["logowanie_w_toku"] is False
    state = parse_qs(urlsplit(s["adres"]).query)["state"][0]
    assert "GOOD" not in ok.text and state not in ok.text
    nasze = " ".join(
        r.getMessage() for r in caplog.records if r.name.startswith("openkamil")
    )  # bez logu klienta testów
    assert nasze and s["bilet"] not in nasze and state not in nasze and "code=" not in nasze


def test_bilet_jest_jednorazowy(serwer):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
    assert c.get(f"/ai/przekaznik/{s['bilet']}").status_code == 200
    assert c.get(f"/ai/przekaznik/{s['bilet']}").status_code == 410  # drugi odbiór (np. obca aplikacja) odrzucony
    assert c.post(f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": _powrot(s["adres"])}, headers=H).status_code == 200
    again = c.post(f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": _powrot(s["adres"])}, headers=H)
    assert again.status_code == 404 and s["bilet"] not in again.text


def test_zwrot_bez_odbioru_i_nieznany_bilet(serwer):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
    r = c.post(f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": _powrot(s["adres"])}, headers=H)
    assert r.status_code == 409  # najpierw odbiór przez aplikację
    assert c.get("/ai/przekaznik/" + "x" * 43).status_code == 404
    assert c.get("/ai/przekaznik/krotki").status_code == 422
    assert c.get(f"/ai/przekaznik/{s['bilet']}").status_code == 200  # dobry bilet nadal działa


def test_zly_state_konczy_sesje_i_nie_jest_odsylany(serwer):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
    c.get(f"/ai/przekaznik/{s['bilet']}")
    r = c.post(
        f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": _powrot(s["adres"], code=TAJNY, state="OBCY")}, headers=H
    )
    assert r.status_code == 422 and TAJNY not in r.text and "OBCY" not in r.text
    assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False and u._bilety == {}


def test_odmowa_na_stronie_i_smieci_koncza_sesje(serwer):
    c, u, _ = serwer
    for zapytanie in ("error=access_denied&state=x", "code=a b", "", 'code="x"'):
        s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
        c.get(f"/ai/przekaznik/{s['bilet']}")
        r = c.post(f"/ai/przekaznik/{s['bilet']}", json={"zapytanie": zapytanie}, headers=H)
        assert r.status_code in (400, 422)
        assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False


def test_bilet_trzeba_odebrac_szybko(serwer, monkeypatch):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
    teraz = time.monotonic()
    monkeypatch.setattr(logowanie.time, "monotonic", lambda: teraz + logowanie.BILET_ODBIOR_S + 1)
    assert c.get(f"/ai/przekaznik/{s['bilet']}").status_code == 410


def test_anulowanie_unieważnia_bilet(serwer):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie?metoda=aplikacja", headers=H).json()
    assert c.delete("/ai/chatgpt/logowanie", headers=H).status_code == 204
    assert c.get(f"/ai/przekaznik/{s['bilet']}").status_code == 404 and u._bilety == {}


def test_metoda_aplikacja_tylko_zdalnie_i_tylko_chatgpt(serwer):
    c, u, _ = serwer
    assert c.post("/ai/claude/logowanie?metoda=aplikacja", headers=H).status_code == 400
    lc, lu, _ = zbuduj()
    assert lc.post("/ai/chatgpt/logowanie?metoda=aplikacja&przegladarka=lokalna", headers=H).status_code == 400
    lu.zamknij()


def test_chatgpt_aplikacja_i_adres_dziela_port(serwer):
    c, u, _ = serwer
    assert c.post("/ai/chatgpt/logowanie?metoda=aplikacja&konto=a1", headers=H).status_code == 200
    assert c.post("/ai/chatgpt/logowanie?konto=a2", headers=H).status_code == 409


def test_stare_metody_bez_biletu(serwer):
    c, u, _ = serwer
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    assert s["metoda"] == "adres" and s["bilet"] is None and u._bilety == {}


def test_zwrotka_idzie_za_przekierowaniem_tylko_na_ten_sam_port():
    """`codex login` po wymianie kodu odsyła na własne /success i kończy się dopiero po jej wczytaniu."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    odwiedzone = []

    class Cli(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            odwiedzone.append(urlsplit(self.path).path)
            port = self.server.server_address[1]
            cele = {
                "/auth/callback": f"http://localhost:{port}/success?id=1",
                "/obcy": "https://auth.example.test/po-zalogowaniu",
                "/inny-port": f"http://127.0.0.1:{port + 1}/x",
            }
            if self.path.split("?")[0] in cele:
                self.send_response(302)
                self.send_header("Location", cele[self.path.split("?")[0]])
            else:
                self.send_response(200)
            self.end_headers()

    s = HTTPServer(("127.0.0.1", 0), Cli)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port = s.server_address[1]
    try:
        assert logowanie._wywolaj_zwrotke(port, "/auth/callback?code=x&state=y") == 200
        assert odwiedzone == ["/auth/callback", "/success"]
        odwiedzone.clear()
        assert logowanie._wywolaj_zwrotke(port, "/obcy") == 302
        assert logowanie._wywolaj_zwrotke(port, "/inny-port") == 302
        assert odwiedzone == ["/obcy", "/inny-port"]
    finally:
        s.shutdown()
