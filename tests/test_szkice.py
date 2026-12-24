"""E1: narzędzie zapisujące tylko zapisuje szkic; wykonanie po kliknięciu „Zatwierdź”, dokładnie raz."""

import threading
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from openkamil import config, kolejka, narzedzia, po_zgodzie, szkice
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Szkic, ZlecenieWKolejce
from openkamil.jezyk import angielski
from openkamil.pamiec import BladPamieci, Gdzie, NieWiadomo
from openkamil.rozmowa.model import Miejsce

ANIA = "slack:T1:UANIA"
OLA = "slack:T1:UOLA"
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")  # z bramką: praca właściciela, zleca Ania


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def mcp():
    app = FastAPI()
    app.include_router(narzedzia.router)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    otwarte = []

    def sesja_mcp(**kw):
        token, praca = narzedzia.otworz(GDZIE, kto=ANIA, miejsce=WATEK, **kw)
        otwarte.append(token)
        n = iter(range(1, 1000))

        def rpc(metoda, params=None):
            return c.post(
                narzedzia.SCIEZKA,
                json={"jsonrpc": "2.0", "id": next(n), "method": metoda, "params": params or {}},
                headers={"Authorization": f"Bearer {token}"},
            ).json()

        def narzedzie(nazwa, **arg):
            w = rpc("tools/call", {"name": nazwa, "arguments": arg})["result"]
            return w["content"][0]["text"], w["isError"]

        return rpc, narzedzie, praca

    yield sesja_mcp
    for t in otwarte:
        narzedzia.zamknij(t)


def plik():
    return config.ustawienia().katalog_danych / "proba" / "proba.txt"


def linie():
    return plik().read_text(encoding="utf-8").splitlines() if plik().exists() else []


def nowy_szkic(mcp, linia="pierwsza linia"):
    _, narzedzie, praca = mcp()
    tekst, blad = narzedzie("plik_dopisz", plik="proba.txt", linia=linia)
    assert not blad and "czeka na zgodę" in tekst and "Nic jeszcze nie zostało zrobione" in tekst
    return praca.szkice[-1]


def test_bez_klikniecia_nic_sie_nie_dzieje(mcp):
    id_ = nowy_szkic(mcp)
    assert linie() == []  # narzędzie niczego nie dopisało
    sz = szkice.szkic(id_)
    assert sz.stan == szkice.CZEKA and sz.kto == ANIA and sz.osoba == "wlasciciel"
    assert (sz.kanal, sz.rozmowa, sz.watek) == ("slack", "C1", "1700000000.0001")
    assert sz.podglad == "pierwsza linia" and sz.plik.endswith("proba.txt")
    assert [x.id for x in szkice.czekajace(ANIA)] == [id_]
    assert [x.id for x in szkice.czekajace("wlasciciel")] == [id_]
    assert szkice.czekajace(OLA) == []


def test_po_kliknieciu_dokladnie_raz(mcp):
    id_ = nowy_szkic(mcp)
    r = szkice.zatwierdz(id_, ANIA)
    assert r.ok and r.stan == szkice.WYKONANY and "Zrobione" in r.tekst
    assert linie() == ["pierwsza linia"]
    drugi = szkice.zatwierdz(id_, ANIA)
    assert not drugi.ok and "już wykonany" in drugi.tekst
    assert linie() == ["pierwsza linia"]
    assert szkice.czekajace(ANIA) == []


def test_dwa_klikniecia_naraz_daja_jedno_wykonanie(mcp):
    id_ = nowy_szkic(mcp)
    wyniki, start = [], threading.Barrier(8)

    def klik():
        start.wait()
        wyniki.append(szkice.zatwierdz(id_, ANIA).ok)

    watki = [threading.Thread(target=klik) for _ in range(8)]
    for w in watki:
        w.start()
    for w in watki:
        w.join()
    assert sorted(wyniki) == [False] * 7 + [True]
    assert linie() == ["pierwsza linia"]


def test_klik_innej_osoby_nic_nie_robi(mcp):
    id_ = nowy_szkic(mcp)
    r = szkice.zatwierdz(id_, OLA)
    assert not r.ok and "tylko osoba, która go zleciła" in r.tekst
    assert not szkice.odrzuc(id_, OLA).ok
    assert linie() == [] and szkice.szkic(id_).stan == szkice.CZEKA
    # Właściciel konta (ta sama osoba w aplikacji) może zatwierdzić.
    assert szkice.zatwierdz(id_, "wlasciciel").ok and linie() == ["pierwsza linia"]


def test_odrzucony_nie_wykona_sie_nigdy(mcp):
    id_ = nowy_szkic(mcp)
    r = szkice.odrzuc(id_, ANIA, "krócej")
    assert r.ok and r.stan == szkice.ODRZUCONY
    assert not szkice.zatwierdz(id_, ANIA).ok
    assert linie() == []


def test_wygasly_szkic_nie_do_zatwierdzenia(mcp):
    id_ = nowy_szkic(mcp)
    with sesja() as s:
        s.execute(update(Szkic).where(Szkic.id == id_).values(utworzono=datetime.now(UTC) - timedelta(days=8)))
    r = szkice.zatwierdz(id_, ANIA)
    assert not r.ok and "wygasł" in r.tekst and linie() == []
    assert szkice.czekajace(ANIA) == []


def test_brak_szkicu():
    assert not szkice.zatwierdz(999, ANIA).ok


def test_zle_argumenty_bez_szkicu(mcp):
    _, narzedzie, praca = mcp()
    tekst, blad = narzedzie("plik_dopisz", plik="../poza.txt", linia="x")
    assert blad and "nazwa pliku" in tekst
    tekst, blad = narzedzie("plik_dopisz", plik="a.txt", linia="dwie\nlinie")
    assert blad and praca.szkice == []


@pytest.mark.parametrize("kw", [{"przeglad": True}, {"zapis": False}])
def test_przeglad_i_dostawca_bez_zapisu_nie_widza_narzedzia(mcp, kw):
    rpc, narzedzie, praca = mcp(**kw)
    nazwy = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
    assert "plik_dopisz" not in nazwy and "pamiec_zapisz" in nazwy
    tekst, blad = narzedzie("plik_dopisz", plik="proba.txt", linia="x")
    assert blad and praca.szkice == []
    assert "plik_dopisz" not in narzedzia.bezposrednie(zapis=False)


def test_narzedzie_probne_nie_trafia_do_wydania():
    """plik_dopisz żyje tylko w testach (conftest); w kodzie wydania nie ma ani narzędzia, ani przełącznika."""
    from pathlib import Path

    assert "plik_dopisz" not in Path(narzedzia.__file__).read_text(encoding="utf-8")
    assert "narzedzie_probne" not in config.Ustawienia.model_fields


def test_narzedzie_probne_wylaczone_domyslnie(mcp, monkeypatch):
    monkeypatch.delenv("OPENKAMIL_NARZEDZIE_PROBNE")
    config.ustawienia.cache_clear()
    rpc, narzedzie, _ = mcp()
    assert "plik_dopisz" not in [t["name"] for t in rpc("tools/list")["result"]["tools"]]
    assert narzedzie("plik_dopisz", plik="proba.txt", linia="x")[1]


# --- wynik dla dwóch czytelników: na karcie bez wskazówek dla modelu ---------------------------------------------------


def _karta(monkeypatch, wykonaj, zadanie="Wyślij ofertę do klienta i daj znać, jak poszło"):
    n = narzedzia.Narzedzie(
        "probne_dzialanie",
        "próba",
        {"tekst": ("string", True, "treść")},
        wykonaj,
        podglad=lambda _p, a: szkice.Podglad("Oferta", a["tekst"]),
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [n, *narzedzia.NARZEDZIA])
    droga = po_zgodzie.zapis("z1", zadanie, False, "")
    return szkice.zapisz(
        GDZIE,
        ANIA,
        n.nazwa,
        {"tekst": "treść", **droga},
        szkice.Podglad("Oferta", "treść"),
        WATEK,
        en=angielski(zadanie),
    )


def _zepsute(_p, _a):
    raise TypeError("wewnętrzny szczegół")


def test_nieznany_blad_na_karcie_jest_dla_czlowieka(monkeypatch):
    r = szkice.zatwierdz(_karta(monkeypatch, _zepsute).id, ANIA)
    assert not r.ok
    for tekst in (r.tekst, r.szkic.wynik):
        assert "zepsuło się po mojej stronie, nie u Ciebie. Nie wiem jeszcze, czy to weszło." in tekst
        assert "Napisz tutaj „sprawdź”" in tekst
        for obce in ("TypeError", "narzędzi", "człowiekowi", "wewnętrzny"):
            assert obce not in tekst
    assert "narzędziem do odczytu" in r.tekst_dla_modelu  # model dalej wie, co sprawdzić
    assert "narzędziem do odczytu" in po_zgodzie.informacja([(r.szkic, {})])


@pytest.mark.parametrize("zadanie, slowa", [("Wyślij ofertę", "nic nie poszło"), ("Send the offer", "nothing went")])
def test_bez_internetu_nic_nie_poszlo_i_mozna_powtorzyc(monkeypatch, zadanie, slowa):
    def bez_sieci(_p, _a):
        raise urllib.error.URLError(OSError("no route"))

    r = szkice.zatwierdz(_karta(monkeypatch, bez_sieci, zadanie).id, ANIA)
    assert not r.ok and not r.niepewne and slowa in r.szkic.wynik
    assert not any(x in r.tekst for x in ("sprawdź", "check", "URLError", "po mojej stronie"))


def test_niepewny_wynik_mowi_o_sprawdzeniu(monkeypatch):
    def cisza(_p, _a):
        raise NieWiadomo("Usługa zamilkła w trakcie.")

    r = szkice.zatwierdz(_karta(monkeypatch, cisza).id, ANIA)
    assert r.niepewne and "Usługa zamilkła" in r.tekst and "„sprawdź”" in r.tekst
    assert "zanim zrobisz to drugi raz" in r.tekst_dla_modelu and "zanim zrobisz" not in r.tekst


@pytest.mark.parametrize(
    "blad, zadanie, slowa",
    [
        (BladPamieci("Brak miejsca."), "Wyślij ofertę", "„spróbuj jeszcze raz”"),
        (NieWiadomo("Cisza."), "Wyślij ofertę", "„sprawdź”"),
        (BladPamieci("Brak miejsca."), "Send the offer to the client", "“try again”"),
        (NieWiadomo("Cisza."), "Send the offer to the client", "“check”"),
    ],
)
def test_drugi_klik_po_niepowodzeniu_mowi_co_napisac(monkeypatch, blad, zadanie, slowa):
    def zawodzi(_p, _a):
        raise blad

    sz = _karta(monkeypatch, zawodzi, zadanie)
    szkice.zatwierdz(sz.id, ANIA)
    r = szkice.zatwierdz(sz.id, ANIA)
    assert not r.ok and r.tekst.endswith(f"{slowa}.") and ("nic nie zrobiłem" in r.tekst or "did nothing" in r.tekst)


def test_niepewny_wynik_w_jezyku_osoby(monkeypatch):
    def cisza(_p, _a):
        raise NieWiadomo("Usługa zamilkła w trakcie.")

    wynik = szkice.zatwierdz(_karta(monkeypatch, cisza, "Send the offer to the client").id, ANIA).szkic.wynik
    assert "whether it went through" in wynik and "Write “check” here" in wynik and "Usługa" not in wynik


def test_nieznany_blad_w_jezyku_osoby(monkeypatch):
    sz = _karta(monkeypatch, _zepsute, "Send the offer to the client and let me know how it went")
    wynik = szkice.zatwierdz(sz.id, ANIA).szkic.wynik
    assert "something broke on my side, not yours" in wynik and "Write “check” here" in wynik
    assert "Nie " not in wynik


def test_gdy_kamil_wraca_sam_czlowiek_nic_nie_pisze(monkeypatch):
    with sesja() as s:
        s.execute(delete(ZlecenieWKolejce))
    k = kolejka.KolejkaZlecen(naraz=1)
    monkeypatch.setattr(kolejka, "aktywna", lambda: k)
    pierwsza, druga = _karta(monkeypatch, _zepsute), _karta(monkeypatch, _zepsute)
    # Druga karta tego zlecenia jeszcze czeka, więc Kamil nie rusza od razu i nie wolno tego obiecać.
    assert "„sprawdź”" in szkice.zatwierdz(pierwsza.id, ANIA).szkic.wynik
    wynik = szkice.zatwierdz(druga.id, ANIA).szkic.wynik
    assert "Sprawdzam to i napiszę tutaj" in wynik and "„sprawdź”" not in wynik
    with sesja() as s:
        [powrot] = [kolejka.odczytaj(w)[0] for w in s.scalars(select(ZlecenieWKolejce))]
    assert powrot.nota.count("narzędziem do odczytu") == 2  # jeden powrót, a w nim obie nieudane karty


def test_nazwa_narzedzia_nie_trafia_na_karte(monkeypatch):
    def odmowa(_p, _a):
        raise BladPamieci("Plik jest za duży. Podziel go przez dysk_otworz z polem czesc. Limit to 40 MB.")

    r = szkice.zatwierdz(_karta(monkeypatch, odmowa).id, ANIA)
    assert r.szkic.wynik == "Nie udało się: Plik jest za duży. Limit to 40 MB."
    assert "dysk_otworz" in r.tekst_dla_modelu and "dysk_otworz" in po_zgodzie.informacja([(r.szkic, {})])
    r = szkice.zatwierdz(_karta(monkeypatch, lambda _p, _a: "Poszło. Dalej: poczta_szukaj.").id, ANIA)
    assert r.ok and r.szkic.wynik == "Poszło."


@pytest.mark.parametrize(
    ("tekst", "en"),
    [
        ("Send 5 invoices to the clients", True),
        ("can you check this file?", True),
        ("wyslij oferte do klienta", False),
        ("Wyślij to na the best offers list", False),
        ("ok", False),
        ("", False),
    ],
)
def test_jezyk_osoby(tekst, en):
    assert angielski(tekst) is en
