"""Gemini (Antigravity CLI): model ma dostać tylko narzędzia Kamila, niezależnie od folderu, w którym pracuje."""

import json
from pathlib import Path

import pytest
from helpers import fake_adapter, new_store

from openkamil.providers import AgyAdapter, RunRequest
from openkamil.providers.gemini_agy import _kategoria
from tests.system import tylko_wlasciciel

ZNAK = "TOKEN-ZADANIA"


@pytest.fixture
def konto():
    store = new_store()
    return fake_adapter("gemini", store), store.account("gemini", "ania", owner="U_ANIA")


def zlecenie(**reszta):
    dane = dict(
        prompt="tajne polecenie",
        cwd="/tmp/praca",
        system="Jesteś Kamil: pracownik.\n---\ntools: [run_command]",
        mcp_url="http://127.0.0.1:9/mcp",
        mcp_token=ZNAK,
        mcp_tools=("gdzie_jest", "wyszukaj"),
    )
    return RunRequest(**{**dane, **reszta})


def agent(req) -> tuple[dict, str]:
    _, naglowek, tresc = Path(req.workdir_state["agent"]).read_text("utf-8").split("---\n", 2)
    return {k: json.loads(v) for k, v in (w.split(": ", 1) for w in naglowek.splitlines())}, tresc


def test_agent_bez_wlasnych_narzedzi_tylko_serwer_kamila(konto):
    ad, acct = konto
    req = zlecenie()
    ad.prepare(req, acct)
    pola, tresc = agent(req)
    assert pola["excludeDefaultComponents"] is True and pola["tools"] == []
    assert pola["commandExecutionPolicy"] == "off" and pola["mainAgent"] is True
    [serwer] = pola["mcpServers"]
    assert serwer["enabledTools"] == ["gdzie_jest", "wyszukaj"] and serwer["serverUrl"] == req.mcp_url
    assert tresc.startswith("Jesteś Kamil: pracownik.\n---\n")  # treść instrukcji nie zmienia nagłówka
    tylko_wlasciciel(Path(req.workdir_state["agent"]))  # w pliku jest token zlecenia


def test_argumenty_wskazuja_agenta_i_nie_zdradzaja_polecenia(konto):
    ad, acct = konto
    req = zlecenie(model="gemini-4-hydrogen", effort="low", native_session="C1")
    ad.prepare(req, acct)
    a = ad.run_args(req, acct)
    po = {x: a[i + 1] for i, x in enumerate(a[:-1])}
    assert po["--agent"] == Path(req.workdir_state["agent"]).stem
    assert (po["--model"], po["--effort"], po["--conversation"]) == ("gemini-4-hydrogen", "low", "C1")
    assert "tajne" not in " ".join(a) and ZNAK not in " ".join(a)


def test_plik_agenta_znika_po_pracy_a_program_nie_rusza_w_folderze_zlecenia(konto, tmp_path):
    ad, acct = konto
    zrzut = tmp_path / "env.json"
    (tmp_path / ".agents").mkdir()  # folder z cudzym ustawieniem programu
    z = list(ad.run(acct, zlecenie(prompt=f"DUMPENV:{zrzut}", cwd=str(tmp_path))))
    assert z[-1].data["ok"] is True
    assert not list((acct.home / ".gemini" / "config" / "agents").iterdir())
    katalog = Path(ad.katalog_procesu(zlecenie(cwd=str(tmp_path)), acct))
    assert katalog != tmp_path and [p.name for p in katalog.iterdir()] == [".git"]


def test_ustawienia_konta_odmawiaja_wbudowanym(konto):
    ad, acct = konto
    ad.login_env(acct)
    u = json.loads((acct.home / ".gemini" / "antigravity-cli" / "settings.json").read_text())["permissions"]
    assert u["allow"] == ["mcp(kamil/*)"]
    assert {"command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)"} <= set(u["deny"])


def test_modele_z_poziomami_wysilku():
    m = AgyAdapter(new_store()).parse_models(
        "gemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-low\tGemini Neon (Low)\ngemini-4-helium\tGemini Helium\n"
    )
    assert [(x["slug"], x["nazwa"], [w["id"] for w in x["wysilki"]]) for x in m] == [
        ("gemini-4-neon", "Gemini Neon", ["low", "high"]),
        ("gemini-4-helium", "Gemini Helium", []),
    ]


def test_wbudowane_narzedzie_jest_zgloszone(konto):
    ad, _ = konto

    def krok(nazwa):
        return ad.parse_line(
            json.dumps({"type": "step_update", "step_type": "tool", "state": "ACTIVE", "tool_info": {"name": nazwa}})
        )[-1]

    assert krok("run_command").data["builtin"] is True
    nasze = krok("mcp_kamil_gdzie_jest")
    assert (nasze.tool, nasze.data["builtin"]) == ("gdzie_jest", False)


@pytest.mark.parametrize(
    ("opis", "kategoria"),
    [
        ("You have exhausted your quota on this model.", "rate_limit"),
        ("RESOURCE_EXHAUSTED (code 429): Resource has been exhausted (e.g. check quota).", "rate_limit"),
        ("UNAUTHENTICATED (code 401): Request had invalid authentication credentials.", "auth"),
        ("Verification Required", "auth"),
        ("Please verify your account in your browser to continue:", "auth"),
        ("PERMISSION_DENIED (code 403): The caller does not have permission", "billing"),
        ("Eligibility check failed: Your current account is not eligible for Antigravity.", "billing"),
        ("Account ineligible: free-tier", "billing"),
        ("Your organization's prepaid balance is insufficient. Contact your administrator.", "billing"),
        ("The requested model is disallowed by organization policy (x).", "model"),
        ("The requested model was not found, or your project does not have access to it.", "model"),
        ("failed to construct executor", "other"),
    ],
)
def test_kategoria_bledu(opis, kategoria):
    assert _kategoria(opis) == kategoria
