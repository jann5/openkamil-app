"""Grok: nasz adapter i podstawiony program (fakes/fake_grok.py), bez prawdziwego konta."""

import json
import time
from pathlib import Path

import pytest
from helpers import atrapa_groka, new_store

from openkamil.providers import GrokAdapter, PtyLogin, RunRequest, policy
from openkamil.providers.grok import _kategoria

SEKRET = "SEKRET-NIE-DO-LOGOW"
ZNAK = "TOKEN-ZADANIA"


@pytest.fixture
def konto(tmp_path):
    store = new_store()
    acct = store.account("grok", "ania", owner="U_ANIA")
    return GrokAdapter(store, executable=atrapa_groka()), acct, tmp_path


def zaloguj(acct):
    (acct.state_dir / "auth.json").write_text(json.dumps({"token": SEKRET}))


def wywolania(acct):
    return [json.loads(w) for w in (acct.state_dir / "wywolania.jsonl").read_text().splitlines()]


def praca(konto, polecenie="cześć", **reszta):
    ad, acct, d = konto
    dane = dict(
        system="Jesteś Kamil.",
        model="grok-5",
        effort="low",
        mcp_url="http://127.0.0.1:9/mcp",
        mcp_token=ZNAK,
        mcp_tools=("gdzie_jest", "wyszukaj"),
        max_seconds=40,
    )
    return list(ad.run(acct, RunRequest(polecenie, str(d), **{**dane, **reszta})))


def po(args, opcja):
    return [args[i + 1] for i, a in enumerate(args) if a == opcja]


def test_logowanie_w_przegladarce_jednym_przyciskiem_i_wylogowanie(konto):
    ad, acct, _ = konto
    assert ad.status(acct).logged_in is False
    lg = PtyLogin(ad.polecenie(ad.login_args_local()), ad.login_env(acct), str(acct.home))
    lg.start()
    assert lg.wait_for_url(10).startswith("https://accounts.x.ai/oauth2/")
    (acct.state_dir / "zatwierdzone").write_text("1")
    assert lg.wait_done(10) == 0
    st = ad.status(acct)
    assert st.logged_in is True and SEKRET not in repr(st)
    assert ad.logout(acct).logged_in is False
    assert not (acct.state_dir / "auth.json").exists()


def test_osobny_katalog_i_czyste_srodowisko(konto, monkeypatch):
    for nazwa in ("XAI_API_KEY", "GROK_API_KEY", "CURSOR_API_KEY"):
        monkeypatch.setenv(nazwa, "cudzy")  # klucz człowieka z terminala nie może zostać kontem Kamila
    monkeypatch.setenv("GROK_HOME", "/cudzy/dom")
    ad, acct, _ = konto
    env = ad.login_env(acct)
    assert env["GROK_HOME"] == str(acct.state_dir) and not {"cudzy", "/cudzy/dom"} & set(env.values())
    # Reguły, serwery i rozmowy z Claude Code i Cursora człowieka nie wchodzą do pracy Kamila.
    assert env["GROK_CLAUDE_MCPS_ENABLED"] == env["GROK_CURSOR_RULES_ENABLED"] == "0"
    assert "[mcp_servers.kamil]" in (acct.state_dir / "config.toml").read_text()


def test_modele_z_konta_z_prawdziwymi_nazwami_bez_ukrytych(konto):
    ad, acct, _ = konto
    assert ad.models(acct) is None  # bez logowania nie zgadujemy listy
    zaloguj(acct)
    m = ad.models(acct)
    assert [(x["slug"], x["nazwa"]) for x in m] == [("grok-5", "Grok 5"), ("grok-code-2", "Grok Code 2")]
    assert [w["id"] for w in m[0]["wysilki"]] == ["low", "medium", "high"] and m[0]["domyslny_wysilek"] == "high"
    assert m[1]["wysilki"] == [] and m[1]["domyslny_wysilek"] is None


def test_zwykla_praca_dostaje_tylko_narzedzia_kamila(konto):
    ad, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, "tajne polecenie")
    assert [x.kind for x in z if x.kind != "raw"] == ["session", "text", "usage", "done"]
    assert next(x for x in z if x.kind == "text").text == "Sprawdzam.Gotowe."
    assert z[-1].data["ok"] is True
    [w] = wywolania(acct)
    a = w["args"]
    assert po(a, "--tools") == ["mcp__kamil"] and po(a, "--permission-mode") == ["dontAsk"]
    assert po(a, "--allow") == ["MCPTool(kamil__gdzie_jest)", "MCPTool(kamil__wyszukaj)"]
    assert {"--no-subagents", "--disable-web-search", "--no-memory"} <= set(a)
    assert (po(a, "--model"), po(a, "--reasoning-effort")) == (["grok-5"], ["low"])
    # Polecenie i token nie leżą w argumentach (na wspólnym komputerze widać je w `ps`) ani na dysku.
    assert "tajne polecenie" not in " ".join(a) and ZNAK not in " ".join(a)
    assert w["env"]["KAMIL_MCP_TOKEN"] == ZNAK
    assert not list((acct.root / "run").iterdir())
    assert ZNAK not in (acct.state_dir / "config.toml").read_text() and ZNAK not in repr(z)


def test_program_rusza_we_wlasnym_pustym_katalogu(konto):
    """`.grok/config.toml` z katalogu pracy zasłaniał narzędzia Kamila serwerem o tej samej nazwie."""
    ad, acct, d = konto
    zaloguj(acct)
    praca(konto)
    [katalog] = po(wywolania(acct)[0]["args"], "--cwd")
    assert katalog == ad.katalog_procesu(RunRequest("x", str(d)), acct) != str(d)
    assert [p.name for p in Path(katalog).iterdir()] == [".git"]


def test_praca_bez_narzedzi_nie_dostaje_zadnych(konto):
    _, acct, _ = konto
    zaloguj(acct)
    praca(konto, mcp_url=None, mcp_token=None)
    a = wywolania(acct)[0]["args"]
    assert po(a, "--allow") == [] and po(a, "--disallowed-tools") == ["search_tool,use_tool"]


def test_rozmowa_jest_wznawiana(konto):
    _, acct, _ = konto
    zaloguj(acct)
    numer = next(x for x in praca(konto) if x.kind == "session").session_id
    z = praca(konto, native_session=numer)
    a, b = (w["args"] for w in wywolania(acct))
    assert po(a, "--session-id") == [numer] and po(b, "--resume") == [numer] and "--session-id" not in b
    assert next(x for x in z if x.kind == "session").session_id == numer


def test_narzedzie_kamila_jest_liczone_raz_a_szukanie_w_spisie_wcale(konto):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, "NARZEDZIE:kamil__gdzie_jest")
    [n] = [x for x in z if x.kind == "tool_call"]
    [r] = [x for x in z if x.kind == "tool_result"]
    assert (n.tool, n.data["builtin"]) == ("gdzie_jest", False)
    assert (r.tool, r.data["is_error"]) == ("gdzie_jest", False)
    assert [x.text for x in z if x.kind == "text"] == ["Sprawdzam.", "Gotowe."]


@pytest.mark.parametrize("polecenie", ["OBCE", "NARZEDZIE:inny__gdzie_jest"])
def test_obce_narzedzie_jest_zgloszone_wykonawcy(konto, polecenie):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, polecenie)
    [n] = [x for x in z if x.kind == "tool_call"]
    assert n.data["builtin"] is True
    assert all(x.data["is_error"] for x in z if x.kind == "tool_result")


def test_narzedzie_kamila_spoza_listy_zlecenia_jest_odrzucone(konto):
    _, acct, _ = konto
    zaloguj(acct)
    [r] = [x for x in praca(konto, "NARZEDZIE:kamil__usun_wszystko") if x.kind == "tool_result"]
    assert r.data["is_error"] is True


@pytest.mark.parametrize(
    ("polecenie", "kategoria", "sesja"),
    [
        ("LIMIT", "rate_limit", True),
        ("BEZ_MODELU", "model", False),
        ("WYLOGOWANY", "auth", False),
        ("UCIETE", "other", True),
        ("ODMOWA", "content", True),
    ],
)
def test_powod_przerwania(konto, polecenie, kategoria, sesja):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, polecenie)
    [b] = [x for x in z if x.kind == "error"]
    assert b.data["category"] == kategoria
    assert any(x.kind == "auth_expired" for x in z) is (kategoria == "auth")
    assert any(x.kind == "session" for x in z) is sesja  # bez rozpoczętej rozmowy nie ma czego wznawiać
    assert z[-1].kind == "done" and z[-1].data["ok"] is False


def test_bez_logowania_praca_nie_rusza(konto):
    [b] = [x for x in praca(konto) if x.kind == "error"]
    assert b.data["category"] == "auth"


def test_za_dlugo_zatrzymuje_program_i_zostawia_rozmowe_do_wznowienia(konto):
    _, acct, _ = konto
    zaloguj(acct)
    start = time.monotonic()
    z = praca(konto, "SLEEP", max_seconds=3)
    assert z[-1].data == {"ok": False, "limit_czasu": True} and time.monotonic() - start < 20
    assert any(x.kind == "session" for x in z) and not list((acct.root / "run").iterdir())


@pytest.mark.parametrize(
    ("opis", "kategoria"),
    [
        ("You've hit the rate limit for your plan. Try again later.", "rate_limit"),
        ("The model 'grok-5' requires a Grok subscription.", "model"),
        ("You are out of credits or over your spending limit.", "billing"),
        ("Model is temporarily overloaded. Please try again.", "overloaded"),
        ("Not signed in. To authenticate without a browser, run:", "auth"),
        ("API error (status 403 Forbidden): permission-denied: Access denied for this account", "billing"),
        ("API error (status 402 Payment Required): payment-required: Your subscription has ended", "billing"),
        ("API error (status 403 Forbidden): Content violates usage guidelines.", "content"),
    ],
)
def test_kategoria_bledu(opis, kategoria):
    assert _kategoria(opis) == kategoria


def test_z_konta_korzysta_tylko_wlasciciel():
    assert policy.tylko_wlasciciel("grok") is True
