"""Polecenie startu programu AI ma stałą długość, ile by Kamil nie miał narzędzi i zasad.

Windows przyjmuje najwyżej 32 767 znaków całego polecenia, a program w postaci pliku .cmd (tak instaluje je npm) tylko
8191. Dłuższego w ogóle nie uruchomi. Lista dostawców jest brana z aplikacji, więc nowy sam tu trafia."""

import json
import re
import subprocess
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest
from helpers import new_store

from openkamil import narzedzia, zachowanie
from openkamil.ai.logowanie import KLASY, LOKALNY
from openkamil.pamiec import Gdzie
from openkamil.providers import LokalnyAdapter, RunRequest

GRANICA_CMD = 8191
NAJWYZEJ = 6000  # zapas na dłuższe ścieżki i kolejne opcje programów
# Długa, ale prawdziwa ścieżka danych aplikacji na Windowsie.
DANE = PureWindowsPath(r"C:\Users\Aleksandra Wisniewska-Kowalczyk\AppData\Roaming\OpenKamil\dane-aplikacji\konta-ai")
DOSTAWCY = {**KLASY, LOKALNY: LokalnyAdapter}


@pytest.fixture(params=sorted(DOSTAWCY))
def przebieg(request, monkeypatch):
    store = new_store()
    program = str(DANE / "programy" / "bin" / "program-dostawcy.exe")
    ad = DOSTAWCY[request.param](store, executable=[program])
    acct = store.account(ad.name, "ania", owner="U_ANIA")
    if request.param == LOKALNY:
        model = SimpleNamespace(slug="model")
        monkeypatch.setattr(ad, "serwer", lambda _: "ollama")
        monkeypatch.setattr(ad, "dostepne", lambda _: [model])
        monkeypatch.setattr(ad, "_wlacz", lambda *_: ("model", 32000))

    def f(zasady: str, dodatkowe: int = 0, **reszta):
        """(polecenie po windowsowemu, wszystko, co program dostaje plikiem i wejściem, zlecenie)"""
        token, _ = narzedzia.otworz(Gdzie())
        try:
            req = RunRequest("zlecenie", str(acct.home), system=zasady, model="model", effort="high", **reszta)
            narzedzia.dolacz(ad, req, "http://127.0.0.1:47615/kamil/mcp", token)
            req.mcp_tools += tuple(f"nowe_narzedzie_kamila_{i}" for i in range(dodatkowe))
            ad.prepare(req, acct)
            try:
                argv = ad.polecenie(ad.run_args(req, acct))
                tresc = (ad.run_stdin(req) or "") + "".join(
                    p.read_text("utf-8") for p in Path(store.base).rglob("*") if p.is_file()
                )
            finally:
                ad.cleanup(req, acct)
            # Znaczniki zleceń są losowe, ale zawsze tej samej długości.
            return subprocess.list2cmdline(argv).replace(str(store.base), str(DANE)), tresc, req
        finally:
            narzedzia.zamknij(token)

    f.store = store
    return f


def _bez_znacznikow(polecenie: str) -> str:
    return re.sub(r"[0-9a-f]{32}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "#", polecenie)


@pytest.mark.parametrize("reszta", [{}, {"native_session": "0" * 36, "internet": True}], ids=["nowa", "wznowiona"])
def test_polecenie_nie_rosnie_z_narzedziami_i_zasadami(przebieg, reszta):
    dzis, _, req = przebieg(zachowanie.PROMPT, **reszta)
    assert len(req.mcp_tools) > 100  # prawdziwy spis narzędzi, nie atrapa
    duzo, _, _ = przebieg(zachowanie.PROMPT * 10, dodatkowe=1000, **reszta)
    assert _bez_znacznikow(dzis) == _bez_znacznikow(duzo)
    assert len(duzo) < NAJWYZEJ < GRANICA_CMD


def test_zasady_dochodza_w_calosci_a_pliki_znikaja(przebieg):
    przed = {p for p in Path(przebieg.store.base).rglob("*") if p.is_file()}
    zasady = zachowanie.PROMPT + "\nNigdy nie wysyłaj „haseł” \\ 'kluczy'.\tKONIEC-ZASAD"
    _, tresc, _ = przebieg(zasady)
    # Zwykły tekst albo napis JSON (tak samo zapisuje go TOML).
    zapisy = (zasady, json.dumps(zasady)[1:-1], json.dumps(zasady, ensure_ascii=False)[1:-1])
    assert any(z in tresc for z in zapisy)
    zostalo = {p for p in Path(przebieg.store.base).rglob("*") if p.is_file()} - przed
    assert not [p for p in zostalo if "KONIEC-ZASAD" in p.read_text("utf-8")]
