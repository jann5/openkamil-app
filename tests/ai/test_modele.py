"""Model i wysiłek myślowy: katalog z CLI dostawcy i przekazanie wyboru do procesu zlecenia."""

import json

from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil.wykonawca import wykonaj_tekst


def argumenty(u, prov):
    acct = u.store.account(prov, "lokalny", "lokalny")
    return json.loads((acct.state_dir / "ostatnie_argumenty.json").read_text())


def test_katalog_chatgpt_z_codexa_widoczne_w_kolejnosci_priorytetu(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "chatgpt")
    r = c.get("/ai/chatgpt/modele")
    assert r.status_code == 200, r.text
    m = r.json()["modele"]
    assert [x["slug"] for x in m] == ["gpt-a", "gpt-b"]  # „hide” pominięty, kolejność z priority
    # Nazwa dokładnie z katalogu, bez opisów i ocen.
    assert m[0]["nazwa"] == "GPT-A" and m[0]["opis"] is None and m[0]["domyslny_wysilek"] == "low"
    assert [w["id"] for w in m[0]["wysilki"]] == ["low", "medium", "high", "xhigh", "max", "ultra"]
    assert m[0]["wysilki"][-1] == {"id": "ultra", "opis": None}
    assert [w["id"] for w in m[1]["wysilki"]] == ["low", "medium"]


def test_katalog_jest_trzymany_na_koncie_i_odswiezany_na_zadanie(srodowisko, monkeypatch):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "chatgpt")
    wywolania = []
    ad = u.adaptery["codex"]
    oryginal = ad.models
    monkeypatch.setattr(ad, "models", lambda acct: wywolania.append(1) or oryginal(acct))
    c.get("/ai/chatgpt/modele")
    c.get("/ai/chatgpt/modele")
    assert len(wywolania) == 1
    c.get("/ai/chatgpt/modele?odswiez=true")
    assert len(wywolania) == 2


def test_katalog_claude_z_pomocy_cli(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    m = c.get("/ai/claude/modele").json()["modele"]
    na_liscie = [x for x in m if not x["zapisany"]]
    assert [(x["slug"], x["nazwa"]) for x in na_liscie] == [
        ("claude-fable-5-2", "Fable 5.2"),
        ("claude-opus-5-6", "Opus 5.6"),
        ("claude-sonnet-5-6", "Sonnet 5.6"),
        ("claude-haiku-5-5", "Haiku 5.5"),
    ]
    assert [x["slug"] for x in m if x["zalecany"]] == ["claude-sonnet-5-6"]
    # Dawne wybory działają dalej, ale nie stoją na liście. Zanim program poda model, widać sam skrót.
    assert [x["slug"] for x in m if x["zapisany"]] == ["plan", "fable", "opus", "sonnet", "haiku"]
    assert m[6]["nazwa"] == "Opus"
    assert all(x["opis"] is None for x in m)  # żadnych ocen
    for x in m:
        assert x["wysilki"] == [{"id": w, "opis": None} for w in ("low", "medium", "high", "xhigh", "max")]


def test_katalog_bez_konta_404(srodowisko):  # noqa: F811
    c, _, _ = srodowisko
    assert c.get("/ai/chatgpt/modele").status_code == 404
    assert c.get("/ai/nieznany/modele").status_code in (400, 404)


def test_model_i_wysilek_z_aplikacji_dochodza_do_codexa(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "chatgpt")
    r = c.post(
        "/ai/zlecenie",
        json={"tekst": "Zrób listę", "dostawca": "chatgpt", "model": "gpt-a", "wysilek": "ultra"},
        headers=H,
    )
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    a = argumenty(u, "codex")
    assert a[a.index("-m") + 1] == "gpt-a"
    assert 'model_reasoning_effort="ultra"' in a


def test_wysilek_spoza_modelu_nie_idzie_do_cli_a_model_nie_jest_podmieniany(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "chatgpt")
    # gpt-b nie ma „ultra”: model idzie, wysiłek nie (działa domyślny wysiłek modelu).
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="chatgpt", model="gpt-b", wysilek="ultra")
    assert w.ok
    a = argumenty(u, "codex")
    assert a[a.index("-m") + 1] == "gpt-b" and not any("model_reasoning_effort" in x for x in a)
    # Model spoza katalogu idzie tak, jak go wybrano: nie podmieniamy go po cichu na inny.
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="chatgpt", model="gpt-zmyslony", wysilek="low")
    a = argumenty(u, "codex")
    assert a[a.index("-m") + 1] == "gpt-zmyslony" and 'model_reasoning_effort="low"' in a


def test_bez_wyboru_domyslny_model_z_poziomem_medium(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="claude")
    a = argumenty(u, "claude")
    assert a[a.index("--model") + 1] == "claude-sonnet-5-6" and a[a.index("--effort") + 1] == "medium"
    # Sam poziom: domyślny model z tym poziomem.
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="claude", wysilek="high")
    a = argumenty(u, "claude")
    assert a[a.index("--model") + 1] == "claude-sonnet-5-6" and a[a.index("--effort") + 1] == "high"
    zaloguj(c, u, "chatgpt")
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="chatgpt")
    a = argumenty(u, "codex")
    assert a[a.index("-m") + 1] == "gpt-b" and 'model_reasoning_effort="medium"' in a


def test_model_wybrany_pelna_nazwa_dochodzi_do_claude(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="claude", model="claude-sonnet-5-6", wysilek="medium")
    a = argumenty(u, "claude")
    assert a[a.index("--model") + 1] == "claude-sonnet-5-6" and a[a.index("--effort") + 1] == "medium"


def test_model_z_planu_wybrany_wprost_idzie_bez_flagi_modelu(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="claude", model="plan", wysilek="max")
    a = argumenty(u, "claude")
    assert a[a.index("--effort") + 1] == "max" and "--model" not in a
    wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="claude", model="opus", wysilek="low")
    a = argumenty(u, "claude")
    assert a[a.index("--model") + 1] == "opus" and a[a.index("--effort") + 1] == "low"


def test_wybrane_konto_zamiast_pierwszego_polaczonego(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    zaloguj(c, u, "chatgpt")
    assert wykonaj_tekst("x", usluga=u, katalog_pracy=d).dostawca == "claude"
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="chatgpt")
    assert (w.ok, w.dostawca) == (True, "chatgpt")


def test_niepolaczone_wybrane_konto_mowi_co_zrobic(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    w = wykonaj_tekst("x", usluga=u, katalog_pracy=d, dostawca="chatgpt")
    assert w.ok is False and "ChatGPT" in w.tekst and "Konta AI" in w.tekst


def test_zlecenie_odrzuca_dziwne_wartosci(srodowisko):  # noqa: F811
    c, _, _ = srodowisko
    zle = [
        {"tekst": "x", "dostawca": "nieznany"},
        {"tekst": "x", "model": 'gpt"; rm'},
        {"tekst": "x", "wysilek": "high\nx=1"},
        {"tekst": "x", "konto": "../inne"},
    ]
    for j in zle:
        assert c.post("/ai/zlecenie", json=j, headers=H).status_code == 422, j


def test_nowy_model_pojawia_sie_pod_swoja_nazwa_bez_ocen():
    from openkamil.providers import claude, codex, opisy

    assert opisy.nazwa_modelu("claude-opus-6") == "Opus 6"
    assert opisy.nazwa_modelu("claude-haiku-4-5-20251001") == "Haiku 4.5"
    assert opisy.nazwa_modelu("claude-opus-5-5[1m]") == "Opus 5.5" and opisy.nazwa_modelu("gpt-6.3-x") == "gpt-6.3-x"
    katalog = {
        "models": [
            {
                "slug": "gpt-x",
                "display_name": "GPT-X",
                "visibility": "list",
                "description": "Legacy fast model for simpler tasks.",
                "supported_reasoning_levels": [
                    {"effort": "medium", "description": "Balances speed"},
                    {"effort": "turbo"},
                ],
            }
        ]
    }
    m = codex.CodexAdapter.__new__(codex.CodexAdapter).parse_models(json.dumps(katalog))  # bez kont: sam parser
    assert (m[0]["nazwa"], m[0]["opis"]) == ("GPT-X", None)
    assert m[0]["wysilki"] == [{"id": "medium", "opis": None}, {"id": "turbo", "opis": None}]
    pomoc = """Options:
  --effort <level>  Effort level (low, medium, turbo)
  --model <model>   Provide an alias (e.g. 'opus', or 'nova') or a full name ('claude-nova-7').
  -n, --name <name>  Set a display name
"""
    m = claude.ClaudeAdapter.__new__(claude.ClaudeAdapter).parse_models(pomoc)
    nowe = [x for x in m if x["slug"] in ("nova", "claude-nova-7")]
    assert [(x["nazwa"], x["opis"], x["zapisany"]) for x in nowe] == [("Nova", None, False), ("Nova 7", None, False)]
    assert m[0]["wysilki"][-1] == {"id": "turbo", "opis": None}


def test_kazdy_z_czterech_modeli_claude_idzie_pelnym_identyfikatorem(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    for slug, nazwa in (
        ("claude-fable-5-2", "Fable 5.2"),
        ("claude-opus-5-6", "Opus 5.6"),
        ("claude-sonnet-5-6", "Sonnet 5.6"),
        ("claude-haiku-5-5", "Haiku 5.5"),
    ):
        r = c.post("/ai/zlecenie", json={"tekst": "x", "dostawca": "claude", "model": slug}, headers=H).json()
        a = argumenty(u, "claude")
        assert r["ok"] and r["przebieg"]["model"] == nazwa and a[a.index("--model") + 1] == slug


def test_dawny_skrot_dostaje_prawdziwa_nazwe_gdy_program_ja_poda(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")

    def nazwy():
        return {x["slug"]: x["nazwa"] for x in c.get("/ai/claude/modele").json()["modele"]}

    assert (nazwy()["opus"], nazwy()["plan"]) == ("Opus", "plan")
    for slug in ("opus", "plan"):
        r = c.post("/ai/zlecenie", json={"tekst": "x", "dostawca": "claude", "model": slug}, headers=H).json()
        assert r["przebieg"]["model"] == "Opus 5.5"  # to, co naprawdę odpowiedziało, nie Opus 5.6 z listy
    a = argumenty(u, "claude")
    assert "--model" not in a  # „plan” dalej zostawia wybór programowi
    n = nazwy()
    assert (n["opus"], n["plan"], n["sonnet"], n["claude-opus-5-6"]) == ("Opus 5.5", "Opus 5.5", "Sonnet", "Opus 5.6")
    # Po aktualizacji programu ten sam skrót może znaczyć co innego: do pierwszej odpowiedzi znów sam skrót.
    u._wersja_programu = lambda ad: "nowsza"
    assert nazwy()["opus"] == "Opus"


def test_konto_nie_przyjmuje_modelu_czlowiek_wie_ktorego(srodowisko):  # noqa: F811
    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    zaloguj(c, u, "chatgpt")
    for dostawca, slug, poczatek in (
        ("claude", "claude-fable-5-2", "Claude nie przyjął modelu Fable 5.2 na tym koncie."),
        ("chatgpt", "gpt-a", "ChatGPT nie przyjął modelu GPT-A na tym koncie."),
    ):
        r = c.post("/ai/zlecenie", json={"tekst": "STAJE_MODEL", "dostawca": dostawca, "model": slug}, headers=H).json()
        assert r["ok"] is False and poczatek in r["tekst"], r["tekst"]
        assert "wybierz inny model, a potem napisz „dokończ”" in r["tekst"]


def test_odmowa_modelu_to_nie_przeciazenie_ani_konto():
    from openkamil.providers.events import classify

    for t in (
        "There's an issue with the selected model (claude-x). It may not exist or you may not have access to it.",
        "The 'gpt-x' model is not supported when using Codex with a ChatGPT account.",
        "The model `gpt-x` does not exist or you do not have access to it.",
        "The 'gpt-x' model requires a newer version of Codex.",
    ):
        assert classify(t) == "model", t
    assert classify("Selected model is at capacity. Please try again.") == "overloaded"
    assert classify("Model metadata for `gpt-x` not found. Defaulting to fallback metadata.") != "model"


def test_zalecany_model_wedlug_poziomu_z_katalogu():
    from openkamil.providers import opisy

    def m(slug, poziom=None, wysilki=("low", "medium", "high")):
        return {"slug": slug, "poziom": poziom, "wysilki": [{"id": w} for w in wysilki], "domyslny_wysilek": None}

    # Zrównoważony wygrywa, gdziekolwiek jest w katalogu.
    assert opisy.zalecany([m("top", "mocny"), m("tani", "oszczedny"), m("sredni", "zrownowazony")])["slug"] == "sredni"
    # Bez znanego zrównoważonego: nie pierwszy (najmocniejszy na górze), tylko kolejny nieznany.
    assert opisy.zalecany([m("a"), m("b"), m("c")])["slug"] == "b"
    # Same znane mocne i oszczędny: oszczędny. Jeden model: ten jeden.
    assert opisy.zalecany([m("plan", "plan"), m("opus", "mocny"), m("haiku", "oszczedny")])["slug"] == "haiku"
    assert opisy.zalecany([m("jedyny", "mocny")])["slug"] == "jedyny" and opisy.zalecany([]) is None
    assert opisy.wysilek_zalecany(m("x")) == "medium" and opisy.wysilek_zalecany(m("x", wysilki=("low",))) is None
    assert opisy.poziom_opisu("Fast, go-to model for coding and everyday work.") == "zrownowazony"
    assert [x["zalecany"] for x in opisy.oznacz([m("a", "mocny"), m("b", "zrownowazony")])] == [False, True]
