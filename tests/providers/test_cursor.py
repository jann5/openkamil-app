"""Cursor: program `grok` 2.x z kontem Cursora. Reszta działa jak w test_grok.py."""

import json
import sys

import pytest
from helpers import new_store

from openkamil.providers import CursorAdapter, PolicyError, PtyLogin, RunRequest, policy

# Jak prawdziwy 2.0.30: klawisze czyta dopiero chwilę po narysowaniu menu, a w tym trybie Enter to tylko „\r”.
MENU = """
import sys, termios, time, tty
print("Choose a sign-in method\\n\\u25b6 " + sys.argv[1] + "\\n  Sign in with Grok\\n\\nContinue Enter", flush=True)
time.sleep(0.5)
tty.setraw(0, termios.TCSAFLUSH)
while sys.stdin.buffer.raw.read(1) != b"\\r":
    pass
print("Open this URL in a browser to sign in:\\r\\n  https://cursor.com/api/auth/login?x=1", flush=True)
time.sleep(30)
"""


@pytest.fixture
def konto(tmp_path):
    store = new_store()
    program = tmp_path / "bin" / "cursor-2.0.30"
    return CursorAdapter(store, executable=[str(program)]), store.account("cursor", "ania", owner="U_ANIA"), tmp_path


def po(args, opcja):
    return [args[i + 1] for i, a in enumerate(args) if a == opcja]


def argumenty(ad, acct, d, **reszta):
    req = RunRequest("tajne", str(d), mcp_token="T", mcp_tools=("gdzie_jest",), **reszta)
    ad.prepare(req, acct)
    try:
        return ad.run_args(req, acct)
    finally:
        ad.cleanup(req, acct)


def test_tylko_narzedzia_kamila(konto):
    a = argumenty(*konto, mcp_url="http://127.0.0.1:9/mcp")
    assert po(a, "--tools") == ["mcp__kamil"] and po(a, "--permission-mode") == ["dontAsk"]
    assert po(a, "--allow") == ["MCPTool(kamil__gdzie_jest)"]
    assert po(a, "--disallowed-tools") == ["ListMcpResources,FetchMcpResource"]
    assert "tajne" not in " ".join(a)


def test_praca_bez_narzedzi_odcina_tez_posrednikow(konto):
    [odciete] = po(argumenty(*konto, mcp_url=None), "--disallowed-tools")
    assert {"GetMcpTools", "CallMcpTool"} <= set(odciete.split(","))


def test_wspolna_czesc_programu_osobne_konto(konto):
    ad, acct, d = konto
    env = ad.login_env(acct)
    assert env["GROK_HOME"] == str(acct.state_dir)
    assert env["GROK_AGENT_HOST_RUNTIME_DIR"] == str(d / "cursor-srodowisko")


@pytest.mark.skipif(sys.platform == "win32", reason="atrapa menu używa termios")
@pytest.mark.parametrize(("pierwsza", "adres"), [("Sign in with Grok Build", True), ("Use an API key", False)])
def test_menu_logowania_kamil_zatwierdza_konto_cursora(konto, pierwsza, adres):
    ad, acct, _ = konto
    lg = PtyLogin([sys.executable, "-c", MENU, pierwsza], ad.login_env(acct), str(acct.home), ad.menu_logowania)
    lg.start()
    try:
        assert lg.wait_for_url(10 if adres else 1.5) == ("https://cursor.com/api/auth/login?x=1" if adres else None)
    finally:
        lg.cancel()


def test_stan_konta(konto):
    ad, *_ = konto
    nie = ad.parse_status(0, '{"status":"unauthenticated","isAuthenticated":false}')
    tak = ad.parse_status(0, 'Uwaga\n{"isAuthenticated":true,"email":"ania@example.test"}')
    assert (nie.logged_in, nie.sprawdzone) == (False, True)
    assert (tak.logged_in, tak.identity) == (True, "ania@example.test")
    assert ad.parse_status(1, "blad sieci").sprawdzone is False


def test_spis_mowi_jak_wolac_narzedzia(konto):
    assert "CallMcpTool" in konto[0].naglowek_spisu and "use_tool" not in konto[0].naglowek_spisu


def test_konto_tylko_dla_wlasciciela_i_tylko_na_jego_komputerze():
    policy.check("cursor", "client_runtime", "U_A", "U_A")
    for tryb, kto in (("client_runtime", "U_B"), ("kamil_hosted", "U_A")):
        with pytest.raises(PolicyError):
            policy.check("cursor", tryb, kto, "U_A", dedicated_container=True)
    assert json.dumps(policy.POLICIES["cursor"].source)
