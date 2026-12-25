"""Program dostawcy nie odpowiedział na pytanie o stan konta (obciążony komputer, padł): to nie jest „wylogowany”."""

import subprocess

import pytest
from test_api import H, api, komputer  # noqa: F401
from test_wykonawca import srodowisko, zaloguj  # noqa: F401

from openkamil.ai.logowanie import LogowanieAi
from openkamil.providers import base
from openkamil.wykonawca import wykonaj_tekst

PROV = {"claude": "claude", "chatgpt": "codex"}


@pytest.fixture
def zajety(monkeypatch):
    """Po `zajety()` pytania o stan konta przekraczają czas (Claude) albo program pada (kod 137); reszta działa."""
    prawdziwe = base.ProviderAdapter._krotkie

    def wlacz(czym: str = "czas"):
        def krotkie(self, args, env, cwd, timeout):
            if list(args)[-2:] in (["auth", "status"], ["login", "status"]):
                if czym == "czas":
                    raise subprocess.TimeoutExpired(args, timeout)
                return subprocess.CompletedProcess(args, -9 if czym == "zabity" else 137, "", "")
            return prawdziwe(self, args, env, cwd, timeout)

        monkeypatch.setattr(base.ProviderAdapter, "_krotkie", krotkie)

    return wlacz


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
@pytest.mark.parametrize("czym", ["czas", "zabity", "kod 137"])
def test_zlecenie_rusza_mimo_braku_odpowiedzi(srodowisko, zajety, caplog, dostawca, czym):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, dostawca)
    zajety(czym)
    w = wykonaj_tekst("Poukładaj to jakoś", usluga=u, katalog_pracy=d)
    assert w.ok and w.dostawca == dostawca and w.polacz_ponownie is None
    assert "wygas" not in w.tekst.lower()
    if czym == "czas":
        assert "nie udało się sprawdzić (TimeoutExpired)" in caplog.text


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_ekran_pokazuje_ostatni_pewny_stan_takze_po_restarcie(srodowisko, zajety, dostawca):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, dostawca)
    zajety()
    k = c.get(f"/ai/{dostawca}/status").json()
    assert k["zalogowany"] and not k["wygaslo"]
    nowa = LogowanieAi(u.store, u.adaptery)  # aplikacja uruchomiona ponownie na zajętym komputerze
    k = nowa.status(dostawca)
    assert k["zalogowany"] and not k["wygaslo"]
    assert nowa.konto_do_ponownego(dostawca) is None and nowa.konto_do_pracy(dostawca) is not None
    nowa.zamknij()


@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_pewna_odpowiedz_ze_logowania_nie_ma_nadal_prosi_o_polaczenie(srodowisko, zajety, dostawca):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, dostawca)
    u.adaptery[PROV[dostawca]].logout(u.store.account(PROV[dostawca], "lokalny", "lokalny"))
    w = wykonaj_tekst("Poukładaj to jakoś", usluga=u, katalog_pracy=d)
    assert not w.ok and w.polacz_ponownie == f"{dostawca}/lokalny"
    assert c.get(f"/ai/{dostawca}/status").json()["wygaslo"]
    zajety()  # potem brak odpowiedzi nie robi z niego połączonego konta
    assert not c.get(f"/ai/{dostawca}/status").json()["zalogowany"]


def test_naprawde_brak_logowania_przy_zajetym_komputerze_mowi_dostawca(srodowisko, zajety):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    u.adaptery["claude"].logout(u.store.account("claude", "lokalny", "lokalny"))
    zajety()
    w = wykonaj_tekst("STAJE_LOGOWANIE", usluga=u, katalog_pracy=d)
    assert not w.ok and w.polacz_ponownie == "claude/lokalny"


def test_pewne_konto_ma_pierwszenstwo_przed_niesprawdzonym(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    zaloguj(c, u, "chatgpt")
    (u.store.account("claude", "lokalny", "lokalny").root / "POLACZONE").unlink()
    monkeypatch.setattr(u.adaptery["claude"], "status", lambda acct: base.Status(False, sprawdzone=False))
    assert u.konto_do_pracy()[0] == "chatgpt"


def test_nowe_logowanie_nie_udaje_polaczonego_i_nie_ginie(api, zajety):  # noqa: F811
    c, u, store = api
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
    zajety()
    assert c.get("/ai/claude/status").json()["zalogowany"] is False  # jeszcze nic nie zatwierdzono
    ok = c.post("/ai/claude/kod", json={"kod": "GOOD-CODE"}, headers=H)
    assert ok.status_code == 200 and ok.json()["zalogowany"], ok.text
    assert (store.base / "claude" / "lokalny").exists()  # sprzątanie nie skasowało świeżego logowania


def test_konto_z_komputera_mowi_ze_program_nie_odpowiada(api, komputer, zajety):  # noqa: F811
    c, _, _ = api
    komputer[1]("claude")
    zajety()
    r = c.post("/ai/claude/komputer", headers=H)
    assert r.status_code == 503 and "Spróbuj za chwilę" in r.json()["detail"]
