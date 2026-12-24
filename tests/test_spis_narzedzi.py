"""Program, który chowa narzędzia MCP przed modelem (ChatGPT), dostaje w instrukcji ich krótki spis."""

import pytest

from openkamil import narzedzia
from openkamil.pamiec import Gdzie
from openkamil.providers.base import RunRequest
from openkamil.providers.claude import ClaudeAdapter
from openkamil.providers.codex import CodexAdapter
from openkamil.providers.grok import GrokAdapter


@pytest.fixture
def zlecenie():
    tokeny = []

    def otworz(**k):
        token, p = narzedzia.otworz(Gdzie(autor="U1"), **k)
        tokeny.append(token)
        return token, p

    yield otworz
    for t in tokeny:
        narzedzia.zamknij(t)


def _wiersze(tekst):
    return dict(w[2:].split(": ", 1) for w in tekst.splitlines() if w.startswith("- "))


def test_chatgpt_dostaje_spis_a_claude_nie(zlecenie):
    token, _ = zlecenie()
    systemy = {}
    for ad in (CodexAdapter, ClaudeAdapter, GrokAdapter):
        r = RunRequest(prompt="x", cwd=".", system="ZASADY")
        narzedzia.dolacz(ad, r, "http://127.0.0.1:1/mcp", token)
        assert r.mcp_tools == narzedzia.bezposrednie() and r.mcp_token == token
        systemy[ad] = r.system
    assert systemy[ClaudeAdapter] == "ZASADY"
    assert systemy[CodexAdapter].startswith("ZASADY\n\nTwoje narzędzia")
    assert "kod_uruchom" in _wiersze(systemy[CodexAdapter])
    # Każdy program woła narzędzia po swojemu, więc nagłówek spisu jest jego własny; same wiersze są te same.
    assert _wiersze(systemy[GrokAdapter]) == _wiersze(systemy[CodexAdapter])
    assert "`use_tool`" in systemy[GrokAdapter] and "ALL_TOOLS" not in systemy[GrokAdapter]


def test_spis_ma_dokladnie_narzedzia_tego_zlecenia(zlecenie):
    for k in ({}, {"zapis": False}, {"przeglad": True}):
        token, p = zlecenie(**k)
        nazwy = narzedzia.bezposrednie(zapis=p.zapis)
        w_spisie = _wiersze(narzedzia.spis(token, nazwy))
        assert set(w_spisie) == {
            n.nazwa for n in narzedzia.NARZEDZIA if n.nazwa in nazwy and not n.w_katalogu and n.dostepne(p)
        }
        assert all(w_spisie.values())


def test_wiersze_sa_krotkie_i_bez_powtorzen(zlecenie):
    token, _ = zlecenie()
    wiersze = [w for w in narzedzia.spis(token, narzedzia.bezposrednie()).splitlines() if w.startswith("- ")]
    nazwy = [w.split(":")[0] for w in wiersze]
    assert len(nazwy) == len(set(nazwy))
    assert all(len(w.split(": ", 1)[1]) <= narzedzia.MAX_SKROTU for w in wiersze)


@pytest.mark.parametrize(
    ("opis", "skrot"),
    [
        ("Otwórz program (np. Signal). Potem kliknij.", "Otwórz program (np. Signal)."),
        ("Czytaj pliki, m.in. PDF. Drugie zdanie.", "Czytaj pliki, m.in. PDF."),
        ("Bez kropki", "Bez kropki"),
    ],
)
def test_skrot_to_pierwsze_cale_zdanie(opis, skrot):
    assert narzedzia._skrot(narzedzia.Narzedzie("x", opis, {}, lambda p, a: "")) == skrot


def test_wlasny_skrot_i_dlugie_zdanie():
    n = narzedzia.Narzedzie("x", "Długi opis.", {}, lambda p, a: "", skrot="Zacznij od tego.")
    assert narzedzia._skrot(n) == "Zacznij od tego."
    dlugie = narzedzia._skrot(narzedzia.Narzedzie("x", "słowo " * 80, {}, lambda p, a: ""))
    assert len(dlugie) <= narzedzia.MAX_SKROTU and dlugie.endswith("słowo…")


def test_bez_zlecenia_nie_ma_spisu():
    assert narzedzia.spis("nie-ma-takiego", narzedzia.bezposrednie()) == ""
