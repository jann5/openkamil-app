"""API „Połącz konto AI” na atrapach CLI i prawdziwym pseudoterminalu."""

import logging
import re
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import fake_adapter, new_store

from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import LogowanieAi
from tests.system import dziala, tylko_wlasciciel, z_potomnymi

H = {"X-OpenKamil": "1"}
KOD_TAJNY = "ZLY-KOD-SEKRETNY-1234567890"


def zbuduj(tryb="client_runtime", kontener=False, limit_s=600, adaptery=None):
    store = new_store()
    ad = adaptery or {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")}
    u = LogowanieAi(store, ad, tryb=tryb, kontener_dedykowany=kontener, limit_s=limit_s)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    return c, u, store


@pytest.fixture
def api():
    c, u, store = zbuduj()
    yield c, u, store
    u.zamknij()


def test_lista_dostawcow_bez_groka_i_bez_gemini(api):
    c, _, _ = api
    r = c.get("/ai")
    assert r.status_code == 200
    assert [x["dostawca"] for x in r.json()] == ["claude", "chatgpt"]
    assert all(x["dostepny"] and not x["zalogowany"] for x in r.json())
    assert c.get("/ai/grok/status").status_code == 404


def test_gemini_wylaczony_w_tym_wydaniu_mowi_co_zamiast(api):
    """agy nie pozwala ograniczyć własnych narzędzi, więc Gemini nie działa; pytanie o niego dostaje jasną odpowiedź."""
    c, _, _ = api
    for r in (
        c.get("/ai/gemini/status"),
        c.post("/ai/gemini/logowanie", headers=H),
        c.post("/ai/gemini/logowanie?metoda=aplikacja", headers=H),
    ):
        assert r.status_code == 400
        assert "Gemini" in r.json()["detail"] and "Claude albo ChatGPT" in r.json()["detail"]


def test_claude_start_zly_kod_potem_dobry_i_wylogowanie(api):
    c, u, store = api
    s = c.post("/ai/claude/logowanie", headers=H)
    assert s.status_code == 200, s.text
    assert s.json()["adres"].startswith("https://auth.example.test/")
    assert s.json()["wymaga_kodu"] is False and s.json()["kod_awaryjny"] is True and s.json()["kod_urzadzenia"] is None
    assert c.get("/ai/claude/status").json()["logowanie_w_toku"] is True

    zly = c.post("/ai/claude/kod", json={"kod": KOD_TAJNY}, headers=H)
    assert zly.status_code == 422
    assert KOD_TAJNY not in zly.text  # kod nigdy nie wraca w odpowiedzi
    assert c.get("/ai/claude/status").json()["logowanie_w_toku"] is False  # sesja zakończona, proces zabity

    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
    ok = c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H)
    assert ok.status_code == 200, ok.text
    assert ok.json()["zalogowany"] is True
    assert "SEKRET" not in ok.text and "GOOD-CODE" not in ok.text

    konto = store.base / "claude" / "lokalny"
    tylko_wlasciciel(konto)
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 409  # już połączony

    w = c.delete("/ai/claude", headers=H)
    assert w.status_code == 200 and w.json()["zalogowany"] is False
    assert not list((konto / "state").glob(".credentials.json"))  # wylogowanie przez CLI usunęło poświadczenie


def test_zly_kod_bez_konca_procesu_pozwala_sprobowac_ponownie(api):
    """Prawdziwy Claude po złym kodzie pisze „Invalid code” i czeka na kolejny: sesja zostaje."""
    c, u, _ = api
    c.post("/ai/claude/logowanie", headers=H)
    t0 = time.time()
    r = c.post("/ai/claude/kod", json={"kod": "PONOW"}, headers=H)
    assert r.status_code == 422 and "jeszcze raz" in r.json()["detail"]
    assert time.time() - t0 < 5  # nie czekamy 30 s
    assert c.get("/ai/claude/status").json()["logowanie_w_toku"] is True
    ok = c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H)
    assert ok.status_code == 200 and ok.json()["zalogowany"] is True


def test_limit_prob_kodu(api):
    c, _, _ = api
    c.post("/ai/claude/logowanie", headers=H)
    for _ in range(4):
        assert "jeszcze raz" in c.post("/ai/claude/kod", json={"kod": "PONOW"}, headers=H).json()["detail"]
    r = c.post("/ai/claude/kod", json={"kod": "PONOW"}, headers=H)
    assert r.status_code == 422 and "kilku próbach" in r.json()["detail"]
    assert c.get("/ai/claude/status").json()["logowanie_w_toku"] is False


def test_kod_nie_trafia_do_logow_ani_do_bledow(api, caplog):
    c, _, _ = api
    caplog.set_level(logging.DEBUG)
    c.post("/ai/claude/logowanie", headers=H)
    odp = [
        c.post("/ai/claude/kod", content=KOD_TAJNY, headers={**H, "content-type": "text/plain"}),
        c.post(
            "/ai/claude/kod", content=f'{{"inny": "{KOD_TAJNY}"}}', headers={**H, "content-type": "application/json"}
        ),
        c.post("/ai/claude/kod", content=f'{{"kod": "{KOD_TAJNY}', headers={**H, "content-type": "application/json"}),
        c.post("/ai/claude/kod", json={"kod": KOD_TAJNY + "\nDRUGA"}, headers=H),
        c.post("/ai/claude/kod", json={"kod": KOD_TAJNY}, headers=H),
    ]
    assert [r.status_code for r in odp] == [415, 400, 400, 400, 422]
    assert all(KOD_TAJNY not in r.text for r in odp)
    assert KOD_TAJNY not in caplog.text


def test_codex_kod_urzadzenia_konczy_sie_samo_na_serwerze_zdalnym():
    c, u, store = zbuduj(tryb="kamil_hosted", kontener=True)
    konto = store.account("codex", "lokalny", "lokalny")
    (konto.state_dir / "tryb_urzadzenia").write_text("1")
    s = c.post("/ai/chatgpt/logowanie?metoda=kod", headers=H).json()
    assert s["kod_urzadzenia"] == "UP5P-ZPTY3"
    assert s["wymaga_kodu"] is False and s["wklej"] is None and s["metoda"] == "kod"
    assert c.post("/ai/chatgpt/kod", json={"kod": "x"}, headers=H).status_code == 409
    assert c.get("/ai/chatgpt/status").json()["zalogowany"] is False
    (konto.state_dir / "zatwierdzone").write_text("1")  # człowiek wpisał kod na stronie dostawcy
    for _ in range(50):
        st = c.get("/ai/chatgpt/status").json()
        if st["zalogowany"]:
            break
        time.sleep(0.2)
    assert st["zalogowany"] is True and st["logowanie_w_toku"] is False
    u.zamknij()


def _marker(store, prov, osoba="lokalny"):
    konto = store.account(prov, osoba, osoba)
    d = konto.home / ".gemini" if prov == "gemini" else konto.state_dir
    d.mkdir(parents=True, exist_ok=True)
    return d / "zatwierdzone"


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_lokalnie_logowanie_bez_zadnego_kodu(api, dostawca):
    """Na komputerze lokalnym CLI otwiera przeglądarkę i kończy samo po zatwierdzeniu: człowiek nie wpisuje nic."""
    c, u, store = api
    prov = {"chatgpt": "codex"}.get(dostawca, dostawca)
    s = c.post(f"/ai/{dostawca}/logowanie", headers=H).json()
    assert s["wymaga_kodu"] is False and s["kod_urzadzenia"] is None
    assert s["kod_awaryjny"] is (dostawca == "claude")
    assert c.get(f"/ai/{dostawca}/status").json()["zalogowany"] is False
    _marker(store, prov).write_text("1")  # człowiek zatwierdził w przeglądarce
    for _ in range(50):
        st = c.get(f"/ai/{dostawca}/status").json()
        if st["zalogowany"]:
            break
        time.sleep(0.2)
    assert st["zalogowany"] is True and st["logowanie_w_toku"] is False
    if dostawca != "claude":
        assert c.post(f"/ai/{dostawca}/kod", json={"kod": "x"}, headers=H).status_code == 409


def test_jedno_logowanie_naraz_i_anulowanie(api):
    c, _, _ = api
    assert c.post("/ai/chatgpt/logowanie", headers=H).status_code == 200
    assert c.post("/ai/chatgpt/logowanie", headers=H).status_code == 409
    assert c.delete("/ai/chatgpt/logowanie", headers=H).status_code == 204
    assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False
    assert c.post("/ai/chatgpt/logowanie", headers=H).status_code == 200


def test_limit_czasu_zabija_proces():
    c, u, _ = zbuduj(limit_s=1)
    try:
        assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
        program = z_potomnymi(u._sesje["claude/lokalny"].login.pid)
        assert dziala(program[0])
        koniec = time.monotonic() + 15
        while c.get("/ai/claude/status").json()["logowanie_w_toku"] or any(map(dziala, program)):
            assert time.monotonic() < koniec, [p for p in program if dziala(p)]
            time.sleep(0.1)
    finally:
        u.zamknij()


@pytest.mark.parametrize(
    ("kw", "naglowki", "kod"),
    [
        ({"client": ("10.0.0.5", 1)}, {}, 403),  # nie z tego komputera
        ({}, {"host": "evil.example"}, 403),  # DNS rebinding
        ({}, {"origin": "https://evil.example"}, 403),  # obca strona w przeglądarce
    ],
)
def test_tylko_lokalnie(kw, naglowki, kod):
    c, u, _ = zbuduj()
    if "client" in kw:
        c = TestClient(c.app, base_url="http://localhost", client=kw["client"])
    assert c.get("/ai", headers=naglowki).status_code == kod
    assert c.post("/ai/claude/logowanie", headers={**H, **naglowki}).status_code == kod
    u.zamknij()


def test_zadanie_zmieniajace_wymaga_naglowka(api):
    c, _, _ = api
    assert c.post("/ai/claude/logowanie").status_code == 403
    assert c.delete("/ai/claude").status_code == 403
    assert c.get("/ai").status_code == 200


def test_brak_programu_daje_czytelny_komunikat():
    store = new_store()
    ad = {p: fake_adapter(p, store) for p in ("claude", "codex", "gemini")}
    ad["codex"].exe = ["/nie/ma/takiego/codex"]
    c, u, _ = zbuduj(adaptery=ad)
    lista = {x["dostawca"]: x for x in c.get("/ai").json()}
    assert lista["chatgpt"]["dostepny"] is False and "Nie znaleziono programu" in lista["chatgpt"]["powod"]
    r = c.post("/ai/chatgpt/logowanie", headers=H)
    assert r.status_code == 503 and "Zainstaluj" in r.json()["detail"]
    assert lista["claude"]["dostepny"] is True


def test_hosting_u_nas_codex_i_gemini_tylko_w_kontenerze_dedykowanym():
    c, u, _ = zbuduj(tryb="kamil_hosted")
    try:
        lista = {x["dostawca"]: x for x in c.get("/ai").json()}
        assert lista["claude"]["dostepny"] is True
        assert lista["chatgpt"]["dostepny"] is False
        assert c.post("/ai/chatgpt/logowanie", headers=H).status_code in (403, 503)
    finally:
        u.zamknij()


def test_publiczne_status_dla_wykonawcy(api, monkeypatch):
    """`openkamil.ai.status(dostawca, osoba)`: kontrakt dla wykonawcy zadań."""
    import openkamil.ai as ai
    from openkamil.ai import logowanie

    c, u, _ = api
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    s = ai.status("claude", "lokalny")
    assert isinstance(s, ai.StanKonta) and s.dostepny and not s.zalogowany and s.osoba == "lokalny"
    c.post("/ai/claude/logowanie", headers=H)
    assert ai.status("claude").logowanie_w_toku is True
    assert c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H).status_code == 200
    assert ai.status("claude", "lokalny").zalogowany is True
    assert ai.status("claude", "U_BARTEK").zalogowany is False  # inna osoba: osobne konto, niczego nie widzi
    assert ai.status("claude", "U_BARTEK").osoba == "U_BARTEK"
    with pytest.raises(Exception, match="Nieznany dostawca"):
        ai.status("grok")


def test_status_hosting_bez_kontenera_oznacza_niedostepny():
    import openkamil.ai as ai  # noqa: F401

    _, u, _ = zbuduj(tryb="kamil_hosted")
    try:
        s = u.stan("chatgpt")
        assert s.dostepny is False and "niedostępne" in s.powod
        assert u.stan("claude").dostepny is True
    finally:
        u.zamknij()


# --- wiele kont tej samej osoby (także u tego samego dostawcy) -----------------------------------------------------
def _zaloguj(c, dostawca, konto=None):
    q = f"?konto={konto}" if konto else ""
    assert c.post(f"/ai/{dostawca}/logowanie{q}", headers=H).status_code == 200
    r = c.post(f"/ai/{dostawca}/kod{q}", json={"kod": "GOOD-CODE"}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_dwa_konta_claude_niezalezne_osobne_katalogi_i_wylogowanie(api):
    c, u, store = api
    f = _zaloguj(c, "claude", "firmowe")
    p = _zaloguj(c, "claude", "prywatne")
    assert (f["konto"], p["konto"]) == ("firmowe", "prywatne") and f["zalogowany"] and p["zalogowany"]
    d1, d2 = store.base / "claude" / "lokalny__firmowe", store.base / "claude" / "lokalny__prywatne"
    assert d1 != d2 and d1.exists() and d2.exists()
    assert not (store.base / "claude" / "lokalny").exists()  # konto domyślne nie powstało przy okazji
    assert c.get("/ai/claude/status").json()["zalogowany"] is False  # domyślne niezalogowane
    w = c.delete("/ai/claude?konto=firmowe", headers=H).json()
    assert w["zalogowany"] is False
    assert c.get("/ai/claude/status?konto=prywatne").json()["zalogowany"] is True  # drugie nietknięte


def test_409_tylko_dla_tego_samego_konta(api):
    c, _, _ = api
    assert c.post("/ai/claude/logowanie?konto=a", headers=H).status_code == 200
    assert c.post("/ai/claude/logowanie?konto=b", headers=H).status_code == 200  # inne konto: równolegle można
    assert c.post("/ai/claude/logowanie?konto=a", headers=H).status_code == 409
    assert c.get("/ai/claude/status?konto=a").json()["logowanie_w_toku"] is True
    assert c.get("/ai/claude/status?konto=c").json()["logowanie_w_toku"] is False
    c.delete("/ai/claude/logowanie?konto=a", headers=H)
    assert (
        c.get("/ai/claude/status?konto=b").json()["logowanie_w_toku"] is True
    )  # anulowanie jednego nie rusza drugiego


def test_lista_kont_etykiety_i_usuwanie(api):
    c, _, store = api
    c.post("/ai/claude/logowanie?konto=firmowe&etykieta=Firmowe%20konto", headers=H)
    c.post("/ai/claude/kod?konto=firmowe", json={"kod": "GOOD-CODE"}, headers=H)
    _zaloguj(c, "claude", "prywatne")
    lista = c.get("/ai/konta").json()
    assert {(x["dostawca"], x["konto"]) for x in lista} == {("claude", "firmowe"), ("claude", "prywatne")}
    assert {x["etykieta"] for x in lista} == {"Firmowe konto", None}
    tylko_wlasciciel(store.base / "claude" / "lokalny__firmowe" / "NAZWA")
    c.delete("/ai/claude?konto=firmowe&usun=true", headers=H)
    assert {(x["dostawca"], x["konto"]) for x in c.get("/ai/konta").json()} == {("claude", "prywatne")}
    assert not (store.base / "claude" / "lokalny__firmowe").exists()


@pytest.mark.parametrize("zly", ["..%2Fx", "A%20B", "Duże", "a%2Fb", "-x", "x" * 41])
def test_niepoprawny_identyfikator_konta(api, zly):
    c, _, store = api
    for r in (
        c.get(f"/ai/claude/status?konto={zly}"),
        c.post(f"/ai/claude/logowanie?konto={zly}", headers=H),
        c.delete(f"/ai/claude?konto={zly}&usun=true", headers=H),
    ):
        assert r.status_code in (400, 422), (zly, r.status_code)
    assert not (store.base / "claude").exists() or not any((store.base / "claude").iterdir())


def test_odczyt_nieistniejacego_konta_nie_zaklada_katalogu(api):
    c, _, store = api
    st = c.get("/ai/chatgpt/status?konto=nowe").json()
    assert st["zalogowany"] is False and st["konto"] == "nowe"
    assert not (store.base / "codex" / "nowe").exists()


def test_ten_sam_identyfikator_konta_u_dwoch_osob_to_dwa_konta(api, monkeypatch):
    """„firmowe” Janka i „firmowe” Oli nie kolidują, a żadna z osób nie widzi cudzego."""
    import openkamil.ai as ai
    from openkamil.ai import logowanie

    c, u, store = api
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    _zaloguj(c, "claude", "firmowe")  # osoba „lokalny”
    assert ai.status("claude", "U_OLA", "firmowe").zalogowany is False
    assert not (store.base / "claude" / "u_ola__firmowe").exists()  # odczyt nie zakłada katalogu
    d_ola = store.account("claude", "u_ola__firmowe", "U_OLA")
    assert d_ola.root != store.base / "claude" / "lokalny__firmowe"
    assert [k for k in u._konta_osoby("U_OLA")] == [("claude", "firmowe")]
    assert [k for k in u._konta_osoby("lokalny")] == [("claude", "firmowe")]
    # konto cudzej osoby pod nazwą katalogu lokalnego nadal jest odrzucane
    store.account("claude", "cudze", "U_INNY")
    assert c.get("/ai/claude/status?konto=cudze").status_code in (200,)  # to inny katalog: lokalny__cudze nie istnieje


def test_limit_liczby_kont(api):
    c, _, _ = api
    for i in range(10):
        _zaloguj(c, "claude", f"k{i}")
    r = c.post("/ai/claude/logowanie?konto=k10", headers=H)
    assert r.status_code == 400 and "najwyżej 10" in r.json()["detail"]


def test_publiczne_status_z_kontem(api, monkeypatch):
    import openkamil.ai as ai
    from openkamil.ai import logowanie

    c, u, _ = api
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    _zaloguj(c, "claude", "firmowe")
    assert ai.status("claude", konto="firmowe").zalogowany is True
    assert ai.status("claude", konto="firmowe").konto == "firmowe"
    assert (
        ai.status("claude").zalogowany is False and ai.status("claude").konto == "lokalny"
    )  # domyślny podpis bez zmian
    assert ai.status("claude", "U_BARTEK", "firmowe").zalogowany is False  # inna osoba, ten sam identyfikator konta
    assert ai.status("claude", "lokalny", "lokalny").konto == "lokalny"  # jawnie podane konto domyślne = domyślne


def test_anulowane_logowanie_nowego_konta_nie_zostawia_pustego_konta(api):
    c, _, store = api
    c.post("/ai/claude/logowanie?konto=tymczasowe", headers=H)
    assert (store.base / "claude" / "lokalny__tymczasowe").exists()
    c.delete("/ai/claude/logowanie?konto=tymczasowe", headers=H)
    assert not (store.base / "claude" / "lokalny__tymczasowe").exists()
    assert c.get("/ai/konta").json() == []
    # zły kod do końca prób też sprząta
    c.post("/ai/claude/logowanie?konto=zle", headers=H)
    for _ in range(5):
        c.post("/ai/claude/kod?konto=zle", json={"kod": "PONOW"}, headers=H)
    assert not (store.base / "claude" / "lokalny__zle").exists()


def test_udane_logowanie_nie_jest_sprzatane_a_ponowne_logowanie_istniejacego_konta_tak(api):
    c, _, store = api
    _zaloguj(c, "claude", "stale")
    assert (store.base / "claude" / "lokalny__stale").exists()
    c.delete("/ai/claude?konto=stale", headers=H)  # wylogowane, ale konto istnieje (nie jest „nowe”)
    c.post("/ai/claude/logowanie?konto=stale", headers=H)
    c.delete("/ai/claude/logowanie?konto=stale", headers=H)
    assert (store.base / "claude" / "lokalny__stale").exists()  # to konto nie było założone przez tę sesję


# ---- tryb logowania zależy od położenia przeglądarki, nie od adresu żądania ani trybu serwera -------------------------


def _adres_zwrotny(adres, code="GOOD", state=None, host="localhost"):
    """Adres, na który wraca przeglądarka człowieka po zatwierdzeniu (strona „nie można połączyć”)."""
    q = parse_qs(urlsplit(adres).query)
    port = urlsplit(q["redirect_uri"][0]).port
    return f"http://{host}:{port}/auth/callback?code={code}&state={state or q['state'][0]}"


def test_zdalna_przegladarka_na_serwerze_lokalnym_daje_kod_zamiast_logowania_bez_kodu(api):
    c, u, _ = api  # serwer w trybie client_runtime, ale człowiek ma przeglądarkę gdzie indziej
    s = c.post("/ai/claude/logowanie?przegladarka=zdalna", headers=H).json()
    assert (
        s["przegladarka"] == "zdalna"
        and s["wklej"] == "kod"
        and s["wymaga_kodu"] is True
        and s["kod_awaryjny"] is False
    )
    assert c.get("/ai/claude/status").json()["wymaga_kodu"] is True
    ok = c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H)
    assert ok.status_code == 200 and ok.json()["zalogowany"] is True


def test_lokalna_przegladarka_nie_dziala_na_serwerze_zespolu():
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/claude/logowanie?przegladarka=lokalna", headers=H).json()
    assert s["przegladarka"] == "zdalna" and s["wklej"] == "kod"  # serwer zespołu nie ma przeglądarki człowieka
    u.zamknij()


def test_brak_parametru_zachowuje_dotychczasowe_zachowanie(api):
    c, u, _ = api
    s = c.post("/ai/claude/logowanie", headers=H).json()
    assert s["przegladarka"] == "lokalna" and s["wklej"] is None and s["kod_awaryjny"] is True
    u.zamknij()
    c2, u2, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s2 = c2.post("/ai/claude/logowanie", headers=H).json()
    assert s2["przegladarka"] == "zdalna" and s2["wklej"] == "kod"
    u2.zamknij()


def test_nieznane_polozenie_przegladarki_odrzucone(api):
    c, _, _ = api
    assert c.post("/ai/claude/logowanie?przegladarka=gdzies", headers=H).status_code == 422
    assert c.post("/ai/chatgpt/logowanie?metoda=cos", headers=H).status_code == 422


def test_chatgpt_zdalnie_domyslnie_adres_bez_ustawien_konta_i_bez_kodu_urzadzenia(caplog):
    caplog.set_level(logging.DEBUG)
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    assert s["metoda"] == "adres" and s["wklej"] == "adres" and s["wymaga_kodu"] is True and s["kod_urzadzenia"] is None
    zwrotny = _adres_zwrotny(s["adres"])
    ok = c.post("/ai/chatgpt/kod", json={"kod": zwrotny}, headers=H)
    assert ok.status_code == 200, ok.text
    assert ok.json()["zalogowany"] is True and c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False
    state = parse_qs(urlsplit(s["adres"]).query)["state"][0]
    assert "GOOD" not in ok.text and state not in ok.text and "SEKRET" not in ok.text
    assert "GOOD" not in caplog.text and state not in caplog.text and zwrotny not in caplog.text
    u.zamknij()


def test_adres_zwrotny_dziala_tez_z_127_0_0_1_i_z_otoczka_tekstu(api):
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    wklejone = "  " + _adres_zwrotny(s["adres"], host="127.0.0.1") + "  "
    assert c.post("/ai/chatgpt/kod", json={"kod": wklejone}, headers=H).json()["zalogowany"] is True
    u.zamknij()


def test_zly_adres_zwrotny_nie_konczy_logowania_i_nie_jest_odsylany():
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    obcy = _adres_zwrotny(s["adres"], code=KOD_TAJNY, state="INNY-STATE")
    for tekst in (obcy, "https://example.com/cokolwiek?code=" + KOD_TAJNY, "http://localhost:1/auth/callback?x=1"):
        r = c.post("/ai/chatgpt/kod", json={"kod": tekst}, headers=H)
        assert r.status_code == 422 and KOD_TAJNY not in r.text and "INNY-STATE" not in r.text
    assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is True  # CLI nadal czeka, można wkleić dobry adres
    assert c.post("/ai/chatgpt/kod", json={"kod": _adres_zwrotny(s["adres"])}, headers=H).json()["zalogowany"] is True
    u.zamknij()


def test_adres_zwrotny_z_odmowa_konczy_logowanie_i_limit_prob():
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    odmowa = _adres_zwrotny(s["adres"]).replace("code=GOOD", "error=access_denied")
    assert c.post("/ai/chatgpt/kod", json={"kod": odmowa}, headers=H).status_code == 422
    assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    obcy = _adres_zwrotny(s["adres"], state="INNY")
    kody = [c.post("/ai/chatgpt/kod", json={"kod": obcy}, headers=H).status_code for _ in range(5)]
    assert kody == [422] * 5
    assert c.get("/ai/chatgpt/status").json()["logowanie_w_toku"] is False  # po pięciu próbach sesja zamknięta
    u.zamknij()


def test_adres_zwrotny_tylko_jedno_logowanie_naraz_na_komputerze():
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    assert c.post("/ai/chatgpt/logowanie?konto=a1", headers=H).status_code == 200
    drugie = c.post("/ai/chatgpt/logowanie?konto=a2", headers=H)
    assert drugie.status_code == 409 and "ChatGPT" in drugie.text
    assert (
        c.post("/ai/chatgpt/logowanie?konto=a2&metoda=kod", headers=H).status_code == 200
    )  # kod urządzenia nie zajmuje portu
    u.zamknij()


def test_adres_zwrotny_nie_przekazuje_na_obcy_port(monkeypatch):
    """Cel to zawsze 127.0.0.1 i port z adresu logowania CLI, nigdy host ani port z tego, co wkleił człowiek."""
    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    port = urlsplit(parse_qs(urlsplit(s["adres"]).query)["redirect_uri"][0]).port
    import http.client

    cele = []
    oryg = http.client.HTTPConnection.__init__

    def init(self, host, port=None, *a, **kw):
        cele.append((host, port))
        oryg(self, host, port, *a, **kw)

    monkeypatch.setattr(http.client.HTTPConnection, "__init__", init)
    wklejone = _adres_zwrotny(s["adres"]).replace(f":{port}", ":9", 1)  # człowiek (albo atakujący) podaje inny port
    c.post("/ai/chatgpt/kod", json={"kod": wklejone}, headers=H)
    assert ("127.0.0.1", port) in cele and all(h == "127.0.0.1" and p == port for h, p in cele if p)
    u.zamknij()


def test_chatgpt_lokalnie_bez_zmian_logowanie_bez_kodu(api):
    c, u, store = api
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    assert s["przegladarka"] == "lokalna" and s["wklej"] is None and s["wymaga_kodu"] is False and s["metoda"] is None
    assert c.post("/ai/chatgpt/kod", json={"kod": "x"}, headers=H).status_code == 409
    u.zamknij()


def test_odpytywanie_statusu_podczas_konczenia_logowania_nie_psuje_wyniku():
    """Panel pyta o status co 2 s, gdy równolegle przekazujemy adres: wątki nie mogą się wzajemnie wywracać (był błąd 500)."""
    import threading

    c, u, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    s = c.post("/ai/chatgpt/logowanie", headers=H).json()
    bledy, stop = [], threading.Event()

    def odpytuj():
        while not stop.is_set():
            try:
                u.status("chatgpt")
            except Exception as e:  # noqa: BLE001
                bledy.append(repr(e))

    watki = [threading.Thread(target=odpytuj) for _ in range(4)]
    for w in watki:
        w.start()
    try:
        ok = c.post("/ai/chatgpt/kod", json={"kod": _adres_zwrotny(s["adres"])}, headers=H)
    finally:
        stop.set()
        for w in watki:
            w.join()
    assert ok.status_code == 200 and ok.json()["zalogowany"] is True
    assert bledy == []
    u.zamknij()


# ---- „Użyj konta z tego komputera”: własne, już zalogowane CLI człowieka (domyślna konfiguracja) -------------------------


@pytest.fixture
def komputer(tmp_path, monkeypatch):
    """Prawdziwy HOME człowieka podmieniony na katalog testowy; tworzymy w nim logowania „jak z własnego Claude Code”."""
    dom = tmp_path / "dom"
    dom.mkdir()
    monkeypatch.setenv("HOME", str(dom))

    def zaloguj(prov):
        sciezka = {"claude": dom / ".claude" / ".credentials.json", "codex": dom / ".codex" / "auth.json"}[prov]
        sciezka.parent.mkdir(parents=True, exist_ok=True)
        sciezka.write_text('{"token":"SEKRET-CZLOWIEKA"}')
        return sciezka

    return dom, zaloguj


def test_komputer_pokazuje_tylko_zalogowane_logowania_z_tego_komputera(api, komputer):
    c, _, _ = api
    _, zaloguj = komputer
    assert c.get("/ai/komputer").json() == []
    zaloguj("claude")
    r = c.get("/ai/komputer").json()
    assert [(x["dostawca"], x["tozsamosc"]) for x in r] == [("claude", "osoba@example.test")]
    zaloguj("codex")
    assert [x["dostawca"] for x in c.get("/ai/komputer").json()] == ["claude", "chatgpt"]
    assert all(x["dostawca"] != "gemini" for x in c.get("/ai/komputer").json())  # agy: konfiguracja MCP w ~/.gemini


def test_uzyj_komputera_wskazuje_domyslna_konfiguracje_bez_kopiowania_poswiadczen(api, komputer):
    c, u, store = api
    dom, zaloguj = komputer
    sekret = zaloguj("claude")
    r = c.post("/ai/claude/komputer?etykieta=Moje", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["zalogowany"] is True and r.json()["z_komputera"] is True and r.json()["etykieta"] == "Moje"
    assert "SEKRET" not in r.text
    # Kamil nie skopiował poświadczeń: w katalogu konta nie ma żadnego pliku z sekretem człowieka
    for plik in store.base.rglob("*"):
        if plik.is_file():
            assert "SEKRET-CZLOWIEKA" not in plik.read_text(errors="ignore")
    ad = u.adaptery["claude"]
    _, acct, _ = u._konto("claude", None, None, utworz=False)
    env = store.env_for(acct)
    assert env["HOME"] == str(dom) and "CLAUDE_CONFIG_DIR" not in env  # domyślna konfiguracja człowieka
    assert not any(k.endswith("API_KEY") for k in env)
    assert ad.status(acct).logged_in is True
    # po wylogowaniu człowieka w jego własnym programie konto Kamila przestaje być zalogowane
    sekret.unlink()
    assert c.get("/ai/claude/status").json()["zalogowany"] is False


def test_odlaczenie_konta_z_komputera_nie_wylogowuje_czlowieka(api, komputer):
    c, _, store = api
    _, zaloguj = komputer
    sekret = zaloguj("claude")
    assert c.post("/ai/claude/komputer", headers=H).status_code == 200
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 409  # to nie jest konto do logowania przez Kamila
    r = c.delete("/ai/claude?usun=true", headers=H)
    assert r.status_code == 200 and r.json()["zalogowany"] is False
    assert sekret.exists()  # własne logowanie człowieka zostaje (nie było `claude auth logout`)
    assert not (store.base / "claude" / "lokalny").exists()
    assert all(x["konto"] != "lokalny" for x in c.get("/ai/konta").json())


@pytest.mark.parametrize("odrzucone", [True, False])
def test_polacz_ponownie_konto_z_komputera_daje_mu_wlasne_logowanie(api, komputer, odrzucone):
    """Logowanie z tego komputera przestało działać (dostawca je odrzucił albo człowiek się wylogował): „Połącz ponownie”
    od razu loguje to samo konto. Dawniej kazało je odłączyć, a jedynego konta odłączyć się nie da."""
    c, u, store = api
    _, zaloguj = komputer
    sekret = zaloguj("claude")
    assert c.post("/ai/claude/komputer?etykieta=Moje", headers=H).status_code == 200
    acct = u._konto("claude", None, None, utworz=False)[1]
    if odrzucone:
        u.oznacz_wygasle("claude", acct)
    else:
        sekret.unlink()
    assert c.get("/ai/claude/status").json()["wygaslo"] is True

    s = c.post("/ai/claude/logowanie", headers=H)
    assert s.status_code == 200, s.text
    assert s.json()["adres"].startswith("https://auth.example.test/") and s.json()["konto"] == "lokalny"
    ok = c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H)
    assert ok.status_code == 200, ok.text
    assert (ok.json()["zalogowany"], ok.json()["wygaslo"], ok.json()["z_komputera"]) == (True, False, False)
    assert ok.json()["etykieta"] == "Moje"
    assert "CLAUDE_CONFIG_DIR" in store.env_for(acct)
    assert sekret.exists() is odrzucone  # własnego programu człowieka nie wylogowaliśmy


@pytest.mark.parametrize("koniec", ["anuluj", "zly_kod"])
def test_nieudane_polacz_ponownie_zostawia_konto_z_komputera(api, komputer, koniec):
    c, u, _ = api
    _, zaloguj = komputer
    zaloguj("claude")
    assert c.post("/ai/claude/komputer", headers=H).status_code == 200
    u.oznacz_wygasle("claude", u._konto("claude", None, None, utworz=False)[1])
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
    if koniec == "anuluj":
        u.anuluj("claude")
    else:
        assert c.post("/ai/claude/kod", json={"kod": KOD_TAJNY}, headers=H).status_code == 422
    st = c.get("/ai/claude/status").json()
    assert (st["z_komputera"], st["wygaslo"], st["logowanie_w_toku"]) == (True, True, False)
    assert u.odrzucone_a_zalogowane("claude") is not None  # samo pytanie zostawia znacznik
    assert u.konto_mimo_odrzucenia("claude") is not None  # człowiek zalogował się w terminalu: dalej to widzimy
    u.oznacz_wygasle("claude", u._konto("claude", None, None, utworz=False)[1])
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200  # i można spróbować jeszcze raz


def test_zajete_logowanie_chatgpt_nie_zmienia_konta_z_komputera(api, komputer):
    c, u, _ = api
    _, zaloguj = komputer
    zaloguj("codex")
    assert c.post("/ai/chatgpt/komputer", headers=H).status_code == 200
    u.oznacz_wygasle("chatgpt", u._konto("chatgpt", None, None, utworz=False)[1])
    zdalnie = "&przegladarka=zdalna&metoda=adres"
    assert c.post(f"/ai/chatgpt/logowanie?konto=inne{zdalnie}", headers=H).status_code == 200
    r = c.post(f"/ai/chatgpt/logowanie?{zdalnie[1:]}", headers=H)
    assert r.status_code == 409 and "Spróbuj za minutę" in r.json()["detail"]
    st = c.get("/ai/chatgpt/status").json()
    assert (st["z_komputera"], st["wygaslo"]) == (True, True)


def test_komputer_bledy_i_ograniczenia(api, komputer):
    c, _, _ = api
    _, zaloguj = komputer
    assert c.post("/ai/claude/komputer", headers=H).status_code == 409  # nikt nie jest zalogowany na tym komputerze
    assert c.post("/ai/gemini/komputer", headers=H).status_code == 400
    assert c.post("/ai/grok/komputer", headers=H).status_code == 404
    zaloguj("claude")
    drugi = c.post("/ai/claude/komputer?konto=drugie", headers=H)
    assert drugi.status_code == 200 and drugi.json()["konto"] == "drugie"


def test_komputer_nigdy_na_serwerze_zespolu(komputer):
    c, _, _ = zbuduj(tryb="kamil_hosted", kontener=True)
    _, zaloguj = komputer
    zaloguj("claude")
    assert c.get("/ai/komputer").json() == []
    r = c.post("/ai/claude/komputer", headers=H)
    assert r.status_code == 403


@pytest.mark.parametrize("naglowek", ["X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "CF-Connecting-IP"])
def test_komputer_odrzuca_zadania_przez_tunel_lub_posrednika(api, komputer, naglowek):
    c, _, _ = api
    _, zaloguj = komputer
    zaloguj("claude")
    assert c.get("/ai/komputer", headers={naglowek: "1.2.3.4"}).status_code == 403
    assert c.post("/ai/claude/komputer", headers={**H, naglowek: "1.2.3.4"}).status_code == 403
    assert c.get("/ai/claude/status", headers={naglowek: "1.2.3.4"}).status_code == 200  # reszta API bez zmian


def test_normalizuj_kod_claude_przyjmuje_adres_kod_i_spacje():
    from openkamil.ai.logowanie import normalizuj_kod_claude as n

    assert n("abc123#st4te") == "abc123#st4te"
    assert n("  abc123#st4te\n") == "abc123#st4te"
    assert n("abc 123\n#st4te") == "abc123#st4te"
    assert n("https://platform.claude.com/oauth/code/callback?code=abc123&state=st4te") == "abc123#st4te"
    assert n("platform.claude.com/oauth/code/callback?code=abc123&state=st4te") == "abc123#st4te"
    assert n("https://console.anthropic.com/oauth/code/callback?code=abc123") == "abc123"


STRONA = "https://openkamil.com"


def _klient_aplikacji(port: int = 47615, klient: str = "127.0.0.1") -> TestClient:
    from openkamil.app import utworz_api

    return TestClient(utworz_api(), base_url=f"http://127.0.0.1:{port}", client=(klient, 50000))


def test_strona_openkamil_nie_steruje_kamilem_na_tym_komputerze():
    """Strona OpenKamil (zaufana, z adresem i Hostem z tego komputera) nie może nic zlecić ani odczytać: żaden adres
    API poza obecnością nie przyjmuje jej Origin i nie dostaje zgody CORS. Sprawdzamy każdy adres z opisu API."""
    c = _klient_aplikacji()
    sciezki = c.app.openapi()["paths"]
    sprawdzone = 0
    for sciezka, metody in sciezki.items():
        if sciezka == "/ai/obecnosc" or not sciezka.startswith(("/ai", "/zlecenia")):
            continue
        adres = re.sub(r"\{[^}]+\}", "x", sciezka)
        for metoda in metody:
            r = c.request(metoda.upper(), adres, headers={**H, "origin": STRONA}, json={})
            assert r.status_code == 403, (metoda, sciezka, r.status_code)
            assert "access-control-allow-origin" not in r.headers
            sprawdzone += 1
    assert sprawdzone > 50
    # Konkretnie: zlecenie, szkice, zgody, rutyny, wylogowanie dostawcy, podłączenie Slacka.
    for metoda, adres in (
        ("POST", "/ai/zlecenie"),
        ("GET", "/ai/szkice"),
        ("GET", "/ai/zgody"),
        ("GET", "/ai/rutyny"),
        ("GET", "/zlecenia"),
        ("DELETE", "/ai/claude"),
        ("POST", "/ai/slack"),
    ):
        r = c.request(metoda, adres, headers={**H, "origin": STRONA}, json={"tekst": "napisz maila"})
        assert r.status_code == 403 and "tylko w aplikacji" in r.json()["detail"]
    # Zapytanie wstępne CORS do sterowania: bez zgody, więc przeglądarka nawet nie wyśle żądania.
    wstepne = c.options(
        "/ai/zlecenie",
        headers={
            "origin": STRONA,
            "access-control-request-method": "POST",
            "access-control-request-headers": "x-openkamil",
            "access-control-request-private-network": "true",
        },
    )
    assert "access-control-allow-origin" not in wstepne.headers
    assert "access-control-allow-private-network" not in wstepne.headers


@pytest.mark.parametrize("strona", ["https://openkamil.com", "https://www.openkamil.com"])
def test_strona_openkamil_widzi_tylko_obecnosc_kamila(strona, monkeypatch):
    """openkamil.com szuka aplikacji pod 127.0.0.1: dostaje tylko „Kamil działa”, bez danych. Domyślne ustawienia
    (te same w spakowanej aplikacji) wpuszczają obie wersje adresu, a podgląd na workers.dev już nie."""
    from openkamil.config import Ustawienia

    monkeypatch.delenv("OPENKAMIL_ZAUFANE_STRONY", raising=False)
    assert Ustawienia().zaufane_strony == ["https://openkamil.com", "https://www.openkamil.com"]
    c = _klient_aplikacji()
    wstepne = c.options(
        "/ai/obecnosc",
        headers={
            "origin": strona,
            "access-control-request-method": "GET",
            "access-control-request-private-network": "true",
        },
    )
    assert wstepne.status_code == 204
    assert wstepne.headers["access-control-allow-origin"] == strona
    assert wstepne.headers["access-control-allow-methods"] == "GET"
    assert wstepne.headers["access-control-allow-private-network"] == "true"
    r = c.get("/ai/obecnosc", headers={"origin": strona})
    assert r.status_code == 200 and r.json() == {"dziala": True}
    assert r.headers["access-control-allow-origin"] == strona
    assert c.post("/ai/obecnosc", headers={**H, "origin": strona}).status_code == 405
    # Podszycie pod domenę, inny schemat, stary podgląd i żądanie spoza tego komputera: odmowa, bez CORS.
    for obca in (
        strona + ".evil.example",
        strona.replace("https", "http"),
        "https://openkamil-podglad.przyklad.workers.dev",
        "https://evil.example",
    ):
        w = c.get("/ai/obecnosc", headers={"origin": obca})
        assert w.status_code == 403 and "access-control-allow-origin" not in w.headers
    assert _klient_aplikacji(klient="10.0.0.5").get("/ai/obecnosc", headers={"origin": strona}).status_code == 403
    zly_host = TestClient(c.app, base_url="http://kamil.evil.example", client=("127.0.0.1", 1))
    assert zly_host.get("/ai/obecnosc", headers={"origin": strona}).status_code == 403


def test_okno_aplikacji_nadal_steruje_kamilem():
    """Okno aplikacji (Origin z tego komputera albo bez Origin) działa jak dotąd."""
    c = _klient_aplikacji()
    assert c.get("/ai", headers={"origin": "http://127.0.0.1:47615"}).status_code == 200
    assert c.get("/ai").status_code == 200
    assert c.get("/ai/obecnosc").json() == {"dziala": True}


def test_limity_kont(api, monkeypatch):
    """Zużycie limitu: ChatGPT pytamy `codex app-server` (tu podmienione), a lista kont pokazuje ostatni odczyt."""
    from openkamil.providers import Status, uzycie

    c, u, store = api
    store.account("codex", "lokalny", "lokalny")
    monkeypatch.setattr(u.adaptery["codex"], "status", lambda acct: Status(logged_in=True))
    okna = [{"nazwa": "5h", "procent": 3, "reset": None}, {"nazwa": "tydzien", "procent": 41, "reset": None}]
    wywolania = []

    def odczyt(exe, env, czas_s=15):
        wywolania.append(exe)
        return okna, "plus"

    monkeypatch.setattr(uzycie, "odczytaj_codex", odczyt)
    assert c.get("/ai/konta").json()[0]["limit"] is None  # jeszcze nikt nie pytał
    lim = c.get("/ai/limity").json()
    assert lim == [{"dostawca": "chatgpt", "konto": "lokalny", "limit": lim[0]["limit"]}]
    assert lim[0]["limit"]["okna"] == okna and lim[0]["limit"]["plan"] == "plus"
    assert c.get("/ai/konta").json()[0]["limit"]["okna"][1]["procent"] == 41
    c.get("/ai/limity")
    assert len(wywolania) == 1  # świeży odczyt: drugi raz nie pytamy dostawcy


def polacz_w_przegladarce(c, u, dostawca, konto="lokalny"):
    """Człowiek zatwierdził w przeglądarce, a okno pyta o stan tylko do pierwszego „zalogowany”."""
    assert c.post(f"/ai/{dostawca}/logowanie?konto={konto}", headers=H).status_code == 200
    acct = u._konto(dostawca, None, konto, utworz=False)[1]
    acct.state_dir.mkdir(parents=True, exist_ok=True)
    (acct.state_dir / "zatwierdzone").write_text("1")
    for _ in range(50):
        if c.get(f"/ai/{dostawca}/status?konto={konto}").json()["zalogowany"]:
            (acct.state_dir / "zatwierdzone").unlink(missing_ok=True)
            return acct
        time.sleep(0.1)
    raise AssertionError("logowanie atrapy się nie zakończyło")


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_polacz_ponownie_gdy_poprzednie_logowanie_jeszcze_sie_zamyka(api, monkeypatch, dostawca):
    """Program dostawcy zapisał konto, ale skończył się chwilę później, już po ostatnim pytaniu okna o stan. Dawniej
    „Połącz ponownie” dostawało odmowę „logowanie już trwa”, a stare konto było już wtedy wylogowane."""
    c, u, _ = api
    with monkeypatch.context() as m:
        m.setattr("openkamil.providers.login.PtyLogin._reap", lambda self: None)  # program jeszcze się nie zamknął
        acct = polacz_w_przegladarce(c, u, dostawca)
        assert c.get(f"/ai/{dostawca}/status").json()["logowanie_w_toku"] is True
        u.oznacz_wygasle(dostawca, acct)
        r = c.post(f"/ai/{dostawca}/logowanie", headers=H)
        assert r.status_code == 200, r.text
        # To logowanie naprawdę trwa: drugie kliknięcie go nie przerywa.
        r = c.post(f"/ai/{dostawca}/logowanie", headers=H)
        assert r.status_code == 409 and "już trwa" in r.json()["detail"]
        assert c.get(f"/ai/{dostawca}/status").json()["logowanie_w_toku"] is True


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_polacz_ponownie_w_trakcie_kolejnej_proby_na_odrzuconym_koncie(api, dostawca):
    """Kolejka co jakiś czas próbuje jeszcze raz na odrzuconym koncie. Dopóki praca nie ruszy, okno nie udaje, że konto
    jest połączone, a „Połącz ponownie” działa. Spóźniona odmowa starej próby nie psuje świeżego logowania."""
    c, u, _ = api
    acct = polacz_w_przegladarce(c, u, dostawca)
    u.oznacz_wygasle(dostawca, acct)
    od = time.monotonic()
    assert u.konto_mimo_odrzucenia(dostawca) is not None
    st = c.get(f"/ai/{dostawca}/status").json()
    assert (st["zalogowany"], st["wygaslo"]) == (False, True)
    polacz_w_przegladarce(c, u, dostawca)
    u.oznacz_wygasle(dostawca, acct, od=od)
    st = c.get(f"/ai/{dostawca}/status").json()
    assert (st["zalogowany"], st["wygaslo"]) == (True, False)
    u.oznacz_wygasle(dostawca, acct, od=time.monotonic())  # odmowa dla nowego logowania liczy się jak zawsze
    assert c.get(f"/ai/{dostawca}/status").json()["wygaslo"] is True


def test_udana_proba_na_odrzuconym_koncie_znowu_je_laczy(api):
    c, u, _ = api
    acct = polacz_w_przegladarce(c, u, "chatgpt")
    u.oznacz_wygasle("chatgpt", acct)
    assert u.konto_mimo_odrzucenia("chatgpt") is not None
    u.konto_dziala(acct)
    st = c.get("/ai/chatgpt/status").json()
    assert (st["zalogowany"], st["wygaslo"]) == (True, False)
    r = c.post("/ai/chatgpt/logowanie", headers=H)
    assert r.status_code == 409 and "już połączone" in r.json()["detail"]
