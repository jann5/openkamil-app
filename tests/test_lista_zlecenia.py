"""Program AI widzi i woła wprost tylko narzędzia z listy swojego zlecenia. Pilnuje tego serwer narzędzi: nie każdy
program umie wziąć dokładną listę inaczej niż w argumentach, a tam się nie mieści (Windows)."""

import asyncio
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, wynik_w_czesciach
from openkamil.pamiec import Gdzie


@pytest.fixture
def praca():
    token, p = narzedzia.otworz(Gdzie())
    yield token, p
    narzedzia.zamknij(token)


def _mcp(p, metoda, **par):
    return asyncio.run(narzedzia._obsluz({"jsonrpc": "2.0", "id": 1, "method": metoda, "params": par}, p))["result"]


def _nazwy(p):
    return {n["name"] for n in _mcp(p, "tools/list")["tools"]}


def _dolacz(token, limit=None, **reszta):
    r = SimpleNamespace(system=None)
    narzedzia.dolacz(SimpleNamespace(limit_wyniku=limit), r, "http://127.0.0.1:1/mcp", token, **reszta)
    return set(r.mcp_tools)


def test_pomocnik_dostaje_i_wola_tylko_swoje(praca):
    token, p = praca
    assert "pamiec_zapisz" in _nazwy(p)  # bez listy: wszystko
    assert _dolacz(token, tylko=frozenset({"pamiec_szukaj"})) == {"pamiec_szukaj"}
    assert _nazwy(p) == {"pamiec_szukaj"}
    w = _mcp(p, "tools/call", name="pamiec_zapisz", arguments={"fakt": "x"})
    assert w["isError"] and "wyłączone w tym zleceniu" in w["content"][0]["text"] and p.uzyte == []
    w = _mcp(p, "tools/call", name="pamiec_szukaj", arguments={"zapytanie": "x"})
    assert "wyłączone" not in w["content"][0]["text"] and p.uzyte == ["pamiec_szukaj"]


def test_przebieg_bez_zapisu_i_nastepny_z_zapisem(praca):
    token, p = praca
    bez = _dolacz(token, zapis=False)
    assert _nazwy(p) <= bez and "plik_wyslij" in _dolacz(token)
    zapisujace = {n.nazwa for n in narzedzia.NARZEDZIA if n.zapisuje or n.podglad is not None}
    assert zapisujace and not zapisujace & bez
    assert _mcp(p, "tools/call", name="nie_ma_takiego", arguments={})["content"][0]["text"].startswith("nieznane")


def test_dalsza_czesc_zostaje_dostepna(praca):
    token, p = praca
    assert wynik_w_czesciach.NAZWA in _dolacz(token, limit=10_000)
    w = _mcp(p, "tools/call", name=wynik_w_czesciach.NAZWA, arguments={"wynik": "w1", "czesc": 1})
    assert "wyłączone" not in w["content"][0]["text"]
