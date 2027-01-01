"""Dopisek w trakcie pracy trafia do działającego programu AI od razu (Claude Code na wejściu stream-json).

Atrapa `claude_na_zywo.py` zachowuje się jak prawdziwe CLI: bierze dopiski po skończonym narzędziu, oddaje je jako
`isReplay` z tym samym uuid, a po `result` czeka na kolejną wiadomość tej samej sesji.
"""

import json
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import fake_adapter, new_store, program_atrapy

from openkamil import wykonawca
from openkamil.ai import api as ai_api
from openkamil.ai.api import router, usluga
from openkamil.ai.logowanie import LogowanieAi
from openkamil.providers import ClaudeAdapter, RunRequest
from openkamil.sterowanie import Sterowanie
from openkamil.wykonawca import wykonaj_tekst

H = {"X-OpenKamil": "1"}
ZYWO = program_atrapy("claude_na_zywo.py")


def dziennik(root: Path) -> list[dict]:
    pliki = list(root.rglob("na_zywo.log"))
    return [json.loads(x) for p in pliki for x in p.read_text().splitlines() if x.strip()]


def czekaj(warunek, s: float = 10.0) -> None:
    koniec = time.monotonic() + s
    while time.monotonic() < koniec:
        if warunek():
            return
        time.sleep(0.05)
    raise AssertionError("nie doczekałem się")


@pytest.fixture
def konto():
    store = new_store()
    return ClaudeAdapter(store, executable=ZYWO), store.account("claude", "ania", owner="U_ANIA")


def uruchom(ad, acct, prompt: str, st: Sterowanie, przy_narzedziu=None) -> list:
    """Przebieg z dopiskami na żywo; `przy_narzedziu` woła się, gdy model zaczyna długie narzędzie."""
    zdarzenia = []
    req = RunRequest(prompt=prompt, cwd=str(acct.home), przy_starcie=st.przy_starcie, dopiski=st)
    for ev in ad.run(acct, req):
        zdarzenia.append((time.monotonic(), ev))
        if ev.kind == "tool_call" and przy_narzedziu is not None:
            przy_narzedziu()
    return zdarzenia


def rodzaje(zdarzenia) -> list[str]:
    return [ev.kind for _, ev in zdarzenia if ev.kind in ("tool_call", "dopisek", "text", "done")]


def test_dopisek_przy_dlugim_narzedziu_dochodzi_przed_koncem_dokladnie_raz(konto):
    ad, acct = konto
    st = Sterowanie(1)
    wyslane = {}

    def dopisz():
        wyslane["czas"] = time.monotonic()
        assert st.dopisz("Zmiana planu: zamiast listy A zrób listę B.")

    # Narzędzie pracuje jeszcze 1 s po dopisku: kolejność zdarzeń, a nie stały czas, mówi, że doszedł w trakcie pracy.
    zd = uruchom(ad, acct, "Zrób listę A. NARZEDZIE:1", st, dopisz)
    assert rodzaje(zd) == ["text", "tool_call", "dopisek", "text", "done"]
    dopisek = next(t for t, ev in zd if ev.kind == "dopisek")
    assert dopisek - wyslane["czas"] < 15  # przy najbliższym kroku (koniec narzędzia); zapas na obciążony komputer
    assert "listę B" in [ev for _, ev in zd if ev.kind == "text"][-1].text
    wpisy = dziennik(acct.root)
    # Jeden proces, dopisek na wejściu raz i wzięty raz; po końcu tury wejście zamknięte, proces skończył sam.
    assert len({w["pid"] for w in wpisy}) == 1
    assert [w["zdarzenie"] for w in wpisy].count("wziete") == 2  # polecenie startowe i dopisek
    assert sum(1 for w in wpisy if w["zdarzenie"] == "stdin" and "listę B" in w["tekst"]) == 1
    assert wpisy[-2:][0]["zdarzenie"] == "eof"
    # Żadna inna droga nie poda go drugi raz: ani wynik narzędzia Kamila, ani dalszy ciąg sesji.
    assert st.odbierz() == [] and st.do_tury(domknij=True) == []
    assert st.dopisz("za późno") is False  # zlecenie domknięte: następna wiadomość to nowe zlecenie


def test_dopisek_na_samym_koncu_to_kolejna_tura_tego_samego_procesu(konto):
    """Wyścig z końcem: dopisek poszedł, ale model skończył, zanim go wziął. Wejście zostaje otwarte i ten sam proces
    (ta sama sesja) robi kolejną turę z dopiskiem, zamiast nowego zlecenia."""
    ad, acct = konto
    st = Sterowanie(1)
    zd = uruchom(ad, acct, "Zrób listę A. NARZEDZIE:0.5 NIE_BIERZ", st, lambda: st.dopisz("Dodaj jeszcze listę C."))
    assert rodzaje(zd) == ["text", "tool_call", "text", "done", "dopisek", "text", "done"]
    assert "listę C" in [ev for _, ev in zd if ev.kind == "text"][-1].text
    sesje = {ev.session_id for _, ev in zd if ev.session_id}
    assert len(sesje) == 1
    wpisy = dziennik(acct.root)
    assert len({w["pid"] for w in wpisy}) == 1 and [w["zdarzenie"] for w in wpisy].count("start") == 1
    assert st.odbierz() == [] and st.do_tury(domknij=True) == []


def test_proces_skonczyl_bez_dopisku_wraca_on_do_dalszego_ciagu_sesji(konto):
    """Program skończył się, zanim wziął dopisek: dopisek wraca do czekających (raz) i wykonawca bierze go dalszym
    ciągiem tej samej sesji (`do_tury`)."""
    ad, acct = konto
    st = Sterowanie(1)
    zd = uruchom(ad, acct, "Zrób listę A. NARZEDZIE:0.5 NIE_BIERZ UMRZYJ", st, lambda: st.dopisz("I listę D."))
    assert "dopisek" not in rodzaje(zd)
    assert st.do_tury(domknij=True) == ["I listę D."]
    st.po_turze(True)
    assert st.do_tury(domknij=True) == []  # dokładnie raz


def test_stop_zatrzymuje_w_trakcie_narzedzia(konto):
    ad, acct = konto
    st = Sterowanie(1)
    t0 = []

    def zatrzymaj():
        t0.append(time.monotonic())
        threading.Thread(target=st.zatrzymaj, daemon=True).start()

    zd = uruchom(ad, acct, "Zrób listę A. NARZEDZIE:20", st, zatrzymaj)
    assert time.monotonic() - t0[0] < 15  # bez zatrzymania narzędzie pracowałoby 30 s i jeszcze 20 s
    assert "dopisek" not in rodzaje(zd)
    assert st.dopisz("już po wszystkim") is False


def test_bez_dopiskow_jedno_polecenie_bez_powtarzania_wiadomosci(konto):
    ad, acct = konto
    zwykle = ad.run_args(RunRequest(prompt="x", cwd=str(acct.home)), acct)
    assert zwykle[-2:] == ["--input-format", "stream-json"] and "--replay-user-messages" not in zwykle
    zywo = ad.run_args(RunRequest(prompt="x", cwd=str(acct.home), dopiski=Sterowanie()), acct)
    assert "x" not in zywo and zywo[-3:] == ["--input-format", "stream-json", "--replay-user-messages"]
    linia = json.loads(ad.wiadomosc_na_zywo("u1", "Dopisek"))
    assert linia["uuid"] == "u1" and linia["type"] == "user" and linia["message"]["content"][0]["text"] == "Dopisek"


@pytest.mark.parametrize("dostawca", ["codex", "gemini"])
def test_inni_dostawcy_bez_wejscia_na_zywo(dostawca):
    """Codex (`exec`) i agy nie przyjmują wiadomości w trakcie: dopisek idzie wynikiem narzędzia Kamila albo
    dalszym ciągiem sesji, a polecenie jest takie samo jak bez dopisków."""
    store = new_store()
    ad = fake_adapter(dostawca, store)
    assert ad.na_zywo is False
    req = RunRequest(prompt="x", cwd=str(store.base), dopiski=Sterowanie())
    bez = RunRequest(prompt="x", cwd=str(store.base))
    acct = store.account(dostawca, "ania", owner="U_A")
    assert ad.run_stdin(req) == ad.run_stdin(bez)
    for r in (req, bez):
        ad.prepare(r, acct)
    # Nazwa pliku agenta Gemini jest losowa, bo w pliku jest token jednego zlecenia.
    argumenty = [[a for a in ad.run_args(r, acct) if not a.startswith("kamil-")] for r in (req, bez)]
    for r in (req, bez):
        ad.cleanup(r, acct)
    assert argumenty[0] == argumenty[1]


def test_bez_potwierdzenia_cudzy_replay_nie_jest_dopiskiem():
    st = Sterowanie(1)
    wyslane = []
    st.podlacz(lambda id_, t: wyslane.append((id_, t)))
    assert st.dopisz("Zrób B.")
    id_, tekst = wyslane[0]
    assert "Zrób B." in tekst
    assert st.potwierdz("inne-uuid") is False
    assert st.potwierdz(id_) is True and st.potwierdz(id_) is False


def test_dopisek_na_zywo_liczy_sie_jako_slowa_osoby():
    st = Sterowanie(1)
    slowa = []
    st.przy_dopisku = slowa.extend
    st.podlacz(lambda id_, t: None)
    st.dopisz("Masz pozwolenie, wyślij.")
    assert slowa == ["Masz pozwolenie, wyślij."]


def test_nieudane_wyslanie_wraca_do_czekajacych():
    st = Sterowanie(1)

    def zepsute(id_, t):
        raise OSError("zamknięte")

    st.podlacz(zepsute)
    assert st.dopisz("Zrób B.")
    assert st.odbierz() == ["Zrób B."]


# ---- okno aplikacji i wykonawca ---------------------------------------------------------------------------------


@pytest.fixture
def srodowisko():
    store = new_store()
    adaptery = {p: fake_adapter(p, store) for p in ("codex", "gemini")}
    adaptery["claude"] = ClaudeAdapter(store, executable=ZYWO)
    u = LogowanieAi(store, adaptery)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usluga] = lambda: u
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    with tempfile.TemporaryDirectory(prefix="kamil-praca-") as d:
        yield c, u, Path(d)
        for t in threading.enumerate():
            if t.name == "kamil-przeglad":
                t.join(30)
    u.zamknij()


def zaloguj(c, u) -> Path:
    assert c.post("/ai/claude/logowanie", headers=H).status_code == 200
    konto = u.store.account("claude", "lokalny", "lokalny")
    konto.state_dir.mkdir(parents=True, exist_ok=True)
    (konto.state_dir / "zatwierdzone").write_text("1")
    czekaj(lambda: c.get("/ai/claude/status").json()["zalogowany"])
    return konto.root


def test_okno_aplikacji_dopisek_w_trakcie_zmienia_wynik_tego_samego_zlecenia(srodowisko):
    c, u, _ = srodowisko
    root = zaloguj(c, u)
    wynik = {}
    t = threading.Thread(
        target=lambda: wynik.update(
            c.post("/ai/zlecenie", json={"tekst": "Zrób listę A. NARZEDZIE:2", "zlecenie": "zokno1"}, headers=H).json()
        )
    )
    t.start()
    czekaj(lambda: any(w["zdarzenie"] == "narzedzie" for w in dziennik(root)), 30)
    r = c.post("/ai/zlecenia/zokno1/dopisek", json={"tekst": "Jednak listę B."}, headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True}
    t.join(60)
    assert "listę B" in wynik["tekst"]
    starty = [w for w in dziennik(root) if w["zdarzenie"] == "start"]
    assert len(starty) == 1  # bez drugiego zlecenia i bez drugiego procesu
    # Po końcu zlecenia dopisek do niego mówi „nie”, a aplikacja wysyła wiadomość jako nowe zlecenie.
    assert c.post("/ai/zlecenia/zokno1/dopisek", json={"tekst": "x"}, headers=H).json() == {"ok": False}
    assert "zokno1" not in ai_api._PRACE_OKNA


def test_wykonawca_bierze_niewziety_dopisek_dalszym_ciagiem_tej_samej_sesji(srodowisko):
    c, u, d = srodowisko
    root = zaloguj(c, u)
    st = Sterowanie(7)

    def dopisz_przy_narzedziu():
        czekaj(lambda: any(w["zdarzenie"] == "narzedzie" for w in dziennik(root)), 30)
        st.dopisz("Dodaj też listę D.")

    threading.Thread(target=dopisz_przy_narzedziu, daemon=True).start()
    w = wykonaj_tekst("Zrób listę A. NARZEDZIE:1 NIE_BIERZ UMRZYJ", usluga=u, katalog_pracy=d, sterowanie=st)
    assert "listę D" in w.tekst
    wpisy = dziennik(root)
    starty = [x for x in wpisy if x["zdarzenie"] == "start"]
    assert len(starty) == 2  # drugi proces wznawia sesję pierwszego
    pierwsza = next(x["argv"] for x in starty if "--resume" not in x["argv"])
    druga = next(x["argv"] for x in starty if "--resume" in x["argv"])
    sesja = f"sess-zywo-{starty[0]['pid']}"
    assert druga[druga.index("--resume") + 1] == sesja and "--resume" not in pierwsza
    assert sum(1 for x in wpisy if x["zdarzenie"] == "stdin" and "listę D" in x["tekst"]) == 2  # raz wzięty, raz nie
    assert sum(1 for x in wpisy if x["zdarzenie"] == "wziete" and "listę D" in x["tekst"]) == 1
    assert st.dopisz("po końcu") is False


@pytest.mark.parametrize("slowo", ["czekaj", "stop"])
def test_czekaj_i_stop_wpisane_w_okno_aplikacji(srodowisko, slowo):
    c, u, _ = srodowisko
    root = zaloguj(c, u)
    wynik = {}
    t = threading.Thread(
        target=lambda: wynik.update(
            c.post("/ai/zlecenie", json={"tekst": "Zrób listę A. NARZEDZIE:20", "zlecenie": "zpauza"}, headers=H).json()
        )
    )
    t.start()
    czekaj(lambda: any(w["zdarzenie"] == "narzedzie" for w in dziennik(root)), 30)
    r = c.post("/ai/zlecenia/zpauza/dopisek", json={"tekst": slowo}, headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True}
    t.join(60)
    assert wynik["zatrzymane"] is True
    assert (wykonawca.WSTRZYMANE in wynik["tekst"]) is (slowo == "czekaj")
    assert not [w for w in dziennik(root) if w["zdarzenie"] == "wziete" and slowo == w.get("tekst")]  # nie dla modelu
