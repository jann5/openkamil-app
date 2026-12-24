from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import przerwanie
from openkamil import wykonawca as w
from openkamil.ai import api
from openkamil.ai.komunikatory import UstawieniaKanalu, zapisz
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.telefon import zapisz_wybor

GPT = dict(dostawca="chatgpt", konto="drugie", model="gpt-5.5", wysilek="high")
CLAUDE = dict(dostawca="claude", konto="lokalny")
H = {"X-OpenKamil": "1"}


def test_osobne_ustawienia(tmp_path, monkeypatch):
    monkeypatch.setattr(
        api,
        "ustawienia",
        lambda: SimpleNamespace(
            katalog_danych=tmp_path, tryb_dostawcow="client_runtime", zaufane_strony=[], brama_sekret=None
        ),
    )
    app = FastAPI()
    app.include_router(api.router)
    u = Mock()
    u.ustawienia_pracy.side_effect = lambda d, k, m, e: (m, e)
    app.dependency_overrides[api.usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    path = "/ai/komunikatory/slack"
    assert c.get(path).json() == {"ustawienia": None}
    zapisz_wybor(tmp_path, CLAUDE)
    assert c.get(path).json()["ustawienia"]["wybor"]["dostawca"] == "claude"
    assert c.put(path, json={"wybor": GPT}, headers=H).status_code == 200
    assert c.get(path).json()["ustawienia"]["wybor"] == GPT
    assert c.get("/ai/komunikatory/teams").json()["ustawienia"]["wybor"]["dostawca"] == "claude"
    assert c.put(path, json={"wybor": GPT, "limit": "zapasowe", "zapasowe": GPT}, headers=H).status_code == 422
    assert c.put(path, json={"wybor": GPT}, headers={**H, "Origin": "https://example.com"}).status_code == 403
    u.konto_do_pracy.return_value = None
    assert c.put(path, json={"wybor": CLAUDE}, headers=H).status_code == 422
    assert c.get(path).json()["ustawienia"]["wybor"] == GPT


@pytest.mark.parametrize(
    "limit,przed,ile",
    [("pytaj", True, 1), ("stop", True, 1), ("zapasowe", True, 2), ("zapasowe", False, 2), ("stop", False, 1)],
)
def test_przekazanie(tmp_path, monkeypatch, limit, przed, ile):
    monkeypatch.setattr(w, "ustawienia", lambda: SimpleNamespace(katalog_danych=tmp_path))
    zapisz(
        tmp_path, "slack", UstawieniaKanalu(wybor=GPT, limit=limit, zapasowe=CLAUDE if limit == "zapasowe" else None)
    )
    stanelo = przerwanie.Przerwanie(przerwanie.LIMIT, "ChatGPT", ruszyla=not przed)
    wykonaj = Mock(side_effect=[w.Wynik("limit", ok=False, przerwanie=stanelo), w.Wynik("wynik")])
    monkeypatch.setattr(w, "wykonaj_tekst", wykonaj)
    f = w.wykonawca(bramka=SimpleNamespace(bramka=lambda fn: fn))
    wynik = f(Zlecenie(Miejsce("slack", "T", "C", "W"), "U", "hej", [], True))
    assert wykonaj.call_count == ile
    a = wykonaj.call_args_list[0].kwargs
    assert (a["dostawca"], a["konto_ai"], a["model"], a["wysilek"]) == ("chatgpt", "drugie", "gpt-5.5", "high")
    if ile == 2:
        assert wykonaj.call_args.kwargs["dostawca"] == "claude"
        assert "wynik" in wynik
        # Praca przerwana w połowie: zapasowe konto wie, co już zrobiono, i nie zaczyna od nowa.
        assert ("stanęła w połowie" in wykonaj.call_args.args[0]) is (not przed)
    if limit == "pytaj":
        assert "Chcesz" in wynik
