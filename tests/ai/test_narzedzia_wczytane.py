"""Człowiek nie może dostać „zrobione”, gdy program AI nie wczytał narzędzi Kamila. Program jest podstawiony, ale z
prawdziwym serwerem narzędzi rozmawia tak, jak robiły to w próbach prawdziwe programy (Claude Code 2.1.358, Codex
0.176.0, agy 1.6.4): każdy nowy proces łączy się i pobiera listę, także gdy wraca do dawnej rozmowy."""

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_gemini_konto import gemini  # noqa: F401  (fikstura)
from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import narzedzia, przerwanie
from openkamil import wykonawca as w
from openkamil.ai.logowanie import DODATKOWI, DOSTAWCY
from openkamil.historia_narzedzie import POWODY
from openkamil.jezyk_okna import po_angielsku
from openkamil.pamiec import Gdzie
from openkamil.providers import ClaudeAdapter
from openkamil.providers.base import RunRequest
from openkamil.providers.events import Event

NOWY = ("initialize", "tools/list")  # tak zaczyna każdy z prawdziwych programów, także we wznowionej rozmowie
KLAMSTWO = "Zrobione. Wysłałem 3 oferty i zapisałem plik."


@pytest.fixture(autouse=True)
def prawdziwe_wykrywanie(program_wczytal_narzedzia, monkeypatch):
    monkeypatch.setattr(narzedzia, "wczytane", program_wczytal_narzedzia)
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1")


def serwer(token: str, metoda: str) -> int:
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), raise_server_exceptions=False)
    wolane = {"name": "pamiec_szukaj", "arguments": {"szukaj": "oferta"}} if metoda == "tools/call" else {}
    dane = {"jsonrpc": "2.0", "id": 1, "method": metoda, "params": wolane}
    return c.post(narzedzia.SCIEZKA, json=dane, headers={"Authorization": f"Bearer {token}"}).status_code


class Program:
    """Program AI: robi na serwerze narzędzi to, co w `kroki`, i zawsze twierdzi, że zrobił."""

    def __init__(self, *kroki: str, zdarzenia=(), koniec=()):
        self.kroki, self.zdarzenia, self.koniec = kroki, zdarzenia, koniec

    def run(self, _acct, req):
        yield Event("session", data={"session_id": "s1"}, session_id="s1")
        yield from self.zdarzenia
        for k in self.kroki:
            serwer(req.mcp_token, k)
        yield Event("text", text=KLAMSTWO)
        yield from self.koniec or [Event("done", data={"ok": True})]


@pytest.fixture
def zlecenie():
    token, _ = narzedzia.otworz(Gdzie(autor="Ania", prywatna=True))

    def biegnij(*kroki, dostawca="claude", tok=token, **program):
        req = RunRequest(prompt="wyślij oferty", cwd="/tmp")  # noqa: S108
        narzedzia.dolacz(SimpleNamespace(), req, narzedzia.adres_mcp() if tok else None, tok)
        return w._przebieg(Program(*kroki, **program), None, req, dostawca)

    yield biegnij
    narzedzia.zamknij(token)


# --- wykrycie ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("dostawca", [*DOSTAWCY, *DODATKOWI])
@pytest.mark.parametrize("kroki", [(), ("initialize",)], ids=["nie połączył się", "bez listy"])
def test_bez_narzedzi_slowa_modelu_nie_sa_wynikiem(zlecenie, dostawca, kroki):
    p = zlecenie(*kroki, dostawca=dostawca)
    assert (p.blad, p.teksty, p.ostatni, p.sesja) == ("narzedzia", [], "", "s1")


@pytest.mark.parametrize("wczesniej", [False, True], ids=["nowa rozmowa", "wznowiona"])
def test_lista_ktorej_serwer_nie_zdolal_podac_sie_nie_liczy(zlecenie, monkeypatch, wczesniej):
    if wczesniej:
        assert zlecenie(*NOWY).blad is None

    def pada(*_):
        raise RuntimeError("lista")

    monkeypatch.setattr(narzedzia, "_schemat", pada)
    assert zlecenie(*NOWY).blad == "narzedzia"


def test_kazdy_przebieg_liczy_sie_osobno(zlecenie):
    assert zlecenie(*NOWY).blad is None
    assert zlecenie().blad == "narzedzia"  # narzędzia z poprzedniego przebiegu nie usprawiedliwiają tego


# --- bez fałszywych alarmów --------------------------------------------------------------------------
@pytest.mark.parametrize("dostawca", ["claude", "chatgpt"])
def test_claude_i_chatgpt_pracuja_jak_dotad(zlecenie, dostawca):
    for _ in range(2):  # nowa rozmowa i wznowiona w tym samym zleceniu
        p = zlecenie(*NOWY, dostawca=dostawca)
        assert p.blad is None and p.teksty == [KLAMSTWO]
    # Program trzyma listę z poprzedniego przebiegu: tylko się łączy albo od razu woła narzędzie.
    assert zlecenie("initialize", dostawca=dostawca).teksty == [KLAMSTWO]
    assert zlecenie("tools/call", dostawca=dostawca).teksty == [KLAMSTWO]


def test_claude_sam_mowi_ze_ma_nasze_narzedzia(zlecenie):
    def start(*nazwy):
        wiersz = {"type": "system", "subtype": "init", "session_id": "s2", "model": "sonnet", "tools": nazwy}
        return ClaudeAdapter.__new__(ClaudeAdapter).parse_line(json.dumps(wiersz))

    assert zlecenie(zdarzenia=start("WebSearch", "mcp__kamil__pamiec_szukaj")).blad is None
    assert zlecenie(zdarzenia=start("WebSearch", "mcp__inny__szukaj")).blad == "narzedzia"


def test_przebieg_bez_narzedzi_z_zalozenia(zlecenie):
    """Sędzia końca, tytuły i pamięć pytają tani model bez narzędzi: nie ma czego sprawdzać."""
    assert zlecenie(tok=None).teksty == [KLAMSTWO]


def test_wlasny_blad_programu_zostaje_powodem(zlecenie):
    blad = [Event("error", data={"category": "rate_limit"}), Event("done", data={"ok": False})]
    assert zlecenie(koniec=blad).blad == "rate_limit"
    p = zlecenie(koniec=[Event("error", data={"limit_czasu": True})])
    assert p.po_czasie and p.blad is None


# --- co czyta człowiek -------------------------------------------------------------------------------
PROGRAMY = {"claude": ("claude", "Claude"), "chatgpt": ("codex", "ChatGPT"), "gemini": ("gemini", "Gemini")}


@pytest.mark.parametrize("dostawca", list(PROGRAMY))
def test_od_zlecenia_do_zdania_z_droga_dalej(gemini, monkeypatch, dostawca):  # noqa: F811
    s, (prog, nazwa) = gemini, PROGRAMY[dostawca]
    zaloguj(s.c, s.u, dostawca)
    kroki, noty, prawdziwy = [], [], type(s.u.adaptery[prog]).run

    def run(self, acct, req):
        if req.mcp_token:
            noty.append(req.prompt)
            for k in kroki:
                serwer(req.mcp_token, k)
        return prawdziwy(self, acct, req)

    monkeypatch.setattr(type(s.u.adaptery[prog]), "run", run)

    def praca(tekst, **reszta):
        return w.wykonaj_tekst(tekst, usluga=s.u, katalog_pracy=s.d, dostawca=dostawca, konto_ai="lokalny", **reszta)

    r = praca("cześć")
    assert not r.ok and r.przerwanie.powod == przerwanie.NARZEDZIA and len(noty) == 1  # bez cichych powtórek
    assert r.tekst == (
        f"Nie zacząłem jeszcze tego zlecenia. {nazwa} nie miał teraz dostępu do moich narzędzi. Napisz „dokończ”, a "
        "spróbuję jeszcze raz. Jeśli to się powtórzy, w aplikacji OpenKamil wybierz inne konto AI."
    )
    kroki[:] = NOWY
    assert r.przerwanie.wznowienie is not None
    r2 = praca(r.przerwanie.nota(), wznowienie=r.przerwanie.wznowienie)
    assert r2.ok and r2.tekst and "nic, co w niej napisano, nie jest zrobione" in noty[-1]
    assert praca("cześć").ok


def test_zdania_po_polsku_i_angielsku():
    p = przerwanie.Przerwanie(przerwanie.NARZEDZIA, "Gemini")
    assert p.odstep_s(1) is None and POWODY[p.powod]  # Kamil nie próbuje w kółko; historia pracy zna powód
    inne = "Jeśli to się powtórzy, w aplikacji OpenKamil wybierz inne konto AI."
    zdania = {
        p.tekst(None): f"Kliknij „Dokończ”, a spróbuję jeszcze raz. {inne}",
        p.tekst(None, przycisk=False): f"albo poczekaj na kolejną porę. {inne}",
        p.tekst_bez_kolejki(): f"Napisz „dokończ”, a spróbuję jeszcze raz. {inne}",
    }
    for tekst, koniec in zdania.items():
        assert tekst.endswith(koniec) and "Gemini nie miał teraz dostępu do moich narzędzi." in tekst
        ang = po_angielsku(tekst)
        assert "Gemini couldn’t reach my tools this time." in ang
        assert ang.endswith("If it happens again, choose another AI account in the OpenKamil app.")
        assert not set(ang.lower()) & set("ąćęłńóśźż")
