"""Grok w Kamilu: za wyłącznikiem, praca na koncie właściciela i prośby kolegów, które na to konto nie idą.
Program podstawiony. Wspólne zasady kont „tylko dla właściciela” sprawdza test_copilot_konto.py."""

import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from helpers import atrapa_groka
from test_copilot_konto import bez_konta_i_po_przerwanym_logowaniu, katalog, wybierz, zespol, zlecenie
from test_wykonawca import H, srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import konto_czeka, przerwanie
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.ai import logowanie
from openkamil.jezyk_okna import po_angielsku
from openkamil.providers import GrokAdapter
from openkamil.rozmowa.model import Odpowiedz
from openkamil.zespol import PRZYCISK


@pytest.fixture
def grok(srodowisko, monkeypatch):  # noqa: F811
    """Kamil z włączonym Grokiem (wyłącznik `dodatkowe_ai`), Claude i ChatGPT jak zwykle."""
    c, u, d = srodowisko
    migruj()
    monkeypatch.setitem(logowanie.DOSTAWCY, "grok", logowanie.DODATKOWI["grok"])
    monkeypatch.setattr(logowanie, "Z_LOGOWANIEM", (*logowanie.Z_LOGOWANIEM, "grok"))
    u.adaptery["grok"] = GrokAdapter(u.store, executable=atrapa_groka())
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    monkeypatch.setattr(logowanie, "domyslna_usluga", lambda: u)
    return SimpleNamespace(c=c, u=u, d=d)


def praca(s, tekst="cześć", **reszta):
    return w.wykonaj_tekst(tekst, usluga=s.u, katalog_pracy=s.d, dostawca="grok", konto_ai="lokalny", **reszta)


def grok_pracowal(s) -> bool:
    return "--prompt-file" in (katalog(s, "grok") / "wywolania.jsonl").read_text()


def test_domyslnie_wylaczony_i_niewidoczny(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    assert list(logowanie.DOSTAWCY) == ["claude", "chatgpt", "lokalny"]
    assert logowanie.Z_LOGOWANIEM == ("claude", "chatgpt")
    assert "grok" not in c.get("/ai/konta").text.lower()
    assert c.get("/ai/grok/status").status_code == 404
    assert c.post("/ai/grok/logowanie", headers=H).status_code == 404
    r = w.wykonaj_tekst("cześć", usluga=u, katalog_pracy=d, dostawca="grok", konto_ai="lokalny")
    assert not r.ok and r.tekst.startswith("Grok jest w tej wersji Kamila wyłączone. Połącz Claude")


def test_polacz_otwiera_strone_groka_i_konczy_sie_samo(grok):
    r = grok.c.post("/ai/grok/logowanie", headers=H).json()
    assert r["adres"].startswith("https://accounts.x.ai/") and r["wymaga_kodu"] is False
    (katalog(grok, "grok") / "zatwierdzone").write_text("1")
    for _ in range(40):
        st = grok.c.get("/ai/grok/status").json()
        if st["zalogowany"]:
            break
        time.sleep(0.2)
    assert st["zalogowany"] and st["nazwa"] == "Grok"
    assert [x["nazwa"] for x in grok.c.get("/ai/grok/modele").json()["modele"]] == ["Grok 5", "Grok Code 2"]
    assert grok.c.delete("/ai/grok", headers=H).status_code == 200
    assert grok.c.get("/ai/grok/status").json()["zalogowany"] is False


def test_wlasciciel_pracuje_na_swoim_koncie(grok):
    zaloguj(grok.c, grok.u, "grok")
    r = praca(grok, model="grok-5", wysilek="high")
    assert r.ok and "Gotowe." in r.tekst and r.dostawca == "grok"


@pytest.mark.parametrize(
    ("tekst", "powod", "slowa"),
    [
        ("LIMIT", przerwanie.LIMIT, "skończył się limit planu Grok"),
        ("BEZ_MODELU", przerwanie.MODEL, "Grok nie przyjął"),
        ("WYLOGOWANY", przerwanie.LOGOWANIE, "Grok"),
    ],
)
def test_przerwana_praca_mowi_co_dalej(grok, tekst, powod, slowa):
    zaloguj(grok.c, grok.u, "grok")
    r = praca(grok, tekst, model="grok-5")
    assert not r.ok and r.przerwanie.powod == powod and slowa.lower() in r.tekst.lower()
    ang = po_angielsku(r.tekst)
    assert ang != r.tekst and "Grok" in ang


def test_bez_konta_i_po_przerwanym_logowaniu_jest_droga_dalej(grok):
    bez_konta_i_po_przerwanym_logowaniu(grok, "grok", "Grok")


def test_prosba_kolegi_idzie_na_inne_polaczone_ai(grok):
    zaloguj(grok.c, grok.u, "grok")
    zaloguj(grok.c, grok.u, "claude")
    wybierz(grok, "grok")
    assert konto_czeka.dla_innych("slack") == ("Grok", "Claude")
    odp = w.wykonawca(grok.d)(zlecenie(od="UANIA"))  # właściciel zgodził się na karcie
    assert "odpowiedź claude" in getattr(odp, "tekst", odp)
    assert not grok_pracowal(grok)


def test_bez_innego_ai_kolega_od_razu_dostaje_wlasne_konto_takze_po_zgodzie(grok):
    zaloguj(grok.c, grok.u, "grok")
    wybierz(grok, "grok")
    prosby = []
    z = zespol(grok, prosby)
    od_kolegi = z.bramka(lambda zl: "nie powinno ruszyć")(replace(zlecenie(), zlecajacy="UANIA"))
    po_zgodzie = w.wykonawca(grok.d, bramka=z)(zlecenie(od="UANIA"))
    for odp in (od_kolegi, po_zgodzie):
        assert isinstance(odp, Odpowiedz) and "Grok" in odp.tekst and "Twoim koncie AI" in odp.tekst
        assert odp.przycisk is not None and odp.przycisk.etykieta == PRZYCISK
    assert prosby == [] and not grok_pracowal(grok)
