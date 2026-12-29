"""GitHub Copilot: prawdziwa oficjalna biblioteka i nasz most, program podstawiony (fakes/fake_copilot.py)."""

import json
import time
from datetime import UTC, datetime

import pytest
from helpers import atrapa_copilota, new_store

from openkamil.providers import CopilotAdapter, PtyLogin, RunRequest, policy
from openkamil.providers.copilot import _kategoria

SEKRET = "SEKRET-NIE-DO-LOGOW"


@pytest.fixture
def konto(tmp_path):
    store = new_store()
    acct = store.account("copilot", "ania", owner="U_ANIA")
    return CopilotAdapter(store, executable=atrapa_copilota(tmp_path)), acct, tmp_path


def zaloguj(acct):
    (acct.state_dir / "config.json").write_text(json.dumps({"token": SEKRET}))


def tryb(acct, **dane):
    (acct.state_dir / "tryb.json").write_text(json.dumps(dane))


def zadania(acct, metoda):
    linie = (acct.state_dir / "zadania.jsonl").read_text().splitlines()
    return [z["p"] for z in map(json.loads, linie) if z["metoda"] == metoda]


def praca(konto, polecenie="cześć", **reszta):
    ad, acct, d = konto
    dane = dict(
        system="Jesteś Kamil.",
        model="claude-sonnet-5.6",
        effort="low",
        mcp_url="http://127.0.0.1:9/mcp",
        mcp_token="TOKEN-ZADANIA",
        mcp_tools=("gdzie_jest", "wyszukaj"),
        max_seconds=40,
    )
    return list(ad.run(acct, RunRequest(polecenie, str(d), **{**dane, **reszta})))


def blad(zdarzenia):
    [b] = [z for z in zdarzenia if z.kind == "error"]
    return b.data["category"]


def test_logowanie_w_przegladarce_jednym_przyciskiem_i_wylogowanie(konto):
    ad, acct, _ = konto
    assert ad.status(acct).logged_in is False
    lg = PtyLogin(ad.login_argv(), ad.login_env(acct), str(acct.home))
    lg.start()
    assert lg.wait_for_url(10).startswith("https://github.com/login/")
    (acct.state_dir / "zatwierdzone").write_text("1")
    assert lg.wait_done(10) == 0  # program nie pyta, gdzie zapisać logowanie: odpowiedź jest w settings.json
    st = ad.status(acct)
    assert (st.logged_in, st.identity) == (True, "octocat")
    assert SEKRET not in repr(st)
    assert ad.logout(acct).logged_in is False
    assert not (acct.state_dir / "config.json").exists()


def test_osobny_katalog_i_czyste_srodowisko(konto, monkeypatch):
    for nazwa in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.setenv(nazwa, "cudzy")  # logowanie człowieka z terminala nie może zostać kontem Kamila
    ad, acct, _ = konto
    env = ad.login_env(acct)
    assert env["COPILOT_HOME"] == str(acct.state_dir) and env["COPILOT_DISABLE_KEYTAR"] == "1"
    assert "cudzy" not in env.values()


def test_modele_z_konta_z_prawdziwymi_nazwami_bez_wylaczonych(konto):
    ad, acct, _ = konto
    zaloguj(acct)
    m = ad.models(acct)
    assert [(x["slug"], x["nazwa"]) for x in m] == [
        ("auto", "Auto"),
        ("claude-sonnet-5.6", "Claude Sonnet 5.6"),
        ("gpt-6-mini", "GPT-6 mini"),
    ]
    assert [w["id"] for w in m[1]["wysilki"]] == ["low", "medium", "high"] and m[1]["domyslny_wysilek"] == "medium"
    assert m[0]["wysilki"] == []


def test_limit_to_miesieczna_pula_planu(konto):
    ad, acct, _ = konto
    zaloguj(acct)
    reset = int(datetime(2027, 1, 1, tzinfo=UTC).timestamp())
    assert ad.okna_limitu(acct) == [{"nazwa": "miesiac", "procent": 25, "reset": reset}]
    tryb(acct, limit={"isUnlimitedEntitlement": True})
    assert ad.okna_limitu(acct) == []


def test_zwykla_praca_dostaje_tylko_narzedzia_kamila(konto):
    ad, acct, d = konto
    zaloguj(acct)
    z = praca(konto)
    assert [x.text for x in z if x.kind == "text"] == ["Sprawdzam.", "Gotowe."]
    assert z[-1].kind == "done" and z[-1].data["ok"] is True
    assert next(x for x in z if x.kind == "session").session_id
    [s] = zadania(acct, "session.create")
    assert sorted(s["tools"]["availableTools"]) == ["mcp:kamil-gdzie_jest", "mcp:kamil-wyszukaj"]
    assert s["tools"]["largeOutput"]["maxSizeBytes"] >= 200_000  # długi wynik trafia do modelu, a nie do pliku
    assert list(s["mcp"]["servers"]) == ["kamil"]
    assert (s["model"], s["inference"]["reasoningEffort"]) == ("claude-sonnet-5.6", "low")
    # Pusty start: nic z komputera człowieka ani z jego repozytoriów nie wchodzi do rozmowy.
    assert s["enableConfigDiscovery"] is False and s["instructions"] == {"onDemandDiscovery": False}
    assert s["skills"] == {"enabled": False} and s["hooks"] == {"enableRepositoryHooks": False}
    assert s["state"]["memory"] == {"enabled": False} and s["github"] == {"telemetryEnabled": False}
    assert "TOKEN-ZADANIA" not in repr(z) and SEKRET not in repr(z)


def test_praca_bez_narzedzi_nie_dostaje_zadnych(konto):
    _, acct, _ = konto
    zaloguj(acct)
    praca(konto, mcp_url=None, mcp_token=None)
    [s] = zadania(acct, "session.create")
    assert s["tools"]["availableTools"] == [] and not s["mcp"].get("servers")


def test_rozmowa_jest_wznawiana(konto):
    _, acct, _ = konto
    zaloguj(acct)
    praca(konto, native_session="stara-rozmowa")
    assert [p["sessionId"] for p in zadania(acct, "session.resume")] == ["stara-rozmowa"]


def test_narzedzie_kamila_jest_dopuszczone_i_liczone_raz(konto):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, "NARZEDZIE:kamil-gdzie_jest")
    [n] = [x for x in z if x.kind == "tool_call"]
    assert n.tool == "gdzie_jest" and n.data["builtin"] is False
    assert any(x.kind == "tool_result" and x.data["is_error"] is False for x in z)


@pytest.mark.parametrize(
    "polecenie",
    [
        "OBCE",  # wbudowana powłoka programu
        "NARZEDZIE:kamil-usun_wszystko",  # nasz serwer, ale nazwa spoza listy tego zlecenia
        "NARZEDZIE:inny-gdzie_jest",  # dobra nazwa na obcym serwerze
    ],
)
def test_narzedzie_spoza_listy_jest_odrzucone(konto, polecenie):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, polecenie)
    [n] = [x for x in z if x.kind == "tool_call"]
    assert n.data["builtin"] is True  # wykonawca widzi próbę użycia obcego narzędzia
    assert not any(x.kind == "tool_result" for x in z)
    [d] = zadania(acct, "session.permissions.handlePendingPermissionRequest")
    assert d["result"]["kind"] == "reject"


@pytest.mark.parametrize(
    ("polecenie", "kategoria"),
    [
        ("LIMIT", "rate_limit"),
        ("FIRMA", "policy"),
        ("TRESC", "content"),
        ("BEZ_MODELU", "model"),
        ("WYLOGOWANY", "auth"),
    ],
)
def test_powod_przerwania(konto, polecenie, kategoria):
    _, acct, _ = konto
    zaloguj(acct)
    z = praca(konto, polecenie)
    assert blad(z) == kategoria
    assert any(x.kind == "auth_expired" for x in z) is (kategoria == "auth")
    assert z[-1].kind == "done" and z[-1].data["ok"] is False


def test_bez_logowania_praca_nie_rusza(konto):
    _, acct, _ = konto
    assert blad(praca(konto)) == "auth"
    assert zadania(acct, "session.create") == []


def test_za_dlugo_zatrzymuje_most_i_program(konto):
    _, acct, _ = konto
    zaloguj(acct)
    start = time.monotonic()
    z = praca(konto, "SLEEP", max_seconds=4)
    assert z[-1].data == {"ok": False, "limit_czasu": True} and time.monotonic() - start < 20


@pytest.mark.parametrize(
    ("dane", "kategoria"),
    [
        ({"opis": "Copilot CLI has been disabled by your organization."}, "policy"),
        ({"opis": "Contact your enterprise administrator: this feature is not enabled."}, "policy"),
        ({"rodzaj": "authentication", "opis": "Token rejected by policy service"}, "auth"),
        ({"rodzaj": "policy", "opis": "Model blocked."}, "policy"),
        ({"opis": "Access denied by policy settings"}, "policy"),
        ({"opis": "This model is restricted by your enterprise policies."}, "policy"),
        # to samo słowo „policy”, ale firma niczego nie zablokowała
        ({"kod": "content_policy_violation", "opis": "The request was rejected."}, "content"),
        ({"opis": "The response was filtered due to the prompt triggering our content management policy."}, "content"),
        ({"rodzaj": "policy", "opis": "Your prompt was flagged as violating our usage policy."}, "content"),
        ({"opis": "Request blocked: violates our usage policies"}, "content"),
        ({"status": 400, "kod": "content_policy_violation"}, "content"),
        ({"status": 429, "opis": "See our privacy policy. Rate limit exceeded"}, "rate_limit"),
        ({"rodzaj": "quota", "opis": "Limit reached, see the fair use policy"}, "rate_limit"),
        ({"tresc": True, "opis": "Blocked by your organization's data policy."}, "content"),
        ({"rodzaj": "query", "opis": "See our privacy policy for details."}, "other"),
        ({"status": 429, "opis": "Too many requests under your organization's policy."}, "rate_limit"),
        ({"kod": "user_model_rate_limited_policy", "opis": "Slow down."}, "rate_limit"),
        ({"opis": "You have hit your weekly limit under the fair use policy."}, "rate_limit"),
        ({"opis": "Your organization has blocked further usage: monthly quota reached."}, "rate_limit"),
        ({"status": 402, "opis": "Add credits, see our billing policy."}, "billing"),
        ({"status": 402, "opis": "Payment required"}, "billing"),
        ({"opis": "You are not licensed to use Copilot."}, "billing"),
        ({"rodzaj": "authentication", "kod": "not-licensed", "status": 403}, "billing"),
        ({"opis": "Copilot Pro trials have been temporarily paused. Please upgrade your account."}, "billing"),
        ({"status": 403, "opis": "Forbidden"}, "billing"),
        (
            {
                "status": 403,
                "opis": "You are not authorized to use this Copilot feature, it requires an enterprise or organization policy to be enabled.",
            },
            "policy",
        ),
        ({"status": 503, "opis": "try later"}, "overloaded"),
        ({"status": 429, "opis": "slow down"}, "rate_limit"),
    ],
)
def test_kategoria_bledu(dane, kategoria):
    assert _kategoria(dane) == kategoria


def test_z_konta_korzysta_tylko_wlasciciel_a_claude_i_chatgpt_bez_zmian():
    assert policy.tylko_wlasciciel("copilot") is True
    assert not policy.tylko_wlasciciel("claude") and not policy.tylko_wlasciciel("codex")
