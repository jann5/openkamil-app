"""Próba na zainstalowanej aplikacji: ile kart z logowaniem dostał człowiek. Historia przeglądarki jest zmyślona."""

import importlib.util
import json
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
CURSOR = (
    "https://cursor.com/api/auth/login?redirect_uri=%2FloginDeepControl%3Fchallenge%3Dx%26uuid%3Dy%26mode%3Dlogin"
    "&force_authkit=1"
)
GROK = "https://accounts.x.ai/oauth2/device?user_code=ABCD-1234"
GEMINI = "https://accounts.google.com/o/oauth2/auth?client_id=zmyslone&response_type=code"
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


@pytest.mark.parametrize(("dostawca", "adres"), [("cursor", CURSOR), ("grok", GROK)])
def test_cursor_i_grok_maja_inne_adresy_logowania(proba, dostawca, adres):
    proba.historia((adres, 0, Z_ZEWNATRZ, 5), (adres.split("?")[0], 0, Z_ZEWNATRZ, 6))
    assert proba.ile(dostawca) == 1 and proba.ile("chatgpt") == 0


def test_gemini_to_jedno_otwarcie_z_przekierowaniem(proba):
    """Tak zapisał to Edge na Windowsie. Samo wejście na konto Google bez prośby programu to nie logowanie."""
    proba.historia(
        (GEMINI, 0, Z_ZEWNATRZ, 7),
        ("https://accounts.google.com/v3/signin/identifier?client_id=zmyslone", 1, PRZEKIEROWANIE, 7),
        ("https://accounts.google.com/v3/signin/identifier", 0, Z_ZEWNATRZ, 8),
        (GEMINI.split("?")[0], 0, Z_ZEWNATRZ, 9),
    )
    assert proba.ile("gemini") == 1 and proba.ile("claude") == 0


def test_blad_jednego_dostawcy_nie_przerywa_proby(proba, monkeypatch, capsys):
    """Gemini i Copilot padają, a wynik jest i tak dla wszystkich; próba kończy się błędem z pełną listą."""
    strony = {"claude": CLAUDE, "chatgpt": CHATGPT, "gemini": "https://zla.example/", "grok": GROK, "cursor": CURSOR}
    anulowane = []

    def zapytanie(metoda, sciezka, *_a, **_k):
        dostawca = sciezka.split("/")[2] if sciezka.count("/") > 1 else ""
        if not dostawca:
            lista = [{"dostawca": d, "dostepny": True} for d in (*strony, "copilot", "lokalny", "nowy")]
            return 200, {}, json.dumps(lista).encode()
        if metoda == "DELETE":
            anulowane.append(dostawca)
        elif dostawca == "copilot":
            raise TimeoutError("za długo")
        return 200, {}, json.dumps({"dostawca": dostawca, "konto": "a", "adres": strony.get(dostawca, "")}).encode()

    monkeypatch.setattr(proba, "zapytanie", zapytanie)
    monkeypatch.setattr(proba, "NA_WINDOWS", False)
    proba.sprawdz_logowania()
    with pytest.raises(SystemExit) as koniec:
        proba.podsumuj()
    assert anulowane == [*strony, "copilot"]
    wynik = capsys.readouterr().out
    assert all(f"OK  {d}: program pobrany" in wynik for d in ("claude", "chatgpt", "grok", "cursor"))
    assert "NIESPRAWDZONE  nowy" in wynik and "lokalny" not in wynik
    bledy = str(koniec.value)
    assert bledy.startswith("Błędów: 2") and "gemini: nieoczekiwana strona" in bledy and "copilot: próba" in bledy


def test_na_windowsie_wszystkie_bledy_jednego_dostawcy(proba, monkeypatch, tmp_path):
    """Pusty profil w folderze konta i folder, który został po anulowaniu: oba na liście."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    dane = {"dostawca": "gemini", "konto": "a"}
    profil = proba._folder_konta(dane) / "home" / "AppData" / "Local" / "Microsoft" / "Edge" / "User Data"
    profil.mkdir(parents=True)
    zegar = iter(range(0, 10_000, 30))
    monkeypatch.setattr(proba.time, "time", lambda: float(next(zegar)))
    monkeypatch.setattr(proba.time, "sleep", lambda s: None)
    monkeypatch.setattr(proba, "_przegladarki", lambda: set())
    proba.sprawdz_anulowanie(dane, proba.sprawdz_przegladarke(dane, 0.0) | {"msedge.exe"})
    assert [b.split(":")[1].split()[0] for b in proba.BLEDY] == ["przeglądarka", "anulowanie", "po"]
