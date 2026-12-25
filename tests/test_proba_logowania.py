"""Próba na zainstalowanej aplikacji: ile kart z logowaniem dostał człowiek. Historia przeglądarki jest zmyślona."""

import importlib.util
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest

SKRYPT = Path(__file__).parents[1] / "desktop" / "sprawdz_aplikacje.py"
PYTANIE = "code=true&code_challenge=zmyslone&state=x"
CLAUDE = f"https://claude.com/cai/oauth/authorize?{PYTANIE}"
CHATGPT = f"https://auth.openai.com/oauth/authorize?{PYTANIE}"
Z_ZEWNATRZ, PRZEKIEROWANIE, KONIEC = 0x10000006, 0xA0000006, 0x30000000


@pytest.fixture
def proba(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("sprawdz_aplikacje", SKRYPT)
    m = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, m)  # dataclass szuka swojego modułu
    spec.loader.exec_module(m)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    od = time.time()

    def historia(*wejscia: tuple[str, int, int, int]) -> None:
        folder = tmp_path / "Microsoft" / "Edge" / "User Data" / "Default"
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(folder / "History")) as b, b:
            b.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT)")
            b.execute(
                "CREATE TABLE visits (id INTEGER, url INTEGER, visit_time INTEGER, from_visit INTEGER, transition)"
            )
            b.execute("CREATE TABLE context_annotations (visit_id INTEGER, tab_id INTEGER)")
            for nr, (url, skad, przejscie, karta) in enumerate(wejscia, 1):
                kiedy = int((od + nr + m.OD_1601_S) * 1e6)
                b.execute("INSERT INTO urls VALUES (?, ?)", (nr, url))
                b.execute("INSERT INTO visits VALUES (?, ?, ?, ?, ?)", (nr, nr, kiedy, skad, przejscie))
                b.execute("INSERT INTO context_annotations VALUES (?, ?)", (nr, karta))

    m.historia, m.ile = historia, lambda dostawca: m._ile_otwarc(m._wpisy(dostawca, od))
    return m


def test_claude_wypisuje_krotki_link_a_otwiera_pelny(proba):
    """Trzy wejścia jednej karty: otwarcie, przekierowanie i strona „zaloguj się”."""
    proba.historia(
        (CLAUDE, 0, Z_ZEWNATRZ, 0),
        (CLAUDE.replace("claude.com/cai", "claude.ai"), 1, PRZEKIEROWANIE, 7),
        (f"https://claude.ai/login?returnTo=%2Foauth%2Fauthorize%3F{PYTANIE.replace('&', '%26')}", 0, KONIEC, 7),
    )
    assert proba.ile("claude") == 1 and proba.ile("chatgpt") == 0


def test_druga_karta_z_logowaniem_jest_widoczna(proba):
    proba.historia((CHATGPT, 0, Z_ZEWNATRZ, 5), (CHATGPT, 0, Z_ZEWNATRZ, 6), ("https://example.com/", 0, Z_ZEWNATRZ, 8))
    assert proba.ile("chatgpt") == 2 and proba.ile("claude") == 0


def test_chatgpt_przekierowany_i_odswiezony_w_tej_samej_karcie_to_jedno_otwarcie(proba):
    """Tak zapisał to Edge na Windowsie: karty nie ma przy pierwszym wejściu, tylko przy jego przekierowaniu."""
    proba.historia(
        (CHATGPT, 0, Z_ZEWNATRZ, 0),
        (CHATGPT, 1, PRZEKIEROWANIE, 7),
        (CHATGPT, 0, KONIEC, 7),
        (CHATGPT, 0, KONIEC, 7),
    )
    assert proba.ile("chatgpt") == 1
