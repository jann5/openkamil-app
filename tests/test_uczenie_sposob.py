"""Pytanie o stały sposób pracy (uczenie_sposob.py): pada raz i dopiero, gdy na osobę nic już nie czeka."""

import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from openkamil import config, kolejka, narzedzia, pytania, szkice, uczenie_sposob, uwaga
from openkamil.__main__ import migruj
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZlecenieWKolejce
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.dziennik import dopisz, historia
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa
from openkamil.szkice import Podglad

from .test_druga_opinia import Program, zlec

ANIA = "slack:T1:UANIA"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA", prywatna=True)
PROSBA = "Zrób tygodniowy raport sprzedaży dla zarządu z podziałem na klientów"
PYTANIE = "Zapisać, że raport sprzedaży robię zawsze z podziałem na klientów?"


def watek(nr: str) -> Miejsce:
    return Miejsce("slack", "T1", "D1", nr)


def wpis(nr: str, tekst: str = PROSBA) -> None:
    with sesja() as s:
        dopisz(s, Zdarzenie("slack", "T1", "D1", nr, Rodzaj.WIADOMOSC, nr, autor="UANIA", tekst=tekst), nr)


def wyslij(_p, a):
    if a["co"] == "zepsute":
        raise narzedzia.BladPamieci("port zamknięty")
    return "wysłane"


@pytest.fixture(autouse=True)
def swiat(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    with sesja() as s:
        s.execute(delete(ZlecenieWKolejce))
        s.execute(delete(Meta).where(Meta.klucz.startswith("sposob:")))
    n = narzedzia.Narzedzie(
        "probna_wysylka",
        "x",
        {"co": ("string", True, "co")},
        wyslij,
        podglad=lambda _p, a: Podglad(f"Wysłać {a['co']}?", a["co"]),
        tylko_karta=True,
        wraca=False,  # wysłana wiadomość sama jest wynikiem: Kamil po niej nie wraca
    )
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*narzedzia.NARZEDZIA, n])
    for nr in ("1.1", "2.1"):
        wpis(nr)


@pytest.fixture
def slack(monkeypatch):
    """Podłączony komunikator: co Kamil napisał sam w wątku."""
    wyslane = []

    class Kanal:
        dziala = True

        def odpisz(self, miejsce, tekst, _na):
            if not self.dziala:
                raise ConnectionError("brak sieci")
            wyslane.append((miejsce.watek, tekst))
            return f"9{len(wyslane)}.0"

    k = kolejka.KolejkaZlecen(naraz=2)
    r = object.__new__(Rozmowa)
    r.kanal = Kanal()
    monkeypatch.setattr(k, "rozmowa_kanalu", lambda nazwa: r if nazwa == "slack" else None)
    monkeypatch.setattr(kolejka, "aktywna", lambda: k)
    return SimpleNamespace(wyslane=wyslane, kanal=r.kanal)


class Model(Program):
    """Program AI na niby: robi podane wywołania narzędzi i odpowiada."""

    def __init__(self, *kroki, odpowiedz="Raport gotowy."):
        super().__init__("claude")
        self.kroki, self.odpowiedz, self.wyniki = kroki, odpowiedz, []

    def run(self, acct, req):
        from openkamil.providers.events import Event

        self.zadania.append(req)
        yield Event("session", data={"session_id": "s1"}, session_id="s1")
        for nazwa, a in self.kroki:
            self.wyniki.append(narzedzia.wywolaj(narzedzia._praca(req.mcp_token), nazwa, a))
            yield Event("tool_call", tool=nazwa)
        if self.odpowiedz:
            yield Event("text", text=self.odpowiedz)
        yield Event("done", data={"ok": True})


ZAPYTAJ = ("procedura_zaproponuj", {"pytanie": PYTANIE})
KARTA = ("probna_wysylka", {"co": "raport"})


@pytest.fixture
def zrob(tmp_path, monkeypatch):
    def _zrob(nr, *kroki, historia="", odpowiedz="Raport gotowy.", tekst=PROSBA):
        wpis(nr, tekst)
        m = Model(*kroki, odpowiedz=odpowiedz)
        kw = {"historia": historia} if historia else {}
        w = zlec(
            tmp_path,
            monkeypatch,
            {"claude": m},
            tekst,
            gdzie=GDZIE,
            miejsce=watek(nr),
            zlecajacy="UANIA",
            kto=ANIA,
            **kw,
        )
        return w, m

    return _zrob


def poproszono(m: Model) -> bool:
    return "procedura_zaproponuj" in m.zadania[0].prompt


def test_bez_karty_pytanie_pada_pod_odpowiedzia_i_tylko_raz(zrob):
    w, m = zrob("3.1", ZAPYTAJ)
    assert poproszono(m) and not m.wyniki[0][1], m.wyniki
    assert w.tekst == f"Raport gotowy.\n\n{PYTANIE}"
    w, m = zrob("4.1", ZAPYTAJ)
    assert not poproszono(m) and m.wyniki[0][1] and PYTANIE not in w.tekst


def test_z_karta_pytanie_pada_dopiero_po_zatwierdzeniu(zrob, slack):
    w, _ = zrob("3.1", KARTA, ZAPYTAJ)
    (karta,) = w.szkice
    assert PYTANIE not in w.tekst and slack.wyslane == []
    assert szkice.zatwierdz(karta, ANIA).ok
    assert slack.wyslane == [("3.1", PYTANIE)]
    with sesja() as s:  # w dzienniku, więc „tak” osoby ma do czego się odnosić
        assert historia(s, watek("3.1"))[-1].tekst == PYTANIE
    szkice.zatwierdz(karta, ANIA)
    assert len(slack.wyslane) == 1


def test_sama_karta_bez_odpowiedzi_tez_nie_gubi_pytania(zrob, slack):
    w, _ = zrob("3.1", KARTA, ZAPYTAJ, odpowiedz="")
    szkice.zatwierdz(w.szkice[0], ANIA)
    assert slack.wyslane == [("3.1", PYTANIE)]


def test_dwie_karty_pytanie_po_ostatniej(zrob, slack):
    w, _ = zrob("3.1", KARTA, ("probna_wysylka", {"co": "kopia"}), ZAPYTAJ)
    a, b = w.szkice
    szkice.zatwierdz(a, ANIA)
    assert slack.wyslane == []
    szkice.zatwierdz(b, ANIA)
    assert slack.wyslane == [("3.1", PYTANIE)]


def test_dwie_karty_klikniete_naraz_pytaja_raz(zrob, slack):
    w, _ = zrob("3.1", KARTA, ("probna_wysylka", {"co": "kopia"}), ZAPYTAJ)
    watki = [threading.Thread(target=szkice.zatwierdz, args=(x, ANIA)) for x in w.szkice]
    for t in watki:
        t.start()
    for t in watki:
        t.join()
    assert slack.wyslane == [("3.1", PYTANIE)]


@pytest.mark.parametrize("co", ["odrzuc", "zepsute"])
def test_po_odrzuconej_albo_nieudanej_karcie_nie_pytamy_a_nastepne_zlecenie_pyta(zrob, slack, co):
    w, _ = zrob("3.1", ("probna_wysylka", {"co": co}), ZAPYTAJ)
    if co == "odrzuc":
        szkice.odrzuc(w.szkice[0], ANIA)
    else:
        szkice.zatwierdz(w.szkice[0], ANIA)
    assert slack.wyslane == []
    w, m = zrob("4.1", ZAPYTAJ)
    assert poproszono(m) and w.tekst.endswith(PYTANIE)
    w, _ = zrob("3.1", historia="[Kamil] Karta", tekst="dzięki, to wszystko")
    assert PYTANIE not in w.tekst  # to samo pytanie nie pada drugi raz w starszym wątku


def test_karta_z_powrotem_do_pracy_pyta_na_koncu_tej_pracy(zrob, slack, monkeypatch):
    w, _ = zrob("3.1", KARTA, ZAPYTAJ)
    monkeypatch.setattr("openkamil.po_zgodzie.wroc", lambda _sz: True)
    szkice.zatwierdz(w.szkice[0], ANIA)
    assert slack.wyslane == []
    w, _ = zrob("3.1", historia="[Kamil] Karta", tekst="Dokończ zadanie z tego wątku.")
    assert w.tekst.endswith(PYTANIE)


def test_pytanie_kamila_i_prosba_o_pomoc_maja_pierwszenstwo(zrob, monkeypatch):
    w, _ = zrob("3.1", ZAPYTAJ, odpowiedz="Za który tydzień?")
    assert w.tekst == "Za który tydzień?"
    monkeypatch.setattr(uwaga, "czekajace_na", lambda _k: [SimpleNamespace(miejsce=watek("3.1"))])
    w, _ = zrob("3.1", historia="[Kamil] Za który tydzień?", tekst="za ostatni")
    assert PYTANIE not in w.tekst
    monkeypatch.setattr(uwaga, "czekajace_na", lambda _k: [])
    monkeypatch.setattr(pytania, "czekajace_na", lambda _k: [SimpleNamespace(miejsce=watek("inny"))])
    w, _ = zrob("3.1", historia="[Kamil] Za który tydzień?", tekst="już")
    assert w.tekst.endswith(PYTANIE)


def test_model_uznal_ze_nie_ma_o_co_pytac(zrob):
    zrob("3.1")
    _, m = zrob("4.1")
    assert not poproszono(m)


def test_zerwane_lacze_pytanie_czeka(zrob, slack):
    w, _ = zrob("3.1", KARTA, ZAPYTAJ)
    slack.kanal.dziala = False
    assert szkice.zatwierdz(w.szkice[0], ANIA).ok and slack.wyslane == []
    w, _ = zrob("3.1", historia="[Kamil] Karta", tekst="dzięki, dotarło do wszystkich")
    assert w.tekst.endswith(PYTANIE)


def test_za_dlugie_pytanie_mowi_co_poprawic_a_usun_moje_dane_kasuje(zrob):
    _, m = zrob("3.1", KARTA, ("procedura_zaproponuj", {"pytanie": "a" * 251}), ZAPYTAJ)
    assert m.wyniki[1][1] and "najwyżej 250" in m.wyniki[1][0] and not m.wyniki[2][1]
    with sesja() as s:
        uczenie_sposob.usun_osob(s, {"slack:T1:UINNA"})
        assert len(s.scalars(select(Meta).where(Meta.klucz.startswith("sposob:"))).all()) == 1
        uczenie_sposob.usun_osob(s, {ANIA})
        assert not s.scalars(select(Meta).where(Meta.klucz.startswith("sposob:"))).all()
