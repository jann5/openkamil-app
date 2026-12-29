"""Długie wyniki dla programów AI, które same by je ucięły: nic nie ginie, a zwykłe programy nie widzą zmiany."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import narzedzia
from openkamil import wynik_w_czesciach as w
from openkamil.pamiec import Gdzie

LIMIT = 9500


@pytest.fixture
def serwer():
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app)
    token, praca = narzedzia.otworz(Gdzie("wlasciciel", "slack:T1"))

    def rpc(metoda, limit=None, **par):
        adres = w.adres(narzedzia.SCIEZKA, limit) if limit else narzedzia.SCIEZKA
        tresc = {"jsonrpc": "2.0", "id": 1, "method": metoda, "params": par}
        return c.post(adres, json=tresc, headers={"Authorization": f"Bearer {token}"}).json()["result"]

    yield rpc, praca
    narzedzia.zamknij(token)


def tresc(z: str) -> str:
    return z.split("]\n", 1)[1]


def zloz(p, pierwsza: str, nazwa="w1") -> str:
    czesci = [tresc(pierwsza)]
    for nr in range(2, len(p.dlugie_wyniki[nazwa]) + 1):
        tekst, blad = w.oddaj(p, {"wynik": nazwa, "czesc": nr})
        assert not blad and len(tekst.encode()) <= LIMIT
        czesci.append(tresc(tekst))
    return "".join(czesci)


@pytest.mark.parametrize("tekst", ["zażółć gęślą jaźń\n" * 3000, "ż" * 30_000, "🙂" * 9000])
def test_czesci_daja_razem_caly_wynik(serwer, tekst):
    _, p = serwer
    dopisek = {"type": "text", "text": "Osoba dopisała: szybciej."}
    [pierwsza, drugi] = w.podziel(p, [{"type": "text", "text": tekst}, dopisek], LIMIT)
    assert drugi == dopisek
    assert len(pierwsza["text"].encode()) + len(dopisek["text"].encode()) <= LIMIT
    assert zloz(p, pierwsza["text"]) == tekst


def test_dlugie_dopiski_tez_sie_mieszcza_i_nie_gina(serwer):
    _, p = serwer
    obraz = {"type": "image", "data": "x", "mimeType": "image/png"}
    bloki = [{"type": "text", "text": "wynik " * 3000}, obraz, {"type": "text", "text": "dopisek " * 2000}]
    [glowny, zostal] = w.podziel(p, bloki, LIMIT)
    assert zostal == obraz and len(glowny["text"].encode()) <= LIMIT
    assert zloz(p, glowny["text"]) == bloki[2]["text"] + "\n\n" + bloki[0]["text"]


def test_krotki_wynik_bez_zmian_a_stare_wyniki_nie_rosna_bez_konca(serwer):
    _, p = serwer
    krotki = [{"type": "text", "text": "ok"}]
    assert w.podziel(p, krotki, LIMIT) is krotki
    for _ in range(w.PAMIETANE + 5):
        w.podziel(p, [{"type": "text", "text": "a" * 20_000}], LIMIT)
    assert len(p.dlugie_wyniki) == w.PAMIETANE
    tekst, blad = w.oddaj(p, {"wynik": "w1", "czesc": 2})
    assert blad and "Wywołaj jeszcze raz" in tekst
    assert w.oddaj(p, {"wynik": "w9", "czesc": 99}) == ("Wynik w9 ma części od 1 do 3.", True)
    assert w.oddaj(p, None)[1] and w.oddaj(p, {"wynik": "w9", "czesc": "x"})[1]


def test_przez_serwer_kamila_tylko_dla_programu_z_limitem(serwer, monkeypatch):
    rpc, p = serwer
    dlugi = "".join(f"wiersz {i}\n" for i in range(4000))

    monkeypatch.setattr(narzedzia, "wywolaj", lambda *_a: (dlugi, False))
    nazwy = {n["name"] for n in rpc("tools/list")["tools"]}
    assert w.NAZWA not in nazwy
    assert {n["name"] for n in rpc("tools/list", LIMIT)["tools"]} == nazwy | {w.NAZWA}
    assert rpc("tools/call", name="gdzie_jest", arguments={})["content"][0]["text"] == dlugi
    pierwsza = rpc("tools/call", LIMIT, name="gdzie_jest", arguments={})["content"][0]["text"]
    druga = rpc("tools/call", LIMIT, name=w.NAZWA, arguments={"wynik": "w1", "czesc": 2})
    assert not druga["isError"] and dlugi.startswith(tresc(pierwsza) + tresc(druga["content"][0]["text"]))
    assert zloz(p, pierwsza) == dlugi
